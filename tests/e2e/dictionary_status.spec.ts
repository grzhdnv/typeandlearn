import { test, expect } from "@playwright/test";

test("a missing surname definition is a quiet vocabulary note rather than a failed import", async ({ page }) => {
  const story = { id: 985, title: "Complete article", status: "processed", enrichment_stage: "completed", language: "German",
    total_sentences: 1, completed_sentences: 0, work: [],
    readiness: { source: "ready", translations: "ready", hints: "ready", exercises: { status: "ready" },
      dictionary: { status: "partial", error: "No dictionary entry found for: Emde." } },
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Emde arbeitet hier.", translation: "Emde works here.",
      translation_hints: [{ words: ["Emde", "arbeitet", "hier"], hint: "Emde works here" }], hint_status: "ready" }] }],
    practice_sentences: [{ index: 0, sentence: "Sie arbeitet hier.", translation: "She works here.", translation_hints: [] }],
    top_words: [{ word: "Emde", count: 2, language_count: 2 }] };
  await page.route("**/api/texts/985", route => route.fulfill({ json: { data: story } }));
  await page.goto("/practice/985");
  await expect(page.locator("#typing-canvas")).toContainText("Emde arbeitet hier.");
  await expect(page.getByText("No dictionary entry found for: Emde.", { exact: true })).toBeVisible();
  await expect(page.getByText("Original-text practice is available. Some optional work needs attention.")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Processing work" })).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  await expect(page.locator("#typing-canvas")).toContainText("Sie arbeitet hier.");
});
