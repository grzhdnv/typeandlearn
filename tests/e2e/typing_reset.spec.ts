import { test, expect } from "@playwright/test";

const inProgressStory = {
  id: 1,
  title: "Refetch Regression Story",
  status: "processing",
  language: "german",
  difficulty_level: "Unrated",
  word_count: 2,
  completed_sentences: 0,
  total_sentences: 1,
  estimated_time_minutes: 1,
  original_paragraphs: [
    {
      index: 0,
      sentences: [
        {
          index: 0,
          text: "Hallo Welt.",
          translation: "Hello World.",
          translation_hints: [],
        },
      ],
    },
  ],
  practice_sentences: [],
  top_words: [],
  enrichment_stage: "translating",
};

test.describe("Typing engine resilience", () => {
  test("typed progress survives background story refetches", async ({ page }) => {
    let storyFetches = 0;
    await page.route(/\/api\/texts\/1$/, async (route) => {
      storyFetches += 1;
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({ message: "ok", data: inProgressStory }),
      });
    });

    await page.goto("/practice/1");

    const canvas = page.locator("#typing-canvas");
    await expect(canvas).toContainText("Hallo Welt.");

    const hiddenInput = page.locator("#typing-hidden-input");
    await hiddenInput.focus();
    await page.keyboard.type("Hallo", { delay: 30 });
    await expect(canvas.locator("span.text-completed")).toHaveCount(5);

    // The page polls while enrichment is active; wait for a refetch to land.
    await expect.poll(() => storyFetches).toBeGreaterThan(1);
    await page.waitForTimeout(200);

    await expect(canvas.locator("span.text-completed")).toHaveCount(5);
  });
});

// Keep these flows deterministic: provider work is represented by story refetches.
async function openStory(page: import("@playwright/test").Page, sentences = ["Hallo Welt.", "Hallo Welt."], generated = ["Test."], topWords: { word: string; translation?: string; count: number; language_count: number }[] = []) {
  const story = {
    ...inProgressStory,
    status: "processed",
    top_words: topWords,
    enrichment_stage: "completed",
    total_sentences: sentences.length,
    original_paragraphs: [{ index: 0, sentences: sentences.map((text, index) => ({
      index, text, translation: "", translation_hints: [],
    })) }],
    practice_sentences: generated.map((sentence, index) => ({ index, sentence, translation: "", translation_hints: [] })),
  };
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: story } }));
  await page.route(/\/api\/analytics\/sessions$/, route => route.fulfill({ json: {} }));
  await page.route(/\/api\/texts\/1\/progress$/, route => route.fulfill({ json: { completed_sentences: 1 } }));
  await page.goto("/practice/1");
  await expect(page.locator("#typing-canvas")).toContainText(sentences[0]);
  await page.locator("#typing-hidden-input").focus();
}

test("keyboard navigation resets identical sentences", async ({ page }) => {
  await openStory(page);
  await page.keyboard.type("Hallo");
  await expect(page.locator("span.text-completed")).toHaveCount(5);
  const next = page.getByRole("button", { name: /^Next/ });
  await next.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(0);
  await page.keyboard.type("Hallo Welt.");
  await expect(page.locator("#results-modal")).toBeVisible();
});

test("resetting the first sentence clears typing and metrics", async ({ page }) => {
  await openStory(page);
  await page.keyboard.type("Hallo");
  await page.route(/\/api\/texts\/1\/reset$/, route => route.fulfill({ json: { completed_sentences: 0 } }));
  page.on("dialog", dialog => dialog.accept());
  await page.getByTitle("Reset Progress", { exact: true }).click();
  await expect(page.locator("span.text-completed")).toHaveCount(0);
  await expect(page.locator("#metric-wpm")).toHaveText("--");
  await expect(page.locator("#typing-hidden-input")).toBeFocused();
});

test("brackets in source text can be typed", async ({ page }) => {
  await openStory(page, ["[Hallo]"]);
  await page.keyboard.type("[Hallo]");
  await expect(page.locator("#results-modal")).toBeVisible();
  await expect(page.locator("#results-accuracy")).toHaveText("100%");
  await expect(page.getByText("Sentence 1 of 1", { exact: true })).toBeVisible();
});

test("generated drills do not mark original sentences completed", async ({ page }) => {
  let progressRequests = 0;
  await openStory(page);
  await page.route(/\/api\/texts\/1\/progress$/, route => {
    progressRequests += 1;
    return route.fulfill({ json: { completed_sentences: 1 } });
  });
  const generated = page.getByRole("button", { name: "Generated", exact: true });
  await generated.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#typing-canvas")).toContainText("Test.");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("Test.");
  await expect(page.locator("#results-modal")).toBeVisible();
  expect(progressRequests).toBe(0);
});


