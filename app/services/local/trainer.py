"""Learning from HR: retrain the local ranker on the cached synthetic features + HR feedback.

* Score-type feedback (shortlist / reject / hire / score_adjust) becomes training examples with the Feedback weight
  (3.0 by default, synthetic rows weigh 1.0). Only the LATEST score-type decision per candidate is used.
  Labels: score_adjust -> the HR score; a decision moves the model's score at that time (snapshot
  "predicted_score") into the band the decision implies: hire -> at least 85, shortlist -> at least 72,
  reject -> at most 35 (without a snapshot score: the fixed target stored by feedback.py).
* flag_wrong / mistake_missed are rule-checker feedback: stored, counted and exported, never used by the ranker.
* Features: the stored snapshot when it has the current FEATURE_VERSION, otherwise recomputed from the snapshot's
  cv_text + job_snapshot (today = the feedback date).
* Evaluation: the same synthetic hold-out split as the default model, plus a feedback hold-out (every 5th example)
  when there are >= 20 feedback examples; the saved model is then refitted on all feedback.
* Saves models/versions/v<N>/, creates ModelVersion(kind='trained'), activates it, marks the used Feedback rows.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timezone

import numpy as np

from ...constants import FB_FLAG_WRONG, FB_HIRE, FB_MISTAKE_MISSED, FB_REJECT, FB_SCORE_ADJUST, FB_SHORTLIST
from ...extensions import db
from ...models import Candidate, Feedback, ModelVersion, TaskRun, log_activity, utcnow
from .. import settings_store
from . import tasks
from .errors import LocalModelUnavailable
from .features import FEATURE_NAMES, FEATURE_VERSION, compute, is_complete, to_vector
from .ranker import CARD_FILE, METRICS_FILE, REC_ORDER, evaluate, fit, rec_from_score
from .versions import VERSIONS_DIRNAME, default_dir, next_version_number, read_metrics

log = logging.getLogger(__name__)

CACHE_FILE = "synthetic_features.npz"
SCORE_TYPES = (FB_SHORTLIST, FB_REJECT, FB_HIRE, FB_SCORE_ADJUST)
RULE_TYPES = (FB_FLAG_WRONG, FB_MISTAKE_MISSED)
DECISION_BANDS = {FB_HIRE: ("min", 85.0), FB_SHORTLIST: ("min", 72.0), FB_REJECT: ("max", 35.0)}
FEEDBACK_HOLDOUT_MIN = 20

_lock = threading.Lock()
_running: set[int] = set()


# ------------------------------------------------------------------------------------------------ data
def load_synthetic() -> dict:
    """Arrays of models/default/synthetic_features.npz (X, y_score, y_rec, weights, lang, quality, is_test...)."""
    path = default_dir() / CACHE_FILE
    if not path.exists():
        raise LocalModelUnavailable(f"the synthetic feature cache {path} is missing - run `python training/train.py`.")
    z = np.load(path, allow_pickle=False)
    if int(z["feature_version"]) != FEATURE_VERSION or list(z["feature_names"]) != FEATURE_NAMES:
        raise LocalModelUnavailable("the synthetic feature cache was built with another feature version - run "
                                    "`python training/train.py` to rebuild it.")
    return {k: z[k] for k in z.files}


def feedback_label(fb: Feedback, features: dict | None) -> float | None:
    if fb.type == FB_SCORE_ADJUST:
        v = fb.target_score
        if v is None:
            v = (fb.payload or {}).get("score")
    elif fb.type in DECISION_BANDS:
        pred = (features or {}).get("predicted_score") if isinstance(features, dict) else None
        try:
            pred = float(pred) if pred is not None else None
        except (TypeError, ValueError):
            pred = None
        if pred is None:
            v = fb.target_score
        else:
            how, bound = DECISION_BANDS[fb.type]
            v = max(pred, bound) if how == "min" else min(pred, bound)
    else:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(100.0, v))


def feedback_features(fb: Feedback, embedder=None) -> dict | None:
    if is_complete(fb.features):
        return fb.features
    if not (fb.cv_text or "").strip() or not isinstance(fb.job_snapshot, dict):
        return None
    if embedder is None:
        from .embeddings import get_embedder
        embedder = get_embedder()
    today = fb.created_at.date() if fb.created_at else date.today()
    visual = False
    if fb.candidate_id:
        c = db.session.get(Candidate, fb.candidate_id)
        if c is not None and isinstance(c.ocr_meta, dict):
            visual = str(c.ocr_meta.get("method") or "") in ("ocr", "mixed")
    feats = compute(fb.job_snapshot, fb.cv_text, None, embedder, today, visual_order=visual).features
    out = dict(feats)
    out["feature_version"] = FEATURE_VERSION
    if isinstance(fb.features, dict) and fb.features.get("predicted_score") is not None:
        out["predicted_score"] = fb.features["predicted_score"]
    return out


def score_feedback_rows() -> list[Feedback]:
    """All score-type feedback, keeping only the latest decision per candidate (imported rows all count)."""
    rows = Feedback.query.filter(Feedback.type.in_(SCORE_TYPES)).order_by(Feedback.id).all()
    latest: dict[int, Feedback] = {}
    out = []
    for fb in rows:
        if fb.candidate_id is None:
            out.append(fb)
        else:
            latest[fb.candidate_id] = fb
    out.extend(latest.values())
    return sorted(out, key=lambda f: f.id)


# ------------------------------------------------------------------------------------------------ state
def is_running() -> bool:
    """True while a retrain runs in this process. Stale 'running' rows (app restarted) are marked failed."""
    if _running:
        return True
    stale = TaskRun.query.filter_by(kind="retrain", status="running").all()
    if stale:
        for t in stale:
            t.status, t.message, t.finished_at = "failed", "interrupted (the app was restarted)", utcnow()
        db.session.commit()
    return False


def running_task_id() -> int | None:
    return next(iter(_running), None)


def start_retrain(user_id: int | None) -> int:
    """Create a TaskRun(kind='retrain') and train in the background. ValueError when one is already running."""
    with _lock:
        if is_running():
            raise ValueError("a retrain is already running - wait until it finishes")
        load_synthetic()                      # fail fast (LocalModelUnavailable -> 503) before creating a task
        t = tasks.create("retrain", user_id, "queued")
        _running.add(t.id)
    tasks.launch(t.id, run_retrain, user_id, on_exit=lambda: _running.discard(t.id))
    return t.id


def maybe_auto_retrain() -> int | None:
    """Start a retrain when auto-retrain is on and enough new score-type feedback has arrived."""
    try:
        if not settings_store.get("local_auto_retrain"):
            return None
        every = int(settings_store.get("local_auto_retrain_every") or 50)
        from .feedback import pending_count
        if pending_count() < max(1, every) or is_running():
            return None
        return start_retrain(None)
    except (ValueError, LocalModelUnavailable) as e:
        log.info("auto-retrain not started: %s", e)
        return None


# ------------------------------------------------------------------------------------------------ metrics
def _lang_metrics(ev: dict, X_all: np.ndarray, lang_all: np.ndarray) -> dict:
    sim = FEATURE_NAMES.index("sim_cv_jd_mean")
    out = {}
    for lg, s in (ev.get("lang") or {}).items():
        s = dict(s)
        m = lang_all == lg
        s["mean_sim_cv_jd"] = round(float(X_all[m, sim].mean()), 4) if m.any() else None
        out[lg] = s
    return out


def _model_card(version: int, metrics: dict, n_syn: int, n_fb: int) -> str:
    fb = metrics.get("feedback") or {}
    lines = [
        f"# Local model – version v{version} (retrained)",
        "",
        f"Retrained on {n_syn} synthetic training CVs (cached features of the default model) and {n_fb} HR feedback "
        "examples (sample weight 3 by default). Labels of HR decisions: hire ≥ 85, shortlist ≥ 72, reject ≤ 35 "
        "(starting from the model's score at decision time); score adjustments use the HR score.",
        "",
        "| Metric (synthetic hold-out) | Value |", "|---|---|",
        f"| Score MAE | {metrics.get('score_mae')} |",
        f"| Recommendation accuracy | {metrics.get('recommendation_accuracy')} |",
        f"| Feedback hold-out MAE / accuracy | {fb.get('holdout_mae', '–')} / {fb.get('holdout_accuracy', '–')} "
        f"(n = {fb.get('n_holdout', 0)}) |",
        "",
        "## By CV language", "", "| Language | n | MAE | Mean error | Accuracy |", "|---|---|---|---|---|",
    ]
    for lg, s in (metrics.get("by_language") or {}).items():
        lines.append(f"| {lg} | {s.get('n')} | {s.get('mae')} | {s.get('mean_error')} | {s.get('accuracy')} |")
    lines += [
        "",
        "## Limitations",
        "This version learns from HR's past decisions and may learn their biases. Compare the fairness report "
        "with the previous version and roll back if a group is scored systematically differently. The synthetic "
        "part of the data has the limitations described in the default model card (synthetic CVs, weaker Sorani "
        "embedding coverage, Sorani OCR without a dedicated Tesseract model).",
        "",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ retrain
def run_retrain(task_id: int, user_id: int | None) -> None:
    """Synchronous body of a retrain (called in the task thread, or directly by tests)."""
    from .embeddings import models_dir

    tasks.progress(task_id, 10, "loading the synthetic feature cache")
    syn = load_synthetic()
    X_syn = syn["X"].astype(np.float64)
    is_test = syn["is_test"].astype(bool)
    y_syn = syn["y_score"].astype(np.float64)
    r_syn = syn["y_rec"].astype(np.int64)
    w_syn = syn["weights"].astype(np.float64) if "weights" in syn else np.ones(len(X_syn))
    lang = syn["lang"]
    quality = syn["quality"]

    fbs = score_feedback_rows()
    tasks.progress(task_id, 30, f"preparing {len(fbs)} HR feedback examples")
    fb_rows: list[tuple[Feedback, list[float], float, float]] = []
    skipped = 0
    for fb in fbs:
        feats = feedback_features(fb)
        label = feedback_label(fb, feats if feats is not None else fb.features)
        if feats is None or label is None:
            skipped += 1
            continue
        fb_rows.append((fb, to_vector(feats), label, float(fb.weight or 3.0)))

    tasks.progress(task_id, 60, f"training on {int((~is_test).sum())} synthetic + {len(fb_rows)} feedback examples")
    hold = [i for i in range(len(fb_rows)) if len(fb_rows) >= FEEDBACK_HOLDOUT_MIN and i % 5 == 4]
    train_fb = [i for i in range(len(fb_rows)) if i not in set(hold)]

    def stack(fb_idx: list[int]):
        Xf = np.array([fb_rows[i][1] for i in fb_idx], dtype=np.float64).reshape(-1, len(FEATURE_NAMES))
        yf = np.array([fb_rows[i][2] for i in fb_idx], dtype=np.float64)
        rf = np.array([REC_ORDER.index(rec_from_score(v)) for v in yf], dtype=np.int64)
        wf = np.array([fb_rows[i][3] for i in fb_idx], dtype=np.float64)
        tr = ~is_test
        return (np.vstack([X_syn[tr], Xf]), np.concatenate([y_syn[tr], yf]), np.concatenate([r_syn[tr], rf]),
                np.concatenate([w_syn[tr], wf]))

    X, y, r, w = stack(train_fb)
    ranker = fit(X, y, r, w)

    tasks.progress(task_id, 85, "evaluating on the synthetic hold-out set")
    ev = evaluate(ranker, X_syn[is_test], y_syn[is_test], r_syn[is_test],
                  {"lang": lang[is_test], "quality": quality[is_test]})
    fb_metrics = {"n_used": len(fb_rows), "n_skipped": skipped, "n_holdout": len(hold),
                  "by_type": {t: sum(1 for row in fb_rows if row[0].type == t) for t in SCORE_TYPES}}
    if hold:
        Xh = np.array([fb_rows[i][1] for i in hold], dtype=np.float64)
        yh = np.array([fb_rows[i][2] for i in hold], dtype=np.float64)
        rh = np.array([REC_ORDER.index(rec_from_score(v)) for v in yh], dtype=np.int64)
        evh = evaluate(ranker, Xh, yh, rh)
        fb_metrics["holdout_mae"] = evh["score_mae"]
        fb_metrics["holdout_accuracy"] = evh["recommendation_accuracy"]
        X, y, r, w = stack(list(range(len(fb_rows))))       # final model: all feedback
        ranker = fit(X, y, r, w)

    base_metrics = read_metrics(default_dir()) or {}
    n_syn_train = int((~is_test).sum())
    metrics = {
        "score_mae": ev["score_mae"],
        "recommendation_accuracy": ev["recommendation_accuracy"],
        "red_flag_precision": base_metrics.get("red_flag_precision"),   # rule checker: unchanged by retraining
        "red_flag_recall": base_metrics.get("red_flag_recall"),
        "n_train": n_syn_train + len(fb_rows),
        "n_test": int(is_test.sum()),
        "by_language": _lang_metrics(ev, X_syn, lang),
        "by_quality": dict(ev.get("quality") or {}),
        "per_code": base_metrics.get("per_code") or {},
        "feature_importance": ranker.feature_importance(top=40),
        "trained_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
        "dataset": {"n_cvs": int(len(X_syn)), "seed": (base_metrics.get("dataset") or {}).get("seed", 42)},
        "feedback": fb_metrics,
    }

    tasks.progress(task_id, 95, "saving the new version")
    number = next_version_number()
    rel = f"{VERSIONS_DIRNAME}/v{number}"
    out_dir = models_dir() / VERSIONS_DIRNAME / f"v{number}"
    ranker.save(out_dir, {"base": "default", "n_feedback": len(fb_rows), "n_synthetic": n_syn_train})
    (out_dir / METRICS_FILE).write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / CARD_FILE).write_text(_model_card(number, metrics, n_syn_train, len(fb_rows)), encoding="utf-8")

    ModelVersion.query.filter_by(is_active=True).update({"is_active": False})
    mv = ModelVersion(version=number, kind="trained", path=rel, metrics=metrics, n_synthetic=n_syn_train,
                      n_feedback=len(fb_rows), is_active=True,
                      notes=f"retrained with {len(fb_rows)} HR feedback examples")
    db.session.add(mv)
    db.session.flush()
    for fb, *_ in fb_rows:
        fb.used_in_version = mv.id
    log_activity("model_retrained", "model", mv.id, user_id, version=number)
    db.session.commit()
    tasks.finish(task_id, {"version": number, "id": mv.id, "n_feedback": len(fb_rows), "n_synthetic": n_syn_train,
                           "score_mae": metrics["score_mae"],
                           "recommendation_accuracy": metrics["recommendation_accuracy"],
                           "feedback": fb_metrics},
                 f"model v{number} trained and activated")
