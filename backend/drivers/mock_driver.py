"""Deterministic Mock dry-run driver for testing UI, reporting, and severity grouping."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

from backend.drivers.base import BaseDriver, StepExecutionResult
from backend.models import ActionType, StepSchema


class MockDriver(BaseDriver):
    """Simulates deterministic execution and generates real PNG failure screenshots."""

    def __init__(self, target_config: dict, artifacts_dir: Path, headless: bool = True) -> None:
        super().__init__(target_config, artifacts_dir, headless=headless)
        self._current_url = str(target_config.get("url") or "mock://app/home")
        self._last_status = 200
        self._elements: dict[str, str] = {
            "#username": "",
            "#password": "",
            "#login-btn": "Sign In",
            "#welcome-banner": "Welcome back, QA Engineer",
            "#cart-badge": "2 items",
            "#submit-order": "Place Order",
            "login_button": "Sign In",
        }
        self._last_failure_context: dict[str, str] = {}

    def start(self) -> None:
        self._last_status = 200
        self._last_failure_context = {}

    def _simulate_latency(self) -> None:
        latency_ms = int(self.target_config.get("simulate_latency_ms", 45))
        if latency_ms > 0:
            time.sleep(min(latency_ms, 500) / 1000.0)

    def execute(self, step: StepSchema) -> StepExecutionResult:
        t0 = time.perf_counter()
        self._simulate_latency()
        action = step.action
        selector = step.selector or ""

        # Deterministic failure triggers for dry-run demonstrations.
        # Match the explicit "crash" marker only: a bare "500" substring would also
        # fail legitimate values such as `wait 1500` or typing "$2500".
        if "crash" in selector.lower() or "crash" in str(step.value or "").lower():
            self._last_status = 500
            self._last_failure_context = {
                "action": action.value,
                "selector": selector,
                "reason": "Simulated HTTP 500 / session crash failure",
            }
            return StepExecutionResult(
                passed=False,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=str(step.expected or "HTTP 200 / healthy session"),
                actual="HTTP 500 / Unhandled Server Exception",
                error_message=f"Navigation/session crash at '{selector or step.value}'",
                failure_category="navigation",
            )

        if "missing" in selector.lower() or "broken" in selector.lower():
            self._last_failure_context = {
                "action": action.value,
                "selector": selector,
                "reason": f"Element '{selector}' not found within {step.timeout_ms}ms",
            }
            return StepExecutionResult(
                passed=False,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=f"Element '{selector}' present and interactive",
                actual="TimeoutError: element not found",
                error_message=f"Could not locate '{selector}' using {step.by.value if step.by else 'css'}",
                failure_category="functional"
                if action in {ActionType.CLICK, ActionType.TYPE, ActionType.CLEAR}
                else "ui_assertion",
            )

        if action == ActionType.OPEN:
            target = str(step.value or selector or self._current_url)
            self._current_url = target
            self._last_status = 200
            return StepExecutionResult(
                passed=True,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=target,
                actual=self._current_url,
            )

        if action == ActionType.TYPE:
            val = "" if step.value is None else str(step.value)
            self._elements[selector] = val
            return StepExecutionResult(
                passed=True,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                actual=val,
            )

        if action == ActionType.CLEAR:
            self._elements[selector] = ""
            return StepExecutionResult(
                passed=True,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                actual="cleared",
            )

        if action in {ActionType.CLICK, ActionType.WAIT, ActionType.PRESS_BACK}:
            return StepExecutionResult(
                passed=True,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                actual="ok",
            )

        if action == ActionType.ASSERT_VISIBLE:
            return StepExecutionResult(
                passed=True,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected="visible",
                actual="visible",
            )

        if action in {ActionType.ASSERT_TEXT_CONTAINS, ActionType.ASSERT_TEXT_EQUALS}:
            actual_text = self._elements.get(selector, f"Rendered text for {selector}")
            expected_text = "" if step.expected is None else str(step.expected)
            ok = (
                expected_text in actual_text
                if action == ActionType.ASSERT_TEXT_CONTAINS
                else actual_text == expected_text
            )
            if not ok:
                self._last_failure_context = {
                    "action": action.value,
                    "selector": selector,
                    "reason": f"Expected '{expected_text}', got '{actual_text}'",
                }
            return StepExecutionResult(
                passed=ok,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=expected_text,
                actual=actual_text,
                error_message=None
                if ok
                else f"Text mismatch on '{selector}': expected '{expected_text}', got '{actual_text}'",
                failure_category="ui_assertion",
            )

        if action == ActionType.ASSERT_URL_CONTAINS:
            expected_sub = "" if step.expected is None else str(step.expected)
            ok = expected_sub in self._current_url
            if not ok:
                self._last_failure_context = {
                    "action": action.value,
                    "selector": self._current_url,
                    "reason": f"URL '{self._current_url}' missing '{expected_sub}'",
                }
            return StepExecutionResult(
                passed=ok,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=f"URL containing '{expected_sub}'",
                actual=self._current_url,
                error_message=None
                if ok
                else f"URL '{self._current_url}' does not contain '{expected_sub}'",
                failure_category="functional",
            )

        if action == ActionType.ASSERT_STATUS:
            expected_status = int(step.expected)
            ok = self._last_status == expected_status
            if not ok:
                self._last_failure_context = {
                    "action": action.value,
                    "selector": self._current_url,
                    "reason": f"Expected HTTP {expected_status}, got {self._last_status}",
                }
            return StepExecutionResult(
                passed=ok,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                expected=str(expected_status),
                actual=str(self._last_status),
                error_message=None
                if ok
                else f"HTTP status mismatch: expected {expected_status}, got {self._last_status}",
                failure_category="navigation",
            )

        return StepExecutionResult(
            passed=True,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            actual="ok",
        )

    def capture_failure(self, run_id: int, test_id: str, step_index: int) -> Optional[str]:
        run_dir = self.artifacts_dir / f"run_{run_id}"
        run_dir.mkdir(parents=True, exist_ok=True)
        safe_test_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in test_id)
        out_path = run_dir / f"{safe_test_id}_step_{step_index}.png"

        img = Image.new("RGB", (960, 540), color=(15, 23, 42))
        draw = ImageDraw.Draw(img)
        draw.rectangle([(24, 24), (936, 516)], outline=(239, 68, 68), width=3)
        draw.rectangle([(24, 24), (936, 84)], fill=(30, 41, 59))
        draw.text((44, 46), f"MOCK FAILURE CAPTURE | Run #{run_id} | {test_id} | Step {step_index}", fill=(248, 113, 113))
        draw.text((44, 118), f"URL: {self._current_url}", fill=(148, 163, 184))
        draw.text((44, 152), f"Action: {self._last_failure_context.get('action', 'unknown')}", fill=(226, 232, 240))
        draw.text((44, 186), f"Selector: {self._last_failure_context.get('selector', '-')}", fill=(226, 232, 240))
        draw.text((44, 224), f"Detail: {self._last_failure_context.get('reason', 'Assertion failure')[:95]}", fill=(252, 165, 165))
        draw.rectangle([(44, 280), (916, 480)], fill=(2, 6, 23), outline=(51, 65, 85), width=2)
        draw.text((64, 310), "[Simulated Target Viewport Snapshot]", fill=(100, 116, 139))
        img.save(out_path, format="PNG")
        return f"run_{run_id}/{out_path.name}"

    def close(self) -> None:
        pass
