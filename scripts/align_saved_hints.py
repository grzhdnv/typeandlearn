"""Opt-in local alignment batch. Stages all proposals before guarded API saves.

Private snapshots/proposals stay under ignored backend data. Uses the existing
provider governor and real usage ledger; no fallback, cache or progress changes.
"""

import argparse
import asyncio
import copy
from contextlib import closing
import json
import re
from pathlib import Path
import sqlite3
import sys
import urllib.request


def api(base: str, path: str, payload=None):
    request = urllib.request.Request(base + path, data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"}, method="PATCH" if payload is not None else "GET")
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def save(path: Path, value) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def sentences(text):
    for target, values in (("original", [s for p in text["original_paragraphs"] for s in p["sentences"]]),
                           ("generated", text["practice_sentences"])):
        for index, sentence in enumerate(values):
            yield target, index, sentence


def verify_database(db: Path, backup: Path, text_ids: set[int]) -> dict:
    from services.hint_alignment import plain_hint

    accounting = {"provider_calls", "provider_gates", "llm_request_logs", "token_usage_records"}
    changed = {}
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as current, closing(sqlite3.connect(f"file:{backup}?mode=ro", uri=True)) as old:
        assert current.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for (table,) in old.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
            if table in accounting:
                continue
            name = '"' + table.replace('"', '""') + '"'
            before = old.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
            after = current.execute(f"SELECT * FROM {name} ORDER BY rowid").fetchall()
            assert len(before) == len(after), f"Unexpected row count: {table}"
            columns = [row[1] for row in old.execute(f"PRAGMA table_info({name})")]
            for left, right in zip(before, after, strict=True):
                if left == right:
                    continue
                assert table in {"sentences", "practice_sentences"}, f"Unexpected changed table: {table}"
                assert left[columns.index("text_id")] in text_ids
                differences = [columns[i] for i in range(len(left)) if left[i] != right[i]]
                assert differences == ["translation_hints"], f"Unexpected changed columns: {table}"
                a, b = json.loads(left[columns.index("translation_hints")]), json.loads(right[columns.index("translation_hints")])
                for values in (a, b):
                    for hint in values:
                        hint["hint"] = plain_hint(hint["hint"])
                assert a == b, "Hint wording/grouping changed"
                changed[table] = changed.get(table, 0) + 1
    return changed


async def run(args) -> None:
    from core.database import engine
    from core.llm_context import llm_text_id
    from core.settings import Settings
    from services.hint_alignment import HintTokenSpan, MARKER, alignment_schema, mark_token_spans, token_alignment_schema
    from services.llm_service import LlmService
    from services.provider_governor import ProviderGovernor

    directory = args.run_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    baseline_path = directory / "baseline.json"
    backup = directory / "before.sqlite"
    db = Path(engine.url.database or "").resolve()
    if baseline_path.exists():
        baseline = json.loads(baseline_path.read_text())
    else:
        assert engine.dialect.name == "sqlite" and db.is_file(), "Local SQLite required"
        baseline = api(args.api, "/texts")["data"]
        with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as source, closing(sqlite3.connect(backup)) as destination:
            assert source.execute("SELECT COUNT(*) FROM background_jobs WHERE status IN ('pending','leased')").fetchone()[0] == 0, "Wait for active jobs"
            source.backup(destination)
            assert destination.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        save(baseline_path, baseline)
    plans = []
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as connection:
        for text in baseline:
            owner = connection.execute("SELECT owner_id FROM texts WHERE id=?", (text["id"],)).fetchone()[0]
            for target, index, sentence in sentences(text):
                if sentence["translation_hints"]:
                    plans.append({"key": f"{text['id']}-{target}-{index}", "text_id": text["id"], "owner": owner,
                        "language": text["language"], "title": text["title"], "target": target, "index": index,
                        "source": sentence.get("text", sentence.get("sentence")), "translation": sentence["translation"],
                        "hints": sentence["translation_hints"]})
    print(f"Snapshot ready: {len(baseline)} texts, {len(plans)} sentences, {sum(len(p['hints']) for p in plans)} hint groups", flush=True)
    if not args.generate:
        return
    settings = Settings()
    # Wait for admission without raising the provider's configured request/token caps.
    settings.openrouter_max_wait_seconds = max(settings.openrouter_max_wait_seconds, 65)
    assert settings.structured_model_name.startswith("openrouter:") and settings.structured_model_name.endswith(":free"), "Use configured free-only model"
    service = LlmService(str(settings.translation_prompt_file), str(settings.practice_prompt_file),
                         settings.structured_model_name, settings.structured_model_name, [], governor=ProviderGovernor(engine, settings))
    service._prompts["hint_alignment"] = Path("apps/backend/prompts/align_saved_hints.md").read_text()
    started = backup.stat().st_mtime
    semaphore = asyncio.Semaphore(2)

    async def generate(plan):
        async with semaphore:
            path = directory / (plan["key"] + ".json")
            schema = alignment_schema(plan["hints"])
            if path.exists():
                schema.model_validate(json.loads(path.read_text()))
                print(f"Resumed {plan['key']}", flush=True)
                return
            token = llm_text_id.set(plan["text_id"])
            try:
                aligned = [hint["hint"] for hint in plan["hints"]]
                pending = [index for index, hint in enumerate(plan["hints"]) if not MARKER.search(hint["hint"])]
                for start in range(0, len(pending), 6):
                    indices = pending[start:start + 6]
                    hints = [plan["hints"][index] for index in indices]
                    part = directory / (plan["key"] + f"-part-{start}.json")
                    if part.exists():
                        part_result = alignment_schema(hints).model_validate(json.loads(part.read_text())).model_dump()["hints"]
                    else:
                        part_result = []
                        for offset, hint in enumerate(hints):
                            one_path = directory / (plan["key"] + f"-one-{indices[offset]}.json")
                            if one_path.exists():
                                single = alignment_schema([hint]).model_validate(json.loads(one_path.read_text())).model_dump()["hints"][0]
                            else:
                                prompt = json.dumps({**{key: plan[key] for key in ("language", "title", "source", "translation")},
                                    "groups": [{"group_number": 1, "source_words": {str(i + 1): word for i, word in enumerate(" ".join(hint["words"]).split())},
                                                "hint_tokens": {str(i + 1): token for i, token in enumerate(re.findall(r"\S+", hint["hint"]))}, "hint": hint["hint"]}]}, ensure_ascii=False)
                                result, _, _ = await asyncio.wrap_future(service._submit(service._execute("hint_alignment", prompt, token_alignment_schema([hint]), plan["owner"])))
                                spans = [HintTokenSpan.model_validate(span) for span in result.model_dump()["alignments"][0]]
                                single = mark_token_spans(hint["hint"], spans, sum(len(word.split()) for word in hint["words"]))
                                save(one_path, {"hints": [single]})
                            part_result.append(single)
                        save(part, {"hints": part_result})
                    for index, hint in zip(indices, part_result, strict=True):
                        aligned[index] = hint
                result = schema.model_validate({"hints": aligned})
                save(path, result.model_dump())
                print(f"Aligned {plan['key']} ({len(plan['hints'])} hints)", flush=True)
            finally:
                llm_text_id.reset(token)
    try:
        # gather waits for running calls on failure; successfully staged proposals
        # remain resumable and no annotations are applied unless every call succeeds.
        results = await asyncio.gather(*(generate(plan) for plan in plans), return_exceptions=True)
        errors = [type(result).__name__ for result in results if isinstance(result, BaseException)]
        if errors:
            save(directory / "errors.json", errors)
            raise RuntimeError(f"{len(errors)} alignment calls failed; no annotations applied. Error types: {sorted(set(errors))}")
    finally:
        await service.aclose()
    print("All proposals structurally validated; wording preserved", flush=True)
    if not args.apply:
        return
    current = api(args.api, "/texts")["data"]
    expected = copy.deepcopy(baseline)
    expected_items = {(text["id"], target, index): sentence for text in expected for target, index, sentence in sentences(text)}
    current_items = {(text["id"], target, index): sentence for text in current for target, index, sentence in sentences(text)}
    # Check all saved source/translation/hint versions before the first write.
    for plan in plans:
        item = current_items[(plan["text_id"], plan["target"], plan["index"])]
        proposed = json.loads((directory / (plan["key"] + ".json")).read_text())["hints"]
        assert item.get("text", item.get("sentence")) == plan["source"] and item["translation"] == plan["translation"], "Source/translation changed"
        assert item["translation_hints"] == plan["hints"] or item["translation_hints"] == [{**old, "hint": new} for old, new in zip(plan["hints"], proposed, strict=True)], "Hints changed"
    for plan in plans:
        proposed = json.loads((directory / (plan["key"] + ".json")).read_text())["hints"]
        item = current_items[(plan["text_id"], plan["target"], plan["index"])]
        old = [hint["hint"] for hint in item["translation_hints"]]
        if old != proposed:
            api(args.api, f"/texts/{plan['text_id']}/annotations", {"target_type": plan["target"], "sentence_index": plan["index"],
                "source": plan["source"], "expected_translation": plan["translation"], "translation": plan["translation"], "expected_hints": old, "hints": proposed})
        expected_items[(plan["text_id"], plan["target"], plan["index"])]["translation_hints"] = [{**old, "hint": new} for old, new in zip(plan["hints"], proposed, strict=True)]
    assert api(args.api, "/texts")["data"] == expected, "Unexpected API change"
    changed = verify_database(db, backup, {text["id"] for text in baseline})
    with closing(sqlite3.connect(f"file:{db}?mode=ro", uri=True)) as connection:
        usage = connection.execute("SELECT COUNT(*), COALESCE(SUM(tokens),0), COALESCE(SUM(cost_microusd),0) FROM provider_calls WHERE task='hint_alignment' AND created_at>=?", (started,)).fetchone()
    report = {"texts": len(baseline), "sentences": len(plans), "hint_groups": sum(len(p["hints"]) for p in plans), "changed_rows": changed,
              "provider_calls": usage[0], "tokens": usage[1], "cost_usd": usage[2] / 1_000_000, "wording_preserved": True, "integrity": "ok", "api_verified": True}
    save(directory / "verification.json", report)
    (directory / "errors.json").unlink(missing_ok=True)
    print(json.dumps(report), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "apps/backend"))
    assert args.run_dir.resolve().is_relative_to(root / "apps/backend/data"), "Private run directory must stay under ignored backend data"
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
