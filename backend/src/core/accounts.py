"""Local accounts. Each person gets their own documents on one server."""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import Header, HTTPException

_USERNAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$")
_TOKEN_DAYS = 14
_ATTEMPT_WINDOW_SECONDS = 600
_MAX_LOGIN_FAILURES = 8
_MAX_REGISTRATIONS = 20
_DUMMY_SALT = "ab" * 16
_failures: dict[str, list[float]] = {}


def accounts_db_path() -> Path:
    override = (os.getenv("SMARTSCAN_ACCOUNTS_DB") or "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "data" / "accounts.sqlite"


def reset_security_state() -> None:
    """Test helper. A running server keeps attempt counters in memory."""
    _failures.clear()


def _secret() -> bytes:
    env = (os.getenv("SMARTSCAN_TOKEN_SECRET") or "").strip()
    if env:
        return env.encode("utf-8")
    path = accounts_db_path().parent / "token_secret"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip().encode("utf-8")


@contextmanager
def _connect():
    path = accounts_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS users_username_nocase
            ON users(username COLLATE NOCASE)
            """
        )
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _busy(exc: sqlite3.OperationalError) -> HTTPException:
    print(f"Accounts database is busy: {exc}")
    return HTTPException(status_code=503, detail="Accounts are busy. Try again in a moment.")


def _hash_password(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000)
    return digest.hex()


def _check_username(username: str) -> str:
    name = (username or "").strip()
    if not _USERNAME.match(name):
        raise HTTPException(
            status_code=400,
            detail="Username must be 3-32 letters, numbers, dots, or dashes.",
        )
    return name


def _check_password(password: str) -> str:
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise HTTPException(status_code=400, detail="Password must be 8-128 characters.")
    return password


def _prune(bucket: str) -> list[float]:
    now = time.time()
    hits = [stamp for stamp in _failures.get(bucket, []) if now - stamp < _ATTEMPT_WINDOW_SECONDS]
    _failures[bucket] = hits
    return hits


def _locked(bucket: str, limit: int) -> None:
    if len(_prune(bucket)) >= limit:
        raise HTTPException(
            status_code=429,
            detail="Too many attempts. Wait a few minutes and try again.",
        )


def _record(bucket: str) -> None:
    hits = _prune(bucket)
    hits.append(time.time())
    _failures[bucket] = hits


def register_user(username: str, password: str) -> dict:
    name = _check_username(username)
    secret = _check_password(password)
    _locked("register:*", _MAX_REGISTRATIONS)
    salt = secrets.token_hex(16)
    digest = _hash_password(secret, salt)
    try:
        with _connect() as connection:
            cursor = connection.execute(
                "INSERT INTO users (username, password_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                (name, digest, salt, time.time()),
            )
            user_id = int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="That username is already taken.")
    except sqlite3.OperationalError as exc:
        raise _busy(exc)
    _record("register:*")
    return {"id": str(user_id), "username": name}


def authenticate(username: str, password: str) -> dict:
    name = (username or "").strip()
    bucket = f"login:{name.lower()}"
    _locked(bucket, _MAX_LOGIN_FAILURES)
    if not isinstance(password, str) or len(password) > 128:
        raise HTTPException(status_code=401, detail="Incorrect username or password.")
    try:
        with _connect() as connection:
            row = connection.execute(
                "SELECT id, username, password_hash, salt FROM users WHERE username = ? COLLATE NOCASE",
                (name,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        raise _busy(exc)
    salt = row["salt"] if row is not None else _DUMMY_SALT
    digest = _hash_password(password or "", salt)
    expected = row["password_hash"] if row is not None else _hash_password("not-a-real-password", _DUMMY_SALT)
    if row is None or not hmac.compare_digest(digest, expected):
        _record(bucket)
        if len(_prune(bucket)) >= _MAX_LOGIN_FAILURES:
            raise HTTPException(
                status_code=429,
                detail="Too many attempts. Wait a few minutes and try again.",
            )
        raise HTTPException(status_code=401, detail="Incorrect username or password.")
    _failures.pop(bucket, None)
    return {"id": str(row["id"]), "username": row["username"]}


def issue_token(user: dict) -> str:
    expires = int(time.time()) + _TOKEN_DAYS * 24 * 60 * 60
    body = f"{user['id']}.{expires}"
    signature = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def user_from_token(token: str) -> dict | None:
    parts = (token or "").split(".")
    if len(parts) != 3:
        return None
    user_id, expires, signature = parts
    if not user_id.isdigit():
        return None
    body = f"{user_id}.{expires}"
    expected = hmac.new(_secret(), body.encode("utf-8"), hashlib.sha256).hexdigest()
    if len(signature) != len(expected) or not hmac.compare_digest(signature, expected):
        return None
    try:
        if int(expires) < time.time():
            return None
    except ValueError:
        return None
    try:
        with _connect() as connection:
            row = connection.execute(
                "SELECT id, username FROM users WHERE id = ?",
                (int(user_id),),
            ).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    return {"id": str(row["id"]), "username": row["username"]}


def require_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Sign in required.")
    user = user_from_token(authorization[7:].strip())
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in required.")
    return user
