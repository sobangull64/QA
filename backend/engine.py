"""Deterministic sequential test execution engine with retry, screenshot capture, and severity rules."""

from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.drivers.base import BaseDriver, DriverError, StepExecutionResult
from backend.drivers.mobile_driver import MobileDriver
from backend.drivers.mock_driver import MockDriver
from backend.drivers.web_driver import WebDriver
from backend.models import (
    ActionType,
    PlatformType,
    SessionLocal,
    SeverityLevel,
    StepSchema,
    TestCaseSchema,
    TestErrorORM,
    TestRunORM,
    TestStepResultORM,
    TestSuiteORM,
    TestSuiteSchema,
)

UI_ASSERTION_ACTIONS = {
    ActionType.ASSERT_TEXT_CONTAINS,
    ActionType.ASSERT_TEXT_EQUALS,
    ActionType.ASSERT_VISIBLE,
}
MAJOR_ACTIONS = {
    ActionType.OPEN,
    ActionType.ASSERT_STATUS,
}


def classify_severity(
    step: StepSchema,
    test_case: TestCaseSchema,
    failure_category: str = "functional",
) -> SeverityLevel:
    """
    Deterministic severity resolution:
    1. Explicit step.severity if set.
    2. Else test_case.default_severity if set.
    3. Else deterministic fallback:
       - UI/text assertion mismatches -> minor
       - Navigation/crash/submit/session/status failures -> major
       - Functional/input/interaction errors -> mid
    """
    if step.severity is not None:
        return step.severity
    if test_case.default_severity is not None:
        return test_case.default_severity

    cat = (failure_category or "").lower()
    if cat in {"navigation", "session", "crash", "submit"} or step.action in MAJOR_ACTIONS:
        return SeverityLevel.MAJOR
    if step.action == ActionType.CLICK and step.selector and "submit" in step.selector.lower():
        return SeverityLevel.MAJOR
    if cat == "ui_assertion" or step.action in UI_ASSERTION_ACTIONS:
        return SeverityLevel.MINOR
    return SeverityLevel.MID


class RunLogBroker:
    """Pub/sub broker for streaming run logs to WebSocket subscribers.

    Events are published on the event loop thread (via call_soon_threadsafe). Finished runs'
    event history is dropped after `retention_s`, so memory doesn't grow with every run; a late
    WebSocket client then gets the final status from the DB instead (see main.websocket_run_logs).
    """

    def __init__(self, retention_s: float = 600.0, clock=time.monotonic) -> None:
        self._history: dict[int, list[dict[str, Any]]] = {}
        self._subscribers: dict[int, list[asyncio.Queue[dict[str, Any]]]] = {}
        self._finished_at: dict[int, float] = {}
        self._retention_s = retention_s
        self._clock = clock

    def subscribe(self, run_id: int) -> tuple[list[dict[str, Any]], asyncio.Queue[dict[str, Any]], bool]:
        self.prune()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.setdefault(run_id, []).append(queue)
        history = list(self._history.get(run_id, []))
        is_done = run_id in self._finished_at
        return history, queue, is_done

    def unsubscribe(self, run_id: int, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(run_id)
        if subs and queue in subs:
            subs.remove(queue)
        if not subs:
            self._subscribers.pop(run_id, None)

    def publish(self, run_id: int, event: dict[str, Any]) -> None:
        self._history.setdefault(run_id, []).append(event)
        if event.get("type") == "run_finished":
            self._finished_at[run_id] = self._clock()
            self.prune()
        for queue in list(self._subscribers.get(run_id, [])):
            queue.put_nowait(event)

    def forget(self, run_id: int) -> None:
        """Drop a run's buffered events (e.g. when the run is deleted)."""
        self._history.pop(run_id, None)
        self._finished_at.pop(run_id, None)

    def prune(self) -> None:
        """Drop history of runs that finished more than `retention_s` ago."""
        cutoff = self._clock() - self._retention_s
        for run_id in [r for r, t in self._finished_at.items() if t <= cutoff]:
            self.forget(run_id)

    def tracked_run_ids(self) -> set[int]:
        return set(self._history)


log_broker = RunLogBroker()
_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="qa-runner")


