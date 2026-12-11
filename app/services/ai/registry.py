"""Provider registry: catalog (the ONE place for editable default model ids), provider construction from
ProviderConfig + settings, the fallback chain, and small helpers for the settings routes.

This is the only module that decrypts stored API keys. Keys are never logged and never returned.
"""
from __future__ import annotations

import importlib
import logging
import os

from ...constants import PROVIDER_NAMES
from ...extensions import db
from ...models import ProviderConfig
from .. import settings_store
from ..crypto import decrypt, encrypt, mask
from .base import AIProvider, FreeModeError, ProviderError

log = logging.getLogger(__name__)

AUTO_FALLBACKS = 2      # extra free models tried automatically when active_model is empty and no fallbacks are set

# Editable defaults. default_model "" for openrouter = first free text model from the live list.
CATALOG: list[dict] = [
    {"name": "openrouter", "label": "OpenRouter", "needs_key": True, "needs_base_url": False,
     "default_model": "", "supports_vision": True, "impl": "openrouter:OpenRouterProvider"},
    {"name": "openai", "label": "OpenAI", "needs_key": True, "needs_base_url": False,
     "default_model": "gpt-6.3-astra", "supports_vision": True, "impl": "openai:OpenAIProvider"},
    {"name": "anthropic", "label": "Anthropic (Claude)", "needs_key": True, "needs_base_url": False,
     "default_model": "claude-sonnet-5-5", "supports_vision": True, "impl": "anthropic:AnthropicProvider"},
    {"name": "gemini", "label": "Google Gemini", "needs_key": True, "needs_base_url": False,
     "default_model": "gemini-3.8-flash", "supports_vision": True, "impl": "gemini:GeminiProvider"},
    {"name": "deepseek", "label": "DeepSeek", "needs_key": True, "needs_base_url": False,
     "default_model": "deepseek-chat", "supports_vision": False, "impl": "deepseek:DeepSeekProvider"},
    {"name": "groq", "label": "Groq", "needs_key": True, "needs_base_url": False,
     "default_model": "llama-3.3-70b-versatile", "supports_vision": False, "impl": "groq:GroqProvider"},
    {"name": "custom", "label": "Custom (OpenAI-compatible)", "needs_key": False, "needs_base_url": True,
     "default_model": "", "supports_vision": False, "impl": "custom:CustomProvider",
     "base_url_example": "http://localhost:11434/v1"},
    {"name": "local", "label": "Local model (offline)", "needs_key": False, "needs_base_url": False,
     "default_model": "", "supports_vision": False, "impl": None},
]
_PUBLIC_FIELDS = ("name", "label", "needs_key", "needs_base_url", "default_model", "supports_vision")


def _entry(name: str) -> dict:
    for e in CATALOG:
        if e["name"] == name:
            return e
    raise ProviderError(f"unknown AI provider '{name}'", provider=name)


def _load_class(impl: str) -> type[AIProvider]:
    mod_name, cls_name = impl.split(":")
    mod = importlib.import_module(f"{__package__}.{mod_name}")
    return getattr(mod, cls_name)


def provider_catalog() -> list[dict]:
    """[{name, label, needs_key, needs_base_url, default_model, supports_vision, default_base_url}] incl. 'local'."""
    out = []
    for e in CATALOG:
        item = {k: e[k] for k in _PUBLIC_FIELDS}
        base = ""
        if e["impl"]:
            base = getattr(_load_class(e["impl"]), "default_base_url", "") or ""
        item["default_base_url"] = base or e.get("base_url_example", "")
        out.append(item)
    return out


def _config(name: str) -> ProviderConfig | None:
    return ProviderConfig.query.filter_by(provider=name).first()


def _stored_key(cfg: ProviderConfig | None) -> str:
    if cfg is None or not cfg.api_key_enc:
        return ""
    try:
        return decrypt(cfg.api_key_enc)
    except (ValueError, RuntimeError):
        log.warning("stored API key for provider %s cannot be decrypted", cfg.provider)
        return ""


def _env_key(name: str) -> str:
    return (os.environ.get("OPENROUTER_API_KEY") or "").strip() if name == "openrouter" else ""


