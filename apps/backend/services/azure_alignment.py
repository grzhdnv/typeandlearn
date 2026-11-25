"""Deterministic German-to-English alignment and explicit review exceptions."""
import re
from collections import Counter
from schemas.texts import HintGroup
from services.hint_links import azure_hint_alignment
from services.hint_validation import source_tokens, word_key, normalize_hints

class TranslationNeedsReview(RuntimeError):
    """A recognized expression has a suspicious literal translation."""


def alignment_links(source: str, target: str, projection: str) -> list:
    links = []
    for part in projection.split():
        match = re.fullmatch(r"(\d+):(\d+)-(\d+):(\d+)", part)
        if not match:
            raise ValueError("Malformed Azure alignment projection")
        a, b, c, d = map(int, match.groups())
        if not (0 <= a <= b < len(source) and 0 <= c <= d < len(target)):
            raise ValueError("Azure alignment outside source or target")
        links.append((a, b + 1, c, d + 1))
    return links


def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def aligned_hints(packet: dict, target: str, projection: str) -> dict:
    links = alignment_links(packet["source"], target, projection)
    groups = [{**chunk, "target_ranges": sorted(set((c, d) for a, b, c, d in links
                if any(overlaps((a, b), span) for span in chunk["source_ranges"])))} for chunk in packet["chunks"]]
    # Merge source groups that share English characters: never duplicate a translated word.
    changed = True
    while changed:
        changed = False
        for i, left in enumerate(groups):
            for j in range(i + 1, len(groups)):
                right = groups[j]
                if any(overlaps(a, b) for a in left["target_ranges"] for b in right["target_ranges"]):
                    left["token_ids"] = sorted(left["token_ids"] + right["token_ids"])
                    left["source_ranges"] = sorted(left["source_ranges"] + right["source_ranges"])
                    left["target_ranges"] = sorted(set(left["target_ranges"] + right["target_ranges"]))
                    groups.pop(j)
                    changed = True
                    break
            if changed:
                break
    for group in groups:
        runs = []
        for a, b in group["target_ranges"]:
            if runs and (a <= runs[-1][1] or not any(c.isalnum() for c in target[runs[-1][1]:a])):
                runs[-1][1] = max(runs[-1][1], b)
            else:
                runs.append([a, b])
        group["target_ranges"] = runs
        group["hint"] = " … ".join(target[a:b] for a, b in runs) or None
        group["display"] = " … ".join(packet["source"][a:b] for a, b in merged_source_ranges(group["source_ranges"], packet["source"]))
    covered = {i for g in groups for a, b in g["target_ranges"] for i in range(a, b)}
    missing = [m.group() for m in re.finditer(r"\w+", target) if not all(i in covered for i in range(m.start(), m.end()))]
    return {"groups": groups, "unmapped_target_words": missing,
            "unaligned_source_groups": sum(g["hint"] is None for g in groups)}


def merged_source_ranges(spans, source):
    runs = []
    for a, b in sorted(spans):
        if runs and (a <= runs[-1][1] or source[runs[-1][1]:a].isspace()):
            runs[-1][1] = max(runs[-1][1], b)
        else:
            runs.append([a, b])
    return runs


def make_hints(packet: dict, target: str, projection: str) -> tuple[list[HintGroup], str]:
    """Broaden ambiguous/missing links into truthful larger groups."""
    words = source_tokens(packet["source"])
    source = packet["source"]
    if not words:
        raise ValueError("A sentence needs source words")
    lemmas = {t["lemma"].casefold() for t in packet["parse"]}
    # Small explicit exception list, never a claim of complete idiom detection.
    idiom = any(set(c["token_ids"]) >= {t["id"] for t in packet["parse"] if t["lemma"].casefold() in {"stehen", "schlauch"}}
                and "Schlauch" in c["text"] and "auf" in c["text"] for c in packet["chunks"]) if {"stehen", "schlauch"} <= lemmas else False
    if idiom:
        acceptable = re.search(r"\b(?:is|was|are|were|am) (?:stumped|confused|puzzled|at a loss)\b|\b(?:does not|doesn't|did not|didn't|do not|don't) (?:get it|understand)\b", target, re.I)
        if not acceptable:
            raise TranslationNeedsReview("The expression 'auf dem Schlauch stehen' needs translation review; a literal hose translation is not accepted.")
    aligned = aligned_hints(packet, target, projection)
    groups = aligned["groups"]
    uncovered_english = False
    # Cover unlinked English words by merging the adjacent owning groups. This assigns
    # the gap only to their combined phrase, never to an invented individual word link.
    for match in re.finditer(r"\w+", target):
        span = (match.start(), match.end())
        if any(a <= span[0] and span[1] <= b for g in groups for a, b in g["target_ranges"]):
            continue
        before = [(b, i) for i, g in enumerate(groups) for a, b in g["target_ranges"] if b <= span[0]]
        after = [(a, i) for i, g in enumerate(groups) for a, b in g["target_ranges"] if a >= span[1]]
        if not before or not after:
            uncovered_english = True
            continue
        left, right = max(before)[1], min(after)[1]
        ids = sorted({left, right})
        merged = {"source_ranges": sorted(s for i in ids for s in groups[i]["source_ranges"]),
                  "target_ranges": sorted(s for i in ids for s in groups[i]["target_ranges"]),
                  "token_ids": sorted(t for i in ids for t in groups[i]["token_ids"])}
        merged["target_ranges"].append([span[0], span[1]])
        groups = [g for i, g in enumerate(groups) if i not in ids] + [merged]
    # Convert spaCy token spans to the existing whitespace occurrence contract. A
    # contraction/hyphen split may touch several parse groups: merge those groups too.
    occurrences = [(m.start(), m.end()) for m in re.finditer(r"\S+", source) if word_key(m.group())]
    for g in groups:
        g["canonical_ids"] = {i for i, s in enumerate(occurrences) if any(overlaps(s, r) for r in g["source_ranges"])}
    changed = True
    while changed:
        changed = False
        for i, g in enumerate(groups):
            for j in range(i + 1, len(groups)):
                other = groups[j]
                if g["canonical_ids"] & other["canonical_ids"]:
                    g["canonical_ids"] |= other["canonical_ids"]
                    g["target_ranges"] += other["target_ranges"]
                    groups.pop(j)
                    changed = True
                    break
            if changed:
                break
    groups = [g for g in groups if g["canonical_ids"]]
    hints = []
    raw_links = alignment_links(source, target, projection)
    for group in sorted(groups, key=lambda g: min(g["canonical_ids"])):
        spans = []
        for a, b in sorted(group["target_ranges"]):
            if spans and not any(c.isalnum() for c in target[spans[-1][1]:a]):
                spans[-1][1] = max(spans[-1][1], b)
            elif spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        indices = sorted(group["canonical_ids"])
        alignment, kind = azure_hint_alignment(packet, target, raw_links, indices, spans)
        item = HintGroup(words=[words[i] for i in indices], hint=" … ".join(target[a:b] for a, b in spans),
                         kind=kind, available=bool(spans), source_indices=indices,
                         alignment=alignment if spans else None)
        item._source_indices = indices
        hints.append(item)
    if Counter(i for h in hints for i in h._source_indices or []) != Counter(range(len(words))):
        hints = [HintGroup(words=[word], hint="", available=False, source_indices=[i]) for i, word in enumerate(words)]
    mode = "unavailable" if all(not h.available for h in hints) else "partial" if uncovered_english or any(not h.available for h in hints) else "aligned"
    return normalize_hints(source, hints, require_group_reasons=False), mode
