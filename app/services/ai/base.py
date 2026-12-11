"""Provider abstraction shared by every cloud / OpenAI-compatible AI backend.

Only `requests` is used (no vendor SDKs). Retry policy (per model):
  * HTTP 429 -> exponential backoff with jitter, honouring Retry-After / X-RateLimit-Reset, at most
    MAX_ATTEMPTS tries and MAX_TOTAL_WAIT seconds of waiting; afterwards the error propagates so the caller
    can fall back to the next model of the chain.
  * 5xx, timeouts and connection errors are retried the same way.
  * 400/401/403/404 are not retried (the provider's message is passed on).
  * A 400 that rejects `response_format` (JSON mode) is retried once without it; a 400 that rejects
    `temperature` is retried once without temperature.
`sleep` is a module attribute so tests can patch it (`monkeypatch.setattr(base, "sleep", fake)`).
"""
from __future__ import annotations

import base64
import email.utils
import json
import logging
import random
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import requests

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 4            # tries per model (first call included)
MAX_TOTAL_WAIT = 60.0       # seconds of backoff per model
BASE_DELAY = 2.0            # first backoff step (2, 4, 8, ... seconds + jitter)
MAX_SINGLE_DELAY = 30.0


def sleep(seconds: float) -> None:
    """Indirection so tests can patch the backoff sleep."""
    time.sleep(seconds)


# --------------------------------------------------------------------------------------------- results/errors
@dataclass
class ChatResult:
    text: str
    model: str
    usage: dict = field(default_factory=dict)
    raw: dict | None = None


# phrases in a 403/404 body meaning "this model cannot be used from here", not "your key is wrong"
_UNAVAILABLE_HINTS = ("region", "no endpoints", "not available", "unavailable", "does not exist", "not found",
                      "no allowed providers", "deprecated")


class ProviderError(Exception):
    """A provider call failed. `retryable` = worth retrying the same model later (5xx, timeout, 429).
    `model_unavailable` = the model itself cannot be used (region block, no endpoints): try another model."""

    model_unavailable = False

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False,
                 provider: str | None = None, model: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable
        self.provider = provider
        self.model = model

    def __str__(self) -> str:
        return self.message


class RateLimitError(ProviderError):
    def __init__(self, message: str, *, retry_after: float | None = None, **kw):
        kw.setdefault("status", 429)
        kw["retryable"] = True
        super().__init__(message, **kw)
        self.retry_after = retry_after


class FreeModeError(ProviderError):
    """OpenRouter free mode is ON and a paid model was selected (never retried, never sent)."""

    def __init__(self, message: str, **kw):
        kw["retryable"] = False
        super().__init__(message, **kw)


# --------------------------------------------------------------------------------------------- helpers
def backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """Delay before retry number `attempt` (0-based). Retry-After wins when given."""
    if retry_after is not None and retry_after >= 0:
        return float(retry_after) + random.uniform(0, 0.5)
    return min(MAX_SINGLE_DELAY, BASE_DELAY * (2 ** attempt)) + random.uniform(0, 1.0)


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")


def _parse_duration(value: str) -> float | None:
    """'1.5s', '6m0s', '20ms' -> seconds (OpenAI/Groq x-ratelimit-reset-* style)."""
    parts = _DURATION.findall(value or "")
    if not parts:
        return None
    mult = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
    return sum(float(n) * mult[u] for n, u in parts)


