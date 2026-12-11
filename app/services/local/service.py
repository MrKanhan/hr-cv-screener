"""Facade used by routes/local_model.py (shapes = docs/API.md -> Local model).

Errors: LocalModelUnavailable -> 503, LookupError -> 404, ValueError -> 400 (mapped by the route module).
"""
from __future__ import annotations

import importlib.util
import io
import json
import logging
import zipfile
from datetime import datetime

from ...constants import FEEDBACK_TYPES
from ...extensions import db
from ...models import Feedback, ModelVersion, log_activity
from .. import settings_store
from . import tasks
from .embeddings import MODEL_NAME, cache_dir, embedder_name, model_files_present, unavailable_reason
from .errors import LocalModelUnavailable
from .features import FEATURE_VERSION
from .ranker import CARD_FILE, METRICS_FILE, SCHEMA_FILE
from .trainer import RULE_TYPES, SCORE_TYPES, maybe_auto_retrain, running_task_id, start_retrain  # noqa: F401
from .versions import (active_version, default_dir, ensure_default_version, read_json, version_dict,
                       version_path)

log = logging.getLogger(__name__)

__all__ = ["LocalModelUnavailable", "ensure_default_version", "status", "start_retrain", "get_task",
           "list_versions", "activate_version", "start_compare", "fairness", "export_training_jsonl",
           "import_training_jsonl", "export_model_zip", "set_auto_retrain", "maybe_auto_retrain"]

MAX_IMPORT_ROWS = 50000


# ------------------------------------------------------------------------------------------------ status
def _availability(mv: ModelVersion | None) -> tuple[bool, str | None]:
    """Cheap checks only (files on disk, libraries importable) - never loads torch here."""
    for mod, what in (("sentence_transformers", "sentence-transformers"), ("numpy", "numpy")):
        if importlib.util.find_spec(mod) is None:
            return False, f"the Python package {what} is not installed"
    if not model_files_present(cache_dir()):
        return False, unavailable_reason()
    d = version_path(mv) if mv is not None else default_dir()
    schema = read_json(d / SCHEMA_FILE)
    if schema is None:
        return False, (f"model files are missing in {d}. Run `python training/train.py` or activate another "
                       "version.")
    if int(schema.get("feature_version", -1)) != FEATURE_VERSION:
        return False, (f"the active model uses feature version {schema.get('feature_version')}, the app uses "
                       f"{FEATURE_VERSION}: retrain or run `python training/train.py`.")
    if schema.get("backend", "lightgbm") == "lightgbm" and importlib.util.find_spec("lightgbm") is None:
        return False, "the Python package lightgbm is not installed"
    return True, None


def _rule_feedback() -> dict:
    """flag_wrong per red-flag category and mistake_missed count (rule-checker feedback; the ranker ignores it)."""
    by_cat: dict[str, int] = {}
    for (payload,) in db.session.query(Feedback.payload).filter(Feedback.type == "flag_wrong").all():
        cat = ((payload or {}).get("flag") or {}).get("category") if isinstance(payload, dict) else None
        key = str(cat or "unknown")
        by_cat[key] = by_cat.get(key, 0) + 1
    missed = Feedback.query.filter(Feedback.type == "mistake_missed").count()
    return {"flag_wrong_by_category": by_cat, "mistake_missed": missed}


def status() -> dict:
    ensure_default_version()
    mv = active_version()
    available, reason = _availability(mv)
    by_type = {t: 0 for t in FEEDBACK_TYPES}
    for t, n in db.session.query(Feedback.type, db.func.count(Feedback.id)).group_by(Feedback.type).all():
        by_type[t] = int(n)
    from .feedback import pending_count
    s = settings_store.get_all()
    from . import ollama
    o_ok, o_models = ollama.available(s.get("local_ollama_url"))
    av = None
    if mv is not None:
        av = {"id": mv.id, "version": mv.version, "kind": mv.kind,
              "created_at": mv.created_at.isoformat(timespec="seconds") if mv.created_at else None,
              "metrics": mv.metrics}
    return {
        "available": bool(available),
        "reason": reason,
        "active_version": av,
        "feedback": {"total": int(sum(by_type.values())), "pending": int(pending_count()), "by_type": by_type},
        "auto_retrain": bool(s.get("local_auto_retrain")),
        "auto_retrain_every": int(s.get("local_auto_retrain_every") or 50),
        "embedding_model": embedder_name() or MODEL_NAME,
        "ollama": {"available": bool(o_ok), "models": o_models},
        "rule_feedback": _rule_feedback(),
        "retrain_task_id": running_task_id(),
    }


# ------------------------------------------------------------------------------------------------ tasks / versions
def get_task(task_id: int) -> dict | None:
    return tasks.get(task_id)


def list_versions() -> list[dict]:
    ensure_default_version()
    return [version_dict(mv) for mv in ModelVersion.query.order_by(ModelVersion.version.desc()).all()]


def activate_version(version_id: int) -> dict:
    """Roll back / forward to another version (by ModelVersion.id)."""
    ensure_default_version()
    mv = db.session.get(ModelVersion, version_id)
    if mv is None:
        raise LookupError("model version not found")
    if read_json(version_path(mv) / SCHEMA_FILE) is None:
        raise LocalModelUnavailable(f"the files of model v{mv.version} are missing ({version_path(mv)}).")
    if not mv.is_active:
        ModelVersion.query.filter(ModelVersion.id != mv.id, ModelVersion.is_active.is_(True)) \
            .update({"is_active": False}, synchronize_session=False)
        mv.is_active = True
        log_activity("model_activated", "model", mv.id, _uid(), version=mv.version)
        db.session.commit()
    return version_dict(mv)


