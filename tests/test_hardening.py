"""Step-5 hardening: run history kept on suite delete, safe uploads, run deletion, log retention, SQLite pragmas."""

import pytest
from sqlalchemy import text

from backend import main
from backend.engine import RunLogBroker
from backend.models import SessionLocal, TestRunORM, engine
from tests.conftest import mock_suite, wait_for_run

VALID_YAML = b"""suite_name: Uploaded YAML
platform: mock
tests:
  - id: TC-1
    name: t
    steps:
      - action: wait
        value: 10
"""


def upload(client, name, data):
    return client.post("/api/uploads", files={"file": (name, data, "application/octet-stream")})


def run_mock_suite(client, name):
    suite = client.post("/api/suites", json=mock_suite(name, [
        {"id": "TC-1", "name": "fails", "steps": [{"action": "click", "selector": "#missing"}]}])).json()
    run_id = client.post(f"/api/suites/{suite['id']}/run", json={}).json()["run_id"]
    wait_for_run(client, run_id)
    return suite, run_id


# --- C1: deleting a suite keeps its run history ------------------------------

def test_deleting_suite_keeps_its_runs(client):
    suite, run_id = run_mock_suite(client, "to delete")
    assert client.delete(f"/api/suites/{suite['id']}").status_code == 200

    run = client.get(f"/api/runs/{run_id}").json()
    assert run["suite_id"] is None
    assert run["suite_name"] == "to delete"
    assert len(run["grouped_errors"]["mid"]) == 1


# --- B6: uploads -------------------------------------------------------------

def test_upload_rejects_unknown_extension(client):
    res = upload(client, "notes.exe", b"MZ")
    assert res.status_code == 400
    assert "Unsupported file type" in res.json()["detail"]


def test_upload_never_overwrites_same_name(client):
    first = upload(client, "my app.apk", b"one").json()
    second = upload(client, "my app.apk", b"two").json()
    assert first["filename"] == "my_app.apk"
    assert second["filename"] == "my_app-1.apk"
    assert (main.UPLOADS_DIR / "my_app.apk").read_bytes() == b"one"


def test_upload_over_limit_is_rejected_and_not_kept(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 10)
    monkeypatch.setattr(main, "UPLOAD_CHUNK_BYTES", 4)
    res = upload(client, "big.apk", b"x" * 11)
    assert res.status_code == 413
    assert not list(main.UPLOADS_DIR.glob("big*.apk"))


def test_upload_empty_binary_rejected(client):
    assert upload(client, "empty.ipa", b"").status_code == 400
    assert not list(main.UPLOADS_DIR.glob("empty*.ipa"))


def test_invalid_suite_upload_writes_nothing(client):
    res = upload(client, "broken.yaml", b"suite_name: x\nplatform: mock\ntests: []\n")
    assert res.status_code == 422
    assert not list(main.UPLOADS_DIR.glob("broken*.yaml"))


def test_non_utf8_suite_upload_is_422_not_500(client):
    assert upload(client, "latin1.yaml", "suite_name: caf\xe9".encode("latin-1")).status_code == 422


def test_valid_suite_upload_is_imported(client):
    res = upload(client, "suite.yaml", VALID_YAML).json()
    assert res["imported_suite"]["suite_name"] == "Uploaded YAML"
    assert (main.UPLOADS_DIR / res["filename"]).exists()


# --- D7: deleting runs -------------------------------------------------------

def test_delete_run_removes_rows_and_screenshots(client, artifacts_dir):
    _, run_id = run_mock_suite(client, "delete run")
    run_dir = artifacts_dir / f"run_{run_id}"
    assert run_dir.exists()

    assert client.delete(f"/api/runs/{run_id}").status_code == 200
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert not run_dir.exists()
    assert client.delete(f"/api/runs/{run_id}").status_code == 404


def test_cannot_delete_active_run(client):
    db = SessionLocal()
    try:
        run = TestRunORM(suite_name="busy", platform="mock", status="running")
        db.add(run)
        db.commit()
        run_id = run.id
    finally:
        db.close()
    assert client.delete(f"/api/runs/{run_id}").status_code == 409
    main.mark_interrupted_runs()  # leave no fake "running" row behind for other tests


# --- B7: log broker retention -------------------------------------------------

def test_broker_drops_finished_history_after_retention():
    now = [1000.0]
    broker = RunLogBroker(retention_s=60, clock=lambda: now[0])
    broker.publish(1, {"type": "run_started"})
    broker.publish(1, {"type": "run_finished"})
    broker.publish(2, {"type": "run_started"})  # still running: must be kept

    history, _, done = broker.subscribe(1)
    assert done and len(history) == 2

    now[0] += 61
    broker.prune()
    assert broker.tracked_run_ids() == {2}
    history, _, done = broker.subscribe(1)
    assert history == [] and not done  # WS handler then answers from the DB


def test_broker_unsubscribe_cleans_up():
    broker = RunLogBroker()
    _, queue, _ = broker.subscribe(5)
    broker.unsubscribe(5, queue)
    assert 5 not in broker._subscribers


# --- D5: SQLite configuration ------------------------------------------------

@pytest.mark.parametrize("pragma, expected", [("journal_mode", "wal"), ("foreign_keys", 1)])
def test_sqlite_pragmas(pragma, expected):
    with engine.connect() as conn:
        assert conn.execute(text(f"PRAGMA {pragma}")).scalar() == expected
