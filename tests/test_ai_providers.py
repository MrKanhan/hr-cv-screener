"""AI providers, OpenRouter free-model handling, retry/backoff and the provider registry (all HTTP mocked)."""
from __future__ import annotations

import base64
import json
import time

import pytest
import requests
from cryptography.fernet import Fernet

from app.constants import OPENROUTER_REFERER, OPENROUTER_TITLE, PROVIDER_NAMES
from app.extensions import db
from app.models import ProviderConfig
from app.services import crypto, settings_store
from app.services.ai import base, openrouter, registry
from app.services.ai.anthropic import AnthropicProvider
from app.services.ai.base import FreeModeError, ProviderError, RateLimitError
from app.services.ai.custom import CustomProvider
from app.services.ai.deepseek import DeepSeekProvider
from app.services.ai.gemini import GeminiProvider
from app.services.ai.groq import GroqProvider
from app.services.ai.openai import OpenAIProvider
from app.services.ai.openrouter import OpenRouterProvider

ENV_KEY = "sk-or-v1-envtestkey-000000000000e1e1"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


# --------------------------------------------------------------------------------------------- helpers
class FakeResp:
    def __init__(self, status=200, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}
        self.text = json.dumps(data) if data is not None else ""

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


def _m(mid, prompt="0", completion="0", ins=("text",), outs=("text",), ctx=131072,
       params=("temperature", "response_format", "max_tokens")):
    return {"id": mid, "name": mid.upper(), "context_length": ctx,
            "pricing": {"prompt": prompt, "completion": completion},
            "architecture": {"input_modalities": list(ins), "output_modalities": list(outs)},
            "supported_parameters": list(params)}


MODELS = {"data": [
    _m("acme/small-chat:free", ctx=32768),
    _m("acme/big-chat:free", ctx=262144),
    _m("acme/vision-chat:free", ins=("text", "image"), ctx=131072),
    _m("acme/zero-decimal", prompt="0.0", completion="0.000"),           # numeric zero = free
    _m("acme/paid-pro", prompt="0.000003", completion="0.000015", ins=("text", "image")),
    _m("acme/music-gen", outs=("text", "audio")),                          # free but a music model
    _m("acme/image-gen:free", ins=("text", "image"), outs=("image", "text")),
    _m("router/auto-like", prompt="-1", completion="-1"),                 # variable price, not free
    _m("acme/tools-only:free", ctx=1000000, params=("tools", "tool_choice")),
]}
FREE_ORDER = ["acme/big-chat:free", "acme/vision-chat:free", "acme/small-chat:free", "acme/tools-only:free",
              "acme/zero-decimal"]


def ok_chat(content='{"ok": true}', model="m"):
    return FakeResp(200, {"choices": [{"message": {"content": content}}], "model": model,
                          "usage": {"total_tokens": 7}})


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """No real network, no real key, no real sleeping."""
    monkeypatch.setenv("OPENROUTER_API_KEY", ENV_KEY)
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())

    def blocked(*a, **k):
        raise AssertionError("unexpected real HTTP call")
    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    sleeps: list[float] = []
    monkeypatch.setattr(base, "sleep", lambda s: sleeps.append(s))
    return sleeps


@pytest.fixture()
def sleeps(_offline):
    return _offline


@pytest.fixture()
def models_api(monkeypatch):
    calls = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append({"url": url, "headers": headers})
        assert url == "https://openrouter.ai/api/v1/models"
        return FakeResp(200, MODELS)
    monkeypatch.setattr(requests, "get", fake_get)
    return calls


@pytest.fixture()
def post_log(monkeypatch):
    """Records POSTs; the response comes from post_log.responder(url, headers, json)."""
    class Log(list):
        responder = staticmethod(lambda url, headers, payload: ok_chat())
    log = Log()

    def fake_post(url, headers=None, json=None, timeout=None):
        log.append({"url": url, "headers": dict(headers or {}), "json": json})
        return log.responder(url, headers, json)
    monkeypatch.setattr(requests, "post", fake_post)
    return log


MSGS = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}]


