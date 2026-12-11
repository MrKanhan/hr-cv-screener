"""Model versions on disk and in the database (ModelVersion rows).

models/default/        shipped default model (registered lazily as version 1, kind 'default')
models/versions/v<N>/  models trained from HR feedback ("Retrain now")
The active version is cached in memory by ranker.load_cached() and reloaded when it changes.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from flask import has_app_context
from sqlalchemy.exc import IntegrityError

from ...extensions import db
from ...models import ModelVersion
from .embeddings import models_dir
from .ranker import METRICS_FILE, SCHEMA_FILE, Ranker, load_cached

log = logging.getLogger(__name__)

DEFAULT_DIRNAME = "default"
VERSIONS_DIRNAME = "versions"


def default_dir() -> Path:
    return models_dir() / DEFAULT_DIRNAME


def version_path(mv: ModelVersion) -> Path:
    p = Path(mv.path)
    return p if p.is_absolute() else models_dir() / p


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_metrics(directory: Path) -> dict | None:
    return read_json(Path(directory) / METRICS_FILE)


def model_files_ok(directory: Path) -> bool:
    return (Path(directory) / SCHEMA_FILE).exists()


def ensure_default_version() -> ModelVersion | None:
    """Idempotently register the shipped default model as ModelVersion v1 (kind 'default', path 'default').
    It becomes active when no version is active. Needs an app context."""
    if not has_app_context():
        return None
    mv = ModelVersion.query.filter_by(kind="default").order_by(ModelVersion.id).first()
    active = ModelVersion.query.filter_by(is_active=True).first()
    if mv is None:
        metrics = read_metrics(default_dir())
        taken = {v for (v,) in db.session.query(ModelVersion.version).all()}
        number = 1 if 1 not in taken else (max(taken) + 1)
        mv = ModelVersion(version=number, kind="default", path=DEFAULT_DIRNAME, metrics=metrics,
                          n_synthetic=int((metrics or {}).get("n_train") or 0), n_feedback=0,
                          is_active=active is None, notes="shipped default model (synthetic data)")
        db.session.add(mv)
        try:
            db.session.commit()
        except IntegrityError:          # registered concurrently by another thread
            db.session.rollback()
            mv = ModelVersion.query.filter_by(kind="default").order_by(ModelVersion.id).first()
    else:
        changed = False
        if active is None:
            mv.is_active = True
            changed = True
        # models/default was retrained (python training/train.py): refresh the stored metrics
        metrics = _default_metrics_cached()
        if metrics and metrics.get("trained_at") != (mv.metrics or {}).get("trained_at"):
            mv.metrics = metrics
            mv.n_synthetic = int(metrics.get("n_train") or 0)
            changed = True
        if changed:
            db.session.commit()
    return mv


_metrics_cache: dict[str, tuple[float, dict | None]] = {}


def _default_metrics_cached() -> dict | None:
    p = default_dir() / METRICS_FILE
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    hit = _metrics_cache.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    m = read_metrics(default_dir())
    _metrics_cache[str(p)] = (mtime, m)
    return m


def active_version() -> ModelVersion | None:
    if not has_app_context():
        return None
    ensure_default_version()
    return ModelVersion.query.filter_by(is_active=True).order_by(ModelVersion.version.desc()).first()


def active_model_dir() -> tuple[Path, ModelVersion | None]:
    mv = active_version()
    if mv is None:
        return default_dir(), None
    return version_path(mv), mv


def load_active_ranker() -> tuple[Ranker, int | None]:
    """(ranker, version number) of the active version; raises LocalModelUnavailable with instructions."""
    d, mv = active_model_dir()
    return load_cached(d), (mv.version if mv is not None else None)


def next_version_number() -> int:
    cur = db.session.query(db.func.max(ModelVersion.version)).scalar()
    return int(cur or 0) + 1


def version_dict(mv: ModelVersion) -> dict:
    return {"id": mv.id, "version": mv.version, "kind": mv.kind,
            "created_at": mv.created_at.isoformat(timespec="seconds") if mv.created_at else None,
            "n_synthetic": mv.n_synthetic or 0, "n_feedback": mv.n_feedback or 0, "is_active": bool(mv.is_active),
            "metrics": mv.metrics, "notes": mv.notes or ""}
