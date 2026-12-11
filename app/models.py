"""SQLAlchemy models. Portable: only generic types (JSON, Text, Float...) so PostgreSQL works later."""
from __future__ import annotations

from datetime import datetime, timezone

import bcrypt
from flask_login import UserMixin
from sqlalchemy import JSON, Index, UniqueConstraint

from .constants import (
    DEFAULT_WEIGHTS, HR_NEW, ROLE_HR, ST_QUEUED, SEVERITY_RANK,
)
from .extensions import db


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite-friendly, PostgreSQL-compatible)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "user"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(10), nullable=False, default=ROLE_HR)  # admin | hr
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)
    last_login = db.Column(db.DateTime)

    def set_password(self, password: str) -> None:
        self.password_hash = bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("ascii")

    def check_password(self, password: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8")[:72], self.password_hash.encode("ascii"))
        except ValueError:
            return False

    @property
    def is_active(self) -> bool:  # Flask-Login
        return bool(self.active)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class Setting(db.Model):
    """Key/value app settings (value stored as JSON). Access through services.settings_store."""
    __tablename__ = "setting"
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(JSON)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class ProviderConfig(db.Model):
    """Per-provider user configuration. API keys are Fernet-encrypted (services.crypto)."""
    __tablename__ = "provider_config"
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(30), unique=True, nullable=False)
    api_key_enc = db.Column(db.Text)            # encrypted; NEVER returned to the browser
    base_url = db.Column(db.String(300))        # used by `custom` (and optional overrides)
    model = db.Column(db.String(200))           # last chosen model for this provider
    extra = db.Column(JSON, default=dict)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class Job(db.Model):
    __tablename__ = "job"
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    department = db.Column(db.String(150), default="")
    location = db.Column(db.String(150), default="")
    employment_type = db.Column(db.String(20), default="full_time")
    required_years = db.Column(db.Float, default=0)
    required_skills = db.Column(JSON, default=list)   # list[str]
    nice_skills = db.Column(JSON, default=list)       # list[str]
    education_req = db.Column(db.String(20), default="any")  # constants.EDUCATION_LEVELS
    languages_req = db.Column(JSON, default=list)     # list[str], e.g. ["English", "Arabic"]
    description = db.Column(db.Text, default="")
    weights = db.Column(JSON, default=lambda: dict(DEFAULT_WEIGHTS))  # sums to 100
    status = db.Column(db.String(12), default="active", nullable=False)  # active | archived
    created_by = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)

    candidates = db.relationship("Candidate", backref="job", cascade="all, delete-orphan", lazy="dynamic")

    def effective_weights(self) -> dict:
        w = dict(DEFAULT_WEIGHTS)
        w.update({k: v for k, v in (self.weights or {}).items() if k in w})
        return w

    def to_dict(self) -> dict:
        """The job as the AI prompt / local engine sees it (no DB-only fields)."""
        return {
            "id": self.id,
            "title": self.title,
            "department": self.department or "",
            "location": self.location or "",
            "employment_type": self.employment_type or "",
            "required_years": float(self.required_years or 0),
            "required_skills": list(self.required_skills or []),
            "nice_skills": list(self.nice_skills or []),
            "education_req": self.education_req or "any",
            "languages_req": list(self.languages_req or []),
            "description": self.description or "",
            "weights": self.effective_weights(),
        }


