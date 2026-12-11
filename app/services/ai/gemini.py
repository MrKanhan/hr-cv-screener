"""Google Gemini through its OpenAI-compatible endpoint
(https://generativelanguage.googleapis.com/v1beta/openai/). Images go as `image_url` data URIs, which this
endpoint accepts natively."""
from __future__ import annotations

from .base import OpenAICompatibleProvider


class GeminiProvider(OpenAICompatibleProvider):
    name = "gemini"
    label = "Google Gemini"
    supports_vision = True
    # default model id: registry.CATALOG (single place for editable defaults)
    default_base_url = "https://generativelanguage.googleapis.com/v1beta/openai"
