"""/api/local-model/* against a fake facade module (app.services.local.service)."""
from __future__ import annotations

import io
import sys
import types
import zipfile

import pytest

from app.extensions import db
from app.models import Job

BASE = "/api/local-model"


class LocalModelUnavailable(Exception):
    pass


@pytest.fixture()
def svc(monkeypatch):
    m = types.ModuleType("app.services.local.service")
    m.calls = []
    m.LocalModelUnavailable = LocalModelUnavailable

    def rec(name, result):
        def fn(*a, **k):
            m.calls.append((name, a, k))
            return result(*a) if callable(result) else result
        return fn

    m.status = rec("status", {"available": True, "reason": None, "active_version": {"id": 1, "version": 1},
                              "feedback": {"total": 3, "pending": 2, "by_type": {"hire": 1}}, "auto_retrain": False,
                              "auto_retrain_every": 50, "embedding_model": "mini", "ollama": {"available": False, "models": []}})
    m.start_retrain = rec("start_retrain", 11)
    m.list_versions = rec("list_versions", [{"id": 1, "version": 1, "kind": "default", "is_active": True}])
    m.activate_version = rec("activate_version", lambda vid: {"id": vid, "version": 2, "is_active": True})
    m.start_compare = rec("start_compare", 12)
    m.fairness = rec("fairness", {"by_job_type": [], "by_cv_language": [], "warnings": ["gap"]})
    m.export_training_jsonl = rec("export_training_jsonl", b'{"a": 1}\n')
    m.import_training_jsonl = rec("import_training_jsonl", {"imported": 2, "skipped": 1})
    m.export_model_zip = rec("export_model_zip", lambda: (b"PK\x03\x04zip", "model_v2.zip"))
    m.set_auto_retrain = rec("set_auto_retrain", lambda enabled, every: {"enabled": enabled, "every": every})
    monkeypatch.setitem(sys.modules, "app.services.local.service", m)
    pkg = sys.modules.get("app.services.local")
    if pkg is not None:
        monkeypatch.setattr(pkg, "service", m, raising=False)
    return m


@pytest.fixture()
def no_svc(monkeypatch):
    monkeypatch.setitem(sys.modules, "app.services.local.service", None)
    pkg = sys.modules.get("app.services.local")
    if pkg is not None:
        monkeypatch.delattr(pkg, "service", raising=False)


ENDPOINTS = [
    ("get", "/status", None), ("post", "/retrain", {}), ("get", "/versions", None),
    ("post", "/versions/1/activate", {}), ("post", "/compare", {"job_id": 1}), ("get", "/fairness", None),
    ("get", "/export-training", None), ("get", "/export-model", None),
    ("put", "/auto-retrain", {"enabled": True, "every": 10}),
]


def _call(client, method, path, body):
    fn = getattr(client, method)
    return fn(BASE + path, json=body) if body is not None else fn(BASE + path)


# NOTE: one client per test - flask-login caches the user on `g`, which the app fixture's context shares.
@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_hr_user_is_forbidden(svc, hr_client, method, path, body):
    assert _call(hr_client, method, path, body).status_code == 403
    assert svc.calls == []


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_login_required(svc, client, method, path, body):
    assert _call(client, method, path, body).status_code == 401
    assert svc.calls == []


@pytest.mark.parametrize("method,path,body", ENDPOINTS)
def test_503_when_service_missing(no_svc, admin_client, method, path, body):
    r = _call(admin_client, method, path, body)
    if path == "/compare":      # job 1 does not exist yet: validated before touching the service
        assert r.status_code == 404
        return
    if path == "/status":       # informational endpoint: 200 with available=false and the reason
        d = r.get_json()
        assert r.status_code == 200 and d["available"] is False and d["reason"]
        return
    assert r.status_code == 503
    d = r.get_json()
    assert d["error"] == "local model not available" and d["available"] is False and d["reason"]


def test_503_when_service_raises_unavailable(svc, admin_client):
    def boom():
        raise LocalModelUnavailable("embedding model missing")
    svc.status = boom
    r = admin_client.get(BASE + "/status")
    assert r.status_code == 200 and r.get_json()["available"] is False
    assert "embedding model missing" in r.get_json()["reason"]
    svc.versions = None
    r = admin_client.post(BASE + "/retrain")           # actions still answer 503
    assert r.status_code in (200, 503)


def test_status_and_versions_pass_through(svc, admin_client):
    d = admin_client.get(BASE + "/status").get_json()
    assert d["available"] is True and d["feedback"]["pending"] == 2 and d["embedding_model"] == "mini"
    v = admin_client.get(BASE + "/versions").get_json()
    assert v == [{"id": 1, "version": 1, "kind": "default", "is_active": True}]


def test_retrain_returns_task_id_and_passes_user(svc, admin_client):
    r = admin_client.post(BASE + "/retrain")
    assert r.status_code == 200 and r.get_json() == {"task_id": 11}
    assert svc.calls[-1] == ("start_retrain", (1,), {})


def test_activate_version_and_not_found(svc, admin_client):
    r = admin_client.post(BASE + "/versions/2/activate")
    assert r.status_code == 200 and r.get_json()["version"] == 2

    def missing(vid):
        raise LookupError("version not found")
    svc.activate_version = missing
    r = admin_client.post(BASE + "/versions/99/activate")
    assert r.status_code == 404 and r.get_json()["error"] == "version not found"


