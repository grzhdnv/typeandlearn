import { test, expect } from "@playwright/test";

const base = () => ({ id: 987, title: "Durable processing", language: "German", status: "needs_review", enrichment_stage: "needs_review",
  total_sentences: 1, completed_sentences: 0, workflow_paused: false,
  original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Der Hund läuft.", translation: "The dog runs.",
    translation_hints: [{ words: ["Der", "Hund", "läuft"], hint: "The dog runs" }], hint_status: "ready" }] }],
  practice_sentences: [], top_words: [], work: [{ id: 40, operation: "translate_original", state: "needs_review", attempts: 0,
    message: "Review this sentence before resuming.", retry_at: null as string | null }],
});

test("pause and resume preserve in-progress typing and show saved work", async ({ page }) => {
  const story = base();
  story.work[0].state = "pending";
  let calls = 0;
  await page.route("**/api/texts/987", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/987/workflow", async route => {
    calls++;
    const action = route.request().postDataJSON().action;
    story.workflow_paused = action === "pause";
    story.work[0].state = story.workflow_paused ? "paused" : "pending";
    await route.fulfill({ json: { data: story, message: "Updated" } });
  });
  await page.goto("/practice/987");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Der");
  await page.getByRole("button", { name: "Pause processing", exact: true }).click();
  await expect(page.getByText("Processing paused. Saved practice remains available.")).toBeVisible();
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  await page.getByRole("button", { name: "Resume processing", exact: true }).click();
  await expect(page.getByRole("button", { name: "Pause processing", exact: true })).toBeVisible();
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  expect(calls).toBe(2);
});

test("uncertain replay requires acknowledgement and keeps the saved translation", async ({ page }) => {
  const story = base();
  story.work[0].state = "unknown_outcome";
  story.work[0].message = "The earlier provider request has an uncertain outcome.";
  let calls = 0;
  await page.route("**/api/texts/987", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/987/workflow", async route => {
    calls++;
    expect(route.request().postDataJSON()).toMatchObject({ action: "retry", job_id: 40, acknowledge_possible_duplicate_billing: true });
    story.work[0].state = "pending";
    await route.fulfill({ json: { data: story, message: "Updated" } });
  });
  await page.goto("/practice/987");
  await expect(page.getByRole("link", { name: "Open request history" })).toHaveAttribute("href", "/logs");
  page.once("dialog", dialog => dialog.dismiss());
  await page.getByRole("button", { name: "Review and authorize replay" }).click();
  expect(calls).toBe(0);
  page.once("dialog", async dialog => {
    expect(dialog.message()).toContain("possible duplicate billing");
    await dialog.accept();
  });
  await page.getByRole("button", { name: "Review and authorize replay" }).click();
  await expect(page.getByRole("button", { name: "Review and authorize replay" })).toHaveCount(0);
  expect(calls).toBe(1);
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-translation]")).toContainText("The dog runs");
  await page.keyboard.up("Alt");
});

test("budget waits show a scheduled retry and fit a phone without a retry loop", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const story = base();
  story.work[0].state = "waiting_for_budget";
  story.work[0].message = "The allowance resets later. Saved translations remain available.";
  story.work[0].retry_at = "2026-12-01T00:00:00Z";
  let controls = 0;
  await page.route("**/api/texts/987", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/987/workflow", async route => { controls++; await route.fulfill({ json: { data: story } }); });
  await page.goto("/practice/987");
  await expect(page.getByText("Original translation: Waiting for allowance")).toBeVisible();
  await expect(page.getByText(/Next attempt:/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Resume this step" })).toHaveCount(0);
  expect(controls).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test("real workflow pause and resume keep the saved source", async ({ page, request }) => {
  const api = "http://127.0.0.1:18000";
  const response = await request.post(`${api}/texts`, { data: { text: "Der Hund läuft.", language: "German" } });
  const id = (await response.json()).id;
  try {
    expect((await request.post(`${api}/texts/${id}/workflow`, { data: { action: "pause" } })).ok()).toBe(true);
    await page.goto(`/practice/${id}`);
    await expect(page.getByRole("button", { name: "Resume processing" })).toBeVisible();
    await page.getByRole("button", { name: "Resume processing" }).click();
    await expect.poll(async () => (await (await request.get(`${api}/texts/${id}`)).json()).data.workflow_paused).toBe(false);
    await expect(page.locator("#typing-canvas")).toContainText("Der Hund läuft.");
    const saved = (await (await request.get(`${api}/texts/${id}`)).json()).data;
    expect(saved.source_text).toBe("Der Hund läuft.");
  } finally { await request.delete(`${api}/texts/${id}`); }
});
