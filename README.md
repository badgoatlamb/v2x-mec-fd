# 多路口 V2X 協同危險預警系統

**基於 MEC 邊緣軟標籤交換的跨路口風險預測**

2026 行動通訊實務競賽｜智慧數位應用組｜主軸一「智慧交通安全新生活」（5G-V2X 平台）

路口的碰撞常來自側面：支道車切出、左轉車穿越。競賽平台的範例規則只看同車道前車，在無號誌路口只抓到 30.8% 的危險。
本作品在 5G MEC 上部署路口危險預警服務：車輛每 0.1 秒經 5G 回報位置與速度，路口旁的邊緣節點預測每台車未來 3 秒的碰撞風險，
以「注意／危險」兩段式提醒；路口之間只交換每輪 24 KB 的預測結果共享經驗，不傳送原始車流。

---

## 主要結果

| 指標 | 結果 | 對照 |
|---|---|---|
| 無號誌路口危險事件召回（注意等級，1,017 件獨立事件） | **94.9%**，每次通過路口平均誤報 0.40 次 | 平台範例規則 30.8% |
| 號誌路口危險事件召回（注意等級，336 件） | 97.9%，每次通過路口平均誤報 0.02 次 | 平台範例規則 80.7% |
| 提前預警（號誌路口，規則與本作品都有警示的 259 件） | 平均早 2.0 秒（中位數 2.2 秒）；喊「危險」後 3 秒內真的出事 97.6% | 規則在危險發生後約 0.1 秒才警示 |
| 警示往返延遲（現場 SUMO 經 free5GC 核心網，含推論） | 中位數約 1.8 ms，p95 約 2.6–3.1 ms | 網路往返（TCP 連線）：路口 MEC 0.8 ms、台北公有雲 5.4 ms、東京 39.3 ms |
| 協同訓練（無號誌路口強烈警報召回） | 協同 5 輪後 83.8% | 單獨訓練 73.1% |
| 路口間協作通訊量 | 每輪 24 KB | 傳送整個模型 189 KB |

> 所有車流與危險標籤皆來自 SUMO 1.27.0 模擬，尚未以真實路口資料驗證。

## 資料來源與重現

- **資料**：全部由 SUMO 模擬產生（場景檔在 `sumo/`），以 SSM 逐步量測 TTC／PET；未使用任何真實路口影像或個人資料。
- **可重現**：場景檔、亂數種子與程式固定；在不同平台重新產生的資料，樣本數、標籤與事件數相同，特徵值可能有末位浮點差（約 1e-6），不影響本文件任何數字。以附上的模型重跑評估，正確性與提前預警數字逐字相同（11/30 於乾淨 ubuntu:22.04 容器實測）。
- **切分**：每個路口依時間切成 70%（訓練）／15%（校準警示門檻）／15%（測試）；無號誌路口另以 6 段不同亂數種子、從未用於訓練的車流評估。

從頭重現（不需 5G 環境；以 Ubuntu 22.04 為例）：

```bash
# 0. 系統套件（SUMO 的 netconvert／sumo 需要後面幾個函式庫）
sudo apt update
sudo apt install -y python3 python3-venv
sudo apt install -y --no-install-recommends libatomic1 libx11-6 libxext6 libxrender1 libgl1

# 1. Python 環境
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-student.txt
source .venv/bin/activate
bash deploy/run_tests.sh                                       # 自動化測試（13 個檔、592 項，不會改動附上的模型）

# 2. 以 SUMO 重新產生資料（約 22 分鐘、1.5 GB；資料不隨程式附上）
python sumo/build_networks.py                                  # 建路網與停止線
for s in a b proxy; do python -m training.build_dataset collect --scenario $s;                        python -m training.build_dataset build   --scenario $s; done
python -m training.make_proxy                                  # 公開參考資料（SHA-256 6e9a298e…）
for s in a b; do for sp in val test; do python -m training.events build --site $s --split $sp; done; done   # 驗證／測試時段重播快取
python -m analysis.final_numbers --collect                     # 錄 B 路口 6 段獨立車流（seed101–106）
for n in 101 102 103 104 105 106; do python -m training.events build --site b --split seed$n; done

# 3. 用附上的模型重現文件數字（逐字相同）
python -m analysis.final_numbers                               # 各路口召回、誤報、精準度、規則對照
python -m training.lead_time --node a                          # 提前預警 2.0 秒、97.6%

# 4.（參考，交件版不需執行）重新訓練：會覆蓋 models/ 裡附上的權重，且結果隨 CPU／PyTorch 版本變動；文件所有數字都用附上的模型直接評估
python -m training.train_local --node a && python -m training.train_local --node b   # 單獨訓練（round 0）
python -m training.tune_fd run --alpha 0.5 --lr 1e-3           # 協同訓練 5 輪（兩節點在同一程式內按輪同步）
python -m training.tune_fd select-events --split test --tags round0 alpha0.5_lr0.001   # 事件層級評估
```

