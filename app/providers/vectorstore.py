"""Vector storage for embedded chunks (tests, source, docs).

Callers use arbitrary string ids (e.g. ``"repo:tests/test_cart.py::test_add"``). Payloads
should carry ``repository_id`` so stale points can be pruned per repository.

Filters are payload equality checks combined with AND; a list/tuple/set value means
"payload value is any of these".
"""

import threading
import uuid
import warnings
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

POINT_KEY = "point_key"
UPSERT_BATCH = 256
SCROLL_BATCH = 1000


@dataclass(frozen=True)
class VectorPoint:
    id: str
    vector: list[float]
    payload: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class VectorSearchResult:
    id: str
    score: float
    payload: dict[str, object] = field(default_factory=dict)


class VectorStore:
    def ensure_collection(self, collection: str, dimension: int) -> None:
        raise NotImplementedError

    def upsert(self, collection: str, points: list[VectorPoint]) -> int:
        raise NotImplementedError

    def existing_ids(self, collection: str, ids: list[str]) -> set[str]:
        raise NotImplementedError

    def delete_missing(self, collection: str, repository_id: str, keep_ids: set[str]) -> int:
        """Delete points of `repository_id` whose id is not in `keep_ids`; returns the count."""
        raise NotImplementedError

    def search(
        self,
        collection: str,
        vector: list[float],
        filters: dict[str, object] | None = None,
        limit: int = 20,
    ) -> list[VectorSearchResult]:
        """Most similar points first; score is cosine similarity."""
        raise NotImplementedError

    def close(self) -> None:
        return None


def _is_multi(value: object) -> bool:
    return isinstance(value, list | tuple | set | frozenset)


def _matches(payload: dict[str, object], filters: dict[str, object] | None) -> bool:
    if not filters:
        return True
    for key, expected in filters.items():
        actual = payload.get(key)
        if _is_multi(expected):
            if actual not in expected:  # type: ignore[operator]
                return False
        elif actual != expected:
            return False
    return True


@dataclass
class _Collection:
    dimension: int
    points: dict[str, VectorPoint] = field(default_factory=dict)


class InMemoryVectorStore(VectorStore):
    """Process-local store with exact cosine similarity."""

    def __init__(self) -> None:
        self._collections: dict[str, _Collection] = {}
        self._lock = threading.Lock()

    def _get(self, collection: str) -> _Collection:
        try:
            return self._collections[collection]
        except KeyError:
            raise KeyError(f"Vector collection {collection!r} does not exist") from None

    def ensure_collection(self, collection: str, dimension: int) -> None:
        with self._lock:
            existing = self._collections.get(collection)
            if existing is None:
                self._collections[collection] = _Collection(dimension=dimension)
            elif existing.dimension != dimension:
                raise ValueError(
                    f"Collection {collection!r} has dimension {existing.dimension}, "
                    f"not {dimension}"
                )

    def upsert(self, collection: str, points: list[VectorPoint]) -> int:
        with self._lock:
            store = self._get(collection)
            for point in points:
                if len(point.vector) != store.dimension:
                    raise ValueError(
                        f"Point {point.id!r} has dimension {len(point.vector)}, "
                        f"collection {collection!r} expects {store.dimension}"
                    )
                store.points[point.id] = VectorPoint(
                    id=point.id, vector=list(point.vector), payload=dict(point.payload)
                )
        return len(points)

    def existing_ids(self, collection: str, ids: list[str]) -> set[str]:
        with self._lock:
            store = self._collections.get(collection)
            if store is None:
                return set()
            return {point_id for point_id in ids if point_id in store.points}

    def delete_missing(self, collection: str, repository_id: str, keep_ids: set[str]) -> int:
        with self._lock:
            store = self._collections.get(collection)
            if store is None:
                return 0
            stale = [
                point_id
                for point_id, point in store.points.items()
                if point.payload.get("repository_id") == repository_id
                and point_id not in keep_ids
            ]
            for point_id in stale:
                del store.points[point_id]
        return len(stale)

    def search(
        self,
        collection: str,
        vector: list[float],
        filters: dict[str, object] | None = None,
        limit: int = 20,
    ) -> list[VectorSearchResult]:
        with self._lock:
            store = self._collections.get(collection)
            candidates = (
                [p for p in store.points.values() if _matches(p.payload, filters)]
                if store
                else []
            )
        if not candidates or limit <= 0:
            return []
        query = np.asarray(vector, dtype=float)
        query_norm = np.linalg.norm(query)
        if query_norm == 0:
            return []
        matrix = np.asarray([p.vector for p in candidates], dtype=float)
        norms = np.linalg.norm(matrix, axis=1)
        safe_norms = np.where(norms == 0, 1.0, norms)
        scores = (matrix @ query) / (safe_norms * query_norm)
        scores = np.where(norms == 0, 0.0, scores)
        order = sorted(range(len(candidates)), key=lambda i: (-scores[i], candidates[i].id))
        return [
            VectorSearchResult(
                id=candidates[i].id, score=float(scores[i]), payload=dict(candidates[i].payload)
            )
            for i in order[:limit]
        ]


