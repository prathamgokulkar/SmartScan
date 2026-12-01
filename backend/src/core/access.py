"""Optional server key in front of every API route.

The browser sends it as X-API-Key. Authorization Bearer is the person's
login token. A Bearer value is accepted as the server key only when it
matches that key, which keeps an old one-user client working.
"""

import hmac
import os

from fastapi import Header, HTTPException


def configured_api_key() -> str:
    return (os.getenv("SMARTSCAN_API_KEY") or "").strip().strip("\"'")


def key_matches(provided: str, expected: str) -> bool:
    if not expected or not provided or len(provided) != len(expected):
        return False
    return hmac.compare_digest(provided, expected)


def require_api_key(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    expected = configured_api_key()
    if not expected:
        return
    provided = (x_api_key or "").strip()
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    if not key_matches(provided, expected):
        raise HTTPException(status_code=401, detail="Missing or incorrect API key.")
