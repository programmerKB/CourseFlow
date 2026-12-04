# CourseFlow v3.3.0 驗收

驗收日為 2026-12-05（臺北時間）。本版只重整程式結構，不新增、刪除或修改任何功能；需求、教師規格與既有功能沿用 [v3.2.0 驗證報告](verification-v3.2.0.md)。驗收使用本機 PostgreSQL 16 的隔離資料庫（名稱以 `_test` 結尾），並以重整前的 v3.2.0 程式（`40c027d`）為對照，在同一環境各跑一次後比對。

## 結構變更

| 範圍 | 變更 |
|---|---|
| 後端 | `backend/app/` 原本 35 個模組都在同一層，改依功能分為 `api/`（HTTP 路由）、`core/`（設定、資料庫、資料模型、登入、錯誤、共用輸入型別）、`services/`（registration、admin、instructor、gmail）、`assistant/`（中文助理、英文 Agent、中文指令、語音、推薦、研究路徑）、`llm/`（Llama 用戶端、推論效能統計、SVG 圖表）與 `data/`（三校課庫、研究路徑）。根目錄只留可直接執行的入口：`main.py`、`worker.py`、`seed.py`、`configure_initial.py`、`manage.py`、`verify_llama.py`、`verify_assistant.py`、`llm_perf.py` 與 `bfcl/`。 |
| API 路由 | 原本 547 行的 `main.py` 拆成 `api/health.py`、`auth.py`、`catalog.py`、`student.py`、`admin.py`、`chat.py`、`instructor.py`，中介層與錯誤處理在 `api/middleware.py`。`main.py` 只建立應用程式並依原順序掛上路由。`chat.py` 仍在請求時才載入 LangGraph。 |
| 前端 | 原本 2,549 行的 `App.tsx` 拆成 `components/`（`Sidebar`、`Topbar`、`LoginDialog`、`SectionDialog`、`ConfirmDialog` 與共用的 `Badge`、`State`、`Modal`、`Meetings`）和 `pages/`（課程查詢、我的選課、課表、規則、我的授課、`chat/`、`admin/`）。`App.tsx` 保留共用狀態、資料載入與選課動作。JSX 依原檔行號原文搬移，props 沿用原變數名稱。 |
| 其他 | 模組改用 `git mv` 搬移並保留歷史；被搬移的模組除 import 外沒有任何程式行變更。`UUIDStr`、`StrictModel` 由 `admin.py` 移到 `core/schemas.py`。前端 `Teaching`、`Admin` 元件改名為 `TeachingPage`、`AdminPage`。版本號更新為 3.3.0（FastAPI、`package.json`）。 |

## 相容性檢查

| 項目 | 結果 |
|---|---|
| OpenAPI 文件 | 與 v3.2.0 序列化後逐字相同（含路徑、Schema 與順序），只有 `info.version` 改為 `3.3.0`。 |
| 路由表 | 47 條路由的順序、名稱、方法、狀態碼、回應模型與相依項相同；中介層、5 個例外處理器與啟動事件相同。 |
| 搬移的函式 | 以語法樹比對原 `main.py` 與 `api/` 的 79 個函式、類別與常數：73 個完全相同；其餘 6 個（中介層與例外處理器）只差在改由 `install()` 註冊，函式本體相同。 |
| 啟動時載入的模組 | `uvicorn app.main:app` 載入的第三方模組完全相同，功能模組一一對應；LangGraph 與助理模組仍延後到第一次對話才載入。 |
| 指令 | `python -m app.seed`、`configure_initial`、`manage`、`verify_llama`、`verify_assistant`、`llm_perf`、`bfcl`、`worker` 的 `--help` 輸出與 v3.2.0 相同；`deploy.sh`、`compose.yaml` 與 `Makefile` 的指令不需修改。 |
| 資料庫 | 沒有新的 migration，仍為 `0007`；Alembic `env.py` 只更新 import 路徑。 |
| 畫面 | 以 Chromium 依序開啟訪客、學生、教師、管理員的所有頁面與對話框，以及 3 則助理對話，共 28 個畫面；渲染出的 HTML（遮蔽時間與識別碼後）與 v3.2.0 逐字相同。CSS 產物雜湊相同。 |

## 測試結果

- **PostgreSQL 與 API** 172 項通過、12 項略過，與 v3.2.0 在同一環境的結果相同，收集到的 184 項測試名稱一致。略過的 12 項是需要 FFmpeg 的音訊整合測試，驗收主機未安裝 FFmpeg；語音端點另由 Playwright 的錄音上傳測試涵蓋。
- **瀏覽器與前端** 18 項 Playwright 全部通過（含語音上傳、英文與中文助理加退選、教師成績、管理員分發與容量）。TypeScript（另以 `--noUnusedLocals` 檢查）與 Vite 建置成功。
- **部署** 15 項腳本測試與 Shell 語法檢查通過。

## 升級

從 v3.2.0 重新部署即可：`sudo ./deploy.sh --skip-seed`（原本使用區網 HTTPS 時加 `--https`）。需要重新建置映像，不要加 `--no-build`；沒有 migration 或 `.env` 變更。
