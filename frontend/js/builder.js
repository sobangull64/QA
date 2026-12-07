// Test case builder: visual step editor, raw YAML/JSON editor, save/delete.

// ---------------------------------------------------------------------------
// Visual Step Builder & Raw YAML/JSON Editor
// ---------------------------------------------------------------------------

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll('.tab-panel').forEach(el => el.classList.add('hidden'));
  document.getElementById(`tab-${tabName}`).classList.remove('hidden');

  document.querySelectorAll('.tab-btn').forEach(btn => {
    const active = btn.dataset.tab === tabName;
    btn.className = `tab-btn h-full px-3 text-xs font-medium border-b-2 ${
      active ? 'border-blue-500 text-zinc-100' : 'border-transparent text-zinc-400 hover:text-zinc-200'
    }`;
  });
}

const EDITOR_MODES = {
  text: { panel: 'text-editor-panel', button: 'mode-text-btn' },
  visual: { panel: 'visual-builder-panel', button: 'mode-visual-btn' },
  raw: { panel: 'raw-editor-panel', button: 'mode-raw-btn' },
};
const MODE_BTN_ACTIVE = 'px-3 py-1.5 rounded-md text-xs font-medium bg-zinc-800 text-zinc-100 border border-zinc-700';
const MODE_BTN_IDLE = 'px-3 py-1.5 rounded-md text-xs font-medium text-zinc-400 hover:text-zinc-200 border border-transparent';

async function setEditorMode(mode) {
  if (mode === state.editorMode) return;
  // Leaving the Steps editor must not silently drop lines it couldn't read.
  if (state.editorMode === 'text' && !(await applyTextEditor())) {
    showToast('Fix the lines marked in red before switching view.', 'error');
    return;
  }
  state.editorMode = mode;
  for (const [name, ids] of Object.entries(EDITOR_MODES)) {
    document.getElementById(ids.panel).classList.toggle('hidden', name !== mode);
    document.getElementById(ids.button).className = name === mode ? MODE_BTN_ACTIVE : MODE_BTN_IDLE;
  }
  if (mode === 'raw') syncVisualToRaw();
  else if (mode === 'visual') renderVisualBuilder();
  else syncDraftToText();
}

// ---------------------------------------------------------------------------
// Unsaved-changes tracking: compare the draft to a snapshot taken at load/save
// ---------------------------------------------------------------------------

const STEP_DEFAULTS = { timeout_ms: DEFAULT_TIMEOUT_MS, retries: 0, stop_on_fail: false };

// Stable JSON for comparison: sorted keys, empty values dropped, step defaults filled in. Without
// this, merely viewing a suite in the Steps editor (which omits defaults) would look like an edit.
function canonicalJson(suite) {
  const clean = (value) => {
    if (Array.isArray(value)) return value.map(clean);
    if (value && typeof value === 'object') {
      return Object.keys(value).sort().reduce((out, key) => {
        const v = value[key];
        if (v !== null && v !== undefined && v !== '') out[key] = clean(v);
        return out;
      }, {});
    }
    return value;
  };
  const copy = JSON.parse(JSON.stringify(suite));
  for (const test of copy.tests || []) {
    test.steps = (test.steps || []).map(step => ({ ...STEP_DEFAULTS, ...step }));
  }
  return JSON.stringify(clean(copy));
}

function markDraftClean() {
  state.savedSnapshot = canonicalJson(state.draftSuite);
  updateSuitePill();
}

function isDraftDirty() {
  return state.draftSuite !== null && canonicalJson(state.draftSuite) !== state.savedSnapshot;
}

function updateSuitePill() {
  const s = state.draftSuite;
  if (!s) return;
  const label = state.activeSuiteId ? `[${s.platform.toUpperCase()}] ${s.suite_name}` : 'New suite (not saved yet)';
  const dirty = isDraftDirty()
    ? ' <span class="text-amber-400" title="Unsaved changes (Ctrl+S to save)">&#9679; Unsaved</span>'
    : '';
  document.getElementById('active-suite-pill').innerHTML = `${esc(label)}${dirty}`;
}

// Resolves true when it's OK to replace the current draft.
async function confirmDiscardChanges() {
  if (!isDraftDirty()) return true;
  return confirmDialog('This suite has unsaved changes. Discard them?', 'Discard changes');
}

