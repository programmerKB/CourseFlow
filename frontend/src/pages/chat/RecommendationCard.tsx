// 【檔案用途】助理的推薦卡片：候選班別、試排草案（勾選後一次確認送出）、研究路徑。
//   卡片文字跟著回覆語言（chatText.ts 的 CARD_TEXT），英文推薦整張卡片都是英文。
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  api,
  ApiError,
  DAYS,
  ENGLISH_DAYS,
  dateTime,
  newRequestKey,
  short,
  type Candidate,
  type Meeting,
  type Plan,
  type PlanConfirmation,
  type Recommendation,
  type Registration,
  type Roadmap,
  type Section,
} from "../../api";
import { CARD_TEXT, CHAT_TEXT, hasChinese, type Language } from "./chatText";

// 卡片的語言（由 ChatPage 依回覆語言提供）。
const CardLanguage = createContext<Language>("zh");

// 目前語言的卡片文字。
function useText() {
  const language = useContext(CardLanguage);
  return { language, t: CARD_TEXT[language], chat: CHAT_TEXT[language] };
}

// 原因代碼轉說明（沒有對應時顯示預設文字）。
function useReason() {
  const { t } = useText();
  return (code: string | null | undefined) => (code && t.reasons[code]) || t.cannotAdd;
}

// 上課時間清單。
function MeetingList({ meetings }: { meetings: Meeting[] }) {
  const { language, chat } = useText();
  return (
    <ul className="recommend-meetings">
      {meetings.map((m, index) => (
        <li key={m.id ?? index}>
          {language === "en" ? ENGLISH_DAYS[m.weekday] : `週${DAYS[m.weekday]}`} {short(m.start_time)}–{short(m.end_time)} ·{" "}
          {m.room || chat.roomTba}
        </li>
      ))}
    </ul>
  );
}

// 目前已選 / 已登記的班別清單（試排時的基準）。
function BaselineList({
  title,
  sections,
  onOpenSection,
}: {
  title: string;
  sections: Section[];
  onOpenSection: (id: string) => void;
}) {
  const { t } = useText();
  return (
    <section>
      <h5>{title}</h5>
      {sections.length ? (
        <ul className="recommend-courses">
          {sections.map((section) => (
            <li key={section.id}>
              <button className="course-title" onClick={() => onOpenSection(section.id)}>
                {section.code} {section.title} · {t.section(section.section_no)}
              </button>
              <MeetingList meetings={section.meetings} />
            </li>
          ))}
        </ul>
      ) : (
        <p>{t.none}</p>
      )}
    </section>
  );
}

type Attempt = { key: string; sectionIds: string[] };
type SubmissionError = { message: string; sectionId?: string; sectionIds: string[] };