test("practice resumes incomplete texts and restarts fully completed texts", async ({ page }) => {
  for (const completed of [[], [0], [1], [0, 1]]) {
    const startingIndex = completed.length < 2 && completed.includes(0) ? 1 : 0;
    const startingSentence = startingIndex === 0 ? "First." : "Second.";
    await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: {
      ...inProgressStory,
      status: "processed", enrichment_stage: "completed", total_sentences: 2,
      completed_sentences: completed.length, completed_sentence_indices: completed,
      original_paragraphs: [{ index: 0, sentences: [
        { index: 0, text: "First.", translation: "", translation_hints: [] },
        { index: 1, text: "Second.", translation: "", translation_hints: [] },
      ] }],
    } } }));
    await page.goto("/practice/1");
    await expect(page.locator("#typing-canvas")).toContainText(startingSentence);
    await expect(page.getByText(`Sentence ${startingIndex + 1} of 2`, { exact: true })).toBeVisible();
    await page.locator("#typing-hidden-input").focus();
    await page.keyboard.press(startingIndex === 0 ? "]" : "[");
    await expect(page.locator("#typing-canvas")).toContainText(startingIndex === 0 ? "Second." : "First.");
    await page.reload();
    await expect(page.locator("#typing-canvas")).toContainText(startingSentence);
    await expect(page.getByText(`Sentence ${startingIndex + 1} of 2`, { exact: true })).toBeVisible();
  }
});

test("backend failures leave a usable error page", async ({ page }) => {
  await page.route(/\/api\/texts\/titles$/, route => route.fulfill({ status: 503, json: { detail: "Backend unavailable" } }));
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Unable to load this page" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await expect(page.getByRole("navigation")).toBeVisible();
});


