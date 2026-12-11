// Oro uosto vidinės sistemos klientinė dalis. Visa komunikacija su serveriu - per REST API (/api/...).
const $ = (s, el = document) => el.querySelector(s);
const view = $('#view');
let token = localStorage.getItem('token');
let me = JSON.parse(localStorage.getItem('me') || 'null');
let boardTimer = null;

const STATUS_LT = {
  scheduled: 'Pagal planą', delayed: 'Vėluoja', boarding: 'Įlaipinama', gate_closed: 'Vartai uždaryti',
  departed: 'Išskrido', approaching: 'Artėja', landed: 'Nusileido', cancelled: 'Atšauktas',
  planned: 'Suplanuota', in_progress: 'Vyksta', completed: 'Baigta',
};
const DEPT_LT = {
  flight_crew: 'Skrydžio įgula', ground_handling: 'Antžeminis aptarnavimas', operations: 'Operacijos',
  security: 'Saugumas', retail: 'Prekyba', administration: 'Administracija',
};
const ROLE_LT = { captain: 'Kapitonas', first_officer: 'Antrasis pilotas', cabin_crew: 'Palydovas',
  ground_handler: 'Krovėjas', gate_agent: 'Vartų agentas' };

// ---------- pagalbinės ----------
async function api(path, opts = {}) {
  const res = await fetch('/api' + path, {
    method: opts.method || 'GET',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && path !== '/auth/login') { logout(); throw new Error('Sesija baigėsi'); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || data);
    throw new Error(msg);
  }
  return data;
}
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const toDate = s => s ? new Date(/[zZ+]/.test(s.slice(10)) ? s : s + 'Z') : null;
const fmtTime = s => s ? toDate(s).toLocaleTimeString('lt-LT', { hour: '2-digit', minute: '2-digit' }) : '';
const fmtDT = s => s ? toDate(s).toLocaleString('lt-LT', { dateStyle: 'short', timeStyle: 'short' }) : '';
const fmtDate = s => s ? String(s).slice(0, 10) : '';
const today = () => new Date().toISOString().slice(0, 10);
const badge = st => `<span class="badge st-${esc(st)}">${esc(STATUS_LT[st] || st)}</span>`;
const num = (v, d = 0) => (v ?? 0).toLocaleString('lt-LT', { maximumFractionDigits: d });
const cacheTag = c => `<span class="pill" title="Duomenys iš Redis cache?">${c ? 'cache HIT' : 'cache MISS'}</span>`;

function toast(msg, err = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast' + (err ? ' err' : '');
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.add('hidden'), 4000);
}
async function act(fn, okMsg) {
  try { const r = await fn(); if (okMsg) toast(okMsg); return r; } catch (e) { toast(e.message, true); throw e; }
}
function openModal(html) { $('#modal-body').innerHTML = html; $('#modal').classList.remove('hidden'); }
function closeModal() { $('#modal').classList.add('hidden'); }
$('#modal').addEventListener('click', e => { if (e.target.id === 'modal') closeModal(); });

// ---------- prisijungimas ----------
function showApp() {
  $('#login').classList.add('hidden'); $('#app').classList.remove('hidden');
  $('#whoami').textContent = `${me.full_name} (${me.role})`;
  route();
}
function logout() {
  if (token) fetch('/api/auth/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + token } });
  token = null; localStorage.removeItem('token'); localStorage.removeItem('me');
  $('#app').classList.add('hidden'); $('#login').classList.remove('hidden');
}
$('#login-form').addEventListener('submit', async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    const r = await api('/auth/login', { method: 'POST', body: { username: f.get('username'), password: f.get('password') } });
    token = r.token; me = r.user;
    localStorage.setItem('token', token); localStorage.setItem('me', JSON.stringify(me));
    showApp();
  } catch (err) { $('#login-error').textContent = err.message; }
});
$('#logout').addEventListener('click', logout);

// ---------- maršrutizavimas ----------
const views = {};
function route() {
  clearInterval(boardTimer);
  const name = location.hash.slice(1) || 'dashboard';
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.dataset.view === name));
  view.innerHTML = '<p class="muted">Kraunama...</p>';
  (views[name] || views.dashboard)().catch(e => { view.innerHTML = `<p class="error">${esc(e.message)}</p>`; });
}
document.querySelectorAll('#nav a').forEach(a => a.addEventListener('click', () => { location.hash = a.dataset.view; }));
window.addEventListener('hashchange', route);

