// Plain-English step editor (default editor): sentences <-> tests via /api/steps/parse and /format.

const TEXT_PARSE_DELAY_MS = 400;
let textParseTimer = null;
let textParseSeq = 0;
let phraseExamples = null;

// Last parse result for the textarea: line-numbered errors and the line of every test/step.
const textState = { errors: [], lines: [] };

function scheduleTextParse() {
  clearTimeout(textParseTimer);
  textParseTimer = setTimeout(() => applyTextEditor(), TEXT_PARSE_DELAY_MS);
}

// Parse the textarea into the draft. Returns true when every line is understood.
// The draft keeps its last good tests while there are errors, so nothing half-parsed is saved.
async function applyTextEditor() {
  clearTimeout(textParseTimer);
  const seq = ++textParseSeq;
  const script = document.getElementById('steps-textarea').value;
  let res;
  try {
    res = await parseScript(script);
  } catch (err) {
    showToast(`Could not read the steps: ${err.message}`, 'error');
    return false;
  }
  if (seq !== textParseSeq) return false; // a newer parse is on its way
  textState.errors = res.errors;
  textState.lines = res.lines;
  if (!res.errors.length) {
    state.draftSuite.tests = res.tests;
    updateSuitePill();
    scheduleDraftValidation();
  }
  renderTextErrors();
  return !res.errors.length;
}

async function parseScript(script) {
  return api('/api/steps/parse', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ script }),
  });
}

// Draft -> textarea (on entering the editor or loading a suite). If the current text already
// describes the same tests (e.g. right after saving), it is kept, so comments and layout survive.
async function syncDraftToText() {
  if (!state.draftSuite) return;
  const seq = ++textParseSeq;
  const current = document.getElementById('steps-textarea').value;
  if (current.trim()) {
    try {
      const parsed = await parseScript(current);
      const same = !parsed.errors.length
        && canonicalJson({ tests: parsed.tests }) === canonicalJson({ tests: state.draftSuite.tests || [] });
      if (seq !== textParseSeq) return;
      if (same) {
        textState.errors = [];
        textState.lines = parsed.lines;
        renderTextErrors();
        return;
      }
    } catch {
      // fall through and re-format from the draft
    }
  }
  try {
    const res = await api('/api/steps/format', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tests: state.draftSuite.tests || [] }),
    });
    if (seq !== textParseSeq) return;
    document.getElementById('steps-textarea').value = res.script;
  } catch (err) {
    showToast(`Could not show the steps as text: ${err.message}`, 'error');
    return;
  }
  await applyTextEditor(); // fills the line map so later schema errors point at lines
}

// Line-numbered problems: unreadable sentences plus schema errors mapped back to their lines.
function renderTextErrors() {
  const items = textState.errors.map(e => ({ line: e.line, message: e.message }));
  if (!textState.errors.length) {
    const { steps, tests } = state.draftErrors;
    for (const [key, msgs] of Object.entries(steps)) {
      const [t, s] = key.split('-').map(Number);
      const line = textState.lines[t]?.steps?.[s] ?? null;
      msgs.forEach(message => items.push({ line, message }));
    }
    for (const [t, msgs] of Object.entries(tests)) {
      const line = textState.lines[Number(t)]?.test ?? null;
      msgs.forEach(message => items.push({ line, message }));
    }
  }
  items.sort((a, b) => (a.line ?? 0) - (b.line ?? 0));

  const box = document.getElementById('text-errors');
  box.classList.toggle('hidden', !items.length);
  box.innerHTML = items.map(item => item.line
    ? `<button type="button" onclick="selectTextLine(${item.line})" class="block w-full text-left hover:underline">
         <span class="font-mono text-red-400">Line ${item.line}:</span> ${esc(item.message)}</button>`
    : `<div>${esc(item.message)}</div>`).join('');

  const tests = state.draftSuite?.tests || [];
  const stepCount = tests.reduce((n, t) => n + (t.steps?.length || 0), 0);
  const badge = document.getElementById('text-status-badge');
  badge.className = `px-2.5 py-0.5 rounded-full text-[11px] font-mono border ${items.length
    ? 'bg-red-950/70 text-red-300 border-red-800' : 'bg-emerald-950/70 text-emerald-300 border-emerald-800'}`;
  badge.textContent = items.length
    ? `${items.length} problem${items.length === 1 ? '' : 's'}`
    : `✓ ${tests.length} test${tests.length === 1 ? '' : 's'}, ${stepCount} step${stepCount === 1 ? '' : 's'}`;
}

function selectTextLine(lineNo) {
  const ta = document.getElementById('steps-textarea');
  const lines = ta.value.split('\n');
  const start = lines.slice(0, lineNo - 1).reduce((n, l) => n + l.length + 1, 0);
  ta.focus();
  ta.setSelectionRange(start, start + (lines[lineNo - 1] || '').length);
}

// ---------------------------------------------------------------------------
// "Supported sentences" help: click an example to insert it on a new line
// ---------------------------------------------------------------------------

async function renderPhraseHelp() {
  const box = document.getElementById('phrase-help-list');
  if (!phraseExamples) {
    try {
      phraseExamples = await api('/api/steps/phrases');
    } catch (err) {
      box.innerHTML = `<div class="text-red-300">Could not load examples: ${esc(err.message)}</div>`;
      return;
    }
  }
  box.innerHTML = phraseExamples.map((p, i) => `
    <button type="button" onclick="insertPhrase(${i})" title="Insert into the steps"
      class="block w-full text-left rounded-md px-2 py-1.5 hover:bg-zinc-800/70">
      <div class="font-mono text-[11px] text-blue-300">${esc(p.example)}</div>
      <div class="text-[11px] text-zinc-500">${esc(p.meaning)}</div>
    </button>`).join('');
}

function insertPhrase(index) {
  const ta = document.getElementById('steps-textarea');
  const text = phraseExamples[index].example;
  const pos = ta.selectionEnd ?? ta.value.length;
  const before = ta.value.slice(0, pos);
  const lineEnd = ta.value.indexOf('\n', pos);
  const insertAt = lineEnd === -1 ? ta.value.length : lineEnd;
  const needsNewline = before.length > 0 && !ta.value.slice(0, insertAt).endsWith('\n');
  ta.value = ta.value.slice(0, insertAt) + (needsNewline ? '\n' : '') + text + ta.value.slice(insertAt);
  const caret = insertAt + (needsNewline ? 1 : 0) + text.length;
  ta.focus();
  ta.setSelectionRange(caret, caret);
  scheduleTextParse();
}
