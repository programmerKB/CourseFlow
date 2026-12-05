// 【檔案用途】學期草稿、選課時程與班別、分發、通知及推論效能。
import { useEffect, useState, type FormEvent } from "react";
import { api, dateTime, type Page, type Period, type Registration, type Section, type Term } from "../../api";
import { Badge, Meetings, Modal, State } from "../../components/common";
import { message, type CatalogOptions, type Mutation } from "../../shared";
import AdminNotifications, { type NotificationList } from "./AdminNotifications";
import LlmMetrics from "./LlmMetrics";
import SectionEditor from "./SectionEditor";

type QueryResult<T> = { path: string } & ({ data: T; error?: never } | { data?: never; error: string });

// Each panel can retry independently. Ignore results from an earlier selection or request.
function useAdminQuery<T>(path: string) {
  const [result, setResult] = useState<QueryResult<T>>();
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api<T>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setResult({ path, data });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ path, error: message(error) });
      });
    return () => controller.abort();
  }, [path, revision]);

  const current = result?.path === path ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    loading: !current,
    refresh() {
      setResult(undefined);
      setRevision((value) => value + 1);
    },
  };
}

// UTC 時間轉換為臺北時間的 datetime-local 輸入值。
function localInput(value: string) {
  return new Date(new Date(value).getTime() + 8 * 3600000).toISOString().slice(0, 16);
}

const TERM_FORM = { code: "", start_date: "", end_date: "", allocation_seed: "ntust-demo-seed" };

type AdminActions = {
  mutate: Mutation;
  busy: boolean;
  onRefresh: () => void;
  onReloadTerms: (id?: string) => Promise<void>;
  onToast: (message: string) => void;
};

export default function AdminPage({
  term,
  revision,
  ...actions
}: AdminActions & { term?: Term; revision: number }) {
  const [termForm, setTermForm] = useState(TERM_FORM);
  const { busy, mutate, onReloadTerms, onToast } = actions;
  const options = useAdminQuery<CatalogOptions>("/admin/catalog");

  async function create(event: FormEvent) {
    event.preventDefault();
    try {
      const created = await mutate<Term>("/admin/terms", "POST", termForm);
      await onReloadTerms(created.id);
      setTermForm(TERM_FORM);
      onToast("學期草稿已建立。");
    } catch (error) {
      onToast(message(error));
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
      {term && <AdminTerm key={term.id} term={term} options={options} {...actions} />}
      <LlmMetrics revision={revision} />
    </div>
  );
}

const PERIOD_KINDS = ["INITIAL", "ADD_DROP"] as const;
const SECTION_PAGE_SIZE = 50;

function AdminTerm({
  term,
  options,
  mutate,
  busy,
  onRefresh,
  onReloadTerms,
  onToast,
}: AdminActions & { term: Term; options: ReturnType<typeof useAdminQuery<CatalogOptions>> }) {
  const [page, setPage] = useState(1);
  const [draft, setDraft] = useState<{ times: string[]; seed: string } | null>(null);
  const [editing, setEditing] = useState<Section | null>();
  const [operation, setOperation] = useState<"publish" | "allocation" | null>(null);
  const path = `/admin/terms/${term.id}`;
  const registration = useAdminQuery<Registration>(`${path}/registration`);
  const sections = useAdminQuery<Page>(`${path}/sections?page=${page}&page_size=${SECTION_PAGE_SIZE}`);
  const notifications = useAdminQuery<NotificationList>(`${path}/notifications?page_size=100`);
  const times = draft?.times ?? PERIOD_KINDS.flatMap((kind) => {
    const period = registration.data?.periods.find((item) => item.kind === kind);
    return period ? [localInput(period.starts_at), localInput(period.ends_at)] : ["", ""];
  });
  const seed = draft?.seed ?? term.allocation_seed;

  async function savePeriods(event: FormEvent) {
    event.preventDefault();
    const periods = PERIOD_KINDS.map((kind, index): Period => ({
      kind,
      starts_at: times[index * 2] + ":00+08:00",
      ends_at: times[index * 2 + 1] + ":00+08:00",
    }));
    try {
      await mutate(`${path}/registration-periods`, "PUT", { periods, allocation_seed: seed });
      registration.refresh();
      // Reload the term to pick up the saved allocation seed before dropping the draft.
      await onReloadTerms();
      setDraft(null);
      onToast("選課時段與分發種子已儲存。");
    } catch (error) {
      onToast(message(error));
    }
  }

  async function run() {
    if (!operation) return;
    try {
      if (operation === "allocation") {
        const result = await mutate<NonNullable<Registration["allocation"]>>(`${path}/allocation`, "POST");
        notifications.refresh();
        sections.refresh();
        registration.refresh();
        onRefresh();
        onToast(`分發公布完成：錄取 ${result.accepted_count} 筆、未錄取 ${result.rejected_count} 筆。`);
      } else {
        await mutate(`${path}/publish`, "POST");
        registration.refresh();
        await onReloadTerms();
        setDraft(null);
        onToast("課程目錄已公開。");
      }
      setOperation(null);
    } catch (error) {
      onToast(message(error));
    }
  }

  return (
    <>
      <section className="panel">
        <div className="panel-title">
          <div>
            <h2>{term.code} · 選課時程</h2>
            <p>臺北時間（UTC+8）；公開後固定時段與分發種子。</p>
          </div>
          <Badge>{term.catalog_published_at ? "已公開" : "草稿"}</Badge>
        </div>
        <State loading={registration.loading} error={registration.error} retry={registration.refresh}>
          <form className="admin-form" onSubmit={savePeriods} aria-label="選課時程">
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
                          setDraft({ seed, times: times.map((value, index) => index === i ? e.target.value : value) })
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
                    onChange={(e) => setDraft({ times, seed: e.target.value })}
                  />
                </label>
              </div>
              <button className="primary">儲存時程</button>
            </fieldset>
          </form>
        </State>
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
            disabled={!!term.catalog_published_at || !options.data}
            onClick={() => setEditing(null)}
          >
            新增開課
          </button>
        </div>
        {options.error && <State error={options.error} retry={options.refresh}>{null}</State>}
        <State loading={sections.loading} error={sections.error} retry={sections.refresh}>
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
                {sections.data?.items.map((s) => (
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
                      <button className="small" disabled={!options.data} onClick={() => setEditing(s)}>
                        編輯{term.catalog_published_at ? "容量" : ""}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!sections.data?.items.length && (
            <div className="state">尚無開課班別</div>
          )}
          <div className="pagination">
            <span>共 {sections.data?.total || 0} 個班別</span>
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
                disabled={page * SECTION_PAGE_SIZE >= (sections.data?.total || 0)}
                onClick={() => setPage((p) => p + 1)}
              >
                下一頁
              </button>
            </div>
          </div>
        </State>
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
              {registration.data?.allocation
                ? "查詢既有分發批次"
                : "執行分發並公布"}
            </button>
            {registration.data?.allocation && (
              <p className="notice">
                錄取 {registration.data.allocation.accepted_count} 筆 / 未錄取{" "}
                {registration.data.allocation.rejected_count} 筆
                <small>公布 {dateTime(registration.data.published_at)}</small>
              </p>
            )}
          </div>
        </div>
      </section>
      <AdminNotifications {...notifications} />
      {editing !== undefined && options.data && (
        <SectionEditor
          section={editing}
          term={term}
          options={options.data}
          busy={busy}
          mutate={mutate}
          onClose={() => setEditing(undefined)}
          onSaved={() => {
            setEditing(undefined);
            sections.refresh();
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
            <h3>{term.code}</h3>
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
    </>
  );
}