// ---------- Suvestinė ----------
views.dashboard = async () => {
  const d = await api('/reports/dashboard');
  const dep = d.flights_today.departure, arr = d.flights_today.arrival;
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
  const tile = (v, l) => `<div class="tile"><div class="v">${v}</div><div class="l">${l}</div></div>`;
  view.innerHTML = `
    <h1>Šiandienos suvestinė ${cacheTag(d.cached)}</h1>
    <div class="tiles">
      ${tile(sum(dep), 'Išvykimų šiandien')}
      ${tile(sum(arr), 'Atvykimų šiandien')}
      ${tile((dep.delayed || 0) + (arr.delayed || 0), 'Šiuo metu vėluoja')}
      ${tile((dep.cancelled || 0) + (arr.cancelled || 0), 'Atšaukta šiandien')}
      ${tile(d.flights_without_gate_24h, 'Reisų be vartų (24 val.)')}
      ${tile(d.employees_on_duty, 'Darbuotojų pamainoje')}
      ${tile(d.certifications_expiring_30d, 'Baigiasi sertifikatai (30 d.)')}
      ${tile(num(d.security_passengers_today), 'Keleivių per saugumą šiandien')}
      ${tile(num(d.sales_today.revenue, 2) + ' €', 'Pardavimai šiandien')}
      ${tile(d.active_sessions, 'Aktyvių sesijų (Redis)')}
      ${tile(d.cache.hit_rate_pct + ' %', `Cache pataikymai (${d.cache.hits}/${d.cache.hits + d.cache.misses})`)}
    </div>
    <div class="grid">
      <div class="card"><h2>Išvykimai pagal būseną</h2>${statusTable(dep)}</div>
      <div class="card"><h2>Atvykimai pagal būseną</h2>${statusTable(arr)}</div>
    </div>`;
};
const statusTable = o => `<table>${Object.entries(o).map(([k, v]) => `<tr><td>${badge(k)}</td><td class="num">${v}</td></tr>`).join('') || '<tr><td class="muted">Nėra</td></tr>'}</table>`;

// ---------- Švieslentė ----------
views.board = async () => {
  let dir = 'departure';
  const render = async () => {
    const b = await api('/board?direction=' + dir);
    $('#board-body').innerHTML = `
      <div class="small" style="color:#8aa3bd;margin-bottom:8px">Atnaujinta ${fmtTime(b.generated_at)} ${cacheTag(b.cached)}</div>
      <table><tr><th>Laikas</th><th>Reisas</th><th>${dir === 'departure' ? 'Į' : 'Iš'}</th><th>Terminalas</th><th>Vartai</th><th>Būsena</th></tr>
      ${b.flights.map(f => `<tr><td>${fmtTime(f.scheduled_time)}${f.estimated_time && f.status !== 'departed' && f.status !== 'landed' ? ' → ' + fmtTime(f.estimated_time) : ''}</td>
        <td>${esc(f.flight_number)}</td><td>${esc(f.other_city)} (${esc(f.other_airport)})</td><td>${esc(f.terminal_code || '')}</td>
        <td>${esc(f.gate_code || '—')}</td><td>${badge(f.status)}</td></tr>`).join('')}</table>`;
  };
  view.innerHTML = `<div class="toolbar"><h1 style="margin:0">Švieslentė</h1>
      <button id="b-dep">Išvykimai</button><button id="b-arr" class="secondary">Atvykimai</button>
      <span class="muted small">Atsinaujina kas 15 s. Duomenys laikomi Redis cache 60 s ir išvalomi pasikeitus reisui.</span></div>
    <div class="board" id="board-body"></div>`;
  $('#b-dep').onclick = () => { dir = 'departure'; $('#b-dep').className = ''; $('#b-arr').className = 'secondary'; render(); };
  $('#b-arr').onclick = () => { dir = 'arrival'; $('#b-arr').className = ''; $('#b-dep').className = 'secondary'; render(); };
  await render();
  boardTimer = setInterval(render, 15000);
};

// ---------- Reisai ----------
views.flights = async () => {
  view.innerHTML = `<h1>Reisai</h1>
    <div class="toolbar">
      <input type="date" id="f-day" value="${today()}">
      <select id="f-dir"><option value="">Visi</option><option value="departure">Išvykimai</option><option value="arrival">Atvykimai</option></select>
      <input id="f-q" placeholder="Reisas arba miestas">
      <button id="f-go">Rodyti</button>
    </div><div class="card" id="f-list"></div>`;
  const load = async () => {
    const p = new URLSearchParams({ day: $('#f-day').value });
    if ($('#f-dir').value) p.set('direction', $('#f-dir').value);
    if ($('#f-q').value) p.set('q', $('#f-q').value);
    const rows = await api('/flights?' + p);
    $('#f-list').innerHTML = `<p class="muted small">${rows.length} reisų. Paspauskite eilutę - valdymas.</p>
      <table><tr><th>Laikas</th><th>Reisas</th><th>Kryptis</th><th>Miestas</th><th>Orlaivis</th><th>Vartai</th><th class="num">Įgula</th><th>Būsena</th></tr>
      ${rows.map(f => `<tr class="click" data-id="${f.id}"><td>${fmtTime(f.scheduled_time)}${f.estimated_time ? ' → ' + fmtTime(f.estimated_time) : ''}</td>
        <td><b>${esc(f.flight_number)}</b></td><td>${f.direction === 'departure' ? 'Išvykimas' : 'Atvykimas'}</td>
        <td>${esc(f.other_city)}</td><td>${esc(f.aircraft_registration || '—')} <span class="muted">${esc(f.aircraft_model || '')}</span></td>
        <td>${f.gate_code ? esc(f.terminal_code + ' / ' + f.gate_code) : '<span class="error">nepriskirti</span>'}</td>
        <td class="num">${f.crew.length}</td><td>${badge(f.status)}</td></tr>`).join('')}</table>`;
    document.querySelectorAll('#f-list tr.click').forEach(tr => tr.onclick = () => flightModal(tr.dataset.id, load));
  };
  $('#f-go').onclick = load;
  $('#f-q').onkeydown = e => { if (e.key === 'Enter') load(); };
  await load();
};

