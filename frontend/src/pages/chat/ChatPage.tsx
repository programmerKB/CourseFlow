// 【檔案用途】選課助理頁：對話紀錄、候選班別、推薦卡片、文字與語音輸入。
// 【對應老師需求】T-01 英文自然語言加退選（例如 "Please add CS101 section A."）。
import { useEffect, useRef } from "react";
import { PHASES, dateTime, type Plan, type Registration, type Source } from "../../api";
import { Meetings } from "../../components/common";
import type { Confirmation } from "../../shared";
import ChatVoice from "./ChatVoice";
import RecommendationCard from "./RecommendationCard";
import { useConversation, type ChatMessage } from "./useConversation";

function isEnglishReply(reply: ChatMessage) {
  return reply.language === "en" || (!reply.language && /^[a-z]{2,}\b/i.test(reply.answer.trim()));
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
    const text = [reply.answer, ...(reply.choices ?? []).map(
      (item) => `${item.school_name} ${item.department_name} ${item.title} ${item.section_no} 班，剩餘 ${item.remaining} 席`,
    )].join(" ");
    const speech = new SpeechSynthesisUtterance(text);
    speech.lang = isEnglishReply(reply) ? "en-US" : "zh-TW";
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(speech);
  }

  return (
    <section className="panel chat-panel" hidden={!active}>
      <div className="panel-title">
        <div>
          <h2>✧ 選課助理</h2>
          <p>可用中文或英文文字、語音查課、加選、退選。初選期間可登記或取消登記，也可請助理推薦課程並試排。</p>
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
                "找星期二還有空位的電子系課",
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
        {messages.map((m, i) => (
          <article key={i} className={`message ${m.role}${m.recommendation ? " has-recommendation" : ""}`}>
            <small>
              {m.role === "user"
                ? "你"
                : m.mode === "unavailable"
                  ? "助理暫時無法使用"
                  : m.mode === "error" ? "操作未完成" : "選課助理"}
            </small>
            {m.transcript && <p className="chat-transcript">語音辨識 {m.transcript}</p>}
            <p aria-live={m.role === "assistant" ? "polite" : undefined}>{m.answer}</p>
            {m.action && (m.action.status === "CANCELLED" ? (
              <p>
                已取消初選登記 {m.action.course_code ?? ""} {m.action.course_title} {m.action.section_no} 班
                · 初選截止前可重新登記
              </p>
            ) : m.action.status === "PENDING" ? (
              <p>
                已登記初選 {m.action.course_code ?? ""} {m.action.course_title} {m.action.section_no} 班
                · 待分發，錄取以分發公布為準
              </p>
            ) : (
              <p>
                {m.action.status === "DROPPED" ? "已退選" : "已加選"} {m.action.course_code ?? ""}{" "}
                {m.action.course_title} {m.action.section_no} 班 · 本學期正式選課 {m.action.total_credits} 學分
                · 此班剩餘 {m.action.remaining} 席
                {m.action.status === "ENROLLED" && m.action.notification_id && " · 選課確認信已排入寄送（Gmail）"}
              </p>
            ))}
            {m.agent && (
              <small className="agent-trace">
                LangGraph · {m.agent.llm?.stub
                  ? "固定測試規則（CHAT_STUB），未呼叫 LLM"
                  : m.agent.llm?.local_rules
                    ? "完整句型由本機規則判讀，未呼叫 LLM"
                    : `${m.agent.llm?.server_model ?? m.agent.model} 伺服器回報 ${m.agent.llm?.prompt_tokens ?? "?"}+${m.agent.llm?.output_tokens ?? "?"} tokens · ${m.agent.llm?.total_ms ?? "?"} ms`}
                {" · "}{m.agent.tools.join(" → ")}
              </small>
            )}
            {m.as_of && <small>查詢時間 {dateTime(m.as_of)}</small>}
            {m.registration && (
              <div className="chat-registration">
                <strong>{PHASES[m.registration.phase]}</strong>
                {m.registration.periods.map((p) => (
                  <small key={p.kind}>{p.kind === "INITIAL" ? "初選" : "加退選"} {dateTime(p.starts_at)} ～ {dateTime(p.ends_at)}</small>
                ))}
              </div>
            )}
            {m.track_choices && (
              <div className="sources">
                {m.track_choices.map((choice) => (
                  <button key={choice.track_code} type="button" disabled={busy}
                    onClick={() => sendText(
                      isEnglishReply(m) ? `Show the study path for ${choice.track_code}.` : choice.title,
                      undefined,
                      choice.track_code,
                    )}>{choice.title}</button>
                ))}
              </div>
            )}
            {!!m.choices?.length && (
              <ul className="chat-choices" aria-label="待選班別">
                {m.choices.map((choice) => (
                  <li key={choice.section_id}>
                    <button className="course-title" onClick={() => onOpenSection(choice.section_id)}>
                      {choice.code} {choice.title} · {choice.section_no} 班
                    </button>
                    <p>{choice.school_name} {choice.department_name} · {choice.is_selectable ? `剩餘 ${choice.remaining} 席` : "未開放"}</p>
                    <Meetings items={choice.meetings} />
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
                        }}>登記此班</button>
                    )}
                    {m.prompt && m.choice_action === "drop" && registration?.phase === "ADD_DROP" && (
                      <button type="button" className="small danger" disabled={busy}
                        onClick={() => sendText(m.prompt, choice.section_id)}>退選此班</button>
                    )}
                    {m.prompt && m.choice_action === "cancel" && registration?.phase === "INITIAL" && (
                      <button type="button" className="small danger" disabled={busy}
                        onClick={() => sendText(m.prompt, choice.section_id)}>取消此登記</button>
                    )}
                    {m.prompt && m.choice_action !== "drop" && m.choice_action !== "cancel" && m.choice_action !== null &&
                      m.registration?.phase === "ADD_DROP" && registration?.phase === "ADD_DROP" && (
                      <button type="button" className="small" disabled={busy || !choice.is_selectable || choice.remaining <= 0}
                        onClick={() => sendText(m.prompt, choice.section_id)}>加選此班</button>
                    )}
                  </li>
                ))}
                {m.choice_total && m.choice_total > m.choices.length
                  ? <li>找到 {m.choice_total} 班。可用課程查詢查看完整清單。</li> : null}
              </ul>
            )}
            {m.recommendation ? (
              <RecommendationCard
                recommendation={m.recommendation}
                currentRegistration={registration}
                onOpenSection={onOpenSection}
                onConfirmed={onRegistrationChange}
                onViewResult={onViewRegistration}
                onUpdate={() => m.prompt && sendText(m.prompt, undefined, m.recommendation?.roadmap?.track_code)}
                onPlanRoadmap={(code) => sendText(
                  isEnglishReply(m) ? "Build a trial schedule." : "請試排這個方向的本期課程。",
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
                  <button type="button" className="small" onClick={() => speak(m)}>朗讀回覆</button>}
                {m.transcript && (
                  <button type="button" className="small" disabled={busy} onClick={() => {
                    setInput(m.transcript ?? "");
                    inputRef.current?.focus();
                  }}>編輯辨識文字</button>
                )}
                {m.retry && <button type="button" className="small" disabled={busy}
                  onClick={() => m.retry && void retry(m.retry)}>重送同一請求</button>}
              </div>
            )}
          </article>
        ))}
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
          placeholder="輸入你的選課問題…（英文可直接加退選，例如 Please drop CS101 A.）"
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
