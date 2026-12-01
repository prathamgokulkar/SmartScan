import contextvars
import os
import queue
import threading
from contextlib import contextmanager
from typing import Any, AsyncIterator, Iterable, Iterator, Optional

from langchain_core.callbacks import BaseCallbackHandler

from src.core.config import (
    configure_langsmith,
    groq_model_name,
    is_langsmith_configured,
    is_tracing_enabled,
    langsmith_project,
)

SNIPPET_CHARS = 120
_PROMPT_KEYS = {
    "messages",
    "prompts",
    "prompt",
    "page_content",
    "context",
    "evidence",
    "text",
    "document",
    "documents",
    "content",
}

_tracing_ready = False
_ROOT_RUN: contextvars.ContextVar[Any] = contextvars.ContextVar("smartscan_root_run", default=None)
_RETRIEVAL_DONE: contextvars.ContextVar[bool] = contextvars.ContextVar("smartscan_retrieval_done", default=False)
_IN_VALIDATION: contextvars.ContextVar[bool] = contextvars.ContextVar("smartscan_in_validation", default=False)


def ensure_tracing_configured() -> bool:
    global _tracing_ready
    if not _tracing_ready:
        configure_langsmith()
        if is_langsmith_configured() and is_tracing_enabled():
            try:
                from langsmith.run_trees import get_cached_client

                get_cached_client(hide_inputs=redact_run_inputs)
            except Exception as exc:
                print(f"LangSmith: client setup skipped: {exc}")
        _tracing_ready = True
    return is_tracing_enabled()


def tracing_prompts_enabled() -> bool:
    return (os.getenv("SMARTSCAN_TRACE_PROMPTS") or "").strip().lower() in {"1", "true", "yes"}


def safe_text(value: Any, limit: int = SNIPPET_CHARS) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "..."


def safe_doc_summaries(documents: list | None, scores: list | None = None) -> list[dict]:
    summaries = []
    docs = documents or []
    for index, doc in enumerate(docs):
        metadata = getattr(doc, "metadata", None) or {}
        source = metadata.get("source", "unknown") if isinstance(metadata, dict) else "unknown"
        content = getattr(doc, "page_content", "") or ""
        item = {
            "index": index,
            "source": source,
            "char_count": len(content),
        }
        if scores is not None and index < len(scores):
            try:
                item["score"] = round(float(scores[index]), 4)
            except (TypeError, ValueError):
                pass
        summaries.append(item)
    return summaries


def redact_run_inputs(inputs: dict | None) -> dict:
    if tracing_prompts_enabled():
        return inputs or {}
    return _redact_mapping(inputs or {})


