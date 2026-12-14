"""Persistent storage for the file-level import graph and the tests defined in it.

A *snapshot* is the import graph of one repository at one fingerprint (e.g. a commit SHA
or a working-tree hash) together with the discovered tests. Saving a snapshot replaces the
previous one for that repository; loading returns it only when the fingerprint matches, so
callers can skip a rebuild when nothing changed.
"""

import copy
import threading
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from app.agents.graph import ImportGraph

BATCH_SIZE = 1000
MIN_DEPTH = 1
MAX_DEPTH = 10

_LANGUAGES = {
    ".py": "python",
    ".java": "java",
    ".kt": "kotlin",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rb": "ruby",
    ".cs": "csharp",
}


@dataclass(frozen=True)
class StoredTest:
    """Minimal test record persisted alongside the graph."""

    test_id: str
    name: str
    file_path: str  # repo-relative POSIX
    framework: str
    suite: str | None = None


def language_for(path: str) -> str:
    return _LANGUAGES.get(PurePosixPath(path).suffix.lower(), "unknown")


def normalize_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def validate_depth(max_depth: int) -> int:
    if isinstance(max_depth, bool) or not isinstance(max_depth, int):
        raise ValueError(f"max_depth must be an int, got {type(max_depth).__name__}")
    if not MIN_DEPTH <= max_depth <= MAX_DEPTH:
        raise ValueError(f"max_depth must be between {MIN_DEPTH} and {MAX_DEPTH}, got {max_depth}")
    return max_depth


