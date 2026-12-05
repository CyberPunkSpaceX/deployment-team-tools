// Shared bits: API helper, escaping, top bar, phone pairing, scans table.
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let ME = null;

async function api(path, opts = {}) {
  const init = opts.body instanceof FormData ? opts : { headers: { 'content-type': 'application/json' }, ...opts };
  const r = await fetch(path, init);
  if (r.status === 401) { location.href = '/login'; throw new Error('logged out'); }
  if (r.status === 403 && (await r.clone().text()).includes('Change your password')) { location.href = '/change-password'; throw new Error('locked'); }
  if (!r.ok) { let m = await r.text(); try { m = JSON.parse(m).detail; } catch (_) {} throw new Error(typeof m === 'string' ? m : JSON.stringify(m)); }
  return r.json();
}
const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b) });
const patch = (p, b) => api(p, { method: 'PATCH', body: JSON.stringify(b) });

async function topbar(active) {
  ME = await api('/api/me');
  const link = (href, label, key) => `<a class="tab ${active === key ? 'active' : ''}" href="${href}">${label}</a>`;
  $('#top').innerHTML = `
    <a href="/" class="brand">▥ Deployment Team Tools</a>
    <nav class="actions">
      ${link('/', '🏠 Clients', 'home')}
      ${link('/scans', '▥ All my scans', 'scans')}
      ${ME.role === 'admin' ? link('/admin', '🛠 Admin portal', 'admin') : ''}
      <button class="secondary" id="pairMine">📱 Pair my phone</button>
      <span class="muted small">${esc(ME.username)} · ${esc(ME.role)}</span>
      ${link('/change-password', 'Password', 'pw')}
      <form method="post" action="/logout"><button class="secondary">Log out</button></form>
    </nav>`;
  $('#pairMine').onclick = () => pairDialog(null, ME.username);
  return ME;
}

// Android browsers only open the app via intent:// links; elsewhere keep dtt://.
const appLink = (dtt) => /Android/i.test(navigator.userAgent)
  ? dtt.replace(/^dtt:\/\//, 'intent://') + '#Intent;scheme=dtt;package=ca.cyberpunkx.mbs;S.browser_fallback_url='
    + encodeURIComponent(location.origin + '/pair-phone?noapp=1') + ';end' : dtt;

function pairDialog(userId, forName) {
  let d = $('#pairDlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'pairDlg'; document.body.appendChild(d); }
  d.innerHTML = `<h2>Pair a phone for ${esc(forName)}</h2>
    <p class="small">The phone will act as <b>${esc(forName)}</b> and see only what they can see.</p>
    <label>Phone name <input id="pairName" value="${esc(forName)}'s phone"></label>
    <div id="pairOut"></div>
    <div class="actions"><button id="pairGo">Create pairing QR</button><form method="dialog"><button class="secondary">Close</button></form></div>`;
  d.showModal();
  $('#pairGo', d).onclick = async () => {
    try {
      const r = await post('/api/pair', { name: $('#pairName', d).value, user_id: userId });
      $('#pairOut', d).innerHTML = `<div class="qr">${r.svg}</div>
        <p class="small"><b>Phone in your other hand?</b> In the app: <b>⚙ Settings → 📷 Scan pairing QR</b> and point it here
          (your normal camera works too: it opens a page with an <i>Open in app</i> button).</p>
        <p class="small">Camera being difficult? In the app: <b>⚙ Settings → Pair with a code</b>, server
          <code>${esc(r.url)}</code>, code:</p>
        <p class="paircode">${esc(r.code)}</p>
        <p class="small muted">The code works once, for 10 minutes.</p>
        <p><a class="btn" href="${esc(appLink(r.app_link))}">📱 Reading this on the phone itself? Open in app</a></p>
        <p class="small muted">Works for one phone, shown only now. Treat it like a password.<br>Server: <code>${esc(r.url)}</code></p>`;
      $('#pairGo', d).remove();
    } catch (e) { alert(e.message); }
  };
}

// ---------------------------------------------------------------- scans table
async function scansTable(el, params = {}, { title = '' } = {}) {
  const qs = () => new URLSearchParams(Object.entries({ ...params, q: $('.q', el)?.value || '' }).filter(([, v]) => v !== '' && v != null)).toString();
  el.innerHTML = `
    <div class="row">${title ? `<h3>${esc(title)}</h3>` : ''}
      <div class="actions">
        <input class="q" type="search" placeholder="Search serial, MAC, model…">
        <button class="exp">⬇ Export Excel</button>
        <button class="secondary lbl" title="Print labels for the selected rows (or all rows shown)">🏷 Labels</button>
        ${params.project_id ? '<button class="secondary addrow">＋ Add row</button>' : ''}
        <button class="danger del" disabled>🗑 Delete selected</button>
      </div></div>
    <p class="muted small sum"></p>
    <div class="tablewrap"><table class="grid"><thead><tr>
      <th><input type="checkbox" class="all"></th><th>ID</th><th>Photo</th><th>Scanned</th><th>Project</th><th>Room</th>
      <th>Model</th><th>Part #</th><th>Serial</th><th>MAC</th><th>UPC</th><th>Other codes</th><th>Notes</th><th>By</th>
    </tr></thead><tbody></tbody></table></div>
    <p class="muted small">Click a cell to edit; Enter saves. <span class="dup">DUP</span> = serial or MAC seen on another row.</p>`;
  let items = [];
  const selected = new Set();
  const tbody = $('tbody', el);
  const load = async () => {
    items = (await api('/api/items?' + qs())).items;
    const dups = items.filter((i) => i.duplicate).length;
    $('.sum', el).textContent = `${items.length} row(s)` + (dups ? ` · ⚠ ${dups} possible duplicate(s): hover DUP to see where else it was scanned` : '');
    tbody.innerHTML = items.map((it) => `
      <tr data-id="${it.id}" class="${it.duplicate ? 'dup' : ''}">
        <td><input type="checkbox" class="sel" ${selected.has(it.id) ? 'checked' : ''}></td>
        <td>${it.id} ${it.duplicate ? `<span class="dup" title="${esc((it.dup_seen || []).map((s) => `Also #${s.item_id}: ${s.where} (${s.when})`).join('\n') || 'Seen more than once')}">DUP</span>` : ''}</td>
        <td>${(it.photos || []).map((pid) => `<a href="/photos/${pid}" target="_blank"><img class="label" loading="lazy" src="/photos/${pid}/thumb"></a>`).join('')}</td>
        <td>${esc(it.created_at.slice(0, 16).replace('T', ' '))}</td>
        <td class="small">${esc(it.project)}</td><td class="small">${esc(it.room)}</td>
        ${['model', 'part_number', 'serial', 'mac', 'upc'].map((f) => `<td contenteditable data-f="${f}">${esc(it[f])}</td>`).join('')}
        <td class="other">${(it.other || []).map((o) => esc(`${o.label || o.kind || 'code'}: ${o.value}`)).join('<br>')}</td>
        <td contenteditable data-f="notes">${esc(it.notes)}</td>
        <td class="small">${esc(it.source)}</td>
      </tr>`).join('') || '<tr><td colspan="14" class="muted">No scans here yet. Point the phone at a box.</td></tr>';
    $('.del', el).disabled = selected.size === 0;
  };
  tbody.addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.matches('[contenteditable]')) { e.preventDefault(); e.target.blur(); } });
  tbody.addEventListener('focusout', async (e) => {
    const td = e.target; if (!td.matches('[contenteditable]')) return;
    const id = +td.closest('tr').dataset.id; const f = td.dataset.f; const it = items.find((x) => x.id === id); const v = td.textContent.trim();
    if (!it || it[f] === v) return;
    try { Object.assign(it, await patch(`/api/items/${id}`, { [f]: v })); td.classList.add('saved'); setTimeout(() => td.classList.remove('saved'), 900); }
    catch (err) { alert('Save failed: ' + err.message); td.textContent = it[f]; }
  });
  tbody.addEventListener('change', (e) => {
    if (!e.target.matches('.sel')) return;
    const id = +e.target.closest('tr').dataset.id; e.target.checked ? selected.add(id) : selected.delete(id);
    $('.del', el).disabled = selected.size === 0;
  });
  $('.lbl', el).onclick = () => labelDialog({ ...params, q: $('.q', el).value }, [...selected], items.length);
  $('.all', el).onchange = (e) => { selected.clear(); if (e.target.checked) items.forEach((i) => selected.add(i.id)); load(); };
  $('.del', el).onclick = async () => {
    if (!confirm(`Delete ${selected.size} row(s)? Permanent, like most bad decisions.`)) return;
    await post('/api/items/delete', { ids: [...selected] }); selected.clear(); load();
  };
  $('.exp', el).onclick = () => { location.href = '/export.xlsx?' + qs(); };
  if ($('.addrow', el)) $('.addrow', el).onclick = async () => { await post('/api/items', { project_id: params.project_id }); load(); };
  let t; $('.q', el).addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 250); });
  await load();
  return load;
}

