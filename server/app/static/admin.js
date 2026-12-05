// Admin portal: users + access, paired phones, clients/sites/projects/rooms, sample data.
let TREE = [];
const loadTree = async () => { TREE = (await api('/api/v1/tree')).clients; };

async function show() {
  const tab = location.hash.slice(1) || 'users';
  $$('#tabs .tab').forEach((a) => a.classList.toggle('active', a.getAttribute('href') === '#' + tab));
  await loadTree();
  ({ users, phones, clients, sample, sharepoint, templates, inventory: inventoryTab, app: phoneApp }[tab] || users)();
}

// ---------------------------------------------------------------- users
async function users() {
  const { users } = await api('/api/admin/users');
  const pname = Object.fromEntries(TREE.flatMap((c) => c.sites.flatMap((s) => s.projects.map((p) => [p.id, `${c.name} › ${s.name} › ${p.name}`]))));
  const cname = Object.fromEntries(TREE.map((c) => [c.id, c.name]));
  $('#pane').innerHTML = `
    <div class="row"><p class="muted">Admins see and manage everything. Deployers only see the clients and projects you tick on their profile.</p>
      <button id="newUser">＋ New user</button></div>
    <table class="list"><thead><tr><th>User</th><th>Role</th><th>Access</th><th>Status</th><th></th></tr></thead><tbody>
    ${users.map((u) => `<tr class="${u.active ? '' : 'off'}">
      <td><b>${esc(u.username)}</b><div class="small muted">${esc(u.display_name)}</div></td>
      <td><span class="pill ${u.role}">${u.role}</span></td>
      <td class="small">${u.role === 'admin' ? 'Everything' : [...u.client_ids.map((id) => '🏷 ' + esc(cname[id] || '?') + ' (whole client)'), ...u.project_ids.map((id) => '📁 ' + esc(pname[id] || '?'))].join('<br>') || '<span class="muted">nothing yet</span>'}</td>
      <td class="small">${u.active ? (u.must_change ? '⏳ must change password' : '✓ active') : '⛔ disabled'}</td>
      <td class="nowrap"><button class="secondary small" data-edit="${u.id}">Edit</button>
        <button class="secondary small" data-pair="${u.id}" data-name="${esc(u.username)}">📱 Pair phone</button></td></tr>`).join('')}
    </tbody></table>`;
  $('#newUser').onclick = () => userDialog(null);
  $$('[data-edit]').forEach((b) => b.onclick = () => userDialog(users.find((u) => u.id === +b.dataset.edit)));
  $$('[data-pair]').forEach((b) => b.onclick = () => pairDialog(+b.dataset.pair, b.dataset.name));
}

function accessPicker(u) {
  const cids = new Set(u?.client_ids || []); const pids = new Set(u?.project_ids || []);
  return TREE.map((c) => `<details ${cids.has(c.id) || c.sites.some((s) => s.projects.some((p) => pids.has(p.id))) ? 'open' : ''}>
    <summary><label><input type="checkbox" name="client" value="${c.id}" ${cids.has(c.id) ? 'checked' : ''}> 🏷 <b>${esc(c.name)}</b> <span class="muted small">(whole client: all sites + projects, can add projects)</span></label></summary>
    ${c.sites.map((s) => `<div class="lvl"><span class="muted">🏢 ${esc(s.name)}</span>
      ${s.projects.map((p) => `<div class="lvl"><label><input type="checkbox" name="project" value="${p.id}" ${pids.has(p.id) ? 'checked' : ''}> 📁 ${esc(p.name)}</label></div>`).join('') || '<div class="lvl muted small">no projects</div>'}
    </div>`).join('')}</details>`).join('') || '<p class="muted">No clients yet.</p>';
}