def _model_for(name: str, s: dict, cfg: ProviderConfig | None) -> str:
    """Model precedence: settings active_model (when `name` is the active provider) > the provider's saved
    model > catalog default."""
    if s.get("active_provider") == name and (s.get("active_model") or "").strip():
        return s["active_model"].strip()
    if cfg is not None and (cfg.model or "").strip():
        return cfg.model.strip()
    return _entry(name)["default_model"]


def _build_local(model: str | None, s: dict) -> AIProvider:
    try:
        mod = importlib.import_module(f"{__package__}.local")
    except ImportError as e:
        raise ProviderError(f"The local model provider is not available ({e}).", provider="local") from None
    cls = getattr(mod, "LocalProvider", None) or getattr(mod, "Provider", None)
    if cls is None:
        raise ProviderError("The local model provider is not available.", provider="local")
    return cls(api_key="", model=model or s.get("local_ollama_model") or "",
               base_url=s.get("local_ollama_url") or None, temperature=s.get("temperature", 0.2))


def build_provider(name: str, model: str | None = None, *, api_key: str | None = None,
                   base_url: str | None = None) -> AIProvider:
    """Provider instance from the saved config (decrypted key) + settings. `api_key` / `base_url` override the
    saved values (used by "test before saving"). OpenRouter without a saved key uses OPENROUTER_API_KEY."""
    entry = _entry(name)
    s = settings_store.get_all()
    if name == "local":
        return _build_local(model, s)
    cfg = _config(name)
    key = (api_key or "").strip() or _stored_key(cfg) or _env_key(name)
    chosen = (model or "").strip() or _model_for(name, s, cfg)
    base = (base_url or "").strip() or ((cfg.base_url or "").strip() if cfg else "") or None
    cls = _load_class(entry["impl"])
    kwargs = {}
    if name == "openrouter":
        kwargs["free_only"] = bool(s.get("free_only", True))
    if name == "custom":
        kwargs["vision"] = bool(((cfg.extra or {}) if cfg else {}).get("vision"))
    return cls(key, chosen, base, s.get("temperature", 0.2), **kwargs)


def provider_chain(name: str | None = None) -> list[AIProvider]:
    """Providers to try in order: the active provider (or `name`) and, for OpenRouter only, the ordered
    `fallback_models`. Free mode: a paid main model raises FreeModeError; paid fallback ids are skipped (logged).
    When active_model is empty and no fallbacks are configured, the next best free models are added
    automatically. Returns [] for 'local' (the analyzer runs the local engine itself)."""
    s = settings_store.get_all()
    name = name or s.get("active_provider") or "openrouter"
    if name == "local":
        return []
    if name != "openrouter":
        return [build_provider(name)]

    from .openrouter import free_models, is_free_model, is_unavailable, pick_default_model

    free_only = bool(s.get("free_only", True))
    main = _model_for("openrouter", s, _config("openrouter"))
    auto = not main
    if auto:
        main = pick_default_model()
        if not main:
            raise ProviderError("OpenRouter: no free text model is available (the model list could not be loaded).",
                                provider="openrouter")
    if free_only and not is_free_model(main):
        raise FreeModeError(f"Free mode is ON: '{main}' is not a free OpenRouter model. Choose a free model or turn "
                            "off 'Free models only' in Settings - AI providers.", provider="openrouter", model=main)
    chain = [build_provider("openrouter", main)]
    seen = {main}
    fallbacks = [str(x).strip() for x in (s.get("fallback_models") or []) if str(x or "").strip()]
    for mid in fallbacks:
        if mid in seen:
            continue
        seen.add(mid)
        if free_only and not is_free_model(mid):
            log.warning("free mode is ON - skipping paid fallback model %s", mid)
            continue
        chain.append(build_provider("openrouter", mid))
    if auto and not fallbacks:
        for m in free_models():
            if len(chain) > AUTO_FALLBACKS:
                break
            if m["id"] not in seen and not is_unavailable(m["id"]):
                seen.add(m["id"])
                chain.append(build_provider("openrouter", m["id"]))
    return chain


# --------------------------------------------------------------------------------------------- settings helpers
def active_block(s: dict | None = None) -> dict:
    s = s or settings_store.get_all()
    return {"provider": s.get("active_provider"), "model": s.get("active_model") or "",
            "free_only": bool(s.get("free_only", True)), "fallback_models": list(s.get("fallback_models") or [])}


