// Workspace: one project (rooms + photos, scans, notes) or a site's Global view.
const QS = new URLSearchParams(location.search);
const PID = +QS.get('project') || null;
const SID = +QS.get('site') || null;
let TREE = [], CLIENT, SITE, PROJECT, uploadTarget = null;

function find() {
  for (const c of TREE) for (const s of c.sites) {
    if (SID && s.id === SID) { CLIENT = c; SITE = s; }
    for (const p of s.projects) if (PID && p.id === PID) { CLIENT = c; SITE = s; PROJECT = p; }
  }
}

function tabs(list, active) {
  $('#tabs').innerHTML = list.map(([k, label]) => `<a class="tab ${k === active ? 'active' : ''}" href="#${k}">${label}</a>`).join('');
}

async function show() {
  const tab = location.hash.slice(1) || (PROJECT ? 'photos' : 'projects');
  if (PROJECT) {
    tabs([['photos', '📷 Rooms & photos'], ['scans', '▥ Scans'], ['notes', '📝 Notes']], tab);
    if (tab === 'scans') return scansTable($('#pane'), { project_id: PID });
    if (tab === 'notes') return notesPane(PID);
    return photosPane();
  }
  tabs([['projects', '📁 Projects'], ['scans', '▥ All scans at this site'], ['notes', '📝 All notes']], tab);
  if (tab === 'scans') return scansTable($('#pane'), { site_id: SID });
  const ov = await api(`/api/v1/sites/${SID}/overview`);
  if (tab === 'notes') {
    $('#pane').innerHTML = ov.notes.map((n) => `<div class="note"><div class="small muted">${esc(n.project)} · ${esc(roomName(n.room_id))} · ${esc(n.updated_at.slice(0, 16).replace('T', ' '))} · ${esc(n.source)}</div>
      <div class="notetext">${esc(n.text)}</div></div>`).join('') || '<p class="muted">No notes at this site yet.</p>';
    return;
  }
  $('#pane').innerHTML = `<div class="cards">${ov.projects.map((p) => `<a class="card" href="/work?project=${p.id}"><div class="ico">📁</div><b>${esc(p.name)}</b>
    <span class="muted small">${p.photo_count} photo(s)${p.status === 'done' ? ' · ✓ done' : ''}</span></a>`).join('') || '<p class="muted">No projects yet.</p>'}</div>`;
}

const roomName = (id) => SITE.rooms.find((r) => r.id === id)?.name || 'General';

