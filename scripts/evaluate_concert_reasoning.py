"""Bounded, serial, free-only concert-text comparison using the shared quota ledger.

No application texts/jobs are changed. Raw reasoning is excluded from reports.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time

from sqlmodel import Session, select
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core.database import engine, init_db
from core.settings import Settings
from models.providers import ProviderCallRecord
from schemas.texts import GeneratedMetadata, SentenceTranslation
from schemas.quality import PracticeDrafts
from services.llm_service import LlmService, _task
from services.preprocessing_service import PreprocessingService
from services.hint_validation import bind_indexed_translation
from schemas.quality import IndexedSentenceTranslation
from services.provider_governor import ProviderBudgetExceeded, ProviderGovernor
from evaluate_providers import EvaluationTransport, preflight_openrouter

OWNER_PREFIX = "concert-reasoning-2026-10-24-"
PROFILES = {
    "groq-low": ("groq:openai/gpt-oss-120b", "low"),
    "groq-high": ("groq:openai/gpt-oss-120b", "high"),
    "groq-high-wide": ("groq:openai/gpt-oss-120b", "high"),
    "dots-off": ("openrouter:dots-studio/dots-3-note-preview:free", None),
    "super-vl-off": ("openrouter:nvidia/nemotron-3.5-super-vl:free", None),
    "ultra-off": ("openrouter:nvidia/nemotron-3-ultra-550b-a55b:free", None),
}


def build_cases(folder: Path) -> tuple[list[dict], list[dict]]:
    nlp = PreprocessingService()
    records = {}
    stats = []
    for path in sorted(folder.glob("*.txt")):
        raw = path.read_text()
        body = raw.split("\n\n", 1)[1]
        language = "Italian" if "Arianna" in path.name else "German"
        paragraphs, _ = nlp.process_text(body, language)
        sentences = [s["text"] for p in paragraphs for s in p["sentences"]]
        records[path.name] = (raw, body, sentences)
        stats.append({"file": path.name, "sha256": hashlib.sha256(raw.encode()).hexdigest(),
                      "sentences": len(sentences), "semicolons": body.count(";"),
                      "max_words": max(len(s.split()) for s in sentences)})
    chloe, body, sentences = records["03 - An Chloë.txt"]
    _, italian_body, italian = records["05 - Arianna a Naxos.txt"]
    cases = [
        {"id": "chloe-semicolon", "task": "translation", "language": "German",
         "title": "An Chloë", "source": sentences[0], "context": body},
        {"id": "arianna-dream", "task": "translation", "language": "Italian",
         "title": "Arianna a Naxos", "source": italian[1], "context": italian_body[:700]},
        {"id": "french-restriction", "task": "translation", "language": "French",
         "title": "Synthetic ambiguity check", "source": "Elle ne lui en a donné que deux.",
         "context": "No identities or objects have been specified."},
        {"id": "chloe-metadata", "task": "metadata", "language": "German", "source": chloe},
        {"id": "chloe-practice", "task": "practice", "language": "German",
         "source": body, "words": ["Lust", "Herz", "küssen", "schließen", "selig"],
         "learning_context": {"source": {"text": body}, "target_reading_level": "B2"}},
    ]
    return cases, stats


class EvaluationGovernor(ProviderGovernor):
    """Additional batch ceilings; real shared provider limits still admit each call."""
    def reserve(self, provider, model, owner, task, input_bound, token_estimate, max_output):
        with Session(self.engine) as session:
            calls = session.exec(select(ProviderCallRecord).where(
                ProviderCallRecord.owner_id.startswith(OWNER_PREFIX))).all()
        # Include unknown reservations; never reset quota records to finish a test.
        if len([c for c in calls if c.owner_id == owner]) >= 24:
            raise ProviderBudgetExceeded("Profile request ceiling reached", code="evaluation_call_limit")
        if provider == "groq" and sum(c.tokens for c in calls if c.provider == "groq") + token_estimate + max_output > 100_000:
            raise ProviderBudgetExceeded("Groq batch ceiling reached", code="evaluation_token_limit")
        return super().reserve(provider, model, owner, task, input_bound, token_estimate, max_output)


class RecordingTransport(EvaluationTransport):
    async def handle_async_request(self, request):
        started = time.monotonic()
        response = await super().handle_async_request(request)
        if request.method == "POST":
            self.responses[-1].update(task=_task.get(), network_seconds=round(time.monotonic() - started, 3))
        return response


def candidate_from_responses(task, responses, source=None):
    for response in reversed(responses):
        if response.get("task") != task:
            continue
        for choice in response.get("choices", []):
            tools = choice.get("tool_calls") or []
            content = tools[0]["function"]["arguments"] if tools else choice.get("content")
            try:
                candidate = json.loads(content)
                if isinstance(candidate, dict):
                    if task == "translation" and source is not None and any("word_indices" in h for h in candidate.get("translation_hints", [])):
                        return bind_indexed_translation(source, IndexedSentenceTranslation.model_validate(candidate)).model_dump()
                    return candidate
            except (TypeError, ValueError):
                continue
    return None


def write_blind_packet(output: Path):
    rows = json.loads((output / "results.json").read_text())
    wide = output / "wide" / "results.json"
    if wide.exists():
        rows.extend(json.loads(wide.read_text()))
    packet, mapping = [], {}
    for row in rows:
        candidate = row.get("candidate")
        if not isinstance(candidate, dict):
            continue
        identifier = "C-" + hashlib.sha256((row["profile"] + row["case_id"]).encode()).hexdigest()[:10]
        if row["task"] == "translation":
            candidate = {"translation": candidate.get("translation"), "hints": [
                {"hint_index": i, "words": h.get("words"), "hint": h.get("hint")}
                for i, h in enumerate(candidate.get("translation_hints", []))]}
        elif row["task"] == "metadata":
            candidate = {k: candidate.get(k) for k in ("title", "author", "language", "category", "difficulty_level", "header_lines")}
        else:
            candidate = {"sentences": candidate.get("sentences", [])}
        packet.append({"id": identifier, "task_input": row["source"], "candidate": candidate})
        mapping[identifier] = {"profile": row["profile"], "case_id": row["case_id"]}
    packet.sort(key=lambda item: item["id"])
    (output / "blind-candidates.json").write_text(json.dumps(packet, ensure_ascii=False, indent=2))
    (output / "blind-mapping.json").write_text(json.dumps(mapping, indent=2))
    print(f"Prepared {len(packet)} anonymous candidates; no model or app verdict fields.", flush=True)


async def evaluate(folder: Path, output: Path, profiles: list[str], prepare_only=False, max_output=3072, case_id=None):
    output.mkdir(parents=True, exist_ok=True)
    cases, stats = build_cases(folder)
    (output / "source-packet.json").write_text(json.dumps({"cases": cases, "segmentation": stats}, ensure_ascii=False, indent=2))
    if prepare_only:
        print("Prepared source packet and semicolon segmentation statistics.", flush=True)
        return
    if case_id is not None:
        cases = [case for case in cases if case["id"] == case_id]
        if not cases:
            raise ValueError("Unknown evaluation case")
    init_db()
    cfg = Settings(groq_max_wait_seconds=65, openrouter_max_wait_seconds=65,
                   llm_max_output_tokens=max_output, llm_annotation_max_output_tokens=max_output)
    models = [PROFILES[p][0] for p in profiles if PROFILES[p][0].startswith("openrouter:")]
    if models:
        await preflight_openrouter(models, output / "models.json", cfg, minimum_requests=40)
    rows_path = output / "results.json"
    rows = json.loads(rows_path.read_text()) if rows_path.exists() else []
    for profile in profiles:
        spec, effort = PROFILES[profile]
        transport = RecordingTransport()
        service = LlmService(str(cfg.translation_prompt_file), str(cfg.practice_prompt_file),
                             spec, spec, [], governor=EvaluationGovernor(engine, cfg), transport=transport)
        if not service.is_configured:
            raise RuntimeError(f"Missing inference credential for {profile}")
        assert service._client is not None
        service._client.timeout = httpx.Timeout(90)
        if effort is not None:
            model = service._models[spec]
            assert model.settings is not None
            model.settings["extra_body"] = {"reasoning_effort": effort}
        owner = OWNER_PREFIX + profile
        try:
            for case in cases:
                if any(r["profile"] == profile and r["case_id"] == case["id"] for r in rows):
                    continue
                print(f"START {profile} {case['id']}", flush=True)
                start = time.monotonic()
                wall = time.time()
                first_response = len(transport.responses)
                row = {"profile": profile, "model": spec, "reasoning": effort or "disabled",
                       "case_id": case["id"], "task": case["task"], "source": case, "max_output_tokens": max_output}
                try:
                    if case["task"] == "translation":
                        prompt = service._translation_prompt(case["title"], case["context"], case["source"], case["language"])
                        out_type = SentenceTranslation
                        source = case["source"]
                    elif case["task"] == "metadata":
                        prompt = service._input_json({"source": service._source_sample(case["source"])})
                        out_type = GeneratedMetadata
                        source = None
                    else:
                        prompt = service._input_json({"language": case["language"], "words": case["words"],
                                                      "learning_context": case["learning_context"]})
                        out_type = PracticeDrafts
                        source = case["source"]
                    result, _, _ = await asyncio.wait_for(asyncio.wrap_future(service._submit(
                        service._execute_checked(case["task"], prompt, out_type, owner, source))), timeout=360)
                    row.update(status="accepted_by_app", output=result.model_dump(exclude={"usage", "provider", "model"}))
                except Exception as error:
                    row.update(status="failed", error_type=type(error).__name__, http_status=getattr(error, "status_code", None))
                row["seconds"] = round(time.monotonic() - start, 3)
                row["responses"] = transport.responses[first_response:]
                row["candidate"] = row.get("output") or candidate_from_responses(case["task"], row["responses"], case["source"])
                with Session(engine) as session:
                    calls = session.exec(select(ProviderCallRecord).where(
                        ProviderCallRecord.owner_id == owner, ProviderCallRecord.created_at >= wall)).all()
                    row["calls"] = [{"provider": c.provider, "status": c.status, "tokens": c.tokens,
                                     "status_code": c.status_code, "cost_usd": c.cost_microusd / 1_000_000} for c in calls]
                row["tokens"] = sum((r.get("usage") or {}).get("total_tokens", 0) for r in row["responses"])
                row["reasoning_tokens"] = sum(((r.get("usage") or {}).get("completion_tokens_details") or {}).get("reasoning_tokens", 0) for r in row["responses"])
                row["network_seconds"] = round(sum(r["network_seconds"] for r in row["responses"]), 3)
                row["wait_and_overhead_seconds"] = round(max(0, row["seconds"] - row["network_seconds"]), 3)
                rows.append(row)
                rows_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
                print(f"DONE {profile} {case['id']} {row['status']} {row['seconds']}s {row['tokens']} tokens", flush=True)
                if any(c["cost_usd"] > 0 for c in row["calls"]):
                    raise RuntimeError("Unexpected charge in free-only evaluation")
                if row.get("http_status") in (401, 402, 403):
                    print(f"STOP {profile}: authentication or budget boundary", flush=True)
                    break
        finally:
            await service.aclose()
    engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--texts", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--profile", action="append", choices=list(PROFILES))
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--packet-only", action="store_true")
    parser.add_argument("--case")
    parser.add_argument("--max-output", type=int, choices=[3072, 4096], default=3072)
    args = parser.parse_args()
    if args.packet_only:
        write_blind_packet(args.output)
    else:
        asyncio.run(evaluate(args.texts, args.output, args.profile or [p for p in PROFILES if p != "groq-high-wide"], args.prepare_only, args.max_output, args.case))