test("practice controls fit a phone viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openStory(page);
  await expect(page.getByRole("button", { name: /^Next/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});


test("results respect button activation and finish the final sentence", async ({ page }) => {
  await openStory(page, ["Hi."]);
  await page.keyboard.type("Hi.");
  await expect(page.locator("#btn-results-review")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator("#btn-results-next")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.locator("#btn-results-review")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#results-modal")).not.toBeVisible();
  await expect(page).toHaveURL(/\/practice\/1$/);
  await page.locator("#typing-hidden-input").press("Escape");
  await page.keyboard.type("Hi.");
  await expect(page.locator("#results-modal")).toBeVisible();
  await page.locator("#btn-results-next").click();
  await expect(page).toHaveURL("/");
});


test("completed sentences wait for Enter and save each result once", async ({ page }) => {
  await openStory(page);
  const sessions: { sentence_index: number; accuracy: number }[] = [];
  const progress: number[] = [];
  await page.route(/\/api\/analytics\/sessions$/, route => {
    sessions.push(route.request().postDataJSON());
    return route.fulfill({ json: {} });
  });
  await page.route(/\/api\/texts\/1\/progress$/, route => {
    progress.push(route.request().postDataJSON().sentence_index);
    return route.fulfill({ json: { completed_sentences: progress.length } });
  });
  await page.keyboard.type("Hallo Welt.");
  await expect(page.getByText("Sentence 1 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("#sentence-review")).toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(11);
  await page.keyboard.type("ignored");
  await page.waitForTimeout(1500);
  await expect(page.getByText("Sentence 1 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(11);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("#results-modal")).not.toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(0);
  await expect(page.locator("#typing-hidden-input")).toBeFocused();
  await page.keyboard.type("Hallo Welt.");
  await expect(page.locator("#results-modal")).toBeVisible();
  await expect.poll(() => sessions.length).toBe(2);
  await expect.poll(() => progress.length).toBe(2);
  expect(sessions.map(session => session.sentence_index)).toEqual([0, 1]);
  expect(sessions.map(session => session.accuracy)).toEqual([100, 100]);
  expect(progress).toEqual([0, 1]);
});

test("bracket shortcuts navigate while typing without inserting errors", async ({ page }) => {
  await openStory(page, ["First.", "Second.", "Third."]);
  await page.keyboard.type("Fi");
  await page.keyboard.press("[");
  await expect(page.locator("span.text-completed")).toHaveCount(2);
  await page.keyboard.press("]");
  await expect(page.getByText("Sentence 2 of 3", { exact: true })).toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(0);
  await expect(page.locator("#typing-hidden-input")).toBeFocused();
  await page.keyboard.type("Se");
  await page.keyboard.press("[");
  await expect(page.getByText("Sentence 1 of 3", { exact: true })).toBeVisible();
  await expect(page.locator("span.text-error")).toHaveCount(0);
  await page.keyboard.down("]");
  await page.keyboard.down("]");
  await page.keyboard.up("]");
  await expect(page.getByText("Sentence 2 of 3", { exact: true })).toBeVisible();
  await page.keyboard.press("]");
  await page.keyboard.press("]");
  await expect(page.getByText("Sentence 3 of 3", { exact: true })).toBeVisible();
  await expect(page.locator("span.text-error")).toHaveCount(0);
});

test("generated sentences also wait for Enter after review", async ({ page }) => {
  await openStory(page, ["Original."], ["One.", "Two."]);
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.type("One.");
  await expect(page.locator("#sentence-review")).toBeVisible();
  await expect(page.locator("#typing-canvas")).toContainText("One.");
  await page.keyboard.press("Enter");
  await expect(page.locator("#typing-canvas")).toContainText("Two.");
  await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("#results-modal")).not.toBeVisible();
  await expect(page.locator("#typing-hidden-input")).toBeFocused();
  await page.keyboard.type("Two.");
  await expect(page.locator("#results-modal")).toBeVisible();
});


test("review allows bracket navigation and restarting without duplicate completion", async ({ page }) => {
  await openStory(page, ["One.", "Two."]);
  await page.keyboard.type("One.");
  await expect(page.locator("#sentence-review")).toBeVisible();
  await page.keyboard.press("Alt");
  await expect(page.locator("#sentence-review")).toBeVisible();
  await page.keyboard.press("]");
  await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
  await expect(page.locator("#sentence-review")).not.toBeVisible();
  await page.keyboard.press("[");
  await page.keyboard.type("One.");
  await expect(page.locator("#sentence-review")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#sentence-review")).not.toBeVisible();
  await expect(page.locator("span.text-completed")).toHaveCount(0);
  await page.keyboard.type("One.");
  await page.getByRole("button", { name: "Enter to continue", exact: true }).click();
  await expect(page.locator("#typing-canvas")).toContainText("Two.");
});


test("word hints handle Spanish punctuation and repeated meanings", async ({ page }) => {
  const story = {
    ...inProgressStory, status: "processed", enrichment_stage: "completed", language: "Spanish",
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "¿Dónde Bank Bank.", translation: "Test",
      translation_hints: [{ words: ["Dónde"], hint: "where" }, { words: ["Bank"], hint: "bench" }, { words: ["Bank"], hint: "bank" }] }] }],
  };
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: story } }));
  await page.goto("/practice/1");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(page.getByText("¿Dónde = where", { exact: true })).toBeVisible();
  await page.keyboard.up("Alt");
  await page.keyboard.insertText("¿Dónde ");
  await page.keyboard.down("Alt");
  await expect(page.getByText("Bank = bench", { exact: true })).toBeVisible();
  await page.keyboard.up("Alt");
  await page.keyboard.insertText("Bank ");
  await page.keyboard.down("Alt");
  await expect(page.getByText("Bank. = bank", { exact: true })).toBeVisible();
  await page.keyboard.up("Alt");
});

for (const example of [
  { language: "German", text: "Ich stehe früh auf.", prefix: "Ich ", words: ["stehe", "auf"], hint: "get up", active: "stehe" },
  { language: "French", text: "Si j’avais su.", prefix: "Si ", words: ["j'avais", "su"], hint: "I had known", active: "j’avais" },
  { language: "Italian", text: "Non vedo l’ora di partire.", prefix: "Non vedo ", words: ["Non", "vedo", "l'ora"], hint: "can't wait", active: "l’ora" },
  { language: "Spanish", text: "¿Dónde está la llave?", prefix: "", words: ["Dónde"], hint: "where", active: "¿Dónde" },
  { language: "English", text: "Don’t forget the key.", prefix: "", words: ["Don't"], hint: "do not", active: "Don’t" },
]) {
  test(`${example.language} contextual hints appear at the real typing cursor`, async ({ page }) => {
    const story = {
      ...inProgressStory, status: "processed", enrichment_stage: "completed", language: example.language,
      original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: example.text, translation: "Synthetic translation",
        translation_hints: [{ words: example.words, hint: example.hint }] }] }],
    };
    await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: story } }));
    await page.goto("/practice/1");
    await page.locator("#typing-hidden-input").focus();
    if (example.prefix) await page.keyboard.insertText(example.prefix);
    await page.keyboard.down("Alt");
    await expect(page.locator("#word-hint [data-hint-translation]")).toHaveText(example.hint);
    await expect(page.locator("#word-hint [data-hint-source]")).toContainText(example.active);
    await expect(page.locator('#typing-canvas span[style*="background-color"]')).not.toHaveCount(0);
    await page.keyboard.up("Alt");
  });
}

