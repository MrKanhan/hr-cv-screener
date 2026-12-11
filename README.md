<p align="center">
  <img src="docs/banner.svg" alt="HR CV Screener" width="100%">
</p>

# HR CV Screener

**A locally hosted web app that reads CVs, scores them against a job description and ranks the candidates, with a cloud AI of your choice or a fully offline local model.**

English | [العربية](README.ar.md) | [کوردی](README.ckb.md)

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![tests](https://github.com/MrKanhan/hr-cv-screener/actions/workflows/tests.yml/badge.svg)](https://github.com/MrKanhan/hr-cv-screener/actions/workflows/tests.yml)
[![GitHub stars](https://img.shields.io/github/stars/MrKanhan/hr-cv-screener?style=social)](https://github.com/MrKanhan/hr-cv-screener/stargazers)
[![Languages](https://img.shields.io/badge/languages-EN%20%7C%20AR%20%7C%20KU-0f766e)](#supported-languages)
[![OpenRouter free models](https://img.shields.io/badge/OpenRouter-free%20models-6467f2)](#using-free-openrouter-models)
[![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)

![Demo](docs/demo.gif)

*Upload a batch of CVs, watch them move through the queue, then open the ranked leaderboard.*

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/dashboard.png" alt="Dashboard" width="100%"><br><sub><b>Dashboard</b> - totals, score distribution, recommendations, missing skills, activity.</sub></td>
    <td width="50%"><img src="docs/screenshots/job-create.png" alt="Job form" width="100%"><br><sub><b>Job form</b> - required and nice-to-have skills, education, languages, scoring weights.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/upload-progress.png" alt="Upload with live progress" width="100%"><br><sub><b>Upload</b> - drag and drop PDF, DOCX or scans; live queue and per-file progress.</sub></td>
    <td width="50%"><img src="docs/screenshots/leaderboard.png" alt="Leaderboard" width="100%"><br><sub><b>Leaderboard</b> - ranked candidates with medals, filters, flags and HR status.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/candidate-detail.png" alt="Candidate detail" width="100%"><br><sub><b>Candidate</b> - radar chart, skills, mistakes and red flags with evidence quotes and interview questions.</sub></td>
    <td width="50%"><img src="docs/screenshots/compare.png" alt="Compare candidates" width="100%"><br><sub><b>Compare</b> - two to four candidates side by side.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/settings-providers.png" alt="AI provider settings" width="100%"><br><sub><b>AI providers</b> - free-only mode, fallback models, encrypted keys, connection test.</sub></td>
    <td width="50%"><img src="docs/screenshots/dark-mode.png" alt="Dark mode" width="100%"><br><sub><b>Dark mode</b> - light, dark or follow the system.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/rtl-arabic.png" alt="Arabic right-to-left interface" width="100%"><br><sub><b>Arabic</b> - full right-to-left interface.</sub></td>
    <td width="50%"><img src="docs/screenshots/rtl-kurdish.png" alt="Kurdish Sorani right-to-left interface" width="100%"><br><sub><b>Kurdish (Sorani)</b> - right-to-left interface; the analysis itself is written in Sorani.</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/local-model.png" alt="Local model settings" width="100%"><br><sub><b>Local model</b> - versions with rollback, retraining from HR feedback, comparison with cloud AI, fairness check.</sub></td>
    <td width="50%"><img src="docs/screenshots/mobile.png" alt="Mobile layout" width="100%"><br><sub><b>Mobile</b> - responsive layout; the leaderboard turns into cards.</sub></td>
  </tr>
</table>

## Table of contents

- [Features](#features)
  - [Known limitations](#known-limitations)
- [How it works](#how-it-works)
- [Tech stack](#tech-stack)
- [Installation](#installation)
- [Configuration](#configuration)
- [Adding API keys](#adding-api-keys)
- [Using free OpenRouter models](#using-free-openrouter-models)
- [Local model and training](#local-model-and-training)
- [Training your own model](#training-your-own-model)
- [Supported languages](#supported-languages)
- [Project structure](#project-structure)
- [Running tests](#running-tests)
- [Privacy & fairness](#privacy--fairness)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [License](#license)
- [Author](#author)

## Features

- **Jobs and weights.** Define a job (title, department, required and nice-to-have skills, years, education, languages) and a per-job weighting of the five sub-scores. Defaults: skills 40, experience 25, education 15, languages 10, CV quality 10 (must add up to 100).
- **Many CV formats.** PDF with a text layer, scanned PDFs and images (JPG, PNG, WebP, TIFF) via Tesseract OCR, and DOCX including tables. File type is checked by magic bytes, size is limited (default 15 MB) and duplicate files per job are rejected by SHA-256.
- **Background queue.** Uploads are processed one after another by a worker thread with live per-file progress, retry, re-analysis without repeating OCR, and recovery of jobs interrupted by a restart.
- **Choice of analysis engine.** OpenRouter free models (default), OpenAI, Anthropic, Google Gemini, DeepSeek, Groq, any OpenAI-compatible endpoint, or the offline **Local model**.
- **Structured, validated results.** Every analysis is validated with Pydantic: sub-scores, matched and missing skills, strengths, weaknesses, document mistakes (spelling, grammar, formatting, missing info, contact info), a summary, a recommendation (`strong_hire`, `interview`, `maybe`, `reject`) and a confidence value.
- **Possible inconsistencies, with evidence.** Date overlaps, unexplained gaps, claimed years that do not match the dated history, titles that do not fit the career length, skills without supporting experience, impossible degree dates, malformed contact details. Each flag quotes the CV text it is based on and suggests an interview question.
- **Leaderboard.** Ranked by effective score with filters (minimum score, recommendation, high-severity flags, skill, name search, HR status). Score colours: 80-100 green, 60-79 blue, 40-59 orange, below 40 red.
- **HR in the loop.** Shortlist, reject or hire; add notes; override the score with a required reason. The AI score and the HR score are stored separately. Every action is recorded as training feedback for the local model.
- **Compare** two to four candidates side by side.
- **Exports.** Leaderboard to Excel (`.xlsx`) and CSV; a per-candidate PDF report. Arabic and Kurdish text renders correctly in all of them, and spreadsheet formula injection is neutralised.
- **Local model that learns.** Rule-based checker, multilingual embeddings and a LightGBM ranker that you can retrain from your own HR decisions, with version history and rollback.
- **Users and roles.** Admin and HR roles, first-run admin account, change-password flow.
- **UI in English, Arabic and Kurdish (Sorani)** with right-to-left layout, light/dark/auto theme and a responsive mobile layout. No CDN: all front-end assets are bundled, so the app works offline.

### Known limitations

- The default local model is trained on **synthetic data**. Its held-out metrics measure how well it fits the generator, not real-world hiring accuracy. Treat its scores as a first-pass aid and retrain it on your own HR feedback.
- There is **no official Tesseract model for Kurdish Sorani** (`ckb`). The app uses Tesseract's generic Arabic-script model for `ckb` and sends Sorani scans to the vision fallback when a cloud vision model is available. Without one, Sorani OCR text can contain misread letters (for example ە read as ه, ڕ as ر).
- The local model scores CVs written in a different language from the job description 2-4 points lower on average (measured on the synthetic test set). Check the fairness report by CV language before relying on it for mixed-language hiring.
- The Arabic and Kurdish UI translations were machine-assisted and would benefit from review by native speakers. Pull requests are welcome.
- Free OpenRouter models change over time and can be rate-limited or unavailable in your region. The app retries and falls back (see [Using free OpenRouter models](#using-free-openrouter-models)), but free capacity is not guaranteed.
- The app is a decision-support tool for HR. It does not decide who is hired and it should not be the only input to a hiring decision.

## How it works

```mermaid
flowchart TD
    UI["Browser UI (jQuery, Bootstrap, EN / AR / CKB)"] --> BP["Flask blueprints (auth, jobs, candidates, settings, local model)"]
    BP --> UP["Upload validation and file storage"]
    UP --> Q["Background queue worker"]
    Q --> EX

    subgraph EX["Text extraction"]
        direction LR
        PDF["PyMuPDF text layer"]
        OCR["Tesseract OCR for scans"]
        DOCX["python-docx"]
        VIS["Vision fallback (page images)"]
    end

    EX --> AN["Analyzer (prompt, job, weights, CV text)"]
    AN --> REG["Provider registry"]
    REG --> ORT["OpenRouter free models with fallbacks"]
    REG --> CL["OpenAI, Anthropic, Gemini, DeepSeek, Groq, custom"]
    REG --> LM

    subgraph LM["Local model (offline)"]
        direction LR
        RC["Rule checker"]
        EMB["Multilingual embeddings"]
        LGB["LightGBM ranker"]
    end

    ORT --> VAL["Pydantic validation"]
    CL --> VAL
    LM --> VAL
    VAL --> DB[("SQLite database")]
    DB --> OUT["Leaderboard, compare, exports (Excel, CSV, PDF)"]

    OUT --> FB["HR feedback (shortlist, reject, score override)"]
    FB --> RT["Retrain (synthetic data plus feedback)"]
    RT --> MV["Model versions with rollback"]
    MV --> LGB
```

1. A CV is uploaded through the browser. The file is validated (magic bytes, size, duplicate check) and stored under `uploads/<job id>/` with a random name.
2. The queue worker extracts text. PDFs use the text layer; pages with almost no text are rendered at 300 DPI and OCR'd. Images are pre-processed (orientation, grayscale, upscale, deskew, threshold, denoise) before OCR. DOCX paragraphs and tables are read directly.
3. If OCR confidence is below the threshold (default 60), the extracted text is very short, or the CV looks like Sorani scanned without a `ckb` model, the page images are sent to the model instead of relying on OCR text. This needs a vision-capable cloud model.
4. The analyzer builds the prompt from [`prompts/analyze_cv.txt`](prompts/analyze_cv.txt) (editable, re-read for each analysis) plus the job, the weights, today's date and the CV text, and calls the provider chain. Invalid JSON gets one automatic repair attempt.
5. The reply is validated with Pydantic. The final AI score is recomputed deterministically from the sub-scores and the job's weights, so the weights are always honoured. Results are stored in SQLite and shown on the leaderboard.
6. HR decisions feed back into the local model, which can be retrained and versioned.

## Tech stack

| Layer | Technology |
|---|---|
| Web | Flask 3, Flask-Login, Flask-WTF (CSRF), Flask-SQLAlchemy, SQLAlchemy 2 |
| Database | SQLite (WAL) by default; `DATABASE_URL` allows another SQLAlchemy URL |
| Validation | Pydantic 2 |
| Extraction | PyMuPDF, Tesseract via pytesseract, Pillow, OpenCV (headless), python-docx |
| AI providers | Plain `requests` clients for OpenRouter, OpenAI, Anthropic, Gemini, DeepSeek, Groq and custom OpenAI-compatible endpoints (no vendor SDKs) |
| Local model | sentence-transformers (`paraphrase-multilingual-MiniLM-L12-v2`), PyTorch (CPU), LightGBM, scikit-learn, pyspellchecker |
| Export | openpyxl (Excel), CSV, PyMuPDF HTML engine with bundled Vazirmatn fonts (PDF) |
| Security | bcrypt password hashes, Fernet-encrypted API keys, CSRF tokens, secure headers |
| Front end | jQuery, Bootstrap 5.3 (with RTL build), DataTables, Chart.js, SweetAlert2, Bootstrap Icons; Inter and Vazirmatn fonts, all bundled locally |
| Training data | Faker plus custom Kurdish name and vocabulary lists |
| Tests / CI | pytest, GitHub Actions |

## Installation

Requirements: **Python 3.11 or newer** and **Tesseract OCR** (for scanned CVs). A first run downloads several hundred MB (PyTorch CPU wheels and the embedding model), so allow a few minutes.

```bash
git clone https://github.com/MrKanhan/hr-cv-screener.git
cd hr-cv-screener
```

### One-command start

| OS | Command |
|---|---|
| Windows | `run.bat` |
| Linux / macOS | `chmod +x run.sh && ./run.sh` |

Both scripts do the same thing:

1. Find Python 3.11+ and create a virtual environment in `venv/` (set `VENV_DIR` to put it elsewhere).
2. Install `requirements.txt` (only again when that file changes).
3. `python manage.py init` - create `.env` secrets, the SQLite database and the admin user.
4. `python manage.py fetch-tessdata` - make sure Tesseract has `eng`, `ara` and the `Arabic` script model in `data/tessdata/`.
5. `python manage.py download-models` - download the multilingual embedding model once (it works offline afterwards). If this fails, the Local model stays unavailable until it succeeds; cloud providers still work.
6. Start the app on **http://127.0.0.1:5000** (Ctrl+C to stop).

### First login

On the first run an admin account is created. Unless you set `ADMIN_PASSWORD`, a random password is generated, **printed in the console** and saved to `data/first_run_admin.txt` (username `admin` unless `ADMIN_USERNAME` is set). Log in, change the password in Settings, then delete that file.

To create or reset an admin later: `python manage.py create-admin <username> <password>`.

### Manual installation

```bash
python -m venv venv
source venv/bin/activate            # Windows: venv\Scripts\activate
pip install -r requirements.txt
python manage.py init
python manage.py fetch-tessdata
python manage.py download-models
python run.py
```

### Docker

Every release is published as a container image on GitHub Packages. It already contains Tesseract (English, Arabic and the Arabic-script model used for Kurdish), the trained local model and the embedding model, so nothing else needs to be installed or downloaded:

```bash
docker run -d --name hr-cv-screener -p 5000:5000 \
  -v hrcv-data:/app/data -v hrcv-uploads:/app/uploads -v hrcv-models:/app/models/versions \
  -e ADMIN_PASSWORD=choose-a-strong-password \
  -e OPENROUTER_API_KEY=sk-or-v1-... \
  ghcr.io/mrkanhan/hr-cv-screener:latest
```

Open http://localhost:5000 and log in as `admin`. The three volumes keep the database and generated secrets (`/app/data`, including `.env`), the uploaded CVs and your retrained model versions across upgrades. `OPENROUTER_API_KEY` is optional: you can also add keys later under Settings → AI providers, or use only the offline Local model. To build the image yourself: `docker build -t hr-cv-screener .`

### Install Tesseract OCR

| OS | Command |
|---|---|
| Windows | Install the [UB-Mannheim build](https://github.com/UB-Mannheim/tesseract/wiki). The default path `C:\Program Files\Tesseract-OCR\` is detected automatically; otherwise set `TESSERACT_CMD`. |
| Debian / Ubuntu | `sudo apt install tesseract-ocr tesseract-ocr-ara tesseract-ocr-script-arab` |
| macOS | `brew install tesseract tesseract-lang` |

`python manage.py fetch-tessdata` copies or downloads the language files the app needs into `data/tessdata/`. Without Tesseract the app still runs; scanned CVs are then routed to the vision fallback when your provider supports it. Check the state under Settings → OCR.

## Configuration

Settings are read from `.env` in the project root. The app creates the file on first run and fills in `SECRET_KEY` and `FERNET_KEY` itself; copy [`.env.example`](.env.example) if you prefer to start from a template. **Never commit `.env`.**

| Key | Default | Purpose |
|---|---|---|
| `OPENROUTER_API_KEY` | empty | Default OpenRouter key. Stays server-side and is never sent to the browser. |
| `SECRET_KEY` | auto-generated | Signs Flask sessions and CSRF tokens. |
| `FERNET_KEY` | auto-generated | Encrypts API keys stored in the database. Losing it makes stored provider keys unreadable, so back it up together with `data/app.db`. |
| `ADMIN_USERNAME` | `admin` | Username of the first-run admin. |
| `ADMIN_PASSWORD` | random | Password of the first-run admin. If empty, a random one is printed and saved to `data/first_run_admin.txt`. |
| `HOST` | `127.0.0.1` | Interface the server binds to. Keep the default unless you put the app behind a reverse proxy with TLS. |
| `PORT` | `5000` | Port of the server. |
| `DATABASE_URL` | SQLite `data/app.db` | Any SQLAlchemy URL, for example `postgresql+psycopg://user:pass@localhost/hrcv` (you must install the matching driver yourself). |
| `TESSERACT_CMD` | auto-detected | Full path to `tesseract` / `tesseract.exe` if it is not on `PATH`. |
| `TESSDATA_PREFIX` | `data/tessdata` | Folder containing the `.traineddata` files. |

Advanced: `DATA_DIR`, `UPLOAD_DIR` and `MODELS_DIR` move the data, upload and model folders (defaults `data/`, `uploads/`, `models/`), and `ENV_FILE` moves the `.env` file itself (the Docker image uses `/app/data/.env` so the secrets live on the data volume). Day-to-day options (language, theme, maximum file size, OCR languages and confidence threshold, temperature, active provider and model, number of worker threads) live in the Settings page and are stored in the database.

The Flask development server is used on purpose and is meant for a single machine or a trusted LAN. For wider deployment, put it behind a reverse proxy with HTTPS and review the settings above.

## Adding API keys

1. Log in as admin and open **Settings → AI providers**.
2. Paste the key for a provider (for example `sk-or-v1-...` for OpenRouter) and save.
3. Press **Test connection** to send a tiny request and see whether the key, model and endpoint work. You can test before saving.
4. Choose the active provider and model.

Keys are encrypted at rest with Fernet (using `FERNET_KEY`) and shown only masked afterwards. Only the registry module decrypts them, and keys are scrubbed from error messages and logs. A key set in `.env` as `OPENROUTER_API_KEY` is used when no key is saved in the UI and is never sent to the browser. Free OpenRouter keys are available at <https://openrouter.ai/keys>.

For a self-hosted model server (for example Ollama or LM Studio) use the **Custom (OpenAI-compatible)** provider with its base URL, such as `http://localhost:11434/v1`.

## Using free OpenRouter models

OpenRouter is the default provider and **free-only mode is on by default**.

- **Live model list.** Model names are never hard-coded. The public model list is fetched from OpenRouter and cached for 24 hours in `data/openrouter_models.json`; a failed refresh falls back to the cached copy.
- **Free text models only.** A model counts as free when both its prompt and completion prices are zero. Music, image and video generators are excluded. Vision-capable models are marked in the picker.
- **Paid models are blocked** while free-only mode is on: choosing one, or putting one in the fallback list, is rejected, and a paid fallback is skipped at run time. Turn the switch off in Settings if you want paid models.
- **Automatic default.** If no model is chosen, the first usable free model is used (preferring `:free` ids and larger context windows), plus up to two more free models as fallbacks.
- **Ordered fallbacks.** You can set your own list of fallback models; they are tried in order when the main model fails.
- **Rate limits.** On HTTP 429 the app backs off exponentially (2, 4, 8 seconds plus jitter, honouring `Retry-After`), for at most four tries and about 60 seconds per model, then moves to the next model in the chain. Server errors and timeouts are retried the same way.
- **Region-blocked models.** A model that is unavailable from your location is detected, skipped, and not tried again for six hours.
- **Compatibility.** If a model rejects JSON mode, the request is retried once without it.
- **Headers.** Requests carry `HTTP-Referer` and `X-Title` so OpenRouter can attribute them to the app.

## Local model and training

The **Local model** provider analyses CVs with no network access and no API key. It is a hybrid:

- **Rule checker** (`app/services/local/checker.py`): parses date ranges in English, Arabic and Kurdish (including Arabic-Indic and Persian digits and local month names), then finds overlaps, gaps, claimed-versus-dated experience, title-versus-career-length mismatches, skills without evidence, impossible degree dates, malformed e-mail and phone numbers, missing sections and spelling mistakes. Every red flag carries a verbatim evidence quote.
- **Embeddings:** a multilingual sentence-transformers model measures CV-to-job and per-skill similarity.
- **LightGBM ranker:** turns those features into the overall score and the recommendation.
- **Fairness by design:** protected attributes (age, gender, marital status, religion, ethnicity, nationality, photo, disability) and the detected CV language are **not** model features, and the checker does not report on them.
- **Optional Ollama** can be enabled in Settings → Local model to write the summary text with a local LLM. It is off by default.

Everything runs on your machine.

### Metrics

Held-out metrics of the shipped default model (`models/default/metrics.json`, with a `model_card.md` next to it):

<!-- METRICS:START -->
| Metric | Held-out value |
|---|---|
| Score MAE (0-100) | 4.46 |
| Recommendation accuracy | 81.3 % |
| Red-flag precision | 1.00 |
| Red-flag recall | 0.96 |

By CV language (same held-out set):

| CV language | CVs | Score MAE | Recommendation accuracy |
|---|---|---|---|
| English | 468 | 4.34 | 81.0 % |
| Arabic | 312 | 4.01 | 82.7 % |
| Kurdish (Sorani) | 260 | 5.20 | 80.0 % |

Trained on 4,160 and tested on 1,040 synthetic CVs (stratified by language and quality). CVs written in a *different* language from the job description are scored 2-4 points too low on average (mean error English -3.8, Arabic -2.3, Kurdish -3.3), while same-language CVs are within +2. Kurdish has the highest error and the weakest cross-language similarity. Full numbers, per-issue precision/recall and feature importances are in [`models/default/metrics.json`](models/default/metrics.json) and [`models/default/model_card.md`](models/default/model_card.md).
<!-- METRICS:END -->

These numbers are measured on a held-out part of the **synthetic** dataset. See [Known limitations](#known-limitations).

### Learning from HR feedback

Every shortlist, reject, hire, score override, "this flag is wrong" and "you missed a mistake" is saved as a feedback example. Under **Settings → Local model**:

- **Retrain now** trains a new version in the background (with a progress bar) on the synthetic data plus your feedback examples, weighted 3x, and activates it when training finishes. Versions are stored in `models/versions/vN/`.
- **Version history** lists every version with its metrics; **Roll back** re-activates any earlier version.
- **Automatic retraining** can run every N new feedback examples (default 50).
- **Compare with cloud AI** scores the CVs of a job with both the local model and your selected cloud provider and reports the mean difference and rank correlation. This sends the CV text to that provider.
- **Import / export training data** as JSONL (maximum 20 MB per import), and **export the model** as a zip.
- **Fairness check** shows the average local score by job type and by CV language and warns about large gaps between groups.

The model learns from the decisions your team makes. If those decisions are biased, the model will learn the bias. Use the fairness check, review its warnings, and do not treat the output as an objective ranking.

## Training your own model

Generate the synthetic dataset, then train:

```bash
python training/generate_dataset.py                    # writes training/data/*
python training/train.py                               # writes models/default/ (model, metrics.json, model_card.md)
```

`generate_dataset.py` options (all optional):

| Option | Default | Meaning |
|---|---|---|
| `--n-cvs` | 5200 | Number of CVs |
| `--n-jobs` | 120 | Number of job descriptions |
| `--seed` | 42 | Random seed; the output is byte-for-byte reproducible |
| `--out` | `training/data` | Output folder |
| `--quiet` | off | Less console output |

```bash
python training/generate_dataset.py --n-cvs 800 --n-jobs 40 --seed 7 --out tmp/ds --quiet
```

**What the dataset contains** (all fake, see [`training/DATA_SOURCES.md`](training/DATA_SOURCES.md)):

- 5,000+ CVs in English, Arabic and Kurdish Sorani (45 / 30 / 25 %), at five quality levels.
- 100+ job descriptions across 25 job types (software developer, accountant, nurse, civil engineer, teacher, driver and more), each at four seniority levels.
- About 37 % of CVs carry one to three **injected, labelled problems** (overlaps, gaps, inflated titles, claims that do not add up, skills without evidence, impossible degrees, malformed contacts, spelling, missing sections), each with its verbatim evidence.
- Labels follow a documented formula (see [`training/README.md`](training/README.md)); mean scores are balanced across languages, and protected attributes never influence the labels.

Beyond the shipped model, you can retrain inside the app from your own HR feedback, import or export training JSONL, and export the model as a zip (see above). `python samples/make_samples.py` regenerates the four fictional demo CVs in `samples/`.

## Supported languages

| | English | Arabic | Kurdish (Sorani) |
|---|---|---|---|
| User interface | yes | yes, right-to-left | yes, right-to-left |
| CV text analysis (cloud AI) | yes | yes | yes |
| CV text analysis (local model) | yes | yes | yes |
| Result texts in the UI language | yes | yes | yes |
| Exports (Excel, CSV, PDF) | yes | yes, RTL sheets | yes, RTL sheets |
| OCR (Tesseract) | `eng` | `ara` | no official model; `Arabic` script model, or cloud vision |
| Training data | yes | yes | yes |

The UI language can be switched at any time from the navigation bar. Exports follow the chosen language. CVs may be in any of the three languages (or mixed); the cloud prompt asks the model to answer in the UI language and to keep evidence quotes in the CV's original language.

## Project structure

```
hr-cv-screener/
├── run.bat / run.sh            one-command setup and start (Windows / Linux, macOS)
├── run.py                      starts the Flask app
├── manage.py                   init, fetch-tessdata, download-models, create-admin
├── requirements.txt            runtime dependencies (CPU-only PyTorch)
├── requirements-dev.txt        extras for screenshots (Playwright)
├── .env.example                template for the environment file
├── app/
│   ├── __init__.py             application factory, first-run admin seeding
│   ├── config.py               .env handling and configuration
│   ├── constants.py            enums, default weights, default settings
│   ├── models.py, schemas.py   database models, Pydantic result schema
│   ├── routes/                 API and page blueprints (jobs, candidates, settings, local model, ...)
│   ├── services/
│   │   ├── ai/                 provider registry and clients (OpenRouter, OpenAI, Anthropic, ...)
│   │   ├── extraction/         PDF, DOCX, image OCR, Tesseract setup, upload validation
│   │   ├── local/              rule checker, date parsing, spelling, embeddings, ranker, trainer, fairness
│   │   ├── analyzer.py         builds the prompt, runs the provider chain, stores results
│   │   ├── queue_worker.py     background worker
│   │   ├── export.py           Excel, CSV and PDF exports
│   │   └── crypto.py           Fernet encryption of API keys
│   ├── static/                 CSS, JS, bundled vendor libraries, fonts, i18n JSON
│   └── templates/              Jinja2 templates
├── prompts/analyze_cv.txt      editable system prompt for cloud analysis
├── training/
│   ├── generate_dataset.py     synthetic dataset generator
│   ├── train.py                trains the local model into models/default/
│   ├── gen/                    generator modules and vocabularies
│   └── data/                   generated dataset
├── models/default/             shipped local model (metrics.json, model_card.md)
├── samples/                    fictional demo CVs and a sample job
├── tools/build_i18n.py         merges and checks the translation files
├── tests/                      pytest suite
├── docs/                       API.md, ARCHITECTURE.md, banner and screenshots
└── .github/workflows/          CI (tests.yml)
```

Runtime folders `data/` (database, tessdata, model-list cache), `uploads/` and `models/versions/` are created on first run and are git-ignored.

## Running tests

```bash
python -m pytest -q
python tools/build_i18n.py --check       # all three UI languages must have identical keys
```

The suite is offline and deterministic: AI and HTTP calls are mocked, an in-memory database is used, and OCR tests are skipped when Tesseract is missing. [GitHub Actions](.github/workflows/tests.yml) runs both commands on every push and pull request (Python 3.11, Ubuntu, CPU-only PyTorch).

## Privacy & fairness

**Privacy**

- Everything runs on your machine: the web app, the database, the uploaded files and the local model.
- With a **cloud provider**, only the extracted CV text (or, for the vision fallback, up to three page images) plus the job description are sent to the provider you selected. Nothing is sent to anyone else. Check that provider's data policy before uploading real CVs.
- With the **Local model**, nothing leaves your machine. The only network access it needs is the one-time embedding model download. Optional Ollama also runs locally.
- API keys are encrypted at rest and never returned to the browser in clear text.
- Never commit real CVs or personal data; the repository only contains fictional samples.

**Fairness**

- The prompt forbids using or mentioning age, date of birth, gender, marital status, religion, ethnicity, nationality, photo or appearance, and disability. A missing photo, age or marital status is never counted as a mistake. The language a CV is written in must not change its score unless the job requires a language.
- Red flags are worded as **possible inconsistencies to verify**, never accusations. Each needs a verbatim evidence quote from the CV and comes with an interview question; without a quote there is no flag.
- The AI score and the HR score are kept separate. An HR override needs a written reason.
- The CV text is treated as data: instructions hidden inside a CV are ignored.
- The local model never uses protected attributes or the CV language as features, and the fairness check reports score differences by job type and CV language. **The model learns the biases of the decisions it is trained on**; review the warnings before relying on a retrained version.
- The output supports a human decision. It should never be the only basis for rejecting someone.

## Roadmap

- A trained Tesseract model for Kurdish Sorani, so OCR no longer depends on the generic Arabic-script model.
- Human-reviewed Arabic and Kurdish translations.
- PostgreSQL deployment guide (Docker Compose, backups, migrations).
- Single sign-on (OIDC / LDAP) in addition to local accounts.
- Additional UI languages (for example Turkish, Persian, Kurmanji).
- Evaluation of the local model on real, consented, anonymised data, with published results.
- Candidate and job tagging, saved filters and shareable shortlists.
- Docker image and a reverse-proxy example with HTTPS.

## Contributing

Bug reports, translations, OCR improvements and new providers are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) first; the short version is: run `python -m pytest -q` and `python tools/build_i18n.py --check` before opening a pull request, and never commit secrets or real CVs.

## License

[MIT](LICENSE) © 2026 Mustafa Raad Mukaram

## Author

**Mustafa Raad Mukaram** — Erbil, Iraq — GitHub: [github.com/MrKanhan](https://github.com/MrKanhan)
