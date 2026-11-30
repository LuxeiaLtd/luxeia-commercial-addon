// The facilities app (docs/apps.md › Facilities app): the whole building
// for the facilities team. Talks only to the site controller.

import { reportsClick, reportsPage, reportsReset } from './reports.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const deg = (v) => (v == null ? '–' : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}°`);
const watts = (v) => (v == null ? '–' : `${Math.round(v)} W`);
const MODES = { background: 'Low', normal: 'Normal', boost: 'Boost' };

const s = {
  me: null,
  b: null,            // the building, from the site controller
  ws: null,
  live: 'connecting',
  offset: 0,
  pending: new Set(), // "3.04:light:1" … while a command is on its way
  log: [],
  onIt: {},           // alert key → who's dealing with it
  renderTimer: null,
};

// --- talking to the site controller ------------------------------------------------
async function api(method, path, body) {
  try {
    const r = await fetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined, credentials: 'same-origin' });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401 && path !== '/api/sign-in') { signedOut(); return { ok: false, error: 'Sign in again.' }; }
    return { status: r.status, ...data, ok: r.ok && data.ok !== false };
  } catch {
    return { ok: false, error: "Can't reach the building's system. Check this computer's connection and try again." };
  }
}

async function load() {
  const r = await api('GET', '/api/building');
  if (!r.ok) return;
  s.b = r;
  s.offset = r.now * 1000 - Date.now();
  s.onIt = Object.fromEntries(r.alerts.filter((a) => a.on_it).map((a) => [a.key, a.on_it]));
  $('building-name').textContent = r.building.name;
  render();
}

function connect() {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live`);
  s.ws = ws;
  ws.onopen = () => { s.live = 'open'; load(); };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (!s.b) return;
    s.offset = m.now * 1000 - Date.now();
    if (m.type === 'flat') s.b.flats[m.data.flat] = m.data;
    else if (m.type === 'floor') Object.assign(s.b.floors.find((f) => f.id === m.data.floor) || {}, m.data);
    else if (m.type === 'occupancy') s.b.occupancy = m.data;
    else if (m.type === 'bus') s.b.bus = m.data.ok;
    else if (m.type === 'alerts') s.onIt = Object.fromEntries(m.data.filter((a) => a.on_it).map((a) => [a.key, a.on_it]));
    else if (m.type === 'settings') s.settingsChanged = true;
    else if (m.type === 'updates') { s.updates = { ok: true, ...m.data }; if (route().page === 'settings') soon(); }
    else if (m.type === 'log') {
      s.log.unshift(m.data);
      if (s.flatLog && m.data.flat === s.flatLog.fid) s.flatLog.entries.unshift(m.data);
    }
    rebuildAlerts();
    // Pages where someone may be typing or reading only get the menu's count updated
    soon(!['tenancies', 'log', 'settings'].includes(route().page) || m.type === 'log' && route().page === 'log');
  };
  ws.onclose = (e) => {
    if (s.ws !== ws) return;
    if (e.code === 4001) return signedOut();
    s.live = 'down';
    soon();
    setTimeout(() => { if (s.me) connect(); }, 3000);
  };
}

// The same as the site controller's list: worst first, then oldest
function rebuildAlerts() {
  const out = [];
  for (const [fid, st] of Object.entries(s.b.flats)) for (const a of st.alerts || []) out.push({ ...a, flat: fid, floor: floorOf(fid) });
  for (const f of s.b.floors) if (!f.online) {
    out.push({ id: 'floor_offline', level: 'red', flat: '', floor: f.id, since: f.at || 0, text: `Floor ${f.id}'s controller isn't answering`,
      do: "Check the floor's NUC has power and network. Its flats keep running as they were." });
  }
  out.sort((a, b) => (a.level !== 'red') - (b.level !== 'red') || (a.since || 0) - (b.since || 0));
  for (const a of out) { a.key = `${a.floor}:${a.flat}:${a.id}`; a.on_it = s.onIt[a.key]; }
  s.b.alerts = out;
}

function floorOf(fid) { return (s.b.floors.find((f) => f.flats.includes(fid)) || {}).id; }

// --- small pieces ------------------------------------------------------------------
function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.classList.add('is-shown');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove('is-shown'), 6000);
}

function now() { return new Date(Date.now() + s.offset); }
function tz() { return (s.b && s.b.building.timezone) || 'Europe/London'; }
function time(d) { return new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: tz() }).format(d).replace(/\s/g, '').toLowerCase(); }
function day(d) { return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: tz() }).format(d); }
function when(sec) {
  if (!sec) return '';
  const d = new Date(sec * 1000);
  return day(d) === day(now()) ? time(d) : `${day(d)}, ${time(d)}`;
}
function ago(sec) {
  if (!sec) return '';
  const mins = Math.max(0, Math.round((now().getTime() - sec * 1000) / 60000));
  if (mins < 1) return 'just now';
  if (mins < 60) return `for ${mins} min`;
  const h = Math.round(mins / 60);
  return h < 48 ? `for ${h} hour${h === 1 ? '' : 's'}` : `since ${day(new Date(sec * 1000))}`;
}
function dateText(iso) { return iso ? new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', year: 'numeric' }).format(new Date(`${iso}T12:00:00`)) : ''; }
function todayISO() { return new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(now()); }

// Asks for something (a reason, a temperature) in a dialog; resolves with the form's values or null
function ask({ title, fields, ok = 'Save', danger = false, check }) {
  return new Promise((resolve) => {
    const d = $('dialog');
    $('dialog-title').textContent = title;
    $('dialog-error').textContent = '';
    $('dialog-body').innerHTML = fields.map((f) => f.html || `<label class="field"><span>${esc(f.label)}</span>${
      f.options ? `<select name="${f.name}">${f.options.map((o) => `<option value="${esc(o.value)}"${o.value === f.value ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`
      : `<input name="${f.name}" type="${f.type || 'text'}" value="${esc(f.value ?? '')}"${f.step ? ` step="${f.step}"` : ''}${f.min != null ? ` min="${f.min}"` : ''}${f.max != null ? ` max="${f.max}"` : ''} autocomplete="off">`}</label>`).join('');
    const okBtn = $('dialog-ok');
    okBtn.textContent = ok;
    okBtn.className = `btn ${danger ? 'btn--red' : 'btn--gold'}`;
    const done = (v) => { d.close(); $('dialog-form').onsubmit = null; $('dialog-cancel').onclick = null; resolve(v); };
    $('dialog-cancel').onclick = () => done(null);
    d.oncancel = () => done(null);
    $('dialog-form').onsubmit = (e) => {
      e.preventDefault();
      const values = Object.fromEntries(new FormData($('dialog-form')));
      const problem = check ? check(values) : '';
      if (problem) { $('dialog-error').textContent = problem; return; }
      done(values);
    };
    d.showModal();
  });
}

