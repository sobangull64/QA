"""Plain-English step language: parsing, formatting, round trips and error reporting."""

from pathlib import Path

import pytest
import yaml

from backend.models import StepSchema
from backend.phrases import (
    PHRASE_EXAMPLES,
    PhraseError,
    format_script,
    format_step,
    parse_script,
    parse_step_sentence,
)

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
STEP_DEFAULTS = {"timeout_ms": 5000, "retries": 0, "stop_on_fail": False}


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ('Open "https://x.test/login"', {"action": "open", "value": "https://x.test/login"}),
        ("Open the app", {"action": "open"}),
        ('Click "Sign In"', {"action": "click", "by": "text", "selector": "Sign In"}),
        ('Tap on the "Pay" button', {"action": "click", "by": "text", "selector": "Pay"}),
        ('Type "alice" into "Username"', {"action": "type", "value": "alice", "by": "text", "selector": "Username"}),
        ("Enter 'x' in the 'Search' field", {"action": "type", "value": "x", "by": "text", "selector": "Search"}),
        ('Select "Admin" from "Role"', {"action": "type", "value": "Admin", "by": "text", "selector": "Role"}),
        ('Fill "Email" with "a@b.c"', {"action": "type", "value": "a@b.c", "by": "text", "selector": "Email"}),
        ('Clear "Search"', {"action": "clear", "by": "text", "selector": "Search"}),
        ("Wait 2 seconds", {"action": "wait", "value": 2000}),
        ("wait 1.5 s", {"action": "wait", "value": 1500}),
        ("Wait 300 ms", {"action": "wait", "value": 300}),
        ('Wait for "Dashboard"', {"action": "wait", "by": "text", "selector": "Dashboard"}),
        ("Go back", {"action": "press_back"}),
        ('Verify "Welcome" is displayed', {"action": "assert_visible", "by": "text", "selector": "Welcome"}),
        ('Check page contains "Signed in"', {"action": "assert_visible", "by": "text", "selector": "Signed in"}),
        ('Check "Cart" contains "2 items"',
         {"action": "assert_text_contains", "expected": "2 items", "by": "text", "selector": "Cart"}),
        ('Check "Title" is "Dashboard"',
         {"action": "assert_text_equals", "expected": "Dashboard", "by": "text", "selector": "Title"}),
        ('Check URL contains "/home"', {"action": "assert_url_contains", "expected": "/home"}),
        ("Check status is 200", {"action": "assert_status", "expected": 200}),
        ('Click "css=#login-btn"', {"action": "click", "by": "css", "selector": "#login-btn"}),
        ('Click "xpath=//a[@id=\'x\']"', {"action": "click", "by": "xpath", "selector": "//a[@id='x']"}),
        ('Click “OK”', {"action": "click", "by": "text", "selector": "OK"}),
    ],
)
def test_parse_sentence(sentence, expected):
    assert parse_step_sentence(sentence) == expected


def test_options_suffix():
    step = parse_step_sentence('Click "Pay" [major, stop, retry 2, timeout 10s]')
    assert step == {"action": "click", "by": "text", "selector": "Pay", "severity": "major",
                    "stop_on_fail": True, "retries": 2, "timeout_ms": 10000}


@pytest.mark.parametrize("bad, fragment", [
    ("Click Sign In", "Put names and values in quotes"),
    ('Dance "now"', "Don't understand"),
    ('Click "Pay" [urgent]', "Unknown option"),
    ('Click ""', "Element name is empty"),
])
def test_bad_sentences_explain_the_problem(bad, fragment):
    with pytest.raises(PhraseError, match=fragment):
        parse_step_sentence(bad)


def test_every_documented_example_parses_and_validates():
    for example, _ in PHRASE_EXAMPLES:
        StepSchema(**parse_step_sentence(example))


@pytest.mark.parametrize("sample", sorted(SAMPLES.glob("*.yaml")), ids=lambda p: p.stem)
def test_format_then_parse_round_trips_every_sample_step(sample):
    for test in yaml.safe_load(sample.read_text(encoding="utf-8"))["tests"]:
        for step in test["steps"]:
            original = StepSchema(**step).model_dump(mode="json", exclude_none=True)
            reparsed = StepSchema(**parse_step_sentence(format_step(original))).model_dump(mode="json", exclude_none=True)
            assert reparsed == original, format_step(original)


def test_step_options_in_a_script_are_not_read_as_test_options():
    result = parse_script('Test T-1: Opens [major]\nOpen the app [stop, timeout 20s]\nClick "Go" [minor, retry 2]')
    assert result.errors == []
    steps = result.tests[0]["steps"]
    assert steps[0]["stop_on_fail"] is True and steps[0]["timeout_ms"] == 20000
    assert steps[1]["severity"] == "minor" and steps[1]["retries"] == 2


def test_bad_option_on_a_test_header_still_reported():
    result = parse_script('Test T-1: Opens [stop]\nOpen the app')
    assert "Test option 'stop'" in result.errors[0]["message"]


def test_script_parse_and_format_round_trip():
    script = (
        "# login suite\n"
        "Test TC-1: Login works [major]\n"
        "1. Open \"https://x.test\"\n"
        "- Type \"bob\" into \"Username\"\n"
        "Click \"Sign In\"\n"
        "\n"
        "Test TC-2: Copy\n"
        "Check \"Title\" equals \"Hi\" [minor]\n"
    )
    result = parse_script(script)
    assert result.errors == []
    assert [t["id"] for t in result.tests] == ["TC-1", "TC-2"]
    assert result.tests[0]["default_severity"] == "major"
    assert len(result.tests[0]["steps"]) == 3
    assert parse_script(format_script(result.tests)).tests == result.tests


def test_steps_without_header_get_an_automatic_test():
    result = parse_script('Open "https://x.test"\nClick "Go"')
    assert result.tests == [{"id": "TC-001", "name": "Test 1", "steps": [
        {"action": "open", "value": "https://x.test"}, {"action": "click", "by": "text", "selector": "Go"}]}]


def test_errors_report_line_numbers_and_keep_good_lines():
    result = parse_script('Test T1: x\nClick "A"\nClick B\nJump "x"\n')
    assert [e["line"] for e in result.errors] == [3, 4]
    assert len(result.tests[0]["steps"]) == 1


def test_empty_test_is_reported_on_its_header_line():
    result = parse_script("\nTest T1: nothing here\n")
    assert result.errors == [{"line": 2, "message": "Test 'T1' has no steps."}]


def test_line_map_points_at_headers_and_steps():
    result = parse_script('Click "A"\n\nTest T2: b\n# note\nClick "B"\nClick "C"\n')
    assert result.lines == [{"test": None, "steps": [1]}, {"test": 3, "steps": [5, 6]}]


def test_format_quotes_values_containing_quotes():
    step = {"action": "type", "by": "text", "selector": 'Say "hi"', "value": "it's"}
    assert parse_step_sentence(format_step(step)) == step
