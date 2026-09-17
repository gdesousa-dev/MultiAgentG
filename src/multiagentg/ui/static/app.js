/* MultiAgentG UI — Devin Local style (Electron) */

let authToken = localStorage.getItem('mag_token') || '';
let currentFolder = 'D:\\MultiAgentG';
let currentFile = null;
const isElectron = typeof window !== 'undefined' && window.electronAPI;

const els = {
  status: document.getElementById('status'),
  btnConnect: document.getElementById('btn-connect'),
  folderPath: document.getElementById('folder-path'),
  btnOpenFolder: document.getElementById('btn-open-folder'),
  fileTree: document.getElementById('file-tree'),
  editorTabs: document.getElementById('editor-tabs'),
  codeEditor: document.getElementById('code-editor'),
  chatMessages: document.getElementById('chat-messages'),
  turnInput: document.getElementById('turn-input'),
  btnSend: document.getElementById('btn-send'),
  workingDir: document.getElementById('working-dir'),
};

function apiUrl(path) {
  return path;
}

function headers() {
  const h = { 'Content-Type': 'application/json' };
  if (authToken) h['Authorization'] = `Bearer ${authToken}`;
  return h;
}

function setStatus(connected, text) {
  els.status.textContent = text || (connected ? 'Conectado' : 'Desconectado');
  els.status.className = connected ? 'connected' : 'disconnected';
}

async function loadFiles(folder) {
  try {
    let files;
    if (isElectron) {
      const result = await window.electronAPI.listFiles(folder || currentFolder);
      files = result.files;
    } else {
      const res = await apiFetch('/admin/api/files', {
        method: 'POST',
        body: JSON.stringify({ folder: folder || currentFolder }),
      });
      const data = await res.json();
      files = data.files;
    }
    renderFileTree(files || []);
    currentFolder = folder || currentFolder;
    els.workingDir.textContent = `Directorio: ${currentFolder}`;
  } catch (e) {
    setStatus(false, `Error: ${e.message}`);
    console.error(e);
  }
}

function renderFileTree(files) {
  els.fileTree.innerHTML = '';
  files.forEach(file => {
    const div = document.createElement('div');
    div.className = file.type === 'folder' ? 'folder' : 'file';
    div.textContent = file.name;
    div.onclick = () => openFile(file);
    els.fileTree.appendChild(div);
  });
}

async function openFile(file) {
  if (file.type === 'folder') {
    await loadFiles(file.path);
    return;
  }

  try {
    let content;
    if (isElectron) {
      const result = await window.electronAPI.readFile(file.path);
      content = result.content;
    } else {
      const res = await apiFetch('/admin/api/file', {
        method: 'POST',
        body: JSON.stringify({ path: file.path }),
      });
      const data = await res.json();
      content = data.content;
    }
    els.codeEditor.value = content;
    currentFile = file.path;
    addEditorTab(file.name);
  } catch (e) {
    console.error('Error loading file:', e);
  }
}

function addEditorTab(filename) {
  const tab = document.createElement('div');
  tab.className = 'tab active';
  tab.textContent = filename;
  tab.onclick = () => {
    document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
    tab.classList.add('active');
  };
  els.editorTabs.appendChild(tab);
}

async function apiFetch(path, opts = {}) {
  opts.headers = { ...headers(), ...(opts.headers || {}) };
  const res = await fetch(apiUrl(path), opts);
  if (res.status === 401) {
    const token = prompt('Token de autenticación requerido:');
    if (token) {
      authToken = token;
      localStorage.setItem('mag_token', token);
      return apiFetch(path, opts);
    }
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  return res;
}

async function saveFile() {
  if (!currentFile) return;
  try {
    if (isElectron) {
      await window.electronAPI.saveFile(currentFile, els.codeEditor.value);
    } else {
      await apiFetch('/admin/api/file', {
        method: 'PUT',
        body: JSON.stringify({
          path: currentFile,
          content: els.codeEditor.value,
        }),
      });
    }
    addChatMessage('Sistema', 'Archivo guardado exitosamente');
  } catch (e) {
    addChatMessage('Error', `No se pudo guardar: ${e.message}`);
  }
}

function addChatMessage(sender, message) {
  const div = document.createElement('div');
  div.className = 'chat-message';
  div.innerHTML = `<strong>${sender}:</strong> ${message}`;
  els.chatMessages.appendChild(div);
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

async function sendToArena() {
  const message = els.turnInput.value.trim();
  if (!message) return;
  els.turnInput.value = '';

  addChatMessage('Tú', message);

  try {
    if (isElectron) {
      await window.electronAPI.sendInstruction(message, currentFolder);
    } else {
      await apiFetch('/admin/api/instruction', {
        method: 'POST',
        body: JSON.stringify({
          message: message,
          folder: currentFolder,
        }),
      });
    }
    addChatMessage('Arena', 'Instrucción enviada al cerebro remoto');
  } catch (e) {
    addChatMessage('Error', `No se pudo enviar: ${e.message}`);
  }
}

// Event bindings
els.btnConnect.onclick = () => {
  const token = prompt('Token de autenticación:');
  if (token) {
    authToken = token;
    localStorage.setItem('mag_token', token);
    loadFiles();
  }
};

els.btnOpenFolder.onclick = () => {
  const folder = prompt('Carpeta de trabajo:', currentFolder);
  if (folder) {
    loadFiles(folder);
  }
};

els.folderPath.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    loadFiles(els.folderPath.value);
  }
});

els.btnSend.onclick = sendToArena;
els.turnInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    sendToArena();
  }
});

// Guardar archivo con Ctrl+S
els.codeEditor.addEventListener('keydown', (e) => {
  if (e.key === 's' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault();
    saveFile();
  }
});

// Cargar archivos al inicio
if (authToken) {
  loadFiles();
} else {
  setStatus(false, 'Conecta con token para usar el sistema');
}