def parse_retry_after(headers: dict | None, body: dict | None = None) -> float | None:
    """Seconds to wait according to Retry-After / X-RateLimit-Reset (header or OpenRouter error metadata)."""
    hdrs = {str(k).lower(): v for k, v in (headers or {}).items()}
    meta_hdrs = {}
    try:
        meta_hdrs = {str(k).lower(): v for k, v in ((body or {}).get("error", {}).get("metadata", {})
                                                    .get("headers", {}) or {}).items()}
    except AttributeError:
        meta_hdrs = {}
    ra = hdrs.get("retry-after")
    if ra not in (None, ""):
        try:
            return max(0.0, float(ra))
        except (TypeError, ValueError):
            try:
                dt = email.utils.parsedate_to_datetime(str(ra))
                return max(0.0, dt.timestamp() - time.time())
            except (TypeError, ValueError, IndexError):
                pass
    for src in (hdrs, meta_hdrs):
        reset = src.get("x-ratelimit-reset")
        if reset in (None, ""):
            continue
        try:
            v = float(reset)
        except (TypeError, ValueError):
            d = _parse_duration(str(reset))
            if d is not None:
                return d
            continue
        if v > 1e12:          # epoch milliseconds (OpenRouter)
            return max(0.0, v / 1000.0 - time.time())
        if v > 1e9:           # epoch seconds
            return max(0.0, v - time.time())
        return max(0.0, v)    # delta seconds
    for k in ("x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        if hdrs.get(k):
            d = _parse_duration(str(hdrs[k]))
            if d is not None:
                return d
    return None


def _error_message(body: dict | None, text: str) -> str:
    msg = ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or err.get("type") or "")
            meta = err.get("metadata")
            if isinstance(meta, dict) and meta.get("raw"):
                raw = meta["raw"] if isinstance(meta["raw"], str) else json.dumps(meta["raw"], ensure_ascii=False)
                msg = f"{msg} ({raw[:200]})" if msg else raw[:200]
        elif isinstance(err, str):
            msg = err
        elif body.get("message"):
            msg = str(body["message"])
        elif body.get("detail"):
            msg = str(body["detail"])
    if not msg:
        msg = (text or "").strip()[:300] or "no details"
    return re.sub(r"\s+", " ", msg)[:400]


def image_mime(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:4] in (b"GIF8",):
        return "image/gif"
    return "image/png"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def data_uri(data: bytes) -> str:
    return f"data:{image_mime(data)};base64,{b64(data)}"


def _mentions_json_mode(msg: str) -> bool:
    m = (msg or "").lower()
    return any(s in m for s in ("response_format", "response format", "json_object", "json mode",
                                "structured output", "json_schema"))


def first_user_index(messages: list[dict]) -> int | None:
    for i, m in enumerate(messages):
        if m.get("role") == "user":
            return i
    return None


