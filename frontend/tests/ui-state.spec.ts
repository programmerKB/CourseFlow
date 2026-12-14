// 【測試內容】網址狀態、教務面板隔離與對話的頁面生命週期。
import { expect, test, type Page, type Route } from "@playwright/test";

const now = "2026-12-01T12:00:00Z";
const terms = [
  { id: "term-one", code: "115-1", catalog_published_at: now, allocation_seed: "seed-one" },
  { id: "term-two", code: "115-2", catalog_published_at: now, allocation_seed: "seed-two" },
];
const section = {
  id: "section-one",
  code: "CS101",
  section_no: "A",
  title: "程式設計",
  term_id: "term-one",
  credits: 3,
  capacity: 30,
  remaining: 30,
  enrolled_count: 0,
  is_selectable: true,
  meetings: [],
  prerequisites: [],
  topics: [],
};
const periods = [
  { kind: "INITIAL", starts_at: now, ends_at: "2026-12-02T12:00:00Z" },
  { kind: "ADD_DROP", starts_at: "2026-12-03T12:00:00Z", ends_at: "2026-12-04T12:00:00Z" },
];

async function mockApi(
  page: Page,
  role: "ANONYMOUS" | "ADMIN" | "STUDENT",
  custom?: (route: Route, path: string, url: URL) => Promise<boolean>,
) {
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.slice("/api/v1".length);
    if (custom && await custom(route, path, url)) return;
    if (path === "/auth/me") {
      if (role === "ANONYMOUS") return route.fulfill({ status: 401, json: {} });
      return route.fulfill({ json: { role, id: "test-user", login: "test-user", display_name: "測試使用者" } });
    }
    if (path === "/terms") return route.fulfill({ json: terms });
    if (path === "/admin/terms") {
      return route.fulfill({ json: [{ ...terms[0], catalog_published_at: null }] });
    }
    if (["/departments", "/schools", "/topics"].includes(path)) return route.fulfill({ json: [] });
    if (path.endsWith("/registration")) return route.fulfill({ json: { periods, phase: "INITIAL" } });
    if (path === "/terms/term-one/sections/section-one") return route.fulfill({ json: section });
    if (path.endsWith("/sections") || path.endsWith("/applications")) {
      return route.fulfill({ json: { total: 1, items: [section] } });
    }
    if (path === "/admin/notifications") return route.fulfill({ json: { items: [] } });
    if (path.endsWith("/students")) return route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 50 } });
    if (path.endsWith("/timetable")) return route.fulfill({ json: { items: [], pending_items: [] } });
    if (path === "/admin/catalog") return route.fulfill({ json: { courses: [], departments: [], instructors: [] } });
    if (path === "/admin/llm-metrics") {
      // 與 GET /admin/llm-metrics 相同的完整欄位（沒有推論紀錄時）。
      return route.fulfill({ json: {
        enabled: false, days: 7, model: "llama3.2:3b", cold_load_ms: 0, summary: [], memory: {}, recent: [],
      } });
    }
    return route.fulfill({ status: 404, json: { code: "NOT_IN_FIXTURE", message: path } });
  });
}

test("關閉班別和切換學期會更新網址，上一頁與下一頁會還原狀態", async ({ page }) => {
  await mockApi(page, "ANONYMOUS");
  const picker = page.getByLabel("選擇學期");
  const dialog = page.getByRole("dialog", { name: "程式設計 · A" });

  await page.goto("/courses?term=term-one&section=section-one");
  await dialog.getByRole("button", { name: "關閉對話框" }).click();
  await expect(page).toHaveURL(/\/courses\?term=term-one$/);

  await picker.selectOption("term-two");
  await expect(page).toHaveURL(/\/courses\?term=term-two$/);
  await page.reload();
  await expect(picker).toHaveValue("term-two");
  await expect(dialog).toHaveCount(0);
  await page.goBack();
  await expect(picker).toHaveValue("term-one");
  await expect(dialog).toHaveCount(0);
  await page.goForward();
  await expect(picker).toHaveValue("term-two");
  await page.goBack();
  await expect(picker).toHaveValue("term-one");

  await page.getByRole("button", { name: "程式設計", exact: true }).click();
  await expect(dialog).toBeVisible();
  await expect(page).toHaveURL(/section=section-one$/);
  await page.goBack();
  await expect(dialog).toHaveCount(0);
  await page.goForward();
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "關閉對話框" }).click();
  await expect(page).toHaveURL(/\/courses\?term=term-one$/);
});

