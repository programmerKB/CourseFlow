// 【檔案用途】前端共用的型別、常數與小工具（App.tsx、各頁面與對話框都會用到）。
/** Types, constants and small helpers shared by App.tsx, the pages and the dialogs. */
import type { ReactNode } from "react";
import type { Section } from "./api";

// 所有頁面的代號（也是網址路徑，例如 /timetable）。
export type View =
  | "courses"
  | "applications"
  | "timetable"
  | "chat"
  | "teaching"
  | "admin"
  | "rules";
// 送出會修改資料的請求（加選、退選、登記…）的函式型別，由 App.tsx 的 mutate 實作。
export type Mutation = <T = void>(path: string, method: string, body?: unknown) => Promise<T>;
// 側邊欄的一個項目。
export type NavItem = { id: View; label: string; icon: string };
/** The section and action waiting in the confirmation dialog. */
export type Confirmation = {
  section: Pick<Section, "id" | "code" | "title" | "credits" | "instructor_name" | "meetings">;
  action: "apply" | "cancel" | "add" | "drop";
};
/** Renders the login / apply / add / drop / cancel control for a section. */
export type SectionAction = (s: Section, status?: "ENROLLED" | "PENDING") => ReactNode;
// 新增班別時的選項：課程、教師、系所。
export type CatalogOptions = {
  courses: { id: string; code: string; title: string }[];
  instructors: { id: string; name: string; department_id: string }[];
  departments: { id: string; name: string }[];
};

// 課程查詢的篩選條件（初始為空）。
export const EMPTY_FILTERS = { q: "", school_code: "", department_id: "", topic_code: "", instructor: "", weekday: "" };
export type Filters = typeof EMPTY_FILTERS;
// 側邊欄項目（學生看到的頁面）。
export const NAV: { id: View; label: string; icon: string }[] = [
  { id: "courses", label: "課程查詢", icon: "▦" },
  { id: "applications", label: "我的選課", icon: "☷" },
  { id: "timetable", label: "我的課表", icon: "▤" },
  { id: "chat", label: "選課助理", icon: "✧" },
  { id: "rules", label: "選課規則", icon: "◈" },
];
// 班別的初選登記人數是否已達上限（學期未設定上限時永遠為 false）。
export const applicationsFull = (s: Section) =>
  s.application_limit != null && (s.application_count ?? 0) >= s.application_limit;
// 錯誤物件 → 要顯示給使用者的中文訊息。
export const message = (e: unknown) =>
  e instanceof Error ? e.message : "操作未完成，請重新嘗試。";
