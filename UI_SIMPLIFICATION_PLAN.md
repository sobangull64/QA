# UI Simplification & UX Improvement Plan

## 1. Localhost Run Command

Run from `d:\QA_AUTOMATION`:

```powershell
cd d:\QA_AUTOMATION
python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

---

## 2. Diagnosis: Why the Current UI Feels Complex

In `frontend/index.html` and `frontend/app.js`, every technical field and control is rendered simultaneously regardless of context:

1. **Step Row Overload:** Every step displays 9+ controls at once (`action`, `by`, `selector`, `value`, `expected`, `timeout_ms`, `minor`/`mid`/`major` buttons, `stop_on_fail` checkbox, move/delete buttons), even when most fields do not apply to the selected action.
2. **Heavy Top Configuration Block:** Suite name, platform selector, target URL/Appium URL, mobile fields, and mode toggles occupy significant vertical space above the actual test steps.
3. **Disconnected 3-Tab Run Flow:** Running a suite switches to the Live Console tab, requiring a manual tab switch afterward to inspect KPI cards and Major/Mid/Minor errors.
4. **Uncollapsed Empty Report Sections:** Severity sections with `0` errors remain expanded alongside populated error sections, adding visual noise.
5. **No Guided Starter Presets:** Creating a new suite drops the user into a generic draft without platform-specific starter templates.

---

## 3. Proposed Fixes (Zero Backend Breaking Changes)

### Fix 1: Context-Aware Step Rows + `⚙ Options` Popover
- Render **only the inputs relevant to the chosen `action`**:
  - `open` → `URL`
  - `wait` → `Duration (ms)` (plus optional selector)
  - `click` / `assert_visible` → `Locator (by)` + `Selector`
  - `type` → `Locator (by)` + `Selector` + `Input Value`
  - `clear` / `press_back` → `Locator (by)` + `Selector` (or none for `press_back`)
  - `assert_text_contains` / `assert_text_equals` → `Locator (by)` + `Selector` + `Expected Text`
  - `assert_url_contains` → `Expected URL Substring`
  - `assert_status` → `Expected HTTP Status (e.g. 200)`
- Move `timeout_ms`, `retries`, `stop_on_fail`, and manual `severity` override (`Auto` / `Minor` / `Mid` / `Major`) into a collapsible **`⚙ Options`** panel per step, displaying only a compact badge (`MAJOR`, `MID`, `MINOR`, or `AUTO`) inline.

### Fix 2: Collapsible 1-Line Target Summary Bar
- Replace the always-expanded metadata card with a sleek 1-line summary bar:
  - Example: `[WEB] Web Portal Smoke Suite  •  http://127.0.0.1:8000/test-portal   [Configure Target]`
- Clicking **Configure Target** (or creating a new suite) expands the platform, URL/Appium, and drag-and-drop `.apk`/`.app`/`.ipa` uploader drawer; clicking again collapses it so test cases stay front-and-center.

### Fix 3: Streamlined Run Flow (Live Console Drawer + Auto-Report)
- Keep the workspace focused on **Build** and **Results** (or keep Console accessible as a slide-up bottom terminal drawer during execution):
  - Clicking **Run Suite** opens the **Live Execution Stream** drawer at the bottom of the workspace so you can watch WebSocket logs without losing your place.
  - When `run_finished` arrives, automatically show a clear **"View Grouped Results"** banner (or auto-navigate to the Results view) with KPIs and Major/Mid/Minor errors immediately visible.

### Fix 4: Auto-Collapsing Report Sections & Cleaner Hierarchy
- In **Error & Results Report**:
  - Auto-expand only severity groups (`Major`, `Mid`, `Minor`) that contain errors (`count > 0`).
  - Keep `0 error` sections collapsed as compact 1-line status bars.
  - Preserve clickable **Failure Screenshot** thumbnails/lightbox modal and one-click **Export JSON** / **Export HTML Report** buttons.