test("教務管理用功能選單一次只顯示一個區塊，網址與上一頁可還原功能", async ({ page }) => {
  const requested: string[] = [];
  await mockApi(page, "ADMIN", async (_route, path) => {
    if (path.startsWith("/admin/")) requested.push(path);
    return false;
  });
  const picker = page.getByLabel("功能", { exact: true });
  const students = page.getByRole("region", { name: "學生選課" });
  const sections = page.getByRole("region", { name: "開課班別" });
  const perf = page.getByRole("region", { name: "LLM 推論效能" });

  // 沒有 ?admin= 時預設「學生選課」，而且只載入學生選課需要的 API。
  await page.goto("/admin");
  await expect(picker).toHaveValue("students");
  await expect(students).toBeVisible();
  await expect(sections).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Email 通知狀態" })).toHaveCount(0);
  expect(requested.filter((path) => /notifications|catalog|llm-metrics|\/sections/.test(path))).toEqual([]);
  expect(await picker.locator("option").allTextContents()).toEqual([
    "學生選課", "開課班別", "選課時程", "公布與初選分發",
    "Email 通知狀態", "登入通知狀態", "LLM 推論效能", "建立學期草稿",
  ]);

  await picker.selectOption({ label: "開課班別" });
  await expect(page).toHaveURL(/[?&]admin=sections(&|$)/);
  await expect(sections).toBeVisible();
  await expect(students).toHaveCount(0);

  // 重新整理停在原本的功能；上一頁／下一頁在功能間切換。
  await page.reload();
  await expect(picker).toHaveValue("sections");
  await expect(sections).toBeVisible();
  await page.goBack();
  await expect(picker).toHaveValue("students");
  await expect(students).toBeVisible();
  await page.goForward();
  await expect(picker).toHaveValue("sections");

  // Alt + 7 直接切到「LLM 推論效能」。
  await page.keyboard.press("Alt+Digit7");
  await expect(page).toHaveURL(/[?&]admin=llm(&|$)/);
  await expect(perf).toBeVisible();

  // 從別的頁面切回「教務管理」時停在上次的功能。
  await page.getByRole("button", { name: "課程查詢", exact: true }).click();
  await expect(page).not.toHaveURL(/admin=/);
  await page.getByRole("button", { name: "教務管理", exact: true }).click();
  await expect(page).toHaveURL(/[?&]admin=llm(&|$)/);
  await expect(perf).toBeVisible();

  // 網址的功能無效時回到「學生選課」。
  await page.goto("/admin?admin=unknown");
  await expect(picker).toHaveValue("students");
  await expect(students).toBeVisible();
});

