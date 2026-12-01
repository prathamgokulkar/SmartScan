from langchain_qdrant import QdrantVectorStore
import os
import time
from contextlib import contextmanager
from langchain.embeddings import HuggingFaceEmbeddings
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams
from qdrant_client.http import models as rest
from qdrant_client.http.models import UpdateStatus

from src.core import ls_tracing

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")
QDRANT_COLLECTION_NAME = "intelliagent-collection"
EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_DIMENSION = 384
# langchain_qdrant.QdrantVectorStore.add_texts default. Do not pass a different value.
LANGCHAIN_ADD_TEXTS_BATCH_SIZE = 64

_embeddings = None


def _get_embeddings():
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL_NAME)
    return _embeddings


def embeddings_already_loaded() -> bool:
    return _embeddings is not None


def _encode_batch_size(embeddings) -> int | None:
    kwargs = getattr(embeddings, "encode_kwargs", None) or {}
    value = kwargs.get("batch_size") if isinstance(kwargs, dict) else None
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _point_count(points) -> int:
    if points is None:
        return 0
    if hasattr(points, "ids"):
        try:
            return len(points.ids)
        except TypeError:
            return 0
    try:
        return len(points)
    except TypeError:
        return 0


class _Delegate:
    def __init__(self, inner):
        object.__setattr__(self, "_inner", inner)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _TracedEmbeddings(_Delegate):
    def embed_documents(self, texts, *args, **kwargs):
        batch = list(texts)
        encode_batch = _encode_batch_size(self._inner)
        with ls_tracing.span(
            "embedding_generation",
            "embedding",
            inputs={"chunk_count": len(batch)},
            metadata={"operation": "indexing", "model": EMBEDDING_MODEL_NAME},
            tags=["indexing"],
        ) as run:
            started = time.perf_counter()
            vectors = self._inner.embed_documents(batch, *args, **kwargs)
            latency = time.perf_counter() - started
            dim = len(vectors[0]) if vectors else None
            ls_tracing.set_outputs(
                run,
                {
                    "chunk_count": len(batch),
                    "embedding_batch_size": len(batch),
                    "langchain_add_texts_batch_size": LANGCHAIN_ADD_TEXTS_BATCH_SIZE,
                    "sentence_transformer_encode_batch_size": encode_batch,
                    "model": EMBEDDING_MODEL_NAME,
                    "embedding_dim": dim,
                    "latency_seconds": round(latency, 4),
                },
            )
            return vectors


class _TracedQdrantClient(_Delegate):
    def upsert(self, *args, **kwargs):
        points = kwargs.get("points")
        if points is None and len(args) >= 2:
            points = args[1]
        collection = kwargs.get("collection_name")
        if collection is None and args:
            collection = args[0]
        with ls_tracing.span(
            "qdrant_upsert",
            "tool",
            metadata={"operation": "indexing", "collection": collection or QDRANT_COLLECTION_NAME},
            tags=["indexing"],
        ) as run:
            started = time.perf_counter()
            result = self._inner.upsert(*args, **kwargs)
            latency = time.perf_counter() - started
            ls_tracing.set_outputs(
                run,
                {
                    "collection": collection or QDRANT_COLLECTION_NAME,
                    "point_count": _point_count(points),
                    "latency_seconds": round(latency, 4),
                },
            )
            return result


@contextmanager
def instrument_qdrant_add(vector_store):
    """Trace embed / payload build / upsert inside add_documents without mutating model fields."""
    orig_embeddings = getattr(vector_store, "_embeddings", None)
    orig_client = getattr(vector_store, "_client", None)
    orig_payloads = getattr(vector_store, "_build_payloads", None)

    if orig_embeddings is not None:
        vector_store._embeddings = _TracedEmbeddings(orig_embeddings)
    if orig_client is not None:
        vector_store._client = _TracedQdrantClient(orig_client)
    if orig_payloads is not None:
        def traced_build_payloads(*args, **kwargs):
            with ls_tracing.span(
                "payload_preparation",
                metadata={"operation": "indexing"},
                tags=["indexing"],
            ) as run:
                started = time.perf_counter()
                payloads = orig_payloads(*args, **kwargs)
                latency = time.perf_counter() - started
                count = len(payloads) if payloads is not None else 0
                ls_tracing.set_outputs(
                    run,
                    {
                        "payload_count": count,
                        "latency_seconds": round(latency, 4),
                    },
                )
                return payloads

        vector_store._build_payloads = traced_build_payloads

    try:
        yield
    finally:
        if orig_embeddings is not None:
            vector_store._embeddings = orig_embeddings
        if orig_client is not None:
            vector_store._client = orig_client
        if orig_payloads is not None:
            vector_store._build_payloads = orig_payloads


