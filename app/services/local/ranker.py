"""Learning-to-rank model of the local provider: a score regressor (0-100) + a recommendation classifier.

Backend: LightGBM (models saved in LightGBM's text format), fallback scikit-learn GradientBoosting (pickled) when
LightGBM is not installed. Both models read the feature vector of features.py (FEATURE_NAMES order).

Recommendation rule (used by the engine and by every evaluation, so the reported accuracy is what users get):
  1. r_score = threshold class of the predicted score (>= 80 strong_hire, >= 65 interview, >= 45 maybe, else reject)
  2. r_clf, p = the classifier's most likely class and its probability
  3. the classifier wins only if it is very confident (p >= CONFIDENT_PROBA), names a NEIGHBOURING class of r_score
     and the score lies within BOUNDARY_MARGIN points of the threshold between the two classes; otherwise r_score.
So the recommendation never contradicts the score by more than one band and only near a band boundary.
"""
from __future__ import annotations

import json
import logging
import math
import pickle
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from ...constants import RECOMMENDATIONS
from .errors import LocalModelUnavailable
from .features import FEATURE_NAMES, FEATURE_VERSION, to_vector

log = logging.getLogger(__name__)

REC_ORDER: tuple[str, ...] = tuple(RECOMMENDATIONS)         # strong_hire, interview, maybe, reject
REC_THRESHOLDS = ((80.0, "strong_hire"), (65.0, "interview"), (45.0, "maybe"))
CONFIDENT_PROBA = 0.85
BOUNDARY_MARGIN = 5.0

SCHEMA_FILE = "feature_schema.json"
METRICS_FILE = "metrics.json"
CARD_FILE = "model_card.md"
LGB_FILES = ("score_model.txt", "rec_model.txt")
SK_FILES = ("score_model.pkl", "rec_model.pkl")

# monotone constraints: more skills / experience / fit never lowers the score, more problems never raise it
MONOTONE = {
    "req_credit_est": 1, "req_matched_ratio": 1, "sub_skills": 1, "sub_experience": 1, "sub_education": 1,
    "sub_languages": 1, "sub_cv_quality": 1, "base_est": 1, "base_minus_penalty": 1, "lang_credit_est": 1,
    "years_relevant_ratio": 1, "penalty_est": -1, "n_red_flags": -1, "red_flag_severity_sum": -1,
}


def rec_from_score(score: float) -> str:
    for thr, rec in REC_THRESHOLDS:
        if score >= thr:
            return rec
    return "reject"


def decide_recommendation(score: float, proba: dict[str, float] | None) -> tuple[str, str]:
    """(recommendation, 'score'|'classifier') following the documented rule (module docstring)."""
    r_score = rec_from_score(score)
    if not proba:
        return r_score, "score"
    r_clf = max(proba, key=lambda k: proba[k])
    p = float(proba[r_clf])
    if r_clf == r_score or p < CONFIDENT_PROBA:
        return r_score, "score"
    i, j = REC_ORDER.index(r_score), REC_ORDER.index(r_clf)
    if abs(i - j) != 1:
        return r_score, "score"
    # threshold between the two neighbouring classes
    better = min(i, j)                     # index of the higher class
    boundary = REC_THRESHOLDS[better][0]
    if abs(score - boundary) <= BOUNDARY_MARGIN:
        return r_clf, "classifier"
    return r_score, "score"


