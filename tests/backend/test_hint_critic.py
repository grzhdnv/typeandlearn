"""Audit completeness, isolation and occurrence-linked regression contracts."""

import importlib.util
import json
import sys
from pathlib import Path
import unittest

from pydantic import ValidationError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/prototype_hint_critic.py"
spec = importlib.util.spec_from_file_location("hint_critic", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def evidence(source):
    tokens = module.source_tokens(source)
    return {
        "source_meaning": "PARAPHRASE_SECRET",
        "words": [
            {
                "word_index": i,
                "lemma": w,
                "role": "fixture",
                "meaning": "fixture",
                "provider": "SECRET",
            }
            for i, w in enumerate(tokens)
        ],
        "relations": [
            {
                "word_indices": [0, len(tokens) - 1],
                "meaning": "fixture",
                "reason": "SECRET",
            }
        ],
        "unresolved_references": [],
        "verdict": "SECRET",
    }


def audit(hints=2, relations=1):
    return {
        "hint_checks": {
            str(i): {
                "meaning": "supported",
                "grouping": "minimal",
                "explanation": "Meaning preserved",
            }
            for i in range(hints)
        },
        "relation_checks": {
            str(i): {"meaning": "supported", "explanation": "Relation preserved"}
            for i in range(relations)
        }
        if relations
        else [],
        "uncertainties": [],
    }


class HintCriticTests(unittest.TestCase):
    def test_both_arms_differ_only_by_reference_and_strip_forbidden_fields(self):
        packet, _ = module.inputs()
        case = {
            **packet["cases"][0],
            "expected": "SECRET",
            "review": "SECRET",
            "generator": "SECRET",
        }
        case["hints"] = [
            {**h, "reason": "SECRET", "kind": "SECRET"} for h in case["hints"]
        ]
        source = evidence(case["source"])
        isolated = module.critic_payload(case, source, False)
        reference = module.critic_payload(case, source, True)
        self.assertEqual(reference.pop("fixed_translation"), case["fixed_translation"])
        self.assertEqual(isolated, reference)
        serialized = json.dumps(isolated)
        self.assertNotIn("SECRET", serialized)
        self.assertNotIn("source_meaning", serialized)
        self.assertNotIn("translation", serialized)

    def test_required_audits_reject_missing_extra_and_duplicate_addresses(self):
        schema = module.audit_schema(2, 1)
        for field in ("hint_checks", "relation_checks"):
            bad = audit()
            del bad[field]["0"]
            with self.subTest(field=field), self.assertRaises(ValidationError):
                schema.model_validate(bad)
        bad = audit()
        bad["hint_checks"]["2"] = bad["hint_checks"]["0"]
        with self.assertRaises(ValidationError):
            schema.model_validate(bad)
        bad = audit()
        bad["hint_checks"] = [bad["hint_checks"]["0"]] * 2
        with self.assertRaises(ValidationError):
            schema.model_validate(bad)

    def test_empty_relations_and_no_translation_or_dummy_approval(self):
        schema = module.audit_schema(2, 0)
        self.assertEqual(
            module.outcome(schema.model_validate(audit(2, 0)))["status"], "accepted"
        )
        for field in ("translation_supported", "approved", "translation"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                schema.model_validate({**audit(2, 0), field: True})
        bad = audit(2, 0)
        bad["relation_checks"] = ["fake"]
        with self.assertRaises(ValidationError):
            schema.model_validate(bad)

    def test_meaning_grouping_and_uncertainty_are_distinct_and_fail_closed(self):
        schema = module.audit_schema(2, 1)
        cases = [
            ("meaning", "material_defect", "rejected"),
            ("grouping", "overgrouped", "rejected"),
            ("grouping", "broken_construction", "rejected"),
            ("meaning", "uncertain", "uncertain"),
        ]
        for field, value, expected in cases:
            data = audit()
            data["hint_checks"]["0"][field] = value
            result = module.outcome(schema.model_validate(data))
            self.assertEqual(result["status"], expected)
            if field == "grouping":
                self.assertEqual(result["meaning"], "supported")
        data = audit()
        data["relation_checks"]["0"]["meaning"] = "material_defect"
        self.assertEqual(
            module.outcome(schema.model_validate(data))["status"], "rejected"
        )
        data = audit()
        data["uncertainties"] = ["Unresolved source reading"]
        self.assertEqual(
            module.outcome(schema.model_validate(data))["status"], "uncertain"
        )

    def test_known_controls_bind_every_exact_occurrence_and_keep_negation_defect(self):
        packet, labels = module.inputs()
        self.assertEqual(len(packet["cases"]), 11)
        self.assertEqual(len({c["source"] for c in packet["cases"]}), 7)
        for c in packet["cases"]:
            flattened = sorted(i for h in c["hints"] for i in h["word_indices"])
            self.assertEqual(
                flattened, list(range(len(module.source_tokens(c["source"]))))
            )
        negative = next(
            c for c in packet["cases"] if labels[c["id"]]["control"] == "V06"
        )
        self.assertEqual(labels[negative["id"]]["expected"], "rejected")
        self.assertIn({"word_indices": [7, 8, 9], "hint": "notice"}, negative["hints"])

    def test_noncontiguous_units_and_contractions_preserve_occurrence_identity(self):
        packet, labels = module.inputs()
        for control in ("auxiliary-valid", "contraction-valid", "noncontiguous-valid"):
            case = next(
                c for c in packet["cases"] if labels[c["id"]]["control"] == control
            )
            payload = module.critic_payload(case, evidence(case["source"]), False)
            self.assertEqual(payload["hints"], case["hints"])
        case = next(
            c
            for c in packet["cases"]
            if labels[c["id"]]["control"] == "contraction-valid"
        )
        self.assertEqual(
            module.source_tokens(case["source"]), ["Ich", "hab's", "gesehen"]
        )

    def test_bad_coverage_and_evidence_indices_fail_before_inference(self):
        packet, _ = module.inputs()
        case = packet["cases"][0]
        for hints in (case["hints"][:-1], case["hints"] + [case["hints"][0]]):
            with self.assertRaises(ValueError):
                module.critic_payload(
                    {**case, "hints": hints}, evidence(case["source"]), False
                )
        ev = evidence(case["source"])
        ev["relations"][0]["word_indices"] = [999]
        with self.assertRaises(ValueError):
            module.critic_payload(case, ev, False)
        with self.assertRaises(ValueError):
            module.linked_hints("Es Es", [{"words": ["Es"], "hint": "it"}])

    def test_guard_blocks_paid_and_reservation_ceiling_without_touching_ledger(self):
        from unittest.mock import patch, MagicMock

        guard = module.Guard(module.engine, module.Settings())
        with patch.object(module, "Session") as session:
            session.return_value.__enter__.return_value.exec.return_value.all.return_value = []
            for provider, model in [
                ("deepseek", "deepseek-flash"),
                ("openrouter", "paid:model"),
            ]:
                with self.assertRaises(module.ProviderBudgetExceeded):
                    guard.reserve(
                        provider, model, module.OWNER, "translation_review", 1, 1, 1
                    )
            call = MagicMock(tokens=1)
            session.return_value.__enter__.return_value.exec.return_value.all.return_value = (
                [call] * 64
            )
            with self.assertRaises(module.ProviderBudgetExceeded):
                guard.reserve(
                    "groq", "model", module.OWNER, "translation_review", 1, 1, 1
                )

    def test_runner_checkpoint_resume_and_requests_use_actual_contract(self):
        import asyncio
        from concurrent.futures import Future
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        captured = []

        class Service:
            _translation_prompt = staticmethod(module.LlmService._translation_prompt)
            _input_json = staticmethod(module.LlmService._input_json)

            def __init__(self, *args, **kwargs):
                self._prompts = {}

            def _submit(self, coroutine):
                future = Future()

                async def finish():
                    try:
                        future.set_result(await coroutine)
                    except Exception as exc:
                        future.set_exception(exc)

                asyncio.get_running_loop().create_task(finish())
                return future

            async def _source_evidence(self, prompt, owner):
                request = json.loads(prompt)
                captured.append(("source", request))
                from schemas.quality import SourceEvidence

                data = evidence(request["sentence"])
                data["source_meaning"] = "Candidate-blind source meaning"
                return (
                    SourceEvidence.model_validate(data),
                    SimpleNamespace(total_tokens=1),
                    "fake",
                )

            async def _execute(self, task, prompt, schema, owner, **kwargs):
                request = json.loads(prompt)
                captured.append(("critic", request))
                return (
                    schema.model_validate(
                        audit(
                            len(request["hints"]),
                            len(request["source_evidence"]["relations"]),
                        )
                    ),
                    SimpleNamespace(total_tokens=1),
                    "fake",
                )

            async def aclose(self):
                pass

        async def preflight(*args, **kwargs):
            pass

        async def check(directory):
            with (
                patch.object(
                    module,
                    "Settings",
                    return_value=module.Settings(
                        model_name="groq:openai/gpt-oss-120b",
                        structured_model_name="groq:openai/gpt-oss-120b",
                    ),
                ),
                patch.object(module, "RUN", Path(directory)),
                patch.object(module, "LlmService", Service),
                patch.object(module, "preflight_openrouter", preflight),
                patch.object(module, "ledger", return_value={}),
            ):
                await module.run(SimpleNamespace(live=True))
                self.assertEqual(sum(k == "source" for k, _ in captured), 7)
                self.assertEqual(sum(k == "critic" for k, _ in captured), 22)
                for kind, request in captured:
                    self.assertNotIn("expected", request)
                    if kind == "source":
                        self.assertNotIn("fixed_translation", request)
                        self.assertNotIn("hints", request)
                path = Path(directory) / "results.json"
                results = json.loads(path.read_text())
                target = next(r for r in results if "/" in r["key"])
                target["status"] = "unknown"
                module.save(path, results)
                captured.clear()
                await module.run(SimpleNamespace(live=True))
                self.assertEqual(captured, [])
                self.assertEqual(
                    next(
                        r
                        for r in json.loads(path.read_text())
                        if r["key"] == target["key"]
                    )["status"],
                    "unknown",
                )

        with TemporaryDirectory() as directory:
            asyncio.run(check(directory))
