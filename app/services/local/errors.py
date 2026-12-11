"""Errors of the local model. Routes map LocalModelUnavailable (by class name) to HTTP 503."""
from __future__ import annotations


class LocalModelUnavailable(RuntimeError):
    """The local model cannot run: embedding model missing, model files missing or incompatible, missing library.

    The message always explains what to do (e.g. run `python manage.py download-models`)."""
