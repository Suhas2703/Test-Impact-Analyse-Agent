import os
import uuid

import pytest

from app.agents.graph import ImportGraph
from app.core.config import Settings
from app.providers import factory
from app.providers.graphstore import (
    BATCH_SIZE,
    CLEAR_FINGERPRINT,
    DELETE_SNAPSHOT,
    READ_EDGES,
    READ_FILES,
    READ_FINGERPRINT,
    SCHEMA_STATEMENTS,
    SET_FINGERPRINT,
    WRITE_EDGES,
    WRITE_FILES,
    WRITE_TESTS,
    InMemoryGraphStore,
    Neo4jGraphStore,
    StoredTest,
    impacted_tests_query,
)


def sample_graph() -> ImportGraph:
    graph = ImportGraph(
        files={
            "app/cart.py",
            "app/pricing.py",
            "app/billing.py",
            "tests/test_cart.py",
            "tests/test_checkout.py",
            "tests/test_billing.py",
        }
    )
    graph.add_edge("app/cart.py", "app/pricing.py")
    graph.add_edge("tests/test_cart.py", "app/cart.py")
    graph.add_edge("tests/test_checkout.py", "app/cart.py")
    graph.add_edge("tests/test_billing.py", "app/billing.py")
    return graph


TESTS = [
    StoredTest("t-cart", "test_add_item", "tests/test_cart.py", "pytest", "cart"),
    StoredTest("t-checkout", "test_checkout", "tests/test_checkout.py", "pytest", None),
    StoredTest("t-billing", "test_invoice", "tests/test_billing.py", "pytest", None),
]


# --- in-memory -------------------------------------------------------------------------


def test_in_memory_snapshot_roundtrip_requires_matching_fingerprint():
    store = InMemoryGraphStore()
    graph = sample_graph()
    store.save_snapshot("repo", "sha-1", graph, TESTS)
    graph.add_edge("app/billing.py", "app/pricing.py")  # caller mutation must not leak in

    loaded = store.load_snapshot("repo", "sha-1")
    assert loaded is not None
    assert loaded.files == sample_graph().files
    assert loaded.imports == sample_graph().imports
    assert loaded.importers == sample_graph().importers
    assert store.load_snapshot("repo", "sha-2") is None
    assert store.load_snapshot("other", "sha-1") is None

    store.save_snapshot("repo", "sha-2", ImportGraph(files={"x.py"}), [])
    assert store.load_snapshot("repo", "sha-1") is None
    assert store.load_snapshot("repo", "sha-2").files == {"x.py"}


def test_in_memory_impacted_tests_depths_and_limits():
    store = InMemoryGraphStore()
    store.save_snapshot("repo", "sha", sample_graph(), TESTS)

    hits = store.impacted_tests("repo", ["app/pricing.py"])
    assert [(test.test_id, depth) for test, depth in hits] == [("t-cart", 2), ("t-checkout", 2)]

    assert [(t.test_id, d) for t, d in store.impacted_tests("repo", ["app/pricing.py"], 1)] == []
    hits = store.impacted_tests("repo", [".\\app\\cart.py", "tests/test_billing.py"])
    assert [(t.test_id, d) for t, d in hits] == [
        ("t-billing", 0),
        ("t-cart", 1),
        ("t-checkout", 1),
    ]
    assert store.impacted_tests("missing", ["app/cart.py"]) == []
    with pytest.raises(ValueError):
        store.impacted_tests("repo", ["app/cart.py"], max_depth=0)
    with pytest.raises(ValueError):
        store.impacted_tests("repo", ["app/cart.py"], max_depth=11)


# --- Neo4j with a fake driver ----------------------------------------------------------


class FakeResult:
    def __init__(self, records: list[dict]):
        self.records = records

    def __iter__(self):
        return iter(self.records)

    def single(self):
        return self.records[0] if self.records else None

    def consume(self):
        return None


class FakeSession:
    def __init__(self, driver: "FakeDriver"):
        self.driver = driver

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query: str, **params):
        self.driver.calls.append((query, params))
        for marker, records in self.driver.responses:
            if marker == query:
                return FakeResult(records)
        return FakeResult([])