# --------------------------------------------------------------------------------------------- OpenRouter list
def test_free_models_filtering(app, models_api):
    ids = [m["id"] for m in openrouter.free_models()]
    assert ids == FREE_ORDER
    assert "acme/music-gen" not in ids and "acme/image-gen:free" not in ids
    assert "acme/paid-pro" not in ids and "router/auto-like" not in ids

    by_id = {m["id"]: m for m in openrouter.fetch_models()}
    assert by_id["acme/music-gen"]["free"] is True and by_id["acme/music-gen"]["text_output"] is False
    assert by_id["router/auto-like"]["free"] is False
    assert by_id["acme/vision-chat:free"]["vision"] is True
    assert by_id["acme/big-chat:free"]["vision"] is False

    assert openrouter.is_free_model("acme/zero-decimal")
    assert not openrouter.is_free_model("acme/paid-pro")
    assert not openrouter.is_free_model("unknown/model:free")      # unknown ids are never free
    assert openrouter.pick_default_model() == "acme/big-chat:free"
    assert [m["id"] for m in openrouter.text_models()][-1] in ("acme/paid-pro", "router/auto-like")
    assert models_api[0]["headers"]["HTTP-Referer"] == OPENROUTER_REFERER
    assert models_api[0]["headers"]["X-Title"] == OPENROUTER_TITLE
    assert openrouter.cache_info()["fetched_at"]


def test_models_cache_24h(app, models_api, monkeypatch):
    openrouter.fetch_models()
    openrouter.fetch_models()
    openrouter.free_models()
    assert len(models_api) == 1
    path = app.config["DATA_DIR"] / "openrouter_models.json"
    assert path.is_file()

    data = json.loads(path.read_text(encoding="utf-8"))
    data["fetched_at"] = time.time() - 23 * 3600
    path.write_text(json.dumps(data), encoding="utf-8")
    openrouter.fetch_models()
    assert len(models_api) == 1                     # still fresh

    data["fetched_at"] = time.time() - 25 * 3600
    path.write_text(json.dumps(data), encoding="utf-8")
    openrouter.fetch_models()
    assert len(models_api) == 2                     # expired -> refetched
    openrouter.fetch_models(force=True)
    assert len(models_api) == 3

    # network down + stale cache -> stale copy is used
    data = json.loads(path.read_text(encoding="utf-8"))
    data["fetched_at"] = time.time() - 48 * 3600
    path.write_text(json.dumps(data), encoding="utf-8")

    def down(*a, **k):
        raise requests.ConnectionError("offline")
    monkeypatch.setattr(requests, "get", down)
    assert len(openrouter.fetch_models()) == len(MODELS["data"])
    path.unlink()
    with pytest.raises(ProviderError):
        openrouter.fetch_models()
    assert openrouter.is_free_model("x/y:free") and not openrouter.is_free_model("x/y")


