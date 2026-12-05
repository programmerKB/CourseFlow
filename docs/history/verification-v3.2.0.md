# CourseFlow v3.2.0 驗收

驗收日為 2026-12-02（臺北時間）。本版在 v3.1.0 之上新增 LLM 推論效能統計（[需求說明書 4.4](../../Course_Registration_SRS.md) FR-31、AT-48），教師規格與既有功能沿用 [v3.1.0 驗證報告](verification-v3.1.0.md)。驗收使用本機 PostgreSQL 16 的隔離資料庫（`courses_test`、`courses_e2e_test` 與效能量測用的 `courses_perf_test`）、FastAPI、Vite 與 Chromium；效能數據以 VM 經 `LLAMA_BASE_URL=http://192.168.169.1:11434` 連到 Windows 主機的 Ollama 0.40.18（`llama3.2:3b`，Q4_K_M）實測。

## 新增功能與檢查結果

| 項目 | 實作與檢查結果 |
|---|---|
| 推論紀錄 | `llama.chat_json(..., purpose=...)` 在英文意圖（`english_intent`）與中文查詢計畫（`course_plan`）每次呼叫後寫入 `llm_inference_metrics`：Ollama 的 `load_duration`、`prompt_eval_duration`、`eval_duration`、`prompt_eval_count`、`prompt_eval_cached_count`、`eval_count`，API 實際等待時間，以及 `/api/ps` 的模型總佔用與 `size_vram`。失敗的呼叫記原因碼（例如 `LLAMA_TIMEOUT`），且不再多送 `/api/ps`。表中沒有訊息、回覆或使用者欄位；以含特殊字詞的訊息測試，資料列與 CSV 都找不到該字詞。 |
| 提示處理速度 | 以實際運算的 token（扣除 KV 快取）計算；只有運算 64 個以上 token 的呼叫列入，避免快取命中時只算十幾個 token 而失真。實際使用紀錄若有組別每次都命中快取，表格不列此欄、速度圖改畫快取命中率。 |
| 不影響回覆 | `LLM_METRICS_ENABLED=false` 時不寫入；寫入函式拋出例外、`/api/ps` 回 404 或連不到時，學生仍取得正常回覆。超出欄位範圍的數值（例如耗時接近 0 算出的巨大 tok/s）留空，其餘欄位照常寫入。 |
| 權限 | `course_app` 只有 `SELECT, INSERT`，`UPDATE` 被拒；`course_public` 無權限。管理 API 以學生身分呼叫回 `403`，`days=0` 與未知圖名回 `422`。 |
| 管理頁 | 「教務管理 → LLM 推論效能」顯示推論次數、VRAM／系統 RAM／API 程序記憶體對照最大容量與取樣統計、各 Agent 摘要、三張長條圖、最近 20 次與 CSV 下載（UTF-8 BOM，Excel 可直接開啟）。CSV 文字欄位開頭為 `=`、`+`、`-`、`@` 時加上 `'`，避免被當成公式。所選期間沒有資料時仍顯示已設定的容量。1280 與 390 寬度皆無水平溢出、無前端錯誤。 |
| 報表工具 | `python -m app.llm_perf export` 匯出實際使用紀錄，`benchmark` 以兩個 Agent 的系統提示詞與 JSON 結構跑 6 題；`--runs 1–500`、`--cold 0–200`、`--cache miss｜reuse`、`--host-vram-mb`、`--host-ram-mb`，超出範圍時只顯示簡短錯誤。`--cache miss`（預設）在提示詞開頭加一行唯一編號，實測快取只剩聊天範本開頭的 15–17 個 token，其餘約 848 個重新處理。 |
| 長條圖 | 不依賴繪圖套件產生 SVG：耗時拆解（暖機與冷啟動分開比例尺）、生成速度與提示處理速度或快取命中率（分開兩張，不共用座標軸）、記憶體容量條。配色以 dataviz 驗證工具檢查（亮度、彩度、色盲區分皆通過；較淺的顏色以數值標籤與 CSV 補足）。每張圖都以 Chromium 實際渲染檢查標籤重疊與裁切。 |
| 資料庫 | migration `0007` 可降回 `0006` 再升回。期間查詢以 `ix_llm_metrics_occurred` 反向掃描，900 筆執行 0.36 ms，見 [explain-v3.2.0.txt](explain-v3.2.0.txt)。 |

## 實測（2026-12-02，每組 100 筆）

完整數據、CSV 與長條圖見 [docs/perf/](../perf/README.md)。

**實際使用**：以 `student01` 對選課助理輪流提問，英文與中文各 100 次（開始前先暖機，不含冷啟動），200 次全部成功。

| Agent | 平均等待 | p95 | 提示處理 | 生成 | 生成速度 | 快取命中 |
|---|---:|---:|---:|---:|---:|---:|
| 英文加退選意圖 | 561 ms | 596 ms | 16 ms | 404 ms | 101.9 tok/s | 99% |
| 中文查詢計畫 | 1,112 ms | 2,115 ms | 32 ms | 929 ms | 87.8 tok/s | 89% |

**基準測試**：`llm_perf benchmark --runs 100 --cold 100`，6 題各 100 次加冷啟動 100 次，700 次全部成功。每次完整處理提示詞，英文三題平均 704–758 ms，中文三題 1,188–1,938 ms，提示處理約 4,400–5,400 tok/s；冷啟動平均 4,261 ms（載入 3,385 ms，p95 4,789 ms）。開頭加的編號讓「研究推薦」一題有 60% 的回答由 67 個變成 185 個 token，該組耗時因此較長，報告已註明。

**記憶體**：900 次取樣全部相同，模型 2,442 MB 全在 GPU VRAM（8 GB 的 30%），系統 RAM 0 MB（16 GB）；VM 上 API 程序 113–117 MB（VM 3,863 MB 的 3%）。8 GB／16 GB 為使用者提供的標稱值，Ollama 不回報硬體容量。

## 測試結果

- **PostgreSQL 與 API** 176 項全部通過，無略過。新增 `test_llm_metrics.py` 11 項：Ollama 計時與速度換算、英文與中文 Agent 的紀錄與隱私、失敗原因碼、停用與記錄失敗、分組與冷啟動、記憶體取樣與容量、長條圖結構、管理 API 與 CSV、基準測試與匯出、欄位範圍與 CSV 公式、命令列參數。既有 165 項未修改即通過。
- **瀏覽器與前端** 18 項 Playwright 通過；管理員測試新增「LLM 推論效能」面板、期間切換與 CSV 下載檢查。TypeScript 與 Vite 建置成功。
- **部署** 15 項腳本測試與 Shell 語法檢查通過；`compose.yaml` 與 `.env.example` 新增 `LLM_METRICS_ENABLED`、`LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`。

## 升級

從 v3.1.0 重新部署（`sudo ./deploy.sh --skip-seed`，需重新建置映像）後，migration `0007` 自動建立紀錄表。要在記憶體圖畫出模型主機容量，於 `.env` 設定 `LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`（MB）。
