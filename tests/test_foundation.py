"""Foundation: models, settings store, analysis schema validation."""
from __future__ import annotations

import pytest

from app.extensions import db
from app.models import Candidate, User
from app.schemas import CVAnalysis, parse_analysis, weighted_overall


def test_admin_seeded(app):
    admin = User.query.filter_by(username="admin").one()
    assert admin.is_admin and admin.check_password("test-admin-pass")
    assert not admin.check_password("wrong")


def test_settings_store_defaults_and_unknown_keys(app):
    from app.services import settings_store as s
    assert s.get("language") == "en"
    s.set_many({"language": "ckb", "not_a_setting": 1})
    assert s.get("language") == "ckb"
    assert "not_a_setting" not in s.get_all()


def test_unique_file_hash_per_job(app, sample_job):
    def cand():
        return Candidate(job_id=sample_job.id, original_name="a.pdf", stored_name="x.pdf",
                         file_hash="ab" * 32, file_type="pdf")
    db.session.add(cand())
    db.session.commit()
    db.session.add(cand())
    with pytest.raises(Exception):
        db.session.commit()
    db.session.rollback()


def test_parse_analysis_lenient_and_drops_unevidenced_flags():
    raw = """Here you go:
```json
{"overall_score": "72%", "recommendation": "Strong Hire", "candidate": {"full_name": null},
 "detected_cv_language": "Kurdish",
 "red_flags": [{"category": "date_overlap", "detail": "x", "evidence_quote": ""},
               {"category": "Timeline Gap", "detail": "y", "evidence_quote": "2019 - 2020", "severity": "HIGH"}]}
```"""
    a = parse_analysis(raw)
    assert a.overall_score == 72.0
    assert a.recommendation == "strong_hire"
    assert a.detected_cv_language == "ckb"
    assert a.candidate.full_name == ""
    assert len(a.red_flags) == 1 and a.red_flags[0].category == "timeline_gap"
    assert a.red_flags[0].severity == "high"


def test_parse_analysis_invalid_json():
    with pytest.raises(ValueError):
        parse_analysis("not json at all")


def test_unicode_round_trip(app, sample_job):
    text = "ئەزموونی کار: بەڕێوەبەری پرۆژە لە هەولێر — خبرة في إدارة المشاريع"
    c = Candidate(job_id=sample_job.id, original_name="کوردی.pdf", stored_name="y.pdf",
                  file_hash="cd" * 32, file_type="pdf", raw_text=text)
    db.session.add(c)
    db.session.commit()
    db.session.expire_all()
    assert db.session.get(Candidate, c.id).raw_text == text


def test_weighted_overall_respects_weights():
    sub = {"skills": 100, "experience": 0, "education": 0, "languages": 0, "cv_quality": 0}
    assert weighted_overall(sub, {"skills": 40, "experience": 25, "education": 15, "languages": 10,
                                  "cv_quality": 10}) == 40.0
    assert CVAnalysis().recommendation == "maybe"


def test_env_normaliser_strips_bom_and_keeps_non_empty_duplicate():
    from app.config import _normalise_env_text
    text = "\ufeffOPENROUTER_API_KEY=abc123\r\nSECRET_KEY=s\r\n# comment\r\nFERNET_KEY=f\r\nOPENROUTER_API_KEY=\r\n"
    out = _normalise_env_text(text)
    assert "\ufeff" not in out
    assert out.count("OPENROUTER_API_KEY=") == 1 and "OPENROUTER_API_KEY=abc123" in out
    assert "# comment" in out and "SECRET_KEY=s" in out and "FERNET_KEY=f" in out
    # a later non-empty value replaces an earlier empty one
    out2 = _normalise_env_text("A=\nB=1\nA=x\n")
    assert out2.count("A=") == 1 and "A=x" in out2


def test_env_file_location_can_be_overridden(tmp_path):
    """Containers keep the generated secrets on a volume via ENV_FILE (run in a subprocess: config reads it at import)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    target = tmp_path / "vol" / ".env"
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "FERNET_KEY", "OPENROUTER_API_KEY")}
    env["ENV_FILE"] = str(target)
    code = "from app.config import ensure_env_file, ENV_PATH; ensure_env_file(); print(ENV_PATH)"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, env=env,
                         capture_output=True, text=True, check=True).stdout.strip()
    assert Path(out) == target
    text = target.read_text(encoding="utf-8")
    assert "SECRET_KEY=" in text and "FERNET_KEY=" in text
