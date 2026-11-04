import { test, expect } from "@playwright/test";

async function openCompositionStory(page: import("@playwright/test").Page) {
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: {
    id: 1, title: "Synthetic composition", status: "processed", language: "french",
    difficulty_level: "A1", word_count: 1, completed_sentences: 0, total_sentences: 1,
    estimated_time_minutes: 1, enrichment_stage: "completed", top_words: [], practice_sentences: [],
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "éa.", translation: "", translation_hints: [] }] }],
  } } }));
  await page.route(/\/api\/analytics\/sessions$/, route => route.fulfill({ json: {} }));
  await page.route(/\/api\/texts\/1\/progress$/, route => route.fulfill({ json: {} }));
  await page.goto("/practice/1");
  await expect(page.locator("#typing-hidden-input")).toBeFocused();
}

test("IME backspace and shortcut keys stay owned by composition", async ({ page }) => {
  await openCompositionStory(page);
  const input = page.locator("#typing-hidden-input");
  await page.keyboard.insertText("é");
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await input.evaluate(element => element.dispatchEvent(new CompositionEvent("compositionstart", { data: "", bubbles: true })));
  for (const key of ["Backspace", "Enter", "]", "Escape"]) {
    const prevented = await input.evaluate((element, key) => {
      const event = new KeyboardEvent("keydown", { key, isComposing: true, bubbles: true, cancelable: true });
      element.dispatchEvent(event);
      return event.defaultPrevented;
    }, key);
    expect(prevented).toBe(false);
  }
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await input.evaluate(element => element.dispatchEvent(new CompositionEvent("compositionend", { data: "a", bubbles: true })));
  await page.keyboard.insertText(".");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
});

test("post-composition input commits exactly once", async ({ page }) => {
  await openCompositionStory(page);
  const input = page.locator("#typing-hidden-input");
  await input.evaluate(element => element.dispatchEvent(new CompositionEvent("compositionstart", { data: "", bubbles: true })));
  await input.evaluate(element => element.dispatchEvent(new CompositionEvent("compositionupdate", { data: "é", bubbles: true })));
  await input.evaluate(element => element.dispatchEvent(new CompositionEvent("compositionend", { data: "é", bubbles: true })));
  await input.evaluate(element => {
    const input = element as HTMLInputElement;
    input.value = "é";
    input.dispatchEvent(new InputEvent("input", { data: "é", inputType: "insertCompositionText", bubbles: true }));
  });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(0);
  await page.keyboard.insertText("a.");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
});

test("Chromium IME keeps provisional input out of metrics and commits once", async ({ page }) => {
  await openCompositionStory(page);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Input.imeSetComposition", { text: "e", selectionStart: 1, selectionEnd: 1 });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(0);
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(0);
  await expect(page.locator("#metric-wpm")).toHaveText("0");
  await cdp.send("Input.imeSetComposition", { text: "e\u0301", selectionStart: 2, selectionEnd: 2 });
  await cdp.send("Input.insertText", { text: "e\u0301" });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(0);
  await page.keyboard.insertText("a.");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
  await cdp.detach();
});

test("cancelled composition and legacy IME keydowns leave typed progress intact", async ({ page }) => {
  await openCompositionStory(page);
  const input = page.locator("#typing-hidden-input");
  await page.keyboard.insertText("é");
  await input.evaluate(element => {
    element.dispatchEvent(new CompositionEvent("compositionstart", { data: "", bubbles: true }));
    for (const key of ["Backspace", "Enter", "]", "Escape", "r"]) {
      // Some engines omit isComposing for keys that accept/cancel a composition.
      const event = new KeyboardEvent("keydown", { key, ctrlKey: key === "r", bubbles: true, cancelable: true });
      element.dispatchEvent(event);
      if (event.defaultPrevented) throw new Error(`Intercepted IME ${key}`);
    }
    element.dispatchEvent(new CompositionEvent("compositionend", { data: "", bubbles: true }));
    const legacy = new KeyboardEvent("keydown", { key: "Backspace", keyCode: 229, bubbles: true, cancelable: true });
    element.dispatchEvent(legacy);
    if (legacy.defaultPrevented) throw new Error("Intercepted legacy IME key");
  });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await page.keyboard.insertText("a.");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
});

