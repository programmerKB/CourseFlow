// 【檔案用途】前端主程式（外殼）：保存所有頁面共用的狀態、載入資料、執行選課動作，
//   再組合側邊欄、頂端列、目前頁面與對話框。讀前端程式建議從這個檔案開始。
// 【資料流】網頁選課操作 → mutate() → api.ts 呼叫後端 → 更新各頁共用的選課狀態
/**
 * Application shell: holds the shared state (user, term, catalog, personal data), loads data,
 * performs the registration actions and renders the layout with the current page and dialogs.
 *
 *   components/  Sidebar, Topbar, dialogs and the shared UI pieces (Badge, State, Modal, Meetings)
 *   pages/       one component per page: courses, applications, timetable, chat, rules,
 *                teaching (instructors) and admin
 *   shared.ts    types, constants and helpers used across these files
 *   api.ts       API client, response types and formatting helpers
 */
import {
  useState,
  useEffect,
  useLayoutEffect,
  useRef,
  useCallback,
  type FormEvent,
} from "react";
import {
  api,
  ApiError,
  PHASES,
  SESSION_LOST_EVENT,
  newRequestKey,
  type User,
  type Term,
  type Section,
  type Application,
  type Timetable,
  type Registration,
  type Page,
  type Source,
  type Department,
  type School,
  type Topic,
  type Eligibility,
} from "./api";
import { Badge, State } from "./components/common";
import ConfirmDialog from "./components/ConfirmDialog";
import LoginDialog from "./components/LoginDialog";
import SectionDialog from "./components/SectionDialog";
import Sidebar from "./components/Sidebar";
import Topbar from "./components/Topbar";
import AdminPage from "./pages/admin/AdminPage";
import ApplicationsPage from "./pages/ApplicationsPage";
import ChatPage from "./pages/chat/ChatPage";
import CoursesPage from "./pages/CoursesPage";
import RulesPage from "./pages/RulesPage";
import TeachingPage from "./pages/TeachingPage";
import TimetablePage from "./pages/TimetablePage";
import {
  EMPTY_FILTERS,
  NAV,
  applicationsFull,
  message,
  type Confirmation,
  type View,
} from "./shared";
import { useCourseLocation } from "./useCourseLocation";