class FakeDriver:
    def __init__(self, responses: list[tuple[str, list[dict]]] | None = None):
        self.responses = responses or []
        self.calls: list[tuple[str, dict]] = []
        self.sessions: list[dict] = []
        self.closed = False

    def session(self, **kwargs):
        self.sessions.append(kwargs)
        return FakeSession(self)

    def close(self):
        self.closed = True


def test_neo4j_apply_schema_issues_constraints_on_configured_database():
    driver = FakeDriver()
    store = Neo4jGraphStore("bolt://x", "u", "p", database="impact", driver=driver)
    store.apply_schema()
    assert [query for query, _ in driver.calls] == list(SCHEMA_STATEMENTS)
    assert all("IF NOT EXISTS" in query for query in SCHEMA_STATEMENTS)
    assert driver.sessions == [{"database": "impact"}]
    store.close()
    assert driver.closed


def test_neo4j_save_snapshot_replaces_then_writes_in_batches():
    driver = FakeDriver()
    store = Neo4jGraphStore("bolt://x", "u", "p", driver=driver)
    graph = sample_graph()
    for index in range(BATCH_SIZE + 5):  # force a second file batch
        graph.files.add(f"gen/m{index}.py")
    store.save_snapshot("repo", "sha-1", graph, TESTS)

    queries = [query for query, _ in driver.calls]
    assert queries[0] == CLEAR_FINGERPRINT
    assert queries[1] == DELETE_SNAPSHOT and "DETACH DELETE" in DELETE_SNAPSHOT
    assert queries[-1] == SET_FINGERPRINT
    assert queries.count(WRITE_FILES) == 2
    assert queries.count(WRITE_EDGES) == 1
    assert queries.count(WRITE_TESTS) == 1
    assert driver.sessions == [{}]

    file_rows = [row for q, p in driver.calls if q == WRITE_FILES for row in p["rows"]]
    assert len(file_rows) == len(graph.files)
    assert {"path": "app/cart.py", "language": "python"} in file_rows
    assert all(len(p["rows"]) <= BATCH_SIZE for q, p in driver.calls if "rows" in p)

    edge_params = next(p for q, p in driver.calls if q == WRITE_EDGES)
    assert edge_params["repository_id"] == "repo"
    assert {(row["source"], row["target"]) for row in edge_params["rows"]} == {
        (source, target) for source, targets in graph.imports.items() for target in targets
    }
    test_rows = next(p for q, p in driver.calls if q == WRITE_TESTS)["rows"]
    assert test_rows[0] == {
        "test_id": "t-cart",
        "name": "test_add_item",
        "file_path": "tests/test_cart.py",
        "framework": "pytest",
        "suite": "cart",
        "language": "python",
    }
    final = driver.calls[-1][1]
    assert final["fingerprint"] == "sha-1" and final["repository_id"] == "repo"
    assert final["indexed_at"]
    # every statement is parameterised: no repository id / paths baked into Cypher text
    assert not any("repo" in query.replace("repository", "") for query in queries)


def test_neo4j_load_snapshot_reconstructs_graph():
    driver = FakeDriver(
        responses=[
            (READ_FINGERPRINT, [{"fingerprint": "sha-1"}]),
            (READ_FILES, [{"path": "a.py"}, {"path": "b.py"}, {"path": "c.py"}]),
            (
                READ_EDGES,
                [{"source": "a.py", "target": "b.py"}, {"source": "b.py", "target": "c.py"}],
            ),
        ]
    )
    store = Neo4jGraphStore("bolt://x", "u", "p", driver=driver)
    graph = store.load_snapshot("repo", "sha-1")
    assert graph is not None
    assert graph.files == {"a.py", "b.py", "c.py"}
    assert graph.imports == {"a.py": {"b.py"}, "b.py": {"c.py"}}
    assert graph.importers == {"b.py": {"a.py"}, "c.py": {"b.py"}}
    assert all(params == {"repository_id": "repo"} for _, params in driver.calls)


def test_neo4j_load_snapshot_returns_none_on_fingerprint_mismatch_or_missing_repo():
    driver = FakeDriver(responses=[(READ_FINGERPRINT, [{"fingerprint": "sha-1"}])])
    store = Neo4jGraphStore("bolt://x", "u", "p", driver=driver)
    assert store.load_snapshot("repo", "sha-2") is None
    assert [query for query, _ in driver.calls] == [READ_FINGERPRINT]

    empty = Neo4jGraphStore("bolt://x", "u", "p", driver=FakeDriver())
    assert empty.load_snapshot("repo", "sha-1") is None


