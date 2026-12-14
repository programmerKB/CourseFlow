# 架構與資料完整性

```mermaid
flowchart LR
    React[React + TypeScript] -->|同源 /api/v1| API[FastAPI]
    API --> Auth[Argon2id + 可撤銷 Session]
    API --> Rules[共同選課交易服務]
    API --> Chat[文字與語音對話入口]
    API --> Voice[FFmpeg 及本機 faster-whisper 轉寫]
    Chat --> Command[中文單門加退選指令]
    Chat --> English[英文 LangGraph：understand → decide → 工具]
    Chat --> Graph[共用查詢 LangGraph：intent → read_tools]
    English --> Llama[Llama 3.2 3B]
    English -->|add_course / drop_course| Rules
    English --> Public
    API --> Teaching[教師名單與成績服務]
    Teaching --> PG
    Voice --> Chat
    Command --> Rules
    Graph --> Plan[Llama 3.2 3B 查詢計畫 + 欄位核對]
    Plan --> Llama
    Graph --> Public[唯讀參數化公開查詢]
    Graph --> Preview[研究推薦與試排]
    Graph --> Rules
    Preview --> Public
    Preview --> Rules
    Preview -->|保留草案| PG
    Rules --> PG[(PostgreSQL 16)]
    Public --> Views[公開名錄、時段、名額與主題]
    Views --> PG
    PG --> Outbox[通知 Outbox]
    Worker[獨立通知 Worker] --> Outbox
    Worker -->|交易提交後，所有通知信| Gmail[Gmail API users.messages.send]
    Worker -.->|GMAIL_TRANSPORT=smtp| GmailSMTP[Gmail SMTP 應用程式密碼]
    Worker -.->|SMTP_HOST=mailpit| Mailpit[本機 Mailpit 預覽]
```

## Agent、框架與資料庫的分工

FastAPI 驗證登入身分並提供文字、語音和正式選課入口。選課 Agent 依學生的輸入及本學期狀態查詢、推薦或執行允許的操作。LangGraph 定義中英文加退選和共用查詢的節點與執行順序。Llama 3.2 3B 提供結構化意圖或查詢計畫，後端核對模型輸出與原句後才會呼叫指定工具。

查詢工具受登入身分與公開課庫權限限制。寫入工具呼叫與網頁共用的選課交易，由應用程式檢查資格並讀寫 PostgreSQL。正式加選確認事件在交易中建立，由通知 Worker 於提交後處理。

## 圖中元件對應的程式（v3.6.10）

| 圖中元件 | 程式位置（`backend/app/`） |
|---|---|
| FastAPI、同源檢查 | `main.py`、`api/`（`middleware.py` 同源檢查與錯誤格式） |
| Argon2id + 可撤銷 Session | `core/auth.py` |
| 登入失敗次數限制（帳號＋IP、IP） | `services/login_throttle.py`、`api/auth.py` |
| 共同選課交易服務 | `services/registration.py`（`add_enrollment`、`drop_enrollment`、`allocate`） |
| 共用資格規則與課庫查詢 | `services/admission.py`（`evaluate_admission`）、`services/catalog.py` |
| 對話分流、共用查詢 LangGraph 與欄位核對 | `api/chat.py`、`agent/chat.py` |
| 選課 LangGraph（中英文加退選） | `agent/registration_agent.py` |
| 回覆語言、英文課名／校系／研究路徑名稱 | `agent/i18n.py`、`agent/roadmap_data.py` |
| 完整中文指令的本機規則（不需模型） | `agent/chat_enrollment.py`（`parse_command`） |
| 送給模型前的個資遮蔽（查詢助理與選課 Agent 共用） | `agent/privacy.py`（`redact`） |
| 研究推薦與試排 | `agent/recommendation.py`、`agent/roadmap.py` |
| FFmpeg 及 faster-whisper | `agent/voice.py` |
| Llama 3.2 3B | `llm/llama.py` |
| 教師名單與成績服務 | `services/instructor.py` |
| 教務查看學生選課（唯讀） | `api/admin.py`、`services/admin.py`（`list_students`、`student_timetable`，課表共用 `timetable_snapshot`） |
| 通知 Outbox、Worker、Gmail API | `core/models.py`（`NotificationOutbox`）、`worker.py`、`services/gmail.py`、`services/timetable_mail.py`（課表信與確認信共用的週課表）、`services/mailbox.py`（收件人） |
| 登入通知信（裝置、真實 IP、受信任代理） | `api/auth.py`（登入交易內排入）、`services/login_alert.py` |
| PostgreSQL schema 與約束 | `core/models.py`、`backend/alembic/versions/` |

