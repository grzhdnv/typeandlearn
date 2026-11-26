import { test, expect } from "@playwright/test";

test("grammar notes follow the source unit without entering the English highlights", async ({ page }) => {
  const story={id:983,title:"Grammar notes",status:"processed",language:"German",total_sentences:1,completed_sentences:0,
    original_paragraphs:[{index:0,sentences:[{index:0,text:"Ich freue mich heute.",translation:"I'm glad today.",hint_status:"ready",translation_hints:[
      {words:["Ich","freue","mich"],source_indices:[0,1,2],hint:"I'm glad",grammar_note:"Reflexive verb: sich freuen.",alignment:{version:"hint-links-v1",offset_unit:"unicode_codepoint",mode:"unit",links:[]}},
      {words:["heute"],source_indices:[3],hint:"today"}]}]}],practice_sentences:[],top_words:[]};
  await page.route("**/api/texts/983",route=>route.fulfill({json:{data:story}}));
  await page.goto("/practice/983");
  await page.locator("#typing-hidden-input").focus();
  await expect(page.locator("[data-grammar-note]")).toHaveCount(0);
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-grammar-note]")).toHaveText("Reflexive verb: sich freuen.");
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["I'm glad"]);
  await expect(page.locator("[data-grammar-note] mark")).toHaveCount(0);
  await page.keyboard.up("Alt");
  await page.keyboard.insertText("Ich freue ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-grammar-note]")).toHaveText("Reflexive verb: sich freuen.");
  await page.keyboard.down("Meta");
  await expect(page.locator("[data-grammar-note]")).toHaveCount(0);
  await page.keyboard.up("Meta");await page.keyboard.up("Alt");
  await page.keyboard.insertText("mich ");
  await page.keyboard.down("Alt");
  await expect(page.locator("[data-hint-translation] mark")).toHaveText(["today"]);
  await expect(page.locator("[data-grammar-note]")).toHaveCount(0);
  await page.keyboard.up("Alt");
  await page.reload();
  await page.locator("#typing-hidden-input").focus();await page.keyboard.down("Alt");
  await expect(page.locator("[data-grammar-note]")).toHaveText("Reflexive verb: sich freuen.");
  await page.setViewportSize({width:390,height:844});
  await expect(page.locator("[data-grammar-note]")).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
});
