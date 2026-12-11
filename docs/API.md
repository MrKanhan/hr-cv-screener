# HTTP API & page routes (authoritative contract for backend routes ↔ frontend)

* All `/api/*` endpoints return JSON (UTF-8). Errors: `{"error": "<message>"}` with a 4xx/5xx status (`security.api_error`).
* Auth: Flask-Login session cookie. Not logged in → API `401`, pages redirect to `/login`. Roles: `admin`, `hr`.
  **Admin-only** = users, settings writes, providers, local-model operations. Everything else = any logged-in user.
* CSRF: every non-GET request must send header `X-CSRFToken` (value from `<meta name="csrf-token">`).
  The login form uses the normal hidden field `csrf_token`.
* Timestamps: ISO-8601 UTC strings (`"2026-12-11T20:15:00"`). Scores: floats 0-100 (1 decimal).
* "effective score" = `hr_score` if set else `ai_score`. Both are always returned.

## Pages (server-rendered shells; data comes from the API through jQuery)
| URL | Template | Notes |
|---|---|---|
| `GET /login`, `POST /login` | `auth/login.html` | form POST (username, password, csrf_token); `GET /logout` |
| `GET /` | `dashboard.html` | |
| `GET /jobs` | `jobs/list.html` | |
| `GET /jobs/new`, `GET /jobs/<id>/edit` | `jobs/form.html` | |
| `GET /jobs/<id>` | `jobs/detail.html` | upload zone + live queue + leaderboard + filters + export + compare |
| `GET /jobs/<id>/compare?ids=1,2,3` | `candidates/compare.html` | 2-4 ids |
| `GET /candidates/<id>` | `candidates/detail.html` | radar chart, skills chips, flags, text + file preview, HR actions |
| `GET /settings` | `settings/index.html` | tabs: General, AI providers, OCR, Local model, Users (admin only) + My account (change own password) and Privacy (everyone; hr users see only these two) |
All templates `{% extends "base.html" %}`. `base.html` (owner: frontend) provides the sidebar, navbar, language switcher,
theme toggle, toasts and loads vendor assets from `static/vendor/`. Page routes live in the same blueprint modules
that own the APIs (`routes/dashboard.py` etc.) and only call `render_template(name, **ids)` – data is fetched by JS.

## Auth / users  (`routes/auth.py`)
* `GET|POST /login`, `GET /logout`
* `GET /api/me` → `{id, username, role}`
* `GET /api/users` (admin) → `[{id, username, role, active, created_at, last_login}]`
* `POST /api/users` (admin) `{username, password, role}` → user · `PUT /api/users/<id>` `{role?, active?}` · `DELETE /api/users/<id>` (not yourself)
* `POST /api/users/<id>/password` `{password}` (admin, or the user themself)

## Settings & providers  (`routes/settings.py`, admin for writes)
* `GET /api/settings` → all keys of `constants.DEFAULT_SETTINGS` (+ `"languages": {"en": "English", ...}`) · `PUT /api/settings` `{<any keys>}` → full settings.
  `language` is also writable by any logged-in user (language switcher). Validate types/ranges (e.g. `max_file_mb` 1-100, `temperature` 0-2, `max_workers` 1-8, `theme` light|dark|auto, `language` en|ar|ckb).
* `GET /api/providers` → `{"active": {"provider","model","free_only","fallback_models"}, "providers": [{"name","label","needs_key","needs_base_url","default_model","supports_vision","configured": bool,"key_masked": "sk-or-...a1b2"|"","base_url","model","env_key": bool}]}`
  (`env_key` = true for openrouter when OPENROUTER_API_KEY comes from .env; the key itself is never sent.)
* `PUT /api/providers/<name>` `{api_key?, base_url?, model?}` – empty string `api_key` keeps the old key; `{"clear_key": true}` removes it.
* `POST /api/providers/<name>/test` → `{ok: bool, message: str}` (uses stored/entered config; optional body overrides `{api_key, base_url, model}` for testing before saving)
* `GET /api/providers/openrouter/models?refresh=0|1[&free_only=0|1]` (optional `free_only` overrides the saved switch so the UI can preview it) → `{"free_only": bool, "models": [{"id","name","vision","free","context_length"}], "fetched_at"}` (free text models only while `free_only`; with it off all text models, paid ones flagged `free:false`)
* `PUT /api/providers/active` `{provider, model, free_only?, fallback_models?: [ids]}` → active block. With `free_only` true and a paid model (selected or in `fallback_models`, unknown ids count as paid) → `400 {"error": "prov.paid_blocked"}` (the error is an i18n key; the UI translates it). `PUT /api/settings` applies the same check when it changes `active_*`, `free_only` or `fallback_models`.
* All `/api/providers*` and `/api/ocr/status` are admin-only (403 for hr). `POST /api/providers/<name>/test` always answers 200 `{ok, message}`; keys are scrubbed from `message`. `PUT /api/settings` answers 400 for unknown keys / out-of-range values and 403 when a non-admin sends anything but `language`.
* `GET /api/ocr/status` → `{tesseract: bool, version, langs_requested, langs_resolved, langs_available: [..], note}` (for the Settings → OCR tab)

