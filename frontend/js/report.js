// Error & results report, screenshot modal, exports.

// ---------------------------------------------------------------------------
// Error & Results Report (Major / Mid / Minor)
// ---------------------------------------------------------------------------

async function loadRunsList(selectRunId = null) {
  state.runs = await api('/api/runs');
  const sel = document.getElementById('run-selector');
  updateDemoBanner();
  if (!state.runs.length) {
    sel.innerHTML = '<option value="">No runs yet</option>';
    return;
  }
  sel.innerHTML = state.runs.map(r => {
    // Suite name last: long names are what gets truncated in the narrow select.
    const parts = [
      `#${r.id}`,
      timeAgo(parseServerTime(r.started_at)),
      esc(r.status),
      `${r.passed_tests}/${r.total_tests} passed`,
      formatDuration(r.duration_ms),
      `[${esc(r.platform.toUpperCase())}] ${esc(r.suite_name)}`,
    ];
    return `<option value="${r.id}">${parts.join(' · ')}</option>`;
  }).join('');
  const target = selectRunId || state.activeRunId || state.runs[0].id;
  sel.value = String(target);
  await loadRunReport(target);
}

const KPI_IDS = ['kpi-total', 'kpi-passed', 'kpi-major', 'kpi-mid', 'kpi-minor'];

const RUN_STATUS_PILL = {
  passed: 'bg-emerald-950/70 text-emerald-300 border border-emerald-800',
  failed: 'bg-red-950/70 text-red-300 border border-red-800',
  pending: 'bg-zinc-800 text-zinc-300 border border-zinc-700',
};

// Blank out the shown results: while a new run is in progress (defaults), or when no runs are left.
function resetReportView({ statusText = 'RUNNING', kpiText = '–' } = {}) {
  state.activeRunData = null;
  KPI_IDS.forEach(id => { document.getElementById(id).textContent = kpiText; });
  const pill = document.getElementById('run-status-pill');
  pill.textContent = statusText;
  pill.className = `px-2.5 py-0.5 rounded-full text-[11px] font-mono ${RUN_STATUS_PILL.pending}`;
  document.getElementById('rerun-btn').disabled = true;
  document.getElementById('delete-run-btn').disabled = true;
  renderReportErrors();
}

async function deleteSelectedRun() {
  const run = state.activeRunData;
  if (!run) return;
  const ok = await confirmDialog(`Delete run #${run.id} (${run.suite_name}) and its screenshots? This cannot be undone.`, 'Delete run');
  if (!ok) return;
  try {
    await api(`/api/runs/${run.id}`, { method: 'DELETE' });
  } catch (err) {
    showToast(`Delete failed: ${err.message}`, 'error');
    return;
  }
  state.activeRunId = null;
  state.activeRunData = null;
  showToast(`Deleted run #${run.id}`, 'success');
  await loadRunsList();
  if (!state.runs.length) resetReportView({ statusText: '-', kpiText: '0' });
}

async function loadRunReport(runId) {
  if (!runId) return;
  state.activeRunId = Number(runId);
  const data = await api(`/api/runs/${runId}`);
  state.activeRunData = data;

  document.getElementById('kpi-total').textContent = String(data.total_tests);
  document.getElementById('kpi-passed').textContent = String(data.passed_tests);
  document.getElementById('kpi-major').textContent = String(data.major_count);
  document.getElementById('kpi-mid').textContent = String(data.mid_count);
  document.getElementById('kpi-minor').textContent = String(data.minor_count);

  const pill = document.getElementById('run-status-pill');
  pill.textContent = `${data.status.toUpperCase()} • ${formatDuration(data.duration_ms)}`;
  pill.className = `px-2.5 py-0.5 rounded-full text-[11px] font-mono ${RUN_STATUS_PILL[data.status] || RUN_STATUS_PILL.pending}`;

  const rerunBtn = document.getElementById('rerun-btn');
  const suiteExists = state.suites.some(s => s.id === data.suite_id);
  rerunBtn.disabled = !suiteExists || document.getElementById('run-suite-btn').disabled;
  rerunBtn.title = suiteExists ? `Run "${data.suite_name}" again` : 'The suite for this run was deleted';
  const runActive = data.status === 'queued' || data.status === 'running';
  document.getElementById('delete-run-btn').disabled = runActive;

  renderReportErrors();
}

// Re-runs the suite of the run currently shown (its saved version).
async function rerunSelectedRun() {
  const suiteId = state.activeRunData?.suite_id;
  if (!state.suites.some(s => s.id === suiteId)) return;
  if (suiteId !== state.activeSuiteId) {
    if (!(await confirmDiscardChanges())) return;
    selectSuite(suiteId);
  }
  await runActiveSuite();
}

// ---------------------------------------------------------------------------
// First-run experience: one click to a full report using the Mock suite
// ---------------------------------------------------------------------------

const DEMO_DISMISSED_KEY = 'qaStudio.demoBannerDismissed';

const findMockSuite = () => state.suites.find(s => s.platform === 'mock');

