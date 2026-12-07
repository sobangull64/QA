"""Android setup endpoints: device list, installed apps, launch activity and Appium status.

adb and Appium are faked, so these run without a device.
"""
import io
import json
import subprocess
import urllib.error

import pytest

from backend import main


def fake_run(stdout="", returncode=0, stderr=""):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, returncode, stdout=stdout, stderr=stderr)

    run.calls = calls
    return run


def test_adb_devices_reports_model_names(client, monkeypatch):
    out = (
        "List of devices attached\n"
        "emulator-5554 device product:sdk_gphone64 model:sdk_gphone64_x86_64 device:emu64x transport_id:1\n"
        "R58M123 unauthorized usb:1-1 transport_id:2\n"
    )
    monkeypatch.setattr(main.subprocess, "run", fake_run(out))
    body = client.get("/api/devices/adb").json()
    assert body["connected_count"] == 1
    assert body["devices"][0] == {"serial": "emulator-5554", "state": "device", "model": "sdk gphone64 x86 64"}
    assert body["devices"][1]["model"] == "R58M123"  # no model reported -> serial


def test_installed_packages_are_sorted_and_stripped(client, monkeypatch):
    run = fake_run("package:com.b.app\npackage:com.a.app\n\n")
    monkeypatch.setattr(main.subprocess, "run", run)
    body = client.get("/api/devices/adb/emulator-5554/packages").json()
    assert body["packages"] == ["com.a.app", "com.b.app"]
    assert run.calls[0] == ["adb", "-s", "emulator-5554", "shell", "pm", "list", "packages", "-3"]


def test_launch_activity_resolved(client, monkeypatch):
    monkeypatch.setattr(main.subprocess, "run", fake_run("priority=0 preferredOrder=0\ncom.a.app/.MainActivity\n"))
    body = client.get("/api/devices/adb/emulator-5554/packages/com.a.app/launch-activity").json()
    assert body == {"package": "com.a.app", "activity": ".MainActivity"}


def test_launch_activity_missing_is_404(client, monkeypatch):
    monkeypatch.setattr(main.subprocess, "run", fake_run("No activity found\n"))
    res = client.get("/api/devices/adb/emulator-5554/packages/com.a.app/launch-activity")
    assert res.status_code == 404


@pytest.mark.parametrize("path", [
    "/api/devices/adb/bad;serial/packages",
    "/api/devices/adb/emulator-5554/packages/not a package/launch-activity",
    "/api/devices/adb/emulator-5554/packages/com.a;rm/launch-activity",
])
def test_unsafe_serial_or_package_rejected_before_adb_runs(client, monkeypatch, path):
    run = fake_run()
    monkeypatch.setattr(main.subprocess, "run", run)
    assert client.get(path).status_code == 422
    assert run.calls == []


def test_adb_failure_is_reported(client, monkeypatch):
    monkeypatch.setattr(main.subprocess, "run", fake_run(returncode=1, stderr="error: device offline\n"))
    res = client.get("/api/devices/adb/emulator-5554/packages")
    assert res.status_code == 502
    assert "device offline" in res.json()["detail"]


def test_adb_missing_is_503(client, monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("adb")
    monkeypatch.setattr(main.subprocess, "run", missing)
    assert client.get("/api/devices/adb/emulator-5554/packages").status_code == 503


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_appium_ready(client, monkeypatch):
    payload = {"value": {"ready": True, "message": "ok", "build": {"version": "2.11.0"}}}
    seen = []

    def urlopen(url, timeout):
        seen.append(url)
        return FakeResponse(json.dumps(payload).encode())

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    body = client.get("/api/devices/appium", params={"url": "http://127.0.0.1:4723/"}).json()
    assert body["reachable"] and body["ready"] and body["version"] == "2.11.0"
    assert seen == ["http://127.0.0.1:4723/status"]


def test_appium_not_running(client, monkeypatch):
    def refused(url, timeout):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr(main.urllib.request, "urlopen", refused)
    body = client.get("/api/devices/appium").json()
    assert body["reachable"] is False
    assert "connection refused" in body["message"]


def test_appium_url_must_be_http(client):
    assert client.get("/api/devices/appium", params={"url": "file:///etc/passwd"}).status_code == 422


def test_guided_android_suite_saves(client):
    """The suite the Android setup creates (installed app, starter step) is valid."""
    parsed = client.post("/api/steps/parse", json={"script": "Open the app [stop, timeout 20s]\nWait 2 seconds"}).json()
    assert parsed["errors"] == []
    suite = {
        "suite_name": "Guided Android",
        "platform": "android",
        "target_config": {"appium_url": "http://127.0.0.1:4723", "deviceName": "Pixel", "udid": "emulator-5554",
                          "appPackage": "com.a.app", "appActivity": ".MainActivity", "autoGrantPermissions": True},
        "tests": parsed["tests"],
    }
    res = client.post("/api/suites", json=suite)
    assert res.status_code in (200, 201), res.text
    client.delete(f"/api/suites/{res.json()['id']}")
