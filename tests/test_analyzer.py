"""Analyzer: prompt building, strict JSON with one fix-retry, weighted score, denormalisation, fallback chain,
vision fallback and the local-engine branch (all AI calls mocked)."""
from __future__ import annotations

import json
import sys
import types
from datetime import date

import pytest
import requests
from cryptography.fernet import Fernet

import app.services.extraction as extraction_pkg
from app.extensions import db
from app.models import Candidate
from app.schemas import CVAnalysis, SubScores, parse_analysis
from app.services import analyzer, settings_store
from app.services.ai import base, registry
from app.services.ai.base import ChatResult, ProviderError
from app.services.analyzer import AnalysisError, apply_analysis, build_messages, parse_with_retry

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
CV_TEXT = ("Jane Doe - Python developer. Experience: ACME 2019-2021, Beta 2020-2022. Skills: Python, Flask. "
           "Education: BSc Computer Science 2018.")


def reply(**over) -> str:
    d = {
        "candidate": {"full_name": "", "email": "jane@example.com", "phone": "0750 123 4567", "location": "Erbil",
                      "current_title": "Developer", "total_years_experience": 5},
        "detected_cv_language": "en",
        "overall_score": 91,
        "sub_scores": {"skills": 80, "experience": 60, "education": 100, "languages": 50, "cv_quality": 70},
        "matched_skills": ["Python", "Flask"],
        "missing_required_skills": ["SQL"],
        "strengths": ["Solid Flask work"],
        "weaknesses": ["No SQL shown"],
        "mistakes": [{"type": "spelling", "detail": "teh", "location_in_cv": "summary"}],
        "red_flags": [
            {"category": "date_overlap", "detail": "Two full-time jobs overlap", "severity": "high",
             "evidence_quote": "ACME 2019-2021, Beta 2020-2022", "suggested_interview_question": "Were both full-time?"},
            {"category": "timeline_gap", "detail": "no quote given", "evidence_quote": "", "severity": "medium",
             "suggested_interview_question": "?"},
        ],
        "summary": "Good fit.",
        "recommendation": "interview",
        "confidence": 77,
    }
    d.update(over)
    return json.dumps(d)


class FakeProvider:
    def __init__(self, replies=None, name="openrouter", model="fake/model:free", vision=False, error=None):
        self.name, self.model, self.model_supports_vision = name, model, vision
        self.replies = list(replies or [reply()])
        self.error = error
        self.calls = []

    def chat(self, messages, *, json_mode=True, images=None):
        self.calls.append({"messages": messages, "images": images})
        if self.error:
            raise self.error
        return ChatResult(text=self.replies.pop(0) if len(self.replies) > 1 else self.replies[0],
                          model=self.model, usage={})


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-envtestkey-000000000000e1e1")
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())

    def blocked(*a, **k):
        raise AssertionError("unexpected real HTTP call")
    monkeypatch.setattr(requests, "get", blocked)
    monkeypatch.setattr(requests, "post", blocked)
    sleeps: list[float] = []
    monkeypatch.setattr(base, "sleep", lambda s: sleeps.append(s))
    return sleeps


def make_candidate(job, text=CV_TEXT, name="Jane_Doe-CV.final.pdf", ocr_meta=None) -> Candidate:
    c = Candidate(job_id=job.id, original_name=name, stored_name="abc.pdf", file_hash=str(abs(hash(name))) * 2,
                  file_type="pdf", raw_text=text, ocr_meta=ocr_meta)
    db.session.add(c)
    db.session.commit()
    return c


def use_chain(monkeypatch, *providers):
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: list(providers))


# --------------------------------------------------------------------------------------------- prompt
def test_build_messages_contents(app, sample_job):
    msgs = build_messages(sample_job.to_dict(), CV_TEXT, "ckb", date(2026, 12, 11), sample_job.effective_weights())
    assert [m["role"] for m in msgs] == ["system", "user"]
    system, user = msgs[0]["content"], msgs[1]["content"]
    assert not system.startswith("#")
    for needle in ("possible inconsistencies to verify", "evidence_quote", "suggested_interview_question",
                   "6 months", "overlapping job dates", "age", "gender", "marital status", "religion", "ethnicity",
                   "nationality", "disability", "Central Kurdish", "Return JSON only", '"sub_scores"',
                   "Keep skill names", "No evidence quote means no red flag"):
        assert needle in system, needle
    assert "2026-12-11" in user and "Central Kurdish (Sorani)" in user
    assert "Python Developer" in user and '"skills": 40' in user and CV_TEXT in user
    assert "image" not in user.split("<<<CV_TEXT_END>>>")[1]
    with_img = build_messages(sample_job.to_dict(), CV_TEXT, "en", date(2026, 12, 11), {}, images=[PNG])
    assert "1 page image(s)" in with_img[1]["content"]


