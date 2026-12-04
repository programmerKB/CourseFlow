/** Administrator page (教務管理): term drafts, registration periods, sections, publishing, allocation,
 * email delivery status and the agents' LLM inference statistics. */
import { useEffect, useState, type FormEvent } from "react";
import { api, dateTime, type Page, type Registration, type Section, type Term } from "../../api";
import { Badge, Meetings, Modal, State } from "../../components/common";
import { message, type CatalogOptions, type Mutation } from "../../shared";
import LlmMetrics from "./LlmMetrics";
import SectionEditor from "./SectionEditor";

// Fixed hints for the email error codes the worker stores (no provider text is stored).
const GMAIL_HINTS: Record<string, string> = {
  SMTP_NOT_CONFIGURED: "尚未填寫 SMTP_USER 與 SMTP_PASSWORD（Gmail 應用程式密碼），填好後執行 manage retry-failed 重寄。",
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
};

const localInput = (s: string) =>
  new Date(new Date(s).getTime() + 8 * 3600000).toISOString().slice(0, 16);
export default function AdminPage({
  term,
  mutate,
  busy,
  revision,
  onRefresh,
  onSelect,
  onToast,
}: {
  term?: Term;
  mutate: Mutation;
  busy: boolean;
  revision: number;
  onRefresh: () => void;
  onSelect: (id?: string) => Promise<void>;
  onToast: (s: string) => void;
}) {
  const [options, setOptions] = useState<CatalogOptions | null>(null),
    [registration, setRegistration] = useState<Registration | null>(null),
    [sections, setSections] = useState<Page | null>(null),
    [page, setPage] = useState(1),
    [notes, setNotes] = useState<any[]>([]),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [termForm, setTermForm] = useState({
      code: "",
      start_date: "",
      end_date: "",
      allocation_seed: "ntust-demo-seed",
    }),
    [times, setTimes] = useState(["", "", "", ""]),
    [seed, setSeed] = useState(""),
    [editing, setEditing] = useState<Section | null | undefined>(undefined),
    [operation, setOperation] = useState<"publish" | "allocation" | null>(null);
  useEffect(() => {
    api<CatalogOptions>("/admin/catalog")
      .then(setOptions)
      .catch((e) => setError(message(e)));
  }, []);
  useEffect(() => setPage(1), [term?.id]);
  useEffect(() => {
    if (!term) return;
    let active = true;
    setLoading(true);
    setError("");
    Promise.all([
      api<Registration>(`/admin/terms/${term.id}/registration`),
      api<Page>(`/admin/terms/${term.id}/sections?page=${page}&page_size=50`),
      api<{ items: any[] }>(
        `/admin/terms/${term.id}/notifications?page_size=100`,
      ),
    ])
      .then(([r, s, n]) => {
        if (active) {
          setRegistration(r);
          setSections(s);
          setNotes(n.items);
          const init = r.periods.find((p) => p.kind === "INITIAL"),
            add = r.periods.find((p) => p.kind === "ADD_DROP");
          setTimes([
            init ? localInput(init.starts_at) : "",
            init ? localInput(init.ends_at) : "",
            add ? localInput(add.starts_at) : "",
            add ? localInput(add.ends_at) : "",
          ]);
          setSeed(term.allocation_seed);
        }
      })
      .catch((e) => {
        if (active) setError(message(e));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [term?.id, revision, page]);
  async function create(e: FormEvent) {
    e.preventDefault();
    try {
      const t = await mutate("/admin/terms", "POST", termForm);
      await onSelect(t.id);
      setTermForm({
        code: "",
        start_date: "",
        end_date: "",
        allocation_seed: "ntust-demo-seed",
      });
      onToast("學期草稿已建立。");
    } catch (e) {
      onToast(message(e));
    }
  }
  async function periods(e: FormEvent) {
    e.preventDefault();
    if (!term) return;
    try {
      await mutate(`/admin/terms/${term.id}/registration-periods`, "PUT", {
        periods: [
          {
            kind: "INITIAL",
            starts_at: times[0] + ":00+08:00",
            ends_at: times[1] + ":00+08:00",
          },
          {
            kind: "ADD_DROP",
            starts_at: times[2] + ":00+08:00",
            ends_at: times[3] + ":00+08:00",
          },
        ],
        allocation_seed: seed,
      });
      onRefresh();
      onToast("選課時段與分發種子已儲存。");
    } catch (e) {
      onToast(message(e));
    }
  }
  async function run() {
    if (!operation || !term) return;
    try {
      const data = await mutate(`/admin/terms/${term.id}/${operation}`, "POST");
      setOperation(null);
      onRefresh();
      await onSelect(term.id);
      onToast(
        operation === "allocation"
          ? `分發公布完成：錄取 ${data.accepted_count} 筆、未錄取 ${data.rejected_count} 筆。`
          : "課程目錄已公開。",
      );
    } catch (e) {
      onToast(message(e));
    }
  }
  return (
    <div className="admin-stack">
      <section className="panel">
        <div className="panel-title">
          <div>
            <h2>建立學期草稿</h2>
            <p>課程主檔、教師與學生修課資格由種子資料建立。</p>
          </div>
        </div>
        <form className="admin-form" onSubmit={create}>
          <div className="form-grid">
            <label>
              學期代碼
              <input
                required
                value={termForm.code}
                onChange={(e) =>
                  setTermForm({ ...termForm, code: e.target.value })
                }
                placeholder="例如 116-1"
              />
            </label>
            <label>
              分發種子
              <input
                required
                value={termForm.allocation_seed}
                onChange={(e) =>
                  setTermForm({ ...termForm, allocation_seed: e.target.value })
                }
              />
            </label>
            <label>
              學期開始日
              <input
                type="date"
                required
                value={termForm.start_date}
                onChange={(e) =>
                  setTermForm({ ...termForm, start_date: e.target.value })
                }
              />
            </label>
            <label>
              學期結束日
              <input
                type="date"
                required
                min={termForm.start_date}
                value={termForm.end_date}
                onChange={(e) =>
                  setTermForm({ ...termForm, end_date: e.target.value })
                }
              />
            </label>
          </div>
          <button className="primary" disabled={busy}>
            建立草稿
          </button>
        </form>
      </section>
      {term && (
        <State loading={loading} error={error} retry={onRefresh}>
          <section className="panel">
            <div className="panel-title">
              <div>
                <h2>{term.code} · 選課時程</h2>
                <p>臺北時間（UTC+8）；公開後固定時段與分發種子。</p>
              </div>
              <Badge>{term.catalog_published_at ? "已公開" : "草稿"}</Badge>
            </div>
            <form className="admin-form" onSubmit={periods}>
              <fieldset disabled={!!term.catalog_published_at || busy}>
                <div className="form-grid">
                  {["初選開始", "初選截止", "加退選開始", "加退選截止"].map(
                    (label, i) => (
                      <label key={label}>
                        {label}
                        <input
                          type="datetime-local"
                          required
                          value={times[i]}
                          onChange={(e) =>
                            setTimes((t) =>
                              t.map((v, j) => (i === j ? e.target.value : v)),
                            )
                          }
                        />
                      </label>
                    ),
                  )}
                  <label>
                    分發種子
                    <input
                      required
                      value={seed}
                      onChange={(e) => setSeed(e.target.value)}
                    />
                  </label>
                </div>
                <button className="primary">儲存時程</button>
              </fieldset>
            </form>
          </section>
          <section className="panel">
            <div className="panel-title">
              <div>
                <h2>開課班別</h2>
                <p>
                  {term.catalog_published_at
                    ? "公開後僅能調整容量，且不可低於目前有效選課人數。"
                    : "設定課程、教師、時段與先修條件。"}
                </p>
              </div>
              <button
                className="primary small"
                disabled={!!term.catalog_published_at || !options}
                onClick={() => setEditing(null)}
              >
                新增開課
              </button>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>課程 / 班別</th>
                    <th>教師 / 時段</th>
                    <th>已選 / 容量</th>
                    <th>狀態</th>
                    <th>管理</th>
                  </tr>
                </thead>
                <tbody>
                  {sections?.items.map((s) => (
                    <tr key={s.id}>
                      <td>
                        {s.code} {s.title}
                        <small>
                          班別 {s.section_no} · {s.credits} 學分
                        </small>
                      </td>
                      <td>
                        {s.instructor_name}
                        <Meetings items={s.meetings} />
                      </td>
                      <td>
                        {s.enrolled_count} / {s.capacity}
                      </td>
                      <td>
                        <Badge>{s.is_selectable ? "開放" : "未開放"}</Badge>
                      </td>
                      <td>
                        <button className="small" onClick={() => setEditing(s)}>
                          編輯{term.catalog_published_at ? "容量" : ""}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!sections?.items.length && (
              <div className="state">尚無開課班別</div>
            )}
            <div className="pagination">
              <span>共 {sections?.total || 0} 個班別</span>
              <div>
                <button
                  className="small"
                  disabled={page === 1}
                  onClick={() => setPage((p) => p - 1)}
                >
                  上一頁
                </button>
                {page}
                <button
                  className="small"
                  disabled={page * 50 >= (sections?.total || 0)}
                  onClick={() => setPage((p) => p + 1)}
                >
                  下一頁
                </button>
              </div>
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <div>
                <h2>公布與初選分發</h2>
                <p>分發、結果、正式選課及通知事件在同一交易公布。</p>
              </div>
            </div>
            <div className="admin-operations">
              <div>
                <h3>公開課程目錄</h3>
                <p>公開前確認所有班別都有合法且互不重疊的上課時段。</p>
                <button
                  disabled={busy || !!term.catalog_published_at}
                  onClick={() => setOperation("publish")}
                >
                  {term.catalog_published_at ? "目錄已公開" : "公開目錄"}
                </button>
              </div>
              <div>
                <h3>分發並公布</h3>
                <p>固定種子順序分發。重送會返回相同批次。</p>
                <button
                  className="primary"
                  disabled={busy || !term.catalog_published_at}
                  onClick={() => setOperation("allocation")}
                >
                  {registration?.allocation
                    ? "查詢既有分發批次"
                    : "執行分發並公布"}
                </button>
                {registration?.allocation && (
                  <p className="notice">
                    錄取 {registration.allocation.accepted_count} 筆 / 未錄取{" "}
                    {registration.allocation.rejected_count} 筆
                    <small>公布 {dateTime(registration.published_at)}</small>
                  </p>
                )}
              </div>
            </div>
          </section>
          <section className="panel">
            <div className="panel-title">
              <div>
                <h2>Email 通知狀態</h2>
                <p>最近 100 筆寄送紀錄 · 通知信經 Gmail 寄出（訊息 ID 以 smtp: 開頭為 Gmail SMTP，其餘為 Gmail API）</p>
              </div>
              <button className="small" onClick={onRefresh}>
                更新狀態
              </button>
            </div>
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
                  {notes.map((n) => (
                    <tr key={n.id}>
                      <td>
                        {{
                          ALLOCATION: "分發摘要",
                          TIMETABLE: "課表寄送",
                          INITIAL_RECEIPT: "初選登記確認",
                          REGISTRATION_CONFIRMATION: "選課確認信",
                          ENROLLED: "加選成功",
                          DROPPED: "退選成功",
                        }[n.type as string] || n.type}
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
            {!notes.length && <div className="state">尚無通知事件</div>}
          </section>
        </State>
      )}
      <LlmMetrics revision={revision} />
      {editing !== undefined && term && options && (
        <SectionEditor
          section={editing}
          term={term}
          options={options}
          busy={busy}
          mutate={mutate}
          onClose={() => setEditing(undefined)}
          onSaved={() => {
            setEditing(undefined);
            onRefresh();
            onToast("班別已儲存。");
          }}
          onError={onToast}
        />
      )}
      {operation && (
        <Modal
          title={
            operation === "allocation" ? "確認分發並公布" : "確認公開課程目錄"
          }
          onClose={() => {
            if (!busy) setOperation(null);
          }}
        >
          <div className="detail">
            <h3>{term?.code}</h3>
            <p>
              {operation === "allocation"
                ? "初選截止後可執行分發，公布後每位有結果的學生產生一封摘要通知。既有分發批次將直接返回。"
                : "公開後將固定選課時段、分發種子與班別條件，之後只可調整班別容量。"}
            </p>
          </div>
          <div className="modal-actions">
            <button disabled={busy} onClick={() => setOperation(null)}>
              返回
            </button>
            <button className="primary" disabled={busy} onClick={run}>
              {busy ? "處理中…" : "確認執行"}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