// Every builder edit bubbles up here after its inline handler has updated the draft.
function setupBuilderChangeTracking() {
  const onEdit = () => {
    updateSuitePill();
    if (state.editorMode === 'visual') scheduleDraftValidation();
  };
  const tab = document.getElementById('tab-builder');
  tab.addEventListener('input', onEdit);
  tab.addEventListener('change', onEdit);
  window.addEventListener('beforeunload', (e) => {
    if (isDraftDirty()) {
      e.preventDefault();
      e.returnValue = '';
    }
  });
}

// ---------------------------------------------------------------------------
// Target summary bar + Configure Target drawer
// ---------------------------------------------------------------------------

// Returns what's missing for the suite to be runnable, or null. Mirrors TestSuiteSchema rules.
function targetIssue(s) {
  const cfg = s.target_config || {};
  if (s.platform === 'web') {
    const hasOpenUrl = s.tests.some(t => t.steps.some(st => st.action === 'open' && (st.value || st.selector)));
    return cfg.url || cfg.base_url || hasOpenUrl ? null : 'Set a target URL';
  }
  if (s.platform === 'android') {
    return cfg.apk_path || (cfg.appPackage && cfg.appActivity) ? null : 'Set an APK, or appPackage + appActivity';
  }
  if (s.platform === 'ios') {
    return cfg.app_path || cfg.ipa_path || cfg.bundleId ? null : 'Set a bundleId or .app/.ipa path';
  }
  return null;
}

function targetDescription(s) {
  const cfg = s.target_config || {};
  const fileName = p => String(p).split(/[\\/]/).pop();
  if (s.platform === 'android') {
    return cfg.apk_path ? fileName(cfg.apk_path) : [cfg.appPackage, cfg.appActivity].filter(Boolean).join(' / ');
  }
  if (s.platform === 'ios') return cfg.bundleId || (cfg.app_path || cfg.ipa_path ? fileName(cfg.app_path || cfg.ipa_path) : '');
  if (s.platform === 'mock') return cfg.url || 'Dry-run simulator';
  return cfg.url || cfg.base_url || '';
}

function renderTargetSummary() {
  const s = state.draftSuite;
  const issue = targetIssue(s);
  const badgeCls = PLATFORM_BADGES[s.platform] || '';
  const target = targetDescription(s);
  document.getElementById('target-summary').innerHTML = `
    <span class="shrink-0 px-1.5 py-0.5 rounded border text-[10px] font-mono uppercase ${badgeCls}">${esc(s.platform)}</span>
    <span class="font-medium text-zinc-100 truncate">${esc(s.suite_name || 'Untitled suite')}</span>
    ${target ? `<span class="text-zinc-600">&bull;</span><span class="font-mono text-zinc-400 truncate">${esc(target)}</span>` : ''}
    ${issue ? `<span class="shrink-0 text-amber-400">&#9888; ${esc(issue)}</span>` : ''}`;
  const drawerOpen = state.targetDrawerOpen;
  document.getElementById('target-drawer').classList.toggle('hidden', !drawerOpen);
  const btn = document.getElementById('target-toggle-btn');
  btn.setAttribute('aria-expanded', String(drawerOpen));
  btn.innerHTML = drawerOpen ? 'Done &#9652;' : 'Configure Target &#9662;';
}

function toggleTargetDrawer() {
  state.targetDrawerOpen = !state.targetDrawerOpen;
  renderTargetSummary();
}

// ---------------------------------------------------------------------------
// Inline validation: map /api/suites/validate errors onto the step/test/suite they belong to
// ---------------------------------------------------------------------------

const DRAFT_VALIDATE_DELAY_MS = 400;
let draftValidateTimer = null;
let draftValidateSeq = 0;

function scheduleDraftValidation() {
  clearTimeout(draftValidateTimer);
  draftValidateTimer = setTimeout(() => validateDraft({ quiet: true }), DRAFT_VALIDATE_DELAY_MS);
}