# --------------------------------------------------------------------------------------------- provider base
class AIProvider(ABC):
    name: str = ""
    label: str = ""
    supports_vision: bool = False
    default_model: str = ""
    default_base_url: str | None = None
    needs_key: bool = True
    max_attempts: int = MAX_ATTEMPTS
    max_total_wait: float = MAX_TOTAL_WAIT

    def __init__(self, api_key: str, model: str, base_url: str | None = None, temperature: float = 0.2,
                 timeout: int = 120):
        self.api_key = (api_key or "").strip()
        self.model = (model or self.default_model or "").strip()
        self.base_url = (base_url or self.default_base_url or "").strip().rstrip("/")
        try:
            self.temperature = float(temperature)
        except (TypeError, ValueError):
            self.temperature = 0.2
        self.timeout = timeout
        self._json_mode_ok = True

    def __repr__(self) -> str:   # never include the key
        return f"<{type(self).__name__} model={self.model!r}>"

    # --- capabilities -------------------------------------------------------------------------------------
    @property
    def model_supports_vision(self) -> bool:
        """Whether the *current model* accepts images (OpenRouter looks this up per model)."""
        return bool(self.supports_vision)

    def json_mode_supported(self) -> bool:
        return self._json_mode_ok

    # --- public API ---------------------------------------------------------------------------------------
    def chat(self, messages: list[dict], *, json_mode: bool = True,
             images: list[bytes] | None = None) -> ChatResult:
        """Send a chat request with the retry policy described in the module docstring."""
        self.before_chat()
        use_json = bool(json_mode) and self.json_mode_supported()
        drop: set[str] = set()
        attempt = 0
        waited = 0.0
        while True:
            try:
                return self._chat_once(messages, json_mode=use_json, images=images or None, drop=drop)
            except RateLimitError as e:
                err: ProviderError = e
            except ProviderError as e:
                if e.status in (400, 422) and use_json and _mentions_json_mode(e.message):
                    log.info("%s/%s rejected JSON mode - retrying once without response_format",
                             self.name, self.model)
                    use_json = False
                    self._json_mode_ok = False
                    continue
                if e.status in (400, 422) and "temperature" in e.message.lower() and "temperature" not in drop:
                    log.info("%s/%s rejected temperature - retrying without it", self.name, self.model)
                    drop.add("temperature")
                    continue
                err = e
            if not err.retryable:
                raise err
            attempt += 1
            if attempt >= self.max_attempts:
                raise err
            delay = backoff_delay(attempt - 1, getattr(err, "retry_after", None))
            if waited + delay > self.max_total_wait:
                log.warning("%s/%s: %s - wait of %.0fs exceeds the retry budget, giving up on this model",
                            self.name, self.model, err.message[:120], delay)
                raise err
            log.warning("%s/%s: %s - retry %d/%d in %.1fs", self.name, self.model, err.message[:120],
                        attempt, self.max_attempts - 1, delay)
            sleep(delay)
            waited += delay

    def test_connection(self) -> tuple[bool, str]:
        """One tiny request without retries -> (ok, human readable message)."""
        msgs = [{"role": "user", "content": "Reply with the single word: OK"}]
        try:
            self.before_chat()
            try:
                res = self._chat_once(msgs, json_mode=False, images=None, drop=set(), test=True)
            except ProviderError as e:
                if not (e.status in (400, 422) and "temperature" in e.message.lower()):
                    raise
                res = self._chat_once(msgs, json_mode=False, images=None, drop={"temperature"}, test=True)
            return True, f"OK - {self.label} answered (model {res.model or self.model})"
        except RateLimitError as e:
            return False, f"{e} - try again in a minute or choose another model"
        except ProviderError as e:
            return False, str(e)
        except Exception as e:  # never leak details such as headers
            log.exception("test_connection failed for %s", self.name)
            return False, f"unexpected error: {type(e).__name__}"

    def list_models(self) -> list[dict]:
        """[{id, name, vision, free, context_length}] - empty when the API has no model listing."""
        return []

    # --- hooks for subclasses -----------------------------------------------------------------------------
    def before_chat(self) -> None:
        """Validation before any request (e.g. OpenRouter free mode)."""
        if self.needs_key and not self.api_key:
            raise ProviderError(f"No API key configured for {self.label}. Add one in Settings - AI providers.",
                                provider=self.name, model=self.model)
        if not self.model:
            raise ProviderError(f"No model selected for {self.label}.", provider=self.name)

    @abstractmethod
    def _chat_once(self, messages: list[dict], *, json_mode: bool, images: list[bytes] | None,
                   drop: set[str], test: bool = False) -> ChatResult:
        """One HTTP request. Must raise ProviderError / RateLimitError on failure."""

    # --- HTTP helpers -------------------------------------------------------------------------------------
    def _scrub(self, msg: str) -> str:
        if self.api_key and len(self.api_key) > 6:
            msg = msg.replace(self.api_key, "***")
        return msg

    def _error(self, resp) -> ProviderError:
        status = resp.status_code
        try:
            body = resp.json()
        except ValueError:
            body = None
        msg = self._scrub(_error_message(body, getattr(resp, "text", "")))
        kw = {"provider": self.name, "model": self.model}
        if status == 429:
            return RateLimitError(f"{self.label}: rate limited (HTTP 429) on {self.model}: {msg}",
                                  retry_after=parse_retry_after(dict(resp.headers or {}), body), **kw)
        low = msg.lower()
        if status in (403, 404) and any(h in low for h in _UNAVAILABLE_HINTS):
            err = ProviderError(f"{self.label}: model {self.model} is not available ({msg})", status=status, **kw)
            err.model_unavailable = True
            return err
        if status in (401, 403):
            return ProviderError(f"{self.label}: authentication failed (HTTP {status}): {msg} - check the API key",
                                 status=status, **kw)
        if status == 402:
            return ProviderError(f"{self.label}: payment required / insufficient credits (HTTP 402): {msg}",
                                 status=status, **kw)
        retryable = status >= 500 or status in (408, 409, 425)
        return ProviderError(f"{self.label}: HTTP {status} on {self.model}: {msg}", status=status,
                             retryable=retryable, **kw)

    def _request(self, method: str, url: str, *, headers: dict, payload: dict | None = None,
                 params: dict | None = None, timeout: float | None = None) -> dict:
        kw = {"provider": self.name, "model": self.model}
        try:
            if method == "POST":
                resp = requests.post(url, headers=headers, json=payload, timeout=timeout or self.timeout)
            else:
                resp = requests.get(url, headers=headers, params=params, timeout=timeout or self.timeout)
        except requests.Timeout:
            raise ProviderError(f"{self.label}: request timed out after {timeout or self.timeout}s",
                                retryable=True, **kw) from None
        except requests.RequestException as e:
            raise ProviderError(f"{self.label}: connection error ({type(e).__name__}): "
                                f"{self._scrub(str(e))[:200]}", retryable=True, **kw) from None
        if resp.status_code >= 400:
            raise self._error(resp)
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError(f"{self.label}: invalid (non-JSON) response", status=resp.status_code,
                                retryable=True, **kw) from None
        if not isinstance(data, dict):
            raise ProviderError(f"{self.label}: unexpected response format", status=resp.status_code, **kw)
        return data