test("選課時程有未儲存的修改時切換功能會先確認，通知錯誤只影響通知區塊", async ({ page }) => {
  let failNotifications = false;
  await mockApi(page, "ADMIN", async (route, path) => {
    if (path.startsWith("/admin/terms/") && path.endsWith("/notifications")) {
      await route.fulfill(failNotifications
        ? { status: 500, json: { message: "通知暫時無法載入" } }
        : { json: { items: [] } });
      return true;
    }
    return false;
  });
  const picker = page.getByLabel("功能", { exact: true });
  const confirm = page.getByRole("dialog", { name: "尚未儲存的變更" });
  await page.goto("/admin?admin=schedule");
  const form = page.getByRole("form", { name: "選課時程" });
  const initialStart = form.getByLabel("初選開始");
  const seed = form.getByLabel("分發種子");
  await expect(initialStart).toHaveValue("2026-12-01T20:00");
  await initialStart.fill("2026-12-06T20:00");
  await seed.fill("未儲存的分發種子");

  // 留在此頁：修改都還在，網址不變。
  await picker.selectOption({ label: "開課班別" });
  await expect(confirm).toContainText("有尚未儲存的變更，確定要離開嗎？");
  await confirm.getByRole("button", { name: "留在此頁" }).click();
  await expect(confirm).toHaveCount(0);
  await expect(picker).toHaveValue("schedule");
  await expect(page).toHaveURL(/[?&]admin=schedule(&|$)/);
  await expect(initialStart).toHaveValue("2026-12-06T20:00");
  await expect(seed).toHaveValue("未儲存的分發種子");

  // 捨棄並離開：切到開課班別，再回來是已儲存的值。
  await picker.selectOption({ label: "開課班別" });
  await confirm.getByRole("button", { name: "捨棄並離開" }).click();
  await expect(page.getByRole("region", { name: "開課班別" })).toBeVisible();
  await picker.selectOption({ label: "選課時程" });
  await expect(confirm).toHaveCount(0);
  await expect(initialStart).toHaveValue("2026-12-01T20:00");
  await expect(seed).toHaveValue("seed-one");

  await picker.selectOption({ label: "Email 通知狀態" });
  const notices = page.getByRole("region", { name: "Email 通知狀態" });
  await expect(notices.getByText("尚無通知事件")).toBeVisible();
  failNotifications = true;
  await notices.getByRole("button", { name: "更新狀態" }).click();
  await expect(notices.getByRole("alert")).toContainText("通知暫時無法載入");
  await expect(picker).toBeEnabled();
  failNotifications = false;
  await notices.getByRole("button", { name: "重試" }).click();
  await expect(notices.getByText("尚無通知事件")).toBeVisible();
});

test("離開確認開著時按上一頁，確認視窗關閉且不會捨棄其他區塊", async ({ page }) => {
  await mockApi(page, "ADMIN");
  const picker = page.getByLabel("功能", { exact: true });
  const confirm = page.getByRole("dialog", { name: "尚未儲存的變更" });
  await page.goto("/admin");
  await picker.selectOption({ label: "選課時程" });
  const seed = page.getByRole("form", { name: "選課時程" }).getByLabel("分發種子");
  await seed.fill("未儲存的分發種子");
  await picker.selectOption({ label: "開課班別" });
  await expect(confirm).toBeVisible();
  await page.goBack();
  await expect(picker).toHaveValue("students");
  await expect(confirm).toHaveCount(0);
  // 修改仍保留：回到選課時程還看得到。
  await picker.selectOption({ label: "選課時程" });
  await expect(seed).toHaveValue("未儲存的分發種子");
});

test("沒有學期時仍可查看登入通知與推論效能，建立草稿後切到新學期的選課時程", async ({ page }) => {
  const created = { id: "term-new", code: "116-1", catalog_published_at: null, allocation_seed: "ntust-demo-seed" };
  let adminTerms: typeof created[] = [];
  await mockApi(page, "ADMIN", async (route, path) => {
    if (path === "/admin/terms" && route.request().method() === "POST") {
      adminTerms = [created];
      await route.fulfill({ status: 201, json: created });
      return true;
    }
    if (path === "/admin/terms") {
      await route.fulfill({ json: adminTerms });
      return true;
    }
    return false;
  });
  const picker = page.getByLabel("功能", { exact: true });
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "尚無學期" })).toBeVisible();
  await picker.selectOption({ label: "登入通知狀態" });
  await expect(page.getByRole("heading", { name: "登入通知狀態" })).toBeVisible();
  await picker.selectOption({ label: "LLM 推論效能" });
  await expect(page.getByRole("region", { name: "LLM 推論效能" })).toBeVisible();

  await picker.selectOption({ label: "建立學期草稿" });
  const form = page.getByRole("form", { name: "建立學期草稿" });
  await form.getByLabel("學期代碼").fill("116-1");
  // 表單填一半就切換會先確認。
  await picker.selectOption({ label: "學生選課" });
  await page.getByRole("dialog", { name: "尚未儲存的變更" }).getByRole("button", { name: "留在此頁" }).click();
  await expect(form.getByLabel("學期代碼")).toHaveValue("116-1");
  await form.getByLabel("學期開始日").fill("2027-02-15");
  await form.getByLabel("學期結束日").fill("2027-06-30");
  await form.getByRole("button", { name: "建立草稿" }).click();
  await expect(page).toHaveURL(/[?&]admin=schedule(&|$)/);
  await expect(page).toHaveURL(/[?&]term=term-new(&|$)/);
  await expect(page.getByRole("heading", { name: "116-1 · 選課時程" })).toBeVisible();
  await expect(picker).toHaveValue("schedule");
});