function userDialog(u) {
  const d = $('#userDlg');
  d.innerHTML = `<form method="dialog" id="uf">
    <h2>${u ? 'Edit ' + esc(u.username) : 'New user'}</h2>
    ${u ? '' : '<label>Username <input name="username" required pattern="[A-Za-z0-9._-]+"></label>'}
    <label>Display name <input name="display_name" value="${esc(u?.display_name || '')}"></label>
    <label>Role <select name="role">
      <option value="deployer" ${u?.role !== 'admin' ? 'selected' : ''}>Deployer: only assigned clients/projects</option>
      <option value="admin" ${u?.role === 'admin' ? 'selected' : ''}>Admin: everything, including this portal</option></select></label>
    <label>${u ? 'Reset password to (leave empty to keep)' : 'Temporary password'} <input name="pw" type="text" ${u ? '' : 'required'} minlength="8" placeholder="8+ characters, they must change it at first login"></label>
    ${u ? `<label class="inline"><input type="checkbox" name="active" ${u.active ? 'checked' : ''}> Active (unticking also revokes their phones)</label>` : ''}
    <h3>Access (deployers)</h3><div class="access">${accessPicker(u)}</div>
    <div class="actions"><button value="save" id="saveUser">Save</button><button value="cancel" class="secondary" formnovalidate>Cancel</button></div></form>`;
  d.showModal();
  $('#saveUser', d).onclick = async (e) => {
    const f = $('#uf', d);
    if (!f.reportValidity()) { e.preventDefault(); return; }
    e.preventDefault();
    const val = (n) => f.elements[n]?.value;
    const body = {
      display_name: val('display_name'), role: val('role'),
      client_ids: $$('input[name=client]:checked', d).map((x) => +x.value),
      project_ids: $$('input[name=project]:checked', d).map((x) => +x.value),
    };
    try {
      if (u) {
        if (val('pw')) body.reset_password = val('pw');
        body.active = f.elements.active.checked;
        await patch(`/api/admin/users/${u.id}`, body);
      } else {
        await post('/api/admin/users', { ...body, username: val('username'), temp_password: val('pw') });
      }
      d.close(); users();
    } catch (err) { alert(err.message); }
  };
}

// ---------------------------------------------------------------- phones
let LATEST = null;
async function phones() {
  const [{ devices }, latest] = await Promise.all([api('/api/devices'), api('/api/v1/app/latest')]);
  LATEST = latest.version;
  $('#pane').innerHTML = `<p class="muted">Each phone gets its own key, tied to one user. Lost phone? Revoke it here and its key dies instantly.
      To pair a phone for someone, use 📱 on the Users tab.</p>
    <table class="list"><thead><tr><th>Phone</th><th>User</th><th>App</th><th>Paired</th><th>Last seen</th><th></th></tr></thead><tbody>
    ${devices.map((d) => `<tr class="${d.revoked ? 'off' : ''}"><td>${esc(d.name)}</td><td>${esc(d.username)}</td>
      <td class="small">${d.app_version ? esc(d.app_version) + (LATEST && d.app_version !== LATEST ? ' <span class="error">update!</span>' : '') : '?'}</td>
      <td class="small">${esc(d.created_at.slice(0, 16).replace('T', ' '))}</td><td class="small">${esc((d.last_seen || 'never').slice(0, 16).replace('T', ' '))}</td>
      <td>${d.revoked ? '⛔ revoked' : `<button class="danger small" data-rev="${d.id}">Revoke</button>`}</td></tr>`).join('')
      || '<tr><td colspan="6" class="muted">No phones paired yet.</td></tr>'}</tbody></table>`;
  $$('[data-rev]').forEach((b) => b.onclick = async () => {
    if (!confirm('Revoke this phone? It will need to be paired again.')) return;
    await post(`/api/devices/${b.dataset.rev}/revoke`, {}); phones();
  });
}

