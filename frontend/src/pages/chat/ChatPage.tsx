/** Course assistant (選課助理): conversation, candidate sections, recommendations, text and voice input.
 *
 * The panel stays mounted (hidden on other pages) so the conversation survives page changes. */
import type { Dispatch, RefObject, SetStateAction } from "react";
import { PHASES, dateTime, newRequestKey, type Registration, type Source, type User } from "../../api";
import { Meetings } from "../../components/common";
import type { ChatAttempt, ChatMessage, Confirmation, View } from "../../shared";
import ChatVoice from "./ChatVoice";
import RecommendationCard from "./RecommendationCard";

export default function ChatPage({
  view,
  transcript,
  messages,
  chatBusy,
  ask,
  setSelectedId,
  busy,
  personalLoading,
  personalError,
  reg,
  setConfirmation,
  refresh,
  navigate,
  openSource,
  speak,
  setChatInput,
  sendChat,
  chatInput,
  student,
  user,
  termId,
  lastTrackCode,
}: {
  view: View;
  transcript: RefObject<HTMLDivElement | null>;
  messages: ChatMessage[];
  chatBusy: boolean;
  ask: (text?: string, sectionId?: string, trackCode?: string) => void;
  setSelectedId: Dispatch<SetStateAction<string | null>>;
  busy: boolean;
  personalLoading: boolean;
  personalError: string;
  reg: Registration | null;
  setConfirmation: Dispatch<SetStateAction<Confirmation | null>>;
  refresh: () => void;
  navigate: (next: View) => void;
  openSource: (s: Source) => void;
  speak: (reply: ChatMessage) => void;
  setChatInput: Dispatch<SetStateAction<string>>;
  sendChat: (attempt: ChatAttempt) => Promise<void>;
  chatInput: string;
  student: boolean;
  user: User | null;
  termId: string;
  lastTrackCode?: string;
}) {
  return (
    <section className="panel chat-panel" hidden={view !== "chat"}>
      <div className="panel-title">
        <div>
          <h2>✧ 選課助理</h2>
          <p>查課、規劃研究路徑或試排。加退選期間可用中文明確指令加選或退選（例如「我要退選 CS101 A 班」），初選期間可取消登記（「幫我取消登記資料庫設計」），或用英文加選、退選單門課（Llama 3.2 3B）。</p>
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
                  disabled={chatBusy}
                  onClick={() => ask(t)}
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
                  <button key={choice.track_code} type="button" disabled={chatBusy}
                    onClick={() => ask(choice.title, undefined, choice.track_code)}>{choice.title}</button>
                ))}
              </div>
            )}
            {!!m.choices?.length && (
              <ul className="chat-choices" aria-label="待選班別">
                {m.choices.map((choice) => (
                  <li key={choice.section_id}>
                    <button className="course-title" onClick={() => setSelectedId(choice.section_id)}>
                      {choice.code} {choice.title} · {choice.section_no} 班
                    </button>
                    <p>{choice.school_name} {choice.department_name} · {choice.is_selectable ? `剩餘 ${choice.remaining} 席` : "未開放"}</p>
                    <Meetings items={choice.meetings} />
                    {m.choice_action !== "drop" && m.choice_action !== "cancel" && m.choice_action !== null &&
                      m.registration?.phase === "INITIAL" && reg?.phase === "INITIAL" && (
                      <button type="button" className="small"
                        disabled={busy || chatBusy || !choice.is_selectable || personalLoading || !!personalError}
                        onClick={() => {
                          // Like 退選此班, picking a listed section submits the original command at once.
                          if (m.prompt) {
                            ask(m.prompt, choice.section_id);
                            return;
                          }
                          const { section_id, code, title, credits, instructor_name, meetings } = choice;
                          setConfirmation({
                            section: { id: section_id, code, title, credits, instructor_name, meetings },
                            action: "apply",
                          });
                        }}>登記此班</button>
                    )}
                    {m.prompt && m.choice_action === "drop" && reg?.phase === "ADD_DROP" && (
                      <button type="button" className="small danger" disabled={chatBusy}
                        onClick={() => ask(m.prompt, choice.section_id)}>退選此班</button>
                    )}
                    {m.prompt && m.choice_action === "cancel" && reg?.phase === "INITIAL" && (
                      <button type="button" className="small danger" disabled={chatBusy}
                        onClick={() => ask(m.prompt, choice.section_id)}>取消此登記</button>
                    )}
                    {m.prompt && m.choice_action !== "drop" && m.choice_action !== "cancel" && m.choice_action !== null &&
                      m.registration?.phase === "ADD_DROP" && reg?.phase === "ADD_DROP" && (
                      <button type="button" className="small" disabled={chatBusy || !choice.is_selectable || choice.remaining <= 0}
                        onClick={() => ask(m.prompt, choice.section_id)}>加選此班</button>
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
                currentRegistration={reg}
                onOpenSection={setSelectedId}
                onConfirmed={refresh}
                onViewResult={(phase) => navigate(phase === "INITIAL" ? "applications" : "timetable")}
                onUpdate={() => m.prompt && ask(m.prompt, undefined, m.recommendation?.roadmap?.track_code)}
                onPlanRoadmap={(code) => ask("請試排這個方向的本期課程。", undefined, code)}
                updating={chatBusy}
              />
            ) : (
              <div className="sources">
                {m.sources?.map((s, j) => (
                  <button
                    className="small"
                    key={j}
                    onClick={() => openSource(s)}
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
                  <button type="button" className="small" disabled={chatBusy} onClick={() => {
                    setChatInput(m.transcript ?? "");
                    document.getElementById("question")?.focus();
                  }}>編輯辨識文字</button>
                )}
                {m.retry && <button type="button" className="small" disabled={chatBusy}
                  onClick={() => m.retry && void sendChat(m.retry)}>重送同一請求</button>}
              </div>
            )}
          </article>
        ))}
        {chatBusy && (
          <div className="message" role="status">
            <span className="spinner" /> 正在查詢資料…
          </div>
        )}
      </div>
      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          ask();
        }}
      >
        <label className="sr-only" htmlFor="question">
          輸入選課問題
        </label>
        <textarea
          id="question"
          value={chatInput}
          maxLength={1000}
          rows={2}
          placeholder="輸入你的選課問題…（英文可直接加退選，例如 Please drop CS101 A.）"
          onChange={(e) => setChatInput(e.target.value)}
        />
        <button
          className="primary"
          disabled={chatBusy || !chatInput.trim()}
        >
          {chatBusy ? "查詢中" : "送出"}
        </button>
      </form>
      {view === "chat" && student && (
        <ChatVoice key={`${user?.id}-${termId}`} disabled={chatBusy}
          onSend={(audio) => void sendChat({ kind: "voice", audio, trackCode: lastTrackCode, key: newRequestKey() })} />
      )}
      <p className="chat-note">
        {chatInput.length}/1000 字 ·
        初選登記須待分發。即時加選以提交結果為準。
      </p>
    </section>
  );
}
