"""Generate the synthetic training dataset for the offline "Local Model" (learning-to-rank CV screener).

100 % synthetic, deterministic for a given --seed. Writes to --out (default training/data):
  jobs.jsonl (+ .gz)     job descriptions: Job.to_dict() keys + id, lang, job_type (+ seniority, skill ids)
  cvs.jsonl  (+ .gz)     CVs with labels (schema: docs/CONTRACTS.md section C3)
  cvs_sample.jsonl       first 50 CV rows for quick inspection
  stats.json             counts, label mean/std per language, injected-issue rates

Usage:  python training/generate_dataset.py [--n-cvs 5200] [--n-jobs 120] [--seed 42] [--out training/data]
The label formula is documented in training/README.md and implemented in training/gen/labels.py.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from training.gen import cv as C          # noqa: E402
from training.gen import inject as I      # noqa: E402
from training.gen import jobs as J        # noqa: E402
from training.gen import labels as L      # noqa: E402
from training.gen import names as N       # noqa: E402
from training.gen import textkit as T     # noqa: E402
from training.gen import vocab_jobs as VJ  # noqa: E402

GENERATOR_VERSION = 1
DEFAULT_OUT = ROOT / "training" / "data"
LANGS = ("en", "ar", "ckb")
LANG_SHARES = {"en": 0.45, "ar": 0.30, "ckb": 0.25}
TIER_SHARES = {"excellent": 0.15, "good": 0.25, "average": 0.25, "weak": 0.20, "unrelated": 0.15}
INJECT_RATE = {"excellent": 0.12, "good": 0.30, "average": 0.42, "weak": 0.55, "unrelated": 0.40}
CROSS_RATE = 0.20
CROSS_TARGET = {"en": {"ar": 0.5, "ckb": 0.5}, "ar": {"en": 0.7, "ckb": 0.3}, "ckb": {"en": 0.7, "ar": 0.3}}
SAMPLE_SIZE = 50
JOB_KEY_ORDER = ("id", "lang", "job_type", "title", "department", "location", "employment_type", "required_years",
                 "required_skills", "nice_skills", "education_req", "languages_req", "description", "weights",
                 "seniority", "required_skill_ids", "nice_skill_ids")


def _quota(n: int, shares: dict) -> dict:
    """Exact integer split of n by shares (largest remainder, ties broken by key order)."""
    raw = {k: n * v for k, v in shares.items()}
    out = {k: int(math.floor(x)) for k, x in raw.items()}
    rest = n - sum(out.values())
    for k in sorted(shares, key=lambda k: (-(raw[k] - out[k]), list(shares).index(k)))[:rest]:
        out[k] += 1
    return out


class Generator:
    """Builds jobs, the CV allocation plan and individual CV records (each CV has its own RNG streams)."""

    def __init__(self, n_cvs: int = 5200, n_jobs: int = 120, seed: int = 42):
        self.n_cvs, self.n_jobs, self.seed = n_cvs, n_jobs, seed
        self.jobs = J.make_jobs(n_jobs, seed)
        self.pools = N.NamePools(seed)
        self.plan = self._allocate()

    # ------------------------------------------------------------------ allocation (stratified per language)
    def _allocate(self) -> list[dict]:
        rng = T.sub_rng(self.seed, "alloc", "plan")
        lq = _quota(self.n_cvs, LANG_SHARES)
        langs = [l for l in LANGS for _ in range(lq[l])]
        rng.shuffle(langs)
        rows = [{"lang": l} for l in langs]
        for lang in LANGS:
            idxs = [i for i, r in enumerate(rows) if r["lang"] == lang]
            tq = _quota(len(idxs), TIER_SHARES)
            tiers = [t for t in TIER_SHARES for _ in range(tq[t])]
            rng.shuffle(tiers)
            for i, t in zip(idxs, tiers):
                rows[i]["quality"] = t
        groups: dict[tuple, list[int]] = defaultdict(list)
        for i, r in enumerate(rows):
            groups[(r["lang"], r["quality"])].append(i)
        for (lang, tier) in sorted(groups):
            idxs = groups[(lang, tier)]
            n_cross = int(round(CROSS_RATE * len(idxs)))
            n_inj = int(round(INJECT_RATE[tier] * len(idxs)))
            cross = [True] * n_cross + [False] * (len(idxs) - n_cross)
            inj = [True] * n_inj + [False] * (len(idxs) - n_inj)
            rng.shuffle(cross)
            rng.shuffle(inj)
            for i, c, f in zip(idxs, cross, inj):
                rows[i]["want_cross"] = c
                rows[i]["inject"] = f
        by_lang = {l: [k for k, j in enumerate(self.jobs) if j["lang"] == l] for l in LANGS}
        for r in rows:
            lang = r["lang"]
            target = T.wchoice(rng, CROSS_TARGET[lang]) if r["want_cross"] else lang
            cands = by_lang.get(target) or [k for k, j in enumerate(self.jobs) if (j["lang"] != lang) == r["want_cross"]] \
                or list(range(len(self.jobs)))
            k = rng.choice(cands)
            job = self.jobs[k]
            r["job_idx"] = k
            r["cross"] = job["lang"] != lang
            if r["quality"] == "unrelated":
                r["own_type"] = rng.choice(C.unrelated_types(job["job_type"]))
            else:
                r["own_type"] = job["job_type"]
            del r["want_cross"]
        return rows

    # ------------------------------------------------------------------ one CV
    def build(self, idx: int, protected_override: dict | None = None):
        """Return (cv object, cv_text, section_texts) after injections."""
        row = self.plan[idx]
        job = self.jobs[row["job_idx"]]
        cv = C.plan_cv(idx, row, job, self.seed, self.pools, protected_override)
        if row["inject"]:
            I.apply_injections(cv, T.sub_rng(self.seed, idx, "inject"), T.sub_rng(self.seed, idx, "identity-inject"))
        I.resolve_evidence(cv)
        text, sec = C.render_cv(cv)
        validate(cv, text, sec)
        return cv, text, sec

    def make_cv(self, idx: int, protected_override: dict | None = None) -> dict:
        cv, text, sec = self.build(idx, protected_override)
        job = cv.job
        facts = L.extract_facts(cv, sec)
        noise = T.sub_rng(self.seed, idx, "noise").gauss(0.0, L.NOISE_SD)
        lab = L.compute_labels(facts, job["weights"], noise)
        req, nice, lc = facts["req_credits"], facts["nice_credits"], facts["lang_credits"]
        injected = []
        for it in cv.injected:
            d = {k: it[k] for k in ("code", "kind", "category", "severity", "detail", "evidence")}
            if it.get("related_evidence"):
                d["related_evidence"] = it["related_evidence"]
            injected.append(d)
        return {
            "id": f"cv_{idx + 1:06d}",
            "lang": cv.lang,
            "job_id": job["id"],
            "job_type": job["job_type"],
            "cv_job_type": cv.own_type,
            "quality": cv.quality,
            "cross_language": cv.cross,
            "cv_text": text,
            "target_score": lab["target_score"],
            "sub_scores": lab["sub_scores"],
            "recommendation": lab["recommendation"],
            "injected": injected,
            "claims": {"claimed_years": cv.claim["years"] if cv.claim else None,
                       "true_years": round(facts["total_years"], 1)},
            "latent": {
                "req_skill_coverage": round(sum(req) / len(req), 3) if req else 1.0,
                "nice_skill_coverage": round(sum(nice) / len(nice), 3) if nice else None,
                "relevant_years": round(facts["relevant_years"], 2),
                "required_years": facts["required_years"],
                "education_level": facts["edu_level"],
                "education_req": facts["education_req"],
                "field_factor": facts["field_factor"],
                "language_coverage": round(sum(lc) / len(lc), 3) if lc else 1.0,
                "structure_points": facts["structure_points"],
                "mistake_deduction": facts["mistake_deduction"],
                "base_score": lab["base_score"],
                "penalty": lab["penalty"],
                "noise": lab["noise"],
            },
            "ref_date": T.REF_DATE.isoformat(),
        }


# ---------------------------------------------------------------------------------------------- validation
def validate(cv: C.CV, text: str, sec: dict) -> None:
    """Fail loudly if a generated CV breaks the dataset guarantees."""
    for it in cv.injected:
        ev = it.get("evidence", "")
        if it["code"] not in T.ISSUE_CODES:
            raise ValueError(f"unknown code {it['code']}")
        if ev and ev not in text:
            raise ValueError(f"cv {cv.idx}: evidence for {it['code']} not in text: {ev!r}")
        if not ev and it["code"] not in ("missing_section", "missing_contact"):
            raise ValueError(f"cv {cv.idx}: empty evidence for {it['code']}")
        for rel in it.get("related_evidence", []):
            if rel not in text:
                raise ValueError(f"cv {cv.idx}: related evidence not in text: {rel!r}")
        if it["code"] == "skill_without_evidence":
            evid = sec.get("experience", "") + "\n" + sec.get("projects", "")
            if T.mentions(evid, ev):
                raise ValueError(f"cv {cv.idx}: 'unevidenced' skill {ev!r} is evidenced")
    hits = T.banned_hits(text)
    if hits:
        raise ValueError(f"cv {cv.idx}: label words in text: {hits}")
    if not cv.injected:
        _validate_clean(cv, text, sec)


def _validate_clean(cv: C.CV, text: str, sec: dict) -> None:
    """A clean CV must not contain any of the problems the rule checker looks for."""
    roles = cv.roles
    for a, b in zip(roles, roles[1:]):
        if a.end is None or not (1 <= b.start - a.end <= 4):
            raise ValueError(f"cv {cv.idx}: clean CV has gap/overlap {a.end}->{b.start}")
    if len(cv.emails) != 1 or len(cv.phones) != 1 or cv.alt_contact:
        raise ValueError(f"cv {cv.idx}: clean CV must have exactly one e-mail and one phone")
    evid = sec.get("experience", "") + "\n" + sec.get("projects", "")
    for s in cv.listed:
        if not (T.mentions(evid, VJ.skill_surface(s, cv.lang)) or T.mentions(evid, T.bullet_form(s, cv.lang))):
            raise ValueError(f"cv {cv.idx}: clean CV lists skill without evidence: {s}")
    ty = C.total_years(roles)
    if cv.claim and not (0 <= ty - cv.claim["years"] < 1.01):
        raise ValueError(f"cv {cv.idx}: clean claim {cv.claim['years']} vs {ty:.2f}")
    cum = 0.0
    for r in roles:
        if VJ.title_has_seniority(r.title, cv.lang) and cum < 5.0:
            raise ValueError(f"cv {cv.idx}: senior title {r.title!r} after {cum:.1f} years")
        cum += ((T.REF_IDX if r.end is None else r.end) - r.start) / 12.0
    for d in cv.degrees:
        if d.end > T.REF_DATE.year or (d.start is not None and d.start >= d.end):
            raise ValueError(f"cv {cv.idx}: clean CV has odd degree dates {d.start}-{d.end}")


# ---------------------------------------------------------------------------------------------- stats & io
def _mean_std(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0, "mean": None, "std": None}
    return {"n": len(xs), "mean": round(statistics.fmean(xs), 2),
            "std": round(statistics.pstdev(xs), 2) if len(xs) > 1 else 0.0}


def compute_stats(jobs: list[dict], cvs: list[dict], seed: int) -> dict:
    """Summary statistics (deterministic: no timings, so re-runs give byte-identical files)."""
    by_lang = Counter(c["lang"] for c in cvs)
    score_lang = {l: _mean_std([c["target_score"] for c in cvs if c["lang"] == l]) for l in LANGS}
    means = [v["mean"] for v in score_lang.values() if v["mean"] is not None]
    code_items = Counter(i["code"] for c in cvs for i in c["injected"])
    code_cvs = Counter(code for c in cvs for code in {i["code"] for i in c["injected"]})
    n = len(cvs) or 1
    with_issue = [c for c in cvs if c["injected"]]
    stats = {
        "generator": {"version": GENERATOR_VERSION, "seed": seed, "ref_date": T.REF_DATE.isoformat(),
                      "n_cvs": len(cvs), "n_jobs": len(jobs)},
        "jobs": {"by_lang": dict(Counter(j["lang"] for j in jobs)), "by_job_type": dict(sorted(Counter(j["job_type"] for j in jobs).items())),
                 "by_seniority": dict(Counter(j["seniority"] for j in jobs)), "n_job_types": len({j["job_type"] for j in jobs})},
        "cvs": {
            "by_lang": dict(by_lang),
            "by_lang_pct": {l: round(100 * by_lang[l] / n, 1) for l in LANGS},
            "by_job_type": dict(sorted(Counter(c["job_type"] for c in cvs).items())),
            "n_job_types": len({c["job_type"] for c in cvs}),
            "by_quality": dict(Counter(c["quality"] for c in cvs)),
            "by_recommendation": dict(Counter(c["recommendation"] for c in cvs)),
            "by_lang_quality": {l: dict(Counter(c["quality"] for c in cvs if c["lang"] == l)) for l in LANGS},
            "cross_language": sum(1 for c in cvs if c["cross_language"]),
            "cross_language_pct": round(100 * sum(1 for c in cvs if c["cross_language"]) / n, 1),
        },
        "labels": {
            "target_score_by_lang": score_lang,
            "max_lang_mean_gap": round(max(means) - min(means), 2) if means else None,
            "target_score_by_quality": {q: _mean_std([c["target_score"] for c in cvs if c["quality"] == q]) for q in TIER_SHARES},
            "target_score_by_lang_quality": {l: {q: _mean_std([c["target_score"] for c in cvs if c["lang"] == l and c["quality"] == q])["mean"]
                                                 for q in TIER_SHARES} for l in LANGS},
            "sub_scores_mean_by_lang": {l: {k: round(statistics.fmean([c["sub_scores"][k] for c in cvs if c["lang"] == l]), 2)
                                            for k in T.SCORE_KEYS} for l in LANGS if by_lang[l]},
            "recommendation_by_lang": {l: dict(Counter(c["recommendation"] for c in cvs if c["lang"] == l)) for l in LANGS},
            "recommendation_by_quality": {q: dict(Counter(c["recommendation"] for c in cvs if c["quality"] == q)) for q in TIER_SHARES},
        },
        "issues": {
            "pct_cvs_with_issues": round(100 * len(with_issue) / n, 1),
            "pct_cvs_with_issues_by_lang": {l: round(100 * sum(1 for c in with_issue if c["lang"] == l) / max(1, by_lang[l]), 1) for l in LANGS},
            "pct_cvs_with_issues_by_quality": {q: round(100 * sum(1 for c in with_issue if c["quality"] == q) /
                                                        max(1, sum(1 for c in cvs if c["quality"] == q)), 1) for q in TIER_SHARES},
            "pct_with_red_flag": round(100 * sum(1 for c in cvs if any(i["kind"] == "red_flag" for i in c["injected"])) / n, 1),
            "by_code": {code: {"items": code_items.get(code, 0), "cvs": code_cvs.get(code, 0),
                               "pct_cvs": round(100 * code_cvs.get(code, 0) / n, 2)} for code in T.ISSUE_CODES},
        },
    }
    return stats


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _write_jsonl(path: Path, rows: list[dict]) -> bytes:
    data = "".join(_dumps(r) + "\n" for r in rows).encode("utf-8")
    path.write_bytes(data)
    return data


def _write_gz(path: Path, data: bytes) -> None:
    with open(path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
            gz.write(data)


def build_dataset(n_cvs: int = 5200, n_jobs: int = 120, seed: int = 42) -> tuple[list[dict], list[dict]]:
    gen = Generator(n_cvs, n_jobs, seed)
    jobs = [{k: j[k] for k in JOB_KEY_ORDER} for j in gen.jobs]
    cvs = [gen.make_cv(i) for i in range(n_cvs)]
    return jobs, cvs


def generate(n_cvs: int = 5200, n_jobs: int = 120, seed: int = 42, out: str | Path = DEFAULT_OUT,
             verbose: bool = True) -> dict:
    t0 = time.time()
    jobs, cvs = build_dataset(n_cvs, n_jobs, seed)
    seconds = time.time() - t0
    stats = compute_stats(jobs, cvs, seed)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    jdata = _write_jsonl(out / "jobs.jsonl", jobs)
    cdata = _write_jsonl(out / "cvs.jsonl", cvs)
    _write_gz(out / "jobs.jsonl.gz", jdata)
    _write_gz(out / "cvs.jsonl.gz", cdata)
    _write_jsonl(out / "cvs_sample.jsonl", cvs[:SAMPLE_SIZE])
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if verbose:
        print_summary(stats, out, seconds)
    return stats


def print_summary(stats: dict, out: Path, seconds: float) -> None:
    g, c, lab, iss = stats["generator"], stats["cvs"], stats["labels"], stats["issues"]
    print(f"Generated {g['n_cvs']} CVs / {g['n_jobs']} jobs (seed {g['seed']}, ref_date {g['ref_date']}) "
          f"in {seconds:.1f} s -> {out}")
    print(f"  job types: {stats['jobs']['n_job_types']}   jobs by lang: {stats['jobs']['by_lang']}")
    print(f"  CVs by lang: {c['by_lang']}  ({c['by_lang_pct']})   cross-language: {c['cross_language_pct']} %")
    print(f"  by quality: {c['by_quality']}")
    print(f"  by recommendation: {c['by_recommendation']}")
    for l, v in lab["target_score_by_lang"].items():
        print(f"  target_score [{l}]: mean {v['mean']}  std {v['std']}  (n={v['n']})")
    print(f"  max gap between language means: {lab['max_lang_mean_gap']}")
    for q, v in lab["target_score_by_quality"].items():
        print(f"  target_score [{q}]: mean {v['mean']}  std {v['std']}")
    print(f"  CVs with >=1 injected issue: {iss['pct_cvs_with_issues']} %  (by lang {iss['pct_cvs_with_issues_by_lang']})")
    print("  issue codes (% of CVs): " + ", ".join(f"{k} {v['pct_cvs']}" for k, v in iss["by_code"].items()))


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(description="Generate the synthetic CV / job dataset for the local model.")
    ap.add_argument("--n-cvs", type=int, default=5200)
    ap.add_argument("--n-jobs", type=int, default=120)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    generate(a.n_cvs, a.n_jobs, a.seed, a.out, verbose=not a.quiet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
