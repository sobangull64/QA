"""Web `text` locator against a real Chromium page (skipped if Playwright's browser isn't installed)."""

from urllib.parse import quote

import pytest

from backend.drivers.base import DriverError
from backend.drivers.web_driver import WebDriver
from backend.models import StepSchema
from backend.phrases import parse_step_sentence

PAGE = """<!DOCTYPE html><html><body>
<h1>Acme Portal</h1>
<label for="u">Username</label><input id="u">
<input id="s" placeholder="Search">
<label for="r">Role</label>
<select id="r"><option value="viewer">Viewer</option><option value="qa_lead">QA Lead</option></select>
<a href="#help">Help</a>
<button id="b" onclick="document.getElementById('out').textContent =
  'Signed in as ' + document.getElementById('u').value + ' (' + document.getElementById('r').value + ')'">Sign In</button>
<p id="out"></p>
</body></html>"""


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    d = WebDriver(target_config={}, artifacts_dir=tmp_path_factory.mktemp("art"), headless=True)
    try:
        d.start()
    except DriverError as exc:
        pytest.skip(f"Chromium not available: {exc.message}")
    yield d
    d.close()


def run(driver, sentence, timeout_ms=3000):
    step = StepSchema(**{**parse_step_sentence(sentence), "timeout_ms": timeout_ms})
    return driver.execute(step)


def test_plain_english_flow_by_label_placeholder_and_button(driver):
    assert run(driver, f'Open "data:text/html,{quote(PAGE)}"').passed
    assert run(driver, 'Type "alice" into "Username"').passed  # label precedes input in the DOM
    assert run(driver, 'Type "bugs" into "Search"').passed  # placeholder
    assert run(driver, 'Select "QA Lead" from "Role"').passed  # option label, not value
    assert run(driver, 'Click "Sign In"').passed
    result = run(driver, 'Check page contains "Signed in as alice (qa_lead)"')
    assert result.passed, result.error_message
    assert run(driver, 'Check "Acme Portal" is visible').passed
    assert run(driver, 'Click "Help"').passed  # link role


def test_missing_text_fails_with_clear_message(driver):
    result = run(driver, 'Click "Does Not Exist"', timeout_ms=300)
    assert not result.passed
    assert 'No visible element with text, label or placeholder "Does Not Exist"' in result.error_message
