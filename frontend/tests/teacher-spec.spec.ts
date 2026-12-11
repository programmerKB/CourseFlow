// 【測試內容】老師規格：英文助理加退選、18 學分與衝堂（T-01、T-04、T-05），教師名單與成績（T-06、T-07）。
import { test, expect, type Page } from "@playwright/test";

// Requires the teacher demo seed (student05 starts with 15 credits) and an ADD_DROP 115-1 term.
async function login(page: Page, name: string) {
  await page.getByRole("button", { name: "登入帳號", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("帳號", { exact: true }).fill(name);
  await dialog.getByLabel("密碼", { exact: true }).fill("Demo123!");
  await dialog.getByRole("button", { name: "登入帳號", exact: true }).click();
  await expect(dialog).toBeHidden();
}

async function say(page: Page, text: string) {
  await page.getByLabel("輸入選課問題").fill(text);
  await page.getByRole("button", { name: "送出", exact: true }).click();
  await expect(page.locator(".message[role=status]")).toHaveCount(0);
  return page.locator(".message.assistant").last();
}

test("英文助理加退選、18 學分與衝堂限制，教師名單與成績", async ({ page }, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/chat");
  await login(page, "student05");

  let reply = await say(page, "Please enroll me in CS101, section A.");
  await expect(reply).toContainText("Done. You are now enrolled in CS101");
  await expect(reply).toContainText("18.0 of 18.0 credits");
  await expect(reply).toContainText("Confirmation email queued (Gmail)");
  expect(await reply.innerText()).not.toMatch(/[\u4e00-\u9fff]/);
  await expect(reply.locator(".agent-trace")).toContainText("add_course");
  reply = await say(page, "I'd like to add CS303 A.");
  await expect(reply).toContainText("exceed your credit limit");
  reply = await say(page, "Please enroll me in CS302, section A.");
  await expect(reply).toContainText("overlaps");
  await page.screenshot({ path: testInfo.outputPath("english-chat.png"), fullPage: true });

  await page.getByRole("button", { name: "我的課表" }).click();
  await expect(page.locator(".credit-summary strong")).toContainText("18");
  await page.getByRole("button", { name: "選課助理" }).click();
  reply = await say(page, "Please drop CS101, section A.");
  await expect(reply).toContainText("You have dropped CS101");
  await page.getByRole("button", { name: "我的課表" }).click();
  await expect(page.locator(".credit-summary strong")).toContainText("15");
  await page.getByRole("button", { name: "登出" }).click();

  await login(page, "teacher01");
  await expect(page.getByRole("button", { name: "我的選課" })).toHaveCount(0);
  await page.getByRole("button", { name: "我的授課" }).click();
  // Every teacher sees all sections; their own are marked and can be filtered.
  await expect(page.getByText(/全部 \d+ 班，你授課 4 班/)).toBeVisible();
  await page.getByLabel("只看我教的班").check();
  await expect(page.locator(".teaching-section")).toHaveCount(4);
  await page.getByRole("listitem").filter({ hasText: "CS301" }).click();
  const row = page.locator("table.roster tbody tr").filter({ hasText: "B11500005" });
  await expect(row).toContainText("未評分");
  const input = row.getByLabel("B11500005 成績");
  await input.fill("101");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(row.getByRole("alert")).toContainText("0–100");
  await input.fill("82");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(page.locator(".toast")).toContainText("成績已儲存：82.00 分");
  await input.fill("90.5");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(row).toContainText("90.50");
  await page.screenshot({ path: testInfo.outputPath("instructor-grades.png"), fullPage: true });
  // Another teacher's section: the roster is readable, grades are not editable.
  await page.getByLabel("只看我教的班").uncheck();
  await page.getByLabel("搜尋班別").fill("CS101");
  await page.getByRole("listitem").filter({ hasText: "CS101 程式設計" }).filter({ hasText: "B 班" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "CS101 程式設計 · B 班" })).toBeVisible();
  await expect(page.getByText(/你只能查看名單，成績由授課老師登錄/)).toBeVisible();
  await expect(page.locator(".grade-form")).toHaveCount(0);
  // From course search, a teacher opens any section's roster directly.
  await page.getByRole("button", { name: "課程查詢" }).click();
  const course = page.locator("tr").filter({ hasText: "CS201" }).filter({ hasText: "資料結構" }).first();
  await course.getByRole("button", { name: "查看修課名單" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "CS201 資料結構 · A 班" })).toBeVisible();
  await expect(page.locator("table.roster tbody tr").filter({ hasText: "B11500005" })).toBeVisible();
  await expect(page.locator(".grade-form")).toHaveCount(0);
  // The jump is applied once: returning from the sidebar does not pull the page back to CS201.
  await page.getByRole("button", { name: "課程查詢" }).click();
  await page.getByRole("button", { name: "我的授課" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "CS101 程式設計 · A 班" })).toBeVisible();
  expect(errors).toEqual([]);
});