```mermaid
erDiagram
    USERS ||--o| STUDENTS : owns
    USERS |o--o| INSTRUCTORS : "signs in as"
    ENROLLMENTS ||--o| GRADES : "current score"
    USERS ||--o{ GRADES : grades
    USERS ||--o{ AUTH_SESSIONS : authenticates
    SCHOOLS ||--o{ DEPARTMENTS : includes
    DEPARTMENTS ||--o{ COURSES : catalogs
    DEPARTMENTS ||--o{ INSTRUCTORS : employs
    COURSES ||--o{ SECTIONS : offers
    COURSES ||--o{ COURSE_ALIASES : names
    INSTRUCTORS ||--o{ SECTIONS : teaches
    TERMS ||--o{ SECTIONS : contains
    TERMS ||--|{ REGISTRATION_PERIODS : schedules
    TERMS ||--o{ STUDENT_TERMS : admits
    STUDENTS ||--o{ STUDENT_TERMS : qualifies
    SECTIONS ||--|{ SECTION_MEETINGS : meets
    SECTIONS ||--o{ SECTION_PREREQUISITES : requires
    STUDENTS ||--o{ COURSE_COMPLETIONS : passed
    STUDENT_TERMS ||--o{ APPLICATIONS : applies
    STUDENT_TERMS ||--o{ ENROLLMENTS : enrolls
    SECTIONS ||--o{ APPLICATIONS : receives
    SECTIONS ||--o{ ENROLLMENTS : holds
    TERMS ||--o| ALLOCATION_RUNS : publishes
    ALLOCATION_RUNS ||--o{ APPLICATIONS : decides
    STUDENT_TERMS ||--o{ IDEMPOTENCY_KEYS : deduplicates
    TERMS ||--o{ AUDIT_EVENTS : records
    USERS ||--o{ NOTIFICATION_OUTBOX : receives
    COURSES ||--o{ COURSE_TOPICS : tagged
    TOPICS ||--o{ COURSE_TOPICS : classifies
    STUDENT_TERMS ||--o{ SELECTION_PLANS : owns
    SELECTION_PLANS ||--|{ SELECTION_PLAN_ITEMS : contains
    SECTIONS ||--o{ SELECTION_PLAN_ITEMS : proposed
```

## 交易邊界

學生寫入依 `terms FOR SHARE → student_terms FOR UPDATE → sections FOR UPDATE` 鎖定。取得鎖後讀 `clock_timestamp()`，再以新的查詢檢查人數與課表。管理寫入先取得學期 `FOR UPDATE`，與該學期進行中的選課互斥。全部交易使用 PostgreSQL READ COMMITTED。

加退選成功時，選課、稽核與成功回應的冪等鍵一起提交。相同學生學期的相同鍵與指紋會返回原回應，即使操作期限已過。異指紋回 409。業務拒絕不留下上述異動。

批次確認先鎖學期與學生學期，再鎖本人草案，最後依 UUID 升序鎖住所有送出的班別。班別的檢核及結果採草案順序。初選計入原有效課表、待分發與本批已通過班別，並以鎖後的待分發人數檢查初選登記人數上限（`floor(名額 × terms.initial_application_ratio)`，migration `0011`；單筆登記同樣在鎖定班別後計數）。即時加選以鎖後名額為準。全部通過時一次提交選課、稽核、冪等回應及草案狀態。

寄送課表沿用學期與學生學期的鎖定順序。寄送請求會將取出的正式選課與待分發班別存為 Outbox 快照，並提交冪等回應。Worker 把快照排成 HTML 週課表（`services/timetable_mail.py` 的 `timetable_email_html`），連同純文字版本以 `multipart/alternative` 寄出。選課確認信共用同一份週課表排版：正式加選交易在寫入選課後擷取 `timetable_snapshot`，連同學生姓名與學號存入 `REGISTRATION_CONFIRMATION` 的 payload，`gmail.build_confirmation` 以 `week_grid_html` 標示本次課程。分發公布另建立每位學生的結果摘要。

分發將全部 PENDING 登記以 `SHA-256(v1|seed|student_id|section_id)` 小寫十六進位摘要排序，同摘要再依學生與班別 UUID 字串排序。逐筆使用與加選相同的錄取規則，單一交易公布全部結果；同學期唯一分發批次支援重送。

## Schema 與權限

`0001_schema.sql` 是固定的初版 DDL 快照，由 Alembic 套用。複合 FK 保證登記和選課的學生資格、學期、課程與班別一致；partial unique indexes 保證每課最多一個 PENDING 登記及一個 ENROLLED 選課。所有歷史關聯以 RESTRICT 保護。

`0002_recommendation.py` 增加主題、課程標籤、本人草案與試排項目，擴充已提交成功回應以支援 `200`。草案的學生學期、班別與課程以複合外鍵對應，同一草案中每課僅可有一班。

