// The facilities app (docs/apps.md › Facilities app): the whole building
// for the facilities team. Talks only to the site controller.

import { reportsClick, reportsPage, reportsReset } from './reports.js';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const deg = (v) => (v == null ? '–' : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}°`);
const watts = (v) => (v == null ? '–' : `${Math.round(v)} W`);
const MODES = { background: 'Low', normal: 'Normal', boost: 'Boost', purge: 'Purge' };
const BYPASS_SET = { open: 'set open by building management', closed: 'set closed by building management', auto: 'by the room\'s temperature (Settings › Ventilation)', unit: 'left to the unit' };
const can = (right) => !!(s.me && s.me.rights.includes(right));
const CLOSED = new Set(['done', 'cancelled']);
// The page's icons (the sprite in index.html)
const ico = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const icoSq = (name, tone = '') => `<span class="ico-sq${tone ? ` ico-sq--${tone}` : ''}" aria-hidden="true">${ico(name)}</span>`;
const initials = (name) => String(name || '?').replace(/\(.*?\)/g, '').trim().split(/\s+/).slice(0, 2).map((w) => w[0] || '').join('').toUpperCase() || '?';
// Where each page sits in the menu: its group, icon, and the page it's under (for the top bar)
const PLACES = {
  alerts: ['Today', 'bell'], flats: ['Today', 'building'], flat: ['Today', 'building', 'flats', 'Flats'], pair: ['Today', 'building', 'flats', 'Flats'],
  jobs: ['Work', 'wrench'], job: ['Work', 'wrench', 'jobs', 'Jobs'], maintenance: ['Work', 'calendar'], commissioning: ['Work', 'clipboard'],
  commission: ['Work', 'clipboard', 'commissioning', 'Commissioning'], tenancies: ['Residents', 'key'], messages: ['Residents', 'message'],
  devices: ['Building', 'cpu'], policies: ['Building', 'sliders'], reports: ['Building', 'chart'], log: ['Building', 'history'],
  staff: ['Team', 'users'], support: ['Team', 'help'], settings: ['Team', 'gear'], more: ['', 'more'],
};
// A card's heading gets the icon square for what it's about (every card, so they all look alike)
const HEAD_ICONS = [
  [/towel/i, 'thermo'], [/going away/i, 'calendar'],
  [/stands out|finding/i, 'alert'], [/showing|starting|ended|sent/i, 'message'], [/acting|by itself|automatic/i, 'bolt'], [/snooz|mute/i, 'pause'],
  [/water|leak|flush/i, 'drop'], [/heat|temperature|frost/i, 'thermo'], [/ventilation|air/i, 'wind'], [/light/i, 'bulb'],
  [/screen/i, 'monitor'], [/tenant|phone app|invite/i, 'phone'], [/power|electric|energy/i, 'bolt'], [/inside/i, 'thermo'],
  [/job/i, 'wrench'], [/recent|log|history/i, 'history'], [/phone|alert|escalat/i, 'bell'], [/update/i, 'refresh'],
  [/setting|option/i, 'sliders'], [/role|staff|people|team/i, 'users'], [/import|spreadsheet/i, 'upload'], [/move|turnover|tenanc/i, 'key'],
  [/message/i, 'message'], [/device|firmware|batter/i, 'cpu'], [/commission|sign|check|test/i, 'clipboard'], [/maintenance|register|due/i, 'calendar'],
  [/polic/i, 'sliders'], [/report|figure|cost|money|£/i, 'chart'], [/support|help|luxeia/i, 'help'], [/floor|building|flat/i, 'building'],
];
const TILE_ICONS = [
  [/overdue|late/i, 'clock'], [/due soon/i, 'calendar'], [/not recorded/i, 'clipboard'], [/flush|water|litre/i, 'drop'],
  [/batter/i, 'bolt'], [/signed off/i, 'check'], [/need a look|attention|problem/i, 'alert'], [/now|kw|electric|energy|today/i, 'bolt'],
  [/avoidable|cost|£|spend/i, 'pound'], [/occup|tenanc/i, 'key'], [/alert/i, 'bell'], [/comfort|temperature|heat/i, 'thermo'],
  [/the building/i, 'building'], [/floors/i, 'layers'],
];
function decorate(root) {
  // A page's own buttons (Add someone, Send a message) sit beside its title, as in Luxeia's other tools
  const head = root.querySelector('.toolbar--head');
  if (head) { $('page-actions').replaceChildren(...head.childNodes); head.remove(); }
  for (const h of root.querySelectorAll('.card > h2, .quiet__head')) {
    if (h.querySelector('.ico-sq')) continue;
    const words = h.textContent;
    const hit = HEAD_ICONS.find(([re]) => re.test(words));
    h.insertAdjacentHTML('afterbegin', icoSq(hit ? hit[1] : 'layers'));
  }
  // Every figure tile gets its icon square too
  for (const l of root.querySelectorAll('.tile__label')) {
    if (l.querySelector('.ico-sq')) continue;
    const tile = l.closest('.tile');
    const hit = TILE_ICONS.find(([re]) => re.test(l.textContent)) || HEAD_ICONS.find(([re]) => re.test(l.textContent));
    const tone = tile && tile.classList.contains('tile--bad') ? 'red' : tile && tile.classList.contains('tile--warn') ? 'amber' : '';
    l.insertAdjacentHTML('afterbegin', icoSq(hit ? hit[1] : 'chart', tone));
  }
  for (const e of root.querySelectorAll('.card.empty')) {
    if (e.querySelector('.ico-sq')) continue;
    const bad = /n't|not |can't|couldn't/i.test(e.textContent);
    e.insertAdjacentHTML('afterbegin', icoSq(bad ? 'alert' : 'check', bad ? 'amber' : 'green'));
  }
}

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
  j: null,            // jobs, from the site controller (only those this person may see)
  jfilter: '',        // Jobs page: yours, open, overdue, done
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
  s.meta = Object.fromEntries(r.alerts.map((a) => [a.key, { snoozed: a.snoozed, escalated: a.escalated, luxeia: a.luxeia, auto: a.auto }]));
  $('building-name').textContent = r.building.name;
  await loadJobs();
  render();
}

async function loadJobs() {
  if (!can('view') && !can('jobs.work') && !can('jobs.manage')) return;
  const r = await api('GET', '/api/jobs');
  if (r.ok) s.j = r;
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
    else if (m.type === 'floor') Object.assign(s.b.floors.find((f) => f.id === m.data.floor) || {}, m.data, m.data.online ? { joined: true } : {});
    else if (m.type === 'occupancy') s.b.occupancy = m.data;
    else if (m.type === 'bus') s.b.bus = m.data.ok;
    else if (m.type === 'alerts') {
      s.onIt = Object.fromEntries(m.data.filter((a) => a.on_it).map((a) => [a.key, a.on_it]));
      // snoozing, muting and escalation: the building's view has them all
      clearTimeout(s.reloadTimer);
      s.reloadTimer = setTimeout(load, 300);
    }
    else if (m.type === 'flats') { clearTimeout(s.reloadTimer); s.reloadTimer = setTimeout(load, 300); }  // flats found in, or gone from, a floor's Home Assistant
    else if (m.type === 'tenant_app') s.b.tenant_app = { ...(s.b.tenant_app || {}), [m.data.tenancy]: m.data.status };
    else if (m.type === 'settings') s.settingsChanged = true;
    else if (m.type === 'lockdown') { s.b.lockdown = m.data; s.settingsChanged = true; lockdownNote(); if (route().page === 'settings') soon(); }
    else if (m.type === 'updates') { s.updates = { ok: true, ...m.data }; if (route().page === 'settings') soon(); }
    else if (m.type === 'job' && s.j) {
      s.j.jobs = s.j.jobs.filter((x) => x.id !== m.data.id);
      if (!m.data.gone) s.j.jobs.push(m.data);
      // a contractor's flats follow their jobs
      if (!can('view')) load();
    }
    else if (m.type === 'log') {
      if (Object.values(s.logf || {}).some(Boolean)) s.logLoaded = false;  // filtered: asked again
      else { s.log.unshift(m.data); s.logMatched = (s.logMatched || 0) + 1; }
      if (s.flatLog && m.data.flat === s.flatLog.fid) s.flatLog.entries.unshift(m.data);
    }
    rebuildAlerts();
    // Pages where someone may be typing or reading only get the menu's count updated
    const typing = ['tenancies', 'log', 'settings', 'staff', 'maintenance', 'messages', 'support', 'devices', 'policies', 'commissioning', 'commission'].includes(route().page) || (route().page === 'job' && m.type !== 'job');
    soon(!typing || m.type === 'log' && route().page === 'log');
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
  for (const f of s.b.floors) if (!f.online && f.joined === false) {
    // Being set up: never joined the site bus. Calm, with what to do (the site controller sends no phone alert)
    out.push({ id: 'floor_joining', level: 'amber', flat: '', floor: f.id, since: 0, text: `Floor ${f.id} hasn't joined the building yet`,
      do: "On that floor's NUC, install the Luxeia building controller add-on and type its set-up code (on Luxeia's admin page, Buildings). It joins by itself within a few minutes." });
  } else if (!f.online && s.b.lockdown && s.b.lockdown.level >= 3) {
    // Isolated on purpose: calm, and no phone alert (the site controller's list says the same)
    out.push({ id: 'floor_isolated', level: 'amber', flat: '', floor: f.id, since: 0, text: `Floor ${f.id} is isolated: it runs its flats on its own`,
      do: "The building is in Isolate. Its flats keep their heating, lights and leak protection; Luxeia ends it." });
  } else if (!f.online) {
    out.push({ id: 'floor_offline', level: 'red', flat: '', floor: f.id, since: f.at || 0, text: `Floor ${f.id}'s controller isn't answering`,
      do: "Check the floor's NUC has power and network. Its flats keep running as they were." });
  }
  // The building's own: a flat in two floors' Home Assistant, a floor's areas needing a look
  for (const a of s.b.extra_alerts || []) out.push({ ...a });
  out.sort((a, b) => (a.level !== 'red') - (b.level !== 'red') || (a.since || 0) - (b.since || 0));
  for (const a of out) {
    a.key = `${a.floor}:${a.flat}:${a.id}`;
    a.on_it = s.onIt[a.key];
    Object.assign(a, (s.meta || {})[a.key] || {});
    const mute = (s.b.mutes || []).find((m) => m.flat === a.flat && m.kind === a.id);
    if (mute) { a.quiet = 'muted'; a.muted = mute; } else if (a.snoozed && a.snoozed.until * 1000 > now().getTime()) a.quiet = 'snoozed';
  }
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
function ask({ title, fields, ok = 'Save', danger = false, check, noCancel = false }) {
  return new Promise((resolve) => {
    const d = $('dialog');
    $('dialog-title').textContent = title;
    $('dialog-error').textContent = '';
    $('dialog-body').innerHTML = fields.map((f) => f.html || `<label class="field"><span>${esc(f.label)}</span>${
      f.options ? `<select name="${f.name}">${f.options.map((o) => `<option value="${esc(o.value)}"${o.value === f.value ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`
      : f.textarea ? `<textarea name="${f.name}" rows="${f.rows || 4}" maxlength="2000">${esc(f.value ?? '')}</textarea>`
      : `<input name="${f.name}" type="${f.type || 'text'}" value="${esc(f.value ?? '')}"${f.step ? ` step="${f.step}"` : ''}${f.min != null ? ` min="${f.min}"` : ''}${f.max != null ? ` max="${f.max}"` : ''}${f.auto ? ` autocomplete="${f.auto}"` : ' autocomplete="off"'}>`}</label>`).join('');
    const okBtn = $('dialog-ok');
    okBtn.textContent = ok;
    okBtn.className = `btn ${danger ? 'btn--red' : 'btn--gold'}`;
    $('dialog-cancel').hidden = noCancel;
    const done = (v) => { d.close(); $('dialog-form').onsubmit = null; $('dialog-cancel').onclick = null; resolve(v); };
    $('dialog-cancel').onclick = () => done(null);
    d.oncancel = () => done(null);
    $('dialog-form').onsubmit = (e) => {
      e.preventDefault();
      const fd = new FormData($('dialog-form'));
      const values = Object.fromEntries(fd);
      for (const el of $('dialog-form').querySelectorAll('[data-multi]')) values[el.name] = fd.getAll(el.name);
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
  const [, page = can('view') ? 'alerts' : 'jobs', id] = location.hash.replace(/^#/, '').split('/');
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
    if (a.dataset.need) a.hidden = !a.dataset.need.split(' ').some(can);
    const cur = a.dataset.page === page || (page === 'flat' && a.dataset.page === 'flats') || (page === 'job' && a.dataset.page === 'jobs') || (page === 'commission' && a.dataset.page === 'commissioning');
    a.classList.toggle('is-current', cur);
    if (cur) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  // A menu group's label shows only if this person has a page in it
  for (const g of document.querySelectorAll('.nav__group')) {
    let n = g.nextElementSibling, any = false;
    while (n && !n.classList.contains('nav__group')) { if (n.classList.contains('nav__item') && !n.hidden && !n.classList.contains('nav__item--phone')) any = true; n = n.nextElementSibling; }
    g.hidden = !any;
  }
  $('clock').innerHTML = s.b ? `<strong>${esc(time(now()))}</strong><span>${esc(new Intl.DateTimeFormat('en-GB', { weekday: 'short', day: 'numeric', month: 'short', timeZone: tz() }).format(now()))}</span>` : '';
  $('top-new').hidden = !can('jobs.manage') || page === 'jobs';
  lockdownNote();
  $('conn').textContent = s.live === 'down' ? "Reconnecting to the building…" : s.b && !s.b.bus ? 'The site bus is reconnecting…' : '';
  const reds = s.b ? s.b.alerts.filter((a) => a.level === 'red' && !a.quiet).length : 0;
  const all = s.b ? s.b.alerts.filter((a) => !a.quiet).length : 0;
  const badge = $('alert-count');
  badge.hidden = !all;
  badge.textContent = all;
  badge.classList.toggle('badge--amber', !reds);
  badge.setAttribute('aria-label', `${all} alert${all === 1 ? '' : 's'}`);
  const mine = s.j ? s.j.jobs.filter((x) => x.assignee === s.me.email && !CLOSED.has(x.status)) : [];
  const jb = $('job-count');
  jb.hidden = !mine.length;
  jb.textContent = mine.length;
  jb.classList.toggle('badge--amber', !mine.some(overdue));
  jb.setAttribute('aria-label', `${mine.length} job${mine.length === 1 ? '' : 's'} for you`);
  $('back').hidden = page !== 'flat' && page !== 'job' && page !== 'commission';
  $('back').href = page === 'job' ? '#/jobs' : page === 'commission' ? '#/commissioning' : '#/flats';
  $('back').setAttribute('aria-label', page === 'job' ? 'Back to jobs' : page === 'commission' ? 'Back to commissioning' : 'Back to all flats');
  if (!s.b) { $('title').textContent = 'Opening…'; $('page').innerHTML = ''; return; }
  if (!full) return;
  $('page-actions').replaceChildren();
  const keepFocus = document.activeElement && document.activeElement.id;
  if (page === 'flats') flatsPage();
  else if (page === 'flat') flatPage(id);
  else if (page === 'tenancies') tenanciesPage();
  else if (page === 'log') logPage();
  else if (page === 'reports') reportsPage(REPORTS);
  else if (page === 'settings') settingsPage();
  else if (page === 'jobs') jobsPage();
  else if (page === 'job') jobPage(id);
  else if (page === 'staff') staffPage();
  else if (page === 'maintenance') maintenancePage();
  else if (page === 'messages') messagesPage();
  else if (page === 'policies') policiesPage();
  else if (page === 'commissioning') commissioningPage();
  else if (page === 'commission') commissionFlatPage(id);
  else if (page === 'devices') devicesPage();
  else if (page === 'support') supportPage();
  else if (page === 'more') morePage();
  else if (page === 'pair') pairPage(id, location.hash.split('/')[3] || '');
  else alertsPage();
  crumbs(page);
  decorate($('page'));
  if (keepFocus && $(keepFocus)) $(keepFocus).focus();
}

// The top bar: the menu group, the page it's under (if any) and this page
function crumbs(page) {
  const [group, icon, parent, parentName] = PLACES[page] || PLACES.alerts;
  const sep = '<svg class="ico crumbs__sep" aria-hidden="true"><use href="#i-chev-right"/></svg>';
  const here = $('title').textContent;
  $('crumbs').innerHTML = `${ico(icon)}${group ? `<span>${esc(group)}</span>${sep}` : ''}${parent ? `<a href="#/${parent}">${esc(parentName)}</a>${sep}` : ''}<span class="crumbs__here">${esc(here)}</span>`;
}

// What the reports page needs from the app
const REPORTS = {
  api, tz, today: todayISO,
  page: () => route().page,
  buildingName: () => (s.b ? s.b.building.name : ''),
  setTitle: (t) => { $('title').textContent = t; crumbs('reports'); },
  setPage: (html) => { $('page').innerHTML = html; decorate($('page')); },
};

const NO_MUTE = new Set(['leak', 'water_off', 'floor_offline', 'valve_offline', 'flood_unplugged', 'leak_guard', 'water_running']);
function escalationText(a) {
  const out = [];
  if (a.auto) out.push(`It acted by itself at ${time(new Date(a.auto * 1000))}`);
  if (a.luxeia) out.push(`Luxeia told at ${time(new Date(a.luxeia * 1000))}`);
  if (a.escalated) out.push(`More phones told at ${time(new Date(a.escalated * 1000))}`);
  return out.length ? `<div class="alert__esc">Nobody said they were on it: ${esc(out.join(' · '))}</div>` : '';
}

function alertsPage() {
  $('title').textContent = 'Alerts';
  const live = s.b.alerts.filter((a) => !a.quiet);
  const quiet = s.b.alerts.filter((a) => a.quiet);
  const mutesAlone = (s.b.mutes || []).filter((m) => !s.b.alerts.some((a) => a.flat === m.flat && a.id === m.kind));
  const reds = live.filter((a) => a.level === 'red').length;
  // The building at a glance (as Luxeia's other tools open on their figures)
  const floorsUp = s.b.floors.filter((f) => f.online).length;
  const occ = Object.values(s.b.occupancy || {});
  const openJobs = s.j ? s.j.jobs.filter((j) => !CLOSED.has(j.status)) : null;
  const lateJobs = openJobs ? openJobs.filter(overdue).length : 0;
  const stat = (icon, tone, label, value, sub, href) => `<${href ? `a href="${href}"` : 'div'} class="stat${tone ? ` stat--${tone}` : ''}">
      <span class="stat__head">${icoSq(icon, tone)}${esc(label)}</span><span class="stat__value">${esc(value)}</span><span class="stat__sub">${esc(sub)}</span></${href ? 'a' : 'div'}>`;
  const stats = `<div class="stats">
      ${stat('alert', reds ? 'red' : '', 'Need someone now', reds, reds ? 'urgent: deal with these first' : 'nothing urgent')}
      ${stat('bell', live.length - reds ? 'amber' : '', 'To look at', live.length - reds, quiet.length ? `${quiet.length} snoozed or muted` : 'when you have a moment')}
      ${stat('signal', floorsUp < s.b.floors.length ? 'amber' : '', 'Floors answering', `${floorsUp} of ${s.b.floors.length}`, floorsUp < s.b.floors.length ? 'flats keep running by themselves' : 'every floor on the site bus')}
      ${stat('building', '', 'Flats occupied', `${occ.filter(Boolean).length} of ${occ.length}`, `${occ.length - occ.filter(Boolean).length} empty`, '#/flats')}
      ${openJobs ? stat('wrench', lateJobs ? 'red' : '', 'Open jobs', openJobs.length, lateJobs ? `${lateJobs} overdue` : 'none overdue', '#/jobs') : ''}
    </div>`;
  const top = !live.length
    ? `<div class="card empty"><strong>Nothing needs you</strong>${quiet.length ? 'Apart from what\'s snoozed or muted below, every' : 'Every'} flat and floor is running as it should.</div>`
    : `<p class="lede">${reds ? `${reds} need${reds === 1 ? 's' : ''} someone now` : 'Nothing urgent'}${live.length > reds ? ` · ${live.length - reds} to look at` : ''}</p>`
    + live.map((a) => `<div class="alert alert--${a.level}">
        <span class="alert__bar"></span>
        ${icoSq(a.level === 'red' ? 'alert' : 'bell', a.level === 'red' ? 'red' : 'amber')}
        <div>
          <div class="alert__text">${esc(a.text)}</div>
          <div class="alert__where">${a.flat ? `Flat ${esc(a.flat)} · ` : ''}Floor ${esc(a.floor)}${a.since ? ` · ${esc(ago(a.since))}` : ''}</div>
          <div class="alert__do">${esc(a.do)}</div>
          ${a.on_it ? `<div class="alert__onit">${esc(a.on_it)} is dealing with it</div>` : escalationText(a)}
        </div>
        <div class="alert__acts">
          ${a.on_it || !can('alerts') ? '' : `<button type="button" class="btn btn--gold" data-act="on-it" data-key="${esc(a.key)}">I'm on it</button>`}
          ${a.flat ? `<a class="btn" href="#/flat/${encodeURIComponent(a.flat)}">Open flat ${esc(a.flat)}</a>` : ''}
          ${unblockButton(a, a.floor)}
          ${jobForAlert(a)}
          ${can('alerts') ? `<button type="button" class="btn btn--quiet" data-act="alert-snooze" data-key="${esc(a.key)}">Snooze</button>` : ''}
          ${can('settings') && a.flat && !NO_MUTE.has(a.id) ? `<button type="button" class="btn btn--quiet" data-act="alert-mute" data-key="${esc(a.key)}">Mute</button>` : ''}
        </div>
      </div>`).join('');
  const quietHtml = quiet.length || mutesAlone.length ? `<section class="quiet" aria-labelledby="quiet-h"><h2 id="quiet-h" class="quiet__head">Snoozed and muted</h2>
      ${quiet.map((a) => `<div class="quiet__row">
        <div><strong>${a.flat ? `Flat ${esc(a.flat)}: ` : ''}${esc(a.text)}</strong>
          <div class="muted small">${a.quiet === 'muted' ? `Muted until ${esc(dateText(a.muted.until))} by ${esc(a.muted.by)}: “${esc(a.muted.reason)}”` : `Snoozed until ${esc(when(a.snoozed.until))} by ${esc(a.snoozed.by)}: “${esc(a.snoozed.reason)}”`}</div></div>
        ${a.quiet === 'muted' ? (can('settings') ? `<button type="button" class="btn" data-act="alert-unmute" data-id="${esc(a.muted.id)}">Unmute</button>` : '') : (can('alerts') ? `<button type="button" class="btn" data-act="alert-wake" data-key="${esc(a.key)}">Wake it</button>` : '')}
      </div>`).join('')}
      ${mutesAlone.map((m) => `<div class="quiet__row"><div><strong>Flat ${esc(m.flat)}: ${esc((s.b.alert_names || {})[m.kind] || m.kind)}</strong>
        <div class="muted small">Muted until ${esc(dateText(m.until))} by ${esc(m.by)}: “${esc(m.reason)}” (not showing now)</div></div>
        ${can('settings') ? `<button type="button" class="btn" data-act="alert-unmute" data-id="${esc(m.id)}">Unmute</button>` : ''}</div>`).join('')}
    </section>` : '';
  $('page').innerHTML = (can('view') ? stats : '') + top + quietHtml;
}

// Letting an address back into a floor's Home Assistant after it blocked it for wrong sign-ins
// (luxeia_floor/signin.py, docs/sign-in-bans.md): a flat's screen, or something else on the floor
function unblockButton(a, floor) {
  if (!a.address) return '';
  if (a.id === 'screen_blocked' && can('screens')) {
    return `<button type="button" class="btn btn--gold" data-act="unblock" data-floor="${esc(floor)}" data-address="${esc(a.address)}" data-flat="${esc(a.flat || '')}">Let the screen back in</button>`;
  }
  if (a.id === 'sign_in_blocked' && can('settings')) {
    return `<button type="button" class="btn" data-act="unblock" data-floor="${esc(floor)}" data-address="${esc(a.address)}" data-flat="">Let it back in</button>`;
  }
  return '';
}

async function alertsClick(act, el) {
  if (act === 'unblock') {
    const { floor, address, flat } = el.dataset;
    const what = flat ? `flat ${flat}'s screen` : address;
    const v = await ask({ title: `Let ${what} back in?`, ok: 'Let it back in',
      fields: [{ html: `<p class="note">${flat ? 'Someone typed wrong Home Assistant passwords on the screen. Speak to the tenant first: if it happens again, it\'s blocked again.' : 'Only if you know whose it is (an engineer\'s laptop, say).'} Floor ${esc(floor)}'s Home Assistant restarts to let it in: about a minute, and the flats keep running and keep their leak protection.</p>` }, reasonField],
      check: needReason });
    if (!v) return true;
    const r = await api('POST', `/api/floors/${encodeURIComponent(floor)}/unblock`, { address, reason: v.reason });
    if (r.ok) { toast(`Let back in. Floor ${floor}'s Home Assistant is restarting: about a minute.`); await load(); } else toast(r.error || "That didn't work.");
    return true;
  }
  if (act === 'alert-snooze') {
    const a = s.b.alerts.find((x) => x.key === el.dataset.key);
    if (!a) return true;
    const hours = a.level === 'red' ? [['0.5', '30 minutes'], ['1', '1 hour'], ['2', '2 hours'], ['4', '4 hours']] : [['1', '1 hour'], ['4', '4 hours'], ['8', '8 hours'], ['24', 'A day']];
    const v = await ask({ title: `Snooze “${a.text}”${a.flat ? ` in flat ${a.flat}` : ''}?`, ok: 'Snooze it',
      fields: [{ html: `<p class="note">It stays on this page, apart, and phones aren't reminded or escalated until then. It comes back by itself.${a.level === 'red' ? ' An urgent alert can be snoozed for up to 4 hours.' : ''}</p>` },
        { name: 'hours', label: 'For', options: hours.map(([v2, l]) => ({ value: v2, label: l })), value: hours[1][0] }, reasonField], check: needReason });
    if (!v) return true;
    const r = await api('POST', '/api/alerts/snooze', { key: a.key, hours: parseFloat(v.hours), reason: v.reason });
    if (r.ok) { toast('Snoozed.'); await load(); } else toast(r.error);
    return true;
  }
  if (act === 'alert-wake') {
    const r = await api('POST', '/api/alerts/wake', { key: el.dataset.key });
    if (r.ok) { toast('It\'s back on the list.'); await load(); } else toast(r.error || "That didn't work.");
    return true;
  }
  if (act === 'alert-mute') {
    const a = s.b.alerts.find((x) => x.key === el.dataset.key);
    if (!a) return true;
    const max = new Date(now().getTime() + 90 * 86400000);
    const v = await ask({ title: `Mute “${a.text}” for flat ${a.flat}?`, ok: 'Mute it',
      fields: [{ html: '<p class="note">For something known that will last a while (a flat being redecorated, a sensor waiting for a part). Only this kind of alert, only this flat. Urgent alerts about water can\'t be muted.</p>' },
        { name: 'until', label: 'Until (up to 90 days)', type: 'date', min: todayISO(), max: new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(max), value: '' }, reasonField],
      check: (x) => (!x.until ? 'Choose the date.' : needReason(x)) });
    if (!v) return true;
    const r = await api('POST', '/api/alerts/mute', { flat: a.flat, kind: a.id, until: v.until, reason: v.reason });
    if (r.ok) { toast(`Muted until ${dateText(v.until)}.`); await load(); } else toast(r.error);
    return true;
  }
  if (act === 'alert-unmute') {
    const r = await api('DELETE', `/api/alerts/mute/${encodeURIComponent(el.dataset.id)}`);
    if (r.ok) { toast('No longer muted.'); await load(); } else toast(r.error || "That didn't work.");
    return true;
  }
  return false;
}

function flatClass(fid) {
  const st = s.b.flats[fid];
  if (!st) return { cls: 'flat--offline', flag: '', label: 'Not heard from' };
  const red = (st.alerts || []).some((a) => a.level === 'red');
  const amber = (st.alerts || []).length > 0;
  const leak = st.water && (st.water.leak || st.water.latched);
  return {
    cls: [st.occupied ? '' : 'flat--void', red ? 'flat--red' : amber ? 'flat--amber' : ''].join(' '),
    flag: leak ? 'Leak' : red ? 'Alert' : amber ? 'Check' : st.maintenance ? 'Maintenance' : '',
    label: st.occupied ? 'Occupied' : 'Empty',
  };
}

// --- the live view (docs/live-view.md): flats coloured by what they're doing now ---------
const LIVE = {
  status: { label: 'Alerts and occupancy' },
  lights: { label: 'Lights on', value: (st) => (st.lights || []).filter((l) => l.on).length, text: (v) => (v ? `${v} on` : 'Off'), bands: [[0, 'Off'], [1, '1 on'], [2, '2 on'], [3, '3 on'], [4, '4 or more']] },
  power: { label: 'Power now', value: (st) => { const p = st.power || {}; return typeof p.whole_flat === 'number' ? p.whole_flat : null; }, text: (v) => watts(v), bands: [[0, 'Under 50 W'], [50, '50 to 200 W'], [200, '200 to 500 W'], [500, '500 W to 1 kW'], [1000, 'Over 1 kW']] },
  temperature: { label: 'Temperature', value: (st) => (st.environment || {}).temperature, text: (v) => deg(v), bands: [[-99, 'Under 16°'], [16, '16° to 18°'], [18, '18° to 21°'], [21, '21° to 24°'], [24, 'Over 24°']] },
  humidity: { label: 'Humidity', value: (st) => (st.environment || {}).humidity, text: (v) => `${Math.round(v)}%`, bands: [[0, 'Under 40%'], [40, '40% to 55%'], [55, '55% to 65%'], [65, '65% to 75%'], [75, 'Over 75%']] },
  co2: { label: 'CO₂', value: (st) => (st.environment || {}).co2, text: (v) => `${Math.round(v)} ppm`, bands: [[0, 'Under 800 ppm'], [800, '800 to 1,000'], [1000, '1,000 to 1,500'], [1500, '1,500 to 2,000'], [2000, 'Over 2,000']] },
};
function band(spec, v) { let b = 0; spec.bands.forEach(([from], i) => { if (v >= from) b = i; }); return b; }
const kw = (w) => (w >= 1000 ? `${(w / 1000).toFixed(1)} kW` : `${Math.round(w)} W`);
const CIRCUIT_NAMES = { sockets: 'Sockets', lights: 'Lights', other: 'Everything else' };
function circuitName(c) { return CIRCUIT_NAMES[c] || (c.startsWith('appliance:') ? c.slice(10).replace(/_/g, ' ').replace(/^./, (x) => x.toUpperCase()) : c); }

function powerCard() {
  const p = s.power;
  if (!p) return '<section class="card power-card" aria-labelledby="pw-h"><h2 id="pw-h">Live power</h2><p class="note">Loading…</p></section>';
  const price = (k) => `£${(k * p.price_p / 100).toFixed(2)}`;
  const circuits = Object.entries(p.circuits_now).sort((a, b) => b[1] - a[1]);
  return `<section class="card power-card" aria-labelledby="pw-h"><h2 id="pw-h">Live power</h2>
    <div class="tiles">
      <div class="tile"><span class="tile__label">Now</span><strong class="tile__value">${kw(p.now_w)}</strong><span class="tile__sub">every flat that reports</span></div>
      <div class="tile"><span class="tile__label">Today so far</span><strong class="tile__value">${p.today_kwh.toFixed(1)} kWh</strong><span class="tile__sub">${price(p.today_kwh)} at ${p.price_p}p a kWh</span></div>
      <div class="tile${p.void_kwh >= 0.5 ? ' tile--warn' : ''}"><span class="tile__label">Avoidable today</span><strong class="tile__value">£${p.void_pounds.toFixed(2)}</strong><span class="tile__sub">${p.void_kwh.toFixed(1)} kWh used in empty flats</span></div>
    </div>
    <div class="power-split">
      <div><h3 class="mini">By floor, now</h3><ul class="bars">${p.floors.map((f) => `<li><span>Floor ${esc(f.floor)}</span><span class="bar" role="img" aria-label="${kw(f.now_w)}"><span class="bar__fill" data-pct="${p.now_w ? Math.round(f.now_w / Math.max(...p.floors.map((x) => x.now_w), 1) * 100) : 0}"></span></span><span>${kw(f.now_w)}</span></li>`).join('')}</ul></div>
      <div><h3 class="mini">By circuit, now</h3><ul class="bars">${circuits.map(([c, w]) => `<li><span>${esc(circuitName(c))}</span><span class="bar" role="img" aria-label="${kw(w)}"><span class="bar__fill" data-pct="${Math.round(w / Math.max(circuits[0][1], 1) * 100)}"></span></span><span>${kw(w)}</span></li>`).join('') || '<li class="note">No circuits reporting.</li>'}</ul></div>
    </div>
    ${p.void_flats.length ? `<p class="note">Empty flats using the most today: ${p.void_flats.slice(0, 5).map((v) => `<a href="#/flat/${encodeURIComponent(v.flat)}">${esc(v.flat)}</a> ${v.kwh.toFixed(2)} kWh`).join(' · ')}</p>` : ''}
  </section>`;
}

function loadPower(force) {
  if (!force && s.powerAt && Date.now() - s.powerAt < 30000) return;
  s.powerAt = Date.now();
  api('GET', '/api/power').then((r) => { if (r.ok) { s.power = r; if (route().page === 'flats') render(); } });
}

function flatsPage() {
  $('title').textContent = 'Flats';
  const occ = Object.values(s.b.occupancy || {});
  const metric = LIVE[s.live_by] ? s.live_by : 'status';
  const spec = LIVE[metric];
  const q = (s.flatq || '').trim().toLowerCase();
  if (can('view')) loadPower();
  $('page').innerHTML = `<p class="lede">${occ.filter(Boolean).length} occupied · ${occ.filter((v) => !v).length} empty</p>
    ${can('view') ? powerCard() : ''}
    <div class="toolbar">
      <label><span class="sr">Find a flat</span><input id="flatq" type="search" placeholder="Find a flat (type its number)" value="${esc(s.flatq || '')}" aria-label="Find a flat"></label>
      <span class="toolbar__end"><label class="inline-field" for="live-by"><span>Colour by</span><select id="live-by">${Object.entries(LIVE).map(([k, v]) => `<option value="${k}"${k === metric ? ' selected' : ''}>${esc(v.label)}</option>`).join('')}</select></label></span>
    </div>
    ${spec.bands ? `<ul class="legend" aria-label="What the colours mean">${spec.bands.map(([, label], i) => `<li><span class="legend__key band-${i}"></span>${esc(label)}</li>`).join('')}<li><span class="legend__key band-none"></span>No reading</li></ul>` : ''}`
    + s.b.floors.map((f) => {
      const list = f.flats.filter((fid) => !q || fid.toLowerCase().includes(q) || fid.replace('.', '').includes(q));
      if (!list.length) return '';
      return `<section class="floor" aria-labelledby="floor-${esc(f.id)}">
        <div class="floor__head"><h2 id="floor-${esc(f.id)}">Floor ${esc(f.id)}</h2><span>${f.online ? `${f.flats.length} flats` : "Its controller isn't answering"}${floorMaintenanceWords(f)}</span>
          ${can('control') && f.online ? `<button type="button" class="btn btn--small" data-act="floor-mm" data-floor="${esc(f.id)}">${floorInMaintenance(f) ? 'End maintenance mode' : 'Maintenance mode'}<span class="sr"> for floor ${esc(f.id)}</span></button>` : ''}</div>
        <div class="flats">${list.map((fid) => {
          const st = s.b.flats[fid];
          const c = flatClass(fid);
          let shown = st && st.environment && st.environment.temperature != null ? deg(st.environment.temperature) : '';
          let cls = c.cls;
          let extra = '';
          if (spec.bands) {
            const v = st ? spec.value(st) : null;
            shown = v == null ? 'No reading' : spec.text(v);
            cls = `${st && !st.occupied ? 'flat--void' : ''} live band-${v == null ? 'none' : band(spec, v)}`;
            extra = `, ${spec.label} ${shown}`;
          }
          return `<a class="flat ${cls}" href="#/flat/${encodeURIComponent(fid)}" aria-label="Flat ${esc(fid)}, ${esc(c.label)}${c.flag ? `, ${esc(c.flag)}` : ''}${esc(extra)}">
            <span class="flat__id">${esc(fid)}</span><span class="flat__state">${esc(c.label)}</span><span class="flat__temp">${esc(shown)}</span>
            ${c.flag && !spec.bands ? `<span class="flat__flag">${esc(c.flag)}</span>` : ''}</a>`;
        }).join('')}</div></section>`;
    }).join('') + (q && !s.b.floors.some((f) => f.flats.some((fid) => fid.includes(q) || fid.replace('.', '').includes(q))) ? '<div class="card empty"><strong>No flat matches</strong>Try its number, like 3.04.</div>' : '');
  for (const b of document.querySelectorAll('.bar__fill')) b.style.width = `${Math.max(2, Math.min(100, Number(b.dataset.pct)))}%`;
  $('live-by').onchange = (e) => { s.live_by = e.target.value; render(); };
  $('flatq').oninput = (e) => { s.flatq = e.target.value; soon(); };
  $('flatq').onkeydown = (e) => {
    if (e.key !== 'Enter') return;
    const v = e.target.value.trim();
    const all = s.b.floors.flatMap((f) => f.flats);
    const hit = all.find((fid) => fid === v || fid.replace('.', '') === v.replace('.', '')) || (all.filter((fid) => fid.includes(v)).length === 1 && all.find((fid) => fid.includes(v)));
    if (hit) location.hash = `#/flat/${encodeURIComponent(hit)}`;
  };
}

// --- maintenance mode (docs/maintenance-mode.md) -------------------------------------------
function policyName(pid) { return (s.b.policy_names || {})[pid] || pid; }
function floorInMaintenance(f) { return f.flats.some((fid) => ((s.b.flats[fid] || {}).maintenance || {}).scope === 'floor'); }
function floorMaintenanceWords(f) {
  const n = f.flats.filter((fid) => (s.b.flats[fid] || {}).maintenance).length;
  return n ? ` · ${n === f.flats.length ? 'every flat' : `${n} flat${n === 1 ? '' : 's'}`} in maintenance mode` : '';
}
// Going away (the tenant set it on the flat's screen): until when, and End going away
function awayCard(fid, st) {
  const a = st.away;
  if (!a) return '';
  const pend = (k) => (s.pending.has(`${fid}:${k}`) ? ' is-pending' : '');
  const warm = a.warm_from ? new Date(a.warm_from * 1000) : null;
  return `<section class="card away-card" aria-labelledby="c-away"><h2 id="c-away">Going away</h2>
    <p class="note">The tenant is away until ${esc(dateText(a.back))}${a.by ? `, set from ${esc(a.by)}` : ''}. The building keeps the heating low and the towel rail and lights off${
      warm ? `, and the heating comes back at ${esc(time(warm))} on ${esc(dateText(new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(warm)))}` : ''}.${
      a.controls_until ? ` The controls are open on the flat's screen until ${esc(time(new Date(a.controls_until * 1000)))}.` : ''}</p>
    ${can('control') ? `<div class="actions"><button type="button" class="btn${pend('away')}" data-act="away-end">End going away</button></div>` : ''}
  </section>`;
}

// The towel rail: on for a while from the screen (or here), its own reading
function towelCard(fid, st) {
  const t = st.towel_rail;
  const pend = (k) => (s.pending.has(`${fid}:${k}`) ? ' is-pending' : '');
  return `<section class="card" aria-labelledby="c-towel"><h2 id="c-towel">Towel rail</h2>
    <dl class="facts"><dt>Now</dt><dd>${!t.online ? 'Not responding' : t.on ? 'On' : 'Off'}${t.reads != null ? ` · reads ${esc(deg(t.reads))}` : ''}</dd>
      <dt>Timer</dt><dd>${t.until ? `Off by itself at ${esc(time(new Date(t.until * 1000)))}` : 'Not running'}</dd></dl>
    ${!can('control') || !t.online ? '' : `<div class="actions">${t.on
      ? `<button type="button" class="btn${pend('towel')}" data-act="towel-more">${esc(t.more)} more minutes</button><button type="button" class="btn${pend('towel')}" data-act="towel-off">Turn off</button>`
      : `<button type="button" class="btn${pend('towel')}" data-act="towel-on"${st.occupied ? '' : ' disabled title="An empty flat\'s towel rail is kept off"'}>On for ${esc(t.minutes)} minutes</button>`}</div>`}
  </section>`;
}

function maintenanceCard(fid, st) {
  const m = st.maintenance;
  if (!m) {
    return can('control') ? `<div class="mm-bar"><p class="note">Working on this flat? Maintenance mode stops the building putting its heating, ventilation and towel rails back while you work.</p><button type="button" class="btn" data-act="mm-start">Maintenance mode</button></div>` : '';
  }
  const late = m.until * 1000 < now().getTime();
  return `<section class="card mm-card${late ? ' mm-card--late' : ''}" aria-labelledby="c-mm"><h2 id="c-mm">Maintenance mode</h2>
    <p>${m.scope === 'floor' ? `With the rest of floor ${esc(floorOf(fid))}, since` : 'Since'} ${esc(when(m.since))}${m.by ? ` (${esc(m.by)})` : ''}${m.reason ? `: “${esc(m.reason)}”` : ''}.
      ${late ? `<strong>It was planned to end at ${esc(when(m.until))}.</strong>` : `Planned to end at ${esc(when(m.until))}.`}</p>
    <p class="note">The building leaves the flat's heating, ventilation and towel rails as people set them, and doesn't act on its alerts by itself. The leak shut-off still works, and tenants' heating and boost wait until it ends.</p>
    ${can('control') ? `<div class="actions"><button type="button" class="btn btn--gold" data-act="mm-end">End maintenance mode</button><button type="button" class="btn" data-act="mm-extend">Extend it</button></div>` : ''}
  </section>`;
}
async function maintenanceDialog(title, extend) {
  const hours = (s.b.maintenance_mode || {}).hours || 4;
  return ask({ title, ok: extend ? 'Extend it' : 'Start maintenance mode', fields: [
    { html: extend ? '<p class="note">From now, how much longer the work should take.</p>' : '<p class="note">The building leaves heating, ventilation and towel rails as you set them until you end it. The leak shut-off still works. If it\'s left on past the time you give, facilities are told.</p>' },
    { name: 'hours', label: 'How long the work should take (hours)', type: 'number', step: '0.25', min: '0.25', value: hours },
    { ...reasonField, value: '' }],
    check: (x) => needReason(x) || (Number(x.hours) > 0 ? '' : 'Give the hours.') });
}

// --- commissioning (docs/commissioning.md › In the facilities app) ------------------------
const CM_TONE = { todo: '', progress: 'amber', ready: 'gold', signed: 'green', attention: 'red' };
function cmChip(status, words) { return `<span class="chip cm-chip cm-${status}">${esc(words[status])}</span>`; }
function cmChecks(sheet, scope) {
  const may = can('commission');
  return `<ul class="cm-list">${sheet.auto.map((a) => `<li class="cm-item ${a.ok ? 'is-ok' : 'is-no'}"><span class="cm-mark" aria-hidden="true">${a.ok ? '✓' : '✗'}</span>
      <span><span class="cm-text">${esc(a.text)}</span> <span class="cm-kind">Automatic</span>${a.ok ? (a.at ? `<span class="cm-who">${esc(when(a.at))}</span>` : '') : `<span class="cm-why">${esc(a.why)}</span>`}</span></li>`).join('')}
    ${sheet.hand.map((h) => `<li class="cm-item ${h.done ? 'is-ok' : ''}">
      <label class="cm-tick"><input type="checkbox" data-act="cm-tick" data-scope="${esc(scope)}" data-test="${esc(h.id)}"${h.done ? ' checked' : ''}${may ? '' : ' disabled'}>
      <span><span class="cm-text">${esc(h.text)}</span>${h.done ? `<span class="cm-who">${esc(h.by)} · ${esc(when(h.at))}${h.note ? ` · “${esc(h.note)}”` : ''}</span>` : ''}</span></label></li>`).join('')}</ul>`;
}
function cmSign(sheet, scope, words) {
  if (!can('commission')) return sheet.signed ? `<p class="note">Signed off by ${esc(sheet.signed.by)}, ${esc(when(sheet.signed.at))}.</p>` : '';
  if (sheet.signed) return `<div class="cm-signed"><span>Signed off by <strong>${esc(sheet.signed.by)}</strong>, ${esc(when(sheet.signed.at))}${sheet.signed.note ? ` · “${esc(sheet.signed.note)}”` : ''}</span><button type="button" class="btn" data-act="cm-unsign" data-scope="${esc(scope)}">Undo the sign-off</button></div>`;
  return `<div class="actions"><button type="button" class="btn btn--gold" data-act="cm-sign" data-scope="${esc(scope)}"${sheet.status === 'ready' ? '' : ' aria-disabled="true"'}>Sign off ${esc(scope === 'building' ? 'the building' : scope.startsWith('floor:') ? `floor ${scope.slice(6)}` : `flat ${scope.slice(5)}`)}</button>
    ${sheet.status === 'ready' ? '' : `<span class="note">${sheet.done} of ${sheet.total} passed: sign off once they all have.</span>`}</div>`;
}

function commissioningPage() {
  $('title').textContent = 'Commissioning';
  if (!s.cm) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/commissioning').then((r) => { if (route().page !== 'commissioning') return; if (r.ok) { s.cm = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Commissioning can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const m = s.cm;
  const c = m.counts;
  const pct = (a, b) => (b ? Math.round(a / b * 100) : 0);
  $('page').innerHTML = `<p class="lede">Each flat, floor and the building, checked off as it's set up: automatic checks from what the system sees, tests ticked on site, then a sign-off.</p>
    <div class="tiles">
      <div class="tile"><span class="tile__label">Flats signed off</span><strong class="tile__value">${c.flats_signed} of ${c.flats}</strong><span class="tile__sub">${pct(c.flats_signed, c.flats)}%${c.flats_ready ? ` · ${c.flats_ready} ready to sign off` : ''}</span></div>
      <div class="tile"><span class="tile__label">Floors signed off</span><strong class="tile__value">${c.floors_signed} of ${c.floors}</strong><span class="tile__sub">each once all its flats are</span></div>
      ${m.building ? `<div class="tile"><span class="tile__label">The building</span><strong class="tile__value">${esc(m.words[m.building.status])}</strong><span class="tile__sub">${m.building.done} of ${m.building.total} checks</span></div>` : ''}
      <div class="tile${c.flats_attention ? ' tile--bad' : ''}"><span class="tile__label">Need a look</span><strong class="tile__value">${c.flats_attention}</strong><span class="tile__sub">signed off, now failing a check</span></div>
    </div>
    <div class="toolbar"><ul class="legend" aria-label="What the colours mean">${['todo', 'progress', 'ready', 'signed', 'attention'].map((k) => `<li><span class="legend__key cm-key cm-${k}"></span>${esc(m.words[k])}</li>`).join('')}</ul>
      <span class="toolbar__end"><a class="btn" href="/api/commissioning.csv" download>Download the record (CSV)</a></span></div>
    ${m.floors.map((f) => `<section class="card cm-floor" aria-labelledby="cmf-${esc(f.floor)}">
      <div class="cm-head"><h2 id="cmf-${esc(f.floor)}">Floor ${esc(f.floor)}</h2>${cmChip(f.status, m.words)}<span class="note">${f.flats.filter((x) => x.status === 'signed').length} of ${f.flats.length} flats signed off${f.version ? ` · controller ${esc(f.version)}` : ''}</span></div>
      <div class="bar cm-bar" role="img" aria-label="${pct(f.flats.filter((x) => x.status === 'signed').length, f.flats.length)}% of flats signed off"><span class="bar__fill" data-pct="${pct(f.flats.filter((x) => x.status === 'signed').length, f.flats.length)}"></span></div>
      <div class="flats cm-flats">${f.flats.map((x) => `<a class="flat cm-flat cm-${x.status}" href="#/commission/${encodeURIComponent(x.flat)}" aria-label="Flat ${esc(x.flat)}, ${esc(m.words[x.status])}, ${x.done} of ${x.total} passed">
        <span class="flat__id">${esc(x.flat)}</span><span class="flat__state">${esc(m.words[x.status])}</span><span class="flat__temp">${x.done} of ${x.total}</span></a>`).join('')}</div>
      <details class="cm-details"${f.status === 'signed' ? '' : ' open'}><summary>The floor's own checks (${f.done} of ${f.total})</summary>${cmChecks(f, `floor:${f.floor}`)}${cmSign(f, `floor:${f.floor}`, m.words)}</details>
    </section>`).join('')}
    ${m.building ? `<section class="card" aria-labelledby="cm-b"><div class="cm-head"><h2 id="cm-b">The building</h2>${cmChip(m.building.status, m.words)}</div>${cmChecks(m.building, 'building')}${cmSign(m.building, 'building', m.words)}</section>` : ''}
    ${can('settings') ? `<section class="card" aria-labelledby="cm-t"><h2 id="cm-t">The tests ticked on site</h2><p class="note">Change them to suit the building: one test a line. Tests kept keep their ticks.</p>
      ${['flat', 'floor', 'building'].map((k) => `<label class="field"><span>${k === 'flat' ? 'Each flat' : k === 'floor' ? 'Each floor' : 'The building'}</span><textarea id="cm-tests-${k}" rows="${Math.min(9, m.tests[k].length + 1)}">${esc(m.tests[k].map((t) => t.text).join('\n'))}</textarea></label>`).join('')}
      <div class="actions"><button type="button" class="btn btn--gold" data-act="cm-tests">Save the tests</button></div></section>` : ''}`;
  for (const b of document.querySelectorAll('.cm-bar .bar__fill')) b.style.width = `${Math.max(0, Math.min(100, Number(b.dataset.pct)))}%`;
}

function commissionFlatPage(fid) {
  $('title').textContent = `Commissioning flat ${fid}`;
  if (!s.cmFlat || s.cmFlat.sheet.flat !== fid) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', `/api/commissioning/flat/${encodeURIComponent(fid)}`).then((r) => { if (route().page !== 'commission') return; if (r.ok) { s.cmFlat = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>That flat isn't one of yours</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const sh = s.cmFlat.sheet;
  const words = s.cmFlat.words;
  $('page').innerHTML = `<div class="card">
      <div class="cm-head"><h2 class="cm-title">Flat ${esc(fid)}</h2>${cmChip(sh.status, words)}<span class="note">${sh.done} of ${sh.total} passed · floor ${esc(sh.floor)}</span></div>
      <div class="bar cm-bar" role="img" aria-label="${Math.round(sh.done / sh.total * 100)}% passed"><span class="bar__fill" data-pct="${Math.round(sh.done / sh.total * 100)}"></span></div>
      ${cmChecks(sh, `flat:${fid}`)}
      ${cmSign(sh, `flat:${fid}`, words)}
      <p class="note"><a href="#/flat/${encodeURIComponent(fid)}">The flat's page</a> has its controls, for the tests. The automatic checks follow what the flat's floor reports, live.</p>
    </div>`;
  for (const b of document.querySelectorAll('.cm-bar .bar__fill')) b.style.width = `${Math.max(0, Math.min(100, Number(b.dataset.pct)))}%`;
}

async function commissionClick(act, el) {
  const scope = el.dataset.scope;
  const apply = (r) => { if (r.sheet) s.cmFlat = { sheet: r.sheet, words: r.words }; if (r.floors) s.cm = r; render(); };
  if (act === 'cm-tick') {
    let note = '';
    if (el.checked && el.closest('.cm-item') && /leak|tool/.test(el.dataset.test)) {
      const v = await ask({ title: 'Passed', fields: [{ name: 'note', label: 'Anything to note (optional: readings, what was replaced)', value: '' }], ok: 'Tick it' });
      if (!v) { el.checked = false; return true; }
      note = v.note;
    }
    const r = await api('POST', '/api/commissioning/tick', { scope, test: el.dataset.test, done: el.checked, note });
    if (!r.ok) { toast(r.error || "That couldn't be saved."); el.checked = !el.checked; return true; }
    apply(r);
  } else if (act === 'cm-sign') {
    if (el.getAttribute('aria-disabled') === 'true') { toast('Sign off once every check has passed.'); return true; }
    const v = await ask({ title: `Sign off ${scope === 'building' ? 'the building' : scope.replace(':', ' ')}?`, fields: [{ name: 'note', label: 'A note for the record (optional)', value: '' }], ok: 'Sign it off' });
    if (!v) return true;
    const r = await api('POST', '/api/commissioning/sign', { scope, note: v.note });
    if (!r.ok) { toast(r.error || "That couldn't be signed off."); return true; }
    toast('Signed off. It stays in the record, and is flagged if a check fails later.');
    apply(r);
  } else if (act === 'cm-unsign') {
    const v = await ask({ title: 'Undo the sign-off?', fields: [{ html: '<p class="note">It goes back to ready to sign off (or in progress), and the log keeps both.</p>' }], ok: 'Undo it', danger: true });
    if (!v) return true;
    apply(await api('POST', '/api/commissioning/sign', { scope, undo: true }));
  } else if (act === 'cm-tests') {
    const body = Object.fromEntries(['flat', 'floor', 'building'].map((k) => [k, $(`cm-tests-${k}`).value.split('\n').map((x) => x.trim()).filter(Boolean)]));
    const r = await api('PUT', '/api/commissioning/tests', body);
    if (r.ok) { s.cm = r; toast('Saved.'); render(); } else toast(r.error);
  } else return false;
  return true;
}

// --- policies (docs/policies.md) ---------------------------------------------------------
function policiesPage() {
  $('title').textContent = 'Policies';
  if (!s.pol) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/policies').then((r) => { if (route().page !== 'policies') return; if (r.ok) { s.pol = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Policies can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const p = s.pol;
  if (p.can_make && !p.policies.some((x) => x.group === "The building's own policies")) p.policies.push({ id: '', group: "The building's own policies", placeholder: true });
  const groups = [...new Set(p.policies.map((x) => x.group))];
  const customs = p.policies.filter((x) => x.custom);
  $('page').innerHTML = `<p class="lede">Everything the building does by itself, in one place, each with its own switch. ${p.empty_flats} empty flat${p.empty_flats === 1 ? '' : 's'} now · £${p.void_today.pounds.toFixed(2)} of electricity used in empty flats today.</p>
    ${p.maintenance.length ? `<p class="note">In maintenance mode, so the building leaves them alone: ${p.maintenance.map((fid) => `<a href="#/flat/${encodeURIComponent(fid)}">flat ${esc(fid)}</a>`).join(', ')}.</p>` : ''}
    ${groups.map((g) => `<section class="card" aria-labelledby="pg-${esc(g.replace(/\W/g, ''))}"><h2 id="pg-${esc(g.replace(/\W/g, ''))}">${esc(g)}</h2>
      ${g === "The building's own policies" ? `<p class="note">Made by Luxeia for this building. Where two apply to a flat, the one higher in this list wins. Building management's own settings on a flat always win, and a tenant's boost still runs.</p>
        ${p.can_make ? '<div class="actions"><button type="button" class="btn btn--gold" data-act="pol-new">New policy</button></div>' : ''}` : ''}
      <ul class="policies">${p.policies.filter((x) => x.group === g && !x.placeholder).map((x) => `<li class="policy${x.on ? '' : ' is-off'}">
        <div class="policy__head"><strong>${esc(x.name)}</strong>
          ${x.switch && p.can_change ? `<label class="switch"><input type="checkbox" data-act="pol-toggle" data-id="${esc(x.id)}"${x.on ? ' checked' : ''} aria-label="${esc(x.name)}"><span>${x.on ? 'On' : 'Off'}</span></label>`
            : `<span class="chip${x.on ? ' chip--gold' : ''}">${x.fixed ? 'Always on' : x.on ? 'On' : 'Off'}</span>`}</div>
        <p class="policy__what">${esc(x.what)}</p>
        ${x.now ? `<p class="policy__now">${esc(x.now)}</p>` : ''}
        ${x.saves ? `<p class="note">${esc(x.saves)}</p>` : ''}
        ${x.acted != null ? `<p class="note">${esc(x.acted_words.includes(':') ? `${x.acted_words.split(':')[0].replace(/^./, (c) => c.toUpperCase())}:` : 'In the last 30 days:')} <strong>${x.acted}</strong>${x.acted_words.includes(':') ? ` ${esc(x.acted_words.split(':')[1].trim())}` : ` time${x.acted === 1 ? '' : 's'}`}</p>` : ''}
        ${x.link && !x.switch ? `<a class="policy__link" href="${esc(x.link)}">Change it in ${esc(x.linkword)}</a>` : ''}
        ${x.custom && p.can_make ? `<div class="policy__tools"><button type="button" class="btn btn--small" data-act="pol-edit" data-id="${esc(x.custom.id)}">Change<span class="sr"> ${esc(x.name)}</span></button>
          ${customs.indexOf(x) > 0 ? `<button type="button" class="btn btn--small" data-act="pol-up" data-id="${esc(x.custom.id)}">Move up<span class="sr"> ${esc(x.name)}</span></button>` : ''}
          <button type="button" class="btn btn--small btn--red" data-act="pol-delete" data-id="${esc(x.custom.id)}">Delete<span class="sr"> ${esc(x.name)}</span></button></div>` : ''}
      </li>`).join('') || (g === "The building's own policies" ? '<li class="note">None yet.</li>' : '')}</ul></section>`).join('')}`;
}

async function policyToggle(el) {
  const r = await api('PUT', `/api/policies/${encodeURIComponent(el.dataset.id)}`, { on: el.checked });
  if (!r.ok) { toast(r.error || "That couldn't be changed."); el.checked = !el.checked; return; }
  toast('Changed. Every floor follows it within moments.');
  s.pol = r;
  render();
}

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const POL_MODES = { background: 'Low', normal: 'Normal', boost: 'Boost' };
async function customPolicyDialog(p) {
  const w = (p && p.when) || { occupancy: 'any', days: [], from: '', to: '', reading: '', value: null };
  const d = (p && p.do) || { heating: '', heating_value: null, ventilation: '', towel_rails: '' };
  const opt = (name, label, value, options) => ({ name, label, value, options: options.map(([v, l]) => ({ value: v, label: l })) });
  const v = await ask({ title: p ? `Change “${p.name}”` : 'New policy', ok: p ? 'Save' : 'Make it', fields: [
    { name: 'name', label: 'Name', value: p ? p.name : '' },
    { name: 'about', label: 'Why (shown to facilities)', value: p ? p.about : '' },
    { html: '<h3 class="mini">When</h3>' },
    opt('occupancy', 'Which flats', w.occupancy, [['any', 'Every flat'], ['empty', 'Empty flats'], ['occupied', 'Occupied flats']]),
    { html: `<fieldset class="field"><legend>Floors (none ticked: every floor)</legend><div class="floor-checks">${s.pol.floors.map((f) => `<label class="check"><input type="checkbox" name="floors" value="${esc(f)}" data-multi${p && p.floors.includes(f) ? ' checked' : ''}> Floor ${esc(f)}</label>`).join('')}</div></fieldset>` },
    { html: `<fieldset class="field"><legend>Days (none ticked: every day)</legend><div class="day-checks">${DAY_NAMES.map((n, i) => `<label class="check"><input type="checkbox" name="days" value="${i}" data-multi${w.days.includes(i) ? ' checked' : ''}> ${n}</label>`).join('')}</div></fieldset>` },
    { html: `<div class="pol-grid"><label class="field"><span>From (leave both empty for all day)</span><input name="from" type="time" value="${esc(w.from)}"></label><label class="field"><span>To</span><input name="to" type="time" value="${esc(w.to)}"></label></div>` },
    { html: `<div class="pol-grid"><label class="field"><span>Only while</span><select name="reading">${[['', 'Always'], ['humidity_above', 'Humidity above'], ['temperature_above', 'Temperature above'], ['temperature_below', 'Temperature below'], ['co2_above', 'CO₂ above']].map(([k, l]) => `<option value="${k}"${w.reading === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
      <label class="field"><span>Level (%, ° or ppm)</span><input name="value" type="number" step="0.5" value="${w.value == null ? '' : esc(w.value)}"></label></div>` },
    { html: '<h3 class="mini">What it does</h3>' },
    { html: `<div class="pol-grid"><label class="field"><span>Heating</span><select name="heating">${[['', 'Leave it'], ['set', 'Set to'], ['max', 'At most']].map(([k, l]) => `<option value="${k}"${d.heating === k ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
      <label class="field"><span>Temperature (°)</span><input name="heating_value" type="number" step="0.5" min="5" max="30" value="${d.heating_value == null ? '' : esc(d.heating_value)}"></label></div>` },
    opt('ventilation', 'Ventilation', d.ventilation, [['', 'Leave it'], ...s.pol.modes.map((m) => [m, POL_MODES[m] || m])]),
    opt('towel_rails', 'Towel rails', d.towel_rails, [['', 'Leave them'], ['off', 'Keep them off']]),
  ], check: (x) => (x.name.trim() ? '' : 'Give the policy a name.') });
  if (!v) return;
  const num = (x) => (x === '' || x == null ? null : Number(x));
  const body = { name: v.name, about: v.about, on: p ? p.on : true, floors: v.floors || [],
    when: { occupancy: v.occupancy, days: (v.days || []).map(Number), from: v.from, to: v.to, reading: v.reading, value: num(v.value) },
    do: { heating: v.heating, heating_value: num(v.heating_value), ventilation: v.ventilation, towel_rails: v.towel_rails } };
  const r = await api(p ? 'PUT' : 'POST', p ? `/api/custom-policies/${encodeURIComponent(p.id)}` : '/api/custom-policies', body);
  if (!r.ok) { toast(r.error || "That couldn't be saved."); return; }
  toast(p ? 'Saved. Every floor follows it within moments.' : 'Made, and on. Every floor follows it within moments.');
  s.pol = r;
  render();
}

async function policiesClick(act, el) {
  const p = s.pol && (s.pol.policies.find((x) => x.custom && x.custom.id === el.dataset.id) || {}).custom;
  if (act === 'pol-new') { await customPolicyDialog(null); return true; }
  if (act === 'pol-edit' && p) { await customPolicyDialog(p); return true; }
  if (act === 'pol-delete' && p) {
    if (!await ask({ title: `Delete “${p.name}”?`, ok: 'Delete it', danger: true, fields: [{ html: '<p class="note">Every floor stops following it at once. Switching it off keeps it for later instead.</p>' }] })) return true;
    const r = await api('DELETE', `/api/custom-policies/${encodeURIComponent(p.id)}`);
    if (!r.ok) { toast(r.error || "That couldn't be deleted."); return true; }
    toast('Deleted.'); s.pol = r; render(); return true;
  }
  if (act === 'pol-up' && p) {
    const ids = s.pol.policies.filter((x) => x.custom).map((x) => x.custom.id);
    const i = ids.indexOf(p.id);
    [ids[i - 1], ids[i]] = [ids[i], ids[i - 1]];
    const r = await api('PUT', '/api/custom-policies', { order: ids });
    if (!r.ok) { toast(r.error || "That couldn't be moved."); return true; }
    s.pol = r; render(); return true;
  }
  return false;
}

// --- devices (docs/devices.md) -----------------------------------------------------------
function devicesPage() {
  $('title').textContent = 'Devices';
  if (!s.dev) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/devices').then((r) => { if (route().page !== 'devices') return; if (r.ok) { s.dev = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Devices can't be listed</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const d = s.dev;
  const f = s.devf || 'all';
  const q = (s.devq || '').trim().toLowerCase();
  const pick = { all: () => true, offline: (x) => !x.online && !x.sleeps, battery: (x) => x.battery_low, update: (x) => x.update };
  const list = d.devices.filter(pick[f] || pick.all).filter((x) => !q || `${x.flat} ${x.name} ${x.kind} ${x.model} ${x.firmware}`.toLowerCase().includes(q));
  $('page').innerHTML = `<p class="lede">Every device in the flats you look after: whether it's answering, its battery and its firmware.</p>
    <div class="toolbar">
      <div class="seg" role="group" aria-label="Show">${[['all', 'All', d.counts.all], ['offline', 'Not answering', d.counts.offline], ['battery', 'Battery low', d.counts.battery], ['update', 'Firmware to update', d.counts.update]]
        .map(([k, label, n]) => `<button type="button" class="seg__btn" data-act="dev-filter" data-f="${k}" aria-pressed="${f === k}">${label} <span class="count">${n}</span></button>`).join('')}</div>
      <span class="toolbar__end"><label><span class="sr">Find a device</span><input id="devq" type="search" placeholder="Find a flat, device or model" value="${esc(s.devq || '')}" aria-label="Find a flat, device or model"></label></span>
    </div>
    ${list.length ? `<div class="table-wrap"><table class="table devices"><thead><tr><th>Flat</th><th>Device</th><th>Model</th><th>Firmware</th><th>Battery</th><th>Status</th></tr></thead><tbody>
      ${list.slice(0, 600).map((x) => `<tr><td><a href="#/flat/${encodeURIComponent(x.flat)}">${esc(x.flat)}</a></td>
        <td><strong>${esc(x.name)}</strong><span class="register__scope">${esc(x.kind)}</span></td>
        <td><span class="m-label" aria-hidden="true">Model: </span>${esc(x.model || '–')}</td>
        <td><span class="m-label" aria-hidden="true">Firmware: </span>${esc(x.firmware || '–')}${x.update ? ` <span class="chip chip--gold">${esc(x.latest || 'newer')} available</span>` : ''}</td>
        <td><span class="m-label" aria-hidden="true">Battery: </span>${x.battery == null ? '–' : `<span class="${x.battery_low ? 'red' : ''}">${Math.round(x.battery)}%</span>`}</td>
        <td>${x.missing ? '<span class="chip chip--red">Not found</span>' : x.online ? '<span class="chip">Answering</span>' : x.sleeps ? '<span class="chip">Asleep between reports</span>' : '<span class="chip chip--red">Not answering</span>'}</td></tr>`).join('')}
    </tbody></table></div>${list.length > 600 ? `<p class="note">The first 600 of ${list.length}: narrow it with the search.</p>` : ''}` : '<div class="card empty"><strong>Nothing here</strong>No devices match.</div>'}
    <p class="note">Firmware is updated in each floor's Home Assistant (Settings › Devices), or by Luxeia: ask for help if a device needs it.</p>`;
  $('devq').oninput = (e) => { s.devq = e.target.value; soon(); };
}

// --- asking Luxeia for help (docs/support.md) ---------------------------------------------
const SUPPORT_KINDS = { problem: "Something isn't working", question: 'A question', change: 'A change to the system', device: 'A device to replace or add' };
const SUPPORT_URGENCY = { normal: 'Normal', soon: "Soon: it's affecting tenants", urgent: 'Urgent: safety or water' };
function supportPage() {
  $('title').textContent = 'Ask Luxeia';
  if (!s.sup) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/support').then((r) => { if (route().page !== 'support') return; if (r.ok) { s.sup = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Help can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const flats = s.b.floors.flatMap((f) => f.flats);
  $('page').innerHTML = `<p class="lede">For anything the facilities team can't sort out here. It goes to Luxeia's support team as a ticket, with your name and email for the reply.</p>
    <section class="card support-form" aria-labelledby="sup-h"><h2 id="sup-h">What do you need help with?</h2>
      <label class="field"><span>It's about</span><select id="sup-kind">${Object.entries(SUPPORT_KINDS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      <label class="field"><span>How urgent</span><select id="sup-urgency">${Object.entries(SUPPORT_URGENCY).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      <label class="field"><span>Which flat (optional)</span><select id="sup-flat"><option value="">Not one flat</option>${flats.map((f) => `<option value="${esc(f)}">Flat ${esc(f)}</option>`).join('')}</select></label>
      <label class="field"><span>In a few words</span><input id="sup-subject" type="text" maxlength="120" placeholder="For example: flat 3.04's heating won't come on"></label>
      <label class="field"><span>What's happening, and what you've tried</span><textarea id="sup-detail" rows="5" maxlength="4000"></textarea></label>
      <p class="note">For a leak, water or anything unsafe, deal with it on site first: the app's alerts say what to do. This sends an email to Luxeia, so it isn't for emergencies.</p>
      <div class="actions"><button type="button" class="btn btn--gold" data-act="sup-send">Send to Luxeia</button></div>
    </section>
    <section class="card" aria-labelledby="sup-list"><h2 id="sup-list">${can('staff') ? 'Requests from this building' : 'Your requests'}</h2>
      ${s.sup.requests.length ? `<ul class="msgs">${s.sup.requests.map((r) => `<li class="msg"><div class="msg__top"><strong>${esc(r.subject)}</strong>
        <span class="chip${r.status === 'sent' ? '' : ' chip--amber'}">${r.status === 'sent' ? 'Sent' : 'Waiting to send'}</span>${r.urgency !== 'normal' ? `<span class="chip">${esc(SUPPORT_URGENCY[r.urgency].split(':')[0])}</span>` : ''}
        <span class="msg__when">${esc(r.id)} · ${esc(when(r.at))}</span></div>
        <p class="msg__text">${esc(r.detail)}</p>
        <div class="msg__foot"><span class="who">${esc(SUPPORT_KINDS[r.kind] || r.kind)}${r.flat ? ` · flat ${esc(r.flat)}` : ''} · ${esc(r.name)}</span>
        ${r.status !== 'sent' ? `<span class="who">${esc(r.why || '')}. It tries again every 10 minutes.</span><button type="button" class="btn" data-act="sup-retry" data-id="${esc(r.id)}">Try again now</button>` : ''}</div></li>`).join('')}</ul>` : '<p class="note">None yet.</p>'}
    </section>`;
}

async function supportSend(retry) {
  const body = retry ? { retry } : { kind: $('sup-kind').value, urgency: $('sup-urgency').value, flat: $('sup-flat').value, subject: $('sup-subject').value, detail: $('sup-detail').value };
  if (!retry && (!body.subject.trim() || !body.detail.trim())) { toast('Say what the problem is, and what\'s happening.'); (body.subject.trim() ? $('sup-detail') : $('sup-subject')).focus(); return; }
  const r = await api('POST', '/api/support', body);
  if (!r.ok) { toast(r.error || "That couldn't be sent."); return; }
  s.sup = { ok: true, requests: r.requests };
  toast(r.sent ? `Sent to Luxeia (${r.request.id}). The reply comes to your email.` : `Saved (${r.request.id}), but it couldn't go yet: ${r.request.why}. It tries again by itself.`);
  render();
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
  const waterOff = w && (w.valve === 'closed' || w.latched || w.closed_by_facilities);
  const devs = st.devices || [];
  const flatAlerts = (st.alerts || []).map((a) => {
    const btn = unblockButton({ ...a, flat: fid }, floorOf(fid));
    return `<div class="alert alert--${a.level}"><span class="alert__bar"></span><div><div class="alert__text">${esc(a.text)}</div><div class="alert__do">${esc(a.do)}</div>${btn ? `<div class="toolbar alert__below">${btn}</div>` : ''}</div></div>`;
  }).join('');
  $('page').innerHTML = `
    <div class="chips">
      <span class="chip ${st.occupied ? 'chip--gold' : ''}">${st.occupied ? 'Occupied' : 'Empty'}</span>
      <span class="chip">Floor ${esc(floorOf(fid))}</span>
      ${!can('tenancies') ? '' : tenancy ? `<span class="chip">Tenancy ${esc(tenancy.ref)} until ${esc(dateText(tenancy.end))}</span>` : '<span class="chip">No tenancy today</span>'}
      ${st.offline ? `<span class="chip chip--red">${st.offline} device${st.offline === 1 ? '' : 's'} not responding</span>` : ''}
      ${st.maintenance ? '<span class="chip chip--amber">Maintenance mode</span>' : ''}
      ${st.away ? `<span class="chip chip--gold">Away until ${esc(dateText(st.away.back))}</span>` : ''}
      ${(st.policies || []).map((pid) => `<span class="chip">Policy: ${esc(policyName(pid))}</span>`).join('')}
    </div>
    ${flatAlerts}
    ${maintenanceCard(fid, st)}
    ${awayCard(fid, st)}
    <div class="cards">
      ${!devs.length ? '<section class="card"><h2>Devices</h2><p class="note">No devices yet. Put the flat\'s devices in its area in its floor\'s Home Assistant: they show here by themselves.</p></section>' : ''}
      ${!w ? '' : `<section class="card" aria-labelledby="c-water"><h2 id="c-water">Water</h2>
        ${!w.latched ? '' : w.valve == null
          ? `<p class="note note--red">${w.leak ? 'The sensor under the shower is wet. This flat has no water valve: turn the water off at its stopcock.' : 'The sensor is dry now. Clear the alert once the flat has been checked.'}</p>`
          : `<p class="note note--red">${w.leak ? 'The sensor under the shower is wet. Dry it before turning the water back on.' : 'Off after a leak. The sensor is dry now.'}</p>`}
        <dl class="facts">${w.valve == null ? '' : `<dt>Valve</dt><dd>${esc({ open: 'On', closed: 'Off', opening: 'Turning on…', closing: 'Turning off…' }[w.valve] || 'Not responding')}</dd>`}
          ${w.sensor ? `<dt>Leak sensor</dt><dd>${w.leak ? 'Wet' : 'Dry'}${w.sensor_battery != null ? ` · battery ${Math.round(w.sensor_battery)}%` : ''}</dd>` : ''}
          ${w.meter ? `<dt>Flow</dt><dd>${w.flow == null ? '–' : `${w.flow} L/min`}</dd>` : ''}</dl>
        ${can('water') && w.valve == null && w.latched ? `<div class="actions"><button type="button" class="btn btn--gold${pend('water')}" data-act="leak-clear">Clear the leak alert</button></div>` : ''}
        ${!can('water') || w.valve == null ? '' : `<div class="actions">${waterOff
          ? `<button type="button" class="btn btn--gold${pend('water')}" data-act="water-on">Turn the water back on</button>`
          : `<button type="button" class="btn btn--red${pend('water')}" data-act="water-off">Turn the water off</button>`}</div>`}
      </section>`}
      ${!h ? '' : `<section class="card" aria-labelledby="c-heat"><h2 id="c-heat">Heating</h2>
        <dl class="facts"><dt>Now</dt><dd>${esc(deg(h.current))}</dd><dt>Keeping it at</dt><dd>${esc(deg(h.target))}${h.heating ? ' · heating' : ''}</dd>
          <dt>Tenant can choose</dt><dd>${h.override && h.override.target != null ? 'No: set by you' : `${esc(deg(h.min))} to ${esc(deg(h.max))}`}</dd>
          ${h.online ? '' : '<dt>Heating</dt><dd>Not responding</dd>'}
          ${(h.heaters || []).map((x) => `<dt>${esc(x.name)}</dt><dd class="heater-row">${!x.online ? 'Not responding' : x.mode === 'off' ? 'Off' : `Set to ${esc(deg(x.set))}${x.reads != null ? ` · reads ${esc(deg(x.reads))}` : ''}`}${
            x.online && x.by_room ? `<span class="muted small"> · worked from the room's reading${x.set != null && h.target != null && x.set < h.target ? ': waits there until the room needs heat' : ''}</span>` : ''}</dd>`).join('')}</dl>
        ${!can('control') ? '' : `<div class="actions">
          <button type="button" class="btn${pend('heat')}" data-act="heat-fixed">Set a temperature</button>
          <button type="button" class="btn${pend('heat')}" data-act="heat-max">Set a maximum</button>
          ${h.override ? `<button type="button" class="btn${pend('heat')}" data-act="heat-clear">Give control back</button>` : ''}
        </div>`}
      </section>`}
      ${!st.towel_rail ? '' : towelCard(fid, st)}
      ${!v ? '' : `<section class="card" aria-labelledby="c-air"><h2 id="c-air">Ventilation</h2>
        <dl class="facts"><dt>Running</dt><dd>${v.online ? esc(MODES[v.mode] || v.mode || '–') : 'Not responding'}${v.purge_until ? ` · purging until ${esc(time(new Date(v.purge_until * 1000)))}` : v.boost_until ? ` · boost until ${esc(time(new Date(v.boost_until * 1000)))}` : ''}</dd>
          <dt>Set by</dt><dd>${v.override ? 'You' : v.purge_until ? 'A purge you started' : st.occupied ? 'The tenant' : 'The building'}</dd>
          ${v.bypass ? `<dt>Summer bypass</dt><dd class="bypass-row">${v.bypass.open == null ? 'Not responding' : v.bypass.open ? 'Open' : 'Closed'}<span class="muted small"> · ${esc(BYPASS_SET[v.bypass.set] || '')}</span></dd>` : ''}</dl>
        ${!can('control') ? '' : `<div class="actions">
          <button type="button" class="btn${pend('air')}" data-act="air-set">Set the ventilation</button>
          ${(v.modes || []).includes('purge') ? (v.purge_until ? `<button type="button" class="btn${pend('air')}" data-act="air-purge-stop">Stop the purge</button>`
            : `<button type="button" class="btn${pend('air')}" data-act="air-purge">Purge for ${esc(v.purge_minutes || 20)} minutes</button>`) : ''}
          ${v.bypass ? `<button type="button" class="btn${pend('air')}" data-act="air-bypass">Set the summer bypass</button>` : ''}
          ${v.override ? `<button type="button" class="btn${pend('air')}" data-act="air-clear">Give control back</button>` : ''}
        </div>`}
      </section>`}
      ${!(st.lights || []).length ? '' : `<section class="card" aria-labelledby="c-lights"><h2 id="c-lights">Lights</h2>
        <div class="toggles">${st.lights.map((l) => `<button type="button" class="toggle${pend(`light:${l.circuit}`)}" data-act="light" data-circuit="${l.circuit}" aria-pressed="${l.on ? 'true' : 'false'}"${can('control') ? '' : ' disabled'}>
          <span>${esc(l.name)}</span><span class="toggle__state">${l.on === null ? 'Not responding' : l.on ? 'On' : 'Off'}</span></button>`).join('')}</div>
        ${can('control') && st.lights.length > 1 ? `<button type="button" class="btn${pend('lights')}" data-act="lights-off">All off</button>` : ''}
      </section>`}
      <section class="card" aria-labelledby="c-screen"><h2 id="c-screen">Screen</h2>
        <p class="note">${st.screen ? 'Set up. It keeps working when nobody lives here, so staff can use it, and carries on with the next tenancy.' : 'Not set up yet. A screen that isn\'t set up shows a code: type it in here.'}</p>
        ${!can('screens') ? '' : `<div class="actions">
          <button type="button" class="btn${st.screen ? '' : ' btn--gold'}${pend('screen')}" data-act="screen-pair">${st.screen ? 'Set up a replacement' : 'Set up its screen'}</button>
          ${st.screen ? `<button type="button" class="btn btn--red${pend('screen')}" data-act="screen-stop">Stop this screen</button>` : ''}
        </div>`}
      </section>
      ${tenantAppCard(tenancy)}
      ${(() => {
        // Only the readings and meters this flat has
        const rows = [];
        if ('temperature' in env) rows.push(`<dt>Temperature</dt><dd>${esc(deg(env.temperature))}</dd>`);
        if ('humidity' in env) rows.push(`<dt>Humidity</dt><dd>${env.humidity == null ? '–' : `${Math.round(env.humidity)}%`}</dd>`);
        if ('co2' in env) rows.push(`<dt>CO₂</dt><dd>${env.co2 == null ? '–' : `${Math.round(env.co2)} ppm`}</dd>`);
        if ('presence' in env && !st.occupied) rows.push(`<dt>Someone in</dt><dd>${env.presence ? 'Yes' : 'No'}</dd>`);
        if ('whole_flat' in p) rows.push(`<dt>Whole flat</dt><dd>${esc(watts(p.whole_flat))}</dd>`);
        if ('sockets' in p) rows.push(`<dt>Sockets</dt><dd>${esc(watts(p.sockets))}</dd>`);
        for (const [k, val] of Object.entries(p.appliances || {})) rows.push(`<dt>${esc(k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase()))}</dt><dd>${esc(watts(val))}</dd>`);
        return rows.length ? `<section class="card" aria-labelledby="c-env"><h2 id="c-env">Inside and power</h2><dl class="facts">${rows.join('')}</dl></section>` : '';
      })()}
      ${flatJobsCard(fid)}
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

// --- the tenant's phone app, per tenancy (docs/tenant-app.md) ---------------------------
// What facilities see: whether the invite went (or why not) and whether phones are signed in
function appStatus(t) { return (s.b.tenant_app || {})[t.id] || null; }
function inviteWords(a, t) {
  if (!a) return { text: 'Not known', tone: '' };
  const by = a.by ? ` by ${a.by}` : '';
  const sentWhen = a.sent > 1 ? (day(new Date(a.sent * 1000)) === day(now()) ? ` at ${when(a.sent)}` : ` on ${when(a.sent)}`) : '';
  return {
    sent: { text: `Invited${sentWhen}${by}${a.count > 1 ? ` (sent ${a.count} times)` : ''}`, tone: 'gold' },
    failed: { text: `Couldn't send the invite${a.failed ? ` (${a.failed.why})` : ''}. It keeps trying every few minutes.`, tone: 'red' },
    waiting: { text: 'Being sent now', tone: '' },
    later: { text: `Goes when the tenancy starts on ${dateText(t.start)}`, tone: '' },
    no_email: { text: 'Not invited: the tenancy has no email. Add one to the tenancy.', tone: 'amber' },
    no_address: { text: "Not invited yet: the tenants' app hasn't been given its web address (a Luxeia set-up step).", tone: 'amber' },
  }[a.invite] || { text: 'Not known', tone: '' };
}
function phonesWords(a) {
  if (!a || !a.phones) return 'Not signed in yet';
  return `Signed in on ${a.phones === 1 ? 'one phone' : `${a.phones} phones`}${a.last_used ? `, last used ${day(new Date(a.last_used * 1000)) === day(now()) ? 'today' : `on ${day(new Date(a.last_used * 1000))}`}` : ''}`;
}
// The Tenancies list's column: one short word
function appShort(t) {
  const a = appStatus(t);
  if (!a) return '';
  if (a.phones) return `Signed in (${a.phones})`;
  return { sent: 'Invited, not signed in', failed: "Invite couldn't send", waiting: 'Inviting', later: 'Not started', no_email: 'No email', no_address: 'Not set up' }[a.invite] || '';
}
function tenantAppCard(t) {
  if (!can('tenancies') || !t) return '';
  const a = appStatus(t);
  const w = inviteWords(a, t);
  const canResend = a && t.email && !['no_email', 'no_address', 'later'].includes(a.invite);
  return `<section class="card" aria-labelledby="c-app"><h2 id="c-app">Tenant's app</h2>
    <dl class="facts"><dt>Invite</dt><dd class="${w.tone === 'red' ? 'red' : ''}">${esc(w.text)}</dd>
      <dt>Phones</dt><dd>${esc(phonesWords(a))}</dd>
      <dt>Email</dt><dd>${t.email ? esc(t.email) : 'None'}</dd></dl>
    <div class="actions">
      ${canResend ? `<button type="button" class="btn" data-act="app-invite" data-id="${esc(t.id)}">${a.invite === 'sent' ? 'Send the invite again' : 'Send the invite now'}</button>` : ''}
      ${a && a.phones ? `<button type="button" class="btn btn--red" data-act="app-signout" data-id="${esc(t.id)}">Sign out every phone</button>` : ''}
    </div></section>`;
}

function tenanciesPage() {
  $('title').textContent = 'Tenancies';
  const q = (s.tfilter || '').trim().toLowerCase();
  const list = (s.b.tenancies || []).filter((t) => !q || t.flat.includes(q) || t.ref.toLowerCase().includes(q))
    .sort((a, b) => a.flat.localeCompare(b.flat, undefined, { numeric: true }) || a.start.localeCompare(b.start));
  $('page').innerHTML = `<p class="lede">A flat is occupied while a tenancy covers today; its screen and the tenant's access follow.</p>
    ${importCard()}
    <div class="toolbar toolbar--head"><button type="button" class="btn" data-act="t-moveout">Move flats out</button><button type="button" class="btn" data-act="t-import">${ico('upload')}Import from a spreadsheet</button><button type="button" class="btn btn--gold" data-act="tenancy-add">${ico('plus')}Add a tenancy</button></div>
    <div class="toolbar"><label><span class="sr">Find</span> <input id="tfilter" type="search" placeholder="Find a flat or reference" value="${esc(s.tfilter || '')}" aria-label="Find a flat or reference"></label></div>
    ${list.length ? `<table class="table"><thead><tr><th>Flat</th><th>Reference</th><th>From</th><th>To</th><th></th><th>App</th><th></th></tr></thead><tbody>
      ${list.map((t) => `<tr><td><a href="#/flat/${encodeURIComponent(t.flat)}">${esc(t.flat)}</a></td><td>${esc(t.ref)}</td><td>${esc(dateText(t.start))}</td><td>${esc(dateText(t.end))}</td>
        <td>${esc(tenancyStatus(t))}</td><td>${esc(appShort(t))}</td><td><button type="button" class="link" data-act="tenancy-edit" data-id="${esc(t.id)}" aria-label="Change tenancy ${esc(t.ref)}">Change</button></td></tr>`).join('')}
    </tbody></table>` : '<div class="card empty"><strong>No tenancies found</strong></div>'}
    ${turnoverCard()}`;
  $('tfilter').oninput = (e) => { s.tfilter = e.target.value; soon(); };
}

// --- importing tenancies and moving out (docs/tenancies.md) ----------------------------
const IMPORT_TONE = { add: ['Will be added', 'gold'], here: ['Already here', ''], problem: ['Not added', 'red'] };
function importCard() {
  const p = s.importPreview;
  if (!p) return '';
  const rows = [...p.rows].sort((a, b) => (a.result === 'problem' ? 0 : 1) - (b.result === 'problem' ? 0 : 1) || a.line - b.line);
  return `<section class="card import-card" aria-labelledby="t-imp"><h2 id="t-imp">Import from ${esc(p.name)}</h2>
    <p class="lede">${p.counts.add} to add${p.counts.here ? ` · ${p.counts.here} already here` : ''}${p.counts.problem ? ` · <strong class="red">${p.counts.problem} with a problem</strong> (fix them in the spreadsheet and import it again, or add them by hand)` : ''}</p>
    <div class="table-wrap import-rows"><table class="table"><thead><tr><th>Row</th><th>Flat</th><th>Reference</th><th>From</th><th>To</th><th>What happens</th></tr></thead><tbody>
      ${rows.map((r) => { const [label, tone] = IMPORT_TONE[r.result]; return `<tr class="${r.result === 'problem' ? 'is-problem' : ''}"><td>${r.line}</td><td>${esc(r.flat)}</td><td>${esc(r.ref)}</td><td>${esc(r.start ? dateText(r.start) : '–')}</td><td>${esc(r.end ? dateText(r.end) : '–')}</td>
        <td><span class="chip${tone ? ` chip--${tone}` : ''}">${label}</span>${r.why && r.result === 'problem' ? ` <span class="import-why">${esc(r.why)}</span>` : ''}</td></tr>`; }).join('')}
    </tbody></table></div>
    <div class="actions">${p.counts.add ? `<button type="button" class="btn btn--gold" data-act="t-import-go">Add ${p.counts.add} tenanc${p.counts.add === 1 ? 'y' : 'ies'}</button>` : ''}<button type="button" class="btn" data-act="t-import-cancel">${p.counts.add ? 'Cancel' : 'Close'}</button></div>
  </section>`;
}

function turnoverCard() {
  if (!can('settings') || !s.b.turnover || !s.b.turnover.clean_title) return '';
  const t = s.b.turnover;
  const pr = { P1: 'Urgent', P2: 'High', P3: 'Normal', P4: 'Low' };
  return `<section class="card settings-card" aria-labelledby="t-set"><h2 id="t-set">When flats move out</h2>
    <p class="note">Moving out ends each flat's tenancy, so the flat goes to its empty-flat settings and the tenant's access stops. It can also raise a job for each flat.</p>
    <label class="setting" for="tv-on"><span class="setting__label">Raise a job for each flat</span><input id="tv-on" type="checkbox"${t.clean_job ? ' checked' : ''}></label>
    <label class="setting" for="tv-title"><span class="setting__label">The job</span><input id="tv-title" type="text" maxlength="100" value="${esc(t.clean_title)}"></label>
    <label class="setting" for="tv-detail"><span class="setting__label">What it involves</span><textarea id="tv-detail" rows="2" maxlength="1000">${esc(t.clean_detail)}</textarea></label>
    <label class="setting" for="tv-pr"><span class="setting__label">How urgent</span><select id="tv-pr">${Object.entries(pr).map(([k, v]) => `<option value="${k}"${k === t.clean_priority ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
    <label class="setting" for="tv-days"><span class="setting__label">Due this many days after the move-out</span><span class="unit"><input id="tv-days" type="number" min="0" max="60" step="1" value="${t.clean_days}"><span>days</span></span></label>
    <div class="actions"><button type="button" class="btn btn--gold" data-act="t-turnover-save">Save</button></div></section>`;
}

async function moveOutDialog() {
  const today = todayISO();
  const current = (s.b.tenancies || []).filter((t) => t.start <= today && t.end >= today);
  if (!current.length) { toast('No flats have a tenancy today.'); return; }
  const byFloor = s.b.floors.map((f) => [f.id, current.filter((t) => f.flats.includes(t.flat)).sort((a, b) => a.flat.localeCompare(b.flat, undefined, { numeric: true }))]).filter(([, l]) => l.length);
  const pick = `<fieldset class="pick"><legend>Flats moving out</legend>${byFloor.map(([fl, l]) => `<div class="pick__floor"><span class="pick__head">Floor ${esc(fl)}</span>
      ${l.map((t) => `<label class="check"><input type="checkbox" name="flats" value="${esc(t.flat)}" data-multi><span>Flat ${esc(t.flat)} <span class="who">· ${esc(t.ref)}, to ${esc(dateText(t.end))}</span></span></label>`).join('')}</div>`).join('')}</fieldset>`;
  const job = s.b.turnover && s.b.turnover.clean_job ? ` and a job (“${esc(s.b.turnover.clean_title)}”) is raised for each` : '';
  const v = await ask({
    title: 'Move flats out',
    fields: [
      { name: 'on', label: 'Empty from', type: 'date', value: today },
      { html: pick },
      { name: 'reason', label: 'Why (for the log, optional: end of term, early release)', value: '' },
      { html: `<p class="note">Each tenancy then ends the day before. The flats go to their empty-flat settings and the tenants' access stops on that day${job}.</p>` },
    ],
    ok: 'Move them out',
    check: (x) => (!(x.flats || []).length ? 'Choose the flats moving out.' : !x.on ? 'Give the day they move out.' : ''),
  });
  if (!v) return;
  const r = await api('POST', '/api/move-out', { flats: v.flats, on: v.on, reason: v.reason });
  if (r.tenancies) s.b.tenancies = r.tenancies;
  if (!r.ok && !(r.done || []).length) { toast(r.error || (r.problems || []).join(' ') || "That didn't work."); return; }
  const jobs = r.done.filter((d) => d.job).map((d) => d.job);
  toast(`${r.done.length} flat${r.done.length === 1 ? '' : 's'} moved out${jobs.length ? `; ${jobs.length === 1 ? jobs[0] : `${jobs.length} jobs`} raised` : ''}.${r.problems.length ? ` Not moved: ${r.problems.join(' ')}` : ''}`);
  await loadJobs();
  render();
}

async function importDialog() {
  const v = await ask({
    title: 'Import tenancies from a spreadsheet',
    fields: [
      { html: '<p class="note">Save the spreadsheet as CSV with the columns Flat, Reference, Start and End (Email too, if you have them). Dates like 29/01/2027. <a href="/api/tenancies-template.csv" download>Download an example</a>.</p>' },
      { html: '<label class="field"><span>The spreadsheet (CSV)</span><input type="file" name="file" accept=".csv,text/csv"></label>' },
    ],
    ok: 'Check it',
    check: (x) => (x.file && x.file.size ? (x.file.size > 2000000 ? 'That file is too big: split it.' : '') : 'Choose the file.'),
  });
  if (!v) return;
  const text = await v.file.text();
  const r = await api('POST', '/api/tenancies-import', { csv: text });
  if (!r.ok) { toast(r.error || "That file couldn't be read."); return; }
  s.importPreview = { ...r, name: v.file.name, text };
  render();
  $('t-imp').scrollIntoView({ block: 'start' });
}

async function tenanciesClick(act) {
  if (act === 't-moveout') await moveOutDialog();
  else if (act === 't-import') await importDialog();
  else if (act === 't-import-cancel') { s.importPreview = null; render(); }
  else if (act === 't-import-go') {
    const r = await api('POST', '/api/tenancies-import', { csv: s.importPreview.text, go: true });
    if (!r.ok) { toast(r.error || "That didn't work."); return true; }
    s.importPreview = null;
    const b = await api('GET', '/api/building');
    if (b.ok) s.b.tenancies = b.tenancies;
    toast(`${r.added} tenanc${r.added === 1 ? 'y' : 'ies'} added.`);
    render();
  } else if (act === 't-turnover-save') {
    const r = await api('PUT', '/api/turnover', { clean_job: $('tv-on').checked, clean_title: $('tv-title').value, clean_detail: $('tv-detail').value, clean_priority: $('tv-pr').value, clean_days: Number($('tv-days').value) });
    if (r.ok) { s.b.turnover = r.turnover; toast('Saved.'); render(); } else toast(r.error);
  } else return false;
  return true;
}

// --- messages to tenants' screens (docs/messages.md) -----------------------------------
function toWords(to) { return to === 'building' ? 'Every flat' : to.startsWith('floor:') ? `Floor ${to.slice(6)}` : `Flat ${to.slice(5)}`; }
function messagesPage() {
  $('title').textContent = 'Messages';
  if (!s.msgs) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/messages').then((r) => { if (route().page !== 'messages') return; if (r.ok) { s.msgs = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Messages can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const groups = [['showing', 'Showing now'], ['scheduled', 'Starting later'], ['ended', 'Ended']];
  const row = (m) => `<li class="msg${m.level === 'important' ? ' msg--important' : ''}" data-msg="${esc(m.id)}">
      <div class="msg__top"><strong>${esc(toWords(m.to))}</strong>${m.level === 'important' ? '<span class="chip chip--gold">Important</span>' : ''}
        <span class="msg__when">${m.status === 'ended' ? `Ended ${esc(when(m.ended || m.until))}${m.ended_by ? ` by ${esc(m.ended_by)}` : ''}` : m.status === 'scheduled' ? `From ${esc(when(m.from))} until ${esc(when(m.until))}` : `Until ${esc(when(m.until))}`}</span></div>
      <p class="msg__text">${esc(m.text)}</p>
      <div class="msg__foot"><span class="who">Sent by ${esc(m.by)} · ${esc(when(m.at))}</span>${m.status !== 'ended' ? `<button type="button" class="btn btn--quiet-red" data-act="msg-end" aria-label="Take down the message to ${esc(toWords(m.to))}">Take it down</button>` : ''}</div></li>`;
  $('page').innerHTML = `<p class="lede">Messages show on the flats' screens until their end time; a tenant taps one to read it all. Important ones stay up until they end.</p>
    <div class="toolbar toolbar--head"><button type="button" class="btn btn--gold" data-act="msg-new">${ico('plus')}Send a message</button></div>
    ${groups.map(([k, label]) => { const l = s.msgs.messages.filter((m) => m.status === k).slice(0, k === 'ended' ? 20 : undefined); return k !== 'ended' || l.length ? `<section class="card" aria-labelledby="m-${k}"><h2 id="m-${k}">${label}${l.length ? ` <span class="count">${l.length}</span>` : ''}</h2>
      ${l.length ? `<ul class="msgs">${l.map(row).join('')}</ul>` : `<p class="note">${k === 'showing' ? 'No messages on the screens right now.' : 'None.'}</p>`}</section>` : ''; }).join('')}`;
}

function localInput(sec) {
  const d = new Date(sec * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

async function messageDialog() {
  const opts = whereOptions().map((o) => ({ value: o.value, label: o.value === 'building' ? 'Every flat in the building' : o.value.startsWith('floor:') ? `Every flat on floor ${o.value.slice(6)}` : o.label }));
  const nowSec = now().getTime() / 1000;
  const v = await ask({
    title: 'Send a message to the screens',
    fields: [
      { name: 'to', label: 'Who it\'s for', options: opts, value: opts[0].value },
      { name: 'level', label: 'How it shows', options: [{ value: 'info', label: 'Information (goes once read)' }, { value: 'important', label: 'Important (stays until it ends)' }], value: 'info' },
      { name: 'text', label: 'The message (up to 400 characters)', textarea: true, rows: 4 },
      { name: 'from', label: 'Show from (leave empty: now)', type: 'datetime-local', value: '' },
      { name: 'until', label: 'Until', type: 'datetime-local', value: localInput(nowSec + 86400) },
      { html: '<p class="note">Plain words, as the tenants will read them. It\'s logged with your name.</p>' },
    ],
    ok: 'Send it',
    check: (x) => (!x.text.trim() ? 'Write the message.' : x.text.trim().length > 400 ? 'Keep it to 400 characters, so it fits on the screen.' : !x.until ? 'Say until when.' : ''),
  });
  if (!v) return;
  const r = await api('POST', '/api/messages', v);
  if (!r.ok) { toast(r.error || "That couldn't be sent."); return; }
  s.msgs = r;
  toast(r.message.status === 'showing' ? `Sent: on the screens of ${toWords(r.message.to).toLowerCase()} now.` : `Saved: it shows from ${when(r.message.from)}.`);
  render();
}

async function messagesClick(act, el) {
  if (act === 'msg-new') await messageDialog();
  else if (act === 'msg-end') {
    const id = el.closest('[data-msg]').dataset.msg;
    const r = await api('POST', `/api/messages/${id}/end`);
    if (r.ok) { s.msgs = r; toast('Taken off the screens.'); render(); } else toast(r.error);
  } else return false;
  return true;
}

function logQuery() {
  const f = s.logf || {};
  const qs = new URLSearchParams();
  for (const k of ['q', 'floor', 'flat', 'who', 'days']) if (f[k]) qs.set(k, f[k]);
  return qs.toString();
}
async function logPage() {
  $('title').textContent = 'Log';
  if (!s.logLoaded) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    const r = await api('GET', `/api/log?${logQuery()}`);
    if (r.ok) { s.log = r.entries; s.logMatched = r.matched; s.logLoaded = true; }
  }
  if (route().page !== 'log') return;
  const f = s.logf || {};
  const focus = document.activeElement && document.activeElement.id;
  $('page').innerHTML = `<p class="lede">Everything facilities, Luxeia and the system did, newest first.</p>
    <div class="card log-filters">
      <label class="field"><span>Words</span><input id="lf-q" type="search" value="${esc(f.q || '')}" placeholder="water, boost, a reference…"></label>
      <label class="field"><span>Floor</span><select id="lf-floor"><option value="">Every floor</option>${s.b.floors.map((x) => `<option value="${esc(x.id)}"${f.floor === x.id ? ' selected' : ''}>Floor ${esc(x.id)}</option>`).join('')}</select></label>
      <label class="field"><span>Flat</span><input id="lf-flat" type="search" value="${esc(f.flat || '')}" placeholder="3.04"></label>
      <label class="field"><span>Who</span><select id="lf-who">${[['', 'Everyone'], ['people', 'Staff and Luxeia'], ['system', 'The system'], ['tenants', 'Tenants']].map(([k, v]) => `<option value="${k}"${(f.who || '') === k ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
      <label class="field"><span>When</span><select id="lf-days">${[['', 'Any time'], ['1', 'Last 24 hours'], ['7', 'Last 7 days'], ['30', 'Last 30 days']].map(([k, v]) => `<option value="${k}"${(f.days || '') === k ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
      <div class="log-filters__end"><a class="btn" href="/api/log.csv?${esc(logQuery())}" download>Download these (CSV)</a>${Object.values(f).some(Boolean) ? '<button type="button" class="btn" data-act="log-clear">Clear</button>' : ''}</div>
    </div>
    <p class="note">${s.logMatched > 500 ? `The newest 500 of ${s.logMatched}` : `${s.logMatched || s.log.length} entr${(s.logMatched || s.log.length) === 1 ? 'y' : 'ies'}`}${Object.values(f).some(Boolean) ? ' matching' : ''}.</p>
    <div class="card"><ul class="loglist loglist--all">${s.log.slice(0, 500).map(logLine).join('') || '<li>Nothing matches.</li>'}</ul></div>`;
  const set = (k, v) => { s.logf = { ...(s.logf || {}), [k]: v }; s.logLoaded = false; clearTimeout(s.logTimer); s.logTimer = setTimeout(() => render(), 250); };
  for (const [id, k] of [['lf-q', 'q'], ['lf-flat', 'flat']]) $(id).oninput = (e) => set(k, e.target.value.trim());
  for (const [id, k] of [['lf-floor', 'floor'], ['lf-who', 'who'], ['lf-days', 'days']]) $(id).onchange = (e) => set(k, e.target.value);
  if (focus && $(focus)) { const el = $(focus); el.focus(); if (el.setSelectionRange && el.type === 'search') el.setSelectionRange(el.value.length, el.value.length); }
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

// --- lockdown and tripwires (docs/security.md › Lockdown) ------------------------------
function lockdownNote() {
  const l = s.b && s.b.lockdown;
  const note = $('lockdown-note');
  if (!l || !l.level) { note.hidden = true; return; }
  note.innerHTML = `<strong>${esc(l.name)}</strong> since ${esc(when(l.since))}${l.by ? `, started by ${esc(l.by)}` : ''}${l.reason ? `: “${esc(l.reason)}”` : ''}. ${esc(l.what)} Only Luxeia ends it.`;
  note.hidden = false;
}

function securityCard() {
  const x = s.security;
  if (!x || !x.ok) return `<section class="card settings-card" aria-labelledby="s-lockdown"><h2 id="s-lockdown">Lockdown and tripwires</h2>
    <p class="note">${esc((x && x.error) || 'Loading…')}</p></section>`;
  const l = x.lockdown;
  const tw = x.tripwires;
  return `<section class="card settings-card" aria-labelledby="s-lockdown"><h2 id="s-lockdown">Lockdown and tripwires</h2>
    <p class="note">If you think the building is under attack or someone is getting into things they shouldn't (a student, or someone from outside), put it into Watch or Lockdown. Leak shut-off, heating and every flat's own rules carry on at every level. Only Luxeia ends it, and Luxeia is told at once.</p>
    ${x.problem ? `<p class="note note--red">${esc(x.problem)}</p>` : ''}
    <div class="lockdown-levels">
      <div class="lockdown-level${!l.level ? ' is-on' : ''}"><div><strong>Normal</strong><p class="muted small">Everything as normal.</p></div>${!l.level ? '<span class="chip chip--gold">Now</span>' : ''}</div>
      ${x.levels.map((v) => `<div class="lockdown-level${l.level === v.level ? ' is-on' : ''}"><div><strong>${esc(v.name)}</strong><p class="muted small">${esc(v.what)}</p></div>
        ${l.level === v.level ? '<span class="chip chip--red">Now</span>' : l.level < v.level && v.local && x.can_start ? `<button type="button" class="btn btn--red" data-act="lockdown-start" data-level="${v.level}">Start ${esc(v.name)}</button>` : !v.local && l.level < v.level ? '<span class="muted small">Luxeia only</span>' : ''}</div>`).join('')}
    </div>
    ${l.level ? `<p class="note">${esc(l.name)} since ${esc(when(l.since))}, started by ${esc(l.by || (l.source === 'luxeia' ? 'Luxeia' : 'facilities'))}${l.reason ? `: “${esc(l.reason)}”` : ''}.${l.counts ? ` Since then: ${l.counts.sign_ins} sign-in${l.counts.sign_ins === 1 ? '' : 's'}, ${l.counts.refused} refused request${l.counts.refused === 1 ? '' : 's'}.` : ''}</p>` : ''}
    <h3 class="sub">Tripwires</h3>
    <p class="note">Things nobody honest touches: ${tw.ports.length ? `the ${tw.ports.join(' and ')} ports on this NUC, ` : ''}the addresses attackers' tools try first, signing in as admin or root, and a decoy key. A touch is a red alert, Luxeia is told, and the building goes into Watch by itself unless that's switched off below (Security).${tw.scans ? ` The students' app has turned away ${tw.scans} scanner request${tw.scans === 1 ? '' : 's'} from the internet (normal, and only counted).` : ''}</p>
    <h3 class="sub">Renew every key</h3>
    <p class="note">After a scare: every password and key between the NUCs, every student's phone and everyone's sign-in (you'll sign in again), all at once. The floors join again by themselves within a few minutes; this needs the building's internet. Leak protection carries on throughout.</p>
    ${x.can_start ? '<div class="actions"><button type="button" class="btn btn--red" data-act="renew-keys">Renew every key</button></div>' : ''}
    ${x.trips.length ? `<ul class="trips">${x.trips.map((t) => `<li>${esc(when(t.at))}: ${esc(t.detail)}${t.from ? ` (from ${esc(t.from)})` : ''}</li>`).join('')}</ul>` : '<p class="note">Nothing has touched them in the last day.</p>'}
  </section>`;
}

async function startLockdown(level) {
  const v = (s.security.levels || []).find((x) => x.level === level);
  const r0 = await ask({
    title: `Start ${v.name}?`,
    fields: [{ html: `<p class="note">${esc(v.what)} Only Luxeia can end it, and Luxeia is told now.</p>` },
      { name: 'reason', label: 'What has happened (for the log and for Luxeia)', textarea: true, rows: 3 }],
    ok: `Start ${v.name}`, danger: true,
    check: (x) => (!x.reason.trim() ? 'Say what has happened.' : ''),
  });
  if (!r0) return;
  const r = await api('POST', '/api/security/lockdown', { level, reason: r0.reason });
  if (!r.ok) { toast(r.error || "That didn't work."); return; }
  s.security = r;
  s.b.lockdown = r.lockdown;
  toast(`${v.name} started. Luxeia has been told.`);
  render();
}

// --- settings: phone alerts and the building's settings ----------------------------
async function settingsPage() {
  $('title').textContent = 'Settings';
  if (!s.settings || !s.notify || s.settingsChanged) {
    s.settingsChanged = false;
    const [a, b, u, x] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/notify'), api('GET', '/api/updates'), api('GET', '/api/security')]);
    if (!a.ok || !b.ok) { $('page').innerHTML = '<p class="lede">These couldn\'t be loaded. Try again in a moment.</p>'; return; }
    s.settings = a; s.notify = b; s.updates = u; s.security = x;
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
      <h3 class="sub" id="s-escalate">If nobody says they're on it</h3>
      <p class="note">Counted from when the alert is raised; 0 means never. Luxeia is emailed by Luxeia's update server${n.luxeia_ready ? '' : ' (once this building is set up with it)'}. Acting by itself happens only if nobody has said they're on it.</p>
      <div class="table-wrap"><table class="table rules" aria-describedby="s-escalate"><thead><tr><th>Alert</th><th>Tell</th><th>After</th><th>Tell Luxeia after</th><th>Act by itself after</th></tr></thead><tbody>
        ${Object.entries(n.rules).map(([k, r]) => `<tr data-esc="${esc(k)}">
          <td class="rules__name">${esc(n.names[k])}</td>
          <td><span class="m-label" aria-hidden="true">Tell</span><select data-f="escalate_to" aria-label="Who's told when nobody is on ${esc(n.names[k])}"><option value="all">Every phone</option>${phones.map(([id, name]) => `<option value="${esc(id)}"${!r.escalate_to.includes('all') && r.escalate_to[0] === id ? ' selected' : ''}>${esc(name)}</option>`).join('')}</select></td>
          <td><span class="m-label" aria-hidden="true">After</span><span class="unit"><input type="number" data-f="escalate" min="0" max="10080" step="1" value="${r.escalate}" aria-label="Minutes before more phones are told about ${esc(n.names[k])} (0 for never)"><span>min</span></span></td>
          <td><span class="m-label" aria-hidden="true">Tell Luxeia after</span><span class="unit"><input type="number" data-f="luxeia" min="0" max="10080" step="1" value="${r.luxeia}" aria-label="Minutes before Luxeia is told about ${esc(n.names[k])} (0 for never)"><span>min</span></span></td>
          <td>${n.can_act[k] ? `<span class="m-label" aria-hidden="true">Act by itself after</span><span class="unit"><input type="number" data-f="auto" min="0" max="10080" step="1" value="${r.auto}" aria-label="Minutes before it ${esc(n.can_act[k])} by itself for ${esc(n.names[k])} (0 for never)"><span>min</span></span> <span class="muted small">${esc(n.can_act[k])}</span>` : '<span class="muted small">–</span>'}</td>
        </tr>`).join('')}
      </tbody></table></div>
      <div class="options">
        <label class="check"><input type="checkbox" id="opt-tell"${n.options.tell_others_when_on_it ? ' checked' : ''}> Tell everyone when someone says they're on it</label>
        <label class="field"><span>When an alert is resolved</span><select id="opt-resolved">${[['tell', 'Tell the phones it\'s resolved'], ['remove', 'Remove the notification'], ['nothing', 'Do nothing']].map(([v, l]) => `<option value="${v}"${n.options.when_resolved === v ? ' selected' : ''}>${l}</option>`).join('')}</select></label>
        <label class="field"><span>Opening a notification goes to (the facilities app's address)</span><input id="opt-url" type="url" placeholder="http://…:8700/" value="${esc(n.options.app_url || '')}"></label>
      </div>
      <button type="button" class="btn btn--gold" data-act="save-notify">Save phone alerts</button>
    </section>
    ${securityCard()}
    ${updatesCard()}
    ${jobsSettingsCard()}
    ${groups.map((g) => `<section class="card settings-card" aria-labelledby="g-${esc(g)}"><h2 id="g-${esc(g)}">${esc(g)}</h2>
      ${s.settings.schema.filter((x) => x.group === g).map(fieldFor).join('')}</section>`).join('')}
    <div class="actions"><button type="button" class="btn btn--gold" data-act="save-settings">Save building settings</button>
      <button type="button" class="btn" data-act="reset-settings">Back to the defaults</button></div>`;
  sectionsAside($('page'));
}

// A long page of cards (Settings) gets its sections listed down the side, as Luxeia's other tools do
function sectionsAside(page) {
  const lede = page.querySelector(':scope > .lede');
  const body = document.createElement('div');
  body.className = 'settings-main';
  for (const el of [...page.children]) if (el !== lede) body.appendChild(el);
  const heads = [...body.querySelectorAll('.settings-card > h2[id]')];
  const aside = document.createElement('nav');
  aside.className = 'settings-nav';
  aside.setAttribute('aria-label', 'Sections of this page');
  aside.innerHTML = `<p class="settings-nav__head">On this page</p>${heads.map((h) => `<a href="#/settings" data-to="${esc(h.id)}">${esc(h.textContent.trim())}</a>`).join('')}`;
  aside.addEventListener('click', (e) => {
    const a = e.target.closest('[data-to]');
    if (!a) return;
    e.preventDefault();
    const h = document.getElementById(a.dataset.to);
    if (h) h.closest('section').scrollIntoView({ behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' });
  });
  const wrap = document.createElement('div');
  wrap.className = 'settings-layout';
  wrap.append(aside, body);
  page.appendChild(wrap);
}

// --- jobs (docs/staff-and-jobs.md) ---------------------------------------------------
const PR_TONE = { P1: 'red', P2: 'amber', P3: '', P4: '' };
function overdue(j) { return !CLOSED.has(j.status) && j.due * 1000 < now().getTime(); }
function jobWhere(j) { return j.flat ? `Flat ${j.flat}` : j.floor ? `Floor ${j.floor}` : 'The whole building'; }
function dueText(j) {
  if (j.status === 'done') return `Done ${when(j.closed)}`;
  if (j.status === 'cancelled') return `Cancelled ${when(j.closed)}`;
  return overdue(j) ? `Overdue: was due ${when(j.due)}` : `Due ${when(j.due)}`;
}
function prChip(j) { return `<span class="chip chip--${PR_TONE[j.priority] || 'plain'}">${esc(s.j.priorities[j.priority])}</span>`; }
function jobLink(j) { return `#/job/${encodeURIComponent(j.id)}`; }
function canWork(j) { return j.assignee === s.me.email && can('jobs.work') && !CLOSED.has(j.status); }

function jobForAlert(a) {
  if (!s.j || !a.flat) return '';
  const j = s.j.jobs.find((x) => x.alert_key === a.key && !CLOSED.has(x.status));
  if (j) return `<a class="btn" href="${jobLink(j)}">Job ${esc(j.id)}</a>`;
  return can('jobs.manage') ? `<button type="button" class="btn" data-act="job-from-alert" data-key="${esc(a.key)}">Make a job</button>` : '';
}

function flatJobsCard(fid) {
  if (!s.j) return '';
  const list = s.j.jobs.filter((j) => j.flat === fid && !CLOSED.has(j.status));
  if (!list.length && !can('jobs.manage')) return '';
  return `<section class="card" aria-labelledby="c-jobs"><h2 id="c-jobs">Jobs</h2>
    ${list.length ? `<ul class="joblist">${list.map((j) => `<li><a href="${jobLink(j)}">${esc(j.id)} · ${esc(j.title)}</a><span>${esc(s.j.statuses[j.status])} · ${esc(dueText(j))}</span></li>`).join('')}</ul>` : '<p class="note">No jobs open for this flat.</p>'}
    ${can('jobs.manage') ? `<div class="actions"><button type="button" class="btn" data-act="job-new" data-where="flat:${esc(fid)}">Raise a job</button></div>` : ''}</section>`;
}

function jobsPage() {
  $('title').textContent = 'Jobs';
  if (!s.j) { $('page').innerHTML = '<p class="lede">Loading…</p>'; loadJobs().then(() => route().page === 'jobs' && render()); return; }
  const all = s.j.jobs;
  const mine = all.filter((j) => j.assignee === s.me.email && !CLOSED.has(j.status));
  const open = all.filter((j) => !CLOSED.has(j.status));
  const late = open.filter(overdue);
  const done = all.filter((j) => CLOSED.has(j.status));
  const filters = [['yours', 'Yours', mine], ...(can('view') || can('jobs.manage') ? [['open', 'All open', open], ['overdue', 'Overdue', late]] : []), ['done', 'Done', done.filter((j) => can('view') || j.assignee === s.me.email)]];
  if (!s.jfilter || !filters.some(([k]) => k === s.jfilter)) s.jfilter = mine.length || filters.length === 2 ? 'yours' : 'open';
  const q = (s.jq || '').trim().toLowerCase();
  let list = filters.find(([k]) => k === s.jfilter)[2];
  if (q) list = list.filter((j) => `${j.id} ${j.title} ${j.flat} ${j.assignee_name}`.toLowerCase().includes(q));
  list = [...list].sort(s.jfilter === 'done' ? (a, b) => b.closed - a.closed : (a, b) => a.priority.localeCompare(b.priority) || a.due - b.due);
  $('page').innerHTML = `<p class="lede">${mine.length ? `${mine.length} job${mine.length === 1 ? '' : 's'} for you` : 'No jobs for you right now'}${can('view') ? ` · ${open.length} open in all${late.length ? ` · <strong class="red">${late.length} overdue</strong>` : ''}` : ''}</p>
    <div class="toolbar">
      <div class="seg" role="group" aria-label="Show">${filters.map(([k, label, l]) => `<button type="button" class="seg__btn" data-act="jobs-filter" data-f="${k}" aria-pressed="${s.jfilter === k}">${label} <span class="count">${l.length}</span></button>`).join('')}</div>
      <span class="toolbar__end"><label><span class="sr">Find a job</span><input id="jq" type="search" placeholder="Find a job, flat or person" value="${esc(s.jq || '')}" aria-label="Find a job, flat or person"></label>
      ${can('jobs.manage') ? '<button type="button" class="btn btn--gold" data-act="job-new">Raise a job</button>' : ''}</span>
    </div>
    ${list.length ? `<div class="jobs">${list.map((j) => `<a class="job${overdue(j) ? ' job--late' : ''} job--${j.priority}" href="${jobLink(j)}">
        <span class="job__top">${prChip(j)}<span class="job__id">${esc(j.id)}</span><span class="job__status">${esc(s.j.statuses[j.status])}</span></span>
        <span class="job__title">${esc(j.title)}</span>
        <span class="job__meta">${esc(jobWhere(j))} · ${esc(j.assignee_name || 'Not given out')} · <span class="${overdue(j) ? 'red' : ''}">${esc(dueText(j))}</span></span>
      </a>`).join('')}</div>`
    : `<div class="card empty"><strong>${s.jfilter === 'yours' ? 'Nothing for you' : s.jfilter === 'overdue' ? 'Nothing overdue' : 'No jobs here'}</strong>${s.jfilter === 'yours' ? 'Jobs given to you show here.' : ''}</div>`}`;
  $('jq').oninput = (e) => { s.jq = e.target.value; soon(); };
}

function jobPage(id) {
  if (!s.j) { $('page').innerHTML = '<p class="lede">Loading…</p>'; loadJobs().then(() => route().page === 'job' && render()); return; }
  const j = s.j.jobs.find((x) => x.id === id);
  $('title').textContent = id;
  if (!j) { $('page').innerHTML = '<div class="card empty"><strong>That job isn\'t one of yours</strong>It may have been given to someone else.</div>'; return; }
  const manage = can('jobs.manage');
  const work = canWork(j);
  const closed = CLOSED.has(j.status);
  const flatLink = j.flat && s.b.flats[j.flat] !== undefined ? `<a href="#/flat/${encodeURIComponent(j.flat)}">Flat ${esc(j.flat)}</a>` : esc(jobWhere(j));
  const acts = [];
  if (work && j.status !== 'in_progress') acts.push('<button type="button" class="btn btn--gold btn--big" data-act="job-start">Start</button>');
  if (work && j.status !== 'waiting') acts.push('<button type="button" class="btn btn--big" data-act="job-wait">Waiting</button>');
  if (work || (manage && !closed)) acts.push('<button type="button" class="btn btn--big" data-act="job-done">Done</button>');
  if (manage && !closed) acts.push('<button type="button" class="btn" data-act="job-give">Give to…</button>');
  if (manage) acts.push('<button type="button" class="btn" data-act="job-edit">Change</button>');
  if (manage && !closed) acts.push('<button type="button" class="btn btn--quiet-red" data-act="job-cancel">Cancel the job</button>');
  if (manage && closed) acts.push('<button type="button" class="btn" data-act="job-reopen">Open it again</button>');
  const mayNote = manage || (j.assignee === s.me.email && can('jobs.work'));
  $('page').innerHTML = `
    <div class="card job-card">
      <div class="chips">${prChip(j)}<span class="chip${closed ? '' : ' chip--gold'}">${esc(s.j.statuses[j.status])}</span><span class="chip${overdue(j) ? ' chip--red' : ''}">${esc(dueText(j))}</span></div>
      <h2 class="job-card__title">${esc(j.title)}</h2>
      ${j.detail ? `<p class="job-card__detail">${esc(j.detail)}</p>` : ''}
      <dl class="facts"><dt>Where</dt><dd>${flatLink}</dd><dt>Given to</dt><dd>${esc(j.assignee_name || 'Nobody yet')}</dd>
        <dt>Raised</dt><dd>${esc(when(j.created))} by ${esc(j.by)} · ${esc(s.j.sources[j.source] || j.source)}</dd>
        ${j.closed ? `<dt>${j.status === 'done' ? 'Done' : 'Cancelled'}</dt><dd>${esc(when(j.closed))} by ${esc(j.closed_by)}</dd>` : ''}</dl>
      ${acts.length ? `<div class="actions job-actions">${acts.join('')}</div>` : ''}
    </div>
    <section class="card" aria-labelledby="j-notes"><h2 id="j-notes">Notes</h2>
      ${j.notes.length ? `<ul class="loglist">${[...j.notes].reverse().map((n) => `<li><time>${esc(when(n.at))}</time><span></span><span>${esc(n.text)} <span class="who">· ${esc(n.by)}</span></span></li>`).join('')}</ul>` : '<p class="note">No notes yet.</p>'}
      ${mayNote ? `<label class="field"><span>Add a note</span><textarea id="job-note" rows="3" maxlength="2000" placeholder="What you found, what you did, what's needed"></textarea></label>
        <div class="actions"><button type="button" class="btn" data-act="job-note">Add the note</button></div>` : ''}
    </section>`;
}

function whereOptions() {
  const opts = [];
  if (!s.me.scope.length) opts.push({ value: 'building', label: 'The whole building' });
  for (const f of s.b.floors) {
    opts.push({ value: `floor:${f.id}`, label: `Floor ${f.id} (the floor itself)` });
    for (const fid of f.flats) opts.push({ value: `flat:${fid}`, label: `Flat ${fid}` });
  }
  return opts;
}
function workerOptions(where) {
  const floor = where.startsWith('flat:') ? floorOf(where.slice(5)) : where.startsWith('floor:') ? where.slice(6) : '';
  return [{ value: '', label: 'Nobody yet' }, ...s.j.workers.filter((w) => w.active && (!w.scope.length || w.scope.includes(floor)) && !(where === 'building' && w.role_label === 'Contractor'))
    .map((w) => ({ value: w.email, label: `${w.name} · ${w.company || w.role_label}` }))];
}
const isoOf = (sec) => new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(new Date(sec * 1000));

async function jobDialog(job, preset = {}) {
  const where = job ? (job.flat ? `flat:${job.flat}` : job.floor ? `floor:${job.floor}` : 'building') : preset.where || (s.me.scope.length ? `floor:${s.me.scope[0]}` : 'building');
  const fields = [
    { name: 'title', label: 'What needs doing', value: job ? job.title : preset.title || '' },
    { name: 'where', label: 'Where', options: whereOptions(), value: where },
    { name: 'priority', label: 'How urgent', options: Object.entries(s.j.priorities).map(([k, v]) => ({ value: k, label: `${v} (${Math.round(s.j.settings.due_hours[k] / 24 * 10) / 10 >= 1 ? `${Math.round(s.j.settings.due_hours[k] / 24 * 10) / 10} days` : `${s.j.settings.due_hours[k]} hours`})` })), value: job ? job.priority : preset.priority || 'P3' },
    { name: 'due', label: 'Due by (leave empty: by how urgent it is)', type: 'date', value: job ? isoOf(job.due) : '' },
    ...(job ? [] : [{ name: 'assignee', label: 'Give it to', options: workerOptions(where), value: '' }]),
    { name: 'source', label: 'Where it came from', options: Object.entries(s.j.sources).filter(([k]) => k !== 'rule' || (job && job.source === 'rule')).map(([k, v]) => ({ value: k, label: v })), value: job ? job.source : preset.source || 'resident' },
    { name: 'detail', label: 'Details', textarea: true, value: job ? job.detail : preset.detail || '' },
  ];
  const v = await ask({ title: job ? `Change ${job.id}` : 'Raise a job', fields, ok: job ? 'Save' : 'Raise it', check: (x) => (x.title.trim() ? '' : 'Say what needs doing.') });
  if (!v) return;
  if (!v.due) delete v.due;
  const r = await api(job ? 'PUT' : 'POST', job ? `/api/jobs/${job.id}` : '/api/jobs', { ...v, ...(preset.alert_key ? { alert_key: preset.alert_key } : {}) });
  if (!r.ok) { toast(r.error || "That couldn't be saved."); return; }
  s.j = r;
  toast(job ? `${r.job.id} saved.` : `${r.job.id} raised${r.job.assignee_name ? ` and given to ${r.job.assignee_name}` : ''}.`);
  if (!job) location.hash = jobLink(r.job); else render();
}

async function jobUpdate(j, body, said) {
  const r = await api('PUT', `/api/jobs/${j.id}`, body);
  if (!r.ok) { toast(r.error || "That didn't work."); return false; }
  s.j = r;
  toast(said);
  render();
  return true;
}

// --- planned maintenance and compliance (docs/maintenance.md) ----------------------
const CHECK_STATUS = { overdue: ['Overdue', 'red'], soon: ['Due soon', 'amber'], never: ['Not recorded yet', ''], ok: ['Up to date', ''] };
const CHECK_ORDER = { overdue: 0, soon: 1, never: 2, ok: 3 };
function checkWhere(c) { return c.where === 'building' ? 'Whole building' : c.where.startsWith('flat:') ? `Flat ${c.where.slice(5)}` : `Floor ${c.where.slice(6)}`; }
function everyText(n) {
  if (n % 365 === 0 || n === 1826) return n === 365 ? 'Every year' : `Every ${Math.round(n / 365)} years`;
  if (n === 30 || n === 31) return 'Every month';
  if (n === 91 || n === 92) return 'Every 3 months';
  if (n === 182 || n === 183) return 'Every 6 months';
  if (n % 7 === 0) return n === 7 ? 'Every week' : `Every ${n / 7} weeks`;
  return n === 1 ? 'Every day' : `Every ${n} days`;
}

async function loadMaintenance() {
  const r = await api('GET', '/api/maintenance');
  if (r.ok) s.m = r;
  return r;
}

function maintenancePage() {
  $('title').textContent = 'Maintenance';
  if (!s.m) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    loadMaintenance().then((r) => { if (route().page !== 'maintenance') return; if (r.ok) render(); else $('page').innerHTML = `<div class="card empty"><strong>The register can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const m = s.m;
  const manage = can('maintenance');
  const checks = [...m.checks].sort((a, b) => CHECK_ORDER[a.status] - CHECK_ORDER[b.status] || a.due.localeCompare(b.due) || a.task.localeCompare(b.task));
  const n = (st) => checks.filter((c) => c.status === st).length;
  const statLate = checks.filter((c) => c.status === 'overdue' && c.statutory).length;
  const low = m.batteries.filter((b) => b.low);
  const flushJob = (fid) => s.j && s.j.jobs.find((j) => j.flush && j.flat === fid && !CLOSED.has(j.status));
  const checkJob = (c) => s.j && s.j.jobs.find((j) => j.check_id === c.id && !CLOSED.has(j.status));
  const tile = (label, value, sub, tone) => `<div class="tile${tone ? ` tile--${tone}` : ''}"><span class="tile__label">${esc(label)}</span><strong class="tile__value">${value}</strong><span class="tile__sub">${sub}</span></div>`;
  s.mfilter = s.mfilter || 'all';
  const shown = checks.filter((c) => s.mfilter === 'all' || (s.mfilter === 'todo' ? c.status !== 'ok' : c.statutory));
  $('page').innerHTML = `<p class="lede">${statLate ? `<strong class="red">${statLate} statutory check${statLate === 1 ? '' : 's'} overdue</strong> · ` : ''}${checks.length} checks in the register · reminders ${m.settings.remind_days} days before</p>
    <div class="tiles">
      ${tile('Overdue', n('overdue'), statLate ? `${statLate} statutory` : 'past their date', n('overdue') ? 'bad' : '')}
      ${tile('Due soon', n('soon'), `within ${m.settings.remind_days} days`, n('soon') ? 'warn' : '')}
      ${tile('Not recorded yet', n('never'), 'give the date last done', '')}
      ${tile('Outlets to flush', m.flush.length, `no water for ${m.settings.stagnation_days} days`, m.flush.length ? 'warn' : '')}
      ${tile('Batteries low', low.length, m.batteries.length ? `of ${m.batteries.length} leak sensors` : 'none reporting yet', low.some((b) => b.critical) ? 'bad' : low.length ? 'warn' : '')}
    </div>
    <section class="card" aria-labelledby="m-reg"><h2 id="m-reg">The register</h2>
      <p class="note">Every recurring check, when it's next due and who looks after it. A check's job is raised by itself ${m.settings.remind_days} days before it's due; finishing the job records it here. These are a starting point: change them to match the building's own risk assessments.</p>
      <div class="toolbar">
        <div class="seg" role="group" aria-label="Show">${[['all', 'All', checks.length], ['todo', 'Needs doing', checks.filter((c) => c.status !== 'ok').length], ['statutory', 'Statutory', checks.filter((c) => c.statutory).length]]
          .map(([k, label, c]) => `<button type="button" class="seg__btn" data-act="mt-filter" data-f="${k}" aria-pressed="${s.mfilter === k}">${label} <span class="count">${c}</span></button>`).join('')}</div>
        <span class="toolbar__end"><a class="btn" href="/api/maintenance.csv" download>Download the register (CSV)</a>${manage ? '<button type="button" class="btn btn--gold" data-act="mt-add">Add a check</button>' : ''}</span>
      </div>
      ${shown.length ? `<div class="table-wrap"><table class="table register"><thead><tr><th>Check</th><th>Where</th><th>How often</th><th>Last done</th><th>Next due</th><th>Status</th><th><span class="sr">Actions</span></th></tr></thead><tbody>
        ${shown.map((c) => { const [label, tone] = CHECK_STATUS[c.status]; const job = checkJob(c); return `<tr data-check="${esc(c.id)}">
          <td class="register__task"><strong>${esc(c.task)}</strong>${c.statutory ? ' <span class="chip">Statutory</span>' : ''}${c.scope ? `<span class="register__scope">${esc(c.scope)}</span>` : ''}${c.owner_name ? `<span class="register__scope">Looked after by ${esc(c.owner_name)}</span>` : ''}</td>
          <td><span class="m-label" aria-hidden="true">Where: </span>${esc(checkWhere(c))}</td>
          <td><span class="m-label" aria-hidden="true">How often: </span>${esc(everyText(c.every))}</td>
          <td><span class="m-label" aria-hidden="true">Last done: </span>${c.last ? esc(dateText(c.last)) : '–'}</td>
          <td><span class="m-label" aria-hidden="true">Next due: </span>${c.last ? esc(dateText(c.due)) : '–'}</td>
          <td><span class="chip${tone ? ` chip--${tone}` : ''}">${label}</span>${job ? ` <a href="${jobLink(job)}">${esc(job.id)}</a>` : ''}</td>
          <td class="register__acts">${manage ? `<button type="button" class="btn" data-act="mt-record" aria-label="Record ${esc(c.task)} as done">Record it</button><button type="button" class="btn" data-act="mt-edit" aria-label="Change ${esc(c.task)}">Change</button>` : ''}<button type="button" class="btn" data-act="mt-history" aria-label="History of ${esc(c.task)}">History${c.count ? ` (${c.count})` : ''}</button>${manage ? `<button type="button" class="btn btn--quiet-red" data-act="mt-remove" aria-label="Remove ${esc(c.task)}">Remove</button>` : ''}</td>
        </tr>`; }).join('')}</tbody></table></div>` : '<div class="empty"><strong>Nothing here</strong>Every check is up to date.</div>'}
    </section>
    <section class="card" aria-labelledby="m-flush"><h2 id="m-flush">Outlets to flush</h2>
      <p class="note">Flats where the water meter has seen no water drawn for ${m.settings.stagnation_days} days or more: water standing in the pipes is a legionella risk. ${m.settings.flush_jobs ? 'Each gets a job, which closes itself once water is drawn.' : 'Jobs for these are switched off in the settings below.'}</p>
      ${m.flush.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Flat</th><th>Last water drawn</th><th>The flat</th><th>Job</th></tr></thead><tbody>
        ${m.flush.map((x) => { const j = flushJob(x.flat); return `<tr><td><a href="#/flat/${encodeURIComponent(x.flat)}">Flat ${esc(x.flat)}</a></td><td><span class="m-label" aria-hidden="true">Last water drawn: </span>${esc(when(x.last_flow))} (${x.days} days)</td><td>${x.occupied ? 'Occupied' : 'Empty'}</td><td>${j ? `<a href="${jobLink(j)}">${esc(j.id)}</a>` : '–'}</td></tr>`; }).join('')}
      </tbody></table></div>` : '<p class="note"><strong>None.</strong> Water has been drawn in every flat recently.</p>'}
    </section>
    <section class="card" aria-labelledby="m-bat"><h2 id="m-bat">Leak sensor batteries</h2>
      ${m.batteries.length ? `<p class="note">Lowest first. ${low.length ? `${low.length} low: change ${low.length === 1 ? 'it' : 'them'} before the sensor stops reporting.` : 'None are low.'}</p>
        <ul class="batteries">${m.batteries.slice(0, s.mbatAll ? undefined : 8).map((b) => `<li class="${b.critical ? 'red' : b.low ? 'amber' : ''}"><a href="#/flat/${encodeURIComponent(b.flat)}">Flat ${esc(b.flat)}</a><span class="battery" role="img" aria-label="${b.battery}%"><span class="battery__fill" data-pct="${b.battery}"></span></span><span>${b.battery}%</span></li>`).join('')}</ul>
        ${m.batteries.length > 8 ? `<div class="actions"><button type="button" class="btn" data-act="mt-batteries">${s.mbatAll ? 'Show the lowest only' : `Show all ${m.batteries.length}`}</button></div>` : ''}`
      : '<p class="note">No leak sensors are reporting their batteries yet.</p>'}
    </section>
    ${can('settings') ? `<section class="card settings-card" aria-labelledby="m-set"><h2 id="m-set">Maintenance settings</h2>
      <label class="setting" for="mt-remind"><span class="setting__label">Raise a check's job this many days before it's due</span><span class="unit"><input id="mt-remind" type="number" min="0" max="90" step="1" value="${m.settings.remind_days}"><span>days</span></span></label>
      <label class="setting" for="mt-auto"><span class="setting__label">Raise jobs for checks coming due</span><input id="mt-auto" type="checkbox"${m.settings.auto_jobs ? ' checked' : ''}></label>
      <label class="setting" for="mt-stag"><span class="setting__label">Flush a flat's outlets after no water for</span><span class="unit"><input id="mt-stag" type="number" min="0.5" max="60" step="0.5" value="${m.settings.stagnation_days}"><span>days</span></span></label>
      <label class="setting" for="mt-flush"><span class="setting__label">Raise a job for each flat to flush</span><input id="mt-flush" type="checkbox"${m.settings.flush_jobs ? ' checked' : ''}></label>
      <div class="actions"><button type="button" class="btn btn--gold" data-act="mt-settings">Save maintenance settings</button></div></section>` : ''}`;
  for (const f of document.querySelectorAll('.battery__fill')) f.style.width = `${Math.max(0, Math.min(100, Number(f.dataset.pct)))}%`;
}

async function checkDialog(c) {
  const box = (name, label, on) => ({ html: `<label class="check"><input type="checkbox" name="${name}"${on ? ' checked' : ''}><span>${esc(label)}</span></label>` });
  const people = [{ value: '', label: 'Nobody in particular' }, ...s.m.people.map((p) => ({ value: p.email, label: p.name }))];
  const v = await ask({
    title: c ? 'Change the check' : 'Add a check',
    fields: [
      { name: 'task', label: 'The check', value: c ? c.task : '' },
      { name: 'scope', label: 'What it covers (optional)', value: c ? c.scope : '' },
      { name: 'where', label: 'Where', options: whereOptions(), value: c ? c.where : s.me.scope.length ? `floor:${s.me.scope[0]}` : 'building' },
      { name: 'every', label: 'How often, in days (7 a week, 30 a month, 365 a year)', type: 'number', min: 1, max: 3653, step: 1, value: c ? c.every : 30 },
      { name: 'last', label: 'Last done (leave empty if you don\'t know)', type: 'date', max: todayISO(), value: c ? c.last : '' },
      { name: 'owner', label: 'Looked after by', options: people, value: c ? c.owner : '' },
      box('statutory', 'A legal requirement (statutory)', c ? c.statutory : false),
    ],
    ok: c ? 'Save' : 'Add it',
    check: (x) => (!x.task.trim() ? 'Say what the check is.' : !(Number(x.every) >= 1) ? 'Say how often, in days.' : ''),
  });
  if (!v) return;
  const body = { ...v, every: Number(v.every), statutory: v.statutory === 'on' };
  const r = await api(c ? 'PUT' : 'POST', c ? `/api/maintenance/${c.id}` : '/api/maintenance', body);
  if (!r.ok) { toast(r.error || "That couldn't be saved."); return; }
  s.m = r;
  toast(c ? 'Saved.' : 'Added to the register.');
  render();
}

async function maintenanceClick(act, el) {
  const row = el.closest('[data-check]');
  const c = row && s.m && s.m.checks.find((x) => x.id === row.dataset.check);
  if (act === 'mt-filter') { s.mfilter = el.dataset.f; render(); }
  else if (act === 'mt-batteries') { s.mbatAll = !s.mbatAll; render(); }
  else if (act === 'mt-add') await checkDialog(null);
  else if (act === 'mt-edit' && c) await checkDialog(c);
  else if (act === 'mt-record' && c) {
    const v = await ask({ title: `Record: ${c.task}`, fields: [
      { name: 'on', label: 'Done on', type: 'date', max: todayISO(), value: todayISO() },
      { name: 'note', label: 'What was found (readings, faults, certificate number)', textarea: true, rows: 3 },
    ], ok: 'Record it' });
    if (!v) return true;
    const r = await api('POST', `/api/maintenance/${c.id}/done`, v);
    if (!r.ok) { toast(r.error || "That couldn't be recorded."); return true; }
    s.m = r;
    const now2 = r.checks.find((x) => x.id === c.id);
    toast(`Recorded. Next due ${dateText(now2.due)}.`);
    render();
  } else if (act === 'mt-history' && c) {
    const list = c.records.length ? `<ul class="loglist">${c.records.map((x) => `<li><time>${esc(dateText(x.on))}</time><span></span><span>${esc(x.note || 'Done')} <span class="who">· ${esc(x.by)}${x.job ? ` · ${esc(x.job)}` : ''}</span></span></li>`).join('')}</ul>${c.count > c.records.length ? `<p class="note">The latest ${c.records.length} of ${c.count}: the download has them all.</p>` : ''}` : '<p class="note">Not recorded here yet.</p>';
    await ask({ title: c.task, fields: [{ html: list }], ok: 'Close', noCancel: true });
  } else if (act === 'mt-remove' && c) {
    const v = await ask({ title: `Remove “${c.task}”?`, fields: [{ html: '<p class="note">Its history goes with it. Download the register first if you need a copy.</p>' }], ok: 'Remove it', danger: true });
    if (!v) return true;
    const r = await api('DELETE', `/api/maintenance/${c.id}`);
    if (r.ok) { s.m = r; toast('Removed from the register.'); render(); } else toast(r.error);
  } else if (act === 'mt-settings') {
    const r = await api('PUT', '/api/maintenance-settings', { remind_days: parseFloat($('mt-remind').value), stagnation_days: parseFloat($('mt-stag').value), auto_jobs: $('mt-auto').checked, flush_jobs: $('mt-flush').checked });
    if (r.ok) { s.m = r; toast('Maintenance settings saved.'); render(); } else toast(r.error);
  } else return false;
  return true;
}

// --- staff and roles ---------------------------------------------------------------
const ROLE_RANK = { owner: 0, manager: 1, technician: 2, contractor: 3 };
function rolesICanGive() { return s.staff.roles.filter((r) => s.me.role === 'owner' || ROLE_RANK[r.key] > ROLE_RANK[s.me.role]); }
function canChange(p) { return p.email !== s.me.email && (s.me.role === 'owner' || ROLE_RANK[p.role] > ROLE_RANK[s.me.role]); }
function scopeText(scope) { return scope.length ? `Floor${scope.length === 1 ? '' : 's'} ${scope.join(', ')}` : 'Whole building'; }
function accessText(p) {
  if (p.status !== 'active') return 'Switched off';
  if (p.from && p.until) return `${dateText(p.from)} to ${dateText(p.until)}`;
  if (p.until) return `Until ${dateText(p.until)}`;
  if (p.from) return `From ${dateText(p.from)}`;
  return 'Active';
}

async function staffPage() {
  $('title').textContent = 'Staff';
  if (!s.staff) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    const r = await api('GET', '/api/staff');
    if (!r.ok) { $('page').innerHTML = `<p class="lede">${esc(r.error || "Staff couldn't be loaded.")}</p>`; return; }
    s.staff = r;
  }
  if (route().page !== 'staff') return;
  const st = s.staff;
  const owner = s.me.role === 'owner';
  const groups = [...new Set(st.rights.map((r) => r.group))];
  $('page').innerHTML = `<p class="lede">Everyone has their own account. What they can do comes from their role; their floors limit where. Contractors only see the flats of the jobs they're given, between their dates.</p>
    <div class="toolbar toolbar--head"><button type="button" class="btn btn--gold" data-act="staff-add">${ico('plus')}Add someone</button></div>
    <div class="table-wrap"><table class="table staff-table"><thead><tr><th scope="col">Name</th><th scope="col">Role</th><th scope="col">Floors</th><th scope="col">Access</th><th scope="col">Last signed in</th><th scope="col"><span class="sr">Change</span></th></tr></thead><tbody>
      ${st.people.map((p) => `<tr class="${p.status !== 'active' ? 'is-off' : ''}">
        <td><div class="person"><span class="avatar avatar--sm" aria-hidden="true">${esc(initials(p.name))}</span><div><span class="person__name">${esc(p.name)}</span>${p.company ? ` · ${esc(p.company)}` : ''}<span class="person__sub">${esc(p.email)}</span></div></div></td>
        <td>${esc(p.role_label)}</td><td>${esc(scopeText(p.scope))}</td>
        <td>${esc(accessText(p))}${p.access && p.status === 'active' ? `<div class="muted small">${esc(p.access)}</div>` : ''}</td>
        <td>${p.last ? esc(when(p.last)) : 'Never'}</td>
        <td>${canChange(p) ? `<button type="button" class="link" data-act="staff-edit" data-email="${esc(p.email)}" aria-label="Change ${esc(p.name)}'s account">Change</button>` : p.email === s.me.email ? '<span class="muted small">You</span>' : ''}</td></tr>`).join('')}
    </tbody></table></div>
    <section class="card settings-card roles-card" aria-labelledby="s-roles"><h2 id="s-roles">What each role can do</h2>
      <p class="note">${owner ? 'Tick what each role can do. Luxeia\'s own role always has everything.' : 'Only Luxeia can change these.'}</p>
      <div class="table-wrap"><table class="table matrix"><thead><tr><th scope="col">Can</th>${st.roles.map((r) => `<th scope="col">${esc(r.label)}</th>`).join('')}</tr></thead><tbody>
        ${groups.map((g) => `<tr class="matrix__group"><th colspan="${st.roles.length + 1}" scope="colgroup">${esc(g)}</th></tr>${st.rights.filter((x) => x.group === g).map((x) => `<tr><td>${esc(x.label)}</td>${st.roles.map((r) => `<td class="matrix__cell"><input type="checkbox" data-role="${r.key}" data-right="${x.key}" aria-label="${esc(r.label)}: ${esc(x.label)}"${r.rights.includes(x.key) ? ' checked' : ''}${!owner || r.fixed ? ' disabled' : ''}></td>`).join('')}</tr>`).join('')}`).join('')}
      </tbody></table></div>
      ${owner ? '<div class="actions"><button type="button" class="btn btn--gold" data-act="roles-save">Save what each role can do</button></div>' : ''}
    </section>`;
}

function floorsField(scope) {
  return { html: `<fieldset class="field"><legend>Floors (none ticked: the whole building)</legend><div class="floor-checks">${s.staff.floors.map((f) => `<label class="check"><input type="checkbox" name="scope" value="${esc(f)}" data-multi${scope.includes(f) ? ' checked' : ''}> Floor ${esc(f)}</label>`).join('')}</div></fieldset>` };
}

async function staffDialog(p) {
  const st = s.staff;
  const phones = Object.entries(st.phones);
  const fields = [
    { name: 'name', label: 'Name', value: p ? p.name : '' },
    ...(p ? [] : [{ name: 'email', label: 'Email (they sign in with it)', type: 'email', value: '' }]),
    { name: 'role', label: 'What they do', options: rolesICanGive().map((r) => ({ value: r.key, label: `${r.label}: ${r.about}` })), value: p ? p.role : 'technician' },
    floorsField(p ? p.scope : []),
    { name: 'company', label: 'Company (for contractors)', value: p ? p.company : '' },
    { name: 'from', label: 'Access from (optional)', type: 'date', value: p ? p.from : '' },
    { name: 'until', label: 'Access until (needed for contractors)', type: 'date', value: p ? p.until : '' },
    { name: 'phone', label: 'Their phone, to be told about jobs given to them', options: [{ value: '', label: phones.length ? 'None' : 'No phones signed in to the facilities NUC yet' }, ...phones.map(([id, name]) => ({ value: id, label: name }))], value: p ? p.phone : '' },
  ];
  if (p) fields.push({ html: `<div class="dialog__more"><button type="button" class="link" id="staff-reset">Give them a new temporary password</button>
      <button type="button" class="link" id="staff-toggle">${p.status === 'active' ? 'Switch their account off' : 'Switch their account back on'}</button>
      <button type="button" class="link link--red" id="staff-remove">Remove their account</button></div>` });
  const pr = ask({ title: p ? `${p.name}'s account` : 'Add someone', fields, ok: p ? 'Save' : 'Add them',
    check: (x) => (!x.name.trim() ? 'Give their name.' : x.role === 'contractor' && !x.until ? 'Give the date a contractor\'s access ends.' : '') });
  if (p) {
    $('staff-reset').onclick = async () => {
      $('dialog').close();
      const r = await api('POST', `/api/staff/${encodeURIComponent(p.email)}/password`);
      if (r.ok) showPassword(p.name, r.password); else toast(r.error);
    };
    $('staff-toggle').onclick = async () => {
      $('dialog').close();
      const r = await api('PUT', `/api/staff/${encodeURIComponent(p.email)}`, { status: p.status === 'active' ? 'suspended' : 'active' });
      if (r.ok) { s.staff = r; toast(p.status === 'active' ? `${p.name}'s account is switched off. They're signed out at once.` : `${p.name} can sign in again.`); render(); } else toast(r.error);
    };
    $('staff-remove').onclick = async () => {
      $('dialog').close();
      const sure = await ask({ title: `Remove ${p.name}'s account?`, fields: [{ html: '<p class="note">They\'re signed out at once and can\'t sign in again. What they did stays in the log. To stop them for a while, switch the account off instead.</p>' }], ok: 'Remove it', danger: true });
      if (!sure) return;
      const r = await api('DELETE', `/api/staff/${encodeURIComponent(p.email)}`);
      if (r.ok) { s.staff = r; toast(`${p.name}'s account is removed.`); render(); } else toast(r.error);
    };
  }
  const v = await pr;
  if (!v) return;
  const r = await api(p ? 'PUT' : 'POST', p ? `/api/staff/${encodeURIComponent(p.email)}` : '/api/staff', v);
  if (!r.ok) { toast(r.error || "That couldn't be saved."); return; }
  s.staff = r;
  render();
  if (p) toast(`${r.person.name}'s account is saved.`); else showPassword(r.person.name, r.password);
}

function showPassword(name, password) {
  ask({ title: `${name}'s temporary password`, ok: 'Done', noCancel: true,
    fields: [{ html: `<p class="temp-pass" aria-label="Temporary password">${esc(password)}</p><p class="note">Give it to them yourself. They choose their own password the first time they sign in. It isn't shown again.</p>` }] });
}

async function changePassword(forced = false) {
  const v = await ask({ title: forced ? 'Choose your own password' : 'Change your password', ok: 'Save it', noCancel: forced,
    fields: [...(forced ? [{ html: '<p class="note">You signed in with a temporary password. Choose one only you know (at least 10 characters).</p>' }] : []),
      { name: 'old', label: forced ? 'The temporary password' : 'Your current password', type: 'password', auto: 'current-password' },
      { name: 'new', label: 'Your new password', type: 'password', auto: 'new-password' },
      { name: 'again', label: 'The new password again', type: 'password', auto: 'new-password' }],
    check: (x) => (x.new.length < 10 ? 'Choose a password of at least 10 characters.' : x.new !== x.again ? 'The two new passwords don\'t match.' : '') });
  if (!v) return;
  const r = await api('PUT', '/api/me/password', { old: v.old, new: v.new });
  if (!r.ok) { toast(r.error); if (forced) changePassword(true); return; }
  s.me = r.me;
  toast('Your password is changed.');
}

function morePage() {
  $('title').textContent = 'More';
  const items = [...document.querySelectorAll('.nav__item--wide')].filter((a) => !a.hidden);
  $('page').innerHTML = `<div class="card more">${items.map((a) => `<a class="more__item" href="${a.getAttribute('href')}">${ico((PLACES[a.dataset.page] || [])[1] || 'layers')}${esc(a.textContent.trim())}</a>`).join('')}</div>
    <div class="card more"><p class="note">Signed in as <strong>${esc(s.me.name)}</strong> · ${esc(s.me.role_label)}${s.me.scope.length ? ` · ${esc(scopeText(s.me.scope))}` : ''}</p>
      <button type="button" class="more__item" data-act="change-password">Change your password</button>
      <button type="button" class="more__item" data-act="sign-out">Sign out</button></div>`;
}

function jobsSettingsCard() {
  if (!s.j || !can('settings')) return '';
  const set = s.j.settings;
  return `<section class="card settings-card" aria-labelledby="g-jobs"><h2 id="g-jobs">Jobs</h2>
    <p class="note">How long each kind of job has when no date is given, and which alerts raise a job by themselves once they've lasted a while.</p>
    ${Object.entries(s.j.priorities).map(([k, v]) => `<label class="setting" for="due-${k}"><span class="setting__label">${esc(v)}</span><span class="unit"><input id="due-${k}" data-due="${k}" type="number" min="0.5" max="8760" step="0.5" value="${set.due_hours[k]}"><span>hours</span></span></label>`).join('')}
    <div class="table-wrap"><table class="table rules"><thead><tr><th>Alert</th><th>Raise a job</th><th>Once it has lasted</th><th>How urgent</th></tr></thead><tbody>
      ${Object.entries(set.auto).map(([k, r]) => `<tr data-auto="${esc(k)}"><td class="rules__name">${esc(s.j.auto_names[k] || k)}</td>
        <td><span class="m-label" aria-hidden="true">Raise a job</span><input type="checkbox" data-f="on" aria-label="Raise a job for ${esc(s.j.auto_names[k])}"${r.on ? ' checked' : ''}></td>
        <td><span class="m-label" aria-hidden="true">Once it has lasted</span><span class="unit"><input type="number" data-f="after" min="0" max="1440" step="0.5" value="${r.after}" aria-label="Hours ${esc(s.j.auto_names[k])} lasts first"><span>hours</span></span></td>
        <td><span class="m-label" aria-hidden="true">How urgent</span><select data-f="priority" aria-label="How urgent a job for ${esc(s.j.auto_names[k])} is">${Object.entries(s.j.priorities).map(([p, l]) => `<option value="${p}"${p === r.priority ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select></td></tr>`).join('')}
    </tbody></table></div>
    <div class="actions"><button type="button" class="btn btn--gold" data-act="save-jobs-settings">Save job settings</button></div></section>`;
}

async function jobsClick(act, el) {
  const id = route().id;
  const j = s.j && s.j.jobs.find((x) => x.id === id);
  if (act === 'jobs-filter') { s.jfilter = el.dataset.f; render(); return true; }
  if (act === 'job-new') { await jobDialog(null, { where: el.dataset.where }); return true; }
  if (act === 'job-from-alert') {
    const a = s.b.alerts.find((x) => x.key === el.dataset.key);
    if (a) await jobDialog(null, { where: `flat:${a.flat}`, title: `${a.text}`, detail: a.do, source: 'alert', priority: a.level === 'red' ? 'P1' : 'P2', alert_key: a.key });
    return true;
  }
  if (act === 'change-password') { changePassword(); return true; }
  if (act === 'sign-out') { await api('POST', '/api/sign-out'); signedOut(); return true; }
  if (act === 'staff-add') { staffDialog(null); return true; }
  if (act === 'staff-edit') { staffDialog(s.staff.people.find((p) => p.email === el.dataset.email)); return true; }
  if (act === 'roles-save') {
    for (const role of s.staff.roles.filter((r) => !r.fixed)) {
      const rights = [...document.querySelectorAll(`input[data-role="${role.key}"]:checked`)].map((x) => x.dataset.right);
      const r = await api('PUT', `/api/roles/${role.key}`, { rights });
      if (!r.ok) { toast(r.error); return true; }
      s.staff = r;
    }
    toast('Saved. It counts from each person\'s next click.');
    render();
    return true;
  }
  if (act === 'save-jobs-settings') {
    const due_hours = Object.fromEntries([...document.querySelectorAll('[data-due]')].map((x) => [x.dataset.due, parseFloat(x.value)]));
    const auto = {};
    for (const row of document.querySelectorAll('tr[data-auto]')) {
      const f = (n) => row.querySelector(`[data-f="${n}"]`);
      auto[row.dataset.auto] = { on: f('on').checked, after: parseFloat(f('after').value || '0'), priority: f('priority').value };
    }
    const r = await api('PUT', '/api/jobs-settings', { due_hours, auto });
    if (r.ok) { s.j = r; toast('Job settings saved.'); render(); } else toast(r.error);
    return true;
  }
  if (!j) return act.startsWith('job-');
  if (act === 'job-start') await jobUpdate(j, { status: 'in_progress' }, `${j.id} started. Everyone can see you're on it.`);
  else if (act === 'job-wait') {
    const v = await ask({ title: `What is ${j.id} waiting for?`, fields: [{ name: 'text', label: 'Waiting for (parts, access, a decision)', textarea: true, rows: 2 }], ok: 'Save' });
    if (!v) return true;
    if (v.text.trim()) await api('POST', `/api/jobs/${j.id}/notes`, { text: `Waiting: ${v.text.trim()}` });
    await jobUpdate(j, { status: 'waiting' }, `${j.id} is waiting.`);
  } else if (act === 'job-done') {
    const v = await ask({ title: `Is ${j.id} done?`, fields: [{ name: 'text', label: 'What was done (for the log)', textarea: true, rows: 3 }], ok: 'It\'s done', check: (x) => (x.text.trim() ? '' : 'Say what was done, for the log.') });
    if (!v) return true;
    await api('POST', `/api/jobs/${j.id}/notes`, { text: v.text.trim() });
    await jobUpdate(j, { status: 'done' }, `${j.id} is done. Thank you.`);
  } else if (act === 'job-give') {
    const v = await ask({ title: `Give ${j.id} to`, fields: [{ name: 'assignee', label: 'Who', options: workerOptions(j.flat ? `flat:${j.flat}` : j.floor ? `floor:${j.floor}` : 'building'), value: j.assignee }], ok: 'Give it to them' });
    if (v) await jobUpdate(j, { assignee: v.assignee }, v.assignee ? `${j.id} given out. They can see it now${s.j.workers.find((w) => w.email === v.assignee) ? '' : ''}.` : `${j.id} isn't given to anyone now.`);
  } else if (act === 'job-edit') await jobDialog(j);
  else if (act === 'job-cancel') {
    const v = await ask({ title: `Cancel ${j.id}?`, fields: [{ name: 'text', label: 'Why (for the log)', textarea: true, rows: 2 }], ok: 'Cancel the job', danger: true, check: (x) => (x.text.trim() ? '' : 'Say why, for the log.') });
    if (!v) return true;
    await api('POST', `/api/jobs/${j.id}/notes`, { text: `Cancelled: ${v.text.trim()}` });
    await jobUpdate(j, { status: 'cancelled' }, `${j.id} is cancelled.`);
  } else if (act === 'job-reopen') await jobUpdate(j, { status: j.assignee ? 'assigned' : 'open' }, `${j.id} is open again.`);
  else if (act === 'job-note') {
    const text = $('job-note').value.trim();
    if (!text) { $('job-note').focus(); toast('Write the note first.'); return true; }
    const r = await api('POST', `/api/jobs/${j.id}/notes`, { text });
    if (r.ok) { s.j = r; toast('Note added.'); render(); } else toast(r.error);
  } else return false;
  return true;
}

// --- actions -----------------------------------------------------------------------
document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]');
  if (!el || !s.b) return;
  const act = el.dataset.act;
  if (act.startsWith('report-') && reportsClick(act, el)) return;
  if (await jobsClick(act, el)) return;
  if (act.startsWith('mt-') && await maintenanceClick(act, el)) return;
  if (act.startsWith('t-') && await tenanciesClick(act)) return;
  if (act.startsWith('msg-') && await messagesClick(act, el)) return;
  if (act.startsWith('cm-') && await commissionClick(act, el)) return;
  if (act.startsWith('pol-') && act !== 'pol-toggle' && await policiesClick(act, el)) return;
  if (act === 'dev-filter') { s.devf = el.dataset.f; render(); return; }
  if (act === 'sup-send') { await supportSend(); return; }
  if (act === 'sup-retry') { await supportSend(el.dataset.id); return; }
  if (act === 'log-clear') { s.logf = {}; s.logLoaded = false; render(); return; }
  if (await alertsClick(act, el)) return;
  if (act === 'floor-mm') {
    const f = s.b.floors.find((x) => x.id === el.dataset.floor);
    const end = floorInMaintenance(f);
    let body = { action: end ? 'end' : 'start' };
    if (!end) {
      const v = await maintenanceDialog(`Floor ${f.id}: maintenance mode`);
      if (!v) return;
      body = { ...body, hours: Number(v.hours), reason: v.reason };
    } else if (!await ask({ title: `End floor ${f.id}'s maintenance mode?`, ok: 'End it', fields: [{ html: '<p class="note">The building puts its own settings back in every flat on the floor. A flat put in maintenance mode on its own stays in it.</p>' }] })) return;
    const r = await api('POST', `/api/floors/${encodeURIComponent(f.id)}/maintenance`, body);
    toast(!r.ok ? (r.error || "That didn't work.") : r.failed && r.failed.length ? `Done, except flats ${r.failed.join(', ')}: try those again.` : end ? `Floor ${f.id} is out of maintenance mode.` : `Floor ${f.id} is in maintenance mode.`);
    return;
  }
  const fid = route().id;
  const st = s.b.flats[fid];
  if (act === 'mm-start' || act === 'mm-extend') {
    const v = await maintenanceDialog(act === 'mm-start' ? `Flat ${fid}: maintenance mode` : `Extend flat ${fid}'s maintenance mode`, act === 'mm-extend');
    if (!v) return;
    const r = await command(fid, 'maintenance.start', { hours: Number(v.hours), reason: v.reason });
    if (r.ok) toast(act === 'mm-start' ? `Flat ${fid} is in maintenance mode.` : 'Extended.');
    return;
  }
  if (act === 'mm-end') {
    const r = await command(fid, 'maintenance.end', {});
    if (r.ok) toast(`Flat ${fid} is out of maintenance mode. The building puts its own settings back.`);
    return;
  }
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
  if (act === 'app-invite') {
    const t = (s.b.tenancies || []).find((x) => x.id === el.dataset.id);
    if (!t) return;
    const v = await ask({ title: `Send flat ${t.flat}'s tenant the app invite?`, fields: [{ html: `<p class="note">It goes to ${esc(t.email)}, with the link to the app. Check the email is right first: it can be sent 3 times a day.</p>` }], ok: 'Send it' });
    if (!v) return;
    const r = await api('POST', `/api/tenancies/${encodeURIComponent(t.id)}/invite`, {});
    if (r.ok) { s.b.tenant_app = { ...(s.b.tenant_app || {}), [t.id]: r.status }; toast(`The invite has been sent to ${t.email}.`); render(); }
    else toast(r.error || "That didn't work. Try again in a moment.");
    return;
  }
  if (act === 'app-signout') {
    const t = (s.b.tenancies || []).find((x) => x.id === el.dataset.id);
    if (!t) return;
    const v = await ask({ title: `Sign out every phone for flat ${t.flat}?`, fields: [{ html: '<p class="note">Every phone signed in to this tenancy is signed out at once. The tenant can sign in again with a code sent to their email. Use this for a lost or stolen phone.</p>' }, reasonField], ok: 'Sign them out', danger: true, check: needReason });
    if (!v) return;
    const r = await api('POST', `/api/tenancies/${encodeURIComponent(t.id)}/sign-out`, { reason: v.reason });
    if (r.ok) { s.b.tenant_app = { ...(s.b.tenant_app || {}), [t.id]: r.status }; toast(r.signed_out === 1 ? 'One phone has been signed out.' : `${r.signed_out} phones have been signed out.`); render(); }
    else toast(r.error || "That didn't work. Try again in a moment.");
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
  if (act === 'lockdown-start') { await startLockdown(Number(el.dataset.level)); return; }
  if (act === 'renew-keys') {
    const v = await ask({
      title: 'Renew every key?',
      fields: [{ html: '<p class="note">Every password and key between the NUCs, every student\'s phone and everyone\'s sign-in, including yours: you\'ll sign in again in a moment. The floors join again by themselves within a few minutes.</p><label class="check"><input type="checkbox" name="screens"> The flats\' screens too (each then shows a new set-up code to type in here: only if a screen\'s key may have got out)</label>' }],
      ok: 'Renew every key', danger: true,
    });
    if (!v) return;
    const screens = !!document.querySelector('#dialog-body input[name="screens"]:checked');
    const r = await api('POST', '/api/security/renew', { screens });
    if (!r.ok) { toast(r.error || "That didn't work."); return; }
    toast('Renewing every key. Sign in again in a moment.');
    setTimeout(() => location.reload(), 6000);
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
    for (const row of document.querySelectorAll('tr[data-esc]')) {
      const f = (n) => row.querySelector(`[data-f="${n}"]`);
      Object.assign(rules[row.dataset.esc], { escalate_to: [f('escalate_to').value], escalate: parseInt(f('escalate').value || '0', 10),
        luxeia: parseInt(f('luxeia').value || '0', 10), auto: f('auto') ? parseInt(f('auto').value || '0', 10) : 0 });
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
    if (st.water && st.water.leak) { toast('The sensor under the shower is still wet. Dry it first.'); return; }
    const v = await ask({ title: `Turn flat ${fid}'s water back on?`, fields: [{ html: '<p class="note">Check the shower tray is dry and nothing is leaking first.</p>' }, reasonField], ok: 'Turn it back on', check: needReason });
    if (v) {
      const r = await command(fid, 'water.reopen', { reason: v.reason }, `${fid}:water`);
      if (r.ok) toast(`Flat ${fid}'s water is turning back on.`);
    }
  } else if (act === 'leak-clear') {
    if (st.water && st.water.leak) { toast('The sensor under the shower is still wet. Dry it first.'); return; }
    const v = await ask({ title: `Clear flat ${fid}'s leak alert?`, fields: [{ html: '<p class="note">This flat has no water valve. Check the shower tray is dry and nothing is leaking first.</p>' }, reasonField], ok: 'Clear it', check: needReason });
    if (v) {
      const r = await command(fid, 'water.reopen', { reason: v.reason }, `${fid}:water`);
      if (r.ok) toast(`Flat ${fid}'s leak alert is cleared.`);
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
  } else if (act === 'air-purge') {
    // A rapid air change (heat, odours, fumes) for a while: it stops by itself
    const r = await command(fid, 'ventilation.purge', { minutes: st.ventilation.purge_minutes || 20 }, `${fid}:air`);
    if (r.ok) toast(`Purging flat ${fid}'s air for ${st.ventilation.purge_minutes || 20} minutes. It stops by itself.`);
  } else if (act === 'away-end') {
    const r = await command(fid, 'away.end', { reason: 'Ended from the facilities app' }, `${fid}:away`);
    if (r.ok) toast(`Going away ended for flat ${fid}: its usual settings are back.`);
  } else if (act === 'towel-on' || act === 'towel-more' || act === 'towel-off') {
    await command(fid, { 'towel-on': 'towel_rail.on', 'towel-more': 'towel_rail.more', 'towel-off': 'towel_rail.off' }[act], {}, `${fid}:towel`);
  } else if (act === 'air-purge-stop') {
    await command(fid, 'ventilation.cancel_purge', {}, `${fid}:air`);
  } else if (act === 'air-bypass') {
    const b = st.ventilation.bypass || {};
    const v = await ask({ title: `Flat ${fid}'s summer bypass`, fields: [
      { html: '<p class="note">Open, incoming air goes around the heat exchanger, so warm air indoors doesn\'t warm the cooler air coming in: for warm weather. Closed, the heat is kept.</p>' },
      { name: 'set', label: 'The bypass', options: [{ value: 'open', label: 'Open' }, { value: 'closed', label: 'Closed' }, { value: 'building', label: 'Leave it to the building\'s setting' }],
        value: b.set === 'open' || b.set === 'closed' ? b.set : 'building' }, reasonField], check: needReason });
    if (v) await command(fid, 'ventilation.bypass', { open: v.set === 'open' ? true : v.set === 'closed' ? false : null, reason: v.reason }, `${fid}:air`);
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
  $('first').hidden = true;
  $('signin').hidden = false;
}

// While the building has no accounts, the app opens on "Set up the first account" instead
async function firstOrSignIn() {
  const f = await api('GET', '/api/first-account');
  if (!(f.ok && f.needed)) return signedOut();
  $('shell').hidden = true;
  $('signin').hidden = true;
  $('first').hidden = false;
  $('first-about').textContent = `${f.building}: this is Luxeia's own account. Everyone else is added on the Staff page afterwards.`;
  if (!f.code_set) {
    $('first-code-help').textContent = "No first account code has reached this add-on yet. On Luxeia's admin page, open Buildings, find this building and choose Make a first account code. It arrives here within 15 minutes, or at once if you restart the add-on in Home Assistant; then reload this page.";
    $('first-code-help').classList.add('field-help--warn');
  }
}

function signedIn(me) {
  s.me = me;
  $('me-name').textContent = me.name;
  $('me-avatar').textContent = initials(me.name);
  $('me-role').textContent = `${me.role_label}${me.scope.length ? ` · ${scopeText(me.scope)}` : ''}`;
  s.staff = null; s.j = null; s.jfilter = ''; s.m = null; s.msgs = null; s.importPreview = null; s.pol = null; s.dev = null; s.sup = null; s.cm = null; s.cmFlat = null; s.power = null; s.logf = {};
  $('signin').hidden = true;
  $('first').hidden = true;
  $('shell').hidden = false;
  if (!location.hash) location.replace(can('view') ? '#/alerts' : '#/jobs');
  connect();
  render();
  if (me.must_change) changePassword(true);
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

$('first-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = Object.fromEntries(new FormData(e.target));
  const err = $('first-error');
  if (!f.code.trim()) { err.textContent = 'Type the first account code.'; return; }
  if (!f.name.trim()) { err.textContent = 'Give your name.'; return; }
  if (!f.email.includes('@')) { err.textContent = 'Give your email address.'; return; }
  if (f.password.length < 10) { err.textContent = 'Choose a password of at least 10 characters.'; return; }
  if (f.password !== f.again) { err.textContent = "The two passwords don't match."; return; }
  const btn = e.target.querySelector('button');
  btn.classList.add('is-busy');
  const r = await api('POST', '/api/first-account', { code: f.code, name: f.name, email: f.email, password: f.password });
  btn.classList.remove('is-busy');
  if (!r.ok) {
    err.textContent = r.error || "That didn't work. Try again in a moment.";
    if (r.status === 409) setTimeout(signedOut, 2500);  // someone else has just set it up
    return;
  }
  err.textContent = '';
  e.target.reset();
  signedIn(r.me);
  toast('Your account is set up. Add the facilities manager on the Staff page.');
});

// Pages that draw after loading (Staff, Settings…) get their icons too
let decorating = 0;
new MutationObserver(() => { cancelAnimationFrame(decorating); decorating = requestAnimationFrame(() => decorate($('page'))); })
  .observe($('page'), { childList: true, subtree: true });
$('sign-out').addEventListener('click', async () => { await api('POST', '/api/sign-out'); signedOut(); });
// The top bar's find box: a flat's number opens the flat, a job's number the job
$('find').addEventListener('submit', (e) => {
  e.preventDefault();
  const q = $('find-q').value.trim();
  if (!q || !s.b) return;
  const flat = Object.keys(s.b.flats).concat(...s.b.floors.map((f) => f.flats)).find((f) => f.toLowerCase() === q.toLowerCase().replace(/^flat\s*/, ''));
  const num = (q.match(/^(?:job[-\s]*)?(\d{1,6})$/i) || [])[1];
  const job = s.j && num ? s.j.jobs.find((j) => Number(j.id.replace(/\D/g, '')) === Number(num)) : null;
  if (flat) location.hash = `#/flat/${encodeURIComponent(flat)}`;
  else if (job && /job/i.test(q)) location.hash = jobLink(job);
  else if (job && !flat) location.hash = jobLink(job);
  else { toast(`No flat or job called “${q}” here.`); return; }
  $('find-q').value = '';
  $('find-q').blur();
});
$('change-password').addEventListener('click', () => changePassword());
document.addEventListener('change', (e) => { const el = e.target.closest('[data-act="pol-toggle"]'); if (el) policyToggle(el); const t = e.target.closest('[data-act="cm-tick"]'); if (t) commissionClick('cm-tick', t); });
window.addEventListener('hashchange', () => { reportsReset(); if (route().page === 'staff') s.staff = null; if (route().page === 'maintenance') s.m = null; if (route().page === 'messages') s.msgs = null; if (route().page === 'policies') s.pol = null; if (route().page === 'commissioning') s.cm = null; if (route().page === 'commission') s.cmFlat = null; if (route().page === 'devices') s.dev = null; if (route().page === 'support') s.sup = null; if (route().page === 'flats') loadPower(true); render(); $('page').focus({ preventScroll: true }); window.scrollTo(0, 0); });
setInterval(() => { if (s.me) render(); }, 30000);

// On the plain address (not encrypted): when the building has its encrypted address and this
// computer can reach it, go there, so nobody types a password on the plain one. If it can't
// (the internet's down, so its name can't be looked up), say so calmly and carry on here.
async function toEncrypted() {
  if (location.protocol !== 'http:') return false;
  const r = await api('GET', '/api/secure');
  if (!r.ok || !r.url) return false;
  const ctl = new AbortController();
  const stop = setTimeout(() => ctl.abort(), 4000);
  try {
    await fetch(`${r.url}/api/secure`, { mode: 'no-cors', cache: 'no-store', signal: ctl.signal });
    location.replace(`${r.url}/${location.hash}`);
    return true;
  } catch {
    const note = $('plain-note');
    note.textContent = '';
    note.append('This connection isn’t encrypted. The encrypted address (', Object.assign(document.createElement('a'), { href: `${r.url}/`, textContent: r.url.replace('https://', '') }),
      ') can’t be reached from here just now, often because the building’s internet is down.');
    note.hidden = false;
    return false;
  } finally {
    clearTimeout(stop);
  }
}

(async () => {
  if (await toEncrypted()) return;
  const r = await api('GET', '/api/me');
  if (r.ok && r.me) signedIn(r.me); else firstOrSignIn();
})();
