// Sites & Photos: Client > Site > Project, rooms per site, before/after photos per room.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let clients = [];
let current = null; // {projectId}
let uploadTarget = null;

async function api(path, opts = {}) {
  const r = await fetch(path, opts.body instanceof FormData ? opts : { headers: { 'content-type': 'application/json' }, ...opts });
  if (r.status === 401) { location.href = '/login'; throw new Error('logged out'); }
  if (!r.ok) { let m = await r.text(); try { m = JSON.parse(m).detail; } catch (_) {} throw new Error(m); }
  return r.json();
}
const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b) });

async function load() {
  clients = (await api('/api/v1/tree')).clients;
  renderTree();
  if (current) showProject(current.projectId);
}

function findSite(siteId) { for (const c of clients) for (const s of c.sites) if (s.id === siteId) return [c, s]; return []; }
function findProject(pid) { for (const c of clients) for (const s of c.sites) for (const p of s.projects) if (p.id === pid) return [c, s, p]; return []; }

function renderTree() {
  $('#tree').innerHTML = clients.length ? clients.map((c) => `
    <details open><summary><b>${esc(c.name)}</b>
      <span class="mini"><a data-act="rename" data-kind="clients" data-id="${c.id}" data-name="${esc(c.name)}">✎</a>
      <a data-act="add-site" data-id="${c.id}">＋site</a></span></summary>
      ${c.sites.map((s) => `
        <details open class="lvl"><summary>${esc(s.name)}
          <span class="mini"><a data-act="rename" data-kind="sites" data-id="${s.id}" data-name="${esc(s.name)}">✎</a>
          <a data-act="add-project" data-id="${s.id}">＋project</a></span></summary>
          ${s.projects.map((p) => `<div class="lvl proj ${current?.projectId === p.id ? 'sel' : ''}" data-act="open" data-id="${p.id}">
              📁 ${esc(p.name)} <span class="muted small">${p.photo_count} 📷 ${p.status === 'done' ? '· done' : ''}</span></div>`).join('') || '<div class="lvl muted small">no projects yet</div>'}
        </details>`).join('') || '<div class="lvl muted small">no sites yet</div>'}
    </details>`).join('') : '<p class="muted">No clients yet. Add one, they won\'t add themselves.</p>';
}

$('#tree').addEventListener('click', async (e) => {
  const a = e.target.closest('[data-act]');
  if (!a) return;
  e.preventDefault();
  const id = +a.dataset.id;
  try {
    if (a.dataset.act === 'open') { current = { projectId: id }; renderTree(); showProject(id); }
    if (a.dataset.act === 'add-site') { const n = prompt('Site name (e.g. Head Office)'); if (n) { await post('/api/v1/sites', { name: n, parent_id: id, extra: prompt('Address (optional)') || '' }); load(); } }
    if (a.dataset.act === 'add-project') { const n = prompt('Project name (e.g. 2026-12 Wi-Fi refresh)'); if (n) { const p = await post('/api/v1/projects', { name: n, parent_id: id }); current = { projectId: p.id }; load(); } }
    if (a.dataset.act === 'rename') {
      const n = prompt('New name (photos get moved + renamed to match)', a.dataset.name);
      if (n && n !== a.dataset.name) { await api(`/api/v1/${a.dataset.kind}/${id}`, { method: 'PATCH', body: JSON.stringify({ name: n }) }); load(); }
    }
  } catch (err) { alert(err.message); }
});

$('#addClient').onclick = async () => {
  const n = prompt('Client name');
  if (n) { try { await post('/api/v1/clients', { name: n }); load(); } catch (err) { alert(err.message); } }
};

