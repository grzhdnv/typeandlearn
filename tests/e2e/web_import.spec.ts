import { test, expect } from "@playwright/test";

const source = {
  url: "https://www.youtube.com/watch?v=abcdefghijk", kind: "youtube", title: "German news import", author: "SZ",
  language: "German", caption_type: "automatic", original_text: "Der Hund läuft.\n\nDie Sonne scheint.",
  cues: [{ start: 0, end: 2, text: "Der Hund läuft." }],
};

test("URL preview stays unsaved; edited import survives reload with source evidence", async ({ page, request }) => {
  await page.route("**/api/texts/import-preview", route => route.fulfill({ json: {
    text: source.original_text, source, warning: "Automatic captions may contain errors.",
  } }));
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Import from URL", { exact: true }).fill(source.url);
  await page.getByRole("button", { name: "FETCH PREVIEW", exact: true }).click();
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue(source.original_text);
  await expect(page.getByRole("status")).toContainText("Automatic captions");
  const titles = await (await request.get("http://127.0.0.1:18000/texts/titles")).json();
  expect(titles.titles.some((text: { title: string }) => text.title === source.title)).toBe(false);
  await page.getByLabel("Source text", { exact: true }).fill("Der kleine Hund läuft.\n\nDie Sonne scheint.");
  await page.getByLabel("Import title", { exact: true }).fill("Edited German news");
  const [upload] = await Promise.all([
    page.waitForResponse(response => response.url().endsWith("/api/texts") && response.request().method() === "POST"),
    page.getByRole("button", { name: "SUBMIT", exact: true }).click(),
  ]);
  expect(upload.ok()).toBe(true);
  const { id } = await upload.json();
  await page.goto(`/practice/${id}`);
  await expect(page.locator("#typing-canvas")).toContainText("Der kleine Hund läuft.");
  await expect(page.getByRole("link", { name: "Watch source video" })).toHaveAttribute("href", source.url);
  await page.reload();
  await expect(page.locator("#typing-canvas")).toContainText("Der kleine Hund läuft.");
  const data = (await (await request.get(`http://127.0.0.1:18000/texts/${id}`)).json()).data;
  expect(data.source_import).toEqual(source);
  expect(data.source_text).toBe("Der kleine Hund läuft.\n\nDie Sonne scheint.");
  expect(data.original_paragraphs).toHaveLength(2);
  await request.delete(`http://127.0.0.1:18000/texts/${id}`);
});

test("fetch error preserves draft and allows retry; article preview chooses its language", async ({ page }) => {
  let failed = true;
  await page.route("**/api/texts/import-preview", route => failed
    ? route.fulfill({ status: 400, json: { detail: "No captions found. Paste a transcript instead." } })
    : route.fulfill({ json: { text: "Le chat dort.", source: { ...source, kind: "article", url: "https://example.com/news", language: "French", original_text: "Le chat dort.", cues: [], caption_type: null }, warning: "Review extracted text." } }));
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Source text", { exact: true }).fill("Keep my draft.");
  await page.getByLabel("Import from URL", { exact: true }).fill(source.url);
  await page.getByRole("button", { name: "FETCH PREVIEW", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("No captions");
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue("Keep my draft.");
  failed = false;
  await page.getByRole("button", { name: "FETCH PREVIEW", exact: true }).click();
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue("Le chat dort.");
  await expect(page.getByLabel("Text language", { exact: true })).toHaveValue("French");
});


test("mobile preview fits and fetching prevents duplicate or premature submit", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/texts/import-preview", async route => {
    await gate;
    await route.fulfill({ json: { text: source.original_text, source, warning: "Automatic captions may contain errors." } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Source text", { exact: true }).fill("Old draft.");
  await page.getByLabel("Import from URL", { exact: true }).fill(source.url);
  await page.getByRole("button", { name: "FETCH PREVIEW", exact: true }).click();
  await expect(page.getByRole("button", { name: "FETCHING…", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "SUBMIT", exact: true })).toBeDisabled();
  release();
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue(source.original_text);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: test.info().outputPath("typeandlearn-import-phone.png"), fullPage: true });
});


test("a lost save response retries the same submission without creating another text", async ({ page, request }) => {
  let loseResponse = true;
  const ids: number[] = [];
  const keys: string[] = [];
  await page.route("**/api/texts", async route => {
    if (route.request().method() !== "POST") return route.continue();
    keys.push(route.request().postDataJSON().submission_id);
    const response = await route.fetch();
    ids.push((await response.json()).id);
    if (loseResponse) {
      loseResponse = false;
      await route.abort("failed");
    } else await route.fulfill({ response });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Add Text", exact: true }).click();
  await page.getByLabel("Text language", { exact: true }).selectOption("German");
  await page.getByLabel("Source text", { exact: true }).fill("Der Hund läuft.");
  await page.getByRole("button", { name: "SUBMIT", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Source text", { exact: true })).toHaveValue("Der Hund läuft.");
  await page.getByRole("button", { name: "SUBMIT", exact: true }).click();
  await expect(page.getByLabel("Source text", { exact: true })).toHaveCount(0);
  expect(ids).toHaveLength(2);
  expect(ids[0]).toBe(ids[1]);
  expect(keys[0]).toBeTruthy();
  expect(keys[0]).toBe(keys[1]);
  await request.delete(`http://127.0.0.1:18000/texts/${ids[0]}`);
});
