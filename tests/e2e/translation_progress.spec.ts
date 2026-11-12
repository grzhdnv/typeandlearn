import { test, expect } from "@playwright/test";

test("library polls saved translations independently of typing completion", async ({ page }) => {
  const title = { id: "995", title: "Translation checkpoints", status: "processing", language: "German", difficulty_level: "A1", word_count: 6,
    completed_sentences: 0, total_sentences: 3, estimated_time_minutes: 1, enrichment_stage: "translating" };
  const sentences = ["Hallo Welt.", "Bitte warten.", "Guten Tag."].map((text, index) => ({ index, text, translation: index === 0 ? "Hello world." : "", translation_hints: [] }));
  await page.route("**/api/texts/titles", route => route.fulfill({ json: { titles: [title] } }));
  await page.route("**/api/texts/995", route => route.fulfill({ json: { data: { ...title, id: 995, original_paragraphs: [{ index: 0, sentences }], practice_sentences: [], top_words: [] } } }));
  await page.goto("/");
  await expect(page.getByText(/TRANSLATING \(1\/3\)/)).toBeVisible();
  await expect(page.getByText("0% COMPLETED", { exact: true }).first()).toBeVisible();
  sentences[1].translation = "Please wait.";
  await expect(page.getByText(/TRANSLATING \(2\/3\)/)).toBeVisible({ timeout: 6000 });
  title.enrichment_stage = "waiting_for_capacity";
  await expect(page.getByText(/WAITING FOR AI CAPACITY \(2\/3\)/)).toBeVisible({ timeout: 6000 });
  await expect(page.getByText("0% COMPLETED", { exact: true }).first()).toBeVisible();
});
