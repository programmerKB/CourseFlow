# CourseFlow 大學選課與課程推薦系統

**版本 3.6.10**。CourseFlow 提供公開查課、初選登記、分發、週課表與教務管理。學生可在網頁或用中英文對話加選、退選與取消初選登記（LangGraph + Llama 3.2 3B），每學期最多 18 學分且不得衝堂，管理員可設定每班初選登記人數上限，正式選課後以 Gmail API 寄出附姓名、學號、學分與週課表的確認信。每位授課教師都可查詢學期內所有課程的修課名單，並為自己授課的班登錄成績（初選待分發的學生也可先登錄）；管理員可直接查看每位學生的選課；每次成功登入都會寄登入通知信（裝置、IP 與時間）。學生也可用中文文字或語音查課，依 16 種研究方向試排並確認選課。所有語言模型與語音辨識都在本機執行：文字問答用 Llama 3.2 3B，語音用 faster-whisper，不使用雲端模型；每次 Agent 推論的耗時、速度與 RAM/VRAM 用量會自動統計。115-1 課庫涵蓋臺大、臺師大與臺科大電資參考課程。

介面使用繁體中文，時間以臺北時間顯示。示範班別的時間、容量、學分及教師均為虛構資料。系統使用 React、FastAPI、PostgreSQL、LangGraph、Llama 3.2 3B、faster-whisper、Gmail API 與 Docker Compose。 [需求說明書](Course_Registration_SRS.md)