function updateDemoBanner() {
  const show = state.runs.length === 0 && !!findMockSuite() && localStorage.getItem(DEMO_DISMISSED_KEY) !== '1';
  document.getElementById('demo-banner').classList.toggle('hidden', !show);
}

function dismissDemoBanner() {
  localStorage.setItem(DEMO_DISMISSED_KEY, '1');
  updateDemoBanner();
}

async function runMockDemo() {
  const mock = findMockSuite();
  if (!mock) {
    showToast('No Mock suite found. Create one from "+ New Test Suite" → Mock template.', 'error');
    return;
  }
  if (mock.id !== state.activeSuiteId) {
    if (!(await confirmDiscardChanges())) return;
    selectSuite(mock.id);
  }
  await runActiveSuite();
}

function setSeverityFilter(sev) {
  state.severityFilter = sev;
  document.querySelectorAll('.sev-filter-btn').forEach(btn => {
    const active = btn.dataset.sev === sev;
    btn.classList.toggle('ring-1', active);
    btn.classList.toggle('ring-zinc-400', active);
    btn.classList.toggle('bg-zinc-800', active);
  });
  renderReportErrors();
}

function renderReportErrors() {
  const container = document.getElementById('grouped-errors-container');
  const data = state.activeRunData;
  renderTestTree(data);
  if (!data) {
    container.innerHTML = state.runs.length || !findMockSuite()
      ? '<div class="text-xs text-zinc-500">No run loaded.</div>'
      : `<div class="rounded-xl border border-zinc-800 bg-zinc-900/40 p-6 text-center space-y-3">
           <div class="text-sm text-zinc-200">No runs yet</div>
           <div class="text-xs text-zinc-500">Run any suite with the green button, or try the Mock demo: it needs no device and shows every severity.</div>
           <button onclick="runMockDemo()" class="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold">&#9654; Run the Mock demo</button>
         </div>`;
    return;
  }

  const query = (document.getElementById('error-search-input').value || '').toLowerCase().trim();
  const sections = [
    { key: 'major', title: 'Major Errors', accent: 'red', border: 'border-red-900/70', badge: 'bg-red-600', items: data.grouped_errors.major },
    { key: 'mid', title: 'Mid Errors', accent: 'amber', border: 'border-amber-900/70', badge: 'bg-amber-600', items: data.grouped_errors.mid },
    { key: 'minor', title: 'Minor Errors', accent: 'blue', border: 'border-blue-900/70', badge: 'bg-blue-600', items: data.grouped_errors.minor },
  ];

  const visibleSections = sections.filter(s => state.severityFilter === 'all' || state.severityFilter === s.key);
  container.innerHTML = visibleSections.map(sec => {
    const filtered = sec.items.filter(item => {
      if (!query) return true;
      return `${item.test_id} ${item.test_name} ${item.action} ${item.error_message}`.toLowerCase().includes(query);
    });

    const rowsHtml = filtered.length
      ? `<div class="overflow-x-auto">
          <table class="w-full text-left text-xs">
            <thead class="text-[11px] uppercase text-zinc-400 border-b border-zinc-800">
              <tr>
                <th class="py-2 px-3">Test ID</th>
                <th class="py-2 px-3">Step</th>
                <th class="py-2 px-3">Action</th>
                <th class="py-2 px-3">Expected vs. Actual / Error</th>
                <th class="py-2 px-3">Failure Screenshot</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-zinc-800/80">
              ${filtered.map(err => `
                <tr class="hover:bg-zinc-900/60">
                  <td class="py-2.5 px-3 align-top font-mono text-zinc-200 whitespace-nowrap">
                    <div>${esc(err.test_id)}</div>
                    <div class="text-[11px] font-sans text-zinc-500">${esc(err.test_name)}</div>
                  </td>
                  <td class="py-2.5 px-3 align-top font-mono text-zinc-300">#${err.step_index}</td>
                  <td class="py-2.5 px-3 align-top font-mono text-zinc-200">${esc(err.action)}</td>
                  <td class="py-2.5 px-3 align-top space-y-1">
                    <div><span class="text-zinc-500">Expected:</span> <span class="font-mono text-zinc-200">${esc(err.expected || '-')}</span></div>
                    <div><span class="text-zinc-500">Actual:</span> <span class="font-mono text-zinc-200">${esc(err.actual || '-')}</span></div>
                    <div class="text-red-300 font-mono text-[11px] break-all">${esc(err.error_message)}</div>
                  </td>
                  <td class="py-2.5 px-3 align-top">
                    ${err.screenshot_url
                      ? `<button type="button" data-shot-url="${esc(err.screenshot_url)}" data-shot-title="${esc(`${err.test_id} — Step #${err.step_index}`)}" class="group relative block">
                           <img src="${esc(err.screenshot_url)}" alt="Failure thumbnail" class="w-32 h-20 object-cover rounded border border-zinc-700 group-hover:border-blue-400 transition" />
                         </button>`
                      : '<span class="text-zinc-600 font-mono text-[11px]">None</span>'}
                  </td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>`
      : `<div class="px-4 py-3 text-xs text-zinc-500">No ${sec.title.toLowerCase()} matching current filter.</div>`;

    return `
      <details ${filtered.length ? 'open' : ''} class="rounded-xl border ${sec.border} bg-zinc-900/40 overflow-hidden">
        <summary class="px-4 py-3 bg-zinc-900/80 flex items-center justify-between cursor-pointer select-none">
          <div class="flex items-center gap-2.5">
            <span class="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider text-white ${sec.badge}">${esc(sec.key)}</span>
            <span class="text-sm font-semibold text-zinc-100">${esc(sec.title)}</span>
          </div>
          <span class="text-xs font-mono text-zinc-400">${filtered.length} error(s)</span>
        </summary>
        ${rowsHtml}
      </details>
    `;
  }).join('');
}

const STEP_STATUS_BADGE = {
  passed: 'bg-emerald-950 text-emerald-400 border-emerald-800/70',
  failed: 'bg-red-950 text-red-300 border-red-800',
  skipped: 'bg-zinc-900 text-zinc-500 border-zinc-800',
};

// Every test with its step outcomes; failed tests start expanded.
function renderTestTree(data) {
  const container = document.getElementById('test-tree-container');
  if (!data) {
    container.innerHTML = '';
    return;
  }
  const byTest = new Map();
  for (const step of data.step_results) {
    if (!byTest.has(step.test_id)) byTest.set(step.test_id, { name: step.test_name, steps: [] });
    byTest.get(step.test_id).steps.push(step);
  }
  if (!byTest.size) {
    container.innerHTML = '<div class="text-xs text-zinc-500">No step results: the run stopped before any test started (see Major errors above).</div>';
    return;
  }

  container.innerHTML = [...byTest.entries()].map(([testId, test]) => {
    const failed = test.steps.some(s => s.status === 'failed');
    const passedCount = test.steps.filter(s => s.status === 'passed').length;
    const totalMs = test.steps.reduce((sum, s) => sum + (s.duration_ms || 0), 0);
    const rows = test.steps.map(s => `
      <tr class="${s.status === 'skipped' ? 'text-zinc-600' : 'text-zinc-300'}">
        <td class="py-1.5 px-3 w-10">#${s.step_index}</td>
        <td class="py-1.5 px-3 w-20"><span class="px-1.5 py-0.5 rounded border text-[10px] uppercase ${STEP_STATUS_BADGE[s.status] || STEP_STATUS_BADGE.skipped}">${esc(s.status)}</span></td>
        <td class="py-1.5 px-3">${esc(ACTION_SPECS[s.action]?.label || s.action)}</td>
        <td class="py-1.5 px-3 text-zinc-500 break-all">${esc(s.selector || '')}</td>
        <td class="py-1.5 px-3 text-red-300 break-all">${esc(s.status === 'failed' ? s.error_message || '' : '')}</td>
        <td class="py-1.5 px-3 text-right text-zinc-500 whitespace-nowrap">${formatDuration(s.duration_ms)}</td>
      </tr>`).join('');
    return `
      <details ${failed ? 'open' : ''} class="rounded-lg border ${failed ? 'border-red-900/60' : 'border-zinc-800'} bg-zinc-900/40 overflow-hidden">
        <summary class="px-3 py-2 flex items-center justify-between gap-3 cursor-pointer select-none text-xs">
          <span class="flex items-center gap-2 min-w-0">
            <span class="${failed ? 'text-red-400' : 'text-emerald-400'}">${failed ? '✗' : '✓'}</span>
            <span class="font-mono text-zinc-400">${esc(testId)}</span>
            <span class="text-zinc-100 truncate">${esc(test.name)}</span>
          </span>
          <span class="font-mono text-zinc-500 whitespace-nowrap">${passedCount}/${test.steps.length} steps · ${formatDuration(totalMs)}</span>
        </summary>
        <table class="w-full text-left text-[11px] font-mono border-t border-zinc-800"><tbody class="divide-y divide-zinc-800/60">${rows}</tbody></table>
      </details>`;
  }).join('');
}

// Delegated listener: user-controlled values (test IDs, URLs) are read from data-* attributes
// instead of being interpolated into inline onclick JavaScript, which allowed script injection.
function setupScreenshotClicks() {
  document.getElementById('grouped-errors-container').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-shot-url]');
    if (btn) openScreenshotModal(btn.dataset.shotUrl, btn.dataset.shotTitle);
  });
}

function openScreenshotModal(url, title) {
  document.getElementById('screenshot-modal-title').textContent = title;
  document.getElementById('screenshot-modal-img').src = url;
  openModal('screenshot-modal');
}

function closeScreenshotModal() {
  closeModal('screenshot-modal');
}

function exportReport(format) {
  if (!state.activeRunId) {
    showToast('Select or execute a run first.');
    return;
  }
  window.location.href = `/api/runs/${state.activeRunId}/export/${format}`;
}
