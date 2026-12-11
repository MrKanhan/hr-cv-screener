"""Settings page + /api/settings, /api/providers*, /api/ocr/status. All AI/OCR helpers are faked."""
from __future__ import annotations

import sys
import types

import pytest

from app.extensions import db
from app.models import Activity, ProviderConfig
from app.services import settings_store

PLAIN_KEY = "sk-test-PLAINTEXT-a1b2c3d4"


# ----------------------------------------------------------------------------------------- fakes
def _install(monkeypatch, dotted: str, module) -> None:
    """Make `from <pkg> import <name>` resolve to `module` (also when the real one was imported before)."""
    monkeypatch.setitem(sys.modules, dotted, module)
    parent, _, name = dotted.rpartition(".")
    pkg = sys.modules.get(parent)
    if pkg is not None:
        monkeypatch.setattr(pkg, name, module, raising=False)


@pytest.fixture()
def fake_crypto(monkeypatch):
    m = types.ModuleType("app.services.crypto")
    m.encrypt = lambda s: "enc:" + s[::-1]
    m.decrypt = lambda t: t[4:][::-1]
    m.mask = lambda p: (p[:3] + "..." + p[-4:]) if p else ""
    _install(monkeypatch, "app.services.crypto", m)
    return m


MODELS = [
    {"id": "meta/free-a:free", "name": "Free A", "free": True, "vision": True, "text_output": True, "context_length": 8000},
    {"id": "meta/free-b:free", "name": "Free B", "free": True, "vision": False, "text_output": True, "context_length": 4000},
    {"id": "openai/paid-x", "name": "Paid X", "free": False, "vision": True, "text_output": True, "context_length": 128000},
    {"id": "gen/music", "name": "Music", "free": False, "vision": False, "text_output": False, "context_length": 1},
]


@pytest.fixture()
def fake_openrouter(monkeypatch):
    m = types.ModuleType("app.services.ai.openrouter")
    m.calls = []

    def fetch_models(force=False):
        m.calls.append(("fetch", force))
        return list(MODELS)

    def free_models(force=False):
        m.calls.append(("free", force))
        return [x for x in MODELS if x["free"] and x["text_output"]]

    m.fetch_models = fetch_models
    m.free_models = free_models
    m.is_free_model = lambda i: any(x["id"] == i and x["free"] for x in MODELS)
    _install(monkeypatch, "app.services.ai.openrouter", m)
    return m


class FakeProvider:
    def __init__(self, name, key, model, base_url):
        self.name, self.key, self.model, self.base_url = name, key, model, base_url

    def test_connection(self):
        if self.key == "boom":
            raise RuntimeError(f"401 Unauthorized for key {self.key}")
        if self.key == "good":
            return True, "ok model=" + (self.model or "default")
        return False, f"rejected key {self.key}"


@pytest.fixture()
def fake_registry(monkeypatch, fake_crypto):
    m = types.ModuleType("app.services.ai.registry")
    m.provider_catalog = lambda: [
        {"name": "openrouter", "label": "OpenRouter", "needs_key": True, "needs_base_url": False,
         "default_model": "", "supports_vision": True},
        {"name": "openai", "label": "OpenAI", "needs_key": True, "needs_base_url": False,
         "default_model": "gpt-4o-mini", "supports_vision": True},
        {"name": "custom", "label": "Custom", "needs_key": False, "needs_base_url": True,
         "default_model": "", "supports_vision": False},
        {"name": "local", "label": "Local model", "needs_key": False, "needs_base_url": False,
         "default_model": "", "supports_vision": False},
    ]

    def build_provider(name, model=None):
        cfg = ProviderConfig.query.filter_by(provider=name).first()
        key = fake_crypto.decrypt(cfg.api_key_enc) if cfg and cfg.api_key_enc else ""
        return FakeProvider(name, key, model, cfg.base_url if cfg else None)

    m.build_provider = build_provider
    _install(monkeypatch, "app.services.ai.registry", m)
    return m


def _cfg(name):
    db.session.expire_all()
    return ProviderConfig.query.filter_by(provider=name).first()


# ----------------------------------------------------------------------------------------- settings
def test_get_settings_defaults(admin_client):
    r = admin_client.get("/api/settings")
    assert r.status_code == 200
    data = r.get_json()
    assert data["temperature"] == 0.2 and data["free_only"] is True and data["ocr_langs"] == "eng+ara+ckb"
    assert set(data["languages"]) == {"en", "ar", "ckb"}


