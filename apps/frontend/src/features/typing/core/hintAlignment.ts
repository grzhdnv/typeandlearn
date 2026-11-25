import type { HintAlignment, HintPart, HintPresentation, HintSpan } from "./hints.ts";

type Cluster = { text: string; start: number; end: number };
const overlaps = (a: number[], b: number[]) => a[0] < b[1] && b[0] < a[1];

/** Keep original target spelling. Normalizing it would invalidate saved code-point offsets. */
function clusters(text: string): Cluster[] {
  const strings = typeof Intl !== "undefined" && "Segmenter" in Intl
    ? Array.from(new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(text), s => s.segment)
    : Array.from(text);
  let offset = 0;
  return strings.map(text => { const start = offset; offset += Array.from(text).length; return { text, start, end: offset }; });
}

function validAlignment(value: HintAlignment, ids: number[], length: number): boolean {
  if (!value || value.version !== "hint-links-v1" || value.offset_unit !== "unicode_codepoint" ||
      !["links", "unit"].includes(value.mode) || !Array.isArray(value.links) || (value.mode === "unit" && value.links.length)) return false;
  return value.links.every(link => Array.isArray(link.source_indices) && link.source_indices.length > 0 &&
    new Set(link.source_indices).size === link.source_indices.length && link.source_indices.every(id => Number.isInteger(id) && ids.includes(id)) &&
    Array.isArray(link.target_ranges) && link.target_ranges.length > 0 && link.target_ranges.every(range => Array.isArray(range) && range.length === 2 &&
      range.every(Number.isInteger) && range[0] >= 0 && range[0] < range[1] && range[1] <= length));
}

/** Structured links are authoritative. Missing/malformed links never acquire guessed alignment. */
export function presentStructuredHint(spans: HintSpan[], active: HintSpan): HintPresentation {
  const group = active.group!;
  const members = spans.filter(s => s.group === group);
  const source = (selected: Set<number>): HintPart[] => members.flatMap((member, index) => {
    const parts: HintPart[] = [];
    if (index) parts.push({ text: spans.indexOf(member) === spans.indexOf(members[index - 1]) + 1 ? " " : " … ", highlighted: false });
    parts.push({ text: member.word, highlighted: member.sourceIndex !== undefined && selected.has(member.sourceIndex) });
    return parts;
  });
  const activeId = active.sourceIndex;
  const ids = group.source_indices;
  const alignment = group.alignment!;
  if (activeId === undefined || !ids || ids.length !== members.length || !ids.every((id, i) => id === members[i].sourceIndex) ||
      !validAlignment(alignment, ids, Array.from(group.hint).length)) {
    return { source: source(new Set(activeId === undefined ? [] : [activeId])), translation: [{ text: group.hint, highlighted: false }], gap: "invalid" };
  }
  if (alignment.mode === "unit") {
    return { source: source(new Set(ids)), translation: [{ text: group.hint, highlighted: true }] };
  }
  const textClusters = clusters(group.hint);
  // Expand a range touching part of a grapheme to that whole grapheme. Never split accents or emoji joins.
  const links = alignment.links.map(link => ({ ids: link.source_indices, ranges: link.target_ranges.map(([a, b]) => {
    const touched = textClusters.filter(c => overlaps([c.start, c.end], [a, b]));
    return touched.length ? [touched[0].start, touched[touched.length - 1].end] : [a, b];
  }) }));
  const selected = new Set(links.filter(link => link.ids.includes(activeId)));
  // Shared source IDs or English spans form a many-to-many translation unit.
  let changed = true;
  while (changed) {
    changed = false;
    for (const link of links) {
      if (!selected.has(link) && [...selected].some(current => current.ids.some(id => link.ids.includes(id)) ||
          current.ranges.some(a => link.ranges.some(b => overlaps(a, b))))) {
        selected.add(link); changed = true;
      }
    }
  }
  const selectedIds = new Set([...selected].flatMap(link => link.ids));
  selectedIds.add(activeId);
  const ranges = [...selected].flatMap(link => link.ranges);
  const translation: HintPart[] = [];
  for (const cluster of textClusters) {
    const highlighted = ranges.some(range => overlaps([cluster.start, cluster.end], range));
    const previous = translation[translation.length - 1];
    if (previous && previous.highlighted === highlighted) previous.text += cluster.text;
    else translation.push({ text: cluster.text, highlighted });
  }
  const missingTarget = textClusters.some(c => /[\p{L}\p{N}]/u.test(c.text) && !links.some(link => link.ranges.some(range => overlaps([c.start, c.end], range))));
  return { source: source(selectedIds), translation,
    ...(!selected.size ? { gap: "source" as const } : missingTarget ? { gap: "target" as const } : {}) };
}
