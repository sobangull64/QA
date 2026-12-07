"""Plain-English step language: parse fixed sentence patterns into steps and format steps back.

Fully deterministic. A sentence is reduced to a "skeleton" (quoted strings -> Q, numbers -> N,
lower-cased words, filler words dropped) that must match one of PATTERNS exactly; anything else
is reported as an error with its line number. Examples:

    Test TC-001: Sign in works [major]
    Open "https://example.com/login"
    Type "alice" into "Username"
    Select "Admin" from "Role"
    Click "Sign In"
    Check page contains "Signed in as alice"
    Check URL contains "/dashboard" [mid, retry 2]
    Wait 2 seconds
    Go back

Elements are found by visible text / label / placeholder / accessibility name (the `text` locator).
Raw selectors are still allowed inside the quotes: "css=#login", "id=username", "xpath=//button".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

DEFAULT_TIMEOUT_MS = 5000
SELECTOR_PREFIXES = ("css", "xpath", "id", "accessibility_id", "class_name", "text")
SEVERITIES = ("minor", "mid", "major")

# Words that make sentences read naturally but carry no meaning for the step.
FILLER_WORDS = {"the", "a", "an", "on", "button", "link", "field", "element", "text", "input", "box", "tab", "icon"}
CHECK_VERBS = {"check", "verify", "assert", "expect", "ensure", "confirm", "validate"}
VISIBLE_WORDS = ("visible", "shown", "displayed", "present")

_TOKEN_RE = re.compile(r'"([^"]*)"|\'([^\']*)\'|“([^”]*)”|(\d+(?:\.\d+)?)|([A-Za-z_]+)|(\S)')
_OPTIONS_RE = re.compile(r"\[([^\[\]]*)\]\s*$")
_TEST_HEADER_RE = re.compile(r"^\s*test(?:\s+case)?\s+([^:\s][^:]*?)\s*:\s*(.*?)\s*$", re.IGNORECASE)
_DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|secs?|seconds?)?$", re.IGNORECASE)


class PhraseError(ValueError):
    """A sentence that doesn't match any supported pattern (message is shown to the user)."""


