// 【檔案用途】教務管理：上方「功能」下拉選單一次只顯示一個區塊（學生選課、開課班別、選課時程、
//   公布與初選分發、Email／登入通知、LLM 推論效能、建立學期草稿）；目前功能存在網址 ?admin=。
import { useEffect, useRef, useState, type Dispatch, type FormEvent, type SetStateAction } from "react";
import { dateTime, type Page, type Period, type Registration, type Section, type Term } from "../../api";
import { Badge, Meetings, Modal, State } from "../../components/common";
import { message, type CatalogOptions, type Mutation } from "../../shared";
import AdminNotifications, { type NotificationList } from "./AdminNotifications";
import AdminStudents from "./AdminStudents";
import LlmMetrics from "./LlmMetrics";
import SectionEditor from "./SectionEditor";
import { useAdminQuery } from "./useAdminQuery";

// 下拉選單的功能（順序即選單順序，也是 Alt + 1～8 的對應）；needsTerm：需要先選定學期。
export const ADMIN_PANELS = [
  { id: "students", label: "學生選課", needsTerm: true },
  { id: "sections", label: "開課班別", needsTerm: true },
  { id: "schedule", label: "選課時程", needsTerm: true },
  { id: "publish", label: "公布與初選分發", needsTerm: true },
  { id: "notifications", label: "Email 通知狀態", needsTerm: true },
  { id: "login-alerts", label: "登入通知狀態", needsTerm: false },
  { id: "llm", label: "LLM 推論效能", needsTerm: false },
  { id: "create-term", label: "建立學期草稿", needsTerm: false },
] as const;
export type AdminPanel = (typeof ADMIN_PANELS)[number]["id"];

