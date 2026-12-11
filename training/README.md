# Synthetic training data for the Local Model

`training/generate_dataset.py` builds a 100 % synthetic, labelled dataset of job descriptions and CVs in English,
Arabic and Kurdish (Sorani). Another component (`training/train.py`) uses it to train the learning-to-rank model.
For where the data comes from and the licences, see `DATA_SOURCES.md`.

## How to generate

```bash
# from the project root (defaults: --n-cvs 5200 --n-jobs 120 --seed 42 --out training/data)
python training/generate_dataset.py
python training/generate_dataset.py --n-cvs 800 --n-jobs 40 --seed 7 --out /tmp/ds --quiet
python -m pytest tests/test_dataset.py -q -p no:cacheprovider
```

The full default run takes about 10 s and needs only the Python standard library plus `Faker`. The output depends only
on `--seed`, `--n-cvs` and `--n-jobs`: re-running gives byte-identical files (the gzip files are written with
`mtime=0`). Each CV uses its own RNG streams, derived as `sha256(seed|index|stream)`.

| File | Content |
|---|---|
| `jobs.jsonl` / `jobs.jsonl.gz` | One job per line: the `Job.to_dict()` keys (`title, department, location, employment_type, required_years, required_skills, nice_skills, education_req, languages_req, description, weights`) plus `id` (`job_001`…), `lang`, `job_type`, `seniority`, `required_skill_ids`, `nice_skill_ids` |
| `cvs.jsonl` / `cvs.jsonl.gz` | One labelled CV per line (schema below) |
| `cvs_sample.jsonl` | The first 50 CV rows, for quick inspection |
| `stats.json` | Counts per language, quality, recommendation and job type; label mean and std per language and per quality; injected-issue rates per code |

## CV row schema (see docs/ARCHITECTURE.md, plus extra keys)

```json
{"id": "cv_000001", "lang": "en|ar|ckb", "job_id": "job_007", "job_type": "nurse", "cv_job_type": "nurse",
 "quality": "excellent|good|average|weak|unrelated", "cross_language": false,
 "cv_text": "...", "target_score": 83.5,
 "sub_scores": {"skills": 90.0, "experience": 100.0, "education": 100.0, "languages": 100.0, "cv_quality": 95.0},
 "recommendation": "strong_hire|interview|maybe|reject",
 "injected": [{"code": "date_overlap", "kind": "red_flag", "category": "date_overlap", "severity": "medium",
               "detail": "Two roles overlap by 5 months", "evidence": "Mar 2024 - Current",
               "related_evidence": ["Dec 2023 - Aug 2024"]}],
 "claims": {"claimed_years": 8, "true_years": 5.5},
 "latent": {"req_skill_coverage": 0.8, "relevant_years": 5.5, "...": "..."}, "ref_date": "2026-12-01"}
```

- `cv_job_type` is the job type the CV was written for. It differs from `job_type` only for `unrelated` CVs.
- `claims.claimed_years` is the number of years stated in the summary (`null` if none). `true_years` is the union of all dated roles, in years.
- `latent` holds the visible variables that the formula uses. It is for analysis only; it must never be a model input.

## Composition

| Aspect | Value |
|---|---|
| Languages | CVs EN/AR/CKB = 45/30/25 % (exact quotas). Jobs use the same split, and every job type appears in every language when `n_jobs >= 75`. |
| Job types | 25 types (software developer, accountant, HR officer, nurse, sales, civil engineer, teacher, IT support, marketing, driver, data analyst, pharmacist, graphic designer, customer service, project manager, electrician, procurement, admin assistant, mechanical engineer, translator, logistics, chef, legal officer, network engineer, receptionist). |
| Job variation | Each job has 4 seniority levels (junior/mid/senior/lead with 0–1 / 2–4 / 5–7 / 7–10 required years), 4–7 required and 2–4 nice-to-have skills, an education requirement, 1–3 required languages and one of several weight profiles. |
| Quality tiers | Stratified per language: excellent 15 %, good 25 %, average 25 %, weak 20 %, unrelated 15 %. An `unrelated` CV is a reasonable CV of a job type that is neither the job's type nor one related to it. |
| Cross-language pairs | 20 % of the pairs in every (language, tier) cell, e.g. an Arabic CV for an English job. |
| Injected problems | By tier: excellent 12 %, good 30 %, average 42 %, weak 55 %, unrelated 40 %. This gives about 37 % of all CVs, nearly the same in each language. A CV gets 1 problem (60 %), 2 (28 %) or 3 (12 %). |

## Label formula (`training/gen/labels.py`)

Labels are computed from the **final rendered CV**: the section texts are scanned after injection. Intended values are
not used. All inputs are things a careful reader can see in the CV.

**Skill credit.** Each job skill gets:
- 1.0 if it is mentioned in the experience bullets or the projects;
- 0.5 if it is only listed in the skills section;
- 0 otherwise.

Matching is case-insensitive and word-bounded for Latin text, and a plain substring test for Arabic script.

**Sub-scores (0–100):**
- `skills = 100 · (0.85 · mean(required credits) + 0.15 · mean(nice-to-have credits))`
- `experience = min(100, 70 + 15·y)` when the job requires 0 years, otherwise `100 · min(1, y / required_years)`.
  - `y` = relevant years, counted per month.
  - A month counts 1 for a role of the same type, 0.5 for a related type, 0 otherwise.
  - Overlapping roles are not counted twice.
