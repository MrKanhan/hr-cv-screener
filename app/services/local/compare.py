"""Compare the local model with a cloud model on a job's analysed CVs (Settings -> Local model -> Compare).

Neither result is stored on the candidates: the stored analysis stays untouched. Cloud model = the active provider
when it is not 'local', otherwise 'openrouter'. Per-row errors are recorded in the row, never fatal.
"""
from __future__ import annotations

import logging
from datetime import date

from ...constants import ST_DONE, UI_LANGS
from ...extensions import db
from ...models import Candidate, Job
from .. import settings_store
from . import tasks

log = logging.getLogger(__name__)

MAX_CANDIDATES = 25


def spearman(a: list[float], b: list[float]) -> float | None:
    """Spearman rank correlation with average ranks for ties (None for < 3 pairs or no variance)."""
    n = len(a)
    if n < 3 or n != len(b):
        return None

    def ranks(v):
        order = sorted(range(n), key=lambda i: v[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2.0 + 1
            i = j + 1
        return r

    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    if not va or not vb:
        return None
    return round(cov / (va * vb), 4)


def _candidates(job_id: int, candidate_ids: list[int] | None) -> list[Candidate]:
    q = Candidate.query.filter(Candidate.job_id == job_id, Candidate.status == ST_DONE,
                               Candidate.raw_text.isnot(None))
    if candidate_ids:
        q = q.filter(Candidate.id.in_(list(candidate_ids)))
    rows = [c for c in q.order_by(Candidate.ai_score.desc(), Candidate.id).all() if (c.raw_text or "").strip()]
    return rows[:MAX_CANDIDATES]


def start_compare(job_id: int, candidate_ids: list[int] | None, user_id: int | None) -> int:
    job = db.session.get(Job, job_id)
    if job is None:
        raise LookupError("job not found")
    t = tasks.create("compare", user_id, "queued")
    tasks.launch(t.id, run_compare, job_id, list(candidate_ids or []) or None)
    return t.id


def run_compare(task_id: int, job_id: int, candidate_ids: list[int] | None) -> None:
    from ..ai.registry import provider_chain
    from ..analyzer import build_messages, parse_with_retry
    from ...schemas import weighted_overall
    from .engine import analyze as local_analyze

    job = db.session.get(Job, job_id)
    if job is None:
        raise LookupError("job not found")
    job_dict = job.to_dict()
    weights = job.effective_weights()
    s = settings_store.get_all()
    ui_lang = s.get("language") if s.get("language") in UI_LANGS else "en"
    cloud_name = s.get("active_provider") or "openrouter"
    if cloud_name == "local":
        cloud_name = "openrouter"
    cands = _candidates(job_id, candidate_ids)
    tasks.progress(task_id, 5, f"comparing {len(cands)} CVs (local vs {cloud_name})")
    try:
        chain = provider_chain(cloud_name)
    except Exception as e:
        raise RuntimeError(f"cloud provider '{cloud_name}' is not available: {e}") from None
    if not chain:
        raise RuntimeError(f"cloud provider '{cloud_name}' is not configured")
    today = date.today()
    rows = []
    cloud_model = None
    for k, c in enumerate(cands):
        name = c.full_name or c.original_name
        row = {"candidate_id": c.id, "name": name, "local_score": None, "cloud_score": None, "diff": None,
               "local_rec": None, "cloud_rec": None}
        errors = []
        try:
            a, _f = local_analyze(job_dict, c.raw_text, ui_lang, today, weights, dict(c.ocr_meta or {}))
            row["local_score"] = round(float(a.overall_score), 1)
            row["local_rec"] = a.recommendation
        except Exception as e:
            if type(e).__name__ == "LocalModelUnavailable":
                raise
            errors.append(f"local: {str(e)[:150]}")
        messages = build_messages(job_dict, c.raw_text, ui_lang, today, weights)
        for p in chain:
            try:
                ca = parse_with_retry(lambda m, _p=p: _p.chat(m), messages)
            except Exception as e:
                errors.append(f"{p.name}/{p.model}: {str(e)[:150]}")
                continue
            row["cloud_score"] = weighted_overall(ca.sub_scores, weights)
            row["cloud_rec"] = ca.recommendation
            cloud_model = cloud_model or f"{p.name}/{p.model}"
            break
        if row["local_score"] is not None and row["cloud_score"] is not None:
            row["diff"] = round(row["local_score"] - row["cloud_score"], 1)
        if row["cloud_score"] is not None:       # a fallback model answered: earlier model failures are not errors
            errors = [e for e in errors if e.startswith("local: ")]
        if errors:
            row["error"] = " | ".join(errors)[:400]
        rows.append(row)
        tasks.progress(task_id, 5 + int(90 * (k + 1) / max(1, len(cands))), f"{k + 1}/{len(cands)} CVs compared")
    pairs = [(r["local_score"], r["cloud_score"]) for r in rows if r["diff"] is not None]
    mad = round(sum(abs(a - b) for a, b in pairs) / len(pairs), 2) if pairs else None
    corr = spearman([a for a, _ in pairs], [b for _, b in pairs]) if pairs else None
    result = {"rows": rows, "mean_abs_diff": mad, "rank_correlation": corr,
              "cloud_model": cloud_model or (f"{chain[0].name}/{chain[0].model}" if chain else None),
              "n_errors": sum(1 for r in rows if r.get("error"))}
    tasks.finish(task_id, result, f"{len(pairs)} of {len(rows)} CVs compared")