def test_prompt_file_is_reread_each_call(app, sample_job, tmp_path):
    app.config["PROMPTS_DIR"] = tmp_path
    f = tmp_path / "analyze_cv.txt"
    f.write_text("# header comment\n# second header line\n\nFIRST PROMPT\n# kept: not part of the header\n",
                 encoding="utf-8")
    m1 = build_messages(sample_job.to_dict(), CV_TEXT, "en", date.today(), {})
    assert m1[0]["content"] == "FIRST PROMPT\n# kept: not part of the header"
    f.write_text("SECOND PROMPT", encoding="utf-8")
    assert build_messages(sample_job.to_dict(), CV_TEXT, "en", date.today(), {})[0]["content"] == "SECOND PROMPT"


# --------------------------------------------------------------------------------------------- strict JSON
def test_parse_with_retry_fixes_invalid_json_once():
    calls = []

    def chat(messages):
        calls.append(messages)
        return "Sure! here it is: {broken" if len(calls) == 1 else reply()
    a = parse_with_retry(chat, [{"role": "user", "content": "x"}])
    assert isinstance(a, CVAnalysis) and a.recommendation == "interview"
    assert len(calls) == 2
    retry = calls[1]
    assert retry[-2] == {"role": "assistant", "content": "Sure! here it is: {broken"}
    assert retry[-1]["content"].startswith("Your previous reply was not valid JSON for the schema; return only the "
                                           "corrected JSON object")
    assert "invalid JSON" in retry[-1]["content"]


def test_parse_with_retry_schema_error_message():
    calls = []

    def chat(messages):
        calls.append(messages)
        return ChatResult(text='{"candidate": "just a string"}' if len(calls) == 1 else reply(), model="m")
    parse_with_retry(chat, [{"role": "user", "content": "x"}])
    assert "candidate" in calls[1][-1]["content"]


def test_parse_with_retry_gives_up_after_one_retry():
    calls = []

    def chat(messages):
        calls.append(messages)
        return "still not json"
    with pytest.raises(AnalysisError, match="invalid JSON twice"):
        parse_with_retry(chat, [{"role": "user", "content": "x"}])
    assert len(calls) == 2


def test_valid_first_reply_needs_one_call():
    calls = []
    parse_with_retry(lambda m: calls.append(m) or reply(), [{"role": "user", "content": "x"}])
    assert len(calls) == 1


# --------------------------------------------------------------------------------------------- apply
def test_apply_analysis_denormalises(app, sample_job):
    c = make_candidate(sample_job)
    a = parse_analysis(reply())
    apply_analysis(c, a, provider="openrouter", model="acme/x:free", ui_lang="ar")
    db.session.commit()
    assert c.full_name == "Jane_Doe-CV.final"             # name fallback = filename stem
    assert c.red_flag_count == 1                          # flag without evidence quote dropped
    assert c.max_severity == 3
    assert c.missing_required_count == 1 and c.mistake_count == 1
    assert c.ai_score == 74.0                             # 80*.40 + 60*.25 + 100*.15 + 50*.10 + 70*.10
    assert c.analysis["model_overall_score"] == 91.0 and c.analysis["overall_score"] == 74.0
    assert c.recommendation == "interview" and c.confidence == 77.0
    assert c.email == "jane@example.com" and c.phone == "0750 123 4567" and c.location == "Erbil"
    assert c.current_title == "Developer" and c.total_years == 5.0 and c.cv_language == "en"
    assert c.analysis_lang == "ar" and c.provider == "openrouter" and c.model_used == "acme/x:free"
    assert c.analyzed_at is not None and c.features is None

    a2 = parse_analysis(reply(candidate={"full_name": "  Jane Doe  "}, red_flags=[], mistakes=[]))
    apply_analysis(c, a2, provider="openrouter", model="m", ui_lang="en")
    assert c.full_name == "Jane Doe" and c.red_flag_count == 0 and c.max_severity == 0 and c.mistake_count == 0


# --------------------------------------------------------------------------------------------- analyze_candidate
def test_analyze_candidate_uses_job_weights(app, sample_job, monkeypatch):
    sample_job.weights = {"skills": 10, "experience": 10, "education": 60, "languages": 10, "cv_quality": 10}
    db.session.commit()
    c = make_candidate(sample_job)
    fp = FakeProvider()
    use_chain(monkeypatch, fp)
    settings_store.set_one("language", "ckb")
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert c.ai_score == 86.0                             # 8 + 6 + 60 + 5 + 7
    assert c.analysis["model_overall_score"] == 91.0
    assert c.model_used == "fake/model:free" and c.provider == "openrouter" and c.analysis_lang == "ckb"
    user_msg = fp.calls[0]["messages"][1]["content"]
    assert '"education": 60' in user_msg and "Central Kurdish" in user_msg and fp.calls[0]["images"] is None