def provider_overview() -> dict:
    """Payload of GET /api/providers (masked keys only)."""
    s = settings_store.get_all()
    rows = {c.provider: c for c in ProviderConfig.query.all()}
    providers = []
    for item in provider_catalog():
        name = item["name"]
        cfg = rows.get(name)
        stored = _stored_key(cfg)
        env = bool(_env_key(name))
        base_url = ((cfg.base_url or "") if cfg else "")
        if name == "local":
            configured = True
        elif item["needs_base_url"]:
            configured = bool(base_url)
        else:
            configured = bool(stored) or env or not item["needs_key"]
        providers.append({**item, "configured": configured, "key_masked": mask(stored) if stored else "",
                          "base_url": base_url, "model": (cfg.model or "") if cfg else "", "env_key": env,
                          "vision": bool(((cfg.extra or {}) if cfg else {}).get("vision"))})
    return {"active": active_block(s), "providers": providers}


def save_provider(name: str, *, api_key: str | None = None, base_url: str | None = None, model: str | None = None,
                  clear_key: bool = False, extra: dict | None = None) -> None:
    """PUT /api/providers/<name>. Empty/None api_key keeps the stored key; clear_key removes it.
    Raises ValueError for invalid input."""
    if name not in PROVIDER_NAMES or name == "local":
        raise ValueError(f"unknown provider '{name}'")
    cfg = _config(name)
    if cfg is None:
        cfg = ProviderConfig(provider=name, extra={})
        db.session.add(cfg)
    if clear_key:
        cfg.api_key_enc = None
    elif api_key and api_key.strip():
        cfg.api_key_enc = encrypt(api_key.strip())
    if base_url is not None:
        b = base_url.strip().rstrip("/")
        if b and not b.startswith(("http://", "https://")):
            raise ValueError("base URL must start with http:// or https://")
        cfg.base_url = b or None
    if model is not None:
        cfg.model = model.strip() or None
    if extra is not None:
        cfg.extra = {**(cfg.extra or {}), **extra}
    db.session.commit()


def test_provider(name: str, *, api_key: str | None = None, base_url: str | None = None,
                  model: str | None = None) -> tuple[bool, str]:
    """POST /api/providers/<name>/test -> (ok, message). Optional overrides allow testing before saving."""
    try:
        return build_provider(name, model, api_key=api_key, base_url=base_url).test_connection()
    except ProviderError as e:
        return False, str(e)


def set_active(provider: str, model: str | None = "", free_only: bool | None = None,
               fallback_models: list | None = None) -> dict:
    """PUT /api/providers/active. Raises ValueError (-> HTTP 400) e.g. for a paid model in free mode."""
    if provider not in PROVIDER_NAMES:
        raise ValueError(f"unknown provider '{provider}'")
    s = settings_store.get_all()
    model = (model or "").strip()
    fo = bool(s.get("free_only", True)) if free_only is None else bool(free_only)
    fb = (s.get("fallback_models") or []) if fallback_models is None else fallback_models
    if not isinstance(fb, list):
        raise ValueError("fallback_models must be a list of model ids")
    clean: list[str] = []
    for m in fb:
        m = str(m or "").strip()
        if m and m != model and m not in clean:
            clean.append(m)
    if provider == "openrouter":
        from .openrouter import get_model, is_free_model
        ids = ([model] if model else []) + clean
        if fo:
            paid = [m for m in ids if not is_free_model(m)]
            if paid:
                raise ValueError("Free mode is ON - these models are not free: " + ", ".join(paid)
                                 + ". Choose free models or turn off 'Free models only'.")
        for m in ids:
            info = get_model(m)
            if info is not None and not info["chat"]:
                raise ValueError(f"'{m}' is not a text chat model")
    settings_store.set_many({"active_provider": provider, "active_model": model, "free_only": fo,
                             "fallback_models": clean})
    if model and provider != "local":
        cfg = _config(provider) or ProviderConfig(provider=provider, extra={})
        cfg.model = model
        db.session.add(cfg)
        db.session.commit()
    return active_block()
