"""Upload storage: path-safe helpers for the files below UPLOAD_DIR/<job_id>/ plus the queue hand-off."""
from __future__ import annotations

import gc
import hashlib
import logging
import os
import re
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

from flask import current_app
from werkzeug.utils import secure_filename

log = logging.getLogger(__name__)

_CHUNK = 1024 * 256
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class TooLarge(ValueError):
    """Raised while streaming an upload that exceeds the configured limit."""


@dataclass
class TempUpload:
    path: Path
    sha256: str
    size: int


def upload_root() -> Path:
    return Path(current_app.config["UPLOAD_DIR"]).resolve()


def _inside(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def job_dir(job_id: int, create: bool = False) -> Path:
    """uploads/<job_id>/ (job_id is forced through int() so it can never contain path parts)."""
    d = upload_root() / str(int(job_id))
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def candidate_path(candidate) -> Path | None:
    """Absolute path of the stored CV, or None when the name looks tampered with / escapes UPLOAD_DIR."""
    name = candidate.stored_name or ""
    if not name or name != os.path.basename(name) or name in (".", ".."):
        return None
    p = (job_dir(candidate.job_id) / name).resolve()
    return p if _inside(upload_root(), p) else None


def save_upload(job_id: int, stream: BinaryIO, max_bytes: int) -> TempUpload:
    """Stream an upload into a temp file inside uploads/<job_id>/ while hashing it.
    Raises TooLarge as soon as more than max_bytes were received (the temp file is removed)."""
    d = job_dir(job_id, create=True)
    _sweep_stale_temp(d)
    tmp = d / f".upload-{secrets.token_hex(8)}.tmp"
    h = hashlib.sha256()
    size = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = stream.read(_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise TooLarge("too_large")
                h.update(chunk)
                out.write(chunk)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return TempUpload(path=tmp, sha256=h.hexdigest(), size=size)


def commit_upload(tmp: TempUpload, job_id: int, file_type: str) -> str:
    """Rename the validated temp file to <random hex>.<ext> and return that stored name."""
    ext = re.sub(r"[^a-z0-9]", "", (file_type or "bin").lower()) or "bin"
    name = f"{secrets.token_hex(16)}.{ext}"
    target = job_dir(job_id, create=True) / name
    os.replace(tmp.path, target)
    return name


def discard_upload(tmp: TempUpload | None) -> None:
    """Remove a temp upload. On Windows a PDF library may still hold the handle for a moment: collect garbage and
    retry once; a leftover `.upload-*.tmp` is harmless (swept by the next upload into the same job)."""
    if tmp is None:
        return
    for attempt in (1, 2):
        try:
            tmp.path.unlink(missing_ok=True)
            return
        except PermissionError:
            if attempt == 1:
                gc.collect()
    log.warning("could not remove temp upload %s", tmp.path)


def _sweep_stale_temp(d: Path, max_age_s: int = 3600) -> None:
    now = time.time()
    for p in d.glob(".upload-*.tmp"):
        try:
            if now - p.stat().st_mtime > max_age_s:
                p.unlink()
        except OSError:
            pass


def display_name(raw: str | None, file_type: str = "") -> str:
    """Client file name reduced to a safe display string (never used to build a path)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = _CONTROL.sub("", name).strip()
    if not name:
        name = secure_filename(raw or "") or f"cv.{file_type or 'file'}"
    return name[:300]


def delete_candidate_file(candidate) -> bool:
    p = candidate_path(candidate)
    if p is None:
        return False
    try:
        p.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:  # pragma: no cover - e.g. file locked on Windows
        log.warning("could not delete %s: %s", p, exc)
        return False


def delete_job_files(job_id: int) -> None:
    d = job_dir(job_id)
    if d.exists() and _inside(upload_root(), d) and d.resolve() != upload_root():
        shutil.rmtree(d, ignore_errors=True)


def enqueue_candidates(ids: Iterable[int]) -> None:
    """Hand candidate ids to the queue worker. Without a worker the rows simply stay `queued`
    (the worker picks every queued row up when it starts)."""
    ids = list(ids)
    if not ids:
        return
    try:
        from .queue_worker import get_worker
    except ImportError:
        return
    try:
        worker = get_worker()
        if worker is not None:
            worker.enqueue_many(ids)
    except Exception:  # never let a queue problem fail the HTTP request
        log.exception("could not enqueue candidates %s", ids)
