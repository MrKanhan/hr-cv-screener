"""OpenRouter (default provider). OpenAI-compatible: https://openrouter.ai/api/v1/chat/completions.

Free mode: model names are never hard-coded. The public model list (GET /api/v1/models) is cached for 24 h in
DATA_DIR/openrouter_models.json and normalised to
    {id, name, free, vision, text_input, text_output, chat, context_length, pricing, json_mode,
     supported_parameters, created}
* free        = pricing.prompt and pricing.completion both parse to 0 (and no per-request price);
                router entries priced "-1" (variable) are NOT free.
* text_output = output modalities are exactly {"text"} - excludes music/audio models (which also list "text"),
                image generators and video models.
* chat        = text_output and "text" in the input modalities.
* vision      = "image" in the input modalities.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from ...constants import OPENROUTER_BASE_URL, OPENROUTER_REFERER, OPENROUTER_TITLE
from .base import AIProvider, FreeModeError, OpenAICompatibleProvider, ProviderError

log = logging.getLogger(__name__)

MODELS_URL = f"{OPENROUTER_BASE_URL}/models"
CACHE_FILE = "openrouter_models.json"
CACHE_TTL = 24 * 3600
CACHE_VERSION = 1
_lock = threading.RLock()


# --------------------------------------------------------------------------------------------- model list
def _cache_path() -> Path:
    from flask import current_app, has_app_context
    if has_app_context():
        base = Path(current_app.config["DATA_DIR"])
    else:
        from ...config import BASE_DIR
        base = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
    return base / CACHE_FILE


def _price(v) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _is_zero(v) -> bool:
    p = _price(v)
    return p is not None and p == 0.0


def normalize_model(m: dict) -> dict | None:
    mid = str(m.get("id") or "").strip()
    if not mid:
        return None
    arch = m.get("architecture") or {}
    ins = [str(x).strip().lower() for x in (arch.get("input_modalities") or [])]
    outs = [str(x).strip().lower() for x in (arch.get("output_modalities") or [])]
    if not ins and not outs:
        modality = str(arch.get("modality") or "").lower()
        if "->" in modality:
            a, b = modality.split("->", 1)
            ins, outs = [x for x in a.split("+") if x], [x for x in b.split("+") if x]
        elif not modality:
            ins, outs = ["text"], ["text"]      # legacy entries without architecture info
    pricing = m.get("pricing") or {}
    req = _price(pricing.get("request"))
    free = _is_zero(pricing.get("prompt")) and _is_zero(pricing.get("completion")) and not (req and req > 0)
    text_output = set(outs) == {"text"}
    text_input = "text" in ins
    params = [str(p) for p in (m.get("supported_parameters") or [])]
    ctx = m.get("context_length") or (m.get("top_provider") or {}).get("context_length") or 0
    try:
        ctx = int(ctx)
    except (TypeError, ValueError):
        ctx = 0
    return {
        "id": mid,
        "name": str(m.get("name") or mid),
        "free": free,
        "vision": "image" in ins,
        "text_input": text_input,
        "text_output": text_output,
        "chat": text_output and text_input,
        "context_length": ctx,
        "pricing": {"prompt": str(pricing.get("prompt", "")), "completion": str(pricing.get("completion", ""))},
        "json_mode": ("response_format" in params) or ("structured_outputs" in params),
        "supported_parameters": params,
        "created": m.get("created"),
    }


def _read_cache(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION or not isinstance(data.get("models"), list):
        return None
    try:
        data["fetched_at"] = float(data.get("fetched_at") or 0)
    except (TypeError, ValueError):
        return None
    return data


def _write_cache(path: Path, models: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": CACHE_VERSION, "fetched_at": time.time(), "models": models},
                              ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _download() -> list[dict]:
    headers = {"HTTP-Referer": OPENROUTER_REFERER, "X-Title": OPENROUTER_TITLE}
    try:
        resp = requests.get(MODELS_URL, headers=headers, timeout=30)
    except requests.RequestException as e:
        raise ProviderError(f"OpenRouter: could not load the model list ({type(e).__name__})",
                            retryable=True, provider="openrouter") from None
    if resp.status_code >= 400:
        raise ProviderError(f"OpenRouter: model list request failed (HTTP {resp.status_code})",
                            status=resp.status_code, retryable=resp.status_code >= 500, provider="openrouter")
    try:
        raw = resp.json().get("data") or []
    except (ValueError, AttributeError):
        raise ProviderError("OpenRouter: invalid model list response", provider="openrouter") from None
    models = [n for n in (normalize_model(m) for m in raw if isinstance(m, dict)) if n]
    if not models:
        raise ProviderError("OpenRouter: the model list is empty", provider="openrouter")
    return models


def fetch_models(force: bool = False) -> list[dict]:
    """All models (normalised). Served from the 24 h cache unless `force`; a failed download falls back to a
    stale cache when one exists."""
    path = _cache_path()
    with _lock:
        cached = _read_cache(path)
        if cached and not force and (time.time() - cached["fetched_at"]) < CACHE_TTL:
            return cached["models"]
        try:
            models = _download()
        except ProviderError:
            if cached:
                log.warning("OpenRouter model list download failed - using the cached copy")
                return cached["models"]
            raise
        try:
            _write_cache(path, models)
        except OSError as e:     # e.g. a file briefly locked by a sync client: keep the fresh list anyway
            log.warning("could not write the OpenRouter model cache: %s", type(e).__name__)
        return models


def cache_info() -> dict:
    """{"fetched_at": ISO-8601 UTC | None} of the cached model list."""
    cached = _read_cache(_cache_path())
    if not cached:
        return {"fetched_at": None}
    ts = datetime.fromtimestamp(cached["fetched_at"], tz=timezone.utc).replace(tzinfo=None)
    return {"fetched_at": ts.isoformat(timespec="seconds")}


def _preference(m: dict) -> tuple:
    """Best default first: ':free' ids, models that accept the usual chat parameters, larger context."""
    params = m.get("supported_parameters") or []
    usable = (not params) or ("response_format" in params) or ("temperature" in params)
    return (not m["id"].endswith(":free"), not usable, -(m.get("context_length") or 0), m["id"])


def text_models(force: bool = False) -> list[dict]:
    """Every text chat model (free and paid), best defaults first."""
    return sorted((m for m in fetch_models(force) if m["chat"]), key=_preference)


def free_models(force: bool = False) -> list[dict]:
    """Free AND text chat models only, best defaults first."""
    return [m for m in text_models(force) if m["free"]]


def get_model(model_id: str) -> dict | None:
    """Metadata of one model (None when unknown or the list is unavailable)."""
    try:
        models = fetch_models()
    except ProviderError:
        return None
    mid = (model_id or "").strip()
    return next((m for m in models if m["id"] == mid), None)


def is_free_model(model_id: str) -> bool:
    """True only for models the list marks as free. Unknown ids are not free. When the list cannot be loaded
    at all, only ids with the ':free' suffix are trusted."""
    mid = (model_id or "").strip()
    if not mid:
        return False
    try:
        models = fetch_models()
    except ProviderError:
        return mid.endswith(":free")
    info = next((m for m in models if m["id"] == mid), None)
    return bool(info and info["free"])


_UNAVAILABLE: dict[str, float] = {}      # model id -> time it was found unusable from this server
UNAVAILABLE_TTL = 6 * 3600


def mark_unavailable(model_id: str) -> None:
    """Remember (in memory, 6 h) that a model is region-blocked / has no endpoints, so defaults skip it."""
    if model_id:
        _UNAVAILABLE[model_id] = time.time()
        log.warning("OpenRouter model %s is not available from here; skipping it for %d h", model_id,
                    UNAVAILABLE_TTL // 3600)


def is_unavailable(model_id: str) -> bool:
    t = _UNAVAILABLE.get(model_id)
    if t is None:
        return False
    if time.time() - t > UNAVAILABLE_TTL:
        _UNAVAILABLE.pop(model_id, None)
        return False
    return True


def pick_default_model() -> str:
    """First usable free text model (prefers ':free' ids with a larger context, skips models found unavailable).
    '' when none is available."""
    try:
        models = free_models()
    except ProviderError:
        return ""
    usable = [m for m in models if not is_unavailable(m["id"])]
    return usable[0]["id"] if usable else ""


# --------------------------------------------------------------------------------------------- provider
class OpenRouterProvider(OpenAICompatibleProvider):
    name = "openrouter"
    label = "OpenRouter"
    supports_vision = True          # depends on the model, see model_supports_vision
    default_model = ""              # empty -> first free text model
    default_base_url = OPENROUTER_BASE_URL

    def __init__(self, api_key: str, model: str, base_url: str | None = None, temperature: float = 0.2,
                 timeout: int = 120, free_only: bool = True):
        super().__init__(api_key, model, base_url, temperature, timeout)
        self.free_only = bool(free_only)
        self._info_for: str | None = None
        self._info: dict | None = None

    def _headers(self) -> dict:
        h = super()._headers()
        h["HTTP-Referer"] = OPENROUTER_REFERER
        h["X-Title"] = OPENROUTER_TITLE
        return h

    @property
    def info(self) -> dict | None:
        if self._info_for != self.model:
            self._info = get_model(self.model) if self.model else None
            self._info_for = self.model
        return self._info

    @property
    def model_supports_vision(self) -> bool:
        info = self.info
        return bool(info and info.get("vision"))

    def json_mode_supported(self) -> bool:
        if not self._json_mode_ok:
            return False
        info = self.info
        if info and info.get("supported_parameters") and not info.get("json_mode"):
            return False        # the model does not advertise response_format -> don't send it
        return True

    def before_chat(self) -> None:
        if not self.model:
            self.model = pick_default_model()
            if not self.model:
                raise ProviderError("OpenRouter: no free text model is available right now.", provider=self.name)
        if self.free_only and not is_free_model(self.model):
            raise FreeModeError(
                f"Free mode is ON: '{self.model}' is not a free OpenRouter model. Choose a free model or turn off "
                "'Free models only' in Settings - AI providers.", provider=self.name, model=self.model)
        AIProvider.before_chat(self)

    def _error(self, resp) -> ProviderError:
        err = super()._error(resp)
        self._last_unavailable = bool(getattr(err, "model_unavailable", False))
        if self._last_unavailable:
            mark_unavailable(self.model)
        return err

    def test_connection(self) -> tuple[bool, str]:
        """With no explicit model, a region-blocked default is skipped and the next free model is tried."""
        explicit = bool(self.model)
        ok, msg = False, ""
        for _ in range(4):
            self._last_unavailable = False
            ok, msg = super().test_connection()
            if ok or explicit or not self._last_unavailable:
                return ok, msg
            self.model = ""          # before_chat() picks the next usable free model
        return ok, msg

    def list_models(self) -> list[dict]:
        models = free_models() if self.free_only else text_models()
        return [{"id": m["id"], "name": m["name"], "vision": m["vision"], "free": m["free"],
                 "context_length": m["context_length"]} for m in models]