// Returns true if the draft is valid. Responses for an older draft are ignored.
async function validateDraft({ quiet = false } = {}) {
  clearTimeout(draftValidateTimer);
  const seq = ++draftValidateSeq;
  try {
    await api('/api/suites/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ payload: state.draftSuite }),
    });
    if (seq === draftValidateSeq) setDraftErrors([]);
    return true;
  } catch (err) {
    if (seq !== draftValidateSeq) return false;
    if (!err.payload?.errors) {
      if (!quiet) showToast(`Could not validate the suite: ${err.message}`, 'error');
      return false;
    }
    setDraftErrors(err.payload.errors);
    return false;
  }
}

function setDraftErrors(errors) {
  const result = { steps: {}, tests: {}, suite: [] };
  const push = (bucket, key, msg) => { (bucket[key] = bucket[key] || []).push(msg); };
  for (const e of errors) {
    const msg = String(e.message || '').replace(/^Value error, /, '');
    const field = String(e.field || 'root');
    let m = field.match(/^tests\.(\d+)\.steps\.(\d+)(?:\.(\w+))?/);
    if (m) {
      push(result.steps, stepKey(m[1], m[2]), m[3] ? `${m[3]}: ${msg}` : msg);
      continue;
    }
    m = field.match(/^tests\.(\d+)(?:\.(\w+))?/);
    if (m) {
      push(result.tests, m[1], m[2] ? `${m[2]}: ${msg}` : msg);
      continue;
    }
    result.suite.push(field === 'root' ? msg : `${field}: ${msg}`);
  }
  state.draftErrors = result;
  applyDraftErrors();
}

function errorCount() {
  const { steps, tests, suite } = state.draftErrors;
  const count = bucket => Object.values(bucket).reduce((n, list) => n + list.length, 0);
  return count(steps) + count(tests) + suite.length;
}

// Updates error slots in place (no re-render), so focus and typing aren't disturbed.
function applyDraftErrors() {
  const { steps, tests, suite } = state.draftErrors;
  const fill = (slot, msgs) => {
    slot.classList.toggle('hidden', !msgs?.length);
    slot.innerHTML = (msgs || []).map(m => `<div>&#9888; ${esc(m)}</div>`).join('');
  };
  document.querySelectorAll('[data-step-key]').forEach(row => {
    const msgs = steps[row.dataset.stepKey];
    row.classList.toggle('ring-1', !!msgs);
    row.classList.toggle('ring-red-600', !!msgs);
    fill(row.querySelector('.step-errors'), msgs);
  });
  document.querySelectorAll('[data-test-idx]').forEach(card => {
    fill(card.querySelector('.test-errors'), tests[card.dataset.testIdx]);
  });
  fill(document.getElementById('suite-level-errors'), suite);
  if (state.editorMode === 'text') renderTextErrors();
}

function clearDraftErrors() {
  draftValidateSeq++; // drop any in-flight validation for the previous draft
  clearTimeout(draftValidateTimer);
  state.draftErrors = { steps: {}, tests: {}, suite: [] };
}

function renderVisualBuilder() {
  if (!state.draftSuite) return;
  const s = state.draftSuite;
  const cfg = s.target_config || {};
  renderTargetSummary();

  document.getElementById('suite-name-input').value = s.suite_name || '';
  document.getElementById('suite-platform-select').value = s.platform || 'web';

  const isMobile = s.platform === 'android' || s.platform === 'ios';
  document.getElementById('mobile-config-panel').classList.toggle('hidden', !isMobile);
  document.getElementById('android-pkg-wrap').classList.toggle('hidden', s.platform !== 'android');
  document.getElementById('android-act-wrap').classList.toggle('hidden', s.platform !== 'android');
  document.getElementById('ios-bundle-wrap').classList.toggle('hidden', s.platform !== 'ios');

  if (isMobile) {
    document.getElementById('target-primary-input').value = cfg.appium_url || 'http://127.0.0.1:4723';
    document.getElementById('mobile-device-name').value = cfg.deviceName || '';
    document.getElementById('mobile-app-package').value = cfg.appPackage || '';
    document.getElementById('mobile-app-activity').value = cfg.appActivity || '';
    document.getElementById('mobile-bundle-id').value = cfg.bundleId || '';
    document.getElementById('mobile-binary-path').value = cfg.apk_path || cfg.app_path || cfg.ipa_path || '';
  } else {
    document.getElementById('target-primary-input').value = cfg.url || cfg.base_url || '';
  }

  const container = document.getElementById('test-cases-container');
  container.innerHTML = (s.tests || []).map((tc, tIdx) => renderTestCaseCard(tc, tIdx)).join('');
  applyDraftErrors();
  updateSuitePill();
  // Structural edits (add/move/remove) don't fire change events, so re-validate on every render.
  if (state.editorMode === 'visual') scheduleDraftValidation();
  // A suite was loaded while the Steps editor is showing: refresh its text (keeps it if equivalent).
  if (state.editorMode === 'text') syncDraftToText();
}

