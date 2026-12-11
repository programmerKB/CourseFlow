// 【檔案用途】教務管理的「Email 通知狀態」面板：列出寄信紀錄與失敗原因；載入失敗時只影響此面板。
// 【對應老師需求】T-03 Gmail 確認信（查看是否寄出與錯誤提示）
// 【呼叫者】pages/admin/AdminPage.tsx
import { dateTime } from "../../api";
import { Badge, State } from "../../components/common";

// 一筆寄信紀錄（Outbox）。
type Notification = {
  id: string;
  type: string;
  status: string;
  attempt_count: number;
  next_attempt_at: string;
  sent_at: string | null;
  last_error: string | null;
  provider_message_id: string | null;
  // 帳號通知（登入通知）另附收件帳號與登入的裝置、IP。
  recipient_login?: string;
  detail?: string;
};

// GET /admin/terms/{id}/notifications 的回應。
export type NotificationList = { items: Notification[] };

const NOTIFICATION_LABELS: Record<string, string> = {
  ALLOCATION: "分發摘要",
  TIMETABLE: "課表寄送",
  INITIAL_RECEIPT: "初選登記確認",
  REGISTRATION_CONFIRMATION: "選課確認信",
  ENROLLED: "加選成功",
  DROPPED: "退選成功",
  LOGIN_ALERT: "登入通知",
};

// 對應 Worker 儲存的寄信錯誤代碼。
const GMAIL_HINTS: Record<string, string> = {
  SMTP_NOT_CONFIGURED: "尚未填寫 SMTP_USER 與 SMTP_PASSWORD（Gmail 應用程式密碼），填好後執行 manage retry-failed 重寄。",
  SMTP_AUTH_TLS_REQUIRED: "SMTP 帳密登入需要加密連線。請啟用 STARTTLS 或設定 465 埠，再重試寄送。",
  SMTP_AUTH_FAILED: "Gmail 拒絕登入：SMTP_PASSWORD 須是 16 碼應用程式密碼，修正後執行 manage retry-failed 重寄。",
  SMTP_UNREACHABLE: "連不到 SMTP 伺服器，稍後自動重試；請核對 SMTP_HOST 與 SMTP_PORT。",
  SMTP_STARTTLS_UNSUPPORTED: "伺服器不支援 STARTTLS，請核對 SMTP_HOST、SMTP_PORT 與 SMTP_STARTTLS。",
  SMTP_AUTH_UNSUPPORTED: "伺服器不支援帳密登入；寄真實郵件請改用 smtp.gmail.com。",
  GMAIL_NOT_CONFIGURED: "尚未設定 Gmail API。設定 GMAIL_* 後執行 manage retry-failed 重寄。",
  GMAIL_AUTH_FAILED: "OAuth 授權無效或已撤銷，請重新取得 refresh token。",
  GMAIL_API_DISABLED: "OAuth 用戶端所屬專案未啟用 Gmail API，啟用後執行 manage retry-failed 重寄。",
  GMAIL_SCOPE_MISSING: "授權未包含寄信權限，重跑 gmail-oauth.py 並勾選「代表您傳送電子郵件」。",
  GMAIL_FORBIDDEN: "Google 拒絕寄信：確認已啟用 Gmail API，且 GMAIL_SENDER 是授權帳號。",
  GMAIL_REJECTED: "Gmail 拒絕此信，請檢查收件信箱。",
  GMAIL_RATE_LIMITED: "超過 Gmail 寄信上限，稍後自動重試。",
  GMAIL_TIMEOUT: "連線逾時，稍後自動重試。",
  GMAIL_UNAVAILABLE: "Gmail API 暫時無法使用，稍後自動重試。",
  RECIPIENT_UNDELIVERABLE:
    "收件信箱是 @example.test 這類測試信箱，也沒有展示信箱可改寄，所以沒有寄出。設定 GMAIL_SENDER 或 DEMO_INBOX，或用 manage set-email 改信箱後，執行 manage retry-failed --error RECIPIENT_UNDELIVERABLE 重寄。",
};

// 「Email 通知狀態」面板：自己處理載入中、錯誤與重試，不影響時程與班別面板。
// 學期通知與帳號通知（登入通知）各用一個面板，以 title 區分。
export default function AdminNotifications({
  data,
  loading,
  error,
  refresh,
  title = "Email 通知狀態",
  headingId = "notification-heading",
}: {
  data?: NotificationList;
  loading: boolean;
  error?: string;
  refresh: () => void;
  title?: string;
  headingId?: string;
}) {
  const notes = data?.items;
  return (
    <section className="panel" aria-labelledby={headingId}>
      <div className="panel-title">
        <div>
          <h2 id={headingId}>{title}</h2>
          <p>最近 100 筆寄送紀錄 · 通知信經 Gmail 寄出（訊息 ID 以 smtp: 開頭為 Gmail SMTP，其餘為 Gmail API）</p>
        </div>
        <button className="small" onClick={refresh}>
          更新狀態
        </button>
      </div>
      <State loading={loading} error={error} retry={refresh}>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>事件</th>
                <th>狀態</th>
                <th>嘗試次數</th>
                <th>寄送時間 / 下次嘗試</th>
                <th>錯誤摘要</th>
                <th>訊息 ID</th>
              </tr>
            </thead>
            <tbody>
              {notes?.map((n) => (
                <tr key={n.id}>
                  <td>
                    {NOTIFICATION_LABELS[n.type] || n.type}
                    {n.recipient_login && <small>帳號 {n.recipient_login}</small>}
                    {n.detail && <small>{n.detail}</small>}
                    <small>{n.id.slice(0, 8)}</small>
                  </td>
                  <td>
                    <Badge status={n.status}>{n.status === "PENDING" ? "等待寄送" : undefined}</Badge>
                  </td>
                  <td>{n.attempt_count} / 3</td>
                  <td>{dateTime(n.sent_at || n.next_attempt_at)}</td>
                  <td>
                    {n.last_error || "—"}
                    {n.last_error && GMAIL_HINTS[n.last_error] && <small>{GMAIL_HINTS[n.last_error]}</small>}
                  </td>
                  <td>{n.provider_message_id || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!notes?.length && <div className="state">尚無通知事件</div>}
      </State>
    </section>
  );
}
