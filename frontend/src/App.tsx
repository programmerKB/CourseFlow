/**
 * Application shell: holds the shared state (user, term, catalog, personal data, chat), loads data,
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
  type FormEvent,
} from "react";
import {
  api,
  ApiError,
  PHASES,
  newRequestKey,
  type User,
  type Term,
  type Section,
  type Application,
  type Timetable,
  type Registration,
  type Page,
  type Source,
  type ChatResponse,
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
  message,
  removeUnavailableTermLink,
  route,
  type ChatAttempt,
  type ChatMessage,
  type Confirmation,
  type Mutation,
  type View,
} from "./shared";

export default function App() {
  const [view, setView] = useState<View>(route),
    [user, setUser] = useState<User | null>(null),
    [terms, setTerms] = useState<Term[]>([]),
    [termId, setTermId] = useState(""),
    [boot, setBoot] = useState(true),
    [baseError, setBaseError] = useState("");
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
  const [selectedId, setSelectedId] = useState<string | null>(
      new URLSearchParams(location.search).get("section"),
    ),
    [detail, setDetail] = useState<Section | null>(null),
    [detailError, setDetailError] = useState(""),
    [check, setCheck] = useState<Eligibility | null>(null),
    [checking, setChecking] = useState(false);
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [chatInput, setChatInput] = useState(""),
    [chatBusy, setChatBusy] = useState(false),
    [messages, setMessages] = useState<ChatMessage[]>([]);
  const lastTrackCode = messages.slice().reverse().find((m) => m.recommendation?.roadmap)
    ?.recommendation?.roadmap?.track_code;
  const chatRequest = useRef<AbortController | null>(null);
  const chatKeys = useRef(new Map<string, string>());
  const eligibilityRequest = useRef<AbortController | null>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const pendingKeys = useRef(new Map<string, string>()),
    operations = useRef(new Set<string>());
  const term = terms.find((t) => t.id === termId),
    student = user?.role === "STUDENT",
    instructor = user?.role === "INSTRUCTOR",
    admin = user?.role === "ADMIN";
  const navItems: { id: View; label: string; icon: string }[] = instructor
    ? [NAV[0], { id: "teaching", label: "我的授課", icon: "✎" }, NAV[NAV.length - 1]]
    : [...NAV, ...(admin ? [{ id: "admin" as View, label: "教務管理", icon: "⚙" }] : [])];
  const viewLabel =
    view === "admin" ? "教務管理" : view === "teaching" ? "我的授課" : NAV.find((n) => n.id === view)?.label;
  const refresh = () => setRevision((x) => x + 1);
  function navigate(next: View) {
    setView(next);
    history.pushState({}, "", `/${next}`);
  }
  function openSource(s: Source) {
    const target = new URL(s.url, location.origin);
    if (target.origin !== location.origin) return;
    if (s.term_id && !terms.some((t) => t.id === s.term_id)) {
      setToast("這個學期目前無法瀏覽。");
      return;
    }
    const hidden = removeUnavailableTermLink(terms, target);
    const linkedTerm = s.term_id || target.searchParams.get("term");
    if (linkedTerm) setTermId(linkedTerm);
    setSelectedId(hidden ? null : s.section_id || target.searchParams.get("section"));
    history.pushState({}, "", target.pathname + target.search);
    setView(route());
  }
  useEffect(() => {
    const listener = () => {
      setView(route());
      if (boot) return;
      const url = new URL(location.href);
      if (removeUnavailableTermLink(terms, url)) history.replaceState(history.state, "", url);
      const linkedTerm = url.searchParams.get("term");
      if (linkedTerm) setTermId(linkedTerm);
      setSelectedId(url.searchParams.get("section"));
    };
    addEventListener("popstate", listener);
    return () => removeEventListener("popstate", listener);
  }, [boot, terms]);
  async function loadTerms(knownUser: User | null = user, selected?: string) {
    const list = await api<Term[]>(
      knownUser?.role === "ADMIN" ? "/admin/terms" : "/terms",
    );
    const url = new URL(location.href);
    if (removeUnavailableTermLink(list, url)) {
      history.replaceState(history.state, "", url);
      setSelectedId(null);
    }
    setTerms(list);
    setTermId((previous) => {
      const wanted =
        selected ||
        previous ||
        url.searchParams.get("term") ||
        localStorage.getItem("course-term");
      return (
        list.find((t) => t.id === wanted)?.id ||
        list.find((t) => t.code.startsWith("115-1"))?.id ||
        list[0]?.id ||
        ""
      );
    });
  }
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
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebounced(filters);
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [filters]);
  useEffect(() => {
    if (termId) localStorage.setItem("course-term", termId);
  }, [termId]);
  useLayoutEffect(() => {
    setCatalog(null);
    setPage(1);
  }, [termId]);
  useLayoutEffect(() => {
    setMessages([]);
    setChatInput("");
    setChatBusy(false);
    setApps([]);
    setTable(null);
    setConfirmation(null);
    return () => {
      chatRequest.current?.abort();
      chatRequest.current = null;
      chatKeys.current.clear();
    };
  }, [termId, user?.id]);
  useEffect(() => () => window.speechSynthesis?.cancel(), [view, termId, user?.id]);
  useEffect(() => {
    const list = transcript.current;
    if (!list || !list.lastElementChild) return;
    const last = list.lastElementChild.getBoundingClientRect();
    list.scrollTop += last.top - list.getBoundingClientRect().top - 20;
  }, [messages.length, chatBusy, view]);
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
  useEffect(() => {
    if (view === "admin") return;
    const timer = setInterval(refresh, 30000);
    return () => clearInterval(timer);
  }, [view]);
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
  useLayoutEffect(() => {
    setCheck(null);
    setChecking(false);
    return () => {
      eligibilityRequest.current?.abort();
      eligibilityRequest.current = null;
    };
  }, [selectedId, termId, user?.id, revision]);
  useLayoutEffect(() => {
    const control = new AbortController();
    setDetail(null);
    setDetailError("");
    if (!selectedId || !termId) return;
    api<Section>(`${admin ? "/admin" : ""}/terms/${termId}/sections/${selectedId}`, {
      signal: control.signal,
    })
      .then((value) => {
        if (!control.signal.aborted) setDetail(value);
      })
      .catch((e) => {
        if (!control.signal.aborted) setDetailError(message(e));
      });
    return () => control.abort();
  }, [selectedId, termId, user?.id, revision, admin]);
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
  const mutate: Mutation = async (path, method, body) => {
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
      const result = await api(path, {
        method,
        headers,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      pendingKeys.current.delete(signature);
      return result;
    } catch (e) {
      if (e instanceof ApiError && e.status > 0 && e.status !== 408 && e.status < 500)
        pendingKeys.current.delete(signature);
      throw e;
    } finally {
      operations.current.delete(signature);
      setBusy(operations.current.size > 0);
    }
  };
  async function auth(e: FormEvent) {
    e.preventDefault();
    setLoginError("");
    try {
      const who = await mutate("/auth/login", "POST", { login, password });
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
  async function logout() {
    try {
      await mutate("/auth/logout", "POST");
      setUser(null);
      setTable(null);
      setApps([]);
      navigate("courses");
      await loadTerms(null);
      setToast("已登出。");
    } catch (e) {
      setToast(message(e));
    }
  }
  async function emailTimetable() {
    try {
      await mutate(`/me/terms/${termId}/timetable/email`, "POST");
      setToast("課表已排入寄送，將寄到你的帳號信箱。");
    } catch (e) {
      setToast(message(e));
    }
  }
  function sectionAction(s: Section, status?: "ENROLLED" | "PENDING") {
    if (!user)
      return (
        <button className="primary small" onClick={() => setLoginOpen(true)}>
          登入選課
        </button>
      );
    if (admin) return <Badge>管理員檢視</Badge>;
    if (instructor) return <Badge>教師檢視</Badge>;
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
    return (
      <button
        className="primary small"
        disabled={
          busy ||
          !s.is_selectable ||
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
          : reg?.phase === "INITIAL"
            ? "登記初選"
            : reg?.phase === "ADD_DROP"
              ? "加選課程"
              : "目前未開放"}
      </button>
    );
  }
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
  function ask(text = chatInput, sectionId?: string, trackCode?: string) {
    text = text.trim();
    if (!text || chatRequest.current) return;
    const track = trackCode ?? lastTrackCode;
    const signature = JSON.stringify([text, sectionId, track]);
    const key = chatKeys.current.get(signature) ?? newRequestKey();
    void sendChat({ kind: "text", text, sectionId, trackCode: track, key, signature });
  }

  async function sendChat(attempt: ChatAttempt) {
    if (chatRequest.current) return;
    if (!student) {
      setLoginOpen(true);
      return;
    }
    const control = new AbortController();
    chatRequest.current = control;
    if (attempt.kind === "text") {
      chatKeys.current.set(attempt.signature, attempt.key);
      setChatInput("");
    }
    setMessages((m) => [
      ...m.map((item) => item.retry?.key === attempt.key ? { ...item, retry: undefined } : item),
      { role: "user", answer: attempt.kind === "text" ? attempt.text : "語音提問" },
    ]);
    setChatBusy(true);
    try {
      const form = new FormData();
      if (attempt.kind === "voice") {
        form.append("audio", attempt.audio, "recording");
        if (termId) form.append("term_id", termId);
        if (attempt.trackCode) form.append("track_code", attempt.trackCode);
      }
      const result = await api<ChatResponse>(attempt.kind === "voice" ? "/chat/voice" : "/chat", {
        method: "POST",
        signal: control.signal,
        headers: { "Idempotency-Key": attempt.key },
        body: attempt.kind === "voice" ? form : JSON.stringify({
          message: attempt.text, term_id: termId || undefined, section_id: attempt.sectionId, track_code: attempt.trackCode,
        }),
      });
      if (!control.signal.aborted) {
        if (attempt.kind === "text") chatKeys.current.delete(attempt.signature);
        setMessages((m) => [...m, { role: "assistant", ...result,
          prompt: attempt.kind === "text" ? attempt.text : result.transcript }]);
        if (result.action) refresh();
      }
    } catch (e) {
      if (control.signal.aborted) return;
      const details = e instanceof ApiError ? e.details : undefined;
      const retry = e instanceof ApiError && (e.status === 0 || e.status === 408 || e.status >= 500);
      if (attempt.kind === "text" && !retry) chatKeys.current.delete(attempt.signature);
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          answer: e instanceof ApiError && e.status === 413 && attempt.kind === "voice"
            ? (e.code === "VOICE_TOO_LONG" ? e.message : "每段音訊最多 5 MiB，請縮短後重試。") : message(e),
          mode: retry ? "unavailable" : "error",
          sources: details?.sources,
          registration: details?.registration,
          transcript: details?.transcript,
          agent: details?.agent,
          retry: retry ? attempt : undefined,
        },
      ]);
    } finally {
      if (chatRequest.current === control) {
        chatRequest.current = null;
        setChatBusy(false);
      }
    }
  }
  function speak(reply: ChatMessage) {
    const text = [reply.answer, ...(reply.choices ?? []).map(
      (item) => `${item.school_name} ${item.department_name} ${item.title} ${item.section_no} 班，剩餘 ${item.remaining} 席`,
    )].join(" ");
    const speech = new SpeechSynthesisUtterance(text);
    speech.lang = "zh-TW";
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
  }
  const schedule = [
    ...(table?.items ?? []).map((section) => ({ section, status: "ENROLLED" as const })),
    ...(table?.pending_items ?? []).map((section) => ({ section, status: "PENDING" as const })),
  ];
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
  return (
    <div className="shell">
      <Sidebar navItems={navItems} view={view} navigate={navigate} apps={apps} />
      <main>
        <Topbar
          viewLabel={viewLabel}
          terms={terms}
          termId={termId}
          setTermId={setTermId}
          setSelectedId={setSelectedId}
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
                setSelectedId={setSelectedId}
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
                setSelectedId={setSelectedId}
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
                setSelectedId={setSelectedId}
                sectionAction={sectionAction}
              />
            )}
            <ChatPage
              view={view}
              transcript={transcript}
              messages={messages}
              chatBusy={chatBusy}
              ask={ask}
              setSelectedId={setSelectedId}
              busy={busy}
              personalLoading={personalLoading}
              personalError={personalError}
              reg={reg}
              setConfirmation={setConfirmation}
              refresh={refresh}
              navigate={navigate}
              openSource={openSource}
              speak={speak}
              setChatInput={setChatInput}
              sendChat={sendChat}
              chatInput={chatInput}
              student={student}
              user={user}
              termId={termId}
              lastTrackCode={lastTrackCode}
            />
            {view === "rules" && <RulesPage />}
            {view === "teaching" &&
              (instructor ? (
                <TeachingPage termId={termId} termCode={term?.code} onToast={setToast} />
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
                  mutate={mutate}
                  busy={busy}
                  revision={revision}
                  onRefresh={refresh}
                  onSelect={async (id) => {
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
      {selectedId && termId && (
        <SectionDialog
          detail={detail}
          setSelectedId={setSelectedId}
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
