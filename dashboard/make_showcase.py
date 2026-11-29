"""產生面板「成果展示」模式的靜態資料 dashboard/showcase.json（待處理 #22，2026-11-28）。

只用標準函式庫。在 aelab3 跑（要讀 car_race/logs 裡 11/27 的同時湧入實測結果）：

    python3 dashboard/make_showcase.py
    python3 dashboard/make_showcase.py --load-test <路徑>/load_test_procs3.jsonl

數字來源（不要自己重算或改數字）：
  ① 模型準確度：交接包第 7 章（handoff_pkg/00_先看這份_決賽交接與日程.md）正式數字，寫死在下面
  ② 車數與延遲：logs/load_test_20261127/load_test_procs3.jsonl（tools/load_test.py，11/27 經 5G 實測）
  ③ MEC vs 公有雲：11/27 實測（VM2 經學校網路對 AWS 區域端點 TCP 連線，15 次中位數），寫死在下面

showcase.json 結構（version 1）：
{
  "version": 1, "generated_at": ISO 時間, "generated_by": "dashboard/make_showcase.py",
  "sections": [
    {"id": "accuracy", "title": …, "source": …,
     "recall": {"title", "unit": "%", "groups": [{"label", "events", "model", "rule"}…],
                "series": {"model": 說明, "rule": 說明}},
     "cards": [{"label", "value", "detail"}…]},
    {"id": "load", "title": …, "source": …, "note": 圖下說明,
     "x": {"label", "unit", "values": [1, 5, …]},
     "charts": [{"title", "y_label", "y_max", "series": [{"key", "label", "short"（線尾直接標的短名）, "style", "values": […]}]}…]},
    {"id": "cloud", "title": …, "source": …, "note": 圖下說明,
     "rows": [{"place", "rtt_ms", "e2e_ms", "e2e_estimated": bool, "e2e_text"}…]}
  ]
}
style：series 的畫法提示（"spread" 主角、"spread-p95"、"burst" 對照、"mec"），前端依此配色與線型。
"""
from __future__ import annotations

import argparse
import json
import pathlib
from datetime import datetime, timezone

HERE = pathlib.Path(__file__).resolve().parent
DEFAULT_LOAD = HERE.parents[1] / "logs" / "load_test_20261127" / "load_test_procs3.jsonl"
CARS = [1, 5, 10, 20, 40, 60, 77]

ACCURACY = {
    "id": "accuracy",
    "title": "① 模型準確度",
    "source": "來源：決賽交接文件第 7 章正式數字（handoff_pkg/00_先看這份_決賽交接與日程.md）",
    "recall": {
        "title": "危險事件召回（注意等級）：模型 vs 傳統 TTC 規則",
        "unit": "%",
        "series": {"model": "本系統模型", "rule": "傳統 TTC 規則"},
        "groups": [
            {"label": "號誌路口 A", "events": 336, "model": 97.9, "rule": 80.7},
            {"label": "無號誌路口 B", "events": 1017, "model": 94.9, "rule": 30.8},
        ],
    },
    "cards": [
        {"label": "比規則提前預警（A，259 件）", "value": "平均 2.0 秒", "detail": "中位數 2.2 秒"},
        {"label": "A 強烈警報精準度", "value": "92.1%", "detail": "號誌路口 A"},
        {"label": "B 強烈警報召回／精準度", "value": "83.8%／47.3%", "detail": "無號誌路口 B"},
        {"label": "場域轉移：新路口只有 5 分鐘資料（完整的 12%）", "value": "57% → 63%",
         "detail": "強烈警報召回，從零 57% → 協同起點 63%（4 次平均）；精準度 36% → 44%；"
                   "達 B 用完整 42 分鐘自己訓練（73.1%）的 86%"},
        {"label": "協同開關（B）：強烈警報召回", "value": "73.1% → 83.8%", "detail": "單獨 → 協同"},
        {"label": "每輪交換量 vs 整個模型", "value": "24 KB vs 189 KB",
         "detail": "只交換軟標籤，不交換原始車流"},
    ],
}

