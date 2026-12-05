// Multi Barcode Scanner web UI. Vanilla JS, because node_modules is a cry for help.
const $ = (s) => document.querySelector(s);
const tbody = $('#grid tbody');
const EDITABLE = ['location', 'model', 'part_number', 'serial', 'mac', 'upc', 'notes'];
let items = [];
const selected = new Set();

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { 'content-type': 'application/json' }, ...opts });
  if (r.status === 401) { location.href = '/login'; throw new Error('logged out'); }
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

function esc(s) { return String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }

function params() {
  const p = new URLSearchParams();
  if ($('#batch').value) p.set('batch_id', $('#batch').value);
  if ($('#q').value.trim()) p.set('q', $('#q').value.trim());
  return p.toString();
}

async function load() {
  const data = await api('/api/items?' + params());
  items = data.items;
  const cur = $('#batch').value;
  $('#batch').innerHTML = '<option value="">All batches</option>' + data.batches.map((b) =>
    `<option value="${b.id}">#${b.id} · ${esc(b.created_at.slice(0, 16).replace('T', ' '))} · ${esc(b.source || '?')} · ${b.item_count} rows</option>`).join('');
  $('#batch').value = cur;
  render();
}

function render() {
  const dups = items.filter((i) => i.duplicate).length;
  $('#summary').textContent = `${items.length} row(s)` + (dups ? ` · ${dups} possible duplicate(s)` : '');
  tbody.innerHTML = items.map((it) => `
    <tr data-id="${it.id}" class="${it.duplicate ? 'dup' : ''}">
      <td><input type="checkbox" class="sel" ${selected.has(it.id) ? 'checked' : ''}></td>
      <td>${it.id} ${it.duplicate ? '<span class="dup">DUP</span>' : ''}</td>
      <td>${(it.photos || []).map((pid) => `<a href="/photos/${pid}" target="_blank"><img class="label" loading="lazy" src="/photos/${pid}/thumb"></a>`).join('')}</td>
      <td>${esc(it.created_at.slice(0, 16).replace('T', ' '))}</td>
      <td>${it.batch_id ?? ''}</td>
      <td class="small">${esc(it.project)}</td>
      <td class="small">${esc(it.room)}</td>
      ${['location', 'model', 'part_number', 'serial', 'mac', 'upc'].map((f) => `<td contenteditable data-f="${f}">${esc(it[f])}</td>`).join('')}
      <td class="other">${(it.other || []).map((o) => esc(`${o.label || o.kind || 'code'}: ${o.value}`)).join('<br>')}</td>
      <td contenteditable data-f="notes">${esc(it.notes)}</td>
    </tr>`).join('');
  $('#del').disabled = selected.size === 0;
}

tbody.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.matches('td[contenteditable]')) { e.preventDefault(); e.target.blur(); }
});

tbody.addEventListener('focusout', async (e) => {
  const td = e.target;
  if (!td.matches('td[contenteditable]')) return;
  const id = +td.closest('tr').dataset.id;
  const f = td.dataset.f;
  const it = items.find((x) => x.id === id);
  const val = td.textContent.trim();
  if (!it || it[f] === val) return;
  try {
    const upd = await api(`/api/items/${id}`, { method: 'PATCH', body: JSON.stringify({ [f]: val }) });
    Object.assign(it, upd);
    td.classList.add('saved');
    setTimeout(() => td.classList.remove('saved'), 900);
  } catch (err) { alert('Save failed: ' + err.message); td.textContent = it[f]; }
});

tbody.addEventListener('change', (e) => {
  if (!e.target.matches('.sel')) return;
  const id = +e.target.closest('tr').dataset.id;
  e.target.checked ? selected.add(id) : selected.delete(id);
  $('#del').disabled = selected.size === 0;
});

$('#all').addEventListener('change', (e) => {
  selected.clear();
  if (e.target.checked) items.forEach((i) => selected.add(i.id));
  render();
});

$('#del').onclick = async () => {
  if (!confirm(`Delete ${selected.size} row(s)? This is permanent, like most bad decisions.`)) return;
  await api('/api/items/delete', { method: 'POST', body: JSON.stringify({ ids: [...selected] }) });
  selected.clear(); $('#all').checked = false; load();
};

$('#add').onclick = async () => {
  await api('/api/items', { method: 'POST', body: JSON.stringify({ notes: 'added by hand' }) });
  load();
};

$('#export').onclick = () => { location.href = '/export.xlsx?' + params(); };

$('#pairBtn').onclick = async () => {
  const info = await api('/api/pair');
  $('#pairUrl').textContent = info.url;
  $('#pairImg').src = '/pair.svg?t=' + Date.now();
  $('#pair').showModal();
};

let t;
$('#q').addEventListener('input', () => { clearTimeout(t); t = setTimeout(load, 250); });
$('#batch').addEventListener('change', load);
setInterval(() => { if (!document.activeElement?.matches('td[contenteditable]')) load(); }, 10000);
load();