async function showProject(pid) {
  const [c, s, p] = findProject(pid);
  if (!p) { $('#detail').innerHTML = '<p class="muted">Project not found.</p>'; return; }
  const { photos } = await api(`/api/v1/projects/${pid}/photos`);
  const rooms = [...s.rooms];
  const roomIds = new Set(rooms.map((r) => r.id));
  if (photos.some((ph) => ph.phase !== 'label' && !roomIds.has(ph.room_id))) rooms.push({ id: null, name: 'General (no room)' });
  const cell = (rid, phase) => {
    const list = photos.filter((ph) => ph.phase === phase && ph.room_id === rid);
    return `<div class="drop" data-room="${rid ?? ''}" data-phase="${phase}">
      <div class="thumbs">${list.map((ph) => `<figure><a href="/photos/${ph.id}" target="_blank"><img loading="lazy" src="/photos/${ph.id}/thumb" title="${esc(ph.filename)}"></a>
        <figcaption>${esc(ph.filename)} <a class="del" data-photo="${ph.id}" title="Delete">✕</a></figcaption></figure>`).join('')}</div>
      <button class="secondary small" data-upload>＋ ${phase === 'before' ? 'Before' : 'After'} photo(s)</button></div>`;
  };
  $('#detail').innerHTML = `
    <div class="row"><div><h2>${esc(p.name)}</h2><p class="muted">${esc(c.name)} · ${esc(s.name)}${s.address ? ' · ' + esc(s.address) : ''}</p></div>
      <div class="actions">
        <a class="btn" href="/projects/${pid}/report" target="_blank">📄 Client report</a>
        <a class="btn secondary" href="/projects/${pid}/photos.zip">⬇ Zip</a>
        <a class="btn secondary" href="/export.xlsx?project_id=${pid}">⬇ Scans (Excel)</a>
        <button class="secondary" id="toggleDone">${p.status === 'done' ? '↺ Reopen' : '✓ Mark done'}</button>
        <button class="secondary" id="addRoom">＋ Room</button>
      </div></div>
    <p class="small muted">Files land in <code>${esc(c.name)}/${esc(s.name)}/${esc(p.name)}/&lt;Room&gt;/</code> named <code>${esc(c.name)} - ${esc(s.name)} - ${esc(p.name)} - &lt;Room&gt; - Before - 001.jpg</code>. Drag photos onto a cell to upload.</p>
    <table class="rooms"><thead><tr><th>Room</th><th>Before</th><th>After</th></tr></thead><tbody>
      ${rooms.map((r) => `<tr><td><b>${esc(r.name)}</b>${r.id ? ` <a class="mini" data-room-rename="${r.id}" data-name="${esc(r.name)}">✎</a>` : ''}</td><td>${cell(r.id, 'before')}</td><td>${cell(r.id, 'after')}</td></tr>`).join('') || '<tr><td colspan="3" class="muted">No rooms yet. Add one: Server Room, IDF 2, Reception…</td></tr>'}
    </tbody></table>
    <h3>Notes</h3>
    <div class="notebox">
      <textarea id="noteText" rows="4" placeholder="Type, or hit 🎙 and talk. Rack 3 patch panel relabelled, client wants a quote for IDF 2…"></textarea>
      <div class="actions">
        <select id="noteRoom"><option value="">General (no room)</option>${s.rooms.map((r) => `<option value="${r.id}">${esc(r.name)}</option>`).join('')}</select>
        <button class="secondary" id="mic">🎙 Dictate</button>
        <button id="saveNote">Save note</button>
        <button class="secondary" id="cancelNote" hidden>Cancel edit</button>
      </div>
    </div>
    <div id="notes"></div>`;
  wireNotes(pid, s);

  $('#addRoom').onclick = async () => { const n = prompt('Room / location name'); if (n) { try { await post('/api/v1/rooms', { name: n, parent_id: s.id }); load(); } catch (err) { alert(err.message); } } };
  $('#toggleDone').onclick = async () => { await api(`/api/v1/projects/${pid}`, { method: 'PATCH', body: JSON.stringify({ name: p.name, status: p.status === 'done' ? 'active' : 'done' }) }); load(); };
  $('#detail').querySelectorAll('[data-room-rename]').forEach((a) => a.onclick = async () => {
    const n = prompt('New room name (photos get renamed too)', a.dataset.name);
    if (n && n !== a.dataset.name) { try { await api(`/api/v1/rooms/${a.dataset.roomRename}`, { method: 'PATCH', body: JSON.stringify({ name: n }) }); load(); } catch (err) { alert(err.message); } }
  });
  $('#detail').querySelectorAll('.del').forEach((a) => a.onclick = async (e) => {
    e.preventDefault();
    if (!confirm('Delete this photo? (It moves to the _Deleted folder on the server, just in case.)')) return;
    await api(`/api/photos/${a.dataset.photo}`, { method: 'DELETE' }); load();
  });
  $('#detail').querySelectorAll('.drop').forEach((d) => {
    d.querySelector('[data-upload]').onclick = () => { uploadTarget = d; $('#fileInput').click(); };
    d.addEventListener('dragover', (e) => { e.preventDefault(); d.classList.add('over'); });
    d.addEventListener('dragleave', () => d.classList.remove('over'));
    d.addEventListener('drop', (e) => { e.preventDefault(); d.classList.remove('over'); upload(d, e.dataTransfer.files); });
  });
}

