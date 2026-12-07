// Suite execution, WebSocket live console and disconnect fallback.

// ---------------------------------------------------------------------------
// Execution & WebSocket Live Console
// ---------------------------------------------------------------------------

async function runActiveSuite() {
  const btn = document.getElementById('run-suite-btn');
  const lbl = document.getElementById('run-suite-label');
  if (btn.disabled) return;
  btn.disabled = true;
  lbl.textContent = 'Saving...';

  // The backend runs the stored suite, so persist the on-screen draft first;
  // otherwise unsaved edits are silently ignored by the run.
  const saved = await saveCurrentSuite();
  if (!saved || !state.activeSuiteId) {
    setRunButtonIdle();
    return;
  }

  if (!(await appiumReadyForRun())) {
    setRunButtonIdle();
    return;
  }

  const headless = document.getElementById('headless-toggle').checked;
  lbl.textContent = 'Running...';
  clearConsole();
  resetReportView();
  switchTab('run');
  document.getElementById('console-panel').open = true;

  try {
    const res = await api(`/api/suites/${state.activeSuiteId}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ headless }),
    });
    state.activeRunId = res.run_id;
    state.liveRunId = res.run_id;
    connectRunWebSocket(res.run_id);
  } catch (err) {
    appendConsoleLine({ type: 'error', message: `Failed to start run: ${err.message}` });
    setRunButtonIdle();
  }
}

// Mobile runs need a running Appium server: say so up front instead of failing every test.
// If the check itself errors, let the run go ahead and report the real failure.
async function appiumReadyForRun() {
  const suite = state.draftSuite;
  if (!['android', 'ios'].includes(suite?.platform)) return true;
  const url = suite.target_config?.appium_url || 'http://127.0.0.1:4723';
  try {
    const res = await api(`/api/devices/appium?url=${encodeURIComponent(url)}`);
    if (res.reachable) return true;
    showToast(`Appium is not running at ${url}. Start it with "appium" in a terminal, then run again.`, 'error');
    return false;
  } catch {
    return true;
  }
}

function setRunButtonIdle() {
  document.getElementById('run-suite-btn').disabled = false;
  document.getElementById('run-suite-label').textContent = 'Run Suite';
}

function clearConsole() {
  document.getElementById('console-output').innerHTML = '';
}

function connectRunWebSocket(runId) {
  if (state.ws) {
    try { state.ws.close(); } catch {}
  }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${proto}//${location.host}/ws/runs/${runId}`);
  state.ws = ws;
  const pill = document.getElementById('ws-status-pill');
  pill.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-blue-950/70 text-blue-300 border border-blue-800';
  pill.textContent = `Connected (Run #${runId})`;

  let finished = false;
  const progress = { total: 0, current: 0 };

  ws.onmessage = async (evt) => {
    const msg = JSON.parse(evt.data);
    appendConsoleLine(msg);
    if (msg.type === 'run_started') {
      progress.total = msg.total_tests || 0;
    } else if (msg.type === 'test_started') {
      progress.current += 1;
      const text = `Running test ${progress.current}/${progress.total || '?'}`;
      pill.textContent = text;
      document.getElementById('run-suite-label').textContent = `${text}...`;
    }
    if (msg.type === 'run_finished') {
      finished = true;
      await onRunFinished(runId);
    }
  };

  ws.onerror = () => {
    pill.textContent = 'WebSocket error';
  };

  // Without this, a dropped socket (network blip, `uvicorn --reload` restart) left the
  // Run button disabled forever. Fall back to polling the run's stored status.
  ws.onclose = () => {
    if (finished || state.ws !== ws) return;
    pill.textContent = `Disconnected (Run #${runId}) — checking status...`;
    appendConsoleLine({ type: 'error', message: 'Live log connection lost. Waiting for the run result...' });
    pollRunUntilDone(runId);
  };
}

const RUN_POLL_INTERVAL_MS = 2000;
const RUN_POLL_MAX_ATTEMPTS = 900; // ~30 minutes

async function pollRunUntilDone(runId) {
  for (let attempt = 0; attempt < RUN_POLL_MAX_ATTEMPTS; attempt++) {
    if (state.liveRunId !== runId) return; // a newer run took over
    try {
      const run = await api(`/api/runs/${runId}`);
      if (run.status !== 'queued' && run.status !== 'running') {
        appendConsoleLine({ type: 'run_finished', message: `Run #${runId} ended with status: ${run.status}` });
        await onRunFinished(runId);
        return;
      }
    } catch (err) {
      if (err.message.includes('not found')) break;
      // Server may be restarting; keep polling.
    }
    await new Promise(resolve => setTimeout(resolve, RUN_POLL_INTERVAL_MS));
  }
  document.getElementById('ws-status-pill').textContent = `Run #${runId} status unknown`;
  setRunButtonIdle();
}

async function onRunFinished(runId) {
  const pill = document.getElementById('ws-status-pill');
  pill.className = 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-zinc-800 text-zinc-300';
  pill.textContent = `Finished (Run #${runId})`;
  setRunButtonIdle();
  // Collapse the log so the KPIs and grouped errors are what the user sees next.
  document.getElementById('console-panel').open = false;
  try {
    await loadRunsList(runId); // also loads the run's report
  } catch (err) {
    appendConsoleLine({ type: 'error', message: `Could not load run report: ${err.message}` });
  }
}

const MAX_CONSOLE_LINES = 2000;
const AUTOSCROLL_SLACK_PX = 40;

function setConsoleFailuresOnly(on) {
  document.getElementById('console-output').classList.toggle('failures-only', on);
}

function appendConsoleLine(evt) {
  const out = document.getElementById('console-output');
  // Follow new lines only if the user hasn't scrolled up to read earlier output.
  const atBottom = out.scrollHeight - out.scrollTop - out.clientHeight < AUTOSCROLL_SLACK_PX;
  const time = evt.timestamp ? new Date(evt.timestamp).toLocaleTimeString() : new Date().toLocaleTimeString();
  let color = 'text-zinc-300';
  let badge = '';
  const isSummary = evt.type === 'run_started' || evt.type === 'run_finished';
  const isFailure = evt.type === 'error' || (!isSummary && evt.status === 'failed');

  if (isSummary) {
    color = evt.status === 'failed' ? 'text-red-300 font-semibold' : 'text-blue-300 font-semibold';
  } else if (evt.status === 'passed') {
    color = 'text-emerald-300';
    badge = '<span class="px-1.5 py-0.5 rounded bg-emerald-950 text-emerald-400 border border-emerald-800/70 mr-2">PASS</span>';
  } else if (evt.status === 'failed') {
    color = 'text-red-300';
    const sev = (evt.severity || 'mid').toUpperCase();
    const sevCls = sev === 'MAJOR'
      ? 'bg-red-950 text-red-300 border-red-700'
      : sev === 'MID'
        ? 'bg-amber-950 text-amber-300 border-amber-700'
        : 'bg-blue-950 text-blue-300 border-blue-700';
    badge = `<span class="px-1.5 py-0.5 rounded border mr-2 ${sevCls}">FAIL:${sev}</span>`;
  } else if (evt.status === 'skipped') {
    color = 'text-zinc-500';
    badge = '<span class="px-1.5 py-0.5 rounded bg-zinc-900 text-zinc-500 border border-zinc-800 mr-2">SKIP</span>';
  } else if (evt.type === 'error') {
    color = 'text-red-300';
  }

  const dur = evt.duration_ms !== undefined ? `<span class="text-zinc-500 ml-2">(${evt.duration_ms}ms)</span>` : '';
  const row = document.createElement('div');
  row.className = `leading-relaxed ${color}`;
  if (isFailure) row.dataset.fail = '';
  if (isSummary) row.dataset.summary = '';
  row.innerHTML = `<span class="text-zinc-600 mr-2">[${esc(time)}]</span>${badge}${esc(evt.message || JSON.stringify(evt))}${dur}`;
  out.appendChild(row);
  while (out.childElementCount > MAX_CONSOLE_LINES) out.firstElementChild.remove();
  if (atBottom) out.scrollTop = out.scrollHeight;
}