async function flightModal(id, onChange) {
  const [f, gates] = await Promise.all([api('/flights/' + id), api('/gates?status=open')]);
  const fleet = await api('/aircraft?airline_id=' + f.airline_id);
  const statuses = f.direction === 'departure'
    ? ['scheduled', 'delayed', 'boarding', 'gate_closed', 'departed', 'cancelled']
    : ['scheduled', 'delayed', 'approaching', 'landed', 'cancelled'];
  openModal(`
    <div class="toolbar"><h2 style="margin:0">${esc(f.flight_number)} · ${esc(f.airline.name)}</h2>${badge(f.status)}
      <button class="secondary" style="margin-left:auto" onclick="closeModal()">Uždaryti</button></div>
    <p>${f.direction === 'departure' ? 'Išvykimas į' : 'Atvykimas iš'} <b>${esc(f.other_city)} (${esc(f.other_airport)})</b>,
      planuota ${fmtDT(f.scheduled_time)}${f.estimated_time ? ', numatoma ' + fmtDT(f.estimated_time) : ''}${f.actual_time ? ', faktiškai ' + fmtDT(f.actual_time) : ''}.
      Keleivių: ${f.passengers_expected}. Vartai: <b>${esc(f.gate_code || 'nepriskirti')}</b> · Orlaivis: <b>${esc(f.aircraft_registration || 'nepriskirtas')}</b>.</p>
    <h3>Būsena</h3>
    <div class="form">
      <label>Nauja būsena <select id="m-status">${statuses.map(s => `<option value="${s}" ${s === f.status ? 'selected' : ''}>${STATUS_LT[s]}</option>`).join('')}</select></label>
      <label>Numatomas laikas (jei vėluoja) <input type="datetime-local" id="m-est"></label>
      <button id="m-status-btn">Keisti būseną</button>
    </div>
    <h3>Vartai ir orlaivis</h3>
    <div class="form">
      <label>Vartai (dabar: ${esc(f.gate_code || 'nėra')}) <select id="m-gate">${gates.map(g => `<option value="${g.id}" ${g.id === f.gate_id ? 'selected' : ''}>${esc(g.terminal_code)} / ${esc(g.code)} ${g.type === 'remote' ? '(autobusas)' : ''}</option>`).join('')}</select></label>
      <button id="m-gate-btn">Priskirti vartus</button>
      <label>Orlaivis (dabar: ${esc(f.aircraft_registration || 'nėra')}) <select id="m-ac">${fleet.map(a => `<option value="${a.id}" ${a.id === f.aircraft_id ? 'selected' : ''}>${esc(a.registration)} ${esc(a.model)} (${a.capacity}) ${a.status !== 'active' ? '- ' + a.status : ''}</option>`).join('')}</select></label>
      <button id="m-ac-btn">Priskirti orlaivį</button>
    </div>
    <h3>Įgula (${f.crew.length})</h3>
    <table>${f.crew.map(c => `<tr><td>${esc(c.name)}</td><td>${esc(ROLE_LT[c.role] || c.role)}</td>
      <td class="num"><button class="small secondary" data-rm="${c.employee_id}">Pašalinti</button></td></tr>`).join('') || '<tr><td class="muted">Įgula nepriskirta</td></tr>'}</table>
    <div class="form" style="margin-top:10px">
      <label>Darbuotojas <select id="m-emp"><option>Kraunama...</option></select></label>
      <label>Rolė <select id="m-role">${Object.entries(ROLE_LT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
      <button id="m-crew-btn">Pridėti į įgulą</button>
    </div>
    <h3>Būsenų istorija</h3>
    <table>${(f.status_history || []).map(h => `<tr><td>${fmtDT(h.at)}</td><td>${badge(h.status)}</td><td class="muted">${esc(h.by)} ${esc(h.note || '')}</td></tr>`).join('')}</table>`);

  // įgulos kandidatai: aviakompanijos skrydžio įgula + oro uosto darbuotojai
  api('/employees?limit=500&department=flight_crew').then(r => {
    const own = r.items.filter(e => e.employer.id === f.airline_id);
    return api('/employees?limit=200&department=ground_handling').then(g => api('/employees?limit=200&department=operations').then(o => {
      const all = [...own, ...g.items, ...o.items];
      $('#m-emp').innerHTML = all.map(e => `<option value="${e.id}">${esc(e.first_name + ' ' + e.last_name)} - ${esc(e.position)}</option>`).join('');
    }));
  });

  const refresh = async () => { closeModal(); await onChange?.(); await flightModal(id, onChange); };
  $('#m-status-btn').onclick = () => act(() => api(`/flights/${id}/status`, { method: 'PATCH', body: {
    status: $('#m-status').value, estimated_time: $('#m-est').value ? new Date($('#m-est').value).toISOString() : null } }), 'Būsena pakeista').then(refresh);
  $('#m-gate-btn').onclick = () => act(() => api(`/flights/${id}/gate`, { method: 'PUT', body: { gate_id: $('#m-gate').value } }), 'Vartai priskirti').then(refresh);
  $('#m-ac-btn').onclick = () => act(() => api(`/flights/${id}/aircraft`, { method: 'PUT', body: { aircraft_id: $('#m-ac').value } }), 'Orlaivis priskirtas').then(refresh);
  $('#m-crew-btn').onclick = () => act(() => api(`/flights/${id}/crew`, { method: 'POST', body: { employee_id: $('#m-emp').value, role: $('#m-role').value } }), 'Pridėta į įgulą').then(refresh);
  document.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => act(() => api(`/flights/${id}/crew/${b.dataset.rm}`, { method: 'DELETE' }), 'Pašalinta').then(refresh));
}