// 整個網站的根元件。
export default function App() {
  // ── 共用狀態（useState）：資料放在這裡，再用 props 傳給各頁面 ──
  const [user, setUser] = useState<User | null>(null),
    [terms, setTerms] = useState<Term[]>([]),
    [boot, setBoot] = useState(true),
    [baseError, setBaseError] = useState("");
  const {
    view, term, termId, sectionId, adminPanel,
    navigate, selectTerm, selectAdminPanel, openSection, closeSection, openSource,
  } =
    useCourseLocation(terms, boot);
  const [reg, setReg] = useState<Registration | null>(null),
    [revision, setRevision] = useState(0),
    [regError, setRegError] = useState(""),
    [toast, setToast] = useState(""),
    [busy, setBusy] = useState(false);
  const [loginOpen, setLoginOpen] = useState(false),
    [login, setLogin] = useState("student01"),
    [password, setPassword] = useState(""),
    [loginError, setLoginError] = useState("");
  const [filters, setFilters] = useState(EMPTY_FILTERS),
    [debounced, setDebounced] = useState(filters),
    [page, setPage] = useState(1),
    [departments, setDepartments] = useState<Department[]>([]),
    [schools, setSchools] = useState<School[]>([]),
    [topics, setTopics] = useState<Topic[]>([]);
  const [catalog, setCatalog] = useState<Page | null>(null),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [apps, setApps] = useState<Application[]>([]),
    [table, setTable] = useState<Timetable | null>(null),
    [personalLoading, setPersonalLoading] = useState(false),
    [personalError, setPersonalError] = useState("");
  const [detail, setDetail] = useState<Section | null>(null),
    [detailError, setDetailError] = useState(""),
    [check, setCheck] = useState<Eligibility | null>(null),
    [checking, setChecking] = useState(false);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  // 教師在課程查詢按「查看修課名單」時要在「我的授課」打開的班別；打開後即清除。
  const [rosterTarget, setRosterTarget] = useState<{ sectionId: string; at: number } | null>(null);
  const clearRosterTarget = useCallback(() => setRosterTarget(null), []);
  const eligibilityRequest = useRef<AbortController | null>(null);
  const pendingKeys = useRef(new Map<string, string>()),
    operations = useRef(new Set<string>());
  // 由狀態算出的值：目前學期、登入者角色（學生 / 教師 / 管理員）。
  const student = user?.role === "STUDENT",
    instructor = user?.role === "INSTRUCTOR",
    admin = user?.role === "ADMIN";
  // 側邊欄項目依角色不同：教師多「我的授課」、管理員多「教務管理」。
  const navItems: { id: View; label: string; icon: string }[] = instructor
    ? [NAV[0], { id: "teaching", label: "我的授課", icon: "✎" }, NAV[NAV.length - 1]]
    : [...NAV, ...(admin ? [{ id: "admin" as View, label: "教務管理", icon: "⚙" }] : [])];
  const viewLabel =
    view === "admin" ? "教務管理" : view === "teaching" ? "我的授課" : NAV.find((n) => n.id === view)?.label;
  // 重新載入資料（遞增 revision，相關的 useEffect 會重新執行）。
  const refresh = () => setRevision((x) => x + 1);
  function openChatSource(source: Source) {
    if (!openSource(source)) setToast("這個學期目前無法瀏覽。");
  }

  // 管理員可切換到剛建立的草稿學期。
  async function loadTerms(knownUser: User | null, selected?: string) {
    const list = await api<Term[]>(knownUser?.role === "ADMIN" ? "/admin/terms" : "/terms");
    setTerms(list);
    if (selected && list.some((entry) => entry.id === selected)) selectTerm(selected);
  }
  // 第一次開啟網站：查目前登入者 → 載入學期、系所、學校、主題
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const who = await api<User>("/auth/me").catch((e) => {
          if (e instanceof ApiError && e.status === 401) return null;
          throw e;
        });
        if (!active) return;
        setUser(who);
        const [, departments, schools, topics] = await Promise.all([
          loadTerms(who), api<Department[]>("/departments"), api<School[]>("/schools"), api<Topic[]>("/topics"),
        ]);
        if (active) {
          setDepartments(departments);
          setSchools(schools);
          setTopics(topics);
        }
      } catch (e) {
        if (active) setBaseError(message(e));
      } finally {
        if (active) setBoot(false);
      }
    })();
    return () => {
      active = false;
    };
  }, []);
  // 查課篩選條件停止輸入 0.3 秒後才查詢（避免每打一個字就查一次）
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(filters);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [filters]);
  // 記住上次選的學期
  useEffect(() => {
    if (termId) localStorage.setItem("course-term", termId);
  }, [termId]);
  // 切換學期時清空課程列表
  useLayoutEffect(() => {
    setCatalog(null);
    setPage(1);
  }, [termId]);
  // 切換學期或帳號時清空個人選課資料。
  useLayoutEffect(() => {
    setApps([]);
    setTable(null);
    setConfirmation(null);
  }, [termId, user?.id]);
  // 載入學期的選課階段（初選 / 待分發 / 加退選…）
  useEffect(() => {
    if (!termId) return;
    let active = true;
    setReg(null);
    setRegError("");
    api<Registration>(`${admin ? "/admin" : ""}/terms/${termId}/registration`)
      .then((v) => {
        if (active) setReg(v);
      })
      .catch((e) => {
        if (active) setRegError(message(e));
      });
    return () => {
      active = false;
    };
  }, [termId, revision, admin]);
  // 每 30 秒重新整理一次（名額與階段可能改變）
  useEffect(() => {
    if (view === "admin") return;
    const timer = setInterval(refresh, 30000);
    return () => clearInterval(timer);
  }, [view]);
  // 課程查詢頁：依篩選條件與頁碼載入班別列表
  useEffect(() => {
    if (!termId || view !== "courses") return;
    const control = new AbortController();
    setLoading(true);
    setError("");
    const params = new URLSearchParams({
      page: String(page),
      page_size: "20",
      ...Object.fromEntries(Object.entries(debounced).filter(([, v]) => v)),
    });
    const path = `${admin ? "/admin" : ""}/terms/${termId}/sections?${params}`;
    api<Page>(path, { signal: control.signal })
      .then((value) => {
        if (!control.signal.aborted) setCatalog(value);
      })
      .catch((e) => {
        if (!control.signal.aborted) setError(message(e));
      })
      .finally(() => {
        if (!control.signal.aborted) setLoading(false);
      });
    return () => control.abort();
  }, [
    termId,
    debounced,
    page,
    revision,
    view,
    admin,
  ]);
  // 學生登入後：載入我的選課（初選登記）與我的課表
  useEffect(() => {
    if (!termId || !student) {
      setApps([]);
      setTable(null);
      return;
    }
    let active = true;
    setPersonalLoading(true);
    setPersonalError("");
    Promise.all([
      api<{ items: Application[] }>(`/me/terms/${termId}/applications`),
      api<Timetable>(`/me/terms/${termId}/timetable`),
    ])
      .then(([a, t]) => {
        if (active) {
          setApps(a.items);
          setTable(t);
        }
      })
      .catch((e) => {
        if (active) setPersonalError(message(e));
      })
      .finally(() => {
        if (active) setPersonalLoading(false);
      });
    return () => {
      active = false;
    };
  }, [termId, user?.id, revision]);
  // 換班別時清除上一次的資格檢查結果
  useLayoutEffect(() => {
    setCheck(null);
    setChecking(false);
    return () => {
      eligibilityRequest.current?.abort();
      eligibilityRequest.current = null;
    };
  }, [sectionId, termId, user?.id, revision]);
  // 開啟班別詳情：載入該班別的完整資料
  useLayoutEffect(() => {
    const control = new AbortController();
    setDetail(null);
    setDetailError("");
    if (!sectionId || !termId) return;
    api<Section>(`${admin ? "/admin" : ""}/terms/${termId}/sections/${sectionId}`, {
      signal: control.signal,
    })
      .then((value) => {
        if (!control.signal.aborted) setDetail(value);
      })
      .catch((e) => {
        if (!control.signal.aborted) setDetailError(message(e));
      });
    return () => control.abort();
  }, [sectionId, termId, user?.id, revision, admin]);
  // 「檢查目前選課條件」按鈕：向後端查詢這個班別目前是否可以選。
  async function checkEligibility(sectionId: string) {
    if (eligibilityRequest.current) return;
    const control = new AbortController();
    eligibilityRequest.current = control;
    setChecking(true);
    setCheck(null);
    try {
      const result = await api<Eligibility>(
        `/me/terms/${termId}/sections/${sectionId}/eligibility`,
        { signal: control.signal },
      );
      if (!control.signal.aborted) setCheck(result);
    } catch (e) {
      if (!control.signal.aborted) setToast(message(e));
    } finally {
      if (eligibilityRequest.current === control) {
        eligibilityRequest.current = null;
        setChecking(false);
      }
    }
  }
  // ★ 送出會修改資料的請求：防止重複點擊；加退選與寄課表會帶 Idempotency-Key，
  // 連線失敗重試時沿用同一個 key，後端就不會重複處理。
  async function mutate<T = void>(path: string, method: string, body?: unknown): Promise<T> {
    const idempotent = /^\/me\/terms\/[^/]+\/(?:enrollments(?:\/[^/]+)?|timetable\/email)$/.test(path);
    const signature = JSON.stringify([user?.id, method, path, idempotent ? body : null]);
    if (operations.current.has(signature))
      throw new Error("此操作正在處理中。");
    operations.current.add(signature);
    setBusy(true);
    try {
      let headers: Record<string, string> | undefined;
      if (idempotent) {
        const key = pendingKeys.current.get(signature) ?? newRequestKey();
        pendingKeys.current.set(signature, key);
        headers = { "Idempotency-Key": key };
      }
      const result = await api<T>(path, {
        method,
        headers,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      // 選課狀態已改變：其他失敗操作保留的舊 key 不能再沿用，否則後端會重播當時的結果
      // （例如先前連線中斷的加選，在退選後再按一次會顯示舊的「選課成功」）。
      for (const other of [...pendingKeys.current.keys()])
        if (!operations.current.has(other) || other === signature) pendingKeys.current.delete(other);
      return result;
    } catch (e) {
      if (e instanceof ApiError && e.status > 0 && e.status !== 408 && e.status < 500)
        pendingKeys.current.delete(signature);
      throw e;
    } finally {
      operations.current.delete(signature);
      setBusy(operations.current.size > 0);
    }
  }
  // 登入表單送出。
  async function auth(e: FormEvent) {
    e.preventDefault();
    setLoginError("");
    try {
      const who = await mutate<User>("/auth/login", "POST", { login, password });
      setUser(who);
      setLoginOpen(false);
      setPassword("");
      await loadTerms(who);
      refresh();
      setToast("登入成功，歡迎回來。");
    } catch (e) {
      setLoginError(message(e));
    }
  }
  // 清除登入狀態並回到課程查詢（登出與登入過期共用）。
  async function signedOut(notice: string) {
    setUser(null);
    setTable(null);
    setApps([]);
    pendingKeys.current.clear();
    navigate("courses");
    setToast(notice);
    try {
      await loadTerms(null);
    } catch (e) {
      setToast(message(e));
    }
  }
  // 登出。Session 已過期（401）時伺服器端早已登出，一樣清除畫面上的登入狀態。
  async function logout() {
    try {
      await mutate("/auth/logout", "POST");
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401)) {
        setToast(message(e));
        return;
      }
    }
    await signedOut("已登出。");
  }
  // 使用中 Session 過期、在其他分頁登出或帳號被停用：回到未登入狀態並開啟登入視窗。
  const sessionLost = useRef<() => void>(() => {});
  sessionLost.current = () => {
    if (!user) return;
    setLoginError("");
    setLoginOpen(true);
    void signedOut("登入已過期，請重新登入。");
  };
  useEffect(() => {
    const handler = () => sessionLost.current();
    window.addEventListener(SESSION_LOST_EVENT, handler);
    return () => window.removeEventListener(SESSION_LOST_EVENT, handler);
  }, []);
  // 「寄送課表」按鈕：請後端把課表寄到自己的信箱。
  async function emailTimetable() {
    try {
      const sent = await mutate<{ deliverable?: boolean }>(`/me/terms/${termId}/timetable/email`, "POST");
      setToast(
        sent?.deliverable === false
          ? "你的帳號信箱是測試用的信箱（例如 @example.test），且系統沒有設定展示信箱，課表不會寄出。請管理員設定寄件信箱或更新帳號信箱。"
          : "課表已排入寄送，將寄到你的帳號信箱。",
      );
    } catch (e) {
      setToast(message(e));
    }
  }
  // 決定班別旁要顯示哪個按鈕：登入、初選登記、取消登記、加選、退選（依角色與階段）。
  function sectionAction(s: Section, status?: "ENROLLED" | "PENDING") {
    if (!user)
      return (
        <button className="primary small" onClick={() => setLoginOpen(true)}>
          登入選課
        </button>
      );
    if (admin) return <Badge>管理員檢視</Badge>;
    if (instructor)
      return (
        <button
          className="small"
          onClick={() => {
            setRosterTarget({ sectionId: s.id, at: Date.now() });
            navigate("teaching");
          }}
        >
          查看修課名單
        </button>
      );
    const isEnrolled = status ? status === "ENROLLED" : table?.items.some((t) => t.id === s.id),
      isPending = status ? status === "PENDING" : apps.some((a) => a.id === s.id && a.status === "PENDING");
    if (isEnrolled)
      return (
        <div className="action">
          <Badge status="ENROLLED" />
          <button
            className="danger small"
            disabled={busy || reg?.phase !== "ADD_DROP"}
            onClick={() => setConfirmation({ section: s, action: "drop" })}
          >
            退選
          </button>
        </div>
      );
    if (isPending)
      return (
        <div className="action">
          <Badge status="PENDING" />
          <button
            className="small"
            disabled={busy || reg?.phase !== "INITIAL"}
            onClick={() => setConfirmation({ section: s, action: "cancel" })}
          >
            取消登記
          </button>
        </div>
      );
    // 初選期間此班登記人數已達上限：不能再登記（已登記的學生在上方顯示取消登記）。
    const initialFull = reg?.phase === "INITIAL" && applicationsFull(s);
    return (
      <button
        className="primary small"
        disabled={
          busy ||
          !s.is_selectable ||
          initialFull ||
          personalLoading ||
          !!personalError ||
          !["INITIAL", "ADD_DROP"].includes(reg?.phase || "")
        }
        onClick={() =>
          setConfirmation({
            section: s,
            action: reg?.phase === "INITIAL" ? "apply" : "add",
          })
        }
      >
        {!s.is_selectable
          ? "未開放"
          : initialFull
            ? "登記額滿"
            : reg?.phase === "INITIAL"
            ? "登記初選"
            : reg?.phase === "ADD_DROP"
              ? "加選課程"
              : "目前未開放"}
      </button>
    );
  }
  // 確認對話框按下確定：依動作呼叫對應 API（登記 / 取消 / 加選 / 退選），成功後重新載入。
  async function commit() {
    if (!confirmation) return;
    const { section: s, action } = confirmation;
    const base = `/me/terms/${termId}`;
    try {
      if (action === "apply")
        await mutate(`${base}/applications/${s.id}`, "PUT");
      if (action === "cancel")
        await mutate(`${base}/applications/${s.id}`, "DELETE");
      if (action === "add")
        await mutate(`${base}/enrollments`, "POST", { section_id: s.id });
      if (action === "drop")
        await mutate(`${base}/enrollments/${s.id}`, "DELETE");
      setConfirmation(null);
      refresh();
      setToast(
        action === "apply"
          ? "初選登記成功，目前待分發。可在我的課表查看。"
          : action === "cancel"
            ? "已取消初選登記。"
            : action === "add"
              ? "選課成功，確認信已排入寄送。正式課表已更新。"
              : "退選成功，名額已釋出。",
      );
    } catch (e) {
      setToast(message(e));
    }
  }
  // 課表要顯示的班別：已選上（ENROLLED）+ 待分發（PENDING）。
  const schedule = [
    ...(table?.items ?? []).map((section) => ({ section, status: "ENROLLED" as const })),
    ...(table?.pending_items ?? []).map((section) => ({ section, status: "PENDING" as const })),
  ];
  // 未以學生登入時，個人頁面改顯示「請先登入」。
  const privateGate = !student ? (
    <div className="state">
      <h3>
        {admin || instructor ? "請以學生帳號查看個人選課資料" : "登入以查看你的選課資料"}
      </h3>
      <p>每位學生的登記、分發結果與正式課表分開保存。</p>
      <button className="primary" onClick={() => setLoginOpen(true)}>
        登入學生帳號
      </button>
    </div>
  ) : null;
  // ── 畫面：側邊欄 + 頂端列 + 目前頁面 + 對話框 ──
  return (
    <div className="shell">
      <Sidebar navItems={navItems} view={view} navigate={navigate} apps={apps} />
      <main>
        <Topbar
          viewLabel={viewLabel}
          terms={terms}
          termId={termId}
          onSelectTerm={selectTerm}
          term={term}
          boot={boot}
          user={user}
          admin={admin}
          instructor={instructor}
          logout={logout}
          busy={busy}
          setLoginOpen={setLoginOpen}
        />
        <div className="workspace">
          <section className="page-heading">
            <div>
              <p className="eyebrow">YOUR SEMESTER, YOUR WAY</p>
              <h1>
                {viewLabel}
                <span>.</span>
              </h1>
              <p>
                {view === "courses"
                  ? "探索課程，規劃每一個值得投入的時刻。"
                  : view === "applications"
                    ? "追蹤初選登記，查看每一筆分發結果。"
                    : view === "timetable"
                      ? "查看正式選課與待分發的上課時段。"
                      : view === "chat"
                        ? "用自然語言查詢課程與課表，也可用中文或英文直接加選、退選，初選期間可取消登記。"
                        : view === "teaching"
                          ? "查看授課班別的正式選課名單，登錄與更新成績。"
                        : view === "rules"
                          ? "從初選到加退選，清楚了解每一步。"
                          : "管理學期、開課班別、分發與通知。"}
              </p>
            </div>
            <Badge status={reg?.phase}>
              {PHASES[reg?.phase || ""] || "學期資訊"}
            </Badge>
          </section>
          <State
            loading={boot}
            error={baseError}
            retry={() => location.reload()}
            empty={
              !terms.length && view !== "admin" ? "目前尚無公開學期" : undefined
            }
          >
            {regError && (
              <div role="alert" className="notice error">
                {regError}
                <button onClick={refresh}>重試</button>
              </div>
            )}
            {view === "courses" && (
              <CoursesPage
                catalog={catalog}
                student={student}
                apps={apps}
                table={table}
                reg={reg}
                filters={filters}
                setFilters={setFilters}
                schools={schools}
                departments={departments}
                topics={topics}
                loading={loading}
                error={error}
                refresh={refresh}
                onOpenSection={openSection}
                sectionAction={sectionAction}
                page={page}
                setPage={setPage}
              />
            )}
            {view === "applications" && (
              <ApplicationsPage
                refresh={refresh}
                privateGate={privateGate}
                personalLoading={personalLoading}
                personalError={personalError}
                apps={apps}
                onOpenSection={openSection}
                table={table}
                sectionAction={sectionAction}
              />
            )}
            {view === "timetable" && (
              <TimetablePage
                privateGate={privateGate}
                personalLoading={personalLoading}
                personalError={personalError}
                refresh={refresh}
                table={table}
                busy={busy}
                emailTimetable={emailTimetable}
                schedule={schedule}
                onOpenSection={openSection}
                sectionAction={sectionAction}
              />
            )}
            <ChatPage
              key={JSON.stringify([termId, user?.id])}
              active={view === "chat"}
              canChat={student}
              termId={termId}
              registration={reg}
              canRegister={!busy && !personalLoading && !personalError}
              onOpenSection={openSection}
              onOpenSource={openChatSource}
              onRegistrationChange={refresh}
              onViewRegistration={(phase) => navigate(phase === "INITIAL" ? "applications" : "timetable")}
              onRequestLogin={() => setLoginOpen(true)}
            />
            {view === "rules" && <RulesPage />}
            {view === "teaching" &&
              (instructor ? (
                <TeachingPage
                  termId={termId}
                  termCode={term?.code}
                  onToast={setToast}
                  focus={rosterTarget}
                  onFocusApplied={clearRosterTarget}
                />
              ) : (
                <div className="state">
                  <h3>此頁限授課教師使用</h3>
                  <button onClick={() => setLoginOpen(true)}>登入教師帳號</button>
                </div>
              ))}
            {view === "admin" &&
              (admin ? (
                <AdminPage
                  term={term}
                  panel={adminPanel}
                  onSelectPanel={selectAdminPanel}
                  mutate={mutate}
                  busy={busy}
                  revision={revision}
                  onRefresh={refresh}
                  onReloadTerms={async (id) => {
                    await loadTerms(user, id);
                    refresh();
                  }}
                  onToast={setToast}
                />
              ) : (
                <div className="state">
                  <h3>此頁限教務管理員使用</h3>
                  <button onClick={() => setLoginOpen(true)}>登入管理員</button>
                </div>
              ))}
          </State>
          <footer className="footer">
            <span>CourseFlow · 大學選課系統</span>
            <span>Asia/Taipei · 資料以系統交易結果為準</span>
          </footer>
        </div>
      </main>
      {toast && (
        <div className="toast" role="alert">
          <span>{toast}</span>
          <button
            className="icon"
            aria-label="關閉訊息"
            onClick={() => setToast("")}
          >
            ×
          </button>
        </div>
      )}
      {loginOpen && (
        <LoginDialog
          setLoginOpen={setLoginOpen}
          auth={auth}
          login={login}
          setLogin={setLogin}
          password={password}
          setPassword={setPassword}
          loginError={loginError}
          busy={busy}
        />
      )}
      {sectionId && termId && (
        <SectionDialog
          phase={reg?.phase}
          detail={detail}
          onClose={closeSection}
          detailError={detailError}
          refresh={refresh}
          student={student}
          busy={busy}
          checking={checking}
          checkEligibility={checkEligibility}
          check={check}
          sectionAction={sectionAction}
        />
      )}
      {confirmation && (
        <ConfirmDialog
          confirmation={confirmation}
          busy={busy}
          setConfirmation={setConfirmation}
          commit={commit}
        />
      )}
    </div>
  );
}