// 試排草案確認：勾選要送出的班別、顯示學分合計，按確認後整批送出（任一失敗就整批不送）。
function PlanReview({
  recommendation,
  plan,
  registration,
  onOpenSection,
  onConfirmed,
  onViewResult,
}: {
  recommendation: Recommendation;
  plan: Plan;
  registration: Registration;
  onOpenSection: (id: string) => void;
  onConfirmed: () => void;
  onViewResult: (phase: Plan["phase"]) => void;
}) {
  const { language, t, chat } = useText();
  const [selected, setSelected] = useState(() => new Set(plan.section_ids));
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [error, setError] = useState<SubmissionError | null>(null);
  const [result, setResult] = useState<PlanConfirmation | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [expired, setExpired] = useState(() => Date.now() >= Date.parse(plan.expires_at));
  const inFlight = useRef<AbortController | null>(null);

  useLayoutEffect(() => () => inFlight.current?.abort(), []);
  useEffect(() => {
    const delay = Date.parse(plan.expires_at) - Date.now();
    setExpired(delay <= 0);
    if (delay > 0) {
      const timer = setTimeout(() => setExpired(true), delay);
      return () => clearTimeout(timer);
    }
  }, [plan.expires_at]);

  const byId = new Map(recommendation.candidates.map((entry) => [entry.section_id, entry]));
  // 草案中的班別。
  const planned = plan.section_ids.flatMap((id) => {
    const entry = byId.get(id);
    return entry ? [entry] : [];
  });
  const enrollmentOpen = registration.phase === plan.phase;
  const initial = plan.phase === "INITIAL";
  const baseline = recommendation.baseline;
  const currentTenths = Math.round(Number(baseline?.considered_credits ?? 0) * 10);
  // 勾選班別的學分合計（以 0.1 學分為單位計算，避免小數誤差）。
  const additionalTenths = planned.reduce(
    (total, item) => total + (selected.has(item.section_id) ? Math.round(Number(item.credits) * 10) : 0),
    0,
  );
  const projected = ((currentTenths + additionalTenths) / 10).toFixed(1);

  // 送出試排草案（POST …/selection-plans/{id}/confirm）。
  async function submit() {
    if (inFlight.current || result) return;
    if (!attempt && (!selected.size || expired || !enrollmentOpen)) return;
    const control = new AbortController();
    inFlight.current = control;
    setSubmitting(true);
    setError(null);
    let request: Attempt | undefined;
    try {
      request = attempt ?? { key: newRequestKey(), sectionIds: [...selected].sort() };
      const response = await api<PlanConfirmation>(
        `/me/terms/${plan.term_id}/selection-plans/${plan.plan_id}/confirm`,
        {
          method: "POST",
          signal: control.signal,
          headers: { "Idempotency-Key": request.key },
          body: JSON.stringify({ section_ids: request.sectionIds }),
        },
      );
      if (control.signal.aborted) return;
      if (response?.plan_id !== plan.plan_id || !Array.isArray(response.items)) {
        throw new ApiError(0, "INVALID_RESPONSE", "無法確認提交結果，請重試同一提交。");
      }
      setAttempt(null);
      setResult(response);
      onConfirmed();
    } catch (error) {
      if (control.signal.aborted) return;
      const unknown = error instanceof ApiError && (error.status === 0 || error.status === 408 || error.status >= 500);
      if (request && unknown) setAttempt(request);
      else setAttempt(null);
      // 英文卡片的錯誤用英文說明（伺服器的確認 API 回中文訊息）：已知代碼查表，其他中文訊息改用通用說明。
      const rule = language === "en" && error instanceof ApiError ? t.reasons[error.code] : undefined;
      const text = error instanceof Error ? error.message : "";
      setError({
        message: unknown
          ? t.unknownResult
          : rule ? `${rule}.` : text && !(language === "en" && hasChinese(text)) ? text : t.failed,
        sectionId: error instanceof ApiError ? error.details?.section_id : undefined,
        sectionIds: request?.sectionIds ?? [],
      });
    } finally {
      inFlight.current = null;
      if (!control.signal.aborted) setSubmitting(false);
    }
  }

  // 勾選 / 取消一個班別。
  function toggle(id: string) {
    if (attempt || result || submitting) return;
    setError(null);
    setSelected((previous) => {
      const next = new Set(previous);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <section className="recommend-plan">
      <h4>{t.planTitle}</h4>
      <p>{t.expires(dateTime(plan.expires_at), chat.phases[plan.phase] ?? plan.phase)}</p>
      <div className="recommend-plan-grid">
        {baseline && (
          <BaselineList title={t.enrolled} sections={baseline.enrolled} onOpenSection={onOpenSection} />
        )}
        {initial && baseline && (
          <BaselineList title={t.pending} sections={baseline.pending} onOpenSection={onOpenSection} />
        )}
        <fieldset disabled={submitting || !!attempt || !!result}>
          <legend>{t.suggested}</legend>
          <ul className="recommend-courses">
            {planned.map((course) => {
              const id = course.section_id;
              const outcome = result?.items.find((item) => item.section_id === id);
              const rejected = !attempt && error?.sectionIds.includes(id);
              return (
                <li key={id} className={error?.sectionId === id ? "plan-conflict" : undefined}>
                  <label>
                    <input type="checkbox" checked={selected.has(id)} onChange={() => toggle(id)} />
                    {course.course_code} {course.course_title} · {t.section(course.section_no)}
                  </label>
                  <MeetingList meetings={course.meetings} />
                  {outcome && <small>{t.status[outcome.status] ?? outcome.status}</small>}
                  {rejected && <small>{error?.sectionId === id ? t.changedNotSubmitted : t.notSubmitted}</small>}
                </li>
              );
            })}
          </ul>
        </fieldset>
      </div>
      <div className="recommend-confirm">
        {!result && (
          <div aria-live="polite">
            <strong>{t.projected(projected)}</strong>
            <small>{t.selectedCount(selected.size, baseline?.credit_limit)}</small>
          </div>
        )}
        {result ? (
          <>
            <p role="status">
              {t.submitted(result.items.length, initial)}
              {!initial && result.notification_id && t.emailQueued}
            </p>
            <button onClick={() => onViewResult(result.phase)}>
              {initial ? t.viewApplications : t.viewTimetable}
            </button>
          </>
        ) : (
          <>
            {error && <p className="plan-error" role="alert">{error.message}</p>}
            {!attempt && expired && <p role="status">{t.expired}</p>}
            {!attempt && !expired && !enrollmentOpen && (
              <p role="status">{t.phaseChanged}</p>
            )}
            {initial && <small>{t.initialNote}</small>}
            <button
              className="primary"
              disabled={submitting || (!attempt && (!selected.size || expired || !enrollmentOpen))}
              onClick={submit}
            >
              {submitting ? t.submitting : attempt ? t.retrySubmit : initial ? t.confirmInitial : t.confirmAdd}
            </button>
          </>
        )}
      </div>
    </section>
  );
}

// 一張候選課程卡片（推薦原因、先修、是否納入試排）。
function CourseCard({ course, onOpenSection }: { course: Candidate; onOpenSection: (id: string) => void }) {
  const { t } = useText();
  const reason = useReason();
  const prerequisites = course.prerequisites;
  const placement = course.selected ? t.inPlan : course.reason_code && reason(course.reason_code);
  return (
    <li className="recommend-course-card">
      <button className="course-title" onClick={() => onOpenSection(course.section_id)}>
        {course.course_code} {course.course_title} · {t.section(course.section_no)}
      </button>
      <div className="recommend-card-status">
        <span>{course.school_name} {course.department_name}</span>
        <span>{t.credits(course.credits)}</span>
        <span>{course.remaining ? t.seats(course.remaining) : t.full}</span>
        {!course.is_selectable && <span>{t.notOpen}</span>}
      </div>
      <p>{course.match_reason}</p>
      {course.source_url && <p><a href={course.source_url} target="_blank" rel="noreferrer">{t.universityPage}</a></p>}
      <MeetingList meetings={course.meetings} />
      <p>
        {t.prerequisites(prerequisites.length
          ? prerequisites.map((p) => `${p.code} ${p.title}`).join(t.joiner) : t.noPrerequisite)}
      </p>
      {course.eligibility && (
        <p>{t.eligibility(course.eligibility.eligible ? t.eligible : reason(course.eligibility.reason_code))}</p>
      )}
      {placement && <strong>{placement}</strong>}
    </li>
  );
}

// 研究路徑：依階段列出課程、開課狀態與修課進度。
function ResearchRoadmap({ roadmap, onOpenSection }: { roadmap: Roadmap; onOpenSection: (id: string) => void }) {
  const { t } = useText();
  const reason = useReason();
  const nextSections = new Set(roadmap.next_section_ids);
  return (
    <section aria-label={t.roadmapLabel}>
      <h4>{t.roadmapTitle(roadmap.title)}</h4>
      <div className="roadmap-stages">
        {roadmap.stages.map((stage) => (
          <section key={stage.stage} className="roadmap-stage">
            <h5>{t.stages[stage.stage]}</h5>
            <ul>{stage.goals.map((goal) => <li key={goal}>{goal}</li>)}</ul>
            {!!stage.courses.length && (
              <ul className="roadmap-courses">
                {stage.courses.map((course) => (
                  <li key={course.course_code ?? course.title}>
                    <strong>{course.title}</strong>
                    <p>{course.school_name} {course.department_name}</p>
                    <div className="recommend-card-status">
                      <span>{t.availability[course.availability]}</span>
                      {course.completed && <span>{t.passed}</span>}
                    </div>
                    {course.source_url && <a href={course.source_url} target="_blank" rel="noreferrer">{t.universityPage}</a>}
                    {course.sections.map((section) => (
                      <div className="roadmap-section" key={section.section_id}>
                        <button className="course-title" onClick={() => onOpenSection(section.section_id)}>
                          {course.course_code} {t.section(section.section_no)}
                        </button>
                        <span>{section.remaining > 0 ? t.seats(section.remaining) : t.full} · {
                          nextSections.has(section.section_id) ? t.recommendedFirst : section.eligibility.eligible
                            ? t.sectionEligible : reason(section.eligibility.reason_code)
                        }</span>
                        <MeetingList meetings={section.meetings} />
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
            )}
            {stage.milestone && (
              <dl>
                <dt>{t.project}</dt><dd>{stage.milestone.project}</dd>
                <dt>{t.deliverable}</dt><dd>{stage.milestone.deliverable}</dd>
                <dt>{t.metrics}</dt><dd>{stage.milestone.metrics.join(t.joiner)}</dd>
              </dl>
            )}
          </section>
        ))}
      </div>
    </section>
  );
}

// 推薦卡片本體；language 是這則回覆的語言。
export default function RecommendationCard({
  language = "zh",
  recommendation,
  currentRegistration,
  onOpenSection,
  onConfirmed,
  onViewResult,
  onUpdate,
  onPlanRoadmap,
  updating,
}: {
  language?: Language;
  recommendation: Recommendation;
  currentRegistration: Registration | null;
  onOpenSection: (id: string) => void;
  onConfirmed: () => void;
  onViewResult: (phase: Plan["phase"]) => void;
  onUpdate: () => void;
  onPlanRoadmap: (code: string) => void;
  updating: boolean;
}) {
  const { candidates, learning_extensions: extensions, plan, roadmap } = recommendation;
  const registration = currentRegistration ?? recommendation.registration;
  const byId = new Map(candidates.map((entry) => [entry.section_id, entry]));
  const t = CARD_TEXT[language];
  const chat = CHAT_TEXT[language];
  const reason = (code: string | null | undefined) => (code && t.reasons[code]) || t.cannotAdd;
  return (
    <CardLanguage.Provider value={language}>
    <div className="recommendation">
      {roadmap && <ResearchRoadmap roadmap={roadmap} onOpenSection={onOpenSection} />}
      {plan && registration ? (
        <PlanReview
          key={plan.plan_id}
          recommendation={recommendation}
          plan={plan}
          registration={registration}
          onOpenSection={onOpenSection}
          onConfirmed={onConfirmed}
          onViewResult={onViewResult}
        />
      ) : recommendation.plan_unavailable_reason && registration ? (
        <section className="recommend-plan">
          <h4>{t.noPlan}</h4>
          <p>{reason(recommendation.plan_unavailable_reason)}</p>
          <p>{chat.phases[registration.phase] ?? registration.phase}</p>
          <ul>
            {registration.periods.map((period) => (
              <li key={period.kind}>
                {chat.periods[period.kind] ?? period.kind} {dateTime(period.starts_at)} ～ {dateTime(period.ends_at)}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {candidates.length > 0 && (
        <section>
          <h4>{t.related(recommendation.topic)}</h4>
          <ol className="recommend-course-list">
            {candidates.map((course) => (
              <CourseCard key={course.section_id} course={course} onOpenSection={onOpenSection} />
            ))}
          </ol>
        </section>
      )}
      {extensions.length > 0 && (
        <section>
          <h4>{t.extensions}</h4>
          <ul className="recommend-extensions">
            {extensions.map((extension) => (
              <li key={extension.title}>
                <strong>{extension.title}</strong>
                <p>{extension.next_step}</p>
                {extension.section_ids.map((id) => {
                  const match = byId.get(id);
                  return match && (
                    <button key={id} className="course-title" onClick={() => onOpenSection(id)}>
                      {match.course_code} {match.course_title}
                    </button>
                  );
                })}
              </li>
            ))}
          </ul>
        </section>
      )}
      {plan || recommendation.plan_unavailable_reason ? (
        <button className="small" onClick={onUpdate} disabled={updating}>{t.refresh}</button>
      ) : roadmap && registration && ["INITIAL", "ADD_DROP"].includes(registration.phase) ? (
        <button className="small" onClick={() => onPlanRoadmap(roadmap.track_code)} disabled={updating}>{t.planThisTerm}</button>
      ) : null}
    </div>
    </CardLanguage.Provider>
  );
}
