/** Types, constants and small helpers shared by App.tsx, the pages and the dialogs. */
import type { ReactNode } from "react";
import type { ChatResponse, Section, Term } from "./api";

export type View =
  | "courses"
  | "applications"
  | "timetable"
  | "chat"
  | "teaching"
  | "admin"
  | "rules";
export type Mutation = (path: string, method: string, body?: unknown) => Promise<any>;
export type TextChat = { kind: "text"; text: string; sectionId?: string; trackCode?: string; key: string; signature: string };
export type VoiceChat = { kind: "voice"; audio: Blob; trackCode?: string; key: string };
export type ChatAttempt = TextChat | VoiceChat;
export type ChatMessage = Partial<ChatResponse> & {
  role: "user" | "assistant";
  answer: string;
  prompt?: string;
  retry?: ChatAttempt;
};
export type NavItem = { id: View; label: string; icon: string };
/** The section and action waiting in the confirmation dialog. */
export type Confirmation = {
  section: Pick<Section, "id" | "code" | "title" | "credits" | "instructor_name" | "meetings">;
  action: "apply" | "cancel" | "add" | "drop";
};
/** Renders the login / apply / add / drop / cancel control for a section. */
export type SectionAction = (s: Section, status?: "ENROLLED" | "PENDING") => ReactNode;
export type CatalogOptions = {
  courses: { id: string; code: string; title: string }[];
  instructors: { id: string; name: string; department_id: string }[];
  departments: { id: string; name: string }[];
};

export const EMPTY_FILTERS = { q: "", school_code: "", department_id: "", topic_code: "", instructor: "", weekday: "" };
export type Filters = typeof EMPTY_FILTERS;
export const NAV: { id: View; label: string; icon: string }[] = [
  { id: "courses", label: "課程查詢", icon: "▦" },
  { id: "applications", label: "我的選課", icon: "☷" },
  { id: "timetable", label: "我的課表", icon: "▤" },
  { id: "chat", label: "選課助理", icon: "✧" },
  { id: "rules", label: "選課規則", icon: "◈" },
];
export const route = (): View => {
  const p = location.pathname.slice(1);
  return ["applications", "timetable", "chat", "teaching", "admin", "rules"].includes(p)
    ? (p as View)
    : "courses";
};
export const message = (e: unknown) =>
  e instanceof Error ? e.message : "操作未完成，請重新嘗試。";

export function removeUnavailableTermLink(list: Term[], url: URL) {
  const linkedTerm = url.searchParams.get("term");
  if (!linkedTerm || list.some((term) => term.id === linkedTerm)) return false;
  url.searchParams.delete("term");
  url.searchParams.delete("section");
  return true;
}
