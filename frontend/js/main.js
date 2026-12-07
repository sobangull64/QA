// App bootstrap and ADB device status. Loaded last.

// ---------------------------------------------------------------------------
// Initialization & ADB Device Detection
// ---------------------------------------------------------------------------

document.addEventListener('DOMContentLoaded', async () => {
  setupDragAndDrop();
  setupScreenshotClicks();
  setupBuilderChangeTracking();
  setupKeyboardShortcuts();
  renderPhraseHelp();
  // Runs after suites: the first-run demo banner needs to know whether a Mock suite exists.
  await Promise.all([refreshAdbStatus(), loadSuites().then(loadRunsList)]);
  setInterval(pollAdbIfRelevant, ADB_POLL_INTERVAL_MS);
});

const ADB_POLL_INTERVAL_MS = 12000;

// Each poll spawns `adb devices` on the server: only poll while an Android suite is open and the
// tab is visible. The badge stays clickable for a manual re-scan at any time.
function pollAdbIfRelevant() {
  if (document.hidden || state.draftSuite?.platform !== 'android') return;
  refreshAdbStatus();
}

async function refreshAdbStatus() {
  const dot = document.getElementById('adb-dot');
  const txt = document.getElementById('adb-text');
  try {
    const info = await api('/api/devices/adb');
    if (info.connected_count > 0) {
      dot.className = 'w-2 h-2 rounded-full bg-emerald-400';
      txt.textContent = `ADB: ${info.connected_count} connected (${info.devices.map(d => d.model || d.serial).join(', ')})`;
    } else if (info.adb_available) {
      dot.className = 'w-2 h-2 rounded-full bg-amber-400';
      txt.textContent = 'ADB: Ready (0 devices)';
    } else {
      dot.className = 'w-2 h-2 rounded-full bg-zinc-500';
      txt.textContent = 'ADB: Not found';
    }
  } catch {
    dot.className = 'w-2 h-2 rounded-full bg-red-500';
    txt.textContent = 'ADB: Check failed';
  }
}