[首次部署](#首次部署) · [程式導讀](#程式導讀) · [教師規格](#教師規格srs-40) · [自動測試](#自動測試) · [本機開發](#本機開發linux不依賴-docker-daemon)

[選課助理指令](#選課助理指令速查) · [Gmail API 寄信設定](#gmail-api-寄信設定) · [部署設定](#部署設定) · [區網與語音](#區網登入與語音) · [本機模型](#本機模型中文查詢與語音) · [LLM 推論效能](#llm-推論效能統計) · [選課與課表](#115-1-選課與課表)

![115-1 待分發課表與寄送課表按鈕](docs/images/timetable.png)

### v3.6.10 主要變更：初選登記人數上限

- **每班初選登記人數上限**：管理員在「教務管理 → 選課時程」的「初選登記人數上限」設定倍數（不限制、名額 × 1.0／1.5／2.0／3.0／5.0 倍），每班的初選待分發登記最多為「名額 × 倍數」人（無條件捨去）。例如名額 30、倍數 2.0，該班最多 60 人登記。額滿後，網頁、中英文選課助理與試排確認都會拒絕再登記該班（`409 APPLICATION_LIMIT_REACHED`），取消登記會釋出位置；已登記的學生重送或查詢資格不受影響。
- **學生看得到登記狀況**：初選期間課程查詢的名額欄與班別詳情顯示「初選登記 已登記 / 上限」，額滿的班別按鈕顯示「登記額滿」並停用；教務「開課班別」也列出各班登記人數。
- **隨時可調整**：學期公開後仍可修改，只影響之後的登記，已登記的不會被移除；改回「不限制」即恢復原本行為。名額與錄取仍在分發時決定。
- **資料庫與設定**：migration `0011` 在學期加上 `initial_application_ratio`（可為空，1.0～10.0），既有學期維持不限制；`.env` 不需修改。

![教務管理「選課時程」下方的「初選登記人數上限」，選擇名額 × 1.0 倍](docs/images/admin.png)

![初選期間課程查詢：CS303 A 顯示「初選登記 1 / 1」與停用的「登記額滿」](docs/images/initial-limit.png)

驗收方式與結果見 [v3.6.10 驗證報告](docs/verification-v3.6.10.md)。

### 版本紀錄

各版本的完整程式與驗收報告保存在 GitHub 標籤中。

| 版本 | 重點 | 紀錄 |
|---|---|---|
| v3.6.9 | 確認信附姓名、學號與週課表；教務管理改用「功能」下拉選單 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.9/docs/verification-v3.6.9.md) |
| v3.6.8 | 所有課程改由 teacher01～teacher04 授課（依系所分配）；停用 9 個三校示範教師帳號（migration `0010`） | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.8/docs/verification-v3.6.8.md) |
| v3.6.7 | 登入失敗次數限制（429）；登入過期時回到登入畫面；Agent 不再誤報已取消的初選登記 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.7/docs/verification-v3.6.7.md) |
| v3.6.6 | 每次成功登入寄登入通知信（裝置、真實 IP、時間；migration `0009`） | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.6/docs/verification-v3.6.6.md) |
| v3.6.5 | 管理員查看學生選課；初選待分發的學生也能登錄成績（migration `0008`） | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.5/docs/verification-v3.6.5.md) |
| v3.6.4 | 示範帳號（`@example.test`）的通知信改寄寄件人的 Gmail「+帳號」別名，不再退信 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.4/docs/verification-v3.6.4.md) |
| v3.6.3 | 精簡專案結構：舊版驗收報告改連到 GitHub 標籤，刪除未使用的程式 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.3/docs/verification-v3.6.3.md) |
| v3.6.2 | 「寄送課表」的信改為和網頁相同的週課表表格 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.2/docs/verification-v3.6.2.md) |
| v3.6.1 | 教師名單另列初選待分發的學生；課程查詢可直接打開修課名單 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.1/docs/verification-v3.6.1.md) |
| v3.6.0 | 每位教師都可查看所有課程名單（成績只限授課教師）；助理與重送鍵錯誤修正 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.0/docs/verification-v3.6.0.md) |
| v3.5.1 | 候選班別確認綁定原請求、完整班號比對、個資遮蔽補強 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.5.1/docs/verification-v3.5.1.md) |
| v3.5.0 | 中文與英文共用同一個選課 Agent，回覆只用學生使用的語言 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.5.0/docs/verification-v3.5.0.md) |
| v3.4.0 | 程式目錄整理（`cli/`、`agent/`）、核心流程中文註解與需求對照 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.4.0/docs/verification-v3.4.0.md) |
| v3.3.1 | 學期流程（初選 → 分發 → 加退選）、初選登記檢查、三校授課教師帳號 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.3.1/docs/verification-v3.3.1.md) |
| v3.3.0 | 後端依功能分層（`api/`、`core/`、`services/`…） | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.3.0/docs/verification-v3.3.0.md) |
| v3.2.0 | LLM 推論效能統計（耗時、tokens/s、RAM/VRAM） | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.2.0/docs/verification-v3.2.0.md) |
| v3.1.0 | 教師規格：英文助理加退選、Gmail API 確認信、教師名單與成績 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v3.1.0/docs/verification-v3.1.0.md) |
| v2.0.0 | 研究方向推薦、初選分發與週課表 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v2.0.0/docs/verification-v2.md) |
| v1.0.0 | 第一版：公開查課、加退選與教務管理 | [驗收報告](https://github.com/programmerKB/CourseFlow/blob/v1.0.0/docs/verification.md) |

## Docker Compose 啟動

### 安裝 Docker

在 Linux 主機或 VM 安裝 Docker Engine 與 Docker Compose plugin。

- [Docker Engine 官方下載與安裝](https://docs.docker.com/engine/install/)
- [Docker Engine 的 Ubuntu 安裝步驟](https://docs.docker.com/engine/install/ubuntu/) · [手動下載 Ubuntu 套件](https://docs.docker.com/engine/install/ubuntu/#install-from-a-package)
- [Linux Compose plugin 安裝方式](https://docs.docker.com/compose/install/linux/)

需要 Git、Bash 和 Docker daemon 使用權限。以下範例以需要 `sudo` 的 VM 為例。

```bash
sudo docker version
sudo docker compose version
```

### 首次部署

以下指令在含有本 README 的 v3.6.10 專案目錄執行。若使用已發布的 v3.5.1 標籤，請依該版本的 README 操作。 [v3.5.1 README](https://github.com/programmerKB/CourseFlow/blob/v3.5.1/README.md)

```bash
sudo ./deploy.sh --llm
```

部署腳本會建立缺少的 `.env`、建置映像檔、套用 migration、初始化示範資料，再啟動 API、前端及通知 Worker。帶 `--llm` 會啟動內附的 Ollama 並下載 Llama 3.2 3B（約 2 GB）。已有模型服務時，先依模型設定填寫 `LLAMA_BASE_URL`，再執行 `sudo ./deploy.sh`。 [deploy.sh](deploy.sh) · [選課助理與模型設定](#選課助理中英文langgraph--llama-32-3b)

預設公開 115-1，進入正式加退選階段。只執行 `sudo ./deploy.sh` 即可操作網頁及教師頁。展示英文助理前須確認模型就緒，展示 Gmail 確認信收件前須完成 OAuth 與收件地址設定。展示初選登記時加上 `--scenario initial`。 [Gmail API 寄信設定](#gmail-api-寄信設定) · [初始化情境](#初始化情境與展示流程)

| 服務 | 預設入口 |
|---|---|
| 選課系統 | [localhost:8080](http://localhost:8080) |
| 選課助理 | [localhost:8080/chat](http://localhost:8080/chat) |
| API 文件 | [localhost:8000/docs](http://localhost:8000/docs) |
| Mailpit 預覽信箱（僅 `GMAIL_TRANSPORT=smtp` 預覽時使用） | [localhost:8025](http://localhost:8025) |
| API 健康檢查 | [存活](http://localhost:8000/health/live) · [資料庫就緒](http://localhost:8000/health/ready) |

### 更新既有部署

將既有部署的程式更新至含有本 README 的 v3.6.10，保留原有 `.env` 與資料庫 volume。在既有專案目錄依來源版本執行以下指令（v3.3.1 或更早的部署會一併改用 v3.4.0 起搬移後的命令列工具）。原本使用 `--https` 的部署，更新時一併帶上該選項。

| 來源版本 | 部署指令 | 資料處理 |
|---|---|---|
| v3.6.9、v3.6.8、v3.6.7、v3.6.6、v3.6.5、v3.6.4、v3.6.3、v3.6.2、v3.6.1、v3.6.0、v3.5.1、v3.5.0 或 v3.4.0 | `sudo ./deploy.sh --skip-seed` | 沿用既有示範資料；migration `0008`（初選待分發學生的成績 `application_grades`）、`0009`（登入通知用的 `notification_outbox.term_id` 可為空）與 `0010`（三校課庫班別改由 `teacher01`～`teacher04` 授課，教師名稱改為帳號名稱，停用 9 個三校示範教師帳號）與 `0011`（學期的初選登記人數上限倍數，既有學期維持不限制）自動套用，選課與成績資料不變。`.env` 不需修改，登入通知預設開啟（SMTP 備援填了 `SMTP_USER` 時須啟用 `SMTP_STARTTLS` 或使用 465 埠） |
| v3.3.1，且已補齊示範教師帳號 | `sudo ./deploy.sh --skip-seed` | 沿用既有示範資料 |
| v3.3.0 或更早，或尚未補齊示範教師帳號 | `sudo ./deploy.sh` | 保留既有資料並補建 `teacher01`～`teacher04` 等示範帳號 |

之後維運工具使用 `python -m app.cli.manage …`。仍在初選階段的既有部署，可在需要開始正式加退選時執行 `open-add-drop`。 [進入正式加退選](#進入正式加退選)

從 v3.1.0 升級：migration `0007` 會自動建立 `llm_inference_metrics`，之後每次 Agent 推論自動記錄。若要在記憶體圖畫出模型主機的容量，在 `.env` 加上 `LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`（見 [LLM 推論效能統計](#llm-推論效能統計)），其餘設定不變。

從 v2.1.0 升級到 v3.6.10 時另需：

1. **編輯 `.env`**（可對照 [.env.example](.env.example)）：刪除 `GEMINI_MODEL`、`GEMINI_AUDIO_MODEL`、`GEMINI_API_KEY`；設定 `LLAMA_BASE_URL`（中文與英文助理都需要，Windows 主機的 Ollama 見[教師規格](#使用-windows-本機的-ollamavm-透過-vmware-nat-連線)）；依 [Gmail API 寄信設定](#gmail-api-寄信設定) 用 `scripts/gmail-oauth.py` 寫入 `GMAIL_*`（舊的 `SMTP_USER`、`SMTP_PASSWORD` 等可刪除）。
2. **重新建置映像**：不要加 `--no-build`。建置時會下載 Whisper 語音模型（`base` 約 145 MB），之後容器不需連外。
3. **資料庫**：migration `0006`–`0010` 自動套用。個人學分上限大於 18 的學期會改為 18 並留稽核紀錄，原有選課保留；`sudo docker compose exec api python -m app.cli.manage credit-overloads` 可列出已選超過 18 學分、需要輔導退選的學生。
4. **驗證模型**：`sudo docker compose exec api python -m app.cli.verify_llama` 與 `python -m app.cli.verify_assistant`。
5. **LLM 效能紀錄**：migration `0007` 建立 `llm_inference_metrics`，之後每次 Agent 推論自動記錄，見 [LLM 推論效能統計](#llm-推論效能統計)。

更新時會暫停應用服務，套用 migration 後重新啟動。種子程式會補齊三校班別，將舊展示學期的班別補入 115-1，並保留原有班別、登記、選課、分發及先修紀錄。已完成初始化、只需套用程式或環境設定時，可用 `--skip-seed`。

| 參數 | 用途 |
|---|---|
| `--skip-seed` | 套用程式、migration 與環境設定 |
| `--https` | 啟用區網 HTTPS，先驗證憑證與代理設定 |
| `--no-build` | 沿用已建置的映像檔 |
| `--llm` | 啟動內附 Ollama 並下載 `LLAMA_MODEL` |
| `--scenario add-drop\|initial\|awaiting\|short` | 首次初始化的選課情境，預設 `add-drop` |
| `--env-file 路徑` | 指定環境檔，相對路徑以執行指令的目錄為準 |
| `--timeout 秒數` | 每個服務與 HTTP 檢查的等待上限，預設 180 秒 |

## 教師規格（SRS 4.0）

依教師提供的 `Database.pdf` 第 1–4 節提供下列功能（自 3.1.0 起，3.3.1 依審查補強，3.4.0 補上程式位置，3.5.0 讓中文與英文功能一致，3.5.1 補強候選確認與個資遮蔽，3.6.0 讓每位教師都能查看所有課程名單，3.6.1 在名單另列初選待分發的學生，3.6.2 課表信改為週課表表格，3.6.3 精簡專案結構，3.6.4 讓示範帳號的通知信改寄展示信箱，3.6.5 讓管理員查看學生選課、待分發學生也能登錄成績，3.6.6 新增登入通知信，3.6.7 限制登入失敗次數，3.6.8 所有課程改由 teacher01～teacher04 授課，3.6.9 確認信附姓名、學號與週課表，3.6.10 初選登記人數上限）。Web 與中英文助理呼叫同一個 FastAPI 交易服務，寫入同一個 PostgreSQL。

| 教師項目 | 實作 | 程式位置 | 驗收測試 |
|---|---|---|---|
| 英文自然語言加選、退選（T-01、T-09–T-11），中文功能相同 | LangGraph 流程 `registration_agent`（中英文共用）：Llama 3.2 3B 解析意圖，後端檢查明確性後，經指定工具 `add_course`／`drop_course` 寫入；回覆只用學生使用的語言 | `backend/app/agent/registration_agent.py`、`backend/app/agent/i18n.py`、`backend/app/llm/llama.py` | `test_at37_*`、`test_at38_*`、`test_bilingual_agent.py` |
| Web 加選、退選（T-02） | 課程查詢、我的課表 | `frontend/src/App.tsx`（`mutate`、`sectionAction`）、`backend/app/api/student.py` | `test_at39_*`、`e2e.spec.ts` |
| Gmail API 選課確認信（T-03） | 正式加選交易內建立 `REGISTRATION_CONFIRMATION`（含學生姓名、學號與操作後的完整課表），Worker 呼叫 Gmail API `users.messages.send` 並保存 Gmail 訊息 ID；課表信與分發通知同樣經 Gmail API。設定步驟見 [Gmail API 寄信設定](#gmail-api-寄信設定) | `backend/app/services/registration.py`（`queue_registration_confirmation`）、`backend/app/worker.py`、`backend/app/services/gmail.py`、`backend/app/services/timetable_mail.py` | `test_at40_*`、`test_at41_*`、`test_confirmation_names_the_student_*` |
| 衝堂、每學期 18 學分（T-04、T-05） | `evaluate_admission` 的上限為 `min(個人上限, 18)`；`student_terms` 另有 `CHECK (credit_limit BETWEEN 0 AND 18)` | `backend/app/services/admission.py`（`evaluate_admission`）、`backend/app/core/models.py`（`StudentTerm`） | `test_at39_*` |
| 教師名單、成績（T-06、T-07、T-12） | `INSTRUCTOR` 角色、「我的授課」頁、`grades` 表與成績稽核 | `backend/app/services/instructor.py`、`backend/app/api/instructor.py`、`backend/app/core/auth.py`、`frontend/src/pages/TeachingPage.tsx` | `test_at42_*`、`test_at43_*` |
| PostgreSQL、資料一致（T-08、T-13） | migration `0006` 從 `0005` 升級並保留原 ID | `backend/app/core/models.py`、`backend/alembic/versions/` | `test_at44_*`、`test_at45_*` |

### 選課助理（中英文，LangGraph + Llama 3.2 3B）

在選課助理用中文或英文要求加選、退選、初選登記或取消，都進入同一個 LangGraph 選課 Agent（`registration_agent`），回覆使用同一種語言。以下以英文例句說明，中文例句見[選課助理指令速查](#選課助理指令速查)。只提到研究方向而沒有要加退選的英文訊息（例如 “My research topic is Edge AI, 2 courses only”）改走研究路徑流程，見[本機模型：中文查詢與語音](#本機模型中文查詢與語音)；兩者使用同一個 Llama 端點。例句：

```text
Please enroll me in CS101, section A.      I'd like to add CS101 A.
Please drop CS101, section A.              Remove CS101 A from my schedule.
Please cancel my registration for CS101 A. Can I take CS101?
Show my timetable.
```

初選期間 enroll／add 會**直接完成初選登記**（待分發，多班時按「登記此班」一次送出）。加退選期間 drop 會退選正式選課；**初選期間 drop 或 cancel 會取消該班的待分發登記**（只比對本人的登記，多班符合時列出讓學生按「取消此登記」），截止前可重新登記。

只有「本人明確要求一門課」才會寫入。是否為明確要求由 Llama 判斷（`explicit_request`，口語如 “yo can u sign me up for CS101 A pls” 也算），常見的祈使句另由規則辨識；問句改做資格試查，否定句（Don't drop…）只回覆目前課表，條件句、引述、一次兩門、替他人操作或課名不明時請學生補充，這些情況即使模型判斷為要求也不寫入。模型輸出的課號必須出現在學生原句中；學生身分一律取自登入 Session。同名或多班時列出候選班別，學生點選後後端在鎖內重新核對。模型逾時或無法使用時回 `503 CHAT_UNAVAILABLE` 與網頁加退選入口，選課資料不變。

使用內附的 Ollama 服務（首次下載約 2 GB；CPU 推論每次約數秒到數十秒）：

```bash
sudo ./deploy.sh --llm --skip-seed
sudo docker compose exec api python -m app.cli.verify_llama
```

也可改連遠端 OpenAI 相容端點，例如部署 `meta-llama/Llama-3.2-3B-Instruct` 的 vLLM：

```dotenv
LLAMA_BASE_URL=https://llm.example.edu
LLAMA_API_STYLE=openai
LLAMA_MODEL=meta-llama/Llama-3.2-3B-Instruct
LLAMA_API_KEY=<token>
```

#### 使用 Windows 本機的 Ollama（VM 透過 VMware NAT 連線）

VM 不跑模型，改連 Windows 上的 Ollama。VMware NAT 下，VM 的預設閘道是 `x.x.x.2`，Windows 本機在同一網段的位址是「VMware Network Adapter VMnet8」，通常為 `x.x.x.1`。例如 VM 為 `192.168.169.128` 時，網址是 `http://192.168.169.1:11434`。

1. **Windows**：安裝 [Ollama for Windows](https://ollama.com/download/windows)。把專案的 `scripts/windows/setup-ollama.ps1` 複製到 Windows，以「系統管理員身分」開啟 PowerShell 執行：

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup-ollama.ps1 -VmSubnet 192.168.169.0/24
   ```

   腳本會設定 `OLLAMA_HOST=0.0.0.0:11434` 並重新啟動 Ollama、新增只允許 VM 網段連入 TCP 11434 的防火牆規則、執行 `ollama pull llama3.2:3b`，最後印出要貼到 VM 的 `LLAMA_BASE_URL`。Ollama 本身沒有登入機制，所以防火牆只開放給 VM 網段。也可手動完成：在 Windows 環境變數新增 `OLLAMA_HOST=0.0.0.0:11434`、從系統匣結束並重開 Ollama、開放防火牆 TCP 11434，再執行 `ollama pull llama3.2:3b`。

2. **VM**：先測試連線與推論，不需 Docker：

   ```bash
   ./scripts/check-ollama.sh http://192.168.169.1:11434
   ```

   連線逾時表示位址錯誤或防火牆未開；連線被拒表示 Ollama 只監聽 `127.0.0.1` 或尚未啟動；缺少模型時在 Windows 執行 `ollama pull llama3.2:3b`。

3. **把網址貼進 `.env`**。以檔案擁有者身分編輯專案根目錄的 `.env`，新增或修改下列設定：

   ```dotenv
   LLAMA_BASE_URL=http://192.168.169.1:11434
   LLAMA_API_STYLE=ollama
   LLAMA_MODEL=llama3.2:3b
   ```

   套用設定（不要加 `--llm`，以免在 VM 另外啟動 Ollama）：

   ```bash
   sudo ./deploy.sh --skip-seed --no-build
   sudo docker compose exec api python -m app.cli.verify_llama
   ```

   部署最後會檢查 Llama 服務；連不到時只顯示警告與修正提示，網頁加退選照常運作。不使用 Docker 的本機開發可直接帶環境變數：`LLAMA_BASE_URL=http://192.168.169.1:11434 ./scripts/run-local.sh`。

#### 確認助理真的呼叫 Llama，而非固定規則

- **畫面**：每則助理回覆（英文加退選、中文查課與研究路徑，含被拒絕的加選）下方顯示「LangGraph · llama3.2:3b 伺服器回報 798+41 tokens · 468 ms · 工具」。token 數與耗時由 Ollama 回傳，程式無法自行產生；若顯示「固定測試規則（CHAT_STUB），未呼叫 LLM」，代表 `.env` 的 `CHAT_STUB=true`；「完整句型由本機規則判讀，未呼叫 LLM」表示問題符合固定句型（例如「找星期二還有空位的電子系課」），直接查資料庫。
- **API 回應**：`agent.llm` 含 `server_model`、`prompt_tokens`、`output_tokens`、`total_ms` 與模型輸出；`agent.tools` 第一個工具為中英文加退選的 `llama.parse_intent` 或查詢的 `llama.plan_query`（測試替身為 `stub.*`，固定句型為 `rules.plan_query`，完整中文加退選指令為 `rules.parse_command`）。
- **API 日誌**：`sudo docker compose logs api | grep -E "registration_agent|course_assistant"` 每筆都有 `"llm": {"server_model": ...}`，不含學生訊息內容。`CHAT_STUB=true` 時 API 啟動會先印出警告。
- **Windows 端**：`%LOCALAPPDATA%\Ollama\server.log` 會出現來自 VM（例如 `192.168.169.128`）的 `POST "/api/chat"`。
- **指令**：`sudo docker compose exec api python -m app.cli.verify_llama` 會顯示 `chat_stub`、伺服器版本、已安裝模型，以及每個探測句由伺服器回報的 token 數與耗時。

模型無法使用時助理回 `503 CHAT_UNAVAILABLE`，不會改用固定規則回答；網頁查課與我的課表照常可用。已部署的服務需重新建置才會帶有上述證據欄位：`sudo ./deploy.sh --skip-seed`。

Windows 重新開機或 VMware 重新配置網路後，VMnet8 位址可能改變，可用 `ipconfig` 核對後更新 `.env`。CPU 推論時第一次請求要載入模型，可能接近 `LLAMA_TIMEOUT_SECONDS`（預設 45 秒）；Ollama 會保留模型 30 分鐘，之後的請求較快。

`verify_llama` 會用助理的實際提示詞送出 6 個探測句，列出模型名稱、是否為 Llama 3.2 3B、延遲與解析結果。每次英文請求都會在 API 日誌留下一筆 JSON，含 `graph`、`model`、`intent`、`tools` 與 `elapsed_ms`，不記錄訊息內容。回應的 `agent` 欄位同樣列出模型與呼叫的工具，畫面以「LangGraph · 模型 · 工具」顯示。

### Gmail API 寄信設定

CourseFlow 寄出的每一封信（選課確認信、「寄送課表」、分發結果）都透過 **Gmail API** 以你的 Gmail 帳號寄出，符合老師規格的「Email Service：Gmail API」。

第一次設定約需 15 分鐘，之後通常不用再動。概念只有一個：你要在 Google 那邊**授權 CourseFlow 代你寄信**。完成後，授權資料存在專案的 `.env`，系統就能自動寄信。

> **名詞小抄**
> - **Google Cloud 專案**：放 Gmail API 設定的資料夾。下面每一步都要在**同一個專案**裡做。
> - **OAuth 用戶端**：代表「CourseFlow 這個程式」的身分證，包含「用戶端 ID」與「用戶端密鑰」。
> - **refresh token**：你按下同意後 Google 發給 CourseFlow 的長期授權碼，以 `1//` 開頭。
> - **寄件帳號**：用來寄信的 Gmail 帳號，也是授權時登入的帳號。

#### 開始前準備

- 一個要用來寄信的 Gmail 帳號，建議另開一個專題用的帳號。
- 能開瀏覽器的電腦（例如 Windows 本機），以及 VM 的終端機。
- CourseFlow 已部署在 VM 上，專案目錄為 `~/Course_Registration_SRS`。

#### 步驟 1：建立 Google Cloud 專案

1. 用**寄件帳號**登入 https://console.cloud.google.com/ 。
2. 點左上角的專案選單 → 「**新增專案**」，名稱可填 `CourseFlow`，按「建立」。
3. 建立後，**確認左上角顯示的就是這個專案**。之後每一步開始前都先看一眼，最常見的錯誤就是在不同專案間切換。

#### 步驟 2：啟用 Gmail API

1. 打開 https://console.cloud.google.com/apis/library/gmail.googleapis.com 。
2. 按「**啟用**」。如果按鈕已經變成「管理」，表示先前已啟用。

漏掉這步時，寄信會出現 `GMAIL_API_DISABLED`。

#### 步驟 3：設定 OAuth 同意畫面與測試使用者

1. 打開 https://console.cloud.google.com/auth/overview ，第一次會看到「開始使用」，依序填寫：
   - **應用程式名稱**：例如 `CourseFlow`。授權時畫面會顯示這個名字。
   - **使用者支援電子郵件**：選你的寄件帳號。
   - **目標對象**：選「**外部**」。個人 Gmail 只能選外部。
   - **聯絡資訊**：填你的信箱，勾選同意政策後按「建立」。
2. 打開 https://console.cloud.google.com/auth/audience （「目標對象」頁），在「**測試使用者**」按「**+ Add users**」，輸入**寄件帳號**並儲存。

漏掉測試使用者時，授權會出現「`403 access_denied`：尚未完成 Google 驗證程序」。發布狀態維持「測試中」即可，Google 不會審查。

#### 步驟 4：建立 OAuth 用戶端並下載 JSON

1. 打開 https://console.cloud.google.com/auth/clients ，按「**建立用戶端**」。
2. **應用程式類型選「電腦版應用程式」**（Desktop app），名稱隨意，按「建立」。
3. 在跳出的視窗按「**下載 JSON**」，會得到 `client_secret_數字-亂碼.apps.googleusercontent.com.json`。

這個檔案含密鑰，**不要上傳 GitHub 或分享給別人**。專案的 `.gitignore` 已排除 `client_secret*.json`。

#### 步驟 5：把 JSON 放到 VM

在 Windows 用記事本打開剛下載的 JSON，全選複製。接著在 VM 終端機執行：

```bash
nano ~/client_secret.json
```

貼上內容後按 `Ctrl+O`、`Enter` 存檔，再按 `Ctrl+X` 離開。檔案放在家目錄即可，不要放進專案資料夾。

#### 步驟 6：執行授權腳本，自動寫入 `.env`

在 VM 執行下列指令。`--sender` 後面請換成**你真正的寄件 Gmail**，不要照抄範例：

```bash
cd ~/Course_Registration_SRS
sudo python3 scripts/gmail-oauth.py --client-secrets ~/client_secret.json \
    --sender 寄件帳號@gmail.com --write-env .env --manual
```

`.env` 只有 root 能讀寫，所以要加 `sudo`。忘了加時，腳本會在開始前提醒你，不會浪費一次授權。

腳本會印出一個很長的 `https://accounts.google.com/...` 網址，接著照下面做：

1. **複製網址**，用電腦的瀏覽器開啟。建議用**無痕視窗**，避免瀏覽器自動帶入別的 Google 帳號。
2. 用**寄件帳號**登入。
3. 出現「**Google 尚未驗證這個應用程式**」：這是你自己的測試應用程式，按「**繼續**」。如果只看得到「返回安全頁面」，按「進階」，再按「前往 CourseFlow（不安全）」。
4. 權限頁會寫「CourseFlow 要求存取您的 Google 帳戶」，列出「**以您的名義傳送電子郵件**」。有勾選框就勾選，然後按「**繼續**」。
5. 按下後畫面可能變灰一下，接著瀏覽器會跳到 **`http://127.0.0.1:數字/?state=…&code=…&scope=…`**，頁面顯示「**無法連上這個網站**」。**這是正常的**，需要的就是這個網址。
6. 從**網址列**複製這整串網址（一定是 `http://127.0.0.1` 開頭），貼回 VM 終端機，按 `Enter`。如果貼錯，例如貼成 `accounts.google.com` 開頭的網址，腳本會說明原因並讓你重貼。

成功時會看到：

```text
Backup of the previous file: /home/deploy2/Course_Registration_SRS/.env.bak-20261130222728
Updated /home/deploy2/Course_Registration_SRS/.env: GMAIL_TRANSPORT, GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, GMAIL_REFRESH_TOKEN, GMAIL_SENDER
```

腳本會先備份原本的 `.env`（`.env.bak-日期`），再寫入下列五項，不需要手動編輯：

```ini
GMAIL_TRANSPORT=api
GMAIL_CLIENT_ID=數字-亂碼.apps.googleusercontent.com
GMAIL_CLIENT_SECRET=GOCSPX-…
GMAIL_REFRESH_TOKEN=1//…
GMAIL_SENDER=CourseFlow <寄件帳號@gmail.com>
```

可以用 `sudo grep -E '^GMAIL_(TRANSPORT|SENDER)=' .env` 檢查前兩項。密鑰與 token 請不要貼到聊天或公開的地方。

#### 步驟 7：套用設定並寄測試信

```bash
sudo ./deploy.sh --skip-seed
sudo docker compose exec api python -m app.cli.manage verify-email --send-to 你的收件信箱
```

成功時輸出如下，而且收件匣會收到主旨為「CourseFlow Gmail API test 寄信測試」的信：

```json
{
  "transport": "api",
  "configured": true,
  "sender": "CourseFlow <寄件帳號@gmail.com>",
  "missing": [],
  "malformed": [],
  "token": "OK",
  "gmail_send_scope": true,
  "message_id": "19a2c…"
}
```

如果失敗，畫面會列出錯誤代碼與處理方式，請對照下方的[常見問題](#gmail-api-常見問題)。部署最後的「檢查 Gmail 寄信」也會執行同樣的檢查。

#### 讓示範學生收得到信

種子資料的帳號信箱都是 `@example.test`，信寄得出去但沒有人收得到。展示前，把要登入的帳號改成你收得到的信箱：

```bash
sudo docker compose exec api python -m app.cli.manage set-email --login student01 --email 你的收件信箱
```

信會寄到**按下操作的那個帳號**目前設定的信箱。例如用 `student01` 登入按「寄送課表」，就會寄到 `student01` 的信箱。

**不改信箱也收得到**：帳號信箱還是 `@example.test` 這類測試網域時（寄出只會退信），系統自動改寄到**寄件人自己的 Gmail**（`.env` 的 `GMAIL_SENDER`），並用 Gmail 的「+帳號」別名區分，例如 student03 的信寄到 `你的帳號+student03@gmail.com`，全部出現在同一個收件匣。想改寄到別的信箱，在 `.env` 加 `DEMO_INBOX=信箱` 後執行 `sudo ./deploy.sh --skip-seed --no-build`。用 `set-email` 改過的帳號仍寄到該帳號自己的信箱；用本機 Mailpit 預覽（`SMTP_HOST` 為 `mailpit`、`localhost` 或 `127.0.0.1`）時，測試信箱照原樣寄進 Mailpit。

寄件人也沒有設定時，這類信不會寄出，管理頁的通知顯示 `RECIPIENT_UNDELIVERABLE`；設定好寄件人或 `DEMO_INBOX` 後，執行下列指令重寄：

```bash
sudo docker compose exec api python -m app.cli.manage retry-failed --error RECIPIENT_UNDELIVERABLE
```

#### 確認信真的由 Gmail API 寄出

1. 用剛才設定信箱的帳號登入，在「我的課表」按「**寄送課表**」。
2. 用 `admin` 登入「教務管理」，在上方「功能」選單選「**Email 通知狀態**」，最新一筆應顯示：
   - 狀態 `SENT`。
   - 訊息 ID 是 Gmail 的編號（例如 `18f3a2b4c5d6e7f8`）。以 `smtp:` 開頭的是舊的 SMTP 寄送方式。
3. 寄件匣與收件匣都會看到這封信，寄件者就是 `GMAIL_SENDER`。

#### 驗收：正式選課後收到 Gmail 確認信

老師規格要求「完成選課後經 Gmail 收到確認信」。依下列步驟留下收件證據（預設部署即在加退選期間；初選模式先執行 [`open-add-drop`](#進入正式加退選)）：

1. 把展示學生改成你收得到的信箱：`sudo docker compose exec api python -m app.cli.manage set-email --login student05 --email 你的收件信箱`。
2. 以 `student05` 登入，在「課程查詢」加選 CS101 A，或在選課助理輸入 `Please enroll me in CS101, section A.`。回覆會顯示確認信已排入寄送。
3. 以 `admin` 登入「教務管理」，在「功能」選單選「Email 通知狀態」，最新一筆「選課確認信」應為 `SENT`，並有 Gmail 訊息 ID。
4. 收件匣會收到主旨「115-1 示範學期 選課確認：示範同學 05（B11500005）加選 CS101 A｜Course registration confirmed」的信。開頭以「示範同學 05（學號 B11500005）您好」稱呼，列出 CS101 第 A 班與學分，醒目顯示「本學期已選 X / 上限 18.0 學分」，下方是與「寄送課表」相同的週課表，CS101 A 標示「本次加選」，最後附課表連結。
5. 截圖保存第 3、4 步。同一封信在 `notification_outbox.provider_message_id` 與 Gmail 寄件匣的訊息 ID 相同。

要注意，**初選期間不會寄選課確認信**：初選只是「登記待分發」，依規格不寄確認信，這段期間只有「寄送課表」會寄信。確認信在加退選期間即時加選成功、確認試排加選，或初選分發錄取時寄出。

#### 寄信失敗後重寄

寄信遇到暫時性問題（逾時、Google 忙碌）時，Worker 會自動重試 3 次。設定錯誤（例如未啟用 Gmail API、授權失效）則會直接記為 `FAILED`，修正後用下列指令重新寄送：

```bash
sudo docker compose exec api python -m app.cli.manage retry-failed                          # 重寄全部失敗的信
sudo docker compose exec api python -m app.cli.manage retry-failed --error GMAIL_API_DISABLED # 只重寄某種錯誤
```

輸出 `{"requeued": 2}` 表示「2 封重新排入寄送」，**不是錯誤**，Worker 會在幾秒內寄出。再執行一次若顯示 `0`，代表已經沒有失敗的信。若重排後又失敗，管理頁會顯示新的錯誤代碼。

#### 授權每 7 天要更新一次（測試中的應用程式）

應用程式的發布狀態為「測試中」時，Google 給的 refresh token 大約 **7 天**後失效。失效後寄信會出現 `GMAIL_AUTH_FAILED`，處理方式：

- **重新授權**：重跑步驟 6，約 2 分鐘。腳本會覆寫 `.env` 的授權值。接著執行 `sudo ./deploy.sh --skip-seed --no-build` 與 `retry-failed`。
- **不想每週更新**：在 https://console.cloud.google.com/auth/audience 按「**發布應用程式**」，將狀態改為「正式版」。不需要送 Google 審查，授權時一樣按「繼續」略過未驗證警告；改為正式版後要重跑一次步驟 6。

#### Gmail API 常見問題

| 你看到的狀況 | 原因 | 解決方式 |
|---|---|---|
| 腳本顯示 `Invalid --client-id` 或 JSON 格式錯誤 | JSON 不是「電腦版應用程式」用戶端，或內容不完整 | 回步驟 4 建立「電腦版應用程式」並重新下載 JSON |
| Google 頁面顯示 `401 invalid_client`／「The OAuth client was not found」 | 用戶端 ID 錯誤、已刪除，或剛建立還沒生效 | 確認 JSON 來自目前專案；剛建立的等 5 分鐘再試 |
| `403 access_denied`／「尚未完成 Google 驗證程序」 | 登入的帳號不是這個專案的測試使用者 | 步驟 3 加入**同一個**帳號；用無痕視窗、以該帳號登入 |
| 「Google 尚未驗證這個應用程式」 | 測試中的應用程式都會出現 | 按「繼續」，或「進階」→「前往（不安全）」 |
| 按「繼續」後畫面變灰或像卡住 | 瀏覽器正跳往 `127.0.0.1`，你的電腦上沒有程式接收這個網址 | 直接看**網址列**，變成 `http://127.0.0.1…` 就複製貼回 |
| 「無法連上這個網站」 | 正常，見步驟 6 第 5 點 | 複製網址列的整串網址 |
| 腳本說「This is still a Google page」 | 貼到 `accounts.google.com` 的網址，還沒按完「繼續」 | 回瀏覽器按完「繼續」，再複製 `127.0.0.1` 網址 |
| 腳本說「does not contain the authorization code」 | 貼了舊網址，或只貼了一部分 | 每次執行腳本都會產生新網址，請貼這一次的完整網址 |
| `--sender looks like the example text` | `--sender` 照抄了範例文字 | 改成真正的 Gmail 地址 |
| `Google returned no refresh token` | 這個帳號以前授權過，Google 沒有重發 token | 到 https://myaccount.google.com/permissions 移除該應用程式後重跑步驟 6 |
| `verify-email` 顯示 `GMAIL_NOT_CONFIGURED`，`missing` 有欄位 | `.env` 少了某些 `GMAIL_*` | 重跑步驟 6；手動編輯時要改專案根目錄的 `.env`，不是 `.env.example` |
| `malformed` 列出 `GMAIL_SENDER` | 寄件者是範例文字或格式錯誤 | `sudo sed -i 's/^GMAIL_SENDER=.*/GMAIL_SENDER=CourseFlow <寄件帳號@gmail.com>/' .env` |
| `GMAIL_API_DISABLED` | OAuth 用戶端所屬的專案沒有啟用 Gmail API | 用戶端 ID 開頭的數字就是專案編號，開啟 `https://console.developers.google.com/apis/api/gmail.googleapis.com/overview?project=專案編號` 按「啟用」，等 2–5 分鐘後執行 `retry-failed` |
| `GMAIL_SCOPE_MISSING` | 授權時沒有同意「以您的名義傳送電子郵件」 | 重跑步驟 6，在權限頁同意該項 |
| `GMAIL_AUTH_FAILED` | 授權過期（約 7 天）、被撤銷，或密鑰錯誤 | 重跑步驟 6，見上節 |
| `GMAIL_FORBIDDEN` | Google 因其他原因拒絕（常見是寄件者不是授權帳號） | 確認 `GMAIL_SENDER` 與授權時登入的帳號相同 |
| `GMAIL_REJECTED` | 收件地址無效 | 用 `set-email` 改成真實信箱 |
| `GMAIL_RATE_LIMITED`、`GMAIL_TIMEOUT`、`GMAIL_UNAVAILABLE` | 寄太快或 Google 暫時忙碌 | 不用處理，Worker 會自動重試 |
| 管理頁通知顯示 `RECIPIENT_UNDELIVERABLE` | 收件帳號的信箱仍是 `@example.test`，也沒有寄件人或 `DEMO_INBOX` 可改寄 | 設定 `GMAIL_SENDER` 或 `DEMO_INBOX`（或對該帳號執行 `set-email`），再執行 `retry-failed --error RECIPIENT_UNDELIVERABLE` |
| 示範學生的信出現在寄件人 Gmail 的收件匣 | 帳號信箱仍是 `@example.test`，系統改寄到寄件人的 `+帳號` 別名 | 正常；要寄到別的信箱，設定 `DEMO_INBOX` 或對該帳號執行 `set-email` |
| 初選期間沒有收到選課確認信 | 初選登記不寄確認信（依規格） | 用「寄送課表」測試，或在加退選期間加選 |
| 信件在垃圾郵件匣 | 收件端的過濾規則 | 標記為「非垃圾郵件」 |

#### 安全注意事項

- `.env`、`.env.bak-*` 與 `client_secret*.json` 都含密鑰，已排除在 Git 之外，不要上傳或分享。
- 授權範圍只有「寄信」（`gmail.send`），CourseFlow 不能讀取你的信件。
- 要停止授權：到 https://myaccount.google.com/permissions 移除該應用程式，或刪除 Google Cloud 的 OAuth 用戶端。
- 管理頁與日誌只記固定的錯誤代碼，不會記錄密鑰、token 或 Google 回應的內容。

#### 替代方案：Gmail 應用程式密碼（SMTP）

不方便使用 Google Cloud 時，可以改用應用程式密碼寄信。這不是老師規格指定的 Gmail API，只建議在無法完成上面步驟時使用。

1. 寄件帳號開啟[兩步驟驗證](https://myaccount.google.com/signinoptions/twosv)，到[應用程式密碼](https://myaccount.google.com/apppasswords)建立一組 16 碼密碼。
2. 在 `.env` 設定：

   ```ini
   GMAIL_TRANSPORT=smtp
   SMTP_HOST=smtp.gmail.com
   SMTP_PORT=587
   SMTP_STARTTLS=true
   SMTP_USER=寄件帳號@gmail.com
   SMTP_PASSWORD=16碼應用程式密碼
   SMTP_FROM=CourseFlow <寄件帳號@gmail.com>
   ```

3. 執行 `sudo ./deploy.sh --skip-seed --no-build` 與 `verify-email --send-to 你的收件信箱`。

SMTP 的錯誤代碼有：

| 錯誤代碼 | 意思 |
|---|---|
| `SMTP_NOT_CONFIGURED` | 帳密未填 |
| `SMTP_AUTH_FAILED` | 不是應用程式密碼，或帳號錯誤 |
| `SMTP_UNREACHABLE` | 連不到伺服器，會自動重試 |
| `SMTP_STARTTLS_UNSUPPORTED`、`SMTP_AUTH_UNSUPPORTED` | 主機或連接埠設定錯誤 |

只想在本機預覽信件內容時，設 `GMAIL_TRANSPORT=smtp`、`SMTP_HOST=mailpit`、`SMTP_PORT=1025`、`SMTP_STARTTLS=false` 並清空 `SMTP_USER`，信會進內附的 Mailpit（[localhost:8025](http://localhost:8025)），不會寄出。

### 登入通知信

學生、教師與管理員**成功登入**時，系統寄一封登入通知到該帳號的信箱（經 Gmail API，或 SMTP 備援；示範帳號依[上方規則](#讓示範學生收得到信)改寄寄件人的「+帳號」別名）。信中列出：

- **時間**：臺北時間。
- **裝置**：由瀏覽器的 User-Agent 解析，例如「Windows 11 · Chrome 131（桌機）」。瀏覽器不會傳送電腦名稱，所以只顯示作業系統、瀏覽器與桌機／手機／平板。Windows 10 與 11 的 User-Agent 相同，只有在 HTTPS（或 localhost）下瀏覽器送出版本提示時才分得出，否則顯示「Windows 10/11」。解析不出來時顯示「未知裝置」並附上瀏覽器識別字串（最多 200 字）。
- **IP 位址**：使用者的真實 IP（IPv4、IPv6），區網位址標註「區域網路」，本機標註「本機」；在 VM 上直接連 `127.0.0.1:8000` 時，API 容器看到的是 Docker 閘道位址，標註「本機（Docker 主機）」。不查詢地理位置，不呼叫外部服務。
- 如果不是本人：請立即通知系統管理員重設密碼。信中沒有任何 Session 資訊或登入連結。

帳密錯誤不寄信；每個登入 Session 最多一封（`event_key` 為 `login-alert:<Session 雜湊>`）。為了不讓反覆登入（例如腳本）灌爆信箱或耗盡 Gmail 每日配額：同一帳號從**相同裝置與 IP** 在 10 分鐘內再次登入不另寄信，換了裝置或 IP 照常寄；每個帳號每小時最多 10 封。登入時只在同一筆交易寫入一筆通知，信由通知 Worker 另外寄出，寄信失敗或變慢都不影響登入，排入通知時發生任何錯誤也只記錄在 API 日誌、登入照常成功；Gmail 暫時失敗依原規則重試，設定錯誤可用 `manage retry-failed` 重寄。寄送狀態在「教務管理」的「功能」選單選「**登入通知狀態**」，每列顯示帳號、裝置與 IP（登入通知不屬於任何學期，與學期的「Email 通知狀態」分開列出）。

**真實 IP 怎麼取得**：API 在 Nginx 後面，連線來源是 Nginx 容器。Nginx 把使用者的位址放進 `X-Real-IP`，API 只在請求**來自受信任的代理**時採用這個標頭，否則用連線來源位址，所以直接呼叫 API 時偽造的 `X-Real-IP` 不會被採用。Docker 部署只信任 `frontend` 與 `https` 兩個 Nginx 容器（依名稱查出目前的容器 IP，結果快取 30 秒；沒有使用 `--https` 時查不到 `https` 也不影響）；不信任整個私有網段，因為從本機直接連 `127.0.0.1:8000` 的請求會以 Docker 閘道的私有位址進來。使用 `--https` 時，HTTPS 容器把 `/api/` 直接轉給 API 並附上 `X-Real-IP`。

| 設定（`.env`） | 預設 | 說明 |
|---|---|---|
| `LOGIN_ALERT_ENABLED` | `true` | 設為 `false` 時登入不寄通知 |
| `LOGIN_ALERT_TRUSTED_PROXIES` | Docker：`frontend,https`；本機執行：`127.0.0.1,::1` | 可採用 `X-Real-IP` 的代理，逗號分隔的 CIDR 網段或主機名稱 |

修改後執行 `sudo ./deploy.sh --skip-seed --no-build` 套用。

### 授課教師名單與成績

所有班別（含三校課庫）都由教師帳號 `teacher01`～`teacher04`（密碼都是 `Demo123!`）授課，課程與名單上的授課教師也顯示這個名稱。三校課庫依系所分配：資工類（NTU-CS、NTUST-CS → `teacher01`，NTNU-CS → `teacher02`），電機／電子／電信類（NTU-EE、NTU-ET、NTUST-EE → `teacher03`，NTU-TE、NTNU-EE、NTUST-ET → `teacher04`）。v3.6.8 以前的 9 個三校示範教師帳號（`teacher-ntu-ee` 等）由 migration `0010` 停用（不能登入，成績與稽核紀錄保留）。登入後只看到「課程查詢」、「我的授課」與「選課規則」。

1. 「我的授課」列出所選學期的**所有班別**與正式選課人數、授課老師；本人授課的班排在最前面並標示「我的授課」。可用搜尋框找課號、課名、老師或系所，或勾選「只看我教的班」。
2. 點選任何班別都會顯示 `ENROLLED` 學生（依學號排序），已退選學生不列入。初選登記、尚待分發的學生另列在下方「初選登記（待分發）」；班別卡片也會顯示初選登記人數。
3. 本人授課的班可輸入 0–100、最多兩位小數的成績後按「儲存」；其他老師的班只能查看名單與目前成績，不顯示成績輸入欄。同一筆修課紀錄只有一筆目前成績，每次新增或修改都寫入稽核（教師帳號、時間、課號、修改前後分數）。
4. **還沒分發也能登錄成績**：「初選登記（待分發）」名單同樣有成績欄，可先登錄或修改。分發錄取時，成績在同一交易轉到該生的正式選課（稽核記 `GRADE_CARRIED_OVER`），之後在上方正式名單修改；未錄取的成績不採用。取消登記的學生會移出名單，同一位學生再登記同一班時，先前的成績會再出現。

替非本人授課班別登錄成績回 `403 NOT_SECTION_INSTRUCTOR`；不在該學期的班別或錯配的修課紀錄回 `404`；學生或管理員呼叫教師 API 回 `403`。

### 課堂 Demo（SRS §10.2）

首次部署 `sudo ./deploy.sh --llm`（預設即為 `add-drop` 情境）。種子讓 `student05` 在 115-1 已有 15 學分（CS201、CS301、EE101、EE301、EE302）。已在初選模式的部署先執行 `python -m app.cli.manage open-add-drop`。

1. `student05` 登入，在網頁或英文助理查看 15 學分課表。
2. 英文助理輸入 `Please enroll me in CS101, section A.`。CS101 A 與 CS201 A 首尾相接，加選後為 18 學分，回覆顯示確認信已排入 Gmail 寄送。
3. `I'd like to add CS303 A.` 回 `CREDIT_LIMIT_EXCEEDED`（21 學分）；`Please enroll me in CS302, section A.` 回 `TIME_CONFLICT` 並列出衝突班別。
4. `Please drop CS101, section A.` 後到網頁「我的課表」確認回到 15 學分。
5. 以 `teacher01` 登入「我的授課」，開啟 CS301 A，為 `B11500005` 登錄 82 分再改成 90 分。改用學生帳號呼叫同一個 API 會得到 `403`。
6. 對照 `enrollments`、`grades`、`notification_outbox`（`provider_message_id`）與 `audit_events` 的紀錄。

從 2.1.0 升級的資料庫可用 `python -m app.cli.manage credit-overloads` 列出既有選課已超過 18 學分的學生學期，再由學生退選處理。系統不會自動退掉學生已選上的課；超修的學生在退到 18 學分以內之前，任何加選都會回 `CREDIT_LIMIT_EXCEEDED`。

## 部署設定

首次部署可先從 [.env.example](.env.example) 建立 `.env`；已部署的主機可直接編輯原環境檔。變更後執行 `sudo ./deploy.sh --skip-seed`。

### 調整 115-1 選課時段

115-1 依序經過「初選 → 等待分發 → 分發公布 → 加退選 → 截止」。可在 `.env` 指定時段（ISO 8601，附時區，每組兩項同時設定）：

```dotenv
INITIAL_START_AT=2026-11-24T09:00:00+08:00
INITIAL_END_AT=2026-11-30T23:59:00+08:00
ADD_DROP_START_AT=2026-12-01T09:00:00+08:00
ADD_DROP_END_AT=2026-12-31T23:59:00+08:00
```

- **檢查與保留**：部署時先檢查再更新資料庫，保留原來的登記並留下稽核紀錄。留空則採用資料庫時段。
- **加退選不會早於初選截止**：
  - 沒設 `ADD_DROP_*` 時，若加退選會與初選重疊，會自動移到初選截止時開始（至少兩週）。
  - 設定的 `ADD_DROP_START_AT` 早於初選截止時，部署會停下並說明原因。
- **分發公布後，初選時段鎖定**：`.env` 的 `INITIAL_*` 會被略過並顯示提醒，不會中斷部署；加退選時段仍可用 `ADD_DROP_*` 調整。

### 進入正式加退選

初選模式的部署（`--scenario initial`，或以 `INITIAL_*` 延長初選）要立刻開放加退選時，執行：

```bash
sudo docker compose exec api python -m app.cli.manage open-add-drop            # 加退選開放 30 天
sudo docker compose exec api python -m app.cli.manage open-add-drop --days 14
```

這個指令在同一筆交易中依序完成：
1. 若初選尚未截止，將初選截止時間設為現在。
2. 公布分發：錄取的登記成為正式選課，並排入確認信。
3. 從現在起開放加退選。

每一步都會留下稽核紀錄，重複執行不會重複分發。完成後請把 `.env` 的 `INITIAL_*` 刪除，否則每次部署都會顯示略過提醒。

### 連接埠與資料庫

| 變數 | 預設值 | 用途 |
|---|---:|---|
| `FRONTEND_PORT` | 8080 | 選課網站 HTTP |
| `HTTPS_PORT` | 8443 | 啟用 HTTPS 時的網站入口 |
| `API_PORT` | 8000 | 主機內的 API 與文件 |
| `MAILPIT_PORT` | 8025 | 主機內的 Mailpit 收信畫面 |

主機連接埠已被占用時，可調整相應的變數。若變更使用者實際開啟的網址，也請更新 `APP_ORIGIN`，讓 Email 連結指向正確入口。

PostgreSQL 使用 `course_db` volume，`docker compose down` 後資料仍會保留。初始化時由 `MIGRATOR_DB_PASSWORD`、`APP_DB_PASSWORD` 與 `PUBLIC_DB_PASSWORD` 建立資料庫角色。這三項填原始密碼即可。既有資料庫角色的密碼需在 PostgreSQL 更新。若自行設定完整的 `DATABASE_URL`，需對 URL 中的密碼進行編碼。

## 區網登入與語音

### 使用區網登入

在 VM 上可開 `http://localhost:8080`。同區網的裝置用 `http://<VM 的區網 IP>:8080`。頁面與 API 由同一個網址提供時，可直接登入。若使用自訂網域，以 `APP_ORIGIN` 或逗號分隔的 `APP_ALLOWED_ORIGINS` 設定完整的來源網址。

### 在區網啟用麥克風

瀏覽器將 `localhost` 視為受信任的本機來源。區網 IP 需要受信任的 HTTPS 才能使用網頁麥克風。 [瀏覽器安全情境規範](https://www.w3.org/TR/secure-contexts/#is-origin-trustworthy)

1. 在開瀏覽器的電腦以 mkcert 產生憑證，將範例 IP 換成 VM 的實際區網位址。 [mkcert 安裝說明](https://github.com/FiloSottile/mkcert#installation)

   ```bash
   mkcert -install
   mkcert -cert-file server.crt -key-file server.key localhost 127.0.0.1 192.168.1.20
   ```

2. 在 VM 將伺服器憑證和私鑰放到 `.tls/server.crt`、`.tls/server.key`，私鑰權限設成 `600`。其他裝置須信任簽發憑證的 CA。 [跨裝置安裝 CA](https://github.com/FiloSottile/mkcert#installing-the-ca-on-other-systems)
3. 已部署的專案可啟動 `compose.yaml` 的 HTTPS 服務。若同時要更新程式或 `.env`，改用 `sudo ./deploy.sh --skip-seed --https`。

   ```bash
   sudo docker compose --profile https up -d --no-deps https
   ```

4. 從本機開啟 `https://localhost:8443/chat`，從區網開啟 `https://192.168.1.20:8443/chat`。登入後按「開始錄音」並授權麥克風。

可在 `.env` 設定 `COMPOSE_PROFILES=https` 讓後續部署啟用同一個 HTTPS 服務。若要以 HTTPS 作為主要入口，`APP_ORIGIN` 填對應的完整網址，並設 `COOKIE_SECURE=true`，讓登入 Cookie 只經 HTTPS 傳送。

### 語音輸入與朗讀

按「開始錄音」後說出問題，再按「停止並送出」。20 秒到期會停止收音並等待送出或取消。

從區網 HTTP 也可以按「選擇音檔」，使用裝置的錄音程式錄下問題後上傳。支援 WebM、M4A、MP4、Ogg、WAV 和 MP3，每段最多 20 秒、5 MiB。選檔後可確認送出或取消。助理會顯示轉寫文字，支援朗讀的瀏覽器可按「朗讀回覆」。

初選期間可說「我要登記初選電路學」或「我要加選電路學」，只有一班符合時直接完成登記（待分發）；多班符合時點辨識結果中的「登記此班」即送出。若先以語音查詢研究方向，可接著說「請試排這個方向的本期課程」，再確認試排中的班別。辨識有誤時，可點「編輯辨識文字」修正後送出。

送出的錄音由後端用 FFmpeg 轉成 16 kHz 單聲道，在 API 容器內以 faster-whisper 轉寫，錄音不會傳到外部服務。設定與模型大小見[本機模型：中文查詢與語音](#本機模型中文查詢與語音)。Compose 映像已安裝 FFmpeg。本機啟動須另安裝 FFmpeg 並讓 `ffmpeg` 可從 PATH 執行。[faster-whisper](https://github.com/SYSTRAN/faster-whisper)

## 115-1 選課與課表

1. 用學生帳號登入。在「課程查詢」選擇班別，點「登記初選」。也可以在「選課助理」詢問「我是電子系學生，給我修課建議」，選擇試排班別後一次確認。
2. 到「我的選課」或「我的課表」查看已登記的班別。課表會立即標示「待分發」，錄取後才計入正式學分。
3. 在初選開放期間點「取消登記」，該班別會從「我的選課」和課表移除。
4. 在「我的課表」點「寄送課表」。系統將當下的課表寄到本人帳號信箱：信中是和網頁相同的週課表表格（星期一到星期日，正式選課紫色、待分發黃色），下方列出每門課的班別、學分與狀態；不顯示 HTML 的信箱會收到純文字版本。登記、取消與加退選只更新選課資料，分發公布時另寄結果摘要。

## 測試帳號與資料

| 帳號 | 密碼 | 用途 |
|---|---|---|
| `admin` | `Demo123!` | 學期、時段、班別、容量、分發與通知管理，用「教務管理」上方的「功能」選單切換（預設「學生選課」，可直接查看每位學生的課表） |
| `student01`～`student10` | `Demo123!` | 資工系學生，已於歷史學期通過程式設計、資料結構 |
| `student11`～`student20` | `Demo123!` | 電子系學生，包含先修未通過案例 |
| `teacher01`～`teacher04` | `Demo123!` | 授課教師，可登錄自己班別的成績（名單則所有教師都可查）；teacher01 教 CS101 A、CS301 A、CS303 A、CS399 A、研究方向示範課（DEMO-501～505）與 NTU-CS、NTUST-CS，teacher02 教 CS101 B、CS201 A、CS302 A、CS304 A 與 NTNU-CS，teacher03 教 EE101 A、EE301 A 與 NTU-EE、NTU-ET、NTUST-EE，teacher04 教 EE201 A、EE302 A 與 NTU-TE、NTNU-EE、NTUST-ET |

**登入失敗限制**：同一帳號從同一 IP 在 15 分鐘內密碼錯誤 10 次，或同一 IP 累計錯誤 100 次，之後的登入會回「登入失敗次數過多，請 N 分鐘後再試」（`429 LOGIN_RATE_LIMITED`），直到最早一次失敗超過 15 分鐘；這段期間連密碼都不驗證。登入成功會清除該帳號的失敗次數。次數記在 API 程序的記憶體中，重啟 API 即歸零。使用中 Session 過期（24 小時）或帳號被停用時，網頁會回到未登入狀態並開啟登入視窗，不會停在無法操作也無法登出的畫面。

在 115-1，`student20` 學分上限為 3.0，其他示範學生為 18.0（系統上限）。`student19` 已選上容量 1 的軟體工程。`add-drop` 情境首次建立時，`student05` 另有 15 學分供教師規格展示。

「我是電子系學生，給我修課建議」會依電子工程系的公開班別和登入者目前的選課紀錄試排。「我剛剛選了什麼？」會列出本學期的待分發登記及正式選課。這兩種明確問法可由資料庫直接回答。

| 課程 | 測試用途 |
|---|---|
| CS101 A / B 程式設計 | 同課不同班；A 班有週一、週三兩個時段 |
| CS201 A 資料結構 | 先修 CS101；時間與 CS101 A 首尾相接 |
| CS301 A 資料庫設計 | 先修 CS201，兩個上課時段 |
| CS302 A 作業系統 | 與 CS101 A 衝堂 |
| CS303 A 計算機網路 | 容量 1，初始剩餘最後一席 |
| CS304 A 軟體工程 | 初始額滿，可由 student19 退選釋出名額 |
| EE201 A 電子學 | 先修 EE101 |
| CS399 A 人工智慧專題 | 公開可查，但未開放選課 |

Seed 使用固定 UUID5。重跑會補上缺少的班別並保留現有班別、選課、分發與稽核。`--scenario` 用於第一次建立 115-1 的選課時段。

## 初始化情境與展示流程

下列情境都使用 115-1，`sudo ./deploy.sh` 不指定時為 `add-drop`。

```bash
sudo ./deploy.sh --scenario initial
sudo ./deploy.sh --scenario awaiting
sudo ./deploy.sh --scenario add-drop
sudo ./deploy.sh --scenario short
```

四個指令是不同選項，只需選一個。`initial` 開放初選，之後可用 `open-add-drop` 進入加退選。`awaiting` 為初選已截止、等待分發，預先登記兩人競爭最後一席。`add-drop`（預設）開放即時加退選。`short` 在初始化後約 3 分鐘截止初選，接著由管理員公布分發，再開放加退選。

初選登記和正式加選套用同一套檢查：同一學生的待分發登記與已選課程**不得衝堂、合計不得超過 18 學分**（或個人更低上限），先修未通過也會在登記時擋下。分發時仍會再檢查一次。

**初選登記人數上限**：預設不限制每班登記人數。以 `admin` 登入「教務管理」，選擇學期後在「功能」選單選「選課時程」，於下方「初選登記人數上限」選擇倍數並按「儲存上限」，每班最多可有「名額 × 倍數」人登記（無條件捨去）。例如展示 `--scenario initial` 時選「名額 × 1.0 倍」，名額 1 的 CS303 A 由 student01 登記後，student02 的課程查詢會顯示「初選登記 1 / 1」與停用的「登記額滿」，從選課助理登記也會回覆已達上限。

建議展示：

1. 訪客查詢資料庫設計，開啟詳情查看兩個時段與先修條件。
2. 學生在初選學期登記，到「我的選課」與「我的課表」查看待分發班別。取消登記後，該班別會從兩處移除。
3. 在 `awaiting` 或 `short` 主學期，管理員進入「教務管理」，在「功能」選單選「公布與初選分發」執行「分發並公布」，查看錄取與未錄取數；重送返回同一批次。
4. 加退選學期以 student19 退選 CS304，再以 student01 加選，檢查名額、總學分與正式課表。
5. 在選課助理詢問「找這學期星期二還有空位的電子系課」，點開來源核對班別。這個問法直接查詢公開課程資料。
6. 展示研究推薦、試排與確認流程。在「我的課表」點「寄送課表」，信會經 Gmail 寄到學生信箱（先以 `set-email` 改成可收信的地址）。管理頁可查詢寄送狀態與 Gmail 訊息 ID。

### 研究方向推薦與批次選課

1. 以 `student01` 登入 **115-1**。
2. 打開選課助理，輸入「我的研究方向是大語言模型，請推薦並幫我選三門。」或點選同一個範例。`LLM` 與「大語言模型」使用同一組主題與排序規則。
3. 推薦可涵蓋三校課程和 `DEMO-501` 至 `DEMO-505`。展開推薦可核對大綱、先修、全部時段與研究延伸。
4. 在初選期間按「確認初選登記」，查看待分發結果。加退選期間按「確認加選」，更新正式課表。若名額或課表已變動，可按「更新試排」。

測試時可使用 `CHAT_STUB=true`，讓固定意圖走同一條推薦與選課流程。實機驗收需設定 `LLAMA_BASE_URL` 與 `CHAT_STUB=false`。

### 三校課庫與單門加選

執行 `sudo ./deploy.sh` 後，可直接在 **115-1** 查詢 40 門三校參考課程及 41 個三校模擬班別。校別篩選可分別查看臺大、臺師大與臺科大。

1. 在課程查詢選擇「國立臺灣科技大學」、「電子工程系」與「計算機結構與記憶體系統」。班別詳情附「校方課程來源」。上課時段、名額、學分及教師是專題資料。
2. 在即時加退選期間，以學生帳號開啟選課助理，輸入「我要加選臺科大電子系的高等計算機結構」或「我要加選 NTUST-ET-001」。找到唯一班別且資格符合時，當次送出就會更新「我的課表」。
3. 初選期間同樣用「我要加選 課名或課號」：只有一班符合時**直接完成初選登記**（待分發），不必再按確認。省略校系或有多班符合時會列出候選班別，初選期間按「登記此班」、加退選期間按「加選此班」，按一次就送出。
4. 退選與取消登記也能交給助理，一次一門，只會動到你自己的課：

   | 時段 | 輸入範例 | 助理的動作 |
   |---|---|---|
   | 加退選期間 | 「我要退選 EE302 A班」、「幫我退選資料庫設計」 | 在你的正式課表中找到唯一一班就直接退選，名額立即釋出，回覆新的總學分。退選不寄確認信 |
   | 初選期間 | 「幫我取消登記 CS101 A班」、「我想取消資料庫設計的登記」 | 取消該班的待分發登記，初選截止前可以重新登記 |
   | 其他時段 | 同上 | 回覆目前不能退選或取消登記，課表不變 |

   只輸入部分課名，或有多班符合時，助理會先列出你自己的班別，按「退選此班」或「取消此登記」才會執行。問句與否定句（例如「可以幫我退選嗎」、「我不要退選」）不會執行；一次提到兩個課號時，會請你一次指定一門。語音輸入使用相同的指令，英文也可以（例如 “Please cancel my registration for CS101 A.”）。
5. 輸入「我想做 RF，這學期先修什麼？」查看基礎、進階和研究專題。可接著按「試排本期課程」，再確認要提交的班別。「IC 設計」和「NVM」會先請你選方向。

## 選課助理指令速查

在「選課助理」頁面可用中文或英文輸入下列指令。助理只會修改登入學生自己的選課資料，並和網頁共用衝堂、18 學分、先修和名額檢查。

| 想做的事 | 中文範例 | 英文範例 | 可用時段 | 結果 |
|---|---|---|---|---|
| 加選 | 「我要加選 CS101 A班」、「我要加選臺科大電子系的高等計算機結構」 | “Please enroll me in CS101, section A.” | 加退選期間 | 直接成為正式選課，排入確認信寄送佇列 |
| 初選登記 | 「我要加選 CS301」、「我要登記初選 CS101 A班」 | “Please register me for CS101, section A in initial registration.” | 初選期間 | 直接登記為待分發，錄取以分發公布為準 |
| 退選 | 「我要退選 EE302 A班」、「幫我退選資料庫設計」 | “Please drop CS101, section A.” | 加退選期間 | 直接退選，名額立即釋出，不寄信 |
| 取消初選登記 | 「幫我取消登記 CS101 A班」、「我想取消資料庫設計的登記」 | “Please cancel my initial registration for CS101 A.” | 初選期間 | 取消待分發登記，截止前可重新登記 |
| 查詢 | 「我星期三有課嗎？」、「資料結構還有名額嗎」、「我能修高等作業系統嗎」、「加退選什麼時候截止？」 | “Show my timetable.”、“Can I take CS101?” | 任何時段 | 只查詢，不改資料 |
| 研究方向與試排 | 「我想做 RF，這學期先修什麼？」、「我的研究方向是大語言模型，請推薦並幫我選三門。」 | “My research topic is Edge AI, 2 courses only” | 任何時段 | 回傳修課路徑與試排草案；試排要按「確認加選」或「確認初選登記」才提交 |

**什麼時候直接執行、什麼時候先讓你選：**

1. **直接執行**：句子明確要求（我要／幫我／請／麻煩，或英文的 please、I'd like to 等），只講**一門課**，而且課號或完整課名只對到**一個班**。課名可加學校、系所或班號，例如「臺科大電子系的高等計算機結構」「CS101 A班」。
2. **先列出班別**：只打部分課名、同名課有多個校系、同一門課有多班，或指定的完整班號找不到時，助理會列出候選班別（退選與取消只列**你自己的**課）。`A-2` 和 `A Lab` 都按完整班號比對。選定班別時，伺服器會核對候選的操作與選課階段。階段改變時請重新詢問助理。
3. **不會執行**：問句（「可以幫我退選嗎」「Can I drop CS101?」）、否定句（「我不要退選」「Don't drop CS101」）、條件句、引述他人的話、一次兩門課、替別人操作。這些情況只回答問題或請你說清楚，資料不變。

其他注意事項：

- 選課時段外送出操作指令，助理會告知目前階段，資料不變。
- 每次送出都附防重送的請求序號：網路中斷後重送，結果只會執行一次。
- 回覆會即時更新「我的課表」與「我的選課」，下方註記處理流程與 Llama 的 token 數（見[確認助理真的呼叫 Llama](#確認助理真的呼叫-llama而非固定規則)）。

### 中英文助理一致性驗收

以下為中英文文字與語音的一致性驗收範圍。以相同學期、課程資料和學生身分比對查詢結果與資料庫異動。完整測試結果另見版本驗收報告。 [v3.6.10 驗證報告](docs/verification-v3.6.10.md)

| 功能 | 中英文共通的驗收結果 |
|---|---|
| 公開查課 | 依輸入的課名、校系、主題、上課日或剩餘名額篩選，回傳一致的符合班別和課程連結 |
| 個人查詢 | 登入後可查本人課表、正式選課、初選待分發登記、分發結果及課程資格。選課規則、階段及截止時間以同一學期為準 |
| 加選、退選與取消登記 | 清楚要求本人操作時，兩種語言使用相同的階段與資格檢查。課名或班別只部分符合或有多筆候選時，須選定後才提交。疑問、否定、條件、引述、代他人操作或欠缺必要資訊時，查詢或請求澄清，保留原選課資料 |
| 推薦、修課路徑與試排 | 可依系所或研究方向推薦，沿用已確認的方向並套用空堂等限制。提交試排使用相同的確認 API，依提交當下的學期、課表與班別狀態重新檢查 |
| 語音與回覆 | 自動辨識中文或英文語音，再交給同語言的助理流程。一則回覆只用一種語言：英文回覆的課名、學校、系所、衝堂班別、研究路徑與畫面標籤都是英文，中文回覆不顯示階段代碼。前端朗讀沿用回覆指定的語言 |

## 本機模型：中文查詢與語音

本版不使用 Gemini 或其他雲端模型。中文問答與英文加退選共用同一個 Llama 3.2 3B 端點（`LLAMA_BASE_URL`，設定方式見 [Windows 本機 Ollama](#教師規格srs-40)），語音在 API 容器內以 faster-whisper 轉寫。

### 中文查詢如何使用 Llama

1. 完整固定句型（例如「找星期二還有空位的電子系課」、「我是電子系學生 給我修課建議」）與「我要加選…」指令直接由本機規則處理，不呼叫模型。
2. 其餘問題（例如「我想做晶片設計，該修什麼課？」、「My research topic is Edge AI, 2 courses only, Wednesday」）交給 Llama 產生結構化查詢計畫：要用的工具（查課、課表、資格、研究推薦等）、課名、系所、星期、門數與時段。
3. 程式逐欄核對計畫：學生沒說出的系所、學校、星期、門數或時段一律刪除（3B 模型常自行補上「臺大」或範例中的星期）。查他人資料與代為退選仍由本機防護攔下。
4. 核對後的計畫交給 PostgreSQL 唯讀工具執行。研究路徑的基礎、進階與研究專題來自審核過的路徑資料，「這學期可優先考慮」依修課紀錄、先修與開課班別計算，模型只負責理解問題，不產生課程內容。

### 驗證

以下指令用真實模型測試 115-1 查課與研究推薦，並比對 PostgreSQL 中的公開班別。回應必須帶有模型伺服器回報的 token 數，否則判定未呼叫模型。

```bash
sudo docker compose exec api python -m app.cli.verify_assistant
sudo docker compose exec api python -m app.cli.verify_assistant --connection-only   # 只檢查模型服務
```

通過時 API 容器的 `/tmp/assistant-verification.json` 會記錄公開課程結果、模型輸出的計畫與伺服器證據，不含學生課表或確認草案：

```bash
sudo docker compose cp api:/tmp/assistant-verification.json docs/assistant-verification.json
```

| reason_code | 處理方式 |
|---|---|
| `LLAMA_NOT_CONFIGURED` | 在 `.env` 設定 `LLAMA_BASE_URL`，重新建立 `api` 容器；只執行 `restart api` 不會更新 Compose 環境變數 |
| `LLAMA_UNREACHABLE` | 位址、防火牆或 Ollama 只監聽 127.0.0.1；執行 `python -m app.cli.verify_llama --server-only` 查看提示 |
| `LLAMA_TIMEOUT` | 第一次載入模型較慢，稍後重試或調高 `LLAMA_TIMEOUT_SECONDS` |
| `LLAMA_MODEL_UNAVAILABLE` | 在模型主機執行 `ollama pull llama3.2:3b` |
| `LLAMA_AUTH_FAILED`、`LLAMA_RATE_LIMITED`、`LLAMA_UNAVAILABLE` | 檢查 OpenAI 相容端點的金鑰或服務狀態 |
| `LLAMA_INVALID_OUTPUT` | 模型回傳的計畫無法解析；換個說法再試，若持續發生請確認模型是 `llama3.2:3b` |
| `CHAT_FAILED` | 以 request_id 對照 `sudo docker compose logs --tail 100 api` 查閱錯誤類別 |

### LLM 推論效能統計

兩個 Agent 每次呼叫 Llama（加退選意圖：英文 `english_intent`、中文 `chinese_intent`；查詢計畫 `course_plan`）都會自動記錄一筆效能資料到 `llm_inference_metrics`（migration `0007`），不記錄學生訊息、回覆或身分。資料來源是 Ollama 本身的量測：

| 項目 | 來源 |
|---|---|
| 等待時間 | API 送出請求到收到完整回覆（含網路與 JSON 解析），統計平均、p50 與 p95 |
| 載入 / 提示處理 / 生成時間 | `/api/chat` 回報的 `load_duration`、`prompt_eval_duration`、`eval_duration`；載入超過 500 ms 計為冷啟動，另成一組 |
| tokens 與快取 | `prompt_eval_count`、`prompt_eval_cached_count`（KV 快取重用的提示 token）、`eval_count` |
| 速度 | 生成 tok/s = `eval_count ÷ eval_duration`；提示處理 tok/s 只計完整處理提示詞（實際運算 64 個以上 token）的呼叫 |
| 快取命中率 | 系統提示詞相同時 Ollama 沿用 KV 快取，只處理新的問題文字；命中率 = `prompt_eval_cached_count ÷ prompt_eval_count`。實際使用多半命中，此時速度圖第二張改畫命中率 |
| 模型記憶體 | 每次呼叫成功後取樣 `/api/ps`：`size` 為模型總佔用，`size_vram` 為 GPU VRAM，兩者相減為系統 RAM；統計取樣次數與最小、平均、峰值 |
| 最大容量 | Ollama 不回報硬體，模型主機的 GPU VRAM 與系統 RAM 由 `LLM_HOST_VRAM_MB`、`LLM_HOST_RAM_MB`（MB）設定；API 主機 RAM 讀自 `/proc/meminfo` |
| API 程序記憶體 | API 程序的常駐記憶體（VmRSS），含預先載入的 Whisper |

**管理頁**：以 `admin` 登入 →「教務管理」→ 上方「功能」選單選「LLM 推論效能」（或按 `Alt + 7`），可選最近 1／7／30／90 天，查看各 Agent 摘要、長條圖（耗時拆解、速度、記憶體）與最近 20 次推論，並按「下載 CSV」取得逐次紀錄（UTF-8，Excel 可直接開啟）。

**報表檔（CSV＋長條圖＋Markdown）**：

```bash
# 匯出學生實際使用時的紀錄（預設最近 30 天）
sudo docker compose exec api python -m app.cli.llm_perf export --days 30 --out /tmp/llm-perf
# 固定題目基準測試：以兩個 Agent 的實際提示詞跑 6 題各 100 次，另量 100 次冷啟動
sudo docker compose exec api python -m app.cli.llm_perf benchmark --runs 100 --cold 100 --out /tmp/llm-perf
# 複製到工程目錄
sudo docker compose cp api:/tmp/llm-perf/. docs/perf/
```

每次執行產生 `*-raw.csv`（逐次）、`*-summary.csv`（每組摘要）、`*-latency.svg`、`*-speed.svg`、`*-memory.svg` 三張長條圖與 `*-report.md`。記憶體圖以「容量條」呈現：淺藍為最大容量、深藍為峰值用量，旁邊標出用量／容量與百分比，下方列出取樣次數與最小、平均、峰值。要畫出模型主機的容量，在 `.env` 加上（例：8 GB 顯示卡、16 GB 記憶體），重新部署即可；報表指令也可用 `--host-vram-mb`、`--host-ram-mb` 指定：

```ini
LLM_HOST_VRAM_MB=8192
LLM_HOST_RAM_MB=16384
```

Windows 主機可在 PowerShell 查詢：`nvidia-smi --query-gpu=name,memory.total --format=csv`（VRAM）與 `(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1MB`（RAM）。

基準測試預設 `--cache miss`：每次請求開頭加一行唯一編號，Ollama 無法沿用快取，每次都完整處理系統提示詞，所以每一組都量得到提示處理速度（耗時是未用快取的情況）。`--cache reuse` 送出與 Agent 相同的提示詞，量測實際使用時命中快取的耗時。`--cold N` 在 N 次呼叫前各卸載一次模型，100 次約需 8–10 分鐘，期間學生提問也會多等數秒，請在離峰時執行。`LLM_METRICS_ENABLED=false` 可停止記錄。

[docs/perf/](docs/perf/README.md) 是 2026-12-02 對 Windows 主機 Ollama 0.40.18（`llama3.2:3b`，Q4_K_M）的實測，每組 100 筆：實際使用時英文意圖平均 0.56 秒、中文查詢計畫 1.11 秒（提示詞快取命中 99%／89%），生成約 88–102 tok/s；基準測試每次完整處理提示詞，提示處理約 4,400–5,400 tok/s；冷啟動 100 次平均 4.3 秒；模型 2,442 MB 全部在 GPU VRAM（8 GB 的 30%），系統 RAM 0 MB。

![Agent 推論耗時拆解](docs/perf/llm-agent-calls-latency.svg)

### Agent 函式呼叫評估（BFCL）

依 BFCL 論文（Patil et al., ICML 2025）的類別、資料增強與評分規則，以 1,260 題評估兩個 Agent。分三層：模型・提示模式、模型・結構化模式、Agent 端到端（在隔離資料庫實際執行，並以理想模型對照）。Agent 端到端整體正確率 85.7%；3B 模型在「不該呼叫」類只有 27.5%，防護規則補到 100%。完整設計、結果、錯誤分析與重現方式見 [eval/bfcl/README.md](eval/bfcl/README.md)，程式在 `backend/app/cli/bfcl/`。

### 語音辨識（faster-whisper）

建置映像時會下載 `WHISPER_MODEL` 並放進映像，執行時設定 `HF_HUB_OFFLINE=1`，容器不需連外。預設 `base`：VM（4 核、2 執行緒）實測 4–13 秒的錄音約 0.7–1.8 秒轉寫完成，API 程序約多用 450 MB 記憶體。`small` 較準確，但約需 1 GB 記憶體、速度慢一倍，記憶體 4 GB 以上再考慮。

```ini
WHISPER_MODEL=base        # 改成 small 後需重新建置：sudo ./deploy.sh --skip-seed
WHISPER_CPU_THREADS=2     # 0 由 CTranslate2 自行決定
WHISPER_PRELOAD=true      # API 啟動後先在背景載入模型
```

轉寫提示詞包含選課常用語（加選、退選、試排、課號與班別），讓課號維持「CS101 A 班」的寫法；偶爾出現的簡體字以 OpenCC 轉成臺灣繁體。平均信心過低、文字重複或只是重述提示詞時回 `422 VOICE_UNCLEAR`，不會送出加選。模型載入失敗時回 `503 VOICE_UNAVAILABLE`，API 日誌只記錄錯誤類別（`whisper_preload_failed` 或 `voice_unavailable`）。

## 自動測試

### 後端與部署

後端測試使用獨立的 PostgreSQL 資料庫，名稱須以 `_test` 結尾。執行時會清空該測試資料庫的應用資料，並用虛構資料建立案例。

Compose 已啟動後，以下指令會使用 migration 角色建立並測試 `courses_test`。

```bash
sudo docker compose run --rm migrate python run_tests.py
```

本機 PostgreSQL 開發環境：

```bash
DATABASE_URL=postgresql+psycopg://course_migrator@127.0.0.1:55432/courses \
PUBLIC_DATABASE_URL=postgresql+psycopg://course_public:course_public@127.0.0.1:55432/courses \
.venv/bin/python backend/run_tests.py
```

教師規格驗收（AT-37–AT-45）在 `backend/tests/test_teacher_spec.py`。英文流程使用 `CHAT_STUB=true` 的固定意圖解析，經過與 Llama 相同的 LangGraph 防護、工具與交易；Llama 與 Gmail 的 HTTP 格式、錯誤與重試以模擬傳輸驗證。實機 Llama 與 Gmail 驗收請依[教師規格](#教師規格srs-40)的 `verify_llama`、`verify-email` 步驟另外執行。

部署腳本可用 `python3 -m unittest discover -s scripts/tests -v` 驗證。測試會使用模擬 Docker CLI。

### 瀏覽器

跨學期的瀏覽器測試會寫入選課、成績與容量資料。從專案根目錄以可使用 Docker daemon 的帳號執行下列 Bash 指令。它使用獨立的 Compose 專案、資料庫 volume 與連接埠，用固定意圖和 Mailpit 測試。每次執行都建立新的跨學期示範資料，結束時清理該次測試的容器與 volume。

```bash
(
  set -e
  export FRONTEND_PORT=18080 API_PORT=18000 MAILPIT_PORT=18025
  export APP_ORIGIN=http://localhost:18080 COOKIE_SECURE=false COMPOSE_PROFILES=
  export PUBLIC_INITIAL_TERM_ID= INITIAL_START_AT= INITIAL_END_AT=
  export ADD_DROP_START_AT= ADD_DROP_END_AT= CHAT_STUB=true WHISPER_PRELOAD=false
  export GMAIL_TRANSPORT=smtp SMTP_HOST=mailpit SMTP_PORT=1025 SMTP_STARTTLS=false
  export SMTP_USER= SMTP_PASSWORD= SMTP_FROM=courseflow@example.test

  e2e_compose=(docker compose --project-name "courseflow-e2e-${BASHPID}" --env-file .env.example)
  trap '"${e2e_compose[@]}" down --volumes' EXIT
  "${e2e_compose[@]}" up --build --wait
  "${e2e_compose[@]}" exec -T api python -c 'from app.cli.seed import seed; seed("add-drop", recommendation_demo=True, university_demo=True, include_demo_terms=True, teacher_demo=True)'

  (
    cd frontend
    npm ci
    npx playwright install chromium
    E2E_BASE_URL="$APP_ORIGIN" E2E_MAILPIT_URL="http://localhost:$MAILPIT_PORT" npm run test:e2e
  )
)
```

已有獨立測試環境時，可指向該前端的 `E2E_BASE_URL`，並從 `frontend/` 執行 `npm run test:e2e`。登入通知測試另需 `E2E_MAILPIT_URL`（該環境的 Mailpit 網址，且通知 Worker 寄到它）；未設定時略過。截圖存於 `frontend/test-results/`；`npm run build` 另會檢查 TypeScript 型別。

## 本機開發（Linux、不依賴 Docker daemon）

需要 Python 3.12、PostgreSQL 16（含 `pg_config`、`initdb`、`pg_ctl`）及 Node.js 22。初始化腳本會在專案內建立 `.venv` 與 `.runtime`。

```bash
./scripts/setup-local.sh add-drop
./scripts/run-local.sh
```

本機入口為 http://localhost:5173 與 http://localhost:8000/docs；資料庫使用 loopback 55432，資料存於 `.runtime/pgdata`。本機資料庫是展示用 trust 認證，僅監聽 `127.0.0.1`；Compose 則使用各用途的密碼角色。Ctrl+C 停止腳本啟動的應用程序，PostgreSQL 資料保留。

`.env` 有 Gmail API 設定時，本機 Worker 同樣經 Gmail API 寄信。只想預覽信件時設 `GMAIL_TRANSPORT=smtp`，並把 Mailpit 可執行檔放在 `.runtime/mailpit`，腳本會啟動 SMTP 1025 與 Web 8025，信會寄到這個 Mailpit。寄送失敗時依 Outbox 規則重試。

模型位址等設定可放入專案根目錄的 `.env`。測試用文字分類可用 `CHAT_STUB=true ./scripts/run-local.sh`。語音端點在本機以 faster-whisper 轉寫，第一次使用會把 `WHISPER_MODEL`（base 約 145 MB）下載到 Hugging Face 快取；整合測試以替身模型驗證轉寫狀態與繁體轉換。

若目前帳號無法讀取 `.env`，本機程序會改用環境變數及預設值。Compose 仍由執行部署的帳號讀取自己的環境檔。

## API 與專案結構

全部業務路由為 `/api/v1`，請參閱 `/docs` 與 `/openapi.json`。學生身分來自 HttpOnly Session。錯誤回傳 `code`、`message`、`request_id` 與必要的 `details`。加退選、草案確認及寄送課表需要 `Idempotency-Key`。前端會停用提交中的操作，遇到結果不明時保留原鍵與班別集合。

| API | 用途 |
|---|---|
| `GET /api/v1/schools`、`GET /api/v1/topics` | 提供公開查課的校系與主題選項。班別列表接受 `school_code` 和 `topic_code`。 |
| `POST /api/v1/me/terms/{term_id}/enrollments` | 網頁加選。`201` 回傳選課、剩餘名額、總學分、學分上限與確認信 `notification_id`。 |
| `POST /api/v1/chat` | 傳送 `message` 與 `term_id`。英文訊息走 Llama 3.2 3B 流程，成功時 `mode` 為 `add_course` 或 `drop_course`，`action.status` 為 `ENROLLED` 或 `DROPPED`。加退選帶 `Idempotency-Key`。從候選選班時附原指令與 `section_id`（`choice_action` 指出加選、退選或初選登記）。已選定研究方向後可用 `track_code` 接續試排。 |
| `GET /api/v1/instructor/terms/{term_id}/sections` | 該學期所有班別、授課老師、正式選課人數與初選待分發人數（`pending_count`）；`is_mine` 標示本人授課的班（排在最前面）。 |
| `GET /api/v1/instructor/terms/{term_id}/sections/{section_id}/roster` | 任一班 `ENROLLED` 學生的 `enrollment_id`、學號、姓名、`score` 與 `graded_at`；`pending_items` 列出初選待分發的學生（`application_id`、學號、姓名、登記時間、`score`、`graded_at`）；`can_grade` 表示能否登錄成績。 |
| `PUT /api/v1/instructor/terms/{term_id}/sections/{section_id}/roster/{enrollment_id}/grade` | 以 `{"score": 90.5}` 新增或更新成績（0–100，兩位小數），只限本人授課的班。相同分數重送回原成績。 |
| `PUT /api/v1/instructor/terms/{term_id}/sections/{section_id}/applications/{application_id}/grade` | 為初選登記、尚待分發的學生先登錄或修改成績（規則同上，`application_id` 取自名單的 `pending_items`）。已分發或已取消的登記回 `404 APPLICATION_NOT_FOUND`。分發錄取時成績轉到新的正式選課。 |
| `GET /api/v1/admin/notifications` | 管理員：不屬於學期的帳號通知（登入通知 `LOGIN_ALERT`）的寄送狀態、嘗試次數、錯誤代碼與 Gmail 訊息 ID，最新在前；`page`、`page_size`（最多 100）。學期通知仍用 `GET /api/v1/admin/terms/{term_id}/notifications`。 |
| `POST /api/v1/chat/voice` | 以 `multipart/form-data` 傳送 `audio`、`term_id` 並附 `Idempotency-Key`。可用 `track_code` 接續研究方向試排。回傳轉寫及與文字助理相同的結果。 |
| `POST /api/v1/me/terms/{term_id}/selection-plans/{plan_id}/confirm` | 只接受本人草案中的 1–5 班。`section_ids` 是確定送出的班別集合。任一班失敗時整批回滾，回應以 `details.section_id` 指出班別。 |
| `POST /api/v1/me/terms/{term_id}/timetable/email` | 將當下課表排入本人信箱的寄送佇列。`201` 回傳 `notification_id` 與 `deliverable`（`false` 表示信箱是測試網域又沒有展示信箱，不會寄出）。 |
| `PUT /api/v1/admin/terms/{term_id}/initial-application-limit` | 管理員：設定每班初選登記人數上限，`{"initial_application_ratio": 2.0}`（1.0～10.0、最多一位小數），`null` 為不限制。學期公開後仍可修改，只影響之後的登記；回傳學期資料。班別資料另附 `application_count`（初選待分發人數）與 `application_limit`（`floor(名額 × 倍數)`，不限制為 `null`），達上限時初選登記回 `409 APPLICATION_LIMIT_REACHED`。 |
| `GET /api/v1/admin/terms/{term_id}/students` | 管理員：該學期有修課資格的學生（學號、姓名、帳號、學校系所），附正式選課門數、學分、上限與初選待分發門數；`q` 依學號、姓名或帳號搜尋，`page`、`page_size`（最多 100）分頁。唯讀。 |
| `GET /api/v1/admin/terms/{term_id}/students/{student_id}/timetable` | 管理員：一位學生的課表，內容與學生「我的課表」相同（`items` 正式選課、`pending_items` 待分發、`total_credits`、`credit_limit`），另附 `student`。不需登入學生帳號，不寫入任何資料；查無此學期的學生回 `404 STUDENT_NOT_FOUND`。 |

### 程式導讀

| 想追蹤的流程 | 依執行順序閱讀 |
|---|---|
| 網頁加選 | [前端頁面與送出](frontend/src/App.tsx) → [學生 API](backend/app/api/student.py) → [選課交易](backend/app/services/registration.py) → [共用資格規則](backend/app/services/admission.py) |
| 助理加退選（中英文） | [對話 API](backend/app/api/chat.py) → [對話分流](backend/app/agent/chat.py) → [選課 LangGraph](backend/app/agent/registration_agent.py)（回覆語言與英文名稱：[i18n.py](backend/app/agent/i18n.py)）→ [選課交易](backend/app/services/registration.py) |
| 中英文查詢與研究試排 | [選課助理頁面](frontend/src/pages/chat/ChatPage.tsx) → [查詢 LangGraph](backend/app/agent/chat.py) → [課庫服務](backend/app/services/catalog.py)／[試排服務](backend/app/agent/recommendation.py) |
| Gmail 確認信 | [選課交易建立 Outbox](backend/app/services/registration.py) → [通知 Worker](backend/app/worker.py) → [Gmail API](backend/app/services/gmail.py) |
| 教師名單與成績 | [教師頁](frontend/src/pages/TeachingPage.tsx) → [教師 API](backend/app/api/instructor.py) → [名單與成績服務](backend/app/services/instructor.py) |
| 教務查看學生選課 | [學生選課面板](frontend/src/pages/admin/AdminStudents.tsx) → [教務 API](backend/app/api/admin.py) → [學生清單與課表](backend/app/services/admin.py)（課表內容共用 [registration.py](backend/app/services/registration.py) 的 `timetable_snapshot`） |

API 由 [main.py](backend/app/main.py) 掛載路由。資料表與約束見 [models.py](backend/app/core/models.py) 和 [Alembic migrations](backend/alembic/versions/)。部署與維運指令由 [deploy.sh](deploy.sh) 和 [`app.cli`](backend/app/cli/) 進入。需要查找其他元件時，可對照 [完整架構與交易邊界](docs/architecture.md)。

[架構、核心 ERD 與交易設計](docs/architecture.md)、[SQL 與 EXPLAIN ANALYZE BUFFERS](docs/results/explain.txt)、[效能數據](docs/results/performance.json)、[LLM 推論效能報表](docs/perf/README.md)、[課程查詢畫面](docs/images/desktop.png)、[手機畫面](docs/images/mobile.png)。

本版驗收紀錄見 [v3.6.10 驗證報告](docs/verification-v3.6.10.md)。各版本的驗收報告見[版本紀錄](#版本紀錄)。
