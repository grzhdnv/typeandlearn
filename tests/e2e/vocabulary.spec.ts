import { test, expect } from "@playwright/test";

test("account vocabulary and text vocabulary share real saved counts and source links", async ({ page, request }) => {
  const ids: number[] = [];
  const api = "http://127.0.0.1:18000";
  try {
    for (const [title, text, language] of [
      ["Vocabulary source one", "Der Papagei singt. Der Papagei fliegt.", "German"],
      ["Vocabulary source two", "Der Papagei schläft.", "German"],
      ["French vocabulary source", "Le chat dort.", "French"],
    ]) {
      const response = await request.post(`${api}/texts`, { data: { title, text, language } });
      expect(response.ok()).toBeTruthy();
      ids.push((await response.json()).id);
    }
    await expect.poll(async () => {
      const data = await (await request.get(`${api}/vocabulary?language=German&q=Papagei`)).json();
      return data.words[0]?.count;
    }, { timeout: 30000 }).toBe(3);
    await page.goto("/");
    await page.getByRole("link", { name: "Vocabulary", exact: true }).click();
    await page.getByLabel("Vocabulary language").selectOption("German");
    await page.getByLabel("Search vocabulary").fill("Papagei");
    const word = page.locator('[data-vocabulary-word="Papagei"]');
    await expect(word).toBeVisible();
    await expect(word.getByLabel("3 occurrences in your library", { exact: true })).toBeVisible();
    await word.getByRole("button", { name: "View Papagei" }).click();
    await expect(word.getByRole("link", { name: "Vocabulary source one" })).toHaveAttribute("href", `/practice/${ids[0]}`);
    await expect(word.getByRole("link", { name: "Vocabulary source two" })).toBeVisible();
    await page.getByLabel("Vocabulary source").selectOption(String(ids[0]));
    await expect(word.getByLabel("2 occurrences in this text", { exact: true })).toBeVisible();
    await expect(word.getByLabel("3 occurrences in your language library", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Vocabulary source")).toHaveValue(String(ids[0]));
    await expect(page.getByLabel("Search vocabulary")).toHaveValue("Papagei");
    await request.post(`${api}/texts/${ids[0]}/progress`, { data: { sentence_index: 0 } });
    await page.reload();
    await expect(word.getByLabel("2 occurrences in this text", { exact: true })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath("typeandlearn-vocabulary-desktop.png"), fullPage: true });
    await page.goto(`/practice/${ids[0]}`);
    await page.getByRole("link", { name: "View full text vocabulary" }).click();
    await expect(page.getByLabel("Vocabulary source")).toHaveValue(String(ids[0]));
    await page.getByRole("link", { name: "View all German vocabulary" }).click();
    await expect(page.getByLabel("Vocabulary source")).toHaveValue("");
    expect((await request.delete(`${api}/texts/${ids[1]}`)).ok()).toBeTruthy();
    await page.reload();
    await page.getByLabel("Search vocabulary").fill("Papagei");
    await expect(word.getByLabel("2 occurrences in your library", { exact: true })).toBeVisible();
    await word.getByRole("button", { name: "View Papagei" }).click();
    await expect(word.getByRole("link", { name: "Vocabulary source one" })).toBeVisible();
    await expect(word.getByRole("link", { name: "Vocabulary source two" })).toHaveCount(0);
    await page.getByLabel("Vocabulary language").selectOption("French");
    await expect(page.locator('[data-vocabulary-word="Papagei"]')).toHaveCount(0);
    await expect(page.getByLabel("Vocabulary source").locator("option").filter({ hasText: "Vocabulary source one" })).toHaveCount(0);
  } finally {
    for (const id of ids) await request.delete(`${api}/texts/${id}`);
  }
});

test("vocabulary pagination, explicit lookup, reload and mobile layout", async ({ page }) => {
  let definition: string | null = null;
  let calls = 0;
  const words = Array.from({ length: 61 }, (_, index) => ({ word: `mot${String(index).padStart(2, "0")}`, translation: null, count: 1, language_count: 1, text_count: 1 }));
  await page.route("**/api/vocabulary?*", route => {
    const query = new URL(route.request().url()).searchParams;
    expect(query.get("kind")).not.toBe("other");
    const offset = Number(query.get("offset") || "0");
    const filtered = words.filter(word => word.word.includes(query.get("q") || ""));
    return route.fulfill({ json: { language: "French", languages: ["French", "German"], text_id: null, texts: [{ id: 993, title: "Synthetic source", language: "French" }],
      words: filtered.slice(offset, offset + 50).map(word => ({ ...word, translation: word.word === "mot60" ? definition : null })), total: filtered.length, occurrences: filtered.length, offset, limit: 50 } });
  });
  await page.route("**/api/vocabulary/word?*", route => route.fulfill({ json: {
    word: "mot60", language: "French", translation: definition, sources: [{ text_id: 993, title: "Synthetic source", count: 1 }],
  } }));
  await page.route("**/api/vocabulary/lookup", route => {
    calls += 1;
    expect(route.request().postDataJSON()).toEqual({ language: "French", word: "mot60" });
    definition = "A saved dictionary entry.";
    return route.fulfill({ json: { word: "mot60", language: "French", translation: definition, sources: [{ text_id: 993, title: "Synthetic source", count: 1 }] } });
  });
  await page.goto("/vocabulary?language=French");
  await expect(page.locator("[data-vocabulary-word]")).toHaveCount(50);
  await page.getByRole("button", { name: "Next words" }).click();
  await expect(page.locator("[data-vocabulary-word]")).toHaveCount(11);
  await page.getByLabel("Search vocabulary").fill("mot60");
  await expect(page).not.toHaveURL(/offset=50/);
  await expect(page.locator("[data-vocabulary-word]")).toHaveCount(1);
  await page.getByRole("button", { name: "View mot60" }).click();
  const lookup = page.getByRole("button", { name: "Look up in Wiktionary" });
  await expect(lookup).toBeEnabled();
  expect(calls).toBe(0);
  await lookup.click();
  await expect(page.locator("[data-vocabulary-definition]")).toHaveText("A saved dictionary entry.");
  expect(calls).toBe(1);
  await page.reload();
  await expect(page.locator('[data-vocabulary-word="mot60"]')).toContainText("A saved dictionary entry.");
  await page.goto("/vocabulary?language=French&kind=other&q=mot60");
  await expect(page.getByLabel("Vocabulary word type")).toHaveValue("all");
  await expect(page.locator('[data-vocabulary-word="mot60"]')).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "View mot60" }).click();
  await expect(page.getByRole("link", { name: "Synthetic source" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Vocabulary", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
  await page.screenshot({ path: test.info().outputPath("typeandlearn-vocabulary-mobile.png"), fullPage: true });
});

test("learning a word is reversible across texts and preserves occurrence counts and practice", async ({ page, request }) => {
  test.setTimeout(60000);
  const api = "http://127.0.0.1:18000";
  const ids: number[] = [];
  try {
    for (const [title, text] of [
      ["Learning source one", "Der Tintenfisch schwimmt. Der Tintenfisch wartet."],
      ["Learning source two", "Ein Tintenfisch schläft."],
    ]) {
      const response = await request.post(`${api}/texts`, { data: { title, text, language: "German" } });
      expect(response.ok()).toBeTruthy();
      ids.push((await response.json()).id);
    }
    await expect.poll(async () => {
      const result = await (await request.get(`${api}/vocabulary?language=German&q=Tintenfisch`)).json();
      return result.words[0]?.count;
    }, { timeout: 30000 }).toBe(3);
    await expect.poll(async () => {
      const data = (await (await request.get(`${api}/texts/${ids[0]}`)).json()).data;
      return data.work.some((w: { state: string }) => ["pending", "leased", "retry_at"].includes(w.state));
    }, { timeout: 30000 }).toBe(false);
    const before = (await (await request.get(`${api}/texts/${ids[0]}`)).json()).data;
    await page.goto("/vocabulary?language=German&q=Tintenfisch");
    const word = page.locator('[data-vocabulary-word="Tintenfisch"]');
    await expect(word).toBeVisible();
    let saveAttempts = 0;
    await page.route("**/api/vocabulary/learned", async route => {
      saveAttempts += 1;
      if (saveAttempts === 1) await route.fulfill({ status: 503, json: { detail: "Temporary learning save failure" } });
      else await route.continue();
    });
    await word.getByRole("button", { name: "Mark learned: Tintenfisch", exact: true }).click();
    await expect(word.getByRole("alert")).toHaveText("Temporary learning save failure");
    await expect(word).toBeVisible();
    await word.getByRole("button", { name: "Mark learned: Tintenfisch", exact: true }).click();
    await expect(word).toHaveCount(0);
    await expect(page.getByRole("status").filter({ hasText: "Tintenfisch marked as learned" })).toBeVisible();
    const after = (await (await request.get(`${api}/texts/${ids[0]}`)).json()).data;
    expect(after.top_words.map((entry: { word: string }) => entry.word)).not.toContain("Tintenfisch");
    const { top_words: _beforeWords, ...beforeContent } = before;
    const { top_words: _afterWords, ...afterContent } = after;
    expect(afterContent).toEqual(beforeContent);
    await page.getByLabel("Vocabulary learning status").selectOption("learned");
    await expect(word.getByLabel("3 occurrences in your library", { exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Vocabulary learning status")).toHaveValue("learned");
    await expect(word).toBeVisible();
    await word.getByRole("button", { name: "View Tintenfisch" }).click();
    await expect(word.getByText("Forms in your texts", { exact: true })).toBeVisible();
    await expect(word.getByRole("link", { name: "Learning source two" })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath("typeandlearn-learned-desktop.png"), fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
    await page.screenshot({ path: test.info().outputPath("typeandlearn-learned-mobile.png"), fullPage: true });
    await word.getByRole("button", { name: "Learn again: Tintenfisch", exact: true }).click();
    await expect(word).toHaveCount(0);
    await page.getByLabel("Vocabulary learning status").selectOption("learning");
    await expect(word.getByLabel("3 occurrences in your library", { exact: true })).toBeVisible();
    const restored = (await (await request.get(`${api}/texts/${ids[0]}`)).json()).data;
    expect(restored.top_words.map((entry: { word: string }) => entry.word)).toContain("Tintenfisch");
    await page.getByLabel("Search vocabulary").fill("");
    await page.getByLabel("Vocabulary source").selectOption(String(ids[0]));
    await page.getByLabel("Vocabulary word type").selectOption("function");
    await expect(page.locator('[data-vocabulary-word="der"]')).toBeVisible();
    await expect(word).toHaveCount(0);
    await page.getByLabel("Vocabulary word type").selectOption("content");
    await expect(word).toBeVisible();
    await expect(page.locator('[data-vocabulary-word="der"]')).toHaveCount(0);
    // Offline intake retries must finish before vocabulary can be replaced.
    await expect(async () => {
      await page.getByRole("button", { name: "Refresh text vocabulary", exact: true }).click();
      await expect(page.getByRole("status").filter({ hasText: "Vocabulary refreshed" })).toBeVisible({ timeout: 1000 });
    }).toPass({ timeout: 20000, intervals: [1000, 2000] });
    expect((await (await request.get(`${api}/texts/${ids[0]}`)).json()).data.original_paragraphs).toEqual(before.original_paragraphs);
  } finally {
    for (const id of ids) await request.delete(`${api}/texts/${id}`);
  }
});

test("elided source forms show their adjective analysis and unresolved forms remain unclassified", async ({ page, request }) => {
  const api = "http://127.0.0.1:18000";
  const response = await request.post(`${api}/texts`, { data: { title: "Apostrophe regression", text: "Eine düst’re Wolke mir. Eine foo’bar Wolke.", language: "German" } });
  expect(response.ok()).toBeTruthy();
  const { id } = await response.json();
  try {
    await expect.poll(async () => {
      const result = await (await request.get(`${api}/vocabulary?language=German&text_id=${id}&kind=content`)).json();
      return result.words.some((word: { word: string }) => word.word === "düster");
    }, { timeout: 30000 }).toBeTruthy();
    await page.goto(`/vocabulary?language=German&text_id=${id}&kind=content`);
    const word = page.locator('[data-vocabulary-word="düster"]');
    await word.getByRole("button", { name: "View düster", exact: true }).click();
    const sourceForm = word.locator("li").filter({ hasText: "düst’re" });
    await expect(sourceForm).toContainText("düst’re ×1");
    await expect(sourceForm).toContainText("ADJ");
    await expect(sourceForm).toContainText("Analyzed as düstere");
    await expect(page.locator('[data-vocabulary-word="düst"]')).toHaveCount(0);
    await page.reload();
    await word.getByRole("button", { name: "View düster", exact: true }).click();
    await expect(sourceForm).toContainText("Analyzed as düstere");
    await page.screenshot({ path: test.info().outputPath("typeandlearn-elision-desktop.png"), fullPage: true });
    await page.getByLabel("Vocabulary word type").selectOption("unclassified");
    const unresolved = page.locator('[data-vocabulary-word="foo’bar"]');
    await expect(unresolved).toBeVisible();
    await unresolved.getByRole("button", { name: "View foo’bar", exact: true }).click();
    await expect(unresolved.locator("li").filter({ hasText: "foo’bar" })).toContainText("Unclassified");
    await expect(page.getByLabel("Vocabulary word type").locator('option[value="other"]')).toHaveCount(0);
    await page.getByLabel("Vocabulary word type").selectOption("content");
    await expect(unresolved).toHaveCount(0);
  } finally {
    await request.delete(`${api}/texts/${id}`);
  }
});
