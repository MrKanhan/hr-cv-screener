"""DB-backed settings with defaults (constants.DEFAULT_SETTINGS). Works inside any app context
(request handlers and the queue worker thread alike)."""
from __future__ import annotations

from typing import Any

from ..constants import DEFAULT_SETTINGS
from ..extensions import db
from ..models import Setting


def get(key: str, default: Any = None) -> Any:
    row = db.session.get(Setting, key)
    if row is not None and row.value is not None:
        return row.value
    return DEFAULT_SETTINGS.get(key, default)


def get_all() -> dict:
    out = dict(DEFAULT_SETTINGS)
    for row in Setting.query.all():
        if row.key in DEFAULT_SETTINGS and row.value is not None:
            out[row.key] = row.value
    return out


def set_many(values: dict) -> dict:
    """Persist only known keys. Returns the full settings dict afterwards."""
    for k, v in values.items():
        if k not in DEFAULT_SETTINGS:
            continue
        row = db.session.get(Setting, k)
        if row is None:
            db.session.add(Setting(key=k, value=v))
        else:
            row.value = v
    db.session.commit()
    return get_all()


def set_one(key: str, value: Any) -> None:
    set_many({key: value})
