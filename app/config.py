"""Configuration + first-run .env handling (SECRET_KEY / FERNET_KEY are generated and stored in .env)."""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
# ENV_FILE lets containers keep the generated secrets on a persistent volume (e.g. /app/data/.env)
ENV_PATH = Path(os.environ.get("ENV_FILE") or BASE_DIR / ".env")


def _normalise_env_text(text: str) -> str:
    """Drop a UTF-8 BOM (Windows Notepad / PowerShell 5 add one) and duplicate keys, keeping the non-empty value."""
    text = text.lstrip("﻿")
    lines = text.splitlines()
    best: dict[str, int] = {}
    for i, line in enumerate(lines):
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)
        key = key.strip().lstrip("﻿")
        lines[i] = f"{key}={value}"
        if key not in best or (value.strip() and not lines[best[key]].split("=", 1)[1].strip()):
            best[key] = i
    keep = [ln for i, ln in enumerate(lines)
            if "=" not in ln or ln.lstrip().startswith("#") or best.get(ln.split("=", 1)[0].strip()) == i]
    return "\n".join(keep) + ("\n" if keep else "")


def ensure_env_file() -> None:
    """Create/extend .env with generated secrets (never overwrites existing values), then load it."""
    from cryptography.fernet import Fernet

    original = ENV_PATH.read_text(encoding="utf-8-sig") if ENV_PATH.exists() else ""
    existing = _normalise_env_text(original) if original else ""
    present = {
        line.split("=", 1)[0].strip()
        for line in existing.splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }
    additions = []
    if "SECRET_KEY" not in present:
        additions.append(f"SECRET_KEY={secrets.token_urlsafe(48)}")
    if "FERNET_KEY" not in present:
        additions.append(f"FERNET_KEY={Fernet.generate_key().decode()}")
    if "OPENROUTER_API_KEY" not in present:
        additions.append("OPENROUTER_API_KEY=")
    new_text = existing + "\n".join(additions) + ("\n" if additions else "")
    raw_original = ENV_PATH.read_bytes().decode("utf-8", "replace") if ENV_PATH.exists() else None
    if new_text != raw_original:
        ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
        ENV_PATH.write_text(new_text, encoding="utf-8")
    load_dotenv(ENV_PATH, override=False, encoding="utf-8")


def _dir(env_name: str, default: str) -> Path:
    p = Path(os.environ.get(env_name, BASE_DIR / default))
    p.mkdir(parents=True, exist_ok=True)
    return p


class Config:
    """Flask config. Instantiate after ensure_env_file()."""

    def __init__(self) -> None:
        self.DATA_DIR = _dir("DATA_DIR", "data")
        self.UPLOAD_DIR = _dir("UPLOAD_DIR", "uploads")
        self.MODELS_DIR = _dir("MODELS_DIR", "models")
        self.PROMPTS_DIR = BASE_DIR / "prompts"
        self.TRAINING_DIR = BASE_DIR / "training"
        self.SECRET_KEY = os.environ["SECRET_KEY"]
        self.SQLALCHEMY_DATABASE_URI = os.environ.get(
            "DATABASE_URL", "sqlite:///" + (self.DATA_DIR / "app.db").as_posix()
        )
        self.SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
        self.SQLALCHEMY_TRACK_MODIFICATIONS = False
        # hard ceiling for request bodies; the per-file limit is the `max_file_mb` setting
        self.MAX_CONTENT_LENGTH = 64 * 1024 * 1024
        self.SESSION_COOKIE_HTTPONLY = True
        self.SESSION_COOKIE_SAMESITE = "Lax"
        self.WTF_CSRF_TIME_LIMIT = None  # token valid for the whole session
        self.JSON_AS_ASCII = False  # keep Arabic/Kurdish readable in JSON
        self.START_WORKER = True
        self.TESTING = False
