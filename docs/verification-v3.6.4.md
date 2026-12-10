# CourseFlow v3.6.4 驗收：所有帳號的通知信都寄得出去

本文件記錄 v3.6.4 相對於 v3.6.3 的變更。資料庫（migration `0007`）與 API 路徑不變，既有 `.env` 不需修改。v3.6.3 的驗收見 [v3.6.3 驗證報告](https://github.com/programmerKB/CourseFlow/blob/v3.6.3/docs/verification-v3.6.3.md)。

## 問題

種子資料的示範帳號（`student01`、`teacher-ntu-ee` 等）信箱是 `@example.test`。這是 RFC 2606 / RFC 6761 保留給測試的網域，世上沒有這種信箱。經 Gmail API 寄出後，Gmail 會把退信通知寄回寄件人，所以寄件人同時收到「寄件備份」和一封退信。

## 變更

| 檔案 | 變更 |
|---|---|
| `services/mailbox.py`（新增） | `recipient(address)` 決定實際收件人：真實信箱照原樣；保留網域（`.test`、`.example`、`.invalid`、`.localhost`、`example.com/net/org`）或格式不完整的信箱改寄展示信箱。展示信箱為 `DEMO_INBOX`，空白時為寄件人（Gmail API 的 `GMAIL_SENDER`，SMTP 的 `SMTP_FROM` 或 `SMTP_USER`）。Gmail 信箱用 `+帳號` 別名區分，例如 `you+student03@gmail.com`，全部進同一個收件匣。寄到本機 Mailpit（`mailpit`、`localhost`、`127.0.0.1`、`::1`）時照原址寄送 |
| `worker.py` | 寄信前呼叫 `recipient`。沒有展示信箱時不寄出，直接記為永久失敗 `RECIPIENT_UNDELIVERABLE`（不重試），日誌附處理方式 |
| `services/registration.py` | 「寄送課表」的回應新增 `deliverable`（這封信是否寄得出去） |
| `App.tsx` | `deliverable` 為 `false` 時提示帳號信箱是測試信箱、課表不會寄出 |
| `AdminNotifications.tsx` | 通知面板說明 `RECIPIENT_UNDELIVERABLE` 的處理方式 |
| `core/config.py`、`compose.yaml`、`.env.example` | 新增選填設定 `DEMO_INBOX`（預設空白） |
| README、需求說明書、架構 | 說明改寄規則、`DEMO_INBOX` 與 `RECIPIENT_UNDELIVERABLE` 的排除方式 |

`manage set-email` 設定的真實信箱不受影響；`manage verify-email --to` 仍寄到指定的地址。資料庫中的帳號信箱都沒有修改。

## 新增測試

| 測試 | 內容 |
|---|---|
| `test_email_delivery.py` | 各種保留網域與不完整地址在沒有展示信箱時不寄出；真實網域照原樣；`GMAIL_SENDER`（含顯示名稱、既有 `+` 別名）與 `DEMO_INBOX` 的改寄結果；Mailpit 預覽照原址 |
| `test_teacher_spec.py` | 經 Gmail API 寄出時，student01、student02 的信分別寄到寄件人的 `+student01`、`+student02` 別名；`set-email` 後寄到真實信箱；`DEMO_INBOX` 優先於寄件人；沒有展示信箱時記為 `RECIPIENT_UNDELIVERABLE` 且不呼叫 Gmail，用 `set-email` 改信箱後 `retry-failed` 可重寄；「寄送課表」回應的 `deliverable` |

## 驗證

| 範圍 | 指令 | 結果 |
|---|---|---|
| 後端（含 FFmpeg 語音測試） | `cd backend && python run_tests.py` | 259 passed，0 skipped |
| 部署腳本 | `python3 -m unittest discover -s scripts/tests` | 16 OK |
| 前端型別與編譯 | `npx tsc --noEmit`、`npm run build` | 成功 |
| 瀏覽器 | `npx playwright test`（隔離的測試資料庫與 API） | 24 passed |

## 部署

在既有部署目錄執行 `sudo ./deploy.sh --skip-seed`。之前因退信或測試信箱失敗的通知，可執行 `sudo docker compose exec api python -m app.cli.manage retry-failed --error RECIPIENT_UNDELIVERABLE` 重寄。
