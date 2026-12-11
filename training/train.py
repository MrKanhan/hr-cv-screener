"""Train the shipped default model of the Local Model provider on the synthetic dataset.

    python training/train.py                       # featurise (cached) + train + evaluate -> models/default/
    python training/train.py --refeaturize         # ignore the feature cache
    python training/train.py --workers 1           # encode in one process (default: 2 processes)

Steps
  1. Load training/data/cvs.jsonl (or cvs.jsonl.gz) and jobs.jsonl.
  2. Rule checker + features (app/services/local/features.py - the same module the app uses) for every CV, with
     today = the dataset's ref_date (2026-12-01), so "Present" ranges and gaps match the labels. All texts are
     embedded once in large batches first (deduplicated), then features are computed through a primed cache.
     Label-only keys (target_score, sub_scores, recommendation, injected, claims, latent, quality, cv_job_type,
     cross_language, ref_date, lang) are NEVER features; lang/quality/cross_language are kept for evaluation only.
  3. Stratified hold-out split by language x quality (20 %, seed 42).
  4. LightGBM score regressor + recommendation classifier (app/services/local/ranker.py).
  5. Evaluation on the hold-out set (MAE, recommendation accuracy, per language / quality, red-flag precision and
     recall of the rule checker against the injected labels) and models/default/{metrics.json, model_card.md,
     feature_schema.json, synthetic_features.npz}.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.local import features as F                       # noqa: E402
from app.services.local.checker import run_checks                   # noqa: E402
from app.services.local.embeddings import MODEL_NAME, Embedder      # noqa: E402
from app.services.local.ranker import REC_ORDER, evaluate, fit      # noqa: E402
from app.services.local.types import ISSUE_CODES, RED_FLAG_CODES    # noqa: E402

REF_DATE = date(2026, 12, 1)
LABEL_ONLY_KEYS = ("latent", "quality", "cv_job_type", "cross_language", "ref_date", "target_score", "sub_scores",
                   "recommendation", "injected", "claims", "lang", "job_type")
CACHE_FILE = "synthetic_features.npz"
LANGS = ("en", "ar", "ckb")
QUALITIES = ("excellent", "good", "average", "weak", "unrelated")


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


# ------------------------------------------------------------------------------------------------ data
def _read_jsonl(path: Path) -> list[dict]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def load_dataset(data_dir: Path) -> tuple[list[dict], dict[str, dict]]:
    cvs = data_dir / "cvs.jsonl"
    if not cvs.exists():
        cvs = data_dir / "cvs.jsonl.gz"
    jobs_p = data_dir / "jobs.jsonl"
    if not jobs_p.exists():
        jobs_p = data_dir / "jobs.jsonl.gz"
    rows = _read_jsonl(cvs)
    jobs = {j["id"]: j for j in _read_jsonl(jobs_p)}
    return rows, jobs


def dataset_hash(rows: list[dict], jobs: dict[str, dict]) -> str:
    h = hashlib.sha256()
    for r in rows:
        h.update(f"{r['id']}|{r['job_id']}|{r.get('ref_date')}|{r['target_score']}|{r['recommendation']}\n".encode())
        h.update(r["cv_text"].encode("utf-8"))
    for jid in sorted(jobs):
        h.update(json.dumps(jobs[jid], sort_keys=True, ensure_ascii=False).encode("utf-8"))
    h.update(f"features-v{F.FEATURE_VERSION}".encode())
    return h.hexdigest()


def job_view(job: dict) -> dict:
    """Only the Job.to_dict() keys reach the features (no generator-internal ids)."""
    keys = ("title", "department", "location", "employment_type", "required_years", "required_skills",
            "nice_skills", "education_req", "languages_req", "description", "weights")
    return {k: job.get(k) for k in keys}


def row_today(r: dict) -> date:
    try:
        return date.fromisoformat(str(r.get("ref_date") or REF_DATE.isoformat()))
    except ValueError:
        return REF_DATE


# ------------------------------------------------------------------------------------------------ encoding
_W_MODEL = None


def _w_init(cache: str, threads: int) -> None:
    global _W_MODEL
    import torch
    torch.set_num_threads(threads)
    from sentence_transformers import SentenceTransformer
    _W_MODEL = SentenceTransformer(MODEL_NAME, cache_folder=cache, local_files_only=True, device="cpu")
    _W_MODEL.max_seq_length = 128


def _w_encode(texts: list[str]) -> np.ndarray:
    return np.asarray(_W_MODEL.encode(texts, batch_size=64, normalize_embeddings=True, convert_to_numpy=True,
                                      show_progress_bar=False), dtype=np.float32)


def encode_all(texts: list[str], cache: Path, workers: int) -> np.ndarray:
    """Encode unique texts with progress. Longest texts first so the time estimate is pessimistic."""
    order = sorted(range(len(texts)), key=lambda i: -len(texts[i]))
    shard = 1024
    shards = [order[i:i + shard] for i in range(0, len(order), shard)]
    out = np.zeros((len(texts), 384), dtype=np.float32)
    t0 = time.time()
    done = 0
    if workers <= 1:
        _w_init(str(cache), max(1, min(16, os.cpu_count() or 4)))
        it = (_w_encode([texts[i] for i in s]) for s in shards)
        pool = None
    else:
        import multiprocessing as mp
        threads = max(1, min(8, (os.cpu_count() or 4) // workers))
        pool = mp.get_context("spawn").Pool(workers, initializer=_w_init, initargs=(str(cache), threads))
        it = pool.imap(_w_encode, [[texts[i] for i in s] for s in shards])
    try:
        for s, vecs in zip(shards, it):
            out[s] = vecs
            done += len(s)
            el = time.time() - t0
            eta = el / done * (len(texts) - done)
            log(f"  encoded {done}/{len(texts)} texts ({done / max(el, 1e-6):.0f}/s, ~{eta / 60:.1f} min left)")
    finally:
        if pool is not None:
            pool.close()
            pool.join()
    return out


# ------------------------------------------------------------------------------------------------ features
def featurize(rows: list[dict], jobs: dict[str, dict], cache_dir: Path, workers: int) -> tuple[np.ndarray, list, int]:
    log(f"rule checker on {len(rows)} CVs (today = ref_date)")
    reports = []
    all_texts: dict[str, None] = {}
    t0 = time.time()
    for i, r in enumerate(rows):
        job = job_view(jobs[r["job_id"]])
        today = row_today(r)
        rep = run_checks(r["cv_text"], job, today)
        reports.append(rep)
        for t in F.collect_texts(job, r["cv_text"], rep, today):
            all_texts.setdefault((t or "").strip() or "-", None)
        if (i + 1) % 1000 == 0:
            log(f"  checked {i + 1}/{len(rows)}")
    texts = list(all_texts)
    log(f"checker done in {time.time() - t0:.0f}s; {len(texts)} unique texts to embed with {MODEL_NAME}")
    vecs = encode_all(texts, cache_dir, workers)
    emb = Embedder(cache_dir, cache_size=None)
    emb.prime(texts, vecs)

    class _Primed:
        """Primed cache only: a miss here would mean train/serve text extraction differs - fail loudly."""
        name = MODEL_NAME

        def encode(self, ts, show_progress=False):
            out = np.zeros((len(ts), 384), dtype=np.float32)
            for k, t in enumerate(ts):
                v = emb._cache.get((t or "").strip() or "-")
                if v is None:
                    raise RuntimeError(f"text was not pre-encoded: {t[:80]!r}")
                out[k] = v
            return out

    primed = _Primed()
    log("computing features")
    X = np.zeros((len(rows), len(F.FEATURE_NAMES)), dtype=np.float32)
    for i, (r, rep) in enumerate(zip(rows, reports)):
        feats = F.extract_features(job_view(jobs[r["job_id"]]), r["cv_text"], rep, primed, row_today(r))
        X[i] = F.to_vector(feats)
        if (i + 1) % 1000 == 0:
            log(f"  features {i + 1}/{len(rows)}")
    return X, reports, len(texts)


# ------------------------------------------------------------------------------------------------ red flags
def red_flag_eval(rows: list[dict], reports: list) -> tuple[dict, dict]:
    """Per CV, per code presence: checker findings vs injected labels. Returns (summary, per_code)."""
    tp, fp, fn = Counter(), Counter(), Counter()
    cat_tp = cat_fp = cat_fn = 0
    for r, rep in zip(rows, reports):
        pred = {f.code for f in rep.findings}
        true = {i["code"] for i in r.get("injected") or [] if i.get("code") in ISSUE_CODES}
        for c in ISSUE_CODES:
            if c in pred and c in true:
                tp[c] += 1
            elif c in pred:
                fp[c] += 1
            elif c in true:
                fn[c] += 1
        pc = {ISSUE_CODES[c][1] for c in pred if ISSUE_CODES[c][0] == "red_flag"}
        tc = {ISSUE_CODES[c][1] for c in true if ISSUE_CODES[c][0] == "red_flag"}
        cat_tp += len(pc & tc)
        cat_fp += len(pc - tc)
        cat_fn += len(tc - pc)

    def pr(a, b, c):
        p = a / (a + b) if a + b else None
        rc = a / (a + c) if a + c else None
        return (round(p, 4) if p is not None else None), (round(rc, 4) if rc is not None else None)

    per_code = {}
    for c, (kind, cat) in ISSUE_CODES.items():
        p, rc = pr(tp[c], fp[c], fn[c])
        per_code[c] = {"kind": kind, "category": cat, "precision": p, "recall": rc, "tp": tp[c], "fp": fp[c],
                       "fn": fn[c], "support": tp[c] + fn[c]}
    rf_tp = sum(tp[c] for c in RED_FLAG_CODES)
    rf_fp = sum(fp[c] for c in RED_FLAG_CODES)
    rf_fn = sum(fn[c] for c in RED_FLAG_CODES)
    mis = [c for c in ISSUE_CODES if c not in RED_FLAG_CODES]
    m_p, m_r = pr(sum(tp[c] for c in mis), sum(fp[c] for c in mis), sum(fn[c] for c in mis))
    rp, rr = pr(rf_tp, rf_fp, rf_fn)
    cp, cr = pr(cat_tp, cat_fp, cat_fn)
    summary = {"red_flag_precision": rp, "red_flag_recall": rr, "mistake_precision": m_p, "mistake_recall": m_r,
               "red_flag_category_precision": cp, "red_flag_category_recall": cr}
    return summary, per_code


# ------------------------------------------------------------------------------------------------ card
def _fmt(x, nd=2):
    return "–" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def write_model_card(path: Path, metrics: dict, rf_summary: dict, sims: dict, n_unique: int | None) -> None:
    m = metrics
    lines = [
        "# Local model – default version (v1)",
        "",
        "## What it is",
        "The offline \"Local model\" provider of HR CV Screener. A rule-based checker finds mistakes and possible "
        "inconsistencies; a multilingual sentence-embedding model (`" + MODEL_NAME + "`, 384 dimensions) measures "
        "how well CV chunks match the job description and the required skills (also across English, Arabic and "
        "Kurdish); a LightGBM regressor turns about 110 features into a 0–100 score and a LightGBM classifier "
        "predicts the recommendation (kept consistent with the score bands 80 / 65 / 45). Sub-scores are "
        "heuristics derived from the same features.",
        "",
        "Features never include protected attributes (age, gender, marital status, religion, ethnicity, "
        "nationality, photo, disability), the candidate's name or location, or the detected CV language / script "
        "(language is a proxy for ethnicity and nationality). A guard in `features.py` enforces this.",
        "",
        "## Training data",
        f"100 % synthetic: {m['dataset']['n_cvs']} CVs (EN/AR/CKB ≈ 45/30/25 %) for 120 job descriptions of 25 job "
        "types, generated by `training/generate_dataset.py` (seed 42). Labels come from a documented formula "
        "(`training/README.md`), not from human ratings. Features were computed with today = the dataset's "
        f"reference date 2026-12-01. Hold-out: stratified 20 % by language × quality (n_train = {m['n_train']}, "
        f"n_test = {m['n_test']}).",
        "",
        "## Hold-out metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Score MAE (0–100) | {_fmt(m['score_mae'])} |",
        f"| Recommendation accuracy (served rule) | {_fmt(m['recommendation_accuracy'], 3)} |",
        f"| Red-flag precision (rule checker, per CV × code) | {_fmt(m['red_flag_precision'], 3)} |",
        f"| Red-flag recall | {_fmt(m['red_flag_recall'], 3)} |",
        f"| Red-flag precision / recall by category | {_fmt(rf_summary.get('red_flag_category_precision'), 3)} / "
        f"{_fmt(rf_summary.get('red_flag_category_recall'), 3)} |",
        f"| Mistake precision / recall | {_fmt(rf_summary.get('mistake_precision'), 3)} / "
        f"{_fmt(rf_summary.get('mistake_recall'), 3)} |",
        "",
        "### By CV language (fairness)",
        "",
        "| Language | n | MAE | Mean error (pred − label) | Rec. accuracy | Mean CV↔JD similarity |",
        "|---|---|---|---|---|---|",
    ]
    for lang, s in m["by_language"].items():
        lines.append(f"| {lang} | {s.get('n')} | {_fmt(s.get('mae'))} | {_fmt(s.get('mean_error'))} | "
                     f"{_fmt(s.get('accuracy'), 3)} | {_fmt(s.get('mean_sim_cv_jd'), 3)} |")
    lines += ["", "### By quality tier", "", "| Quality | n | MAE | Mean error | Rec. accuracy |", "|---|---|---|---|---|"]
    for q, s in m["by_quality"].items():
        lines.append(f"| {q} | {s.get('n')} | {_fmt(s.get('mae'))} | {_fmt(s.get('mean_error'))} | "
                     f"{_fmt(s.get('accuracy'), 3)} |")
    lines += ["", "### Mean CV↔JD similarity (`sim_cv_jd_mean`, all rows) by language × quality, same-language vs "
              "cross-language pairs", "", "| Language | Quality | same-language | cross-language |", "|---|---|---|---|"]
    for lang in LANGS:
        for q in QUALITIES:
            s = sims.get(lang, {}).get(q, {})
            lines.append(f"| {lang} | {q} | {_fmt(s.get('same'), 3)} | {_fmt(s.get('cross'), 3)} |")
    lines += ["", "### Red flags per code (rule checker vs injected labels, hold-out)", "",
              "| Code | Kind | Precision | Recall | Support |", "|---|---|---|---|---|"]
    for c, s in m["per_code"].items():
        lines.append(f"| {c} | {s['kind']} | {_fmt(s['precision'], 3)} | {_fmt(s['recall'], 3)} | {s['support']} |")
    lines += ["", "### Top features (gain)", ""]
    for k, v in list(m["feature_importance"].items())[:15]:
        lines.append(f"- `{k}`: {v:.3f}")
    lines += [
        "",
        "## Limitations",
        "- **Synthetic data.** Real CVs are messier (layouts, OCR noise, wording the generator never used). The "
        "hold-out numbers measure how well the model reproduces the label formula on similar synthetic CVs, not "
        "real-world hiring quality. Treat the score as a screening aid; a person makes every decision.",
        "- **Kurdish (Sorani).** The embedding model has weak Sorani coverage: cross-lingual similarities for "
        "Sorani text are noisier and lower than for Arabic or English (see the table above), so semantic features "
        "carry less signal for Kurdish CVs and Kurdish CVs written for English jobs. Lexical skill matching and the "
        "rule checker do most of the work there. Scanned Sorani CVs are OCR'd with the generic Arabic-script "
        "Tesseract model (there is no official `ckb` model), so expect more OCR errors and lower confidence.",
        "- **Red flags** are possible inconsistencies to verify in the interview, never accusations. Precision and "
        "recall above are measured against injected synthetic problems.",
        "- **Learning from HR.** \"Retrain now\" adds HR decisions (shortlist / reject / hire / score adjustments) "
        "with a higher sample weight. The model then learns HR's preferences – including their biases. Check the "
        "fairness report after each retrain and roll back if a group is scored systematically differently.",
        "",
        f"Trained at {m['trained_at']} (UTC)." + (f" Unique texts embedded: {n_unique}." if n_unique else ""),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


# ------------------------------------------------------------------------------------------------ main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT / "training" / "data"))
    ap.add_argument("--out", default=str(ROOT / "models" / "default"))
    ap.add_argument("--cache", default=str(ROOT / "models" / "cache"), help="sentence-transformers cache folder")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--refeaturize", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="debug: only the first N CVs")
    args = ap.parse_args(argv)

    data_dir, out = Path(args.data), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, jobs = load_dataset(data_dir)
    if args.limit:
        rows = rows[: args.limit]
    for k in LABEL_ONLY_KEYS:          # paranoia: features only ever see job_view(job) and cv_text
        assert k not in job_view({}), k
    ds_hash = dataset_hash(rows, jobs)
    log(f"dataset: {len(rows)} CVs, {len(jobs)} jobs, hash {ds_hash[:12]}")

    ids = np.array([r["id"] for r in rows])
    y_score = np.array([float(r["target_score"]) for r in rows], dtype=np.float32)
    y_rec = np.array([REC_ORDER.index(r["recommendation"]) for r in rows], dtype=np.int64)
    lang = np.array([r["lang"] for r in rows])
    quality = np.array([r["quality"] for r in rows])
    cross = np.array([bool(r.get("cross_language")) for r in rows])

    cache_path = out / CACHE_FILE
    X = None
    reports = None
    n_unique = None
    if cache_path.exists() and not args.refeaturize:
        z = np.load(cache_path, allow_pickle=False)
        ok = (int(z["feature_version"]) == F.FEATURE_VERSION and list(z["feature_names"]) == F.FEATURE_NAMES
              and str(z["dataset_hash"]) == ds_hash and len(z["ids"]) == len(rows))
        if ok:
            X = z["X"].astype(np.float32)
            log(f"reusing cached features from {cache_path}")
        else:
            log("feature cache is stale (feature version / dataset changed) - recomputing")
    if X is None:
        t0 = time.time()
        X, reports, n_unique = featurize(rows, jobs, Path(args.cache), args.workers)
        log(f"featurisation took {(time.time() - t0) / 60:.1f} min")
        np.savez_compressed(cache_path, ids=ids, X=X, y_score=y_score, y_rec=y_rec,
                            weights=np.ones(len(rows), dtype=np.float32), lang=lang, quality=quality,
                            cross_language=cross, is_test=np.zeros(len(rows), dtype=bool),
                            feature_version=np.int64(F.FEATURE_VERSION), feature_names=np.array(F.FEATURE_NAMES),
                            dataset_hash=np.array(ds_hash), ref_date=np.array(REF_DATE.isoformat()))

    # ---- split (stratified by language x quality)
    from sklearn.model_selection import train_test_split
    strata = np.array([f"{a}|{b}" for a, b in zip(lang, quality)])
    idx = np.arange(len(rows))
    split_by = strata
    if min(Counter(strata.tolist()).values()) < 2:      # tiny debug datasets: fall back to language only
        split_by = lang if min(Counter(lang.tolist()).values()) >= 2 else None
        log("some language x quality groups have < 2 CVs - stratifying by " +
            ("language only" if split_by is not None else "nothing"))
    tr_idx, te_idx = train_test_split(idx, test_size=args.test_size, random_state=args.seed, stratify=split_by)
    tr_idx, te_idx = np.sort(tr_idx), np.sort(te_idx)
    is_test = np.zeros(len(rows), dtype=bool)
    is_test[te_idx] = True
    log(f"split: {len(tr_idx)} train / {len(te_idx)} test")

    # ---- train
    t0 = time.time()
    ranker = fit(X[tr_idx], y_score[tr_idx], y_rec[tr_idx], None, seed=args.seed)
    log(f"trained ({ranker.backend}) in {time.time() - t0:.1f}s, rounds {ranker.meta.get('schema_extra')}")

    # ---- evaluate
    ev = evaluate(ranker, X[te_idx], y_score[te_idx], y_rec[te_idx],
                  {"lang": lang[te_idx], "quality": quality[te_idx], "lq": strata[te_idx],
                   "cross": np.where(cross[te_idx], "cross", "same")})
    if reports is None:
        log("re-running the rule checker on the test CVs for red-flag metrics")
        test_reports = [run_checks(rows[i]["cv_text"], job_view(jobs[rows[i]["job_id"]]), row_today(rows[i]))
                        for i in te_idx]
    else:
        test_reports = [reports[i] for i in te_idx]
    rf_summary, per_code = red_flag_eval([rows[i] for i in te_idx], test_reports)

    sim_col = F.FEATURE_NAMES.index("sim_cv_jd_mean")
    sims: dict = defaultdict(dict)
    for lg in LANGS:
        for q in QUALITIES:
            m_same = (lang == lg) & (quality == q) & ~cross
            m_cross = (lang == lg) & (quality == q) & cross
            sims[lg][q] = {"same": float(X[m_same, sim_col].mean()) if m_same.any() else None,
                           "cross": float(X[m_cross, sim_col].mean()) if m_cross.any() else None}

    by_language = {}
    for lg in LANGS:
        s = dict(ev["lang"].get(lg, {"n": 0}))
        m_all = lang == lg
        s["mean_sim_cv_jd"] = round(float(X[m_all, sim_col].mean()), 4) if m_all.any() else None
        s["mean_sim_cv_jd_same_language"] = round(float(X[m_all & ~cross, sim_col].mean()), 4) if (m_all & ~cross).any() else None
        s["mean_sim_cv_jd_cross_language"] = round(float(X[m_all & cross, sim_col].mean()), 4) if (m_all & cross).any() else None
        s["by_quality"] = {q: ev["lq"].get(f"{lg}|{q}", {"n": 0}) for q in QUALITIES}
        by_language[lg] = s
    # same vs cross-language pairs inside each language (test rows)
    for lg in LANGS:
        for kind, mask in (("same_language", ~cross[te_idx]), ("cross_language", cross[te_idx])):
            m = (lang[te_idx] == lg) & mask
            if m.any():
                err = ev["_pred"][m] - y_score[te_idx][m]
                by_language[lg][f"{kind}_test"] = {"n": int(m.sum()), "mae": round(float(np.abs(err).mean()), 3),
                                                   "mean_error": round(float(err.mean()), 3)}
    by_quality = {q: ev["quality"].get(q, {"n": 0}) for q in QUALITIES}

    metrics = {
        "score_mae": ev["score_mae"],
        "recommendation_accuracy": ev["recommendation_accuracy"],
        "red_flag_precision": rf_summary["red_flag_precision"],
        "red_flag_recall": rf_summary["red_flag_recall"],
        "n_train": int(len(tr_idx)),
        "n_test": int(len(te_idx)),
        "by_language": by_language,
        "by_quality": by_quality,
        "per_code": per_code,
        "feature_importance": ranker.feature_importance(top=40),
        "trained_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds"),
        "dataset": {"n_cvs": len(rows), "seed": args.seed},
    }

    # ---- save
    ranker.save(out, {"dataset_hash": ds_hash, "ref_date": REF_DATE.isoformat(), "n_train": int(len(tr_idx)),
                      "rf_extra": rf_summary})
    (out / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    write_model_card(out / "model_card.md", metrics, rf_summary, sims, n_unique)
    np.savez_compressed(cache_path, ids=ids, X=X, y_score=y_score, y_rec=y_rec,
                        weights=np.ones(len(rows), dtype=np.float32), lang=lang, quality=quality,
                        cross_language=cross, is_test=is_test, feature_version=np.int64(F.FEATURE_VERSION),
                        feature_names=np.array(F.FEATURE_NAMES), dataset_hash=np.array(ds_hash),
                        ref_date=np.array(REF_DATE.isoformat()))

    # ---- report
    log("=" * 70)
    log(f"score MAE {metrics['score_mae']}, recommendation accuracy {metrics['recommendation_accuracy']}")
    log(f"red flags: precision {metrics['red_flag_precision']}, recall {metrics['red_flag_recall']} "
        f"(by category {rf_summary['red_flag_category_precision']}/{rf_summary['red_flag_category_recall']}); "
        f"mistakes {rf_summary['mistake_precision']}/{rf_summary['mistake_recall']}")
    for lg, s in by_language.items():
        log(f"  {lg}: n={s.get('n')} MAE={s.get('mae')} mean_err={s.get('mean_error')} acc={s.get('accuracy')} "
            f"sim={s.get('mean_sim_cv_jd')} (same {s.get('mean_sim_cv_jd_same_language')}, "
            f"cross {s.get('mean_sim_cv_jd_cross_language')})")
    for q, s in by_quality.items():
        log(f"  {q}: n={s.get('n')} MAE={s.get('mae')} mean_err={s.get('mean_error')} acc={s.get('accuracy')}")
    for lg in LANGS:
        log("  sim " + lg + ": " + ", ".join(f"{q} {_fmt(sims[lg][q]['same'], 3)}/{_fmt(sims[lg][q]['cross'], 3)}"
                                             for q in QUALITIES))
    for c, s in per_code.items():
        if s["kind"] == "red_flag":
            log(f"  {c:24s} P={s['precision']} R={s['recall']} support={s['support']}")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    log(f"saved to {out} ({size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
