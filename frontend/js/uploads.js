// Binary drag & drop uploader and the YAML/JSON import modal.

// ---------------------------------------------------------------------------
// Drag & Drop File Uploader (.apk / .app / .ipa / .yaml / .json)
// ---------------------------------------------------------------------------

function setupDragAndDrop() {
  const dropzone = document.getElementById('binary-dropzone');
  const fileInput = document.getElementById('binary-file-input');
  dropzone.addEventListener('click', () => fileInput.click());
  fileInput.addEventListener('change', (e) => {
    if (e.target.files?.[0]) uploadBinaryFile(e.target.files[0]);
  });
  dropzone.addEventListener('dragover', (e) => {
    e.preventDefault();
    dropzone.classList.add('border-blue-500', 'bg-blue-950/20');
  });
  dropzone.addEventListener('dragleave', () => {
    dropzone.classList.remove('border-blue-500', 'bg-blue-950/20');
  });
  dropzone.addEventListener('drop', (e) => {
    e.preventDefault();
    dropzone.classList.remove('border-blue-500', 'bg-blue-950/20');
    if (e.dataTransfer.files?.[0]) uploadBinaryFile(e.dataTransfer.files[0]);
  });
}

async function uploadBinaryFile(file) {
  const statusEl = document.getElementById('upload-status-text');
  statusEl.textContent = `Uploading ${file.name}...`;
  const form = new FormData();
  form.append('file', file);
  try {
    const res = await api('/api/uploads', { method: 'POST', body: form });
    if (res.imported_suite) {
      statusEl.textContent = `Imported suite from ${res.filename}`;
      await loadSuites(res.imported_suite.id);
    } else {
      document.getElementById('mobile-binary-path').value = res.path;
      syncTargetConfigInputs();
      statusEl.textContent = `Uploaded ${res.filename} (${Math.round(res.size_bytes / 1024)} KB) -> ${res.path}`;
    }
  } catch (err) {
    statusEl.textContent = `Upload failed: ${err.message}`;
  }
}

// ---------------------------------------------------------------------------
// Import Modal
// ---------------------------------------------------------------------------

function openImportModal() {
  document.getElementById('import-error-box').classList.add('hidden');
  openModal('import-modal');
}

function closeImportModal() {
  closeModal('import-modal');
}

function handleImportFileSelect(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    document.getElementById('import-textarea').value = String(reader.result || '');
  };
  reader.readAsText(file);
}

async function submitImportModal() {
  const content = document.getElementById('import-textarea').value;
  const errBox = document.getElementById('import-error-box');
  if (!(await confirmDiscardChanges())) return; // the imported suite replaces the open draft
  try {
    const created = await api('/api/suites/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    });
    closeImportModal();
    await loadSuites(created.id);
  } catch (err) {
    errBox.classList.remove('hidden');
    errBox.textContent = err.message;
  }
}
