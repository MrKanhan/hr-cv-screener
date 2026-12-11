"""Blueprint registry. Each module listed here exposes a `bp` (flask.Blueprint). Missing modules are skipped so
parts of the app can be built independently; the integration test asserts that none are missing."""
from __future__ import annotations

import importlib
import logging

log = logging.getLogger(__name__)

BLUEPRINT_MODULES = ("auth", "dashboard", "jobs", "candidates", "settings", "local_model", "api")


def register_blueprints(app) -> list[str]:
    registered = []
    for name in BLUEPRINT_MODULES:
        try:
            mod = importlib.import_module(f"{__name__}.{name}")
        except ModuleNotFoundError as e:
            if e.name == f"{__name__}.{name}":
                log.warning("blueprint module %s not present yet", name)
                continue
            raise
        app.register_blueprint(mod.bp)
        registered.append(name)
    return registered
