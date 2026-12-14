"""Build graph/vector stores and embedders from Settings.

Stores and embedders are cached at module level so in-memory state (and network drivers or
loaded models) persist across requests within one process.
"""

import threading
from collections.abc import Callable
from typing import Any, TypeVar

from app.core.config import Settings
from app.providers.embeddings import (
    Embedder,
    FastEmbedEmbedder,
    HashingEmbedder,
    OpenAICompatibleEmbedder,
)
from app.providers.graphstore import GraphStore, InMemoryGraphStore, Neo4jGraphStore
from app.providers.vectorstore import InMemoryVectorStore, QdrantVectorStore, VectorStore

GRAPH_STORES = ("memory", "neo4j", "none")
VECTOR_STORES = ("none", "memory", "qdrant")
EMBEDDING_PROVIDERS = ("hash", "fastembed", "openai")

T = TypeVar("T")

_cache: dict[tuple[Any, ...], Any] = {}
_lock = threading.Lock()


def _cached(key: tuple[Any, ...], build: Callable[[], T]) -> T:
    with _lock:
        if key not in _cache:
            _cache[key] = build()
        return _cache[key]


def _choice(value: str, allowed: tuple[str, ...], setting: str) -> str:
    normalized = (value or "").strip().lower()
    if normalized not in allowed:
        raise ValueError(
            f"Unknown {setting}={value!r}; expected one of: {', '.join(allowed)}"
        )
    return normalized


def get_graph_store(settings: Settings) -> GraphStore | None:
    kind = _choice(settings.graph_store, GRAPH_STORES, "GRAPH_STORE")
    if kind == "none":
        return None
    if kind == "memory":
        return _cached(("graph", "memory"), InMemoryGraphStore)
    database = settings.neo4j_database or None
    return _cached(
        ("graph", "neo4j", settings.neo4j_uri, settings.neo4j_username, database),
        lambda: Neo4jGraphStore(
            settings.neo4j_uri,
            settings.neo4j_username,
            settings.neo4j_password,
            database=database,
        ),
    )


def get_vector_store(settings: Settings) -> VectorStore | None:
    kind = _choice(settings.vector_store, VECTOR_STORES, "VECTOR_STORE")
    if kind == "none":
        return None
    if kind == "memory":
        return _cached(("vector", "memory"), InMemoryVectorStore)
    api_key = settings.qdrant_api_key or None
    return _cached(
        ("vector", "qdrant", settings.qdrant_url, api_key),
        lambda: QdrantVectorStore(url=settings.qdrant_url, api_key=api_key),
    )


def get_embedder(settings: Settings) -> Embedder:
    kind = _choice(settings.embedding_provider, EMBEDDING_PROVIDERS, "EMBEDDING_PROVIDER")
    model = settings.embedding_model or None
    if kind == "hash":
        return _cached(("embedder", "hash"), HashingEmbedder)
    if kind == "fastembed":
        return _cached(("embedder", "fastembed", model), lambda: FastEmbedEmbedder(model))
    api_key = settings.embedding_api_key or settings.openai_api_key or None
    return _cached(
        ("embedder", "openai", model, settings.embedding_base_url, api_key),
        lambda: OpenAICompatibleEmbedder(
            model=model, base_url=settings.embedding_base_url, api_key=api_key
        ),
    )


def reset_provider_cache() -> None:
    """Close and forget cached providers (tests, settings reloads)."""
    with _lock:
        providers = list(_cache.values())
        _cache.clear()
    for provider in providers:
        close = getattr(provider, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
