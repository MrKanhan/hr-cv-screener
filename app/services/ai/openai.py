"""OpenAI (https://api.openai.com/v1, chat/completions)."""
from __future__ import annotations

from .base import OpenAICompatibleProvider


class OpenAIProvider(OpenAICompatibleProvider):
    name = "openai"
    label = "OpenAI"
    supports_vision = True
    # default model id: registry.CATALOG (single place for editable defaults)
    default_base_url = "https://api.openai.com/v1"
