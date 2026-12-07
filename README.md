# Deterministic Cross-Platform QA Automation Web App

A 100% deterministic QA Automation Studio built with **FastAPI**, **Playwright**, **Appium-Python-Client**, **SQLite**, and a dark slate/zinc **Tailwind CSS** dashboard. Zero AI/LLM APIs are used anywhere—every element lookup, assertion, retry, and severity classification (`minor`, `mid`, `major`) executes deterministically.

## Features

- **Cross-Platform Execution:**
  - **Web / Portals (`web`):** Playwright Chromium (headless/headed toggle, navigation, clicks, inputs, `<select>` dropdowns, URL/text/visibility/HTTP status assertions).
  - **Android (`android`):** Appium `UiAutomator2` supporting `.apk` uploads/paths or `appPackage` + `appActivity` over ADB (`id`, `accessibility_id` / Compose `testTag`, `xpath`, `class_name`).
  - **iOS (`ios`):** Appium `XCUITest` supporting `.app`/`.ipa` paths or `bundleId`.
  - **Mock Dry-Run (`mock`):** Built-in deterministic simulator generating real PNG failure screenshots so you can test the UI and reports immediately with no device attached.
- **Deterministic Severity Classification:**
  1. Step explicit `severity` (`minor` | `mid` | `major`).
  2. Fallback to test case `default_severity`.
  3. Deterministic rule fallback: UI/text assertions → `minor`, functional/input errors → `mid`, navigation/crash/submit/session/status failures → `major`.
- **Visual Step Builder & Raw YAML/JSON Editor:** Toggle seamlessly with live schema validation and drag-and-drop `.apk`/`.app`/`.ipa`/`.yaml`/`.json` uploads.
- **Live WebSocket Console & Grouped Error Report:** Real-time execution streaming, KPI cards, Major/Mid/Minor grouped tables with failure screenshot modal, and one-click JSON & standalone HTML report exports.

## Setup & Run

```bash
pip install -r requirements.txt
playwright install chromium
uvicorn backend.main:app --reload
```

Open **http://127.0.0.1:8000** in your browser.

Keyboard shortcuts: **Ctrl+S** save suite · **Ctrl+Enter** run suite · **Esc** close dialogs.

### Configuration (environment variables)

| Variable | Default | Purpose |
|----------|---------|---------|
| `QA_DATABASE_URL` | `sqlite:///qa_automation.db` | Database location. SQLite runs in WAL mode, so `-wal`/`-shm` files appear next to the DB. |
| `QA_MAX_UPLOAD_MB` | `512` | Max size of an uploaded `.apk` / `.ipa` / `.zip`. Suite files (`.yaml`/`.json`) are capped at 5 MB. |

Uploads accept `.apk`, `.ipa`, `.zip` (zip an iOS `.app` bundle first), `.yaml`, `.yml`, `.json`. Same-name uploads get a `-1`, `-2`… suffix instead of overwriting.

Deleting a suite keeps its past runs. Use **Delete run** in *Run & Results* to remove a run and its screenshots.

### Tests

```bash
python -m pytest
```

Tests use a temporary SQLite DB and artifacts folder; your `qa_automation.db` is never touched.

### Optional Mobile Prerequisites (Android / iOS)
- Install and start an Appium 2.x server (`appium`) with `uiautomator2` and/or `xcuitest` drivers.
- Ensure `adb` is on your `PATH` for live Android device detection in the top bar.

### Testing an Android app (guided)
1. **+ New Test Suite → Android app.**
2. Pick the phone or emulator. The list comes from `adb devices -l`.
3. Check Appium. If it isn't running, the dialog shows the commands to start it.
4. Choose the app:
   - **Upload an APK**, or
   - **App already on the phone**: lists apps you installed (`pm list packages -3`) and fills in the launch screen automatically.
5. **Create & write steps** opens the Steps editor with a starter test. Write steps with the words you see on screen, e.g. `Click "Sign in"`.

Before an Android or iOS run starts, the app checks that Appium is reachable. If it isn't, the run doesn't start and you get one clear message, instead of every test failing.
