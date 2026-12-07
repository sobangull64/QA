"""FastAPI server providing REST API, WebSocket live execution logs, and static frontend."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Optional
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from backend.engine import create_and_start_run, log_broker
from backend.loader import (
    SuiteValidationException,
    dump_suite_yaml,
    format_pydantic_errors,
    load_suite_file,
    orm_to_suite_response,
    parse_and_validate_suite,
    validate_suite_dict,
)
from backend.models import (
    BASE_DIR,
    ImportSuiteRequest,
    RunDetailResponse,
    RunSuiteRequest,
    SessionLocal,
    SuiteResponse,
    TestRunORM,
    TestSuiteORM,
    TestSuiteSchema,
    ValidateSuiteRequest,
    engine,
    init_db,
)
from backend.phrases import PHRASE_EXAMPLES, PhraseError, format_script, parse_script
from backend.reporter import build_run_detail, export_run_html, export_run_json

FRONTEND_DIR = BASE_DIR / "frontend"
UPLOADS_DIR = BASE_DIR / "uploads"
ARTIFACTS_DIR = BASE_DIR / "artifacts"
SAMPLES_DIR = BASE_DIR / "samples"
ACTIVE_RUN_STATUSES = ("queued", "running")

UPLOAD_EXTENSIONS = {".apk", ".ipa", ".zip", ".yaml", ".yml", ".json"}
SUITE_EXTENSIONS = {".yaml", ".yml", ".json"}
MAX_UPLOAD_BYTES = int(os.environ.get("QA_MAX_UPLOAD_MB", "512")) * 1024 * 1024
MAX_SUITE_BYTES = 5 * 1024 * 1024
UPLOAD_CHUNK_BYTES = 1024 * 1024

logger = logging.getLogger(__name__)


def ensure_directories() -> None:
    """Ensure uploads, artifacts, and samples directories exist."""
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)


def seed_sample_suites() -> None:
    """Load sample YAML/JSON suites from samples/ into SQLite if not already seeded."""
    if not SAMPLES_DIR.exists():
        return
    db = SessionLocal()
    try:
        existing_names = {
            row[0] for row in db.execute(select(TestSuiteORM.suite_name)).all()
        }
        for file_path in sorted(SAMPLES_DIR.glob("*.y*ml")) + sorted(SAMPLES_DIR.glob("*.json")):
            try:
                schema, raw_text, fmt = load_suite_file(file_path)
            except Exception:
                continue
            if schema.suite_name in existing_names:
                continue
            row = TestSuiteORM(
                suite_name=schema.suite_name,
                platform=schema.platform.value,
                target_config_json=json.dumps(schema.target_config),
                tests_json=json.dumps([t.model_dump(mode="json", exclude_none=True) for t in schema.tests]),
                raw_content=raw_text,
                source_format=fmt,
            )
            db.add(row)
            existing_names.add(schema.suite_name)
        db.commit()
    finally:
        db.close()


def mark_interrupted_runs() -> None:
    """Fail runs left queued/running by a previous process; their worker thread is gone."""
    db = SessionLocal()
    try:
        stale = db.execute(
            select(TestRunORM).where(TestRunORM.status.in_(ACTIVE_RUN_STATUSES))
        ).scalars().all()
        for run in stale:
            run.status = "failed"
            run.finished_at = run.finished_at or datetime.now(timezone.utc)
        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_directories()
    # Seed samples only on a fresh database, so suites the user deleted don't reappear on restart.
    is_fresh_db = not inspect(engine).has_table(TestSuiteORM.__tablename__)
    init_db()
    if is_fresh_db:
        seed_sample_suites()
    mark_interrupted_runs()
    yield


app = FastAPI(
    title="Deterministic QA Automation Studio",
    version="1.0.0",
    description="100% deterministic cross-platform QA automation engine (Web, Android, iOS, Mock).",
    lifespan=lifespan,
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Health & Built-in Deterministic Web Test Portal (for local Web verification)
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "mode": "deterministic"}


@app.get("/test-portal", response_class=HTMLResponse)
def built_in_test_portal() -> str:
    """Deterministic local web portal used by sample web suites and self-verification."""
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>QA Sample Portal</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; padding: 40px; }
    .card { max-width: 480px; margin: 0 auto; background: #1e293b; padding: 24px; border-radius: 12px; border: 1px solid #334155; }
    input, select, button { width: 100%; padding: 10px; margin: 8px 0 14px; border-radius: 6px; border: 1px solid #475569; background: #0f172a; color: #f8fafc; box-sizing: border-box; }
    button { background: #2563eb; border: none; font-weight: 600; cursor: pointer; }
    .hidden { display: none; }
    #status-banner { padding: 10px; border-radius: 6px; background: #064e3b; color: #6ee7b7; margin-top: 12px; }
  </style>
</head>
<body>
  <div class="card">
    <h1 id="portal-title">Acme QA Portal</h1>
    <p id="portal-subtitle">Deterministic Test Target</p>
    <label for="username">Username</label>
    <input id="username" type="text" placeholder="Enter username" />
    <label for="role">Role</label>
    <select id="role">
      <option value="viewer">Viewer</option>
      <option value="qa_lead">QA Lead</option>
      <option value="admin">Administrator</option>
    </select>
    <button id="login-btn" type="button" onclick="handleSignIn()">Sign In</button>
    <div id="status-banner" class="hidden"></div>
  </div>
  <script>
    function handleSignIn() {
      const user = document.getElementById("username").value || "guest";
      const role = document.getElementById("role").value;
      const banner = document.getElementById("status-banner");
      banner.textContent = "Signed in as " + user + " (" + role + ")";
      banner.classList.remove("hidden");
      history.replaceState({}, "", "/test-portal?signed_in=true");
    }
  </script>
</body>
</html>"""


