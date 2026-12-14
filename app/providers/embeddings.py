"""Text embedders used to build and query the vector store.

`HashingEmbedder` is the default: deterministic, dependency-free feature hashing over
identifier-aware tokens. It needs no model download, so it works offline and in CI, and it
is good at matching code identifiers (``CartService.addItem`` vs ``test_cart_service_add_item``).
`FastEmbedEmbedder` and `OpenAICompatibleEmbedder` give real semantic embeddings when a
local model or an embeddings API is available.
"""

import hashlib
import math
import re
from collections.abc import Iterable
from typing import Any

DEFAULT_HASH_DIMENSION = 384
DEFAULT_FASTEMBED_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_OPENAI_MODEL = "text-embedding-3-small"

_WORD_PATTERN = re.compile(r"[A-Za-z0-9]+")
# Splits "HTTPServerError2" -> HTTP, Server, Error, 2 and "addItem" -> add, Item.
_CAMEL_PATTERN = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "if", "in", "is",
        "it", "of", "on", "or", "the", "this", "to", "with",
        # code noise that appears in nearly every test/source chunk
        "def", "self", "return", "import", "test", "tests", "spec", "py", "ts", "js",
    }
)


class Embedder:
    """Turns texts into fixed-size dense vectors."""

    name: str = "embedder"
    dimension: int = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


def tokenize(text: str) -> list[str]:
    """Identifier-aware tokens: splits camelCase, snake_case, kebab-case, dots and paths."""
    tokens: list[str] = []
    for word in _WORD_PATTERN.findall(text):
        for part in _CAMEL_PATTERN.findall(word):
            token = part.lower()
            if len(token) < 2 or token in STOPWORDS:
                continue
            tokens.append(token)
    return tokens


def _stable_hash(feature: str) -> int:
    return int.from_bytes(hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest(), "big")


class HashingEmbedder(Embedder):
    """Signed feature hashing of unigrams + adjacent bigrams, L2-normalised."""

    def __init__(self, dimension: int = DEFAULT_HASH_DIMENSION, bigram_weight: float = 0.5):
        if dimension < 8:
            raise ValueError("HashingEmbedder dimension must be at least 8")
        self.dimension = dimension
        self.bigram_weight = bigram_weight
        self.name = f"hash-{dimension}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _features(self, tokens: list[str]) -> Iterable[tuple[str, float]]:
        for token in tokens:
            yield f"u:{token}", 1.0
        for left, right in zip(tokens, tokens[1:], strict=False):
            yield f"b:{left}|{right}", self.bigram_weight

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for feature, weight in self._features(tokenize(text)):
            hashed = _stable_hash(feature)
            index = hashed % self.dimension
            sign = 1.0 if (hashed >> 63) & 1 else -1.0
            vector[index] += sign * weight
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]


class FastEmbedEmbedder(Embedder):
    """Local ONNX embeddings via the optional `fastembed` package."""

    def __init__(self, model: str | None = None, dimension: int | None = None):
        try:
            from fastembed import TextEmbedding
        except ImportError as error:  # pragma: no cover - depends on optional package
            raise RuntimeError(
                "EMBEDDING_PROVIDER=fastembed requires the optional 'fastembed' package. "
                "Install it with `pip install fastembed`, or use EMBEDDING_PROVIDER=hash."
            ) from error
        self.model_name = model or DEFAULT_FASTEMBED_MODEL
        self.name = f"fastembed:{self.model_name}"
        self._model = TextEmbedding(model_name=self.model_name)
        self.dimension = dimension or len(self.embed(["dimension probe"])[0])

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [[float(value) for value in vector] for vector in self._model.embed(texts)]


class OpenAICompatibleEmbedder(Embedder):
    """`POST {base_url}/embeddings` — works with OpenAI, Ollama (`/v1`), vLLM, LM Studio, etc."""

    def __init__(
        self,
        model: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        dimension: int | None = None,
        timeout: float = 60.0,
        batch_size: int = 128,
        client: Any = None,
    ):
        import httpx

        self.model_name = model or DEFAULT_OPENAI_MODEL
        self.name = f"openai:{self.model_name}"
        self.base_url = base_url.rstrip("/")
        self.batch_size = batch_size
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = client or httpx.Client(timeout=timeout)
        self._dimension = dimension

    @property
    def dimension(self) -> int:  # type: ignore[override]
        if self._dimension is None:
            self._dimension = len(self.embed(["dimension probe"])[0])
        return self._dimension

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(self._embed_batch(texts[start : start + self.batch_size]))
        return vectors

    def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        response = self._client.post(
            f"{self.base_url}/embeddings",
            json={"model": self.model_name, "input": texts},
            headers=self._headers,
        )
        response.raise_for_status()
        data = sorted(response.json()["data"], key=lambda item: item.get("index", 0))
        if len(data) != len(texts):
            raise RuntimeError(
                f"Embedding API returned {len(data)} vectors for {len(texts)} inputs"
            )
        vectors = [[float(value) for value in item["embedding"]] for item in data]
        if vectors and self._dimension is None:
            self._dimension = len(vectors[0])
        return vectors
