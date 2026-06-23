from dataclasses import dataclass
from enum import StrEnum


class LlmProviderName(StrEnum):
    openai = "openai"
    anthropic = "anthropic"
    gemini = "gemini"
    ollama = "ollama"


@dataclass(frozen=True)
class RankingPrompt:
    system: str
    user: str


class LlmProvider:
    def rank(self, prompt: RankingPrompt) -> str:
        raise NotImplementedError


class DeferredLlmProvider(LlmProvider):
    """Production boundary for provider SDK integrations.

    The first OSS version keeps ranking deterministic in the impact agent. This
    interface is where OpenAI, Anthropic, Gemini, and Ollama clients plug in.
    """

    def __init__(self, name: LlmProviderName) -> None:
        self.name = name

    def rank(self, prompt: RankingPrompt) -> str:
        raise NotImplementedError(f"{self.name} LLM provider is not configured.")


def get_llm_provider(name: str) -> LlmProvider:
    return DeferredLlmProvider(LlmProviderName(name))

