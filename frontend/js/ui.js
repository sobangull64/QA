// Shared UI primitives: toasts, confirm dialog, accessible modals, keyboard shortcuts.

// ---------------------------------------------------------------------------
// Toasts (non-blocking replacement for window.alert)
// ---------------------------------------------------------------------------

const TOAST_STYLES = {
  info: 'border-zinc-700 bg-zinc-900 text-zinc-200',
  success: 'border-emerald-800 bg-emerald-950 text-emerald-200',
  error: 'border-red-800 bg-red-950 text-red-200',
};

function showToast(message, type = 'info', timeoutMs = type === 'error' ? 8000 : 3500) {
  const toast = document.createElement('div');
  toast.setAttribute('role', type === 'error' ? 'alert' : 'status');
  toast.className = `rounded-lg border px-3 py-2 text-xs shadow-xl flex items-start gap-2 ${TOAST_STYLES[type] || TOAST_STYLES.info}`;
  toast.innerHTML = `<div class="flex-1 whitespace-pre-line break-words">${esc(message)}</div>
    <button aria-label="Dismiss" class="opacity-60 hover:opacity-100">&times;</button>`;
  const remove = () => toast.remove();
  toast.querySelector('button').addEventListener('click', remove);
  document.getElementById('toast-container').appendChild(toast);
  setTimeout(remove, timeoutMs);
}

// ---------------------------------------------------------------------------
// Modals: focus trap, Esc to close, focus restored to the opener
// ---------------------------------------------------------------------------

const modalStack = []; // [{ el, opener }]
const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function openModal(id) {
  const el = document.getElementById(id);
  el.classList.remove('hidden');
  modalStack.push({ el, opener: document.activeElement });
  el.querySelector(FOCUSABLE)?.focus();
}

function closeModal(id) {
  const el = document.getElementById(id);
  el.classList.add('hidden');
  const idx = modalStack.findIndex(m => m.el === el);
  if (idx === -1) return;
  const [{ opener }] = modalStack.splice(idx, 1);
  if (opener && document.contains(opener)) opener.focus();
}

function handleModalKeys(e) {
  const top = modalStack[modalStack.length - 1];
  if (!top) return false;
  if (e.key === 'Escape') {
    e.preventDefault();
    window[top.el.dataset.onClose]?.();
    return true;
  }
  if (e.key === 'Tab') {
    const items = [...top.el.querySelectorAll(FOCUSABLE)].filter(n => n.offsetParent !== null);
    if (!items.length) return true;
    const first = items[0];
    const last = items[items.length - 1];
    if (!top.el.contains(document.activeElement)) {
      e.preventDefault();
      first.focus();
    } else if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
    return true;
  }
  return false;
}

// ---------------------------------------------------------------------------
// Confirm dialog (promise-based replacement for window.confirm)
// ---------------------------------------------------------------------------

let confirmResolver = null;

function confirmDialog(message, okLabel = 'OK') {
  if (confirmResolver) confirmResolver(false); // never leave a previous caller hanging
  document.getElementById('confirm-message').textContent = message;
  document.getElementById('confirm-ok-btn').textContent = okLabel;
  openModal('confirm-modal');
  return new Promise(resolve => { confirmResolver = resolve; });
}

function settleConfirmDialog(result) {
  closeModal('confirm-modal');
  const resolve = confirmResolver;
  confirmResolver = null;
  resolve?.(result);
}

// Function declarations (not const) so the Esc handler can find them via window[data-on-close].
function acceptConfirmDialog() { settleConfirmDialog(true); }
function cancelConfirmDialog() { settleConfirmDialog(false); }

// ---------------------------------------------------------------------------
// Keyboard shortcuts: Ctrl/Cmd+S save, Ctrl/Cmd+Enter run, Esc closes modals
// ---------------------------------------------------------------------------

function setupKeyboardShortcuts() {
  document.addEventListener('keydown', (e) => {
    if (handleModalKeys(e) || modalStack.length) return;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && e.key.toLowerCase() === 's') {
      e.preventDefault();
      document.activeElement?.blur?.(); // commit the focused input's onchange first
      saveCurrentSuite();
    } else if (mod && e.key === 'Enter') {
      e.preventDefault();
      document.activeElement?.blur?.();
      runActiveSuite();
    }
  });
}
