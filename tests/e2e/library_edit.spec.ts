import { test, expect } from "@playwright/test";

test("offline intake, metadata save, reload, and deletion", async ({ page }) => {
  page.on("dialog", dialog => dialog.accept());
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Text language", { exact: true }).selectOption("French");
  await page.getByLabel("Source text", { exact: true }).fill("Le petit chat dort. Il rêve.");
  const [upload] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith("/api/texts") && response.request().method() === "POST"),
    page.getByRole("button", { name: "SUBMIT", exact: true }).click(),
  ]);
  expect(upload.ok()).toBe(true);
  const id = (await upload.json()).id;
  const card = page.locator(`.text-card-hover:has(a[href="/practice/${id}"])`);
  await expect(card).toBeVisible();
  await card.getByTitle("Edit metadata", { exact: true }).click();
  await card.getByPlaceholder("Title", { exact: true }).fill("French garden");
  await card.getByPlaceholder("Author", { exact: true }).fill("Test author");
  await card.getByPlaceholder("Category", { exact: true }).fill("Short story");
  await card.getByTitle("Done editing", { exact: true }).click();
  await expect(card.getByRole("heading", { name: "French garden" })).toBeVisible();
  await page.reload();
  await expect(card).toContainText("Test author");
  await expect(card).toContainText("Short story");
  await card.getByRole("link", { name: /Practice text/ }).click();
  await expect(page.locator("#typing-canvas")).toContainText("Le petit chat dort.");
  await expect(page.getByRole("region", { name: "Processing work" })).toContainText("Configuration needed");
  await page.goto("/");
  await card.getByTitle("Delete Text", { exact: true }).click();
  await expect(card).not.toBeVisible();
});

