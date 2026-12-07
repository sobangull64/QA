"""Mock dry-run driver: deterministic pass/fail triggers."""

import pytest

from backend.drivers.mock_driver import MockDriver
from backend.models import StepSchema


@pytest.fixture
def driver(tmp_path):
    d = MockDriver(target_config={"simulate_latency_ms": 0}, artifacts_dir=tmp_path)
    d.start()
    return d


@pytest.mark.parametrize(
    "step",
    [
        {"action": "wait", "value": 1500},
        {"action": "type", "selector": "#price", "value": "$2500"},
        {"action": "open", "value": "mock://shop/items/500"},
    ],
)
def test_values_containing_500_do_not_trigger_crash(driver, step):
    assert driver.execute(StepSchema(**step)).passed


@pytest.mark.parametrize(
    "step",
    [
        {"action": "open", "value": "mock://x/crash-500"},
        {"action": "click", "selector": "#crash-endpoint"},
    ],
)
def test_crash_marker_fails_as_navigation(driver, step):
    result = driver.execute(StepSchema(**step))
    assert not result.passed
    assert result.failure_category == "navigation"


def test_missing_element_fails_as_functional_for_interactions(driver):
    result = driver.execute(StepSchema(action="click", selector="#missing-btn"))
    assert not result.passed and result.failure_category == "functional"


def test_text_assertion_uses_typed_value(driver):
    driver.execute(StepSchema(action="type", selector="#username", value="qa"))
    assert driver.execute(StepSchema(action="assert_text_equals", selector="#username", expected="qa")).passed
    assert not driver.execute(StepSchema(action="assert_text_equals", selector="#username", expected="x")).passed


def test_capture_failure_writes_png(driver, tmp_path):
    rel = driver.capture_failure(run_id=7, test_id="TC/1", step_index=2)
    assert rel == "run_7/TC_1_step_2.png"
    assert (tmp_path / rel).read_bytes()[:4] == b"\x89PNG"
