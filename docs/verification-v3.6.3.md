# CourseFlow v3.6.3 驗收：精簡專案結構

本文件記錄 v3.6.3 相對於 v3.6.2 的變更。本版只整理專案結構與程式碼，**功能、API、資料庫（migration `0007`）與 `.env` 都不變**。v3.6.2 的驗收見 [v3.6.2 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.2/docs/verification-v3.6.2.md)。

## 文件

| 項目 | 變更 |
|---|---|
| `docs/history/` | 刪除 20 個舊版檔案（v1.0.0–v3.6.1 驗收報告、2.0 設計與審查稿、舊的測試輸出與 EXPLAIN 紀錄）。這些檔案都保存在對應版本的 GitHub 標籤中，README 與需求說明書的連結改指向標籤中的原檔 |
| `docs/` | 只留本版驗收報告、[架構](architecture.md)、[效能數據](results/)、[LLM 推論效能](perf/README.md) 與畫面截圖（這些仍由 README 與測試引用） |
| README | 六個版本的詳細變更說明改為一張[版本紀錄](../README.md#版本紀錄)表，每版附 GitHub 標籤中的驗收報告；教師 API 表補上 `pending_count`、`pending_items` |

## 程式

| 檔案 | 變更 |
|---|---|
| `agent/registration_agent.py` | 刪除只轉呼叫的 `meeting_text`（改用 `i18n.meeting_text`）與 `english_error`（改用 `error_payload(..., 'en')`），以及沒有使用的 `parse_command` 匯入 |
| `agent/chat.py` | 助理的課表回覆改用共用的 `i18n.meeting_text`，不再自行組中文時段；中英文輸出與原本逐字相同（另以三組時段比對確認，含沒有上課時間的情況） |
| `agent/i18n.py`、`agent/recommendation.py` | 刪除沒有使用的常數 `LANGUAGES`、`TOPIC_MAP_VERSION` |
| `services/registration.py` | 刪除沒有使用的 `MAX_TERM_CREDITS` 匯入。`baseline_credits`、`within_availability` 仍由 `recommendation.py`、`roadmap.py` 經此模組使用，保留 |
| 測試 | 刪除三個沒有使用的匯入 |

前端以 `tsc --noUnusedLocals --noUnusedParameters` 檢查沒有未使用的變數，`style.css` 的類別都有使用，前端程式不需變更。

## 本機環境清理（不在版本庫中）

| 項目 | 處理 |
|---|---|
| 快取 | 刪除 `__pycache__`、`.pytest_cache`、`frontend/dist`、`frontend/test-results`、`tsconfig.tsbuildinfo`（執行或建置時會自動重建） |
| `.runtime/` | 刪除舊的驗收暫存目錄與日誌（發行檢查、語音、課表信、區網等），由 521 MB 降為 352 MB。保留本機資料庫 `pgdata`、Mailpit 與其信件資料、語音測試用的 FFmpeg |
| 本機 PostgreSQL | 刪除 10 個舊驗收留下的 `*_test` 拋棄式資料庫；`courses` 與測試使用中的資料庫保留 |

正式部署的 Docker volume（資料庫、模型）與 `.env` 都沒有變動。

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 238 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端型別與編譯 | `npx tsc --noEmit`、`npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 24 passed |
| 文件連結 | README、需求說明書、架構與效能文件的本機連結 | 全部有效 |

## 部署

程式行為不變，可在既有部署目錄執行 `sudo ./deploy.sh --skip-seed` 更新版本號；不更新也不影響使用。
