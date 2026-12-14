// 【檔案用途】選課助理每則訊息的標籤文字（中文／英文）：英文回覆的作者、按鈕、班別與結果都用英文，不混用中文。
// 【對應老師需求】T-01 自然語言加退選；中文與英文功能相同，回覆只用一種語言。
// 【呼叫者】pages/chat/ChatPage.tsx、pages/chat/useConversation.ts
import { PHASES } from "../../api";

export type Language = "zh" | "en";

// 與後端 agent/i18n.py 的 is_english 相同：英文請求開頭，或沒有中日韓文字且至少有一個英文單字。
const CJK = /[　-〿㐀-䶿一-鿿豈-﫿＀-￯]/;
const ENGLISH_START =
  /^\s*(?:please|add|drop|cancel|enroll|register|remove|can|could|would|show|find|list|what|which|when|how|recommend|suggest|i|my)\b/i;
const ENGLISH_WORD = /(?:^|[^A-Za-z])(?=[A-Za-z]*[a-z])[A-Za-z]{2,}(?![A-Za-z])/;

// 文字裡有沒有中文（英文回覆遇到伺服器的中文訊息時改用英文說明）。
export function hasChinese(text: string) {
  return CJK.test(text);
}

// 一段文字的語言（只有課號或縮寫，例如「CS101」，算中文）。
export function languageOf(text: string): Language {
  const value = text.normalize("NFKC");
  return ENGLISH_START.test(value) || (!CJK.test(value) && ENGLISH_WORD.test(value)) ? "en" : "zh";
}

type Action = { code: string; title: string; section: string; credits: string; remaining: number };

// 標籤文字表：同一個鍵在兩種語言各一份。
export const CHAT_TEXT = {
  zh: {
    you: "你",
    assistant: "選課助理",
    failed: "操作未完成",
    unavailable: "助理暫時無法使用",
    voiceQuestion: "語音提問",
    heard: "語音辨識",
    asOf: "查詢時間",
    roomTba: "教室待公告",
    readAloud: "朗讀回覆",
    editTranscript: "編輯辨識文字",
    retry: "重送同一請求",
    choiceList: "待選班別",
    section: (no: string) => `${no} 班`,
    seats: (n: number) => `剩餘 ${n} 席`,
    notOpen: "未開放",
    register: "登記此班",
    drop: "退選此班",
    cancel: "取消此登記",
    add: "加選此班",
    found: (n: number) => `找到 ${n} 班。可用課程查詢查看完整清單。`,
    phases: PHASES,
    periods: { INITIAL: "初選", ADD_DROP: "加退選" } as Record<string, string>,
    cancelled: (a: Action) => `已取消初選登記 ${a.code} ${a.title} ${a.section} 班 · 初選截止前可重新登記`,
    pending: (a: Action) => `已登記初選 ${a.code} ${a.title} ${a.section} 班 · 待分發，錄取以分發公布為準`,
    changed: (dropped: boolean, a: Action) =>
      `${dropped ? "已退選" : "已加選"} ${a.code} ${a.title} ${a.section} 班 · 本學期正式選課 ${a.credits} 學分`
      + ` · 此班剩餘 ${a.remaining} 席`,
    email: " · 選課確認信已排入寄送（Gmail）",
    stub: "固定測試規則（CHAT_STUB），未呼叫 LLM",
    localRules: "完整句型由本機規則判讀，未呼叫 LLM",
    server: (model: string, tokens: string, ms: string) => `${model} 伺服器回報 ${tokens} tokens · ${ms} ms`,
    speakChoice: (school: string, department: string, title: string, section: string, remaining: number) =>
      `${school} ${department} ${title} ${section} 班，剩餘 ${remaining} 席`,
    studyPath: (_code: string, title: string) => title,
    trialSchedule: "請試排這個方向的本期課程。",
  },
  en: {
    you: "You",
    assistant: "Course assistant",
    failed: "Not completed",
    unavailable: "Assistant unavailable",
    voiceQuestion: "Voice question",
    heard: "Heard:",
    asOf: "As of",
    roomTba: "Room TBA",
    readAloud: "Read aloud",
    editTranscript: "Edit transcript",
    retry: "Retry the same request",
    choiceList: "Sections to choose",
    section: (no: string) => `section ${no}`,
    seats: (n: number) => `${n} ${n === 1 ? "seat" : "seats"} left`,
    notOpen: "Not open",
    register: "Register for this section",
    drop: "Drop this section",
    cancel: "Cancel this registration",
    add: "Add this section",
    found: (n: number) => `Found ${n} sections. Use Course search to see the full list.`,
    phases: {
      UPCOMING: "Initial registration not open yet",
      INITIAL: "Initial registration open",
      AWAITING_ALLOCATION: "Awaiting allocation results",
      RESULTS: "Allocation results published",
      ADD_DROP: "Add/drop open",
      CLOSED: "Registration closed",
    } as Record<string, string>,
    periods: { INITIAL: "Initial registration", ADD_DROP: "Add/drop" } as Record<string, string>,
    cancelled: (a: Action) =>
      `Initial registration cancelled: ${a.code} ${a.title}, section ${a.section}`
      + " · You can register again before initial registration closes",
    pending: (a: Action) =>
      `Initial registration submitted: ${a.code} ${a.title}, section ${a.section}`
      + " · Pending allocation; your seat is confirmed when results are published",
    changed: (dropped: boolean, a: Action) =>
      `${dropped ? "Dropped" : "Added"} ${a.code} ${a.title}, section ${a.section}`
      + ` · ${a.credits} credits enrolled this term · ${a.remaining} ${a.remaining === 1 ? "seat" : "seats"} left`,
    email: " · Confirmation email queued (Gmail)",
    stub: "fixed test rules (CHAT_STUB), no LLM call",
    localRules: "complete command read by local rules, no LLM call",
    server: (model: string, tokens: string, ms: string) => `${model} server reported ${tokens} tokens · ${ms} ms`,
    speakChoice: (school: string, department: string, title: string, section: string, remaining: number) =>
      `${school}, ${department}, ${title}, section ${section}, ${remaining} seats left`,
    studyPath: (code: string) => `Show the study path for ${code}.`,
    trialSchedule: "Build a trial schedule.",
  },
} satisfies Record<Language, unknown>;

