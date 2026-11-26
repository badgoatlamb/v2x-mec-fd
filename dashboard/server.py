"""匯聚服務（面板架構_討論紀錄.md U4）：輪詢各路口 MEC App 的 /recent，彙整後提供面板。

架構（同一個行程做兩件事：彙整資料＋提供網頁）：

    MEC App A  GET /recent?since=…  ┐
    MEC App B  GET /recent?since=…  ┴─ 經 Kong，每 0.5 秒輪詢 ─→ 本服務（172.16.6.10:5010）
                                                                    ├ GET /           面板（Ariel 的 index.html）
                                                                    ├ GET /api/live   彙整後的即時資料
                                                                    ├ GET /live.json  與 Ariel live.json 相同格式
                                                                    ├ GET /replay_live_YYYYMMDD.json  歷史回放檔
                                                                    └ GET /healthz
    瀏覽器 → Kong /mec/dash/… →（strip_path）→ 本服務收到 /…

設計重點：
- 輪詢（pull）而非推送：不碰 MEC 的推論路徑，開幾個瀏覽器 MEC 都只被問一次
- 用 since=<seq> 去重複；MEC 回的 gap > 0 表示中間有資料被擠出緩衝 → 累計在 gap_total，面板可標示「漏 N 筆」
- MEC 的 started 變了 = App 重啟、seq 從 1 重來 → since 歸零
- 只存在記憶體：每台車最新狀態、最近警示、最近延遲。不用資料庫
- 「每台車只留最新」是刻意的（面板只畫現在），完整紀錄在 MEC 的 inference_*.jsonl

啟動（VM1，systemd 見 tools/install_mec_dash.sh）：
    .venv/bin/python -m uvicorn dashboard.server:app --host 172.16.6.10 --port 5010

環境變數：
    DASH_UPSTREAM   上游網址樣板，預設 http://172.16.6.100/mec/v2x/{node}（經 Kong）
    DASH_NODES      路口清單，預設 a,b
    DASH_POLL_S     輪詢間隔秒數，預設 0.5；設 0 = 不輪詢（測試用）
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import statistics
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

log = logging.getLogger("mec_dash")
logging.basicConfig(level=os.environ.get("DASH_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")

HERE = Path(__file__).resolve().parent
UPSTREAM = os.environ.get("DASH_UPSTREAM", "http://172.16.6.100/mec/v2x/{node}")
NODES = [n.strip().upper() for n in os.environ.get("DASH_NODES", "a,b").split(",") if n.strip()]
POLL_S = float(os.environ.get("DASH_POLL_S", "0.5"))

VEHICLE_TTL_S = 5.0      # 幾秒沒收到這台車的新紀錄就從畫面移除（車已離開路口）
ALERTS_MAX = 200         # 最近警示保留幾筆
LAT_WINDOW = 1000        # 延遲中位數用最近幾筆算
RATE_WINDOW_S = 5.0      # 每秒筆數用最近幾秒算


class NodeState:
    """單一路口的輪詢狀態。"""

    def __init__(self, node: str) -> None:
        self.node = node
        self.since = 0                     # 下次要 seq > since 的紀錄
        self.started: float | None = None  # MEC App 啟動時間；變了＝重啟過
        self.latest_seq = 0
        self.gap_total = 0                 # 累計漏掉的筆數
        self.records_total = 0             # 累計收到的筆數
        self.restarts = 0                  # 偵測到 MEC App 重啟的次數
        self.last_ok: float | None = None  # 上次輪詢成功的時間
        self.error: str | None = None      # 上次輪詢失敗的原因（成功後清掉）
        self.latest: dict[str, Any] | None = None   # 這個路口最新一筆
        self.t2t3 = deque(maxlen=LAT_WINDOW)        # MEC 處理時間 T2+T3（ms）
        self.t3 = deque(maxlen=LAT_WINDOW)          # 模型推論時間 T3（ms）
        self.counts = deque()                       # (收到時間, 累計筆數)，算每秒筆數

    def rate_hz(self, now: float) -> float:
        while self.counts and now - self.counts[0][0] > RATE_WINDOW_S:
            self.counts.popleft()
        if len(self.counts) < 2:
            return 0.0
        (t0, n0), (t1, n1) = self.counts[0], self.counts[-1]
        return round((n1 - n0) / (t1 - t0), 1) if t1 > t0 else 0.0


def _level(rec: dict[str, Any]) -> int:
    """這筆紀錄的警示等級：模型與規則取較高者（-1＝模型還沒輸出，當 0）。"""
    return max(int(rec.get("risk_pred") or 0), int(rec.get("risk_rule") or 0), 0)


class Aggregator:
    """彙整各路口 /recent 的結果。ingest() 不做任何網路 I/O，方便測試。"""

    def __init__(self, nodes: list[str]) -> None:
        self.nodes = {n: NodeState(n) for n in nodes}
        self.vehicles: dict[tuple[str, str], dict[str, Any]] = {}   # (路口, 車號) → 最新紀錄
        self.alerts: deque[dict[str, Any]] = deque(maxlen=ALERTS_MAX)

    # -- 寫入 ---------------------------------------------------------------
    def ingest(self, node: str, resp: dict[str, Any], now: float | None = None) -> None:
        """吃進一次 /recent 的回應，更新狀態。"""
        now = time.time() if now is None else now
        st = self.nodes[node]
        started = resp.get("started")
        first = st.started is None
        if not first and started != st.started:
            # MEC App 重啟：seq 從 1 重來。這次回應是用舊 since 問的，可能漏掉新的前幾筆，
            # 所以這次先不收，since 歸零，下一輪重新拿
            log.warning("路口 %s 的 MEC App 重啟過（started 改變），since 歸零", node)
            st.started, st.since = started, 0
            st.restarts += 1
            return
        st.started = started
        gap = int(resp.get("gap") or 0)
        if gap and not first:
            # 第一次連上時 since=0，MEC 早就丟掉的舊資料不算「漏」
            st.gap_total += gap
            log.warning("路口 %s 漏了 %d 筆（輪詢太慢或暫停太久）", node, gap)
        st.latest_seq = int(resp.get("latest_seq") or 0)

        for rec in resp.get("records") or []:
            st.since = max(st.since, int(rec["seq"]))
            st.records_total += 1
            st.latest = rec
            t2, t3 = rec.get("t2_feature_ms"), rec.get("t3_infer_ms")
            if t2 is not None and t3 is not None:
                st.t2t3.append(t2 + t3)
                st.t3.append(t3)
            key = (node, str(rec.get("vehicle_id")))
            prev = self.vehicles.get(key)
            lvl = _level(rec)
            # 警示：等級升高（或第一次就 ≥1）才記一筆，避免同一台車每 0.1 秒刷一次
            if lvl >= 1 and (prev is None or lvl > prev["level"]):
                self.alerts.appendleft(self._alert(node, rec, lvl, now))
            self.vehicles[key] = {**rec, "node": node, "level": lvl, "seen": now}
        st.counts.append((now, st.records_total))
        st.last_ok, st.error = now, None

    def fail(self, node: str, err: str) -> None:
        self.nodes[node].error = err

    @staticmethod
    def _alert(node: str, rec: dict[str, Any], lvl: int, now: float) -> dict[str, Any]:
        return {
            "node": node, "seq": rec.get("seq"), "vehicle_id": rec.get("vehicle_id"),
            "level": lvl, "risk_pred": rec.get("risk_pred"), "risk_rule": rec.get("risk_rule"),
            "conflict_with": rec.get("conflict_with"), "rule_target": rec.get("rule_target"),
            "ttc_now": rec.get("ttc_now"), "rel_dist": rec.get("rel_dist"),
            "sim_time": rec.get("sim_time"), "x": rec.get("x"), "y": rec.get("y"),
            "t3_infer_ms": rec.get("t3_infer_ms"), "ts": now,
        }

    # -- 讀取 ---------------------------------------------------------------
    def prune(self, now: float) -> None:
        for k in [k for k, v in self.vehicles.items() if now - v["seen"] > VEHICLE_TTL_S]:
            del self.vehicles[k]

    def live(self, now: float | None = None) -> dict[str, Any]:
        """GET /api/live 的內容。"""
        now = time.time() if now is None else now
        self.prune(now)
        nodes = {}
        for n, st in self.nodes.items():
            lat = st.latest or {}
            nodes[n] = {
                "ok": st.error is None and st.last_ok is not None,
                "error": st.error,
                "last_ok_age_s": None if st.last_ok is None else round(now - st.last_ok, 2),
                "latest_seq": st.latest_seq,
                "records_total": st.records_total,
                "gap_total": st.gap_total,
                "restarts": st.restarts,
                "rate_hz": st.rate_hz(now),
                "vehicles": sum(1 for (vn, _) in self.vehicles if vn == n),
                "median_mec_ms": _median(st.t2t3),     # MEC 處理時間 T2+T3
                "median_t3_ms": _median(st.t3),        # 模型推論 T3
                "model_round": lat.get("model_round"),
                "model_path": lat.get("model_path"),
            }
        vehicles = sorted(self.vehicles.values(), key=lambda v: (v["node"], -v["level"], str(v["vehicle_id"])))
        return {
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "poll_interval_s": POLL_S,
            "nodes": nodes,
            "vehicles": [{k: v for k, v in x.items() if k != "seen"} for x in vehicles],
            "alerts": list(self.alerts)[:50],
            # 端到端延遲（UE→MEC→UE，主打 1.5 ms）只有 UE 量得到，目前沒送到 MEC（U1）
            "note": "median_mec_ms 為 MEC 處理時間 T2+T3，不是端到端延遲",
        }

    def ariel_live(self) -> dict[str, Any]:
        """GET /live.json：與 Ariel 面板（finals-dashboard 分支）讀的 live.json 同格式。

        他的前端檢查 source=="local_simulation" 且 live===false 才接受，
        為了「面板不改就能顯示」先照填；真正來源寫在 real_source。
        t_total_ms（端到端）MEC 量不到（U1），填 null，他的面板會顯示「未提供」。
        """
        inter = {}
        for n, st in self.nodes.items():
            r = st.latest
            inter[n] = None if r is None else {
                "vehicle_id": r.get("vehicle_id"),
                "risk_pred": r.get("risk_pred"),
                "t_total_ms": None,
                "t3_inference_ms": r.get("t3_infer_ms"),
            }
        return {
            "source": "local_simulation",
            "live": False,
            "real_source": "mec_recent",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "intersections": inter,
        }


def _median(d: deque) -> float | None:
    return round(statistics.median(d), 3) if d else None


AGG = Aggregator(NODES)


async def _poll_loop() -> None:
    """背景輪詢：每 POLL_S 秒對每個路口問一次 /recent。"""
    async with httpx.AsyncClient(timeout=2.0) as client:
        while True:
            t0 = time.monotonic()
            for n, st in AGG.nodes.items():
                url = UPSTREAM.format(node=n.lower()) + "/recent"
                try:
                    r = await client.get(url, params={"since": st.since, "limit": 5000})
                    r.raise_for_status()
                    AGG.ingest(n, r.json())
                except Exception as e:          # 網路斷、MEC 沒開都只記錄，不讓迴圈停
                    msg = f"{type(e).__name__}: {e}"[:200]
                    if st.error != msg:
                        log.warning("輪詢路口 %s 失敗：%s", n, msg)
                    AGG.fail(n, msg)
            await asyncio.sleep(max(0.0, POLL_S - (time.monotonic() - t0)))


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(_poll_loop()) if POLL_S > 0 else None
    log.info("匯聚服務啟動：路口 %s，上游 %s，每 %.1f 秒輪詢", NODES, UPSTREAM, POLL_S)
    yield
    if task:
        task.cancel()


app = FastAPI(title="V2X 匯聚服務（面板）", version="1.0", lifespan=lifespan)

# Kong 是 strip_path：瀏覽器打 /mec/dash（沒有結尾斜線）時本服務一樣收到 "/"，
# 但前端用相對路徑 ./live.json 會變成 /mec/live.json 而失敗。
# 所以送網頁時在 <head> 塞一行：網址不是以 / 或 .html 結尾就補上斜線。不改 Ariel 的原檔。
_SLASH_FIX = ("<script>if(!/\\/$|\\.html$/.test(location.pathname))"
              "location.replace(location.pathname+'/'+location.search+location.hash);</script>")


@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    html = (HERE / "index.html").read_text(encoding="utf-8")
    html = html.replace("<head>", "<head>" + _SLASH_FIX, 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/api/live")
async def api_live() -> dict[str, Any]:
    return AGG.live()


@app.get("/live.json")
async def live_json() -> dict[str, Any]:
    return AGG.ariel_live()


# 歷史回放檔（dashboard/make_replay.py 產生，不進 git）：完整比對，防止路徑穿越
_PLAYBACK_NAME = re.compile(r"replay_live_\d{8}")


@app.get("/{name}.json")
async def static_json(name: str) -> FileResponse:
    """data.json、replay.json：先照舊提供 git 裡的靜態檔（Ariel 的歷史資料與重播）。
    replay_live_YYYYMMDD.json：歷史回放模式的錄製資料，檔案不存在回 404。"""
    if name in ("data", "replay"):
        return FileResponse(HERE / f"{name}.json", headers={"Cache-Control": "no-store"})
    if _PLAYBACK_NAME.fullmatch(name):
        path = HERE / f"{name}.json"
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "no-cache"})
    raise HTTPException(404)


@app.get("/healthz")
async def healthz() -> dict[str, Any]:
    return {"status": "ok", "nodes": {n: st.error is None and st.last_ok is not None
                                      for n, st in AGG.nodes.items()}}
