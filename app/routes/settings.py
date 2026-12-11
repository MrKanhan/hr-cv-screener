"""Settings page + settings/providers/OCR APIs.

Writes are admin-only, except `language` (the language switcher is available to every logged-in user).
API keys never leave the server: the browser only ever sees `key_masked` and the `env_key` flag.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from flask import Blueprint, render_template, request
from flask_login import current_user

from ..constants import DEFAULT_SETTINGS, LANG_LABELS, PROVIDER_NAMES, UI_LANGS
from ..extensions import db
from ..models import ProviderConfig, log_activity
from ..security import admin_required, api_error
from ..services import settings_store

log = logging.getLogger("hrcv.settings")
bp = Blueprint("settings", __name__)

THEMES = ("light", "dark", "auto")
_LANGS_RE = re.compile(r"^[A-Za-z_]{2,20}(\+[A-Za-z_]{2,20}){0,5}$")

# Used only when services.ai.registry cannot be imported (so the Settings page still renders).
_FALLBACK_CATALOG = [
    {"name": "openrouter", "label": "OpenRouter", "needs_key": True, "needs_base_url": False,
     "default_model": "", "supports_vision": True},
    {"name": "openai", "label": "OpenAI", "needs_key": True, "needs_base_url": False,
     "default_model": "gpt-4o-mini", "supports_vision": True},
    {"name": "anthropic", "label": "Anthropic Claude", "needs_key": True, "needs_base_url": False,
     "default_model": "claude-3-5-haiku-latest", "supports_vision": True},
    {"name": "gemini", "label": "Google Gemini", "needs_key": True, "needs_base_url": False,
     "default_model": "gemini-1.5-flash", "supports_vision": True},
    {"name": "deepseek", "label": "DeepSeek", "needs_key": True, "needs_base_url": False,
     "default_model": "deepseek-chat", "supports_vision": False},
    {"name": "groq", "label": "Groq", "needs_key": True, "needs_base_url": False,
     "default_model": "llama-3.3-70b-versatile", "supports_vision": False},
    {"name": "custom", "label": "Custom OpenAI-compatible", "needs_key": False, "needs_base_url": True,
     "default_model": "", "supports_vision": False},
    {"name": "local", "label": "Local model", "needs_key": False, "needs_base_url": False,
     "default_model": "", "supports_vision": False},
]

OCR_NOTE = ("There is no official Tesseract model for Central Kurdish (Sorani, ckb). Sorani text is read with the "
            "generic Arabic-script model, which is less accurate; low-confidence pages fall back to the vision "
            "model when the selected AI provider supports images.")


# --------------------------------------------------------------------------------------- helpers
def _body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _http_url(v: str) -> bool:
    try:
        u = urlparse(v)
    except ValueError:
        return False
    return u.scheme in ("http", "https") and bool(u.netloc)


def _validate_setting(key: str, v):
    """Return the cleaned value or raise ValueError(message)."""
    def num(lo, hi, integer):
        if not _is_num(v) or not (lo <= v <= hi):
            raise ValueError(f"{key} must be a number between {lo} and {hi}")
        if integer:
            if int(v) != v:
                raise ValueError(f"{key} must be a whole number")
            return int(v)
        return float(v)

    if key == "language":
        if v not in UI_LANGS:
            raise ValueError("language must be one of " + ", ".join(UI_LANGS))
        return v
    if key == "theme":
        if v not in THEMES:
            raise ValueError("theme must be light, dark or auto")
        return v
    if key == "max_file_mb":
        return num(1, 100, True)
    if key == "ocr_conf_threshold":
        return num(0, 100, False)
    if key == "max_workers":
        return num(1, 8, True)
    if key == "temperature":
        return round(num(0, 2, False), 3)
    if key == "local_auto_retrain_every":
        return num(1, 100000, True)
    if key == "ocr_langs":
        if not isinstance(v, str) or not _LANGS_RE.match(v.strip()):
            raise ValueError("ocr_langs must look like eng+ara+ckb")
        return v.strip()
    if key == "active_provider":
        if v not in PROVIDER_NAMES:
            raise ValueError("unknown provider")
        return v
    if key in ("active_model", "local_ollama_model"):
        if not isinstance(v, str) or len(v) > 200:
            raise ValueError(f"{key} must be text (max 200 characters)")
        return v.strip()
    if key in ("free_only", "local_auto_retrain", "local_use_ollama"):
        if not isinstance(v, bool):
            raise ValueError(f"{key} must be true or false")
        return v
    if key == "fallback_models":
        return _clean_fallback(v)
    if key == "local_ollama_url":
        if not isinstance(v, str) or not _http_url(v.strip()) or len(v) > 300:
            raise ValueError("local_ollama_url must be an http(s) URL")
        return v.strip()
    raise ValueError("unknown setting")


def _clean_fallback(v) -> list:
    if not isinstance(v, list) or len(v) > 30 or not all(isinstance(x, str) and 0 < len(x) <= 200 for x in v):
        raise ValueError("fallback_models must be a list of model ids")
    out: list = []
    for x in v:
        x = x.strip()
        if x and x not in out:
            out.append(x)
    return out


class _Unavailable(Exception):
    pass


def _openrouter():
    try:
        from ..services.ai import openrouter
        return openrouter
    except ImportError as e:  # pragma: no cover - optional module
        raise _Unavailable(str(e))


def _paid_selected(provider: str, model: str, fallback: list) -> bool:
    """True when the OpenRouter model (or any fallback model) is not free. Unknown ids count as paid."""
    ids = list(fallback or [])
    if provider == "openrouter" and model:
        ids.append(model)
    if not ids:
        return False
    orr = _openrouter()
    return any(not orr.is_free_model(i) for i in ids)


def _paid_blocked_response():
    return api_error("prov.paid_blocked", 400, field="model")


def _catalog() -> list:
    try:
        from ..services.ai import registry
        cat = registry.provider_catalog()
        if cat:
            return list(cat)
    except Exception as e:  # ImportError or a registry bug: keep the page usable
        log.warning("provider catalog unavailable (%s); using fallback", e)
    return list(_FALLBACK_CATALOG)


def _mask(cfg: ProviderConfig | None) -> str:
    if cfg is None or not cfg.api_key_enc:
        return ""
    try:
        from ..services import crypto
        return crypto.mask(crypto.decrypt(cfg.api_key_enc))
    except Exception:
        return "********"  # undecryptable (e.g. SECRET changed): still tell the user a key exists


def _active_block() -> dict:
    s = settings_store.get_all()
    return {"provider": s["active_provider"], "model": s["active_model"], "free_only": bool(s["free_only"]),
            "fallback_models": list(s["fallback_models"] or [])}


def _env_key(name: str) -> bool:
    return name == "openrouter" and bool((os.environ.get("OPENROUTER_API_KEY") or "").strip())


def _provider_row(entry: dict, cfg: ProviderConfig | None) -> dict:
    name = entry["name"]
    has_key = bool(cfg and cfg.api_key_enc)
    env = _env_key(name)
    if name == "local":
        configured = True
    elif entry.get("needs_base_url"):
        configured = bool(cfg and cfg.base_url)
    else:
        configured = has_key or env
    return {
        "name": name, "label": entry.get("label", name),
        "needs_key": bool(entry.get("needs_key")), "needs_base_url": bool(entry.get("needs_base_url")),
        "default_model": entry.get("default_model", ""), "supports_vision": bool(entry.get("supports_vision")),
        "configured": configured, "key_masked": _mask(cfg),
        "base_url": (cfg.base_url or "") if cfg else "", "model": (cfg.model or "") if cfg else "",
        "env_key": env,
    }


def _settings_payload() -> dict:
    data = settings_store.get_all()
    data["languages"] = dict(LANG_LABELS)
    return data


# --------------------------------------------------------------------------------------- page
@bp.get("/settings")
def settings_page():
    return render_template("settings/index.html")


# --------------------------------------------------------------------------------------- settings
@bp.get("/api/settings")
def get_settings():
    return _settings_payload()


@bp.put("/api/settings")
def put_settings():
    body = _body()
    body.pop("languages", None)   # echoed back by GET; not a setting
    if not body:
        return api_error("no settings given", 400)
    if not current_user.is_admin and set(body) - {"language"}:
        return api_error("admin only", 403)
    clean: dict = {}
    for key, value in body.items():
        if key not in DEFAULT_SETTINGS:
            return api_error(f"unknown setting: {key}", 400, field=key)
        try:
            clean[key] = _validate_setting(key, value)
        except ValueError as e:
            return api_error(str(e), 400, field=key)

    if clean.keys() & {"active_provider", "active_model", "free_only", "fallback_models"}:
        cur = settings_store.get_all()
        merged = {**cur, **clean}
        if merged["free_only"]:
            try:
                if _paid_selected(merged["active_provider"], merged["active_model"], merged["fallback_models"]):
                    return _paid_blocked_response()
            except _Unavailable:
                return api_error("OpenRouter helper not available", 503)

    settings_store.set_many(clean)
    if set(clean) - {"language", "theme"}:     # display preferences are not activity-feed events
        log_activity("settings_changed", "settings", None, user_id=current_user.id, name=current_user.username)
        db.session.commit()
    return _settings_payload()


# --------------------------------------------------------------------------------------- providers
@bp.get("/api/providers")
@admin_required
def list_providers():
    cfgs = {c.provider: c for c in ProviderConfig.query.all()}
    rows = [_provider_row(e, cfgs.get(e["name"])) for e in _catalog() if e.get("name") in PROVIDER_NAMES]
    return {"active": _active_block(), "providers": rows}


@bp.put("/api/providers/active")
@admin_required
def put_active():
    body = _body()
    provider = body.get("provider")
    if provider not in PROVIDER_NAMES:
        return api_error("unknown provider", 400, field="provider")
    model = body.get("model", "")
    if not isinstance(model, str) or len(model) > 200:
        return api_error("model must be text", 400, field="model")
    model = model.strip()
    cur = settings_store.get_all()
    free_only = body.get("free_only", cur["free_only"])
    if not isinstance(free_only, bool):
        return api_error("free_only must be true or false", 400, field="free_only")
    try:
        fallback = _clean_fallback(body["fallback_models"]) if "fallback_models" in body \
            else list(cur["fallback_models"] or [])
    except ValueError as e:
        return api_error(str(e), 400, field="fallback_models")

    if free_only:
        try:
            if _paid_selected(provider, model, fallback):
                return _paid_blocked_response()
        except _Unavailable:
            return api_error("OpenRouter helper not available", 503)

    settings_store.set_many({"active_provider": provider, "active_model": model,
                             "free_only": free_only, "fallback_models": fallback})
    if model:
        cfg = ProviderConfig.query.filter_by(provider=provider).first()
        if cfg is None:
            cfg = ProviderConfig(provider=provider)
            db.session.add(cfg)
        cfg.model = model
    log_activity("settings_changed", "settings", None, user_id=current_user.id, name=current_user.username)
    db.session.commit()
    return _active_block()


@bp.put("/api/providers/<name>")
@admin_required
def put_provider(name):
    if name not in PROVIDER_NAMES:
        return api_error("unknown provider", 404)
    body = _body()
    cfg = ProviderConfig.query.filter_by(provider=name).first()

    for field in ("api_key", "base_url", "model"):
        if field in body and body[field] is not None and not isinstance(body[field], str):
            return api_error(f"{field} must be text", 400, field=field)

    base_url = body.get("base_url")
    if base_url is not None:
        base_url = base_url.strip()
        if base_url and (len(base_url) > 300 or not _http_url(base_url)):
            return api_error("base_url must start with http:// or https://", 400, field="base_url")
    model = body.get("model")
    if model is not None and len(model) > 200:
        return api_error("model is too long", 400, field="model")
    api_key = (body.get("api_key") or "").strip()
    if len(api_key) > 600:
        return api_error("api_key is too long", 400, field="api_key")

    effective_url = base_url if base_url is not None else (cfg.base_url if cfg else "")
    if name == "custom" and not effective_url:
        return api_error("base_url is required for a custom provider", 400, field="base_url")

    if api_key:
        try:
            from ..services import crypto
            token = crypto.encrypt(api_key)
        except Exception:
            log.exception("could not encrypt the API key")
            return api_error("encryption is not available", 503)
    else:
        token = None

    if cfg is None:
        cfg = ProviderConfig(provider=name, extra={})
        db.session.add(cfg)
    if body.get("clear_key") is True:
        cfg.api_key_enc = None
    if token:
        cfg.api_key_enc = token
    if base_url is not None:
        cfg.base_url = base_url or None
    if model is not None:
        cfg.model = model.strip() or None
    log_activity("settings_changed", "provider", None, user_id=current_user.id, name=current_user.username)
    db.session.commit()
    entry = next((e for e in _catalog() if e.get("name") == name), {"name": name, "label": name})
    return _provider_row(entry, cfg)


def _scrub(text: str, secrets: list) -> str:
    text = str(text or "")
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "***")
    return " ".join(text.split())[:300]


@bp.post("/api/providers/<name>/test")
@admin_required
def test_provider(name):
    if name not in PROVIDER_NAMES:
        return api_error("unknown provider", 404)
    body = _body()
    cfg = ProviderConfig.query.filter_by(provider=name).first()
    secrets: list = []
    if cfg and cfg.api_key_enc:
        try:
            from ..services import crypto
            secrets.append(crypto.decrypt(cfg.api_key_enc))
        except Exception:
            pass
    override_key = (body.get("api_key") or "").strip() if isinstance(body.get("api_key"), str) else ""
    override_url = body.get("base_url").strip() if isinstance(body.get("base_url"), str) else None
    override_model = body.get("model").strip() if isinstance(body.get("model"), str) else None
    secrets.append(override_key)
    if override_url and not _http_url(override_url):
        return {"ok": False, "message": "base_url must start with http:// or https://"}
    try:
        from ..services.ai import registry
    except ImportError:
        return {"ok": False, "message": "AI provider module is not available"}

    try:
        # Stage the overrides in the current transaction so registry.build_provider() sees them; always rolled back.
        if override_key or override_url is not None:
            if cfg is None:
                cfg = ProviderConfig(provider=name, extra={})
                db.session.add(cfg)
            if override_key:
                from ..services import crypto
                cfg.api_key_enc = crypto.encrypt(override_key)
            if override_url is not None:
                cfg.base_url = override_url or None
            db.session.flush()
        model = override_model or None
        provider = registry.build_provider(name, model) if model else registry.build_provider(name)
        ok, message = provider.test_connection()
        return {"ok": bool(ok), "message": _scrub(message, secrets)}
    except Exception as e:  # never leak a key or a stack trace
        log.warning("provider test failed for %s: %s", name, type(e).__name__)
        return {"ok": False, "message": _scrub(str(e) or type(e).__name__, secrets)}
    finally:
        db.session.rollback()


def _model_rows(models: list) -> list:
    return [{"id": m.get("id"), "name": m.get("name") or m.get("id"), "vision": bool(m.get("vision")),
             "free": bool(m.get("free")), "context_length": m.get("context_length")} for m in models if m.get("id")]


@bp.get("/api/providers/openrouter/models")
@admin_required
def openrouter_models():
    refresh = request.args.get("refresh", "0") in ("1", "true", "yes")
    if "free_only" in request.args:   # optional override so the UI can preview the switch before saving
        free_only = request.args.get("free_only") in ("1", "true", "yes")
    else:
        free_only = bool(settings_store.get("free_only"))
    try:
        orr = _openrouter()
        if free_only:
            models = orr.free_models(refresh)
        else:
            models = [m for m in orr.fetch_models(refresh) if m.get("text_output", True)]
    except _Unavailable:
        return api_error("OpenRouter helper not available", 503)
    except Exception as e:
        log.warning("OpenRouter model list failed: %s", type(e).__name__)
        return api_error("could not load the OpenRouter model list", 502)
    rows = _model_rows(models)
    if free_only:
        for r in rows:
            r["free"] = True
    from flask import current_app
    cache = current_app.config["DATA_DIR"] / "openrouter_models.json"
    fetched_at = None
    try:
        fetched_at = datetime.fromtimestamp(cache.stat().st_mtime, tz=timezone.utc).replace(tzinfo=None).isoformat(
            timespec="seconds")
    except OSError:
        pass
    return {"free_only": free_only, "models": rows, "fetched_at": fetched_at}


# --------------------------------------------------------------------------------------- OCR
@bp.get("/api/ocr/status")
@admin_required
def ocr_status():
    requested = str(settings_store.get("ocr_langs") or DEFAULT_SETTINGS["ocr_langs"])
    out = {"tesseract": False, "version": None, "langs_requested": requested, "langs_resolved": "eng",
           "langs_available": [], "note": OCR_NOTE}
    try:
        from ..services.extraction import ocr_setup
    except ImportError as e:
        out["reason"] = str(e)
        return out
    try:
        out["tesseract"] = bool(ocr_setup.configure_tesseract())
        out["langs_resolved"] = ocr_setup.resolve_langs(requested)
    except Exception as e:
        out["reason"] = type(e).__name__
        return out
    if out["tesseract"]:
        try:
            import pytesseract
            out["version"] = str(pytesseract.get_tesseract_version())
            out["langs_available"] = sorted(l for l in pytesseract.get_languages(config="") if l != "osd")
        except Exception as e:
            out["reason"] = type(e).__name__
    return out
