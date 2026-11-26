import { presentStructuredHint } from "./hintAlignment.ts";
import { segmentGraphemes } from "./unicode.ts";

export type HintAlignment = { version: "hint-links-v1"; offset_unit: "unicode_codepoint"; mode: "links" | "unit";
  links: { source_indices: number[]; target_ranges: [number, number][] }[] };
export interface HintGroup { words: string[]; hint: string; grammar_note?: string | null; source_indices?: number[] | null; available?: boolean; alignment?: HintAlignment | null }
export interface HintSpan { word: string; start: number; end: number; group: HintGroup | null; sourceIndex?: number }

export function hintWordKey(word: string): string {
  return word.normalize("NFC").replace(/[’‘ʼ＇]/gu, "'").replace(/[‐‑]/gu, "-")
    .replace(/^\p{P}+|\p{P}+$/gu, "");
}

/** Assign by occurrence so repeated words can have different contextual meanings. */
export function buildHintSpans(text: string, hints: HintGroup[]): HintSpan[] {
  const graphemes = segmentGraphemes(text);
  const spans: HintSpan[] = [];
  let i = 0;
  while (i < graphemes.length) {
    if (/\s/u.test(graphemes[i])) { i++; continue; }
    const start = i;
    while (i < graphemes.length && !/\s/u.test(graphemes[i])) i++;
    spans.push({ word: graphemes.slice(start, i).join(""), start, end: i, group: null });
  }
  const keys = spans.map(s => hintWordKey(s.word));
  const candidates = new Map<string, HintGroup[]>();
  const occurrences = spans.filter(span => /[\p{L}\p{N}]/u.test(hintWordKey(span.word)));
  occurrences.forEach((span, index) => { span.sourceIndex = index; });
  for (const group of hints) {
    const ids = group.source_indices;
    if (ids !== undefined && ids !== null) {
      if (ids.length === group.words.length && new Set(ids).size === ids.length && ids.every((id, n) =>
          Number.isInteger(id) && id >= 0 && id < occurrences.length && (n === 0 || id > ids[n - 1]) &&
          occurrences[id].group === null && hintWordKey(occurrences[id].word) === hintWordKey(group.words[n]))) {
        ids.forEach(id => { occurrences[id].group = group; });
      }
      continue; // Invalid explicit IDs cannot fall back to ambiguous spelling matches.
    }
    if (group.alignment) continue;
    for (const entry of group.words) {
      for (const word of entry.split(/\s+/u)) {
        const key = hintWordKey(word);
        if (!key) continue;
        const groups = candidates.get(key) ?? [];
        if (!groups.includes(group)) groups.push(group);
        candidates.set(key, groups);
        const index = spans.findIndex((s, n) => s.group === null && keys[n] === key);
        if (index >= 0) spans[index].group = group;
      }
    }
  }
  // Older saved hints sometimes listed a repeated word only once.
  for (let n = 0; n < spans.length; n++) {
    const groups = candidates.get(keys[n]);
    if (!spans[n].group && groups?.length === 1) spans[n].group = groups[0];
  }
  return spans;
}

export function hintAt(spans: HintSpan[], cursor: number): HintSpan | null {
  let current: HintSpan | null = null;
  for (const span of spans) {
    if (span.start > cursor) break;
    current = span;
  }
  return current;
}


export interface HintPart { text: string; highlighted: boolean }
export interface HintPresentation { source: HintPart[]; translation: HintPart[]; gap?: "source" | "target" | "invalid" }

/** Translation markers address words within this hint group, starting at one.
 * They are text, never HTML. Unmarked legacy translations describe the whole unit.
 */
export function presentHint(spans: HintSpan[], active: HintSpan): HintPresentation | null {
  const group = active.group;
  if (!group || group.available === false || !group.hint.trim()) return null;
  if (group.alignment) return presentStructuredHint(spans, active);
  const members = spans.filter(span => span.group === group);
  const activeIndex = members.indexOf(active) + 1;
  const marker = /\[(\d+(?:,\d+)*):([^\[\]]+)\]/gu;
  const validMarker = (ids: string) => ids.split(",").every(id => Number(id) >= 1 && Number(id) <= members.length);
  // Treat a leading source phrase as context only when it contains the group's
  // words in order. An equals sign in an English explanation is otherwise literal.
  const separator = / (?:=|—|–|→) /u.exec(group.hint);
  const split = separator?.index ?? -1;
  const prefix = split >= 0 ? group.hint.slice(0, split) : "";
  const prefixGroup = { ...group, source_indices: undefined, alignment: undefined };
  const prefixSpans = buildHintSpans(prefix, [prefixGroup]);
  const prefixMembers = prefixSpans.filter(span => span.group === prefixGroup);
  const hasSource = split >= 0 && prefixMembers.length === members.length && members.every((member, i) =>
    hintWordKey(prefixMembers[i].word) === hintWordKey(member.word));
  const translationText = hasSource ? group.hint.slice(split + (separator?.[0].length ?? 0)) : group.hint;
  const translation: HintPart[] = [];
  const highlightedIds = new Set<number>();
  let offset = 0;
  let hasAlignment = false;
  for (const match of translationText.matchAll(marker)) {
    if (!validMarker(match[1])) continue;
    hasAlignment = true;
    const ids = match[1].split(",").map(Number);
    const highlighted = ids.includes(activeIndex);
    if (highlighted) ids.forEach(id => highlightedIds.add(id));
    if (match.index > offset) translation.push({ text: translationText.slice(offset, match.index), highlighted: false });
    translation.push({ text: match[2], highlighted });
    offset = match.index + match[0].length;
  }
  if (offset < translationText.length) translation.push({ text: translationText.slice(offset), highlighted: false });
  if (!hasAlignment) {
    translation.forEach(part => { part.highlighted = true; });
    // A legacy grouped gloss has no per-word alignment; show it as one unit.
    members.forEach((_, index) => highlightedIds.add(index + 1));
  }
  highlightedIds.add(activeIndex);
  const source: HintPart[] = [];
  if (hasSource) {
    let position = 0;
    let memberIndex = 0;
    for (const span of prefixSpans) {
      const start = segmentGraphemes(prefix).slice(0, span.start).join("").length;
      if (start > position) source.push({ text: prefix.slice(position, start), highlighted: false });
      const id = span.group === prefixGroup ? ++memberIndex : 0;
      source.push({ text: span.word, highlighted: highlightedIds.has(id) });
      position = start + span.word.length;
    }
    if (position < prefix.length) source.push({ text: prefix.slice(position), highlighted: false });
  } else {
    members.forEach((member, index) => {
      if (index) {
        const previous = members[index - 1];
        source.push({ text: spans.indexOf(member) === spans.indexOf(previous) + 1 ? " " : " … ", highlighted: false });
      }
      source.push({ text: member.word, highlighted: highlightedIds.has(index + 1) });
    });
  }
  return { source, translation };
}
