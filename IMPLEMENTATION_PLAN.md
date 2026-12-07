# Deterministic Cross-Platform QA Automation Web App — Implementation Plan

## 1. Overview & Core Constraints

- **100% Deterministic Execution:** Zero AI, LLM, OpenAI, Gemini, or agent APIs anywhere in the codebase. All step execution, element locating, assertions, retries, and error severity classification rely strictly on deterministic Python logic, Playwright, and Appium.
- **Supported Targets:**
  1. **Web / Portals (`web`):** Driven via `playwright` (Chromium headless/headed toggle, URL navigation, clicks, text input, dropdown selection, URL/text/visibility/HTTP status assertions).
  2. **Android Apps (`android`):** Driven via `Appium-Python-Client` (`UiAutomator2`) supporting `.apk` file upload/path (auto-install & launch) or already-installed `appPackage` + `appActivity` over ADB, locating elements via `id`, `accessibility_id` (including Jetpack Compose `contentDescription`/`testTag`), `xpath`, and `class_name`.
  3. **iOS Apps (`ios`):** Driven via `Appium-Python-Client` (`XCUITest`) supporting `.app`/`.ipa` path or `bundleId` on simulator/device.
  4. **Mock Dry-Run (`mock`):** Built-in deterministic dry-run mode simulating pass/fail steps across `minor`, `mid`, and `major` severities with generated PNG failure screenshots so the full UI and API can be verified immediately without an attached device or external server.

---

## 2. Project Architecture

```text
QA_AUTOMATION/
├── backend/
│   ├── __init__.py
│   ├── main.py                # FastAPI server: REST API, WebSocket live logs, static frontend & artifacts
│   ├── models.py              # Pydantic schemas & SQLite/SQLAlchemy ORM models
│   ├── loader.py              # YAML, JSON, and Visual Builder parser & schema validator
│   ├── engine.py              # Sequential step runner, retries, stop_on_fail, severity rules
│   ├── reporter.py            # Structured JSON & standalone downloadable HTML report exporter
│   └── drivers/
│       ├── __init__.py
│       ├── base.py            # Abstract BaseDriver interface (start, execute, capture_failure, close)
│       ├── web_driver.py      # Playwright Chromium adapter
│       ├── mobile_driver.py   # Appium adapter for Android (UiAutomator2) & iOS (XCUITest)
│       └── mock_driver.py     # Deterministic mock dry-run driver with PNG failure capture
├── frontend/
│   ├── index.html             # Single-page dashboard (Tailwind CSS, dark slate/zinc theme)
│   └── js/                    # Vanilla JS, classic scripts sharing one global scope (load order in index.html)
│       ├── core.js            # Constants, shared state, esc(), api() fetch helper
│       ├── ui.js              # Toasts, confirm dialog, accessible modals, keyboard shortcuts
│       ├── library.js         # Suite library sidebar, select suite, new draft
│       ├── builder.js         # Visual step builder, raw YAML/JSON editor, save/delete
│       ├── uploads.js         # Binary drag & drop uploader, import modal
│       ├── run.js             # Run execution, WebSocket console, disconnect fallback
│       ├── report.js          # Grouped error report, screenshot modal, exports
│       └── main.js            # Bootstrap + ADB status polling (loaded last)
├── tests/                     # pytest: severity rules, schema, mock driver, API end-to-end
├── samples/
│   ├── web_portal_sample.yaml
│   ├── android_app_sample.yaml
│   ├── ios_app_sample.yaml
│   └── mock_dryrun_sample.yaml
├── uploads/                   # Auto-created directory for uploaded APKs/apps/YAML/JSON files
├── artifacts/                 # Auto-created directory for PNG failure screenshots & exported reports
├── requirements.txt
└── README.md
```

---

## 3. Data Schema & Deterministic Severity Rules

### 3.1 Suite Schema (`YAML` / `JSON` / Visual Builder)

- `suite_name`: string
- `platform`: `web` | `android` | `ios` | `mock`
- `target_config`:
  - `web`: `base_url` / `url`, `headless` (bool, default `true`), `viewport`
  - `android`: `apk_path` or (`appPackage` + `appActivity`), `deviceName`, `appium_url` (default `http://127.0.0.1:4723`)
  - `ios`: `app_path` or `bundleId`, `deviceName`, `platformVersion`, `appium_url`
  - `mock`: optional `simulate_latency_ms`
