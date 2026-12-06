# CourseFlow v3.4.0 驗收

驗收紀錄始於 2026-12-06（臺北時間）。本版依老師 `Database.pdf` 整理程式入口、目錄及中文註解，命令列工具移至 `python -m app.cli.<名稱>`。第一輪只搬移檔案與加註解，以 v3.3.1 為比對基準證明程式不變。第二輪依程式審查修正教務頁、網址狀態、中英文助理一致性與部署文件，屬行為修正，結果另列於「第二輪」各節。 [程式導讀](../../README.md#程式導讀) · [中英文助理一致性驗收](../../README.md#中英文助理一致性驗收)

## 目錄調整

| v3.3.1 | v3.4.0 | 理由 |
|---|---|---|
| `backend/app/seed.py`、`manage.py`、`configure_initial.py`、`verify_llama.py`、`verify_assistant.py`、`llm_perf.py`、`bfcl/` | `backend/app/cli/` | 後端根目錄只留兩個程式入口：`main.py`（API）與 `worker.py`（寄信） |
| `backend/app/assistant/` | `backend/app/agent/` | 名稱直接對應老師要求的 Agent |
| `backend/app/data/catalog_data.py` | `backend/app/core/catalog_data.py` | 三校課庫是種子與服務共用的固定資料 |
| `backend/app/data/roadmap_data.py` | `backend/app/agent/roadmap_data.py` | 研究路徑資料只有課程助理使用 |
| `backend/app/data/__init__.py` | 移除 | 只有說明文字的空套件 |
| `docs/` 根目錄 22 個檔案 | `docs/images/`、`docs/results/`、`docs/history/` | 根目錄只留 `architecture.md`、`perf/` 與最新驗收報告 |

`docs/` 的新位置：

- `images/`：`desktop.png`、`mobile.png`、`timetable.png`（README 截圖）。
- `results/`：`explain.txt`、`performance.json`、`mailpit-verification.json`。`backend/tests/benchmark.py` 與 `mailpit_smoke.py` 改寫入這裡。
- `history/`：歷次驗收報告（v2、v3.1.0–v3.3.1）、`audit-srs-2.0.md`、`design-srs-2.0.md`、舊版測試與建置紀錄。

指令跟著搬家：`python -m app.seed` 改為 `python -m app.cli.seed`，其他工具（`manage`、`configure_initial`、`verify_llama`、`verify_assistant`、`llm_perf`、`bfcl`）同理。`uvicorn app.main:app` 與 `python -m app.worker` 不變。`deploy.sh`、`Makefile`、`compose.yaml`、`scripts/`、`.env.example`、README、SRS、`docs/architecture.md`、`docs/perf/`、`eval/bfcl/`、程式內的提示文字與管理頁說明都已改用新指令；`docs/history/` 的舊報告保留當時的寫法。

## 註解慣例

| 位置 | 內容 | 例子 |
|---|---|---|
| 檔案開頭 | `【檔案用途】`、`【對應老師需求】`、`【呼叫者】`；需要時加上 `【執行方式】`、`【LangGraph 流程】`、`【安全設計】` | `agent/english_agent.py` |
| 每個函式、類別上一行 | 一句話說明用途；API 路由寫出方法與網址 | `# POST /me/terms/{id}/enrollments：網頁加選` |
| `★` | 全系統最重要的函式 | `evaluate_admission`、`add_enrollment`、`drop_enrollment`、`allocate`、`llama.chat_json`、前端 `api()` 與 `mutate()` |
| 步驟註解 | 關鍵流程逐步編號 | `evaluate_admission` 檢查 1–7、英文 Agent `decide` 把關 1–4、`handle_chat` 分流 ①②③、`App.tsx` 每個 `useEffect` |
| 老師需求編號 | 實作處標出 T-01–T-13 | `MAX_TERM_CREDITS` 上方的「老師需求 T-05」 |
| 測試 | 每個測試檔開頭一行 `【測試內容】` | `backend/tests/test_teacher_spec.py` |

`backend/app/__init__.py` 是後端程式地圖與建議閱讀順序。在編輯器搜尋 `★`、`T-05` 或 `【檔案用途】` 可以快速找到重點。

## 第一輪結構與註解比對

| 檢查 | 方法 | 結果 |
|---|---|---|
| 後端與 v3.3.1 比對 | 每個檔案的 import 換算成搬家後的模組名稱，再比對 Python 語法樹（AST，不含註解） | v3.3.1 的 53 個檔案：44 個完全相同；8 個只差說明文字或版本號；1 個（`data/__init__.py`）移除 |
| 前端與 v3.3.1 比對 | TypeScript 編譯器移除註解後印出程式再比對（`frontend/src`、`frontend/tests`） | 27 個檔案：26 個完全相同；`pages/admin/LlmMetrics.tsx` 只差一行說明中的指令 |
| 測試與腳本與 v3.3.1 比對 | 同後端方法（`backend/tests`、`backend/alembic`、`run_tests.py`、`scripts`） | 19 個完全相同；其餘只差 `from app.cli import …`、報告輸出到 `docs/results/`、部署測試預期的指令名稱與 `gmail-oauth.py` 的提示 |
| 加註解前後 | 加註解前先封存，之後比對 | 71 個 Python 檔 AST 完全相同；21 個前端檔移除註解後完全相同；alembic 8 個檔案（`env.py` 與 7 個 migration）只新增註解行 |

後端只差說明文字的 8 個檔案：`main.py`（版本 `3.3.1` → `3.4.0`）、`api/chat.py`（docstring 的 `assistant/chat.py` → `agent/chat.py`）、`services/gmail.py`（`GMAIL_NOT_CONFIGURED` 提示的指令）、`cli/manage.py`、`cli/verify_llama.py`、`cli/verify_assistant.py`、`cli/llm_perf.py`、`cli/bfcl/__main__.py`（使用說明與錯誤提示的指令）。

## 第一輪測試結果

| 項目 | 指令 | 結果 |
|---|---|---|
| PostgreSQL 與 API | `.venv/bin/python backend/run_tests.py` | 178 通過、12 略過。略過的是音訊整合測試，因驗收主機沒有 FFmpeg；總數 190 與 v3.3.1 相同 |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests -v` | 16 項通過 |
| 前端 | `cd frontend && npm run build` | TypeScript 型別檢查與 Vite 建置成功 |
| 現行文件連結 | 檢查 README、SRS、架構與本版驗證報告的相對連結 | 本機文件、程式與章節連結均可定位。歷史報告中的舊程式與 Gemini 資料固定到對應 Git 版本 |

## 第二輪：審查修正

審查對象為第一輪完成後的工作目錄。API 路徑與 v3.3.1 相同（逐一比對路由），資料庫仍為 migration `0007`。

| 審查問題 | 修正 | 驗證 |
|---|---|---|
| 教務頁翻頁清掉未儲存的時程；通知 API 回 `500` 時整頁變成錯誤畫面 | 時程、班別、通知各用一個查詢，各自顯示載入中、錯誤與重試（`pages/admin/AdminPage.tsx` 的 `useAdminQuery`）；通知面板獨立為 `AdminNotifications.tsx`。時程草稿只在儲存或公開後清除 | Playwright「教務班別分頁保留時程草稿，通知錯誤只影響通知面板」 |
| 網址落後於畫面：關閉班別、切換學期後網址仍是舊值，重新整理回到舊學期並重開舊班別 | 頁面、學期與班別只存在網址，由 `useCourseLocation.ts` 的 `writeLocation()` 統一更新；頂端列、班別詳情與站內連結都經由它 | Playwright「關閉班別和切換學期會更新網址，上一頁與下一頁會還原狀態」；同一測試在 v3.3.1 前端於「關閉班別後網址仍帶 `section`」失敗 |
| 部分課名退選：中文先請學生確認，英文只有一筆符合就直接退選 | 兩邊共用 `agent/chat_enrollment.py` 的 `resolve_choice()`：只有唯一完全符合的班別直接送出，部分符合或多筆時都列出班別讓學生選 | `test_partial_course_names_need_a_choice_in_both_languages`（同一課名中英文都先列出班別，選定後才退選）、Playwright「中文助理在加退選期間退選，部分課名先列出班別再確認」 |
| 部署文件混用版本：首次部署下載 v3.3.1 卻使用 `app.cli.*`；v3.3.0 升級需要種子程式補建教師帳號 | README「首次部署」改在本版目錄執行；「更新既有部署」依來源版本列出指令；本報告「升級」一節同步 | 文件檢查；部署腳本測試 16 項 |
| `registration.py` 範圍過大；`ChatPage` 接收 22 個屬性 | 資格規則移到 `services/admission.py`，學期與班別查詢移到 `services/catalog.py`；對話狀態移到 `pages/chat/useConversation.ts`，`ChatPage` 剩 12 個屬性 | 後端與瀏覽器全部測試 |
| 註解順序與實作不符（網頁加退選寫「先查重送」，實作先鎖學期與學生資料） | 改為「學期和學生學期先加鎖，重送檢查與選課異動在同一個交易內完成」 | 程式碼檢查 |

中英文助理一致性（README「中英文助理一致性驗收」）一併完成：英文查詢、推薦與試排走與中文相同的查詢流程並以英文回覆；回應帶 `language` 欄位，前端依此朗讀。最後檢查另修正三處：

- **語言判斷**：只有縮寫或課號的訊息（例如 `RF`、`CS101`）不再被當成英文句子，沿用中文回答，與 v3.3.1 相同。
- **語音轉寫**：改為自動辨識中英文後，若辨識成其他語言（短句中文偶爾被判成日文、韓文），改以中文重新轉寫。新增 `test_whisper_retries_in_chinese_when_another_language_is_detected`。
- **英文空課表**：未指定星期時回覆 “You have no enrolled courses this term.”，中文為「本學期目前沒有正式選課。」。

配合新流程更新的既有測試：

- `test_pii_redacted_before_model`：提到帳號（如 `student01`）的訊息由本機隱私防護直接回覆，不再送到模型；改為分別驗證「不送模型」與「其他個資送模型前已遮蔽」。
- `test_english_agent_calls_llama_over_http_and_follows_its_output`：唯讀的 “Show my timetable.” 改走共用查詢流程，測試改用加選問句驗證英文 Agent 的測試替身，並確認課表查詢以英文回覆。
- `test_local_whisper_transcription_status_and_traditional_text`：轉寫語言由固定 `zh` 改為自動辨識。
- `test_at45_web_assistant_and_roster_share_the_same_rows`：配合英文空課表的新回覆文字。
- `frontend/tests/ui-state.spec.ts`：LLM 效能面板的模擬回應補齊 API 實際回傳的欄位（原本缺少 `summary` 使頁面無法顯示）。

新增或改寫的程式檔（`admission.py`、`catalog.py`、`useCourseLocation.ts`、`useConversation.ts`、`AdminNotifications.tsx`）已補上【檔案用途】等註解；補註解前後以 AST 與 TypeScript 印出結果比對，程式不變。

## 第二輪測試結果

| 項目 | 指令 | 結果 |
|---|---|---|
| PostgreSQL 與 API | `.venv/bin/python backend/run_tests.py` | 180 通過、12 略過（音訊整合測試，驗收主機沒有 FFmpeg）。比第一輪多 2 項：部分課名中英文一致、語音語言回退 |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests -v` | 16 項通過 |
| 前端 | `cd frontend && npm run build` | TypeScript 型別檢查與 Vite 建置成功 |
| 瀏覽器 | `E2E_BASE_URL=… npm run test:e2e` | 22 項全部通過（原 19 項＋新增 3 項）。在本機以獨立的 `courses_e2e_test` 資料庫、`CHAT_STUB=true` 的 API 與 Vite 執行，種子資料與 README「瀏覽器」一節相同；未經 Docker |

## 老師需求對照（Database.pdf）

| 項目 | 要求 | 主要程式（`backend/app/`、`frontend/src/`） | 驗收測試（`backend/tests/test_teacher_spec.py`） |
|---|---|---|---|
| T-01 | 英文自然語言加選、退選 | `agent/english_agent.py` | `test_at37_english_add_and_drop_with_two_phrasings_each` |
| T-02 | Web 介面加選、退選 | `App.tsx` 的 `mutate()` → `api/student.py` → `services/registration.py` | `test_at39_web_and_english_apply_identical_credit_and_time_rules`、`frontend/tests/e2e.spec.ts` |
| T-03 | 選課完成後經 Gmail API 寄確認信 | `services/registration.py` 的 `queue_registration_confirmation()` → `worker.py` → `services/gmail.py` | `test_at40_one_confirmation_per_successful_operation_and_allocation`、`test_at41_gmail_api_retry_then_sent_with_message_id` |
| T-04 | 不得衝堂，兩入口一致 | `services/admission.py` 的 `evaluate_admission()`（檢查 5） | `test_at39_…` |
| T-05 | 每學期最多 18 學分，兩入口一致 | `services/admission.py` 的 `MAX_TERM_CREDITS`（檢查 6）、`core/models.py` 的 `ck_credit_limit` | `test_at39_…`、`test_database_rejects_personal_limits_above_18_and_lower_limits_still_apply` |
| T-06 | 教師查詢授課班別學生名單 | `services/instructor.py` 的 `roster()` | `test_at42_roster_shows_only_own_sections_and_active_students` |
| T-07 | 教師新增、更新成績 | `services/instructor.py` 的 `set_grade()` | `test_at43_assign_update_validate_and_isolate_grades` |
| T-08 | PostgreSQL | `core/models.py`、`backend/alembic/versions/` | `test_at44_upgrade_from_0005_caps_limits_keeps_ids_and_lists_overloads` |
| T-09 | LangGraph | `agent/english_agent.py`、`agent/chat.py`（`StateGraph`） | `test_at37_…`、`test_at38_…` |
| T-10 | Llama 3.2 3B | `llm/llama.py` 的 `chat_json()` | `test_english_agent_calls_llama_over_http_and_follows_its_output` |
| T-11 | Agent 只經指定工具存取資料庫 | `english_agent.py` 的 `registration_tool`／`read_tool` | `test_at38_questions_negations_others_and_ambiguity_never_write`、`test_at38_model_failures_and_untrusted_output_leave_registration_unchanged` |
| T-12 | 學生、教師權限分開 | `core/auth.py` 的 `current_user()`／`instructor_user()`、`services/instructor.py` 的 `owned_section()` | `test_at42_…`、`test_at43_…` |
| T-13 | Web 與 Agent 共用資料庫 | `services/registration.py` 的 `add_enrollment()`／`drop_enrollment()` | `test_at45_web_assistant_and_roster_share_the_same_rows` |

README 的「教師規格」表格新增「程式位置」欄，內容與上表一致。

## 待補驗

- 以真實 Llama 3.2 3B、真人錄音與 Gmail 實際收件驗證中英文助理一致性；自動測試使用固定意圖與模擬的 Whisper。 [驗收範圍](../../README.md#中英文助理一致性驗收)
- Docker 映像重建，以及在 Compose 環境重跑 Playwright E2E（本次瀏覽器測試在本機執行，未經 Docker）。 [隔離的瀏覽器測試步驟](../../README.md#瀏覽器)
- 沿用 v3.3.1：正式選課確認信的實寄收件（AT-40）、AT-13 Docker 全新冷啟與重啟、真人麥克風錄音。

## 升級

從 v3.3.1 且已補齊示範教師帳號的部署，執行 `sudo ./deploy.sh --skip-seed` 重建映像。從 v3.3.0 或更早升級，執行 `sudo ./deploy.sh` 以補齊教師帳號，同時保留既有資料。原本使用區網 HTTPS 時加上 `--https`。可沿用既有 `.env`，容器內的維運指令使用 `sudo docker compose exec api python -m app.cli.manage …`。 [完整升級步驟](../../README.md#更新既有部署)