let editingNote = null;
async function wireNotes(pid, site) {
  const rooms = Object.fromEntries(site.rooms.map((r) => [r.id, r.name]));
  const { notes } = await api(`/api/v1/projects/${pid}/notes`);
  $('#notes').innerHTML = notes.map((n) => `<div class="note" data-id="${n.id}">
      <div class="small muted">${esc(rooms[n.room_id] || 'General')} · ${esc(n.updated_at.slice(0, 16).replace('T', ' '))} · ${esc(n.source)}
        <a data-edit="${n.id}">edit</a> <a class="del" data-delnote="${n.id}">delete</a></div>
      <div class="notetext">${esc(n.text)}</div></div>`).join('') || '<p class="muted small">No notes yet.</p>';
  $('#notes').querySelectorAll('[data-edit]').forEach((a) => a.onclick = () => {
    const n = notes.find((x) => x.id === +a.dataset.edit);
    editingNote = n.id; $('#noteText').value = n.text; $('#noteRoom').value = n.room_id ?? '';
    $('#saveNote').textContent = 'Save changes'; $('#cancelNote').hidden = false; $('#noteText').focus();
  });
  $('#notes').querySelectorAll('[data-delnote]').forEach((a) => a.onclick = async () => {
    if (confirm('Delete this note?')) { await api(`/api/v1/notes/${a.dataset.delnote}`, { method: 'DELETE' }); wireNotes(pid, site); }
  });
  $('#cancelNote').onclick = () => { editingNote = null; $('#noteText').value = ''; $('#saveNote').textContent = 'Save note'; $('#cancelNote').hidden = true; };
  $('#saveNote').onclick = async () => {
    const text = $('#noteText').value.trim();
    if (!text) return;
    const body = JSON.stringify({ text, project_id: pid, room_id: $('#noteRoom').value ? +$('#noteRoom').value : null, source: 'web' });
    try {
      await api(editingNote ? `/api/v1/notes/${editingNote}` : '/api/v1/notes', { method: editingNote ? 'PATCH' : 'POST', body });
      $('#cancelNote').onclick(); wireNotes(pid, site);
    } catch (err) { alert(err.message); }
  };
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { $('#mic').title = 'This browser has no speech recognition (try Chrome or Edge)'; $('#mic').disabled = true; return; }
  let rec = null;
  $('#mic').onclick = () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.continuous = true; rec.interimResults = false; rec.lang = navigator.language || 'en-US';
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) {
        const t = e.results[i][0].transcript.trim();
        const box = $('#noteText');
        box.value = box.value ? box.value.trimEnd() + ' ' + t : t.charAt(0).toUpperCase() + t.slice(1);
      }
    };
    rec.onend = () => { rec = null; $('#mic').textContent = '🎙 Dictate'; };
    rec.onerror = (e) => { if (e.error === 'not-allowed') alert('Microphone blocked. Allow it in the address bar (needs https).'); };
    rec.start(); $('#mic').textContent = '⏹ Stop';
  };
}

async function upload(cellEl, files) {
  for (const f of files) {
    const fd = new FormData();
    fd.append('file', f);
    fd.append('phase', cellEl.dataset.phase);
    fd.append('project_id', current.projectId);
    if (cellEl.dataset.room) fd.append('room_id', cellEl.dataset.room);
    fd.append('source', 'web');
    try { await api('/api/v1/photos', { method: 'POST', body: fd }); } catch (err) { alert(`${f.name}: ${err.message}`); }
  }
  load();
}
$('#fileInput').addEventListener('change', (e) => { if (uploadTarget) upload(uploadTarget, e.target.files); e.target.value = ''; });

load();
