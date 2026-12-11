"""Custom OpenAI-compatible endpoint: base URL + optional key + model
(e.g. Ollama http://localhost:11434/v1, LM Studio http://localhost:1234/v1, vLLM, a company gateway)."""
from __future__ import annotations

from .base import AIProvider, OpenAICompatibleProvider, ProviderError


class CustomProvider(OpenAICompatibleProvider):
    name = "custom"
    label = "Custom (OpenAI-compatible)"
    supports_vision = False      # set per instance from ProviderConfig.extra["vision"]
    default_model = ""
    default_base_url = ""
    needs_key = False

    def __init__(self, api_key: str, model: str, base_url: str | None = None, temperature: float = 0.2,
                 timeout: int = 120, vision: bool = False):
        base = (base_url or "").strip().rstrip("/")
        for suffix in ("/chat/completions", "/completions"):
            if base.endswith(suffix):
                base = base[: -len(suffix)]
        super().__init__(api_key, model, base, temperature, timeout)
        self.supports_vision = bool(vision)

    def before_chat(self) -> None:
        if not self.base_url:
            raise ProviderError("Custom provider: no base URL configured (e.g. http://localhost:11434/v1).",
                                provider=self.name)
        if not self.base_url.startswith(("http://", "https://")):
            raise ProviderError("Custom provider: the base URL must start with http:// or https://",
                                provider=self.name)
        AIProvider.before_chat(self)
