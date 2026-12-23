import { test, expect } from "@playwright/test";

test("saved corrections survive reload without resetting typing or completion", async ({ page, request }) => {
  const response = await request.post("http://127.0.0.1:18000/texts", {
    data: { text: "Hallo Welt. Das ist ein Test.", language: "German", title: "Correction flow", difficulty_level: "A1" },
  });
  expect(response.ok()).toBeTruthy();
  const { id } = await response.json();
  try {
    await page.goto(`/practice/${id}`);
    const edit = page.getByRole("button", { name: "Edit translation & hints" });
    await expect(edit).toBeVisible({ timeout: 20000 });
    const typing = page.locator("#typing-hidden-input");
    await typing.focus();
    await page.keyboard.type("Hal");
    await edit.click();
    await page.getByLabel("Sentence translation", { exact: true }).fill("Hello, world!");
    await page.screenshot({ path: test.info().outputPath("typeandlearn-annotation-editor.png"), fullPage: true });
    await page.getByRole("button", { name: "Save corrections", exact: true }).click();
    await expect(page.getByRole("status").filter({ hasText: "Corrections saved" })).toBeVisible();
    await expect(page.locator("#typing-canvas span.text-completed")).toHaveCount(3);
    await page.reload();
    await edit.click();
    await expect(page.getByLabel("Sentence translation", { exact: true })).toHaveValue("Hello, world!");
    await page.getByRole("button", { name: "Cancel", exact: true }).click();
    await typing.focus();
    await page.keyboard.type("Hallo Welt.");
    await page.keyboard.press("Enter");
    await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
    await expect.poll(async () => (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data.completed_sentence_indices).toContain(0);
    await page.reload();
    await expect(page.getByText("Sentence 2 of 2", { exact: true })).toBeVisible();
  } finally {
    await request.delete(`http://127.0.0.1:18000/texts/${id}`);
  }
});

test("hint editor retains a failed draft and sends only annotation text", async ({ page }) => {
  const story = { id: 991, title: "Synthetic hints", language: "German", status: "processed", enrichment_stage: "completed", total_sentences: 1, completed_sentences: 0,
    original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Sie ruft an.", translation: "She calls.", translation_hints: [{ words: ["Sie"], hint: "she" }, { words: ["ruft", "an"], hint: "calls" }] }] }],
    practice_sentences: [], top_words: [] };
  await page.route("**/api/texts/991", route => route.fulfill({ json: { data: story } }));
  let attempts = 0;
  await page.route("**/api/texts/991/annotations", async route => {
    const body = route.request().postDataJSON();
    expect(body.source).toBe("Sie ruft an.");
    expect(body.expected_hints).toEqual(["she", "calls"]);
    expect(body.hints).toEqual(["she", "[1,2:calls by phone]"]);
    expect(body).not.toHaveProperty("words");
    attempts += 1;
    if (attempts === 1) await route.fulfill({ status: 503, json: { detail: "Temporary save failure" } });
    else {
      story.original_paragraphs[0].sentences[0].translation_hints[1].hint = "[1,2:calls by phone]";
      await route.fulfill({ json: { data: story } });
    }
  });
  await page.goto("/practice/991");
  await page.getByRole("button", { name: "Edit translation & hints" }).click();
  const hint = page.getByLabel("Hint 2: ruft an", { exact: true });
  await hint.fill("[1,2:calls by phone]");
  await page.getByRole("button", { name: "Save corrections" }).click();
  await expect(page.getByRole("alert")).toContainText("Temporary save failure");
  await expect(hint).toHaveValue("[1,2:calls by phone]");
  await page.getByRole("button", { name: "Save corrections" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Corrections saved" })).toBeVisible();
  await page.reload();
  await page.locator("#typing-hidden-input").focus();
  await page.keyboard.insertText("Sie ");
  await page.keyboard.down("Alt");
  await expect(page.locator("#word-hint [data-hint-source] mark")).toHaveText(["ruft", "an."]);
  await expect(page.locator("#word-hint [data-hint-translation] mark")).toHaveText(["calls by phone"]);
  await page.keyboard.up("Alt");
});
