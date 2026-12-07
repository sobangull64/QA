"""API end-to-end: seeding, CRUD/validation, a full mock run, exports, WebSocket, interrupted runs."""

import json

from backend import main
from backend.models import SessionLocal, TestRunORM, TestSuiteORM
from tests.conftest import mock_suite, wait_for_run


def test_fresh_database_seeds_one_sample_per_platform(client):
    platforms = {s["platform"] for s in client.get("/api/suites").json()}
    assert {"web", "android", "ios", "mock"} <= platforms


def test_templates_come_from_samples_and_are_valid_suites(client):
    templates = client.get("/api/templates").json()
    assert {t["platform"] for t in templates} == {"web", "android", "ios", "mock"}
    for template in templates:
        res = client.post("/api/suites/validate", json={"payload": template["suite"]})
        assert res.status_code == 200, template["key"]
        assert template["test_count"] == len(template["suite"]["tests"])


def test_validate_endpoint_reports_field_errors(client):
    bad = mock_suite("bad", [{"id": "TC-1", "name": "t", "steps": [{"action": "click"}]}])
    res = client.post("/api/suites/validate", json={"payload": bad})
    assert res.status_code == 422
    assert any("selector" in e["message"] for e in res.json()["errors"])


def test_validate_endpoint_reports_yaml_syntax_line(client):
    res = client.post("/api/suites/validate", json={"content": "suite_name: x\n  bad: [\n"})
    assert res.status_code == 422
    assert res.json()["errors"][0]["field"].startswith("line:")


def test_suite_crud_round_trip(client):
    created = client.post("/api/suites", json=mock_suite("crud", [
        {"id": "TC-1", "name": "t", "steps": [{"action": "wait", "value": 10}]}])).json()
    updated = client.put(f"/api/suites/{created['id']}", json={**mock_suite("crud-2", created["tests"])}).json()
    assert updated["suite_name"] == "crud-2"
    assert "suite_name: crud-2" in updated["raw_content"]
    assert client.delete(f"/api/suites/{created['id']}").status_code == 200
    assert client.get(f"/api/suites/{created['id']}").status_code == 404


def test_mock_run_groups_errors_by_severity_with_screenshots(client, artifacts_dir):
    suite = client.post("/api/suites", json=mock_suite("e2e", [
        {"id": "TC-PASS", "name": "passes", "steps": [
            {"action": "open", "value": "mock://app"},
            {"action": "wait", "value": 1500}]},
        {"id": "TC-MINOR", "name": "text mismatch", "steps": [
            {"action": "assert_text_equals", "selector": "#cart-badge", "expected": "3 items"}]},
        {"id": "TC-MID", "name": "missing element", "steps": [
            {"action": "click", "selector": "#missing-btn", "stop_on_fail": True},
            {"action": "click", "selector": "#next"}]},
        {"id": "TC-MAJOR", "name": "crash", "steps": [
            {"action": "open", "value": "mock://app/crash"}]},
    ])).json()

    run_id = client.post(f"/api/suites/{suite['id']}/run", json={}).json()["run_id"]
    run = wait_for_run(client, run_id)

    assert run["status"] == "failed"
    assert (run["total_tests"], run["passed_tests"], run["failed_tests"]) == (4, 1, 3)
    assert (run["major_count"], run["mid_count"], run["minor_count"]) == (1, 1, 1)
    assert [e["test_id"] for e in run["grouped_errors"]["major"]] == ["TC-MAJOR"]
    assert [e["test_id"] for e in run["grouped_errors"]["mid"]] == ["TC-MID"]
    assert [e["test_id"] for e in run["grouped_errors"]["minor"]] == ["TC-MINOR"]

    skipped = [s for s in run["step_results"] if s["status"] == "skipped"]
    assert [(s["test_id"], s["step_index"]) for s in skipped] == [("TC-MID", 2)]

    for errors in run["grouped_errors"].values():
        for err in errors:
            assert (artifacts_dir / err["screenshot_url"].removeprefix("/artifacts/")).exists()

    exported = client.get(f"/api/runs/{run_id}/export/json")
    assert exported.status_code == 200 and exported.json()["major_count"] == 1
    html = client.get(f"/api/runs/{run_id}/export/html")
    assert html.status_code == 200 and "data:image/png;base64," in html.text

    # Finished run: the WebSocket replays history and ends with run_finished.
    with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
        events = []
        while not events or events[-1]["type"] != "run_finished":
            events.append(ws.receive_json())
    assert events[0]["type"] == "run_started"


def test_running_a_suite_saved_before_a_schema_rule_returns_422(client):
    # Simulates a suite stored before assert_status was rejected on Android.
    db = SessionLocal()
    try:
        row = TestSuiteORM(
            suite_name="legacy android", platform="android",
            target_config_json=json.dumps({"apk_path": "a.apk"}),
            tests_json=json.dumps([{"id": "TC-1", "name": "t",
                                    "steps": [{"action": "assert_status", "expected": 200}]}]),
        )
        db.add(row)
        db.commit()
        suite_id = row.id
    finally:
        db.close()

    res = client.post(f"/api/suites/{suite_id}/run", json={})
    assert res.status_code == 422
    assert "not supported on android" in res.json()["detail"]["message"]


def test_websocket_for_unknown_run_does_not_hang(client):
    with client.websocket_connect("/ws/runs/987654") as ws:
        event = ws.receive_json()
    assert event["type"] == "run_finished" and event["status"] == "not_found"


def test_interrupted_runs_are_marked_failed_on_startup(client):
    db = SessionLocal()
    try:
        run = TestRunORM(suite_name="stuck", platform="mock", status="running")
        db.add(run)
        db.commit()
        run_id = run.id
    finally:
        db.close()

    main.mark_interrupted_runs()

    assert client.get(f"/api/runs/{run_id}").json()["status"] == "failed"
    with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
        assert ws.receive_json()["status"] == "failed"
