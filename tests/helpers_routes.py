"""Small helpers shared by the route/export tests (not a test module)."""
from __future__ import annotations

import io
import secrets

import pymupdf

from app.extensions import db
from app.models import Candidate


def make_pdf(text: str = "Jane Doe - Python developer", pages: int = 1) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} page {i + 1} {secrets.token_hex(4)}")
    data = doc.tobytes()
    doc.close()
    return data


def pdf_upload(name: str = "cv.pdf", text: str = "Jane Doe - Python developer"):
    return {"file": (io.BytesIO(make_pdf(text)), name)}


def template_exists(app, name: str) -> bool:
    try:
        app.jinja_env.get_template(name)
        return True
    except Exception:
        return False


def analysis_dict(**over) -> dict:
    a = {
        "candidate": {"full_name": "X", "email": "", "phone": "", "location": "", "current_title": "Dev",
                      "total_years_experience": 4},
        "detected_cv_language": "en",
        "overall_score": 70,
        "sub_scores": {"skills": 80, "experience": 70, "education": 60, "languages": 50, "cv_quality": 90},
        "matched_skills": ["Python", "Flask"],
        "missing_required_skills": ["SQL"],
        "strengths": ["Strong Python"],
        "weaknesses": ["No SQL"],
        "mistakes": [{"type": "spelling", "detail": "typo", "location_in_cv": "summary"}],
        "red_flags": [{"category": "date_overlap", "detail": "overlap", "evidence_quote": "2019-2021 / 2020-2022",
                       "severity": "medium", "suggested_interview_question": "Explain?"}],
        "summary": "Good.",
        "recommendation": "interview",
        "confidence": 70,
    }
    a.update(over)
    return a


def mk_candidate(job, name="Cand", ai=70.0, hr=None, status="done", rec="interview", matched=None,
                 missing=None, severity=0, hr_status="new", email=None, file_hash=None, stored_name=None,
                 analysis=True, **kw) -> Candidate:
    matched = ["Python", "Flask"] if matched is None else matched
    missing = ["SQL"] if missing is None else missing
    c = Candidate(
        job_id=job.id, original_name=f"{name}.pdf", stored_name=stored_name or f"{secrets.token_hex(8)}.pdf",
        file_hash=file_hash or secrets.token_hex(16), file_type="pdf", mime="application/pdf", size_bytes=10,
        status=status, full_name=name, email=email or f"{name.lower().replace(' ', '')}@example.com",
        ai_score=ai if status == "done" else None, hr_score=hr, recommendation=rec if status == "done" else None,
        hr_status=hr_status, max_severity=severity, red_flag_count=1 if severity else 0,
        missing_required_count=len(missing), mistake_count=1, total_years=4, current_title="Dev",
        cv_language="en", confidence=70,
        analysis=analysis_dict(matched_skills=matched, missing_required_skills=missing) if analysis and status == "done" else None,
        **kw)
    db.session.add(c)
    db.session.commit()
    return c
