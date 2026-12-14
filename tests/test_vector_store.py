import pytest
from qdrant_client import QdrantClient

from app.core.config import Settings
from app.providers import factory
from app.providers.vectorstore import (
    POINT_KEY,
    InMemoryVectorStore,
    QdrantVectorStore,
    VectorPoint,
    VectorStore,
    qdrant_point_id,
)

COLLECTION = "test_chunks"


def points() -> list[VectorPoint]:
    def point(point_id: str, vector: list[float], repo: str, framework: str) -> VectorPoint:
        return VectorPoint(point_id, vector, {"repository_id": repo, "framework": framework})

    return [
        point("repo-a:cart", [1.0, 0.0, 0.0], "a", "pytest"),
        point("repo-a:checkout", [0.8, 0.6, 0.0], "a", "jest"),
        point("repo-a:billing", [0.0, 0.0, 1.0], "a", "pytest"),
        point("repo-b:cart", [1.0, 0.0, 0.0], "b", "pytest"),
    ]


@pytest.fixture(params=["memory", "qdrant"])
def store(request) -> VectorStore:
    if request.param == "memory":
        instance: VectorStore = InMemoryVectorStore()
    else:
        instance = QdrantVectorStore(client=QdrantClient(":memory:"))
    instance.ensure_collection(COLLECTION, 3)
    yield instance
    instance.close()


def test_ensure_collection_is_idempotent_and_checks_dimension(store):
    store.ensure_collection(COLLECTION, 3)
    with pytest.raises(ValueError):
        store.ensure_collection(COLLECTION, 4)


def test_upsert_and_existing_ids(store):
    assert store.upsert(COLLECTION, points()) == 4
    assert store.upsert(COLLECTION, points()[:1]) == 1  # re-upsert overwrites, no duplicate
    assert store.existing_ids(COLLECTION, ["repo-a:cart", "repo-b:cart", "nope"]) == {
        "repo-a:cart",
        "repo-b:cart",
    }
    assert store.existing_ids(COLLECTION, []) == set()
    assert store.existing_ids("missing", ["repo-a:cart"]) == set()


def test_search_orders_by_cosine_and_returns_original_ids(store):
    store.upsert(COLLECTION, points())
    results = store.search(COLLECTION, [2.0, 0.0, 0.0], filters={"repository_id": "a"})
    assert [result.id for result in results] == ["repo-a:cart", "repo-a:checkout", "repo-a:billing"]
    assert results[0].score == pytest.approx(1.0, abs=1e-5)
    assert results[1].score == pytest.approx(0.8, abs=1e-5)
    assert results[2].score == pytest.approx(0.0, abs=1e-5)
    assert results[0].payload == {"repository_id": "a", "framework": "pytest"}
    assert POINT_KEY not in results[0].payload

    limited = store.search(COLLECTION, [1.0, 0.0, 0.0], limit=1, filters={"repository_id": "b"})
    assert [result.id for result in limited] == ["repo-b:cart"]


def test_search_filters_combine_and_support_any_of(store):
    store.upsert(COLLECTION, points())
    pytest_only = store.search(
        COLLECTION, [1.0, 0.0, 0.0], filters={"repository_id": "a", "framework": "pytest"}
    )
    assert {result.id for result in pytest_only} == {"repo-a:cart", "repo-a:billing"}
    any_repo = store.search(COLLECTION, [1.0, 0.0, 0.0], filters={"repository_id": ["a", "b"]})
    assert len(any_repo) == 4
    assert store.search("missing", [1.0, 0.0, 0.0]) == []


def test_delete_missing_only_touches_that_repository(store):
    store.upsert(COLLECTION, points())
    deleted = store.delete_missing(COLLECTION, "a", keep_ids={"repo-a:cart"})
    assert deleted == 2
    remaining = store.search(COLLECTION, [1.0, 0.0, 0.0], limit=10)
    assert {result.id for result in remaining} == {"repo-a:cart", "repo-b:cart"}
    assert store.delete_missing(COLLECTION, "a", keep_ids={"repo-a:cart"}) == 0
    assert store.delete_missing("missing", "a", keep_ids=set()) == 0


def test_qdrant_ids_are_uuid5_and_payload_keeps_original_key():
    client = QdrantClient(":memory:")
    store = QdrantVectorStore(client=client)
    store.ensure_collection(COLLECTION, 3)
    store.upsert(COLLECTION, points()[:1])
    (record,) = client.retrieve(COLLECTION, ids=[qdrant_point_id("repo-a:cart")])
    assert record.payload[POINT_KEY] == "repo-a:cart"
    assert qdrant_point_id("repo-a:cart") == qdrant_point_id("repo-a:cart")
    info = client.get_collection(COLLECTION)
    assert info.config.params.vectors.distance.name.lower() == "cosine"


def test_in_memory_rejects_wrong_dimension_and_zero_query():
    store = InMemoryVectorStore()
    store.ensure_collection(COLLECTION, 3)
    with pytest.raises(ValueError):
        store.upsert(COLLECTION, [VectorPoint("x", [1.0, 0.0], {})])
    store.upsert(COLLECTION, [VectorPoint("zero", [0.0, 0.0, 0.0], {"repository_id": "a"})])
    assert store.search(COLLECTION, [0.0, 0.0, 0.0]) == []
    assert store.search(COLLECTION, [1.0, 0.0, 0.0])[0].score == 0.0


def test_factory_vector_store_selection():
    factory.reset_provider_cache()
    assert factory.get_vector_store(Settings(vector_store="none")) is None
    memory = factory.get_vector_store(Settings(vector_store="memory"))
    assert isinstance(memory, InMemoryVectorStore)
    assert factory.get_vector_store(Settings(vector_store="memory")) is memory
    with pytest.raises(ValueError, match="VECTOR_STORE"):
        factory.get_vector_store(Settings(vector_store="pinecone"))
    factory.reset_provider_cache()
