"""Data types shared by the local model's modules (checker, features, engine, dataset generator, trainer).

ISSUE_CODES is the single vocabulary for "problems" in a CV. The dataset generator labels injected problems with
these codes; the rule-based checker emits Findings with the same codes; train.py scores red-flag detection by
comparing the two sets. Do not rename codes without updating all three.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

# code -> (kind, schema category). kind: "mistake" | "red_flag"
ISSUE_CODES: dict[str, tuple[str, str]] = {
    # --- mistakes (schema Mistake.type) ---
    "spelling": ("mistake", "spelling"),
    "grammar": ("mistake", "grammar"),
    "formatting": ("mistake", "formatting"),
    "missing_section": ("mistake", "missing_info"),
    "missing_contact": ("mistake", "contact_info"),
    "email_invalid": ("mistake", "contact_info"),
    "phone_invalid": ("mistake", "contact_info"),
    # --- red flags (schema RedFlag.category) = "possible inconsistencies to verify" ---
    "date_overlap": ("red_flag", "date_overlap"),
    "timeline_gap": ("red_flag", "timeline_gap"),
    "experience_mismatch": ("red_flag", "unrealistic_claim"),     # claimed years != sum of dated roles
    "seniority_mismatch": ("red_flag", "inflated_title"),         # senior title for a short career
    "inflated_title": ("red_flag", "inflated_title"),
    "skill_without_evidence": ("red_flag", "skill_without_evidence"),
    "degree_dates_impossible": ("red_flag", "education_doubt"),
    "contact_inconsistent": ("red_flag", "inconsistent_info"),
    "unrealistic_claim": ("red_flag", "unrealistic_claim"),
}
RED_FLAG_CODES = tuple(c for c, (k, _) in ISSUE_CODES.items() if k == "red_flag")
MISTAKE_CODES = tuple(c for c, (k, _) in ISSUE_CODES.items() if k == "mistake")


@dataclass
class Finding:
    """One language-neutral problem found by the rule-based checker. Rendered into text by messages.render()."""
    code: str                                   # key of ISSUE_CODES
    severity: Literal["low", "medium", "high"] = "low"
    params: dict = field(default_factory=dict)  # values interpolated into the message templates
    evidence_quote: str = ""                    # exact CV text this is based on (mandatory for red flags)
    location: str = ""                          # e.g. "Experience section", "line 14"

    @property
    def kind(self) -> str:
        return ISSUE_CODES[self.code][0]

    @property
    def category(self) -> str:
        return ISSUE_CODES[self.code][1]


@dataclass
class DateRange:
    start: date
    end: date | None          # None = still ongoing ("present"); checker substitutes `today`
    line: str                 # source line (used as evidence quote)
    kind: Literal["work", "education", "other"] = "other"
    title_hint: str = ""      # nearby job title / degree text if detected


@dataclass
class CheckerReport:
    findings: list[Finding] = field(default_factory=list)
    work_ranges: list[DateRange] = field(default_factory=list)
    education_ranges: list[DateRange] = field(default_factory=list)
    computed_years: float = 0.0               # union of work ranges (overlaps counted once)
    claimed_years: float | None = None        # "8 years of experience" claimed in the text, if any
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    sections: dict[str, bool] = field(default_factory=dict)  # experience/education/skills/contact/summary
    word_count: int = 0
    script_ratio: dict = field(default_factory=dict)         # {"latin":0.9,"arabic":0.1}  (informational only)

    def by_kind(self, kind: str) -> list[Finding]:
        return [f for f in self.findings if f.kind == kind]
