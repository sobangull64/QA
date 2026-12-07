"""Shared fixtures. Points the app at a throwaway SQLite DB and artifacts dir before backend is imported."""

import os
import tempfile
import time
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="qa_tests_"))
# Must be set before `backend.models` is imported: it builds the engine at import time.
os.environ["QA_DATABASE_URL"] = f"sqlite:///{(_TMP / 'test.db').as_posix()}"

from fastapi.testclient import TestClient  # noqa: E402

from backend import main  # noqa: E402


@pytest.fixture(scope="session")
def client():
    main.ARTIFACTS_DIR = _TMP / "artifacts"
    main.ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    main.UPLOADS_DIR = _TMP / "uploads"
    main.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def artifacts_dir(client):
    return main.ARTIFACTS_DIR


def wait_for_run(client, run_id, timeout_s=20.0):
    """Poll a run until it leaves queued/running; fail the test if it never does."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        run = client.get(f"/api/runs/{run_id}").json()
        if run["status"] not in ("queued", "running"):
            return run
        time.sleep(0.1)
    pytest.fail(f"Run {run_id} did not finish within {timeout_s}s")


def mock_suite(name, tests):
    return {"suite_name": name, "platform": "mock", "target_config": {"simulate_latency_ms": 0}, "tests": tests}