正式結果是在 5G 平台上以 `training.distill` 經 MEP Gateway（Kong）交換軟標籤跑出；單機以 `tune_fd` 模擬同一算法，
因 CPU 與套件版本不同，數字會非常接近但不保證逐位元相同。

完整 5G 環境（free5GC v4.1.0、UERANSIM v3.2.7、gtp5g v0.9.16、OAI-MEP）由 `deploy/` 腳本從原始碼建置於兩台 Ubuntu 22.04 VM，
步驟見 [docs/platform-notes.md](docs/platform-notes.md)。
`deploy/install_gtp5g.sh` 編譯完會以 `apt-mark hold` 鎖住目前核心：gtp5g 只對編譯時的核心有效，自動更新換核心後重開機 5G 會斷。
VM 帳號預設 `v2x`（`provision_vms.sh` 的 `VM_USER`），改用其他帳號時，`tools/` 的安裝腳本也要帶同一個 `VM_USER`。

## 初賽必交項目對照

| 競賽要求 | 位置 |
|---|---|
| 1. 交通情境模擬器設定檔與說明 | `sumo/intersection_a`、`sumo/intersection_b`、`sumo/proxy_public`；說明見企劃書第四章（二）、[docs/STUDENT_GUIDE.md](docs/STUDENT_GUIDE.md) 第 4–5 章 |
| 2. UE 端資料傳送程式簡介 | [`ue/sumo_ue_sender.py`](ue/sumo_ue_sender.py)（檔頭說明；支援 SUMO 即時與重播兩種模式，綁定 `uesimtun0` 確保經過 5G 核心網） |
| 3. MEC V2X App 程式簡介 | [`mec_app/app.py`](mec_app/app.py)（推論與經驗交換端點）、[`mec_app/features.py`](mec_app/features.py)（特徵）、[`mec_app/model.py`](mec_app/model.py)（模型與兩段式判定） |
| 4. API 與資料格式說明 | 企劃書第四章（三）；[docs/SPEC.md](docs/SPEC.md) §5.1（上行訊息）、§7.2（交換介面）、§8.4（紀錄格式） |
| 5. Demo 影片或執行成果 | 企劃書第四章（四）實測成果與圖 1–4 |
| 6. 實驗 log 與效能分析圖表 | `results/`（實驗紀錄樣本）；評估與作圖程式：`training/events.py`、`training/lead_time.py`、`training/evaluate.py`、`analysis/` |
| 7. 簡短技術報告 | 提案企劃書；技術細節見 [docs/SPEC.md](docs/SPEC.md) |

## 目錄

| 路徑 | 內容 |
|---|---|
| `sumo/` | 三個場景的設定檔、路網建置與驗收工具 |
| `ue/` | UE 端傳送程式 |
| `mec_app/` | MEC App：特徵、預測模型、兩段式警示、規則基準線、經驗交換端點 |
| `training/` | 資料集建構、單獨訓練、協同訓練（軟標籤交換）、事件層級評估、新路口實驗（adapt.py，決賽未使用） |
| `analysis/` | 作圖腳本 |
| `pico/` | Pico 2 W 車機示意：`main.py`（LCD 1602＋LED 韌體）、`bridge.py`（筆電讀面板選的車，經 USB 送給 Pico） |
| `tools/` | sender 控制服務安裝（`install_sender_ctl.sh`）、教材健康檢查 App（`install_mec_health.sh`）、歷史回放錄製（`record_live.sh`）、車數壓力測試（`load_test.py`）、Raspberry Pi 5 量測（`pi_bench/`） |
| `deploy/` | 5G 平台與 MEC 部署腳本（VM 建置、free5GC、UERANSIM、OAI-MEP、Kong 路由） |
| `tests/` | 自動化測試（`bash deploy/run_tests.sh`） |
| `docs/` | 規格書（SPEC.md）、平台建置紀錄、AI 使用揭露、學生操作手冊 |

## 揭露

開發過程使用 AI 輔助工具，使用範圍與方式記錄於 [docs/ai-disclosure.md](docs/ai-disclosure.md)；所有實驗數據皆為團隊實機量測。
`deploy/` 內的 SIM 金鑰與 webconsole 帳密為 free5GC／UERANSIM 官方文件的預設測試值，僅供模擬環境使用。

## 授權

MIT License，見 [LICENSE](LICENSE)。
