"""Pydantic schema of the analysis result. Used by BOTH the cloud AI path (validated LLM JSON)
and the local model path, so the UI never needs to know which engine produced a result."""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .constants import DEFAULT_WEIGHTS, SCORE_KEYS


def _num(v: Any, default: float = 0.0) -> float:
    if v is None or v == "":
        return default
    try:
        return float(str(v).replace("%", "").strip())
    except (TypeError, ValueError):
        return default


def _clip(v: Any) -> float:
    return max(0.0, min(100.0, _num(v)))


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class CandidateInfo(_Base):
    full_name: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""
    current_title: str = ""
    total_years_experience: float = 0.0

    @field_validator("full_name", "email", "phone", "location", "current_title", mode="before")
    @classmethod
    def _none_to_empty(cls, v):
        return "" if v is None else str(v)

    @field_validator("total_years_experience", mode="before")
    @classmethod
    def _years(cls, v):
        return max(0.0, min(80.0, _num(v)))


class SubScores(_Base):
    skills: float = 0.0
    experience: float = 0.0
    education: float = 0.0
    languages: float = 0.0
    cv_quality: float = 0.0

    @field_validator("*", mode="before")
    @classmethod
    def _c(cls, v):
        return _clip(v)


class Mistake(_Base):
    type: Literal["spelling", "grammar", "formatting", "missing_info", "contact_info"] = "formatting"
    detail: str = ""
    location_in_cv: str = ""

    @field_validator("type", mode="before")
    @classmethod
    def _t(cls, v):
        v = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
        return v if v in ("spelling", "grammar", "formatting", "missing_info", "contact_info") else "formatting"

    @field_validator("detail", "location_in_cv", mode="before")
    @classmethod
    def _s(cls, v):
        return "" if v is None else str(v)


class RedFlag(_Base):
    """A 'possible inconsistency to verify' - never an accusation. evidence_quote is mandatory."""
    category: Literal[
        "date_overlap", "timeline_gap", "inflated_title", "skill_without_evidence",
        "unrealistic_claim", "inconsistent_info", "education_doubt",
    ] = "inconsistent_info"
    detail: str = ""
    evidence_quote: str = ""
    severity: Literal["low", "medium", "high"] = "low"
    suggested_interview_question: str = ""

    @field_validator("category", mode="before")
    @classmethod
    def _cat(cls, v):
        v = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
        ok = ("date_overlap", "timeline_gap", "inflated_title", "skill_without_evidence",
              "unrealistic_claim", "inconsistent_info", "education_doubt")
        return v if v in ok else "inconsistent_info"

    @field_validator("severity", mode="before")
    @classmethod
    def _sev(cls, v):
        v = str(v or "").strip().lower()
        return v if v in ("low", "medium", "high") else "low"

    @field_validator("detail", "evidence_quote", "suggested_interview_question", mode="before")
    @classmethod
    def _s(cls, v):
        return "" if v is None else str(v)


class CVAnalysis(_Base):
    candidate: CandidateInfo = Field(default_factory=CandidateInfo)
    detected_cv_language: Literal["en", "ar", "ckb", "mixed"] = "en"
    overall_score: float = 0.0
    sub_scores: SubScores = Field(default_factory=SubScores)
    matched_skills: list[str] = Field(default_factory=list)
    missing_required_skills: list[str] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    mistakes: list[Mistake] = Field(default_factory=list)
    red_flags: list[RedFlag] = Field(default_factory=list)
    summary: str = ""
    recommendation: Literal["strong_hire", "interview", "maybe", "reject"] = "maybe"
    confidence: float = 0.0

    @field_validator("overall_score", "confidence", mode="before")
    @classmethod
    def _c(cls, v):
        return _clip(v)

    @field_validator("detected_cv_language", mode="before")
    @classmethod
    def _lang(cls, v):
        v = str(v or "en").strip().lower()
        v = {"ku": "ckb", "kurdish": "ckb", "sorani": "ckb", "arabic": "ar", "english": "en"}.get(v, v)
        return v if v in ("en", "ar", "ckb", "mixed") else "mixed"

    @field_validator("recommendation", mode="before")
    @classmethod
    def _rec(cls, v):
        v = str(v or "").strip().lower().replace(" ", "_").replace("-", "_")
        return v if v in ("strong_hire", "interview", "maybe", "reject") else "maybe"

    @field_validator("matched_skills", "missing_required_skills", "strengths", "weaknesses", mode="before")
    @classmethod
    def _list(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            return [v] if v.strip() else []
        return [str(x) for x in v if x is not None and str(x).strip()]

    @field_validator("summary", mode="before")
    @classmethod
    def _sum(cls, v):
        return "" if v is None else str(v)

    @field_validator("red_flags", mode="after")
    @classmethod
    def _drop_unevidenced(cls, flags: list[RedFlag]) -> list[RedFlag]:
        """Rule from the spec: no evidence quote -> no red flag."""
        return [f for f in flags if f.evidence_quote.strip()]


def weighted_overall(sub: SubScores | dict, weights: dict | None = None) -> float:
    """Weighted mean of the sub-scores using the job's weights (sum normalised to 100)."""
    w = dict(DEFAULT_WEIGHTS)
    if weights:
        w.update({k: _num(v) for k, v in weights.items() if k in w})
    s = sub.model_dump() if isinstance(sub, SubScores) else dict(sub)
    total_w = sum(w[k] for k in SCORE_KEYS) or 1.0
    return round(sum(_clip(s.get(k, 0)) * w[k] for k in SCORE_KEYS) / total_w, 1)


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)


def extract_json_text(raw: str) -> str:
    """Pull the JSON object out of an LLM reply (handles ```json fences and chatter around it)."""
    raw = (raw or "").strip()
    m = _FENCE.search(raw)
    if m:
        raw = m.group(1).strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        raw = raw[start:end + 1]
    return raw


def parse_analysis(raw: str) -> CVAnalysis:
    """Parse + validate. Raises ValueError (invalid JSON) or pydantic.ValidationError."""
    try:
        data = json.loads(extract_json_text(raw))
    except json.JSONDecodeError as e:
        raise ValueError(f"invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ValueError("top-level JSON value must be an object")
    return CVAnalysis.model_validate(data)
