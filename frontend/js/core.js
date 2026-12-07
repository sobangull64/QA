// Deterministic QA Studio Frontend (Vanilla JS, Zero Build Friction)

// Which inputs each action needs; the step row renders only these. Mirrors StepSchema in backend/models.py.
//   locator:  'required' | 'optional'          -> by + selector
//   value:    'url' | 'text' | 'ms'            -> step.value
//   expected: 'text' | 'url' | 'status'        -> step.expected
// Switching actions keeps value/expected only when their kind is the same, so no hidden junk is saved.
const ACTION_SPECS = {
  open:                 { label: 'Open',          value: 'url' },
  click:                { label: 'Click',         locator: 'required' },
  type:                 { label: 'Type text',     locator: 'required', value: 'text' },
  clear:                { label: 'Clear field',   locator: 'required' },
  wait:                 { label: 'Wait',          locator: 'optional', value: 'ms' },
  press_back:           { label: 'Press back' },
  assert_text_contains: { label: 'Text contains', locator: 'required', expected: 'text' },
  assert_text_equals:   { label: 'Text equals',   locator: 'required', expected: 'text' },
  assert_visible:       { label: 'Is visible',    locator: 'required' },
  assert_url_contains:  { label: 'URL contains',  expected: 'url' },
  assert_status:        { label: 'HTTP status',   expected: 'status' },
};
const ACTIONS = Object.keys(ACTION_SPECS);

// Keep in sync with PLATFORM_UNSUPPORTED_ACTIONS in backend/models.py.
const PLATFORM_UNSUPPORTED_ACTIONS = { android: ['assert_status'], ios: ['assert_status'] };

function isActionSupported(platform, action) {
  return !(PLATFORM_UNSUPPORTED_ACTIONS[platform] || []).includes(action);
}

// New steps find elements by visible text / label; selectors remain available as an option.
function defaultLocator() {
  return 'text';
}

const DEFAULT_TIMEOUT_MS = 5000;

const LOCATORS = ['text', 'css', 'xpath', 'id', 'accessibility_id', 'class_name'];

const state = {
  suites: [],
  activeSuiteId: null,
  draftSuite: null,
  editorMode: 'text', // 'text' (plain-English Steps, default) | 'visual' | 'raw'
  activeTab: 'builder',
  openStepOptions: new Set(), // "tIdx-sIdx" keys of steps whose ⚙ Options panel is expanded (UI only)
  savedSnapshot: null,        // JSON of the draft as last loaded/saved; null = never saved (always dirty)
  targetDrawerOpen: false,
  draftErrors: { steps: {}, tests: {}, suite: [] }, // inline validation errors by location
  templates: null,            // cached GET /api/templates
  activeRunId: null,   // run shown in the report
  liveRunId: null,     // run currently being executed/streamed
  activeRunData: null,
  runs: [],
  severityFilter: 'all',
  ws: null,
  validateTimer: null,
};

const PLATFORM_BADGES = {
  web: 'bg-blue-950/70 text-blue-300 border-blue-800/80',
  android: 'bg-emerald-950/70 text-emerald-300 border-emerald-800/80',
  ios: 'bg-purple-950/70 text-purple-300 border-purple-800/80',
  mock: 'bg-amber-950/70 text-amber-300 border-amber-800/80',
};

function esc(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function formatDuration(ms) {
  if (ms == null) return '-';
  return ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}s`;
}

// SQLite drops tzinfo, so the API returns naive UTC timestamps; parse them as UTC, not local time.
function parseServerTime(value) {
  if (!value) return null;
  const hasZone = /([zZ]|[+-]\d\d:?\d\d)$/.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

function timeAgo(date) {
  if (!date) return '';
  const sec = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (sec < 60) return 'just now';
  if (sec < 3600) return `${Math.floor(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} h ago`;
  return date.toLocaleDateString();
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const msg = data?.detail?.message || data?.detail || data?.message || `HTTP ${res.status}`;
    const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    err.payload = data;
    throw err;
  }
  return data;
}