def get_qdrant_client() -> QdrantClient:
    return QdrantClient(
        url=QDRANT_URL,
        api_key=os.getenv("QDRANT_API_KEY") or None,
        check_compatibility=False,
    )


class IndexUnavailable(RuntimeError):
    """Qdrant could not be read or updated. Callers must not treat that as an empty index."""


def _missing_collection(exc: Exception) -> bool:
    text = str(exc).lower()
    return "not found" in text or "doesn't exist" in text or "does not exist" in text


def _user_filter(user_id: str):
    return rest.Filter(
        must=[
            rest.FieldCondition(
                key="metadata.user_id",
                match=rest.MatchValue(value=str(user_id)),
            )
        ]
    )


def delete_user_points(user_id: str) -> None:
    """Remove one person's chunks. Other people's documents stay."""
    client = get_qdrant_client()
    try:
        client.delete(
            collection_name=QDRANT_COLLECTION_NAME,
            points_selector=rest.FilterSelector(filter=_user_filter(user_id)),
        )
    except Exception as exc:
        if _missing_collection(exc):
            return
        print(f"--- Qdrant Client: could not clear one user's documents: {exc} ---")
        raise IndexUnavailable("index unavailable") from exc


def user_point_count(user_id: str) -> int:
    client = get_qdrant_client()
    try:
        counted = client.count(
            collection_name=QDRANT_COLLECTION_NAME,
            count_filter=_user_filter(user_id),
            exact=True,
        )
        return int(getattr(counted, "count", 0) or 0)
    except Exception as exc:
        if _missing_collection(exc):
            return 0
        print(f"--- Qdrant Client: could not count one user's documents: {exc} ---")
        raise IndexUnavailable("index unavailable") from exc


def user_sources(user_id: str) -> list[str]:
    client = get_qdrant_client()
    try:
        points, _offset = client.scroll(
            collection_name=QDRANT_COLLECTION_NAME,
            scroll_filter=_user_filter(user_id),
            limit=256,
            with_payload=True,
            with_vectors=False,
        )
    except Exception as exc:
        if _missing_collection(exc):
            return []
        print(f"--- Qdrant Client: could not list one user's documents: {exc} ---")
        raise IndexUnavailable("index unavailable") from exc
    names: list[str] = []
    for point in points or []:
        payload = getattr(point, "payload", None) or {}
        metadata = payload.get("metadata") if isinstance(payload, dict) else None
        source = metadata.get("source") if isinstance(metadata, dict) else None
        if not source and isinstance(payload, dict):
            source = payload.get("source")
        if source and source not in names:
            names.append(str(source))
    return names


def indexed_document_count() -> int:
    try:
        info = get_qdrant_client().get_collection(QDRANT_COLLECTION_NAME)
        return int(info.points_count or 0)
    except Exception:
        return 0


def get_vector_store_client() -> QdrantVectorStore:
    vector_store = QdrantVectorStore(
        client=get_qdrant_client(),
        collection_name=QDRANT_COLLECTION_NAME,
        embedding=_get_embeddings(),
    )
    return vector_store


def clear_vector_store():
    print(f"--- Qdrant Client: Deleting and recreating collection '{QDRANT_COLLECTION_NAME}'... ---")
    try:
        client = get_qdrant_client()
        result = client.recreate_collection(
            collection_name=QDRANT_COLLECTION_NAME,
            vectors_config=VectorParams(size=EMBEDDING_DIMENSION, distance=Distance.COSINE)
        )
        if result:
             print("--- Qdrant Client: Collection cleared and recreated successfully. ---")
        else:
            print("--- Qdrant Client: Collection may not have been recreated, but clear was attempted. ---")

    except Exception as e:
        print(f"--- Qdrant Client: Info during clear (this is usually okay): {e} ---")
        try:
            client = get_qdrant_client()
            client.get_collection(collection_name=QDRANT_COLLECTION_NAME)
        except Exception:
             pass
