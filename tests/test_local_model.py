"""Local Model provider: features, ranker, engine, training script, retraining from feedback, versions, the
Settings facade, local-vs-cloud comparison, fairness report and the 'local' AI provider.

Everything runs offline: the multilingual embedding model is replaced by the deterministic HashingEmbedder and a
tiny default model is trained by training/train.py on training/data/cvs_sample.jsonl into a temporary folder.
"""
from __future__ import annotations

import gzip
import importlib.util
import io
import json
import re
import shutil
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from app.constants import FEEDBACK_TYPES, RECOMMENDATIONS
from app.extensions import db
from app.models import Activity, Candidate, Feedback, Job, ModelVersion, TaskRun
from app.schemas import CVAnalysis, SubScores
from app.services import settings_store
from app.services.local import embeddings
from app.services.local import features as F
from app.services.local import ranker as R
from app.services.local.embeddings import HashingEmbedder

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "training" / "data"
SAMPLE = DATA / "cvs_sample.jsonl"
TODAY = date(2026, 12, 1)
ARABIC_SCRIPT = re.compile(r"[؀-ۿ]")
SORANI_LETTERS = re.compile(r"[ڕڵۆێەڤ]")
JOB_KEYS = ("title", "department", "location", "employment_type", "required_years", "required_skills",
            "nice_skills", "education_req", "languages_req", "description", "weights")


# ================================================================================================ helpers / fixtures
def _read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _all_jobs() -> dict[str, dict]:
    p = DATA / "jobs.jsonl"
    return {j["id"]: j for j in _read_jsonl(p if p.exists() else DATA / "jobs.jsonl.gz")}


def _job_view(job: dict) -> dict:
    return {k: job.get(k) for k in JOB_KEYS}


@pytest.fixture(scope="session")
def sample_rows() -> list[dict]:
    return _read_jsonl(SAMPLE)


@pytest.fixture(scope="session")
def sample_jobs(sample_rows) -> dict[str, dict]:
    jobs = _all_jobs()
    return {r["job_id"]: jobs[r["job_id"]] for r in sample_rows}


def _row(rows, lang: str, quality: str | None = None) -> dict:
    for r in rows:
        if r["lang"] == lang and (quality is None or r["quality"] == quality):
            return r
    raise AssertionError(f"no sample row for {lang}/{quality}")