# --------------------------------------------------------------------------------------------- request format
def test_openrouter_request_format_and_images(app, models_api, post_log):
    p = OpenRouterProvider("sk-or-test-1234567890", "acme/vision-chat:free", temperature=0.2, free_only=True)
    assert p.model_supports_vision
    res = p.chat(MSGS, images=[PNG])
    call = post_log[0]
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-or-test-1234567890"
    assert call["headers"]["HTTP-Referer"] == OPENROUTER_REFERER
    assert call["headers"]["X-Title"] == OPENROUTER_TITLE
    body = call["json"]
    assert body["model"] == "acme/vision-chat:free"
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0.2
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    parts = body["messages"][1]["content"]
    assert parts[0] == {"type": "text", "text": "USER"}
    assert parts[1]["type"] == "image_url"
    assert parts[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert res.text == '{"ok": true}' and res.usage["total_tokens"] == 7


def test_openrouter_skips_json_mode_when_not_advertised(app, models_api, post_log):
    p = OpenRouterProvider("k" * 20, "acme/tools-only:free")
    p.chat(MSGS)
    assert "response_format" not in post_log[0]["json"]


def test_anthropic_request_format(app, post_log):
    post_log.responder = lambda url, h, j: FakeResp(200, {
        "content": [{"type": "text", "text": '{"a": '}, {"type": "text", "text": "1}"}],
        "model": "claude-sonnet-5-5", "usage": {"input_tokens": 3, "output_tokens": 2}})
    p = AnthropicProvider("sk-ant-test-123456789", "claude-sonnet-5-5", temperature=0.3)
    res = p.chat(MSGS, images=[PNG])
    call = post_log[0]
    assert call["url"] == "https://api.anthropic.com/v1/messages"
    assert call["headers"]["x-api-key"] == "sk-ant-test-123456789"
    assert call["headers"]["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in call["headers"]
    body = call["json"]
    assert body["system"].startswith("SYS") and "JSON" in body["system"]
    assert all(m["role"] in ("user", "assistant") for m in body["messages"])
    assert body["max_tokens"] > 0 and body["temperature"] == 0.3
    assert "response_format" not in body
    blocks = body["messages"][0]["content"]
    assert blocks[0] == {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(PNG).decode()}}
    assert blocks[-1] == {"type": "text", "text": "USER"}
    assert res.text == '{"a": 1}' and res.model == "claude-sonnet-5-5"


@pytest.mark.parametrize("cls,url", [
    (OpenAIProvider, "https://api.openai.com/v1/chat/completions"),
    (GeminiProvider, "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
    (DeepSeekProvider, "https://api.deepseek.com/chat/completions"),
    (GroqProvider, "https://api.groq.com/openai/v1/chat/completions"),
])
def test_openai_compatible_endpoints(app, post_log, cls, url):
    cls("key-123456789", "some-model").chat(MSGS)
    assert post_log[0]["url"] == url
    assert post_log[0]["headers"]["Authorization"] == "Bearer key-123456789"
    assert post_log[0]["json"]["model"] == "some-model"


def test_custom_endpoint_without_key(app, post_log):
    CustomProvider("", "llama3.1", "http://localhost:11434/v1/chat/completions").chat(MSGS)
    assert post_log[0]["url"] == "http://localhost:11434/v1/chat/completions"
    assert "Authorization" not in post_log[0]["headers"]
    with pytest.raises(ProviderError, match="base URL"):
        CustomProvider("", "llama3.1", "").chat(MSGS)


def test_list_models(app, monkeypatch):
    def fake_get(url, headers=None, params=None, timeout=None):
        if "anthropic" in url:
            assert headers["x-api-key"] == "ak-123456789"
            return FakeResp(200, {"data": [{"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}]})
        assert url == "https://generativelanguage.googleapis.com/v1beta/openai/models"
        return FakeResp(200, {"data": [{"id": "models/gemini-x"}, {"id": "gemini-y"}]})
    monkeypatch.setattr(requests, "get", fake_get)
    assert [m["id"] for m in GeminiProvider("gk-123456789", "g").list_models()] == ["gemini-x", "gemini-y"]
    am = AnthropicProvider("ak-123456789", "c").list_models()
    assert am[0]["name"] == "Claude Sonnet 5.5" and am[0]["vision"] is True and am[0]["free"] is None


def test_openrouter_list_models_respects_free_only(app, models_api):
    ids = [m["id"] for m in OpenRouterProvider("k" * 20, "", free_only=True).list_models()]
    assert ids == FREE_ORDER
    paid = OpenRouterProvider("k" * 20, "", free_only=False).list_models()
    assert any(m["id"] == "acme/paid-pro" and m["free"] is False for m in paid)
    assert all(m["id"] not in ("acme/music-gen", "acme/image-gen:free") for m in paid)


# --------------------------------------------------------------------------------------------- retry policy
def test_429_backoff_honours_retry_after_then_gives_up(app, post_log, sleeps):
    post_log.responder = lambda u, h, j: FakeResp(429, {"error": {"message": "slow down", "code": 429}},
                                                  headers={"Retry-After": "2"})
    p = OpenAIProvider("key-123456789", "m")
    with pytest.raises(RateLimitError) as ei:
        p.chat(MSGS)
    assert len(post_log) == 4                  # <= 4 attempts per model
    assert len(sleeps) == 3 and all(s >= 2 for s in sleeps)
    assert "429" in str(ei.value)


def test_429_with_long_reset_gives_up_immediately(app, post_log, sleeps):
    post_log.responder = lambda u, h, j: FakeResp(429, {"error": {"message": "daily limit"}},
                                                  headers={"Retry-After": "3600"})
    with pytest.raises(RateLimitError):
        OpenAIProvider("key-123456789", "m").chat(MSGS)
    assert len(post_log) == 1 and sleeps == []


def test_exponential_backoff_without_retry_after(app, post_log, sleeps):
    post_log.responder = lambda u, h, j: FakeResp(429, {"error": {"message": "busy"}})
    with pytest.raises(RateLimitError):
        OpenAIProvider("key-123456789", "m").chat(MSGS)
    assert len(sleeps) == 3 and sleeps[0] < sleeps[1] < sleeps[2] and sum(sleeps) <= 60


def test_5xx_retried_then_success(app, post_log, sleeps):
    answers = [FakeResp(503, {"error": {"message": "overloaded"}}), ok_chat("{}")]
    post_log.responder = lambda u, h, j: answers.pop(0)
    res = OpenAIProvider("key-123456789", "m").chat(MSGS)
    assert res.text == "{}" and len(post_log) == 2 and len(sleeps) == 1


def test_body_level_rate_limit_is_retryable(app, post_log, sleeps):
    answers = [FakeResp(200, {"error": {"code": 429, "message": "Rate limit exceeded"}}), ok_chat("{}")]
    post_log.responder = lambda u, h, j: answers.pop(0)
    assert OpenAIProvider("key-123456789", "m").chat(MSGS).text == "{}"
    assert len(sleeps) == 1


def test_401_not_retried_and_key_scrubbed(app, post_log, sleeps):
    key = "sk-secret-abcdefghijkl"
    post_log.responder = lambda u, h, j: FakeResp(401, {"error": {"message": f"Invalid key {key}"}})
    with pytest.raises(ProviderError) as ei:
        OpenAIProvider(key, "m").chat(MSGS)
    assert ei.value.status == 401 and not ei.value.retryable
    assert "authentication failed" in str(ei.value) and key not in str(ei.value)
    assert len(post_log) == 1 and sleeps == []


def test_json_mode_rejection_retries_once_without_it(app, post_log):
    answers = [FakeResp(400, {"error": {"message": "response_format json_object is not supported by this model"}}),
               ok_chat('{"x": 1}'), ok_chat('{"x": 2}')]
    post_log.responder = lambda u, h, j: answers.pop(0)
    p = OpenAIProvider("key-123456789", "m")
    assert p.chat(MSGS).text == '{"x": 1}'
    assert post_log[0]["json"]["response_format"] == {"type": "json_object"}
    assert "response_format" not in post_log[1]["json"]
    p.chat(MSGS)                                   # remembered for this instance
    assert "response_format" not in post_log[2]["json"]


def test_other_400_is_not_retried(app, post_log, sleeps):
    post_log.responder = lambda u, h, j: FakeResp(400, {"error": {"message": "context length exceeded"}})
    with pytest.raises(ProviderError) as ei:
        OpenAIProvider("key-123456789", "m").chat(MSGS)
    assert ei.value.status == 400 and len(post_log) == 1 and sleeps == []


def test_test_connection(app, post_log):
    ok, msg = OpenAIProvider("key-123456789", "m").test_connection()
    assert ok and msg.startswith("OK")
    assert "response_format" not in post_log[0]["json"]
    post_log.responder = lambda u, h, j: FakeResp(401, {"error": {"message": "bad key"}})
    ok, msg = OpenAIProvider("key-123456789", "m").test_connection()
    assert not ok and "authentication failed" in msg
    ok, msg = OpenAIProvider("", "m").test_connection()
    assert not ok and "No API key" in msg


def test_temperature_rejection_retried_without_it(app, post_log):
    bad = FakeResp(400, {"error": {"message": "Unsupported value: 'temperature' does not support 0.2"}})
    answers = [bad, ok_chat("{}"), bad, ok_chat("{}")]
    post_log.responder = lambda u, h, j: answers.pop(0)
    assert OpenAIProvider("key-123456789", "m").chat(MSGS).text == "{}"
    assert "temperature" in post_log[0]["json"] and "temperature" not in post_log[1]["json"]
    ok, _ = OpenAIProvider("key-123456789", "m").test_connection()
    assert ok and "temperature" not in post_log[3]["json"]


# --------------------------------------------------------------------------------------------- free mode
def test_free_only_refuses_paid_model_without_sending(app, models_api, post_log):
    p = OpenRouterProvider("k" * 20, "acme/paid-pro", free_only=True)
    with pytest.raises(FreeModeError, match="not a free"):
        p.chat(MSGS)
    assert post_log == []
    OpenRouterProvider("k" * 20, "acme/paid-pro", free_only=False).chat(MSGS)
    assert len(post_log) == 1


def test_provider_chain_free_mode(app, models_api):
    settings_store.set_many({"active_provider": "openrouter", "active_model": "acme/paid-pro", "free_only": True})
    with pytest.raises(FreeModeError):
        registry.provider_chain()

    settings_store.set_many({"active_model": "acme/small-chat:free",
                             "fallback_models": ["acme/paid-pro", "acme/vision-chat:free", "acme/small-chat:free"]})
    chain = registry.provider_chain()
    assert [p.model for p in chain] == ["acme/small-chat:free", "acme/vision-chat:free"]   # paid one skipped
    assert all(p.api_key == ENV_KEY and p.free_only for p in chain)

    settings_store.set_many({"free_only": False})
    assert [p.model for p in registry.provider_chain()] == ["acme/small-chat:free", "acme/paid-pro",
                                                           "acme/vision-chat:free"]


def test_provider_chain_auto_model(app, models_api):
    settings_store.set_many({"active_provider": "openrouter", "active_model": "", "fallback_models": []})
    assert [p.model for p in registry.provider_chain()] == FREE_ORDER[:1 + registry.AUTO_FALLBACKS]
    settings_store.set_many({"fallback_models": ["acme/small-chat:free"]})
    assert [p.model for p in registry.provider_chain()] == ["acme/big-chat:free", "acme/small-chat:free"]


def test_set_active_validation(app, models_api):
    with pytest.raises(ValueError, match="not free"):
        registry.set_active("openrouter", "acme/paid-pro", free_only=True)
    with pytest.raises(ValueError, match="not free"):
        registry.set_active("openrouter", "acme/big-chat:free", free_only=True, fallback_models=["acme/paid-pro"])
    with pytest.raises(ValueError, match="text chat"):
        registry.set_active("openrouter", "acme/music-gen", free_only=True)
    out = registry.set_active("openrouter", "acme/big-chat:free", free_only=True,
                              fallback_models=["acme/small-chat:free", "acme/big-chat:free", ""])
    assert out == {"provider": "openrouter", "model": "acme/big-chat:free", "free_only": True,
                   "fallback_models": ["acme/small-chat:free"]}
    out = registry.set_active("openrouter", "acme/paid-pro", free_only=False)
    assert out["model"] == "acme/paid-pro" and out["free_only"] is False
    with pytest.raises(ValueError):
        registry.set_active("nope", "x")


# --------------------------------------------------------------------------------------------- registry
def test_provider_catalog():
    cat = registry.provider_catalog()
    assert {c["name"] for c in cat} == set(PROVIDER_NAMES)
    by = {c["name"]: c for c in cat}
    assert by["anthropic"]["default_model"] == "claude-sonnet-5-5"
    assert by["openrouter"]["default_model"] == ""          # never a hard-coded OpenRouter model
    assert by["custom"]["needs_base_url"] and not by["custom"]["needs_key"]
    assert not by["local"]["needs_key"]


def test_keys_encrypted_overview_masked(app, models_api):
    assert registry.build_provider("openrouter").api_key == ENV_KEY           # env default
    user_key = "sk-or-v1-userkey-1234567890abcdefzz99"
    registry.save_provider("openrouter", api_key=user_key)
    row = ProviderConfig.query.filter_by(provider="openrouter").one()
    assert row.api_key_enc and user_key not in row.api_key_enc
    assert crypto.decrypt(row.api_key_enc) == user_key
    assert registry.build_provider("openrouter").api_key == user_key          # saved key wins

    ov = registry.provider_overview()
    dumped = json.dumps(ov)
    assert user_key not in dumped and ENV_KEY not in dumped
    orow = next(p for p in ov["providers"] if p["name"] == "openrouter")
    assert orow["key_masked"] == "sk-or-...zz99" and orow["env_key"] is True and orow["configured"]
    arow = next(p for p in ov["providers"] if p["name"] == "anthropic")
    assert arow["configured"] is False and arow["key_masked"] == ""

    registry.save_provider("openrouter", api_key="")                          # empty keeps the key
    assert registry.build_provider("openrouter").api_key == user_key
    registry.save_provider("openrouter", clear_key=True)
    assert registry.build_provider("openrouter").api_key == ENV_KEY


def test_build_provider_settings(app):
    settings_store.set_many({"temperature": 0.7, "active_provider": "anthropic", "active_model": ""})
    registry.save_provider("anthropic", api_key="sk-ant-xyz-1234567890")
    p = registry.build_provider("anthropic")
    assert p.model == "claude-sonnet-5-5" and p.temperature == 0.7 and p.api_key == "sk-ant-xyz-1234567890"
    assert [x.name for x in registry.provider_chain()] == ["anthropic"]
    registry.save_provider("custom", base_url="http://localhost:1234/v1", model="qwen", extra={"vision": True})
    c = registry.build_provider("custom")
    assert c.base_url == "http://localhost:1234/v1" and c.model == "qwen" and c.model_supports_vision
    with pytest.raises(ValueError):
        registry.save_provider("custom", base_url="ftp://x")
    assert registry.provider_chain("local") == []
    assert db.session.query(ProviderConfig).count() == 2


def test_test_provider_with_overrides(app, post_log):
    ok, msg = registry.test_provider("deepseek", api_key="dk-1234567890", model="deepseek-chat")
    assert ok and post_log[0]["headers"]["Authorization"] == "Bearer dk-1234567890"
    ok, msg = registry.test_provider("anthropic")
    assert not ok and "No API key" in msg


# --------------------------------------------------------------------------------------------- unavailable models
@pytest.fixture()
def clear_unavailable():
    openrouter._UNAVAILABLE.clear()
    yield
    openrouter._UNAVAILABLE.clear()


def test_region_blocked_model_is_not_an_auth_error_and_is_skipped(app, models_api, post_log, sleeps,
                                                                   clear_unavailable):
    blocked = "acme/big-chat:free"   # first default in FREE_ORDER

    def responder(url, headers, payload):
        if payload["model"] == blocked:
            return FakeResp(403, {"error": {"message": "This model is not available in your region."}})
        return ok_chat(model=payload["model"])
    post_log.responder = responder
    p = OpenRouterProvider(ENV_KEY, "")
    ok, msg = p.test_connection()          # auto model: skips the blocked default and succeeds on the next one
    assert ok, msg
    assert openrouter.is_unavailable(blocked)
    assert openrouter.pick_default_model() == "acme/vision-chat:free"
    # an explicitly chosen blocked model reports "not available", never "authentication failed"
    ok, msg = OpenRouterProvider(ENV_KEY, blocked).test_connection()
    assert not ok and "not available" in msg and "authentication" not in msg
    # auto fallback chain no longer contains the blocked model
    chain_ids = [prov.model for prov in registry.provider_chain("openrouter")]
    assert blocked not in chain_ids and chain_ids


def test_real_403_is_still_an_auth_error(app, post_log, clear_unavailable):
    post_log.responder = lambda u, h, j: FakeResp(403, {"error": {"message": "Invalid credentials"}})
    ok, msg = OpenAIProvider("key-123456789", "m").test_connection()
    assert not ok and "authentication failed" in msg