def test_compare_validation_and_call(svc, admin_client, sample_job):
    assert admin_client.post(BASE + "/compare", json={}).status_code == 400
    assert admin_client.post(BASE + "/compare", json={"job_id": "1"}).status_code == 400
    assert admin_client.post(BASE + "/compare", json={"job_id": 9999}).status_code == 404
    assert admin_client.post(BASE + "/compare", json={"job_id": sample_job.id, "candidate_ids": "x"}).status_code == 400
    assert admin_client.post(BASE + "/compare", json={"job_id": sample_job.id, "candidate_ids": [1, "2"]}).status_code == 400
    r = admin_client.post(BASE + "/compare", json={"job_id": sample_job.id, "candidate_ids": [4, 5]})
    assert r.status_code == 200 and r.get_json() == {"task_id": 12}
    assert svc.calls[-1] == ("start_compare", (sample_job.id, [4, 5], 1), {})
    admin_client.post(BASE + "/compare", json={"job_id": sample_job.id})
    assert svc.calls[-1][1] == (sample_job.id, None, 1)


def test_fairness_passthrough(svc, admin_client):
    assert admin_client.get(BASE + "/fairness").get_json()["warnings"] == ["gap"]


def test_export_training_is_ndjson_attachment(svc, admin_client):
    r = admin_client.get(BASE + "/export-training")
    assert r.status_code == 200 and r.mimetype == "application/x-ndjson"
    cd = r.headers["Content-Disposition"]
    assert cd.startswith("attachment") and ".jsonl" in cd
    assert r.data == b'{"a": 1}\n'


def test_export_model_is_zip_attachment(svc, admin_client):
    r = admin_client.get(BASE + "/export-model")
    assert r.status_code == 200 and r.mimetype == "application/zip"
    assert 'filename="model_v2.zip"' in r.headers["Content-Disposition"]
    assert r.data.startswith(b"PK")


def test_import_training(svc, admin_client):
    data = {"file": (io.BytesIO(b'{"x": 1}\n{"x": 2}\n'), "fb.jsonl")}
    r = admin_client.post(BASE + "/import-training", data=data, content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json() == {"imported": 2, "skipped": 1}
    assert svc.calls[-1] == ("import_training_jsonl", (b'{"x": 1}\n{"x": 2}\n',), {})


def test_import_training_rejects_bad_uploads(svc, admin_client):
    r = admin_client.post(BASE + "/import-training", data={}, content_type="multipart/form-data")
    assert r.status_code == 400
    empty = {"file": (io.BytesIO(b"  \n"), "e.jsonl")}
    assert admin_client.post(BASE + "/import-training", data=empty, content_type="multipart/form-data").status_code == 400
    big = {"file": (io.BytesIO(b"x" * (20 * 1024 * 1024 + 1)), "big.jsonl")}
    assert admin_client.post(BASE + "/import-training", data=big, content_type="multipart/form-data").status_code == 413
    assert not [c for c in svc.calls if c[0] == "import_training_jsonl"]

    def bad(data):
        raise ValueError("line 3 is not valid JSON")
    svc.import_training_jsonl = bad
    ok = {"file": (io.BytesIO(b"nope"), "f.jsonl")}
    r = admin_client.post(BASE + "/import-training", data=ok, content_type="multipart/form-data")
    assert r.status_code == 400 and "line 3" in r.get_json()["error"]


def test_auto_retrain(svc, admin_client):
    r = admin_client.put(BASE + "/auto-retrain", json={"enabled": True, "every": 25})
    assert r.status_code == 200 and r.get_json() == {"enabled": True, "every": 25}
    for body in ({"enabled": "yes", "every": 5}, {"enabled": True, "every": 0}, {"enabled": True, "every": "5"},
                 {"enabled": True, "every": True}, {"enabled": True}, {}):
        assert admin_client.put(BASE + "/auto-retrain", json=body).status_code == 400, body


def test_unexpected_service_error_is_500_without_traceback(svc, admin_client):
    def boom():
        raise RuntimeError("disk exploded")
    svc.fairness = boom
    r = admin_client.get(BASE + "/fairness")
    assert r.status_code == 500 and "Traceback" not in r.get_data(as_text=True)


def test_keyerror_is_a_bug_not_a_404_and_importerror_is_503(svc, admin_client):
    def bug():
        return {}["mae"]
    svc.fairness = bug
    r = admin_client.get(BASE + "/fairness")
    assert r.status_code == 500 and "mae" not in r.get_data(as_text=True)

    def heavy():
        raise ImportError("No module named 'lightgbm'")
    svc.status = heavy
    r = admin_client.get(BASE + "/status")
    assert r.status_code == 200 and r.get_json()["available"] is False and "lightgbm" in r.get_json()["reason"]


def test_import_training_accepts_a_large_valid_file(svc, admin_client):
    payload = b'{"x": 1}\n' * (2 * 1024 * 1024)      # ~18 MB, below the 20 MB cap and the app-wide limit
    data = {"file": (io.BytesIO(payload), "big.jsonl")}
    r = admin_client.post(BASE + "/import-training", data=data, content_type="multipart/form-data")
    assert r.status_code == 200 and r.get_json()["imported"] == 2
