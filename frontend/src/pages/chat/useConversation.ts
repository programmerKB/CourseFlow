// 【檔案用途】選課助理的對話狀態：同一帳號與學期的訊息、送出、失敗重送與取消。
// 【對應老師需求】T-01 自然語言加退選（中文或英文；文字與語音都經由 /chat、/chat/voice）
// 【呼叫者】pages/chat/ChatPage.tsx
import { useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, newRequestKey, type ChatResponse } from "../../api";
import { message } from "../../shared";
import { CLIENT_ERRORS, hasChinese, languageOf } from "./chatText";

// 一次送出的內容（文字或語音），失敗可用同一個 Idempotency-Key 重送。
type ChatAttempt =
  | { kind: "text"; text: string; sectionId?: string; choiceKey?: string; trackCode?: string; key: string; signature: string }
  | { kind: "voice"; audio: Blob; trackCode?: string; key: string };

// 對話畫面上的一則訊息（學生提問或助理回覆）。
// language 決定這則訊息的標籤用中文或英文；語音提問在回覆送達後才知道語言。
export type ChatMessage = Partial<ChatResponse> & {
  role: "user" | "assistant";
  answer: string;
  prompt?: string;
  retry?: ChatAttempt;
  voice?: boolean;
  key?: string;
};

// 請求失敗時的語言：伺服器有回報就用它，否則依學生送出的文字（或語音辨識文字）判斷。
function attemptLanguage(attempt: ChatAttempt, details?: Record<string, any>) {
  const text = attempt.kind === "text" ? attempt.text : details?.transcript;
  return details?.language ?? (text ? languageOf(text) : undefined);
}

// ★ 選課助理的對話狀態：訊息、送出中、重送與取消；換帳號或學期時 ChatPage 重新掛載，對話清空。
export function useConversation({
  termId,
  canChat,
  onRequestLogin,
  onRegistrationChange,
}: {
  termId: string;
  canChat: boolean;
  onRequestLogin: () => void;
  onRegistrationChange: () => void;
}) {
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const request = useRef<AbortController | null>(null);
  const keys = useRef(new Map<string, string>());
  const trackCode = [...messages].reverse().find((item) => item.recommendation?.roadmap)
    ?.recommendation?.roadmap?.track_code;

  // ChatPage remounts on a different account or term, but stays mounted between views.
  useLayoutEffect(() => () => request.current?.abort(), []);

  // 送出文字或語音到 /chat、/chat/voice；同一時間只送一個請求，網路或伺服器錯誤時保留重送按鈕。
  async function send(attempt: ChatAttempt) {
    if (request.current) return;
    if (!canChat) {
      onRequestLogin();
      return;
    }

    const control = new AbortController();
    request.current = control;
    if (attempt.kind === "text") {
      keys.current.set(attempt.signature, attempt.key);
      setInput("");
    }
    setMessages((current) => [
      ...current.map((item) => item.retry?.key === attempt.key ? { ...item, retry: undefined } : item),
      attempt.kind === "text"
        ? { role: "user", answer: attempt.text, language: languageOf(attempt.text) }
        : { role: "user", answer: "", voice: true, key: attempt.key },
    ]);
    setBusy(true);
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
          message: attempt.text, term_id: termId || undefined, section_id: attempt.sectionId,
          choice_key: attempt.choiceKey, track_code: attempt.trackCode,
        }),
      });
      if (control.signal.aborted) return;
      if (attempt.kind === "text") keys.current.delete(attempt.signature);
      // 選課已變更：之前失敗而保留的請求編號不再沿用，重打同一句會是新的請求，不會重播舊結果。
      if (result.action) keys.current.clear();
      setMessages((current) => [...labelVoice(result.action ? closeChoice(current, attempt) : current, attempt, result.language), {
        role: "assistant",
        ...result,
        prompt: attempt.kind === "text" ? attempt.text : result.transcript,
      }]);
      if (result.action) onRegistrationChange();
    } catch (error) {
      if (control.signal.aborted) return;
      const details = error instanceof ApiError ? error.details : undefined;
      const retry = error instanceof ApiError && (error.status === 0 || error.status === 408 || error.status >= 500);
      if (attempt.kind === "text" && !retry) keys.current.delete(attempt.signature);
      const language = attemptLanguage(attempt, details);
      const code = error instanceof ApiError && error.status === 413 && attempt.kind === "voice"
        && error.code !== "VOICE_TOO_LONG" ? "VOICE_TOO_LARGE" : error instanceof ApiError ? error.code : "";
      const text = message(error);
      setMessages((current) => [...labelVoice(code === "CHAT_CHOICE_INVALID" ? closeChoice(current, attempt) : current,
        attempt, language), {
        role: "assistant",
        // 前端產生的錯誤（連線中斷等）依提問語言顯示；伺服器的錯誤訊息通常已是提問的語言，
        // 英文提問若仍收到中文說明（例如錄音錯誤），改用英文對照或通用的英文說明。
        answer: language === "en" && (!(error instanceof ApiError && error.details) || hasChinese(text))
          ? CLIENT_ERRORS[code] ?? (hasChinese(text) ? CLIENT_ERRORS.REQUEST_FAILED : text)
          : code === "VOICE_TOO_LARGE" ? "每段音訊最多 5 MiB，請縮短後重試。" : text,
        mode: retry ? "unavailable" : "error",
        sources: details?.sources,
        registration: details?.registration,
        transcript: details?.transcript,
        language,
        agent: details?.agent,
        retry: retry ? attempt : undefined,
      }]);
    } finally {
      if (request.current === control) request.current = null;
      if (!control.signal.aborted) setBusy(false);
    }
  }

  function closeChoice(current: ChatMessage[], attempt: ChatAttempt) {
    if (attempt.kind !== "text" || !attempt.choiceKey) return current;
    return current.map((item) => item.choice_key === attempt.choiceKey ? { ...item, choice_key: undefined } : item);
  }

  // 語音提問送出時還不知道語言，回覆送達後標上語言（標籤顯示「語音提問」或 "Voice question"）。
  function labelVoice(current: ChatMessage[], attempt: ChatAttempt, language?: "en" | "zh") {
    if (attempt.kind !== "voice" || !language) return current;
    return current.map((item) => item.voice && item.key === attempt.key ? { ...item, language } : item);
  }

  // 送出文字：相同內容沿用上次的請求編號，避免重送時重複加選。
  function sendText(text = input, options: { sectionId?: string; choiceKey?: string; selectedTrack?: string } = {}) {
    text = text.trim();
    if (!text || request.current) return;
    const { sectionId, choiceKey, selectedTrack } = options;
    const track = selectedTrack ?? trackCode;
    const signature = JSON.stringify([text, sectionId, choiceKey, track]);
    const key = keys.current.get(signature) ?? newRequestKey();
    void send({ kind: "text", text, sectionId, choiceKey, trackCode: track, key, signature });
  }

  // 送出一段錄音。
  function sendVoice(audio: Blob) {
    void send({ kind: "voice", audio, trackCode, key: newRequestKey() });
  }

  return { input, setInput, messages, busy, sendText, sendVoice, retry: send };
}
