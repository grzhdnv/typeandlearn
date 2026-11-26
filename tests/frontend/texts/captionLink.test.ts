import test from "node:test";
import assert from "node:assert/strict";
import { captionLink } from "../../../apps/frontend/src/features/practice/captionLink.ts";
import type { SourceImport } from "../../../apps/frontend/src/shared/types/contracts.ts";

const sentence = "Hier ist an Marlin Holt.";
const hint = { words: ["an"], source_indices: [2], hint: "", available: false };
const source: SourceImport = {
  kind: "youtube", url: "https://www.youtube.com/watch?v=abcdefghijk", title: "", author: "", language: "German",
  original_text: sentence, cues: [{ start: 5.759, end: 8.07, text: "Hier ist an" },
    { start: 8.08, end: 10.15, text: sentence }],
};

test("rolling caption frames resolve to the earliest matching context", () => {
  assert.equal(captionLink(source, sentence, hint)?.time, "0:05");
});

test("ambiguous, edited and non-video sources yield no playback link", () => {
  assert.equal(captionLink({ ...source, original_text: sentence + " " + sentence }, sentence, hint), undefined);
  assert.equal(captionLink({ ...source, cues: [...source.cues, { start: 50, end: 52, text: sentence }] }, sentence, hint), undefined);
  assert.equal(captionLink(source, "Hier stand ein Mann.", hint), undefined);
  assert.equal(captionLink({ ...source, kind: "article" }, sentence, hint), undefined);
});