const reasonField = { name: 'reason', label: 'Why (for the log)' };
const needReason = (v) => (v.reason && v.reason.trim() ? '' : 'Say why, for the log.');

async function command(fid, cmd, body = {}, key = '') {
  if (key) { s.pending.add(key); soon(); }
  const r = await api('POST', `/api/flats/${encodeURIComponent(fid)}/command`, { command: cmd, ...body });
  if (key) { s.pending.delete(key); soon(); }
  if (!r.ok) toast(r.error || "That didn't work. Try again in a moment.");
  return r;
}

// --- pages -------------------------------------------------------------------------
function route() {
  const [, page = 'alerts', id] = location.hash.replace(/^#/, '').split('/');
  return { page, id: id ? decodeURIComponent(id) : '' };
}

// Opened by scanning a screen's QR code: #/pair/<floor>/<code>. Choose the flat, done.
function pairPage(floor, code) {
  $('title').textContent = 'Set up a screen';
  const f = s.b.floors.find((x) => x.id === floor);
  const shown = code.length === 6 ? `${code.slice(0, 3)}-${code.slice(3)}` : code;
  if (!f) { $('page').innerHTML = '<div class="card empty"><strong>That code is for a floor this building doesn\'t have</strong>Scan the screen\'s square again.</div>'; return; }
  $('page').innerHTML = `<div class="card pair-card">
      <p class="lede">The screen on floor ${esc(floor)} showing <strong class="code">${esc(shown)}</strong></p>
      <label class="field"><span>Which flat is it in?</span><select id="pair-flat">${f.flats.map((x) => `<option value="${esc(x)}">Flat ${esc(x)}</option>`).join('')}</select></label>
      <button type="button" class="btn btn--gold btn--wide" data-act="pair-go" data-code="${esc(code)}">Set up this screen</button>
      <p class="note">The flat's old screen, if it had one, stops at once.</p>
    </div>`;
}

function soon(full = true) {
  s.fullRender = s.fullRender || full;
  clearTimeout(s.renderTimer);
  s.renderTimer = setTimeout(() => { const f = s.fullRender; s.fullRender = false; render(f); }, 60);
}

function render(full = true) {
  if (!s.me) return;
  const { page, id } = route();
  for (const a of document.querySelectorAll('.nav__item')) {
    const cur = a.dataset.page === page || (page === 'flat' && a.dataset.page === 'flats');
    a.classList.toggle('is-current', cur);
    if (cur) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  $('clock').textContent = s.b ? `${time(now())} · ${day(now())}` : '';
  $('conn').textContent = s.live === 'down' ? "Reconnecting to the building…" : s.b && !s.b.bus ? 'The site bus is reconnecting…' : '';
  const reds = s.b ? s.b.alerts.filter((a) => a.level === 'red').length : 0;
  const all = s.b ? s.b.alerts.length : 0;
  const badge = $('alert-count');
  badge.hidden = !all;
  badge.textContent = all;
  badge.classList.toggle('badge--amber', !reds);
  badge.setAttribute('aria-label', `${all} alert${all === 1 ? '' : 's'}`);
  $('back').hidden = page !== 'flat';
  if (!s.b) { $('title').textContent = 'Opening…'; $('page').innerHTML = ''; return; }
  if (!full) return;
  const keepFocus = document.activeElement && document.activeElement.id;
  if (page === 'flats') flatsPage();
  else if (page === 'flat') flatPage(id);
  else if (page === 'tenancies') tenanciesPage();
  else if (page === 'log') logPage();
  else if (page === 'reports') reportsPage(REPORTS);
  else if (page === 'settings') settingsPage();
  else if (page === 'pair') pairPage(id, location.hash.split('/')[3] || '');
  else alertsPage();
  if (keepFocus && $(keepFocus)) $(keepFocus).focus();
}

// What the reports page needs from the app
const REPORTS = {
  api, tz, today: todayISO,
  page: () => route().page,
  buildingName: () => (s.b ? s.b.building.name : ''),
  setTitle: (t) => { $('title').textContent = t; },
  setPage: (html) => { $('page').innerHTML = html; },
};

function alertsPage() {
  $('title').textContent = 'Alerts';
  const list = s.b.alerts;
  if (!list.length) {
    $('page').innerHTML = `<div class="card empty"><strong>Nothing needs you</strong>Every flat and floor is running as it should.</div>`;
    return;
  }
  const reds = list.filter((a) => a.level === 'red').length;
  $('page').innerHTML = `<p class="lede">${reds ? `${reds} need${reds === 1 ? 's' : ''} someone now` : 'Nothing urgent'}${list.length > reds ? ` · ${list.length - reds} to look at` : ''}</p>`
    + list.map((a) => `<div class="alert alert--${a.level}">
        <span class="alert__bar"></span>
        <div>
          <div class="alert__text">${esc(a.text)}</div>
          <div class="alert__where">${a.flat ? `Flat ${esc(a.flat)} · ` : ''}Floor ${esc(a.floor)}${a.since ? ` · ${esc(ago(a.since))}` : ''}</div>
          <div class="alert__do">${esc(a.do)}</div>
          ${a.on_it ? `<div class="alert__onit">${esc(a.on_it)} is dealing with it</div>` : ''}
        </div>
        <div class="alert__acts">
          ${a.on_it ? '' : `<button type="button" class="btn btn--gold" data-act="on-it" data-key="${esc(a.key)}">I'm on it</button>`}
          ${a.flat ? `<a class="btn" href="#/flat/${encodeURIComponent(a.flat)}">Open flat ${esc(a.flat)}</a>` : ''}
        </div>
      </div>`).join('');
}

function flatClass(fid) {
  const st = s.b.flats[fid];
  if (!st) return { cls: 'flat--offline', flag: '', label: 'Not heard from' };
  const red = (st.alerts || []).some((a) => a.level === 'red');
  const amber = (st.alerts || []).length > 0;
  const leak = st.water && (st.water.leak || st.water.latched);
  return {
    cls: [st.occupied ? '' : 'flat--void', red ? 'flat--red' : amber ? 'flat--amber' : ''].join(' '),
    flag: leak ? 'Leak' : red ? 'Alert' : amber ? 'Check' : '',
    label: st.occupied ? 'Occupied' : 'Empty',
  };
}

function flatsPage() {
  $('title').textContent = 'Flats';
  const occ = Object.values(s.b.occupancy || {});
  $('page').innerHTML = `<p class="lede">${occ.filter(Boolean).length} occupied · ${occ.filter((v) => !v).length} empty</p>`
    + s.b.floors.map((f) => `<section class="floor" aria-labelledby="floor-${esc(f.id)}">
        <div class="floor__head"><h2 id="floor-${esc(f.id)}">Floor ${esc(f.id)}</h2><span>${f.online ? `${f.flats.length} flats` : "Its controller isn't answering"}</span></div>
        <div class="flats">${f.flats.map((fid) => {
          const st = s.b.flats[fid];
          const c = flatClass(fid);
          const temp = st && st.environment && st.environment.temperature;
          return `<a class="flat ${c.cls}" href="#/flat/${encodeURIComponent(fid)}" aria-label="Flat ${esc(fid)}, ${esc(c.label)}${c.flag ? `, ${esc(c.flag)}` : ''}">
            <span class="flat__id">${esc(fid)}</span><span class="flat__state">${esc(c.label)}</span><span class="flat__temp">${temp == null ? '' : esc(deg(temp))}</span>
            ${c.flag ? `<span class="flat__flag">${esc(c.flag)}</span>` : ''}</a>`;
        }).join('')}</div></section>`).join('');
}

function flatPage(fid) {
  const st = s.b.flats[fid];
  $('title').textContent = `Flat ${fid}`;
  if (!st) {
    $('page').innerHTML = `<div class="card empty"><strong>Not heard from yet</strong>Floor ${esc(floorOf(fid) || '?')}'s controller hasn't sent this flat's state.</div>`;
    return;
  }
  const tenancy = (s.b.tenancies || []).find((t) => t.flat === fid && t.start <= todayISO() && todayISO() <= t.end);
  const h = st.heating, v = st.ventilation, w = st.water, env = st.environment || {}, p = st.power || {};
  const pend = (k) => (s.pending.has(`${fid}:${k}`) ? ' is-pending' : '');
  const waterOff = w.valve === 'closed' || w.latched || w.closed_by_facilities;
  const flatAlerts = (st.alerts || []).map((a) => `<div class="alert alert--${a.level}"><span class="alert__bar"></span><div><div class="alert__text">${esc(a.text)}</div><div class="alert__do">${esc(a.do)}</div></div></div>`).join('');
  $('page').innerHTML = `
    <div class="chips">
      <span class="chip ${st.occupied ? 'chip--gold' : ''}">${st.occupied ? 'Occupied' : 'Empty'}</span>
      <span class="chip">Floor ${esc(floorOf(fid))}</span>
      ${tenancy ? `<span class="chip">Tenancy ${esc(tenancy.ref)} until ${esc(dateText(tenancy.end))}</span>` : '<span class="chip">No tenancy today</span>'}
      ${st.offline ? `<span class="chip chip--red">${st.offline} device${st.offline === 1 ? '' : 's'} not responding</span>` : ''}
    </div>
    ${flatAlerts}
    <div class="cards">
      <section class="card" aria-labelledby="c-water"><h2 id="c-water">Water</h2>
        ${w.latched ? `<p class="note note--red">${w.leak ? 'The sensor under the shower is wet. Dry it before turning the water back on.' : 'Off after a leak. The sensor is dry now.'}</p>` : ''}
        <dl class="facts"><dt>Valve</dt><dd>${esc({ open: 'On', closed: 'Off', opening: 'Turning on…', closing: 'Turning off…' }[w.valve] || 'Not responding')}</dd>
          <dt>Leak sensor</dt><dd>${w.leak ? 'Wet' : 'Dry'}${w.sensor_battery != null ? ` · battery ${Math.round(w.sensor_battery)}%` : ''}</dd>
          <dt>Flow</dt><dd>${w.flow == null ? '–' : `${w.flow} L/min`}</dd></dl>
        <div class="actions">${waterOff
          ? `<button type="button" class="btn btn--gold${pend('water')}" data-act="water-on">Turn the water back on</button>`
          : `<button type="button" class="btn btn--red${pend('water')}" data-act="water-off">Turn the water off</button>`}</div>
      </section>
      <section class="card" aria-labelledby="c-heat"><h2 id="c-heat">Heating</h2>
        <dl class="facts"><dt>Now</dt><dd>${esc(deg(h.current))}</dd><dt>Set to</dt><dd>${esc(deg(h.target))}${h.heating ? ' · heating' : ''}</dd>
          <dt>Tenant can choose</dt><dd>${h.override && h.override.target != null ? 'No: set by you' : `${esc(deg(h.min))} to ${esc(deg(h.max))}`}</dd>
          ${h.online ? '' : '<dt>Radiator</dt><dd>Not responding</dd>'}</dl>
        <div class="actions">
          <button type="button" class="btn${pend('heat')}" data-act="heat-fixed">Set a temperature</button>
          <button type="button" class="btn${pend('heat')}" data-act="heat-max">Set a maximum</button>
          ${h.override ? `<button type="button" class="btn${pend('heat')}" data-act="heat-clear">Give control back</button>` : ''}
        </div>
      </section>
      <section class="card" aria-labelledby="c-air"><h2 id="c-air">Ventilation</h2>
        <dl class="facts"><dt>Running</dt><dd>${v.online ? esc(MODES[v.mode] || v.mode || '–') : 'Not responding'}${v.boost_until ? ` · boost until ${esc(time(new Date(v.boost_until * 1000)))}` : ''}</dd>
          <dt>Set by</dt><dd>${v.override ? 'You' : st.occupied ? 'The tenant' : 'The empty-flat setting'}</dd></dl>
        <div class="actions">
          <button type="button" class="btn${pend('air')}" data-act="air-set">Set the ventilation</button>
          ${v.override ? `<button type="button" class="btn${pend('air')}" data-act="air-clear">Give control back</button>` : ''}
        </div>
      </section>
      <section class="card" aria-labelledby="c-lights"><h2 id="c-lights">Lights</h2>
        <div class="toggles">${st.lights.map((l) => `<button type="button" class="toggle${pend(`light:${l.circuit}`)}" data-act="light" data-circuit="${l.circuit}" aria-pressed="${l.on ? 'true' : 'false'}">
          <span>${esc(l.name)}</span><span class="toggle__state">${l.on === null ? 'Not responding' : l.on ? 'On' : 'Off'}</span></button>`).join('')}</div>
        <button type="button" class="btn${pend('lights')}" data-act="lights-off">All off</button>
      </section>
      <section class="card" aria-labelledby="c-screen"><h2 id="c-screen">Screen</h2>
        <p class="note">${st.screen ? 'Set up. It shows "This flat is empty" when nobody lives here, and comes back by itself with the next tenancy.' : 'Not set up yet. The screen shows a code to type in here.'}</p>
        <div class="actions">
          <button type="button" class="btn${st.screen ? '' : ' btn--gold'}${pend('screen')}" data-act="screen-pair">${st.screen ? 'Set up a replacement' : 'Set up its screen'}</button>
          ${st.screen ? `<button type="button" class="btn btn--red${pend('screen')}" data-act="screen-stop">Stop this screen</button>` : ''}
        </div>
      </section>
      <section class="card" aria-labelledby="c-env"><h2 id="c-env">Inside and power</h2>
        <dl class="facts"><dt>Temperature</dt><dd>${esc(deg(env.temperature))}</dd><dt>Humidity</dt><dd>${env.humidity == null ? '–' : `${Math.round(env.humidity)}%`}</dd>
          ${st.occupied ? '' : `<dt>Someone in</dt><dd>${env.presence ? 'Yes' : 'No'}</dd>`}
          <dt>Whole flat</dt><dd>${esc(watts(p.whole_flat))}</dd><dt>Sockets</dt><dd>${esc(watts(p.sockets))}</dd>
          ${Object.entries(p.appliances || {}).map(([k, val]) => `<dt>${esc(k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()))}</dt><dd>${esc(watts(val))}</dd>`).join('')}</dl>
      </section>
      <section class="card" aria-labelledby="c-log"><h2 id="c-log">Recent</h2><ul class="loglist" id="flat-log">${
        s.flatLog && s.flatLog.fid === fid ? (s.flatLog.entries.slice(0, 12).map(logLine).join('') || '<li>Nothing yet.</li>') : '<li>Loading…</li>'}</ul></section>
    </div>`;
  if (!s.flatLog || s.flatLog.fid !== fid) loadFlatLog(fid);
}

// Fetched once per visit to a flat; live updates keep it current after that
async function loadFlatLog(fid) {
  s.flatLog = { fid, entries: [] };
  const r = await api('GET', `/api/log?flat=${encodeURIComponent(fid)}`);
  if (!r.ok || !s.flatLog || s.flatLog.fid !== fid) return;
  s.flatLog.entries = r.entries;
  const el = $('flat-log');
  if (el) el.innerHTML = r.entries.length ? r.entries.slice(0, 12).map(logLine).join('') : '<li>Nothing yet.</li>';
}

function logLine(e) {
  return `<li><time>${esc(when(e.at))}</time><span>${e.flat ? `Flat ${esc(e.flat)}` : ''}</span><span>${esc(e.what)}${e.reason ? ` · “${esc(e.reason)}”` : ''} <span class="who">· ${esc(e.by)}</span></span></li>`;
}

function tenancyStatus(t) {
  const today = todayISO();
  return t.end < today ? 'Ended' : t.start > today ? 'Starts soon' : 'Current';
}

function tenanciesPage() {
  $('title').textContent = 'Tenancies';
  const q = (s.tfilter || '').trim().toLowerCase();
  const list = (s.b.tenancies || []).filter((t) => !q || t.flat.includes(q) || t.ref.toLowerCase().includes(q))
    .sort((a, b) => a.flat.localeCompare(b.flat, undefined, { numeric: true }) || a.start.localeCompare(b.start));
  $('page').innerHTML = `<p class="lede">A flat is occupied while a tenancy covers today; its screen and the tenant's access follow.</p>
    <div class="toolbar"><label><span class="sr">Find</span> <input id="tfilter" type="search" placeholder="Find a flat or reference" value="${esc(s.tfilter || '')}" aria-label="Find a flat or reference"></label>
      <button type="button" class="btn btn--gold" data-act="tenancy-add">Add a tenancy</button></div>
    ${list.length ? `<table class="table"><thead><tr><th>Flat</th><th>Reference</th><th>From</th><th>To</th><th></th><th></th></tr></thead><tbody>
      ${list.map((t) => `<tr><td><a href="#/flat/${encodeURIComponent(t.flat)}">${esc(t.flat)}</a></td><td>${esc(t.ref)}</td><td>${esc(dateText(t.start))}</td><td>${esc(dateText(t.end))}</td>
        <td>${esc(tenancyStatus(t))}</td><td><button type="button" class="link" data-act="tenancy-edit" data-id="${esc(t.id)}" aria-label="Change tenancy ${esc(t.ref)}">Change</button></td></tr>`).join('')}
    </tbody></table>` : '<div class="card empty"><strong>No tenancies found</strong></div>'}`;
  $('tfilter').oninput = (e) => { s.tfilter = e.target.value; soon(); };
}

async function logPage() {
  $('title').textContent = 'Log';
  if (!s.logLoaded) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    const r = await api('GET', '/api/log');
    if (r.ok) { s.log = r.entries; s.logLoaded = true; }
  }
  if (route().page !== 'log') return;
  $('page').innerHTML = `<p class="lede">Everything facilities, Luxeia and the system did, newest first.</p>
    <div class="card"><ul class="loglist">${s.log.slice(0, 300).map(logLine).join('') || '<li>Nothing yet.</li>'}</ul></div>`;
}