function renderTestCaseCard(tc, tIdx) {
  const defSev = tc.default_severity || '';
  const stepsHtml = (tc.steps || []).map((st, sIdx) => renderStepRow(tIdx, sIdx, st)).join('');
  return `
    <div data-test-idx="${tIdx}" class="rounded-xl border border-zinc-800 bg-zinc-900/50 overflow-hidden">
      <div class="test-errors hidden px-4 py-2 border-b border-red-900/60 bg-red-950/30 text-[11px] text-red-300 space-y-0.5"></div>
      <div class="px-4 py-2.5 bg-zinc-900 border-b border-zinc-800 flex flex-wrap items-center justify-between gap-2">
        <div class="flex items-center gap-2 flex-1 min-w-[260px]">
          <input type="text" value="${esc(tc.id)}" onchange="updateTestCaseField(${tIdx}, 'id', this.value)"
            class="w-24 px-2 py-1 rounded bg-zinc-950 border border-zinc-800 font-mono text-xs text-blue-300" />
          <input type="text" value="${esc(tc.name)}" onchange="updateTestCaseField(${tIdx}, 'name', this.value)"
            class="flex-1 px-2.5 py-1 rounded bg-zinc-950 border border-zinc-800 text-xs font-medium text-zinc-100" />
        </div>
        <div class="flex items-center gap-2">
          <span class="text-[11px] text-zinc-400">Default Severity:</span>
          <select onchange="updateTestCaseField(${tIdx}, 'default_severity', this.value || null)"
            class="px-2 py-1 rounded bg-zinc-950 border border-zinc-800 text-xs text-zinc-200">
            <option value="" ${defSev === '' ? 'selected' : ''}>Auto (Rule-based)</option>
            <option value="minor" ${defSev === 'minor' ? 'selected' : ''}>Minor</option>
            <option value="mid" ${defSev === 'mid' ? 'selected' : ''}>Mid</option>
            <option value="major" ${defSev === 'major' ? 'selected' : ''}>Major</option>
          </select>
          <button onclick="addStep(${tIdx})" class="px-2.5 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs text-zinc-200">+ Step</button>
          <button onclick="removeTestCase(${tIdx})" class="px-2 py-1 rounded text-xs text-red-400 hover:bg-red-950/40">Remove</button>
        </div>
      </div>
      <div class="p-3 space-y-2">
        ${stepsHtml || '<div class="text-xs text-zinc-500">No steps yet.</div>'}
      </div>
    </div>
  `;
}

const SEVERITY_BADGE_CLASS = {
  major: 'bg-red-950/80 text-red-300 border-red-700',
  mid: 'bg-amber-950/80 text-amber-300 border-amber-700',
  minor: 'bg-blue-950/80 text-blue-300 border-blue-700',
  auto: 'bg-zinc-900 text-zinc-500 border-zinc-800',
};

const INPUT_CLS = 'px-2 py-1 rounded bg-zinc-900 border border-zinc-800 font-mono text-[11px] text-zinc-100 focus:outline-none focus:border-blue-500';

const stepKey = (tIdx, sIdx) => `${tIdx}-${sIdx}`;

function valuePlaceholder(kind, platform) {
  if (kind === 'url') {
    if (platform === 'android' || platform === 'ios') return 'App id to activate (optional)';
    return platform === 'mock' ? 'mock://app/page' : 'URL or /path';
  }
  return kind === 'ms' ? 'or duration (ms)' : 'Text to type';
}

const EXPECTED_PLACEHOLDER = { text: 'Expected text', url: 'Expected URL part', status: 'Status, e.g. 200' };

