import { test, expect } from "@playwright/test";

test("dictionary repair updates hover definitions and preserves an in-progress answer", async ({ page }) => {
  const story = { id: 992, title: "Synthetic vocabulary", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Bitte warten.", translation: "Please wait.", translation_hints: [{ words: ["Bitte"], hint: "please" }, { words: ["warten"], hint: "wait" }] }] }],
    practice_sentences: [], top_words: [{ word: "Bitte", count: 2, language_count: 4, translation: "" }] };
  await page.route("**/api/texts/992", route => route.fulfill({ json: { data: story } }));
  let attempts = 0;
  await page.route("**/api/texts/992/dictionary/repair", async route => {
    expect(route.request().method()).toBe("POST");
    attempts += 1;
    if (attempts === 1) {
      await route.fulfill({ status: 503, json: { detail: "Temporary dictionary failure" } });
    } else {
      story.top_words[0].translation = "[Noun] request; plea";
      await route.fulfill({ json: { data: story } });
    }
  });
  const mutations: string[] = [];
  page.on("request", request => {
    if (request.method() !== "GET") mutations.push(request.url());
  });
  await page.goto("/practice/992");
  const input = page.locator("#typing-hidden-input");
  await input.focus();
  await page.keyboard.type("Bit");
  const repair = page.getByRole("button", { name: "Fetch missing definitions" });
  await repair.click();
  await expect(page.getByRole("status").filter({ hasText: "Temporary dictionary failure" })).toBeVisible();
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  await repair.click();
  await expect(page.getByRole("status").filter({ hasText: "Definitions are up to date" })).toBeVisible();
  await expect(repair).toHaveCount(0);
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  const chip = page.locator('[data-frequency-word="Bitte"]');
  await chip.hover();
  await expect(chip).toContainText("[Noun] request; plea");
  await expect(chip.getByLabel("2 occurrences in this text")).toBeVisible();
  await page.screenshot({ path: test.info().outputPath("typeandlearn-dictionary-repair.png"), fullPage: true });
  await page.reload();
  await expect(chip).toContainText("[Noun] request; plea");
  expect(mutations).toHaveLength(2);
  expect(mutations.every(url => url.endsWith("/dictionary/repair"))).toBeTruthy();
});
