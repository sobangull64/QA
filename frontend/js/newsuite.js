// New Test Suite dialog: "What are you testing?" picker and the guided Android setup.

const NEW_SUITE_VIEWS = {
  pick:    { panel: 'new-suite-pick',    title: 'What are you testing?' },
  android: { panel: 'new-suite-android', title: 'New Android app suite' },
  samples: { panel: 'new-suite-samples', title: 'Start from a sample suite' },
};

const DEFAULT_APPIUM_URL = 'http://127.0.0.1:4723';

// Lines the user sees first in the Steps editor; comments are kept until they edit them away.
const ANDROID_STARTER_SCRIPT = `Test TC-001: App opens
Open the app [stop, timeout 20s]
Wait 2 seconds

# Add your steps using the words you see on the screen, for example:
# Click "Sign in"
# Type "qa@example.com" into "Email"
# Check "Welcome" is visible
`;

// Setup state of the Android view. apkPath is set only after a successful upload.
const androidSetup = { devices: [], apkPath: null, packagesFor: null, uploadSeq: 0, resolveSeq: 0 };

async function openNewSuiteModal() {
  openModal('template-modal');
  await showNewSuiteView('pick');
}

async function showNewSuiteView(view) {
  for (const [name, cfg] of Object.entries(NEW_SUITE_VIEWS)) {
    document.getElementById(cfg.panel).classList.toggle('hidden', name !== view);
  }
  document.getElementById('new-suite-title').textContent = NEW_SUITE_VIEWS[view].title;
  document.getElementById('new-suite-back-btn').classList.toggle('hidden', view === 'pick');
  if (view === 'pick') {
    document.querySelector('[data-platform-card="android"]').focus();
  } else if (view === 'samples') {
    await renderTemplateList();
  } else if (view === 'android') {
    resetAndroidSetup();
    document.getElementById('android-device-select').focus();
    await Promise.all([loadAndroidDevices(), checkAndroidAppium()]);
  }
}

async function startNewWebSuite() {
  if (!(await confirmDiscardChanges())) return;
  closeTemplateModal();
  createNewSuiteDraft(null);
}

async function startNewIosSuite() {
  const templates = await loadTemplates();
  const index = templates.findIndex(t => t.platform === 'ios');
  if (index < 0) {
    showToast('No iOS sample is available yet.', 'error');
    return;
  }
  await useTemplate(index);
}

async function useMockDemoTemplate() {
  const templates = await loadTemplates();
  const index = templates.findIndex(t => t.platform === 'mock');
  if (index < 0) {
    showToast('The demo sample is missing from samples/.', 'error');
    return;
  }
  await useTemplate(index);
}

// ---------------------------------------------------------------------------
// Android setup: device -> Appium -> app -> name
// ---------------------------------------------------------------------------

function setStatus(id, text, tone = 'muted') {
  const colors = { muted: 'text-zinc-400', ok: 'text-emerald-300', warn: 'text-amber-300', error: 'text-red-300' };
  const el = document.getElementById(id);
  el.className = `text-[11px] ${colors[tone]}`;
  el.innerHTML = text;
}

function resetAndroidSetup() {
  androidSetup.apkPath = null;
  androidSetup.packagesFor = null;
  document.getElementById('android-apk-input').value = '';
  document.getElementById('android-package-input').value = '';
  document.getElementById('android-activity-input').value = '';
  document.getElementById('android-package-list').innerHTML = '';
  document.getElementById('android-suite-name').value = '';
  document.querySelector('input[name="android-app-source"][value="apk"]').checked = true;
  setAndroidAppSource('apk');
  setStatus('android-app-status', '');
}

function selectedAndroidDevice() {
  const serial = document.getElementById('android-device-select').value;
  return androidSetup.devices.find(d => d.serial === serial) || null;
}