test("手機寬度的功能選單不超出畫面", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 760 });
  await mockApi(page, "ADMIN");
  await page.goto("/admin?admin=sections");
  const picker = page.getByLabel("功能", { exact: true });
  await expect(page.getByRole("region", { name: "開課班別" })).toBeVisible();
  const box = await picker.boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(375);
  expect(box!.width).toBeGreaterThan(200);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  // 捲動後選單仍固定在畫面上方。
  await page.evaluate(() => scrollTo(0, document.body.scrollHeight));
  await expect(picker).toBeInViewport();
});

test("管理員在選課時程設定初選登記人數上限，未儲存時切換會先確認", async ({ page }) => {
  const saved: unknown[] = [];
  await mockApi(page, "ADMIN", async (route, path) => {
    if (path === "/admin/terms/term-one/initial-application-limit") {
      saved.push(route.request().postDataJSON());
      await route.fulfill({ json: { ...terms[0], initial_application_ratio: 2.0 } });
      return true;
    }
    return false;
  });
  const picker = page.getByLabel("功能", { exact: true });
  await page.goto("/admin?admin=schedule");
  const form = page.getByRole("form", { name: "初選登記人數上限" });
  const limit = form.getByLabel("每班登記上限");
  await expect(limit).toHaveValue("");
  expect(await limit.locator("option").allTextContents()).toEqual([
    "不限制", "名額 × 1.0 倍", "名額 × 1.5 倍", "名額 × 2.0 倍", "名額 × 3.0 倍", "名額 × 5.0 倍",
  ]);
  const confirm = page.getByRole("dialog", { name: "尚未儲存的變更" });
  // 改了又選回已儲存的值：沒有修改，切換不詢問。
  await limit.selectOption({ label: "名額 × 3.0 倍" });
  await limit.selectOption({ label: "不限制" });
  await picker.selectOption({ label: "開課班別" });
  await expect(page.getByRole("region", { name: "開課班別" })).toBeVisible();
  await expect(confirm).toHaveCount(0);
  await picker.selectOption({ label: "選課時程" });
  await limit.selectOption({ label: "名額 × 2.0 倍" });
  await picker.selectOption({ label: "開課班別" });
  await confirm.getByRole("button", { name: "留在此頁" }).click();
  await expect(limit).toHaveValue("2.0");
  await form.getByRole("button", { name: "儲存上限" }).click();
  await expect(page.getByRole("alert")).toContainText("初選登記人數上限已設為名額 × 2.0 倍");
  expect(saved).toEqual([{ initial_application_ratio: 2 }]);
  // 已儲存：切換功能不再詢問。
  await picker.selectOption({ label: "開課班別" });
  await expect(confirm).toHaveCount(0);
  await expect(page.getByRole("region", { name: "開課班別" })).toBeVisible();
});

test("初選登記人數達上限的班別顯示登記人數並停用登記", async ({ page }) => {
  const full = { ...section, application_count: 3, application_limit: 3 };
  const open = { ...section, id: "section-two", code: "EE101", title: "電路學", application_count: 1, application_limit: 3 };
  await mockApi(page, "STUDENT", async (route, path) => {
    if (path === "/terms/term-one/sections") {
      await route.fulfill({ json: { total: 2, items: [full, open] } });
      return true;
    }
    if (path === "/terms/term-one/sections/section-one") {
      await route.fulfill({ json: full });
      return true;
    }
    if (path.endsWith("/applications")) {
      await route.fulfill({ json: { items: [] } });
      return true;
    }
    return false;
  });
  await page.goto("/courses?term=term-one");
  const fullRow = page.locator("tbody tr").filter({ hasText: "程式設計" });
  const openRow = page.locator("tbody tr").filter({ hasText: "電路學" });
  await expect(fullRow.getByText("初選登記 3 / 3")).toBeVisible();
  await expect(fullRow.getByRole("button", { name: "登記額滿" })).toBeDisabled();
  await expect(openRow.getByText("初選登記 1 / 3")).toBeVisible();
  await expect(openRow.getByRole("button", { name: "登記初選" })).toBeEnabled();
  await fullRow.getByRole("button", { name: "程式設計", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "程式設計 · A" });
  await expect(dialog.getByText("初選登記 3 / 上限 3 人（已額滿）")).toBeVisible();
});