## Jobs  (`routes/jobs.py`)
Job object: `{id, title, department, location, employment_type, required_years, required_skills:[str], nice_skills:[str], education_req, languages_req:[str], description, weights:{skills,experience,education,languages,cv_quality}, status:"active"|"archived", created_at, updated_at}`
(weights must be integers summing to 100 → else `400`).
* `GET /api/jobs?status=active|archived|all` → `[{...job, candidate_count, done_count, queued_count, failed_count, avg_score, top_score}]`
* `POST /api/jobs` · `GET /api/jobs/<id>` (job + `counts`) · `PUT /api/jobs/<id>` · `DELETE /api/jobs/<id>` (also deletes files) · `POST /api/jobs/<id>/archive` `{archived: bool}`
* `POST /api/jobs/<id>/purge` → removes all its CVs + files, keeps the job → `{removed: n}`
* `POST /api/jobs/<id>/upload` multipart, field `file` (the UI sends ONE file per request, several requests in parallel, so each file has its own progress bar)
  → `201 {candidate: {id, original_name, status}}` | `400/409/413/415 {error, reason}` where reason ∈ `too_large, empty, unsupported_type, corrupt, duplicate`. Validates by magic bytes + `max_file_mb`; sha256 duplicate per job → 409; stores `uploads/<job_id>/<random hex>.<ext>`; enqueues the candidate.
* `POST /api/jobs/<id>/reanalyze` `{only_failed?: bool}` → `{queued: n}` (keeps raw_text, no OCR repeat)
* `GET /api/jobs/<id>/status` (polled every 2–3 s) → `{"queue": {"queued","extracting","analyzing","done","failed","total"}, "candidates": [{"id","status","progress","error","name"}], "worker": {...}}`
* `GET /api/jobs/<id>/leaderboard?min_score=&recommendation=&high_flags=0|1&skill=&q=&hr_status=` → 
  `{"rows": [Row], "total": n}` sorted by effective score desc, then id; **only `status=done`** rows (others appear via `/status`). Row:
  `{id, rank, name, original_name, email, current_title, total_years, cv_language, ai_score, hr_score, score (effective), recommendation, confidence, red_flag_count, max_severity: "none"|"low"|"medium"|"high", missing_required_count, matched_skills:[str], missing_skills:[str], hr_status, provider, model}`
  `skill` matches (case-insensitive substring) against matched skills; `high_flags=1` → max_severity == high.
* `GET /api/jobs/<id>/export.xlsx?lang=en` and `export.csv` – same filters as the leaderboard; headers translated by `lang` (en/ar/ckb); xlsx RTL sheet view for ar/ckb; csv UTF-8 with BOM.

## Candidates  (`routes/candidates.py`)
* `GET /api/candidates/<id>` → `{id, job: {id,title,required_skills,nice_skills,weights}, original_name, file_type, mime, size_bytes, status, progress, error, attempts, created_at, analyzed_at, provider, model_used, analysis_lang, ocr_meta, hr_status, hr_score, hr_score_reason, notes, ai_score, score, analysis: <CVAnalysis dict or null>, rank, total_done}`
* `GET /api/candidates/<id>/file` → original bytes inline with correct mimetype (PDF/image preview). Path-safe; auth required.
* `GET /api/candidates/<id>/text` → `{text, ocr_meta}`
* `POST /api/candidates/<id>/retry` · `POST /api/candidates/<id>/reanalyze` → `{status:"queued"}`
* `DELETE /api/candidates/<id>` (removes the file from disk)
* `POST /api/candidates/<id>/status` `{hr_status: new|shortlisted|rejected|hired}` → records Feedback (shortlist/reject/hire) via `local.feedback.record_feedback`
* `POST /api/candidates/<id>/notes` `{notes}`
* `POST /api/candidates/<id>/score-adjust` `{score: 0-100, reason: non-empty}` → sets hr_score/hr_score_reason (AI score unchanged) + Feedback `score_adjust`; `{clear: true}` removes the adjustment
* `POST /api/candidates/<id>/feedback` `{type: "flag_wrong"|"mistake_missed", index?: int, detail?: str}` → Feedback row (HR says a red flag is wrong / a mistake was missed)
* `GET /api/candidates/<id>/report.pdf?lang=en` → single-candidate PDF report (Arabic/Kurdish rendered correctly)
* `GET /api/compare?ids=1,2,3` (2-4, same or different jobs) → `{"candidates": [<candidate detail subset: id,name,score,ai_score,hr_score,sub_scores,matched_skills,missing_required_skills,strengths,weaknesses,red_flags,mistake_count,recommendation,total_years,current_title,job_title>]}`

