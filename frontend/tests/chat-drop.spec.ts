// 【測試內容】助理直接操作：加退選期間中文退選、初選期間登記與取消登記（多班時按一次送出）。
import { test, expect, type Page } from "@playwright/test";

// Requires the teacher demo seed: student05 holds CS201, CS301, EE101, EE301 and EE302 (15 credits)
// in an ADD_DROP 115-1 term. The test restores that state at the end.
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

test("中文助理在加退選期間退選，部分課名先列出班別再確認", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/chat");
  await login(page, "student05");

  let reply = await say(page, "我要退選 EE302 A班");
  await expect(reply).toContainText("已退選");
  await expect(reply).toContainText("12.0 學分");
  reply = await say(page, "我要加選 EE302 A班");
  await expect(reply).toContainText("已加選");

  reply = await say(page, "幫我退選訊號");
  await expect(reply).toContainText("請確認要退選的班別");
  await reply.getByRole("button", { name: "退選此班" }).click();
  await expect(page.locator(".message[role=status]")).toHaveCount(0);
  await expect(page.locator(".message.assistant").last()).toContainText("已退選");

  reply = await say(page, "我要加選 EE302 A班");
  await expect(reply).toContainText("15.0 學分");
  expect(errors).toEqual([]);
});

test("初選期間助理直接登記，多班時按「登記此班」一次送出，也能取消登記", async ({ page }) => {
  await page.goto("/chat");
  await page.getByLabel("選擇學期").selectOption({ label: "115-2 初選登記示範" });
  await login(page, "student12");

  let reply = await say(page, "我要加選程式");
  await expect(reply).toContainText("請選擇要登記的一班");
  await reply.getByRole("button", { name: "登記此班" }).first().click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator(".message[role=status]")).toHaveCount(0);
  await expect(page.locator(".message.assistant").last()).toContainText("已登記初選");

  reply = await say(page, "幫我取消登記 CS101 A班");
  await expect(reply).toContainText("已取消");
});
