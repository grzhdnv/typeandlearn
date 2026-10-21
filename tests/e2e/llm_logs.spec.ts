import { test, expect } from "@playwright/test";

const usage = { used: 45566, pending: 5593, limit: 100000, remaining: 48841, resets_at: "2026-10-22T00:00:00+00:00" };
const log = { id: "request-1", text_id: 7, text_title: "Synthetic Garden", run_id: "run-1", provider_call_id: "call-1", provider: "groq", model: "test-model", response_model: "actual-model", task: "translation", created_at: 1792560000, duration_ms: 1450, status: "succeeded", status_code: 200, error_type: null, prompt_tokens: 100, completion_tokens: 20, total_tokens: 120, cached_tokens: 5, estimated_cost_usd: 0 };
const detail = { ...log, request_body: JSON.stringify({ messages: [{ role: "system", content: "Translate German to English" }, { role: "user", content: "Der Hund läuft. <script>window.logInjection=true</script>" }] }), response_body: JSON.stringify({ choices: [{ message: { content: "The dog runs." } }] }) };

async function fixtures(page: import("@playwright/test").Page) {
  await page.route(/\/api\/llm-logs\/usage$/, route => route.fulfill({ json: usage }));
  await page.route(/\/api\/llm-logs\?/, route => {
    const query = new URL(route.request().url()).searchParams;
    const empty = query.get("text_id") === "99" || query.get("status") === "blocked";
    const second = query.get("offset") === "25";
    return route.fulfill({ json: { items: empty ? [] : second ? [{ ...log, id: "request-2", text_title: "Older synthetic text" }] : [log], total: empty ? 0 : 26 } });
  });
  await page.route(/\/api\/llm-logs\/request-1$/, route => route.fulfill({ json: detail }));
}

test("logs show usage, complete request/response and pagination with filters", async ({ page }) => {
  await fixtures(page);
  await page.goto("/logs");
  await expect(page.getByRole("link", { name: "Logs", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "LLM request logs" })).toBeVisible();
  await expect(page.getByText("45,566 / 100,000 used", { exact: true })).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "45566");
  await expect(page.getByText(/5,593 reserved or unconfirmed · 48,841 available/)).toBeVisible();
  await page.getByRole("button", { name: /Synthetic Garden/ }).click();
  await expect(page.locator("[data-log-prompt]")).toContainText("Translate German to English");
  await expect(page.locator("[data-log-prompt]")).toContainText("Der Hund läuft.");
  await expect(page.locator("[data-log-response]")).toContainText("The dog runs.");
  expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).logInjection)).toBeUndefined();
  await expect(page.getByRole("link", { name: "Open text #7" })).toHaveAttribute("href", "/practice/7");
  await expect(page.getByText(/Tokens: 120 · in 100 \/ out 20/)).toBeVisible();
  await expect(page.getByText(/Cached input tokens: 5 · Estimated cost: \$0.000000/)).toBeVisible();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.getByText("Older synthetic text", { exact: true })).toBeVisible();
  await page.getByLabel("Text ID", { exact: true }).fill("99");
  await expect(page.getByText("No requests found. New AI requests will appear here.")).toBeVisible();
  await page.getByLabel("Text ID", { exact: true }).fill("");
  await page.getByLabel("Status", { exact: true }).selectOption("blocked");
  await expect(page.getByText("0 requests", { exact: true })).toBeVisible();
});

test("logs fit phone width with long prompts and provider failures", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await fixtures(page);
  await page.route(/\/api\/llm-logs\?/, route => route.fulfill({ json: { items: [{ ...log, status: "failed", status_code: 429, total_tokens: null, prompt_tokens: null, completion_tokens: null }], total: 1 } }));
  await page.route(/\/api\/llm-logs\/request-1$/, route => route.fulfill({ json: { ...detail, request_body: "Long synthetic prompt " + "W".repeat(500), response_body: JSON.stringify({ error: { message: "Synthetic quota exhausted" } }) } }));
  await page.goto("/logs");
  await page.getByRole("button", { name: /Synthetic Garden/ }).click();
  await expect(page.locator("[data-log-response]")).toContainText("Synthetic quota exhausted");
  await expect(page.getByText(/Tokens: Unknown · in Unknown \/ out Unknown/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: test.info().outputPath("llm-logs-mobile.png"), fullPage: true });
});

test("logs show recoverable loading errors without crashing the page", async ({ page }) => {
  await fixtures(page);
  let failing = true;
  await page.route(/\/api\/llm-logs\?/, route => route.fulfill(failing ? { status: 503, json: { detail: "unavailable" } } : { json: { items: [log], total: 1 } }));
  await page.goto("/logs");
  await expect(page.getByRole("alert")).toContainText("Could not load request logs.");
  failing = false;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("button", { name: /Synthetic Garden/ })).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("llm-logs-desktop.png"), fullPage: true });
});