def _emit(loop: Optional[asyncio.AbstractEventLoop], run_id: int, event: dict[str, Any]) -> None:
    payload = {"timestamp": datetime.now(timezone.utc).isoformat(), **event}
    if loop is not None and loop.is_running():
        loop.call_soon_threadsafe(log_broker.publish, run_id, payload)
    else:
        log_broker.publish(run_id, payload)


def _create_driver(
    platform: PlatformType,
    target_config: dict[str, Any],
    artifacts_dir: Path,
    headless: bool,
) -> BaseDriver:
    if platform == PlatformType.WEB:
        return WebDriver(target_config=target_config, artifacts_dir=artifacts_dir, headless=headless)
    if platform in {PlatformType.ANDROID, PlatformType.IOS}:
        return MobileDriver(
            platform=platform.value,
            target_config=target_config,
            artifacts_dir=artifacts_dir,
            headless=headless,
        )
    if platform == PlatformType.MOCK:
        return MockDriver(target_config=target_config, artifacts_dir=artifacts_dir, headless=headless)
    raise DriverError(f"Unsupported platform '{platform}'", failure_category="session")


def execute_run_sync(
    run_id: int,
    suite_schema: TestSuiteSchema,
    artifacts_dir: Path,
    headless: bool = True,
    loop: Optional[asyncio.AbstractEventLoop] = None,
) -> None:
    """Execute all tests and steps in a suite sequentially inside a worker thread."""
    db = SessionLocal()
    run_start = time.perf_counter()
    driver: Optional[BaseDriver] = None

    passed_tests = 0
    failed_tests = 0
    major_count = 0
    mid_count = 0
    minor_count = 0

    try:
        run_row = db.get(TestRunORM, run_id)
        if run_row is None:
            return
        run_row.status = "running"
        db.commit()

        _emit(
            loop,
            run_id,
            {
                "type": "run_started",
                "run_id": run_id,
                "suite_name": suite_schema.suite_name,
                "platform": suite_schema.platform.value,
                "total_tests": len(suite_schema.tests),
                "message": f"Starting {suite_schema.platform.value.upper()} suite '{suite_schema.suite_name}' ({len(suite_schema.tests)} tests)",
            },
        )

        driver = _create_driver(suite_schema.platform, suite_schema.target_config, artifacts_dir, headless)

        try:
            driver.start()
        except DriverError as exc:
            # Record session startup failure deterministically as Major
            first_test = suite_schema.tests[0]
            failed_tests = len(suite_schema.tests)
            major_count = 1
            err_row = TestErrorORM(
                run_id=run_id,
                test_id=first_test.id,
                test_name=first_test.name,
                step_index=0,
                action="session_start",
                severity=SeverityLevel.MAJOR.value,
                failure_category=exc.failure_category,
                expected=exc.expected or "Driver session started",
                actual=exc.actual or "Startup failure",
                error_message=exc.message,
                screenshot_path=None,
            )
            db.add(err_row)
            run_row.status = "failed"
            run_row.passed_tests = 0
            run_row.failed_tests = failed_tests
            run_row.major_count = major_count
            run_row.duration_ms = int((time.perf_counter() - run_start) * 1000)
            run_row.finished_at = datetime.now(timezone.utc)
            db.commit()

            _emit(
                loop,
                run_id,
                {
                    "type": "step_result",
                    "test_id": first_test.id,
                    "test_name": first_test.name,
                    "step_index": 0,
                    "action": "session_start",
                    "status": "failed",
                    "severity": SeverityLevel.MAJOR.value,
                    "duration_ms": run_row.duration_ms,
                    "message": exc.message,
                },
            )
            _emit(
                loop,
                run_id,
                {
                    "type": "run_finished",
                    "run_id": run_id,
                    "status": "failed",
                    "passed_tests": 0,
                    "failed_tests": failed_tests,
                    "major_count": major_count,
                    "mid_count": 0,
                    "minor_count": 0,
                    "duration_ms": run_row.duration_ms,
                    "message": f"Run failed during driver startup: {exc.message}",
                },
            )
            return

        for test_case in suite_schema.tests:
            test_failed = False
            halted_by_stop_on_fail = False

            _emit(
                loop,
                run_id,
                {
                    "type": "test_started",
                    "test_id": test_case.id,
                    "test_name": test_case.name,
                    "message": f"Running [{test_case.id}] {test_case.name}",
                },
            )

            for idx, step in enumerate(test_case.steps, start=1):
                if halted_by_stop_on_fail:
                    db.add(
                        TestStepResultORM(
                            run_id=run_id,
                            test_id=test_case.id,
                            test_name=test_case.name,
                            step_index=idx,
                            action=step.action.value,
                            by=step.by.value if step.by else None,
                            selector=step.selector,
                            status="skipped",
                            duration_ms=0,
                            error_message="Skipped due to stop_on_fail on previous step",
                        )
                    )
                    db.commit()
                    _emit(
                        loop,
                        run_id,
                        {
                            "type": "step_result",
                            "test_id": test_case.id,
                            "test_name": test_case.name,
                            "step_index": idx,
                            "action": step.action.value,
                            "selector": step.selector,
                            "status": "skipped",
                            "duration_ms": 0,
                            "message": "Skipped (stop_on_fail)",
                        },
                    )
                    continue

                attempts = 1 + max(0, step.retries)
                result: Optional[StepExecutionResult] = None
                for attempt in range(1, attempts + 1):
                    result = driver.execute(step)
                    if result.passed:
                        break
                    if attempt < attempts:
                        _emit(
                            loop,
                            run_id,
                            {
                                "type": "step_retry",
                                "test_id": test_case.id,
                                "step_index": idx,
                                "action": step.action.value,
                                "message": f"Retrying step {idx} ({attempt}/{attempts - 1}) after failure: {result.error_message}",
                            },
                        )
                        time.sleep(0.25)

                assert result is not None

                if result.passed:
                    db.add(
                        TestStepResultORM(
                            run_id=run_id,
                            test_id=test_case.id,
                            test_name=test_case.name,
                            step_index=idx,
                            action=step.action.value,
                            by=step.by.value if step.by else None,
                            selector=step.selector,
                            status="passed",
                            duration_ms=result.duration_ms,
                            expected=result.expected,
                            actual=result.actual,
                        )
                    )
                    db.commit()
                    _emit(
                        loop,
                        run_id,
                        {
                            "type": "step_result",
                            "test_id": test_case.id,
                            "test_name": test_case.name,
                            "step_index": idx,
                            "action": step.action.value,
                            "selector": step.selector,
                            "status": "passed",
                            "duration_ms": result.duration_ms,
                            "message": f"PASS [{test_case.id} #{idx}] {step.action.value} {step.selector or step.value or ''}".strip(),
                        },
                    )
                else:
                    test_failed = True
                    severity = classify_severity(step, test_case, result.failure_category)
                    screenshot_rel = driver.capture_failure(run_id, test_case.id, idx)

                    if severity == SeverityLevel.MAJOR:
                        major_count += 1
                    elif severity == SeverityLevel.MID:
                        mid_count += 1
                    else:
                        minor_count += 1

                    error_msg = result.error_message or "Step execution failed"
                    db.add(
                        TestStepResultORM(
                            run_id=run_id,
                            test_id=test_case.id,
                            test_name=test_case.name,
                            step_index=idx,
                            action=step.action.value,
                            by=step.by.value if step.by else None,
                            selector=step.selector,
                            status="failed",
                            severity=severity.value,
                            duration_ms=result.duration_ms,
                            expected=result.expected,
                            actual=result.actual,
                            error_message=error_msg,
                            screenshot_path=screenshot_rel,
                        )
                    )
                    db.add(
                        TestErrorORM(
                            run_id=run_id,
                            test_id=test_case.id,
                            test_name=test_case.name,
                            step_index=idx,
                            action=step.action.value,
                            severity=severity.value,
                            failure_category=result.failure_category,
                            expected=result.expected,
                            actual=result.actual,
                            error_message=error_msg,
                            screenshot_path=screenshot_rel,
                        )
                    )
                    db.commit()

                    _emit(
                        loop,
                        run_id,
                        {
                            "type": "step_result",
                            "test_id": test_case.id,
                            "test_name": test_case.name,
                            "step_index": idx,
                            "action": step.action.value,
                            "selector": step.selector,
                            "status": "failed",
                            "severity": severity.value,
                            "duration_ms": result.duration_ms,
                            "screenshot_url": f"/artifacts/{screenshot_rel}" if screenshot_rel else None,
                            "message": f"FAIL ({severity.value.upper()}) [{test_case.id} #{idx}] {step.action.value}: {error_msg}",
                        },
                    )

                    if step.stop_on_fail:
                        halted_by_stop_on_fail = True

            if test_failed:
                failed_tests += 1
            else:
                passed_tests += 1

        total_duration = int((time.perf_counter() - run_start) * 1000)
        final_status = "passed" if failed_tests == 0 else "failed"

        run_row.status = final_status
        run_row.passed_tests = passed_tests
        run_row.failed_tests = failed_tests
        run_row.major_count = major_count
        run_row.mid_count = mid_count
        run_row.minor_count = minor_count
        run_row.duration_ms = total_duration
        run_row.finished_at = datetime.now(timezone.utc)
        db.commit()

        _emit(
            loop,
            run_id,
            {
                "type": "run_finished",
                "run_id": run_id,
                "status": final_status,
                "passed_tests": passed_tests,
                "failed_tests": failed_tests,
                "major_count": major_count,
                "mid_count": mid_count,
                "minor_count": minor_count,
                "duration_ms": total_duration,
                "message": (
                    f"Completed in {total_duration}ms — Passed: {passed_tests}/{len(suite_schema.tests)} | "
                    f"Major: {major_count}, Mid: {mid_count}, Minor: {minor_count}"
                ),
            },
        )
    except Exception as exc:
        run_row = db.get(TestRunORM, run_id)
        if run_row is not None:
            run_row.status = "failed"
            run_row.duration_ms = int((time.perf_counter() - run_start) * 1000)
            run_row.finished_at = datetime.now(timezone.utc)
            db.commit()
        _emit(
            loop,
            run_id,
            {
                "type": "run_finished",
                "run_id": run_id,
                "status": "failed",
                "message": f"Unexpected engine error: {exc}",
            },
        )
    finally:
        if driver is not None:
            driver.close()
        db.close()