# ---------------------------------------------------------------------------
# ADB Device Detection
# ---------------------------------------------------------------------------


@app.get("/api/devices/adb")
def check_adb_devices() -> dict[str, Any]:
    """Run `adb devices -l` deterministically via subprocess and parse connected devices."""
    try:
        proc = subprocess.run(
            ["adb", "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        devices: list[dict[str, str]] = []
        for line in lines:
            if line.lower().startswith("list of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                details = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
                model = details.get("model", "").replace("_", " ")
                devices.append({"serial": parts[0], "state": parts[1], "model": model or parts[0]})
        online = [d for d in devices if d["state"] == "device"]
        return {
            "adb_available": True,
            "connected_count": len(online),
            "devices": devices,
            "message": f"{len(online)} Android device(s) ready" if online else "ADB ready (no devices attached)",
        }
    except FileNotFoundError:
        return {
            "adb_available": False,
            "connected_count": 0,
            "devices": [],
            "message": "ADB not installed on PATH",
        }
    except subprocess.TimeoutExpired:
        return {
            "adb_available": False,
            "connected_count": 0,
            "devices": [],
            "message": "ADB check timed out",
        }


ADB_SERIAL_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")
ANDROID_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
APPIUM_STATUS_TIMEOUT_S = 3
ADB_COMMAND_TIMEOUT_S = 15


def _run_adb(serial: str, *args: str) -> str:
    """Run an adb command against one device; arguments are passed as a list (no shell)."""
    if not ADB_SERIAL_RE.match(serial):
        raise HTTPException(status_code=422, detail="Invalid device serial.")
    try:
        proc = subprocess.run(
            ["adb", "-s", serial, *args],
            capture_output=True, text=True, timeout=ADB_COMMAND_TIMEOUT_S, check=False,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail="ADB is not installed or not on PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail="The device did not answer in time.") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:] or ["unknown error"]
        raise HTTPException(status_code=502, detail=f"ADB failed: {tail[0]}")
    return proc.stdout


@app.get("/api/devices/adb/{serial}/packages")
def list_device_packages(serial: str) -> dict[str, Any]:
    """Apps the user installed on the device (system apps excluded), sorted by package name."""
    out = _run_adb(serial, "shell", "pm", "list", "packages", "-3")
    packages = sorted(
        line.strip().removeprefix("package:") for line in out.splitlines() if line.strip().startswith("package:")
    )
    return {"serial": serial, "packages": packages}


@app.get("/api/devices/adb/{serial}/packages/{package}/launch-activity")
def resolve_launch_activity(serial: str, package: str) -> dict[str, str]:
    """The activity Android starts when the app icon is tapped (needed as appActivity)."""
    if not ANDROID_PACKAGE_RE.match(package):
        raise HTTPException(status_code=422, detail="Invalid Android package name.")
    out = _run_adb(serial, "shell", "cmd", "package", "resolve-activity", "--brief", package)
    component = next((l.strip() for l in reversed(out.splitlines()) if "/" in l), None)
    if not component:
        raise HTTPException(status_code=404, detail=f"'{package}' has no launchable screen.")
    pkg, activity = component.split("/", 1)
    return {"package": pkg, "activity": activity}


@app.get("/api/devices/appium")
def check_appium(url: str = "http://127.0.0.1:4723") -> dict[str, Any]:
    """Is an Appium server answering at `url`? Used before Android/iOS runs and in the picker."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=422, detail="Appium URL must look like http://127.0.0.1:4723")
    status_url = url.rstrip("/") + "/status"
    try:
        with urllib.request.urlopen(status_url, timeout=APPIUM_STATUS_TIMEOUT_S) as resp:
            body = json.loads(resp.read() or b"{}")
    except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as exc:
        return {"url": url, "reachable": False, "ready": False,
                "message": f"Appium is not reachable at {url} ({getattr(exc, 'reason', exc)})."}
    value = body.get("value") or {}
    ready = bool(value.get("ready", True))
    return {
        "url": url,
        "reachable": True,
        "ready": ready,
        "version": (value.get("build") or {}).get("version"),
        "message": value.get("message") or ("Appium is ready." if ready else "Appium is busy."),
    }


# ---------------------------------------------------------------------------
# Suites CRUD, Validation, Import & File Uploads
# ---------------------------------------------------------------------------


class ParseScriptRequest(BaseModel):
    script: str = Field(..., max_length=500_000)


class FormatScriptRequest(BaseModel):
    tests: list[dict[str, Any]]


@app.get("/api/steps/phrases")
def list_phrases() -> list[dict[str, str]]:
    """Supported plain-English sentences with a short explanation each (for the UI help)."""
    return [{"example": example, "meaning": meaning} for example, meaning in PHRASE_EXAMPLES]


@app.post("/api/steps/parse")
def parse_steps(req: ParseScriptRequest) -> dict[str, Any]:
    """Plain-English script -> tests. Errors carry the 1-based line number; nothing is saved."""
    result = parse_script(req.script)
    return {"tests": result.tests, "errors": result.errors, "lines": result.lines}


@app.post("/api/steps/format")
def format_steps(req: FormatScriptRequest) -> dict[str, str]:
    """Tests -> plain-English script (inverse of /api/steps/parse)."""
    try:
        return {"script": format_script(req.tests)}
    except PhraseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/templates")
def list_templates() -> list[dict[str, Any]]:
    """Starter suites for the 'New Test Suite' picker, read from samples/ (same files that seed the DB)."""
    templates: list[dict[str, Any]] = []
    for file_path in sorted(SAMPLES_DIR.glob("*.y*ml")) + sorted(SAMPLES_DIR.glob("*.json")):
        try:
            schema, _, _ = load_suite_file(file_path)
        except (SuiteValidationException, OSError) as exc:
            logger.warning("Skipping invalid template %s: %s", file_path.name, exc)
            continue
        templates.append(
            {
                "key": file_path.stem,
                "suite_name": schema.suite_name,
                "platform": schema.platform.value,
                "test_count": len(schema.tests),
                "suite": schema.model_dump(mode="json", exclude_none=True),
            }
        )
    return templates


@app.get("/api/suites", response_model=list[SuiteResponse])
def list_suites(db: Session = Depends(get_db)) -> list[SuiteResponse]:
    rows = db.execute(select(TestSuiteORM).order_by(TestSuiteORM.id.asc())).scalars().all()
    return [orm_to_suite_response(row) for row in rows]


@app.get("/api/suites/{suite_id}", response_model=SuiteResponse)
def get_suite(suite_id: int, db: Session = Depends(get_db)) -> SuiteResponse:
    row = db.get(TestSuiteORM, suite_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Test suite not found.")
    return orm_to_suite_response(row)


@app.post("/api/suites", response_model=SuiteResponse, status_code=201)
def create_suite(payload: TestSuiteSchema, db: Session = Depends(get_db)) -> SuiteResponse:
    raw_yaml = dump_suite_yaml(payload)
    row = TestSuiteORM(
        suite_name=payload.suite_name,
        platform=payload.platform.value,
        target_config_json=json.dumps(payload.target_config),
        tests_json=json.dumps([t.model_dump(mode="json", exclude_none=True) for t in payload.tests]),
        raw_content=raw_yaml,
        source_format="yaml",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return orm_to_suite_response(row)


@app.put("/api/suites/{suite_id}", response_model=SuiteResponse)
def update_suite(
    suite_id: int, payload: TestSuiteSchema, db: Session = Depends(get_db)
) -> SuiteResponse:
    row = db.get(TestSuiteORM, suite_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Test suite not found.")
    row.suite_name = payload.suite_name
    row.platform = payload.platform.value
    row.target_config_json = json.dumps(payload.target_config)
    row.tests_json = json.dumps(
        [t.model_dump(mode="json", exclude_none=True) for t in payload.tests]
    )
    row.raw_content = dump_suite_yaml(payload)
    row.source_format = "yaml"
    db.commit()
    db.refresh(row)
    return orm_to_suite_response(row)


@app.delete("/api/suites/{suite_id}")
def delete_suite(suite_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TestSuiteORM, suite_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Test suite not found.")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": suite_id}


@app.post("/api/suites/validate")
def validate_suite_endpoint(req: ValidateSuiteRequest) -> dict[str, Any]:
    """Validate raw YAML/JSON text or structured JSON payload without saving."""
    try:
        if req.payload is not None:
            schema = validate_suite_dict(req.payload)
            return {
                "valid": True,
                "format": "json",
                "suite": schema.model_dump(mode="json", exclude_none=True),
                "yaml": dump_suite_yaml(schema),
                "errors": [],
            }
        if req.content is not None:
            schema, detected = parse_and_validate_suite(req.content, req.format)
            return {
                "valid": True,
                "format": detected,
                "suite": schema.model_dump(mode="json", exclude_none=True),
                "yaml": dump_suite_yaml(schema),
                "errors": [],
            }
        raise SuiteValidationException("Provide either 'content' or 'payload' to validate.")
    except SuiteValidationException as exc:
        return JSONResponse(
            status_code=422,
            content={"valid": False, "message": exc.message, "errors": exc.errors},
        )


@app.post("/api/suites/import", response_model=SuiteResponse, status_code=201)
def import_suite(req: ImportSuiteRequest, db: Session = Depends(get_db)) -> SuiteResponse:
    """Parse, validate, and save a YAML or JSON test suite."""
    try:
        schema, detected = parse_and_validate_suite(req.content, req.format)
    except SuiteValidationException as exc:
        raise HTTPException(status_code=422, detail={"message": exc.message, "errors": exc.errors})

    row = TestSuiteORM(
        suite_name=schema.suite_name,
        platform=schema.platform.value,
        target_config_json=json.dumps(schema.target_config),
        tests_json=json.dumps([t.model_dump(mode="json", exclude_none=True) for t in schema.tests]),
        raw_content=req.content,
        source_format=detected,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return orm_to_suite_response(row)


def _claim_upload_path(safe_name: str) -> tuple[Path, BinaryIO]:
    """Atomically create a new file in uploads/, adding -1, -2... instead of overwriting."""
    base = UPLOADS_DIR / safe_name
    for n in range(1000):
        candidate = base if n == 0 else base.with_name(f"{base.stem}-{n}{base.suffix}")
        try:
            return candidate, candidate.open("xb")
        except FileExistsError:
            continue
    raise HTTPException(status_code=409, detail=f"Too many uploads named '{safe_name}'. Rename the file.")


async def _write_upload(safe_name: str, chunks) -> tuple[Path, int]:
    """Write chunks to a new upload file; removes the partial file on any failure."""
    dest, out = _claim_upload_path(safe_name)
    size = 0
    try:
        with out:
            async for chunk in chunks:
                size += len(chunk)
                await run_in_threadpool(out.write, chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    return dest, size


async def _limited_chunks(file: UploadFile, max_bytes: int):
    """Yield the upload in chunks, failing with 413 as soon as it exceeds max_bytes."""
    total = 0
    while chunk := await file.read(UPLOAD_CHUNK_BYTES):
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File is larger than the {max_bytes // (1024 * 1024)} MB upload limit (set QA_MAX_UPLOAD_MB).",
            )
        yield chunk


async def _single_chunk(data: bytes):
    yield data


@app.post("/api/uploads")
async def upload_file(file: UploadFile = File(...), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Upload an app binary (.apk/.ipa/.zip) or a YAML/JSON suite (validated and imported) into uploads/."""
    ensure_directories()
    filename = Path(file.filename or "").name
    ext = Path(filename).suffix.lower()
    if ext not in UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext or filename or 'none'}'. Allowed: "
            f"{', '.join(sorted(UPLOAD_EXTENSIONS))}. Zip an iOS .app bundle before uploading.",
        )
    safe_name = "".join(c if c.isalnum() or c in "._-" else "_" for c in filename)

    imported_suite: Optional[SuiteResponse] = None
    if ext in SUITE_EXTENSIONS:
        # Validate fully before anything touches the disk or the DB.
        content = b"".join([chunk async for chunk in _limited_chunks(file, MAX_SUITE_BYTES)])
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=422, detail="Suite file is not valid UTF-8 text.") from exc
        try:
            schema, detected = parse_and_validate_suite(text, ext.lstrip("."))
        except SuiteValidationException as exc:
            raise HTTPException(status_code=422, detail={"message": exc.message, "errors": exc.errors}) from exc
        dest, size = await _write_upload(safe_name, _single_chunk(content))
        row = TestSuiteORM(
            suite_name=schema.suite_name,
            platform=schema.platform.value,
            target_config_json=json.dumps(schema.target_config),
            tests_json=json.dumps([t.model_dump(mode="json", exclude_none=True) for t in schema.tests]),
            raw_content=text,
            source_format=detected,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        imported_suite = orm_to_suite_response(row)
    else:
        dest, size = await _write_upload(safe_name, _limited_chunks(file, MAX_UPLOAD_BYTES))
        if size == 0:
            dest.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    return {
        "filename": dest.name,
        "path": str(dest.resolve()),
        "size_bytes": size,
        "imported_suite": imported_suite.model_dump(mode="json") if imported_suite else None,
    }


# ---------------------------------------------------------------------------
# Execution, Run Results, Reports & WebSocket Live Logs
# ---------------------------------------------------------------------------


@app.post("/api/suites/{suite_id}/run")
async def run_suite(
    suite_id: int,
    req: Optional[RunSuiteRequest] = None,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.get(TestSuiteORM, suite_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Test suite not found.")

    ensure_directories()
    loop = asyncio.get_running_loop()
    headless_override = req.headless if req is not None else None
    try:
        run_id = create_and_start_run(
            row, artifacts_dir=ARTIFACTS_DIR, headless_override=headless_override, loop=loop
        )
    except ValidationError as exc:
        # Suites saved before a schema rule was added can be invalid now; report it, don't 500.
        errors = format_pydantic_errors(exc)
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Suite is invalid; open it, fix the errors and save: "
                + "; ".join(e["message"] for e in errors[:3]),
                "errors": errors,
            },
        ) from exc
    return {"run_id": run_id, "suite_id": suite_id, "status": "queued"}


@app.get("/api/runs")
def list_runs(limit: int = 25, db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (
        db.execute(select(TestRunORM).order_by(TestRunORM.id.desc()).limit(limit))
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "suite_id": r.suite_id,
            "suite_name": r.suite_name,
            "platform": r.platform,
            "status": r.status,
            "total_tests": r.total_tests,
            "passed_tests": r.passed_tests,
            "failed_tests": r.failed_tests,
            "major_count": r.major_count,
            "mid_count": r.mid_count,
            "minor_count": r.minor_count,
            "duration_ms": r.duration_ms,
            "started_at": r.started_at,
        }
        for r in rows
    ]


@app.get("/api/runs/{run_id}", response_model=RunDetailResponse)
def get_run_detail(run_id: int, db: Session = Depends(get_db)) -> RunDetailResponse:
    detail = build_run_detail(db, run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Test run not found.")
    return detail


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a finished run: its step results, errors and screenshot folder."""
    run = db.get(TestRunORM, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Test run not found.")
    if run.status in ACTIVE_RUN_STATUSES:
        raise HTTPException(status_code=409, detail="Run is still in progress; wait for it to finish.")
    db.delete(run)
    db.commit()
    log_broker.forget(run_id)

    run_dir = ARTIFACTS_DIR / f"run_{run_id}"
    try:
        shutil.rmtree(run_dir)
    except FileNotFoundError:
        pass
    except OSError as exc:
        # The DB rows are gone; leftover files are harmless, so report but don't fail the request.
        logger.warning("Run %s deleted but its artifacts folder could not be removed: %s", run_id, exc)
    return {"deleted": True, "id": run_id}


@app.get("/api/runs/{run_id}/export/json")
def export_run_json_endpoint(run_id: int, db: Session = Depends(get_db)) -> Response:
    payload = export_run_json(db, run_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Test run not found.")
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="qa_run_{run_id}.json"'},
    )


@app.get("/api/runs/{run_id}/export/html")
def export_run_html_endpoint(run_id: int, db: Session = Depends(get_db)) -> Response:
    html_content = export_run_html(db, run_id, ARTIFACTS_DIR)
    if html_content is None:
        raise HTTPException(status_code=404, detail="Test run not found.")
    return Response(
        content=html_content,
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="qa_run_{run_id}.html"'},
    )


@app.websocket("/ws/runs/{run_id}")
async def websocket_run_logs(websocket: WebSocket, run_id: int) -> None:
    await websocket.accept()
    history, queue, is_done = log_broker.subscribe(run_id)
    try:
        if not history and not is_done:
            # No live events in memory (unknown run, or server restarted): answer from the DB
            # instead of waiting forever for events that will never come.
            db = SessionLocal()
            try:
                run = db.get(TestRunORM, run_id)
                final_status = None if run is None else run.status
            finally:
                db.close()
            if final_status not in ACTIVE_RUN_STATUSES:
                await websocket.send_json(
                    {
                        "type": "run_finished",
                        "run_id": run_id,
                        "status": final_status or "not_found",
                        "message": f"Run #{run_id} is not active (status: {final_status or 'not found'}).",
                    }
                )
                return
        for event in history:
            await websocket.send_json(event)
        if is_done:
            return
        while True:
            event = await queue.get()
            await websocket.send_json(event)
            if event.get("type") == "run_finished":
                break
    except WebSocketDisconnect:
        pass
    finally:
        log_broker.unsubscribe(run_id, queue)


# Mount static directories at the end so API routes take priority
ensure_directories()
app.mount("/artifacts", StaticFiles(directory=str(ARTIFACTS_DIR)), name="artifacts")
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
