"""Anthropic Messages API (https://api.anthropic.com/v1/messages).

Differences from the OpenAI format: `x-api-key` + `anthropic-version` headers, the system prompt is a separate
top-level field, `max_tokens` is required, images are base64 `image` content blocks, and there is no
`response_format` (JSON-only output is requested in the system prompt instead).
"""
from __future__ import annotations

from .base import AIProvider, ChatResult, ProviderError, b64, first_user_index, image_mime

API_VERSION = "2023-06-01"
JSON_ONLY_NOTE = "Respond with one JSON object only - no prose, no markdown code fences."


class AnthropicProvider(AIProvider):
    name = "anthropic"
    label = "Anthropic (Claude)"
    supports_vision = True
    # default model id: registry.CATALOG (single place for editable defaults)
    default_base_url = "https://api.anthropic.com/v1"
    max_tokens = 8192

    def _headers(self) -> dict:
        return {"x-api-key": self.api_key, "anthropic-version": API_VERSION, "content-type": "application/json"}

    def build_payload(self, messages: list[dict], *, json_mode: bool, images: list[bytes] | None,
                      drop: set[str], test: bool = False) -> dict:
        system_parts = [str(m["content"]) for m in messages if m.get("role") == "system"]
        if json_mode:
            system_parts.append(JSON_ONLY_NOTE)
        conv: list[dict] = []
        for m in messages:
            role = m.get("role")
            if role not in ("user", "assistant"):
                continue
            if conv and conv[-1]["role"] == role and isinstance(conv[-1]["content"], str) \
                    and isinstance(m["content"], str):
                conv[-1]["content"] += "\n\n" + m["content"]    # the API needs alternating roles
            else:
                conv.append({"role": role, "content": m["content"]})
        if images:
            idx = first_user_index(conv)
            if idx is not None:
                text = conv[idx]["content"]
                blocks = [{"type": "image", "source": {"type": "base64", "media_type": image_mime(img),
                                                       "data": b64(img)}} for img in images]
                blocks += [{"type": "text", "text": text}] if isinstance(text, str) else list(text)
                conv[idx] = {"role": "user", "content": blocks}
        payload = {"model": self.model, "max_tokens": 32 if test else self.max_tokens, "messages": conv}
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)
        if "temperature" not in drop:
            payload["temperature"] = 0 if test else self.temperature
        return payload

    def _chat_once(self, messages, *, json_mode, images, drop, test=False) -> ChatResult:
        payload = self.build_payload(messages, json_mode=json_mode, images=images, drop=drop, test=test)
        data = self._request("POST", f"{self.base_url}/messages", headers=self._headers(), payload=payload,
                             timeout=30 if test else None)
        if data.get("type") == "error":
            err = data.get("error") or {}
            raise ProviderError(f"{self.label}: {err.get('message') or 'error'}", provider=self.name,
                                model=self.model)
        text = "".join(b.get("text", "") for b in (data.get("content") or [])
                       if isinstance(b, dict) and b.get("type") == "text").strip()
        if not text and not test:
            raise ProviderError(f"{self.label}: {self.model} returned an empty reply "
                                f"(stop_reason={data.get('stop_reason')})", provider=self.name, model=self.model)
        return ChatResult(text=text, model=str(data.get("model") or self.model), usage=data.get("usage") or {},
                          raw=data)

    def json_mode_supported(self) -> bool:
        # no response_format parameter: JSON-only output is requested in the system prompt instead
        return True

    def list_models(self) -> list[dict]:
        data = self._request("GET", f"{self.base_url}/models", headers=self._headers(),
                             params={"limit": 100}, timeout=30)
        out = [{"id": m["id"], "name": m.get("display_name") or m["id"], "vision": True, "free": None,
                "context_length": m.get("context_window") or m.get("max_input_tokens")}
               for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]
        return out