def create_and_start_run(
    suite_orm: TestSuiteORM,
    artifacts_dir: Path,
    headless_override: Optional[bool] = None,
    loop: Optional[asyncio.AbstractEventLoop] = None,
) -> int:
    """Create a TestRunORM record and dispatch execution to the worker pool."""
    target_config = json.loads(suite_orm.target_config_json or "{}")
    tests_raw = json.loads(suite_orm.tests_json or "[]")
    suite_schema = TestSuiteSchema.model_validate(
        {
            "suite_name": suite_orm.suite_name,
            "platform": suite_orm.platform,
            "target_config": target_config,
            "tests": tests_raw,
        }
    )

    effective_headless = (
        headless_override
        if headless_override is not None
        else bool(target_config.get("headless", True))
    )

    db = SessionLocal()
    try:
        run_row = TestRunORM(
            suite_id=suite_orm.id,
            suite_name=suite_schema.suite_name,
            platform=suite_schema.platform.value,
            status="queued",
            headless=effective_headless,
            total_tests=len(suite_schema.tests),
        )
        db.add(run_row)
        db.commit()
        db.refresh(run_row)
        run_id = run_row.id
    finally:
        db.close()

    _executor.submit(execute_run_sync, run_id, suite_schema, artifacts_dir, effective_headless, loop)
    return run_id