def test_neo4j_impacted_tests_query_and_mapping():
    query = impacted_tests_query(3)
    assert "[:FILE_DEPENDS_ON_FILE*0..3]" in query
    assert "min(length(p))" in query
    records = [
        {"test_id": "t2", "name": "b", "file_path": "tests/b.py", "framework": "pytest",
         "suite": None, "depth": 2},
        {"test_id": "t1", "name": "a", "file_path": "tests/a.py", "framework": "pytest",
         "suite": "s", "depth": 0},
    ]
    driver = FakeDriver(responses=[(query, records)])
    store = Neo4jGraphStore("bolt://x", "u", "p", driver=driver)

    hits = store.impacted_tests("repo", ["app\\x.py", "./app/x.py", "app/y.py"], max_depth=3)
    assert hits == [
        (StoredTest("t1", "a", "tests/a.py", "pytest", "s"), 0),
        (StoredTest("t2", "b", "tests/b.py", "pytest", None), 2),
    ]
    assert driver.calls == [
        (query, {"repository_id": "repo", "changed_paths": ["app/x.py", "app/y.py"]})
    ]
    assert store.impacted_tests("repo", [], max_depth=3) == []


@pytest.mark.parametrize("bad", [0, 11, -1, "3", 2.0, True])
def test_neo4j_impacted_tests_rejects_unsafe_depth(bad):
    store = Neo4jGraphStore("bolt://x", "u", "p", driver=FakeDriver())
    with pytest.raises(ValueError):
        store.impacted_tests("repo", ["a.py"], max_depth=bad)


def test_neo4j_store_constructs_real_driver_lazily_without_connecting():
    store = Neo4jGraphStore("bolt://localhost:1", "neo4j", "pw")
    store.close()


# --- factory ---------------------------------------------------------------------------


def test_factory_graph_store_selection():
    factory.reset_provider_cache()
    first = factory.get_graph_store(Settings(graph_store="memory"))
    assert isinstance(first, InMemoryGraphStore)
    assert factory.get_graph_store(Settings(graph_store="memory")) is first
    assert factory.get_graph_store(Settings(graph_store="none")) is None
    neo = factory.get_graph_store(Settings(graph_store="neo4j", neo4j_uri="bolt://localhost:1"))
    assert isinstance(neo, Neo4jGraphStore)
    with pytest.raises(ValueError, match="GRAPH_STORE"):
        factory.get_graph_store(Settings(graph_store="sqlite"))
    factory.reset_provider_cache()


# --- live Neo4j (opt-in) ---------------------------------------------------------------


@pytest.mark.skipif(not os.getenv("NEO4J_TEST_URI"), reason="set NEO4J_TEST_URI to run")
def test_neo4j_live_roundtrip_and_impact():
    store = Neo4jGraphStore(
        os.environ["NEO4J_TEST_URI"],
        os.getenv("NEO4J_TEST_USERNAME", "neo4j"),
        os.getenv("NEO4J_TEST_PASSWORD", "impact-agent"),
        database=os.getenv("NEO4J_TEST_DATABASE") or None,
    )
    repository_id = f"pytest-{uuid.uuid4()}"
    try:
        store.apply_schema()
        store.save_snapshot(repository_id, "sha-1", sample_graph(), TESTS)
        loaded = store.load_snapshot(repository_id, "sha-1")
        assert loaded is not None
        assert loaded.files == sample_graph().files
        assert loaded.imports == sample_graph().imports
        assert store.load_snapshot(repository_id, "sha-2") is None
        hits = store.impacted_tests(repository_id, ["app/pricing.py"])
        assert [(t.test_id, d) for t, d in hits] == [("t-cart", 2), ("t-checkout", 2)]
        store.save_snapshot(repository_id, "sha-2", ImportGraph(files={"x.py"}), [])
        assert store.impacted_tests(repository_id, ["app/pricing.py"]) == []
    finally:
        with store._session() as session:
            session.run(
                "MATCH (n) WHERE n.repository_id = $repository_id DETACH DELETE n",
                repository_id=repository_id,
            ).consume()
        store.close()