// ---------- Darbuotojai ----------
views.employees = async () => {
  view.innerHTML = `<h1>Darbuotojai</h1>
    <div class="toolbar">
      <input id="e-q" placeholder="Vardas, pavardė, pareigos, darbdavys" style="min-width:300px">
      <select id="e-dept"><option value="">Visi skyriai</option>${Object.entries(DEPT_LT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select>
      <button id="e-go">Ieškoti</button>
      <button id="e-new" class="secondary">+ Naujas darbuotojas</button>
      <button id="e-exp" class="secondary">Baigiasi sertifikatai</button>
    </div><div class="card" id="e-list"></div>`;
  const load = async () => {
    const p = new URLSearchParams({ limit: 200 });
    if ($('#e-q').value) p.set('q', $('#e-q').value);
    if ($('#e-dept').value) p.set('department', $('#e-dept').value);
    const r = await api('/employees?' + p);
    $('#e-list').innerHTML = `<p class="muted small">Rasta: ${r.total}</p><table>
      <tr><th>Vardas Pavardė</th><th>Skyrius</th><th>Pareigos</th><th>Darbdavys</th><th>El. paštas</th><th>Sertifikatai</th></tr>
      ${r.items.map(e => `<tr class="click" data-id="${e.id}"><td><b>${esc(e.first_name)} ${esc(e.last_name)}</b></td><td>${esc(DEPT_LT[e.department])}</td>
        <td>${esc(e.position)}</td><td>${esc(e.employer.name)}</td><td>${esc(e.email)}</td>
        <td>${e.certifications.map(c => `<span class="badge ${toDate(c.expires_at) < new Date() ? 'st-cancelled' : ''}">${esc(c.type)}</span>`).join(' ')}</td></tr>`).join('')}</table>`;
    document.querySelectorAll('#e-list tr.click').forEach(tr => tr.onclick = () => employeeModal(tr.dataset.id));
  };
  $('#e-go').onclick = load;
  $('#e-q').onkeydown = e => { if (e.key === 'Enter') load(); };
  $('#e-new').onclick = () => newEmployeeModal(load);
  $('#e-exp').onclick = async () => {
    const r = await api('/employees/expiring-certifications?days=30');
    openModal(`<div class="toolbar"><h2 style="margin:0">Sertifikatai, kurių galiojimas baigiasi per 30 d.</h2>${cacheTag(r.cached)}
      <button class="secondary" style="margin-left:auto" onclick="closeModal()">Uždaryti</button></div>
      <table><tr><th>Darbuotojas</th><th>Pareigos</th><th>Sertifikatas</th><th>Galioja iki</th></tr>
      ${r.items.map(x => `<tr><td>${esc(x.first_name)} ${esc(x.last_name)}</td><td>${esc(x.position)}</td><td>${esc(x.certification.type)}</td>
        <td>${fmtDate(x.certification.expires_at)} ${x.expired ? '<span class="badge st-cancelled">Nebegalioja</span>' : '<span class="badge st-delayed">Baigiasi</span>'}</td></tr>`).join('')}</table>`);
  };
  await load();
};

