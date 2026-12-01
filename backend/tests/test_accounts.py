import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi import HTTPException


class AccountTests(unittest.TestCase):
    def setUp(self):
        self._old_db = os.environ.get("SMARTSCAN_ACCOUNTS_DB")
        self._old_secret = os.environ.get("SMARTSCAN_TOKEN_SECRET")
        handle, self.db_path = tempfile.mkstemp(suffix=".sqlite")
        os.close(handle)
        os.environ["SMARTSCAN_ACCOUNTS_DB"] = self.db_path
        os.environ["SMARTSCAN_TOKEN_SECRET"] = "test-secret"
        from src.core import accounts

        accounts.reset_security_state()
        self.accounts = accounts

    def tearDown(self):
        self.accounts.reset_security_state()
        if self._old_db is None:
            os.environ.pop("SMARTSCAN_ACCOUNTS_DB", None)
        else:
            os.environ["SMARTSCAN_ACCOUNTS_DB"] = self._old_db
        if self._old_secret is None:
            os.environ.pop("SMARTSCAN_TOKEN_SECRET", None)
        else:
            os.environ["SMARTSCAN_TOKEN_SECRET"] = self._old_secret
        try:
            Path(self.db_path).unlink(missing_ok=True)
        except PermissionError:
            pass

    def test_two_people_get_different_sessions(self):
        ada = self.accounts.register_user("ada", "password-1")
        grace = self.accounts.register_user("grace", "password-2")
        self.assertNotEqual(ada["id"], grace["id"])
        self.assertEqual(self.accounts.user_from_token(self.accounts.issue_token(ada))["username"], "ada")
        self.assertEqual(self.accounts.user_from_token(self.accounts.issue_token(grace))["username"], "grace")

    def test_duplicate_username_is_rejected_ignoring_case(self):
        self.accounts.register_user("Ada", "password-1")
        with self.assertRaises(HTTPException) as raised:
            self.accounts.register_user("ada", "password-2")
        self.assertEqual(raised.exception.status_code, 409)

    def test_missing_user_and_wrong_password_look_the_same(self):
        self.accounts.register_user("ada", "password-1")
        for name, password in (("ada", "wrong-password"), ("nobody", "password-1")):
            with self.assertRaises(HTTPException) as raised:
                self.accounts.authenticate(name, password)
            self.assertEqual(raised.exception.status_code, 401)
            self.assertEqual(raised.exception.detail, "Incorrect username or password.")

    def test_too_many_wrong_passwords_pause_the_name(self):
        self.accounts.register_user("ada", "password-1")
        for _ in range(7):
            with self.assertRaises(HTTPException) as raised:
                self.accounts.authenticate("ada", "wrong-password")
            self.assertEqual(raised.exception.status_code, 401)
        with self.assertRaises(HTTPException) as raised:
            self.accounts.authenticate("ada", "wrong-password")
        self.assertEqual(raised.exception.status_code, 429)

    def test_tampered_and_expired_tokens_are_rejected(self):
        user = self.accounts.register_user("ada", "password-1")
        token = self.accounts.issue_token(user)
        flipped = token[:-1] + ("a" if token[-1] != "a" else "b")
        self.assertIsNone(self.accounts.user_from_token(flipped))
        self.assertIsNone(self.accounts.user_from_token("nope.1.sig"))
        with patch("src.core.accounts.time.time", return_value=1_000):
            expired = self.accounts.issue_token(user)
        with patch("src.core.accounts.time.time", return_value=1_000 + 15 * 24 * 60 * 60):
            self.assertIsNone(self.accounts.user_from_token(expired))

    def test_cache_and_search_stay_on_one_account(self):
        from src.agents import qa_agent
        from src.core import cache

        cache.cache_response("account isolation question", "only-ada", "1")
        self.assertIsNone(cache.get_cached_response("account isolation question", "2"))
        self.assertEqual(cache.get_cached_response("account isolation question", "1"), "only-ada")
        scope = qa_agent._scope_filter("7", ["receipt.pdf"])
        self.assertEqual([item.key for item in scope.must], ["metadata.user_id", "metadata.source"])

    def test_index_outage_does_not_pretend_the_account_is_empty(self):
        from src.agents import qa_agent
        from src.core.vector_store_client import IndexUnavailable

        with patch.object(qa_agent, "get_vector_store_client", return_value=MagicMock()), patch.object(
            qa_agent, "user_point_count", side_effect=IndexUnavailable("down")
        ):
            events = "".join(qa_agent.stream_answer_query("total", user_id="4"))
        self.assertIn("document index is unavailable", events)
        self.assertNotIn("Upload a PDF", events)

    def test_model_failure_hides_the_exception(self):
        from src.agents import qa_agent

        class BoomChain:
            def stream(self, *_args, **_kwargs):
                raise RuntimeError("secret-model-traceback api_key=gsk_test")

        with patch.object(qa_agent, "get_vector_store_client", return_value=MagicMock()), patch.object(
            qa_agent, "indexed_document_count", return_value=2
        ), patch.object(qa_agent, "extract_file_filters", return_value=[]), patch.object(
            qa_agent, "_early_exit_message", return_value=None
        ), patch.object(qa_agent, "_qa_llm", return_value=MagicMock()), patch.object(
            qa_agent, "create_history_aware_retriever", return_value=MagicMock()
        ), patch.object(qa_agent, "create_stuff_documents_chain", return_value=MagicMock()), patch.object(
            qa_agent, "create_retrieval_chain", return_value=BoomChain()
        ):
            events = "".join(qa_agent.stream_answer_query("payment date"))
        self.assertNotIn("gsk_test", events)
        self.assertNotIn("secret-model-traceback", events)
        self.assertIn("answer service is unavailable", events)


if __name__ == "__main__":
    unittest.main()
