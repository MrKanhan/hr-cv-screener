# Architecture and module interfaces

A developer reference for the main parts of HR CV Screener: what each module does and the functions the other
modules rely on. HTTP endpoints and their JSON shapes are documented in [API.md](API.md).

## Pipeline

```
upload → Candidate(status=queued) → QueueWorker → extraction.extract_text() → raw_text saved
       → analyzer.analyze_candidate() → (cloud provider chain | local engine) → CVAnalysis (app/schemas.py)
       → denormalised Candidate columns → status=done
```

* `app/__init__.py` – app factory (`create_app(overrides)`), blueprint registration, login guard, security headers,
  JSON errors under `/api/*`, first-run admin, background worker start.
* `app/models.py` – SQLAlchemy models: `User`, `Setting`, `ProviderConfig`, `Job`, `Candidate`, `Feedback`,
  `ModelVersion`, `TaskRun`, `Activity`.
* `app/schemas.py` – the pydantic `CVAnalysis` schema every engine must return, `weighted_overall()` and the JSON parser.
* `app/constants.py` – enums (statuses, recommendations, issue categories, education levels), default weights and settings.

## AI providers, analyzer and queue

Files: `app/services/ai/*.py`, `app/services/{crypto,analyzer,queue_worker}.py`, `prompts/analyze_cv.txt`.

```python
# services/ai/base.py
@dataclass
class ChatResult: text: str; model: str; usage: dict; raw: dict | None = None
class ProviderError(Exception):  status: int | None; retryable: bool
class RateLimitError(ProviderError): retry_after: float | None
class AIProvider(ABC):
    name: str; label: str; supports_vision: bool; default_model: str
    def __init__(self, api_key: str, model: str, base_url: str | None = None, temperature: float = 0.2, timeout: int = 120): ...
    def chat(self, messages: list[dict], *, json_mode: bool = True, images: list[bytes] | None = None) -> ChatResult
    def test_connection(self) -> tuple[bool, str]
    def list_models(self) -> list[dict]                # [{id, name, vision, free, context_length}]

# services/ai/registry.py
def provider_catalog() -> list[dict]                   # every provider incl. 'local'
def build_provider(name: str, model: str | None = None) -> AIProvider
    # decrypts the stored key; 'openrouter' falls back to OPENROUTER_API_KEY from the environment
def provider_chain() -> list[AIProvider]               # active provider + OpenRouter fallback models; free-only enforced

# services/ai/openrouter.py  (model list cached for 24 h in DATA_DIR/openrouter_models.json)
def fetch_models(force: bool = False) -> list[dict]
def free_models(force: bool = False) -> list[dict]     # free text-output chat models only
def is_free_model(model_id: str) -> bool

# services/crypto.py  (Fernet)
def encrypt(plain: str) -> str; def decrypt(token: str) -> str; def mask(plain: str) -> str   # 'sk-or-...a1b2'
```

* OpenRouter requests carry `HTTP-Referer` and `X-Title`. HTTP 429 → exponential backoff (honours `Retry-After`,
  about four tries per model) → next model in the chain. Models that are unavailable in the user's region are skipped
  for six hours. With free-only mode on, paid models are refused, including in the fallback list.
* Keys are never logged or returned to the browser; the registry is the only place that decrypts them.

```python
# services/analyzer.py
def build_messages(job: dict, cv_text: str, ui_lang: str, today: date, weights: dict, images=None) -> list[dict]
def parse_with_retry(chat_fn, messages) -> CVAnalysis  # strict JSON; one "fix your JSON" retry
def analyze_candidate(candidate_id: int) -> None
def apply_analysis(c: Candidate, a: CVAnalysis, *, provider: str, model: str, ui_lang: str, features=None) -> None
```

* Provider `local` → `app.services.local.engine.analyze(...)`; its `overall_score` is used as is.
* Cloud providers → `provider_chain()`; the stored AI score is `schemas.weighted_overall(sub_scores, job weights)` so the
  job's weights are always honoured (the model's own overall is kept as `model_overall_score`). When OCR quality is
  poor and the provider supports images, page images are sent too (vision fallback).
* Fairness rules live in the prompt: no scoring on age, gender, marital status, religion, ethnicity, nationality,
  photo or disability; red flags are possible inconsistencies to verify, each with an evidence quote and an
  interview question; all texts in the UI language.

```python
# services/queue_worker.py
class QueueWorker:            # thread based; `max_workers` setting (default 1)
    def start(self); def stop(self); def enqueue(self, candidate_id: int); def enqueue_many(self, ids)
    def requeue_stuck(self)   # on start: extracting/analyzing → queued, then enqueue every queued row
def init_worker(app) -> QueueWorker
def process_candidate(candidate_id: int) -> None     # queued → extracting → analyzing → done | failed
```

Re-analysis reuses the stored `raw_text`, so OCR is not repeated. Failures set `status=failed` with a short `error`.

## Text extraction

Files: `app/services/extraction/*.py`.

```python
@dataclass
class ExtractionResult:
    text: str; page_count: int; confidence: float | None   # mean OCR word confidence; None for a text layer
    method: str               # 'text_layer' | 'ocr' | 'mixed' | 'docx'
    needs_vision: bool; warnings: list[str]
def extract_text(path, *, ocr_langs="eng+ara+ckb", vision_conf_threshold=60.0, min_chars=80) -> ExtractionResult
def render_page_images(path, *, max_pages=3, dpi=150) -> list[bytes]
def detect_file_type(path_or_bytes) -> str | None   # magic bytes: pdf, jpg, png, webp, tiff, docx
def resolve_langs(requested: str) -> str             # maps ckb → generic Arabic-script model when no ckb model exists
def ensure_tessdata() -> str                         # `python manage.py fetch-tessdata`
```

