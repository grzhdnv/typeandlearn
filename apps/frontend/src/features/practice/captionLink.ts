import type { HintGroup, SourceImport } from "../../shared/types/contracts";
import { hintWordKey } from "../typing/core/hints.ts";

function words(text: string): string[] {
  return text.split(/\s+/u).map(word => hintWordKey(word).toLowerCase()).filter(word => /[\p{L}\p{N}]/u.test(word));
}

export function captionLink(source: SourceImport | null | undefined, sentence: string, hint: HintGroup) {
  const ids = hint.source_indices;
  if (source?.kind !== "youtube" || !ids?.length || ids.length !== hint.words.length) return;
  const tokens = words(sentence);
  if (!ids.every((id, i) => tokens[id] === hintWordKey(hint.words[i]).toLowerCase())) return;

  // Require a unique contextual phrase around the entire flagged group in the transcript.
  const transcript = " " + words(source.original_text).join(" ") + " ";
  const first = ids[0], last = ids[ids.length - 1];
  const width = Math.max(3, last - first + 1);
  const phrases: string[] = [];
  for (let start = Math.max(0, last - width + 1); start <= first && start + width <= tokens.length; start++) {
    const phrase = " " + tokens.slice(start, start + width).join(" ") + " ";
    if (transcript.includes(phrase) && transcript.indexOf(phrase) === transcript.lastIndexOf(phrase)) phrases.push(phrase);
  }
  if (!phrases.length) return;

  let seconds: number | undefined;
  let previousEnd = -Infinity;
  for (const cue of source.cues) {
    const line = " " + words(cue.text).join(" ") + " ";
    if (!phrases.some(phrase => line.includes(phrase))) continue;
    if (!Number.isFinite(cue.start) || cue.start < 0 || !Number.isFinite(cue.end) || cue.end < cue.start) return;
    // Rolling captions can repeat the same phrase across touching frames.
    if (seconds !== undefined && cue.start > previousEnd + 0.05) return;
    seconds ??= Math.floor(cue.start);
    previousEnd = Math.max(previousEnd, cue.end);
  }
  if (seconds === undefined) return;
  let url: URL;
  try { url = new URL(source.url); } catch { return; }
  if (url.origin !== "https://www.youtube.com" || url.pathname !== "/watch" || !url.searchParams.get("v")) return;
  url.searchParams.set("t", String(seconds));
  return { href: url.href, time: Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") };
}
