// 【檔案用途】我的授課頁（教師）：每位老師都能看本學期所有班別的學生名單；自己授課的班可以登錄 / 修改成績。
// 【對應老師需求】T-06 查詢選課學生名單、T-07 新增 / 更新成績（只限授課老師）。
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  api,
  ApiError,
  DAYS,
  dateTime,
  short,
  type GradeResult,
  type Roster,
  type TeachingSection,
} from "../api";

// 成績格式：0–100，最多兩位小數。
const SCORE = /^(?:100(?:\.0{1,2})?|\d{1,2}(?:\.\d{1,2})?)$/;

// 檢查輸入的成績，不合法時回傳錯誤訊息。
function scoreError(value: string) {
  const text = value.trim();
  if (!text) return "請輸入成績。";
  if (!SCORE.test(text)) return "成績須為 0–100，最多兩位小數。";
  return "";
}

// 上課時間文字。
function meetingText(section: TeachingSection) {
  return section.meetings.length
    ? section.meetings.map((m) => `週${DAYS[m.weekday]} ${short(m.start_time)}–${short(m.end_time)}`).join("、")
    : "上課時間待公告";
}

// 搜尋用的文字：課號、課名、班別、授課老師、學校與系所。
function searchText(section: TeachingSection) {
  return [section.code, section.title, section.section_no, section.instructor_name, section.school_name,
    section.department_name].join(" ").toLowerCase();
}

