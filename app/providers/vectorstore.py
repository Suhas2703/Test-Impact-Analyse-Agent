from dataclasses import dataclass, field


@dataclass(frozen=True)
class VectorSearchResult:
    id: str
    score: float
    payload: dict[str, object] = field(default_factory=dict)


class VectorStore:
    def upsert(self, collection: str, points: list[dict[str, object]]) -> int:
        raise NotImplementedError

    def search(
        self,
        collection: str,
        vector: list[float],
        filters: dict[str, object] | None = None,
        limit: int = 20,
    ) -> list[VectorSearchResult]:
        raise NotImplementedError


class InMemoryVectorStore(VectorStore):
    def __init__(self) -> None:
        self.points: dict[str, list[dict[str, object]]] = {}

    def upsert(self, collection: str, points: list[dict[str, object]]) -> int:
        self.points.setdefault(collection, []).extend(points)
        return len(points)

    def search(
        self,
        collection: str,
        vector: list[float],
        filters: dict[str, object] | None = None,
        limit: int = 20,
    ) -> list[VectorSearchResult]:
        candidates = self.points.get(collection, [])
        if filters:
            candidates = [
                point
                for point in candidates
                if all(point.get("payload", {}).get(key) == value for key, value in filters.items())
            ]
        return [
            VectorSearchResult(id=str(point.get("id")), score=0.5, payload=point.get("payload", {}))
            for point in candidates[:limit]
        ]