- `education`:
  - 100 if the requirement is `any`.
  - 0 if no education section is present.
  - Otherwise `G(gap) · field_factor`, where `gap = rank(highest degree) − rank(required)`.
    - `G` = 100 if gap ≥ 0, 60 if −1, 30 if −2, 10 if lower.
    - `field_factor` = 1 if the degree field fits the job type (or the requirement is `any`/`high_school`), 0.8 if the field fits a related type, 0.5 otherwise.
- `languages = 100 · mean(credit per required language)`.
  - Credit by level: native / fluent (C2) / advanced (C1) = 1.0; working (B2) = 0.8; conversational (B1) = 0.6; basic (A2) = 0.3; not listed = 0.
- `cv_quality = structure points − mistake deductions`, clipped to 0–100.
  - Structure points (100 maximum): contact 15, summary 10, experience 20, at least 2 bullets per role on average 5, education 15, skills 15, languages 10, projects or certificates 10.
  - Deductions: spelling 4, grammar 5, formatting 6, invalid e-mail 8, invalid phone 8, missing contact 10. A missing section costs its structure points instead.

**Overall score:**

```
base    = weighted mean of the sub-scores with the job's weights (same as app.schemas.weighted_overall)
penalty = min(25, sum over injected items):  red flag  low 3 / medium 6 / high 10
                                             mistake   low 1 / medium 2 / high 4
target_score   = round(clip(base − penalty + N(0, 3), 0, 100), 1)
recommendation = strong_hire if ≥ 80, interview if 65–79.9, maybe if 45–64.9, reject if < 45
```

The noise is drawn from a separate RNG stream. `recommendation` is always derived from the rounded `target_score`.

**Result with the defaults (seed 42).** The full numbers are in `stats.json`.

| Tier | Mean target score |
|---|---|
| excellent | ≈ 91 |
| good | ≈ 76 |
| average | ≈ 58 |
| weak | ≈ 37 |
| unrelated | ≈ 27 |

The language means differ by less than 1 point.

## Injected problems and evidence

The codes are exactly `app/services/local/types.py: ISSUE_CODES`, with `kind` and `category` taken from there.

**Evidence rules:**
- `evidence` is the text that was inserted or changed, quoted verbatim from `cv_text`. Examples: the misspelled word, the overlapping date range, the "15 years of experience" phrase, the inflated title, the malformed e-mail, the unevidenced skill.
- Gap, overlap and degree-order items also carry `related_evidence`: the other date range involved.
- `evidence` is empty only for `missing_section` (a removed section) and `missing_contact` (the e-mail and phone are removed). `detail` names what is missing.
- For English, skill evidence matches case-insensitively in bullets. Bullets use lower-case forms of non-tool skills, e.g. "financial reporting".

**Clean CVs are truly clean.** The generator asserts all of the following for every CV without injected items:
- no gaps over 4 months and no overlaps between roles;
- exactly one valid e-mail and one valid phone;
- every listed skill is evidenced;
- a claimed number of years equals `floor(true_years)`;
- senior titles appear only after 5 cumulative years, lead titles after 8.5;
- degree dates are possible;
- no label words (excellent / weak / strong hire …, in all three languages) appear in any text.

## Text conventions (for the checker / train.py)

- **Reference date.** `REF_DATE = 2026-12-01`. "Present" means this month. `true_years`, gaps and claims are computed against it, so re-analysis must use `today = REF_DATE`.
- **Work dates** are always month-level. Formats:
  - EN: `Mar 2024`, `March 2024`, `03/2024`, `2024/03`.
  - AR: Levantine/Iraqi months (`آذار 2024`) and Egyptian months (`مارس 2024`).
  - CKB: Sorani months (`ئازار 2024`).
  - "Present" words: `Present/Current/Now`, `الآن/حتى الآن/حاليا`, `ئێستا/هەتا ئێستا`.
- **Education dates** may be year-only (`2014 – 2018`).
- **Digits.** AR uses Latin or Arabic-Indic digits (`٠١٢…`). CKB uses Latin, Arabic-Indic or Persian (`۰۱۲…`) digits.
- **Technical skills** (tools such as Python, Excel, AutoCAD) are written in Latin script in every language. Other skills are translated.
- **Section headings** are in the CV's language. Each one has 1–4 variants, for example `Experience / Work Experience / Professional Experience`, `الخبرات العملية / الخبرة العملية`, `ئەزموونی کار / ئەزموونی پیشەیی`. The headings for projects, certificates and personal details have the same kind of variants.
- **Layouts.** The section order, separators (underlines, upper-case headings), bullet glyphs, date placement and skills layout (list, pipes, comma line, grouped) all vary by CV.
- **Contacts.** Phones use Iraqi mobile formats (`0750 123 4567`, `+964 770 123 4567`, `+9647701234567`, …). A few EN CVs use US 555-01xx or UK 07700 900xxx numbers. E-mails use only the non-routable domains `example.com/.net/.org`, `mail.test`, `inbox.test` and `mail.example`.

## Protected attributes

Some CVs show a personal-details block:

| Item | Share of CVs |
|---|---|
| Date of birth | 25 % |
| Marital status | 20 % |
| Nationality | 15 % |
| Gender | 8 % |

These values come only from the CV's *identity* RNG stream. That stream also chooses the name, contacts, address and native language, and none of it is used by the label code:
- `extract_facts` never reads these fields.
- `compute_labels` raises `ValueError` if a protected key (`dob, age, gender, marital, nationality, religion, photo, disability, lang, cv_language, name`) reaches it.

The date of birth is placed about 18 years before the first education entry, so that it looks plausible. The CV language is not an input either.

`tests/test_dataset.py` regenerates CVs with different date of birth, marital and nationality values and checks that the labels stay the same.