class Candidate(db.Model):
    """One uploaded CV and its analysis. `analysis` holds the validated CVAnalysis dict; the other
    analysis columns are denormalized copies used for sorting/filtering the leaderboard."""
    __tablename__ = "candidate"
    __table_args__ = (
        UniqueConstraint("job_id", "file_hash", name="uq_candidate_job_filehash"),
        Index("ix_candidate_job_status", "job_id", "status"),
    )
    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("job.id", ondelete="CASCADE"), nullable=False, index=True)

    # file
    original_name = db.Column(db.String(300), nullable=False)
    stored_name = db.Column(db.String(100), nullable=False)   # random, inside uploads/<job_id>/
    file_hash = db.Column(db.String(64), nullable=False)      # sha256
    file_type = db.Column(db.String(8), nullable=False)       # pdf|jpg|png|webp|tiff|docx (by magic bytes)
    mime = db.Column(db.String(80))
    size_bytes = db.Column(db.Integer, default=0)

    # pipeline
    status = db.Column(db.String(12), nullable=False, default=ST_QUEUED, index=True)
    progress = db.Column(db.Integer, default=0)               # 0-100
    error = db.Column(db.Text)
    attempts = db.Column(db.Integer, default=0)
    raw_text = db.Column(db.Text)
    ocr_meta = db.Column(JSON)                                # ExtractionResult.to_meta() + used_vision
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    analyzed_at = db.Column(db.DateTime)

    # analysis (denormalized)
    analysis = db.Column(JSON)                                # full CVAnalysis dict
    analysis_lang = db.Column(db.String(4))                   # UI language the texts are written in
    provider = db.Column(db.String(30))
    model_used = db.Column(db.String(200))
    features = db.Column(JSON)                                # local-model feature snapshot (for feedback/training)
    full_name = db.Column(db.String(200))
    email = db.Column(db.String(200))
    phone = db.Column(db.String(60))
    location = db.Column(db.String(200))
    current_title = db.Column(db.String(200))
    total_years = db.Column(db.Float)
    cv_language = db.Column(db.String(6))
    ai_score = db.Column(db.Float, index=True)                # 0-100, from the AI/local model
    recommendation = db.Column(db.String(20), index=True)
    confidence = db.Column(db.Float)
    red_flag_count = db.Column(db.Integer, default=0)
    max_severity = db.Column(db.Integer, default=0)           # 0 none,1 low,2 medium,3 high (SEVERITY_RANK)
    missing_required_count = db.Column(db.Integer, default=0)
    mistake_count = db.Column(db.Integer, default=0)

    # HR layer (kept separate from the AI score)
    hr_status = db.Column(db.String(12), nullable=False, default=HR_NEW, index=True)
    hr_score = db.Column(db.Float)
    hr_score_reason = db.Column(db.Text)
    notes = db.Column(db.Text, default="")

    @property
    def effective_score(self) -> float | None:
        """HR score wins when set; the AI score is always kept separately."""
        return self.hr_score if self.hr_score is not None else self.ai_score

    def set_severity_from_flags(self, flags: list[dict]) -> None:
        self.red_flag_count = len(flags)
        self.max_severity = max((SEVERITY_RANK.get(f.get("severity", "low"), 1) for f in flags), default=0)


class Feedback(db.Model):
    """Every HR action = one training example for the local model (see services/local/feedback.py)."""
    __tablename__ = "feedback"
    id = db.Column(db.Integer, primary_key=True)
    candidate_id = db.Column(db.Integer, db.ForeignKey("candidate.id", ondelete="SET NULL"), index=True)
    job_id = db.Column(db.Integer, index=True)
    type = db.Column(db.String(20), nullable=False)           # constants.FEEDBACK_TYPES
    payload = db.Column(JSON, default=dict)                   # e.g. {"score": 70, "reason": "..."} / {"flag": {...}}
    features = db.Column(JSON)                                # snapshot copy of Candidate.features at that time
    job_snapshot = db.Column(JSON)                            # Job.to_dict() at that time (job may later be deleted)
    cv_text = db.Column(db.Text)                              # snapshot so training survives candidate deletion
    target_score = db.Column(db.Float)                        # label 0-100 (None for flag feedback)
    weight = db.Column(db.Float, default=3.0)                 # HR feedback is weighted above synthetic data
    created_by = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=utcnow)
    used_in_version = db.Column(db.Integer)                   # ModelVersion.id that consumed it


class ModelVersion(db.Model):
    """Local ranker versions. The shipped default is version 1 (kind='default')."""
    __tablename__ = "model_version"
    id = db.Column(db.Integer, primary_key=True)
    version = db.Column(db.Integer, nullable=False, unique=True)
    kind = db.Column(db.String(12), default="trained")        # default | trained | imported
    path = db.Column(db.String(400), nullable=False)          # directory (relative to MODELS_DIR)
    metrics = db.Column(JSON)
    n_synthetic = db.Column(db.Integer, default=0)
    n_feedback = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=False, nullable=False)
    notes = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, default=utcnow)


class TaskRun(db.Model):
    """Background task with progress (kind: retrain | compare)."""
    __tablename__ = "task_run"
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(12), default="running")      # running | done | failed
    progress = db.Column(db.Integer, default=0)
    message = db.Column(db.String(300), default="")
    result = db.Column(JSON)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, default=utcnow)
    finished_at = db.Column(db.DateTime)


class Activity(db.Model):
    """Recent-activity feed. UI renders i18n key `activity.<action>` with `params`."""
    __tablename__ = "activity"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="SET NULL"))
    action = db.Column(db.String(40), nullable=False)         # job_created, cv_uploaded, cv_done, shortlisted, ...
    entity_type = db.Column(db.String(20))
    entity_id = db.Column(db.Integer)
    params = db.Column(JSON, default=dict)                    # {"name": "...", "job": "...", "score": 72}
    created_at = db.Column(db.DateTime, default=utcnow, index=True)


def log_activity(action: str, entity_type: str | None = None, entity_id: int | None = None,
                 user_id: int | None = None, **params) -> None:
    """Add an Activity row to the current session (caller commits)."""
    db.session.add(Activity(action=action, entity_type=entity_type, entity_id=entity_id,
                            user_id=user_id, params=params))