async function loadAndroidDevices() {
  const select = document.getElementById('android-device-select');
  const previous = select.value;
  setStatus('android-device-status', 'Looking for devices...');
  let info;
  try {
    info = await api('/api/devices/adb');
  } catch (err) {
    setStatus('android-device-status', `Device check failed: ${esc(err.message)}`, 'error');
    return;
  }
  androidSetup.devices = (info.devices || []).filter(d => d.state === 'device');
  const others = (info.devices || []).filter(d => d.state !== 'device');
  select.innerHTML = androidSetup.devices.length
    ? androidSetup.devices.map(d => `<option value="${esc(d.serial)}">${esc(d.model)} (${esc(d.serial)})</option>`).join('')
    : '<option value="">No device connected (you can pick one later)</option>';
  if (androidSetup.devices.some(d => d.serial === previous)) select.value = previous;

  if (!info.adb_available) {
    setStatus('android-device-status',
      'ADB was not found. Install Android platform-tools and add it to PATH, then click Rescan.', 'error');
  } else if (androidSetup.devices.length) {
    setStatus('android-device-status', `✓ ${androidSetup.devices.length} ready`, 'ok');
  } else if (others.some(d => d.state === 'unauthorized')) {
    setStatus('android-device-status',
      'A phone is connected but not authorized: unlock it and tap “Allow USB debugging”, then Rescan.', 'warn');
  } else {
    setStatus('android-device-status',
      'No device found. Start an emulator, or plug in a phone with USB debugging on, then Rescan.', 'warn');
  }
  onAndroidDeviceChange();
}

function onAndroidDeviceChange() {
  if (document.querySelector('input[name="android-app-source"]:checked')?.value === 'installed') {
    loadAndroidPackages();
  }
}

async function checkAndroidAppium() {
  const url = document.getElementById('android-appium-url').value.trim() || DEFAULT_APPIUM_URL;
  setStatus('android-appium-status', 'Checking...');
  try {
    const res = await api(`/api/devices/appium?url=${encodeURIComponent(url)}`);
    if (res.reachable && res.ready) {
      setStatus('android-appium-status', `✓ Appium ${esc(res.version || '')} is running`, 'ok');
    } else if (res.reachable) {
      setStatus('android-appium-status', esc(res.message), 'warn');
    } else {
      setStatus('android-appium-status',
        'Appium is not running. In a terminal run <code class="font-mono text-zinc-200">appium</code> '
        + '(first time: <code class="font-mono text-zinc-200">npm i -g appium</code> and '
        + '<code class="font-mono text-zinc-200">appium driver install uiautomator2</code>), then click Check. '
        + 'You can also create the suite now and start Appium before running.', 'warn');
    }
  } catch (err) {
    setStatus('android-appium-status', esc(err.message), 'error');
  }
}

function setAndroidAppSource(source) {
  document.getElementById('android-apk-box').classList.toggle('hidden', source !== 'apk');
  document.getElementById('android-installed-box').classList.toggle('hidden', source !== 'installed');
  setStatus('android-app-status', '');
  if (source === 'installed') loadAndroidPackages();
  else if (androidSetup.apkPath) setStatus('android-app-status', `✓ Uploaded ${esc(androidSetup.apkPath.split(/[\\/]/).pop())}`, 'ok');
}

async function uploadAndroidApk() {
  const input = document.getElementById('android-apk-input');
  const file = input.files[0];
  androidSetup.apkPath = null;
  if (!file) return;
  if (!file.name.toLowerCase().endsWith('.apk')) {
    setStatus('android-app-status', 'Choose an .apk file.', 'error');
    return;
  }
  const seq = ++androidSetup.uploadSeq;
  setStatus('android-app-status', `Uploading ${esc(file.name)}...`);
  const form = new FormData();
  form.append('file', file);
  try {
    const res = await api('/api/uploads', { method: 'POST', body: form });
    if (seq !== androidSetup.uploadSeq) return;
    androidSetup.apkPath = res.path;
    setStatus('android-app-status', `✓ Uploaded ${esc(res.filename)}`, 'ok');
    const nameInput = document.getElementById('android-suite-name');
    if (!nameInput.value.trim()) nameInput.value = file.name.replace(/\.apk$/i, '');
  } catch (err) {
    if (seq === androidSetup.uploadSeq) setStatus('android-app-status', `Upload failed: ${esc(err.message)}`, 'error');
  }
}

