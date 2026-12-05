// Pick Client → pick Site → Global (everything at the site) or one Project.
let TREE = [];

function route() {
  const h = new URLSearchParams(location.hash.slice(1));
  const cid = +h.get('c'); const sid = +h.get('s');
  const client = TREE.find((c) => c.id === cid);
  const site = client?.sites.find((s) => s.id === sid);
  const crumbs = [`<a href="#">Clients</a>`];
  if (client) crumbs.push(`<a href="#c=${client.id}">${esc(client.name)}</a>`);
  if (site) crumbs.push(`<span>${esc(site.name)}</span>`);
  $('#crumbs').innerHTML = crumbs.join(' › ');

  if (site) {
    $('#title').textContent = `${client.name} · ${site.name}`;
    $('#hint').textContent = 'Work across every project at this site, or pick one project.';
    $('#cards').innerHTML = `
      <a class="card big global" href="/work?site=${site.id}"><div class="ico">🌐</div><b>Global</b>
        <span class="muted small">All projects, scans and notes at ${esc(site.name)} combined</span></a>
      ${site.projects.map((p) => `<a class="card big" href="/work?project=${p.id}"><div class="ico">📁</div><b>${esc(p.name)}</b>
        <span class="muted small">${p.photo_count} photo(s)${p.status === 'done' ? ' · ✓ done' : ''}</span></a>`).join('')}
      ${site.projects.length ? '' : '<p class="muted">No projects here yet.' + (ME.role === 'admin' ? ' Create one in the Admin portal.' : '') + '</p>'}`;
  } else if (client) {
    $('#title').textContent = client.name;
    $('#hint').textContent = 'Pick a site.';
    $('#cards').innerHTML = client.sites.map((s) => `<a class="card" href="#c=${client.id}&s=${s.id}"><div class="ico">🏢</div><b>${esc(s.name)}</b>
      <span class="muted small">${esc(s.address || '')}</span><span class="muted small">${s.projects.length} project(s) · ${s.rooms.length} room(s)</span></a>`).join('')
      || '<p class="muted">No sites for this client yet.</p>';
  } else {
    $('#title').textContent = 'Pick a client';
    $('#hint').textContent = ME.role === 'admin' ? 'Clients, sites, projects and users live in the 🛠 Admin portal.' : 'These are the clients assigned to you.';
    $('#cards').innerHTML = TREE.map((c) => `<a class="card" href="#c=${c.id}"><div class="ico">🏷</div><b>${esc(c.name)}</b>
      <span class="muted small">${c.sites.length} site(s) · ${c.sites.reduce((n, s) => n + s.projects.length, 0)} project(s)</span></a>`).join('')
      || `<p class="muted">${ME.role === 'admin' ? 'No clients yet. Add one in the <a href="/admin">Admin portal</a>, or load the sample data there to take it for a spin.' : 'Nothing assigned to you yet. Ask an admin to give you a client or project.'}</p>`;
  }
}

(async () => {
  await topbar('home');
  TREE = (await api('/api/v1/tree')).clients;
  if (new URLSearchParams(location.search).get('changed')) alert('Password changed. Welcome in.');
  route();
  window.addEventListener('hashchange', route);
})();
