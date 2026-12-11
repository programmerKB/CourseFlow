// 【測試內容】登入通知信：登入後，通知 Worker 經 SMTP 寄出的登入通知出現在 Mailpit。
// 需要測試用的 Mailpit（E2E_MAILPIT_URL，例如 http://127.0.0.1:18025）與連到它的通知 Worker；
// 沒有設定時略過，不影響其他瀏覽器測試。
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const mailpit = process.env.E2E_MAILPIT_URL;

type MailSummary = { ID: string; Subject: string; To: { Address: string }[]; Created: string };

async function loginAlerts(request: APIRequestContext, address: string) {
  const response = await request.get(`${mailpit}/api/v1/messages?limit=200`);
  const { messages } = (await response.json()) as { messages: MailSummary[] };
  return messages.filter(
    (m) => m.Subject.startsWith("CourseFlow 登入通知") && m.To.some((to) => to.Address === address),
  );
}

async function login(page: Page, name: string, password = "Demo123!") {
  await page.getByRole("button", { name: "登入帳號", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("帳號", { exact: true }).fill(name);
  await dialog.getByLabel("密碼", { exact: true }).fill(password);
  await dialog.getByRole("button", { name: "登入帳號", exact: true }).click();
  return dialog;
}

test("登入後 Mailpit 收到登入通知，帳密錯誤不寄信", async ({ page, request }) => {
  test.skip(!mailpit, "需要 E2E_MAILPIT_URL 與執行中的通知 Worker");
  const address = "student16@example.test";
  const before = (await loginAlerts(request, address)).map((m) => m.ID);

  await page.goto("/courses");
  // A wrong password is rejected and sends nothing.
  const dialog = await login(page, "student16", "wrong-password");
  await expect(dialog.getByRole("alert")).toBeVisible();
  // Then the right password in the same dialog.
  await dialog.getByLabel("密碼", { exact: true }).fill("Demo123!");
  await dialog.getByRole("button", { name: "登入帳號", exact: true }).click();
  await expect(dialog).toBeHidden();

  let fresh: MailSummary[] = [];
  await expect
    .poll(async () => {
      fresh = (await loginAlerts(request, address)).filter((m) => !before.includes(m.ID));
      return fresh.length;
    }, { timeout: 30_000 })
    .toBe(1);
  // Give the worker a moment more: still exactly one alert for this sign-in.
  await page.waitForTimeout(3_000);
  expect((await loginAlerts(request, address)).filter((m) => !before.includes(m.ID))).toHaveLength(1);

  const message = await (await request.get(`${mailpit}/api/v1/message/${fresh[0].ID}`)).json();
  expect(message.Subject).toMatch(/^CourseFlow 登入通知：Linux · Chrome \d+$/);
  expect(message.Text).toContain("您的 CourseFlow 帳號（student16）剛剛登入。");
  expect(message.Text).toMatch(/時間：\d{4}\/\d{2}\/\d{2} \d{2}:\d{2}（臺北時間）/);
  expect(message.Text).toMatch(/裝置：Linux · Chrome \d+（桌機）/);
  // Local runs reach the API from this machine; the Compose run goes through Docker's port proxy (a private address).
  expect(message.Text).toMatch(/IP 位址：[0-9a-f.:]+（(本機|區域網路)）/);
  expect(message.Text).not.toContain("http");
});
