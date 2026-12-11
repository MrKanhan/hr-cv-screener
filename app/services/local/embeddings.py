"""Multilingual sentence embeddings for the local model.

The real model is sentence-transformers 'paraphrase-multilingual-MiniLM-L12-v2' (384 dims, max 128 tokens), stored in
<MODELS_DIR>/cache and loaded with local_files_only=True (never touches the network at runtime). If it cannot be
loaded, LocalModelUnavailable is raised with instructions - the local model never silently switches to other
features. `download_model()` (python manage.py download-models) fetches it once.

`HashingEmbedder` is a deterministic stand-in for unit tests only; it is used only when explicitly installed with
`set_embedder()`.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np

from .errors import LocalModelUnavailable

log = logging.getLogger(__name__)

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBED_DIM = 384
MAX_SEQ_TOKENS = 128
_HF_DIR = "models--" + MODEL_NAME.replace("/", "--")


def models_dir() -> Path:
    """MODELS_DIR of the current app, else <project>/models."""
    try:
        from flask import current_app, has_app_context
        if has_app_context():
            return Path(current_app.config["MODELS_DIR"])
    except Exception:  # pragma: no cover - flask always importable in the app
        pass
    return Path(__file__).resolve().parents[3] / "models"


def cache_dir() -> Path:
    return models_dir() / "cache"


def model_files_present(cache: Path | None = None) -> bool:
    """Cheap check (no torch import): a snapshot with config + weights exists in the cache folder."""
    root = Path(cache or cache_dir()) / _HF_DIR / "snapshots"
    if not root.is_dir():
        return False
    for snap in root.iterdir():
        if (snap / "config.json").exists() and (
                (snap / "model.safetensors").exists() or (snap / "pytorch_model.bin").exists()):
            return True
    return False


def unavailable_reason(cache: Path | None = None) -> str:
    return (f"The multilingual embedding model '{MODEL_NAME}' is not available in {Path(cache or cache_dir())}. "
            "Run `python manage.py download-models` once (needs internet), then try again.")


class _LRU:
    """Small thread-safe LRU cache text -> vector (None = unbounded)."""

    def __init__(self, size: int | None):
        self.size = size
        self.data: OrderedDict[str, np.ndarray] = OrderedDict()
        self.lock = threading.Lock()

    def get(self, key: str):
        with self.lock:
            v = self.data.get(key)
            if v is not None:
                self.data.move_to_end(key)
            return v

    def put(self, key: str, vec: np.ndarray) -> None:
        with self.lock:
            self.data[key] = vec
            self.data.move_to_end(key)
            if self.size is not None:
                while len(self.data) > self.size:
                    self.data.popitem(last=False)


class Embedder:
    """encode(texts) -> float32 array (n, 384), L2-normalised. Lazy-loads the model on first use."""

    name = MODEL_NAME
    dim = EMBED_DIM

    def __init__(self, cache_folder: str | Path | None = None, cache_size: int | None = 50000,
                 batch_size: int = 64):
        self.cache_folder = Path(cache_folder) if cache_folder else cache_dir()
        self.batch_size = batch_size
        self._model = None
        self._load_lock = threading.Lock()
        self._enc_lock = threading.Lock()
        self._cache = _LRU(cache_size)

    # -- loading -------------------------------------------------------------------------------------------
    def load(self):
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            if not model_files_present(self.cache_folder):
                raise LocalModelUnavailable(unavailable_reason(self.cache_folder))
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as e:
                raise LocalModelUnavailable(f"sentence-transformers is not installed ({e}).") from None
            try:
                model = SentenceTransformer(MODEL_NAME, cache_folder=str(self.cache_folder),
                                            local_files_only=True, device="cpu")
            except Exception as e:
                raise LocalModelUnavailable(unavailable_reason(self.cache_folder) + f" ({type(e).__name__}: "
                                            f"{str(e)[:200]})") from None
            model.max_seq_length = MAX_SEQ_TOKENS
            self._model = model
            return model

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # -- encoding ------------------------------------------------------------------------------------------
    def _encode_raw(self, texts: list[str], show_progress: bool = False) -> np.ndarray:
        model = self.load()
        with self._enc_lock:
            vecs = model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True,
                                convert_to_numpy=True, show_progress_bar=show_progress)
        return np.asarray(vecs, dtype=np.float32)

    def encode(self, texts: list[str], show_progress: bool = False) -> np.ndarray:
        texts = [str(t or "").strip() or "-" for t in texts]
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        missing: dict[str, list[int]] = {}
        for i, t in enumerate(texts):
            v = self._cache.get(t)
            if v is None:
                missing.setdefault(t, []).append(i)
            else:
                out[i] = v
        if missing:
            uniq = list(missing)
            vecs = self._encode_raw(uniq, show_progress=show_progress)
            for t, v in zip(uniq, vecs):
                self._cache.put(t, v)
                for i in missing[t]:
                    out[i] = v
        return out

    def prime(self, texts: list[str], vectors: np.ndarray) -> None:
        """Pre-fill the cache (train.py encodes all unique texts in one batch run, then featurises)."""
        for t, v in zip(texts, vectors):
            self._cache.put(str(t or "").strip() or "-", np.asarray(v, dtype=np.float32))


class HashingEmbedder:
    """Deterministic fake embedder for tests: hashed character 3-grams -> 384-dim unit vector. NOT multilingual,
    never used unless installed explicitly with set_embedder()."""

    name = "hashing-test-embedder"
    dim = EMBED_DIM
    loaded = True

    def load(self):
        return self

    def encode(self, texts: list[str], show_progress: bool = False) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            s = f"  {str(t or '').lower().strip()}  "
            for j in range(len(s) - 2):
                h = int.from_bytes(hashlib.md5(s[j:j + 3].encode("utf-8")).digest()[:4], "little")
                out[i, h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
            n = float(np.linalg.norm(out[i]))
            if n > 0:
                out[i] /= n
            else:
                out[i, 0] = 1.0
        return out

    def prime(self, texts, vectors) -> None:  # pragma: no cover - interface parity
        pass


# ------------------------------------------------------------------------------------------------ singleton
_override = None
_instances: dict[str, Embedder] = {}
_inst_lock = threading.Lock()


def set_embedder(embedder) -> None:
    """Install an embedder for every caller (tests: HashingEmbedder()). None restores the real model."""
    global _override
    _override = embedder


def get_embedder():
    """The installed override, else the shared real Embedder for the current MODELS_DIR (not loaded yet)."""
    if _override is not None:
        return _override
    key = str(cache_dir())
    with _inst_lock:
        inst = _instances.get(key)
        if inst is None:
            inst = Embedder(key)
            _instances[key] = inst
        return inst


def embedder_name() -> str:
    e = _override
    return getattr(e, "name", MODEL_NAME) if e is not None else MODEL_NAME


def download_model() -> str:
    """Download the embedding model into <MODELS_DIR>/cache if missing. Returns a status line."""
    cache = cache_dir()
    if model_files_present(cache):
        return f"embedding model already present: {MODEL_NAME} ({cache})"
    cache.mkdir(parents=True, exist_ok=True)
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as e:
        return f"sentence-transformers is not installed ({e})"
    try:
        model = SentenceTransformer(MODEL_NAME, cache_folder=str(cache), device="cpu")
        model.encode(["ok"])
    except Exception as e:
        return f"download failed: {type(e).__name__}: {str(e)[:300]}"
    return f"embedding model downloaded: {MODEL_NAME} -> {cache}"
