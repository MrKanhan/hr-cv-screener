"""'local' entry of the provider registry: the offline Local Model (rule checker + embeddings + trained ranker).

The analyzer runs the local engine directly (app.services.local.engine.analyze); this class exists so the provider
list, the connection test and the registry treat 'local' like any other provider. It has no chat endpoint.
"""
from __future__ import annotations

from .base import AIProvider, ChatResult, ProviderError


class LocalProvider(AIProvider):
    name = "local"
    label = "Local model (offline)"
    supports_vision = False
    default_model = ""
    needs_key = False

    def __init__(self, api_key: str = "", model: str = "", base_url: str | None = None, temperature: float = 0.2,
                 timeout: int = 120):
        # model / base_url carry the optional Ollama model and URL (used only to word summaries)
        super().__init__(api_key or "", model or "", base_url, temperature, timeout)

    def before_chat(self) -> None:   # no key / model needed
        return None

    def chat(self, messages: list[dict], *, json_mode: bool = True, images: list[bytes] | None = None) -> ChatResult:
        raise ProviderError("The local model has no chat endpoint: CVs are analysed by the offline local engine "
                            "(rule checker + embeddings + trained ranker), not by a chat model.",
                            provider=self.name, model=self.model)

    def _chat_once(self, messages, *, json_mode, images, drop, test=False) -> ChatResult:
        raise ProviderError("The local model has no chat endpoint.", provider=self.name, model=self.model)

    def test_connection(self) -> tuple[bool, str]:
        """Load the active model version and the embedding model (no network)."""
        try:
            from ..local.embeddings import get_embedder
            from ..local.errors import LocalModelUnavailable
            from ..local.versions import load_active_ranker
        except ImportError as e:
            return False, f"the local model is not available ({e})"
        try:
            _ranker, version = load_active_ranker()
            emb = get_embedder()
            emb.encode(["test"])
        except LocalModelUnavailable as e:
            return False, str(e)
        except Exception as e:  # never leak a traceback to the UI
            return False, f"the local model could not be loaded ({type(e).__name__}: {str(e)[:200]})"
        v = f"v{version}" if version is not None else "(default)"
        return True, f"Local model {v} ready (embedding model {getattr(emb, 'name', '')})"

    def list_models(self) -> list[dict]:
        return []


Provider = LocalProvider
