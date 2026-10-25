import test from "node:test";
import assert from "node:assert/strict";
import { requestMessages, responseText } from "../../../apps/frontend/src/features/logs/utils/messageFormatting.ts";

test("decodes real line breaks without altering literal backslashes or Unicode", () => {
  const messages = requestMessages(JSON.stringify({ messages: [
    { role: "system", content: "First rule.\nSecond rule." },
    { role: "user", content: JSON.stringify({ sentence: "Chloë\nété", path: String.raw`C:\new\test`, literal: String.raw`\n` }) },
  ] }));
  assert.equal(messages[0].text, "First rule.\nSecond rule.");
  assert.ok(messages[1].text.includes("Chloë\n  été"));
  assert.ok(messages[1].text.includes(String.raw`C:\new\test`));
  assert.ok(messages[1].text.includes(String.raw`literal: \n`));
});

test("shows native and tool-call responses and preserves raw error bodies", () => {
  for (const message of [
    { content: JSON.stringify({ translation: "The dog runs." }) },
    { content: null, tool_calls: [{ function: { name: "result", arguments: JSON.stringify({ translation: "The dog runs." }) } }] },
  ]) assert.ok(responseText(JSON.stringify({ choices: [{ message }] })).includes("translation: The dog runs."));
  assert.equal(responseText(null), "No response received.");
  assert.equal(responseText("not JSON"), "not JSON");
  assert.deepEqual(requestMessages("legacy prompt"), [{ role: "request", text: "legacy prompt" }]);
  assert.ok(responseText(JSON.stringify({ error: { message: "Quota unavailable" } })).includes("Quota unavailable"));
});
