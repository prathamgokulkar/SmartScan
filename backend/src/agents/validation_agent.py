import json
import re
import time
from typing import Any

from langchain_groq import ChatGroq

from src.core import ls_tracing
from src.core.config import groq_model_kwargs, groq_model_name, groq_timeout_seconds
MAX_EVIDENCE_CHARS = 1500
MAX_EVIDENCE_CHUNKS = 8

REFUSAL_NEEDLES = (
    "could not find",
    "not in the uploaded",
    "not find that in",
    "do not have any indexed",
    "does not contain",
    "doesn't contain",
    "not present in the",
)

FILENAME_RE = re.compile(r"[\w.\- ]+\.(?:pdf|txt|png|jpg|jpeg|docx)", re.I)


def _is_refusal(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    return any(needle in t for needle in REFUSAL_NEEDLES)


def _doc_text(doc: Any) -> str:
    return (getattr(doc, "page_content", None) or "").strip()


def _doc_source(doc: Any) -> str:
    metadata = getattr(doc, "metadata", None) or {}
    if isinstance(metadata, dict):
        return str(metadata.get("source") or "").strip()
    return ""


def _usable_documents(documents: list | None) -> list:
    docs = documents or []
    return [doc for doc in docs if _doc_text(doc)]


def _parse_validation_payload(content: str) -> dict:
    text = (content or "").strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON object could be found in the LLM response.")
    return json.loads(match.group(0))


def _coerce_int(value, default=0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _apply_claim_policy(status: str, supported: int, unsupported: int) -> str:
    if supported >= 1 and unsupported >= 1:
        return "REVIEW"
    if supported == 0 and unsupported >= 1:
        return "FAIL"
    if status in {"PASS", "REVIEW", "FAIL"}:
        return status
    return "REVIEW"


def _normalize_llm_result(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Validation payload must be an object.")

    raw_status = str(payload.get("status") or "").strip().upper()
    if raw_status in {"PASSED", "OK", "TRUE"}:
        raw_status = "PASS"
    if raw_status in {"FAILED", "FALSE"}:
        raw_status = "FAIL"

    if "is_supported" in payload and raw_status not in {"PASS", "REVIEW", "FAIL"}:
        flag = payload.get("is_supported")
        if isinstance(flag, str):
            flag = flag.strip().lower() in {"true", "1", "yes"}
        raw_status = "PASS" if flag else "FAIL"

    if raw_status not in {"PASS", "REVIEW", "FAIL"}:
        raise ValueError("Validation payload is missing a usable status.")

    supported = _coerce_int(payload.get("supported_claims"), 0)
    unsupported = _coerce_int(payload.get("unsupported_claims"), 0)
    if payload.get("grounded") is True and supported == 0 and unsupported == 0:
        supported = 1
    if payload.get("grounded") is False and unsupported == 0 and raw_status == "FAIL":
        unsupported = 1

    status = _apply_claim_policy(raw_status, supported, unsupported)
    issues = payload.get("issues")
    if not isinstance(issues, list):
        reason = payload.get("reasoning")
        issues = [reason] if reason else []
    issues = [str(item) for item in issues if str(item).strip()]

    grounded = status == "PASS" or (
        payload.get("grounded") is True and status != "FAIL" and unsupported == 0
    )
    if status == "FAIL":
        grounded = False
    elif status == "PASS":
        grounded = True

    return {
        "status": status,
        "grounded": grounded,
        "supported_claims": supported,
        "unsupported_claims": unsupported,
        "issues": issues,
        "error": None,
    }


def _format_evidence(documents: list) -> str:
    blocks = []
    for index, doc in enumerate(_usable_documents(documents)[:MAX_EVIDENCE_CHUNKS], start=1):
        source = _doc_source(doc) or f"chunk-{index}"
        text = _doc_text(doc)[:MAX_EVIDENCE_CHARS]
        blocks.append(f"[{index}] source={source}\n{text}")
    return "\n\n---\n\n".join(blocks) if blocks else "(none)"


def _public_result(
    status: str,
    *,
    grounded: bool,
    supported_claims: int = 0,
    unsupported_claims: int = 0,
    issues: list[str] | None = None,
    deterministic_status: str | None = None,
    llm_status: str | None = None,
    skipped_llm: bool = False,
    error: str | None = None,
    validation_latency: float = 0.0,
) -> dict:
    return {
        "status": status,
        "grounded": grounded,
        "supported_claims": supported_claims,
        "unsupported_claims": unsupported_claims,
        "issues": issues or [],
        "deterministic_status": deterministic_status or status,
        "llm_status": llm_status,
        "skipped_llm": skipped_llm,
        "error": error,
        "validation_latency": round(validation_latency, 4),
    }


def run_deterministic_checks(question: str, answer: str, documents: list | None) -> dict:
    issues = []
    answer_text = answer or ""
    usable = _usable_documents(documents)

    if not answer_text.strip():
        return _public_result(
            "FAIL",
            grounded=False,
            issues=["Answer is empty."],
            skipped_llm=True,
        )

    if _is_refusal(answer_text):
        return _public_result(
            "PASS",
            grounded=True,
            supported_claims=0,
            issues=[],
            skipped_llm=True,
        )

    if not usable:
        return _public_result(
            "FAIL",
            grounded=False,
            issues=["Generated an answer with no retrieved evidence."],
            skipped_llm=True,
        )

    known_sources = { _doc_source(doc).lower() for doc in usable if _doc_source(doc) }
    cited = { match.group(0).strip().lower() for match in FILENAME_RE.finditer(answer_text) }
    unknown = sorted(name for name in cited if name not in known_sources)
    if unknown:
        issues.append("Answer cites files that are not in the retrieved evidence.")

    stripped = answer_text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
            if not isinstance(parsed, dict):
                return _public_result(
                    "FAIL",
                    grounded=False,
                    issues=["Structured answer is not a JSON object."],
                    skipped_llm=True,
                )
        except json.JSONDecodeError:
            return _public_result(
                "FAIL",
                grounded=False,
                issues=["Structured answer is invalid JSON."],
                skipped_llm=True,
            )

    status = "REVIEW" if issues else "PASS"
    return _public_result(
        status,
        grounded=status == "PASS",
        issues=issues,
        skipped_llm=False,
    )


def validate_answer_with_llm(question: str, answer: str, documents: list | None = None) -> dict:
    print("--- Validation Agent: Starting grounding check... ---")
    evidence = _format_evidence(documents or [])
    prompt = f"""You are a grounding validator for a document Q&A system.

Judge whether the important factual claims in GENERATED ANSWER are supported by RETRIEVED EVIDENCE.
Do not answer the user's question.
Do not rewrite the answer.
Do not comment on OCR quality. Treat the retrieved evidence as the source of truth.

QUESTION:
{question}

GENERATED ANSWER:
{answer}

RETRIEVED EVIDENCE:
{evidence}

Respond ONLY with JSON (no tools, no function calls):
{{
  "status": "PASS" | "REVIEW" | "FAIL",
  "grounded": true | false,
  "supported_claims": <integer>,
  "unsupported_claims": <integer>,
  "issues": ["short issue if any"]
}}

Rules:
- PASS: all important claims are supported.
- REVIEW: some claims are supported and some are not, or the support is ambiguous.
- FAIL: important claims are unsupported or evidence does not support the answer.
"""

    try:
        validation_llm = ChatGroq(
            model_name=groq_model_name(),
            temperature=0.0,
            timeout=groq_timeout_seconds(),
            max_retries=0,
            model_kwargs=groq_model_kwargs(),
        )
        response = validation_llm.invoke(prompt)
        payload = _parse_validation_payload(getattr(response, "content", "") or "")
        result = _normalize_llm_result(payload)
        usage = getattr(response, "usage_metadata", None)
        if usage:
            result["token_usage"] = dict(usage) if not isinstance(usage, dict) else usage
        print(f"Validation Agent: Result: {result['status']}")
        return result
    except Exception as e:
        print(f"!!!!!! ERROR in Validation Agent: {e} !!!!!!")
        return _public_result(
            "FAIL",
            grounded=False,
            issues=["Validation process failed due to a parser or model error."],
            llm_status="FAIL",
            skipped_llm=False,
            error=str(e),
        )


def validate_answer(question: str, answer: str, documents: list | None = None) -> dict:
    started = time.time()
    evidence_chunks = len(_usable_documents(documents))
    with ls_tracing.validation_scope():
      with ls_tracing.span(
          "validation",
          metadata={"operation": "query", "evidence_chunks": evidence_chunks},
          tags=["query", "validation"],
      ) as validation_run:
        with ls_tracing.span(
            "deterministic_validation",
            metadata={"operation": "query"},
            tags=["query", "validation"],
        ) as deterministic_run:
            det_started = time.perf_counter()
            deterministic = run_deterministic_checks(question, answer, documents)
            ls_tracing.set_outputs(
                deterministic_run,
                {
                    "status": deterministic["status"],
                    "check_count": 1,
                    "issue_count": len(deterministic.get("issues") or []),
                    "skipped_llm": bool(deterministic.get("skipped_llm")),
                    "latency_seconds": round(time.perf_counter() - det_started, 4),
                },
            )

        deterministic["deterministic_status"] = deterministic["status"]
        deterministic["validation_latency"] = round(time.time() - started, 4)

        if deterministic["status"] == "FAIL" or deterministic.get("skipped_llm"):
            deterministic["llm_status"] = None
            with ls_tracing.span(
                "grounding_validation",
                metadata={"operation": "query", "skipped": True},
                tags=["query", "validation"],
            ) as grounding_run:
                ls_tracing.set_outputs(
                    grounding_run,
                    {
                        "skipped": True,
                        "reason": "deterministic FAIL or refusal",
                        "status": None,
                        "latency_seconds": 0.0,
                    },
                )
            if deterministic["status"] == "FAIL":
                ls_tracing.mark_error(validation_run, "deterministic validation FAIL")
            ls_tracing.set_outputs(
                validation_run,
                {
                    "status": deterministic["status"],
                    "check_count": 1,
                "evidence_chunks": evidence_chunks,
                "skipped_llm": True,
                "latency_seconds": deterministic["validation_latency"],
                },
            )
            return deterministic

        llm_started = time.time()
        with ls_tracing.span(
            "grounding_validation",
            "llm",
            metadata={"operation": "query", "evidence_chunks": evidence_chunks},
            tags=["query", "validation"],
        ) as grounding_run:
            llm_result = validate_answer_with_llm(question, answer, documents)
            if llm_result.get("error"):
                ls_tracing.mark_error(grounding_run, llm_result["error"])
            outputs = {
                "status": llm_result.get("status"),
                "grounded": llm_result.get("grounded"),
                "supported_claims": llm_result.get("supported_claims", 0),
                "unsupported_claims": llm_result.get("unsupported_claims", 0),
                "issue_count": len(llm_result.get("issues") or []),
                "evidence_chunks": evidence_chunks,
            }
            if llm_result.get("token_usage"):
                outputs["token_usage"] = llm_result["token_usage"]
            outputs["latency_seconds"] = round(time.time() - llm_started, 4)
            ls_tracing.set_outputs(grounding_run, outputs)
        llm_latency = time.time() - llm_started

        merged_issues = list(dict.fromkeys(deterministic.get("issues", []) + llm_result.get("issues", [])))
        status = llm_result["status"]
        if deterministic["status"] == "REVIEW" and status == "PASS":
            status = "REVIEW"

        result = _public_result(
            status,
            grounded=llm_result.get("grounded", status == "PASS"),
            supported_claims=llm_result.get("supported_claims", 0),
            unsupported_claims=llm_result.get("unsupported_claims", 0),
            issues=merged_issues,
            deterministic_status=deterministic["status"],
            llm_status=llm_result.get("status"),
            skipped_llm=False,
            error=llm_result.get("error"),
            validation_latency=time.time() - started,
        )
        result["llm_latency"] = round(llm_latency, 4)
        if status == "FAIL" or result.get("error"):
            ls_tracing.mark_error(validation_run, result.get("error") or "grounding validation FAIL")
        ls_tracing.set_outputs(
            validation_run,
            {
                "status": status,
                "check_count": 2,
                "evidence_chunks": evidence_chunks,
                "skipped_llm": False,
                "latency_seconds": result["validation_latency"],
            },
        )
        return result