async function employeeModal(id) {
  const e = await api('/employees/' + id);
  openModal(`<div class="toolbar"><h2 style="margin:0">${esc(e.first_name)} ${esc(e.last_name)}</h2>
      <button class="secondary" style="margin-left:auto" onclick="closeModal()">Uždaryti</button></div>
    <p>${esc(e.position)}, ${esc(DEPT_LT[e.department])} · ${esc(e.employer.name)}<br>
      ${esc(e.email)} · ${esc(e.phone)} · gim. ${fmtDate(e.birth_date)} · dirba nuo ${fmtDate(e.hired_at)}</p>
    <h3>Sertifikatai</h3>
    <table><tr><th>Tipas</th><th>Nr.</th><th>Išduotas</th><th>Galioja iki</th></tr>
      ${e.certifications.map(c => `<tr><td>${esc(c.type)}</td><td>${esc(c.number)}</td><td>${fmtDate(c.issued_at)}</td>
        <td>${fmtDate(c.expires_at)} ${toDate(c.expires_at) < new Date() ? '<span class="badge st-cancelled">Nebegalioja</span>' : ''}</td></tr>`).join('') || '<tr><td class="muted">Nėra</td></tr>'}</table>
    <div class="form" style="margin-top:8px">
      <label>Tipas <select id="c-type">${['ATPL', 'CPL', 'CABIN_CREW', 'RAMP_SAFETY', 'PASSENGER_SERVICE', 'SECURITY_SCREENING', 'DANGEROUS_GOODS', 'FIRST_AID'].map(t => `<option>${t}</option>`).join('')}</select></label>
      <label>Numeris <input id="c-num" value="NEW-${Math.floor(Math.random() * 90000 + 10000)}"></label>
      <label>Galioja iki <input type="date" id="c-exp" value="${new Date(Date.now() + 730 * 864e5).toISOString().slice(0, 10)}"></label>
      <button id="c-add">Pridėti / atnaujinti</button>
    </div>
    ${e.department === 'flight_crew' ? `
    <h3>Artimiausi reisai</h3>
    <table>${e.upcoming_flights.map(f => `<tr><td>${fmtDT(f.scheduled_time)}</td><td>${esc(f.flight_number)}</td><td>${esc(f.other_city)}</td><td>${esc(ROLE_LT[f.crew?.[0]?.role] || '')}</td><td>${badge(f.status)}</td></tr>`).join('') || '<tr><td class="muted">Artimiausių reisų nėra</td></tr>'}</table>` : `
    <h3>Pamainos</h3>
    <table>${e.shifts.map(s => `<tr><td>${fmtDT(s.start)} – ${fmtTime(s.end)}</td><td>${esc(s.location)}</td><td>${badge(s.status)}</td><td class="num">${s.hours ? s.hours + ' val.' : ''}</td></tr>`).join('') || '<tr><td class="muted">Pamainų nėra</td></tr>'}</table>`}`);
  $('#c-add').onclick = () => act(() => api(`/employees/${id}/certifications`, { method: 'POST', body: {
    type: $('#c-type').value, number: $('#c-num').value, issued_at: today(), expires_at: $('#c-exp').value } }), 'Sertifikatas išsaugotas').then(() => employeeModal(id));
}

function newEmployeeModal(onDone) {
  openModal(`<h2>Naujas darbuotojas</h2>
    <form id="ne" class="form">
      <label>Vardas <input name="first_name" required></label>
      <label>Pavardė <input name="last_name" required></label>
      <label>Gimimo data <input type="date" name="birth_date" required value="1995-01-01"></label>
      <label>El. paštas <input name="email" type="email" required></label>
      <label>Telefonas <input name="phone"></label>
      <label>Skyrius <select name="department">${Object.entries(DEPT_LT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
      <label>Pareigos <input name="position" required></label>
      <button type="submit">Išsaugoti</button>
      <button type="button" class="secondary" onclick="closeModal()">Atšaukti</button>
    </form>`);
  $('#ne').onsubmit = e => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.target));
    act(() => api('/employees', { method: 'POST', body }), 'Darbuotojas sukurtas').then(() => { closeModal(); onDone(); });
  };
}

