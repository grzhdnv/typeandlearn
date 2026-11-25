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


const links = (value: { source_indices: number[]; target_ranges: [number, number][] }[]) =>
  ({ version: "hint-links-v1" as const, offset_unit: "unicode_codepoint" as const, mode: "links" as const, links: value });

test("structured noun phrases highlight only the active source occurrence and English word", () => {
  const group = { words: ["Der", "große", "Hund"], hint: "The big dog", source_indices: [0, 1, 2],
    alignment: links([{ source_indices: [0], target_ranges: [[0, 3]] }, { source_indices: [1], target_ranges: [[4, 7]] }, { source_indices: [2], target_ranges: [[8, 11]] }]) };
  const spans = buildHintSpans("Der große Hund.", [group]);
  const presentation = presentHint(spans, spans[1])!;
  assert.deepEqual(marked(presentation.source), ["große"]);
  assert.deepEqual(marked(presentation.translation), ["big"]);
  assert.equal(visible(presentation.translation), group.hint);
  assert.equal(presentation.gap, undefined);
});

test("structured discontinuous alternatives and shared ranges form many-to-many units", () => {
  const group = { words: ["Sie", "ist", "es"], hint: "She is the one / It is she", source_indices: [0, 1, 2],
    alignment: links([{ source_indices: [0], target_ranges: [[0, 3], [23, 26]] }, { source_indices: [1], target_ranges: [[4, 6], [20, 22]] },
      { source_indices: [2], target_ranges: [[7, 14], [17, 19]] }]) };
  const spans = buildHintSpans("Sie ist es.", [group]);
  const presentation = presentHint(spans, spans[0])!;
  assert.deepEqual(marked(presentation.source), ["Sie"]);
  assert.deepEqual(marked(presentation.translation), ["She", "she"]);
  const shared = { words: ["tu", "ne", "pas"], hint: "you don't", source_indices: [0, 1, 2],
    alignment: links([{ source_indices: [0], target_ranges: [[0, 3]] }, { source_indices: [1], target_ranges: [[4, 9]] }, { source_indices: [2], target_ranges: [[4, 9]] }]) };
  const sharedSpans = buildHintSpans("tu ne pas", [shared]);
  assert.deepEqual(marked(presentHint(sharedSpans, sharedSpans[1])!.source), ["ne", "pas"]);
  assert.deepEqual(marked(presentHint(sharedSpans, sharedSpans[1])!.translation), ["don't"]);
});

test("repeated preposition and particle retain exact structured meanings", () => {
  const verb = { words: ["ruft", "an"], hint: "calls", source_indices: [1, 5], alignment: links([{ source_indices: [1, 5], target_ranges: [[0, 5]] }]) };
  const phrase = { words: ["an", "der", "Tür"], hint: "at the door", source_indices: [2, 3, 4], alignment: links([
    { source_indices: [2], target_ranges: [[0, 2]] }, { source_indices: [3], target_ranges: [[3, 6]] }, { source_indices: [4], target_ranges: [[7, 11]] }]) };
  const spans = buildHintSpans("Er ruft an der Tür an.", [verb, phrase]);
  assert.deepEqual(marked(presentHint(spans, spans[2])!.source), ["an"]);
  assert.deepEqual(marked(presentHint(spans, spans[2])!.translation), ["at"]);
  assert.deepEqual(marked(presentHint(spans, spans[5])!.source), ["ruft", "an."]);
});

test("whole idioms retain whole-unit highlighting and exact unmarked wording", () => {
  const group = { words: ["steht", "auf", "dem", "Schlauch"], hint: "is stumped", source_indices: [1, 2, 3, 4],
    alignment: { ...links([]), mode: "unit" as const } };
  const spans = buildHintSpans("Er steht auf dem Schlauch.", [group]);
  assert.deepEqual(marked(presentHint(spans, spans[2])!.source), ["steht", "auf", "dem", "Schlauch."]);
  assert.deepEqual(marked(presentHint(spans, spans[2])!.translation), ["is stumped"]);
});

test("explicit missing links show a phrase without inventing a highlighted equivalent", () => {
  const group = { words: ["es", "regnet"], hint: "rains", source_indices: [0, 1], alignment: links([{ source_indices: [1], target_ranges: [[0, 5]] }]) };
  const spans = buildHintSpans("es regnet", [group]);
  const missing = presentHint(spans, spans[0])!;
  assert.equal(missing.gap, "source");
  assert.deepEqual(marked(missing.source), ["es"]);
  assert.deepEqual(marked(missing.translation), []);
  assert.equal(visible(missing.translation), "rains");
  group.hint = "Well, rains";
  group.alignment = links([{ source_indices: [1], target_ranges: [[6, 11]] }]);
  assert.equal(presentHint(spans, spans[1])!.gap, "target");
});

test("code-point ranges handle astral characters and do not normalize or split combining accents", () => {
  const group = { words: ["Café"], hint: "😀 cafe\u0301", source_indices: [0], alignment: links([{ source_indices: [0], target_ranges: [[2, 7]] }]) };
  const spans = buildHintSpans("Café", [group]);
  assert.deepEqual(marked(presentHint(spans, spans[0])!.translation), ["cafe\u0301"]);
  assert.equal(visible(presentHint(spans, spans[0])!.translation), "😀 cafe\u0301");
  group.alignment = links([{ source_indices: [0], target_ranges: [[2, 6]] }]);
  assert.deepEqual(marked(presentHint(spans, spans[0])!.translation), ["cafe\u0301"]);
});

test("invalid explicit occurrence IDs do not fall back to same-spelled words", () => {
  const bad = { words: ["Bank"], hint: "bench", source_indices: [9], alignment: links([{ source_indices: [9], target_ranges: [[0, 5]] }]) };
  assert.ok(buildHintSpans("Bank Bank", [bad]).every(span => span.group === null));
});

test("malformed structured links fail closed while legacy markers remain usable", () => {
  const group = { words: ["Hund"], hint: "dog <img src=x>", source_indices: [0], alignment: links([{ source_indices: [0], target_ranges: [[0, 900]] }]) };
  const spans = buildHintSpans("Hund", [group]);
  const presentation = presentHint(spans, spans[0])!;
  assert.equal(presentation.gap, "invalid");
  assert.equal(visible(presentation.translation), group.hint);
  assert.deepEqual(marked(presentation.translation), []);
});


test("manual source prefixes keep legacy local markers alongside global occurrence IDs", () => {
  const group = { words: ["ruft", "an"], hint: "ruft an = [1,2:calls]", source_indices: [1, 5] };
  const spans = buildHintSpans("Er ruft an der Tür an.", [group]);
  const value = presentHint(spans, spans[1])!;
  assert.equal(visible(value.source), "ruft an");
  assert.equal(visible(value.translation), "calls");
  assert.deepEqual(marked(value.source), ["ruft", "an"]);
});