- `tests`: list of test cases:
  - `id`: string (e.g., `TC-001`)
  - `name`: string
  - `default_severity`: `minor` | `mid` | `major` (optional)
  - `steps`: ordered list of step objects:
    - `action`: `open` | `click` | `type` | `clear` | `wait` | `press_back` | `assert_text_contains` | `assert_text_equals` | `assert_visible` | `assert_url_contains` | `assert_status`
    - `by`: `css` | `xpath` | `id` | `accessibility_id` | `class_name`
    - `selector`: string
    - `value`: string / int / optional
    - `expected`: string / int / optional
    - `timeout_ms`: integer (default `5000`)
    - `retries`: integer (default `0`)
    - `severity`: `minor` | `mid` | `major` (optional)
    - `stop_on_fail`: boolean (default `false`)

### 3.2 Deterministic Severity Classification Order

When a step fails, severity is resolved deterministically in strict precedence order:
1. **Explicit Step Severity:** Use `step.severity` if specified (`minor`, `mid`, or `major`).
2. **Test Case Default Severity:** Otherwise fall back to `test_case.default_severity` if specified.
3. **Action/Failure Category Fallback:** Otherwise classify strictly by step action / failure type:
   - **`minor`**: Unlabelled assertion mismatches on text or UI visibility (`assert_text_contains`, `assert_text_equals`, `assert_visible`).
   - **`mid`**: Functional/input/interaction/navigation-check errors (`click`, `type`, `clear`, `wait`, `press_back`, `assert_url_contains`).
   - **`major`**: Navigation/load/HTTP status/session/crash/submit failures (`open`, `assert_status`, driver initialization failures, app/browser session crashes, missing APK/target config).

---

## 4. Backend Implementation Steps

1. **`backend/models.py`:**
   - Configure SQLite database (`qa_automation.db`) using SQLAlchemy 2.x.
   - Define ORM models: `TestSuiteModel`, `TestRunModel`, `TestStepResultModel`, `TestErrorModel`.
   - Define Pydantic v2 request/response/schema models (`StepSchema`, `TestCaseSchema`, `TestSuiteSchema`, `RunSummaryResponse`, `GroupedErrorsResponse`, `ValidationResult`).

2. **`backend/loader.py`:**
   - Implement `parse_suite_content(raw_text, fmt)` supporting YAML and JSON.
   - Implement `validate_suite_dict(payload)` returning normalized `TestSuiteSchema` or structured field-level validation errors for live UI feedback.
   - Auto-load sample suites from `samples/` into SQLite on initial startup if not already present.

3. **`backend/drivers/base.py`:**
   - Define `StepExecutionResult` dataclass (`passed`, `duration_ms`, `actual`, `expected`, `error_message`, `failure_category`, `screenshot_path`).
   - Define abstract `BaseDriver` with `start()`, `execute(step)`, `capture_failure(run_id, test_id, step_index)`, and `close()`.