### Fix 5: Starter Templates for "+ New Test Suite"
- Add a clean template picker modal or menu when clicking **+ New Test Suite**:
  - **Web Portal Smoke** (Playwright Chromium login & assertion flow)
  - **Android APK / Package** (`UiAutomator2` with `accessibility_id` & `press_back`)
  - **iOS XCUITest** (`bundleId` & `accessibility_id` flow)
  - **Mock Dry-Run** (Instant simulator with Minor/Mid/Major examples)

---

## 4. Target Files to Update (When Approved)

- `frontend/index.html` — Streamlined layout, collapsible target summary bar, slide-up live execution drawer, and template modal.
- `frontend/app.js` — Context-aware step field rendering, `⚙ Options` toggle state, auto-collapsing report groups, and starter preset generators.
- Backend (`backend/*.py`) remains untouched and 100% compatible.

> Note: Sections 5–6 below include fixes that **do** touch the backend. They are listed separately so the UI-only fixes above can still ship without backend changes.

---

## 5. Code Review Findings (ranked: bugs/security → correctness → design)

### 5.1 Bugs & Security (fix first)

| # | Where | Problem | Fix |
|---|-------|---------|-----|
| B1 | `frontend/app.js` `esc()` + inline `onclick="...('${esc(...)}')"` (report table, suite list) | `esc()` does not escape `'`, and HTML-escaping doesn't protect JS strings inside attributes anyway. A test ID like `TC-1');alert(1);//` in an imported YAML runs script (stored XSS). | Stop building `onclick` strings. Use `data-*` attributes + one delegated event listener. Escape `'` in `esc()` too. |
| B2 | `app.js` `runActiveSuite()` | **Run executes the last *saved* version**, not what's on screen. Edit a step → click Run → old steps run. | Auto-save (validate + PUT) before running, or block Run while the draft is dirty. |
| B3 | `app.js` `connectRunWebSocket()` | No `onclose` handler. If the socket drops (e.g. `uvicorn --reload` restarts on a file save), Run stays disabled at "Running..." forever. | Handle `onclose`: re-enable Run, then poll `GET /api/runs/{id}` for final status. |
| B4 | `backend/drivers/mock_driver.py` failure trigger | Any step whose `value` contains `"500"` is treated as a crash, so `wait 1500` or typing `$2500` fails as MAJOR. | Match an explicit marker (e.g. `value == "__crash__"` or `selector` contains `crash`) instead of a substring. |
| B5 | `backend/main.py` `seed_sample_suites()` | Seeding dedupes by name, so a **deleted sample suite comes back on every restart**. | Seed only when the suites table is empty (or record seeded files in a marker). |
| B6 | `backend/main.py` `upload_file()` | No size limit (whole file read into memory), no extension allowlist, overwrites same-name files, and writes invalid YAML to disk before validating it. | Stream to disk with a max size, allowlist extensions, add a unique suffix, and validate before writing. |
| B7 | `backend/engine.py` `RunLogBroker` | Every run's full event history stays in memory forever (leak). A WS opened for an unknown/old run after a server restart waits forever. | Drop history N minutes after `run_finished`. For unknown runs, read the status from DB and close the socket. |

### 5.2 Correctness