for (const sample of [
  { name: "German", text: "Äpfel süß.", characters: ["Ä ü", "ß"], instructions: ["Option+U, release both, then A / u", "Option+S"] },
  { name: "French", text: "Élève, cœur, Noël.", characters: ["É", "è", "ë", "œ"], instructions: ["Option+E, release both, then E", "Option+Q"] },
  { name: "Italian", text: "Città, perché, più.", characters: ["à ù", "é"], instructions: ["Option+` (grave accent), release both, then a / u", "Option+E, release both, then e"] },
]) {
  test(`${sample.name} character help uses the whole text and opens with the keyboard`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openStory(page, ["Hello.", sample.text]);
    const help = page.locator("#special-character-help");
    const summary = help.locator("summary");
    await expect(summary).toHaveText("How to type special characters");
    await expect(help.getByText("Mac · U.S./ABC keyboard", { exact: true })).not.toBeVisible();
    await summary.focus();
    await page.keyboard.press("Space");
    await expect(summary).toBeFocused();
    await expect(help.getByText("Mac · U.S./ABC keyboard", { exact: true })).toBeVisible();
    for (const chars of sample.characters) await expect(help.locator("dt").getByText(chars, { exact: true })).toBeVisible();
    for (const instruction of sample.instructions) await expect(help.locator("dd").getByText(instruction, { exact: true })).toBeVisible();
    const translationKeys = page.getByText(/for word hint,.*for full translation/);
    expect((await help.boundingBox())!.y).toBeGreaterThan((await translationKeys.boundingBox())!.y);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: test.info().outputPath("character-help-mobile.png"), fullPage: true });
    await page.keyboard.press("Enter");
    await expect(help.getByText("Mac · U.S./ABC keyboard", { exact: true })).not.toBeVisible();
    await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(0);
    await expect(page.locator("#metric-wpm")).toHaveText("--");
  });
}

test("special-character help switches between original text and generated drills", async ({ page }) => {
  await openStory(page, ["Hello.", "Äpfel."], ["L’été."]);
  const help = page.locator("#special-character-help");
  await help.locator("summary").click();
  await expect(help.locator("dt")).toHaveText("Ä");
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  await help.locator("summary").click();
  await expect(help.locator("dt")).toHaveText("é");
  await expect(help).not.toContainText("Option+U");
  await expect(help).toContainText("Option+E");
});

test("character help is absent for ASCII text and gives a fallback for other letters", async ({ page }) => {
  await openStory(page, ["Hello."], ["Łódź."]);
  await expect(page.locator("#special-character-help")).not.toBeAttached();
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  const help = page.locator("#special-character-help");
  await help.locator("summary").click();
  await expect(help).toContainText("Other letters in this text: Ł ź");
  await expect(help).toContainText("system keyboard settings");
});


test("frequency chips show text and language counts in their respective corners", async ({ page }) => {
  await openStory(page, ["Hallo Welt."], ["Test."], [
    { word: "Hund", translation: "dog", count: 7, language_count: 124 },
    { word: "Maße", translation: "measurements", count: 3, language_count: 12 },
  ]);
  const chip = page.locator('[data-frequency-word="Hund"]');
  await expect(chip.getByLabel("7 occurrences in this text", { exact: true })).toHaveText("7");
  await expect(chip.getByLabel("124 occurrences in your german library", { exact: true })).toHaveText("124");
  await expect(page.getByText("Top right: this text · Bottom right: your german library, including this text.")).toBeVisible();
  const word = (await chip.locator("[data-word-label]").boundingBox())!;
  const local = (await chip.getByTitle("Frequency in this text", { exact: true }).boundingBox())!;
  const account = (await chip.getByTitle("Frequency across your german texts, including this text", { exact: true }).boundingBox())!;
  expect(local.x).toBeGreaterThan(word.x + word.width);
  expect(account.x).toBeGreaterThan(word.x + word.width);
  expect(local.y + local.height).toBeLessThanOrEqual(account.y + 1);
  await chip.hover();
  await expect(chip.getByText("dog", { exact: true })).toHaveCSS("opacity", "1");
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  await expect(chip.getByTitle("Frequency in this text", { exact: true })).toHaveText("7");
  await expect(chip.getByTitle("Frequency across your german texts, including this text", { exact: true })).toHaveText("124");
  await page.screenshot({ path: test.info().outputPath("word-frequencies-desktop.png"), fullPage: true });
});