// ---------------------------------------------------------------- clients / sites / projects / rooms
async function clients() {
  $('#pane').innerHTML = `<div class="row"><p class="muted">Rename anything and its photo folders and file names follow. Rooms belong to a site, so every project there reuses them.</p>
    <button id="addClient">＋ Client</button></div>
    ${TREE.map((c) => `<details open class="tree"><summary><b>🏷 ${esc(c.name)}</b>
      ${act('clients', c.id, c.name)} <a data-add="sites" data-parent="${c.id}">＋ site</a></summary>
      ${c.sites.map((s) => `<div class="lvl"><b>🏢 ${esc(s.name)}</b> <span class="muted small">${esc(s.address)}</span>
        ${act('sites', s.id, s.name)} <a data-add="projects" data-parent="${s.id}">＋ project</a> <a data-add="rooms" data-parent="${s.id}">＋ room</a>
        ${s.projects.map((p) => `<div class="lvl">📁 ${esc(p.name)} <span class="muted small">${p.status}</span> ${act('projects', p.id, p.name)}</div>`).join('')}
        <div class="lvl small muted">Rooms: ${s.rooms.map((r) => `${esc(r.name)} ${act('rooms', r.id, r.name)}`).join(' · ') || 'none'}</div>
      </div>`).join('')}</details>`).join('') || '<p class="muted">No clients yet.</p>'}`;
  $('#addClient').onclick = () => add('clients', null);
  $$('[data-add]').forEach((a) => a.onclick = () => add(a.dataset.add, +a.dataset.parent));
  $$('[data-ren]').forEach((a) => a.onclick = async () => {
    const n = prompt('New name (photos get moved + renamed to match)', a.dataset.name);
    if (n && n !== a.dataset.name) { try { await patch(`/api/v1/${a.dataset.ren}/${a.dataset.id}`, { name: n }); show(); } catch (e) { alert(e.message); } }
  });
  $$('[data-delk]').forEach((a) => a.onclick = async () => {
    if (!confirm(`Delete "${a.dataset.name}" and everything under it? Photos are kept on disk in _Orphaned.`)) return;
    await api(`/api/v1/${a.dataset.delk}/${a.dataset.id}`, { method: 'DELETE' }); show();
  });
}
const act = (kind, id, name) => `<span class="mini"><a data-ren="${kind}" data-id="${id}" data-name="${esc(name)}">✎</a> <a class="del" data-delk="${kind}" data-id="${id}" data-name="${esc(name)}">✕</a></span>`;
async function add(kind, parent) {
  const what = { clients: 'Client name', sites: 'Site name (e.g. Head Office)', projects: 'Project name (e.g. 2026-12 Wi-Fi refresh)', rooms: 'Room / location (e.g. Server Room)' }[kind];
  const n = prompt(what); if (!n) return;
  const extra = kind === 'sites' ? (prompt('Address (optional)') || '') : '';
  try { await post(`/api/v1/${kind}`, { name: n, parent_id: parent, extra }); show(); } catch (e) { alert(e.message); }
}

// ---------------------------------------------------------------- checklist templates
async function templates() {
  const { templates: list } = await api('/api/v1/templates');
  $('#pane').innerHTML = `<div class="card wide"><h3>📋 Checklist templates</h3>
    <p>Reusable task lists, so every "AP install" starts with the same steps and nobody forgets the after photos.
       On a project's <b>✅ Tasks</b> tab (web or phone), pick a template and its tasks are added, optionally for one room.</p>
    <p class="muted small">One task per line. Changing a template doesn't touch projects that already used it.</p>
    <div class="actions"><button id="newTpl">＋ New template</button></div>
    <div id="tplEdit"></div>
    <table class="tpl"><thead><tr><th>Name</th><th>Tasks</th><th></th></tr></thead><tbody>
    ${list.map((t) => `<tr><td><b>${esc(t.name)}</b></td><td class="small">${t.tasks.length}: ${esc(t.tasks.slice(0, 3).join(' · '))}${t.tasks.length > 3 ? ' …' : ''}</td>
      <td class="nowrap"><button class="secondary small" data-edit="${t.id}">Edit</button> <button class="danger small" data-del="${t.id}">Delete</button></td></tr>`).join('')
      || '<tr><td colspan="3" class="muted">No templates yet.</td></tr>'}</tbody></table></div>`;
  const edit = (t) => {
    $('#tplEdit').innerHTML = `<div class="notebox"><input id="tplName" placeholder="Name, e.g. AP install" value="${esc(t?.name || '')}" maxlength="100">
      <textarea id="tplItems" rows="10" placeholder="One task per line">${esc(t ? t.tasks.join('\n') : '')}</textarea>
      <div class="actions"><button id="tplSave">${t ? 'Save changes' : 'Create template'}</button> <button class="secondary" id="tplCancel">Cancel</button></div></div>`;
    $('#tplCancel').onclick = () => { $('#tplEdit').innerHTML = ''; };
    $('#tplSave').onclick = async () => {
      const body = { name: $('#tplName').value, items: $('#tplItems').value };
      try { await api(t ? `/api/admin/templates/${t.id}` : '/api/admin/templates', { method: t ? 'PATCH' : 'POST', body: JSON.stringify(body) }); show(); }
      catch (e) { alert(e.message); }
    };
    $('#tplName').focus();
  };
  $('#newTpl').onclick = () => edit(null);
  $$('[data-edit]').forEach((b) => b.onclick = () => edit(list.find((t) => t.id === +b.dataset.edit)));
  $$('[data-del]').forEach((b) => b.onclick = async () => {
    const t = list.find((x) => x.id === +b.dataset.del);
    if (confirm(`Delete template "${t.name}"? Projects that used it keep their tasks.`)) { await api(`/api/admin/templates/${t.id}`, { method: 'DELETE' }); show(); }
  });
}

