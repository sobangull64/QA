"""Deterministic severity precedence: step > test case default > action/category rules."""

import pytest

from backend.engine import classify_severity
from backend.models import SeverityLevel, StepSchema, TestCaseSchema


def make(step_kwargs, default_severity=None):
    step = StepSchema(**step_kwargs)
    case = TestCaseSchema(id="TC-1", name="t", default_severity=default_severity, steps=[step])
    return step, case


def test_explicit_step_severity_wins_over_everything():
    step, case = make({"action": "open", "severity": "minor"}, default_severity="mid")
    assert classify_severity(step, case, "navigation") == SeverityLevel.MINOR


def test_test_case_default_used_when_step_has_none():
    step, case = make({"action": "open"}, default_severity="minor")
    assert classify_severity(step, case, "navigation") == SeverityLevel.MINOR


@pytest.mark.parametrize(
    "step_kwargs, category, expected",
    [
        ({"action": "open"}, "navigation", SeverityLevel.MAJOR),
        ({"action": "assert_status", "expected": 200}, "navigation", SeverityLevel.MAJOR),
        ({"action": "click", "selector": "#ok"}, "session", SeverityLevel.MAJOR),
        ({"action": "click", "selector": "#submit-order"}, "functional", SeverityLevel.MAJOR),
        ({"action": "assert_text_equals", "selector": "#t", "expected": "x"}, "ui_assertion", SeverityLevel.MINOR),
        ({"action": "assert_visible", "selector": "#t"}, "functional", SeverityLevel.MINOR),
        ({"action": "click", "selector": "#ok"}, "functional", SeverityLevel.MID),
        ({"action": "type", "selector": "#u", "value": "a"}, "functional", SeverityLevel.MID),
        ({"action": "assert_url_contains", "expected": "/x"}, "functional", SeverityLevel.MID),
    ],
)
def test_rule_based_fallback(step_kwargs, category, expected):
    step, case = make(step_kwargs)
    assert classify_severity(step, case, category) == expected
