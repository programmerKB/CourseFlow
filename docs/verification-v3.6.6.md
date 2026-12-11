# CourseFlow v3.6.6 驗收：登入通知信

本文件記錄 v3.6.6 相對於 v3.6.5 的變更，依需求文件「新功能需求：登入通知信（Gmail）」實作。新增 migration `0009`，既有資料不變；`.env` 不需修改（新設定都有預設值）。v3.6.5 的驗收見 [v3.6.5 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.5/docs/verification-v3.6.5.md)。

## 與需求文件的差異

| 項目 | 需求文件 | 實作 | 理由 |
|---|---|---|---|
| Migration 編號 | `0008` | `0009` | 需求以 v3.6.4 為基準；`0008` 已由 v3.6.5 的 `application_grades` 使用 |
| `LOGIN_ALERT_TRUSTED_PROXIES` 預設 | Docker 與私有網段 | Docker 部署為 `frontend,https`（兩個 Nginx 容器，依名稱查出目前 IP）；本機執行為 `127.0.0.1,::1` | API 發布在 `127.0.0.1:8000`，從主機直接呼叫時連線來源是 Docker 閘道的私有位址；信任整個私有網段會讓驗收條件 4（偽造 `X-Real-IP` 不被採用）失效 |
| 裝置名稱解析 | 可用 `user-agents` 套件或自寫規則 | 自寫規則，不新增套件 | 只需作業系統、瀏覽器與裝置類型；不改動相依套件與映像檔 |
| 信中「不是本人」的處理 | 修改密碼／通知管理員 | 「請立即通知系統管理員重設密碼」 | 系統沒有使用者自行修改密碼的功能，密碼由管理員以 `manage` 重設 |
| `term_id` 為空或另開資料表 | 二選一 | `notification_outbox.term_id` 改為可為空 | 沿用同一個佇列的租約、重試、`retry-failed` 與寄送證據，不必維護兩套寄信流程 |
| `auth_sessions` 加 `ip`、`user_agent`（選做） | 選做 | 未加 | 目前沒有使用這些欄位的稽核畫面；每次登入的裝置與 IP 已留在該次通知的 payload |
| 英文版信件（選做） | 選做 | 未做 | 帳號沒有語言設定可依據 |
| 「每次成功登入」都寄信 | 每次 | 同一帳號從相同裝置與 IP 在 10 分鐘內再次登入不另寄；每個帳號每小時最多 10 封 | 否則反覆登入（或腳本）每次都寄一封，會灌爆信箱並耗盡 Gmail 每日寄信配額，連帶擋住選課確認等其他通知；換裝置或 IP 的登入仍立即通知 |

## 變更

| 檔案 | 變更 |
|---|---|
| `services/login_alert.py`（新增） | User-Agent 解析（Windows／macOS／iOS／iPadOS／Android／ChromeOS／Linux；Chrome／Edge／Firefox／Safari／Opera／Samsung Internet；桌機／手機／平板），Windows 10/11 依 `Sec-CH-UA-Platform-Version` 區分；控制字元移除並截斷 200 字。`client_ip` 只在連線來源屬於受信任代理（CIDR 或主機名稱，名稱查詢快取 30 秒）時採用 `X-Real-IP`，支援 IPv4、IPv6 與 IPv4-mapped。`network_label` 標註本機、本機（Docker 主機）、區域網路。`queue_login_alert` 檢查重複與每小時上限後寫入 Outbox，出錯不影響登入；`build_login_alert` 組出信件 |
| `api/auth.py` | 登入成功後在同一筆交易排入 `LOGIN_ALERT`（`event_key = login-alert:<Session 雜湊>`）；登入失敗在驗證時即拋出錯誤，不會寫入 |
| `worker.py` | `LOGIN_ALERT` 使用 `build_login_alert`，沿用 Gmail API／SMTP、收件人改寄規則與重試 |
| `alembic/versions/0009_login_alerts.py`（新增）、`core/models.py` | `notification_outbox.term_id` 可為空；登入通知依收件人的部分索引；已有登入通知時拒絕降級 |
| `api/admin.py`、`AdminNotifications.tsx`、`AdminPage.tsx` | 新增 `GET /admin/notifications`（`term_id` 為空的帳號通知）與「登入通知狀態」面板；學期通知列表不變 |
| `core/config.py`、`compose.yaml`、`.env.example` | `LOGIN_ALERT_ENABLED`（預設 `true`）、`LOGIN_ALERT_TRUSTED_PROXIES` |
| `nginx.site.conf` | 註明 `X-Real-IP` 會覆寫使用者自帶的值；加上 `Accept-CH: Sec-CH-UA-Platform-Version` |
| `nginx.https.conf` | `/api/` 與語音路徑直接轉給 API，附 `X-Real-IP`、`X-Forwarded-For`（原本經前端 Nginx 轉送，API 只看得到 HTTPS 容器的位址） |
| `tests/conftest.py` | 既有測試預設關閉登入通知（否則每次登入的通知會排在測試要檢查的通知之前）；登入通知測試自行開啟 |