# ------------------------------------------------------------------------------------------------ model
class Ranker:
    """Regressor + classifier pair with the feature schema they were trained with."""

    def __init__(self, reg, clf, backend: str, classes: list[str] | None = None, meta: dict | None = None):
        self.reg = reg
        self.clf = clf
        self.backend = backend
        self.classes = list(classes or REC_ORDER)
        self.meta = dict(meta or {})
        self.path: Path | None = None

    # -- prediction ----------------------------------------------------------------------------------------
    def predict_scores(self, X: np.ndarray) -> np.ndarray:
        X = np.asarray(X, dtype=np.float64)
        y = self.reg.predict(X)
        return np.clip(np.asarray(y, dtype=np.float64), 0.0, 100.0)

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        """(n, 4) probabilities in REC_ORDER order."""
        X = np.asarray(X, dtype=np.float64)
        if self.backend == "lightgbm":
            P = np.asarray(self.clf.predict(X), dtype=np.float64)
            if P.ndim == 1:
                P = P.reshape(len(X), -1)
        else:
            P = np.asarray(self.clf.predict_proba(X), dtype=np.float64)
            cls = [self.classes[int(c)] for c in self.clf.classes_]
            full = np.zeros((len(X), len(REC_ORDER)))
            for k, c in enumerate(cls):
                full[:, REC_ORDER.index(c)] = P[:, k]
            return full
        out = np.zeros((len(X), len(REC_ORDER)))
        for k, c in enumerate(self.classes):
            out[:, REC_ORDER.index(c)] = P[:, k]
        return out

    def predict(self, X: np.ndarray) -> tuple[np.ndarray, list[str], np.ndarray]:
        """(scores, recommendations by the documented rule, probabilities)."""
        scores = self.predict_scores(X)
        P = self.predict_proba(X)
        recs = [decide_recommendation(float(s), dict(zip(REC_ORDER, p)))[0] for s, p in zip(scores, P)]
        return scores, recs, P

    def predict_one(self, features: dict) -> dict:
        X = np.asarray([to_vector(features)], dtype=np.float64)
        score = float(self.predict_scores(X)[0])
        proba = dict(zip(REC_ORDER, (float(x) for x in self.predict_proba(X)[0])))
        rec, rule = decide_recommendation(score, proba)
        return {"score": round(score, 1), "recommendation": rec, "proba": proba, "rule": rule,
                "classifier_rec": max(proba, key=lambda k: proba[k])}

    # -- persistence ---------------------------------------------------------------------------------------
    def save(self, directory: str | Path, extra_schema: dict | None = None) -> None:
        d = Path(directory)
        d.mkdir(parents=True, exist_ok=True)
        if self.backend == "lightgbm":
            self.reg.save_model(str(d / LGB_FILES[0]))
            self.clf.save_model(str(d / LGB_FILES[1]))
        else:
            with open(d / SK_FILES[0], "wb") as fh:
                pickle.dump(self.reg, fh)
            with open(d / SK_FILES[1], "wb") as fh:
                pickle.dump(self.clf, fh)
        from .embeddings import MODEL_NAME
        schema = {
            "feature_version": FEATURE_VERSION,
            "feature_names": list(FEATURE_NAMES),
            "embedding_model": MODEL_NAME,
            "backend": self.backend,
            "rec_classes": self.classes,
            "rec_rule": {"thresholds": [list(t) for t in REC_THRESHOLDS], "confident_proba": CONFIDENT_PROBA,
                         "boundary_margin": BOUNDARY_MARGIN},
            "monotone": MONOTONE,
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
        }
        schema.update(self.meta.get("schema_extra", {}))
        schema.update(extra_schema or {})
        (d / SCHEMA_FILE).write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, directory: str | Path) -> "Ranker":
        d = Path(directory)
        schema_path = d / SCHEMA_FILE
        if not schema_path.exists():
            raise LocalModelUnavailable(f"model files are missing in {d} (no {SCHEMA_FILE}). Run "
                                        "`python training/train.py` or activate another model version.")
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise LocalModelUnavailable(f"cannot read {schema_path}: {e}") from None
        if int(schema.get("feature_version", -1)) != FEATURE_VERSION or \
                list(schema.get("feature_names") or []) != list(FEATURE_NAMES):
            raise LocalModelUnavailable(
                f"the model in {d} was trained with feature version {schema.get('feature_version')}, this app uses "
                f"version {FEATURE_VERSION}. Retrain (Settings - Local model) or run `python training/train.py`.")
        backend = schema.get("backend", "lightgbm")
        if backend == "lightgbm":
            try:
                import lightgbm as lgb
            except ImportError as e:
                raise LocalModelUnavailable(f"LightGBM is required for this model ({e}).") from None
            if not all((d / f).exists() for f in LGB_FILES):
                raise LocalModelUnavailable(f"model files are missing in {d}.")
            reg = lgb.Booster(model_file=str(d / LGB_FILES[0]))
            clf = lgb.Booster(model_file=str(d / LGB_FILES[1]))
        else:
            if not all((d / f).exists() for f in SK_FILES):
                raise LocalModelUnavailable(f"model files are missing in {d}.")
            with open(d / SK_FILES[0], "rb") as fh:
                reg = pickle.load(fh)
            with open(d / SK_FILES[1], "rb") as fh:
                clf = pickle.load(fh)
        r = cls(reg, clf, backend, schema.get("rec_classes") or list(REC_ORDER), {"schema": schema})
        r.path = d
        return r

    # -- introspection -------------------------------------------------------------------------------------
    def feature_importance(self, top: int | None = None) -> dict[str, float]:
        """Normalised gain importance of the score regressor (sums to 1)."""
        if self.backend == "lightgbm":
            imp = np.asarray(self.reg.feature_importance(importance_type="gain"), dtype=np.float64)
        else:
            imp = np.asarray(getattr(self.reg, "feature_importances_", np.zeros(len(FEATURE_NAMES))))
        tot = float(imp.sum()) or 1.0
        pairs = sorted(((FEATURE_NAMES[i], float(v) / tot) for i, v in enumerate(imp) if v > 0),
                       key=lambda t: -t[1])
        if top:
            pairs = pairs[:top]
        return {k: round(v, 4) for k, v in pairs}


