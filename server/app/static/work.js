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
  const tab = location.hash.slice(1) || (PROJECT ? 'tasks' : 'projects');
  if (PROJECT) {
    const n = PROJECT.open_tasks || 0;
    tabs([['tasks', `✅ Tasks & notes${n ? ` (${n} open)` : ''}`], ['photos', '📷 Rooms & photos'], ['scans', '▥ Scans'], ['time', '⏱ Time & travel'], ['notes', '📝 All notes']], tab);
    if (tab === 'scans') return scansTable($('#pane'), { project_id: PID });
    if (tab === 'time') return timePane();
    if (tab === 'notes') return notesPane(PID);
    if (tab === 'photos') return photosPane();
    return tasksPane();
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
    <span class="muted small">${p.photo_count} photo(s)${p.open_tasks ? ` · ${p.open_tasks} task(s) open` : ''}${p.status === 'done' ? ' · ✓ done' : ''}</span></a>`).join('') || '<p class="muted">No projects yet.</p>'}</div>`;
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
          <a class="cap" data-mk="${ph.id}" title="Draw arrows and circles on this photo">✏ mark up${ph.marked_up ? ' ✓' : ''}</a>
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
  $$('[data-mk]', $('#pane')).forEach((a) => a.onclick = (e) => {
    e.preventDefault(); markupDialog(photos.find((x) => x.id === +a.dataset.mk));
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
// ---------------------------------------------------------------- tasks + project notes (the landing tab)
const today = () => new Date().toISOString().slice(0, 10);
async function tasksPane() {
  const [{ tasks }, { notes }, { photos }, { templates }] = await Promise.all([
    api(`/api/v1/projects/${PID}/tasks`), api(`/api/v1/projects/${PID}/notes`), api(`/api/v1/projects/${PID}/photos`),
    api('/api/v1/templates')]);
  const ph = Object.fromEntries(photos.map((p) => [p.id, p]));
  const open = tasks.filter((t) => !t.done), done = tasks.filter((t) => t.done);
  const roomOpts = (sel) => `<option value="">No room</option>${SITE.rooms.map((r) => `<option value="${r.id}" ${r.id === sel ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}`;
  const photoOpts = (t) => `<option value="">No proof photo</option>${photos.filter((p) => p.phase !== 'label').map((p) =>
    `<option value="${p.id}" ${p.id === t.photo_id ? 'selected' : ''}>${esc(p.filename)}</option>`).join('')}`;
  const row = (t) => {
    const late = !t.done && t.due_date && t.due_date < today();
    const meta = [t.room_id ? '📍 ' + esc(roomName(t.room_id)) : '', t.assignee ? '👤 ' + esc(t.assignee) : '',
      t.due_date && !t.done ? `<span class="${late ? 'late' : ''}">📅 ${esc(t.due_date)}${late ? ' (late)' : ''}</span>` : '',
      t.done ? `✓ ${esc(t.done_at.slice(0, 10))} by ${esc(t.done_by)}` : ''].filter(Boolean).join(' · ');
    const proof = t.photo_id && ph[t.photo_id] ? `<a href="/photos/${t.photo_id}" target="_blank"><img class="proof" src="/photos/${t.photo_id}/thumb" title="Proof photo"></a>` : '';
    return `<div class="task ${t.done ? 'done' : ''}" data-id="${t.id}">
      <input type="checkbox" class="tick" ${t.done ? 'checked' : ''} title="${t.done ? 'Reopen' : 'Mark done'}">
      <div class="tbody"><div class="ttitle">${esc(t.title)}</div>${t.details ? `<div class="tdet">${esc(t.details)}</div>` : ''}
        <div class="small muted">${meta} <a class="tedit">edit</a> <a class="del tdel">delete</a></div></div>${proof}</div>`;
  };
  const pinned = notes.filter((n) => !n.room_id).slice(0, 3);
  $('#pane').innerHTML = `<div class="split">
    <div>
      <form id="newTask" class="taskform">
        <input name="title" placeholder="New task, e.g. Mount AP in Room 101" required maxlength="300">
        <select name="room_id">${roomOpts(null)}</select>
        <input name="assignee" placeholder="Who" maxlength="100" list="people">
        <input name="due_date" type="date" title="Due date (optional)">
        <button>＋ Add</button>
      </form>
      ${templates.length ? `<div class="tplbar ${tasks.length ? '' : 'big'}">📋 ${tasks.length ? 'Add tasks from a template' : 'Start from a checklist template'}:
        <select id="tplPick">${templates.map((t) => `<option value="${t.id}">${esc(t.name)} (${t.tasks.length})</option>`).join('')}</select>
        <select id="tplRoom">${roomOpts(null).replace('No room', 'Whole project')}</select>
        <button class="secondary small" id="tplApply">Add</button></div>` : ''}
      <datalist id="people">${[...new Set(tasks.map((t) => t.assignee).filter(Boolean))].map((a) => `<option value="${esc(a)}">`).join('')}</datalist>
      <h3>To do (${open.length})</h3>${open.map(row).join('') || '<p class="muted small">Nothing open. Suspicious, but congrats.</p>'}
      ${done.length ? `<h3>Done (${done.length})</h3>${done.map(row).join('')}` : ''}
      <p class="muted small">Done and open tasks both show in the 📄 Client report. Tip: on the phone, "Done with photo" attaches proof.</p>
    </div>
    <aside class="pinned"><h3>📝 Project notes</h3>
      <textarea id="quickNote" rows="3" placeholder="Quick note for the whole project…"></textarea>
      <button class="secondary small" id="saveQuick">Save note</button>
      ${pinned.map((n) => `<div class="note"><div class="small muted">${esc(n.updated_at.slice(0, 16).replace('T', ' '))} · ${esc(n.source)}</div><div class="notetext">${esc(n.text)}</div></div>`).join('')
        || '<p class="muted small">No project notes yet.</p>'}
      <a href="#notes" class="small">All notes (${notes.length}), incl. room notes →</a>
    </aside></div>`;
  const refresh = async () => { TREE = (await api('/api/v1/tree')).clients; find(); show(); };
  $('#newTask').onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    try {
      await post('/api/v1/tasks', { project_id: PID, title: f.get('title'), room_id: f.get('room_id') ? +f.get('room_id') : null,
        assignee: f.get('assignee'), due_date: f.get('due_date') });
      refresh();
    } catch (err) { alert(err.message); }
  };
  $$('.task').forEach((el) => {
    const id = +el.dataset.id, t = tasks.find((x) => x.id === id);
    $('.tick', el).onchange = async (e) => { await patch(`/api/v1/tasks/${id}`, { done: e.target.checked }); refresh(); };
    $('.tdel', el).onclick = async () => { if (confirm(`Delete task "${t.title}"?`)) { await api(`/api/v1/tasks/${id}`, { method: 'DELETE' }); refresh(); } };
    $('.tedit', el).onclick = () => {
      $('.tbody', el).innerHTML = `<form class="taskedit">
        <input name="title" value="${esc(t.title)}" required maxlength="300">
        <textarea name="details" rows="2" placeholder="Details">${esc(t.details)}</textarea>
        <div class="row"><select name="room_id">${roomOpts(t.room_id)}</select>
        <input name="assignee" value="${esc(t.assignee)}" placeholder="Who" list="people">
        <input name="due_date" type="date" value="${esc(t.due_date)}">
        <select name="photo_id">${photoOpts(t)}</select></div>
        <button>Save</button> <button type="button" class="secondary cancel">Cancel</button></form>`;
      $('.cancel', el).onclick = () => show();
      $('form', el).onsubmit = async (e) => {
        e.preventDefault(); const f = new FormData(e.target);
        try {
          await patch(`/api/v1/tasks/${id}`, { title: f.get('title'), details: f.get('details'), assignee: f.get('assignee'),
            due_date: f.get('due_date'), room_id: f.get('room_id') ? +f.get('room_id') : null, photo_id: f.get('photo_id') ? +f.get('photo_id') : null });
          refresh();
        } catch (err) { alert(err.message); }
      };
    };
  });
  if ($('#tplApply')) $('#tplApply').onclick = async () => {
    try {
      const r = await post(`/api/v1/projects/${PID}/apply-template`, { template_id: +$('#tplPick').value, room_id: $('#tplRoom').value ? +$('#tplRoom').value : null });
      if (r.skipped) alert(`Added ${r.added} task(s); ${r.skipped} were already on the list.`);
      refresh();
    } catch (err) { alert(err.message); }
  };
  $('#saveQuick').onclick = async () => {
    const text = $('#quickNote').value.trim(); if (!text) return;
    try { await post('/api/v1/notes', { text, project_id: PID, room_id: null, source: 'web' }); show(); } catch (err) { alert(err.message); }
  };
}

// ---------------------------------------------------------------- time on site + travel
const localDay = () => { const d = new Date(); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); };
const hm = (m) => `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
let timeTick = null;
async function timePane() {
  clearInterval(timeTick);
  const [{ entries, totals }, { running }] = await Promise.all([api(`/api/v1/projects/${PID}/time`), api('/api/v1/me/timer')]);
  const mine = running && running.project_id === PID ? running : null;
  const elsewhere = running && !mine ? running : null;
  const clock = (e) => `<span class="clock" data-start="${esc(e.started_at)}">${hm(e.minutes)}</span>`;
  $('#pane').innerHTML = `
    <div class="tbox">
      <div><b>${hm(totals.work_minutes)}</b><span>on site</span></div>
      <div><b>${hm(totals.travel_minutes)}</b><span>travel</span></div>
      <div><b>${totals.km} km</b><span>driven</span></div>
      <a class="btn secondary" href="/projects/${PID}/time.xlsx">⬇ Timesheet Excel</a>
    </div>
    <div class="timer">
      ${mine ? `<div class="running">${mine.kind === 'travel' ? '🚗 Travelling' : '🛠 On site'} for ${clock(mine)}
          ${mine.kind === 'travel' ? `<input id="odoEnd" type="number" step="0.1" placeholder="Odometer now${mine.odo_start != null ? ` (start ${mine.odo_start})` : ''}">
          <input id="kmStop" type="number" step="0.1" placeholder="…or km driven">` : ''}
          <button class="danger" id="stop">⏹ Stop</button></div>`
        : `${elsewhere ? `<p class="muted small">⏱ Your timer is running on <b>${esc(elsewhere.project || 'another project')}</b>. Starting here stops that one.</p>` : ''}
          <button id="startWork">▶ Start on-site timer</button>
          <button class="secondary" id="startTravel">🚗 Start travel timer</button>
          <input id="odoStart" type="number" step="0.1" placeholder="Odometer (optional)">`}
    </div>
    <details class="manual"><summary>＋ Add time or km by hand</summary>
      <form id="addTime" class="taskform">
        <select name="kind"><option value="work">On site</option><option value="travel">Travel</option></select>
        <input name="day" type="date" value="${localDay()}">
        <input name="hours" type="number" min="0" max="24" step="0.25" placeholder="Hours, e.g. 1.5">
        <input name="km" type="number" min="0" step="0.1" placeholder="Km">
        <input name="note" placeholder="Note (optional)" maxlength="1000">
        <button>Add</button></form></details>
    <table class="tpl"><thead><tr><th>Date</th><th>Type</th><th>Who</th><th>Time</th><th>Km</th><th>Note</th><th></th></tr></thead><tbody>
    ${entries.map((e) => `<tr><td>${esc(e.day)}</td><td>${e.kind === 'travel' ? '🚗 Travel' : '🛠 On site'}</td><td>${esc(e.username)}</td>
      <td>${e.running ? clock(e) + ' ⏱' : hm(e.minutes)}</td><td>${e.km || ''}</td><td>${esc(e.note)}</td>
      <td class="nowrap">${e.running ? '' : `<a class="tedit" data-id="${e.id}">edit</a>`} <a class="del" data-del="${e.id}">delete</a></td></tr>`).join('')
      || '<tr><td colspan="7" class="muted">No time logged yet. The meter is not running, for once.</td></tr>'}</tbody></table>
    <p class="muted small">One timer per person: starting a new one stops the old. Totals also appear in the 📄 Client report (there's a link there to hide them).</p>`;
  timeTick = setInterval(() => $$('.clock').forEach((c) => { c.textContent = hm(Math.round((Date.now() - Date.parse(c.dataset.start)) / 60000)); }), 15000);
  const num = (id) => ($(id)?.value ? +$(id).value : null);
  const start = async (kind) => {
    try { await post(`/api/v1/projects/${PID}/timer`, { kind, day: localDay(), odo_start: num('#odoStart') }); timePane(); } catch (e) { alert(e.message); }
  };
  if ($('#startWork')) { $('#startWork').onclick = () => start('work'); $('#startTravel').onclick = () => start('travel'); }
  if ($('#stop')) $('#stop').onclick = async () => {
    try { await post(`/api/v1/time/${mine.id}/stop`, { odo_end: num('#odoEnd'), km: num('#kmStop') }); timePane(); } catch (e) { alert(e.message); }
  };
  $('#addTime').onsubmit = async (ev) => {
    ev.preventDefault(); const f = new FormData(ev.target);
    try {
      await post('/api/v1/time', { project_id: PID, kind: f.get('kind'), day: f.get('day'), minutes: Math.round((+f.get('hours') || 0) * 60),
        km: +f.get('km') || 0, note: f.get('note') });
      timePane();
    } catch (e) { alert(e.message); }
  };
  $$('[data-del]').forEach((a) => a.onclick = async () => { if (confirm('Delete this time entry?')) { await api(`/api/v1/time/${a.dataset.del}`, { method: 'DELETE' }); timePane(); } });
  $$('.tedit[data-id]').forEach((a) => a.onclick = async () => {
    const e = entries.find((x) => x.id === +a.dataset.id);
    const h = prompt('Hours', (e.minutes / 60).toFixed(2)); if (h === null) return;
    const km = prompt('Km', e.km || 0); if (km === null) return;
    const note = prompt('Note', e.note); if (note === null) return;
    try { await patch(`/api/v1/time/${e.id}`, { minutes: Math.round(+h * 60), km: +km || 0, note }); timePane(); } catch (err) { alert(err.message); }
  });
}

// ---------------------------------------------------------------- photo markup: arrows, circles, boxes, pen
function markupDialog(ph) {
  let d = $('#mkDlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'mkDlg'; document.body.appendChild(d); }
  d.innerHTML = `<div class="mkbar">
      <b>✏ ${esc(ph.filename)}</b>
      <span class="tools">${[['arrow', '➜ Arrow'], ['circle', '◯ Circle'], ['box', '▭ Box'], ['pen', '✎ Pen']].map(([k, l]) =>
        `<button class="secondary small tool" data-tool="${k}">${l}</button>`).join('')}</span>
      <span class="colors">${['#ef4444', '#f59e0b', '#22d3ee', '#ffffff'].map((c) => `<button class="swatch" data-color="${c}" style="background:${c}"></button>`).join('')}</span>
      <button class="secondary small" id="mkUndo">↶ Undo</button>
      ${ph.marked_up ? '<button class="secondary small" id="mkReset" title="Put the original photo back">Restore original</button>' : ''}
    </div>
    <div class="mkwrap"><canvas id="mkCv"></canvas></div>
    <div class="actions"><button id="mkSave">Save markup</button><form method="dialog"><button class="secondary">Cancel</button></form>
      <span class="muted small">The original is kept. Marked-up photos show in the report, zip and SharePoint.</span></div>`;
  d.showModal();
  const cv = $('#mkCv'), ctx = cv.getContext('2d'), img = new Image();
  let tool = 'arrow', color = '#ef4444', cur = null;
  const shapes = [];
  const pick = () => {
    $$('.tool', d).forEach((b) => b.classList.toggle('on', b.dataset.tool === tool));
    $$('.swatch', d).forEach((b) => b.classList.toggle('on', b.dataset.color === color));
  };
  $$('.tool', d).forEach((b) => { b.onclick = () => { tool = b.dataset.tool; pick(); }; });
  $$('.swatch', d).forEach((b) => { b.onclick = () => { color = b.dataset.color; pick(); }; });
  pick();
  const lw = () => Math.max(4, Math.round(cv.width / 160));
  const draw = (s) => {
    ctx.strokeStyle = s.color; ctx.fillStyle = s.color; ctx.lineWidth = lw(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    ctx.shadowColor = 'rgba(0,0,0,.6)'; ctx.shadowBlur = lw();
    const a = s.pts[0], b = s.pts[s.pts.length - 1];
    ctx.beginPath();
    if (s.tool === 'pen') { s.pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke(); }
    else if (s.tool === 'box') { ctx.strokeRect(a[0], a[1], b[0] - a[0], b[1] - a[1]); }
    else if (s.tool === 'circle') {
      ctx.ellipse((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, Math.abs(b[0] - a[0]) / 2 || 1, Math.abs(b[1] - a[1]) / 2 || 1, 0, 0, 2 * Math.PI);
      ctx.stroke();
    } else {
      ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      const ang = Math.atan2(b[1] - a[1], b[0] - a[0]), h = lw() * 4.5;
      ctx.beginPath(); ctx.moveTo(b[0], b[1]);
      ctx.lineTo(b[0] - h * Math.cos(ang - 0.45), b[1] - h * Math.sin(ang - 0.45));
      ctx.lineTo(b[0] - h * Math.cos(ang + 0.45), b[1] - h * Math.sin(ang + 0.45));
      ctx.closePath(); ctx.fill();
    }
    ctx.shadowBlur = 0;
  };
  const redraw = () => { ctx.drawImage(img, 0, 0, cv.width, cv.height); shapes.forEach(draw); if (cur) draw(cur); };
  img.onload = () => {
    const s = Math.min(1, 2400 / Math.max(img.naturalWidth, img.naturalHeight));
    cv.width = Math.round(img.naturalWidth * s); cv.height = Math.round(img.naturalHeight * s); redraw();
  };
  img.src = `/photos/${ph.id}/original?t=${Date.now()}`;   // always draw on the clean original
  const pos = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
  cv.onpointerdown = (e) => { cv.setPointerCapture(e.pointerId); cur = { tool, color, pts: [pos(e)] }; };
  cv.onpointermove = (e) => { if (!cur) return; if (tool === 'pen') cur.pts.push(pos(e)); else cur.pts[1] = pos(e); redraw(); };
  cv.onpointerup = () => { if (cur && cur.pts.length > 1) shapes.push(cur); cur = null; redraw(); };
  $('#mkUndo').onclick = () => { shapes.pop(); redraw(); };
  if ($('#mkReset')) $('#mkReset').onclick = async () => {
    if (!confirm('Remove all markup and restore the original photo?')) return;
    await api(`/api/photos/${ph.id}/markup`, { method: 'DELETE' }); d.close(); photosPane();
  };
  $('#mkSave').onclick = async () => {
    if (!shapes.length) return alert('Nothing drawn yet. Point at something!');
    $('#mkSave').disabled = true;
    const blob = await new Promise((r) => cv.toBlob(r, 'image/jpeg', 0.9));
    const fd = new FormData(); fd.append('file', blob, 'markup.jpg');
    const r = await fetch(`/api/photos/${ph.id}/markup`, { method: 'POST', body: fd });
    if (!r.ok) { $('#mkSave').disabled = false; return alert('Save failed: ' + (await r.text())); }
    d.close(); photosPane();
  };
}

// ---------------------------------------------------------------- push scans to NetBox / ITFlow (admins)
async function pushDialog() {
  let d = $('#pushDlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'pushDlg'; document.body.appendChild(d); }
  d.innerHTML = `<h3>🔗 Push scans: ${esc(PROJECT.name)}</h3>
    <div class="actions"><label class="inline"><input type="radio" name="tgt" value="netbox" checked> NetBox</label>
      <label class="inline"><input type="radio" name="tgt" value="itflow"> ITFlow</label></div>
    <div id="pushOpts" class="signform"><p class="muted small">Loading…</p></div>
    <div id="pushPlan"></div>
    <div class="actions"><button class="secondary" id="pushPrev">Preview</button><button id="pushGo" disabled>Push</button>
      <form method="dialog"><button class="secondary">Close</button></form></div>`;
  d.showModal();
  const tgt = () => $('input[name=tgt]:checked', d).value;
  const body = (dry) => (tgt() === 'netbox'
    ? { project_id: PID, target: 'netbox', netbox_site_id: +$('#nbSite').value, netbox_role_id: +$('#nbRole').value, dry_run: dry }
    : { project_id: PID, target: 'itflow', itflow_client_id: +$('#itClient').value, itflow_type: $('#itType').value, dry_run: dry });
  const loadOpts = async () => {
    $('#pushGo').disabled = true; $('#pushPlan').innerHTML = '';
    try {
      const o = await api(`/api/inventory/options?project_id=${PID}&target=${tgt()}`);
      $('#pushOpts').innerHTML = tgt() === 'netbox'
        ? `<label>NetBox site <select id="nbSite"><option value="">Pick…</option>${o.sites.map((s) => `<option value="${s.id}" ${s.id === o.site_id ? 'selected' : ''}>${esc(s.name)}</option>`).join('')}</select></label>
           <label>Device role <select id="nbRole"><option value="">Pick…</option>${o.roles.map((r) => `<option value="${r.id}" ${r.id === o.role_id ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}</select></label>`
        : `<label>ITFlow client <select id="itClient"><option value="">Pick…</option>${o.clients.map((c) => `<option value="${c.id}" ${c.id === o.client_id ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}</select></label>
           <label>Asset type <select id="itType">${o.types.map((t) => `<option ${t === o.type ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>`;
    } catch (e) { $('#pushOpts').innerHTML = `<p class="err">${esc(e.message)}</p><p class="small"><a href="/admin#inventory">Set up NetBox / ITFlow →</a></p>`; }
  };
  const icon = { create: '＋ will create', created: '✅ created', exists: '↔ already there', skip: '– skipped', failed: '⚠ failed' };
  const show = (r) => {
    $('#pushPlan').innerHTML = `<p><b>${Object.entries(r.counts).map(([k, v]) => `${v} ${icon[k] || k}`).join(' · ')}</b></p>
      <div class="tablewrap"><table class="tpl"><thead><tr><th>Serial</th><th>Model</th><th>Room</th><th>Result</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr><td>${esc(x.serial || x.mac)}</td><td>${esc(x.model)}</td><td>${esc(x.room)}</td>
        <td>${icon[x.action] || x.action}${x.why ? ` <span class="muted small">${esc(x.why)}</span>` : ''}${x.url ? ` <a href="${esc(x.url)}" target="_blank">open</a>` : ''}</td></tr>`).join('')}
      </tbody></table></div>`;
    $('#pushGo').disabled = !r.dry_run || !r.counts.create;
  };
  $$('input[name=tgt]', d).forEach((r) => { r.onchange = loadOpts; });
  $('#pushPrev').onclick = async () => { try { show(await post('/api/inventory/push', body(true))); } catch (e) { alert(e.message); } };
  $('#pushGo').onclick = async () => {
    if (!confirm(`Create these in ${tgt() === 'netbox' ? 'NetBox' : 'ITFlow'}? (Deleting them later is on you.)`)) return;
    $('#pushGo').disabled = true;
    try { show(await post('/api/inventory/push', body(false))); } catch (e) { alert(e.message); }
  };
  loadOpts();
}

// ---------------------------------------------------------------- client sign-off (finger, stylus or mouse)
function signDialog() {
  let d = $('#signDlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'signDlg'; document.body.appendChild(d); }
  d.innerHTML = `<h3>✍ Client sign-off: ${esc(PROJECT.name)}</h3>
    <p class="muted small">Hand the screen to the client. They sign below to accept the work; it goes at the end of the 📄 Client report.</p>
    <canvas id="sigPad" width="700" height="220"></canvas>
    <div class="actions"><button class="secondary small" id="sigClear">Clear</button></div>
    <div class="signform">
      <input id="sigName" placeholder="Client's name" maxlength="120">
      <input id="sigTitle" placeholder="Title (optional), e.g. IT Manager" maxlength="120">
      <textarea id="sigComment" rows="2" placeholder="Comment (optional)" maxlength="2000"></textarea>
      <label class="inline"><input type="checkbox" id="sigDone" ${PROJECT.status === 'done' ? '' : 'checked'}> Mark the project done</label>
    </div>
    <div class="actions"><button id="sigSave">Save signature</button><form method="dialog"><button class="secondary">Cancel</button></form></div>`;
  d.showModal();
  const cv = $('#sigPad'), ctx = cv.getContext('2d');
  ctx.lineWidth = 3; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = '#111';
  let drawing = false, inked = false;
  const pos = (e) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
  cv.onpointerdown = (e) => { drawing = true; cv.setPointerCapture(e.pointerId); ctx.beginPath(); ctx.moveTo(...pos(e)); };
  cv.onpointermove = (e) => { if (!drawing) return; ctx.lineTo(...pos(e)); ctx.stroke(); inked = true; };
  cv.onpointerup = cv.onpointercancel = () => { drawing = false; };
  $('#sigClear').onclick = () => { ctx.clearRect(0, 0, cv.width, cv.height); inked = false; };
  $('#sigSave').onclick = async () => {
    if (!inked) return alert('No signature yet. A blank line is not legally binding, even in IT.');
    if (!$('#sigName').value.trim()) return alert("Type the client's name.");
    try {
      await post(`/api/v1/projects/${PID}/signoffs`, { name: $('#sigName').value, title: $('#sigTitle').value, comment: $('#sigComment').value,
        image: cv.toDataURL('image/png'), mark_done: $('#sigDone').checked });
      d.close(); reload();
    } catch (e) { alert(e.message); }
  };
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
    <button class="secondary" id="signBtn">✍ Client sign-off</button>
    ${ME.role === 'admin' ? '<button class="secondary" id="pushBtn">🔗 Push to NetBox / ITFlow</button>' : ''}
    <button class="secondary" id="toggleDone">${PROJECT.status === 'done' ? '↺ Reopen' : '✓ Mark done'}</button>`
    : `<a class="btn secondary" href="/export.xlsx?site_id=${SID}">⬇ Site scans Excel</a>`;
  if ($('#signBtn')) $('#signBtn').onclick = signDialog;
  if ($('#pushBtn')) $('#pushBtn').onclick = pushDialog;
  if (PROJECT) api(`/api/v1/projects/${PID}/signoffs`).then(({ signoffs }) => {
    const s = signoffs[0];
    if (s) $('#sub').innerHTML += ` · <span class="signed" title="${esc(s.comment)}">✍ Signed off by ${esc(s.name)} on ${esc(s.signed_at.slice(0, 10))}</span>`;
  });
  if ($('#toggleDone')) $('#toggleDone').onclick = async () => { await patch(`/api/v1/projects/${PID}`, { name: PROJECT.name, status: PROJECT.status === 'done' ? 'active' : 'done' }); reload(); };
  return true;
}

(async () => {
  await topbar('home');
  TREE = (await api('/api/v1/tree')).clients; find();
  if (header()) show();
  window.addEventListener('hashchange', show);
})();