test("教務可搜尋學生並查看課表，不用登入學生帳號", async ({ page }) => {
  const student = {
    id: "student-one", student_no: "B11500001", name: "王小明", login: "student01",
    school_name: "國立臺灣科技大學", department_name: "資訊工程系", credit_limit: "18.0",
    enrolled_count: 1, total_credits: "3.0", pending_count: 1,
  };
  const searches: (string | null)[] = [];
  await mockApi(page, "ADMIN", async (route, path, url) => {
    if (path === "/admin/terms/term-one/students") {
      searches.push(url.searchParams.get("q"));
      await route.fulfill({ json: { items: [student], total: 1, page: 1, page_size: 50 } });
      return true;
    }
    if (path === "/admin/terms/term-one/students/student-one/timetable") {
      await route.fulfill({ json: {
        student: { id: student.id, student_no: student.student_no, name: student.name, login: student.login },
        items: [{ ...section, instructor_name: "林老師" }],
        pending_items: [{ ...section, id: "section-two", code: "EE101", title: "電路學" }],
        total_credits: "3.0", credit_limit: "18.0", as_of: now,
      } });
      return true;
    }
    return false;
  });
  await page.goto("/admin");
  const panel = page.getByRole("region", { name: "學生選課" });
  await expect(panel.getByText("B11500001 王小明")).toBeVisible();
  await expect(panel.getByText("1 門 · 3.0 / 18.0 學分")).toBeVisible();
  await panel.getByPlaceholder("搜尋學號、姓名或帳號…").fill(" B115 ");
  await panel.getByRole("button", { name: "搜尋" }).click();
  await expect.poll(() => searches.at(-1)).toBe("B115");

  await panel.getByRole("button", { name: "查看課表" }).click();
  const dialog = page.getByRole("dialog", { name: "B11500001 王小明 的課表" });
  await expect(dialog.getByText("CS101 程式設計")).toBeVisible();
  await expect(dialog.getByText("林老師")).toBeVisible();
  await expect(dialog.getByRole("heading", { name: "初選待分發" })).toBeVisible();
  await expect(dialog.getByText("EE101 電路學")).toBeVisible();
  // 唯讀：對話框只有關閉，沒有加選或退選按鈕。
  await expect(dialog.getByRole("button", { name: /退選|加選/ })).toHaveCount(0);
  await dialog.getByRole("button", { name: "關閉", exact: true }).click();
  await expect(dialog).toBeHidden();
});

test("英文語音用英文朗讀，對話跨頁保留並在切換學期時清空", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "SpeechSynthesisUtterance", {
      value: class { lang = ""; },
    });
    Object.defineProperty(window, "speechSynthesis", {
      value: {
        cancel() {},
        speak({ lang }: { lang: string }) {
          document.documentElement.dataset.spokenLanguage = lang;
        },
      },
    });
  });
  await mockApi(page, "STUDENT", async (route, path) => {
    if (path !== "/chat/voice") return false;
    await route.fulfill({ json: {
      mode: "add_course",
      answer: "You selected CS101 程式設計.",
      transcript: "Please add CS101.",
      language: "en",
      sources: [],
    } });
    return true;
  });
  await page.goto("/chat");
  await page.getByLabel("音檔").setInputFiles({
    name: "request.wav",
    mimeType: "audio/wav",
    buffer: Buffer.from("fixture audio"),
  });
  await page.getByRole("button", { name: "送出音檔" }).click();
  const expectedReply = page.getByText("You selected CS101 程式設計.");
  await expect(expectedReply).toBeVisible();
  await expect(page.locator(".message.user").last()).toContainText("You");
  await expect(page.locator(".message.user").last()).toContainText("Voice question");
  await page.getByRole("button", { name: "Read aloud" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-spoken-language", "en-US");
  await page.getByRole("button", { name: "我的課表" }).click();
  await page.getByRole("button", { name: "選課助理" }).click();
  await expect(expectedReply).toBeVisible();
  await page.getByLabel("選擇學期").selectOption("term-two");
  await expect(expectedReply).toHaveCount(0);
});

