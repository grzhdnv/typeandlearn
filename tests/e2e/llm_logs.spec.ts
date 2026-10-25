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


test("uncapped testing shows real usage without a misleading allowance bar", async ({ page }) => {
  await fixtures(page);
  await page.route(/\/api\/llm-logs\/usage$/, route => route.fulfill({ json: { ...usage, limit: null, remaining: null } }));
  await page.goto("/logs");
  await expect(page.getByText("45,566 used · no app token cap", { exact: true })).toBeVisible();
  await expect(page.getByRole("progressbar")).not.toBeVisible();
  await expect(page.getByText(/5,593 reserved or unconfirmed.*Provider and spending limits still apply/)).toBeVisible();
});


test("logs poll live and update an expanded request without closing it", async ({ page }) => {
  await page.clock.install();
  await fixtures(page);
  let completed = false;
  let listReads = 0;
  let newRequest = false;
  const current = () => completed ? log : { ...log, status: "in_progress", status_code: null, duration_ms: null, total_tokens: null };
  await page.route(/\/api\/llm-logs\?/, route => {
    listReads++;
    return route.fulfill({ json: { items: newRequest ? [{ ...log, id: "new-request", text_title: "New request arriving live" }, current()] : [current()], total: newRequest ? 2 : 1 } });
  });
  await page.route(/\/api\/llm-logs\/request-1$/, route => route.fulfill({ json: {
    ...detail, ...current(), response_body: completed ? detail.response_body : null,
  } }));
  await page.goto("/logs");
  const entry = page.getByRole("button", { name: /Synthetic Garden/ });
  await expect(entry).toContainText("in progress");
  await entry.click();
  await expect(page.locator("[data-log-response]")).toContainText("No response received.");
  const initialReads = listReads;
  completed = true;
  await page.clock.fastForward(2100);
  await expect(entry).toContainText("succeeded");
  await expect(entry).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("[data-log-response]")).toContainText("The dog runs.");
  expect(listReads).toBeGreaterThan(initialReads);
  newRequest = true;
  await page.clock.fastForward(2100);
  await expect(page.getByRole("button", { name: /New request arriving live/ })).toBeVisible();
  await expect(entry).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator("[data-log-response]")).toContainText("The dog runs.");
  // Polling must stop when navigating away from the page.
  await page.getByRole("link", { name: "Library", exact: true }).click();
  const readsAfterLeaving = listReads;
  await page.clock.fastForward(5000);
  expect(listReads).toBe(readsAfterLeaving);
});


test("logs decode message roles and real newlines while retaining exact raw JSON", async ({ page }) => {
  await fixtures(page);
  const sentence = "Chloë\nété <script>window.logInjection=true</script>";
  const request = JSON.stringify({ messages: [
    { role: "system", content: "First rule.\nSecond rule." },
    { role: "user", content: JSON.stringify({ language: "French", sentence, path: String.raw`C:\new\test` }) },
  ], response_format: { type: "json_schema", json_schema: { name: "test_schema" } } });
  await page.route(/\/api\/llm-logs\/request-1$/, route => route.fulfill({ json: { ...detail, request_body: request } }));
  await page.goto("/logs");
  await page.getByRole("button", { name: /Synthetic Garden/ }).click();
  await expect(page.getByRole("heading", { name: "system", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "user", exact: true })).toBeVisible();
  const messages = await page.locator("[data-log-prompt]").textContent();
  expect(messages).toContain("First rule.\nSecond rule.");
  expect(messages).toContain("Chloë\n  été");
  expect(messages).toContain(String.raw`C:\new\test`);
  expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).logInjection)).toBeUndefined();
  await expect(page.locator("[data-log-raw-request]")).not.toBeVisible();
  await page.getByText("Raw request JSON (including output schema)", { exact: true }).click();
  const raw = await page.locator("[data-log-raw-request]").textContent();
  expect(JSON.parse(raw!)).toEqual(JSON.parse(request));
  await page.screenshot({ path: test.info().outputPath("llm-logs-readable-messages.png"), fullPage: true });
});
