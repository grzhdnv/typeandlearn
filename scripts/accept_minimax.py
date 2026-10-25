"""Opt-in synthetic free-provider acceptance through NLP/storage/enrichment services.

Learning data uses temporary SQLite; quota accounting uses the shared real ledger.
Only dictionary lookups are mocked. No paid fallback is configured.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from typing import Any
from unittest.mock import Mock

from sqlmodel import SQLModel, Session, create_engine, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core.database import engine, init_db
from core.settings import Settings
from evaluate_providers import EvaluationTransport, preflight_openrouter
from evaluation_policy import require_paid_opt_in
from models.providers import ProviderCallRecord
from repositories.cache_repository import CacheRepository
from repositories.job_repository import JobRepository
from repositories.text_repository import TextRepository
from services.dictionary_service import DictionaryService
from services.hint_validation import normalize_hints
from services.llm_service import LlmService
from services.preprocessing_service import PreprocessingService
from services.provider_governor import ProviderGovernor
from services.text_service import TextService

CASES = [
    ("German", "„Ich stehe früh auf“, sagt Anna. Am Bahnhof wartet sie, bis der Zug um sieben Uhr abfährt."),
    ("French", "Si j’avais su que le train était en retard, je serais venu plus tôt. Au marché, elle achète du pain, puis elle rentre chez elle."),
    ("Italian", "Non vedo l’ora di rivederti. Quando arrivi alla stazione, chiamami prima di comprare il biglietto."),
    ("Spanish", "¿Dónde dejaste la llave de la casa? Si olvido la llave, no puedo entrar en la casa."),
    ("English", "She had been waiting for an hour when the train finally arrived. Don’t forget your ticket, because you will need it again."),
]
# Fixed before generation: broader constructions and difficulty, never personal text.
HELD_OUT_CASES = [
    ("German", "Bitte stell die Tasse neben den Teller. Meine Schwester kommt erst morgen zurück."),
    ("French", "Tu ne dois en prendre que deux, même si ta sœur en demande davantage. Je lui ai promis de les lui rapporter dès que nous serions rentrés."),
    ("Italian", "Ce ne sono rimasti soltanto tre, ma non li ho ancora pagati. Se me l’avessi detto prima, te li avrei portati ieri."),
]

MODEL = "openrouter:minimax/minimax-m3.1-flash:free"


async def main(output: Path, languages: list[str] | None = None, sample_set: str = "frozen", model: str = MODEL, allow_paid: bool = False) -> bool:
    require_paid_opt_in(model, allow_paid)
    init_db()
    settings = Settings(openrouter_max_wait_seconds=65, groq_max_wait_seconds=65)
    selected = [(language, text) for language, text in (HELD_OUT_CASES if sample_set == "held-out" else CASES)
                if not languages or language in languages]
    if model.startswith("openrouter:"):
        await preflight_openrouter([model], output, settings, minimum_requests=19 * len(selected))
    else:
        output.with_suffix(".preflight.json").write_text(json.dumps({
            "model": model, "paid_fallback": False, "paid_primary_opt_in": allow_paid,
            "deepseek_daily_usd": settings.deepseek_daily_usd,
            "deepseek_monthly_usd": settings.deepseek_monthly_usd,
            "daily_token_limit": settings.daily_token_limit,
            "groq_rpm": settings.groq_rpm, "groq_tpm": settings.groq_tpm,
            "groq_rpd": settings.groq_rpd, "groq_tpd": settings.groq_tpd,
            "prompt_version": settings.prompt_version,
        }, indent=2) + "\n")
    rows = []
    owner = "minimax-acceptance-2026-10-20"
    with tempfile.TemporaryDirectory(prefix="typeandlearn-minimax-", dir="/private/tmp") as folder:
        learning = create_engine(f"sqlite:///{folder}/learning.sqlite", connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(learning)
        transport = EvaluationTransport()
        llm = LlmService(str(settings.translation_prompt_file), str(settings.practice_prompt_file), model, model, [],
                         governor=ProviderGovernor(engine, settings), transport=transport)
        dictionary = Mock(spec=DictionaryService)
        dictionary.translate_word.return_value = "Synthetic dictionary fixture"
        service = TextService(TextRepository(learning), llm, PreprocessingService(), dictionary,
                              job_repository=JobRepository(learning), cache_repository=CacheRepository(learning),
                              daily_token_limit=settings.daily_token_limit, prompt_version=settings.prompt_version)
        try:
            for language, text in selected:
                started = time.time()
                response_start = len(transport.responses)
                row: dict[str, Any] = {"language": language, "source": text, "sample_set": sample_set, "model": model}
                record = None
                try:
                    # Existing service stdout contains source strings; do not echo it.
                    with redirect_stdout(io.StringIO()):
                        record = await asyncio.to_thread(service.upload, text, owner, language=language, filtering_method="llm")
                        if record.id is None:
                            raise ValueError("Uploaded synthetic text has no persistent ID")
                        await asyncio.to_thread(service.process_pending_text, record.id, owner)
                    data = service.get_one(str(record.id), owner)
                    row["saved"] = data.model_dump()
                    if data.status != "processed" or data.enrichment_stage != "completed":
                        raise ValueError(f"Enrichment ended with status={data.status}, stage={data.enrichment_stage}")
                    sentences = [s for p in data.original_paragraphs for s in p.sentences]
                    if len(sentences) < 2 or len(data.practice_sentences) != 5:
                        raise ValueError("Expected at least two translated sentences and five saved exercises")
                    for sentence in sentences:
                        normalize_hints(sentence.text, sentence.translation_hints)
                    for sentence in data.practice_sentences:
                        normalize_hints(sentence.sentence, sentence.translation_hints)
                    # Read again through a new repository/service instance to prove persistence.
                    restored = TextService(TextRepository(learning), llm, PreprocessingService(), dictionary).get_one(str(record.id), owner)
                    if restored.model_dump() != data.model_dump():
                        raise ValueError("Saved text changed after repository reload")
                    row["accepted"] = True
                except Exception as error:
                    row["accepted"] = False
                    row["error"] = f"{type(error).__name__}: {error}"
                    if record is not None and record.id is not None:
                        row["saved"] = service.get_one(str(record.id), owner).model_dump()
                with Session(engine) as session:
                    calls = session.exec(select(ProviderCallRecord).where(ProviderCallRecord.owner_id == owner, ProviderCallRecord.created_at >= started,
                        ProviderCallRecord.model == model.split(":", 1)[1])).all()
                    row["calls"] = [{"task": c.task, "status": c.status, "status_code": c.status_code,
                                     "tokens": c.tokens, "cost_usd": c.cost_microusd / 1_000_000,
                                     "returned_model": c.response_model} for c in calls]
                row["responses"] = transport.responses[response_start:]
                row["seconds"] = round(time.time() - started, 2)
                rows.append(row)
                output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
                print(f"{language}: {'ACCEPTED' if row['accepted'] else 'FAILED'}; {len(row['calls'])} attempts; {row['seconds']}s", flush=True)
                if any((c["cost_usd"] > 0 and not allow_paid) or c["status_code"] in (401, 402, 403) for c in row["calls"]):
                    raise RuntimeError("Stopped on paid cost or account/budget error")
        finally:
            await llm.aclose()
            learning.dispose()
    engine.dispose()
    return bool(rows) and all(row["accepted"] for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", action="append", choices=[language for language, _ in CASES])
    parser.add_argument("--model", choices=[MODEL, "groq:openai/gpt-oss-120b", "deepseek:deepseek-flash", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free", "openrouter:dots-studio/dots-3-note-preview:free"], default=MODEL)
    parser.add_argument("--allow-paid", action="store_true", help="Explicit billable-provider opt-in; configured spend caps remain")
    parser.add_argument("--sample-set", choices=["frozen", "held-out"], default="frozen")
    parser.add_argument("--output", type=Path, default=Path("/private/tmp/typeandlearn-minimax-acceptance.json"))
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(main(args.output, args.language, args.sample_set, args.model, args.allow_paid)) else 1)