## 複查修正

完成實作後再檢查設計與錯誤處理，修正下列問題：

| 問題 | 影響 | 修正 |
|---|---|---|
| 每次登入都排一封信，沒有任何上限 | 反覆登入可灌爆使用者信箱、耗盡 Gmail 配額，擋住其他通知 | 相同裝置與 IP 10 分鐘內不重寄；每帳號每小時最多 10 封（`recently_alerted`，以新的部分索引 `ix_outbox_login_alert_recipient` 查詢） |
| 排入通知發生例外會讓登入回傳 500 | 通知只是附加功能，卻能擋住所有人登入 | `queue_login_alert` 包在 savepoint 與例外處理內，失敗只寫 API 日誌，登入照常成功 |
| 每次登入都查詢所有受信任代理名稱，包括沒有 `--https` 時不存在的 `https` | 每次登入多一次（可能逾時的）DNS 查詢 | 先比對 CIDR，名稱依序查詢、找到即停止；查詢結果（包括查無此名）快取 30 秒 |
| VM 本機直接連 API 時，信中顯示 `172.x.0.1（區域網路）` | 使用者以為是區網其他電腦登入 | 依容器預設閘道辨識 Docker 主機，標註「本機（Docker 主機）」 |
| 管理頁只看得到「登入通知」與狀態 | 分不出是哪個帳號、哪個裝置 | `GET /admin/notifications` 加上 `recipient_login` 與 `detail`（裝置 · IP），面板顯示 |

## 驗收條件對照

| # | 條件 | 驗證 |
|---|---|---|
| 1 | 學生、教師、管理員各收到一封，裝置、IP、時間正確 | `test_every_successful_login_queues_one_alert_and_failures_queue_none`（三種角色、payload 欄位）、`test_worker_sends_the_alert_through_gmail_with_retry`（信件內容）；瀏覽器測試經 Mailpit 收到實際信件 |
| 2 | VM 本機與區網登入的 IP 不同且正確，不是 Nginx 容器 IP | `test_real_ip_comes_from_trusted_proxies_only`（來自 `frontend` 容器的請求採用 `X-Real-IP`，本機 `127.0.0.1`、區網 `192.168.252.1` 分別標註「本機」「區域網路」）。實際 VM 與 Windows 主機的登入請在部署後確認 |
| 3 | 帳密錯誤不寄信；同一 Session 不寄兩封 | 錯誤密碼與不存在的帳號不寫入 Outbox；每個 Session 一個 `event_key`，重複寫入被唯一約束拒絕；瀏覽器測試確認錯誤密碼後只收到一封；`test_repeated_logins_cannot_flood_the_inbox`（10 分鐘內重複、每小時上限、其他帳號不受影響）；`test_a_broken_alert_never_blocks_the_login` |
| 4 | 偽造 `X-Real-IP` 直接打 API 不被採用 | `test_forged_header_straight_to_the_api_is_ignored`（來源為 Docker 閘道 `172.18.0.1`，信中記錄的是 `172.18.0.1`） |
| 5 | `LOGIN_ALERT_ENABLED=false` 不寄信 | `test_disabled_login_alerts_send_nothing` |
| 6 | Gmail 暫時失敗依規則重試；管理頁看得到狀態與訊息 ID | 第一次 503 → `PENDING`、`GMAIL_UNAVAILABLE`，重試後 `SENT` 並保存 Gmail 訊息 ID；`test_admin_lists_login_alerts_apart_from_term_notices_and_can_retry`（管理 API、學期列表不混入、`retry-failed`） |
| 7 | 既有測試通過，新增後端與 Playwright 測試 | 見下方驗證 |
| 8 | README、版本號與驗證報告 | README「登入通知信」一節；版本 3.6.6 |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 299 passed，0 skipped（新增 38 項） |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端型別與編譯 | `npx tsc --noEmit`、`npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫、API、通知 Worker 與測試用 Mailpit，`E2E_MAILPIT_URL`） | 27 passed；測試期間 12 封登入通知全部 `SENT`，Mailpit 收到 12 封（重複登入依 10 分鐘規則不重寄） |
| Migration `0009` | 有登入通知時 `downgrade 0008`；清空後降級再 `upgrade head`；空資料庫 `upgrade head` → `downgrade 0005` → `upgrade head` | 有資料時拒絕並維持 `0009`；降級與升級（含部分索引）成功 |

Nginx 設定未在本機以 `nginx -t` 檢查（本機沒有 Nginx）；`deploy.sh --https` 部署時會先以 `nginx -t` 驗證 HTTPS 設定。

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`（使用 HTTPS 時加 `--https`），migration `0009` 會自動套用。之後用學生、教師、管理員各登入一次，並分別從 VM 本機與 Windows 主機登入，確認信中的 IP。