def _redact_mapping(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    redacted = {}
    for key, value in payload.items():
        lowered = str(key).lower()
        if lowered in _PROMPT_KEYS or "page_content" in lowered:
            redacted[key] = {
                "redacted": True,
                "type": type(value).__name__,
                "char_count": len(str(value)),
            }
        elif isinstance(value, dict):
            redacted[key] = _redact_mapping(value)
        else:
            redacted[key] = value
    return redacted


class _NoopRun:
    def __init__(self):
        self.outputs = {}
        self.extra = {}
        self.error = None
        self.name = None

    def add_metadata(self, metadata: dict) -> None:
        return None

    def end(self, **kwargs) -> None:
        if kwargs.get("error") is not None:
            self.error = kwargs["error"]


def _run_metadata(metadata: Optional[dict]) -> dict:
    base = {
        "environment": "local",
        "project": "smartscan",
    }
    if metadata:
        base.update({k: v for k, v in metadata.items() if v is not None})
    return base


def _safe_post(run: Any) -> None:
    try:
        run.post()
    except Exception as exc:
        print(f"LangSmith: failed to post span {getattr(run, 'name', '?')}: {exc}")


def _safe_patch(run: Any) -> None:
    try:
        run.patch()
    except Exception as exc:
        print(f"LangSmith: failed to patch span {getattr(run, 'name', '?')}: {exc}")


def set_outputs(run: Any, outputs: dict) -> None:
    if run is None:
        return
    current = getattr(run, "outputs", None) or {}
    current.update(outputs)
    run.outputs = current


def mark_error(run: Any, error: Any) -> None:
    if run is None:
        return
    run.error = repr(error) if not isinstance(error, str) else error


_THREAD_STATE = threading.local()


def bind_generation_handler(handler: Any | None) -> None:
    _THREAD_STATE.handler = handler


def mark_retrieval_done() -> None:
    _RETRIEVAL_DONE.set(True)
    handler = getattr(_THREAD_STATE, "handler", None)
    if handler is not None:
        handler.retrieval_done = True


def _set_var(var: contextvars.ContextVar, value: Any) -> None:
    try:
        var.set(value)
    except Exception:
        pass


def _reset_var(var: contextvars.ContextVar, token: Any, fallback: Any = None) -> None:
    if token is None:
        return
    try:
        var.reset(token)
    except ValueError:
        _set_var(var, fallback)


async def iterate_sync_generator(sync_iter: Iterable[str]) -> AsyncIterator[str]:
    """Run a sync SSE generator on one thread so contextvars stay valid across yields."""
    import asyncio

    items: queue.Queue = queue.Queue()
    sentinel = object()

    def worker() -> None:
        try:
            for item in sync_iter:
                items.put(("ok", item))
            items.put(("done", sentinel))
        except Exception as exc:
            items.put(("err", exc))

    thread = threading.Thread(target=worker, daemon=True, name="smartscan-sse")
    thread.start()
    loop = asyncio.get_running_loop()
    try:
        while True:
            kind, payload = await loop.run_in_executor(None, items.get)
            if kind == "done":
                break
            if kind == "err":
                raise payload
            yield payload
    finally:
        thread.join(timeout=5)


@contextmanager
def query_scope(question: str, *, streaming: bool) -> Iterator[Any]:
    done_token = _RETRIEVAL_DONE.set(False)
    try:
        with span(
            "smartscan_query",
            root=True,
            inputs={"question": safe_text(question, 500)},
            metadata={"operation": "query", "streaming": streaming},
            tags=["query"],
        ) as run:
            yield run
    finally:
        bind_generation_handler(None)
        _reset_var(_RETRIEVAL_DONE, done_token, False)


@contextmanager
def index_scope(filename: str) -> Iterator[Any]:
    with span(
        "smartscan_index_document",
        root=True,
        inputs={"filename": filename},
        metadata={"operation": "indexing"},
        tags=["indexing"],
    ) as run:
        yield run


@contextmanager
def validation_scope() -> Iterator[None]:
    token = _IN_VALIDATION.set(True)
    try:
        yield
    finally:
        _reset_var(_IN_VALIDATION, token, False)


@contextmanager
def span(
    name: str,
    run_type: str = "chain",
    *,
    inputs: Optional[dict] = None,
    metadata: Optional[dict] = None,
    tags: Optional[list] = None,
    parent: Any = None,
    root: bool = False,
) -> Iterator[Any]:
    """Nested LangSmith span. No-op when tracing is off. Re-raises after marking the span failed."""
    if not ensure_tracing_configured():
        yield _NoopRun()
        return

    from langsmith.run_helpers import get_current_run_tree, tracing_context
    from langsmith.run_trees import RunTree

    resolved_parent = None
    if not root:
        if parent is not None and hasattr(parent, "create_child"):
            resolved_parent = parent
        else:
            resolved_parent = get_current_run_tree() or _ROOT_RUN.get()
            if resolved_parent is not None and not hasattr(resolved_parent, "create_child"):
                resolved_parent = None
    extra = {"metadata": _run_metadata(metadata)}
    merged_tags = list(dict.fromkeys((tags or []) + ["smartscan", "local"]))
    if resolved_parent is not None:
        run = resolved_parent.create_child(
            name=name,
            run_type=run_type,
            inputs=inputs or {},
            extra=extra,
            tags=merged_tags,
        )
    else:
        run = RunTree(
            name=name,
            run_type=run_type,
            inputs=inputs or {},
            extra=extra,
            tags=merged_tags,
            project_name=langsmith_project(),
        )
    _safe_post(run)
    root_token = _ROOT_RUN.set(run) if root else None
    try:
        with tracing_context(parent=run, enabled=False, project_name=langsmith_project()):
            yield run
        run.end(outputs=run.outputs or {}, error=getattr(run, "error", None))
        _safe_patch(run)
    except Exception as exc:
        run.end(error=repr(exc))
        _safe_patch(run)
        raise
    finally:
        if root_token is not None:
            _reset_var(_ROOT_RUN, root_token, None)


def _usage_from_llm_result(response: Any) -> dict | None:
    llm_output = getattr(response, "llm_output", None) or {}
    usage = llm_output.get("token_usage") or llm_output.get("usage")
    generations = getattr(response, "generations", None)
    if isinstance(generations, (list, tuple)) and generations and generations[0]:
        first = generations[0][0]
        message = getattr(first, "message", None)
        meta = getattr(message, "usage_metadata", None) if message is not None else None
        if meta:
            return dict(meta) if not isinstance(meta, dict) else meta
    if isinstance(usage, dict):
        return usage
    return None


class GenerationTraceHandler(BaseCallbackHandler):
    """One generation span for the answer LLM, not per token, and not for rewrite/validation calls."""

    raise_error = False

    def __init__(self, *, streaming: bool = False, parent: Any = None):
        super().__init__()
        self.streaming = streaming
        self.parent = parent
        self.retrieval_done = False
        self._cm = None
        self._run = None

    def _start(self) -> None:
        if self._run is not None or self._cm is not None:
            return
        if not self.retrieval_done:
            return
        try:
            model = groq_model_name()
        except RuntimeError:
            model = "unset"
        metadata = {"operation": "query", "model": model, "streaming": self.streaming}
        parent = self.parent
        if parent is not None and hasattr(parent, "create_child"):
            extra = {"metadata": _run_metadata(metadata)}
            tags = list(dict.fromkeys(["smartscan", "local", "query", "generation"]))
            self._run = parent.create_child(
                name="generation",
                run_type="llm",
                inputs={"model": model},
                extra=extra,
                tags=tags,
            )
            _safe_post(self._run)
            return
        self._cm = span(
            "generation",
            "llm",
            inputs={"model": model},
            metadata=metadata,
            tags=["query", "generation"],
        )
        self._run = self._cm.__enter__()

    def _finish(self, error: Any = None, response: Any = None) -> None:
        if self._run is None:
            return
        if error is not None:
            mark_error(self._run, error)
        outputs = {"streaming": self.streaming}
        usage = _usage_from_llm_result(response) if response is not None else None
        if usage:
            outputs["token_usage"] = usage
        set_outputs(self._run, outputs)
        if self._cm is not None:
            exc_info = (type(error), error, getattr(error, "__traceback__", None)) if error else (None, None, None)
            self._cm.__exit__(*exc_info)
        elif hasattr(self._run, "end"):
            self._run.end(outputs=self._run.outputs or {}, error=getattr(self._run, "error", None))
            _safe_patch(self._run)
        self._cm = None
        self._run = None

    def on_chat_model_start(self, serialized, messages, **kwargs) -> None:
        self._start()

    def on_llm_start(self, serialized, prompts, **kwargs) -> None:
        self._start()

    def on_llm_end(self, response, **kwargs) -> None:
        self._finish(response=response)

    def on_llm_error(self, error, **kwargs) -> None:
        self._finish(error=error)
