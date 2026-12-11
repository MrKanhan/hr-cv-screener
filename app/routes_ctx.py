"""Template context shared by every page: language/direction/theme from the DB settings (so the first paint is
already correct; the browser's localStorage copy only wins when the DB value is missing)."""
from __future__ import annotations

from flask import Flask

from .constants import LANG_LABELS, RTL_LANGS, UI_LANGS


def init_template_context(app: Flask) -> None:
    @app.context_processor
    def _inject():
        from .services import settings_store
        try:
            lang = settings_store.get("language", "en")
            theme = settings_store.get("theme", "auto")
        except Exception:  # DB not ready (e.g. during create_all)
            lang, theme = "en", "auto"
        if lang not in UI_LANGS:
            lang = "en"
        return {
            "ui_lang": lang,
            "ui_dir": "rtl" if lang in RTL_LANGS else "ltr",
            "ui_theme": theme,
            "ui_langs": LANG_LABELS,
        }