// ---------------------------------------------------------------- NetBox + ITFlow connection
async function inventoryTab() {
  const c = await api('/api/admin/inventory');
  const tokNote = (has, fromFile) => has ? (fromFile ? '✓ read from the mounted credential file' : '✓ saved (leave blank to keep)') : 'not set';
  $('#pane').innerHTML = `<div class="card wide"><h3>🔗 NetBox &amp; ITFlow</h3>
    <p>Send a project's scanned devices to <b>NetBox</b> (as DCIM devices) and/or <b>ITFlow</b> (as client assets).
       On a project page, admins get <b>🔗 Push to NetBox / ITFlow</b>: it shows a preview first, and matches by serial so nothing gets created twice.</p>
    <p class="muted small">Tokens are stored on the server only (never shown again here). The sample client is never pushed.</p>
    <h4>NetBox</h4>
    <label>URL <input id="nbUrl" value="${esc(c.netbox_url)}" placeholder="http://10.40.45.200:8000"></label>
    <label>API token <input id="nbTok" type="password" autocomplete="new-password" placeholder="${tokNote(c.netbox_has_token, c.netbox_token_from_file)}"></label>
    <label>Default device role (slug or name) <input id="nbRole" value="${esc(c.netbox_role)}" placeholder="access-point"></label>
    <label>Status for new devices <select id="nbStatus">${['active', 'planned', 'staged', 'inventory'].map((s) => `<option ${s === c.netbox_status ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
    <label>Manufacturer for new device types <input id="nbMan" value="${esc(c.netbox_manufacturer)}"></label>
    <label class="inline"><input type="checkbox" id="nbCreate" ${c.netbox_create_types === '1' ? 'checked' : ''}> Create missing device types (by scanned model)</label>
    <h4>ITFlow</h4>
    <label>URL <input id="itUrl" value="${esc(c.itflow_url)}" placeholder="http://10.40.45.200:8087"></label>
    <label>API key <input id="itKey" type="password" autocomplete="new-password" placeholder="${tokNote(c.itflow_has_key, c.itflow_key_from_file)}"></label>
    <label>Default asset type <select id="itType">${c.itflow_types.map((t) => `<option ${t === c.itflow_type ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select></label>
    <label>Status for new assets <input id="itStatus" value="${esc(c.itflow_status)}"></label>
    <div class="actions"><button id="invSave">Save</button><button class="secondary" id="invTest">Test connections</button></div>
    <pre id="invOut" class="small muted"></pre></div>`;
  $('#invSave').onclick = async () => {
    try {
      await post('/api/admin/inventory', {
        netbox_url: $('#nbUrl').value, netbox_token: $('#nbTok').value || null, netbox_role: $('#nbRole').value,
        netbox_status: $('#nbStatus').value, netbox_manufacturer: $('#nbMan').value, netbox_create_types: $('#nbCreate').checked,
        itflow_url: $('#itUrl').value, itflow_key: $('#itKey').value || null, itflow_type: $('#itType').value, itflow_status: $('#itStatus').value,
      });
      $('#invOut').textContent = 'Saved.'; setTimeout(show, 600);
    } catch (e) { $('#invOut').textContent = e.message; }
  };
  $('#invTest').onclick = async () => {
    $('#invOut').textContent = 'Testing…';
    const r = await post('/api/admin/inventory/test', {});
    $('#invOut').textContent = `NetBox: ${r.netbox}\nITFlow: ${r.itflow}`;
  };
}

// ---------------------------------------------------------------- sample data
async function sample() {
  const has = TREE.some((c) => c.name === 'Sample Co (demo)');
  $('#pane').innerHTML = `<div class="card wide"><h3>🧪 Sample data</h3>
    <p>Creates a clearly fake client <b>Sample Co (demo)</b> with two sites, three projects, rooms, scanned APs and switches (with label photos),
       before/after rack photos and notes. Perfect for poking around or showing a new deployer the ropes.</p>
    <p class="muted small">Removing it deletes only the sample client and its scans, photos and notes. Real clients are untouched.</p>
    <div class="actions">${has ? '<a class="btn" href="/">Go look at it</a><button class="danger" id="rm">Remove sample data</button>'
      : '<button id="load">Load sample data</button>'}</div></div>`;
  if ($('#load')) $('#load').onclick = async () => { $('#load').disabled = true; await post('/api/admin/sample', {}); show(); };
  if ($('#rm')) $('#rm').onclick = async () => { if (confirm('Remove the sample client and everything in it?')) { await api('/api/admin/sample', { method: 'DELETE' }); show(); } };
}

// ---------------------------------------------------------------- phone app updates
async function phoneApp() {
  const l = await api('/api/v1/app/latest');
  $('#pane').innerHTML = `<div class="card wide"><h3>📲 Phone app updates</h3>
    <p>Phones check this server for the newest app and show <b>✓ Up to date</b> or an <b>Update now</b> button in ⚙ Settings.
      The download comes from this server, so phones never need a GitHub login.</p>
    <p>${l.version ? `Offered to phones now: <b>${esc(l.version)}</b> <span class="muted small">(${(l.size / 1048576).toFixed(1)} MB, uploaded ${esc((l.uploaded_at || '').replace('T', ' '))})</span>`
      : '<b>No app uploaded yet.</b> Phones will say "can\'t check for updates" until you add one.'}</p>
    <h3>Upload a new version</h3>
    <ol class="small">
      <li>On this computer open <b>github.com/CyberPunkSpaceX/deployment-team-tools</b> → <b>Releases</b> (right side) → the top release → download the <code>.apk</code> under <b>Assets</b>.</li>
      <li>Pick that file below (keep its name, the version is read from it) and click <b>Upload</b>.</li>
    </ol>
    <form id="appf"><input type="file" name="file" accept=".apk" required>
      <div class="actions"><button id="appGo">Upload</button></div></form>
    <p class="small" id="appOut"></p></div>`;
  $('#appGo').onclick = async (e) => {
    e.preventDefault();
    const f = $('#appf input[type=file]').files[0];
    if (!f) return;
    $('#appOut').textContent = 'Uploading…'; $('#appGo').disabled = true;
    const fd = new FormData(); fd.append('file', f);
    const r = await fetch('/api/admin/app', { method: 'POST', body: fd });
    const j = await r.json().catch(() => ({}));
    if (r.ok) phoneApp(); else { $('#appOut').innerHTML = `<span class="error">${esc(j.detail || 'Upload failed')}</span>`; $('#appGo').disabled = false; }
  };
}

// ---------------------------------------------------------------- SharePoint mirror
async function sharepoint() {
  const c = await api('/api/admin/sharepoint');
  const st = c.status || {};
  const f = (k, label, ph = '', type = 'text') => `<label>${label} <input name="${k}" type="${type}" value="${esc(c[k] || '')}" placeholder="${esc(ph)}" autocomplete="off"></label>`;
  $('#pane').innerHTML = `<div class="card wide"><h3>☁ SharePoint mirror</h3>
    <p class="small">When this is on, every photo (renamed, in its Client / Site / Project / Room folder), the scans spreadsheet, the notes and the
      client report are copied to SharePoint about a minute after they change. Renames move files there too, deletes delete them.
      The server copy stays the master, so a SharePoint outage just means "catch up later".</p>
    <form id="spf">
      ${f('tenant_id', 'Directory (tenant) ID', 'xxxxxxxx-xxxx-…')}
      ${f('client_id', 'Application (client) ID', 'xxxxxxxx-xxxx-…')}
      <label>Client secret <input name="client_secret" type="password" autocomplete="new-password"
        placeholder="${c.has_secret ? '•••••••• saved (leave empty to keep)' : 'the secret VALUE, not its ID'}"></label>
      ${f('site_url', 'SharePoint site URL', 'https://yourcompany.sharepoint.com/sites/Deployments')}
      ${f('library', 'Document library', 'Documents')}
      ${f('folder', 'Folder inside the library', 'Deployment Team Tools')}
      <label class="inline"><input type="checkbox" name="enabled" ${c.enabled === '1' ? 'checked' : ''}> Mirror automatically</label>
      <div class="actions"><button id="spSave">Save</button><button type="button" class="secondary" id="spTest">Test connection</button>
        <button type="button" class="secondary" id="spSync">Sync now</button></div>
    </form>
    <p class="small" id="spOut"></p>
    <p class="small muted">Status: ${st.running ? '⏳ syncing…' : 'idle'} · last run ${esc(st.last_run || 'never')} · last clean run ${esc(st.last_ok || 'never')}
      · ${c.status.files || 0} file(s) tracked · ${st.uploaded || 0} uploaded / ${st.deleted || 0} removed since restart
      ${st.last_error ? `<br><span class="error">Last problem: ${esc(st.last_error)}</span>` : ''}</p>
    <details class="small"><summary><b>First time? How to get those IDs (5 minutes, needs a Microsoft 365 admin)</b></summary>
      <ol>
        <li>Go to <b>entra.microsoft.com</b> → <b>App registrations</b> (left menu, under <i>Applications</i> or <i>Entra ID</i>) → <b>＋ New registration</b>. Name it <i>Deployment Team Tools</i>, leave the rest, click <b>Register</b>.</li>
        <li>On its <b>Overview</b> page copy <b>Application (client) ID</b> and <b>Directory (tenant) ID</b> into the boxes above.</li>
        <li><b>Certificates &amp; secrets → ＋ New client secret</b> → 24 months → <b>Add</b>. Copy the <b>Value</b> right away (it's shown once) into <i>Client secret</i>.</li>
        <li><b>API permissions → ＋ Add a permission → Microsoft Graph → Application permissions</b> → tick <b>Sites.ReadWrite.All</b> → <b>Add permissions</b>,
          then click <b>Grant admin consent</b> and confirm (the status turns green).</li>
        <li>Open the SharePoint site you want, copy its address up to the site name (like <code>https://yourcompany.sharepoint.com/sites/Deployments</code>) into <i>SharePoint site URL</i>.</li>
        <li>Tick <b>Mirror automatically</b>, <b>Save</b>, then <b>Test connection</b>. Green? Hit <b>Sync now</b> and watch the folders appear.</li>
      </ol></details></div>`;
  const out = (m, bad) => { $('#spOut').innerHTML = `<span class="${bad ? 'error' : ''}">${esc(m)}</span>`; };
  $('#spSave').onclick = async (e) => {
    e.preventDefault();
    const fd = new FormData($('#spf'));
    const body = Object.fromEntries(['tenant_id', 'client_id', 'site_url', 'library', 'folder'].map((k) => [k, fd.get(k)]));
    body.enabled = !!fd.get('enabled');
    if (fd.get('client_secret')) body.client_secret = fd.get('client_secret');
    try { await post('/api/admin/sharepoint', body); await sharepoint(); out('Saved.'); } catch (err) { out(err.message, true); }
  };
  $('#spTest').onclick = async () => {
    out('Knocking on Microsoft\'s door…');
    try { const r = await post('/api/admin/sharepoint/test', {}); out(`✅ Connected to library "${r.library}" (${r.web_url}).`); } catch (err) { out(err.message, true); }
  };
  $('#spSync').onclick = async () => {
    try { await post('/api/admin/sharepoint/sync', {}); out('Sync started. Give it a minute, then reopen this tab for the status.'); } catch (err) { out(err.message, true); }
  };
}

(async () => { await topbar('admin'); show(); window.addEventListener('hashchange', show); })();
