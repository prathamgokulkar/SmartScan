"""Ask the running app the fixed receipt questions and print pass or fail.

Run from backend/ after those PDFs are indexed:

    python -m evals.run_eval

This does not upload files and does not change Qdrant.
"""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from evals.score import score_case

CASES_PATH = Path(__file__).with_name("cases.json")
DEFAULT_API = "http://localhost:8000"


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def answer_text_from_sse(body: str) -> str:
    """User-facing answer: replace_answer wins, otherwise the streamed chunks."""
    chunks: list[str] = []
    replacement = None
    for line in body.splitlines():
        if not line.startswith("data: "):
            continue
        payload = json.loads(line[6:].strip() or "{}")
        if payload.get("error"):
            raise RuntimeError(str(payload["error"]))
        if payload.get("chunk"):
            chunks.append(payload["chunk"])
        if payload.get("replace_answer"):
            replacement = payload["replace_answer"]
    if replacement is not None:
        return replacement
    return "".join(chunks)


def _api_headers() -> dict:
    headers = {"Content-Type": "application/json"}
    api_key = (os.getenv("SMARTSCAN_API_KEY") or "").strip().strip("\"'")
    if api_key:
        headers["X-API-Key"] = api_key
    return headers


def login(api_base: str, timeout: float) -> str:
    username = (os.getenv("EVAL_USERNAME") or "").strip()
    password = os.getenv("EVAL_PASSWORD") or ""
    if not username or not password:
        raise RuntimeError(
            "Set EVAL_USERNAME and EVAL_PASSWORD to the account whose PDFs are indexed."
        )
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}/api/login",
        data=json.dumps({"username": username, "password": password}).encode("utf-8"),
        headers=_api_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            "Eval sign-in failed. Use the account that indexed the PDFs."
        ) from exc
    token = (body.get("token") or "").strip()
    if not token:
        raise RuntimeError("Eval sign-in did not return a token.")
    return token


def ask(question: str, api_base: str, timeout: float, token: str) -> str:
    headers = _api_headers()
    headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{api_base.rstrip('/')}/api/query",
        data=json.dumps({"question": question, "chat_history": []}).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return answer_text_from_sse(response.read().decode("utf-8"))


def main() -> int:
    api_base = os.getenv("EVAL_API_URL", DEFAULT_API)
    timeout = float(os.getenv("EVAL_TIMEOUT_SECONDS", "90"))
    cases = load_cases()
    passed = 0
    token = login(api_base, timeout)
    print(f"Eval: {len(cases)} cases against {api_base}")
    for case in cases:
        started = time.perf_counter()
        try:
            answer = ask(case["question"], api_base, timeout, token)
            result = score_case(case, answer)
        except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as exc:
            result = {
                "id": case.get("id"),
                "passed": False,
                "reason": "request_failed",
                "expect": case.get("expect"),
                "value": case.get("value") or "",
                "answer": str(exc),
            }
        elapsed = time.perf_counter() - started
        mark = "PASS" if result["passed"] else "FAIL"
        if result["passed"]:
            passed += 1
        print(f"{mark}  {elapsed:5.1f}s  {result['id']}")
        if not result["passed"]:
            if result.get("value"):
                print(f"      expected {result['expect']}: {result['value']}")
            else:
                print(f"      expected {result['expect']}")
            print(f"      reason: {result['reason']}")
            preview = " ".join(result["answer"].split())
            if len(preview) > 180:
                preview = preview[:180] + "..."
            print(f"      got: {preview}")
    print(f"{passed}/{len(cases)} passed")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
