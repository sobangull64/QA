"""Playwright Chromium deterministic driver adapter for Web / Portals."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

from backend.drivers.base import BaseDriver, DriverError, StepExecutionResult
from backend.models import ActionType, LocatorStrategy, StepSchema


class WebDriver(BaseDriver):
    """Drives Chromium via Playwright Sync API inside a dedicated worker thread."""

    def __init__(self, target_config: dict, artifacts_dir: Path, headless: bool = True) -> None:
        super().__init__(target_config, artifacts_dir, headless=headless)
        self._playwright = None
        self._browser = None
        self._context = None
        self._page = None
        self._last_status: Optional[int] = None

    def start(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise DriverError(
                "Playwright is not installed. Run: pip install playwright && playwright install chromium",
                failure_category="session",
            ) from exc

        try:
            self._playwright = sync_playwright().start()
            effective_headless = self.headless
            if "headless" in self.target_config and self.headless is None:
                effective_headless = bool(self.target_config["headless"])

            self._browser = self._playwright.chromium.launch(headless=bool(effective_headless))
            viewport = self.target_config.get("viewport") or {"width": 1366, "height": 840}
            self._context = self._browser.new_context(viewport=viewport)
            self._page = self._context.new_page()
            self._page.on("response", self._on_response)
        except Exception as exc:
            self.close()
            raise DriverError(
                f"Failed to launch Chromium via Playwright: {exc}",
                failure_category="session",
            ) from exc

    def _on_response(self, response) -> None:
        try:
            if response.request.is_navigation_request():
                self._last_status = response.status
        except Exception:
            pass

    def _resolve_url(self, raw_url: Optional[str]) -> str:
        base_url = str(self.target_config.get("url") or self.target_config.get("base_url") or "").strip()
        if not raw_url:
            if not base_url:
                raise DriverError("No URL provided in step or target_config.", failure_category="navigation")
            return base_url
        candidate = str(raw_url).strip()
        if candidate.startswith("http://") or candidate.startswith("https://"):
            return candidate
        if base_url:
            return urljoin(base_url.rstrip("/") + "/", candidate.lstrip("/"))
        return candidate

    def _to_playwright_selector(self, by: Optional[LocatorStrategy], selector: str) -> str:
        strategy = by or LocatorStrategy.CSS
        if strategy == LocatorStrategy.CSS:
            return selector
        if strategy == LocatorStrategy.XPATH:
            return selector if selector.startswith("xpath=") else f"xpath={selector}"
        if strategy == LocatorStrategy.ID:
            clean = selector.lstrip("#")
            escaped = clean.replace('"', '\\"')
            return f'css=[id="{escaped}"]'
        if strategy == LocatorStrategy.CLASS_NAME:
            clean = selector.lstrip(".")
            return f"css=.{clean}"
        if strategy == LocatorStrategy.ACCESSIBILITY_ID:
            escaped = selector.replace('"', '\\"')
            return f'css=[aria-label="{escaped}"], [data-testid="{escaped}"]'
        return selector

    def _locate(self, step: StepSchema):
        assert self._page is not None
        if not step.selector:
            raise DriverError(
                f"Action '{step.action.value}' requires a selector.",
                failure_category="functional",
            )
        if step.by == LocatorStrategy.TEXT:
            return self._locate_by_text(step)
        pw_selector = self._to_playwright_selector(step.by, step.selector)
        return self._page.locator(pw_selector).first

    def _text_candidates(self, action: ActionType, text: str) -> list:
        """Ways to find an element by human-readable name, most specific first for the action."""
        page = self._page
        by_label = page.get_by_label(text, exact=True)
        by_placeholder = page.get_by_placeholder(text, exact=True)
        button = page.get_by_role("button", name=text, exact=True)
        link = page.get_by_role("link", name=text, exact=True)
        exact_text = page.get_by_text(text, exact=True)
        partial_text = page.get_by_text(text, exact=False)
        if action in {ActionType.TYPE, ActionType.CLEAR}:
            return [by_label, by_placeholder, page.get_by_role("textbox", name=text, exact=True),
                    page.get_by_role("combobox", name=text, exact=True)]
        if action == ActionType.CLICK:
            return [button, link, by_label, exact_text, partial_text]
        return [exact_text, by_label, button, link, by_placeholder, partial_text]

    def _locate_by_text(self, step: StepSchema):
        """Deterministic: poll the candidates in priority order and take the first visible match.

        Picking by priority (not DOM order) matters: for `Type into "Username"` the <label> text
        appears before the <input>, but the input is what must be filled.
        """
        deadline = time.perf_counter() + step.timeout_ms / 1000.0
        candidates = self._text_candidates(step.action, step.selector)
        while True:
            for candidate in candidates:
                first = candidate.first
                if first.count() > 0 and first.is_visible():
                    return first
            if time.perf_counter() >= deadline:
                raise DriverError(
                    f'No visible element with text, label or placeholder "{step.selector}" '
                    f"found within {step.timeout_ms}ms",
                    failure_category="functional",
                )
            self._page.wait_for_timeout(100)

    def execute(self, step: StepSchema) -> StepExecutionResult:
        if self._page is None:
            raise DriverError("Web browser session is not initialized.", failure_category="session")

        t0 = time.perf_counter()
        timeout = step.timeout_ms
        action = step.action

        try:
            if action == ActionType.OPEN:
                target_url = self._resolve_url(
                    str(step.value) if step.value is not None else step.selector
                )
                response = self._page.goto(target_url, timeout=timeout, wait_until="domcontentloaded")
                if response is not None:
                    self._last_status = response.status
                status_val = self._last_status
                if status_val is not None and status_val >= 500:
                    return StepExecutionResult(
                        passed=False,
                        duration_ms=int((time.perf_counter() - t0) * 1000),
                        expected="HTTP status < 500",
                        actual=f"HTTP {status_val}",
                        error_message=f"Server error HTTP {status_val} opening {target_url}",
                        failure_category="navigation",
                    )
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=target_url,
                    actual=self._page.url,
                )

            if action == ActionType.CLICK:
                locator = self._locate(step)
                locator.wait_for(state="visible", timeout=timeout)
                locator.click(timeout=timeout)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="clicked",
                )

            if action == ActionType.TYPE:
                locator = self._locate(step)
                locator.wait_for(state="visible", timeout=timeout)
                val_str = "" if step.value is None else str(step.value)
                tag_name = locator.evaluate("el => el.tagName.toLowerCase()")
                if tag_name == "select":
                    try:
                        locator.select_option(value=val_str, timeout=timeout)
                    except Exception:
                        locator.select_option(label=val_str, timeout=timeout)
                else:
                    locator.fill(val_str, timeout=timeout)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual=val_str,
                )

            if action == ActionType.CLEAR:
                locator = self._locate(step)
                locator.wait_for(state="visible", timeout=timeout)
                locator.fill("", timeout=timeout)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="cleared",
                )

            if action == ActionType.WAIT:
                if step.selector:
                    locator = self._locate(step)
                    locator.wait_for(state="visible", timeout=timeout)
                else:
                    wait_ms = int(step.value) if step.value is not None else min(timeout, 1000)
                    self._page.wait_for_timeout(wait_ms)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="waited",
                )

            if action == ActionType.PRESS_BACK:
                self._page.go_back(timeout=timeout, wait_until="domcontentloaded")
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual=self._page.url,
                )

            if action == ActionType.ASSERT_VISIBLE:
                locator = self._locate(step)
                locator.wait_for(state="visible", timeout=timeout)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected="visible",
                    actual="visible",
                )

            if action in {ActionType.ASSERT_TEXT_CONTAINS, ActionType.ASSERT_TEXT_EQUALS}:
                locator = self._locate(step)
                locator.wait_for(state="visible", timeout=timeout)
                actual_text = (locator.inner_text(timeout=timeout) or "").strip()
                expected_text = "" if step.expected is None else str(step.expected)
                if action == ActionType.ASSERT_TEXT_CONTAINS:
                    ok = expected_text in actual_text
                else:
                    ok = actual_text == expected_text
                return StepExecutionResult(
                    passed=ok,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=expected_text,
                    actual=actual_text,
                    error_message=None
                    if ok
                    else f"Text mismatch on '{step.selector}': expected {'substring ' if action == ActionType.ASSERT_TEXT_CONTAINS else ''}'{expected_text}', got '{actual_text}'",
                    failure_category="ui_assertion",
                )

            if action == ActionType.ASSERT_URL_CONTAINS:
                expected_sub = "" if step.expected is None else str(step.expected)
                deadline = time.perf_counter() + (timeout / 1000.0)
                current_url = self._page.url
                while expected_sub not in current_url and time.perf_counter() < deadline:
                    self._page.wait_for_timeout(100)
                    current_url = self._page.url
                ok = expected_sub in current_url
                return StepExecutionResult(
                    passed=ok,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=f"URL containing '{expected_sub}'",
                    actual=current_url,
                    error_message=None
                    if ok
                    else f"URL '{current_url}' does not contain '{expected_sub}'",
                    failure_category="functional",
                )

            if action == ActionType.ASSERT_STATUS:
                expected_status = int(step.expected)
                actual_status = self._last_status
                ok = actual_status == expected_status
                return StepExecutionResult(
                    passed=ok,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=str(expected_status),
                    actual=str(actual_status) if actual_status is not None else "None",
                    error_message=None
                    if ok
                    else f"HTTP status mismatch: expected {expected_status}, got {actual_status}",
                    failure_category="navigation",
                )

            return StepExecutionResult(
                passed=False,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=f"Unsupported web action: {action.value}",
                failure_category="functional",
            )
        except Exception as exc:
            duration = int((time.perf_counter() - t0) * 1000)
            category = (
                "navigation"
                if action in {ActionType.OPEN, ActionType.ASSERT_STATUS}
                else (
                    "ui_assertion"
                    if action
                    in {
                        ActionType.ASSERT_VISIBLE,
                        ActionType.ASSERT_TEXT_CONTAINS,
                        ActionType.ASSERT_TEXT_EQUALS,
                    }
                    else "functional"
                )
            )
            return StepExecutionResult(
                passed=False,
                duration_ms=duration,
                expected=str(step.expected) if step.expected is not None else None,
                actual="exception / timeout",
                error_message=str(exc),
                failure_category=category,
            )

    def capture_failure(self, run_id: int, test_id: str, step_index: int) -> Optional[str]:
        if self._page is None:
            return None
        try:
            run_dir = self.artifacts_dir / f"run_{run_id}"
            run_dir.mkdir(parents=True, exist_ok=True)
            safe_test_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in test_id)
            out_path = run_dir / f"{safe_test_id}_step_{step_index}.png"
            self._page.screenshot(path=str(out_path), full_page=True)
            return f"run_{run_id}/{out_path.name}"
        except Exception:
            return None

    def close(self) -> None:
        for obj, method in (
            (self._context, "close"),
            (self._browser, "close"),
            (self._playwright, "stop"),
        ):
            if obj is not None:
                try:
                    getattr(obj, method)()
                except Exception:
                    pass
        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None
