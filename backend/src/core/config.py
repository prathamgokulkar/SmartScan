import os

_PLACEHOLDER_KEYS = {
    "",
    "your-langsmith-key",
    "your_langsmith_api_key_here",
    "<your_langsmith_api_key_here>",
    "<key>",
}

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


_REASONING_MODEL_MARKERS = ("gpt-oss", "qwen3", "qwq", "kimi", "deepseek-r1")
_REASONING_EFFORTS = {"none", "default", "low", "medium", "high"}


def groq_model_name() -> str:
    name = (os.getenv("GROQ_MODEL_NAME") or "").strip().strip("\"'")
    if not name:
        raise RuntimeError("GROQ_MODEL_NAME is not set. Add it to backend/.env")
    return name


def groq_timeout_seconds() -> float:
    """Deadline for one Groq call. The SDK must not retry it."""
    raw = (os.getenv("GROQ_TIMEOUT_SECONDS") or "45").strip().strip("\"'")
    try:
        timeout = float(raw)
    except ValueError:
        timeout = 45.0
    if timeout <= 0:
        timeout = 45.0
    return timeout


def groq_model_kwargs() -> dict:
    """gpt-oss emits tools even when tool_choice is none; reasoning tokens add ~3s."""
    kwargs = {"disable_tool_validation": True}
    name = groq_model_name().lower()
    if any(marker in name for marker in _REASONING_MODEL_MARKERS):
        effort = (os.getenv("GROQ_REASONING_EFFORT") or "low").strip().strip("\"'").lower()
        if effort not in _REASONING_EFFORTS:
            effort = "low"
        kwargs["reasoning_effort"] = effort
        kwargs["include_reasoning"] = False
    return kwargs


def _clean(*names: str) -> str:
    for name in names:
        value = (os.getenv(name) or "").strip().strip("\"'")
        if value.lower() not in _PLACEHOLDER_KEYS:
            return value
    return ""


def _raw(*names: str) -> str:
    for name in names:
        value = (os.getenv(name) or "").strip().strip("\"'")
        if value:
            return value
    return ""


def langsmith_api_key() -> str:
    return _clean("LANGSMITH_API_KEY", "LANGCHAIN_API_KEY")


def langsmith_project() -> str:
    return _raw("LANGSMITH_PROJECT", "LANGCHAIN_PROJECT") or "smartscan"


def langsmith_endpoint() -> str:
    return _raw("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT") or "https://api.smith.langchain.com"


def is_langsmith_configured() -> bool:
    return bool(langsmith_api_key())


def _tracing_requested() -> bool:
    flag = _raw(
        "LANGSMITH_TRACING",
        "LANGSMITH_TRACING_V2",
        "LANGCHAIN_TRACING_V2",
        "LANGCHAIN_TRACING",
    ).lower()
    if flag in _FALSE:
        return False
    return flag in _TRUE or flag == ""


def is_tracing_enabled() -> bool:
    return is_langsmith_configured() and _raw(
        "LANGSMITH_TRACING",
        "LANGCHAIN_TRACING_V2",
        "LANGSMITH_TRACING_V2",
    ).lower() in _TRUE


def configure_langsmith() -> bool:
    """Enable LangSmith from LANGSMITH_* (new) or LANGCHAIN_* (legacy). Never log the key."""
    project = langsmith_project()
    endpoint = langsmith_endpoint()
    os.environ["LANGSMITH_PROJECT"] = project
    os.environ["LANGCHAIN_PROJECT"] = project
    os.environ["LANGSMITH_ENDPOINT"] = endpoint
    os.environ["LANGCHAIN_ENDPOINT"] = endpoint

    key = langsmith_api_key()
    if key:
        os.environ["LANGSMITH_API_KEY"] = key
        os.environ["LANGCHAIN_API_KEY"] = key

    if not key or not _tracing_requested():
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGSMITH_TRACING_V2"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        return False

    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_TRACING_V2"] = "true"
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    return True