`0003_university_catalog.py` 將既有系所連到臺科大示範資料，系所代碼改為校內唯一。課程增加來源類型及官方連結，課程別名以正規化名稱索引。公開名錄 View 提供校系及來源，別名原表由應用帳號查詢。

`0004_main_term_catalog.py` 將舊展示學期缺少的班別補入 115-1，保留原班別的時段、教師、名額和先修條件。舊展示及歷史學期以 `archived_at` 歸檔，原有選課與先修紀錄繼續參照原學期。

`course_migrator` 負責 DDL。`course_app` 負責應用資料讀寫。`course_public` 只能查公開 View，包含 `v_public_section_topics`，無主題原表或草案權限。公開 View 限已公開學期，人數先以班別彙總，星期篩選使用 `EXISTS` 保持每班一列。

## 助理與通知

共用查詢計畫與英文加退選意圖使用同一個本機 Llama 3.2 3B 端點。模型輸入使用去識別化問題與公開研究方向名稱。後端逐欄核對回傳計畫中的系所、學校、星期、門數與時段，並檢查工具名稱。LangGraph 將核對過的計畫交給固定工具。呼叫模型時，回應與日誌附模型伺服器回報的 token 數與耗時。公開 SQL 採參數綁定、列舉排序、最多 20 筆與 2 秒 statement timeout。推薦以直接主題、關聯主題、文字命中分別計 6、3、1 分。試排由後端逐班依規則選取。草案最多五班，於建立後 15 分鐘或窗口截止時失效。學生經共用確認 API 送出，才會提交選課。

明確單門加選指令由後端解析。指令須指定課名、課號或別名，並在選定學期辨識唯一班別或由學生明確選擇。操作來源以 `CHAT_TEXT` 或 `CHAT_VOICE` 記於選課稽核。相同學生學期的原請求可以用原鍵重送，成功回應與選課一起提交。文字與音訊以 SHA-256 納入指紋。