// --- Luxeia's updates for the building (docs/releases.md › Updating a whole building) ---
const UPDATE_TONE = { stopped: 'red', problem: 'red', unreachable: 'amber', held: 'amber', updating: 'gold', up_to_date: 'green' };
function updatesCard() {
  const u = s.updates;
  if (!u || !u.ok) return `<section class="card settings-card" aria-labelledby="g-updates"><h2 id="g-updates">Luxeia's updates</h2>
    <p class="note">${esc((u && u.error) || "Not set up with Luxeia's update server yet.")}</p></section>`;
  const tone = UPDATE_TONE[u.state] || '';
  const hold = u.local_hold;
  return `<section class="card settings-card" aria-labelledby="g-updates"><h2 id="g-updates">Luxeia's updates</h2>
    <p class="update-state${tone ? ` update-state--${tone}` : ''}" role="status">${esc(u.text)}</p>
    <p class="note">Luxeia approves each update, and the building updates one floor at a time in its window (${esc(u.window_text)}), each floor back and ready before the next. Flats keep running throughout, with their leak protection.${u.hold ? ` Luxeia has held updates until ${esc(dateText(u.hold.until))}.` : ''}</p>
    <div class="table-wrap"><table class="table"><thead><tr><th scope="col">Controller</th><th scope="col">Now</th><th scope="col">Approved</th></tr></thead>
      <tbody>${u.nucs.map((x) => `<tr><td>${esc(x.nuc)}${u.rolling && (u.rolling === x.floor || (u.rolling === 'site' && !x.floor)) ? ' <span class="chip chip--gold">updating</span>' : ''}</td><td>${esc(x.online ? x.now || '–' : 'not answering')}</td><td>${esc(x.approved || '–')}${x.approved && x.now === x.approved ? ' ✓' : ''}</td></tr>`).join('')}</tbody></table></div>
    ${u.stopped ? '<div class="actions"><button type="button" class="btn btn--gold" data-act="updates-retry">Try again</button></div>' : ''}
    <div class="options">
      ${hold ? `<p class="note">Held by facilities until <strong>${esc(dateText(hold.until))}</strong>${hold.reason ? `: ${esc(hold.reason)}` : ''} (${esc(hold.by)}).</p>
        <div class="actions"><button type="button" class="btn" data-act="updates-release">Stop holding updates</button></div>`
        : `<label class="field"><span>Hold updates until (exams, events, moving-in week)</span><input type="date" id="hold-until" min="${todayISO()}"></label>
        <label class="field"><span>Why (for the log)</span><input id="hold-reason" maxlength="200" placeholder="Exams"></label>
        <div class="actions"><button type="button" class="btn" data-act="updates-hold">Hold updates</button></div>`}
    </div></section>`;
}