def test_settings_requires_login(client):
    assert client.get("/api/settings").status_code == 401
    assert client.put("/api/settings", json={"language": "ar"}).status_code == 401


def test_put_settings_valid_persists_and_logs(admin_client):
    r = admin_client.put("/api/settings", json={"max_file_mb": 20, "temperature": 0.5, "theme": "dark",
                                                "max_workers": 3, "ocr_conf_threshold": 55, "language": "ar"})
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["max_file_mb"] == 20 and out["temperature"] == 0.5 and out["theme"] == "dark" and out["language"] == "ar"
    assert settings_store.get("max_workers") == 3
    assert Activity.query.filter_by(action="settings_changed").count() == 1


@pytest.mark.parametrize("body", [
    {"temperature": 2.5}, {"temperature": -0.1}, {"temperature": "hot"}, {"max_file_mb": 0}, {"max_file_mb": 101},
    {"max_file_mb": 1.5}, {"max_workers": 9}, {"max_workers": True}, {"theme": "purple"}, {"language": "fr"},
    {"ocr_langs": "eng ara"}, {"ocr_langs": ""}, {"ocr_conf_threshold": 101}, {"free_only": 1}, {"fallback_models": "x"},
    {"active_provider": "nope"}, {"local_ollama_url": "ftp://x"}, {"not_a_setting": 1}, {},
])
def test_put_settings_rejects_invalid(admin_client, body):
    r = admin_client.put("/api/settings", json=body)
    assert r.status_code == 400, (body, r.get_json())
    assert "error" in r.get_json()


def test_hr_may_only_change_language(hr_client):
    assert hr_client.get("/api/settings").status_code == 200
    assert hr_client.put("/api/settings", json={"language": "ckb"}).status_code == 200
    assert settings_store.get("language") == "ckb"
    assert hr_client.put("/api/settings", json={"theme": "dark"}).status_code == 403
    assert hr_client.put("/api/settings", json={"language": "en", "max_file_mb": 50}).status_code == 403
    assert settings_store.get("language") == "ckb"      # the rejected mixed request changed nothing
    assert settings_store.get("max_file_mb") == 15
    # language-only changes are not noise in the activity feed
    assert Activity.query.filter_by(action="settings_changed").count() == 0


def test_display_preferences_do_not_flood_activity(admin_client):
    assert admin_client.put("/api/settings", json={"theme": "dark"}).status_code == 200
    assert admin_client.put("/api/settings", json={"theme": "light", "language": "ar"}).status_code == 200
    assert Activity.query.filter_by(action="settings_changed").count() == 0
    assert admin_client.put("/api/settings", json={"theme": "dark", "max_file_mb": 20}).status_code == 200
    assert Activity.query.filter_by(action="settings_changed").count() == 1


# ----------------------------------------------------------------------------------------- providers
def test_providers_admin_only(hr_client):
    assert hr_client.get("/api/providers").status_code == 403
    assert hr_client.put("/api/providers/openai", json={"api_key": "x"}).status_code == 403
    assert hr_client.put("/api/providers/active", json={"provider": "local"}).status_code == 403