// One text/number input bound to a step key. Empty input stores null (key omitted on save).
function stepInput(tIdx, sIdx, key, value, placeholder, widthCls, type = 'text') {
  const parse = type === 'number' ? "this.value === '' ? null : Number(this.value)" : "this.value === '' ? null : this.value";
  return `<input type="${type}" value="${esc(value ?? '')}" placeholder="${esc(placeholder)}" aria-label="${esc(placeholder)}"
    onchange="updateStep(${tIdx}, ${sIdx}, '${key}', ${parse})" class="${widthCls} ${INPUT_CLS}" />`;
}

function renderStepFields(tIdx, sIdx, st, spec, platform) {
  const parts = [];
  if (spec.locator) {
    const byOpts = LOCATORS.map(b => `<option value="${b}" ${st.by === b ? 'selected' : ''}>${b}</option>`).join('');
    parts.push(`<select aria-label="Locator strategy" onchange="updateStep(${tIdx}, ${sIdx}, 'by', this.value)"
      class="w-40 ${INPUT_CLS} text-zinc-200">${byOpts}</select>`);
    const target = st.by === 'text' ? 'Visible text or label' : 'Selector';
    const ph = spec.locator === 'required' ? target : `Wait for: ${target.toLowerCase()} (optional)`;
    parts.push(stepInput(tIdx, sIdx, 'selector', st.selector, ph, 'flex-1 min-w-[160px]'));
  }
  if (spec.value) {
    const isMs = spec.value === 'ms';
    parts.push(stepInput(tIdx, sIdx, 'value', st.value, valuePlaceholder(spec.value, platform),
      isMs ? 'w-36' : 'flex-1 min-w-[160px]', isMs ? 'number' : 'text'));
  }
  if (spec.expected) {
    const isStatus = spec.expected === 'status';
    parts.push(stepInput(tIdx, sIdx, 'expected', st.expected, EXPECTED_PLACEHOLDER[spec.expected],
      isStatus ? 'w-36' : 'flex-1 min-w-[160px]', isStatus ? 'number' : 'text'));
  }
  return parts.join('') || '<span class="text-[11px] text-zinc-600">No inputs needed</span>';
}

// Compact inline badges for settings that live in the ⚙ Options panel.
function renderStepBadges(st) {
  const sev = st.severity || 'auto';
  const badges = [`<span class="px-1.5 py-0.5 rounded border text-[10px] font-mono uppercase ${SEVERITY_BADGE_CLASS[sev]}"
    title="Severity if this step fails${sev === 'auto' ? ' (rule-based)' : ''}">${sev}</span>`];
  if (st.stop_on_fail) badges.push('<span class="px-1.5 py-0.5 rounded border border-red-900 text-[10px] font-mono text-red-300" title="Stops the test if this step fails">STOP</span>');
  if (st.retries > 0) badges.push(`<span class="px-1.5 py-0.5 rounded border border-zinc-700 text-[10px] font-mono text-zinc-300" title="Retries">↻${st.retries}</span>`);
  if ((st.timeout_ms ?? DEFAULT_TIMEOUT_MS) !== DEFAULT_TIMEOUT_MS) badges.push(`<span class="px-1.5 py-0.5 rounded border border-zinc-700 text-[10px] font-mono text-zinc-300" title="Timeout">${st.timeout_ms}ms</span>`);
  return badges.join('');
}

function renderStepOptions(tIdx, sIdx, st) {
  const sev = st.severity || '';
  const sevOpts = [['', 'Auto (rule-based)'], ['minor', 'Minor'], ['mid', 'Mid'], ['major', 'Major']]
    .map(([v, label]) => `<option value="${v}" ${sev === v ? 'selected' : ''}>${label}</option>`).join('');
  const label = 'flex items-center gap-2 text-[11px] text-zinc-400';
  return `
    <div class="flex flex-wrap items-center gap-4 px-3 py-2 border-t border-zinc-800/80 bg-zinc-900/40">
      <label class="${label}">Timeout (ms)
        <input type="number" min="100" max="120000" value="${st.timeout_ms ?? DEFAULT_TIMEOUT_MS}"
          onchange="updateStepOption(${tIdx}, ${sIdx}, 'timeout_ms', Number(this.value) || ${DEFAULT_TIMEOUT_MS})" class="w-24 ${INPUT_CLS}" />
      </label>
      <label class="${label}">Retries
        <input type="number" min="0" max="5" value="${st.retries ?? 0}"
          onchange="updateStepOption(${tIdx}, ${sIdx}, 'retries', Math.min(5, Math.max(0, Number(this.value) || 0)))" class="w-16 ${INPUT_CLS}" />
      </label>
      <label class="${label}">Severity on failure
        <select onchange="updateStepOption(${tIdx}, ${sIdx}, 'severity', this.value || null)" class="${INPUT_CLS}">${sevOpts}</select>
      </label>
      <label class="${label} cursor-pointer">
        <input type="checkbox" ${st.stop_on_fail ? 'checked' : ''} onchange="updateStepOption(${tIdx}, ${sIdx}, 'stop_on_fail', this.checked)" class="accent-red-500" />
        Stop test if this step fails
      </label>
    </div>`;
}

