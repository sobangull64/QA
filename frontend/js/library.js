// Suite library sidebar: list, select, new draft.

// ---------------------------------------------------------------------------
// Suite Library
// ---------------------------------------------------------------------------

async function loadSuites(selectId = null) {
  state.suites = await api('/api/suites');
  document.getElementById('suite-count').textContent = String(state.suites.length);
  renderSuiteLibrary();

  const targetId = selectId ?? state.activeSuiteId ?? (state.suites[0]?.id ?? null);
  if (targetId && state.suites.some(s => s.id === targetId)) {
    selectSuite(targetId);
  } else if (state.suites.length > 0) {
    selectSuite(state.suites[0].id);
  } else {
    createNewSuiteDraft();
  }
}

function renderSuiteLibrary() {
  const container = document.getElementById('suite-library');
  if (!state.suites.length) {
    container.innerHTML = '<div class="text-xs text-zinc-500 p-3">No suites yet. Create or import one.</div>';
    return;
  }

  const order = ['web', 'android', 'ios', 'mock'];
  const grouped = {};
  for (const s of state.suites) {
    grouped[s.platform] = grouped[s.platform] || [];
    grouped[s.platform].push(s);
  }

  container.innerHTML = order
    .filter(p => grouped[p]?.length)
    .map(platform => {
      const badgeCls = PLATFORM_BADGES[platform] || 'bg-zinc-800 text-zinc-300 border-zinc-700';
      const items = grouped[platform].map(suite => {
        const active = suite.id === state.activeSuiteId;
        return `
          <button onclick="openSuite(${suite.id})"
            class="w-full text-left px-2.5 py-2 rounded-lg border transition flex items-start justify-between gap-2 ${
              active
                ? 'bg-zinc-800/90 border-blue-500/70 text-zinc-100'
                : 'bg-zinc-900/40 border-zinc-800/80 text-zinc-300 hover:bg-zinc-800/50'
            }">
            <div class="min-w-0">
              <div class="text-xs font-medium truncate">${esc(suite.suite_name)}</div>
              <div class="text-[11px] font-mono text-zinc-500 mt-0.5">${suite.tests.length} test(s)</div>
            </div>
            <span class="shrink-0 px-1.5 py-0.5 rounded border text-[10px] font-mono uppercase ${badgeCls}">
              ${esc(platform)}
            </span>
          </button>
        `;
      }).join('');
      return `
        <div class="space-y-1.5">
          <div class="px-1 text-[10px] font-mono uppercase tracking-wider text-zinc-500">${esc(platform)}</div>
          ${items}
        </div>
      `;
    }).join('');
}

// User-initiated suite switch: asks before discarding unsaved changes.
async function openSuite(suiteId) {
  if (suiteId === state.activeSuiteId) return;
  if (!(await confirmDiscardChanges())) return;
  selectSuite(suiteId);
}

// Loads a saved suite into the editor (no unsaved-changes check; use openSuite for user clicks).
function selectSuite(suiteId) {
  const found = state.suites.find(s => s.id === suiteId);
  if (!found) return;
  state.activeSuiteId = found.id;
  state.openStepOptions.clear();
  clearDraftErrors();
  state.draftSuite = JSON.parse(JSON.stringify({
    suite_name: found.suite_name,
    platform: found.platform,
    target_config: found.target_config || {},
    tests: found.tests || [],
  }));
  state.targetDrawerOpen = !!targetIssue(state.draftSuite);
  markDraftClean();
  document.getElementById('raw-editor-textarea').value = found.raw_content || '';
  document.getElementById('delete-suite-btn').disabled = false;
  renderSuiteLibrary();
  renderVisualBuilder();
}

// ---------------------------------------------------------------------------
// New Test Suite: starter templates (served from samples/ by GET /api/templates)
// ---------------------------------------------------------------------------

const PLATFORM_ORDER = ['web', 'android', 'ios', 'mock'];
const TEMPLATE_HINTS = {
  web: 'Playwright Chromium: open, type, select and assert on a page',
  android: 'UiAutomator2: APK or appPackage, accessibility_id, press back',
  ios: 'XCUITest: bundleId or .app, accessibility_id locators',
  mock: 'No device needed: shows Minor, Mid and Major failures',
};

