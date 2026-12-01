import json
import os
from datetime import datetime

LOG_DIR = "logs"
TRACE_FILE = os.path.join(LOG_DIR, "traces.jsonl")

os.makedirs(LOG_DIR, exist_ok=True)


def log_trace(
    query: str,
    retrieved_docs: list,
    answer: str,
    latency: float,
    validation_latency: float | None = None,
    deterministic_status: str | None = None,
    llm_status: str | None = None,
    final_status: str | None = None,
    retrieved_chunk_count: int | None = None,
    answer_length: int | None = None,
    validation_error: str | None = None,
):
    """
    Logs a RAG execution trace to a JSONL file.
    """
    docs_info = []
    if retrieved_docs:
        for doc in retrieved_docs:
            content = getattr(doc, "page_content", "") or ""
            metadata = getattr(doc, "metadata", None) or {}
            source = metadata.get("source", "unknown") if isinstance(metadata, dict) else "unknown"
            docs_info.append({
                "content_snippet": content[:100] + ("..." if len(content) > 100 else ""),
                "source": source,
            })

    chunk_count = retrieved_chunk_count
    if chunk_count is None:
        chunk_count = len(retrieved_docs or [])

    trace = {
        "timestamp": datetime.now().isoformat(),
        "latency_seconds": round(latency, 4),
        "query": query,
        "retrieved_docs": docs_info,
        "answer_length": answer_length if answer_length is not None else len(answer or ""),
        "retrieved_chunk_count": chunk_count,
        "validation": {
            "latency_seconds": round(validation_latency, 4) if validation_latency is not None else None,
            "deterministic_status": deterministic_status,
            "llm_status": llm_status,
            "final_status": final_status,
            "error": validation_error,
        },
    }

    try:
        with open(TRACE_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(trace) + "\n")
        print(f"--- Tracer: Logged execution trace to {TRACE_FILE} ---")
    except Exception as e:
        print(f"--- Tracer Error: Failed to log trace: {e} ---")