# ------------------------------------------------------------------------------------------------ training
def _lgb_params(seed: int, objective: str, **kw) -> dict:
    p = {
        "objective": objective, "learning_rate": 0.03, "num_leaves": 31, "min_data_in_leaf": 20,
        "feature_fraction": 0.8, "bagging_fraction": 0.8, "bagging_freq": 1, "lambda_l2": 1.0,
        "seed": seed, "deterministic": True, "force_row_wise": True, "num_threads": 4, "verbose": -1,
    }
    p.update(kw)
    return p


def fit(X: np.ndarray, y_score: np.ndarray, y_rec: np.ndarray, sample_weight: np.ndarray | None = None,
        seed: int = 42, backend: str | None = None, max_rounds: int = 2000) -> Ranker:
    """Train the regressor + classifier. y_rec holds REC_ORDER indices. An inner 10 % split chooses the number of
    boosting rounds (early stopping), then both models are refitted on all given rows."""
    X = np.asarray(X, dtype=np.float64)
    y_score = np.asarray(y_score, dtype=np.float64)
    y_rec = np.asarray(y_rec, dtype=np.int64)
    w = np.ones(len(X)) if sample_weight is None else np.asarray(sample_weight, dtype=np.float64)
    if backend is None:
        try:
            import lightgbm  # noqa: F401
            backend = "lightgbm"
        except ImportError:
            backend = "sklearn"
    if backend == "lightgbm":
        return _fit_lgb(X, y_score, y_rec, w, seed, max_rounds)
    return _fit_sklearn(X, y_score, y_rec, w, seed)


