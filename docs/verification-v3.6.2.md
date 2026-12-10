# CourseFlow v3.6.2 驗收：課表信改為週課表表格

本文件記錄 v3.6.2 相對於 v3.6.1 的變更。資料庫仍為 migration `0007`，`.env` 不需修改。v3.6.1 的修正與驗證見 [v3.6.1 驗證報告](history/verification-v3.6.1.md)。

## 變更

| 項目 | 行為 | 程式 |
|---|---|---|
| 課表信版面 | 「寄送課表」的信原本是條列文字，改為和網頁「我的課表」相同的週課表：星期一到星期日七欄，同一天依開始時間排序，每張卡片顯示時段、課名、教室；正式選課紫色、初選待分發黃色並標示「待分發」，沒有課的那天顯示「尚無課程」 | `worker.py`（`timetable_email_html`） |
| 課程清單 | 週課表下方列出每門課的課號、課名、班別、學分與狀態；尚未安排上課時間的課在此標示 | `worker.py` |
| 相容性 | 信件以 `multipart/alternative` 寄出：HTML 週課表加上原本的純文字版本。版面只用表格與行內樣式，Gmail 等信件軟體不支援 CSS grid 與外部樣式表 | `worker.py`（`build_notice`） |
| 文字轉義 | 課名、教室等內容一律經 HTML 轉義，不會被當成標記解讀 | `worker.py` |
| 沒有教室的時段 | 教室為空字串時，網頁課表與課表信只顯示「待分發」，不再出現多餘的「 · 」 | `worker.py`、`TimetablePage.tsx` |

選課確認信、初選登記回條與分發結果信維持原本的純文字格式。

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 238 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端編譯 | `cd frontend && npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 24 passed |

新增的測試：

| 檔案 | 內容 |
|---|---|
| `test_email_delivery.py` | 課表信為 `multipart/alternative`，純文字版本保留；HTML 依星期一到星期日排列，同一天依時間排序，待分發標示正確；沒有上課時間的課列在清單；課名中的 HTML 已轉義；沒有教室的時段不留分隔符；連結含學期；轉成位元組（Gmail API 寄送方式）後兩個版本都在 |

另以瀏覽器開啟產生的信件 HTML，確認版面與網頁「我的課表」一致。

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`，寄信的 Worker 會一起重建。已在佇列中、尚未寄出的課表信會以新版面寄出（快照欄位不變）。
