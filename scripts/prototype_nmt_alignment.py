"""Isolated HTML-ID alignment experiment; no application integration or LLM calls."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from html import escape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import time

import httpx
from dotenv import load_dotenv


def tagged_document(cases: list[dict]) -> str:
    seen = set()
    parts = []
    for case in cases:
        identifier, source = case["id"], case["source"]
        if (
            not re.fullmatch(r"V\d{2}", identifier)
            or identifier in seen
            or not source.strip()
        ):
            raise ValueError("Invalid or duplicate source segment")
        seen.add(identifier)
        parts.append(f'<div id="{identifier}">{escape(source)}</div>')
    if not parts:
        raise ValueError("Empty source document")
    return "\n".join(parts)


class SegmentParser(HTMLParser):
    def __init__(self, expected: list[str]):
        super().__init__(convert_charrefs=True)
        self.expected = expected
        self.results: dict[str, str] = {}
        self.identifier: str | None = None
        self.stack: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "div":
            ids = [value for name, value in attrs if name == "id"]
            if (
                self.identifier is not None
                or len(ids) != 1
                or ids[0] not in self.expected
                or ids[0] in self.results
            ):
                raise ValueError("Changed, duplicated or nested segment ID")
            self.identifier = ids[0]
            self.parts = []
        elif tag not in {"span", "b", "i", "em", "strong"} or self.identifier is None:
            raise ValueError("Unexpected HTML structure")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("Unbalanced HTML")
        if tag == "div":
            text = " ".join("".join(self.parts).split())
            if not text or self.identifier is None:
                raise ValueError("Empty segment translation")
            self.results[self.identifier] = text
            self.identifier = None

    def handle_data(self, data):
        if self.identifier is None:
            if data.strip():
                raise ValueError("Unmapped translated text outside IDs")
        else:
            self.parts.append(data)


def aligned_segments(translated_html: str, expected: list[str]) -> list[dict]:
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("Invalid expected IDs")
    parser = SegmentParser(expected)
    parser.feed(translated_html)
    parser.close()
    if parser.stack or parser.identifier or set(parser.results) != set(expected):
        raise ValueError("Missing IDs or incomplete document")
    return [
        {"id": identifier, "translation": parser.results[identifier]}
        for identifier in expected
    ]


def save(path: Path, data: dict):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


async def run(args):
    root = Path(__file__).resolve().parents[1]
    source_path = root / "docs/evaluations/translation-nmt-2026-10-25.source.json"
    packet = json.loads(source_path.read_text())
    original = root / "tests/fixtures/concert/das-veilchen.txt"
    if hashlib.sha256(original.read_bytes()).hexdigest() != packet["source_sha256"]:
        raise ValueError("Source fixture changed")
    # The frozen source packet is independently hash-verified against its original manifest.
    manifest = json.loads(
        (root / "docs/evaluations/translation-nmt-2026-10-25.manifest.json").read_text()
    )
    record = next(
        r for r in manifest["files"] if r["path"] == str(source_path.relative_to(root))
    )
    if hashlib.sha256(source_path.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError("Frozen segmentation changed")
    document = tagged_document(packet["cases"])
    ids = [case["id"] for case in packet["cases"]]
    args.output.mkdir(parents=True, exist_ok=True)
    request = {
        "source_sha256": packet["source_sha256"],
        "format": "html",
        "source": "de",
        "target": "en",
        "model": "nmt",
        "document": document,
        "source_characters_reserved": len(document),
        "limits": {"calls": 1, "source_characters": 3000},
        "expected_ids": ids,
    }
    if len(document) > 3000:
        raise ValueError("Character ceiling exceeded")
    request_path = args.output / "request.json"
    if request_path.exists() and json.loads(request_path.read_text()) != request:
        raise ValueError("Existing experiment input differs")
    save(request_path, request)
    if not args.live:
        print(
            "Prepared",
            len(ids),
            "IDs;",
            len(document),
            "conservatively reserved characters; no network",
        )
        return
    if not args.billing_confirmed:
        raise ValueError("Confirm actual account quotas/credit before live calls")
    load_dotenv(root / ".env")
    key = os.environ["GOOGLE_TRANSLATE_API_KEY"]
    # Exclusive durable reservation: a crashed or uncertain call is never automatically repeated.
    result_path = args.output / "result.json"
    with result_path.open("x") as handle:
        json.dump(
            {
                "status": "unknown",
                "source_characters_reserved": len(document),
                "started_at": time.time(),
            },
            handle,
        )
    result = json.loads(result_path.read_text())
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=45, follow_redirects=False) as client:
            response = await client.post(
                "https://translation.googleapis.com/language/translate/v2",
                headers={"X-goog-api-key": key},
                json={
                    "q": document,
                    "source": "de",
                    "target": "en",
                    "format": "html",
                    "model": "nmt",
                },
            )
        result["status_code"] = response.status_code
        if response.status_code != 200:
            result["status"] = "http_error"
        else:
            translations = response.json()["data"]["translations"]
            if len(translations) != 1:
                raise ValueError("Unexpected document count")
            result["translated_html"] = translations[0]["translatedText"]
            result["segments"] = aligned_segments(result["translated_html"], ids)
            result["status"] = "aligned"
    except Exception as exc:
        result["error_type"] = type(exc).__name__
    result["seconds"] = round(time.monotonic() - started, 3)
    save(result_path, result)
    print(result["status"], result.get("status_code"), result["seconds"])
    if result["status"] != "aligned":
        raise RuntimeError("Experiment failed; retained reservation, no retry")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--billing-confirmed", action="store_true")
    asyncio.run(run(parser.parse_args()))