function renderStepRow(tIdx, sIdx, st) {
  const platform = state.draftSuite.platform;
  const spec = ACTION_SPECS[st.action] || {};
  const supported = isActionSupported(platform, st.action);
  // Unsupported actions are hidden, except the step's current one so it can still be seen and changed.
  const actionOpts = ACTIONS
    .filter(a => isActionSupported(platform, a) || a === st.action)
    .map(a => `<option value="${a}" ${st.action === a ? 'selected' : ''}>${esc(ACTION_SPECS[a].label)}${isActionSupported(platform, a) ? '' : ' (unsupported)'}</option>`)
    .join('');
  const optionsOpen = state.openStepOptions.has(stepKey(tIdx, sIdx));
  const iconBtn = 'px-1.5 text-zinc-400 hover:text-zinc-100';

  return `
    <div data-step-key="${stepKey(tIdx, sIdx)}" class="rounded-lg bg-zinc-950/70 border ${supported ? 'border-zinc-800/80' : 'border-red-800'} text-xs">
      <div class="flex flex-wrap items-center gap-2 p-2">
        <span class="font-mono text-[11px] text-zinc-500 w-6">#${sIdx + 1}</span>
        <select aria-label="Action" onchange="changeStepAction(${tIdx}, ${sIdx}, this.value)"
          class="w-36 ${INPUT_CLS} text-xs font-sans">${actionOpts}</select>
        <div class="flex-1 min-w-[240px] flex flex-wrap items-center gap-2">
          ${renderStepFields(tIdx, sIdx, st, spec, platform)}
        </div>
        <div class="flex items-center gap-1 ml-auto">
          ${renderStepBadges(st)}
          <button type="button" onclick="toggleStepOptions(${tIdx}, ${sIdx})" title="Step options" aria-expanded="${optionsOpen}"
            class="ml-1 px-1.5 py-0.5 rounded border ${optionsOpen ? 'border-blue-600 text-blue-300' : 'border-zinc-800 text-zinc-400 hover:text-zinc-100'}">⚙</button>
          <button type="button" onclick="moveStep(${tIdx}, ${sIdx}, -1)" title="Move up" class="${iconBtn}">&uarr;</button>
          <button type="button" onclick="moveStep(${tIdx}, ${sIdx}, 1)" title="Move down" class="${iconBtn}">&darr;</button>
          <button type="button" onclick="removeStep(${tIdx}, ${sIdx})" title="Delete step" class="px-1.5 text-red-400 hover:text-red-300">&times;</button>
        </div>
      </div>
      ${supported ? '' : `<div class="px-3 pb-2 text-[11px] text-red-400">"${esc(spec.label || st.action)}" is not supported on ${esc(platform)}. Pick another action.</div>`}
      <div class="step-errors hidden px-3 pb-2 text-[11px] text-red-400 space-y-0.5"></div>
      ${optionsOpen ? renderStepOptions(tIdx, sIdx, st) : ''}
    </div>
  `;
}

function syncVisualMeta() {
  if (!state.draftSuite) return;
  state.draftSuite.suite_name = document.getElementById('suite-name-input').value;
  renderTargetSummary();
}

function onPlatformChange() {
  if (!state.draftSuite) return;
  state.draftSuite.platform = document.getElementById('suite-platform-select').value;
  renderVisualBuilder();
}

