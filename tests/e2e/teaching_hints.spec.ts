import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const cases = JSON.parse(readFileSync(resolve("tests/fixtures/teaching-hints.json"), "utf8"));
function hintsFor(example: any) {
  return example.draft.translation_hints.map((group: any) => {
    let offset = 0;
    const links = group.english_spans.filter((span: any) => {
      span.start = offset;
      offset += [...span.text].length;
      return span.word_indices.length;
    }).map((span: any) => ({ source_indices: span.word_indices, target_ranges: [[span.start, span.start + [...span.text].length]] }));
    const tokens = example.source.split(/\s+/).map((s: string) => s.replace(/^[.,;:!?]+|[.,;:!?]+$/g, ""));
    return { words: group.word_indices.map((i: number) => tokens[i]), source_indices: group.word_indices, hint: group.hint,
      available: !group.source_issue, reason: group.source_issue,
      alignment: { version: "hint-links-v1", offset_unit: "unicode_codepoint", mode: group.mode, links } };
  });
}
const checks = [
  { id: 0, prefix: "Einen schönen ", english: "good", source: ["guten"] },
  { id: 1, prefix: "Hier ist an ", english: "Marlin Holt", source: ["Marlin", "Holt"] },
  { id: 2, prefix: "Herzlich ", english: "a warm welcome", source: ["Herzlich", "willkommen"] },
  { id: 3, prefix: "Es ", english: "It's", source: ["Es", "ist"] },
  { id: 3, prefix: "Es ist Mittwoch, der 25. November und ich freue ", english: "I'm glad", source: ["ich", "freue", "mich,"] },
  { id: 3, prefix: "Es ist Mittwoch, der 25. November und ich freue mich, ", english: "that", source: ["dass"] },
  { id: 3, prefix: "Es ist Mittwoch, der 25. November und ich freue mich, dass ihr ", english: "you're listening", source: ["ihr", "zuhört."] },
];
for (const check of checks) {
  test(`reported sentence ${check.id + 1}: cursor after ${check.prefix} shows a complete teaching gloss`, async ({ page }) => {
    const example = cases[check.id];
    const story = { id: 984, title: "Teaching acceptance", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
      original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: example.source, translation: example.translation,
        hint_status: "ready", translation_hints: hintsFor(example) }] }], practice_sentences: [], top_words: [] };
    await page.route("**/api/texts/984", route => route.fulfill({ json: { data: story } }));
    await page.goto("/practice/984");
    await page.locator("#typing-hidden-input").focus();
    await page.keyboard.insertText(check.prefix);
    await page.keyboard.down("Alt");
    await expect(page.locator("[data-hint-source] mark")).toHaveText(check.source);
    await expect(page.locator("[data-hint-translation] mark")).toHaveText([check.english]);
    await page.keyboard.up("Alt");
  });
}

test("known raw Azure annotations offer semantic improvement even with existing structured links", async ({ page }) => {
  const example = cases[0];
  const sentence = { index: 0, text: example.source, translation: example.translation, hint_status: "ready", translation_hints: hintsFor(example),
    alignment_metadata: { mode: "aligned", derivation_version: "de-alignment-v3:recorded" } };
  await page.route("**/api/texts/984", route => route.fulfill({ json: { data: { id: 984, title: "Old raw links", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] } } }));
  let calls = 0;
  await page.route("**/api/texts/984/hints", async route => {
    expect(route.request().postDataJSON().retry).toBe(true);
    calls++;
    await route.fulfill({ json: { message: "Hints requested" } });
  });
  await page.goto("/practice/984");
  await page.getByRole("button", { name: "Improve learning hints" }).click();
  expect(calls).toBe(1);
});

test("unclear source wording is explained without a false hint or failed translation", async ({ page }) => {
  const sentence = { index: 0, text: "an Marlin Holt", translation: "Marlin Holt", hint_status: "partial", translation_hints: [
    { words: ["an"], source_indices: [0], hint: "", available: false, reason: "Stray preposition before a name; check the source." },
    { words: ["Marlin", "Holt"], source_indices: [1, 2], hint: "Marlin Holt" },
  ] };
  await page.route("**/api/texts/984", route => route.fulfill({ json: { data: { id: 984, title: "Unclear wording",
    source_import: { kind: "youtube", url: "https://www.youtube.com/watch?v=abcdefghijk", title: "Caption source", original_text: "an Marlin Holt", cues: [
      { start: 5.759, end: 8.07, text: "an Marlin Holt" }, { start: 8.08, end: 10, text: "an Marlin Holt" }] }, language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] } } }));
  await page.goto("/practice/984");
  await expect(page.getByText("Source wording needs review (an): Stray preposition before a name; check the source.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Listen at 0:05" })).toHaveAttribute("href", "https://www.youtube.com/watch?v=abcdefghijk&t=5");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(page.locator("#word-hint")).toContainText("an (no reliable hint)");
  await expect(page.locator("[data-hint-translation]")).toHaveCount(0);
  await page.keyboard.up("Alt");
});

test("unresolved learning hints show the hint warning and leave caption review for source issues", async ({ page }) => {
  const source = "Er geht heim.";
  const sentence = { index: 0, text: source, translation: "He goes home.", hint_status: "partial",
    translation_hints: [{ words: ["geht"], source_indices: [1], hint: "", available: false, review_kind: "hint",
      reason: "The proposed hint could not be verified after one revision." }] };
  await page.route("**/api/texts/984", route => route.fulfill({ json: { data: { id: 984, title: "Hint review",
    language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    source_import: { kind: "youtube", url: "https://www.youtube.com/watch?v=abcdefghijk", original_text: source,
      cues: [{ start: 5, end: 7, text: source }] },
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] } } }));
  await page.goto("/practice/984");
  await expect(page.getByText(/Learning hint needs review \(geht\)/)).toBeVisible();
  await expect(page.getByRole("link", { name: /Listen at/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Retry hints" })).toBeVisible();
});
