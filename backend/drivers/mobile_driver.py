"""Appium-Python-Client deterministic driver adapter for Android & iOS."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Optional

from backend.drivers.base import BaseDriver, DriverError, StepExecutionResult
from backend.models import ActionType, LocatorStrategy, StepSchema


def _xpath_literal(value: str) -> str:
    """Quote any string safely for XPath 1.0 (which has no escape character)."""
    if "'" not in value:
        return f"'{value}'"
    if '"' not in value:
        return f'"{value}"'
    parts = value.split("'")
    return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"


def _ios_predicate_literal(value: str) -> str:
    """Quote a string for an NSPredicate format string."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MobileDriver(BaseDriver):
    """Drives Android (UiAutomator2) and iOS (XCUITest) via Appium-Python-Client."""

    def __init__(
        self,
        platform: str,
        target_config: dict,
        artifacts_dir: Path,
        headless: bool = True,
    ) -> None:
        super().__init__(target_config, artifacts_dir, headless=headless)
        self.platform = platform.lower()
        self._driver = None

    def start(self) -> None:
        try:
            from appium import webdriver
            from appium.options.android import UiAutomator2Options
            from appium.options.ios import XCUITestOptions
        except ImportError as exc:
            raise DriverError(
                "Appium-Python-Client is not installed. Run: pip install Appium-Python-Client",
                failure_category="session",
            ) from exc

        appium_url = str(self.target_config.get("appium_url") or "http://127.0.0.1:4723")

        try:
            if self.platform == "android":
                options = UiAutomator2Options()
                options.platform_name = "Android"
                options.automation_name = "UiAutomator2"
                options.device_name = str(self.target_config.get("deviceName") or "Android Device")
                if self.target_config.get("udid"):
                    options.udid = str(self.target_config["udid"])
                if self.target_config.get("apk_path"):
                    apk_path = Path(str(self.target_config["apk_path"]))
                    if not apk_path.exists():
                        raise DriverError(
                            f"APK file not found: {apk_path}",
                            failure_category="session",
                        )
                    options.app = str(apk_path.resolve())
                if self.target_config.get("appPackage"):
                    options.app_package = str(self.target_config["appPackage"])
                if self.target_config.get("appActivity"):
                    options.app_activity = str(self.target_config["appActivity"])
                options.auto_grant_permissions = bool(
                    self.target_config.get("autoGrantPermissions", True)
                )
                options.no_reset = bool(self.target_config.get("noReset", False))
                self._driver = webdriver.Remote(appium_url, options=options)

            elif self.platform == "ios":
                options = XCUITestOptions()
                options.platform_name = "iOS"
                options.automation_name = "XCUITest"
                options.device_name = str(self.target_config.get("deviceName") or "iPhone Simulator")
                if self.target_config.get("platformVersion"):
                    options.platform_version = str(self.target_config["platformVersion"])
                if self.target_config.get("udid"):
                    options.udid = str(self.target_config["udid"])
                app_path = self.target_config.get("app_path") or self.target_config.get("ipa_path")
                if app_path:
                    resolved = Path(str(app_path))
                    if not resolved.exists():
                        raise DriverError(
                            f"iOS app bundle not found: {resolved}",
                            failure_category="session",
                        )
                    options.app = str(resolved.resolve())
                if self.target_config.get("bundleId"):
                    options.bundle_id = str(self.target_config["bundleId"])
                options.no_reset = bool(self.target_config.get("noReset", False))
                self._driver = webdriver.Remote(appium_url, options=options)
            else:
                raise DriverError(
                    f"Unsupported mobile platform: {self.platform}",
                    failure_category="session",
                )
        except DriverError:
            raise
        except Exception as exc:
            self.close()
            raise DriverError(
                f"Failed to connect to Appium ({appium_url}) for {self.platform}: {exc}",
                failure_category="session",
            ) from exc

    def _map_locator(self, by: Optional[LocatorStrategy], selector: str) -> tuple[str, str]:
        from appium.webdriver.common.appiumby import AppiumBy

        strategy = by or LocatorStrategy.ID
        if strategy == LocatorStrategy.TEXT:
            if self.platform == "ios":
                lit = _ios_predicate_literal(selector)
                return AppiumBy.IOS_PREDICATE, f"label == {lit} OR name == {lit} OR value == {lit}"
            lit = _xpath_literal(selector)
            # Android: visible text, content-desc (Compose contentDescription) or a field's hint
            return AppiumBy.XPATH, f"//*[@text={lit} or @content-desc={lit} or @hint={lit}]"
        if strategy == LocatorStrategy.ID:
            return AppiumBy.ID, selector
        if strategy == LocatorStrategy.ACCESSIBILITY_ID:
            # Works for Android contentDescription/Compose testTag and iOS accessibilityIdentifier
            return AppiumBy.ACCESSIBILITY_ID, selector
        if strategy == LocatorStrategy.XPATH:
            return AppiumBy.XPATH, selector
        if strategy == LocatorStrategy.CLASS_NAME:
            return AppiumBy.CLASS_NAME, selector
        if strategy == LocatorStrategy.CSS:
            # Convert basic '#id' or '[content-desc="..."]' fallback or treat as xpath/id
            if selector.startswith("#"):
                return AppiumBy.ID, selector[1:]
            return AppiumBy.CSS_SELECTOR, selector
        return AppiumBy.ID, selector

    def _find_element(self, step: StepSchema):
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.support.ui import WebDriverWait

        assert self._driver is not None
        if not step.selector:
            raise DriverError(
                f"Action '{step.action.value}' requires a selector.",
                failure_category="functional",
            )
        by_type, locator_val = self._map_locator(step.by, step.selector)
        wait_sec = max(0.1, step.timeout_ms / 1000.0)
        return WebDriverWait(self._driver, wait_sec).until(
            EC.visibility_of_element_located((by_type, locator_val))
        )

    def execute(self, step: StepSchema) -> StepExecutionResult:
        if self._driver is None:
            raise DriverError("Mobile Appium session is not initialized.", failure_category="session")

        t0 = time.perf_counter()
        action = step.action

        try:
            if action == ActionType.OPEN:
                if step.value:
                    self._driver.activate_app(str(step.value))
                elif self.target_config.get("appPackage"):
                    self._driver.activate_app(str(self.target_config["appPackage"]))
                elif self.target_config.get("bundleId"):
                    self._driver.activate_app(str(self.target_config["bundleId"]))
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="app active",
                )

            if action == ActionType.CLICK:
                elem = self._find_element(step)
                elem.click()
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="clicked",
                )

            if action == ActionType.TYPE:
                elem = self._find_element(step)
                val = "" if step.value is None else str(step.value)
                elem.clear()
                elem.send_keys(val)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual=val,
                )

            if action == ActionType.CLEAR:
                elem = self._find_element(step)
                elem.clear()
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="cleared",
                )

            if action == ActionType.WAIT:
                if step.selector:
                    self._find_element(step)
                else:
                    wait_sec = (int(step.value) if step.value is not None else min(step.timeout_ms, 1000)) / 1000.0
                    time.sleep(wait_sec)
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="waited",
                )

            if action == ActionType.PRESS_BACK:
                self._driver.back()
                return StepExecutionResult(
                    passed=True,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    actual="navigated back",
                )

            if action == ActionType.ASSERT_VISIBLE:
                elem = self._find_element(step)
                visible = elem.is_displayed()
                return StepExecutionResult(
                    passed=bool(visible),
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected="visible",
                    actual="visible" if visible else "not visible",
                    error_message=None if visible else f"Element '{step.selector}' is not visible",
                    failure_category="ui_assertion",
                )

            if action in {ActionType.ASSERT_TEXT_CONTAINS, ActionType.ASSERT_TEXT_EQUALS}:
                elem = self._find_element(step)
                actual_text = (elem.text or "").strip()
                expected_text = "" if step.expected is None else str(step.expected)
                ok = (
                    expected_text in actual_text
                    if action == ActionType.ASSERT_TEXT_CONTAINS
                    else actual_text == expected_text
                )
                return StepExecutionResult(
                    passed=ok,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=expected_text,
                    actual=actual_text,
                    error_message=None
                    if ok
                    else f"Text mismatch on '{step.selector}': expected '{expected_text}', got '{actual_text}'",
                    failure_category="ui_assertion",
                )

            if action == ActionType.ASSERT_URL_CONTAINS:
                expected_sub = "" if step.expected is None else str(step.expected)
                current = getattr(self._driver, "current_activity", None) or getattr(
                    self._driver, "current_url", ""
                )
                ok = expected_sub in str(current)
                return StepExecutionResult(
                    passed=ok,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    expected=expected_sub,
                    actual=str(current),
                    error_message=None
                    if ok
                    else f"Activity/URL '{current}' does not contain '{expected_sub}'",
                    failure_category="functional",
                )

            return StepExecutionResult(
                passed=False,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error_message=f"Action '{action.value}' is not supported on mobile.",
                failure_category="functional",
            )

        except Exception as exc:
            duration = int((time.perf_counter() - t0) * 1000)
            category = (
                "navigation"
                if action == ActionType.OPEN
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
                actual="element not found / timeout",
                error_message=str(exc),
                failure_category=category,
            )

    def capture_failure(self, run_id: int, test_id: str, step_index: int) -> Optional[str]:
        if self._driver is None:
            return None
        try:
            run_dir = self.artifacts_dir / f"run_{run_id}"
            run_dir.mkdir(parents=True, exist_ok=True)
            safe_test_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in test_id)
            out_path = run_dir / f"{safe_test_id}_step_{step_index}.png"
            self._driver.get_screenshot_as_file(str(out_path))
            return f"run_{run_id}/{out_path.name}"
        except Exception:
            return None

    def close(self) -> None:
        if self._driver is not None:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None