async function photosPane() {
  const { photos } = await api(`/api/v1/projects/${PID}/photos`);
  const rooms = [...SITE.rooms];
  const ids = new Set(rooms.map((r) => r.id));
  if (photos.some((ph) => ph.phase !== 'label' && !ids.has(ph.room_id))) rooms.push({ id: null, name: 'General (no room)' });
  const cell = (rid, phase) => {
    const list = photos.filter((ph) => ph.phase === phase && ph.room_id === rid);
    return `<div class="drop" data-room="${rid ?? ''}" data-phase="${phase}">
      <div class="thumbs">${list.map((ph) => `<figure><a href="/photos/${ph.id}" target="_blank"><img loading="lazy" src="/photos/${ph.id}/thumb" title="${esc(ph.filename)}"></a>
        ${ph.note ? `<div class="phnote">📌 ${esc(ph.note)}</div>` : ''}
        <figcaption>${esc(ph.filename)} <a class="cap" data-cap="${ph.id}" title="${ph.note ? 'Edit note' : 'Add a note for the client report'}">✎ note</a>
          <a class="del" data-photo="${ph.id}" title="Delete">✕</a></figcaption></figure>`).join('')}</div>
      <button class="secondary small" data-upload>＋ ${phase === 'before' ? 'Before' : 'After'}</button></div>`;
  };
  $('#pane').innerHTML = `
    <p class="small muted">Files land in <code>${esc(CLIENT.name)}/${esc(SITE.name)}/${esc(PROJECT.name)}/&lt;Room&gt;/</code> as
      <code>${esc(CLIENT.name)} - ${esc(SITE.name)} - ${esc(PROJECT.name)} - &lt;Room&gt; - Before - 001.jpg</code>. Drag photos onto a cell to upload.</p>
    <table class="rooms"><thead><tr><th>Room <button class="secondary small" id="addRoom">＋ Room</button></th><th>Before</th><th>After</th></tr></thead><tbody>
      ${rooms.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${cell(r.id, 'before')}</td><td>${cell(r.id, 'after')}</td></tr>`).join('')
        || '<tr><td colspan="3" class="muted">No rooms yet. Add one: Server Room, IDF 2, Reception…</td></tr>'}
    </tbody></table>`;
  $('#addRoom').onclick = async () => {
    const n = prompt('Room / location name'); if (!n) return;
    try { await post('/api/v1/rooms', { name: n, parent_id: SITE.id }); await reload(); } catch (e) { alert(e.message); }
  };
  $$('.cap', $('#pane')).forEach((a) => a.onclick = async (e) => {
    e.preventDefault();
    const ph = photos.find((x) => x.id === +a.dataset.cap);
    const n = prompt('Note for this photo (shows under it in the client report). Empty = remove.', ph?.note || '');
    if (n === null) return;
    await patch(`/api/photos/${a.dataset.cap}`, { note: n }); photosPane();
  });
  $$('.del', $('#pane')).forEach((a) => a.onclick = async (e) => {
    e.preventDefault();
    if (!confirm('Delete this photo? (It moves to the _Deleted folder on the server, just in case.)')) return;
    await api(`/api/photos/${a.dataset.photo}`, { method: 'DELETE' }); photosPane();
  });
  $$('.drop', $('#pane')).forEach((d) => {
    $('[data-upload]', d).onclick = () => { uploadTarget = d; $('#fileInput').click(); };
    d.addEventListener('dragover', (e) => { e.preventDefault(); d.classList.add('over'); });
    d.addEventListener('dragleave', () => d.classList.remove('over'));
    d.addEventListener('drop', (e) => { e.preventDefault(); d.classList.remove('over'); upload(d, e.dataTransfer.files); });
  });
}

async function upload(cellEl, files) {
  for (const f of files) {
    const fd = new FormData();
    fd.append('file', f); fd.append('phase', cellEl.dataset.phase); fd.append('project_id', PID);
    if (cellEl.dataset.room) fd.append('room_id', cellEl.dataset.room);
    fd.append('source', 'web');
    try { await api('/api/v1/photos', { method: 'POST', body: fd }); } catch (err) { alert(`${f.name}: ${err.message}`); }
  }
  photosPane();
}
$('#fileInput').addEventListener('change', (e) => { if (uploadTarget) upload(uploadTarget, e.target.files); e.target.value = ''; });

let editingNote = null;
async function notesPane(pid) {
  $('#pane').innerHTML = `
    <div class="notebox">
      <textarea id="noteText" rows="4" placeholder="Type, or hit 🎙 and talk. Rack 3 patch panel relabelled, client wants a quote for IDF 2…"></textarea>
      <div class="actions">
        <select id="noteRoom"><option value="">General (no room)</option>${SITE.rooms.map((r) => `<option value="${r.id}">${esc(r.name)}</option>`).join('')}</select>
        <button class="secondary" id="mic">🎙 Dictate</button><button id="saveNote">Save note</button>
        <button class="secondary" id="cancelNote" hidden>Cancel edit</button>
      </div></div><div id="notes"></div>`;
  const { notes } = await api(`/api/v1/projects/${pid}/notes`);
  $('#notes').innerHTML = notes.map((n) => `<div class="note"><div class="small muted">${esc(roomName(n.room_id))} · ${esc(n.updated_at.slice(0, 16).replace('T', ' '))} · ${esc(n.source)}
      <a data-edit="${n.id}">edit</a> <a class="del" data-delnote="${n.id}">delete</a></div><div class="notetext">${esc(n.text)}</div></div>`).join('')
    || '<p class="muted small">No notes yet.</p>';
  $$('[data-edit]').forEach((a) => a.onclick = () => {
    const n = notes.find((x) => x.id === +a.dataset.edit);
    editingNote = n.id; $('#noteText').value = n.text; $('#noteRoom').value = n.room_id ?? '';
    $('#saveNote').textContent = 'Save changes'; $('#cancelNote').hidden = false; $('#noteText').focus();
  });
  $$('[data-delnote]').forEach((a) => a.onclick = async () => {
    if (confirm('Delete this note?')) { await api(`/api/v1/notes/${a.dataset.delnote}`, { method: 'DELETE' }); notesPane(pid); }
  });
  $('#cancelNote').onclick = () => { editingNote = null; $('#noteText').value = ''; $('#saveNote').textContent = 'Save note'; $('#cancelNote').hidden = true; };
  $('#saveNote').onclick = async () => {
    const text = $('#noteText').value.trim(); if (!text) return;
    const body = JSON.stringify({ text, project_id: pid, room_id: $('#noteRoom').value ? +$('#noteRoom').value : null, source: 'web' });
    try { await api(editingNote ? `/api/v1/notes/${editingNote}` : '/api/v1/notes', { method: editingNote ? 'PATCH' : 'POST', body }); editingNote = null; notesPane(pid); }
    catch (err) { alert(err.message); }
  };
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { $('#mic').title = 'This browser has no speech recognition (try Chrome or Edge, over https)'; $('#mic').disabled = true; return; }
  let rec = null;
  $('#mic').onclick = () => {
    if (rec) { rec.stop(); return; }
    rec = new SR(); rec.continuous = true; rec.lang = navigator.language || 'en-US';
    rec.onresult = (e) => {
      for (let i = e.resultIndex; i < e.results.length; i++) if (e.results[i].isFinal) {
        const t = e.results[i][0].transcript.trim(); const box = $('#noteText');
        box.value = box.value ? box.value.trimEnd() + ' ' + t : t.charAt(0).toUpperCase() + t.slice(1);
      }
    };
    rec.onend = () => { rec = null; $('#mic').textContent = '🎙 Dictate'; };
    rec.onerror = (e) => { if (e.error === 'not-allowed') alert('Microphone blocked. Allow it in the address bar (needs https).'); };
    rec.start(); $('#mic').textContent = '⏹ Stop';
  };
}

async function reload() { TREE = (await api('/api/v1/tree')).clients; find(); header(); show(); }

function header() {
  if (!SITE) { $('#title').textContent = 'Not found (or not yours)'; $('#pane').innerHTML = '<p><a href="/">← back to clients</a></p>'; return false; }
  $('#crumbs').innerHTML = `<a href="/">Clients</a> › <a href="/#c=${CLIENT.id}">${esc(CLIENT.name)}</a> › <a href="/#c=${CLIENT.id}&s=${SITE.id}">${esc(SITE.name)}</a> › <span>${PROJECT ? esc(PROJECT.name) : '🌐 Global'}</span>`;
  $('#title').textContent = PROJECT ? PROJECT.name : `🌐 ${SITE.name} — all projects`;
  $('#sub').textContent = `${CLIENT.name} · ${SITE.name}${SITE.address ? ' · ' + SITE.address : ''}${PROJECT?.status === 'done' ? ' · ✓ done' : ''}`;
  $('#acts').innerHTML = PROJECT ? `
    <a class="btn" href="/projects/${PID}/report" target="_blank">📄 Client report</a>
    <a class="btn secondary" href="/projects/${PID}/photos.zip">⬇ Photos zip</a>
    <a class="btn secondary" href="/export.xlsx?project_id=${PID}">⬇ Scans Excel</a>
    <button class="secondary" id="toggleDone">${PROJECT.status === 'done' ? '↺ Reopen' : '✓ Mark done'}</button>`
    : `<a class="btn secondary" href="/export.xlsx?site_id=${SID}">⬇ Site scans Excel</a>`;
  if ($('#toggleDone')) $('#toggleDone').onclick = async () => { await patch(`/api/v1/projects/${PID}`, { name: PROJECT.name, status: PROJECT.status === 'done' ? 'active' : 'done' }); reload(); };
  return true;
}

(async () => {
  await topbar('home');
  TREE = (await api('/api/v1/tree')).clients; find();
  if (header()) show();
  window.addEventListener('hashchange', show);
})();
