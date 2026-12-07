"""Suite/step schema validation rules."""

import pytest
from pydantic import ValidationError

from backend.models import LocatorStrategy, StepSchema, TestSuiteSchema


def suite(platform, target_config, steps=None):
    return {
        "suite_name": "s",
        "platform": platform,
        "target_config": target_config,
        "tests": [{"id": "TC-1", "name": "t", "steps": steps or [{"action": "wait"}]}],
    }


def test_locator_actions_require_selector():
    with pytest.raises(ValidationError, match="requires a non-empty 'selector'"):
        StepSchema(action="click")


def test_locator_defaults_to_css():
    assert StepSchema(action="click", selector="#a").by == LocatorStrategy.CSS


def test_type_requires_value():
    with pytest.raises(ValidationError, match="requires 'value'"):
        StepSchema(action="type", selector="#a")


def test_assertion_falls_back_from_value_to_expected():
    assert StepSchema(action="assert_url_contains", value="/home").expected == "/home"


def test_assertion_requires_expected():
    with pytest.raises(ValidationError, match="requires 'expected'"):
        StepSchema(action="assert_status")


def test_empty_strings_from_ui_become_none():
    step = StepSchema(action="wait", by="", severity="")
    assert step.by is None and step.severity is None


def test_web_requires_url_or_open_step():
    with pytest.raises(ValidationError, match="Web suite requires"):
        TestSuiteSchema.model_validate(suite("web", {}))
    TestSuiteSchema.model_validate(suite("web", {"url": "http://x"}))
    TestSuiteSchema.model_validate(suite("web", {}, [{"action": "open", "value": "http://x"}]))


@pytest.mark.parametrize(
    "platform, bad, good",
    [
        ("android", {"appPackage": "com.x"}, {"appPackage": "com.x", "appActivity": ".Main"}),
        ("android", {}, {"apk_path": "app.apk"}),
        ("ios", {}, {"bundleId": "com.x"}),
        ("ios", {}, {"app_path": "x.app"}),
    ],
)
def test_mobile_target_config_requirements(platform, bad, good):
    with pytest.raises(ValidationError):
        TestSuiteSchema.model_validate(suite(platform, bad))
    TestSuiteSchema.model_validate(suite(platform, good))


@pytest.mark.parametrize("platform, cfg", [("android", {"apk_path": "a.apk"}), ("ios", {"bundleId": "com.x"})])
def test_assert_status_rejected_on_mobile(platform, cfg):
    with pytest.raises(ValidationError, match="'assert_status' is not supported on " + platform):
        TestSuiteSchema.model_validate(suite(platform, cfg, [{"action": "assert_status", "expected": 200}]))


@pytest.mark.parametrize("platform, cfg", [("web", {"url": "http://x"}), ("mock", {})])
def test_assert_status_allowed_on_web_and_mock(platform, cfg):
    TestSuiteSchema.model_validate(suite(platform, cfg, [{"action": "assert_status", "expected": 200}]))


def test_suite_requires_at_least_one_test():
    with pytest.raises(ValidationError):
        TestSuiteSchema.model_validate({"suite_name": "s", "platform": "mock", "tests": []})