async function loadAndroidPackages() {
  const device = selectedAndroidDevice();
  const list = document.getElementById('android-package-list');
  if (!device) {
    list.innerHTML = '';
    androidSetup.packagesFor = null;
    setStatus('android-app-status', 'Connect a device to list its apps, or type the package and launch screen yourself.', 'warn');
    return;
  }
  if (androidSetup.packagesFor === device.serial) return;
  setStatus('android-app-status', `Reading apps on ${esc(device.model)}...`);
  try {
    const res = await api(`/api/devices/adb/${encodeURIComponent(device.serial)}/packages`);
    list.innerHTML = res.packages.map(p => `<option value="${esc(p)}"></option>`).join('');
    androidSetup.packagesFor = device.serial;
    setStatus('android-app-status', `${res.packages.length} installed app(s) found. Pick one from the list.`);
  } catch (err) {
    setStatus('android-app-status', `Could not list apps: ${esc(err.message)}`, 'error');
  }
}

async function resolveAndroidActivity() {
  const pkg = document.getElementById('android-package-input').value.trim();
  const device = selectedAndroidDevice();
  if (!pkg || !device) return;
  const seq = ++androidSetup.resolveSeq;
  setStatus('android-app-status', 'Finding the launch screen...');
  try {
    const res = await api(
      `/api/devices/adb/${encodeURIComponent(device.serial)}/packages/${encodeURIComponent(pkg)}/launch-activity`);
    if (seq !== androidSetup.resolveSeq) return;
    document.getElementById('android-activity-input').value = res.activity;
    setStatus('android-app-status', `✓ ${esc(res.package)} opens ${esc(res.activity)}`, 'ok');
    const nameInput = document.getElementById('android-suite-name');
    if (!nameInput.value.trim()) nameInput.value = pkg.split('.').pop();
  } catch (err) {
    if (seq === androidSetup.resolveSeq) {
      setStatus('android-app-status', `${esc(err.message)} Type the launch screen yourself.`, 'warn');
    }
  }
}

// Returns target_config for the chosen app, or null after showing what is missing.
function buildAndroidTargetConfig() {
  const cfg = {
    appium_url: document.getElementById('android-appium-url').value.trim() || DEFAULT_APPIUM_URL,
    autoGrantPermissions: true,
  };
  const device = selectedAndroidDevice();
  if (device) {
    cfg.deviceName = device.model;
    cfg.udid = device.serial;
  }
  const source = document.querySelector('input[name="android-app-source"]:checked').value;
  if (source === 'apk') {
    if (!androidSetup.apkPath) {
      setStatus('android-app-status', 'Upload the APK first (or choose “App already on the phone”).', 'error');
      return null;
    }
    cfg.apk_path = androidSetup.apkPath;
    return cfg;
  }
  const pkg = document.getElementById('android-package-input').value.trim();
  const activity = document.getElementById('android-activity-input').value.trim();
  if (!pkg || !activity) {
    setStatus('android-app-status', 'Pick an app and its launch screen.', 'error');
    return null;
  }
  cfg.appPackage = pkg;
  cfg.appActivity = activity;
  return cfg;
}

async function createAndroidSuite() {
  const targetConfig = buildAndroidTargetConfig();
  if (!targetConfig) return;
  if (!(await confirmDiscardChanges())) return;
  let parsed;
  try {
    parsed = await parseScript(ANDROID_STARTER_SCRIPT);
  } catch (err) {
    showToast(`Could not create the suite: ${err.message}`, 'error');
    return;
  }
  closeTemplateModal();
  createNewSuiteDraft({
    suite_name: document.getElementById('android-suite-name').value.trim() || 'My Android app',
    suite: { platform: 'android', target_config: targetConfig, tests: parsed.tests },
  }, { keepName: true });
  // The draft's tests came from this text, so the Steps editor keeps it (comments included).
  document.getElementById('steps-textarea').value = ANDROID_STARTER_SCRIPT;
  state.targetDrawerOpen = false;
  renderTargetSummary();
  if (state.editorMode !== 'text') await setEditorMode('text');
  else await syncDraftToText();
  const ta = document.getElementById('steps-textarea');
  ta.focus();
  ta.setSelectionRange(ta.value.length, ta.value.length);
}
