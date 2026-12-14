import json
import math

import httpx
import pytest

from app.core.config import Settings
from app.providers import factory
from app.providers.embeddings import (
    FastEmbedEmbedder,
    HashingEmbedder,
    OpenAICompatibleEmbedder,
    tokenize,
)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return 0.0 if na == 0 or nb == 0 else dot / (na * nb)


def test_tokenize_splits_identifiers_and_drops_noise():
    assert tokenize("CartService.addItem") == ["cart", "service", "add", "item"]
    assert tokenize("tests/test_cart_service.py::test_add-item") == [
        "cart", "service", "add", "item",
    ]
    assert tokenize("HTTPServerError a of") == ["http", "server", "error"]


def test_hashing_embedder_shape_norm_and_determinism():
    embedder = HashingEmbedder()
    assert embedder.dimension == 384
    first, second = embedder.embed(["CartService add item", "CartService add item"])
    assert len(first) == 384
    assert math.isclose(math.sqrt(sum(v * v for v in first)), 1.0, rel_tol=1e-9)
    assert cosine(first, second) == pytest.approx(1.0)
    # stable across instances (blake2b, not the salted builtin hash)
    assert HashingEmbedder().embed(["CartService add item"])[0] == first


def test_hashing_embedder_similarity_ranking():
    query, related, unrelated = HashingEmbedder().embed(
        ["CartService add item", "test_cart_service_add_item", "billing invoice pdf"]
    )
    assert cosine(query, related) > 0.8
    assert cosine(query, related) > cosine(query, unrelated) + 0.5


def test_hashing_embedder_empty_text_is_zero_vector():
    (vector,) = HashingEmbedder(dimension=16).embed(["  a . _ "])
    assert vector == [0.0] * 16


def test_fastembed_embedder_has_install_hint_when_missing():
    try:
        import fastembed  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError, match="pip install fastembed"):
            FastEmbedEmbedder()
    else:  # pragma: no cover - environment dependent
        pytest.skip("fastembed is installed")


def _mock_client(captured: list[httpx.Request], dimension: int = 3) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        inputs = json.loads(request.content)["input"]
        data = [
            {"index": i, "embedding": [float(i + 1)] * dimension} for i in range(len(inputs))
        ]
        return httpx.Response(200, json={"data": list(reversed(data))})

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openai_compatible_embedder_posts_batches_and_discovers_dimension():
    captured: list[httpx.Request] = []
    embedder = OpenAICompatibleEmbedder(
        model="nomic-embed-text",
        base_url="http://localhost:11434/v1/",
        api_key="secret",
        batch_size=2,
        client=_mock_client(captured, dimension=3),
    )
    vectors = embedder.embed(["a", "b", "c"])
    assert vectors == [[1.0] * 3, [2.0] * 3, [1.0] * 3]  # sorted by index per batch
    assert embedder.dimension == 3
    assert len(captured) == 2
    request = captured[0]
    assert str(request.url) == "http://localhost:11434/v1/embeddings"
    assert request.headers["authorization"] == "Bearer secret"
    body = json.loads(request.content)
    assert body == {"model": "nomic-embed-text", "input": ["a", "b"]}


def test_openai_compatible_embedder_probes_dimension_without_api_key():
    captured: list[httpx.Request] = []
    embedder = OpenAICompatibleEmbedder(client=_mock_client(captured, dimension=5))
    assert embedder.dimension == 5
    assert "authorization" not in captured[0].headers
    assert embedder.name == "openai:text-embedding-3-small"


def test_factory_embedder_selection():
    factory.reset_provider_cache()
    hashed = factory.get_embedder(Settings(embedding_provider="hash"))
    assert isinstance(hashed, HashingEmbedder)
    assert factory.get_embedder(Settings(embedding_provider="HASH")) is hashed
    openai = factory.get_embedder(
        Settings(embedding_provider="openai", embedding_model="m", OPENAI_API_KEY="k")
    )
    assert isinstance(openai, OpenAICompatibleEmbedder)
    assert openai._headers == {"Authorization": "Bearer k"}
    with pytest.raises(ValueError, match="EMBEDDING_PROVIDER"):
        factory.get_embedder(Settings(embedding_provider="word2vec"))
    factory.reset_provider_cache()
