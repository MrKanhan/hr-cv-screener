"""DeepSeek (OpenAI-compatible, https://api.deepseek.com)."""
from __future__ import annotations

from .base import OpenAICompatibleProvider


class DeepSeekProvider(OpenAICompatibleProvider):
    name = "deepseek"
    label = "DeepSeek"
    supports_vision = False
    # default model id: registry.CATALOG (single place for editable defaults)
    default_base_url = "https://api.deepseek.com"