// 網址的 ?admin= 無效或沒有時顯示「學生選課」。
function resolvePanel(value: string | null): AdminPanel {
  return ADMIN_PANELS.find((panel) => panel.id === value)?.id ?? "students";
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

// 「選課時程」尚未儲存的修改；切換功能時仍保留，換學期即失效。
type ScheduleDraft = { termId: string; times: string[]; seed: string };
// 「初選登記人數上限」尚未儲存的選擇（"" 為不限制）。
type LimitDraft = { termId: string; ratio: string };

export default function AdminPage({
  term,
  revision,
  panel: requestedPanel,
  onSelectPanel,
  ...actions
}: AdminActions & {
  term?: Term;
  revision: number;
  panel: string | null;
  onSelectPanel: (panel: AdminPanel, mode?: "push" | "replace") => void;
}) {
  const panel = resolvePanel(requestedPanel);
  const [termForm, setTermForm] = useState(TERM_FORM);
  const [scheduleDraft, setScheduleDraft] = useState<ScheduleDraft | null>(null);
  const [limitDraft, setLimitDraft] = useState<LimitDraft | null>(null);
  const [leaving, setLeaving] = useState<AdminPanel | null>(null);
  const top = useRef<HTMLDivElement>(null);
  const { busy, mutate, onReloadTerms, onToast } = actions;
  const draft = term && scheduleDraft?.termId === term.id ? scheduleDraft : null;
  // 選回已儲存的倍數不算修改。
  const limit = term && limitDraft?.termId === term.id
    && limitDraft.ratio !== ratioValue(term.initial_application_ratio) ? limitDraft : null;
  // 目前區塊是否有尚未儲存的編輯：切換前先確認。
  const dirty =
    (panel === "schedule" && (!!draft || !!limit)) ||
    (panel === "create-term" && (Object.keys(TERM_FORM) as (keyof typeof TERM_FORM)[])
      .some((key) => termForm[key] !== TERM_FORM[key]));

  function choose(next: AdminPanel) {
    if (next === panel) return;
    if (dirty) setLeaving(next);
    else onSelectPanel(next);
  }

  // 確認離開：捨棄目前區塊的未儲存編輯再切換。
  function leave() {
    if (!leaving) return;
    if (panel === "schedule") {
      setScheduleDraft(null);
      setLimitDraft(null);
    }
    if (panel === "create-term") setTermForm(TERM_FORM);
    onSelectPanel(leaving);
    setLeaving(null);
  }

  // 功能已由上一頁／下一頁切換時，關閉針對原區塊的離開確認，避免捨棄到別的區塊的編輯。
  useEffect(() => setLeaving(null), [panel]);

  // 切換功能後捲回區塊頂端（只在已捲過選單位置時往上捲）。
  useEffect(() => {
    const anchor = top.current;
    if (!anchor) return;
    const offset = anchor.getBoundingClientRect().top + scrollY;
    if (scrollY > offset) scrollTo({ top: offset });
  }, [panel]);

  // Alt + 1～8 直接切換功能（處理中或對話框開啟時不切換）。
  const shortcut = useRef<(event: KeyboardEvent) => void>(() => {});
  shortcut.current = (event) => {
    if (!event.altKey || event.ctrlKey || event.metaKey || busy || leaving) return;
    const index = /^Digit([1-8])$/.exec(event.code)?.[1];
    if (!index || document.querySelector("[role=dialog]")) return;
    event.preventDefault();
    choose(ADMIN_PANELS[Number(index) - 1].id);
  };
  useEffect(() => {
    const listener = (event: KeyboardEvent) => shortcut.current(event);
    addEventListener("keydown", listener);
    return () => removeEventListener("keydown", listener);
  }, []);

  async function create(event: FormEvent) {
    event.preventDefault();
    try {
      const created = await mutate<Term>("/admin/terms", "POST", termForm);
      await onReloadTerms(created.id);
      setTermForm(TERM_FORM);
      onToast("學期草稿已建立。");
      // 建立後直接切到新學期的「選課時程」接著設定時段。
      onSelectPanel("schedule", "replace");
    } catch (error) {
      onToast(message(error));
    }
  }

  const needsTerm = ADMIN_PANELS.find((item) => item.id === panel)!.needsTerm;

  return (
    <div className="admin-stack">
      <div ref={top} className="admin-anchor" aria-hidden="true" />
      <div className="admin-toolbar">
        <div className="admin-toolbar-field">
          <label htmlFor="admin-panel">功能</label>
          <select id="admin-panel" value={panel} onChange={(e) => choose(e.target.value as AdminPanel)}>
            {ADMIN_PANELS.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <span className="admin-toolbar-term">
          學期：{term ? `${term.code}${term.catalog_published_at ? "" : "（草稿）"}` : "尚無學期"}
        </span>
        <small className="admin-toolbar-hint">Alt + 1～8 快速切換</small>
      </div>
      {needsTerm && !term ? (
        <section className="panel">
          <div className="state">
            <h3>尚無學期</h3>
            <p>此功能需要先選定學期，請先建立學期草稿。</p>
            <button className="primary" onClick={() => choose("create-term")}>
              建立學期草稿
            </button>
          </div>
        </section>
      ) : (
        <>
          {panel === "students" && term && <AdminStudents key={term.id} term={term} revision={revision} />}
          {panel === "sections" && term && <SectionsPanel key={term.id} term={term} {...actions} />}
          {panel === "schedule" && term && (
            <SchedulePanel
              key={term.id}
              term={term}
              draft={draft}
              setDraft={setScheduleDraft}
              limit={limit}
              setLimit={setLimitDraft}
              {...actions}
            />
          )}
          {panel === "publish" && term && (
            <PublishPanel
              key={term.id}
              term={term}
              onDiscardSchedule={() => setScheduleDraft(null)}
              {...actions}
            />
          )}
          {panel === "notifications" && term && <TermNotifications key={term.id} term={term} />}
          {panel === "login-alerts" && <LoginAlerts revision={revision} />}
          {panel === "llm" && <LlmMetrics revision={revision} />}
          {panel === "create-term" && (
            <CreateTermPanel termForm={termForm} setTermForm={setTermForm} busy={busy} onSubmit={create} />
          )}
        </>
      )}
      {leaving && (
        <Modal title="尚未儲存的變更" onClose={() => setLeaving(null)}>
          <div className="detail">
            <p>有尚未儲存的變更，確定要離開嗎？</p>
          </div>
          <div className="modal-actions">
            <button onClick={() => setLeaving(null)}>留在此頁</button>
            <button className="danger" onClick={leave}>
              捨棄並離開
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

// 建立學期草稿。
function CreateTermPanel({
  termForm,
  setTermForm,
  busy,
  onSubmit,
}: {
  termForm: typeof TERM_FORM;
  setTermForm: Dispatch<SetStateAction<typeof TERM_FORM>>;
  busy: boolean;
  onSubmit: (event: FormEvent) => void;
}) {
  return (
    <section className="panel">
      <div className="panel-title">
        <div>
          <h2>建立學期草稿</h2>
          <p>課程主檔、教師與學生修課資格由種子資料建立。</p>
        </div>
      </div>
      <form className="admin-form" onSubmit={onSubmit} aria-label="建立學期草稿">
        <div className="form-grid">
          <label>
            學期代碼
            <input
              required
              value={termForm.code}
              onChange={(e) => setTermForm({ ...termForm, code: e.target.value })}
              placeholder="例如 116-1"
            />
          </label>
          <label>
            分發種子
            <input
              required
              value={termForm.allocation_seed}
              onChange={(e) => setTermForm({ ...termForm, allocation_seed: e.target.value })}
            />
          </label>
          <label>
            學期開始日
            <input
              type="date"
              required
              value={termForm.start_date}
              onChange={(e) => setTermForm({ ...termForm, start_date: e.target.value })}
            />
          </label>
          <label>
            學期結束日
            <input
              type="date"
              required
              min={termForm.start_date}
              value={termForm.end_date}
              onChange={(e) => setTermForm({ ...termForm, end_date: e.target.value })}
            />
          </label>
        </div>
        <button className="primary" disabled={busy}>
          建立草稿
        </button>
      </form>
    </section>
  );
}

// 本學期的 Email 通知狀態（選到才載入）。
function TermNotifications({ term }: { term: Term }) {
  const notifications = useAdminQuery<NotificationList>(`/admin/terms/${term.id}/notifications?page_size=100`);
  return <AdminNotifications {...notifications} />;
}

// 登入通知不屬於任何學期，沒有學期時也能查看。
function LoginAlerts({ revision }: { revision: number }) {
  const loginAlerts = useAdminQuery<NotificationList>("/admin/notifications?page_size=100", revision);
  return <AdminNotifications {...loginAlerts} title="登入通知狀態" headingId="login-alert-heading" />;
}

const PERIOD_KINDS = ["INITIAL", "ADD_DROP"] as const;
const SECTION_PAGE_SIZE = 50;

// 選課時程：初選與加退選時段、分發種子。未儲存的修改由 AdminPage 保管。
function SchedulePanel({
  term,
  draft,
  setDraft,
  limit,
  setLimit,
  mutate,
  busy,
  onReloadTerms,
  onToast,
}: AdminActions & {
  term: Term;
  draft: ScheduleDraft | null;
  setDraft: Dispatch<SetStateAction<ScheduleDraft | null>>;
  limit: LimitDraft | null;
  setLimit: Dispatch<SetStateAction<LimitDraft | null>>;
}) {
  const path = `/admin/terms/${term.id}`;
  const registration = useAdminQuery<Registration>(`${path}/registration`);
  const times = draft?.times ?? PERIOD_KINDS.flatMap((kind) => {
    const period = registration.data?.periods.find((item) => item.kind === kind);
    return period ? [localInput(period.starts_at), localInput(period.ends_at)] : ["", ""];
  });
  const seed = draft?.seed ?? term.allocation_seed;
  const savedRatio = ratioValue(term.initial_application_ratio);
  const ratio = limit?.ratio ?? savedRatio;
  // 透過 API 設定的其他倍數（例如 2.5）也列在選單裡。
  const ratios = savedRatio && !RATIOS.includes(savedRatio) ? [...RATIOS, savedRatio].sort((a, b) => +a - +b) : RATIOS;

  async function saveLimit(event: FormEvent) {
    event.preventDefault();
    try {
      await mutate(`${path}/initial-application-limit`, "PUT", {
        initial_application_ratio: ratio ? Number(ratio) : null,
      });
      await onReloadTerms();
      setLimit(null);
      onToast(ratio ? `初選登記人數上限已設為名額 × ${ratio} 倍。` : "已取消初選登記人數上限。");
    } catch (error) {
      onToast(message(error));
    }
  }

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

  return (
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
              {["初選開始", "初選截止", "加退選開始", "加退選截止"].map((label, i) => (
                <label key={label}>
                  {label}
                  <input
                    type="datetime-local"
                    required
                    value={times[i]}
                    onChange={(e) =>
                      setDraft({
                        termId: term.id,
                        seed,
                        times: times.map((value, index) => (index === i ? e.target.value : value)),
                      })
                    }
                  />
                </label>
              ))}
              <label>
                分發種子
                <input
                  required
                  value={seed}
                  onChange={(e) => setDraft({ termId: term.id, times, seed: e.target.value })}
                />
              </label>
            </div>
            <button className="primary">儲存時程</button>
          </fieldset>
        </form>
      </State>
      <form className="admin-form initial-limit-form" onSubmit={saveLimit} aria-label="初選登記人數上限">
        <h3>初選登記人數上限</h3>
        <p>
          每班初選登記人數最多為「名額 × 倍數」（無條件捨去），額滿後其他學生不能再登記該班；已登記的不受影響。
          學期公開後仍可調整，只在初選期間生效。
        </p>
        <fieldset disabled={busy}>
          <div className="form-grid">
            <label>
              每班登記上限
              <select value={ratio} onChange={(e) => setLimit({ termId: term.id, ratio: e.target.value })}>
                <option value="">不限制</option>
                {ratios.map((value) => (
                  <option key={value} value={value}>
                    名額 × {value} 倍
                  </option>
                ))}
              </select>
            </label>
          </div>
          <button className="primary">儲存上限</button>
        </fieldset>
      </form>
    </section>
  );
}

// 管理員可選的初選登記人數上限倍數。
const RATIOS = ["1.0", "1.5", "2.0", "3.0", "5.0"];

// API 回傳的倍數（數字或字串）→ 選單的值；null 為 ""（不限制）。
function ratioValue(value: Term["initial_application_ratio"]) {
  return value == null ? "" : Number(value).toFixed(1);
}

// 開課班別：分頁表格與班別編輯視窗；切換功能時整個區塊卸載，編輯視窗隨之關閉。
function SectionsPanel({ term, mutate, busy, onRefresh, onToast }: AdminActions & { term: Term }) {
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState<Section | null>();
  const options = useAdminQuery<CatalogOptions>("/admin/catalog");
  const sections = useAdminQuery<Page>(
    `/admin/terms/${term.id}/sections?page=${page}&page_size=${SECTION_PAGE_SIZE}`,
  );

  return (
    <>
      <section className="panel" aria-label="開課班別">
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
                      {s.application_limit != null && (
                        <small>
                          初選登記 {s.application_count ?? 0} / {s.application_limit}
                        </small>
                      )}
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
          {!sections.data?.items.length && <div className="state">尚無開課班別</div>}
          <div className="pagination">
            <span>共 {sections.data?.total || 0} 個班別</span>
            <div>
              <button className="small" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>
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
    </>
  );
}

// 公布與初選分發：公開課程目錄、執行分發並公布。
function PublishPanel({
  term,
  mutate,
  busy,
  onRefresh,
  onReloadTerms,
  onToast,
  onDiscardSchedule,
}: AdminActions & { term: Term; onDiscardSchedule: () => void }) {
  const [operation, setOperation] = useState<"publish" | "allocation" | null>(null);
  const path = `/admin/terms/${term.id}`;
  const registration = useAdminQuery<Registration>(`${path}/registration`);

  async function run() {
    if (!operation) return;
    try {
      if (operation === "allocation") {
        const result = await mutate<NonNullable<Registration["allocation"]>>(`${path}/allocation`, "POST");
        registration.refresh();
        onRefresh();
        onToast(`分發公布完成：錄取 ${result.accepted_count} 筆、未錄取 ${result.rejected_count} 筆。`);
      } else {
        await mutate(`${path}/publish`, "POST");
        registration.refresh();
        await onReloadTerms();
        // 公開後時段固定，未儲存的時程修改已無意義。
        onDiscardSchedule();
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
            <h2>公布與初選分發</h2>
            <p>分發、結果、正式選課及通知事件在同一交易公布。</p>
          </div>
        </div>
        <div className="admin-operations">
          <div>
            <h3>公開課程目錄</h3>
            <p>公開前確認所有班別都有合法且互不重疊的上課時段。</p>
            <button disabled={busy || !!term.catalog_published_at} onClick={() => setOperation("publish")}>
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
              {registration.data?.allocation ? "查詢既有分發批次" : "執行分發並公布"}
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
      {operation && (
        <Modal
          title={operation === "allocation" ? "確認分發並公布" : "確認公開課程目錄"}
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
