import json
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("GROQ_MODEL_NAME", "test-model")

from src.agents.qa_agent import (
    NO_MATCH_MESSAGE,
    _iter_answer_then_validation,
    apply_validation,
)


class FakeDoc:
    def __init__(self, page_content, source="invoice.pdf"):
        self.page_content = page_content
        self.metadata = {"source": source}


def _parse_sse(events):
    parsed = []
    for raw in events:
        if not raw.startswith("data: "):
            raise AssertionError(f"not sse: {raw!r}")
        parsed.append(json.loads(raw[len("data: ") :].strip()))
    return parsed


class PostAnswerValidationTests(unittest.TestCase):
    @patch("src.agents.qa_agent.validate_answer")
    def test_pass_keeps_answer(self, mock_validate):
        mock_validate.return_value = {
            "status": "PASS",
            "grounded": True,
            "supported_claims": 1,
            "unsupported_claims": 0,
            "issues": [],
            "deterministic_status": "PASS",
            "llm_status": "PASS",
            "error": None,
            "validation_latency": 0.01,
        }
        user_facing, result, done = apply_validation(
            "What is the invoice total?",
            "The invoice total is ₹84,500.",
            [FakeDoc("The invoice total is ₹84,500.")],
            ["invoice.pdf"],
        )
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(user_facing, "The invoice total is ₹84,500.")
        self.assertNotIn("replace_answer", done)
        self.assertEqual(done["validation"]["status"], "PASS")
        self.assertEqual(done["sources"], ["invoice.pdf"])

    @patch("src.agents.qa_agent.validate_answer")
    def test_fail_replaces_unsupported_answer(self, mock_validate):
        mock_validate.return_value = {
            "status": "FAIL",
            "grounded": False,
            "supported_claims": 0,
            "unsupported_claims": 1,
            "issues": ["The invoice total stated in the answer is not supported by the retrieved evidence."],
            "deterministic_status": "PASS",
            "llm_status": "FAIL",
            "error": None,
            "validation_latency": 0.01,
        }
        user_facing, result, done = apply_validation(
            "What is the invoice total?",
            "The invoice total is ₹94,500.",
            [FakeDoc("The invoice total is ₹84,500.")],
            ["invoice.pdf"],
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(user_facing, NO_MATCH_MESSAGE)
        self.assertEqual(done["replace_answer"], NO_MATCH_MESSAGE)
        self.assertEqual(done["status"], "validation_fail")
        self.assertEqual(done["sources"], [])

    @patch("src.agents.qa_agent.validate_answer")
    def test_review_keeps_answer(self, mock_validate):
        mock_validate.return_value = {
            "status": "REVIEW",
            "grounded": False,
            "supported_claims": 1,
            "unsupported_claims": 1,
            "issues": ["Payment date is not in the evidence."],
            "deterministic_status": "PASS",
            "llm_status": "REVIEW",
            "error": None,
            "validation_latency": 0.01,
        }
        user_facing, _result, done = apply_validation(
            "What is the total and date?",
            "The invoice total is ₹84,500 and it was paid on 6 Jan 2025.",
            [FakeDoc("The invoice total is ₹84,500.")],
            ["invoice.pdf"],
        )
        self.assertIn("₹84,500", user_facing)
        self.assertNotIn("replace_answer", done)
        self.assertEqual(done["validation"]["status"], "REVIEW")

    @patch("src.agents.qa_agent.validate_answer")
    def test_stream_finishes_then_emits_validation(self, mock_validate):
        mock_validate.return_value = {
            "status": "PASS",
            "grounded": True,
            "supported_claims": 1,
            "unsupported_claims": 0,
            "issues": [],
            "deterministic_status": "PASS",
            "llm_status": "PASS",
            "error": None,
            "validation_latency": 0.01,
        }
        events = _parse_sse(
            list(
                _iter_answer_then_validation(
                    ["The invoice ", "total is ₹84,500."],
                    "What is the invoice total?",
                    ["invoice.pdf"],
                    [FakeDoc("The invoice total is ₹84,500.")],
                )
            )
        )
        self.assertTrue(all("chunk" in event for event in events[:-1]))
        self.assertEqual(events[0]["chunk"], "The invoice ")
        self.assertEqual(events[1]["chunk"], "total is ₹84,500.")
        self.assertTrue(events[-1]["done"])
        self.assertEqual(events[-1]["status"], "ok")
        self.assertEqual(events[-1]["sources"], ["invoice.pdf"])
        self.assertEqual(events[-1]["validation"]["status"], "PASS")
        self.assertNotIn("chunk", events[-1])
        mock_validate.assert_called_once()


if __name__ == "__main__":
    unittest.main()