test("frequency chips accommodate large totals and long words on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await openStory(page, ["Hallo Welt."], ["Test."], [
    { word: "Hund", translation: "dog", count: 17, language_count: 1234567 },
    { word: "Donaudampfschifffahrtsgesellschaft", translation: "Danube steamship company", count: 1, language_count: 12345 },
    { word: "Maße", translation: "measurements", count: 3, language_count: 12 },
    { word: "Masse", translation: "mass", count: 2, language_count: 11 },
  ]);
  const chips = page.locator("[data-frequency-word]");
  await chips.first().scrollIntoViewIfNeeded();
  await expect(chips.first().getByTitle("Frequency across your german texts, including this text", { exact: true })).toHaveText("1,234,567");
  for (const chip of await chips.all()) {
    const label = (await chip.locator("[data-word-label]").boundingBox())!;
    const count = (await chip.getByTitle("Frequency in this text", { exact: true }).boundingBox())!;
    expect(count.x).toBeGreaterThanOrEqual(label.x + label.width);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: test.info().outputPath("word-frequencies-mobile.png"), fullPage: true });
});


test("aligned contextual hints follow the cursor, survive reload and fit a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const story = {
    ...inProgressStory, status: "processed", enrichment_stage: "completed", language: "German",
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Sie ist es, auf meine Bitte gekommen.", translation: "She is the one; she has come at my request.",
      translation_hints: [{ words: ["Sie", "ist", "es"], hint: "Sie ist es = [1:She] [2:is] [3:the one] / [3:It] [2:is] [1:she]" }] }] }],
  };
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: story } }));
  await page.goto("/practice/1");
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  const hint = page.locator("#word-hint");
  await expect(hint).toHaveText("Sie ist es = She is the one / It is she");
  await expect(hint.locator("[data-hint-source] mark")).toHaveText(["Sie"]);
  await expect(hint.locator("[data-hint-translation] mark")).toHaveText(["She", "she"]);
  await page.screenshot({ path: test.info().outputPath("typeandlearn-aligned-hints-phone.png"), fullPage: true });
  await page.keyboard.up("Alt");
  await page.keyboard.insertText("Sie ist ");
  await page.keyboard.down("Alt");
  await expect(hint.locator("[data-hint-source] mark")).toHaveText(["es"]);
  await expect(hint.locator("[data-hint-translation] mark")).toHaveText(["the one", "It"]);
  await page.keyboard.down("Meta");
  await expect(page.getByText("Translation → She is the one; she has come at my request.", { exact: true })).toBeVisible();
  await page.keyboard.up("Meta");
  await page.keyboard.up("Alt");
  await page.reload();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  await expect(hint).toHaveText("Sie ist es = She is the one / It is she");
  await expect(hint.locator("[data-hint-translation] mark")).toHaveText(["She", "she"]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.keyboard.up("Alt");
});


test("generated contextual hints align punctuation and alternative translations", async ({ page }) => {
  const story = { ...inProgressStory, status: "processed", enrichment_stage: "completed",
    practice_sentences: [{ index: 0, sentence: "Siehe, da wimmeln Blumen!", translation: "Look, flowers swarm there!",
      translation_hints: [{ words: ["Siehe", "da"], hint: "Siehe, da = [1:See], [2:there] (or [1:Look], [2:there]; [1:behold], [2:there])" }] }],
  };
  await page.route(/\/api\/texts\/1$/, route => route.fulfill({ json: { data: story } }));
  await page.goto("/practice/1");
  await page.getByRole("button", { name: "Generated", exact: true }).click();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.down("Alt");
  const hint = page.locator("#word-hint");
  await expect(hint).toHaveText("Siehe, da = See, there (or Look, there; behold, there)");
  await expect(hint.locator("[data-hint-source] mark")).toHaveText(["Siehe,"]);
  await expect(hint.locator("[data-hint-translation] mark")).toHaveText(["See", "Look", "behold"]);
  await page.keyboard.up("Alt");
  await page.keyboard.insertText("Siehe, ");
  await page.keyboard.down("Alt");
  await expect(hint.locator("[data-hint-source] mark")).toHaveText(["da"]);
  await expect(hint.locator("[data-hint-translation] mark")).toHaveText(["there", "there", "there"]);
  await page.keyboard.up("Alt");
});
