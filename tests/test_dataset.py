"""Tests for the synthetic training-data generator (training/generate_dataset.py).

Fast and offline: a small dataset (200 CVs / 25 jobs) is generated into tmp_path. The full-scale checks read
training/data/stats.json when it exists (it is produced by running the generator with its defaults).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from training import generate_dataset as G
from training.gen import labels as L
from training.gen import textkit as T

ROOT = Path(__file__).resolve().parents[1]
N_CVS, N_JOBS, SEED = 200, 25, 42
OUTPUT_FILES = ("jobs.jsonl", "cvs.jsonl", "jobs.jsonl.gz", "cvs.jsonl.gz", "cvs_sample.jsonl", "stats.json")
CV_KEYS = {"id", "lang", "job_id", "quality", "cv_text", "target_score", "sub_scores", "recommendation",
           "injected", "claims"}
JOB_KEYS = {"id", "lang", "job_type", "title", "department", "location", "employment_type", "required_years",
            "required_skills", "nice_skills", "education_req", "languages_req", "description", "weights"}
EMPTY_EVIDENCE_OK = {"missing_section", "missing_contact"}


def _read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    out = tmp_path_factory.mktemp("ds_a")
    stats = G.generate(N_CVS, N_JOBS, SEED, out, verbose=False)
    return {"out": out, "stats": stats, "jobs": _read_jsonl(out / "jobs.jsonl"), "cvs": _read_jsonl(out / "cvs.jsonl")}


# ------------------------------------------------------------------------------------------------ determinism
def test_same_seed_gives_identical_files(small, tmp_path):
    G.generate(N_CVS, N_JOBS, SEED, tmp_path, verbose=False)
    for name in OUTPUT_FILES:
        assert (small["out"] / name).read_bytes() == (tmp_path / name).read_bytes(), name


def test_different_seed_gives_different_data(small):
    jobs, cvs = G.build_dataset(40, N_JOBS, seed=SEED + 1)
    assert [c["cv_text"] for c in cvs] != [c["cv_text"] for c in small["cvs"][:40]]


def test_output_files_and_sample(small):
    for name in OUTPUT_FILES:
        assert (small["out"] / name).is_file(), name
    sample = _read_jsonl(small["out"] / "cvs_sample.jsonl")
    assert sample == small["cvs"][:G.SAMPLE_SIZE]
    assert len(small["cvs"]) == N_CVS and len(small["jobs"]) == N_JOBS


# ------------------------------------------------------------------------------------------------ schema
def test_job_rows_schema(small):
    for j in small["jobs"]:
        assert JOB_KEYS <= set(j), j["id"]
        assert j["lang"] in G.LANGS
        assert j["education_req"] in T.EDUCATION_LEVELS
        assert j["employment_type"] in T.EMPLOYMENT_TYPES
        assert set(j["weights"]) == set(T.SCORE_KEYS)
        assert j["required_skills"] and all(isinstance(s, str) and s for s in j["required_skills"])
        assert isinstance(j["required_years"], (int, float)) and j["required_years"] >= 0
        assert j["languages_req"] and j["description"].strip()
    assert len({j["id"] for j in small["jobs"]}) == N_JOBS
    assert len({j["job_type"] for j in small["jobs"]}) >= 20
    assert {j["lang"] for j in small["jobs"]} == set(G.LANGS)


def test_cv_rows_schema(small):
    job_ids = {j["id"] for j in small["jobs"]}
    for c in small["cvs"]:
        assert CV_KEYS <= set(c), c["id"]
        assert re.fullmatch(r"cv_\d{6}", c["id"])
        assert c["lang"] in G.LANGS
        assert c["job_id"] in job_ids
        assert c["quality"] in G.TIER_SHARES
        assert isinstance(c["cv_text"], str) and len(c["cv_text"]) > 200
        assert isinstance(c["target_score"], (int, float)) and 0 <= c["target_score"] <= 100
        assert set(c["sub_scores"]) == set(T.SCORE_KEYS)
        assert all(0 <= v <= 100 for v in c["sub_scores"].values())
        assert c["recommendation"] in T.RECOMMENDATIONS
        assert set(c["claims"]) == {"claimed_years", "true_years"}
        assert isinstance(c["injected"], list)
    assert {c["lang"] for c in small["cvs"]} == set(G.LANGS)


def test_unrelated_and_cross_language_pairs(small):
    job_lang = {j["id"]: j["lang"] for j in small["jobs"]}
    for c in small["cvs"]:
        if c["quality"] == "unrelated":
            assert c["cv_job_type"] != c["job_type"]
        else:
            assert c["cv_job_type"] == c["job_type"]
        assert c["cross_language"] == (job_lang[c["job_id"]] != c["lang"])
    share = sum(c["cross_language"] for c in small["cvs"]) / len(small["cvs"])
    assert 0.15 <= share <= 0.25


# ------------------------------------------------------------------------------------------------ injected issues
def test_injected_codes_use_the_shared_vocabulary(small):
    for c in small["cvs"]:
        for it in c["injected"]:
            assert it["code"] in T.ISSUE_CODES, it
            kind, category = T.ISSUE_CODES[it["code"]]
            assert it["kind"] == kind and it["category"] == category, it
            assert it["severity"] in ("low", "medium", "high")
            assert isinstance(it["detail"], str) and it["detail"]


def test_evidence_appears_verbatim(small):
    n_items = 0
    for c in small["cvs"]:
        for it in c["injected"]:
            n_items += 1
            if it["evidence"]:
                assert it["evidence"] in c["cv_text"], (c["id"], it)
            else:
                assert it["code"] in EMPTY_EVIDENCE_OK, (c["id"], it)
            for rel in it.get("related_evidence", []):
                assert rel in c["cv_text"], (c["id"], rel)
    assert n_items > 50


def test_issue_rate_and_clean_claims(small):
    share = sum(1 for c in small["cvs"] if c["injected"]) / len(small["cvs"])
    assert 0.30 <= share <= 0.45
    for c in small["cvs"]:
        codes = {i["code"] for i in c["injected"]}
        claimed, true = c["claims"]["claimed_years"], c["claims"]["true_years"]
        if claimed is not None and not codes & {"experience_mismatch", "unrealistic_claim"}:
            # a clean claim is floor(dated years)
            assert -0.06 <= true - claimed < 1.06, (c["id"], claimed, true)


# ------------------------------------------------------------------------------------------------ labels
def test_recommendation_matches_thresholds(small):
    for c in small["cvs"]:
        s = c["target_score"]
        expected = "strong_hire" if s >= 80 else "interview" if s >= 65 else "maybe" if s >= 45 else "reject"
        assert c["recommendation"] == expected, (c["id"], s, c["recommendation"])


def test_label_formula_is_reproducible(small):
    weights = {j["id"]: j["weights"] for j in small["jobs"]}
    for c in small["cvs"]:
        lat = c["latent"]
        base = L.weighted_overall(c["sub_scores"], weights[c["job_id"]])
        assert abs(base - lat["base_score"]) < 0.1, c["id"]
        expected = round(max(0.0, min(100.0, lat["base_score"] - lat["penalty"] + lat["noise"])), 1)
        assert abs(expected - c["target_score"]) <= 0.11, c["id"]
        assert abs(lat["noise"]) < 4 * L.NOISE_SD


def test_quality_tiers_are_ordered(small):
    def mean(q):
        xs = [c["target_score"] for c in small["cvs"] if c["quality"] == q]
        return sum(xs) / len(xs)
    assert mean("excellent") > mean("good") > mean("average") > mean("weak")
    assert mean("unrelated") < mean("average")


def test_language_means_are_close(small):
    means = []
    for lang in G.LANGS:
        xs = [c["target_score"] for c in small["cvs"] if c["lang"] == lang]
        means.append(sum(xs) / len(xs))
    assert max(means) - min(means) < 6.0, means


def test_protected_attributes_do_not_change_labels():
    gen = G.Generator(60, N_JOBS, SEED)
    overrides = [
        {"dob": "01/01/1970", "marital": "married", "nationality": "turkish",
         "show_dob": True, "show_marital": True, "show_nationality": True, "show_gender": True},
        {"dob": "28/12/2001", "marital": "single", "show_dob": False, "show_marital": False,
         "show_nationality": False, "show_gender": False},
    ]
    changed = 0
    for idx in range(60):
        base = gen.make_cv(idx)
        for ov in overrides:
            alt = gen.make_cv(idx, protected_override=ov)
            for key in ("target_score", "sub_scores", "recommendation", "claims", "latent"):
                assert alt[key] == base[key], (idx, key)
            assert [(i["code"], i["evidence"]) for i in alt["injected"]] == \
                   [(i["code"], i["evidence"]) for i in base["injected"]], idx
            changed += alt["cv_text"] != base["cv_text"]
    assert changed >= 60   # the first override always adds a visible personal-details block


def test_protected_keys_never_reach_the_formula():
    gen = G.Generator(5, N_JOBS, SEED)
    cv, _text, sec = gen.build(0)
    facts = L.extract_facts(cv, sec)
    assert not set(facts) & set(L.PROTECTED_FACT_KEYS)
    with pytest.raises(ValueError):
        L.compute_labels(dict(facts, dob="01/01/1990"), cv.job["weights"], 0.0)


# ------------------------------------------------------------------------------------------------ text realism
def test_vocabulary_self_check():
    assert T.vocab_self_check() == []


def test_no_label_words_in_text(small):
    for c in small["cvs"]:
        assert not T.banned_hits(c["cv_text"]), c["id"]
    for j in small["jobs"]:
        assert not T.banned_hits(j["description"]), j["id"]


def test_scripts_digits_and_contacts(small):
    by_lang = {lang: [c for c in small["cvs"] if c["lang"] == lang] for lang in G.LANGS}
    assert all(re.search(r"[؀-ۿ]", c["cv_text"]) for c in by_lang["ar"] + by_lang["ckb"])
    assert all(re.search(r"[ەێۆڕڵ]", c["cv_text"]) for c in by_lang["ckb"])
    assert any(re.search(r"[٠-٩]", c["cv_text"]) for c in by_lang["ar"])       # Arabic-Indic digits
    assert any(re.search(r"[۰-۹]", c["cv_text"]) for c in by_lang["ckb"])      # Persian digits
    assert any("ئێستا" in c["cv_text"] for c in by_lang["ckb"])
    allowed = tuple(G.N.EMAIL_DOMAINS)
    for c in small["cvs"]:
        if {i["code"] for i in c["injected"]} & {"email_invalid", "missing_contact"}:
            continue
        emails = re.findall(r"[\w.+-]+@([\w.-]+\w)", c["cv_text"])
        assert emails, c["id"]
        assert all(d in allowed for d in emails), (c["id"], emails)


# ------------------------------------------------------------------------------------------------ full scale
def test_full_scale_stats():
    path = ROOT / "training" / "data" / "stats.json"
    if not path.is_file():
        pytest.skip("run training/generate_dataset.py to produce the full dataset")
    st = json.loads(path.read_text(encoding="utf-8"))
    assert st["generator"]["n_cvs"] >= 5000 and st["generator"]["n_jobs"] >= 100
    assert st["jobs"]["n_job_types"] >= 20 and st["cvs"]["n_job_types"] >= 20
    assert set(st["cvs"]["by_lang"]) == set(G.LANGS) and set(st["jobs"]["by_lang"]) == set(G.LANGS)
    for lang, share in G.LANG_SHARES.items():
        assert abs(st["cvs"]["by_lang_pct"][lang] - 100 * share) <= 2.0
    assert set(st["cvs"]["by_quality"]) == set(G.TIER_SHARES)
    assert 18.0 <= st["cvs"]["cross_language_pct"] <= 22.0
    assert 35.0 <= st["issues"]["pct_cvs_with_issues"] <= 40.0
    assert st["labels"]["max_lang_mean_gap"] <= 3.0
    cvs_path = path.parent / "cvs.jsonl"
    if cvs_path.is_file():
        with open(cvs_path, encoding="utf-8") as fh:
            assert sum(1 for _ in fh) == st["generator"]["n_cvs"]