// ---------------------------------------------------------------- label printing
async function labelDialog(params, ids, total) {
  const { layouts } = await api('/api/labels/layouts');
  let d = $('#lblDlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'lblDlg'; document.body.appendChild(d); }
  d.innerHTML = `<h3>🏷 Print ${ids.length || total} label(s)${ids.length ? ' (selected rows)' : ' (all rows)'}</h3>
    <div class="signform">
      <label>Label stock <select id="lblLayout">${layouts.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}</select></label>
      <label>Top line (optional) <input id="lblHeader" maxlength="60" placeholder="e.g. client name or asset tag prefix"></label>
      <label>Skip labels already used on the first sheet <input id="lblSkip" type="number" min="0" max="29" value="0"></label>
      <label class="inline"><input type="checkbox" id="lblQr" checked> QR code (serial + MAC + model)</label>
      <label class="inline"><input type="checkbox" id="lblOutline"> Draw outlines (test print on plain paper first)</label>
    </div>
    <p class="muted small">Print at <b>100% / actual size</b>, not "fit to page". Room shows on each label when the scan has one.</p>
    <div class="actions"><button id="lblGo">Open PDF</button><form method="dialog"><button class="secondary">Close</button></form></div>`;
  d.showModal();
  $('#lblGo').onclick = () => {
    const q = new URLSearchParams({ layout: $('#lblLayout').value, header: $('#lblHeader').value, skip: $('#lblSkip').value || 0,
      qr: $('#lblQr').checked ? 1 : 0, outline: $('#lblOutline').checked ? 1 : 0 });
    if (ids.length) q.set('ids', ids.join(','));
    if (params.project_id) q.set('project_id', params.project_id);
    if (params.site_id) q.set('site_id', params.site_id);
    if (params.q && !ids.length) q.set('q', params.q);
    window.open('/labels.pdf?' + q.toString(), '_blank');
  };
}