function syncTargetConfigInputs() {
  if (!state.draftSuite) return;
  const p = state.draftSuite.platform;
  const cfg = state.draftSuite.target_config || {};
  const primary = document.getElementById('target-primary-input').value.trim();

  if (p === 'web' || p === 'mock') {
    cfg.url = primary;
  } else {
    cfg.appium_url = primary || 'http://127.0.0.1:4723';
    cfg.deviceName = document.getElementById('mobile-device-name').value.trim() || undefined;
    if (p === 'android') {
      cfg.appPackage = document.getElementById('mobile-app-package').value.trim() || undefined;
      cfg.appActivity = document.getElementById('mobile-app-activity').value.trim() || undefined;
      cfg.apk_path = document.getElementById('mobile-binary-path').value.trim() || undefined;
    } else if (p === 'ios') {
      cfg.bundleId = document.getElementById('mobile-bundle-id').value.trim() || undefined;
      cfg.app_path = document.getElementById('mobile-binary-path').value.trim() || undefined;
    }
  }
  Object.keys(cfg).forEach(k => cfg[k] === undefined && delete cfg[k]);
  state.draftSuite.target_config = cfg;
  renderTargetSummary();
  updateSuitePill(); // also called programmatically (file upload), where no input event fires
}

function updateTestCaseField(tIdx, key, val) {
  state.draftSuite.tests[tIdx][key] = val;
}

// Next unused TC-### id; avoids duplicates after deletions (duplicate IDs overwrite screenshots).
function nextTestCaseId() {
  const used = new Set(state.draftSuite.tests.map(t => t.id));
  let n = state.draftSuite.tests.length + 1;
  while (used.has(`TC-${String(n).padStart(3, '0')}`)) n++;
  return `TC-${String(n).padStart(3, '0')}`;
}

function addTestCase() {
  const num = state.draftSuite.tests.length + 1;
  state.draftSuite.tests.push({
    id: nextTestCaseId(),
    name: `Test Case ${num}`,
    steps: [{ action: 'open', timeout_ms: 5000, retries: 0, stop_on_fail: false }],
  });
  renderVisualBuilder();
}

function removeTestCase(tIdx) {
  if (state.draftSuite.tests.length <= 1) {
    showToast('A suite must contain at least one test case.');
    return;
  }
  state.draftSuite.tests.splice(tIdx, 1);
  state.openStepOptions.clear();
  renderVisualBuilder();
}

function addStep(tIdx) {
  state.draftSuite.tests[tIdx].steps.push({
    action: 'click',
    by: defaultLocator(state.draftSuite.platform),
    selector: '',
    timeout_ms: 5000,
    retries: 0,
    stop_on_fail: false,
  });
  renderVisualBuilder();
}

function removeStep(tIdx, sIdx) {
  if (state.draftSuite.tests[tIdx].steps.length <= 1) {
    showToast('A test case must contain at least one step.');
    return;
  }
  state.draftSuite.tests[tIdx].steps.splice(sIdx, 1);
  state.openStepOptions.clear(); // keys are index-based; they'd point at the wrong steps
  renderVisualBuilder();
}

function moveStep(tIdx, sIdx, delta) {
  const steps = state.draftSuite.tests[tIdx].steps;
  const target = sIdx + delta;
  if (target < 0 || target >= steps.length) return;
  [steps[sIdx], steps[target]] = [steps[target], steps[sIdx]];
  state.openStepOptions.clear(); // keys are index-based; they'd point at the wrong steps
  renderVisualBuilder();
}

function updateStep(tIdx, sIdx, key, val) {
  state.draftSuite.tests[tIdx].steps[sIdx][key] = val;
}

// Option changes re-render so the inline badges stay in sync.
function updateStepOption(tIdx, sIdx, key, val) {
  updateStep(tIdx, sIdx, key, val);
  renderVisualBuilder();
}

function toggleStepOptions(tIdx, sIdx) {
  const key = stepKey(tIdx, sIdx);
  if (!state.openStepOptions.delete(key)) state.openStepOptions.add(key);
  renderVisualBuilder();
}

// Change a step's action and drop inputs the new action doesn't use, so nothing hidden gets saved.
function changeStepAction(tIdx, sIdx, action) {
  const step = state.draftSuite.tests[tIdx].steps[sIdx];
  const prev = ACTION_SPECS[step.action] || {};
  const next = ACTION_SPECS[action];
  step.action = action;
  if (!next.locator) {
    delete step.by;
    delete step.selector;
  } else if (!step.by) {
    step.by = defaultLocator(state.draftSuite.platform);
  }
  if (prev.value !== next.value) delete step.value;
  if (prev.expected !== next.expected) delete step.expected;
  renderVisualBuilder();
}

