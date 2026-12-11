"""Tesseract discovery, language resolution and traineddata download helpers."""
from __future__ import annotations

import logging
import os
import shutil
import threading
from pathlib import Path

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[3]
TESSDATA_BASE_URL = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/"
# Linux package locations that ensure_tessdata() copies from before downloading.
SYSTEM_TESSDATA_DIRS = (Path("/usr/share/tesseract-ocr/5/tessdata"), Path("/usr/share/tesseract-ocr/4.00/tessdata"),
                        Path("/usr/share/tessdata"))

_WINDOWS_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)
_UNIX_PATHS = ("/usr/bin/tesseract", "/usr/local/bin/tesseract", "/opt/homebrew/bin/tesseract")

# Our language code -> Tesseract model name (identity unless listed). Script models are looked up by file name.
_FALLBACKS = {"ckb": "Arabic"}

_lock = threading.Lock()
_state: dict = {"configured": False, "ok": False, "cmd": None, "tessdata": None}


def _tessdata_dir() -> Path:
    """data/tessdata of the running app (DATA_DIR) when an app context exists, else the project folder."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            data_dir = current_app.config.get("DATA_DIR")
            if data_dir:
                d = Path(data_dir) / "tessdata"
                if d.is_dir() and any(d.glob("*.traineddata")):
                    return d
    except Exception:  # pragma: no cover - flask always importable in this app
        pass
    return PROJECT_ROOT / "data" / "tessdata"


def _find_binary() -> str | None:
    env = os.environ.get("TESSERACT_CMD")
    if env and Path(env).exists():
        return env
    found = shutil.which("tesseract")
    if found:
        return found
    for cand in (*_WINDOWS_PATHS, *_UNIX_PATHS):
        if Path(cand).exists():
            return cand
    return None


def configure_tesseract() -> bool:
    """Locate the tesseract binary and point TESSDATA_PREFIX at our tessdata folder. Cached."""
    with _lock:
        if _state["configured"] and _state["ok"]:
            return True
        cmd = _find_binary()
        _state["configured"] = True
        _state["cmd"] = cmd
        if not cmd:
            _state["ok"] = False
            return False
        try:
            import pytesseract
        except ImportError:  # pragma: no cover
            _state["ok"] = False
            return False
        pytesseract.pytesseract.tesseract_cmd = cmd
        td = _tessdata_dir()
        if td.is_dir() and any(td.glob("*.traineddata")):
            os.environ["TESSDATA_PREFIX"] = str(td)
            _state["tessdata"] = str(td)
        else:
            _state["tessdata"] = os.environ.get("TESSDATA_PREFIX")
        _state["ok"] = True
        return True


def reset_cache() -> None:
    """Forget the cached configuration (used by tests / after downloading new models)."""
    with _lock:
        _state.update(configured=False, ok=False, cmd=None, tessdata=None)


def _tessdata_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    prefix = _state.get("tessdata") or os.environ.get("TESSDATA_PREFIX")
    if prefix:
        dirs.append(Path(prefix))
    dirs.append(_tessdata_dir())
    cmd = _state.get("cmd")
    if cmd:
        dirs.append(Path(cmd).parent / "tessdata")
    return dirs


def available_langs() -> set[str]:
    """Names of installed traineddata models (e.g. {'eng','ara','Arabic','osd'})."""
    configure_tesseract()
    names: set[str] = set()
    for d in _tessdata_search_dirs():
        try:
            if d.is_dir():
                names.update(p.stem for p in d.glob("*.traineddata"))
        except OSError:
            continue
    return names


def resolve_langs(requested: str) -> str:
    """Map/drop requested languages to those installed. 'ckb' -> 'Arabic' script model when ckb is absent.

    Never returns an empty string (falls back to 'eng').
    """
    avail = available_langs()
    out: list[str] = []
    for raw in (requested or "").replace(",", "+").split("+"):
        code = raw.strip()
        if not code:
            continue
        if code in avail:
            chosen = code
        else:
            fb = _FALLBACKS.get(code)
            chosen = fb if fb and fb in avail else None
        if chosen and chosen not in out:
            out.append(chosen)
    if not out:
        out = ["eng"]
    return "+".join(out)


def _download(url: str, dest: Path) -> None:
    import requests

    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(resp.content)
    tmp.replace(dest)


def ensure_tessdata() -> str:
    """Make sure eng/ara/Arabic traineddata exist in data/tessdata. Returns a human readable report."""
    target = PROJECT_ROOT / "data" / "tessdata"
    target.mkdir(parents=True, exist_ok=True)
    configure_tesseract()
    wanted = {
        "eng": "eng.traineddata",
        "ara": "ara.traineddata",
        "Arabic": "script/Arabic.traineddata",
    }
    system_dirs: list[Path] = []
    if os.environ.get("TESSDATA_PREFIX"):
        system_dirs.append(Path(os.environ["TESSDATA_PREFIX"]))
    if _state.get("cmd"):
        system_dirs.append(Path(_state["cmd"]).parent / "tessdata")
    system_dirs += list(SYSTEM_TESSDATA_DIRS)
    report: list[str] = []
    for name, remote in wanted.items():
        dest = target / f"{name}.traineddata"
        if dest.exists() and dest.stat().st_size > 0:
            report.append(f"{name}: already present")
            continue
        copied = False
        for sd in system_dirs:
            for cand in (sd / f"{name}.traineddata", sd / "script" / f"{name}.traineddata"):
                try:
                    if cand.is_file() and cand.resolve() != dest.resolve():
                        shutil.copyfile(cand, dest)
                        report.append(f"{name}: copied from {cand}")
                        copied = True
                        break
                except OSError:
                    continue
            if copied:
                break
        if copied:
            continue
        try:
            _download(TESSDATA_BASE_URL + remote, dest)
            report.append(f"{name}: downloaded")
        except Exception as exc:
            report.append(f"{name}: FAILED ({exc})")
    if not (target / "ckb.traineddata").exists():
        report.append("ckb: no official model; 'Arabic' script model is used for Sorani")
    reset_cache()
    configure_tesseract()
    return "\n".join(report)