// 班別清單 + 名單表格；自己授課的班每列可輸入成績並儲存，其他班只能查看。
export default function TeachingPage({
  termId,
  termCode,
  onToast,
  focus,
  onFocusApplied,
}: {
  termId: string;
  termCode?: string;
  onToast: (message: string) => void;
  // 從課程查詢按「查看修課名單」帶過來的班別：載入後直接打開它的名單。
  focus?: { sectionId: string; at: number } | null;
  // 已打開指定班別後通知上層清除，之後從側欄回到本頁不會再被拉回那一班。
  onFocusApplied?: () => void;
}) {
  // The section list is kept with the term it belongs to, so after a term switch the previous term's
  // list (and its selected section) is never combined with the new term in a request.
  const [loaded, setLoaded] = useState<{ termId: string; items: TeachingSection[] } | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [roster, setRoster] = useState<Roster | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [loadError, setLoadError] = useState("");
  const [rosterError, setRosterError] = useState("");
  const [revision, setRevision] = useState(0);
  const [query, setQuery] = useState("");
  const [mineOnly, setMineOnly] = useState(false);
  const sections = loaded?.termId === termId ? loaded.items : null;
  const keyword = query.trim().toLowerCase();
  const shown = (sections ?? []).filter((s) => (!mineOnly || s.is_mine) && (!keyword || searchText(s).includes(keyword)));
  const canGrade = !!roster?.can_grade;

  // 指定的班別在本學期清單中時直接選取，並清除會把它藏起來的搜尋與篩選。
  // 每次點擊只套用一次，之後老師改點其他班或按重新整理都不會被拉回來。
  const appliedFocus = useRef(0);
  useEffect(() => {
    if (!focus || appliedFocus.current === focus.at || !sections?.some((s) => s.section_id === focus.sectionId)) return;
    appliedFocus.current = focus.at;
    setSelected(focus.sectionId);
    setQuery("");
    setMineOnly(false);
    onFocusApplied?.();
  }, [focus, sections, onFocusApplied]);
  // Only a section from the current term's list is requested.
  const rosterSection = sections?.some((s) => s.section_id === selected) ? selected : null;

  useEffect(() => {
    if (!termId) return;
    let active = true;
    setLoadError("");
    api<{ items: TeachingSection[] }>(`/instructor/terms/${termId}/sections`)
      .then((data) => {
        if (!active) return;
        setLoaded({ termId, items: data.items });
        // 預設打開自己授課的第一個班（清單中自己的班排在最前面）。
        setSelected((current) =>
          data.items.some((s) => s.section_id === current) ? current : data.items[0]?.section_id ?? null,
        );
      })
      .catch((e) => active && setLoadError(e instanceof Error ? e.message : "無法載入授課班別。"));
    return () => {
      active = false;
    };
  }, [termId, revision]);

  useEffect(() => {
    setRoster(null);
    setErrors({});
    setRosterError("");
    if (!termId || !rosterSection) return;
    let active = true;
    api<Roster>(`/instructor/terms/${termId}/sections/${rosterSection}/roster`)
      .then((data) => {
        if (!active) return;
        setRoster(data);
        setDrafts(Object.fromEntries([
          ...data.items.map((row) => [row.enrollment_id, row.score ?? ""]),
          ...(data.pending_items ?? []).map((row) => [row.application_id, row.score ?? ""]),
        ]));
      })
      .catch((e) => active && setRosterError(e instanceof Error ? e.message : "無法載入修課名單。"));
    return () => {
      active = false;
    };
  }, [termId, rosterSection, revision]);

  // 儲存一位學生的成績：正式選課 PUT …/roster/{enrollment}/grade，待分發 PUT …/applications/{application}/grade。
  async function save(event: FormEvent, id: string, pending: boolean) {
    event.preventDefault();
    if (!rosterSection || saving) return;
    const value = drafts[id] ?? "";
    const problem = scoreError(value);
    setErrors((current) => ({ ...current, [id]: problem }));
    if (problem) return;
    setSaving(id);
    try {
      const result = await api<GradeResult>(
        `/instructor/terms/${termId}/sections/${rosterSection}/${pending ? "applications" : "roster"}/${id}/grade`,
        { method: "PUT", body: JSON.stringify({ score: value.trim() }) },
      );
      // The server's stored value is authoritative.
      const graded = { score: result.score, graded_at: result.graded_at };
      setRoster((current) =>
        current && {
          ...current,
          items: current.items.map((row) => (row.enrollment_id === id ? { ...row, ...graded } : row)),
          pending_items: current.pending_items?.map((row) => (row.application_id === id ? { ...row, ...graded } : row)),
        },
      );
      setDrafts((current) => ({ ...current, [id]: result.score }));
      onToast(result.changed ? `成績已儲存：${result.score} 分。` : "成績與目前紀錄相同，未變更。");
    } catch (e) {
      const message = e instanceof ApiError && e.status === 422 ? "成績須為 0–100，最多兩位小數。"
        : e instanceof ApiError && e.status === 403 ? "只能登錄或修改自己授課班別的成績。"
        : e instanceof ApiError && e.status === 404
          ? pending
            ? "此學生已不在待分發名單（可能已分發或取消登記），請重新整理。"
            : "此學生已不在本班正式名單，請重新整理。"
          : e instanceof Error ? e.message : "成績未儲存，請重試。";
      if (e instanceof ApiError && e.status === 404) {
        // Reloading clears row errors, so say why in a toast that outlives the refresh.
        onToast(message);
        setRevision((x) => x + 1);
      } else {
        setErrors((current) => ({ ...current, [id]: message }));
      }
    } finally {
      setSaving(null);
    }
  }

  // 一列的成績輸入欄與儲存按鈕（正式選課與待分發共用）。
  function gradeForm(id: string, studentNo: string, pending: boolean) {
    return (
      <form className="grade-form" onSubmit={(e) => save(e, id, pending)} noValidate>
        <label className="sr-only" htmlFor={`grade-${id}`}>
          {studentNo} 成績
        </label>
        <input
          id={`grade-${id}`}
          inputMode="decimal"
          value={drafts[id] ?? ""}
          aria-invalid={!!errors[id]}
          aria-describedby={errors[id] ? `grade-error-${id}` : undefined}
          onChange={(e) => {
            const value = e.target.value;
            setDrafts((current) => ({ ...current, [id]: value }));
            setErrors((current) => ({ ...current, [id]: "" }));
          }}
        />
        <button className="primary small" disabled={saving !== null}>
          {saving === id ? "儲存中…" : "儲存"}
        </button>
        {errors[id] && (
          <p className="error" role="alert" id={`grade-error-${id}`}>
            {errors[id]}
          </p>
        )}
      </form>
    );
  }

  if (loadError)
    return (
      <div className="state error" role="alert">
        <strong>無法載入授課資料</strong>
        <p>{loadError}</p>
        <button onClick={() => setRevision((x) => x + 1)}>重試</button>
      </div>
    );
  if (!sections)
    return (
      <div className="state" role="status">
        <span className="spinner" />
        載入授課班別中…
      </div>
    );
  if (!sections.length)
    return (
      <div className="state">
        <h3>{termCode || "本學期"} 沒有開設任何班別</h3>
        <p>可在上方切換學期。</p>
      </div>
    );
  return (
    <div className="teaching">
      <section className="panel">
        <div className="panel-title">
          <div>
            <h2>授課班別</h2>
            <p>
              {termCode} · 全部 {sections.length} 班，你授課 {sections.filter((s) => s.is_mine).length} 班 ·
              每位老師都可查看名單，成績只能由授課老師登錄
            </p>
          </div>
          <button className="small" onClick={() => setRevision((x) => x + 1)}>
            重新整理
          </button>
        </div>
        <div className="teaching-filters">
          <input
            type="search"
            aria-label="搜尋班別"
            placeholder="搜尋課號、課名、老師或系所"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <label>
            <input type="checkbox" checked={mineOnly} onChange={(e) => setMineOnly(e.target.checked)} />
            只看我教的班
          </label>
        </div>
        {!shown.length && <p className="teaching-empty">沒有符合條件的班別。</p>}
        <div className="teaching-sections" role="list">
          {shown.map((s) => (
            <button
              key={s.section_id}
              role="listitem"
              className={"teaching-section" + (s.section_id === selected ? " active" : "")}
              aria-current={s.section_id === selected ? "true" : undefined}
              onClick={() => setSelected(s.section_id)}
            >
              <strong>
                {s.code} {s.title}
                {s.is_mine && <span className="badge mine">我的授課</span>}
              </strong>
              <span>
                {s.section_no} 班 · {s.credits} 學分 · 正式選課 {s.enrolled_count} / {s.capacity}
                {s.pending_count ? ` · 初選登記 ${s.pending_count}` : ""}
              </span>
              <small>{meetingText(s)}</small>
              <small>
                {s.school_name} {s.department_name}
                {s.instructor_name ? ` · ${s.instructor_name}` : ""}
              </small>
            </button>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="panel-title">
          <div>
            <h2>
              {roster ? `${roster.section.code} ${roster.section.title} · ${roster.section.section_no} 班` : "修課名單"}
            </h2>
            <p>
              正式選課（ENROLLED）學生依學號排列 ·{" "}
              {!roster || canGrade
                ? "成績 0–100，最多兩位小數"
                : `由 ${roster.section.instructor_name || "其他老師"} 授課，你只能查看名單，成績由授課老師登錄`}
            </p>
          </div>
          {roster && <small>查詢時間 {dateTime(roster.as_of)}</small>}
        </div>
        {rosterError ? (
          <div className="state error" role="alert">
            <strong>無法載入修課名單</strong>
            <p>{rosterError}</p>
            <button onClick={() => setRevision((x) => x + 1)}>重試</button>
          </div>
        ) : !roster ? (
          <div className="state" role="status">
            <span className="spinner" />
            載入名單中…
          </div>
        ) : !roster.items.length ? (
          roster.pending_items?.length ? (
            // 只有待分發登記時不放大空白區塊，讓下方的初選登記名單直接看得到。
            <p className="teaching-empty">目前沒有正式選課學生；下方是已初選登記、等待分發的學生。</p>
          ) : (
            <div className="state">
              <h3>目前沒有正式選課學生</h3>
            </div>
          )
        ) : (
          <div className="table-wrap">
            <table className="roster">
              <thead>
                <tr>
                  <th>學號</th>
                  <th>姓名</th>
                  <th>目前成績</th>
                  {canGrade && <th>登錄或修改成績</th>}
                </tr>
              </thead>
              <tbody>
                {roster.items.map((row) => (
                  <tr key={row.enrollment_id}>
                    <td>{row.student_no}</td>
                    <td>{row.student_name}</td>
                    <td>
                      {row.score ?? "未評分"}
                      {row.graded_at && <small>更新 {dateTime(row.graded_at)}</small>}
                    </td>
                    {canGrade && <td>{gradeForm(row.enrollment_id, row.student_no, false)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!rosterError && !!roster?.pending_items?.length && (
          <div className="pending-roster">
            <h3>初選登記（待分發）· {roster.pending_items.length} 人</h3>
            <p>
              這些學生已登記本班、等待分發。
              {canGrade
                ? "還沒分發也可以先登錄或修改成績；分發錄取後成績會隨學生轉到上方的正式名單，未錄取則不採用。"
                : "分發錄取後會成為正式選課、出現在上方名單。"}
            </p>
            <div className="table-wrap">
              <table className="roster">
                <thead>
                  <tr>
                    <th>學號</th>
                    <th>姓名</th>
                    <th>登記時間</th>
                    <th>目前成績</th>
                    {canGrade && <th>登錄或修改成績</th>}
                  </tr>
                </thead>
                <tbody>
                  {roster.pending_items.map((row) => (
                    <tr key={row.application_id}>
                      <td>{row.student_no}</td>
                      <td>{row.student_name}</td>
                      <td>{dateTime(row.submitted_at)}</td>
                      <td>
                        {row.score ?? "未評分"}
                        {row.graded_at && <small>更新 {dateTime(row.graded_at)}</small>}
                      </td>
                      {canGrade && <td>{gradeForm(row.application_id, row.student_no, true)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