// 錯誤訊息的英文版本：前端自己產生的錯誤（連線中斷、回應格式錯誤、音檔太大），
// 以及英文提問遇到只有中文說明的伺服器錯誤（例如錄音相關的錯誤）。
export const CLIENT_ERRORS: Record<string, string> = {
  NETWORK_ERROR: "The connection was interrupted. Retry the same request; it keeps the same request key.",
  INVALID_RESPONSE: "The server sent a response the page could not read. Please retry shortly.",
  REQUEST_FAILED: "The request was not completed.",
  VOICE_TOO_LARGE: "Each recording can be at most 5 MiB. Please shorten it and try again.",
  VOICE_TOO_LONG: "Each recording can be at most 20 seconds. Please record a shorter question.",
  VOICE_UNCLEAR: "I could not hear that clearly. Please record again or type your question.",
  VOICE_UNAVAILABLE: "Speech recognition is unavailable right now. Record again later or type your question.",
  VOICE_UNSUPPORTED_FORMAT: "That recording format cannot be read. Please record again.",
  INVALID_VOICE_FORM: "The recording could not be read. Please record again.",
};

// ---- 推薦卡片（RecommendationCard.tsx）--------------------------------------------------------------
export const CARD_TEXT = {
  zh: {
    reasons: {
      ALREADY_ENROLLED: "已選上同課程",
      APPLICATION_EXISTS: "已有同課程的待分發登記",
      CREDIT_LIMIT_EXCEEDED: "超過學分上限",
      COURSE_COMPLETED: "已有通過紀錄",
      NO_FEASIBLE_SECTIONS: "目前沒有符合試排條件的班別",
      PREREQUISITE_MISSING: "尚未通過先修課程",
      REGISTRATION_CLOSED: "目前不在可送出的選課時段",
      REGISTRATION_PHASE_CHANGED: "選課階段已變更，請更新試排",
      SECTION_FULL: "班別已額滿",
      APPLICATION_LIMIT_REACHED: "初選登記人數已達上限",
      SECTION_UNAVAILABLE: "班別未開放選課",
      TARGET_COUNT_REACHED: "已排滿目標門數",
      TERM_INELIGIBLE: "本學期無修課資格",
      TIME_CONFLICT: "與課表或試排班別衝堂",
      TIME_PREFERENCE_MISMATCH: "上課時間不符指定時段",
    } as Record<string, string>,
    cannotAdd: "目前無法加入試排",
    none: "無",
    section: (no: string) => `${no} 班`,
    planTitle: "課表試排",
    expires: (at: string, phase: string) => `草案到期 ${at}（臺北） · ${phase}`,
    enrolled: "正式課表",
    pending: "已有待分發登記",
    suggested: "建議新增課程",
    status: { PENDING: "待分發", ENROLLED: "正式選課" } as Record<string, string>,
    changedNotSubmitted: "此班有變動 · 未提交",
    notSubmitted: "未提交",
    projected: (credits: string) => `預估 ${credits} 學分`,
    selectedCount: (count: number, limit?: string) => `已勾選 ${count} 門${limit ? ` · 上限 ${limit} 學分` : ""}`,
    submitted: (count: number, initial: boolean) =>
      `${count} 門${initial ? "已登記，等待分發。" : "已加選，正式課表已更新。"}`,
    emailQueued: "選課確認信已排入寄送。",
    viewApplications: "查看我的選課",
    viewTimetable: "查看我的課表",
    expired: "草案已到期，請更新試排。",
    phaseChanged: "選課階段已變更，請更新試排。",
    initialNote: "初選登記結果以分發為準。",
    submitting: "提交中…",
    retrySubmit: "重試同一提交",
    confirmInitial: "確認初選登記",
    confirmAdd: "確認加選",
    unknownResult: "目前無法確認送出結果。請重試同一提交，以取回原結果。",
    failed: "操作未完成，請重試。",
    inPlan: "已納入試排",
    credits: (credits: string) => `${credits} 學分`,
    seats: (n: number) => `剩餘 ${n} 席`,
    full: "已額滿",
    notOpen: "未開放",
    universityPage: "校方課程來源",
    prerequisites: (list: string) => `先修 ${list}`,
    noPrerequisite: "無指定科目",
    joiner: "、",
    eligibility: (text: string) => `個別資格 ${text}`,
    eligible: "符合",
    stages: { FOUNDATION: "基礎", SPECIALIZATION: "進階", RESEARCH: "研究專題" } as Record<string, string>,
    availability: {
      OFFERED: "本期有公開班別",
      NO_PUBLIC_SECTION: "本期無公開班別",
      CURRICULUM_REFERENCE: "校方課程規劃參考",
      TERM_NOT_SELECTED: "選擇學期後查看班別",
    } as Record<string, string>,
    roadmapLabel: "研究修課路徑",
    roadmapTitle: (title: string) => `${title}修課路徑`,
    passed: "已通過",
    recommendedFirst: "建議優先修課",
    sectionEligible: "資格符合",
    project: "專題",
    deliverable: "可重現成果",
    metrics: "評估指標",
    noPlan: "目前無可送出的試排",
    related: (topic: string) => `${topic}相關課程`,
    extensions: "研究延伸",
    refresh: "更新試排",
    planThisTerm: "試排本期課程",
  },
  en: {
    reasons: {
      ALREADY_ENROLLED: "Already enrolled in this course",
      APPLICATION_EXISTS: "Already have a pending registration for this course",
      CREDIT_LIMIT_EXCEEDED: "Over the credit limit",
      COURSE_COMPLETED: "Already passed",
      NO_FEASIBLE_SECTIONS: "No section currently fits the plan",
      PREREQUISITE_MISSING: "Prerequisite not passed yet",
      REGISTRATION_CLOSED: "Registration is not open right now",
      REGISTRATION_PHASE_CHANGED: "Registration changed phase; refresh the plan",
      SECTION_FULL: "Section full",
      APPLICATION_LIMIT_REACHED: "Initial registration limit reached",
      SECTION_UNAVAILABLE: "Section not open for registration",
      TARGET_COUNT_REACHED: "Target number of courses reached",
      TERM_INELIGIBLE: "Not eligible to register this term",
      TIME_CONFLICT: "Time conflict with your timetable or the plan",
      TIME_PREFERENCE_MISMATCH: "Outside your preferred times",
      // Errors of the confirm API (its messages are Chinese).
      PLAN_EXPIRED: "This draft has expired or the registration phase changed; refresh the plan",
      PLAN_NOT_FOUND: "This trial schedule was not found for this term",
      PLAN_ALREADY_SUBMITTED: "This trial schedule was already submitted",
      PLAN_SELECTION_MISMATCH: "Only sections in this trial schedule can be submitted",
      ENROLLMENT_BUSY: "Registration is busy; retry the same submission",
      IDEMPOTENCY_KEY_REUSED: "This request key was already used for a different submission; refresh the plan",
    } as Record<string, string>,
    cannotAdd: "Cannot be added to the plan right now",
    none: "None",
    section: (no: string) => `section ${no}`,
    planTitle: "Trial schedule",
    expires: (at: string, phase: string) => `Draft expires ${at} (Taipei time) · ${phase}`,
    enrolled: "Current timetable",
    pending: "Pending registrations",
    suggested: "Suggested courses",
    status: { PENDING: "Pending allocation", ENROLLED: "Enrolled" } as Record<string, string>,
    changedNotSubmitted: "This section changed · not submitted",
    notSubmitted: "Not submitted",
    projected: (credits: string) => `Projected ${credits} credits`,
    selectedCount: (count: number, limit?: string) => `${count} selected${limit ? ` · limit ${limit} credits` : ""}`,
    submitted: (count: number, initial: boolean) =>
      initial ? `${count} registered; waiting for allocation.` : `${count} added; your timetable is updated.`,
    emailQueued: " A confirmation email has been queued.",
    viewApplications: "View my registrations",
    viewTimetable: "View my timetable",
    expired: "This draft has expired. Refresh the plan.",
    phaseChanged: "Registration changed phase. Refresh the plan.",
    initialNote: "Initial registration results depend on allocation.",
    submitting: "Submitting…",
    retrySubmit: "Retry the same submission",
    confirmInitial: "Confirm initial registration",
    confirmAdd: "Confirm add",
    unknownResult: "The result could not be confirmed. Retry the same submission to get the original result.",
    failed: "Not completed. Please retry.",
    inPlan: "In the trial schedule",
    credits: (credits: string) => `${credits} credits`,
    seats: (n: number) => `${n} ${n === 1 ? "seat" : "seats"} left`,
    full: "Full",
    notOpen: "Not open",
    universityPage: "University course page",
    prerequisites: (list: string) => `Prerequisites: ${list}`,
    noPrerequisite: "none",
    joiner: ", ",
    eligibility: (text: string) => `Eligibility: ${text}`,
    eligible: "eligible",
    stages: { FOUNDATION: "Foundation", SPECIALIZATION: "Advanced", RESEARCH: "Research project" } as Record<string, string>,
    availability: {
      OFFERED: "Offered this term",
      NO_PUBLIC_SECTION: "Not offered this term",
      CURRICULUM_REFERENCE: "University curriculum reference",
      TERM_NOT_SELECTED: "Choose a term to see sections",
    } as Record<string, string>,
    roadmapLabel: "Research study path",
    roadmapTitle: (title: string) => `${title} study path`,
    passed: "Passed",
    recommendedFirst: "Recommended first",
    sectionEligible: "Eligible",
    project: "Project",
    deliverable: "Reproducible deliverable",
    metrics: "Metrics",
    noPlan: "No trial schedule can be submitted right now",
    related: (topic: string) => `Courses related to ${topic}`,
    extensions: "Further study",
    refresh: "Refresh the plan",
    planThisTerm: "Build a trial schedule for this term",
  },
} satisfies Record<Language, unknown>;

export type CardText = (typeof CARD_TEXT)["zh"];