test("英文回覆的標籤、班別、推薦卡片與錯誤都用英文，中文回覆維持中文", async ({ page }) => {
  const meetings = [{ id: "m1", weekday: 1, start_time: "09:00:00", end_time: "12:00:00", room: "NTNU-DEMO-02" }];
  const registration = { phase: "INITIAL", periods, as_of: now };
  const choice = {
    section_id: "section-one", code: "NTNU-CS-002", title: "Advanced Computer Architecture", section_no: "A",
    school_code: "NTNU", school_name: "National Taiwan Normal University",
    department_name: "Department of Computer Science and Information Engineering (Master's Program)",
    credits: 3, instructor_name: "National Taiwan Normal University - demo instructor", meetings,
    remaining: 20, is_selectable: true,
  };
  const candidate = {
    section_id: "section-one", course_code: "NTU-CS-001", course_title: "Natural Language Processing", section_no: "A",
    school_code: "NTU", school_name: "National Taiwan University",
    department_name: "Graduate Institute of Computer Science and Information Engineering", source_url: null,
    catalog_origin: "UNIVERSITY_REFERENCE", credits: "3.0", meetings, remaining: 20, score: 9,
    match_reason: "Topic tags: Large Language Models.", selected: true, reason_code: null,
    prerequisites: [{ id: "c1", code: "CS101", title: "Programming" }], is_selectable: true,
    eligibility: { eligible: true, reason_code: null },
  };
  const recommendation = {
    topic: "Large Language Models", candidates: [candidate], learning_extensions: [], target_count: 1,
    baseline: { enrolled: [], pending: [], considered_credits: "0.0", credit_limit: "18.0" },
    registration,
    plan: {
      plan_id: "plan-one", term_id: "term-one", phase: "INITIAL", as_of: now,
      // Like a real draft (at most 15 minutes); browser timers cannot wait longer than about 24 days.
      expires_at: new Date(Date.now() + 10 * 60_000).toISOString(), section_ids: ["section-one"], projected_credits: "3.0",
    },
    plan_unavailable_reason: null,
    roadmap: {
      track_code: "llm", title: "Large Language Models", next_section_ids: ["section-one"],
      stages: [{
        stage: "RESEARCH", goals: ["Fix the test conditions, reproduce a baseline and compare the results."], courses: [],
        milestone: { project: "Compare retrieval strategies.", deliverable: "The question set.", metrics: ["Latency"] },
      }],
    },
  };
  let submittedChoice: { section_id?: string; choice_key?: string } | undefined;
  await mockApi(page, "STUDENT", async (route, path) => {
    // The confirm API and the voice API answer in Chinese; English replies must not show it.
    if (path === "/me/terms/term-one/selection-plans/plan-one/confirm") {
      await route.fulfill({ status: 409, json: {
        code: "PLAN_EXPIRED", message: "試排已過期或選課階段已切換，請重新試排。", details: null,
      } });
      return true;
    }
    if (path === "/chat/voice") {
      await route.fulfill({ status: 422, json: {
        code: "VOICE_UNCLEAR", message: "沒有聽清楚。請重新錄音或改用文字輸入。",
        details: { transcript: "Please enroll me", transcript_status: "UNCLEAR" },
      } });
      return true;
    }
    if (path !== "/chat") return false;
    const payload = route.request().postDataJSON();
    const message = payload.message as string;
    if (payload.section_id) {
      submittedChoice = payload;
      await route.fulfill({ status: 409, json: {
        code: "CHAT_CHOICE_INVALID", message: "That section choice has expired. Please ask again.",
        details: { language: "en" },
      } });
    } else if (message.startsWith("Please enroll me in NTUST-CS-003")) {
      await route.fulfill({ status: 409, json: {
        code: "TIME_CONFLICT",
        message: "This section overlaps with a class in your timetable or another pending registration. "
          + "Conflicts with: NTNU-EE-005 RF and Microwave Integrated Circuits, section A.",
        details: { language: "en", sources: [] },
      } });
    } else if (message.startsWith("我要加選")) {
      await route.fulfill({ status: 409, json: {
        code: "TIME_CONFLICT", message: "衝堂的班別：NTNU-EE-005 射頻與微波積體電路 A 班",
        details: { language: "zh", sources: [] },
      } });
    } else if (message.startsWith("Recommend")) {
      await route.fulfill({ json: {
        mode: "recommendation", language: "en", answer: "Found 1 related section.", sources: [], as_of: now,
        request_id: "r3", recommendation,
      } });
    } else {
      await route.fulfill({ json: {
        mode: "clarify", language: "en", answer: "Please choose the section.", sources: [], as_of: now,
        request_id: "r2", choices: [choice], choice_action: "apply", choice_key: "initial-offer", registration,
        agent: { graph: "registration_agent", model: "llama3.2:3b", intent: "add_course", tools: ["parse_intent"],
          llm: { server_model: "llama3.2:3b", prompt_tokens: 10, output_tokens: 5, total_ms: 99 } },
      } });
    }
    return true;
  });
  const cjk = /[\u4e00-\u9fff]/;
  await page.goto("/chat");
  const ask = async (text: string) => {
    await page.getByLabel("輸入選課問題").fill(text);
    await page.getByRole("button", { name: "送出", exact: true }).click();
    await expect(page.locator(".message[role=status]")).toHaveCount(0);
    return page.locator(".message.assistant").last();
  };

  // The bug report: an English request answered "操作未完成" with a "朗讀回覆" button.
  let reply = await ask("Please enroll me in NTUST-CS-003, section A.");
  await expect(reply).toContainText("Not completed");
  await expect(reply.getByRole("button", { name: "Read aloud" })).toBeVisible();
  expect(await reply.innerText()).not.toMatch(cjk);
  await expect(page.locator(".message.user").last()).toContainText("You");

  reply = await ask("Please enroll me in Advanced Computer Architecture.");
  await expect(reply).toContainText("section A");
  await expect(reply).toContainText("20 seats left");
  await expect(reply).toContainText("Mon 09:00–12:00");
  await expect(reply).toContainText("Initial registration open");
  await expect(reply).toContainText("server reported 10+5 tokens");
  await expect(reply.getByRole("list", { name: "Sections to choose" })).toBeVisible();
  await expect(reply.getByRole("button", { name: "Register for this section" })).toBeVisible();
  expect(await reply.innerText()).not.toMatch(cjk);
  await reply.getByRole("button", { name: "Register for this section" }).click();
  await expect(page.locator(".message.assistant").last()).toContainText("That section choice has expired");
  await expect(page.getByRole("button", { name: "Register for this section" })).toHaveCount(0);
  expect(submittedChoice).toMatchObject({ section_id: "section-one", choice_key: "initial-offer" });

  reply = await ask("Recommend courses for large language models.");
  await expect(reply).toContainText("Large Language Models study path");
  await expect(reply).toContainText("Trial schedule");
  await expect(reply).toContainText("Courses related to Large Language Models");
  await expect(reply.getByRole("button", { name: "Confirm initial registration" })).toBeVisible();
  expect(await reply.innerText()).not.toMatch(cjk);
  // Review: an expired trial schedule showed the server's Chinese message on the English card.
  await reply.getByRole("button", { name: "Confirm initial registration" }).click();
  await expect(reply).toContainText("This draft has expired or the registration phase changed; refresh the plan.");
  expect(await reply.innerText()).not.toMatch(cjk);

  reply = await ask("我要加選 NTUST-CS-003 A 班");
  await expect(reply).toContainText("操作未完成");
  await expect(reply.getByRole("button", { name: "朗讀回覆" })).toBeVisible();
  await expect(page.locator(".message.user").last()).toContainText("你");

  // Review: an unclear English recording showed a Chinese error under English labels.
  await page.getByLabel("音檔").setInputFiles({ name: "request.wav", mimeType: "audio/wav", buffer: Buffer.from("audio") });
  await page.getByRole("button", { name: "送出音檔" }).click();
  await expect(page.locator(".message[role=status]")).toHaveCount(0);
  reply = page.locator(".message.assistant").last();
  await expect(reply).toContainText("I could not hear that clearly. Please record again or type your question.");
  expect(await reply.innerText()).not.toMatch(cjk);
});