def test_providers_listing_masks_and_never_leaks_key(admin_client, fake_registry, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-ENVSECRET-9999")
    r = admin_client.put("/api/providers/openai", json={"api_key": PLAIN_KEY, "model": "gpt-4o"})
    assert r.status_code == 200
    assert PLAIN_KEY not in r.get_data(as_text=True)

    r = admin_client.get("/api/providers")
    text = r.get_data(as_text=True)
    assert PLAIN_KEY not in text and "sk-or-ENVSECRET-9999" not in text
    assert "enc:" not in text and "api_key" not in text
    data = r.get_json()
    rows = {p["name"]: p for p in data["providers"]}
    assert rows["openai"]["key_masked"] == "sk-...c3d4" and rows["openai"]["configured"] is True
    assert rows["openai"]["model"] == "gpt-4o" and rows["openai"]["env_key"] is False
    assert rows["openrouter"]["env_key"] is True and rows["openrouter"]["configured"] is True
    assert rows["openrouter"]["key_masked"] == ""
    assert rows["local"]["configured"] is True and rows["custom"]["configured"] is False
    assert data["active"]["provider"] == "openrouter" and data["active"]["free_only"] is True


def test_env_key_false_when_variable_empty(admin_client, fake_registry, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    rows = {p["name"]: p for p in admin_client.get("/api/providers").get_json()["providers"]}
    assert rows["openrouter"]["env_key"] is False and rows["openrouter"]["configured"] is False


def test_providers_fallback_catalog_when_registry_missing(admin_client, monkeypatch):
    monkeypatch.setitem(sys.modules, "app.services.ai.registry", None)
    monkeypatch.delattr(sys.modules["app.services.ai"], "registry", raising=False)
    names = [p["name"] for p in admin_client.get("/api/providers").get_json()["providers"]]
    assert names == ["openrouter", "openai", "anthropic", "gemini", "deepseek", "groq", "custom", "local"]


def test_put_provider_key_is_stored_encrypted(admin_client, fake_crypto):
    r = admin_client.put("/api/providers/openai", json={"api_key": f"  {PLAIN_KEY}  "})
    assert r.status_code == 200
    cfg = _cfg("openai")
    assert cfg.api_key_enc and cfg.api_key_enc != PLAIN_KEY and PLAIN_KEY not in cfg.api_key_enc
    assert fake_crypto.decrypt(cfg.api_key_enc) == PLAIN_KEY      # stripped, round-trips
    assert r.get_json()["key_masked"] == "sk-...c3d4"


def test_empty_key_keeps_old_and_clear_removes(admin_client, fake_crypto):
    admin_client.put("/api/providers/openai", json={"api_key": PLAIN_KEY})
    before = _cfg("openai").api_key_enc
    r = admin_client.put("/api/providers/openai", json={"api_key": "", "model": "gpt-4o-mini"})
    assert r.status_code == 200
    assert _cfg("openai").api_key_enc == before and _cfg("openai").model == "gpt-4o-mini"
    r = admin_client.put("/api/providers/openai", json={"clear_key": True})
    assert r.status_code == 200 and r.get_json()["key_masked"] == ""
    assert _cfg("openai").api_key_enc is None


def test_put_provider_validation(admin_client, fake_crypto):
    assert admin_client.put("/api/providers/custom", json={"api_key": "k"}).status_code == 400   # base_url required
    assert admin_client.put("/api/providers/custom", json={"base_url": "ftp://x/v1"}).status_code == 400
    assert admin_client.put("/api/providers/custom", json={"base_url": "javascript:alert(1)"}).status_code == 400
    r = admin_client.put("/api/providers/custom", json={"base_url": "http://localhost:1234/v1"})
    assert r.status_code == 200 and r.get_json()["base_url"] == "http://localhost:1234/v1"
    # base_url already stored -> a later key-only update is fine
    assert admin_client.put("/api/providers/custom", json={"api_key": "abc12345"}).status_code == 200
    assert admin_client.put("/api/providers/nope", json={"api_key": "x"}).status_code == 404
    assert admin_client.put("/api/providers/openai", json={"api_key": 123}).status_code == 400


def test_put_provider_without_crypto_is_503(admin_client, monkeypatch):
    monkeypatch.setitem(sys.modules, "app.services.crypto", None)
    monkeypatch.delattr(sys.modules["app.services"], "crypto", raising=False)
    assert admin_client.put("/api/providers/openai", json={"api_key": "abc12345"}).status_code == 503
    assert _cfg("openai") is None


# ----------------------------------------------------------------------------------------- test connection
def test_connection_ok_with_overrides_not_persisted(admin_client, fake_registry):
    r = admin_client.post("/api/providers/openai/test", json={"api_key": "good", "model": "gpt-x"})
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "message": "ok model=gpt-x"}
    assert _cfg("openai") is None                       # overrides were rolled back


def test_connection_uses_stored_config(admin_client, fake_registry):
    admin_client.put("/api/providers/openai", json={"api_key": "good"})
    assert admin_client.post("/api/providers/openai/test", json={}).get_json()["ok"] is True
    assert _cfg("openai").api_key_enc            # stored key untouched


def test_connection_error_path_returns_ok_false_without_key(admin_client, fake_registry):
    r = admin_client.post("/api/providers/openai/test", json={"api_key": "boom"})
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is False and body["message"]
    assert "boom" not in r.get_data(as_text=True).replace("RuntimeError", "")  # key scrubbed
    r = admin_client.post("/api/providers/openai/test", json={"api_key": "wrongkey1"})
    assert r.get_json()["ok"] is False and "wrongkey1" not in r.get_data(as_text=True)


def test_connection_stored_key_is_scrubbed_from_message(admin_client, fake_registry):
    admin_client.put("/api/providers/openai", json={"api_key": "boom-stored-secret"})
    body = admin_client.post("/api/providers/openai/test", json={}).get_json()
    assert body["ok"] is False and "boom-stored-secret" not in body["message"]


def test_connection_bad_url_and_missing_registry(admin_client, monkeypatch, fake_registry):
    r = admin_client.post("/api/providers/custom/test", json={"base_url": "file:///etc/passwd"})
    assert r.get_json()["ok"] is False
    monkeypatch.setitem(sys.modules, "app.services.ai.registry", None)
    monkeypatch.delattr(sys.modules["app.services.ai"], "registry", raising=False)
    r = admin_client.post("/api/providers/openai/test", json={})
    assert r.status_code == 200 and r.get_json()["ok"] is False
    assert admin_client.post("/api/providers/nope/test", json={}).status_code == 404


# ----------------------------------------------------------------------------------------- openrouter models
def test_openrouter_models_free_only_and_all(admin_client, fake_openrouter):
    r = admin_client.get("/api/providers/openrouter/models?refresh=1")
    data = r.get_json()
    assert r.status_code == 200 and data["free_only"] is True
    assert [m["id"] for m in data["models"]] == ["meta/free-a:free", "meta/free-b:free"]
    assert all(m["free"] for m in data["models"]) and data["models"][0]["vision"] is True
    assert ("free", True) in fake_openrouter.calls

    r = admin_client.get("/api/providers/openrouter/models?free_only=0")
    data = r.get_json()
    ids = {m["id"]: m for m in data["models"]}
    assert data["free_only"] is False and "gen/music" not in ids          # non-text model dropped
    assert ids["openai/paid-x"]["free"] is False and ids["meta/free-a:free"]["free"] is True

    settings_store.set_one("free_only", False)
    assert admin_client.get("/api/providers/openrouter/models").get_json()["free_only"] is False


def test_openrouter_models_error_is_502(admin_client, fake_openrouter):
    def boom(force=False):
        raise OSError("network down https://x?key=abc")
    fake_openrouter.free_models = boom
    r = admin_client.get("/api/providers/openrouter/models")
    assert r.status_code == 502 and "abc" not in r.get_data(as_text=True)


# ----------------------------------------------------------------------------------------- active provider
def test_active_blocks_paid_model_when_free_only(admin_client, fake_openrouter):
    r = admin_client.put("/api/providers/active", json={"provider": "openrouter", "model": "openai/paid-x",
                                                        "free_only": True})
    assert r.status_code == 400 and r.get_json()["error"] == "prov.paid_blocked"
    r = admin_client.put("/api/providers/active", json={"provider": "openrouter", "model": "meta/free-a:free",
                                                        "free_only": True, "fallback_models": ["openai/paid-x"]})
    assert r.status_code == 400 and r.get_json()["error"] == "prov.paid_blocked"
    r = admin_client.put("/api/providers/active", json={"provider": "openrouter", "model": "unknown/model",
                                                        "free_only": True})
    assert r.status_code == 400                                       # unknown ids count as paid
    assert settings_store.get("active_model") == ""                   # nothing was persisted


def test_active_persists_free_choice_and_fallbacks(admin_client, fake_openrouter):
    r = admin_client.put("/api/providers/active", json={
        "provider": "openrouter", "model": "meta/free-a:free", "free_only": True,
        "fallback_models": ["meta/free-b:free", "meta/free-b:free", " "]})
    assert r.status_code == 200, r.get_json()
    assert r.get_json() == {"provider": "openrouter", "model": "meta/free-a:free", "free_only": True,
                            "fallback_models": ["meta/free-b:free"]}
    assert settings_store.get("fallback_models") == ["meta/free-b:free"]
    assert _cfg("openrouter").model == "meta/free-a:free"
    assert admin_client.get("/api/providers").get_json()["active"]["model"] == "meta/free-a:free"


def test_active_allows_paid_when_free_only_off_or_other_provider(admin_client, fake_openrouter):
    r = admin_client.put("/api/providers/active", json={"provider": "openrouter", "model": "openai/paid-x",
                                                        "free_only": False})
    assert r.status_code == 200 and r.get_json()["free_only"] is False
    r = admin_client.put("/api/providers/active", json={"provider": "openai", "model": "gpt-4o-mini",
                                                        "free_only": True})
    assert r.status_code == 200 and r.get_json()["provider"] == "openai"   # free_only only guards OpenRouter models


def test_active_validation(admin_client, fake_openrouter):
    assert admin_client.put("/api/providers/active", json={"provider": "nope"}).status_code == 400
    assert admin_client.put("/api/providers/active", json={"provider": "openai", "free_only": "yes"}).status_code == 400
    assert admin_client.put("/api/providers/active",
                            json={"provider": "openai", "fallback_models": [1, 2]}).status_code == 400
    assert admin_client.put("/api/providers/active", json={"provider": "openai", "model": 5}).status_code == 400


def test_settings_put_also_enforces_free_only(admin_client, fake_openrouter):
    r = admin_client.put("/api/settings", json={"active_provider": "openrouter", "active_model": "openai/paid-x"})
    assert r.status_code == 400 and r.get_json()["error"] == "prov.paid_blocked"
    r = admin_client.put("/api/settings", json={"active_provider": "openrouter", "active_model": "meta/free-b:free"})
    assert r.status_code == 200


# ----------------------------------------------------------------------------------------- OCR status
def test_ocr_status_with_fakes(admin_client, monkeypatch):
    ocr = types.ModuleType("app.services.extraction.ocr_setup")
    ocr.configure_tesseract = lambda: True
    ocr.resolve_langs = lambda req: "eng+ara+Arabic"
    _install(monkeypatch, "app.services.extraction.ocr_setup", ocr)
    pyt = types.ModuleType("pytesseract")
    pyt.get_tesseract_version = lambda: "5.4.0"
    pyt.get_languages = lambda config="": ["Arabic", "ara", "eng", "osd"]
    monkeypatch.setitem(sys.modules, "pytesseract", pyt)
    r = admin_client.get("/api/ocr/status")
    assert r.status_code == 200
    d = r.get_json()
    assert d["tesseract"] is True and d["version"] == "5.4.0"
    assert d["langs_requested"] == "eng+ara+ckb" and d["langs_resolved"] == "eng+ara+Arabic"
    assert d["langs_available"] == ["Arabic", "ara", "eng"]
    assert "Sorani" in d["note"] and "Arabic" in d["note"]


def test_ocr_status_without_tesseract(admin_client, monkeypatch):
    ocr = types.ModuleType("app.services.extraction.ocr_setup")
    ocr.configure_tesseract = lambda: False
    ocr.resolve_langs = lambda req: "eng"
    _install(monkeypatch, "app.services.extraction.ocr_setup", ocr)
    d = admin_client.get("/api/ocr/status").get_json()
    assert d["tesseract"] is False and d["langs_available"] == [] and d["langs_resolved"] == "eng" and d["note"]


def test_ocr_status_admin_only(hr_client):
    assert hr_client.get("/api/ocr/status").status_code == 403


# ----------------------------------------------------------------------------------------- page
def _need_base(app):
    try:
        app.jinja_env.get_template("base.html")
    except Exception:
        pytest.skip("base.html not written yet")


def test_settings_page_renders_for_admin(app, admin_client):
    _need_base(app)
    r = admin_client.get("/settings")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    for pane in ("pane-general", "pane-providers", "pane-ocr", "pane-local", "pane-users", "pane-account", "pane-privacy"):
        assert pane in html
    assert "js/pages/settings.js" in html and "js/pages/settings_local.js" in html


def test_settings_page_hides_admin_tabs_for_hr(app, hr_client):
    _need_base(app)
    r = hr_client.get("/settings")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "pane-account" in html and "pane-privacy" in html
    for pane in ("pane-general", "pane-providers", "pane-ocr", "pane-local", "pane-users"):
        assert pane not in html
    assert "settings_providers.js" not in html


def test_settings_page_requires_login(client):
    assert client.get("/settings").status_code == 302
