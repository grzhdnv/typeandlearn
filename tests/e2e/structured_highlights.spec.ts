import { test, expect } from "@playwright/test";

const link = (source_indices: number[], target_ranges: [number, number][]) => ({ source_indices, target_ranges });
const aligned = (links: ReturnType<typeof link>[]) => ({ version: "hint-links-v1", offset_unit: "unicode_codepoint", mode: "links", links });
const story = (text: string, hints: unknown[]) => ({ id: 986, title: "Linked practice", status: "processed", language: "German",
  enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
  original_paragraphs: [{ index: 0, sentences: [{ index: 0, text, translation: "A saved full translation.", translation_hints: hints, hint_status: "ready" }] }],
  practice_sentences: [], top_words: [] });

test("precise noun highlighting follows typing and survives saved-data reload", async ({ page }) => {
  const value = story("Der große Hund.", [{ words: ["Der", "große", "Hund"], hint: "The big dog", source_indices: [0, 1, 2],
    alignment: aligned([link([0], [[0, 3]]), link([1], [[4, 7]]), link([2], [[8, 11]])]) }]);
  await page.route("**/api/texts/986", route => route.fulfill({ json: { data: value } }));
  await page.goto("/practice/986");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Der ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["große"]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["big"]);
  await expect(page.locator("[data-hint-translation]")).toHaveText("The big dog");
  await page.keyboard.up("Alt");
  await page.keyboard.type("große ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["Hund."]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["dog"]);
  await page.keyboard.up("Alt");
  await page.reload();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["The"]);
  await page.keyboard.up("Alt");
});

test("identical preposition and separable particle highlight different English meanings", async ({ page }) => {
  const value = story("Er ruft an der Tür an.", [
    { words: ["Er"], hint: "He", source_indices: [0], alignment: aligned([link([0], [[0, 2]])]) },
    { words: ["ruft", "an"], hint: "calls", source_indices: [1, 5], alignment: aligned([link([1, 5], [[0, 5]])]) },
    { words: ["an", "der", "Tür"], hint: "at the door", source_indices: [2, 3, 4], alignment: aligned([link([2], [[0, 2]]), link([3], [[3, 6]]), link([4], [[7, 11]])]) },
  ]);
  await page.route("**/api/texts/986", route => route.fulfill({ json: { data: value } }));
  await page.goto("/practice/986");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Er ruft ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["an"]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["at"]);
  await page.keyboard.up("Alt");
  await page.keyboard.type("an der Tür ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["ruft", "an."]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["calls"]);
  await page.keyboard.up("Alt");
});

test("whole idioms retain their meaningful unit instead of invented per-word links", async ({ page }) => {
  const value = story("Er steht auf dem Schlauch.", [
    { words: ["Er"], hint: "He", source_indices: [0] },
    { words: ["steht", "auf", "dem", "Schlauch"], hint: "is stumped", source_indices: [1, 2, 3, 4],
      alignment: { ...aligned([]), mode: "unit" } },
  ]);
  await page.route("**/api/texts/986", route => route.fulfill({ json: { data: value } }));
  await page.goto("/practice/986");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Er steht ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["steht", "auf", "dem", "Schlauch."]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["is stumped"]);
  await page.keyboard.up("Alt");
});

test("missing source links keep the phrase visible without a false English highlight", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const value = story("es regnet", [{ words: ["es", "regnet"], hint: "rains", source_indices: [0, 1], alignment: aligned([link([1], [[0, 5]])]) }]);
  await page.route("**/api/texts/986", route => route.fulfill({ json: { data: value } }));
  await page.goto("/practice/986");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["es"]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveCount(0);
  await expect(page.locator("[data-hint-translation]")).toHaveText("rains");
  await expect(page.locator("[data-hint-gap]")).toContainText("No word-level link");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: test.info().outputPath("typeandlearn-linked-highlights-mobile.png"), fullPage: true });
  await page.keyboard.up("Alt");
});

test("astral and decomposed English text uses code-point links without splitting accents", async ({ page }) => {
  const value = story("Café", [{ words: ["Café"], hint: "😀 cafe\u0301", source_indices: [0], alignment: aligned([link([0], [[2, 7]])]) }]);
  await page.route("**/api/texts/986", route => route.fulfill({ json: { data: value } }));
  await page.goto("/practice/986");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-translation]")).toHaveText("😀 cafe\u0301");
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["cafe\u0301"]);
  await page.keyboard.up("Alt");
});
