from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Open Impact Agent"
    environment: str = "local"
    log_level: str = "INFO"

    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = "impact-agent"
    neo4j_database: str | None = None

    # Graph snapshot store: "memory" (process-local), "neo4j", or "none".
    graph_store: str = "memory"

    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str | None = None
    qdrant_collection: str = "test_chunks"

    # Vector store for semantic test matching: "none", "memory", or "qdrant".
    vector_store: str = "none"
    vector_min_similarity: float = 0.5
    vector_max_points: int = 40

    # Embeddings: "hash" (offline, default), "fastembed" (optional package), or "openai"
    # (any OpenAI-compatible /embeddings endpoint, e.g. Ollama at http://localhost:11434/v1).
    embedding_provider: str = "hash"
    embedding_model: str | None = None
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: str | None = None

    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    anthropic_api_key: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str = "http://localhost:11434"

    github_token: str | None = None
    gitlab_token: str | None = None
    bitbucket_username: str | None = None
    bitbucket_app_password: str | None = None
    bitbucket_token: str | None = None

    @property
    def resolved_embedding_api_key(self) -> str | None:
        """EMBEDDING_API_KEY, falling back to OPENAI_API_KEY."""
        return self.embedding_api_key or self.openai_api_key


@lru_cache
def get_settings() -> Settings:
    return Settings()

