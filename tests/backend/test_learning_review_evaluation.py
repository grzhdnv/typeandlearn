"""Offline correctness of reviewer scoring and blinding; never calls a provider."""
import json
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))
from evaluate_learning_review import review_input, summarize


class LearningReviewEvaluationTests(unittest.TestCase):
    def test_false_accepts_and_false_rejects_have_separate_denominators(self):
        rows = [{"expected_approved": True, "approved": True},
                {"expected_approved": True, "approved": False},
                {"expected_approved": False, "approved": True},
                {"expected_approved": False, "approved": False},
                {"expected_approved": False, "approved": False},
                {"expected_approved": False, "approved": None}]
        scores = summarize(rows)
        self.assertEqual(scores["completed"], 5)
        self.assertEqual(scores["unavailable"], 1)
        self.assertEqual(scores["false_accepts"], 1)
        self.assertEqual(scores["false_rejects"], 1)
        self.assertEqual(scores["error_detection_rate"], 2 / 3)
        self.assertEqual(scores["valid_acceptance_rate"], 1 / 2)

    def test_missing_labels_never_become_a_pass_or_fail(self):
        scores = summarize([{"expected_approved": False, "error_type": "Unavailable"}])
        self.assertEqual(scores["completed"], 0)
        self.assertIsNone(scores["error_detection_rate"])
        self.assertIsNone(scores["valid_acceptance_rate"])

    def test_reviewer_input_hides_labels_reference_and_generator_rationales(self):
        case = {"language": "German", "source": "Synthetic source", "reference_translation": "SECRET reference"}
        variant = {"expected_approved": False, "variant": "SECRET mutation", "candidate": {
            "translation": "Candidate", "translation_hints": [{"words": ["Synthetic"], "hint": "Meaning",
                "reason": "SECRET rationale", "kind": "construction"}]}}
        payload = review_input(case, variant)
        self.assertNotIn("SECRET", payload)
        self.assertNotIn("expected_approved", payload)
        parsed = json.loads(payload)
        self.assertIsInstance(parsed["task_input"], dict)
        self.assertEqual(parsed["task_input"]["sentence"], "Synthetic source")
        self.assertEqual(parsed["candidate"]["translation"], "Candidate")
        self.assertEqual(parsed["candidate"]["hints"], [{"hint_index": 0, "words": ["Synthetic"], "hint": "Meaning"}])

    def test_paid_evaluation_requires_explicit_opt_in(self):
        from evaluation_policy import require_paid_opt_in
        require_paid_opt_in("groq:openai/gpt-oss-120b", False)
        with self.assertRaises(ValueError):
            require_paid_opt_in("deepseek:deepseek-flash", False)
        require_paid_opt_in("deepseek:deepseek-flash", True)

    def test_disputed_labels_are_not_counted_as_false_accepts_or_false_rejects(self):
        scores = summarize([{"expected_approved": None, "approved": True},
                            {"expected_approved": None, "approved": False},
                            {"expected_approved": True, "approved": True},
                            {"expected_approved": False, "approved": False}])
        self.assertEqual(scores["unadjudicated_candidates"], 2)
        self.assertEqual(scores["completed"], 4)
        self.assertEqual(scores["accurate_candidates"], 1)
        self.assertEqual(scores["defective_candidates"], 1)
        self.assertEqual(scores["false_accepts"], 0)
        self.assertEqual(scores["false_rejects"], 0)
        self.assertEqual(scores["error_detection_rate"], 1)
        self.assertEqual(scores["valid_acceptance_rate"], 1)
