from dataclasses import dataclass


@dataclass(frozen=True)
class EmbeddedChunk:
    chunk_id: str
    text: str
    payload: dict[str, object]


class EmbeddingAgent:
    """Qdrant-ready embedding boundary using deterministic local fallback vectors."""

    def chunk_text(self, text: str, chunk_size: int = 1200) -> list[str]:
        return [text[index : index + chunk_size] for index in range(0, len(text), chunk_size)]

    def embed(self, text: str) -> list[float]:
        seed = sum(ord(char) for char in text)
        return [((seed + index * 31) % 997) / 997 for index in range(32)]

