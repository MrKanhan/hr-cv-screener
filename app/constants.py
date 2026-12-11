"""Shared constants. Single source of truth for enums used by DB, API, UI and the local model."""
from __future__ import annotations

UI_LANGS = ("en", "ar", "ckb")
RTL_LANGS = ("ar", "ckb")
LANG_LABELS = {"en": "English", "ar": "العربية", "ckb": "کوردی (سۆرانی)"}

# Candidate processing status (pipeline)
ST_QUEUED = "queued"
ST_EXTRACTING = "extracting"
ST_ANALYZING = "analyzing"
ST_DONE = "done"
ST_FAILED = "failed"
CANDIDATE_STATUSES = (ST_QUEUED, ST_EXTRACTING, ST_ANALYZING, ST_DONE, ST_FAILED)

# HR decision status
HR_NEW = "new"
HR_SHORTLISTED = "shortlisted"
HR_REJECTED = "rejected"
HR_HIRED = "hired"
HR_STATUSES = (HR_NEW, HR_SHORTLISTED, HR_REJECTED, HR_HIRED)

RECOMMENDATIONS = ("strong_hire", "interview", "maybe", "reject")
MISTAKE_TYPES = ("spelling", "grammar", "formatting", "missing_info", "contact_info")
RED_FLAG_CATEGORIES = (
    "date_overlap", "timeline_gap", "inflated_title", "skill_without_evidence",
    "unrealistic_claim", "inconsistent_info", "education_doubt",
)
SEVERITIES = ("low", "medium", "high")
SEVERITY_RANK = {"none": 0, "low": 1, "medium": 2, "high": 3}
CV_LANGS = ("en", "ar", "ckb", "mixed")

EDUCATION_LEVELS = ("any", "high_school", "diploma", "bachelor", "master", "phd")
EDUCATION_RANK = {k: i for i, k in enumerate(EDUCATION_LEVELS)}
EMPLOYMENT_TYPES = ("full_time", "part_time", "contract", "internship", "temporary")

SCORE_KEYS = ("skills", "experience", "education", "languages", "cv_quality")
DEFAULT_WEIGHTS = {"skills": 40, "experience": 25, "education": 15, "languages": 10, "cv_quality": 10}

ALLOWED_EXTENSIONS = ("pdf", "jpg", "jpeg", "png", "webp", "tif", "tiff", "docx")

PROVIDER_NAMES = ("openrouter", "openai", "anthropic", "gemini", "deepseek", "groq", "custom", "local")

ROLE_ADMIN = "admin"
ROLE_HR = "hr"

# Feedback types (every HR action becomes a training example for the local model)
FB_SHORTLIST = "shortlist"
FB_REJECT = "reject"
FB_HIRE = "hire"
FB_SCORE_ADJUST = "score_adjust"
FB_FLAG_WRONG = "flag_wrong"
FB_MISTAKE_MISSED = "mistake_missed"
FEEDBACK_TYPES = (FB_SHORTLIST, FB_REJECT, FB_HIRE, FB_SCORE_ADJUST, FB_FLAG_WRONG, FB_MISTAKE_MISSED)

# Settings (key -> default). Stored in the `setting` table; read via services.settings_store
DEFAULT_SETTINGS = {
    "language": "en",
    "theme": "auto",                 # light | dark | auto
    "max_file_mb": 15,
    "ocr_langs": "eng+ara+ckb",
    "ocr_conf_threshold": 60,        # below this mean OCR confidence -> vision fallback (if model supports vision)
    "max_workers": 1,
    "temperature": 0.2,
    "active_provider": "openrouter",
    "active_model": "",              # empty = first available free model
    "free_only": True,               # OpenRouter free mode: block paid models
    "fallback_models": [],           # ordered list of OpenRouter model ids tried when the main one fails
    "local_auto_retrain": False,
    "local_auto_retrain_every": 50,  # new feedback examples
    "local_use_ollama": False,
    "local_ollama_model": "",
    "local_ollama_url": "http://127.0.0.1:11434",
}

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_REFERER = "http://localhost:5000"
OPENROUTER_TITLE = "HR CV Screener"