function templateCard(onclick, platform, title, hint) {
  return `
    <button type="button" onclick="${onclick}"
      class="text-left rounded-lg border border-zinc-800 bg-zinc-950/60 hover:border-blue-500 focus:border-blue-500 focus:outline-none p-3 space-y-1.5 transition">
      <span class="inline-block px-1.5 py-0.5 rounded border text-[10px] font-mono uppercase ${PLATFORM_BADGES[platform] || ''}">${esc(platform)}</span>
      <div class="text-sm font-medium text-zinc-100">${esc(title)}</div>
      <div class="text-[11px] text-zinc-400">${esc(hint)}</div>
    </button>`;
}

// Opens the New Test Suite dialog straight on the sample list.
async function openTemplateModal() {
  openModal('template-modal');
  await showNewSuiteView('samples');
}

async function loadTemplates() {
  if (state.templates) return state.templates;
  try {
    const templates = await api('/api/templates');
    state.templates = templates.sort((a, b) => PLATFORM_ORDER.indexOf(a.platform) - PLATFORM_ORDER.indexOf(b.platform));
  } catch (err) {
    showToast(`Could not load templates: ${err.message}`, 'error');
  }
  return state.templates || [];
}

async function renderTemplateList() {
  const list = document.getElementById('template-list');
  list.innerHTML = '<div class="text-xs text-zinc-500">Loading templates...</div>';
  await loadTemplates();
  const cards = (state.templates || []).map((t, i) => templateCard(
    `useTemplate(${i})`, t.platform, t.suite_name, `${TEMPLATE_HINTS[t.platform] || ''} · ${t.test_count} test(s)`));
  cards.push(templateCard('useTemplate(-1)', 'web', 'Blank web suite', 'One test: open a page, check status, check a title'));
  list.innerHTML = cards.join('');
  list.querySelector('button')?.focus();
}

function closeTemplateModal() {
  closeModal('template-modal');
}

async function useTemplate(index) {
  if (!(await confirmDiscardChanges())) return;
  closeTemplateModal();
  createNewSuiteDraft(index >= 0 ? state.templates[index] : null);
}

// Starts an unsaved draft from a template ({suite_name, suite}), or the blank web suite when null.
// keepName: use suite_name as given (guided setup) instead of marking it as a copy of a sample.
function createNewSuiteDraft(template = null, { keepName = false } = {}) {
  state.activeSuiteId = null;
  state.openStepOptions.clear();
  clearDraftErrors();
  state.savedSnapshot = null; // never saved -> always "unsaved"
  state.targetDrawerOpen = true; // a new suite starts with its target settings visible
  if (template) {
    state.draftSuite = JSON.parse(JSON.stringify(template.suite));
    state.draftSuite.suite_name = keepName ? template.suite_name : `${template.suite_name} (copy)`;
    finishNewDraft();
    return;
  }
  state.draftSuite = {
    suite_name: 'New Web QA Suite',
    platform: 'web',
    target_config: { url: 'http://127.0.0.1:8000/test-portal', headless: true },
    tests: [
      {
        id: 'TC-001',
        name: 'Verify Landing Page',
        // No default_severity: let the rule-based Auto classification decide.
        steps: [
          { action: 'open', value: 'http://127.0.0.1:8000/test-portal', timeout_ms: 5000, retries: 0, stop_on_fail: false },
          { action: 'assert_status', expected: 200, timeout_ms: 5000, retries: 0, stop_on_fail: false },
          { action: 'assert_visible', by: 'id', selector: 'portal-title', timeout_ms: 5000, retries: 0, stop_on_fail: false },
        ],
      },
    ],
  };
  finishNewDraft();
}

function finishNewDraft() {
  document.getElementById('delete-suite-btn').disabled = true;
  renderSuiteLibrary();
  renderVisualBuilder();
  syncVisualToRaw();
  switchTab('builder');
  document.getElementById('suite-name-input').focus();
}
