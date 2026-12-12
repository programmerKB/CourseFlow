// 【檔案用途】網址狀態：目前頁面、學期、開啟的班別與教務管理的功能（?admin=）都存在網址裡，
//   重新整理、上一頁／下一頁都能還原。
// 【呼叫者】App.tsx（useCourseLocation），切換學期、開關班別詳情、站內連結都呼叫這裡回傳的函式。
import { useLayoutEffect, useState } from "react";
import type { Source, Term } from "./api";
import type { View } from "./shared";

const ADMIN_PANEL_KEY = "course-admin-panel";

// 網址路徑 → 頁面代號（不認得的路徑回到課程查詢）。
function viewFromPath(pathname: string): View {
  switch (pathname) {
    case "/applications": return "applications";
    case "/timetable": return "timetable";
    case "/chat": return "chat";
    case "/teaching": return "teaching";
    case "/admin": return "admin";
    case "/rules": return "rules";
    default: return "courses";
  }
}

// 沒有指定學期時的預設：上次選的學期 → 115-1 → 第一個學期。
function defaultTerm(terms: Term[]) {
  const saved = localStorage.getItem("course-term");
  return terms.find((term) => term.id === saved)
    ?? terms.find((term) => term.code.startsWith("115-1"))
    ?? terms[0];
}

// 網址裡的學期不存在（或看不到）時移除學期與班別；可切換多個學期時把目前學期寫進網址。
function normalizeTerm(url: URL, terms: Term[]) {
  const linkedTerm = url.searchParams.get("term");
  if (linkedTerm && !terms.some((term) => term.id === linkedTerm)) {
    url.searchParams.delete("term");
    url.searchParams.delete("section");
  }
  // Store the resolved term in each history entry when the user can switch terms.
  const fallback = defaultTerm(terms);
  if (fallback && terms.length > 1 && !url.searchParams.get("term")) {
    url.searchParams.set("term", fallback.id);
  }
}

// ★ 網址是頁面、學期、開啟班別的唯一來源：切換學期、開關班別詳情、站內連結都經由 writeLocation 更新網址。
export function useCourseLocation(terms: Term[], boot: boolean) {
  const [url, setUrl] = useState(() => new URL(location.href));
  const view = viewFromPath(url.pathname);
  const linkedTerm = url.searchParams.get("term");
  const term = terms.find((entry) => entry.id === linkedTerm) ?? defaultTerm(terms);
  const termId = term?.id ?? "";
  const sectionId = !linkedTerm || linkedTerm === termId ? url.searchParams.get("section") : null;
  // 教務管理目前的功能；是否有效由 AdminPage 判斷（無效或沒有時顯示「學生選課」）。
  const adminPanel = view === "admin" ? url.searchParams.get("admin") : null;

  useLayoutEffect(() => {
    const readLocation = () => {
      const current = new URL(location.href);
      // The term list is empty during startup, before a link can be validated.
      if (!boot) normalizeTerm(current, terms);
      if (current.href !== location.href) history.replaceState(history.state, "", current);
      setUrl(current);
    };
    readLocation();
    addEventListener("popstate", readLocation);
    return () => removeEventListener("popstate", readLocation);
  }, [terms, boot]);

  // 唯一更新網址的地方：push 新增一筆瀏覽紀錄，replace 取代目前這筆。
  function writeLocation(next: URL, mode: "push" | "replace" = "push", openedSection = false) {
    if (next.href === location.href) return;
    const state = openedSection ? { openedSection: true } : null;
    if (mode === "replace") history.replaceState(state, "", next);
    else history.pushState(state, "", next);
    setUrl(next);
  }

  // 切換頁面（保留目前學期）；回到教務管理時停在上次選的功能。
  function navigate(next: View) {
    const target = new URL(`/${next}`, location.origin);
    if (linkedTerm) target.searchParams.set("term", linkedTerm);
    const lastPanel = next === "admin" ? localStorage.getItem(ADMIN_PANEL_KEY) : null;
    if (lastPanel) target.searchParams.set("admin", lastPanel);
    writeLocation(target);
  }

  // 切換教務管理的功能：下拉選單用 push（上一頁回到前一個功能），建立學期後的自動切換用 replace。
  function selectAdminPanel(panel: string, mode: "push" | "replace" = "push") {
    localStorage.setItem(ADMIN_PANEL_KEY, panel);
    const target = new URL(location.href);
    target.searchParams.set("admin", panel);
    writeLocation(target, mode);
  }

  // 切換學期：網址換成新學期並關閉班別詳情。
  function selectTerm(id: string) {
    if (id === termId) return;
    const target = new URL(location.href);
    target.searchParams.set("term", id);
    target.searchParams.delete("section");
    writeLocation(target);
  }

  // 開啟班別詳情：網址加上 section；從目前頁面開啟時，上一頁會回到沒有詳情的畫面。
  function openSection(id: string) {
    const target = new URL(location.href);
    if (termId) target.searchParams.set("term", termId);
    target.searchParams.set("section", id);
    // When opening a dialog from the current page, Back returns to that page without the dialog.
    const openedHere = !sectionId || history.state?.openedSection === true;
    writeLocation(target, sectionId ? "replace" : "push", openedHere);
  }

  // 關閉班別詳情：剛從本頁開啟的就回上一頁，否則直接移除網址的 section。
  function closeSection() {
    if (history.state?.openedSection === true) {
      history.back();
      return;
    }
    const target = new URL(location.href);
    target.searchParams.delete("section");
    writeLocation(target, "replace");
  }

  // 開啟助理回覆裡的課程連結；學期無法瀏覽時回傳 false，讓呼叫者顯示提示。
  function openSource(source: Source) {
    const target = new URL(source.url, location.origin);
    if (target.origin !== location.origin) return true;
    const sourceTerm = source.term_id ?? target.searchParams.get("term");
    if (sourceTerm && !terms.some((entry) => entry.id === sourceTerm)) return false;
    if (sourceTerm || termId) target.searchParams.set("term", sourceTerm ?? termId);
    if (source.section_id) target.searchParams.set("section", source.section_id);
    writeLocation(target);
    return true;
  }

  return {
    view, term, termId, sectionId, adminPanel,
    navigate, selectTerm, selectAdminPanel, openSection, closeSection, openSource,
  };
}