@pytest.fixture(scope="session")
def train_module():
    spec = importlib.util.spec_from_file_location("hrcv_training_train", ROOT / "training" / "train.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="session")
def tiny_default(tmp_path_factory, train_module, sample_rows, sample_jobs) -> Path:
    """models/default produced by training/train.py on the 50-row sample, with the hashing embedder."""
    base = tmp_path_factory.mktemp("tiny_model")
    data = base / "data"
    data.mkdir()
    shutil.copy(SAMPLE, data / "cvs.jsonl")
    with open(data / "jobs.jsonl", "w", encoding="utf-8") as fh:
        for job in sample_jobs.values():
            fh.write(json.dumps(job, ensure_ascii=False) + "\n")
    out = base / "default"
    mp = pytest.MonkeyPatch()
    mp.setattr(train_module, "encode_all", lambda texts, cache, workers: HashingEmbedder().encode(texts))
    mp.setattr(train_module, "log", lambda msg: None)
    try:
        rc = train_module.main(["--data", str(data), "--out", str(out), "--cache", str(base / "cache"),
                                "--workers", "1"])
    finally:
        mp.undo()
    assert rc == 0
    return out


@pytest.fixture()
def local_app(app, tmp_path, tiny_default):
    """App whose MODELS_DIR holds a copy of the tiny default model; tasks run inline; fake embedder."""
    from app.services.local import trainer
    models = tmp_path / "models"
    shutil.copytree(tiny_default, models / "default")
    app.config["MODELS_DIR"] = models
    app.config["LOCAL_MODEL_SYNC_TASKS"] = True
    embeddings.set_embedder(HashingEmbedder())
    R.clear_cache()
    trainer._running.clear()
    yield app
    embeddings.set_embedder(None)
    R.clear_cache()
    trainer._running.clear()


def _make_job(view: dict, **over) -> Job:
    v = dict(view)
    v.update(over)
    job = Job(title=v["title"], department=v.get("department") or "", location=v.get("location") or "",
              employment_type=v.get("employment_type") or "full_time",
              required_years=float(v.get("required_years") or 0), required_skills=list(v.get("required_skills") or []),
              nice_skills=list(v.get("nice_skills") or []), education_req=v.get("education_req") or "any",
              languages_req=list(v.get("languages_req") or []), description=v.get("description") or "",
              weights=v.get("weights"))
    db.session.add(job)
    db.session.commit()
    return job


_counter = [0]


def _make_candidate(job: Job, text: str, **over) -> Candidate:
    _counter[0] += 1
    c = Candidate(job_id=job.id, original_name=f"cv_{_counter[0]}.pdf", stored_name=f"s{_counter[0]}.pdf",
                  file_hash=f"{_counter[0]:064d}", file_type="pdf", status="analyzing", raw_text=text,
                  ocr_meta={"method": "text", "warnings": []})
    for k, v in over.items():
        setattr(c, k, v)
    db.session.add(c)
    db.session.commit()
    return c


def _analysed(job: Job, text: str, ui_lang: str = "en") -> Candidate:
    from app.services import analyzer
    settings_store.set_many({"active_provider": "local", "language": ui_lang})
    c = _make_candidate(job, text)
    analyzer.analyze_candidate(c.id)
    c.status = "done"
    db.session.commit()
    return c


# ================================================================================================ features
def test_feature_names_guard():
    F.check_feature_names(F.FEATURE_NAMES)
    assert len(F.FEATURE_NAMES) == len(set(F.FEATURE_NAMES)) > 80
    for bad in ("candidate_gender", "age", "is_married", "religion_flag", "photo_present", "cv_language_ar",
                "detected_lang", "script_ratio_arabic", "n_kurdish_words", "city_match", "name_len", "en",
                "nationality", "years_since_birth"):
        with pytest.raises(ValueError):
            F.check_feature_names([*F.FEATURE_NAMES, bad])
    for name in F.FEATURE_NAMES:
        low = name.lower()
        assert not any(s in low for s in F.FORBIDDEN_SUBSTRINGS), name
        assert not (set(low.split("_")) & F.FORBIDDEN_TOKENS), name


def test_extract_features_complete_and_deterministic(sample_rows, sample_jobs):
    emb = HashingEmbedder()
    for lang in ("en", "ar", "ckb"):
        r = _row(sample_rows, lang)
        job = _job_view(sample_jobs[r["job_id"]])
        a = F.extract_features(job, r["cv_text"], None, emb, TODAY)
        b = F.extract_features(job, r["cv_text"], None, emb, TODAY)
        assert a == b
        assert list(a) == F.FEATURE_NAMES
        assert all(isinstance(v, float) and np.isfinite(v) for v in a.values())
        assert F.is_complete({**a, "feature_version": F.FEATURE_VERSION})
        assert not F.is_complete({**a, "feature_version": F.FEATURE_VERSION + 1})
        assert len(F.to_vector(a)) == len(F.FEATURE_NAMES)
        assert 0 <= a["sub_skills"] <= 100 and 0 <= a["sub_cv_quality"] <= 100


def test_role_title_parts_and_fields_of_study():
    assert F._title_parts("Senior Backend Developer - Zagros Digital Solutions, Erbil") == [
        "Senior Backend Developer", "Zagros Digital Solutions, Erbil"]
    assert F._title_parts("Acme Ltd | Accountant") == ["Acme Ltd", "Accountant"]
    assert F._field_of_study("B.Sc. Computer Science") == "Computer Science"
    assert F._field_of_study("Bachelor's degree in Software Engineering or a related field") == "Software Engineering"
    assert F._field_of_study("شهادة بكالوريوس في تقنية المعلومات أو تخصص ذي صلة") == "تقنية المعلومات"
    assert F._field_of_study("بڕوانامەی بەکالۆریۆس لە ژمێریاری یان بوارێکی پەیوەندیدار") == "ژمێریاری"
    job = F.job_units({"title": "Accountant", "description": "Requirements:\n- Bachelor's degree in Accounting"})
    assert job.edu_fields == ["Accounting"]


def test_features_ignore_protected_and_language_signals(sample_rows, sample_jobs):
    """Adding protected attributes to a CV must not change any feature except text length/structure ones."""
    emb = HashingEmbedder()
    r = _row(sample_rows, "en", "good")
    job = _job_view(sample_jobs[r["job_id"]])
    base = F.extract_features(job, r["cv_text"], None, emb, TODAY)
    lines = r["cv_text"].split("\n")
    extra = lines[:1] + ["Gender: Female", "Marital status: Married", "Religion: Muslim"] + lines[1:]
    other = F.extract_features(job, "\n".join(extra), None, emb, TODAY)
    changed = {k for k in F.FEATURE_NAMES if abs(base[k] - other[k]) > 1e-9}
    allowed = {"word_count", "word_count_log", "word_bucket", "n_content_lines", "sim_doc"}
    assert changed <= allowed, changed - allowed


# ================================================================================================ ranker
def test_recommendation_rule():
    assert R.rec_from_score(80) == "strong_hire" and R.rec_from_score(79.9) == "interview"
    assert R.rec_from_score(65) == "interview" and R.rec_from_score(45) == "maybe" and R.rec_from_score(10) == "reject"
    # a confident classifier may only move to the neighbouring class near the threshold
    assert R.decide_recommendation(78.0, {"strong_hire": 0.9, "interview": 0.1})[0] == "strong_hire"
    assert R.decide_recommendation(70.0, {"strong_hire": 0.95, "interview": 0.05})[0] == "interview"
    assert R.decide_recommendation(78.0, {"strong_hire": 0.6, "interview": 0.4}) == ("interview", "score")


def test_trained_default_model_files_and_metrics(tiny_default):
    names = {p.name for p in tiny_default.iterdir()}
    assert {"feature_schema.json", "metrics.json", "model_card.md", "synthetic_features.npz"} <= names
    assert {"score_model.txt", "rec_model.txt"} <= names or {"score_model.pkl", "rec_model.pkl"} <= names
    m = json.loads((tiny_default / "metrics.json").read_text(encoding="utf-8"))
    assert list(m) == ["score_mae", "recommendation_accuracy", "red_flag_precision", "red_flag_recall", "n_train",
                       "n_test", "by_language", "by_quality", "per_code", "feature_importance", "trained_at",
                       "dataset"]
    assert m["n_train"] + m["n_test"] == 50 and m["dataset"] == {"n_cvs": 50, "seed": 42}
    assert set(m["by_language"]) == {"en", "ar", "ckb"}
    assert m["score_mae"] is not None and m["score_mae"] < 30
    schema = json.loads((tiny_default / "feature_schema.json").read_text(encoding="utf-8"))
    assert schema["feature_names"] == F.FEATURE_NAMES and schema["feature_version"] == F.FEATURE_VERSION
    z = np.load(tiny_default / "synthetic_features.npz", allow_pickle=False)
    assert z["X"].shape == (50, len(F.FEATURE_NAMES)) and int(z["is_test"].sum()) == m["n_test"]
    ranker = R.Ranker.load(tiny_default)
    out = ranker.predict_one(dict(zip(F.FEATURE_NAMES, z["X"][0].tolist())))
    assert 0 <= out["score"] <= 100 and out["recommendation"] in RECOMMENDATIONS
    assert abs(sum(out["proba"].values()) - 1) < 1e-6


def test_ranker_load_rejects_other_feature_version(tmp_path, tiny_default):
    from app.services.local.errors import LocalModelUnavailable
    d = tmp_path / "m"
    shutil.copytree(tiny_default, d)
    s = json.loads((d / "feature_schema.json").read_text(encoding="utf-8"))
    s["feature_version"] = F.FEATURE_VERSION + 99
    (d / "feature_schema.json").write_text(json.dumps(s), encoding="utf-8")
    with pytest.raises(LocalModelUnavailable):
        R.Ranker.load(d)
    with pytest.raises(LocalModelUnavailable):
        R.Ranker.load(tmp_path / "missing")


# ================================================================================================ engine
@pytest.mark.parametrize("cv_lang,ui_lang", [("en", "en"), ("ar", "ar"), ("ckb", "ckb"), ("en", "ckb"),
                                             ("ckb", "en")])
def test_engine_analyze_returns_complete_analysis(local_app, sample_rows, sample_jobs, cv_lang, ui_lang):
    from app.services.local.engine import analyze
    r = _row(sample_rows, cv_lang, "good")
    job = _job_view(sample_jobs[r["job_id"]])
    a, feats = analyze(job, r["cv_text"], ui_lang, TODAY, job["weights"], {"method": "text"})
    assert isinstance(a, CVAnalysis)
    CVAnalysis.model_validate(a.model_dump(mode="json"))
    assert 0 <= a.overall_score <= 100 and a.recommendation in RECOMMENDATIONS
    assert 5 <= a.confidence <= 99
    assert a.detected_cv_language == cv_lang
    assert a.candidate.full_name and a.candidate.email
    assert 1 <= len(a.strengths) <= 5 and 1 <= len(a.weaknesses) <= 5
    assert a.summary
    assert feats["feature_version"] == F.FEATURE_VERSION and F.is_complete(feats)
    assert feats["predicted_score"] == a.overall_score and feats["model_version"] == 1
    for k in ("skills", "experience", "education", "languages", "cv_quality"):
        assert 0 <= getattr(a.sub_scores, k) <= 100
    generated = " ".join([*a.strengths, *a.weaknesses])
    if ui_lang == "en":
        assert re.search(r"[A-Za-z]{3}", generated)
    else:
        assert ARABIC_SCRIPT.search(generated) and ARABIC_SCRIPT.search(a.summary)
    if ui_lang == "ckb":
        assert SORANI_LETTERS.search(generated + " " + a.summary)
    for fl in a.red_flags:
        assert fl.evidence_quote


_REAL_MODELS = ROOT / "models"


@pytest.mark.skipif(not (embeddings.model_files_present(_REAL_MODELS / "cache")
                         and (_REAL_MODELS / "default" / "feature_schema.json").exists()),
                    reason="real embedding model / trained default model not available")
def test_real_model_smoke(app):
    """With the downloaded multilingual model and the shipped default model (read-only, no network)."""
    from app.services.local.engine import analyze
    app.config["MODELS_DIR"] = _REAL_MODELS
    R.clear_cache()
    job = json.loads((ROOT / "samples" / "sample_job.json").read_text(encoding="utf-8"))
    text = ("Sara Ali\nsara.ali@example.com | +964 750 000 1111 | Erbil\nEXPERIENCE\nPython Developer - Example Co\n"
            "Jan 2020 - Present\n- Built REST APIs with Python, Flask and SQL; Git code reviews.\nEDUCATION\n"
            "B.Sc. Computer Science - University of Example\n2015 - 2019\nSKILLS\nPython, Flask, SQL, REST APIs, Git\n"
            "LANGUAGES\nEnglish - fluent, Kurdish - native\n")
    try:
        a, feats = analyze(job, text, "en", date(2026, 12, 1), job["weights"], {"method": "text_layer"})
    finally:
        R.clear_cache()
    assert 0 <= a.overall_score <= 100 and a.recommendation in RECOMMENDATIONS
    assert feats["model_version"] == 1 and a.matched_skills == ["Python", "Flask", "SQL", "REST APIs", "Git"]


def test_engine_language_detection():
    from app.services.local.engine import detect_cv_language
    assert detect_cv_language("Experienced accountant with five years in audit and tax.") == "en"
    assert detect_cv_language("محاسب ذو خبرة خمس سنوات في التدقيق والضرائب") == "ar"
    assert detect_cv_language("ژمێریاری خاوەن ئەزموون لە وردبینی و باج") == "ckb"


def test_engine_without_model_raises_unavailable(app, tmp_path):
    from app.services.local.engine import analyze
    from app.services.local.errors import LocalModelUnavailable
    app.config["MODELS_DIR"] = tmp_path / "empty_models"
    embeddings.set_embedder(HashingEmbedder())
    R.clear_cache()
    try:
        with pytest.raises(LocalModelUnavailable):
            analyze({"title": "Accountant", "required_skills": ["Excel"]}, "Some CV text " * 20, "en", TODAY, None)
    finally:
        embeddings.set_embedder(None)
        R.clear_cache()


def test_real_embedder_unavailable_is_explicit(app, tmp_path):
    """Without the downloaded model the embedder raises LocalModelUnavailable (never a silent fallback)."""
    from app.services.local.errors import LocalModelUnavailable
    app.config["MODELS_DIR"] = tmp_path / "no_models"
    emb = embeddings.Embedder(tmp_path / "no_models" / "cache")
    with pytest.raises(LocalModelUnavailable, match="download-models"):
        emb.encode(["hello"])


def test_ollama_summary_is_optional_and_filtered(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.local import engine, ollama
    r = _row(sample_rows, "en", "good")
    job = _job_view(sample_jobs[r["job_id"]])
    a0, _ = engine.analyze(job, r["cv_text"], "en", TODAY, None)
    monkeypatch.setattr(ollama, "available", lambda url, timeout=1.5: (True, ["tiny"]))
    monkeypatch.setattr(ollama, "generate", lambda *a, **k: json.dumps({"summary": "Solid fit for the role.",
                                                                        "questions": []}))
    settings_store.set_many({"local_use_ollama": True, "local_ollama_model": "tiny"})
    a1, _ = engine.analyze(job, r["cv_text"], "en", TODAY, None)
    assert a1.summary == "Solid fit for the role." and a1.overall_score == a0.overall_score
    monkeypatch.setattr(ollama, "generate", lambda *a, **k: json.dumps({"summary": "She is married.",
                                                                        "questions": []}))
    a2, _ = engine.analyze(job, r["cv_text"], "en", TODAY, None)
    assert a2.summary == a0.summary              # protected attribute mentioned -> discarded


# ================================================================================================ provider / analyzer
def test_local_provider_connection_ok_and_chat_refused(local_app):
    from app.services.ai.base import ProviderError
    from app.services.ai.registry import build_provider
    p = build_provider("local")
    assert p.name == "local" and p.label == "Local model (offline)"
    assert p.supports_vision is False and p.needs_key is False
    ok, msg = p.test_connection()
    assert ok and msg.startswith("Local model v1 ready") and "hashing-test-embedder" in msg
    with pytest.raises(ProviderError):
        p.chat([{"role": "user", "content": "hi"}])


def test_local_provider_connection_failure(app, tmp_path):
    from app.services.ai.local import LocalProvider
    app.config["MODELS_DIR"] = tmp_path / "empty"
    R.clear_cache()
    ok, msg = LocalProvider("", "").test_connection()
    assert ok is False and msg


def test_analyzer_end_to_end_with_local_provider(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services import analyzer
    from app.services.ai import registry
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: pytest.fail("cloud chain used"))
    r = _row(sample_rows, "ckb", "good")
    job = _make_job(_job_view(sample_jobs[r["job_id"]]))
    settings_store.set_many({"active_provider": "local", "language": "ckb"})
    c = _make_candidate(job, r["cv_text"])
    analyzer.analyze_candidate(c.id)
    db.session.refresh(c)
    assert c.provider == "local" and c.model_used == "local-v1"
    assert c.ai_score == round(c.analysis["overall_score"], 1)
    assert c.recommendation in RECOMMENDATIONS and c.cv_language == "ckb" and c.analysis_lang == "ckb"
    assert F.is_complete(c.features) and c.features["model_version"] == 1
    assert c.full_name and SORANI_LETTERS.search(c.analysis["summary"])


# ================================================================================================ versions / trainer
def test_default_version_registered_once(local_app):
    from app.services.local.versions import active_version, ensure_default_version
    ensure_default_version()
    ensure_default_version()
    rows = ModelVersion.query.all()
    assert len(rows) == 1 and rows[0].kind == "default" and rows[0].version == 1 and rows[0].is_active
    assert rows[0].metrics["n_test"] > 0 and active_version().id == rows[0].id
    # python training/train.py rewrote models/default -> the stored metrics follow
    p = Path(local_app.config["MODELS_DIR"]) / "default" / "metrics.json"
    m = json.loads(p.read_text(encoding="utf-8"))
    m.update(trained_at="2030-01-01T00:00:00", n_train=1234)
    p.write_text(json.dumps(m), encoding="utf-8")
    import os
    os.utime(p, (1_900_000_000, 1_900_000_000))
    ensure_default_version()
    assert rows[0].metrics["trained_at"] == "2030-01-01T00:00:00" and rows[0].n_synthetic == 1234


def _feedback_set(job: Job, rows: list[dict], n: int) -> list[Candidate]:
    from app.services.local.feedback import record_feedback
    cands = []
    for i, r in enumerate(rows[:n]):
        c = _analysed(job, r["cv_text"])
        kind = ("shortlist", "reject", "hire", "score_adjust")[i % 4]
        record_feedback(c, kind, {"score": 55} if kind == "score_adjust" else {}, user_id=1)
        cands.append(c)
    return cands


def test_retrain_uses_weighted_feedback_and_activates(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.local import service, trainer
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    _feedback_set(job, [r for r in sample_rows if r["job_id"] == r0["job_id"]] + sample_rows, 6)
    c = Candidate.query.first()
    from app.services.local.feedback import record_feedback
    record_feedback(c, "flag_wrong", {"index": 0, "flag": {"category": "timeline_gap"}}, user_id=1)
    assert Feedback.query.count() == 7

    seen = {}
    real_fit = trainer.fit

    def spy_fit(X, y, r, w, *a, **k):
        seen.update(n=len(X), w=np.asarray(w).copy(), y=np.asarray(y).copy())
        return real_fit(X, y, r, w, *a, max_rounds=300, **k)
    monkeypatch.setattr(trainer, "fit", spy_fit)

    tid = service.start_retrain(1)
    t = service.get_task(tid)
    assert t["status"] == "done" and t["progress"] == 100, t
    syn = trainer.load_synthetic()
    n_syn_train = int((~syn["is_test"].astype(bool)).sum())
    assert seen["n"] == n_syn_train + 6
    assert (seen["w"][:n_syn_train] == 1.0).all() and (seen["w"][n_syn_train:] == 3.0).all()
    fb_labels = seen["y"][n_syn_train:]
    assert fb_labels[1] <= 35 and fb_labels[2] >= 85 and fb_labels[3] == 55     # reject / hire / score_adjust

    mv = ModelVersion.query.filter_by(version=2).one()
    assert mv.kind == "trained" and mv.is_active and mv.n_feedback == 6 and mv.path == "versions/v2"
    assert ModelVersion.query.filter_by(is_active=True).count() == 1
    d = Path(local_app.config["MODELS_DIR"]) / "versions" / "v2"
    assert (d / "feature_schema.json").exists() and (d / "metrics.json").exists() and (d / "model_card.md").exists()
    m = json.loads((d / "metrics.json").read_text(encoding="utf-8"))
    for k in ("score_mae", "recommendation_accuracy", "red_flag_precision", "red_flag_recall", "n_train", "n_test",
              "by_language", "by_quality", "per_code", "feature_importance", "trained_at", "dataset"):
        assert k in m
    assert m["feedback"]["n_used"] == 6
    assert t["result"]["version"] == 2 and t["result"]["n_feedback"] == 6
    used = Feedback.query.filter(Feedback.used_in_version == mv.id).count()
    assert used == 6                                                    # flag_wrong is not a ranker example
    act = Activity.query.filter_by(action="model_retrained").one()
    assert act.params == {"version": 2} and act.user_id == 1
    # the engine now uses the new version (cache reloads on version change)
    from app.services.local.engine import analyze
    _a, feats = analyze(job.to_dict(), r0["cv_text"], "en", TODAY, None)
    assert feats["model_version"] == 2


def test_retrain_only_one_at_a_time(local_app, monkeypatch):
    from app.services.local import trainer
    trainer._running.add(999)
    with pytest.raises(ValueError):
        trainer.start_retrain(1)
    trainer._running.clear()


def test_retrain_without_synthetic_cache_is_unavailable(local_app):
    from app.services.local import service
    from app.services.local.errors import LocalModelUnavailable
    (Path(local_app.config["MODELS_DIR"]) / "default" / "synthetic_features.npz").unlink()
    with pytest.raises(LocalModelUnavailable):
        service.start_retrain(1)
    assert TaskRun.query.count() == 0


def test_activate_and_rollback(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.local import service, trainer
    real_fit = trainer.fit
    monkeypatch.setattr(trainer, "fit", lambda X, y, r, w, *a, **k: real_fit(X, y, r, w, *a, max_rounds=200, **k))
    r0 = _row(sample_rows, "ar")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    _feedback_set(job, sample_rows, 2)
    service.start_retrain(1)
    versions = service.list_versions()
    assert [v["version"] for v in versions] == [2, 1]
    assert set(versions[0]) >= {"id", "version", "kind", "created_at", "n_synthetic", "n_feedback", "is_active",
                                "metrics"}
    assert versions[0]["is_active"] and not versions[1]["is_active"]
    v1 = versions[1]["id"]
    out = service.activate_version(v1)
    assert out["is_active"] and out["version"] == 1
    assert [v["is_active"] for v in service.list_versions()] == [False, True]
    act = Activity.query.filter_by(action="model_activated").one()
    assert act.params == {"version": 1}
    from app.services.local.engine import analyze
    _a, feats = analyze(job.to_dict(), r0["cv_text"], "ar", TODAY, None)
    assert feats["model_version"] == 1
    with pytest.raises(LookupError):
        service.activate_version(9999)


def test_auto_retrain_threshold(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.local import service, trainer
    from app.services.local.feedback import pending_count, record_feedback
    real_fit = trainer.fit
    monkeypatch.setattr(trainer, "fit", lambda X, y, r, w, *a, **k: real_fit(X, y, r, w, *a, max_rounds=200, **k))
    service.set_auto_retrain(True, 3)
    assert settings_store.get("local_auto_retrain") is True and settings_store.get("local_auto_retrain_every") == 3
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    cands = [_analysed(job, r["cv_text"]) for r in sample_rows[:3]]
    record_feedback(cands[0], "shortlist", {}, user_id=1)
    record_feedback(cands[0], "flag_wrong", {"index": 0, "flag": {"category": "timeline_gap"}}, user_id=1)
    record_feedback(cands[1], "reject", {}, user_id=1)
    assert TaskRun.query.count() == 0 and pending_count() == 2      # flag feedback does not count
    record_feedback(cands[2], "hire", {}, user_id=1)
    assert TaskRun.query.filter_by(kind="retrain", status="done").count() == 1
    assert ModelVersion.query.filter_by(version=2, is_active=True).count() == 1
    assert pending_count() == 0
    with pytest.raises(ValueError):
        service.set_auto_retrain(True, 0)
    with pytest.raises(ValueError):
        service.set_auto_retrain("yes", 5)


def test_auto_retrain_off_by_default(local_app, sample_rows, sample_jobs):
    from app.services.local.feedback import record_feedback
    from app.services.local.trainer import maybe_auto_retrain
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    c = _analysed(job, r0["cv_text"])
    for _ in range(3):
        record_feedback(c, "shortlist", {}, user_id=1)
    assert maybe_auto_retrain() is None and TaskRun.query.count() == 0


# ================================================================================================ facade
def test_status_shape(local_app, monkeypatch):
    from app.services.local import ollama, service
    monkeypatch.setattr(service, "model_files_present", lambda *a, **k: True)
    monkeypatch.setattr(ollama, "available", lambda url, timeout=1.5: (False, []))
    s = service.status()
    assert {"available", "reason", "active_version", "feedback", "auto_retrain", "auto_retrain_every",
            "embedding_model", "ollama"} <= set(s)
    assert s["available"] is True and s["reason"] is None
    assert s["active_version"]["version"] == 1 and s["active_version"]["kind"] == "default"
    assert s["active_version"]["metrics"]["score_mae"] is not None
    assert s["feedback"] == {"total": 0, "pending": 0, "by_type": {t: 0 for t in FEEDBACK_TYPES}}
    assert s["auto_retrain"] is False and s["auto_retrain_every"] == 50
    assert s["embedding_model"] == "hashing-test-embedder"
    assert s["ollama"] == {"available": False, "models": []}
    json.dumps(s)


def test_status_reports_missing_embedding_model(local_app, monkeypatch):
    from app.services.local import ollama, service
    monkeypatch.setattr(ollama, "available", lambda url, timeout=1.5: (False, []))
    s = service.status()
    assert s["available"] is False and "download-models" in s["reason"]


def test_export_import_training_jsonl(local_app, sample_rows, sample_jobs):
    from app.services.local import service
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    _feedback_set(job, sample_rows, 2)
    data = service.export_training_jsonl()
    lines = [json.loads(x) for x in data.decode("utf-8").splitlines()]
    assert len(lines) == 2 and lines[0]["type"] == "shortlist" and lines[0]["cv_text"]
    assert F.is_complete(lines[0]["features"]) and lines[0]["job_snapshot"]["title"] == job.title

    good = dict(lines[1])
    payload = "\n".join([json.dumps(good, ensure_ascii=False), json.dumps({"type": "nope"}), "not json",
                         json.dumps({"type": "score_adjust", "target_score": 140, "cv_text": "x",
                                     "job_snapshot": {}}), ""])
    res = service.import_training_jsonl(payload.encode("utf-8"))
    assert res == {"imported": 1, "skipped": 3}
    imported = Feedback.query.filter(Feedback.candidate_id.is_(None)).one()
    assert imported.type == good["type"] and imported.used_in_version is None
    with pytest.raises(ValueError):
        service.import_training_jsonl(b"\xff\xfe\x00bad")
    with pytest.raises(ValueError):
        service.import_training_jsonl(b"\n\n")


def test_export_model_zip(local_app):
    from app.services.local import service
    data, name = service.export_model_zip()
    assert name == "hr-cv-screener-model-v1.zip"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        assert {"feature_schema.json", "metrics.json", "model_card.md"} <= names
        assert "score_model.txt" in names or "score_model.pkl" in names
        assert json.loads(z.read("metrics.json"))["n_test"] > 0


# ================================================================================================ compare
class _FakeCloud:
    name = "openrouter"
    model = "fake/model:free"

    def __init__(self):
        self.calls = 0

    def chat(self, messages, **kw):
        from app.services.ai.base import ChatResult
        self.calls += 1
        s = 30.0 + 15 * self.calls
        a = CVAnalysis(overall_score=s, sub_scores=SubScores(skills=s, experience=s, education=s, languages=s,
                                                             cv_quality=s), recommendation="maybe")
        return ChatResult(text=a.model_dump_json(), model=self.model)


def test_compare_with_mocked_cloud(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.ai import registry
    from app.services.local import service
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    cands = [_analysed(job, r["cv_text"]) for r in sample_rows[:3]]
    before = {c.id: (c.ai_score, json.dumps(c.analysis, sort_keys=True)) for c in cands}
    cloud = _FakeCloud()
    asked = []
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: asked.append(name) or [cloud])
    tid = service.start_compare(job.id, None, 1)
    t = service.get_task(tid)
    assert t["status"] == "done", t
    res = t["result"]
    assert asked == ["openrouter"]                     # active provider is 'local' -> cloud = openrouter
    assert len(res["rows"]) == 3 and res["cloud_model"] == "openrouter/fake/model:free"
    for row in res["rows"]:
        assert {"candidate_id", "name", "local_score", "cloud_score", "diff", "local_rec", "cloud_rec"} <= set(row)
        assert row["diff"] == round(row["local_score"] - row["cloud_score"], 1)
    assert res["mean_abs_diff"] is not None
    assert res["rank_correlation"] is None or -1 <= res["rank_correlation"] <= 1
    for c in cands:
        db.session.refresh(c)
        assert (c.ai_score, json.dumps(c.analysis, sort_keys=True)) == before[c.id]
    with pytest.raises(LookupError):
        service.start_compare(99999, None, 1)


class _BlockedCloud(_FakeCloud):
    model = "blocked/model:free"

    def chat(self, messages, **kw):
        from app.services.ai.base import ProviderError
        raise ProviderError("model blocked/model:free is not available in your region", status=403)


def test_compare_ignores_errors_of_models_a_fallback_replaced(local_app, sample_rows, sample_jobs, monkeypatch):
    from app.services.ai import registry
    from app.services.local import service
    r0 = _row(sample_rows, "en")
    job = _make_job(_job_view(sample_jobs[r0["job_id"]]))
    _analysed(job, r0["cv_text"])
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [_BlockedCloud(), _FakeCloud()])
    res = service.get_task(service.start_compare(job.id, None, 1))["result"]
    row = res["rows"][0]
    assert row["cloud_score"] is not None and "error" not in row and res["n_errors"] == 0
    assert res["cloud_model"] == "openrouter/fake/model:free"
    # when every cloud model fails the row does report why
    monkeypatch.setattr(registry, "provider_chain", lambda name=None: [_BlockedCloud()])
    res = service.get_task(service.start_compare(job.id, None, 1))["result"]
    assert res["rows"][0]["cloud_score"] is None and "not available" in res["rows"][0]["error"]


def test_spearman():
    from app.services.local.compare import spearman
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == -1.0
    assert spearman([1, 2], [1, 2]) is None and spearman([1, 1, 1], [1, 2, 3]) is None


# ================================================================================================ fairness
def test_fairness_report_and_warnings(local_app):
    from app.services.local import service
    acc = _make_job({"title": "Accountant"})
    drv = _make_job({"title": "Driver"})
    for i in range(5):
        _make_candidate(acc, "x", status="done", ai_score=90.0, cv_language="en")
        _make_candidate(drv, "x", status="done", ai_score=50.0, cv_language="ckb")
    _make_candidate(drv, "x", status="done", ai_score=60.0, hr_score=70.0, cv_language="ar")
    _make_candidate(drv, "x", status="failed", ai_score=1.0, cv_language="ar")       # not analysed -> ignored
    rep = service.fairness()
    assert {"by_job_type", "by_cv_language", "warnings"} <= set(rep)
    by_job = {g["label"]: g for g in rep["by_job_type"]}
    assert by_job["Accountant"]["n"] == 5 and by_job["Accountant"]["mean"] == 90.0
    assert by_job["Driver"]["n"] == 6 and by_job["Driver"]["std"] > 0
    by_lang = {g["label"]: g for g in rep["by_cv_language"]}
    assert by_lang["ar"] == {"label": "ar", "n": 1, "mean": 70.0, "std": 0.0}     # HR score wins
    assert any("Accountant" in w for w in rep["warnings"]) and any("'en'" in w for w in rep["warnings"])
    assert not any("'ar'" in w and "CV language" in w for w in rep["warnings"])   # n < 5: no warning
    assert set(rep["model_by_language"]) == {"en", "ar", "ckb"}
    assert rep["reminder"] not in rep["warnings"]                                   # no feedback-trained model yet
    mv = ModelVersion.query.filter_by(is_active=True).one()
    mv.n_feedback = 4
    db.session.commit()
    assert service.fairness()["warnings"][-1] == rep["reminder"]
