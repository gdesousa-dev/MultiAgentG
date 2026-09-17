/* MultiAgentG UI — vanilla JS, no build step, no CDN, offline capable */

let currentSessionId = null;
let eventSource = null;
let cursor = 0;
let authToken = localStorage.getItem('mag_token') || '';

const els = {
  status: document.getElementById('status'),
  btnConnect: document.getElementById('btn-connect'),
  sessionsList: document.getElementById('sessions-list'),
  btnNewSession: document.getElementById('btn-new-session'),
  sessionTitle: document.getElementById('session-title'),
  sessionCwd: document.getElementById('session-cwd'),
  sessionModel: document.getElementById('session-model'),
  sessionMode: document.getElementById('session-mode'),
  itemsContainer: document.getElementById('items-container'),
  turnInput: document.getElementById('turn-input'),
  btnSend: document.getElementById('btn-send'),
  btnStop: document.getElementById('btn-stop'),
  promptsContainer: document.getElementById('prompts-container'),
};

function apiUrl(path) {
  return path; // Same origin, served by same process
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

async function loadSessions() {
  try {
    const res = await apiFetch('/admin/api/code/sessions');
    const data = await res.json();
    renderSessions(data.sessions || []);
    setStatus(true, `Conectado — ${data.sessions?.length || 0} sesiones`);
  } catch (e) {
    setStatus(false, `Error: ${e.message}`);
    console.error(e);
  }
}

function renderSessions(sessions) {
  els.sessionsList.innerHTML = '';
  sessions.forEach(s => {
    const li = document.createElement('li');
    li.textContent = `${s.title} — ${s.cwd}`;
    li.dataset.id = s.id;
    if (s.id === currentSessionId) li.classList.add('active');
    li.onclick = () => selectSession(s.id);
    els.sessionsList.appendChild(li);
  });
}

async function selectSession(id) {
  currentSessionId = id;
  document.querySelectorAll('#sessions-list li').forEach(li => {
    li.classList.toggle('active', li.dataset.id === id);
  });
  try {
    const res = await apiFetch(`/admin/api/code/sessions/${id}`);
    const session = await res.json();
    els.sessionTitle.textContent = session.title;
    els.sessionCwd.textContent = session.cwd;
    els.sessionModel.textContent = session.model;
    els.sessionMode.textContent = session.mode;

    const itemsRes = await apiFetch(`/admin/api/code/sessions/${id}/items`);
    const itemsData = await itemsRes.json();
    renderItems(itemsData.items || []);

    connectEvents();
  } catch (e) {
    console.error(e);
    els.sessionTitle.textContent = `Error: ${e.message}`;
  }
}

function renderItems(items) {
  els.itemsContainer.innerHTML = '';
  items.forEach(item => {
    const div = document.createElement('div');
    div.className = `item ${item.kind} ${item.complete ? 'complete' : ''}`;
    div.innerHTML = `
      <div class="title">${escapeHtml(item.title || item.kind)} #${item.sequence}</div>
      <div class="text">${escapeHtml(item.text || '')}</div>
    `;
    els.itemsContainer.appendChild(div);
  });
  els.itemsContainer.scrollTop = els.itemsContainer.scrollHeight;
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

async function createSession() {
  const cwd = prompt('Carpeta para la sesión:', '.');
  if (!cwd) return;
  try {
    const res = await apiFetch('/admin/api/code/sessions', {
      method: 'POST',
      body: JSON.stringify({ cwd, model: 'claude-sonnet-4-5' }),
    });
    const session = await res.json();
    await loadSessions();
    await selectSession(session.id);
  } catch (e) {
    alert(`Error creando sesión: ${e.message}`);
  }
}

async function sendTurn() {
  if (!currentSessionId) {
    alert('Selecciona una sesión primero');
    return;
  }
  const text = els.turnInput.value.trim();
  if (!text) return;
  els.turnInput.value = '';
  try {
    await apiFetch(`/admin/api/code/sessions/${currentSessionId}/turns`, {
      method: 'POST',
      body: JSON.stringify({ text }),
    });
    // Items will arrive via SSE
  } catch (e) {
    alert(`Error enviando turno: ${e.message}`);
  }
}

async function stopSession() {
  if (!currentSessionId) return;
  try {
    await apiFetch(`/admin/api/code/sessions/${currentSessionId}/stop`, { method: 'POST' });
  } catch (e) {
    console.error(e);
  }
}

function connectEvents() {
  if (eventSource) eventSource.close();
  // SSE with auth token as query param fallback (EventSource doesn't support headers)
  const url = `/admin/api/code/events?token=${encodeURIComponent(authToken)}&cursor=${cursor}`;
  eventSource = new EventSource(url);

  eventSource.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      cursor = data.cursor || cursor;
      // Handle session updates, item updates, etc.
      if (data.type === 'session.updated' || data.type === 'run.updated') {
        loadSessions();
        if (currentSessionId) selectSession(currentSessionId);
      }
    } catch (err) {
      console.error('SSE parse error', err);
    }
  };

  eventSource.onerror = () => {
    setStatus(false, 'SSE desconectado — reintentando...');
    setTimeout(() => {
      if (currentSessionId) connectEvents();
    }, 2000);
  };

  eventSource.onopen = () => {
    setStatus(true, 'Conectado — SSE activo');
  };
}

// Bindings
els.btnConnect.onclick = loadSessions;
els.btnNewSession.onclick = createSession;
els.btnSend.onclick = sendTurn;
els.btnStop.onclick = stopSession;
els.turnInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    sendTurn();
  }
});

// Auto-connect on load if token exists
if (authToken) {
  loadSessions();
} else {
  setStatus(false, 'Desconectado — token requerido');
}

// Cerrar procesos al cerrar la página
window.addEventListener('beforeunload', () => {
  // Enviar solicitud para borrar archivo de control
  navigator.sendBeacon('/admin/api/shutdown');
});
