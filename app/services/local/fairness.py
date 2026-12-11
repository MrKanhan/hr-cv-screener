"""Fairness report of the local model / screening results (Settings -> Local model).

Score distribution (effective score = HR score if set, else AI score) of the analysed candidates by job type (job
title, case-insensitive) and by detected CV language, the active model's hold-out metrics per CV language, and
warnings when a group with n >= 5 differs from the overall mean by more than 10 points.
"""
from __future__ import annotations

import math
from collections import defaultdict

from ...constants import ST_DONE
from ...models import Candidate, Job
from ...extensions import db

MIN_GROUP = 5
WARN_DIFF = 10.0
HOLDOUT_BIAS_WARN = 3.0
REMINDER = ("Reminder: after retraining, the local model learns from HR's past decisions (shortlist, reject, hire, "
            "score adjustments) and can learn their biases too. Review this report after every retrain and roll "
            "back if a group is scored systematically differently.")


def _stats(values: list[float]) -> tuple[int, float | None, float | None]:
    n = len(values)
    if not n:
        return 0, None, None
    mean = sum(values) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / n) if n > 1 else 0.0
    return n, round(mean, 1), round(std, 1)


def compute_fairness(active_metrics: dict | None = None, active_n_feedback: int = 0) -> dict:
    rows = (db.session.query(Candidate.hr_score, Candidate.ai_score, Candidate.cv_language, Job.title)
            .join(Job, Job.id == Candidate.job_id).filter(Candidate.status == ST_DONE).all())
    scores: list[float] = []
    by_job: dict[str, list[float]] = defaultdict(list)
    job_label: dict[str, str] = {}
    by_lang: dict[str, list[float]] = defaultdict(list)
    for hr, ai, lang, title in rows:
        s = hr if hr is not None else ai
        if s is None:
            continue
        s = float(s)
        scores.append(s)
        key = " ".join((title or "").split()).casefold() or "-"
        job_label.setdefault(key, " ".join((title or "").split()) or "-")
        by_job[key].append(s)
        by_lang[lang or "unknown"].append(s)
    n_all, mean_all, std_all = _stats(scores)

    def groups(d: dict[str, list[float]], labels: dict[str, str] | None = None) -> list[dict]:
        out = []
        for k, vals in d.items():
            n, mean, std = _stats(vals)
            out.append({"label": (labels or {}).get(k, k), "n": n, "mean": mean, "std": std})
        return sorted(out, key=lambda g: (-g["n"], g["label"]))

    by_job_type = groups(by_job, job_label)
    by_cv_language = groups(by_lang)
    warnings: list[str] = []
    if mean_all is not None:
        for kind, items in (("job type", by_job_type), ("CV language", by_cv_language)):
            for g in items:
                if g["n"] >= MIN_GROUP and g["mean"] is not None and abs(g["mean"] - mean_all) > WARN_DIFF:
                    direction = "higher" if g["mean"] > mean_all else "lower"
                    warnings.append(f"{kind} '{g['label']}' (n={g['n']}): mean score {g['mean']:.1f} is "
                                    f"{abs(g['mean'] - mean_all):.1f} points {direction} than the overall mean "
                                    f"{mean_all:.1f}. Check whether this reflects the candidates or a bias.")
    model_by_lang = {}
    for lg, s in ((active_metrics or {}).get("by_language") or {}).items():
        if not isinstance(s, dict):
            continue
        model_by_lang[lg] = {k: s.get(k) for k in ("n", "mae", "mean_error", "accuracy", "mean_sim_cv_jd")}
        me = s.get("mean_error")
        if isinstance(me, (int, float)) and abs(me) > HOLDOUT_BIAS_WARN:
            warnings.append(f"Model hold-out test: CVs in '{lg}' are scored on average {abs(me):.1f} points "
                            f"{'above' if me > 0 else 'below'} their labels.")
    if active_n_feedback > 0:
        warnings.append(REMINDER)
    return {"by_job_type": by_job_type, "by_cv_language": by_cv_language, "warnings": warnings,
            "overall": {"n": n_all, "mean": mean_all, "std": std_all}, "model_by_language": model_by_lang,
            "reminder": REMINDER}
