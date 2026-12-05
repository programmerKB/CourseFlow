// 【檔案用途】選課助理的對話狀態：同一帳號與學期的訊息、送出、失敗重送與取消。
// 【對應老師需求】T-01 英文對話加退選（文字與語音都經由 /chat、/chat/voice）
// 【呼叫者】pages/chat/ChatPage.tsx
import { useLayoutEffect, useRef, useState } from "react";
import { api, ApiError, newRequestKey, type ChatResponse } from "../../api";
import { message } from "../../shared";

// 一次送出的內容（文字或語音），失敗可用同一個 Idempotency-Key 重送。
type ChatAttempt =
  | { kind: "text"; text: string; sectionId?: string; trackCode?: string; key: string; signature: string }
  | { kind: "voice"; audio: Blob; trackCode?: string; key: string };

// 對話畫面上的一則訊息（學生提問或助理回覆）。
export type ChatMessage = Partial<ChatResponse> & {
  role: "user" | "assistant";
  answer: string;
  prompt?: string;
  retry?: ChatAttempt;
};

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
      { role: "user", answer: attempt.kind === "text" ? attempt.text : "語音提問" },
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
          message: attempt.text, term_id: termId || undefined, section_id: attempt.sectionId, track_code: attempt.trackCode,
        }),
      });
      if (control.signal.aborted) return;
      if (attempt.kind === "text") keys.current.delete(attempt.signature);
      setMessages((current) => [...current, {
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
      setMessages((current) => [...current, {
        role: "assistant",
        answer: error instanceof ApiError && error.status === 413 && attempt.kind === "voice"
          ? (error.code === "VOICE_TOO_LONG" ? error.message : "每段音訊最多 5 MiB，請縮短後重試。")
          : message(error),
        mode: retry ? "unavailable" : "error",
        sources: details?.sources,
        registration: details?.registration,
        transcript: details?.transcript,
        language: details?.language,
        agent: details?.agent,
        retry: retry ? attempt : undefined,
      }]);
    } finally {
      if (request.current === control) request.current = null;
      if (!control.signal.aborted) setBusy(false);
    }
  }

  // 送出文字：相同內容沿用上次的請求編號，避免重送時重複加選。
  function sendText(text = input, sectionId?: string, selectedTrack?: string) {
    text = text.trim();
    if (!text || request.current) return;
    const track = selectedTrack ?? trackCode;
    const signature = JSON.stringify([text, sectionId, track]);
    const key = keys.current.get(signature) ?? newRequestKey();
    void send({ kind: "text", text, sectionId, trackCode: track, key, signature });
  }

  // 送出一段錄音。
  function sendVoice(audio: Blob) {
    void send({ kind: "voice", audio, trackCode, key: newRequestKey() });
  }

  return { input, setInput, messages, busy, sendText, sendVoice, retry: send };
}