def _batches(rows: list[dict[str, Any]], size: int = BATCH_SIZE) -> Iterator[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


def _sort_hits(hits: Iterable[tuple[StoredTest, int]]) -> list[tuple[StoredTest, int]]:
    return sorted(hits, key=lambda hit: (hit[1], hit[0].file_path, hit[0].test_id))


class GraphStore:
    """Storage boundary for import-graph snapshots."""

    def apply_schema(self) -> None:
        raise NotImplementedError

    def save_snapshot(
        self,
        repository_id: str,
        fingerprint: str,
        graph: ImportGraph,
        tests: list[StoredTest],
    ) -> None:
        raise NotImplementedError

    def load_snapshot(self, repository_id: str, fingerprint: str) -> ImportGraph | None:
        raise NotImplementedError

    def impacted_tests(
        self,
        repository_id: str,
        changed_paths: list[str],
        max_depth: int = 4,
    ) -> list[tuple[StoredTest, int]]:
        """Tests whose file is, or transitively imports, a changed path.

        The int is the minimum number of import hops from the test file to a changed file
        (0 means the test file itself changed). Sorted by depth, then file path, then test id.
        """
        raise NotImplementedError

    def close(self) -> None:
        return None


@dataclass
class _Snapshot:
    fingerprint: str
    graph: ImportGraph
    tests: list[StoredTest]
    indexed_at: datetime


class InMemoryGraphStore(GraphStore):
    """Process-local store. Snapshots are deep-copied in and out."""

    def __init__(self) -> None:
        self._snapshots: dict[str, _Snapshot] = {}
        self._lock = threading.Lock()

    def apply_schema(self) -> None:
        return None

    def save_snapshot(
        self,
        repository_id: str,
        fingerprint: str,
        graph: ImportGraph,
        tests: list[StoredTest],
    ) -> None:
        snapshot = _Snapshot(
            fingerprint=fingerprint,
            graph=copy.deepcopy(graph),
            tests=list(tests),
            indexed_at=datetime.now(UTC),
        )
        with self._lock:
            self._snapshots[repository_id] = snapshot

    def load_snapshot(self, repository_id: str, fingerprint: str) -> ImportGraph | None:
        with self._lock:
            snapshot = self._snapshots.get(repository_id)
        if snapshot is None or snapshot.fingerprint != fingerprint:
            return None
        return copy.deepcopy(snapshot.graph)

    def impacted_tests(
        self,
        repository_id: str,
        changed_paths: list[str],
        max_depth: int = 4,
    ) -> list[tuple[StoredTest, int]]:
        validate_depth(max_depth)
        with self._lock:
            snapshot = self._snapshots.get(repository_id)
        if snapshot is None:
            return []
        reached = self._reached_depths(snapshot.graph, changed_paths, max_depth)
        best: dict[str, tuple[StoredTest, int]] = {}
        for test in snapshot.tests:
            depth = reached.get(normalize_path(test.file_path))
            if depth is None:
                continue
            current = best.get(test.test_id)
            if current is None or depth < current[1]:
                best[test.test_id] = (test, depth)
        return _sort_hits(best.values())

    @staticmethod
    def _reached_depths(
        graph: ImportGraph, changed_paths: list[str], max_depth: int
    ) -> dict[str, int]:
        """Multi-source BFS over reverse import edges: path -> min hops to any changed file."""
        depths: dict[str, int] = {}
        queue: deque[str] = deque()
        for path in changed_paths:
            normalized = normalize_path(path)
            if normalized not in depths:
                depths[normalized] = 0
                queue.append(normalized)
        while queue:
            current = queue.popleft()
            depth = depths[current]
            if depth >= max_depth:
                continue
            for importer in graph.importers.get(current, ()):
                if importer not in depths:
                    depths[importer] = depth + 1
                    queue.append(importer)
        return depths


SCHEMA_STATEMENTS = (
    "CREATE CONSTRAINT repository_id IF NOT EXISTS "
    "FOR (r:Repository) REQUIRE r.repository_id IS UNIQUE",
    "CREATE CONSTRAINT source_file_path IF NOT EXISTS "
    "FOR (f:SourceFile) REQUIRE (f.repository_id, f.path) IS UNIQUE",
    "CREATE CONSTRAINT test_id IF NOT EXISTS "
    "FOR (t:Test) REQUIRE (t.repository_id, t.test_id) IS UNIQUE",
)

# The fingerprint is cleared first and written last, so a save that dies halfway leaves a
# snapshot that load_snapshot will never return.
CLEAR_FINGERPRINT = (
    "MERGE (r:Repository {repository_id: $repository_id}) SET r.fingerprint = null"
)
DELETE_SNAPSHOT = (
    "MATCH (n) WHERE (n:SourceFile OR n:Test) AND n.repository_id = $repository_id "
    "DETACH DELETE n"
)
WRITE_FILES = (
    "MATCH (r:Repository {repository_id: $repository_id}) "
    "UNWIND $rows AS row "
    "MERGE (f:SourceFile {repository_id: $repository_id, path: row.path}) "
    "SET f.language = row.language "
    "MERGE (r)-[:CONTAINS_FILE]->(f)"
)
WRITE_EDGES = (
    "UNWIND $rows AS row "
    "MERGE (s:SourceFile {repository_id: $repository_id, path: row.source}) "
    "ON CREATE SET s.language = row.source_language "
    "MERGE (t:SourceFile {repository_id: $repository_id, path: row.target}) "
    "ON CREATE SET t.language = row.target_language "
    "MERGE (s)-[:FILE_DEPENDS_ON_FILE]->(t)"
)
WRITE_TESTS = (
    "UNWIND $rows AS row "
    "MERGE (f:SourceFile {repository_id: $repository_id, path: row.file_path}) "
    "ON CREATE SET f.language = row.language "
    "MERGE (t:Test {repository_id: $repository_id, test_id: row.test_id}) "
    "SET t.name = row.name, t.framework = row.framework, t.suite = row.suite, "
    "t.file_path = row.file_path "
    "MERGE (t)-[:DEFINED_IN]->(f)"
)
SET_FINGERPRINT = (
    "MATCH (r:Repository {repository_id: $repository_id}) "
    "SET r.fingerprint = $fingerprint, r.indexed_at = $indexed_at"
)
READ_FINGERPRINT = (
    "MATCH (r:Repository {repository_id: $repository_id}) RETURN r.fingerprint AS fingerprint"
)
READ_FILES = (
    "MATCH (:Repository {repository_id: $repository_id})-[:CONTAINS_FILE]->(f:SourceFile) "
    "RETURN f.path AS path"
)
READ_EDGES = (
    "MATCH (s:SourceFile {repository_id: $repository_id})"
    "-[:FILE_DEPENDS_ON_FILE]->(t:SourceFile) "
    "RETURN s.path AS source, t.path AS target"
)
# {max_depth} is formatted in (validated int 1..10): Neo4j cannot parameterise var-length bounds.
IMPACTED_TESTS_TEMPLATE = (
    "MATCH (changed:SourceFile {{repository_id: $repository_id}}) "
    "WHERE changed.path IN $changed_paths "
    "MATCH p = (t:Test {{repository_id: $repository_id}})-[:DEFINED_IN]->(:SourceFile)"
    "-[:FILE_DEPENDS_ON_FILE*0..{max_depth}]->(changed) "
    "WITH t, min(length(p)) - 1 AS depth "
    "RETURN t.test_id AS test_id, t.name AS name, t.file_path AS file_path, "
    "t.framework AS framework, t.suite AS suite, depth "
    "ORDER BY depth, file_path, test_id"
)


def impacted_tests_query(max_depth: int) -> str:
    return IMPACTED_TESTS_TEMPLATE.format(max_depth=validate_depth(max_depth))


class Neo4jGraphStore(GraphStore):
    """Neo4j-backed store. `neo4j` is imported lazily so this module loads without a server.

    Pass `driver` to inject a pre-built (or fake) driver; otherwise one is created from
    uri/username/password.
    """

    def __init__(
        self,
        uri: str,
        username: str,
        password: str,
        database: str | None = None,
        driver: Any = None,
    ) -> None:
        if driver is None:
            from neo4j import GraphDatabase

            driver = GraphDatabase.driver(uri, auth=(username, password))
        self._driver = driver
        self.database = database

    def _session(self) -> Any:
        if self.database:
            return self._driver.session(database=self.database)
        return self._driver.session()

    def apply_schema(self) -> None:
        with self._session() as session:
            for statement in SCHEMA_STATEMENTS:
                session.run(statement).consume()

    def save_snapshot(
        self,
        repository_id: str,
        fingerprint: str,
        graph: ImportGraph,
        tests: list[StoredTest],
    ) -> None:
        file_rows = [
            {"path": path, "language": language_for(path)} for path in sorted(graph.files)
        ]
        edge_rows = [
            {
                "source": source,
                "target": target,
                "source_language": language_for(source),
                "target_language": language_for(target),
            }
            for source, targets in sorted(graph.imports.items())
            for target in sorted(targets)
        ]
        test_rows = [
            {
                "test_id": test.test_id,
                "name": test.name,
                "file_path": normalize_path(test.file_path),
                "framework": test.framework,
                "suite": test.suite,
                "language": language_for(test.file_path),
            }
            for test in tests
        ]
        with self._session() as session:
            session.run(CLEAR_FINGERPRINT, repository_id=repository_id).consume()
            session.run(DELETE_SNAPSHOT, repository_id=repository_id).consume()
            for query, rows in (
                (WRITE_FILES, file_rows),
                (WRITE_EDGES, edge_rows),
                (WRITE_TESTS, test_rows),
            ):
                for batch in _batches(rows):
                    session.run(query, repository_id=repository_id, rows=batch).consume()
            session.run(
                SET_FINGERPRINT,
                repository_id=repository_id,
                fingerprint=fingerprint,
                indexed_at=datetime.now(UTC).isoformat(),
            ).consume()

    def load_snapshot(self, repository_id: str, fingerprint: str) -> ImportGraph | None:
        with self._session() as session:
            record = session.run(READ_FINGERPRINT, repository_id=repository_id).single()
            if record is None or record["fingerprint"] != fingerprint:
                return None
            graph = ImportGraph()
            for row in session.run(READ_FILES, repository_id=repository_id):
                graph.files.add(row["path"])
            for row in session.run(READ_EDGES, repository_id=repository_id):
                graph.add_edge(row["source"], row["target"])
        return graph

    def impacted_tests(
        self,
        repository_id: str,
        changed_paths: list[str],
        max_depth: int = 4,
    ) -> list[tuple[StoredTest, int]]:
        query = impacted_tests_query(max_depth)
        paths = sorted({normalize_path(path) for path in changed_paths})
        if not paths:
            return []
        with self._session() as session:
            records = list(
                session.run(query, repository_id=repository_id, changed_paths=paths)
            )
        hits = [
            (
                StoredTest(
                    test_id=row["test_id"],
                    name=row["name"],
                    file_path=row["file_path"],
                    framework=row["framework"],
                    suite=row["suite"],
                ),
                int(row["depth"]),
            )
            for row in records
        ]
        return _sort_hits(hits)

    def close(self) -> None:
        self._driver.close()
