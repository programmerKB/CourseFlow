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

test("教務班別分頁保留時程草稿，通知錯誤只影響通知面板", async ({ page }) => {
  let failNotifications = false;
  let notificationRequests = 0;
  await mockApi(page, "ADMIN", async (route, path, url) => {
    if (path.endsWith("/notifications")) {
      notificationRequests++;
      await route.fulfill(failNotifications
        ? { status: 500, json: { message: "通知暫時無法載入" } }
        : { json: { items: [] } });
      return true;
    }
    if (path.endsWith("/sections")) {
      const secondPage = url.searchParams.get("page") === "2";
      await route.fulfill({ json: {
        total: 51,
        items: [{ ...section, title: secondPage ? "第二頁課程" : "第一頁課程" }],
      } });
      return true;
    }
    return false;
  });
  await page.goto("/admin");
  const form = page.getByRole("form", { name: "選課時程" });
  const initialStart = form.getByLabel("初選開始");
  const seed = form.getByLabel("分發種子");
  const notices = page.getByRole("region", { name: "Email 通知狀態" });
  await expect(initialStart).toHaveValue("2026-12-01T20:00");
  await expect(notices.getByText("尚無通知事件")).toBeVisible();
  const before = notificationRequests;
  await initialStart.fill("2026-12-06T20:00");
  await seed.fill("未儲存的分發種子");
  await page.getByRole("button", { name: "下一頁" }).click();
  await expect(page.getByText("第二頁課程")).toBeVisible();
  await expect(initialStart).toHaveValue("2026-12-06T20:00");
  await expect(seed).toHaveValue("未儲存的分發種子");
  expect(notificationRequests).toBe(before);

  failNotifications = true;
  await notices.getByRole("button", { name: "更新狀態" }).click();
  await expect(notices.getByRole("alert")).toContainText("通知暫時無法載入");
  await expect(page.getByText("第二頁課程")).toBeVisible();
  await expect(initialStart).toHaveValue("2026-12-06T20:00");

  failNotifications = false;
  await notices.getByRole("button", { name: "重試" }).click();
  await expect(notices.getByText("尚無通知事件")).toBeVisible();
  await expect(seed).toHaveValue("未儲存的分發種子");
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
  await page.getByRole("button", { name: "朗讀回覆" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-spoken-language", "en-US");
  await page.getByRole("button", { name: "我的課表" }).click();
  await page.getByRole("button", { name: "選課助理" }).click();
  await expect(expectedReply).toBeVisible();
  await page.getByLabel("選擇學期").selectOption("term-two");
  await expect(expectedReply).toHaveCount(0);
});
