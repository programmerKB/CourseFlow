// 【檔案用途】前端呼叫後端的唯一入口：api() 函式、後端回應的資料型別，以及日期 / 時間格式工具。
//   所有網址都會自動加上 /api/v1 前綴，並帶上登入 Cookie（credentials: same-origin）。
// 登入者：帳號、角色（STUDENT 學生 / INSTRUCTOR 教師 / ADMIN 管理員）、姓名。
export type User = {
  id: string;
  login: string;
  role: "STUDENT" | "INSTRUCTOR" | "ADMIN";
  display_name: string;
  student_id: string | null;
  instructor_id: string | null;
};
// 學期（例如 115-1）。
export type Term = {
  id: string;
  code: string;
  start_date: string;
  end_date: string;
  catalog_published_at: string | null;
  allocation_seed: string;
  // 初選登記人數上限倍數（每班最多 名額 × 倍數 人登記）；null 不限制。
  initial_application_ratio?: number | string | null;
};
// 一個上課時段：星期（1–7）、開始與結束時間、教室。
export type Meeting = {
  id?: string;
  weekday: number;
  start_time: string;
  end_time: string;
  room: string;
};
// 系所。
export type Department = { id: string; code: string; name: string; school_code: string; school_name: string };
// 學校與其系所。
export type School = {
  id: string;
  code: string;
  name: string;
  departments: Pick<Department, "id" | "code" | "name">[];
};
// 課程主題（推薦用）。
export type Topic = { code: string; label: string };
// 一個班別的完整資料：課程、教師、學分、名額、上課時段、先修…
export type Section = {
  id: string;
  term_id: string;
  course_id: string;
  code: string;
  title: string;
  description: string;
  section_no: string;
  department_id: string;
  department_name: string;
  school_code: string;
  school_name: string;
  catalog_origin: "UNIVERSITY_REFERENCE" | "PROJECT_DEMO";
  source_url: string | null;
  topics: Topic[];
  instructor_id: string;
  instructor_name: string;
  credits: number | string;
  capacity: number;
  enrolled_count: number;
  remaining: number;
  // 初選待分發的登記人數與本班登記上限（null 不限制）。
  application_count?: number;
  application_limit?: number | null;
  is_selectable: boolean;
  meetings: Meeting[];
  prerequisites: { id: string; code: string; title: string }[];
  as_of: string;
};
// 初選登記 = 班別資料 + 登記狀態與分發結果。
export type Application = Section & {
  application_id: string;
  status: string;
  reason_code: string | null;
  reason: string | null;
  submitted_at: string;
  decided_at: string | null;
};
// 我的課表：已選上與待分發的班別、總學分與上限。
export type Timetable = {
  items: Section[];
  pending_items: Section[];
  total_credits: number | string;
  credit_limit: number | string;
  as_of: string;
};
// 選課時段：INITIAL 初選或 ADD_DROP 加退選。
export type Period = {
  kind: "INITIAL" | "ADD_DROP";
  starts_at: string;
  ends_at: string;
};
// 學期的選課狀態：目前階段、各時段、分發結果。
export type Registration = {
  term_id?: string;
  phase: string;
  periods: Period[];
  as_of: string;
  published_at: string | null;
  allocation?: {
    run_id: string;
    accepted_count: number;
    rejected_count: number;
  };
};
// 分頁的班別列表。
export type Page = {
  items: Section[];
  total: number;
  page: number;
  page_size: number;
  as_of: string;
};
// 助理回覆的來源連結。
export type Source = {
  title: string;
  url: string;
  term_id?: string;
  section_id?: string;
};
// 「檢查目前選課條件」的結果：是否符合、原因。
export type Eligibility = {
  eligible: boolean;
  reason_code: string | null;
  message: string;
  as_of: string;
};
// 推薦的候選班別（含是否納入試排與原因）。
export type Candidate = {
  section_id: string;
  course_code: string;
  course_title: string;
  section_no: string;
  school_code: string;
  school_name: string;
  department_name: string;
  source_url: string | null;
  catalog_origin: Section["catalog_origin"];
  credits: string;
  meetings: Meeting[];
  remaining: number;
  score: number;
  match_reason: string;
  selected: boolean;
  reason_code: string | null;
  prerequisites: Section["prerequisites"];
  is_selectable: boolean;
  eligibility: Pick<Eligibility, "eligible" | "reason_code"> | null;
};
// 試排草案。
export type Plan = {
  plan_id: string;
  term_id: string;
  phase: "INITIAL" | "ADD_DROP";
  as_of: string;
  expires_at: string;
  section_ids: string[];
  projected_credits: string;
};
// 推薦結果：主題、候選班別、試排草案、研究路徑。
export type Recommendation = {
  topic: string;
  candidates: Candidate[];
  learning_extensions: { title: string; next_step: string; section_ids: string[] }[];
  target_count: number;
  baseline: {
    enrolled: Section[];
    pending: Section[];
    considered_credits: string;
    credit_limit: string;
  } | null;
  registration: Registration | null;
  plan: Plan | null;
  plan_unavailable_reason: string | null;
  roadmap?: Roadmap;
};
// 研究路徑上的一門課（開課狀態、先修、是否已修）。
export type RoadmapCourse = {
  title: string;
  course_code?: string;
  school_code: string;
  school_name: string;
  department_name: string;
  source_url?: string | null;
  completed: boolean | null;
  availability: "OFFERED" | "NO_PUBLIC_SECTION" | "CURRICULUM_REFERENCE" | "TERM_NOT_SELECTED";
  sections: {
    section_id: string;
    section_no: string;
    remaining: number;
    meetings: Meeting[];
    eligibility: Pick<Eligibility, "eligible" | "reason_code">;
    source: Source;
  }[];
};
// 研究路徑：基礎課 → 進階課 → 研究專題。
export type Roadmap = {
  track_code: string;
  title: string;
  next_section_ids?: string[];
  stages: {
    stage: "FOUNDATION" | "SPECIALIZATION" | "RESEARCH";
    goals: string[];
    courses: RoadmapCourse[];
    milestone: { project: string; deliverable: string; metrics: string[] } | null;
  }[];
};
// 助理列出的候選班別（按一下即可送出）。
export type CourseChoice = {
  section_id: string;
  code: string;
  title: string;
  school_code: string;
  school_name: string;
  department_name: string;
  section_no: string;
  credits: Section["credits"];
  instructor_name: string;
  meetings: Meeting[];
  remaining: number;
  is_selectable: boolean;
};
// 助理回覆：文字、模式、來源、加退選結果、候選班別、推薦、Agent 追蹤資訊。
export type ChatResponse = {
  answer: string;
  sources: Source[];
  as_of: string;
  mode: string;
  request_id: string;
  recommendation?: Recommendation;
  choices?: CourseChoice[];
  choice_total?: number;
  track_choices?: { track_code: string; title: string }[];
  choice_action?: "add" | "drop" | "apply" | "cancel" | null;
  choice_key?: string;
  agent?: AgentTrace;
  registration?: Registration;
  transcript?: string;
  language?: "en" | "zh";
  transcript_status?: "CLEAR" | "UNCLEAR" | "SILENT";
  action?: {
    status: "ENROLLED" | "DROPPED" | "PENDING" | "CANCELLED";
    term_id: string;
    enrollment_id?: string | null;
    application_id?: string | null;
    section_id: string;
    course_code?: string | null;
    notification_id?: string | null;
    school_code: string;
    school_name: string;
    department_name: string;
    course_title: string;
    section_no: string;
    total_credits: string;
    remaining: number;
    submitted_at: string;
  };
};
// Agent 追蹤資訊：LangGraph 名稱、模型、意圖、依序使用的工具、模型伺服器的 token 數與耗時。
export type AgentTrace = {
  graph: string;
  model: string;
  intent: string;
  tools: string[];
  llm?: {
    stub?: boolean;
    local_rules?: boolean;
    server_model?: string;
    prompt_tokens?: number;
    output_tokens?: number;
    total_ms?: number;
    output?: Record<string, unknown>;
  } | null;
};
// 確認試排草案的結果。
export type PlanConfirmation = {
  plan_id: string;
  phase: Plan["phase"];
  items: { section_id: string; status: "PENDING" | "ENROLLED" }[];
  submitted_at: string;
  notification_id?: string | null;
};
// 教師的授課班別摘要。
export type TeachingSection = {
  section_id: string;
  term_id: string;
  course_id: string;
  code: string;
  title: string;
  section_no: string;
  credits: number | string;
  capacity: number;
  enrolled_count: number;
  school_name: string;
  department_name: string;
  meetings: Meeting[];
  instructor_name?: string | null;
  // 是不是登入老師自己授課的班（只有自己的班可以登錄成績）。
  is_mine?: boolean;
  // 初選登記待分發的人數。
  pending_count?: number;
};
// 學生名單中的一位學生（學號、姓名、成績）。
export type RosterEntry = {
  enrollment_id: string;
  student_no: string;
  student_name: string;
  score: string | null;
  graded_at: string | null;
};
// 初選登記、等待分發的學生：授課老師可先登錄成績，分發錄取時轉為正式選課的成績。
export type PendingRosterEntry = {
  application_id: string;
  student_no: string;
  student_name: string;
  submitted_at: string;
  score: string | null;
  graded_at: string | null;
};
// 一個班的學生名單（pending_items：初選登記待分發的學生）。
export type Roster = {
  section: TeachingSection;
  items: RosterEntry[];
  pending_items?: PendingRosterEntry[];
  as_of: string;
  can_grade?: boolean;
};
// 登錄成績的結果。
export type GradeResult = {
  enrollment_id?: string;
  application_id?: string;
  score: string;
  graded_at: string;
  changed: boolean;
};