// ---------- Pamainos ----------
views.shifts = async () => {
  view.innerHTML = `<h1>Pamainos</h1>
    <div class="toolbar"><input type="date" id="s-day" value="${today()}">
      <select id="s-dept"><option value="">Visi skyriai</option>${Object.entries(DEPT_LT).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select>
      <button id="s-go">Rodyti</button></div>
    <div class="card" id="s-list"></div>`;
  const load = async () => {
    const p = new URLSearchParams({ day: $('#s-day').value });
    if ($('#s-dept').value) p.set('department', $('#s-dept').value);
    const rows = await api('/shifts?' + p);
    $('#s-list').innerHTML = `<p class="muted small">${rows.length} pamainų</p><table>
      <tr><th>Darbuotojas</th><th>Skyrius</th><th>Vieta</th><th>Laikas</th><th>Atvyko</th><th>Išėjo</th><th>Būsena</th><th></th></tr>
      ${rows.map(s => `<tr><td>${esc(s.employee_name)}</td><td>${esc(DEPT_LT[s.department])}</td><td>${esc(s.location)}</td>
        <td>${fmtTime(s.start)}–${fmtTime(s.end)}</td><td>${fmtTime(s.check_in)}</td><td>${fmtTime(s.check_out)}</td><td>${badge(s.status)}</td>
        <td>${s.status === 'planned' ? `<button class="small" data-in="${s.id}">Atsižymėti</button>` : s.status === 'in_progress' ? `<button class="small secondary" data-out="${s.id}">Baigti</button>` : ''}</td></tr>`).join('')}</table>`;
    document.querySelectorAll('[data-in]').forEach(b => b.onclick = () => act(() => api(`/shifts/${b.dataset.in}/check-in`, { method: 'POST' }), 'Atsižymėta').then(load));
    document.querySelectorAll('[data-out]').forEach(b => b.onclick = () => act(() => api(`/shifts/${b.dataset.out}/check-out`, { method: 'POST' }), 'Pamaina baigta').then(load));
  };
  $('#s-go').onclick = load;
  await load();
};

// ---------- Parduotuvės ----------
views.shops = async () => {
  const shops = await api('/shops');
  view.innerHTML = `<h1>Parduotuvės</h1>
    <div class="toolbar"><input id="p-q" placeholder="Ieškoti prekės visose parduotuvėse"><button id="p-go">Ieškoti</button></div>
    <div id="p-res"></div>
    <div class="card"><table><tr><th>Pavadinimas</th><th>Kategorija</th><th>Terminalas</th><th>Vieta</th><th>Valandos</th></tr>
    ${shops.map(s => `<tr class="click" data-id="${s.id}"><td><b>${esc(s.name)}</b></td><td>${esc(s.category)}</td><td>${esc(s.terminal_code)}</td><td>${esc(s.location)}</td><td>${esc(s.opening_hours)}</td></tr>`).join('')}</table></div>`;
  document.querySelectorAll('tr.click').forEach(tr => tr.onclick = () => shopModal(tr.dataset.id));
  $('#p-go').onclick = async () => {
    const r = await act(() => api('/products/search?q=' + encodeURIComponent($('#p-q').value)));
    $('#p-res').innerHTML = `<div class="card"><h3 style="margin-top:0">Paieškos rezultatai (${r.length})</h3><table>${r.map(p => `<tr><td>${esc(p.name)}</td><td>${esc(p.shop_name)} (${esc(p.terminal_code)})</td><td class="num">${num(p.price, 2)} €</td><td class="num">likutis ${p.stock}</td></tr>`).join('')}</table></div>`;
  };
};

async function shopModal(id) {
  const [s, sales] = await Promise.all([api('/shops/' + id), api(`/shops/${id}/sales?limit=10`)]);
  openModal(`<div class="toolbar"><h2 style="margin:0">${esc(s.name)}</h2><span class="muted">${esc(s.terminal_code)} · ${esc(s.location)}</span>
      <button class="secondary" style="margin-left:auto" onclick="closeModal()">Uždaryti</button></div>
    <h3>Prekės (įveskite kiekį ir registruokite pardavimą)</h3>
    <table><tr><th>SKU</th><th>Prekė</th><th class="num">Kaina</th><th class="num">Likutis</th><th>Kiekis</th></tr>
    ${s.products.map(p => `<tr><td class="muted">${esc(p.sku)}</td><td>${esc(p.name)}</td><td class="num">${num(p.price, 2)} €</td>
      <td class="num">${p.stock}</td><td><input type="number" min="0" value="0" style="width:70px" data-pid="${p.id}"></td></tr>`).join('')}</table>
    <div class="toolbar" style="margin-top:10px"><button id="sale-btn">Registruoti pardavimą</button></div>
    <h3>Darbuotojai</h3><p>${s.employees.map(e => esc(`${e.first_name} ${e.last_name} (${e.position})`)).join(', ') || '—'}</p>
    <h3>Paskutiniai pardavimai</h3>
    <table>${sales.map(x => `<tr><td>${fmtDT(x.ts)}</td><td>${x.items.map(i => esc(`${i.name} ×${i.quantity}`)).join(', ')}</td><td class="num">${num(x.total, 2)} €</td></tr>`).join('')}</table>`);
  $('#sale-btn').onclick = () => {
    const items = [...document.querySelectorAll('[data-pid]')].filter(i => +i.value > 0).map(i => ({ product_id: i.dataset.pid, quantity: +i.value }));
    if (!items.length) return toast('Pasirinkite bent vieną prekę', true);
    act(() => api(`/shops/${id}/sales`, { method: 'POST', body: { items } }), 'Pardavimas užregistruotas').then(() => shopModal(id));
  };
}

