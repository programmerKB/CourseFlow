# Agent LLM 推論效能統計

學生實際使用選課助理時，Agent 呼叫本機模型的紀錄（最近 1 天，2026-12-02 至 2026-12-02）。不含學生訊息與身分。

- 產生時間：2026-12-02T21:36:17+08:00
- 模型：llama3.2:3b，context 4096
- 模型伺服器：ollama
- 量測端：Python 3.12.3，Linux x86_64
- 呼叫次數：200（成功 200、失敗 0）

## 每組摘要

| 組別 | 次數 | 成功 | 冷啟動 | 平均等待 ms | p50 ms | p95 ms | 載入 ms | 提示處理 ms | 生成 ms | 提示 tokens | 快取命中 | 輸出 tokens | 生成 tok/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 英文加退選意圖 | 100 | 100 | 0 | 561 | 556 | 596 | 27 | 16 | 404 | 857 | 99% | 41 | 101.9 |
| 中文查詢計畫 | 100 | 100 | 0 | 1,112 | 986 | 2,115 | 27 | 32 | 929 | 1,206 | 89% | 83 | 87.8 |

## 記憶體

每次推論成功後取樣一次 Ollama /api/ps。模型主機容量（LLM_HOST_VRAM_MB／LLM_HOST_RAM_MB 設定值）：GPU VRAM 8,192 MB、系統 RAM 16,384 MB；API 主機 RAM 3,863 MB（/proc/meminfo）。

| 項目 | 取樣次數 | 最小 MB | 平均 MB | 峰值 MB | 最大容量 MB | 峰值占容量 |
|---|---:|---:|---:|---:|---:|---:|
| 模型總佔用（/api/ps size） | 200 | 2,442.4 | 2,442.4 | 2,442.4 | — | — |
| 其中 GPU VRAM（size_vram） | 200 | 2,442.4 | 2,442.4 | 2,442.4 | 8,192 | 30% |
| 其中系統 RAM（size − size_vram） | 200 | 0.0 | 0.0 | 0.0 | 16,384 | 0% |
| API 程序常駐記憶體（VmRSS） | 200 | 113.1 | 116.6 | 117.0 | 3,863 | 3% |

## 長條圖

![平均耗時拆解](llm-agent-calls-latency.svg)

![推論速度](llm-agent-calls-speed.svg)

![記憶體用量](llm-agent-calls-memory.svg)

## 欄位說明

- **平均等待 ms**：API 送出請求到收到完整回覆的時間（含網路與 JSON 解析），p50/p95 為中位數與第 95 百分位。
- **載入 / 提示處理 / 生成**：Ollama 回報的 load_duration、prompt_eval_duration、eval_duration。載入超過 500 ms 的呼叫計為冷啟動。其他 = 平均等待減去三個階段（網路、排程與 JSON）。
- **快取命中**：prompt_eval_cached_count ÷ prompt_eval_count。系統提示詞相同時，Ollama 重用 KV 快取，只運算新的 token。
- **提示 tok/s**：完整處理提示詞（實際運算 ≥ 64 個 token）的呼叫，總運算 token ÷ 總 prompt_eval_duration。命中快取時只運算幾個新 token，固定開銷會讓速率失真，不列入；實際使用的紀錄若有組別每次都命中快取，表格不列此欄，速度圖第二張改畫快取命中率，完整處理速度請看基準測試（預設 --cache miss，每次都完整處理）。**生成 tok/s**：eval_count ÷ eval_duration 的平均。
- **冷啟動**：模型不在記憶體、需從磁碟載入的呼叫另成一組，不計入其他組的平均。
- **記憶體**：Ollama 只回報模型本身（權重與 KV 快取）的佔用，不含 Ollama 程序其他開銷；size_vram 等於 size 時模型完全在 GPU，系統 RAM 部分為 0。
- 原始資料：[llm-agent-calls-raw.csv](llm-agent-calls-raw.csv)；摘要：[llm-agent-calls-summary.csv](llm-agent-calls-summary.csv)。