def start_compare(job_id: int, candidate_ids: list[int] | None, user_id: int | None) -> int:
    from .compare import start_compare as _start
    return _start(job_id, candidate_ids, user_id)


def fairness() -> dict:
    from .fairness import compute_fairness
    mv = active_version()
    return compute_fairness(mv.metrics if mv else None, int(mv.n_feedback or 0) if mv else 0)


# ------------------------------------------------------------------------------------------------ settings
def set_auto_retrain(enabled: bool, every: int) -> dict:
    if not isinstance(enabled, bool):
        raise ValueError("enabled must be true or false")
    if isinstance(every, bool) or not isinstance(every, int) or not 1 <= every <= 100000:
        raise ValueError("every must be a whole number between 1 and 100000")
    settings_store.set_many({"local_auto_retrain": enabled, "local_auto_retrain_every": every})
    log_activity("settings_changed", "settings", None, _uid(), name="local_auto_retrain")
    db.session.commit()
    if enabled:
        maybe_auto_retrain()
    return {"auto_retrain": enabled, "auto_retrain_every": every}


def _uid():
    try:
        from flask_login import current_user
        return current_user.id if current_user and current_user.is_authenticated else None
    except Exception:
        return None


# ------------------------------------------------------------------------------------------------ export / import
def _iso(dt) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None


def export_training_jsonl() -> bytes:
    """One JSON object per Feedback row (all types)."""
    out = io.StringIO()
    for fb in Feedback.query.order_by(Feedback.id).all():
        out.write(json.dumps({
            "type": fb.type, "target_score": fb.target_score, "weight": fb.weight, "payload": fb.payload or {},
            "job_snapshot": fb.job_snapshot, "cv_text": fb.cv_text, "features": fb.features,
            "created_at": _iso(fb.created_at),
        }, ensure_ascii=False) + "\n")
    return out.getvalue().encode("utf-8")


def _valid_row(d) -> tuple[dict | None, str]:
    if not isinstance(d, dict):
        return None, "not an object"
    t = d.get("type")
    if t not in FEEDBACK_TYPES:
        return None, "unknown type"
    target = d.get("target_score")
    if t in SCORE_TYPES:
        try:
            target = float(target)
        except (TypeError, ValueError):
            return None, "target_score missing"
        if not 0 <= target <= 100 or target != target:
            return None, "target_score out of range"
        if not (isinstance(d.get("cv_text"), str) and d["cv_text"].strip() and isinstance(d.get("job_snapshot"), dict)) \
                and not isinstance(d.get("features"), dict):
            return None, "cv_text + job_snapshot or features required"
    else:
        target = None
    try:
        weight = float(d.get("weight", 3.0))
    except (TypeError, ValueError):
        weight = 3.0
    weight = weight if 0 < weight <= 100 else 3.0
    created = None
    if isinstance(d.get("created_at"), str):
        try:
            created = datetime.fromisoformat(d["created_at"][:19])
        except ValueError:
            created = None
    cv_text = d.get("cv_text") if isinstance(d.get("cv_text"), str) else None
    return {"type": t, "target_score": target, "weight": weight,
            "payload": d.get("payload") if isinstance(d.get("payload"), dict) else {},
            "job_snapshot": d.get("job_snapshot") if isinstance(d.get("job_snapshot"), dict) else None,
            "cv_text": cv_text[:200000] if cv_text else None,
            "features": d.get("features") if isinstance(d.get("features"), dict) else None,
            "created_at": created}, ""


def import_training_jsonl(data: bytes) -> dict:
    """Validate JSONL rows and add them as Feedback rows (candidate_id NULL). -> {"imported", "skipped"}"""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("the file is not UTF-8 text") from None
    imported = skipped = 0
    uid = _uid()
    for line in text.splitlines():
        if not line.strip():
            continue
        if imported + skipped >= MAX_IMPORT_ROWS:
            skipped += 1
            continue
        try:
            row, _why = _valid_row(json.loads(line))
        except ValueError:
            row = None
        if row is None:
            skipped += 1
            continue
        created = row.pop("created_at")
        fb = Feedback(candidate_id=None, job_id=None, created_by=uid, **row)
        if created is not None:
            fb.created_at = created
        db.session.add(fb)
        imported += 1
    if imported + skipped == 0:
        raise ValueError("the file contains no JSON lines")
    db.session.commit()
    if imported:
        maybe_auto_retrain()
    return {"imported": imported, "skipped": skipped}


def export_model_zip() -> tuple[bytes, str]:
    """Zip of the active version's model files + schema + metrics + model card."""
    ensure_default_version()
    mv = active_version()
    if mv is None:
        raise LookupError("no active model version")
    d = version_path(mv)
    if not (d / SCHEMA_FILE).exists():
        raise LocalModelUnavailable(f"the files of model v{mv.version} are missing ({d}).")
    names = ["score_model.txt", "rec_model.txt", "score_model.pkl", "rec_model.pkl", SCHEMA_FILE, METRICS_FILE,
             CARD_FILE]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n in names:
            p = d / n
            if p.exists():
                z.write(p, arcname=n)
        if not (d / METRICS_FILE).exists() and mv.metrics:
            z.writestr(METRICS_FILE, json.dumps(mv.metrics, ensure_ascii=False, indent=2))
    return buf.getvalue(), f"hr-cv-screener-model-v{mv.version}.zip"