// ---------- Ataskaitos (ClickHouse) ----------
const REPORTS = {
  flights: { title: 'Reisai per laikotarpį', path: '/reports/flights', groups: { day: 'Diena', week: 'Savaitė', month: 'Mėnuo' }, groupParam: 'period', key: 'period', metric: 'operated',
    cols: [['period', 'Laikotarpis'], ['direction', 'Kryptis'], ['operated', 'Įvykdyta'], ['cancelled', 'Atšaukta'], ['passengers', 'Keleiviai']] },
  delays: { title: 'Vėlavimai', path: '/reports/delays', groups: { airline: 'Aviakompanija', day: 'Diena', destination: 'Kryptis', hour: 'Valanda', direction: 'Išvykimas / atvykimas' }, key: 'key', metric: 'avg_delay_min',
    cols: [['key', ''], ['flights', 'Reisai'], ['avg_delay_min', 'Vid. vėlavimas, min'], ['p90_delay_min', 'P90, min'], ['max_delay_min', 'Maks., min'], ['on_time_pct', 'Laiku, %'], ['passengers', 'Keleiviai']] },
  gates: { title: 'Vartų apkrova', path: '/reports/gates', groups: {}, key: 'gate', metric: 'flights',
    cols: [['terminal', 'Terminalas'], ['gate', 'Vartai'], ['flights', 'Reisai'], ['flights_per_day', 'Per dieną'], ['avg_delay_min', 'Vid. vėlavimas, min'], ['passengers', 'Keleiviai']] },
  flow: { title: 'Keleivių srautas per saugumo patikrą', path: '/reports/passenger-flow', groups: { hour: 'Paros valanda', day: 'Diena', weekday: 'Savaitės diena', terminal: 'Terminalas' }, key: 'key', metric: 'avg_per_day',
    cols: [['key', ''], ['passengers', 'Keleiviai'], ['avg_per_day', 'Vid. per dieną'], ['avg_wait_min', 'Vid. laukimas, min'], ['p95_wait_min', 'P95 laukimas, min']] },
  sales: { title: 'Pardavimai', path: '/reports/sales', groups: { shop: 'Parduotuvė', category: 'Kategorija', terminal: 'Terminalas', day: 'Diena', hour: 'Valanda' }, key: 'key', metric: 'revenue',
    cols: [['key', ''], ['sales', 'Pirkimai'], ['items', 'Prekių vnt.'], ['revenue', 'Pajamos, €'], ['avg_basket', 'Vid. krepšelis, €']] },
  top: { title: 'Perkamiausios prekės', path: '/reports/top-products', groups: {}, key: 'product_name', metric: 'revenue',
    cols: [['product_name', 'Prekė'], ['shop_name', 'Parduotuvė'], ['quantity', 'Kiekis'], ['revenue', 'Pajamos, €']] },
  staff: { title: 'Darbuotojų išdirbtos valandos', path: '/reports/staff-hours', groups: { department: 'Skyrius', position: 'Pareigos', day: 'Diena' }, key: 'key', metric: 'total_hours',
    cols: [['key', ''], ['employees', 'Darbuotojai'], ['shifts', 'Pamainos'], ['total_hours', 'Valandos'], ['avg_shift_hours', 'Vid. pamaina, val.'], ['hours_per_employee', 'Val. / darbuotojui']] },
};