# --------------------------------------------------------------------------------------------- OpenAI format
class OpenAICompatibleProvider(AIProvider):
    """Any endpoint that speaks the OpenAI /chat/completions format (OpenAI, Gemini compat, DeepSeek, Groq,
    OpenRouter, Ollama, LM Studio ...). Images are sent as `image_url` data-URI parts."""

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    def _chat_url(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _models_url(self) -> str:
        return f"{self.base_url}/models"

    def build_messages(self, messages: list[dict], images: list[bytes] | None) -> list[dict]:
        out = [{"role": m["role"], "content": m["content"]} for m in messages]
        if images:
            idx = first_user_index(out)
            if idx is not None:
                text = out[idx]["content"]
                parts = [{"type": "text", "text": text}] if isinstance(text, str) else list(text)
                parts += [{"type": "image_url", "image_url": {"url": data_uri(img)}} for img in images]
                out[idx] = {"role": "user", "content": parts}
        return out

    def build_payload(self, messages: list[dict], *, json_mode: bool, images: list[bytes] | None,
                      drop: set[str], test: bool = False) -> dict:
        payload = {"model": self.model, "messages": self.build_messages(messages, images)}
        if "temperature" not in drop:
            payload["temperature"] = 0 if test else self.temperature
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def _chat_once(self, messages, *, json_mode, images, drop, test=False) -> ChatResult:
        payload = self.build_payload(messages, json_mode=json_mode, images=images, drop=drop, test=test)
        data = self._request("POST", self._chat_url(), headers=self._headers(), payload=payload,
                             timeout=30 if test else None)
        return self.parse_response(data, allow_empty=test)

    def _raise_body_error(self, err) -> None:
        if isinstance(err, dict):
            code = err.get("code")
            msg = self._scrub(_error_message({"error": err}, ""))
        else:
            code, msg = None, self._scrub(str(err))
        try:
            status = int(code) if code is not None else None
        except (TypeError, ValueError):
            status = None
        kw = {"provider": self.name, "model": self.model}
        if status == 429:
            raise RateLimitError(f"{self.label}: rate limited on {self.model}: {msg}", **kw)
        raise ProviderError(f"{self.label}: error from {self.model}: {msg}", status=status,
                            retryable=status is None or status >= 500, **kw)

    def parse_response(self, data: dict, *, allow_empty: bool = False) -> ChatResult:
        choices = data.get("choices") or []
        if data.get("error") and not choices:
            self._raise_body_error(data["error"])
        if not choices:
            raise ProviderError(f"{self.label}: empty response from {self.model}", retryable=True,
                                provider=self.name, model=self.model)
        ch = choices[0] or {}
        if ch.get("error"):
            self._raise_body_error(ch["error"])
        content = (ch.get("message") or {}).get("content")
        if isinstance(content, list):
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        text = (content or "").strip()
        if not text and not allow_empty:
            raise ProviderError(f"{self.label}: {self.model} returned an empty reply", provider=self.name,
                                model=self.model)
        return ChatResult(text=text, model=str(data.get("model") or self.model), usage=data.get("usage") or {},
                          raw=data)

    def list_models(self) -> list[dict]:
        data = self._request("GET", self._models_url(), headers=self._headers(), timeout=30)
        out = []
        for m in data.get("data") or data.get("models") or []:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or m.get("name") or "")
            if mid.startswith("models/"):
                mid = mid[len("models/"):]
            if not mid:
                continue
            out.append({"id": mid, "name": str(m.get("display_name") or m.get("name") or mid).replace("models/", ""),
                        "vision": bool(self.supports_vision), "free": None,
                        "context_length": m.get("context_length") or m.get("context_window")})
        out.sort(key=lambda x: x["id"])
        return out