async function syncVisualToRaw() {
  if (!state.draftSuite) return;
  try {
    const res = await api('/api/suites/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ payload: state.draftSuite }),
    });
    document.getElementById('raw-editor-textarea').value = res.yaml;
    setValidationBadge(true, 'Valid schema');
  } catch (err) {
    document.getElementById('raw-editor-textarea').value = JSON.stringify(state.draftSuite, null, 2);
    setValidationBadge(false, err.message);
  }
}

function scheduleLiveValidation() {
  clearTimeout(state.validateTimer);
  state.validateTimer = setTimeout(() => validateRawEditor(false), 350);
}

function setValidationBadge(valid, msg) {
  const badge = document.getElementById('schema-validation-badge');
  const errBox = document.getElementById('raw-validation-errors');
  if (valid) {
    badge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-emerald-950/70 text-emerald-300 border border-emerald-800';
    badge.textContent = msg || 'Valid YAML/JSON';
    errBox.classList.add('hidden');
    errBox.innerHTML = '';
  } else {
    badge.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-red-950/70 text-red-300 border border-red-800';
    badge.textContent = 'Schema Invalid';
    errBox.classList.remove('hidden');
    errBox.textContent = msg;
  }
}

async function validateRawEditor(syncToVisual) {
  const content = document.getElementById('raw-editor-textarea').value;
  try {
    const res = await api('/api/suites/validate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    });
    setValidationBadge(true, `Valid ${res.format.toUpperCase()}`);
    state.draftSuite = res.suite;
    updateSuitePill();
    if (syncToVisual) {
      setEditorMode('visual');
    }
    return true;
  } catch (err) {
    const details = err.payload?.errors?.map(e => `${e.field}: ${e.message}`).join('\n') || err.message;
    setValidationBadge(false, details);
    return false;
  }
}

// Returns true when the draft was persisted, false otherwise (the error has already been shown).
async function saveCurrentSuite() {
  if (state.editorMode === 'text' && !(await applyTextEditor())) {
    const n = textState.errors.length;
    showToast(`Fix ${n} line${n === 1 ? '' : 's'} marked in red before saving.`, 'error');
    return false;
  }
  const hadChanges = isDraftDirty(); // Run saves too; only announce saves that changed something
  if (state.editorMode === 'raw') {
    const ok = await validateRawEditor(false);
    if (!ok) {
      showToast('Fix the YAML/JSON validation errors before saving.', 'error');
      return false;
    }
  } else if (!(await validateDraft())) {
    const n = errorCount();
    if (n) {
      if (state.draftErrors.suite.length) {
        state.targetDrawerOpen = true;
        renderTargetSummary();
      }
      showToast(`Fix ${n} error${n === 1 ? '' : 's'} (marked in red) before saving.`, 'error');
    }
    return false;
  }
  try {
    let saved;
    if (state.activeSuiteId) {
      saved = await api(`/api/suites/${state.activeSuiteId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(state.draftSuite),
      });
    } else {
      saved = await api('/api/suites', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(state.draftSuite),
      });
    }
    await loadSuites(saved.id);
    if (hadChanges) showToast(`Saved "${saved.suite_name}"`, 'success');
    return true;
  } catch (err) {
    showToast(`Save failed: ${err.message}`, 'error');
    return false;
  }
}

async function deleteCurrentSuite() {
  if (!state.activeSuiteId) return;
  const name = state.draftSuite.suite_name;
  const ok = await confirmDialog(`Delete suite "${name}"? Its past runs stay in Run & Results.`, 'Delete suite');
  if (!ok) return;
  try {
    await api(`/api/suites/${state.activeSuiteId}`, { method: 'DELETE' });
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, 'error');
    return;
  }
  state.activeSuiteId = null;
  state.savedSnapshot = null;
  state.draftSuite = null; // nothing left to protect; don't prompt about the deleted suite
  await loadSuites();
  showToast(`Deleted "${name}"`, 'success');
}
