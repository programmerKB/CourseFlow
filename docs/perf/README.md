# LLM 推論效能報表

選課助理兩個 Agent 呼叫本機 Llama 3.2 3B 的耗時、速度與記憶體實測，每一組都是 100 筆。檔案由 `python -m app.cli.llm_perf` 產生，數值來自 Ollama 自己的量測（`/api/chat` 的各階段耗時與 token 數、`/api/ps` 的模型記憶體）。所有檔案都不含學生訊息、回覆或身分。產生方式與欄位說明見 [README「LLM 推論效能統計」](../../README.md#llm-推論效能統計)。

## 量測環境（2026-12-02）

- 模型伺服器：Windows 主機的 Ollama 0.40.18，`llama3.2:3b`（3.2B，Q4_K_M），context 4096，經 VMware NAT（`LLAMA_BASE_URL=http://192.168.169.1:11434`）連線。
- 量測端：Ubuntu VM 上的 CourseFlow API（Python 3.12），獨立的示範資料庫。
- 硬體容量：Windows 主機 GPU VRAM 8 GB、系統 RAM 16 GB（使用者提供的標稱值，Ollama 不回報硬體；以 `--host-vram-mb 8192 --host-ram-mb 16384` 繪入記憶體圖）；VM RAM 3,863 MB 由 `/proc/meminfo` 讀取。

## 兩組資料

| 檔案前綴 | 內容 | 筆數 |
|---|---|---:|
| [`llm-agent-calls`](llm-agent-calls-report.md) | **實際使用**：以 `student01` 登入網站 API，對選課助理輪流提問，英文加退選（查課表、加選、退選、資格、閒聊等 8 句）與中文查詢（查課、研究推薦、規則、時程等 8 句）各到 100 次為止。Agent 自己把每次推論寫入 `llm_inference_metrics`，再以 `llm_perf export` 匯出。開始前先直接呼叫模型暖機（不列入），所以不含冷啟動。 | 英文 100、中文 100 |
| [`llm-benchmark`](llm-benchmark-report.md) | **基準測試**：`llm_perf benchmark --runs 100 --cold 100`。不經資料庫，以兩個 Agent 的系統提示詞與 JSON 結構跑 6 個固定範例問題各 100 次（輪流執行），另在每次呼叫前卸載模型量測冷啟動 100 次。預設 `--cache miss`：每次請求開頭加一行唯一編號，讓 Ollama 完整處理系統提示詞，所以每一組都量得到提示處理速度。 | 每組 100，共 700 |

每組都有：`*-raw.csv`（逐次紀錄）、`*-summary.csv`（每組摘要）、`*-latency.svg`（耗時拆解）、`*-speed.svg`（tokens/s）、`*-memory.svg`（記憶體用量對照最大容量，標出取樣次數與最小／平均／峰值）與 `*-report.md`（摘要表與圖）。

## 主要結果

### 實際使用（Agent 呼叫，沿用快取）

| Agent | 筆數 | 平均等待 | p50 | p95 | 提示處理 | 生成 | 生成速度 | 快取命中 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 英文加退選意圖 | 100 | 561 ms | 556 ms | 596 ms | 16 ms | 404 ms | 101.9 tok/s | 99% |
| 中文查詢計畫 | 100 | 1,112 ms | 986 ms | 2,115 ms | 32 ms | 929 ms | 87.8 tok/s | 89% |

### 基準測試（每次完整處理提示詞）

| 組別 | 筆數 | 平均等待 | p95 | 提示處理 | 提示處理速度 | 生成速度 |
|---|---:|---:|---:|---:|---:|---:|
| 英文三題 | 各 100 | 704–758 ms | 768–854 ms | 157–192 ms | 4,427–5,388 tok/s | 99.6–100.1 tok/s |
| 中文三題 | 各 100 | 1,188–1,938 ms | 1,281–2,545 ms | 約 230 ms | 約 5,200 tok/s | 79.0–87.6 tok/s |
| 冷啟動（含載入模型） | 100 | 4,261 ms | 4,789 ms | 399 ms | 2,175.7 tok/s | 94.3 tok/s |

- **快取省下約 0.2 秒**：實際使用時系統提示詞幾乎都命中 KV 快取（英文 99%、中文 89%），提示處理只要 16–32 ms；每次完整處理約 860 個英文 token、1,220 個中文 token，需 157–231 ms。所以英文意圖從 704–758 ms 降到 561 ms。
- **提示處理速度約每秒 4,400–5,400 個 token**；冷啟動後的第一次只有約 2,200 tok/s，因為模型剛載入 GPU。
- **時間主要花在生成**：英文意圖固定輸出 41 個 token（約 0.4 秒）；中文查詢計畫輸出 58–185 個 token，0.8–1.5 秒。生成速度英文約 100 tok/s、中文 79–88 tok/s。
- **研究推薦耗時較長的原因**：基準測試在開頭多加一行編號，讓「我的研究方向是大語言模型，請推薦三門課」這題有 60% 的回答變長（185 個 token；未加時為 67 個），所以該組平均 1,938 ms。其他題目輸出長度幾乎不變，速度（tok/s）也不受影響。
- **冷啟動**：模型不在記憶體時，100 次平均載入 3,385 ms、總等待 4,261 ms（p95 4,789 ms）。API 請求帶 `keep_alive: 30m`，閒置 30 分鐘內不會卸載。
- **記憶體**：基準測試 700 次、實際使用 200 次取樣全部相同：模型 2,442 MB，全部在 GPU VRAM（8 GB 的 30%），系統 RAM 0 MB（16 GB 的 0%）。這是模型載入時依 context 4096 配置好的權重與 KV 快取，不隨單次問題變動。VM 上 API 程序常駐 113–117 MB（平均 116.6 MB，VM 3,863 MB 的 3%）；此次未預先載入 Whisper，正式部署預先載入時約多 450 MB。
- **網路與排程**：等待時間減去載入、提示處理、生成三段後，約 106–137 ms，包含 Ollama 排程、VM 到 Windows 主機的往返與 JSON 解析。

### 實際使用

![Agent 推論耗時拆解](llm-agent-calls-latency.svg)

![Agent 推論速度與快取命中率](llm-agent-calls-speed.svg)

![Agent 記憶體用量與容量](llm-agent-calls-memory.svg)

實際使用時英文助理每次都命中快取，只處理十幾個新 token，算不出有意義的提示處理速度，所以第二張改畫快取命中率；完整提示處理速度請看基準測試。

### 基準測試

![基準測試耗時拆解](llm-benchmark-latency.svg)

![基準測試推論速度](llm-benchmark-speed.svg)

![基準測試記憶體用量與容量](llm-benchmark-memory.svg)

## 重新產生

部署環境（Docker Compose）：

```bash
sudo docker compose exec api python -m app.cli.llm_perf export --days 30 --out /tmp/llm-perf
sudo docker compose exec api python -m app.cli.llm_perf benchmark --runs 100 --cold 100 --out /tmp/llm-perf
sudo docker compose cp api:/tmp/llm-perf/. docs/perf/
```

記憶體圖的最大容量來自 `.env` 的 `LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`（本例 8192、16384），或指令參數 `--host-vram-mb`、`--host-ram-mb`。基準測試 700 次約 20 分鐘，其中 100 次冷啟動會反覆卸載模型，期間學生提問也會多等數秒，請在離峰時執行。`--cache reuse` 可改量沿用快取的情況。管理頁「教務管理 → LLM 推論效能」可隨時查看實際使用的統計並下載 CSV。
