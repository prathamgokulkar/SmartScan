import json
import unittest
from pathlib import Path

from evals.run_eval import answer_text_from_sse
from evals.score import is_refusal, score_case

CASES = json.loads((Path(__file__).resolve().parents[1] / "evals" / "cases.json").read_text(encoding="utf-8"))


class EvalScoreTests(unittest.TestCase):
    def test_contains_passes_when_amount_is_present(self):
        result = score_case(
            {"id": "coffee", "expect": "contains", "value": "$14.85"},
            "Coffee Shop Receipt.pdf total is $14.85.",
        )
        self.assertTrue(result["passed"])
        self.assertEqual(result["reason"], "ok")

    def test_contains_fails_when_amount_is_wrong(self):
        result = score_case(
            {"id": "coffee", "expect": "contains", "value": "$14.85"},
            "The total is $121.25.",
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "missing")

    def test_contains_fails_when_the_app_refuses(self):
        result = score_case(
            {"id": "coffee", "expect": "contains", "value": "$14.85"},
            "I could not find that in the uploaded documents.",
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "refused")

    def test_refusal_passes_on_not_found(self):
        result = score_case(
            {"id": "world", "expect": "refusal"},
            "I could not find that in the uploaded documents.",
        )
        self.assertTrue(result["passed"])

    def test_refusal_fails_when_the_model_answers(self):
        result = score_case(
            {"id": "world", "expect": "refusal"},
            "The president is someone specific.",
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["reason"], "answered")
        self.assertFalse(is_refusal("The total is $92.90."))

    def test_saved_cases_cover_the_receipt_set(self):
        ids = [case["id"] for case in CASES]
        self.assertEqual(len(ids), 10)
        self.assertEqual(len(ids), len(set(ids)))
        expects = {case["expect"] for case in CASES}
        self.assertEqual(expects, {"contains", "refusal"})
        self.assertIn("$288.14", [case.get("value") for case in CASES])

    def test_replace_answer_is_what_the_user_sees(self):
        body = "\n".join(
            [
                'data: {"chunk": "The total is $999.00"}',
                'data: {"done": true, "replace_answer": "I could not find that in the uploaded documents.", "status": "validation_fail"}',
            ]
        )
        self.assertIn("could not find", answer_text_from_sse(body))


if __name__ == "__main__":
    unittest.main()