* PDF: PyMuPDF text layer per page; pages with almost no text are rendered at 300 DPI and OCR'd (`mixed` documents
  are supported). Images: orientation fix, grayscale, upscaling, deskew, thresholding, denoising, then Tesseract with
  per-word confidence. DOCX: paragraphs and tables.
* `needs_vision` is set when OCR was used and the confidence or amount of text is low, and for Sorani scans read
  without a dedicated `ckb` model.

## Local model

Files: `app/services/local/*.py`, `app/services/ai/local.py`, `training/*`, `models/default/*`.

Protected attributes (age, gender, marital status, religion, ethnicity, nationality, photo, disability) and the
detected CV language are never model features; the CV language is the axis the fairness check reports on.

* **Rule checker** – `dates.py` (date ranges in English, Arabic and Kurdish, Arabic-Indic and Persian digits, local
  month names), `checker.py` (`run_checks(cv_text, job=None, today=None, visual_order=False) -> CheckerReport`:
  overlaps, gaps, claimed vs. dated experience, seniority vs. career length, degree dates, contact formats, missing
  sections, skills without evidence, spelling), `messages.py` (`render(finding, lang)`, `to_schema(report, lang)` –
  texts in en/ar/ckb). Every red flag carries a verbatim evidence quote.
* **Embeddings** – `embeddings.py`: multilingual sentence-transformers model, loaded offline from `models/cache`
  (`python manage.py download-models`); raises `LocalModelUnavailable` instead of silently changing features.
* **Features and ranker** – `features.py` (`FEATURE_VERSION`, `FEATURE_NAMES`, `extract_features(...)`; shared by
  training and the app), `ranker.py` (LightGBM score regressor + recommendation classifier).
* **Engine** – `engine.analyze(job, cv_text, ui_lang, today, weights, ocr_meta) -> (CVAnalysis, features)`.
* **Learning from HR** – every HR action is stored as a `Feedback` row (`feedback.py`). The service facade
  (`service.py`) is what the Settings → Local model routes call:

```python
def status() -> dict
def start_retrain(user_id: int | None) -> int          # TaskRun id; background thread with progress
def get_task(task_id: int) -> dict | None
def list_versions() -> list[dict]
def activate_version(version_id: int) -> dict          # roll back / forward
def start_compare(job_id: int, candidate_ids: list[int] | None, user_id: int | None) -> int
def fairness() -> dict
def export_training_jsonl() -> bytes
def import_training_jsonl(data: bytes) -> dict         # {"imported": n, "skipped": n}
def export_model_zip() -> tuple[bytes, str]
def set_auto_retrain(enabled: bool, every: int) -> dict
```

The shipped model lives in `models/default/`; retrained versions in `models/versions/v<N>/`, tracked by
`ModelVersion` rows.

**Synthetic dataset** – `training/generate_dataset.py` (seeded, deterministic) writes `training/data/jobs.jsonl` and
`cvs.jsonl` (+ `.gz`). One CV per line:

```json
{"id":"cv_000001","lang":"en|ar|ckb","job_id":"job_007","quality":"excellent|good|average|weak|unrelated",
 "cv_text":"...","target_score":83.5,"sub_scores":{"skills":0,"experience":0,"education":0,"languages":0,"cv_quality":0},
 "recommendation":"strong_hire|interview|maybe|reject",
 "injected":[{"code":"date_overlap","kind":"red_flag","category":"date_overlap","detail":"...","evidence":"verbatim text"}],
 "claims":{"claimed_years":8,"true_years":5.5}}
```

See [training/README.md](../training/README.md) for the label formula and [training/DATA_SOURCES.md](../training/DATA_SOURCES.md).

## Frontend

* Server-rendered Jinja templates + jQuery page scripts; all vendor assets are bundled under `app/static/vendor/`
  (no CDN). `base.html` switches between `bootstrap.min.css` and `bootstrap.rtl.min.css` by UI direction.
* `app/static/js/app.js` defines `window.App`, the shared client API used by every page script:

```
App.lang, App.dir, App.isRTL, App.user
App.onReady(fn)  App.t(key, params?)  App.applyI18n(root?)
App.api(method, url, data?, opts?)    // JSON + X-CSRFToken; error toast unless opts.silent
App.upload(url, file, onProgress)     App.toast(type, msg)  App.confirm({...})  App.prompt({...})
App.scoreClass(score)  App.scoreColor(score)  App.fmtScore(n)  App.fmtDate(iso)  App.fmtDateTime(iso)
App.recBadge(rec)  App.sevBadge(sev)  App.statusBadge(status)  App.hrBadge(status)  App.escape(str)
App.skeleton(rows)  App.emptyState({...})  App.dtLanguage()  App.chartDefaults()  App.poll(fn, ms)
Events: 'app:i18n-ready', 'app:lang-changed', 'app:theme-changed'
```

* CSS uses variables for light and dark themes and logical properties (`margin-inline-start`, …) so RTL mirrors
  automatically. Score colours: 80–100 green, 60–79 blue, 40–59 orange, below 40 red.
* Translations: sources in `app/static/i18n/src/<namespace>.<lang>.json`, merged into `app/static/i18n/{en,ar,ckb}.json`
  by `python tools/build_i18n.py` (`--check` verifies that all languages have the same keys). No hard-coded UI strings
  in templates or scripts.

## Conventions

* Tests are offline and deterministic: in-memory SQLite, every HTTP/AI call mocked, a fake embedder for the local
  model; OCR tests skip when Tesseract is missing. Fixtures are in `tests/conftest.py`.
* All text is UTF-8; Arabic and Kurdish text is never ASCII-folded.