test("選課變更後，先前失敗保留的請求編號不再沿用，同一句會是新的請求", async ({ page }) => {
  const keys: string[] = [];
  await mockApi(page, "STUDENT", async (route, path) => {
    if (path !== "/chat") return false;
    const body = route.request().postDataJSON();
    keys.push(`${body.message}|${route.request().headers()["idempotency-key"]}`);
    if (keys.length === 1) {
      await route.fulfill({ status: 503, json: { code: "CHAT_UNAVAILABLE", message: "助理暫時無法使用。" } });
      return true;
    }
    await route.fulfill({ json: {
      mode: body.message.includes("退選") ? "drop_course" : "add_course",
      answer: `完成：${body.message}`, language: "zh", sources: [],
      action: { status: "ENROLLED", term_id: "term-one", section_id: "section-one", school_code: "NTUST",
                school_name: "國立臺灣科技大學", department_name: "資訊工程系", course_title: "程式設計",
                section_no: "A", total_credits: "3.0", remaining: 29, submitted_at: now },
    } });
    return true;
  });
  await page.goto("/chat");
  const send = async (text: string) => {
    await page.getByLabel("輸入選課問題").fill(text);
    await page.getByRole("button", { name: "送出", exact: true }).click();
  };
  await send("我要加選 CS101 A 班");
  await expect(page.getByText("助理暫時無法使用。")).toBeVisible();
  await send("我要退選 CS201 A 班");
  await expect(page.getByText("完成：我要退選 CS201 A 班")).toBeVisible();
  await send("我要加選 CS101 A 班");
  await expect(page.getByText("完成：我要加選 CS101 A 班")).toBeVisible();
  const [first, , third] = keys.map((entry) => entry.split("|")[1]);
  expect(first).toBeTruthy();
  expect(third).not.toBe(first);
});