def qdrant_point_id(point_id: str) -> str:
    """Stable UUID for an arbitrary string id (Qdrant only accepts UUIDs or ints)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, point_id))


def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


class QdrantVectorStore(VectorStore):
    """Qdrant-backed store (cosine distance). Pass `client` to reuse/inject a QdrantClient,
    e.g. ``QdrantClient(":memory:")`` for local mode."""

    def __init__(self, client: Any = None, url: str | None = None, api_key: str | None = None):
        from qdrant_client import QdrantClient, models

        self._models = models
        self._client = client if client is not None else QdrantClient(url=url, api_key=api_key)

    def ensure_collection(self, collection: str, dimension: int) -> None:
        models = self._models
        if self._client.collection_exists(collection):
            info = self._client.get_collection(collection)
            vectors = info.config.params.vectors
            size = getattr(vectors, "size", None)
            if size is not None and size != dimension:
                raise ValueError(
                    f"Qdrant collection {collection!r} has dimension {size}, not {dimension}"
                )
            return
        self._client.create_collection(
            collection_name=collection,
            vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE),
        )
        with warnings.catch_warnings():
            # local mode (":memory:"/path) ignores payload indexes and warns about it
            warnings.filterwarnings("ignore", message="Payload indexes have no effect")
            self._client.create_payload_index(
                collection_name=collection,
                field_name="repository_id",
                field_schema=models.PayloadSchemaType.KEYWORD,
            )

    def upsert(self, collection: str, points: list[VectorPoint]) -> int:
        models = self._models
        structs = [
            models.PointStruct(
                id=qdrant_point_id(point.id),
                vector=[float(value) for value in point.vector],
                payload={**point.payload, POINT_KEY: point.id},
            )
            for point in points
        ]
        for batch in _chunks(structs, UPSERT_BATCH):
            self._client.upsert(collection_name=collection, points=batch, wait=True)
        return len(points)

    def existing_ids(self, collection: str, ids: list[str]) -> set[str]:
        if not ids or not self._client.collection_exists(collection):
            return set()
        found: set[str] = set()
        for batch in _chunks(list(dict.fromkeys(ids)), SCROLL_BATCH):
            records = self._client.retrieve(
                collection_name=collection,
                ids=[qdrant_point_id(point_id) for point_id in batch],
                with_payload=[POINT_KEY],
                with_vectors=False,
            )
            found.update(str((record.payload or {}).get(POINT_KEY)) for record in records)
        return found & set(ids)

    def delete_missing(self, collection: str, repository_id: str, keep_ids: set[str]) -> int:
        if not self._client.collection_exists(collection):
            return 0
        repo_filter = self._build_filter({"repository_id": repository_id})
        stale: list[Any] = []
        offset = None
        while True:
            records, offset = self._client.scroll(
                collection_name=collection,
                scroll_filter=repo_filter,
                limit=SCROLL_BATCH,
                offset=offset,
                with_payload=[POINT_KEY],
                with_vectors=False,
            )
            stale.extend(
                record.id
                for record in records
                if (record.payload or {}).get(POINT_KEY) not in keep_ids
            )
            if offset is None:
                break
        for batch in _chunks(stale, SCROLL_BATCH):
            self._client.delete(
                collection_name=collection,
                points_selector=self._models.PointIdsList(points=batch),
                wait=True,
            )
        return len(stale)

    def search(
        self,
        collection: str,
        vector: list[float],
        filters: dict[str, object] | None = None,
        limit: int = 20,
    ) -> list[VectorSearchResult]:
        if limit <= 0 or not self._client.collection_exists(collection):
            return []
        response = self._client.query_points(
            collection_name=collection,
            query=[float(value) for value in vector],
            query_filter=self._build_filter(filters),
            limit=limit,
            with_payload=True,
        )
        results = []
        for point in response.points:
            payload = dict(point.payload or {})
            key = payload.pop(POINT_KEY, None)
            results.append(
                VectorSearchResult(
                    id=str(key) if key is not None else str(point.id),
                    score=float(point.score),
                    payload=payload,
                )
            )
        return results

    def _build_filter(self, filters: dict[str, object] | None) -> Any:
        if not filters:
            return None
        models = self._models
        conditions = []
        for key, value in filters.items():
            if _is_multi(value):
                match = models.MatchAny(any=list(value))  # type: ignore[call-overload]
            else:
                match = models.MatchValue(value=value)
            conditions.append(models.FieldCondition(key=key, match=match))
        return models.Filter(must=conditions)

    def close(self) -> None:
        self._client.close()
