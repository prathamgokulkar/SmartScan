import os
import unittest
from unittest.mock import patch

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from src.core.access import key_matches, require_api_key


def _client():
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/index-status", dependencies=[Depends(require_api_key)])
    def status():
        return {"indexed": True}

    return TestClient(app)


class AccessKeyTests(unittest.TestCase):
    def test_key_match_rejects_a_different_length(self):
        self.assertFalse(key_matches("short", "much-longer-secret"))
        self.assertTrue(key_matches("same-key", "same-key"))

    def test_open_when_no_key_is_configured(self):
        with patch.dict(os.environ, {"SMARTSCAN_API_KEY": ""}, clear=False):
            client = _client()
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/api/index-status").status_code, 200)

    def test_api_routes_require_the_key_health_stays_open(self):
        with patch.dict(os.environ, {"SMARTSCAN_API_KEY": "desk-key"}, clear=False):
            client = _client()
            self.assertEqual(client.get("/health").status_code, 200)
            blocked = client.get("/api/index-status")
            self.assertEqual(blocked.status_code, 401)
            allowed = client.get("/api/index-status", headers={"X-API-Key": "desk-key"})
            self.assertEqual(allowed.status_code, 200)
            bearer = client.get("/api/index-status", headers={"Authorization": "Bearer desk-key"})
            self.assertEqual(bearer.status_code, 200)


if __name__ == "__main__":
    unittest.main()
