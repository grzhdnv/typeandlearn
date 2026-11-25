import { test, expect } from "@playwright/test";

const titles = [
  { id: 1, title: "Frühling", status: "processed", completed_sentences: 1, total_sentences: 2 },
  { id: 221, title: "Current article", status: "processed", completed_sentences: 0, total_sentences: 2 },
];
async function fixtures(page: import("@playwright/test").Page, available = titles) {
  await page.route("**/api/texts/titles", route => route.fulfill({ json: { titles: available } }));
  await page.route(/\/api\/texts\/(1|221)$/, route => {
    const id = Number(route.request().url().split("/").pop());
    return route.fulfill({ json: { data: { id, title: id === 1 ? "Frühling" : "Current article", language: "German", status: "processed", enrichment_stage: "completed",
      total_sentences: 2, completed_sentences: 0, completed_sentence_indices: [],
      original_paragraphs: [{ index: 0, sentences: [0, 1].map(index => ({ index, text: "Hallo Welt.", translation: "", translation_hints: [] })) }],
      practice_sentences: [], top_words: [] } } });
  });
  await page.route("**/api/llm-logs?*", route => route.fulfill({ json: { items: [], total: 0 } }));
  await page.route("**/api/llm-logs/usage", route => route.fulfill({ json: { used: 0, pending: 0, limit: 40, remaining: 40, resets_at: "2026-11-26T00:00:00Z" } }));
}
async function returnFromLogs(page: import("@playwright/test").Page) {
  await page.getByRole("link", { name: "Logs", exact: true }).click();
  await expect(page).toHaveURL(/\/logs$/);
  await page.getByRole("link", { name: "Practice", exact: true }).click();
}

test("Practice returns to the active article after Logs instead of the first unfinished text", async ({ page }) => {
  await fixtures(page);
  await page.goto("/practice/221");
  await expect(page.locator("#typing-canvas")).toBeVisible();
  await returnFromLogs(page);
  await expect(page).toHaveURL(/\/practice\/221$/);
  await expect(page.getByRole("heading", { name: "Current article", exact: true })).toBeVisible();
  await returnFromLogs(page);
  await page.reload();
  await expect(page).toHaveURL(/\/practice\/221$/);
});

test("the remembered article survives reloading the Logs page", async ({ page }) => {
  await fixtures(page);
  await page.goto("/practice/221");
  await expect(page.locator("#typing-canvas")).toBeVisible();
  await page.getByRole("link", { name: "Logs", exact: true }).click();
  await page.reload();
  await page.getByRole("link", { name: "Practice", exact: true }).click();
  await expect(page).toHaveURL(/\/practice\/221$/);
});

test("opening a different text updates the return destination", async ({ page }) => {
  await fixtures(page);
  await page.goto("/practice/221");
  await expect(page.locator("#typing-canvas")).toBeVisible();
  await page.goto("/practice/1");
  await expect(page.locator("#typing-canvas")).toBeVisible();
  await returnFromLogs(page);
  await expect(page).toHaveURL(/\/practice\/1$/);
});

test("a deleted remembered text falls back to an available unfinished text", async ({ page }) => {
  await fixtures(page, titles.slice(0, 1));
  await page.goto("/practice/221");
  await expect(page.locator("#typing-canvas")).toBeVisible();
  await returnFromLogs(page);
  await expect(page).toHaveURL(/\/practice\/1$/);
});

test("a fresh tab keeps the existing unfinished-text default", async ({ page }) => {
  await fixtures(page);
  await page.goto("/practice");
  await expect(page).toHaveURL(/\/practice\/1$/);
});
