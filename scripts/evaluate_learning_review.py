"""Opt-in reviewer calibration on independently adjudicated synthetic contrasts.

Uses the shared real quota ledger. Expected labels are withheld from the reviewer.
Override DAILY_TOKEN_LIMIT only in an explicitly authorized test subprocess.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/backend"))
from core.database import engine, init_db
from core.settings import Settings
from schemas.texts import SentenceTranslation
from services.llm_service import LlmService
from services.provider_governor import ProviderGovernor
from evaluation_policy import require_paid_opt_in

OWNER = "minimax-acceptance-2026-10-20"


def summarize(rows: list[dict]) -> dict:
    completed = [row for row in rows if isinstance(row.get("approved"), bool)]
    good = [row for row in completed if row["expected_approved"] is True]
    bad = [row for row in completed if row["expected_approved"] is False]
    false_accepts = sum(row["approved"] for row in bad)
    false_rejects = sum(not row["approved"] for row in good)
    return {"attempted": len(rows), "completed": len(completed),
            "unavailable": len(rows) - len(completed),
            "accurate_candidates": len(good), "defective_candidates": len(bad),
            "unadjudicated_candidates": len(completed) - len(good) - len(bad),
            "false_accepts": false_accepts, "false_rejects": false_rejects,
            "error_detection_rate": (len(bad) - false_accepts) / len(bad) if bad else None,
            "valid_acceptance_rate": (len(good) - false_rejects) / len(good) if good else None}


def review_input(case: dict, variant: dict) -> str:
    candidate = variant["candidate"]
    # Match production inputs exactly. Never supply labels, mutation names,
    # independent adjudication or reference translations to the reviewer.
    return json.dumps({"task": "translation", "task_input":
        json.loads(LlmService._translation_prompt("Synthetic calibration", case.get("context", ""), case["source"], case["language"])),
        "candidate": LlmService._review_candidate(SentenceTranslation.model_validate(candidate))},
        ensure_ascii=False)


async def main(dataset: Path, output: Path, model: str, limit: int | None, allow_paid: bool = False) -> bool:
    require_paid_opt_in(model, allow_paid)
    init_db()
    data = json.loads(dataset.read_text())
    variants = [(case, variant) for case in data["cases"] for variant in case["variants"]]
    identifiers = [variant["id"] for _, variant in variants]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Calibration IDs must be unique")
    if limit is not None:
        variants = variants[:limit]
    cfg = Settings(groq_max_wait_seconds=65, openrouter_max_wait_seconds=65)
    llm = LlmService(str(cfg.translation_prompt_file), str(cfg.practice_prompt_file), model, model, [],
                     governor=ProviderGovernor(engine, cfg))
    report = {"dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
              "label_status": data["label_status"], "model": model, "paid_fallback": False,
              "test_daily_token_limit": cfg.daily_token_limit, "paid_primary_opt_in": allow_paid,
              "deepseek_daily_usd": cfg.deepseek_daily_usd,
              "deepseek_monthly_usd": cfg.deepseek_monthly_usd, "rows": []}
    try:
        for case, variant in variants:
            started = time.monotonic()
            row = {"id": variant["id"], "language": case["language"], "case_id": case["case_id"],
                   "variant": variant["variant"], "expected_approved": variant["expected_approved"]}
            try:
                review, usage, _ = await asyncio.wrap_future(llm._submit(llm._review_output(
                    "translation", LlmService._input_json(json.loads(review_input(case, variant))["task_input"]),
                    SentenceTranslation.model_validate(variant["candidate"]), OWNER)))
                row.update(approved=review.approved, verdict=review.model_dump(), tokens=usage.total_tokens)
            except Exception as error:
                row.update(approved=None, error_type=type(error).__name__)
            row["seconds"] = round(time.monotonic() - started, 2)
            report["rows"].append(row)
            report["summary"] = summarize(report["rows"])
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            print(f"Reviewed {len(report['rows'])}/{len(variants)} synthetic variants", flush=True)
            if row["approved"] is None:
                break  # Do not turn an unavailable/budget-blocked call into a label.
    finally:
        await llm.aclose()
        engine.dispose()
    summary = report["summary"]
    return (summary["completed"] == len(variants) and not summary["false_accepts"]
            and not summary["false_rejects"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path,
                        default=Path("docs/evaluations/learning-review-contrastive-v1.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="groq:openai/gpt-oss-120b",
                        choices=["groq:openai/gpt-oss-120b", "deepseek:deepseek-flash"])
    parser.add_argument("--allow-paid", action="store_true", help="Explicit billable-provider opt-in; configured spend caps remain")
    parser.add_argument("--limit", type=int, choices=range(1, 19))
    args = parser.parse_args()
    raise SystemExit(0 if asyncio.run(main(args.dataset, args.output, args.model, args.limit, args.allow_paid)) else 1)