// --- settings: phone alerts and the building's settings ----------------------------
async function settingsPage() {
  $('title').textContent = 'Settings';
  if (!s.settings || !s.notify || s.settingsChanged) {
    s.settingsChanged = false;
    const [a, b, u] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/notify'), api('GET', '/api/updates')]);
    if (!a.ok || !b.ok) { $('page').innerHTML = '<p class="lede">These couldn\'t be loaded. Try again in a moment.</p>'; return; }
    s.settings = a; s.notify = b; s.updates = u;
  }
  if (route().page !== 'settings') return;
  const n = s.notify;
  const phones = Object.entries(n.phones);
  const phoneName = (id) => n.phones[id] || id;
  const groups = [...new Set(s.settings.schema.map((x) => x.group))];
  const fieldFor = (x) => {
    const v = s.settings.values[x.path], d = s.settings.defaults[x.path];
    const id = `set-${x.path.replace(/\./g, '-')}`;
    const def = x.kind === 'choice' ? (x.choices.find((c) => c[0] === d) || [d, d])[1] : `${d}${x.unit === '°' || x.unit === '%' ? x.unit : ` ${x.unit}`}`;
    const input = x.kind === 'choice'
      ? `<select id="${id}" data-path="${x.path}">${x.choices.map((c) => `<option value="${esc(c[0])}"${c[0] === v ? ' selected' : ''}>${esc(c[1])}</option>`).join('')}</select>`
      : `<span class="unit"><input id="${id}" data-path="${x.path}" type="number" step="${x.step}" min="${x.min}" max="${x.max}" value="${esc(v)}"><span>${esc(x.unit)}</span></span>`;
    return `<label class="setting" for="${id}"><span class="setting__label">${esc(x.label)}<span class="setting__default">${v === d ? 'Default' : `Default ${esc(def)}`}</span></span>${input}</label>`;
  };
  $('page').innerHTML = `
    <p class="lede">Everything here can be changed at any time, and every change goes in the log with your name.</p>
    <section class="card settings-card" aria-labelledby="s-phones"><h2 id="s-phones">Phone alerts</h2>
      ${n.connected ? '' : `<p class="note note--red">Phone alerts can't be sent right now: ${esc(n.error || "the facilities NUC's Home Assistant isn't answering")}.</p>`}
      <p class="note">Phones get alerts through the Home Assistant app, signed in to the facilities NUC's Home Assistant. ${phones.length ? '' : 'No phones are signed in yet.'}</p>
      <ul class="phones">${phones.map(([id, name]) => `<li><span>${esc(name)}</span><button type="button" class="btn" data-act="test-phone" data-phone="${esc(id)}">Send a test</button></li>`).join('')}</ul>
      <div class="table-wrap"><table class="table rules"><thead><tr><th>Alert</th><th>Send</th><th>To</th><th>Through silent mode</th><th>Wait first</th><th>Remind every</th></tr></thead><tbody>
        ${Object.entries(n.rules).map(([k, r]) => `<tr data-rule="${esc(k)}">
          <td class="rules__name">${esc(n.names[k])}</td>
          <td><span class="m-label" aria-hidden="true">Send</span><input type="checkbox" data-f="send" aria-label="Send ${esc(n.names[k])}"${r.send ? ' checked' : ''}></td>
          <td><span class="m-label" aria-hidden="true">To</span><select data-f="phones" aria-label="Who gets ${esc(n.names[k])}"><option value="all">Every phone</option>${phones.map(([id, name]) => `<option value="${esc(id)}"${!r.phones.includes('all') && r.phones[0] === id ? ' selected' : ''}>${esc(name)}</option>`).join('')}</select></td>
          <td><span class="m-label" aria-hidden="true">Through silent mode</span><input type="checkbox" data-f="critical" aria-label="${esc(n.names[k])} breaks through silent mode"${r.critical ? ' checked' : ''}></td>
          <td><span class="m-label" aria-hidden="true">Wait first</span><span class="unit"><input type="number" data-f="delay" min="0" max="1440" step="1" value="${r.delay}" aria-label="Minutes ${esc(n.names[k])} must last first"><span>min</span></span></td>
          <td><span class="m-label" aria-hidden="true">Remind every</span><span class="unit"><input type="number" data-f="repeat" min="0" max="1440" step="1" value="${r.repeat}" aria-label="Minutes between reminders for ${esc(n.names[k])} (0 for none)"><span>min</span></span></td>
        </tr>`).join('')}
      </tbody></table></div>
      <div class="options">
        <label class="check"><input type="checkbox" id="opt-tell"${n.options.tell_others_when_on_it ? ' checked' : ''}> Tell everyone when someone says they're on it</label>
        <label class="field"><span>When an alert is resolved</span><select id="opt-resolved">${[['tell', 'Tell the phones it\'s resolved'], ['remove', 'Remove the notification'], ['nothing', 'Do nothing']].map(([v, l]) => `<option value="${v}"${n.options.when_resolved === v ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
        <label class="field"><span>Opening a notification goes to (the facilities app's address)</span><input id="opt-url" type="url" placeholder="http://…:8700/" value="${esc(n.options.app_url || '')}"></label>
      </div>
      <button type="button" class="btn btn--gold" data-act="save-notify">Save phone alerts</button>
    </section>
    ${updatesCard()}
    ${groups.map((g) => `<section class="card settings-card" aria-labelledby="g-${esc(g)}"><h2 id="g-${esc(g)}">${esc(g)}</h2>
      ${s.settings.schema.filter((x) => x.group === g).map(fieldFor).join('')}</section>`).join('')}
    <div class="actions"><button type="button" class="btn btn--gold" data-act="save-settings">Save building settings</button>
      <button type="button" class="btn" data-act="reset-settings">Back to the defaults</button></div>`;
}

// --- actions -----------------------------------------------------------------------
document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]');
  if (!el || !s.b) return;
  const act = el.dataset.act;
  if (act.startsWith('report-') && reportsClick(act, el)) return;
  const fid = route().id;
  const st = s.b.flats[fid];
  if (act === 'screen-pair' || act === 'pair-go') {
    let flat = fid, code = el.dataset.code;
    if (act === 'screen-pair') {
      const v = await ask({ title: `Set up flat ${fid}'s screen`, ok: 'Set it up',
        fields: [{ html: '<p class="note">The screen shows six letters and numbers when it isn\'t set up.</p>' }, { name: 'code', label: 'The code on the screen', value: '' }],
        check: (x) => (x.code.replace(/[^a-z0-9]/gi, '').length === 6 ? '' : 'Type the six letters and numbers the screen shows.') });
      if (!v) return;
      code = v.code;
    } else {
      flat = $('pair-flat').value;
    }
    const r = await command(flat, 'screen.pair', { code }, `${flat}:screen`);
    if (r.ok) {
      toast(`Flat ${flat}'s screen is set up. It starts by itself in a few seconds.`);
      if (act === 'pair-go') location.hash = `#/flat/${encodeURIComponent(flat)}`;
    }
    return;
  }
  if (act === 'screen-stop') {
    const v = await ask({ title: `Stop flat ${fid}'s screen?`, fields: [{ html: '<p class="note">It stops working at once and shows a set-up code. Use this for a lost or broken screen.</p>' }], ok: 'Stop it', danger: true });
    if (v) {
      const r = await command(fid, 'screen.stop', {}, `${fid}:screen`);
      if (r.ok) toast(`Flat ${fid}'s screen has stopped.`);
    }
    return;
  }
  if (act === 'on-it') {
    el.classList.add('is-busy');
    const r = await api('POST', '/api/alerts/on-it', { key: el.dataset.key });
    if (r.ok) { s.onIt[el.dataset.key] = s.me.name; rebuildAlerts(); render(); toast('Everyone has been told you\'re dealing with it.'); }
    else { el.classList.remove('is-busy'); toast(r.error || "That didn't work."); }
    return;
  }
  if (act === 'updates-hold' || act === 'updates-release') {
    const until = act === 'updates-hold' ? $('hold-until').value : null;
    if (act === 'updates-hold' && !until) { $('hold-until').focus(); toast('Choose the date to hold updates until.'); return; }
    const r = await api('PUT', '/api/updates/hold', { until, reason: act === 'updates-hold' ? $('hold-reason').value : '' });
    if (r.ok) { s.updates = r; toast(until ? 'Held. Nothing will update until then.' : 'No longer held.'); render(); } else toast(r.error);
    return;
  }
  if (act === 'updates-retry') {
    const r = await api('POST', '/api/updates/retry');
    if (r.ok) { s.updates = r; toast('It will try again at the next check, in the window.'); render(); } else toast(r.error);
    return;
  }
  if (act === 'test-phone') {
    const r = await api('POST', '/api/notify/test', { phone: el.dataset.phone });
    toast(r.ok ? `Test sent to ${s.notify.phones[el.dataset.phone]}. Check it arrived.` : r.error);
    return;
  }
  if (act === 'save-notify') {
    const rules = {};
    for (const row of document.querySelectorAll('tr[data-rule]')) {
      const f = (n) => row.querySelector(`[data-f="${n}"]`);
      rules[row.dataset.rule] = { send: f('send').checked, phones: [f('phones').value], critical: f('critical').checked,
        delay: parseInt(f('delay').value || '0', 10), repeat: parseInt(f('repeat').value || '0', 10) };
    }
    const options = { tell_others_when_on_it: $('opt-tell').checked, when_resolved: $('opt-resolved').value, app_url: $('opt-url').value.trim() };
    const r = await api('PUT', '/api/notify', { rules, options });
    if (r.ok) { s.notify = r; toast('Phone alerts saved.'); render(); } else toast(r.error);
    return;
  }
  if (act === 'save-settings' || act === 'reset-settings') {
    const values = {};
    for (const x of s.settings.schema) {
      const input = document.querySelector(`[data-path="${x.path}"]`);
      values[x.path] = act === 'reset-settings' ? s.settings.defaults[x.path] : (x.kind === 'number' ? parseFloat(input.value) : input.value);
    }
    const r = await api('PUT', '/api/settings', { values });
    if (r.ok) { s.settings = r; toast(act === 'reset-settings' ? 'Back to the defaults. Every floor has them now.' : 'Saved. Every floor has the new settings now.'); render(); } else toast(r.error);
    return;
  }
  if (act === 'light') {
    const l = st.lights[Number(el.dataset.circuit)];
    await command(fid, 'lights.set', { circuit: l.circuit, on: !l.on }, `${fid}:light:${l.circuit}`);
  } else if (act === 'lights-off') {
    await command(fid, 'lights.all', { on: false }, `${fid}:lights`);
  } else if (act === 'water-off') {
    const v = await ask({ title: `Turn off flat ${fid}'s water?`, fields: [reasonField], ok: 'Turn it off', danger: true, check: needReason });
    if (v) await command(fid, 'water.close', { reason: v.reason }, `${fid}:water`);
  } else if (act === 'water-on') {
    if (st.water.leak) { toast('The sensor under the shower is still wet. Dry it first.'); return; }
    const v = await ask({ title: `Turn flat ${fid}'s water back on?`, fields: [{ html: '<p class="note">Check the shower tray is dry and nothing is leaking first.</p>' }, reasonField], ok: 'Turn it back on', check: needReason });
    if (v) {
      const r = await command(fid, 'water.reopen', { reason: v.reason }, `${fid}:water`);
      if (r.ok) toast(`Flat ${fid}'s water is turning back on.`);
    }
  } else if (act === 'heat-fixed' || act === 'heat-max') {
    const fixed = act === 'heat-fixed';
    const v = await ask({
      title: fixed ? `Set flat ${fid}'s heating` : `Set a maximum for flat ${fid}`,
      fields: [{ name: 't', label: fixed ? 'Temperature (the tenant can\'t change it)' : 'Highest the tenant can choose', type: 'number', step: '0.5', min: 12, max: 23, value: fixed ? st.heating.target : st.heating.max }, reasonField],
      check: (x) => (Number.isNaN(parseFloat(x.t)) ? 'Choose a temperature.' : needReason(x)),
    });
    if (v) await command(fid, 'heating.override', { [fixed ? 'target' : 'max']: parseFloat(v.t), reason: v.reason }, `${fid}:heat`);
  } else if (act === 'heat-clear') {
    await command(fid, 'heating.override', { target: null }, `${fid}:heat`);
  } else if (act === 'air-set') {
    const v = await ask({ title: `Set flat ${fid}'s ventilation`, fields: [{ name: 'mode', label: 'Run at', options: st.ventilation.modes.map((m) => ({ value: m, label: MODES[m] || m })), value: st.ventilation.mode }, reasonField], check: needReason });
    if (v) await command(fid, 'ventilation.override', { mode: v.mode, reason: v.reason }, `${fid}:air`);
  } else if (act === 'air-clear') {
    await command(fid, 'ventilation.override', { mode: null }, `${fid}:air`);
  } else if (act === 'tenancy-add' || act === 'tenancy-edit') {
    const t = act === 'tenancy-edit' ? s.b.tenancies.find((x) => x.id === el.dataset.id) : null;
    const flats = s.b.floors.flatMap((f) => f.flats);
    const fields = [
      { name: 'flat', label: 'Flat', options: flats.map((f) => ({ value: f, label: `Flat ${f}` })), value: t ? t.flat : flats[0] },
      { name: 'ref', label: "Reference (Incresco's, not the tenant's name)", value: t ? t.ref : '' },
      { name: 'start', label: 'From', type: 'date', value: t ? t.start : todayISO() },
      { name: 'end', label: 'To', type: 'date', value: t ? t.end : '' },
      { name: 'email', label: 'Tenant\'s email, for the phone app (optional)', type: 'email', value: t ? t.email : '' },
    ];
    if (t) fields.push({ html: '<button type="button" class="link" id="tenancy-remove">Remove this tenancy</button>' });
    const p = ask({ title: t ? `Tenancy ${t.ref}` : 'Add a tenancy', fields, check: (x) => (!x.ref.trim() ? 'Give the reference.' : !x.start || !x.end ? 'Give both dates.' : '') });
    const rm = $('tenancy-remove');
    if (rm) rm.onclick = async () => {
      $('dialog').close();
      const sure = await ask({ title: `Remove tenancy ${t.ref}?`, fields: [{ html: `<p class="note">Flat ${esc(t.flat)} goes empty if no other tenancy covers today, and its screen stops working for the tenant.</p>` }], ok: 'Remove it', danger: true });
      if (sure) {
        const r = await api('DELETE', `/api/tenancies/${t.id}`);
        if (r.ok) { s.b.tenancies = s.b.tenancies.filter((x) => x.id !== t.id); toast(`Tenancy ${t.ref} removed.`); render(); } else toast(r.error || "That didn't work.");
      }
    };
    const v = await p;
    if (!v) return;
    const r = await api(t ? 'PUT' : 'POST', t ? `/api/tenancies/${t.id}` : '/api/tenancies', v);
    if (!r.ok) { toast(r.error || "That couldn't be saved."); return; }
    s.b.tenancies = [...s.b.tenancies.filter((x) => x.id !== r.tenancy.id), r.tenancy];
    toast(t ? `Tenancy ${r.tenancy.ref} saved.` : `Tenancy ${r.tenancy.ref} added for flat ${r.tenancy.flat}.`);
    render();
  }
});

