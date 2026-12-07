# Full Upgrade Roadmap — Complex Apps & Simplified UX

This roadmap details every deterministic enhancement needed to evolve **Deterministic QA Studio** into a full-featured QA platform capable of testing complex enterprise web, Android, and iOS applications with a streamlined UI.

> **Core Constraint Preserved:** 100% deterministic execution across all phases — zero AI/LLM APIs in step execution, locating, assertions, or severity classification.

---

## Phase 1: Close Complex App Gaps (Drivers & Schema)

### 1.1 Expanded Deterministic Step Actions (`backend/models.py`, `web_driver.py`, `mobile_driver.py`)
Add support for actions required by modern complex apps:

| Action | Web (Playwright) | Android / iOS (Appium) | Default Fallback Severity |
| :--- | :--- | :--- | :--- |
| `scroll_to` | `locator.scroll_into_view_if_needed()` | `UiScrollable` / `mobile: scroll` | `mid` |
| `swipe` | Mouse/touch drag (`up`/`down`/`left`/`right`) | W3C `PointerInput` swipe gesture | `mid` |
| `hover` | `locator.hover()` | N/A (unsupported on mobile) | `mid` |
| `press_key` | `page.keyboard.press(value)` (`Enter`, `Tab`, `Escape`) | `driver.press_keycode(...)` | `mid` |
| `upload_file` | `locator.set_input_files(path)` | Push file / file-picker path | `mid` |
| `switch_frame` | Switch active `frame_locator` (or `"main"` to reset) | N/A | `mid` |
| `switch_tab` | Switch Playwright `context.pages[index]` | N/A | `mid` |
| `handle_dialog` | Accept/dismiss JS `alert`/`confirm`/`prompt` | Accept/dismiss OS permission alert | `mid` |
| `switch_context` | N/A | Toggle `NATIVE_APP` ↔ `WEBVIEW_*` (hybrid apps) | `major` |
| `assert_attr` | Compare DOM attribute (`disabled`, `href`, `value`) | Compare mobile element attribute (`enabled`, `checked`) | `minor` |
| `assert_count` | Assert `locator.count()` (`==`, `>=`, `>`) | Assert `len(find_elements(...))` | `minor` |

### 1.2 Cross-Browser & Parallel Execution Support (`backend/drivers/web_driver.py`, `backend/engine.py`)
- Add `browser`: `chromium` | `firefox` | `webkit` inside `target_config`.
- Support optional concurrent test-case execution across isolated browser contexts for faster large-suite runs.
- Update `README.md` setup to optionally install all browsers (`python -m playwright install`).

---

## Phase 2: Dynamic Test Data, Auth Reuse & API Steps

Complex apps rarely start unauthenticated or rely on static hardcoded text alone.

### 2.1 Deterministic Runtime Variables (`backend/engine.py`)
- Add an in-memory per-test/per-run `variables: dict[str, str]` context.
- Support actions:
  - `extract_text` (`by`, `selector`, `save_as`: e.g. `order_id`)
  - `extract_url_param` (`param`, `save_as`)
  - `set_var` (`name`, `value` — supports deterministic helpers like `{{timestamp}}`, `{{uuid}}`)
- Interpolate `{{var_name}}` deterministically inside `selector`, `value`, and `expected` before passing each step to the driver.

### 2.2 Pre-Authenticated Session & Secrets (`target_config`)
- **Web (`storage_state_path`):** Load Playwright `storage_state` JSON (cookies + `localStorage`) to bypass login/2FA screens on test builds.
- **Environment Variable Interpolation:** Resolve `${ENV_VAR}` from local environment variables without storing passwords inside YAML files.

### 2.3 Deterministic API Setup / Teardown & Network Assertions
- Add `api_request` action (via `httpx` or `urllib.request`) for test data seeding/cleanup (e.g. `POST /api/test/seed-user`, `DELETE /api/test/cleanup/{{id}}`) with status & JSON field assertions.
- Add `assert_network_status` in `WebDriver` to capture XHR/fetch responses matching a URL pattern and verify HTTP `< 400` deterministically.

---

## Phase 3: Simplified & High-Craft UI/UX

Apply all improvements documented in [UI_SIMPLIFICATION_PLAN.md](file:///d:/QA_AUTOMATION/UI_SIMPLIFICATION_PLAN.md):
1. **Context-Aware Step Rows** (only show inputs applicable to the chosen `action`) + collapsible `⚙ Options` (`timeout_ms`, `retries`, `stop_on_fail`, `severity` override).
2. **Collapsible 1-Line Target Summary Bar** (`[WEB] Suite • url [Configure Target]`).
3. **Live Console Drawer + Auto-Report Transition** (stream logs in a slide-up drawer during runs, then surface KPIs and Major/Mid/Minor report automatically).
4. **Auto-Collapsing Empty Severity Sections** in the Results Report (`0 errors` stays collapsed).
5. **1-Click Starter Templates** inside `+ New Test Suite`.

---

## Summary Implementation Checklist

- [ ] **Step 1:** Extend `StepSchema` & `ActionType` in `backend/models.py` (`scroll_to`, `swipe`, `hover`, `press_key`, `upload_file`, `switch_frame`, `switch_tab`, `handle_dialog`, `switch_context`, `assert_attr`, `assert_count`, `extract_text`, `api_request`).
- [ ] **Step 2:** Implement new Web actions, `storage_state`, and multi-browser selection in `backend/drivers/web_driver.py`.
- [ ] **Step 3:** Implement W3C mobile gestures, `switch_context`, and permission handling in `backend/drivers/mobile_driver.py`.
- [ ] **Step 4:** Add `{{var}}` & `${ENV}` deterministic interpolation and parallel context support in `backend/engine.py`.
- [ ] **Step 5:** Redesign `frontend/index.html` & `frontend/app.js` per `UI_SIMPLIFICATION_PLAN.md`.
- [ ] **Step 6:** Run end-to-end verification tests covering variables, frames/tabs, and Major/Mid/Minor severity grouping.