test("same-turn final insertText echo is ignored without losing the next real input", async ({ page }) => {
  await openCompositionStory(page);
  await page.locator("#typing-hidden-input").evaluate(element => {
    const input = element as HTMLInputElement;
    input.dispatchEvent(new CompositionEvent("compositionstart", { data: "", bubbles: true }));
    input.value = "é";
    input.dispatchEvent(new CompositionEvent("compositionend", { data: "é", bubbles: true }));
    input.value = "é";
    input.dispatchEvent(new InputEvent("input", { data: "é", inputType: "insertText", bubbles: true }));
  });
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(0);
  // The same letter in a later event must count as a real (incorrect) keystroke.
  await page.keyboard.insertText("é");
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(1);
  await page.keyboard.press("Backspace");
  await page.keyboard.insertText("a.");
  await expect(page.locator("#results-accuracy")).toHaveText("75%");
});

test("accent-menu native replacement retains the base in the input and replaces it once", async ({ page }) => {
  await openCompositionStory(page);
  const input = page.locator("#typing-hidden-input");
  await page.keyboard.type("e");
  await expect(input).toHaveValue("e");
  // A native picker chooses a glyph by number, then replaces its selected base.
  await input.evaluate(element => {
    const input = element as HTMLTextAreaElement;
    input.setSelectionRange(0, 1);
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "1", bubbles: true }));
    input.dispatchEvent(new InputEvent("beforeinput", { inputType: "insertReplacementText", data: "é", bubbles: true }));
    input.setRangeText("é", 0, 1, "end");
    input.dispatchEvent(new InputEvent("input", { inputType: "insertReplacementText", data: "é", bubbles: true }));
    input.dispatchEvent(new KeyboardEvent("keyup", { key: "1", bubbles: true }));
  });
  await expect(input).toHaveValue("é");
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(1);
  await expect(page.locator("#typing-canvas span.text-error")).toHaveCount(0);
  await page.keyboard.insertText("a.");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
});

test("Chromium selection replacement after a prefix keeps native text and completion accurate", async ({ page }) => {
  await openCompositionStory(page);
  const input = page.locator("#typing-hidden-input");
  await page.keyboard.insertText("é");
  await page.keyboard.type("b");
  await input.evaluate(element => (element as HTMLTextAreaElement).setSelectionRange(1, 2));
  await page.keyboard.insertText("a");
  await expect(input).toHaveValue("éa");
  await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(2);
  await page.keyboard.insertText(".");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
});

test("an accent on the last target character does not complete on the provisional base", async ({ page }) => {
  let sessions = 0;
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: {
    id: 1, title: "Final accent", status: "processed", language: "German", total_sentences: 1,
    completed_sentences: 0, enrichment_stage: "completed", top_words: [], practice_sentences: [],
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "ü", translation: "", translation_hints: [] }] }],
  } } }));
  await page.route(/\/api\/analytics\/sessions$/, route => { sessions++; return route.fulfill({ json: {} }); });
  await page.route(/\/api\/texts\/1\/progress$/, route => route.fulfill({ json: {} }));
  await page.goto("/practice/1");
  const input = page.locator("#typing-hidden-input");
  await input.focus();
  await page.keyboard.type("u");
  await expect(page.locator("#results-modal")).not.toBeVisible();
  expect(sessions).toBe(0);
  await input.evaluate(element => (element as HTMLTextAreaElement).setSelectionRange(0, 1));
  await page.keyboard.insertText("ü");
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
  await expect.poll(() => sessions).toBe(1);
});