test("教師切換學期只查新學期的班別，名單不會卡在錯誤頁", async ({ page }) => {
  const errors: string[] = [];
  const rosterFailures: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (response) => {
    if (response.url().includes("/roster") && response.status() >= 400)
      rosterFailures.push(`${response.status()} ${response.url()}`);
  });
  await page.goto("/courses");
  await login(page, "teacher01");
  await page.getByRole("button", { name: "我的授課" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "CS101 程式設計 · A 班" })).toBeVisible();
  // Slow down the next term's section list: a roster request built from the old term's section
  // would fail with 404 before it arrives, which used to leave the page on the error screen.
  await page.route("**/api/v1/instructor/terms/*/sections", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 800));
    await route.continue();
  });
  const select = page.getByLabel("選擇學期");
  const next = await select.locator("option", { hasText: "115-2 初選登記示範" }).getAttribute("value");
  const firstRoster = page.waitForResponse(
    (r) => r.url().includes(`/instructor/terms/${next}/sections/`) && r.url().endsWith("/roster"),
  );
  await select.selectOption({ label: "115-2 初選登記示範" });
  expect((await firstRoster).status()).toBe(200);
  await expect(page.getByText(/115-2 初選登記示範 · 全部 \d+ 班/)).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /· A 班$/ })).toBeVisible();
  await expect(page.locator(".state.error")).toHaveCount(0);
  expect(rosterFailures).toEqual([]);
  expect(errors).toEqual([]);
});

test("初選還沒分發也能登錄與修改成績", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/courses");
  // student17 registers for CS101 A (teacher01) in the initial-registration term.
  await login(page, "student17");
  const status = await page.evaluate(async () => {
    const terms: { id: string; code: string }[] = await (await fetch("/api/v1/terms")).json();
    const term = terms.find((t) => t.code === "115-2 初選登記示範")!;
    const list = await (await fetch(`/api/v1/terms/${term.id}/sections?q=CS101`)).json();
    const section = list.items.find((s: { code: string; section_no: string }) => s.code === "CS101" && s.section_no === "A");
    return (await fetch(`/api/v1/me/terms/${term.id}/applications/${section.id}`, { method: "PUT" })).status;
  });
  expect(status).toBe(200);
  await page.getByRole("button", { name: "登出" }).click();

  await login(page, "teacher01");
  await page.getByRole("button", { name: "我的授課" }).click();
  await page.getByLabel("選擇學期").selectOption({ label: "115-2 初選登記示範" });
  await expect(page.getByText(/115-2 初選登記示範 · 全部 \d+ 班/)).toBeVisible();
  await page.getByLabel("搜尋班別").fill("CS101");
  await page.getByRole("listitem").filter({ hasText: "CS101 程式設計" }).filter({ hasText: "A 班" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "CS101 程式設計 · A 班" })).toBeVisible();
  const pending = page.locator(".pending-roster");
  await expect(pending).toContainText("還沒分發也可以先登錄或修改成績");
  const row = pending.locator("tr").filter({ hasText: "B11500017" });
  await expect(row).toContainText("未評分");
  const input = row.getByLabel("B11500017 成績");
  await input.fill("101");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(row.getByRole("alert")).toContainText("0–100");
  await input.fill("78");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(page.locator(".toast")).toContainText("成績已儲存：78.00 分");
  await input.fill("84.5");
  await row.getByRole("button", { name: "儲存" }).click();
  await expect(row.locator("td").nth(3)).toContainText("84.50");
  // The saved grade is kept after reloading the roster.
  await page.getByRole("button", { name: "重新整理" }).click();
  await expect(pending.locator("tr").filter({ hasText: "B11500017" }).locator("td").nth(3)).toContainText("84.50");
  expect(errors).toEqual([]);
});
