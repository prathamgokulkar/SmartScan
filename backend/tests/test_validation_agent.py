import os
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("GROQ_MODEL_NAME", "test-model")

from src.agents.validation_agent import (
    _normalize_llm_result,
    _parse_validation_payload,
    run_deterministic_checks,
    validate_answer,
    validate_answer_with_llm,
)


class FakeDoc:
    def __init__(self, page_content, source="invoice.pdf"):
        self.page_content = page_content
        self.metadata = {"source": source}


class ValidationAgentTests(unittest.TestCase):
    def test_parse_json_from_prose(self):
        payload = _parse_validation_payload(
            'Sure.\n{"status": "PASS", "grounded": true, "supported_claims": 1, "unsupported_claims": 0, "issues": []}\n'
        )
        self.assertEqual(payload["status"], "PASS")

    def test_normalize_claim_policy_review(self):
        result = _normalize_llm_result(
            {
                "status": "PASS",
                "grounded": True,
                "supported_claims": 2,
                "unsupported_claims": 1,
                "issues": ["Vendor is extra."],
            }
        )
        self.assertEqual(result["status"], "REVIEW")

    def test_empty_answer_fails_without_llm(self):
        with patch("src.agents.validation_agent.ChatGroq") as mock_groq:
            result = run_deterministic_checks(
                "What is the total?",
                "   ",
                [FakeDoc("The invoice total is ₹84,500.")],
            )
            self.assertEqual(result["status"], "FAIL")
            mock_groq.assert_not_called()

    @patch("src.agents.validation_agent.ChatGroq")
    def test_supported_answer_passes(self, mock_groq):
        mock_groq.return_value.invoke.return_value = MagicMock(
            content='{"status":"PASS","grounded":true,"supported_claims":1,"unsupported_claims":0,"issues":[]}'
        )
        result = validate_answer(
            "What is the invoice total?",
            "The invoice total is ₹84,500.",
            [FakeDoc("The invoice total is ₹84,500.")],
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["grounded"])
        mock_groq.assert_called_once()

    @patch("src.agents.validation_agent.ChatGroq")
    def test_unsupported_claim_fails(self, mock_groq):
        mock_groq.return_value.invoke.return_value = MagicMock(
            content='{"status":"FAIL","grounded":false,"supported_claims":0,"unsupported_claims":1,"issues":["The invoice total stated in the answer is not supported by the retrieved evidence."]}'
        )
        result = validate_answer(
            "What is the invoice total?",
            "The invoice total is ₹94,500.",
            [FakeDoc("The invoice total is ₹84,500.")],
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(result["grounded"])
        self.assertGreaterEqual(result["unsupported_claims"], 1)

    def test_missing_evidence_fails_without_llm(self):
        with patch("src.agents.validation_agent.ChatGroq") as mock_groq:
            result = validate_answer(
                "What is the invoice total?",
                "The invoice total is ₹84,500.",
                [],
            )
            self.assertEqual(result["status"], "FAIL")
            self.assertTrue(result["skipped_llm"])
            mock_groq.assert_not_called()

    def test_empty_answer_fails_orchestrator_without_llm(self):
        with patch("src.agents.validation_agent.ChatGroq") as mock_groq:
            result = validate_answer("What is the total?", "", [FakeDoc("₹84,500")])
            self.assertEqual(result["status"], "FAIL")
            mock_groq.assert_not_called()

    @patch("src.agents.validation_agent.ChatGroq")
    def test_partial_support_is_review(self, mock_groq):
        mock_groq.return_value.invoke.return_value = MagicMock(
            content='{"status":"PASS","grounded":true,"supported_claims":1,"unsupported_claims":1,"issues":["Payment date is not in the evidence."]}'
        )
        result = validate_answer(
            "What is the total and date?",
            "The invoice total is ₹84,500 and it was paid on 6 Jan 2025.",
            [FakeDoc("The invoice total is ₹84,500.")],
        )
        self.assertEqual(result["status"], "REVIEW")

    @patch("src.agents.validation_agent.ChatGroq")
    def test_malformed_llm_response_is_fail(self, mock_groq):
        mock_groq.return_value.invoke.return_value = MagicMock(
            content="I cannot produce JSON right now."
        )
        result = validate_answer_with_llm(
            "What is the total?",
            "The invoice total is ₹84,500.",
            [FakeDoc("The invoice total is ₹84,500.")],
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(result["grounded"])
        self.assertTrue(result["error"])


if __name__ == "__main__":
    unittest.main()