test("automatic detection without AI gives an actionable error and preserves the text", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Source text", { exact: true }).fill("Hallo Welt.");
  await page.getByRole("button", { name: "SUBMIT", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Choose German");
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue("Hallo Welt.");
  await expect(page.getByRole("button", { name: "SUBMIT", exact: true })).toBeEnabled();
});


test("saved source stays visible while preparation waits and practice appears on polling", async ({ page, request }) => {
  const source = "Le petit chat dort. Il rêve.";
  const upload = await request.post("http://127.0.0.1:18000/texts", { data: { text: source, language: "French" } });
  expect(upload.ok()).toBe(true);
  const { id } = await upload.json();
  let preparing = true;
  await page.route(`**/api/texts/${id}`, async route => {
    const response = await route.fetch();
    const payload = await response.json();
    if (preparing) {
      payload.data = { ...payload.data, status: "processing", enrichment_stage: "preprocessing", original_paragraphs: [], total_sentences: 0, source_text: source };
    }
    await route.fulfill({ response, json: payload });
  });
  await page.goto(`/practice/${id}`);
  await expect(page.getByText("Preparing text for practice...", { exact: true })).toBeVisible();
  await expect(page.getByText("You can start typing the original text now", { exact: false })).not.toBeVisible();
  await page.getByText("View saved source", { exact: true }).click();
  await expect(page.locator("details")).toContainText(source);
  preparing = false;
  await expect(page.locator("#typing-canvas")).toContainText("Le petit chat dort.");
  await expect(page.getByText("Preparing text for practice...", { exact: true })).not.toBeVisible();
});


test("legacy null badges stay hidden and optional metadata can be cleared", async ({ page, request }) => {
  const upload = await request.post("http://127.0.0.1:18000/texts", {
    data: { text: "Hallo Welt. Das ist ein Test.", language: "German", title: "Metadata regression" },
  });
  expect(upload.ok()).toBe(true);
  const { id } = await upload.json();
  await page.route("**/api/texts/titles", async route => {
    const response = await route.fetch();
    const payload = await response.json();
    payload.titles = payload.titles.map((text: { id: string }) =>
      String(text.id) === String(id) ? { ...text, author: " undefined ", category: "null" } : text);
    await route.fulfill({ response, json: payload });
  });
  await page.goto("/");
  const card = page.locator(`.text-card-hover:has(a[href="/practice/${id}"])`);
  await expect(card).toBeVisible();
  await expect(card.getByText("null", { exact: true })).not.toBeVisible();
  await expect(card.getByText(/By.*undefined/)).not.toBeVisible();
  await card.getByTitle("Edit metadata", { exact: true }).click();
  await expect(card.getByPlaceholder("Author", { exact: true })).toHaveValue("");
  await expect(card.getByPlaceholder("Category", { exact: true })).toHaveValue("");
  await page.unroute("**/api/texts/titles");
  await card.getByPlaceholder("Author", { exact: true }).fill("Anna Null");
  await card.getByPlaceholder("Category", { exact: true }).fill("Null hypothesis");
  await card.getByTitle("Done editing", { exact: true }).click();
  await page.reload();
  await expect(card).toContainText("Anna Null");
  await expect(card).toContainText("Null hypothesis");
  await card.getByTitle("Edit metadata", { exact: true }).click();
  await card.getByPlaceholder("Author", { exact: true }).fill("");
  await card.getByPlaceholder("Category", { exact: true }).fill("");
  await card.getByTitle("Done editing", { exact: true }).click();
  await page.reload();
  await expect(card).not.toContainText("Anna Null");
  await expect(card).not.toContainText("Null hypothesis");
  const saved = await request.get(`http://127.0.0.1:18000/texts/${id}`);
  const { data } = await saved.json();
  expect(data.author).toBeNull();
  expect(data.category).toBeNull();
});

for (const failure of [
  { name: "token allowance", message: "Practice drills could not be generated. The remaining daily AI token allowance cannot fit this request (used 45,566; reserved 0; request reserves up to 6,000; daily limit 50,000 tokens). Allowance resets at 2026-10-22 00:00 UTC. Retry after the reset. Your source, completed translations and previous drills are saved." },
  { name: "output validation", message: "Practice drills could not be generated. The AI response failed format or complete word-hint validation after a repair attempt. Retry enrichment. Your source, completed translations and previous drills are saved." },
]) {
  test(`${failure.name} errors are readable in library and practice on mobile`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    const text = {
      id: "777", title: "Synthetic enrichment error", status: "failed", language: "German", difficulty_level: "A1",
      enrichment_stage: "failed", error_message: failure.message, total_sentences: 1,
      original_paragraphs: [{ index: 0, sentences: [{ index: 0, text: "Hallo Welt.", translation: "Hello world.", translation_hints: [] }] }],
      practice_sentences: [], top_words: [],
    };
    await page.route("**/api/texts/titles", route => route.fulfill({ json: { titles: [text] } }));
    await page.route("**/api/texts/777", route => route.fulfill({ json: { data: text } }));
    await page.goto("/");
    await expect(page.getByText(failure.message, { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole("link", { name: /Practice text/ }).click();
    await expect(page.getByRole("alert")).toContainText(failure.message);
    await expect(page.getByText(failure.message, { exact: true })).toHaveCount(1);
    await expect(page.locator("#typing-canvas")).toContainText("Hallo Welt.");
    await expect(page.getByRole("button", { name: "Retry Enrichment", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}


test("provider capacity wait stays active while original practice remains usable", async ({ page, request }) => {
  const upload = await request.post("http://127.0.0.1:18000/texts", {
    data: { text: "Le petit chat dort.", language: "French", title: "Capacity wait" },
  });
  const { id } = await upload.json();
  await page.route(`**/api/texts/${id}`, async route => {
    const response = await route.fetch();
    const payload = await response.json();
    payload.data = { ...payload.data, status: "processing", enrichment_stage: "waiting_for_capacity", error_message: null };
    await route.fulfill({ response, json: payload });
  });
  await page.goto(`/practice/${id}`);
  await expect(page.getByText("Waiting for AI capacity; enrichment will resume automatically...", { exact: false })).toBeVisible();
  await expect(page.locator("#typing-canvas")).toContainText("Le petit chat dort.");
  await expect(page.getByRole("button", { name: /Retry enrichment/i })).not.toBeVisible();
});


test("new intake separates title and author from typing while retaining saved source", async ({ page, request }) => {
  const source = "Titel: Der Garten\nAutor: Anna Keller\n\nDer Hund schläft.";
  const upload = await request.post("http://127.0.0.1:18000/texts", { data: { text: source, language: "German" } });
  expect(upload.ok()).toBe(true);
  const { id } = await upload.json();
  await page.goto(`/practice/${id}`);
  await expect(page.locator("#typing-canvas")).toContainText("Der Hund schläft.");
  await expect(page.locator("#typing-canvas")).not.toContainText("Anna Keller");
  await expect(page.locator("#typing-canvas")).not.toContainText("Titel:");
  await expect(page.getByRole("heading", { name: "Der Garten", exact: true })).toBeVisible();
  await expect(page.getByText("By Anna Keller", { exact: false })).toBeVisible();
  const saved = await request.get(`http://127.0.0.1:18000/texts/${id}`);
  expect((await saved.json()).data.source_text).toBe(source);
});

test("new intake keeps semicolon clauses as separate practice sentences", async ({ page, request }) => {
  const source = "Der Hund schläft; die Katze wartet; ja.";
  const upload = await request.post("http://127.0.0.1:18000/texts", {
    data: { text: source, language: "German", title: "Semicolon practice" },
  });
  expect(upload.ok()).toBe(true);
  const { id } = await upload.json();
  await page.goto(`/practice/${id}`);
  await expect(page.locator("#typing-canvas")).toContainText("Der Hund schläft;");
  await expect(page.locator("#typing-canvas")).not.toContainText("die Katze wartet;");
  await expect.poll(async () => {
    const saved = (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data;
    return saved.original_paragraphs.flatMap((p: { sentences: Array<{ text: string }> }) => p.sentences.map(s => s.text));
  }).toEqual(["Der Hund schläft;", "die Katze wartet;", "ja."]);
  const saved = (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data;
  expect(saved.source_text).toBe(source);
});


test("changing prepared text language asks before resetting progress", async ({ page, request }) => {
  const upload = await request.post("http://127.0.0.1:18000/texts", { data: {
    text: "Le petit chat dort.", language: "German", title: "Language recovery",
  } });
  const { id } = await upload.json();
  await expect.poll(async () => (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data.total_sentences).toBe(1);
  await expect.poll(async () => {
    const data = (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data;
    return data.work.some((w: { state: string }) => ["pending", "leased"].includes(w.state));
  }).toBe(false);
  await request.post(`http://127.0.0.1:18000/texts/${id}/progress`, { data: { sentence_index: 0 } });
  await page.goto("/");
  const card = page.locator(`.text-card-hover:has(a[href="/practice/${id}"])`);
  const language = card.locator("select").first();
  page.once("dialog", dialog => dialog.dismiss());
  await language.selectOption("French");
  await expect(language).toHaveValue("German");
  const before = (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data;
  expect(before.completed_sentences).toBe(1);
  page.once("dialog", async dialog => {
    expect(dialog.message()).toContain("resets typing progress");
    await dialog.accept();
  });
  await language.selectOption("French");
  await expect(language).toHaveValue("French");
  await expect.poll(async () => (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data.completed_sentences).toBe(0);
  await request.delete(`http://127.0.0.1:18000/texts/${id}`);
});
