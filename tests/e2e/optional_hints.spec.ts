import { test, expect } from "@playwright/test";

test("hints arrive without interrupting typing and are reused on revisit", async ({ page }) => {
  const sentence = { index: 0, text: "Sie ruft an.", translation: "She calls.", translation_hints: [] as { words: string[]; hint: string }[], hint_status: "missing" };
  const story = { id: 998, title: "Optional hints", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] };
  let calls = 0;
  await page.route("**/api/texts/998", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/998/hints", async route => {
    expect(route.request().postDataJSON()).toEqual({ target_type: "original", sentence_index: 0, retry: false });
    calls++;
    sentence.hint_status = "queued";
    await route.fulfill({ json: { message: "Hints requested" } });
  });
  await page.goto("/practice/998");
  await expect(page.getByText("Hints are preparing. You can keep practicing.")).toBeVisible();
  const typing = page.locator("#typing-hidden-input");
  await typing.focus();
  await page.keyboard.type("Sie ");
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(4);
  sentence.translation_hints = [{ words: ["Sie"], hint: "she" }, { words: ["ruft", "an"], hint: "calls" }];
  sentence.hint_status = "ready";
  await expect(page.getByText("Hints are preparing. You can keep practicing.")).not.toBeVisible({ timeout: 6000 });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(4);
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["ruft", "an."]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["calls"]);
  await page.keyboard.up("Alt");
  await page.reload();
  await expect(typing).toBeVisible();
  expect(calls).toBe(1);
});

test("failed hints have a separate retry that preserves the translation", async ({ page }) => {
  const sentence = { index: 0, text: "Sie ruft an.", translation: "She calls.", translation_hints: [], hint_status: "failed" };
  const story = { id: 997, title: "Retry hints", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] };
  let calls = 0;
  await page.route("**/api/texts/997", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/997/hints", async route => {
    expect(route.request().postDataJSON().retry).toBe(true);
    calls++;
    sentence.hint_status = "queued";
    await route.fulfill({ json: { message: "Hints requested" } });
  });
  await page.goto("/practice/997");
  await expect(page.getByText("Hints could not be generated. Your translation is saved.")).toBeVisible();
  expect(calls).toBe(0);
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Sie");
  await page.getByRole("button", { name: "Retry hints", exact: true }).click();
  await expect(page.getByText("Hints are preparing. You can keep practicing.")).toBeVisible();
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  expect(calls).toBe(1);
});

test("Azure occurrence links highlight the particle rather than an identical preposition", async ({ page }) => {
  const sentence = { index: 0, text: "Er ruft an der Tür an.", translation: "He calls at the door.", hint_status: "ready", translation_hints: [
    { words: ["Er"], hint: "he", source_indices: [0] },
    { words: ["ruft", "an"], hint: "calls", source_indices: [1, 5] },
    { words: ["an", "der", "Tür"], hint: "at the door", source_indices: [2, 3, 4] },
  ] };
  const story = { id: 994, title: "Exact occurrences", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] };
  await page.route("**/api/texts/994", route => route.fulfill({ json: { data: story } }));
  await page.goto("/practice/994");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Er ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["ruft", "an."]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["calls"]);
  await page.keyboard.up("Alt");
  await page.keyboard.type("ruft ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-source] mark")).toHaveText(["an", "der", "Tür"]);
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["at the door"]);
  await page.keyboard.up("Alt");
});


test("missing alignment keeps phrase hints and allows editing with an unavailable gap", async ({ page }) => {
  const sentence = { index: 0, text: "Sie ruft gleich an.", translation: "She calls.", hint_status: "partial", translation_hints: [
    { words: ["Sie"], hint: "she", source_indices: [0], available: true },
    { words: ["ruft", "an"], hint: "calls", source_indices: [1, 3], available: true },
    { words: ["gleich"], hint: "", source_indices: [2], available: false },
  ] };
  const story = { id: 993, title: "Partial hints", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] };
  await page.route("**/api/texts/993", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/993/annotations", async route => {
    const body = route.request().postDataJSON();
    expect(body.hints).toEqual(["she", "calls", null]);
    sentence.translation = body.translation;
    await route.fulfill({ json: { data: story } });
  });
  await page.goto("/practice/993");
  await expect(page.getByText("Some words have no reliable phrase hint. The full translation is still available.")).toBeVisible();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Sie ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["calls"]);
  await page.keyboard.up("Alt");
  await page.keyboard.type("ruft ");
  await page.keyboard.down("Alt");
  await expect(page.locator("#word-hint")).toContainText("gleich (no reliable hint)");
  await expect(page.locator("[data-hint-translation]")).toHaveCount(0);
  await page.keyboard.up("Alt");
  await page.getByRole("button", { name: "Edit translation & hints" }).click();
  await page.getByLabel("Sentence translation", { exact: true }).fill("She will call.");
  await page.getByRole("button", { name: "Save corrections", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Corrections saved" })).toBeVisible();
});

test("optional exercise failure stays separate from usable originals and can be retried", async ({ page }) => {
  const story = { id: 992, title: "Optional exercise failure", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    readiness: { source: "ready", translations: "ready", hints: "ready", exercises: { status: "failed", error: "Practice drills could not be generated." }, dictionary: { status: "ready" } },
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Hallo Welt.", translation: "Hello world.", hint_status: "ready", translation_hints: [{ words: ["Hallo"], hint: "hello" }, { words: ["Welt"], hint: "world" }] }] }], practice_sentences: [], top_words: [] };
  await page.route("**/api/texts/992", route => route.fulfill({ json: { data: story } }));
  let retries = 0;
  await page.route("**/api/texts/992/retry", route => {
    retries++;
    story.readiness.exercises = { status: "ready", error: "" };
    return route.fulfill({ json: { data: story } });
  });
  await page.goto("/practice/992");
  await expect(page.getByText("Original-text practice is available. Some optional work needs attention.")).toBeVisible();
  await expect(page.getByText("Practice drills could not be generated.")).toBeVisible();
  await expect(page.getByText("AI Enrichment Failed", { exact: true })).toHaveCount(0);
  const input = page.locator("#typing-hidden-input");
  await input.focus();
  await page.keyboard.type("Hallo ");
  await page.getByRole("button", { name: "Retry Exercises" }).click();
  await expect(page.getByRole("button", { name: "Retry Exercises" })).toHaveCount(0);
  expect(retries).toBe(1);
  await expect(input).toHaveValue("Hallo ");
});


test("incomplete hint retry keeps saved hints and typing progress", async ({ page }) => {
  const sentence = { index: 0, text: "Sie ruft an.", translation: "She calls.", hint_status: "partial", translation_hints: [
    { words: ["Sie"], hint: "she", available: true, source_indices: [0] },
    { words: ["ruft", "an"], hint: "", available: false, source_indices: [1, 2] },
  ] };
  const story = { id: 989, title: "Retry partial", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [sentence] }], practice_sentences: [], top_words: [] };
  let calls = 0;
  await page.route("**/api/texts/989", route => route.fulfill({ json: { data: story } }));
  await page.route("**/api/texts/989/hints", async route => {
    expect(route.request().postDataJSON().retry).toBe(true);
    calls++;
    sentence.hint_status = "queued";
    await route.fulfill({ json: { message: "queued" } });
  });
  await page.goto("/practice/989");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Sie");
  await page.getByRole("button", { name: "Retry hints", exact: true }).click();
  await expect(page.getByText("Refreshing hints. Saved hints remain available.")).toBeVisible();
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
  expect(calls).toBe(1);
});
