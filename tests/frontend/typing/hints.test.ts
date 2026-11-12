import test from "node:test";
import assert from "node:assert/strict";
import { buildHintSpans, hintAt, hintWordKey, presentHint } from "../../../apps/frontend/src/features/typing/core/hints.ts";

test("hints match inverted punctuation, quotation marks, NFC and apostrophe variants", () => {
  const group = { words: ["Dónde", "l'ora", "été"], hint: "meaning" };
  const spans = buildHintSpans("¿Dónde «l’ora» e\u0301té?", [group]);
  assert.ok(spans.every(s => s.group === group));
  assert.equal(hintWordKey("don’t"), "don't");
});

test("same-spelled occurrences retain different hints", () => {
  const groups = [{ words: ["Bank"], hint: "bench" }, { words: ["Bank"], hint: "bank" }];
  const spans = buildHintSpans("Bank, Bank.", groups);
  assert.equal(hintAt(spans, 0)?.group?.hint, "bench");
  assert.equal(hintAt(spans, 6)?.group?.hint, "bank");
  assert.notEqual(spans[0].group, spans[1].group);
});

test("noncontiguous verb hints and legacy phrase entries remain usable", () => {
  const verb = { words: ["stehe", "auf"], hint: "get up" };
  const spans = buildHintSpans("Ich stehe früh auf.", [verb]);
  assert.equal(spans[1].group, verb);
  assert.equal(spans[3].group, verb);
  const phrase = { words: ["de la"], hint: "of the" };
  assert.ok(buildHintSpans("de la", [phrase]).every(s => s.group === phrase));
});

test("cursor offsets use graphemes and old repeated-word hints can be reused", () => {
  const group = { words: ["été"], hint: "summer" };
  const spans = buildHintSpans("😊 e\u0301té été.", [group]);
  assert.equal(hintAt(spans, 2)?.word, "été");
  assert.equal(hintAt(spans, 6)?.group, group);
  assert.equal(hintAt([], 0), null);
});


const visible = (parts: { text: string }[]) => parts.map(part => part.text).join("");
const marked = (parts: { text: string; highlighted: boolean }[]) => parts.filter(part => part.highlighted).map(part => part.text);

test("contextual hints show the phrase once and align each cursor word across alternatives", () => {
  const group = { words: ["Sie", "ist", "es"], hint: "Sie ist es = [1:She] [2:is] [3:the one] / [3:It] [2:is] [1:she]" };
  const spans = buildHintSpans("Sie ist es,", [group]);
  const first = presentHint(spans, spans[0])!;
  assert.equal(visible(first.source), "Sie ist es");
  assert.equal(visible(first.translation), "She is the one / It is she");
  assert.deepEqual(marked(first.source), ["Sie"]);
  assert.deepEqual(marked(first.translation), ["She", "she"]);
  const last = presentHint(spans, spans[2])!;
  assert.deepEqual(marked(last.source), ["es"]);
  assert.deepEqual(marked(last.translation), ["the one", "It"]);
});

test("punctuation and alternatives stay intact while markers are hidden", () => {
  const group = { words: ["Siehe", "da"], hint: "Siehe, da = [1:See], [2:there] (or [1:Look], [2:there]; [1:behold], [2:there])" };
  const spans = buildHintSpans("Siehe, da!", [group]);
  const hint = presentHint(spans, spans[1])!;
  assert.equal(visible(hint.source), "Siehe, da");
  assert.equal(visible(hint.translation), "See, there (or Look, there; behold, there)");
  assert.deepEqual(marked(hint.source), ["da"]);
  assert.deepEqual(marked(hint.translation), ["there", "there", "there"]);
});

test("inseparable noncontiguous idioms highlight the entire translation unit", () => {
  const group = { words: ["stehe", "auf"], hint: "[1,2:get up]" };
  const spans = buildHintSpans("Ich stehe früh auf.", [group]);
  for (const index of [1, 3]) {
    const hint = presentHint(spans, spans[index])!;
    assert.equal(visible(hint.source), "stehe … auf.");
    assert.deepEqual(marked(hint.source), ["stehe", "auf."]);
    assert.deepEqual(marked(hint.translation), ["get up"]);
  }
});

test("legacy hints retain wording and grouped meanings without guessing alignment", () => {
  const group = { words: ["Sie", "ist", "es"], hint: "Sie ist es = She is the one / It is she" };
  const spans = buildHintSpans("Sie ist es.", [group]);
  const hint = presentHint(spans, spans[0])!;
  assert.equal(visible(hint.source), "Sie ist es");
  assert.deepEqual(marked(hint.source), ["Sie", "ist", "es"]);
  assert.equal(visible(hint.translation), "She is the one / It is she");
});

test("unrelated equals signs, invalid markers and HTML remain literal text", () => {
  const group = { words: ["Bank"], hint: "bench = seat [9:no] <img src=x>" };
  const spans = buildHintSpans("Bank Bank.", [group]);
  assert.equal(visible(presentHint(spans, spans[0])!.translation), group.hint);
  assert.equal(presentHint(buildHintSpans("Unknown", []), buildHintSpans("Unknown", [])[0]), null);
});


test("legacy source phrases separated by an em dash appear only once", () => {
  const group = { words: ["Wer", "ist", "diese"], hint: "Wer ist diese — [1:Who] [2:is] [3:she/this one] (feminine pronoun)" };
  const spans = buildHintSpans("Wer ist diese?", [group]);
  const hint = presentHint(spans, spans[0])!;
  assert.equal(visible(hint.source), "Wer ist diese");
  assert.equal(visible(hint.translation), "Who is she/this one (feminine pronoun)");
  assert.deepEqual(marked(hint.source), ["Wer"]);
  assert.deepEqual(marked(hint.translation), ["Who"]);
});


test("explicit occurrence IDs keep separable particles separate from identical prepositions", () => {
  const verb = { words: ["ruft", "an"], hint: "calls", source_indices: [1, 5] };
  const phrase = { words: ["an", "der", "Tür"], hint: "at the door", source_indices: [2, 3, 4] };
  const spans = buildHintSpans("Er ruft an der Tür an.", [verb, phrase]);
  assert.equal(spans[2].group, phrase);
  assert.equal(spans[5].group, verb);
  assert.deepEqual(marked(presentHint(spans, spans[1])!.source), ["ruft", "an."]);
});


test("an unavailable group gives no invented gloss while neighboring hints remain usable", () => {
  const groups = [
    { words: ["Sie"], hint: "she", source_indices: [0] },
    { words: ["ruft", "an"], hint: "calls", source_indices: [1, 3] },
    { words: ["gleich"], hint: "", source_indices: [2], available: false },
  ];
  const spans = buildHintSpans("Sie ruft gleich an.", groups);
  assert.equal(presentHint(spans, spans[2]), null);
  assert.equal(visible(presentHint(spans, spans[1])!.translation), "calls");
});