views.reports = async () => {
  const from = new Date(Date.now() - 29 * 864e5).toISOString().slice(0, 10);
  view.innerHTML = `<h1>Ataskaitos <span class="muted small">(ClickHouse, rezultatai saugomi Redis cache 5 min.)</span></h1>
    <div class="toolbar">
      <select id="r-type">${Object.entries(REPORTS).map(([k, r]) => `<option value="${k}">${r.title}</option>`).join('')}</select>
      <select id="r-group"></select>
      <label style="flex-direction:row;align-items:center">Nuo <input type="date" id="r-from" value="${from}"></label>
      <label style="flex-direction:row;align-items:center">Iki <input type="date" id="r-to" value="${today()}"></label>
      <button id="r-go">Rodyti</button>
    </div><div class="card" id="r-out"></div>`;
  const fillGroups = () => {
    const g = REPORTS[$('#r-type').value].groups;
    $('#r-group').innerHTML = Object.entries(g).map(([k, v]) => `<option value="${k}">${v}</option>`).join('');
    $('#r-group').classList.toggle('hidden', !Object.keys(g).length);
  };
  const load = async () => {
    const rep = REPORTS[$('#r-type').value];
    const p = new URLSearchParams({ date_from: $('#r-from').value, date_to: $('#r-to').value });
    if (Object.keys(rep.groups).length) p.set(rep.groupParam || 'group', $('#r-group').value);
    const t0 = performance.now();
    const r = await api(rep.path + '?' + p);
    const ms = Math.round(performance.now() - t0);
    let rows = r.rows;
    if (rep.key === 'period') { // sujungiame kryptis į vieną stulpelį diagramai
      const m = {}; rows.forEach(x => { m[x.period] = (m[x.period] || 0) + x.operated; });
      var chartRows = Object.entries(m).map(([k, v]) => ({ k, v }));
    } else {
      var chartRows = rows.map(x => ({ k: rep.key === 'gate' ? `${x.terminal}/${x.gate}` : x[rep.key], v: x[rep.metric] }));
    }
    const metricName = rep.key === 'period' ? 'Įvykdyti reisai' : rep.cols.find(c => c[0] === rep.metric)[1];
    $('#r-out').innerHTML = `
      <div class="toolbar"><h2 style="margin:0">${rep.title}</h2>${cacheTag(r.cached)}<span class="muted small">${r.from} – ${r.to} · atsakymas per ${ms} ms</span></div>
      <div class="muted small">${esc(metricName)}</div>
      ${barChart(chartRows)}
      <table style="margin-top:16px"><tr>${rep.cols.map(([k, l], i) => `<th class="${i ? 'num' : ''}">${esc(l || $('#r-group').selectedOptions[0]?.text || '')}</th>`).join('')}</tr>
      ${rows.map(x => `<tr>${rep.cols.map(([k], i) => `<td class="${i ? 'num' : ''}">${esc(typeof x[k] === 'number' ? num(x[k], 2) : (DEPT_LT[x[k]] || x[k]))}</td>`).join('')}</tr>`).join('')}</table>`;
    attachTips();
  };
  $('#r-type').onchange = () => { fillGroups(); load(); };
  $('#r-go').onclick = load;
  fillGroups();
  await load();
};

function barChart(rows) {
  if (!rows.length) return '<p class="muted">Duomenų nėra</p>';
  const max = Math.max(...rows.map(r => r.v), 1);
  const step = Math.ceil(rows.length / 16); // kad etiketės nesusiliestų
  return `<div class="bars">${rows.map(r => `<div class="bar" style="height:${(r.v / max) * 100}%" data-tip="${esc(DEPT_LT[r.k] || r.k)}: ${esc(num(r.v, 2))}"></div>`).join('')}</div>
    <div class="bar-labels">${rows.map((r, i) => `<span>${i % step === 0 ? esc(String(DEPT_LT[r.k] || r.k).slice(0, 12)) : ''}</span>`).join('')}</div>`;
}
function attachTips() {
  let tip = $('.tip'); if (!tip) { tip = document.createElement('div'); tip.className = 'tip hidden'; document.body.appendChild(tip); }
  document.querySelectorAll('[data-tip]').forEach(el => {
    el.onmousemove = e => { tip.textContent = el.dataset.tip; tip.style.left = e.clientX + 12 + 'px'; tip.style.top = e.clientY - 30 + 'px'; tip.classList.remove('hidden'); };
    el.onmouseleave = () => tip.classList.add('hidden');
  });
}


// ---------- Mygtukai pagal rolę (tik patogumui: tikrą teisių patikrą daro serveris) ----------
const EDIT_RIGHTS = {
  '#m-status-btn': ['dispatcher'], '#m-gate-btn': ['dispatcher'], '#m-crew-btn': ['dispatcher'],
  '[data-rm]': ['dispatcher'],
  '#e-new': ['hr'], '#c-add': ['hr'],
  '#sale-btn': ['retail'], '[data-pid]': ['retail'],
};
const can = roles => !!me && (me.role === 'admin' || roles.includes(me.role));

function applyRoles() {
  for (const [sel, roles] of Object.entries(EDIT_RIGHTS)) {
    if (can(roles)) continue;
    document.querySelectorAll(sel).forEach(el => {
      const box = el.closest('.form') || el;          // slepiame visą formą, ne tik mygtuką
      box.classList.add('hidden');
      const h = box.previousElementSibling;           // ir jos antraštę, jei ji tiesiai virš formos
      if (box !== el && h?.tagName === 'H3') h.classList.add('hidden');
    });
  }
}
// kiekvieną kartą, kai puslapyje atsiranda naujo turinio (langas, sąrašas), pritaikome teises
new MutationObserver(applyRoles).observe(document.body, { childList: true, subtree: true });


window.closeModal = closeModal;
if (token && me) showApp(); else $('#login').classList.remove('hidden');
