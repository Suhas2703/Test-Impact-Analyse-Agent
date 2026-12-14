"""Vector similarity between a change and each test, via an Embedder + VectorStore.

Tests are embedded once per content version (the point id includes a content
hash), so an unchanged test is never re-embedded. Similarity only adds points:
it boosts tests that other signals found, and lets a strong semantic match
reach the "recommended" bucket on its own, but it is never shown without the
similarity score as evidence.
"""

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

from app.models.common import TestCase
from app.providers.embeddings import Embedder
from app.providers.vectorstore import VectorPoint, VectorStore

logger = logging.getLogger(__name__)

FILE_HEAD_CHARS = 1500
QUERY_CHARS = 4000


@dataclass
class SemanticSettings:
    collection: str = "test_chunks"
    min_similarity: float = 0.5
    max_points: int = 40
    search_limit: int = 50


class SemanticTestIndex:
    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        settings: SemanticSettings | None = None,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.settings = settings or SemanticSettings()

    def sync(self, repository_id: str, root: Path, tests: list[TestCase]) -> int:
        """Embed tests that are new or changed; drop points for tests that are gone."""
        collection = self.settings.collection
        self.store.ensure_collection(collection, self.embedder.dimension)
        file_heads: dict[str, str] = {}
        documents: dict[str, tuple[TestCase, str]] = {}
        for test in tests:
            text = _test_document(root, test, file_heads)
            digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).hexdigest()
            point_id = f"{repository_id}::{test.test_id}::{digest}"
            documents[point_id] = (test, text)

        existing = self.store.existing_ids(collection, list(documents))
        missing = [point_id for point_id in documents if point_id not in existing]
        if missing:
            vectors = self.embedder.embed([documents[point_id][1] for point_id in missing])
            points = [
                VectorPoint(
                    id=point_id,
                    vector=vector,
                    payload={
                        "repository_id": repository_id,
                        "test_id": documents[point_id][0].test_id,
                        "path": _relative(root, documents[point_id][0].file_path),
                        "framework": str(documents[point_id][0].framework),
                        "suite": documents[point_id][0].suite or "",
                    },
                )
                for point_id, vector in zip(missing, vectors, strict=True)
            ]
            self.store.upsert(collection, points)
        self.store.delete_missing(collection, repository_id, set(documents))
        return len(missing)

    def similarities(self, repository_id: str, query: str) -> dict[str, float]:
        """test_id -> cosine similarity for the closest tests to `query`."""
        if not query.strip():
            return {}
        vector = self.embedder.embed([query[:QUERY_CHARS]])[0]
        results = self.store.search(
            self.settings.collection,
            vector,
            filters={"repository_id": repository_id},
            limit=self.settings.search_limit,
        )
        scores: dict[str, float] = {}
        for result in results:
            test_id = str(result.payload.get("test_id", ""))
            if test_id:
                scores[test_id] = max(scores.get(test_id, 0.0), float(result.score))
        return scores

    def points_for(self, similarity: float) -> int:
        floor = self.settings.min_similarity
        if similarity < floor or floor >= 1:
            return 0
        return round((similarity - floor) / (1 - floor) * self.settings.max_points)


def _relative(root: Path, path: str) -> str:
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _test_document(root: Path, test: TestCase, file_heads: dict[str, str]) -> str:
    if test.file_path not in file_heads:
        try:
            file_heads[test.file_path] = Path(test.file_path).read_text(
                encoding="utf-8", errors="ignore"
            )[:FILE_HEAD_CHARS]
        except OSError:
            file_heads[test.file_path] = ""
    parts = [
        test.name,
        _relative(root, test.file_path),
        test.suite or "",
        " ".join(test.tags),
        " ".join(test.dependencies),
        " ".join(test.url_paths),
        file_heads[test.file_path],
    ]
    return "\n".join(part for part in parts if part)