// --- signing in and out ------------------------------------------------------------
function signedOut() {
  s.me = null;
  if (s.ws) { const ws = s.ws; s.ws = null; ws.close(); }
  $('shell').hidden = true;
  $('signin').hidden = false;
}

function signedIn(me) {
  s.me = me;
  $('me-name').textContent = me.name;
  $('signin').hidden = true;
  $('shell').hidden = false;
  if (!location.hash) location.replace('#/alerts');
  connect();
  render();
}

$('signin-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const btn = e.target.querySelector('button');
  btn.classList.add('is-busy');
  const r = await api('POST', '/api/sign-in', f);
  btn.classList.remove('is-busy');
  if (!r.ok) { $('signin-error').textContent = r.error || "Couldn't sign in."; return; }
  $('signin-error').textContent = '';
  e.target.reset();
  signedIn(r.me);
});

$('sign-out').addEventListener('click', async () => { await api('POST', '/api/sign-out'); signedOut(); });
window.addEventListener('hashchange', () => { reportsReset(); render(); $('page').focus({ preventScroll: true }); window.scrollTo(0, 0); });
setInterval(() => { if (s.me) render(); }, 30000);

(async () => {
  const r = await api('GET', '/api/me');
  if (r.ok && r.me) signedIn(r.me); else signedOut();
})();