## Dashboard  (`routes/dashboard.py`)
* `GET /api/dashboard` → `{"totals": {"jobs","active_jobs","cvs_total","cvs_processed","cvs_queue","cvs_failed","avg_score","shortlisted"}, "score_distribution": [{"job_id","job_title","buckets":[0-39,40-59,60-79,80-100 counts]}], "recommendations": {"strong_hire":n,"interview":n,"maybe":n,"reject":n}, "missing_skills": [{"skill","count"}] (top 10), "activity": [{"id","action","params","created_at","user"}] (latest 20)}`

## Local model  (`routes/local_model.py`, admin; implemented against `app/services/local/*`)
* When `services/local/service.py` cannot be imported (or raises `LocalModelUnavailable`) every endpoint below answers `503 {"error": "local model not available", "available": false, "reason": "..."}`. Facade `LookupError` -> 404, `ValueError` -> 400. `POST compare` also validates `job_id` (404 when the job does not exist). Import limit: 20 MB (413).
* `GET /api/local-model/status` → `{"available": bool, "reason": str|null, "active_version": {...}|null, "feedback": {"total": n, "pending": n, "by_type": {...}}, "auto_retrain": bool, "auto_retrain_every": n, "embedding_model": str, "ollama": {"available": bool, "models": [...]}}`
* `POST /api/local-model/retrain` → `{task_id}` · `GET /api/tasks/<id>` → `{id, kind, status: running|done|failed, progress, message, result}`
* `GET /api/local-model/versions` → `[{id, version, kind, created_at, n_synthetic, n_feedback, is_active, metrics}]` · `POST /api/local-model/versions/<id>/activate` (roll back)
* `POST /api/local-model/compare` `{job_id, candidate_ids?: [..]}` → `{task_id}`; task result = `{"rows": [{candidate_id, name, local_score, cloud_score, diff, local_rec, cloud_rec}], "mean_abs_diff", "rank_correlation", "cloud_model"}`
* `GET /api/local-model/fairness` → `{"by_job_type": [{"label","n","mean","std"}], "by_cv_language": [{"label","n","mean","std"}], "warnings": [str]}`
* `GET /api/local-model/export-training` (JSONL download of the feedback examples) · `POST /api/local-model/import-training` (multipart `file`, JSONL) · `GET /api/local-model/export-model` (zip of the active version)
* `PUT /api/local-model/auto-retrain` `{enabled: bool, every: int}`

## i18n
Files `app/static/i18n/{en,ar,ckb}.json` – flat dot-keys (`"jobs.title": "..."`), IDENTICAL key sets in all three
(a test enforces it, and that every `data-i18n*` key used in templates/JS exists). Use `data-i18n="key"`,
`data-i18n-placeholder`, `data-i18n-title`; dynamic strings via `t('key', {param})`. API enums are translated through keys
like `rec.strong_hire`, `sev.high`, `status.queued`, `hr.shortlisted`, `flag.date_overlap`, `mistake.spelling`.

## Implementation notes (routes-core: auth, dashboard, jobs, candidates, api, export)
* `GET /api/jobs` without `status` returns **all** jobs (active + archived); pass `status=active` for the active ones.
* Leaderboard `rank` is the **absolute** position among all done candidates of the job (it does not change when filters
  hide rows), so it equals `rank` in `GET /api/candidates/<id>`. `name` falls back to the file name stem.
* `GET /api/jobs/<id>/status` lists every candidate of the job (cheap column-only query), not only the unfinished ones.
* Upload errors: `{error, reason}`; a duplicate also carries `candidate_id` of the existing CV. Status codes: too_large 413,
  empty 400, corrupt 400, unsupported_type 415, duplicate 409. Stored name = random 32-hex + extension (by magic bytes).
* Reanalyze (job or single candidate) keeps `raw_text`; the worker re-extracts only when `raw_text` is empty (failed CVs).
  `POST /api/candidates/<id>/retry|reanalyze` on a CV that is currently `extracting|analyzing` -> `409`.
* Responses: job delete/candidate delete `{ok:true}`; purge `{removed:n}`; `status` and `score-adjust` return the full
  candidate detail; `notes` returns `{notes}`; `feedback` returns `201 {ok, id}`. Setting the same `hr_status` twice
  records no second Feedback row. Candidate detail also has a convenience `name` field.
* Users: `PUT /api/users/<id>` refuses to demote/deactivate the last active admin or to deactivate yourself;
  usernames are `[A-Za-z0-9_.@-]{3,80}` (case-insensitive unique); passwords >= 8 characters.
* Exports neutralise spreadsheet formula injection (cells starting with `= + - @` get a leading apostrophe).
* PDF report: rendered with PyMuPDF's HTML engine (Story) + bundled Vazirmatn fonts instead of reportlab, because
  Vazirmatn has no presentation-form glyphs for the Kurdish letters (ڕ ڵ ێ ە) so `arabic_reshaper` + reportlab cannot
  join them; MuPDF shapes (HarfBuzz) and reorders bidi text itself.
* `GET /api/tasks/<id>` lives in `routes/api.py` (reads `models.TaskRun`).