CLOUD = {
    "id": "cloud",
    "title": "③ MEC vs 公有雲",
    "source": "來源：VM2 建立 TCP 連線的時間；MEC 經 5G（11/30，20 次中位數），公有雲經學校網路對 AWS 區域端點（11/27，15 次中位數）",
    "note": ("雲端端到端 = 5G 來回 0.8 ＋ 網際網路來回 ＋ 處理約 0.5 ms 估計；"
             "5G 核心網未接網際網路，雲端網路來回經學校網路量測。"),
    "rows": [
        {"place": "MEC（本系統）", "rtt_ms": 0.8, "e2e_ms": 1.8, "e2e_estimated": False,
         "e2e_text": "1.8 ms（實測）"},
        {"place": "台北 AWS ap-east-2", "rtt_ms": 5.4, "e2e_ms": 6.7, "e2e_estimated": True,
         "e2e_text": "約 6.7 ms（估計）"},
        {"place": "東京 AWS ap-northeast-1", "rtt_ms": 39.3, "e2e_ms": 40.6, "e2e_estimated": True,
         "e2e_text": "約 40.6 ms（估計）"},
        {"place": "新加坡 AWS ap-southeast-1", "rtt_ms": 84.2, "e2e_ms": 85.5, "e2e_estimated": True,
         "e2e_text": "約 85.5 ms（估計）"},
    ],
}

LOAD_NOTE = ("錯開送：每台車在 0.1 秒內各自時間點送，較接近真實。同一瞬間全送是最壞情況，"
             "排隊主要在測試端與 HTTP 路徑，MEC 處理一直維持 0.4–0.6 ms。"
             "測試工具本身比一般 sender 多約 1.5 ms。")


def load_section(path: pathlib.Path) -> dict:
    rows = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                rows[(r["mode"], r["cars"])] = r
    missing = [(m, n) for m in ("spread", "burst") for n in CARS if (m, n) not in rows]
    if missing:
        raise SystemExit(f"{path} 缺少：{missing}")

    def col(mode, key):
        return [rows[(mode, n)][key] for n in CARS]

    return {
        "id": "load",
        "title": "② 車數增加，延遲仍然穩定",
        "source": ("來源：logs/load_test_20261127/load_test_procs3.jsonl（tools/load_test.py），"
                   "11/27 經 5G 實測，路口 A 真實車流，每個車數 20 秒"),
        "note": LOAD_NOTE,
        "x": {"label": "同時在路口的車數", "unit": "台", "values": CARS},
        "charts": [
            {"title": "錯開送（較接近真實）", "y_label": "延遲", "y_unit": "ms", "y_max": 6,
             "series": [
                 {"key": "spread_p95", "label": "端到端 p95", "short": "端到端 p95", "style": "spread-p95",
                  "values": col("spread", "t_total_p95")},
                 {"key": "spread_p50", "label": "端到端中位數", "short": "端到端中位數", "style": "spread",
                  "values": col("spread", "t_total_p50")},
                 {"key": "mec_p50", "label": "MEC 處理中位數", "short": "MEC 處理中位數", "style": "mec",
                  "values": col("spread", "mec_p50")},
             ]},
            {"title": "對照：同一瞬間全送（最壞情況）", "y_label": "延遲", "y_unit": "ms", "y_max": 100,
             "series": [
                 {"key": "burst_p95", "label": "同一瞬間全送 端到端 p95", "short": "全送 p95", "style": "burst",
                  "values": col("burst", "t_total_p95")},
                 {"key": "spread_p95", "label": "錯開送 端到端 p95", "short": "錯開送 p95", "style": "spread-p95",
                  "values": col("spread", "t_total_p95")},
                 {"key": "burst_mec_p50", "label": "MEC 處理中位數", "short": "MEC 處理中位數", "style": "mec",
                  "values": col("burst", "mec_p50")},
             ]},
        ],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--load-test", default=str(DEFAULT_LOAD), help="load_test_procs3.jsonl 路徑")
    ap.add_argument("--out", default=str(HERE / "showcase.json"))
    a = ap.parse_args(argv)
    data = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generated_by": "dashboard/make_showcase.py",
        "sections": [ACCURACY, load_section(pathlib.Path(a.load_test)), CLOUD],
    }
    pathlib.Path(a.out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                                   encoding="utf-8")
    print(f"寫入 {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