// 產生隨機的 Idempotency-Key（重送鍵）：同一個操作重送時沿用，後端就不會重複選課。
export function newRequestKey() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

// API 錯誤：HTTP 狀態碼、錯誤代碼（例如 TIME_CONFLICT）、中文訊息與補充資料。
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: any,
  ) {
    super(message);
  }
}
// 任何 API 回 401（Session 過期、被登出或帳號停用）時發出的事件，App 收到後清除登入狀態。
export const SESSION_LOST_EVENT = "courseflow:session-lost";
// ★ 呼叫後端 API：自動加前綴、帶 Cookie、解析 JSON；失敗時拋出 ApiError（含後端回傳的中文訊息）。
export async function api<T = unknown>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api/v1" + path, {
      credentials: "same-origin",
      ...options,
      headers: {
        Accept: "application/json",
        ...(typeof options.body === "string" ? { "Content-Type": "application/json" } : {}),
        ...options.headers,
      },
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "連線中斷。請重試同一操作，系統會保留原重送鍵。",
    );
  }
  if (response.status === 204) return undefined as T;
  let data;
  try {
    data = await response.json();
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiError(
      response.ok ? 0 : response.status,
      "INVALID_RESPONSE",
      "伺服器回應格式錯誤，請稍後重試。",
    );
  }
  // 登入過期或帳號停用：通知 App 回到未登入狀態。/auth/login、/auth/me 的 401 是正常結果，
  // /auth/logout 的 401 由 logout() 自己處理。
  if (response.status === 401 && !path.startsWith("/auth/"))
    window.dispatchEvent(new CustomEvent(SESSION_LOST_EVENT));
  if (!response.ok)
    throw new ApiError(
      response.status,
      data?.code || "REQUEST_FAILED",
      data?.message || "請求未完成。",
      data?.details,
    );
  return data as T;
}
// 星期的中文（索引 1–7）。
export const DAYS = ["", "一", "二", "三", "四", "五", "六", "日"];
// 星期的英文縮寫（索引 1–7），英文助理回覆使用。
export const ENGLISH_DAYS = ["", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// 選課階段代碼 → 中文顯示文字。
export const PHASES: Record<string, string> = {
  UPCOMING: "初選未開放",
  INITIAL: "初選登記中",
  AWAITING_ALLOCATION: "等待分發公布",
  RESULTS: "分發結果已公布",
  ADD_DROP: "即時加退選",
  CLOSED: "選課已截止",
};
// 選課 / 登記狀態代碼 → 中文顯示文字。
export const STATUS: Record<string, string> = {
  PENDING: "待分發",
  CANCELLED: "已取消登記",
  ACCEPTED: "初選錄取",
  REJECTED: "未錄取",
  ENROLLED: "正式選課",
  DROPPED: "已退選",
  SENT: "已寄送",
  PROCESSING: "寄送中",
  FAILED: "寄送失敗",
};
// 固定以臺北時間顯示日期時間。
const taipeiDateTime = new Intl.DateTimeFormat("zh-TW", {
  timeZone: "Asia/Taipei",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
// 時間字串 → 臺北時間顯示文字。
export function dateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const parts = Object.fromEntries(taipeiDateTime.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${parts.year}/${parts.month}/${parts.day} ${parts.hour}:${parts.minute}`;
}
// "09:10:00" → "09:10"。
export const short = (s: string) => s.slice(0, 5);