def test_short_text_raises_no_readable_text(app, sample_job, monkeypatch):
    c = make_candidate(sample_job, text="  hi  ")
    fp = FakeProvider()
    use_chain(monkeypatch, fp)
    with pytest.raises(AnalysisError, match="No readable text"):
        analyzer.analyze_candidate(c.id)
    assert fp.calls == []


def test_all_models_fail(app, sample_job, monkeypatch):
    c = make_candidate(sample_job)
    use_chain(monkeypatch, FakeProvider(model="a", error=ProviderError("rate limited A", status=429)),
              FakeProvider(model="b", replies=["nope"]))
    with pytest.raises(AnalysisError) as ei:
        analyzer.analyze_candidate(c.id)
    assert "rate limited A" in str(ei.value) and "invalid JSON twice" in str(ei.value)


def test_429_falls_back_to_next_model(app, sample_job, monkeypatch, _offline):
    """Real registry + OpenRouter provider: the main model keeps answering 429 -> backoff -> fallback model."""
    models = {"data": [
        {"id": m, "name": m, "context_length": 1000, "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
         "supported_parameters": ["response_format", "temperature"]}
        for m in ("acme/main:free", "acme/backup:free")]}
    monkeypatch.setattr(requests, "get", lambda url, **k: types.SimpleNamespace(
        status_code=200, json=lambda: models, headers={}, text=""))
    posted = []

    def fake_post(url, headers=None, json=None, timeout=None):
        posted.append(json["model"])
        if json["model"] == "acme/main:free":
            return types.SimpleNamespace(status_code=429, headers={"Retry-After": "1"}, text="",
                                         json=lambda: {"error": {"message": "temporarily rate-limited upstream",
                                                                 "code": 429}})
        data = {"choices": [{"message": {"content": reply()}}], "model": json["model"]}
        return types.SimpleNamespace(status_code=200, headers={}, text="", json=lambda: data)
    monkeypatch.setattr(requests, "post", fake_post)
    settings_store.set_many({"active_provider": "openrouter", "active_model": "acme/main:free",
                             "fallback_models": ["acme/backup:free"], "free_only": True})
    c = make_candidate(sample_job)
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert posted == ["acme/main:free"] * 4 + ["acme/backup:free"]
    assert len(_offline) == 3 and all(s >= 1 for s in _offline)
    assert c.model_used == "acme/backup:free" and c.ai_score == 74.0


def test_vision_fallback_sends_page_images(app, sample_job, monkeypatch):
    rendered = []
    monkeypatch.setattr(extraction_pkg, "render_page_images",
                        lambda path, **k: rendered.append(path) or [PNG], raising=False)
    c = make_candidate(sample_job, ocr_meta={"needs_vision": True, "warnings": ["low confidence"]})
    fp = FakeProvider(vision=True)
    use_chain(monkeypatch, fp)
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert fp.calls[0]["images"] == [PNG] and "page image" in fp.calls[0]["messages"][1]["content"]
    assert rendered and rendered[0].replace("\\", "/").endswith(f"{sample_job.id}/abc.pdf")
    assert c.ocr_meta["used_vision"] is True and c.ocr_meta["warnings"] == ["low confidence"]


def test_vision_needed_but_model_is_text_only(app, sample_job, monkeypatch):
    monkeypatch.setattr(extraction_pkg, "render_page_images",
                        lambda path, **k: pytest.fail("should not render for a text-only model"), raising=False)
    c = make_candidate(sample_job, ocr_meta={"needs_vision": True, "warnings": []})
    fp = FakeProvider(vision=False)
    use_chain(monkeypatch, fp)
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert fp.calls[0]["images"] is None
    assert c.ocr_meta["used_vision"] is False and analyzer.VISION_WARNING in c.ocr_meta["warnings"]
    assert c.status == "queued"                           # status is the queue worker's job


def test_local_engine_branch(app, sample_job, monkeypatch):
    seen = {}

    def fake_analyze(job, cv_text, ui_lang, today, weights, ocr_meta):
        seen.update(job=job, ui_lang=ui_lang, weights=weights)
        return (CVAnalysis(overall_score=63.5, sub_scores=SubScores(skills=100), recommendation="maybe"),
                {"emb_sim": 0.5})
    mod = types.ModuleType("app.services.local.engine")
    mod.analyze = fake_analyze
    monkeypatch.setitem(sys.modules, "app.services.local.engine", mod)
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: pytest.fail("cloud chain used"))
    settings_store.set_many({"active_provider": "local", "language": "ar"})
    c = make_candidate(sample_job)
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert c.ai_score == 63.5                             # local overall_score is trusted
    assert c.provider == "local" and c.model_used == "local" and c.features == {"emb_sim": 0.5}
    assert seen["ui_lang"] == "ar" and seen["job"]["title"] == "Python Developer"
    assert "model_overall_score" not in c.analysis
