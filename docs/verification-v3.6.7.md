# CourseFlow v3.6.7 驗收：登入失敗次數限制與登入過期處理

本文件記錄 v3.6.7 相對於 v3.6.6 的變更。這一版來自對 v3.6.6 的設計與錯誤檢查，修正 3 個問題；沒有新的 migration，既有資料不變，`.env` 不需修改。v3.6.6 的驗收見 [v3.6.6 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.6/docs/verification-v3.6.6.md)。

## 修正的問題

| # | 問題 | 影響 | 修正 |
|---|---|---|---|
| 1 | 登入失敗沒有次數限制 | 可無限次猜密碼；每次猜測都讓伺服器做一次 Argon2 運算，大量嘗試會拖慢所有人的登入 | 新增 `services/login_throttle.py`：同一帳號從同一 IP 15 分鐘內失敗 10 次、或同一 IP 失敗 100 次後，回 `429 LOGIN_RATE_LIMITED`（附 `retry_after_seconds`），被擋時不驗證密碼；登入成功清除該帳號的次數 |
| 2 | 使用中 Session 過期（24 小時）、在其他分頁登出或帳號被停用 | 畫面停在已登入狀態，按「登出」只顯示「登入已過期」，只能重新整理頁面 | `api.ts` 在非 `/auth/` 請求回 401 時發出 `SESSION_LOST_EVENT`；`App.tsx` 清除登入狀態、回到課程查詢並開啟登入視窗；登出遇到 401 也照常完成 |
| 3 | 選課 Agent 列出初選登記候選後，學生先在網頁取消了該筆登記，再點選候選 | Agent 回覆「已取消初選登記」，但實際上沒有取消任何登記 | `registration_agent.cancel_registration()` 在沒有待分發登記可取消時，改回「初選登記中沒有符合的班別」（`mode=clarify`，不帶 `action`） |

## 變更

| 檔案 | 變更 |
|---|---|
| `services/login_throttle.py`（新增） | 以滑動視窗記錄失敗時間（帳號＋IP、IP 兩種鍵），IP 沿用 `login_alert.client_ip`（只採用受信任代理的 `X-Real-IP`）；記錄超過 10,000 筆時清除過期項目 |
| `api/auth.py` | 登入前先檢查次數；只有 `INVALID_CREDENTIALS` 才計入失敗，登入成功清除帳號次數 |
| `agent/registration_agent.py` | 取消時找不到待分發登記就回覆 `not_pending`，不回報已取消 |
| `frontend/src/api.ts`、`App.tsx` | `SESSION_LOST_EVENT` 與 `signedOut()`（登出與登入過期共用） |
| `tests/conftest.py` | 每個測試前重設失敗次數 |
| README、需求說明書、架構文件 | 登入失敗限制的說明、`POST /auth/login` 的 429 契約；版本 3.6.7 |

## 已知限制

- 失敗次數記在 API 程序的記憶體中：重啟 API 會歸零，多個 API 程序之間不共用（目前部署只有一個 uvicorn 程序）。
- 同一個瀏覽器的兩個分頁登入不同帳號時，兩個分頁共用同一個 Session cookie，以最後登入的帳號為準。
- 過期的 `auth_sessions` 與已寄出的通知紀錄不會自動清除。
- Gmail 已收下信件但回應遺失時（例如逾時），重試可能重複寄出同一封；資料庫事件不會重複建立。

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 301 passed，0 skipped（新增 `test_password_guessing_is_refused_before_the_password_is_checked`、`test_one_address_guessing_many_accounts_is_limited`；英文初選取消測試加上已失效候選的情境） |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端型別與編譯 | `npx tsc --noEmit`、`npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫、API、通知 Worker 與測試用 Mailpit） | 28 passed（新增「使用中登入過期或登出時 Session 已失效，畫面回到未登入並可重新登入」） |
| 手動 | 對測試 API 以錯誤密碼連續登入 | 前 10 次 401，第 11 次 429、`retry_after_seconds` 900；其他帳號照常登入（200） |

新的 Agent 測試在修正前的程式碼上會失敗（回傳 `drop_course`），修正後通過。

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`（使用 HTTPS 時加 `--https`）。部署後可用錯誤密碼連續登入示範帳號 11 次，確認第 11 次顯示「登入失敗次數過多」；重啟 API（或等 15 分鐘）即可恢復。
