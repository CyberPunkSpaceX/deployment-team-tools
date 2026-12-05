// Admin portal: users + access, paired phones, clients/sites/projects/rooms, sample data.
let TREE = [];
const loadTree = async () => { TREE = (await api('/api/v1/tree')).clients; };

async function show() {
  const tab = location.hash.slice(1) || 'users';
  $$('#tabs .tab').forEach((a) => a.classList.toggle('active', a.getAttribute('href') === '#' + tab));
  await loadTree();
  ({ users, phones, clients, sample }[tab] || users)();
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
async function phones() {
  const { devices } = await api('/api/devices');
  $('#pane').innerHTML = `<p class="muted">Each phone gets its own key, tied to one user. Lost phone? Revoke it here and its key dies instantly.
      To pair a phone for someone, use 📱 on the Users tab.</p>
    <table class="list"><thead><tr><th>Phone</th><th>User</th><th>Paired</th><th>Last seen</th><th></th></tr></thead><tbody>
    ${devices.map((d) => `<tr class="${d.revoked ? 'off' : ''}"><td>${esc(d.name)}</td><td>${esc(d.username)}</td>
      <td class="small">${esc(d.created_at.slice(0, 16).replace('T', ' '))}</td><td class="small">${esc((d.last_seen || 'never').slice(0, 16).replace('T', ' '))}</td>
      <td>${d.revoked ? '⛔ revoked' : `<button class="danger small" data-rev="${d.id}">Revoke</button>`}</td></tr>`).join('')
      || '<tr><td colspan="5" class="muted">No phones paired yet.</td></tr>'}</tbody></table>`;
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

(async () => { await topbar('admin'); show(); window.addEventListener('hashchange', show); })();
