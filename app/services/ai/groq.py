"""Groq (OpenAI-compatible, https://api.groq.com/openai/v1)."""
from __future__ import annotations

from .base import OpenAICompatibleProvider


class GroqProvider(OpenAICompatibleProvider):
    name = "groq"
    label = "Groq"
    supports_vision = False
    # default model id: registry.CATALOG (single place for editable defaults)
    default_base_url = "https://api.groq.com/openai/v1"
