"""Score an answer against one eval case. This file does not call a model."""

REFUSAL_NEEDLES = (
    "could not find",
    "not in the uploaded",
    "not find that in",
    "do not have any indexed",
    "does not contain",
    "doesn't contain",
    "not present in the",
    "not supported by the indexed",
)


def is_refusal(answer: str) -> bool:
    text = (answer or "").strip().lower()
    return any(needle in text for needle in REFUSAL_NEEDLES)


def score_case(case: dict, answer: str) -> dict:
    """Return whether this answer satisfies the case.

    contains: the expected amount or file name is in the answer, and the
    answer is not a refusal.
    refusal: the answer says the fact is not in the uploaded documents.
    """
    expect = case.get("expect")
    value = case.get("value") or ""
    text = answer or ""
    if expect == "contains":
        found = value.lower() in text.lower()
        refused = is_refusal(text)
        passed = found and not refused
        reason = "ok" if passed else ("refused" if refused else "missing")
    elif expect == "refusal":
        passed = is_refusal(text)
        reason = "ok" if passed else "answered"
    else:
        passed = False
        reason = "unknown_expect"
    return {
        "id": case.get("id"),
        "passed": passed,
        "reason": reason,
        "expect": expect,
        "value": value,
        "answer": text,
    }