4. **`backend/drivers/web_driver.py`:**
   - Wrap Playwright Sync/Async Chromium cleanly (running Playwright operations safely inside a dedicated worker thread/executor so FastAPI's event loop never blocks).
   - Support headless/headed toggle, `<select>` dropdown selection when `type` targets a `<select>` element, HTTP response status tracking for `assert_status`, explicit `timeout_ms`, and PNG failure screenshots saved to `artifacts/run_<id>/`.

5. **`backend/drivers/mobile_driver.py`:**
   - Wrap `Appium-Python-Client` with `UiAutomator2Options` (Android) and `XCUITestOptions` (iOS).
   - Map `id`, `accessibility_id`, `xpath`, and `class_name` to `AppiumBy` strategies.
   - Support `.apk` / `.app` / `.ipa` paths as well as `appPackage` + `appActivity` and `bundleId`.
   - Capture Base64 screenshots on failure and write PNG files to `artifacts/run_<id>/`.

6. **`backend/drivers/mock_driver.py`:**
   - Deterministic dry-run adapter that executes every action without external hardware/browser dependencies.
   - Supports deterministic pass/fail triggers (e.g., selectors/values marked with failure expectations or mismatching simulated state) and renders crisp annotated PNG failure screenshots via Pillow so the Error Report modal and HTML export can be tested end-to-end.

7. **`backend/engine.py`:**
   - Execute tests and steps sequentially with per-step `timeout_ms` and `retries`.
   - Respect `stop_on_fail` at the step/test boundary.
   - Capture failure screenshots automatically on any failed step.
   - Apply the deterministic severity classifier and persist `TestErrorModel` records.
   - Emit real-time structured JSON log events to connected WebSocket clients.

8. **`backend/reporter.py`:**
   - Export structured JSON (`export_json(run_id)`) containing run metadata, KPIs, step results, and errors grouped under `major`, `mid`, and `minor`.
   - Export standalone self-contained HTML report (`export_html(run_id)`) with dark-themed summary KPIs, grouped Major/Mid/Minor tables, and embedded Base64 failure screenshots.

9. **`backend/main.py`:**
   - Ensure `uploads/` and `artifacts/` exist on startup and seed `samples/`.
   - Serve `frontend/` at `/` and `artifacts/` at `/artifacts`.
   - Provide REST endpoints:
     - `GET /api/health`
     - `GET /api/devices/adb` (runs `adb devices` via `subprocess` with safe fallback if `adb` is not on PATH)
     - `GET /api/suites`, `POST /api/suites`, `GET /api/suites/{id}`, `PUT /api/suites/{id}`, `DELETE /api/suites/{id}`
     - `POST /api/suites/validate` (live YAML/JSON schema validator)
     - `POST /api/suites/import` (YAML/JSON file or text import)
     - `POST /api/uploads` (multipart upload for `.apk`, `.app`, `.ipa`, `.yaml`, `.json`)
     - `POST /api/suites/{id}/run` (starts execution with optional `headless` override and returns `run_id`)
     - `GET /api/runs/{run_id}` (returns summary KPIs + errors grouped into `major`, `mid`, `minor`)
     - `GET /api/runs/{run_id}/export/json` & `GET /api/runs/{run_id}/export/html`
   - Provide WebSocket endpoint: `WS /ws/runs/{run_id}` for real-time execution streaming.

---

## 5. Frontend Dashboard (`frontend/`)

- **Visual Aesthetic:** Dark slate/zinc theme (`#09090b` / `#0f172a`) with crisp borders, monospace log/selector typography, and high-contrast status accents (Major = Red, Mid = Amber, Minor = Blue, Passed = Emerald).
- **Layout:**
  1. **Top Navigation & Quick Run Bar:** App title, live ADB device status badge (auto-refreshing `/api/devices/adb`), Chromium headless/headed toggle, and primary **Run Suite** CTA.
  2. **Left Sidebar (Suite Library):** Saved suites grouped by platform badge (`WEB`, `ANDROID`, `IOS`, `MOCK`), plus **New Test Suite** and **Import YAML/JSON** buttons.
  3. **Center Workspace (3 Tabs):**
     - **Tab 1 — Test Case Builder & Editor:**
       - Toggle between **Visual Step Builder** (test cases list, add/delete/reorder steps, dropdowns for `action`, `by`, `selector`, `value`, `expected`, `timeout_ms`, `stop_on_fail`, and `Minor`/`Mid`/`Major` severity pill) and **Raw YAML/JSON Editor** with live validation feedback.
       - Drag-and-drop **APK / App File Uploader** wired to `POST /api/uploads` that automatically populates `apk_path` / `app_path`.
     - **Tab 2 — Live Execution Console:**
       - Real-time WebSocket stream showing test/step status, duration, selector, severity badge, and error message.
     - **Tab 3 — Error & Results Report:**
       - 5 KPI cards: **Total Tests**, **Passed**, **Major Errors (Red)**, **Mid Errors (Amber)**, **Minor Errors (Blue)**.
       - Filterable **Grouped Error Accordion / Table** strictly ordered **Major → Mid → Minor**, displaying Test ID, Step #, Action, Expected vs. Actual error message, and clickable **Failure Screenshot** thumbnail opening a full-resolution modal.
       - One-click **Export JSON** and **Export HTML Report** buttons.

---

## 6. Sample Suites & End-to-End Verification

- **Sample Files (`samples/`):**
  - `web_portal_sample.yaml` — Covers navigation, form input, dropdown selection, click, and assertions (including intentional Minor/Mid/Major cases when pointed at the built-in test target or sample demo flow).
  - `android_app_sample.yaml` — Demonstrates `.apk` / `appPackage` + `appActivity` with `accessibility_id` (Compose `contentDescription`/`testTag`), `id`, `xpath`, and `press_back`.
  - `ios_app_sample.yaml` — Demonstrates `bundleId` / `.app` path on iOS Simulator with `XCUITest` locators.
  - `mock_dryrun_sample.yaml` — Ready-to-run suite exercising passing tests plus Minor, Mid, and Major failures immediately in dry-run mode.
- **Verification Checklist:**
  1. Install `requirements.txt` and `playwright install chromium`.
  2. Start `uvicorn backend.main:app` and verify zero syntax/import errors.
  3. Execute the `mock` suite via `POST /api/suites/{id}/run` and assert `GET /api/runs/{run_id}` returns properly grouped `major`, `mid`, and `minor` errors with generated PNG screenshots and valid JSON/HTML exports.
  4. Execute the `web` suite end-to-end with Playwright Chromium against a local deterministic HTML test portal served by FastAPI (or local test server) to confirm real browser automation, screenshot capture on failure, and grouped severity reporting.