| # | Where | Problem | Fix |
|---|-------|---------|-----|
| C1 | `models.py` `TestSuiteORM.runs` cascade | Deleting a suite **deletes its whole run history** (`cascade="all, delete-orphan"`), although the FK says `SET NULL`. | Remove the ORM cascade so runs keep `suite_id = NULL`, or at least say "this also deletes N runs" in the confirm dialog. |
| C2 | `app.js` `createNewSuiteDraft()` | The new-suite draft sets `default_severity: 'major'`, so the rule-based Auto severity never applies, and every failure is MAJOR. | Leave `default_severity` empty in templates. |
| C3 | `app.js` `addTestCase()` | IDs are `TC-00${n}` → `TC-0010` at 10, and duplicates after deleting one. Duplicate IDs also overwrite each other's screenshots (`{test_id}_step_{n}.png`). | Generate the next free ID (`TC-###`). Validate unique test IDs in `TestSuiteSchema`. |
| C4 | Action list (frontend) vs drivers | `assert_status` is offered on Android/iOS, but `MobileDriver` always fails it as "not supported". | Filter the action dropdown per platform. Reject unsupported actions in validation. |
| C5 | `app.js` `onPlatformChange()` | Switching platform keeps stale `target_config` keys (e.g. `appPackage` on an iOS suite). | Reset `target_config` to the new platform's defaults (with confirmation). |
| C6 | `app.js` `api()` | FastAPI 422 body errors (`detail` is a list) are shown as raw `JSON.stringify` in an `alert()`. | Map `detail[].loc/msg` to readable "Test 1 › Step 3: selector is required" messages. |
| C7 | `models.py` timestamps | SQLite drops tzinfo, so `started_at` comes back naive and browsers will read it as local time. | Serialize as UTC ISO with `Z` before showing run times in the UI. |
| C8 | Header "Headless Browser" toggle | It is always sent as an override, so `target_config.headless` in YAML is silently ignored. It also shows for mobile/mock, where it means nothing. | Show it only for web suites. Send the override only when the user changed it. |
| C9 | `engine.py` `classify_severity()` | Undocumented rule: a `click` on a selector containing `"submit"` is MAJOR. | Document it in README / the UI Auto-severity tooltip, or remove it. |

### 5.3 Design / Maintainability

- **D1 – No tests.** Add `pytest` for `classify_severity`, schema validation (`StepSchema`/`TestSuiteSchema`), and an end-to-end mock run (`POST /run` → `GET /runs/{id}` grouped counts).
- **D2 – Duplicate "save suite row" code** in 4 places (`seed`, `create`, `import`, `upload`). Extract one `_suite_row_from_schema()` helper.
- **D3 – `app.js` is one 880-line file.** Split it into `api.js`, `builder.js`, `run.js`, `report.js` (plain ES modules, no build step) before adding Section 3 features.
- **D4 – Tailwind via CDN (`cdn.tailwindcss.com`).** The UI breaks with no internet (common in QA labs), and the play CDN isn't meant for production. Vendor a compiled CSS file.
- **D5 – SQLite under 4 worker threads.** No WAL/busy timeout, so parallel runs can hit "database is locked". Enable `PRAGMA journal_mode=WAL` and a `timeout`.
- **D6 – ADB polling every 12 s** spawns `adb devices` even for web-only users. Poll only while an Android suite is open.
- **D7 – Artifacts never cleaned.** Add retention (e.g. keep the last 50 runs) or a "Delete run" action.

---

## 6. Additional UX Improvements (beyond Section 3)

1. **Unsaved-changes guard:** a "● Unsaved" dot on the suite pill, a confirm before switching suites, and `Ctrl+S` to save.
2. **One-click first experience:** when there are no runs yet, show a "Run the Mock demo" button that opens a full report in seconds.
3. **Inline validation on the step itself:** map `/api/suites/validate` error paths (`tests.0.steps.2.selector`) to a red border plus a message on that exact input.
4. **Readable step summary:** each collapsed step reads like a sentence, for example `Type "admin" into #username`.
5. **Run results as a test → step tree:** the API already returns `step_results`. Show every test with pass/fail/skip per step, not just the errors.
6. **Better run history:** show time ("2 min ago"), duration, and pass ratio in the selector, plus a "Re-run" button.
7. **Toasts instead of `alert()`/`confirm()`**, Esc to close modals, focus trapping, and real `<label>`s on step inputs (accessibility).
8. **Console quality:** cap the DOM lines, pause auto-scroll when the user scrolls up, and add a filter for failures only.
9. **Run button state:** disable it during a run. Show "Running 3/12 tests" progress from `test_started` events.
10. **Keyboard shortcuts:** `Ctrl+Enter` to run, `Ctrl+S` to save.