@dataclass
class ParseResult:
    tests: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)  # {"line": int, "message": str}
    # Source line of each test header (None if automatic) and of each of its steps, parallel to
    # `tests`; lets the UI point schema errors like tests.0.steps.2 at the right line.
    lines: list[dict[str, Any]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Elements and options
# ---------------------------------------------------------------------------


def element_to_locator(ref: str) -> tuple[str, str]:
    """'css=#login' -> ('css', '#login'); 'Sign In' -> ('text', 'Sign In')."""
    ref = ref.strip()
    if not ref:
        raise PhraseError("Element name is empty.")
    prefix, sep, rest = ref.partition("=")
    if sep and prefix.strip().lower() in SELECTOR_PREFIXES and rest.strip():
        return prefix.strip().lower(), rest.strip()
    return "text", ref


def locator_to_element(by: Optional[str], selector: Optional[str]) -> str:
    if not by or by == "text":
        return selector or ""
    return f"{by}={selector}"


def _parse_duration_ms(raw: str, default_unit: str) -> int:
    m = _DURATION_RE.match(raw.strip())
    if not m:
        raise PhraseError(f"Can't read duration '{raw}'. Use e.g. '2 seconds' or '500 ms'.")
    unit = (m.group(2) or default_unit).lower()
    factor = 1 if unit.startswith("m") else 1000
    return int(round(float(m.group(1)) * factor))


def _parse_options(raw: str) -> dict[str, Any]:
    """'[major, stop, retry 2, timeout 10s]' contents -> step option fields."""
    options: dict[str, Any] = {}
    for part in (p.strip().lower() for p in raw.split(",")):
        if not part:
            continue
        if part in SEVERITIES:
            options["severity"] = part
        elif part == "auto":
            options.pop("severity", None)
        elif part in ("stop", "stop on fail", "stop on failure"):
            options["stop_on_fail"] = True
        elif m := re.fullmatch(r"retr(?:y|ies)\s+(\d+)", part):
            options["retries"] = int(m.group(1))
        elif m := re.fullmatch(r"timeout\s+(.+)", part):
            options["timeout_ms"] = _parse_duration_ms(m.group(1), "s")
        else:
            raise PhraseError(
                f"Unknown option '{part}'. Use: minor, mid, major, stop, retry N, timeout N s."
            )
    return options


def _format_options(step: dict[str, Any]) -> str:
    parts = []
    if step.get("severity"):
        parts.append(step["severity"])
    if step.get("stop_on_fail"):
        parts.append("stop")
    if step.get("retries"):
        parts.append(f"retry {step['retries']}")
    timeout = step.get("timeout_ms")
    if timeout and timeout != DEFAULT_TIMEOUT_MS:
        parts.append(f"timeout {timeout // 1000}s" if timeout % 1000 == 0 else f"timeout {timeout}ms")
    return f" [{', '.join(parts)}]" if parts else ""


# ---------------------------------------------------------------------------
# Sentence -> step
# ---------------------------------------------------------------------------


def _skeleton(sentence: str) -> tuple[str, list[str], list[str]]:
    """Return (skeleton, quoted_args, numbers). Quoted text -> 'Q', numbers -> 'N'."""
    words: list[str] = []
    quoted: list[str] = []
    numbers: list[str] = []
    for m in _TOKEN_RE.finditer(sentence):
        q = next((g for g in m.groups()[:3] if g is not None), None)
        if q is not None:
            words.append("Q")
            quoted.append(q)
        elif m.group(4):
            words.append("N")
            numbers.append(m.group(4))
        elif m.group(5):
            word = m.group(5).lower()
            if word in CHECK_VERBS:
                word = "check"
            if word not in FILLER_WORDS:
                words.append(word)
        # punctuation (group 6) is ignored
    return " ".join(words), quoted, numbers


def _el(ref: str) -> dict[str, Any]:
    by, selector = element_to_locator(ref)
    return {"by": by, "selector": selector}


def _wait_duration(n: list[str], unit: str) -> dict[str, Any]:
    return {"action": "wait", "value": _parse_duration_ms(f"{n[0]} {unit}", "s")}


Builder = Callable[[list[str], list[str]], dict[str, Any]]

# skeleton -> builder(quoted, numbers). Keep in sync with format_step() and the frontend help.
PATTERNS: dict[str, Builder] = {}


def _add(skeletons: list[str], builder: Builder) -> None:
    for s in skeletons:
        PATTERNS[s] = builder


_add(["open Q", "go to Q", "navigate to Q", "visit Q", "open url Q", "open page Q"],
     lambda q, n: {"action": "open", "value": q[0]})
_add(["open app", "launch app", "start app", "open"], lambda q, n: {"action": "open"})
_add(["open app Q", "launch app Q", "start app Q"], lambda q, n: {"action": "open", "value": q[0]})
_add(["click Q", "tap Q", "press Q", "click at Q"], lambda q, n: {"action": "click", **_el(q[0])})
_add(["type Q into Q", "type Q in Q", "enter Q into Q", "enter Q in Q",
      "select Q from Q", "select Q in Q", "choose Q from Q", "choose Q in Q"],
     lambda q, n: {"action": "type", "value": q[0], **_el(q[1])})
_add(["fill Q with Q", "set Q to Q"], lambda q, n: {"action": "type", "value": q[1], **_el(q[0])})
_add(["clear Q"], lambda q, n: {"action": "clear", **_el(q[0])})
_add(["wait"], lambda q, n: {"action": "wait"})
for _unit_word, _unit in (("seconds", "s"), ("second", "s"), ("sec", "s"), ("secs", "s"), ("s", "s"),
                          ("ms", "ms"), ("milliseconds", "ms"), ("millisecond", "ms")):
    _add([f"wait N {_unit_word}", f"wait for N {_unit_word}"],
         lambda q, n, u=_unit: _wait_duration(n, u))
_add(["wait for Q", "wait for Q to appear", "wait until Q is visible", "wait until Q appears"],
     lambda q, n: {"action": "wait", **_el(q[0])})
_add(["go back", "press back", "navigate back", "back"], lambda q, n: {"action": "press_back"})
for _w in VISIBLE_WORDS:
    _add([f"check Q is {_w}", f"check Q {_w}", f"check that Q is {_w}"],
         lambda q, n: {"action": "assert_visible", **_el(q[0])})
_add(["check page contains Q", "check page shows Q", "check page has Q", "see Q"],
     lambda q, n: {"action": "assert_visible", **_el(q[0])})
_add(["check Q contains Q", "check Q shows Q", "check Q includes Q", "check Q has Q"],
     lambda q, n: {"action": "assert_text_contains", "expected": q[1], **_el(q[0])})
_add(["check Q equals Q", "check Q is Q", "check Q is equal to Q", "check Q reads Q"],
     lambda q, n: {"action": "assert_text_equals", "expected": q[1], **_el(q[0])})
_add(["check url contains Q", "check url has Q", "check url includes Q"],
     lambda q, n: {"action": "assert_url_contains", "expected": q[0]})
_add(["check status is N", "check page status is N", "check http status is N", "check response status is N",
      "check status code is N", "check status N"],
     lambda q, n: {"action": "assert_status", "expected": int(float(n[0]))})


def parse_step_sentence(sentence: str) -> dict[str, Any]:
    """Parse one sentence (optionally ending in [options]) into a step dict. Raises PhraseError."""
    text = sentence.strip()
    options: dict[str, Any] = {}
    if m := _OPTIONS_RE.search(text):
        options = _parse_options(m.group(1))
        text = text[: m.start()].strip()
    if not text:
        raise PhraseError("Step is empty.")
    skeleton, quoted, numbers = _skeleton(text)
    builder = PATTERNS.get(skeleton)
    if builder is None:
        hint = " Put names and values in quotes." if '"' not in text and "'" not in text else ""
        raise PhraseError(f"Don't understand \"{text}\".{hint} See the list of supported sentences.")
    return {**builder(quoted, numbers), **options}


# ---------------------------------------------------------------------------
# Step -> sentence
# ---------------------------------------------------------------------------


def _q(value: Any) -> str:
    s = "" if value is None else str(value)
    if '"' not in s:
        return f'"{s}"'
    if "'" not in s:
        return f"'{s}'"
    return f"“{s}”"


def format_step(step: dict[str, Any]) -> str:
    """Inverse of parse_step_sentence for every action."""
    action = step.get("action")
    el = _q(locator_to_element(step.get("by"), step.get("selector")))
    value, expected = step.get("value"), step.get("expected")
    if action == "open":
        sentence = f"Open {_q(value)}" if value not in (None, "") else "Open the app"
    elif action == "click":
        sentence = f"Click {el}"
    elif action == "type":
        sentence = f"Type {_q(value)} into {el}"
    elif action == "clear":
        sentence = f"Clear {el}"
    elif action == "wait":
        if step.get("selector"):
            sentence = f"Wait for {el}"
        elif value not in (None, ""):
            ms = int(float(value))
            sentence = f"Wait {ms // 1000} seconds" if ms % 1000 == 0 else f"Wait {ms} ms"
        else:
            sentence = "Wait"
    elif action == "press_back":
        sentence = "Go back"
    elif action == "assert_visible":
        sentence = f"Check {el} is visible"
    elif action == "assert_text_contains":
        sentence = f"Check {el} contains {_q(expected)}"
    elif action == "assert_text_equals":
        sentence = f"Check {el} equals {_q(expected)}"
    elif action == "assert_url_contains":
        sentence = f"Check URL contains {_q(expected)}"
    elif action == "assert_status":
        sentence = f"Check status is {expected}"
    else:
        raise PhraseError(f"Unknown action '{action}'.")
    return sentence + _format_options(step)


# ---------------------------------------------------------------------------
# Whole scripts (several tests)
# ---------------------------------------------------------------------------


def _parse_test_header(line: str) -> Optional[tuple[str, str, Optional[str]]]:
    """'Test TC-1: Login works [major]' -> ('TC-1', 'Login works', 'major')."""
    # Decide it is a header before reading options: step lines carry their own [stop, retry 2] options.
    options = _OPTIONS_RE.search(line)
    m = _TEST_HEADER_RE.match(line[: options.start()] if options else line)
    if not m:
        return None
    severity = None
    if options:
        opt = options.group(1).strip().lower()
        if opt not in SEVERITIES:
            raise PhraseError(f"Test option '{opt}' not supported; use minor, mid or major.")
        severity = opt
    test_id, name = m.group(1).strip(), m.group(2).strip()
    return test_id, name or test_id, severity


def parse_script(script: str) -> ParseResult:
    """Parse a multi-test script. Steps before the first 'Test ...:' line go into an automatic test."""
    result = ParseResult()
    current: Optional[dict[str, Any]] = None
    for line_no, raw in enumerate(script.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        try:
            header = _parse_test_header(line)
            if header:
                test_id, name, severity = header
                current = {"id": test_id, "name": name, "steps": []}
                if severity:
                    current["default_severity"] = severity
                result.tests.append(current)
                result.lines.append({"test": line_no, "steps": []})
                continue
            step = parse_step_sentence(line.lstrip("-*•0123456789.) \t") or line)
        except PhraseError as exc:
            result.errors.append({"line": line_no, "message": str(exc)})
            continue
        if current is None:
            current = {"id": f"TC-{len(result.tests) + 1:03d}", "name": f"Test {len(result.tests) + 1}", "steps": []}
            result.tests.append(current)
            result.lines.append({"test": None, "steps": []})
        current["steps"].append(step)
        result.lines[-1]["steps"].append(line_no)

    for test, lines in zip(result.tests, result.lines):
        if not test["steps"]:
            result.errors.append({"line": lines["test"], "message": f"Test '{test['id']}' has no steps."})
    return result


def format_script(tests: list[dict[str, Any]]) -> str:
    blocks = []
    for test in tests:
        sev = f" [{test['default_severity']}]" if test.get("default_severity") else ""
        lines = [f"Test {test.get('id', '')}: {test.get('name', '')}{sev}"]
        lines += [format_step(step) for step in test.get("steps", [])]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# Shown in the UI help and the downloadable template (one example per pattern family).
PHRASE_EXAMPLES: list[tuple[str, str]] = [
    ('Open "https://example.com/login"', "Open a web page (or: Open the app)"),
    ('Click "Sign In"', "Click / tap a button, link or anything with that text"),
    ('Type "alice" into "Username"', "Type into a field found by its label or placeholder"),
    ('Select "Admin" from "Role"', "Pick an option in a dropdown"),
    ('Clear "Search"', "Empty a field"),
    ("Wait 2 seconds", "Pause (or: Wait 500 ms)"),
    ('Wait for "Dashboard"', "Wait until something appears"),
    ("Go back", "Browser / Android back"),
    ('Check "Welcome" is visible', "Something with that text is on screen"),
    ('Check page contains "Signed in"', "Same as above, reads better for longer text"),
    ('Check "Cart" contains "2 items"', "An element's text includes a value"),
    ('Check "Title" equals "Dashboard"', "An element's text is exactly a value"),
    ('Check URL contains "/dashboard"', "Web: current address includes a value"),
    ("Check status is 200", "Web: HTTP status of the last page load"),
    ('Click "css=#login-btn"', "Use a selector instead of text: css=, id=, xpath=, accessibility_id="),
    ('Click "Pay" [major, stop, retry 2, timeout 10s]', "Optional settings at the end of any step"),
]