語音端點收取通過大小、時長和格式驗證的錄音，先轉為 16 kHz 單聲道 WAV，再於 API 程序內以 faster-whisper（預設 base 模型、int8、VAD 過濾）逐字轉寫，錄音不離開伺服器。提示詞帶入選課常用語，輸出再以 OpenCC 轉成臺灣繁體；平均信心過低、重複或重述提示詞時視為不清楚，不送出指令。辨識結果走和文字相同的指令流程。MP4 解碼使用 FFmpeg 暫存，支援讀取位於音訊資料後方的索引。成功重送紀錄保留標準化指令及班別結果。[FFmpeg 暫存協定](https://ffmpeg.org/ffmpeg-protocols.html#cache)

研究路徑由 `roadmap_data.py` 提供固定的科目對應及專題評估內容。後端依公開的班別與登入者的通過紀錄填入開課、先修和進度狀態。學生要求試排時才建立研究路徑草案。

Worker 以 SKIP LOCKED 領取、60 秒租約與 UUID claim token 防止舊工作回寫。所有通知信（選課確認、課表、分發結果）都在資料庫交易外寄出：預設經 Gmail API 並保存 Gmail 訊息 ID；`GMAIL_TRANSPORT=smtp` 時改經 Gmail SMTP（STARTTLS 與應用程式密碼，訊息 ID 以 `smtp:` 開頭），都存回 `provider_message_id`。連線類錯誤間隔 1、5 分鐘，最多三次；帳密或設定錯誤直接記為失敗，修正後以 `manage retry-failed` 重新排入。伺服器回應遺失仍可能重複投遞，資料庫事件不會重複建立。登入成功時在登入交易寫入 `LOGIN_ALERT`（`term_id` 為空，`event_key` 含 Session 雜湊，每個 Session 一封）；IP 取自受信任代理（`LOGIN_ALERT_TRUSTED_PROXIES`，Docker 為 `frontend`、`https` 兩個 Nginx 容器）傳來的 `X-Real-IP`，其他來源一律用連線位址。收件信箱是 `@example.test` 等測試保留網域時（寄出只會退信），`services/mailbox.py` 改寄展示信箱（`DEMO_INBOX`，空白時為寄件人，Gmail 用 `+帳號` 別名）；沒有展示信箱時直接記為 `RECIPIENT_UNDELIVERABLE`；寄到本機 Mailpit 時照原址寄送。

## 教師規格（0006 與 3.1.0）

`0006_instructor_grades_gmail.py` 接在 `0005` 之後：角色加入 `INSTRUCTOR`；`instructors.user_id` 是可空且唯一的 FK，未啟用登入的教師仍可授課；`grades(enrollment_id PK/FK, score numeric(5,2) CHECK 0–100, graded_by_user_id, created_at, updated_at)` 每筆修課只保留一筆目前成績；`notification_outbox.provider_message_id` 保存 Gmail 訊息 ID；`student_terms.credit_limit` 改為 `CHECK (credit_limit BETWEEN 0 AND 18)`。升級前大於 18 的上限先寫入 `CREDIT_LIMIT_CAPPED` 稽核再改為 18；既有選課已超限者由 `v_credit_limit_overloads` 列出。`ix_sections_instructor_term(instructor_id, term_id)` 支援教師班別查詢。

錄取規則第 5 條以 `min(student_terms.credit_limit, 18)` 計算，網頁、英文與中文助理、批次確認及分發共用同一個 `evaluate_admission`。正式加選（單筆、批次確認或分發錄取）在同一交易建立 `REGISTRATION_CONFIRMATION` Outbox 事件；`event_key` 由學生、學期與本次操作（稽核事件 ID、草案 ID 或分發批次 ID）組成。退選、待分發登記與失敗請求不建立確認信。

英文流程只在模型意圖為加選或退選、學生原句是明確的第一人稱要求，且沒有否定、條件、引述、第二門課或他人時才寫入。模型給的課號必須出現在原句；班別由後端比對課號、課名與 `course_aliases`（含英文別名），退選只比對本人正式選課。寫入在一個交易內依 `terms FOR SHARE → student_terms FOR UPDATE → sections FOR UPDATE` 執行，並與冪等回應一起提交。模型呼叫在交易之外，逾時、錯誤或輸出不符 schema 時回 503，資料不變。

每位教師都可列出學期所有班別並查看任一班的名單（v3.6.0 起），初選登記待分發的學生另列（v3.6.1 起），授課教師也可先為他們登錄成績（`application_grades`，migration `0008`）；分發錄取時在分發交易內把成績移到新的選課（`grades`，稽核 `GRADE_CARRIED_OVER`），分發持有學期的排他鎖，與待分發成績寫入（學期 FOR SHARE → `applications` FOR UPDATE）互斥。成績寫入只限授課教師，否則回 `403 NOT_SECTION_INSTRUCTOR`。成績寫入依 `terms FOR SHARE → sections FOR SHARE（核對授課教師）→ enrollments FOR UPDATE → grades FOR UPDATE` 鎖定，與退選在選課列上互斥。修改前後分數、課號與教師寫入 `audit_events`。重新加選同班沿用原 `enrollment_id`，原成績保留。

Gmail Worker 以 refresh token 換取 `gmail.send` access token，傳送 base64url RFC 2822 訊息。逾時、429 與 5xx 依原規則重試；未設定、授權失敗或權限不足直接記為 `FAILED`。錯誤欄只存固定代碼。

## LLM 推論效能統計（0007 與 3.2.0）

`0007_llm_inference_metrics.py` 建立 `llm_inference_metrics(id, occurred_at, purpose, model, api_style, status, client_ms, total_ms, load_ms, prompt_eval_ms, eval_ms, prompt_tokens, cached_prompt_tokens, output_tokens, prompt_tps, output_tps, model_bytes, vram_bytes, context_length, api_rss_bytes)`，以 `ix_llm_metrics_occurred(occurred_at)` 支援依期間查詢。`purpose` 為 `english_intent` 或 `course_plan`，`status` 為 `OK` 或固定的 `LLAMA_*` 原因碼。檢查約束限制 `purpose` 格式、數值非負及 `vram_bytes ≤ model_bytes`。表中沒有學生訊息、回覆、使用者或請求識別碼。`course_app` 只有 `SELECT, INSERT`，`course_public` 無權限。

`llama.chat_json(..., purpose=...)` 在模型回覆後取出 Ollama 的 `load_duration`、`prompt_eval_duration`、`eval_duration`、`prompt_eval_count`、`prompt_eval_cached_count`、`eval_count`，加上 API 實際等待時間。提示處理速度只以實際運算的 token（扣除 KV 快取）計算。成功時再查一次 `/api/ps`（2 秒逾時）取模型總佔用與 `size_vram`，兩者相減為系統 RAM；連同 API 程序的 VmRSS 以獨立交易寫入。查詢或寫入失敗只記錄錯誤類別，不影響學生的回覆，也不在選課交易內。`LLM_METRICS_ENABLED=false` 停止記錄。

`llm_metrics.summarize` 依 Agent 分組計算平均、p50、p95、各階段耗時、快取命中率與 tokens/s；載入超過 500 ms 的呼叫另成「冷啟動」組。`memory_overview` 統計每項記憶體的取樣次數與最小、平均、峰值，容量取自 `LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`（Ollama 不回報硬體）與 `/proc/meminfo`。管理 API `GET /admin/llm-metrics`、`/admin/llm-metrics/export.csv`、`/admin/llm-metrics/charts/{latency|speed|memory}.svg` 共用這些函式；`perf_charts.py` 不依賴繪圖套件產生 SVG。`python -m app.cli.llm_perf` 以同一套函式輸出 CSV、長條圖與 Markdown 報告。
