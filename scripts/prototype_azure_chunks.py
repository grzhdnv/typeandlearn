"""Isolated German chunk/translation experiment; never applies annotations to the app."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import httpx
from dotenv import load_dotenv
import spacy

ROOT = Path(__file__).resolve().parents[1]
RULE_VERSION = "de-chunks-pilot-v1"
CHARACTER_LIMIT = 2000
ITEM_LIMIT = 50
PARAMS = {"api-version": "3.0", "from": "de", "to": "en", "textType": "plain", "includeAlignment": "true"}


def save(path: Path, value) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def chunk_sentence(nlp, source: str) -> dict:
    """Fixed grammar rules over a pinned statistical parse; exact token partition."""
    if any(ord(c) > 0xFFFF for c in source):
        raise ValueError("Pilot accepts BMP text only; astral alignment offsets need a separate contract test")
    doc = nlp(source)
    words = [t for t in doc if not t.is_punct and not t.is_space]
    parent = {t.i: t.i for t in words}
    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    def merge(ids):
        ids = [i for i in ids if i in parent]
        if ids:
            head = min(root(i) for i in ids)
            for i in ids:
                parent[root(i)] = head
    noun_chunks = list(doc.noun_chunks)
    for phrase in noun_chunks:
        merge([t.i for t in phrase])
    # Bind prepositions to their noun objects, without swallowing whole subtrees.
    for token in words:
        if token.pos_ == "ADP" and token.dep_ != "svp":
            for phrase in noun_chunks:
                if phrase.root.head.i == token.i:
                    merge([token.i, *[t.i for t in phrase]])
        if token.dep_ in {"svp", "compound:prt"}:
            merge([token.i, token.head.i])
        if token.dep_ in {"aux", "aux:pass"} or (token.dep_ == "oc" and token.head.pos_ == "AUX"):
            merge([token.i, token.head.i])
    # Two explicit idiom entries for this bounded prototype; not a general idiom lexicon.
    for verb in words:
        idiom = {"stecken": ("in", "Krise"), "stehen": ("auf", "Schlauch")}.get(verb.lemma_)
        if idiom:
            prep, noun = idiom
            for phrase in noun_chunks:
                head = phrase.root.head
                if phrase.root.lemma_ == noun and head.lemma_ == prep and head.head.i == verb.i:
                    merge([verb.i, head.i, *[t.i for t in phrase]])
    groups = {}
    for token in words:
        groups.setdefault(root(token.i), []).append(token.i)
    chunks = []
    for ids in sorted(groups.values(), key=min):
        chunks.append({"token_ids": ids, "text": " ".join(doc[i].text for i in ids),
                       "display": " … ".join(" ".join(doc[i].text for i in run) for run in contiguous(ids)),
                       "source_ranges": [[doc[i].idx, doc[i].idx + len(doc[i])] for i in ids]})
    assert Counter(i for g in chunks for i in g["token_ids"]) == Counter(t.i for t in words)
    return {"source": source, "chunks": chunks,
            "parse": [{"id": t.i, "text": t.text, "lemma": t.lemma_, "pos": t.pos_, "dep": t.dep_, "head": t.head.i} for t in doc]}


def contiguous(ids):
    runs = []
    for i in ids:
        if not runs or i != runs[-1][-1] + 1:
            runs.append([])
        runs[-1].append(i)
    return runs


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


def prepare(cases: list[dict]) -> dict:
    nlp = spacy.load("de_core_news_sm", disable=["ner"])
    packets, items = [], []
    for case in cases:
        packet = {"id": case["id"], **chunk_sentence(nlp, case["source"])}
        packet["full_item"] = len(items)
        items.append({"Text": packet["source"]})
        for chunk in packet["chunks"]:
            chunk["item"] = len(items)
            items.append({"Text": chunk["text"]})
        packets.append(packet)
    characters = sum(len(t["Text"]) for t in items)
    if characters > CHARACTER_LIMIT or len(items) > ITEM_LIMIT:
        raise ValueError("Frozen pilot character/item bound exceeded")
    return {"rule_version": RULE_VERSION, "spacy_version": version("spacy"), "model": nlp.meta["name"],
            "model_version": nlp.meta["version"], "params": PARAMS, "cases": packets,
            "body": items, "source_characters": characters,
            "context_policy": "Chunks are independent. Full-sentence alignment is a separate contextual arm, not a context parameter.",
            "request_sha256": hashlib.sha256(json.dumps({"params": PARAMS, "body": items}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}


def analyse(packet: dict, response: list) -> list:
    if len(response) != len(packet["body"]):
        raise ValueError("Incomplete Azure response")
    results = []
    for case in packet["cases"]:
        full = response[case["full_item"]]["translations"][0]
        target = full["text"]
        direct = [{"source": chunk["display"], "token_ids": chunk["token_ids"],
                   "translation": response[chunk["item"]]["translations"][0]["text"]} for chunk in case["chunks"]]
        results.append({"id": case["id"], "source": case["source"], "translation": target,
                        "direct_chunks": direct, "aligned": aligned_hints(case, target, full.get("alignment", {}).get("proj", ""))})
    return results


async def run(args):
    packet = prepare(json.loads(args.cases.read_text()))
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = args.output / "request.json"
    if manifest.exists() and json.loads(manifest.read_text()) != packet:
        raise ValueError("Refusing to change a frozen request")
    save(manifest, packet)
    print(json.dumps({"cases": len(packet["cases"]), "items": len(packet["body"]), "characters": packet["source_characters"], "sha256": packet["request_sha256"]}), flush=True)
    if not args.live:
        return
    if (args.output / "result.json").exists():
        print("Using saved result; no request repeated", flush=True)
        return
    load_dotenv(ROOT / ".env")
    endpoint = os.environ.get("AZURE_TRANSLATOR_ENDPOINT", "https://api.cognitive.microsofttranslator.com").rstrip("/")
    url = urlsplit(endpoint)
    if url.scheme != "https" or not (url.hostname or "").endswith(".microsofttranslator.com") or url.username or url.password or url.query or url.fragment or url.port or url.path:
        raise ValueError("Unsupported Azure endpoint")
    headers = {"Ocp-Apim-Subscription-Key": os.environ["AZURE_TRANSLATOR_KEY"],
               "Ocp-Apim-Subscription-Region": os.environ["AZURE_TRANSLATOR_REGION"]}
    # Reserve before dispatch, never silently retry an uncertain/failed request.
    with (args.output / "reservation.json").open("x") as f:
        json.dump({"status": "reserved", "characters": packet["source_characters"], "request_sha256": packet["request_sha256"], "calls": 1}, f)
    start = time.monotonic()
    async with httpx.AsyncClient(timeout=45, follow_redirects=False, transport=httpx.AsyncHTTPTransport(retries=0)) as client:
        response = await client.post(endpoint + "/translate", params=PARAMS, headers=headers, json=packet["body"])
    usage = {"status_code": response.status_code, "seconds": round(time.monotonic() - start, 3), "calls": 1,
             "reserved_characters": packet["source_characters"], "metered_characters": response.headers.get("X-metered-usage")}
    save(args.output / "usage.json", usage)
    if response.status_code != 200:
        raise RuntimeError(f"Azure returned HTTP {response.status_code}; no automatic retry")
    raw = response.json()
    save(args.output / "response.json", raw)
    result = analyse(packet, raw)
    save(args.output / "result.json", result)
    print(json.dumps(usage), flush=True)
    for case in result:
        print(json.dumps(case, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    asyncio.run(run(parser.parse_args()))
