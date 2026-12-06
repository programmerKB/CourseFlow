// 【檔案用途】選課助理頁：對話紀錄、候選班別、推薦卡片、文字與語音輸入。
// 【對應老師需求】T-01 自然語言加退選：中文（「我要加選 CS101 A 班」）與英文（"Please add CS101 section A."）功能相同。
//   每則訊息的標籤與按鈕跟著該則訊息的語言（chatText.ts），英文回覆不會夾雜中文標籤。
import { useEffect, useRef } from "react";
import { dateTime, type Plan, type Registration, type Source } from "../../api";
import { Meetings } from "../../components/common";
import type { Confirmation } from "../../shared";
import ChatVoice from "./ChatVoice";
import { CHAT_TEXT, languageOf, type Language } from "./chatText";
import RecommendationCard from "./RecommendationCard";
import { useConversation, type ChatMessage } from "./useConversation";

// 一則訊息的語言：伺服器回報的 language，舊回覆沒有時依文字判斷。
function messageLanguage(m: ChatMessage): Language {
  return m.language ?? (m.voice ? "zh" : languageOf(m.answer));
}

// 頁面切換時保留對話，只有帳號或學期改變才重新建立對話。
export default function ChatPage({
  active,
  canChat,
  termId,
  registration,
  canRegister,
  onOpenSection,
  onOpenSource,
  onConfirmRegistration,
  onRegistrationChange,
  onViewRegistration,
  onRequestLogin,
}: {
  active: boolean;
  canChat: boolean;
  termId: string;
  registration: Registration | null;
  canRegister: boolean;
  onOpenSection: (id: string) => void;
  onOpenSource: (source: Source) => void;
  onConfirmRegistration: (confirmation: Confirmation) => void;
  onRegistrationChange: () => void;
  onViewRegistration: (phase: Plan["phase"]) => void;
  onRequestLogin: () => void;
}) {
  const { input, setInput, messages, busy, sendText, sendVoice, retry } =
    useConversation({ termId, canChat, onRequestLogin, onRegistrationChange });
  const transcript = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => () => window.speechSynthesis?.cancel(), [active]);
  useEffect(() => {
    const list = transcript.current;
    if (!active || !list?.lastElementChild) return;
    const last = list.lastElementChild.getBoundingClientRect();
    list.scrollTop += last.top - list.getBoundingClientRect().top - 20;
  }, [active, messages.length, busy]);

  function speak(reply: ChatMessage) {
    const language = messageLanguage(reply);
    const text = [reply.answer, ...(reply.choices ?? []).map((item) => CHAT_TEXT[language].speakChoice(
      item.school_name, item.department_name, item.title, item.section_no, item.remaining,
    ))].join(" ");
    const speech = new SpeechSynthesisUtterance(text);
    speech.lang = language === "en" ? "en-US" : "zh-TW";
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
  }

  return (
    <section className="panel chat-panel" hidden={!active}>
      <div className="panel-title">
        <div>
          <h2>✧ 選課助理</h2>
          <p>中文或英文都能用文字、語音查課、加選、退選（功能相同）。初選期間可登記或取消登記，也可請助理推薦課程並試排。</p>
        </div>
      </div>
      <div className="messages" ref={transcript} aria-label="助理對話">
        {!messages.length && (
          <div className="chat-welcome">
            <span>✧</span>
            <h2>一起找到下一堂好課</h2>
            <p>輸入你的研究方向，或詢問課程名額與個人課表。</p>
            <div>
              {[
                "我的研究方向是大語言模型，請推薦並幫我選三門。",
                "我想做 RF，這學期先修什麼？",
                "我要加選 CS101 A 班",
                "我星期三有課嗎？",
                "Please enroll me in CS101, section A.",
                "Please drop CS101, section A.",
              ].map((t) => (
                <button
                  key={t}
                  disabled={busy}
                  onClick={() => sendText(t)}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => {
          const language = messageLanguage(m);
          const text = CHAT_TEXT[language];
          const action = m.action && {
            code: m.action.course_code ?? "",
            title: m.action.course_title,
            section: m.action.section_no,
            credits: m.action.total_credits,
            remaining: m.action.remaining,
          };
          return (
          <article key={i} lang={language === "en" ? "en" : "zh-Hant"}
            className={`message ${m.role}${m.recommendation ? " has-recommendation" : ""}`}>
            <small>
              {m.role === "user"
                ? text.you
                : m.mode === "unavailable"
                  ? text.unavailable
                  : m.mode === "error" ? text.failed : text.assistant}
            </small>
            {m.transcript && <p className="chat-transcript">{text.heard} {m.transcript}</p>}
            <p aria-live={m.role === "assistant" ? "polite" : undefined}>{m.voice ? text.voiceQuestion : m.answer}</p>
            {m.action && action && (
              <p>
                {m.action.status === "CANCELLED"
                  ? text.cancelled(action)
                  : m.action.status === "PENDING"
                    ? text.pending(action)
                    : text.changed(m.action.status === "DROPPED", action)
                      + (m.action.status === "ENROLLED" && m.action.notification_id ? text.email : "")}
              </p>
            )}
            {m.agent && (
              <small className="agent-trace">
                LangGraph · {m.agent.llm?.stub
                  ? text.stub
                  : m.agent.llm?.local_rules
                    ? text.localRules
                    : text.server(
                      m.agent.llm?.server_model ?? m.agent.model,
                      `${m.agent.llm?.prompt_tokens ?? "?"}+${m.agent.llm?.output_tokens ?? "?"}`,
                      `${m.agent.llm?.total_ms ?? "?"}`,
                    )}
                {" · "}{m.agent.tools.join(" → ")}
              </small>
            )}
            {m.as_of && <small>{text.asOf} {dateTime(m.as_of)}</small>}
            {m.registration && (
              <div className="chat-registration">
                <strong>{text.phases[m.registration.phase] ?? m.registration.phase}</strong>
                {m.registration.periods.map((p) => (
                  <small key={p.kind}>{text.periods[p.kind] ?? p.kind} {dateTime(p.starts_at)} ～ {dateTime(p.ends_at)}</small>
                ))}
              </div>
            )}
            {m.track_choices && (
              <div className="sources">
                {m.track_choices.map((choice) => (
                  <button key={choice.track_code} type="button" disabled={busy}
                    onClick={() => sendText(
                      text.studyPath(choice.track_code, choice.title),
                      undefined,
                      choice.track_code,
                    )}>{choice.title}</button>
                ))}
              </div>
            )}
            {!!m.choices?.length && (
              <ul className="chat-choices" aria-label={text.choiceList}>
                {m.choices.map((choice) => (
                  <li key={choice.section_id}>
                    <button className="course-title" onClick={() => onOpenSection(choice.section_id)}>
                      {choice.code} {choice.title} · {text.section(choice.section_no)}
                    </button>
                    <p>
                      {choice.school_name} {choice.department_name} · {choice.is_selectable ? text.seats(choice.remaining) : text.notOpen}
                    </p>
                    <Meetings items={choice.meetings} language={language} />
                    {m.choice_action !== "drop" && m.choice_action !== "cancel" && m.choice_action !== null &&
                      m.registration?.phase === "INITIAL" && registration?.phase === "INITIAL" && (
                      <button type="button" className="small"
                        disabled={busy || !canRegister || !choice.is_selectable}
                        onClick={() => {
                          // Like 退選此班, picking a listed section submits the original command at once.
                          if (m.prompt) {
                            sendText(m.prompt, choice.section_id);
                            return;
                          }
                          const { section_id, code, title, credits, instructor_name, meetings } = choice;
                          onConfirmRegistration({
                            section: { id: section_id, code, title, credits, instructor_name, meetings },
                            action: "apply",
                          });
                        }}>{text.register}</button>
                    )}
                    {m.prompt && m.choice_action === "drop" && registration?.phase === "ADD_DROP" && (
                      <button type="button" className="small danger" disabled={busy}
                        onClick={() => sendText(m.prompt, choice.section_id)}>{text.drop}</button>
                    )}
                    {m.prompt && m.choice_action === "cancel" && registration?.phase === "INITIAL" && (
                      <button type="button" className="small danger" disabled={busy}
                        onClick={() => sendText(m.prompt, choice.section_id)}>{text.cancel}</button>
                    )}
                    {m.prompt && m.choice_action !== "drop" && m.choice_action !== "cancel" && m.choice_action !== null &&
                      m.registration?.phase === "ADD_DROP" && registration?.phase === "ADD_DROP" && (
                      <button type="button" className="small" disabled={busy || !choice.is_selectable || choice.remaining <= 0}
                        onClick={() => sendText(m.prompt, choice.section_id)}>{text.add}</button>
                    )}
                  </li>
                ))}
                {m.choice_total && m.choice_total > m.choices.length
                  ? <li>{text.found(m.choice_total)}</li> : null}
              </ul>
            )}
            {m.recommendation ? (
              <RecommendationCard
                language={language}
                recommendation={m.recommendation}
                currentRegistration={registration}
                onOpenSection={onOpenSection}
                onConfirmed={onRegistrationChange}
                onViewResult={onViewRegistration}
                onUpdate={() => m.prompt && sendText(m.prompt, undefined, m.recommendation?.roadmap?.track_code)}
                onPlanRoadmap={(code) => sendText(
                  text.trialSchedule,
                  undefined,
                  code,
                )}
                updating={busy}
              />
            ) : (
              <div className="sources">
                {m.sources?.map((s, j) => (
                  <button
                    className="small"
                    key={j}
                    onClick={() => onOpenSource(s)}
                  >
                    {s.title}
                  </button>
                ))}
              </div>
            )}
            {m.role === "assistant" && (
              <div className="chat-actions">
                {window.speechSynthesis && typeof SpeechSynthesisUtterance !== "undefined" &&
                  <button type="button" className="small" onClick={() => speak(m)}>{text.readAloud}</button>}
                {m.transcript && (
                  <button type="button" className="small" disabled={busy} onClick={() => {
                    setInput(m.transcript ?? "");
                    inputRef.current?.focus();
                  }}>{text.editTranscript}</button>
                )}
                {m.retry && <button type="button" className="small" disabled={busy}
                  onClick={() => m.retry && void retry(m.retry)}>{text.retry}</button>}
              </div>
            )}
          </article>
          );
        })}
        {busy && (
          <div className="message" role="status">
            <span className="spinner" /> 正在查詢資料…
          </div>
        )}
      </div>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          sendText();
        }}
      >
        <label className="sr-only" htmlFor="question">
          輸入選課問題
        </label>
        <textarea
          id="question"
          ref={inputRef}
          value={input}
          maxLength={1000}
          rows={2}
          placeholder="輸入你的選課問題…（中文或英文都可直接加退選，例如「我要加選 CS101 A 班」或 Please drop CS101 A.）"
          onChange={(e) => setInput(e.target.value)}
        />
        <button
          className="primary"
          disabled={busy || !input.trim()}
        >
          {busy ? "查詢中" : "送出"}
        </button>
      </form>
      {active && canChat && <ChatVoice disabled={busy} onSend={sendVoice} />}
      <p className="chat-note">
        {input.length}/1000 字 ·
        初選登記須待分發。即時加選以提交結果為準。
      </p>
    </section>
  );
}
