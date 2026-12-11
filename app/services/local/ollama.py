"""Optional Ollama integration (never required). Used only to word the summary / interview questions when the
setting local_use_ollama is on; scores always come from the trained local model."""
from __future__ import annotations

import logging

import requests

log = logging.getLogger(__name__)

DEFAULT_URL = "http://127.0.0.1:11434"


def _base(url: str | None) -> str:
    return (url or DEFAULT_URL).strip().rstrip("/")


def available(url: str | None = None, timeout: float = 1.5) -> tuple[bool, list[str]]:
    """GET /api/tags -> (reachable, [model names]). Never raises."""
    try:
        r = requests.get(f"{_base(url)}/api/tags", timeout=timeout)
        if r.status_code != 200:
            return False, []
        data = r.json()
    except (requests.RequestException, ValueError):
        return False, []
    names = []
    for m in (data.get("models") or []) if isinstance(data, dict) else []:
        if isinstance(m, dict):
            n = m.get("name") or m.get("model")
            if n:
                names.append(str(n))
    return True, names


def generate(url: str | None, model: str, prompt: str, timeout: float = 60, json_format: bool = False) -> str:
    """POST /api/generate (non-streaming) -> response text. Raises RuntimeError on failure."""
    payload = {"model": model, "prompt": prompt, "stream": False, "options": {"temperature": 0.2}}
    if json_format:
        payload["format"] = "json"
    try:
        r = requests.post(f"{_base(url)}/api/generate", json=payload, timeout=timeout)
    except requests.RequestException as e:
        raise RuntimeError(f"Ollama is not reachable ({type(e).__name__})") from None
    if r.status_code != 200:
        raise RuntimeError(f"Ollama answered HTTP {r.status_code}")
    try:
        return str(r.json().get("response") or "")
    except ValueError:
        raise RuntimeError("Ollama returned invalid JSON") from None