test("使用中登入過期或登出時 Session 已失效，畫面回到未登入並可重新登入", async ({ page }) => {
  let expired = false;
  await mockApi(page, "STUDENT", async (route, path) => {
    if (expired && path.startsWith("/me/")) {
      await route.fulfill({ status: 401, json: { code: "SESSION_EXPIRED", message: "登入已過期，請重新登入。" } });
      return true;
    }
    if (path === "/auth/logout") {
      await route.fulfill({ status: 401, json: { code: "SESSION_EXPIRED", message: "登入已過期，請重新登入。" } });
      return true;
    }
    return false;
  });
  const logout = page.getByRole("button", { name: "登出", exact: true });

  // 登出時伺服器回 401（Session 早已失效）：仍然登出，不會卡在登入狀態。
  await page.goto("/courses?term=term-one");
  await logout.click();
  await expect(page.getByText("已登出。")).toBeVisible();
  await expect(page.locator("header").getByRole("button", { name: "登入帳號" })).toBeVisible();

  // 使用中 Session 過期：下一個個人資料請求回 401，畫面回到未登入並開啟登入視窗。
  await page.reload();
  await expect(logout).toBeVisible();
  expired = true;
  await page.goto("/timetable?term=term-one");
  await expect(page.getByRole("dialog", { name: "登入選課系統" })).toBeVisible();
  await expect(page.locator("header").getByRole("button", { name: "登入帳號" })).toBeVisible();
  await expect(logout).toHaveCount(0);
});