def _fit_lgb(X, y_score, y_rec, w, seed, max_rounds) -> Ranker:
    import lightgbm as lgb

    n = len(X)
    rng = np.random.RandomState(seed)
    idx = rng.permutation(n)
    n_val = max(1, int(round(n * 0.1))) if n >= 40 else 0
    val, tr = idx[:n_val], idx[n_val:]
    mono = [MONOTONE.get(name, 0) for name in FEATURE_NAMES]
    min_leaf = max(3, min(20, n // 20))
    reg_p = _lgb_params(seed, "regression", monotone_constraints=mono, min_data_in_leaf=min_leaf)
    clf_p = _lgb_params(seed, "multiclass", num_class=len(REC_ORDER), min_data_in_leaf=min_leaf)

    def rounds(params, y) -> int:
        if not n_val:
            return 200
        dtr = lgb.Dataset(X[tr], y[tr], weight=w[tr], free_raw_data=False)
        dva = lgb.Dataset(X[val], y[val], weight=w[val], reference=dtr, free_raw_data=False)
        b = lgb.train(params, dtr, num_boost_round=max_rounds, valid_sets=[dva],
                      callbacks=[lgb.early_stopping(100, verbose=False)])
        return max(50, int(b.best_iteration or max_rounds))

    n_reg = rounds(reg_p, y_score)
    n_clf = rounds(clf_p, y_rec)
    reg = lgb.train(reg_p, lgb.Dataset(X, y_score, weight=w), num_boost_round=n_reg)
    clf = lgb.train(clf_p, lgb.Dataset(X, y_rec, weight=w), num_boost_round=n_clf)
    return Ranker(reg, clf, "lightgbm", list(REC_ORDER),
                  {"schema_extra": {"rounds": {"score": n_reg, "recommendation": n_clf}}})


def _fit_sklearn(X, y_score, y_rec, w, seed) -> Ranker:
    from sklearn.ensemble import GradientBoostingClassifier, GradientBoostingRegressor

    reg = GradientBoostingRegressor(n_estimators=400, max_depth=3, learning_rate=0.05, subsample=0.8,
                                    random_state=seed)
    reg.fit(X, y_score, sample_weight=w)
    clf = GradientBoostingClassifier(n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8,
                                     random_state=seed)
    clf.fit(X, y_rec, sample_weight=w)
    return Ranker(reg, clf, "sklearn", list(REC_ORDER))


# ------------------------------------------------------------------------------------------------ evaluation
def _group_stats(pred: np.ndarray, true: np.ndarray, rec_pred: list[str] | None, rec_true: np.ndarray | None,
                 mask: np.ndarray) -> dict:
    n = int(mask.sum())
    if not n:
        return {"n": 0}
    err = pred[mask] - true[mask]
    out = {"n": n, "mae": round(float(np.abs(err).mean()), 3), "mean_error": round(float(err.mean()), 3),
           "mean_pred": round(float(pred[mask].mean()), 2), "mean_true": round(float(true[mask].mean()), 2)}
    if rec_pred is not None and rec_true is not None:
        rp = np.asarray([REC_ORDER.index(r) for r in rec_pred])
        out["accuracy"] = round(float((rp[mask] == rec_true[mask]).mean()), 4)
    return out


def evaluate(ranker: Ranker, X: np.ndarray, y_score: np.ndarray, y_rec: np.ndarray,
             groups: dict[str, np.ndarray] | None = None) -> dict:
    """{"score_mae", "recommendation_accuracy", "n", "mean_error", "<group>": {value: stats}} on the given rows.
    Accuracy uses the served recommendation rule."""
    y_score = np.asarray(y_score, dtype=np.float64)
    y_rec = np.asarray(y_rec, dtype=np.int64)
    if len(X) == 0:
        return {"n": 0, "score_mae": None, "recommendation_accuracy": None}
    pred, recs, _ = ranker.predict(X)
    allm = np.ones(len(X), dtype=bool)
    base = _group_stats(pred, y_score, recs, y_rec, allm)
    out = {"n": base["n"], "score_mae": base["mae"], "recommendation_accuracy": base["accuracy"],
           "mean_error": base["mean_error"]}
    for gname, gvals in (groups or {}).items():
        gvals = np.asarray(gvals)
        out[gname] = {str(v): _group_stats(pred, y_score, recs, y_rec, gvals == v) for v in sorted(set(gvals.tolist()))}
    out["_pred"] = pred
    out["_recs"] = recs
    return out


def finite(x, default=None):
    try:
        f = float(x)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


# ------------------------------------------------------------------------------------------------ cache
_cache: dict[str, tuple[float, Ranker]] = {}
_cache_lock = threading.Lock()


def load_cached(directory: str | Path) -> Ranker:
    """Load a model directory once; reloaded when its schema file changes (retrain into the same dir)."""
    d = Path(directory).resolve()
    key = str(d)
    try:
        mtime = (d / SCHEMA_FILE).stat().st_mtime
    except OSError:
        mtime = -1.0
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == mtime:
            return hit[1]
    r = Ranker.load(d)
    with _cache_lock:
        _cache[key] = (mtime, r)
    return r


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