---

## 7. Recommended Order of Work

1. ✅ **Bugs first (done 2026-12-08):** B1 (XSS), B2 (run unsaved draft), B3 (stuck Run button), C2 (template severity), B4, B5, plus C3 (test IDs) and part of B7 (WS no longer hangs; runs interrupted by a restart are marked failed on startup).
2. ✅ **Refactor (done 2026-12-08):** D3 split `app.js` into `frontend/js/*.js` (classic scripts for now; move to ES modules once inline `onclick` handlers are replaced by delegated listeners), and D1 added a pytest suite (`python -m pytest`, 38 tests).
3. ✅ **UI simplification (done 2026-12-08):** Fix 1 (context-aware steps, ⚙ Options panel, C4 per-platform actions enforced in UI and schema), Fix 3 merged "Run & Results" view with UX 5 (All Tests step list), UX 6 (history labels + Re-run) and UX 9 (test progress). Fix 4 (collapse empty severity groups) done along with it.
4. ✅ **Polish (done 2026-12-08):** Fix 2 (one-line target summary + Configure Target drawer, auto-open when the target is incomplete), Fix 5 (template picker served from `samples/` via `GET /api/templates`), UX 1 (unsaved-changes guard), UX 2 (Mock demo for first-run), UX 3 (inline validation per step/test/suite), UX 7 (toasts, confirm dialog, Esc, focus trap), UX 8 (log cap, smart autoscroll, failures-only filter), UX 10 (Ctrl+S / Ctrl+Enter). Fix 4 was done in step 3.
5. ✅ **Hardening (done 2026-12-08), except D4:** C1 (deleting a suite keeps its run history), B6 (streamed uploads with size cap `QA_MAX_UPLOAD_MB`, extension allowlist, no overwrites, validate-before-write), B7 (run log history dropped 10 min after a run finishes), D5 (SQLite WAL, busy timeout, foreign keys), D6 (ADB polled only for open Android suites in a visible tab), D7 (manual "Delete run" instead of automatic pruning, so history is kept unless you delete it).
   - ⏳ **D4 (vendor Tailwind CSS) still open:** needs the Tailwind standalone CLI (no Node.js on this machine). Downloading/running it was blocked by the tool permission policy; pending the user's decision.

---

## 8. Simpler Test Authoring (approved 2026-12-08)

Goal: a manual tester can go from "what am I testing" to results without knowing selectors or YAML.

| Phase | What | Notes |
|-------|------|-------|
| 1 | **Plain-English steps (B)**: fixed sentence patterns (`Click "Login"`, `Type "admin" into "Username"`, `Check "Welcome" is visible`), parsed by rules into steps and formatted back. New `text` locator finds elements by visible text / label / placeholder / accessibility name on web, Android and iOS. Plain-English becomes the default editor; Visual and YAML stay as advanced modes. | Deterministic. Selectors still allowed inline: `Click "css=#login"`. |
| 2 | **Template upload (A)**: CSV / Excel (`Test ID, Test Name, Step, Severity`), one sentence per row, row-numbered errors. Downloadable CSV and Excel templates. | Adds `openpyxl`. |
| 3 | **"What are you testing?" picker**: Website / Android / iOS → where is it (URL / upload app / bundle id) → add tests (upload file / write steps / example / AI) → Run. | Replaces the template modal for new suites. |
| 4 | **Optional AI (off by default)**: user's own OpenAI-compatible endpoint (Ollama, LM Studio, hosted) or a local agent command turns free-form text/PDF into plain-English steps, which the rule-based parser checks and the user reviews before saving. Execution never uses AI. | Adds `pypdf`. API key only via `QA_AI_API_KEY`; agent command only via `QA_AI_AGENT_COMMAND` (never settable from the browser). |
