// The facilities app (docs/apps.md › Facilities app): the whole building
// for the facilities team. Talks only to the site controller.

import { REPORT_TABS, reportsClick, reportsPage, reportsReset } from './reports.js';
import { WHATS_NEW, newer } from './whats-new.js';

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
  alerts: ['Today', 'bell'], flats: ['Today', 'building'], flat: ['Today', 'building', 'flats', 'Building'], pair: ['Today', 'building', 'flats', 'Building'],
  jobs: ['Work', 'wrench'], job: ['Work', 'wrench', 'jobs', 'Jobs'], maintenance: ['Work', 'calendar'], commissioning: ['Work', 'clipboard'],
  commission: ['Work', 'clipboard', 'commissioning', 'Commissioning'], tenancies: ['Residents', 'key'], messages: ['Residents', 'message'],
  control: ['Today', 'building', 'flats', 'Building'], devices: ['Building', 'cpu'], policies: ['Building', 'sliders'], reports: ['Building', 'chart'], log: ['Building', 'history'],
  staff: ['Team', 'users'], support: ['Team', 'help'], settings: ['Team', 'gear'], more: ['', 'more'],
  inspection: ['Work', 'wrench', 'jobs', 'Jobs'], account: ['You', 'user'],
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
  s.meta = Object.fromEntries(r.alerts.map((a) => [a.key, { snoozed: a.snoozed, escalated: a.escalated, luxeia: a.luxeia, auto: a.auto, plan: a.plan }]));
  showVersion(r.app);
  await loadJobs();
  render();
}

// The version and build of this page, and whether the controller now serves another (the owner, 23
// December 2026: "so I can track what is being loaded"): the page says so, with Reload now
const PAGE_BUILD = (document.querySelector('meta[name="luxeia-build"]') || {}).content || '';
const PAGE_VERSION = (document.querySelector('meta[name="luxeia-version"]') || {}).content || '';
function showVersion(app) {
  $('ver-number').textContent = PAGE_VERSION || '–';
  $('ver-build').textContent = PAGE_BUILD ? `Build ${PAGE_BUILD.slice(0, 6)}` : '';
  const stale = !!(app && app.build && PAGE_BUILD && app.build !== PAGE_BUILD);
  $('stale').hidden = !stale;
  if (stale) {
    $('stale-text').innerHTML = `<b>A newer version is ready.</b> This page is ${esc(PAGE_VERSION || 'older')}${app.version && app.version !== PAGE_VERSION ? `; the building is on ${esc(app.version)}` : ''}.`;
  }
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
    else if (m.type === 'model') { s.model3d = undefined; s.bk = undefined; if (route().page === 'flats') render(); }
    else if (m.type === 'bulk') { if (s.bk) { const i = s.bk.history.findIndex((h) => h.id === m.data.id); if (i >= 0) s.bk.history[i] = m.data; else s.bk.history.unshift(m.data); } }
    else if (m.type === 'flats') { clearTimeout(s.reloadTimer); s.reloadTimer = setTimeout(load, 300); }  // flats found in, or gone from, a floor's Home Assistant
    else if (m.type === 'tenant_app') s.b.tenant_app = { ...(s.b.tenant_app || {}), [m.data.tenancy]: m.data.status };
    else if (m.type === 'settings') s.settingsChanged = true;
    else if (m.type === 'jobs_cleared') loadJobs().then(() => soon());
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
    const typing = ['tenancies', 'log', 'settings', 'staff', 'maintenance', 'messages', 'support', 'devices', 'policies', 'commissioning', 'commission'].includes(route().page) || (['job', 'jobs'].includes(route().page) && m.type !== 'job');
    soon((!typing && !typingInPage()) || (m.type === 'log' && route().page === 'log' && !typingInPage()), true);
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
function time(d) { return new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: '2-digit', hourCycle: 'h12', timeZone: tz() }).format(d).replace(/\s/g, '').toLowerCase(); }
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
    $('dialog-body').innerHTML = fields.map((f) => f.html || `<label class="field"${f.onlyWhen ? ` data-only-when="${esc(f.onlyWhen[0])}" data-only-value="${esc(f.onlyWhen[1])}"` : ''}><span>${esc(f.label)}</span>${
      f.options ? `<select name="${f.name}">${f.options.map((o) => `<option value="${esc(o.value)}"${o.value === f.value ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select>`
      : f.textarea ? `<textarea name="${f.name}" rows="${f.rows || 4}" maxlength="2000">${esc(f.value ?? '')}</textarea>`
      : `<input name="${f.name}" type="${f.type || 'text'}" value="${esc(f.value ?? '')}"${f.step ? ` step="${f.step}"` : ''}${f.min != null ? ` min="${f.min}"` : ''}${f.max != null ? ` max="${f.max}"` : ''}${f.auto ? ` autocomplete="${f.auto}"` : ' autocomplete="off"'}>`}</label>`).join('');
    // A field shown only while another field has a value (the hours, for planned maintenance only)
    const follow = () => {
      for (const lab of $('dialog-body').querySelectorAll('[data-only-when]')) {
        const other = $('dialog-body').querySelector(`[name="${lab.dataset.onlyWhen}"]`);
        lab.hidden = !!other && other.value !== lab.dataset.onlyValue;
      }
    };
    $('dialog-body').onchange = follow;
    follow();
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
  // Done, but some of the flat's devices aren't answering: said, never passed off as reaching them
  else if (r.unreached && r.unreached.length) { toast(`Done, except ${r.unreached.join(', ')}: not answering, so not changed.`); r.toasted = true; }
  return r;
}

// --- pages -------------------------------------------------------------------------
function route() {
  // The page the app opens on is each person's choice (their account page), where they may see it
  const start = s.me && s.me.start && (s.me.start === 'jobs' || can('view')) ? s.me.start : can('view') ? 'flats' : 'jobs';
  const [, page = start, id] = location.hash.replace(/^#/, '').split('/');
  return { page, id: id ? decodeURIComponent(id) : '' };
}

// Opened by scanning a screen's QR code: #/pair/<floor>/<code>. Choose the flat, done.
function pairPage(floor, code) {
  $('title').textContent = 'Set up a screen';
  const f = s.b.floors.find((x) => x.id === floor);
  const shown = code.length === 6 ? `${code.slice(0, 3)}-${code.slice(3)}` : code;
  if (!f) { $('page').innerHTML = '<div class="card empty"><strong>That code is for a floor this building doesn\'t have</strong>Scan the screen\'s square again.</div>'; return; }
  // The building's live updates redraw the page: keep the flat they've chosen (the first in the list
  // once took its place, and the screen was set up for the wrong flat)
  const was = $('pair-flat') && $('pair-flat').dataset.code === code ? $('pair-flat').value : '';
  $('page').innerHTML = `<div class="card pair-card">
      <p class="lede">The screen on floor ${esc(floor)} showing <strong class="code">${esc(shown)}</strong></p>
      <label class="field"><span>Which flat is it in?</span><select id="pair-flat" data-code="${esc(code)}">${f.flats.map((x) => `<option value="${esc(x)}"${x === was ? ' selected' : ''}>Flat ${esc(x)}</option>`).join('')}</select></label>
      <button type="button" class="btn btn--gold btn--wide" data-act="pair-go" data-code="${esc(code)}">Set up this screen</button>
      <p class="note">The flat's old screen, if it had one, stops at once.</p>
    </div>`;
}

// Redrawing the page replaces what's on it, so it waits for the person (the owner, 22 December 2026:
// the page scrolled by itself, clicks needed several tries and typing jumped back to the start, as
// every flat's live update redrew it several times a second): never while a button or finger is down
// or just after scrolling, and live updates (live = true) at most every LIVE_MS
const LIVE_MS = 2000;
function soon(full = true, live = false) {
  s.fullRender = s.fullRender || full;
  clearTimeout(s.renderTimer);
  const since = Date.now() - (s.lastRender || 0);
  const go = () => {
    if (s.pressing || Date.now() - (s.scrolledAt || 0) < 450) { s.renderTimer = setTimeout(go, 150); return; }
    const f = s.fullRender;
    s.fullRender = false;
    s.lastRender = Date.now();
    render(f);
  };
  s.renderTimer = setTimeout(go, live ? Math.max(60, LIVE_MS - since) : 60);
}
// A text box in the page being typed in: live updates leave the page alone
function typingInPage() {
  const a = document.activeElement;
  return Boolean(a && $('page').contains(a) && (a.tagName === 'TEXTAREA' || a.tagName === 'SELECT' || (a.tagName === 'INPUT' && !['button', 'checkbox', 'radio', 'submit', 'range'].includes(a.type))));
}
document.addEventListener('pointerdown', () => { s.pressing = true; }, true);
for (const ev of ['pointerup', 'pointercancel']) document.addEventListener(ev, () => { s.pressing = false; }, true);
window.addEventListener('blur', () => { s.pressing = false; });
for (const ev of ['wheel', 'touchmove']) document.addEventListener(ev, () => { s.scrolledAt = Date.now(); }, { capture: true, passive: true });
document.addEventListener('scroll', () => { s.scrolledAt = Date.now(); }, { capture: true, passive: true });

// Pages with parts open beneath their menu item while you're on them (the owner, 23 December 2026)
function navParts(page, id) {
  const parts = {
    flats: [['#/flats', 'Floor plans', page === 'flats' && id !== '3d'], s.model3d && ['#/flats/3d', 'In 3D', page === 'flats' && id === '3d'],
      can('control') && can('view') && ['#/control', 'Control many flats', page === 'control']],
    reports: REPORT_TABS.map(([k, label], i) => [`#/reports/${k}`, label, page === 'reports' && (id || 'overview') === k]),
    settings: (s.settingSections || []).map(([k, label]) => [`#/settings/${encodeURIComponent(k)}`, label, page === 'settings' && (id || s.settingWant) === k]),
  };
  const openOn = { flats: ['flats', 'flat', 'control'], reports: ['reports'], settings: ['settings'] };
  for (const [key, list] of Object.entries(parts)) {
    const item = document.querySelector(`.nav__item[data-page="${key}"]`);
    if (!item) continue;
    const shown = list.filter(Boolean);
    const open = openOn[key].includes(page) && shown.length > 1 && !item.hidden;
    let more = item.querySelector('.nav__more');
    if (!more && shown.length > 1) { more = document.createElement('span'); more.className = 'nav__more'; more.setAttribute('aria-hidden', 'true'); item.appendChild(more); }
    if (more) more.innerHTML = `<svg class="ico" aria-hidden="true"><use href="#i-chev-${open ? 'down' : 'right'}"/></svg>`;
    let box = item.nextElementSibling && item.nextElementSibling.classList.contains('nav__parts') ? item.nextElementSibling : null;
    if (!open) { if (box) box.remove(); item.removeAttribute('aria-expanded'); continue; }
    if (more) item.setAttribute('aria-expanded', 'true');
    const html = shown.map(([href, label, on]) => `<a href="${esc(href)}"${on ? ' class="is-on" aria-current="page"' : ''}>${esc(label)}</a>`).join('');
    if (!box) { box = document.createElement('div'); box.className = 'nav__parts'; item.after(box); }
    if (box.innerHTML !== html) box.innerHTML = html;
  }
}

function render(full = true) {
  if (!s.me) return;
  const { page, id } = route();
  for (const a of document.querySelectorAll('.nav__item')) {
    if (a.dataset.need) a.hidden = !a.dataset.need.split(' ').some(can);
    const cur = a.dataset.page === page || (page === 'flat' && a.dataset.page === 'flats') || ((page === 'job' || page === 'inspection') && a.dataset.page === 'jobs') || (page === 'commission' && a.dataset.page === 'commissioning');
    a.classList.toggle('is-current', cur);
    if (cur) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  navParts(page, id);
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
  $('back').hidden = page !== 'flat' && page !== 'job' && page !== 'commission' && page !== 'inspection';
  const insJob = page === 'inspection' && s.ins && s.ins.id === id ? s.ins.job : '';
  $('back').href = page === 'job' ? '#/jobs' : page === 'inspection' ? (insJob ? `#/job/${encodeURIComponent(insJob)}` : '#/jobs') : page === 'commission' ? '#/commissioning' : '#/flats';
  $('back').setAttribute('aria-label', page === 'job' || page === 'inspection' ? 'Back to the job' : page === 'commission' ? 'Back to commissioning' : 'Back to all flats');
  if (!s.b) { $('title').textContent = 'Opening…'; $('page').innerHTML = ''; return; }
  if (!full) return;
  $('page-actions').replaceChildren();
  $('page').classList.toggle('v2', V2.has(page));
  const keepFocus = document.activeElement && document.activeElement.id;
  // …and where the cursor was in it, so typing carries on where it was
  const caret = keepFocus && typeof document.activeElement.selectionStart === 'number'
    ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
  // Lists that scroll keep their place when the page is drawn again (a live update every few
  // seconds sent them back to the top: the owner, 21 December 2026)
  const scrolled = location.hash === s.lastHash ? scrollPlaces() : [];
  s.lastHash = location.hash;
  if (page === 'flats') flatsPage();
  else if (page === 'flat') flatPage(id);
  else if (page === 'tenancies') tenanciesPage();
  else if (page === 'log') logPage();
  else if (page === 'reports') reportsPage(REPORTS);
  else if (page === 'settings') settingsPage();
  else if (page === 'jobs') jobsPage();
  else if (page === 'job') jobPage(id);
  else if (page === 'inspection') inspectionPage(id);
  else if (page === 'staff') staffPage();
  else if (page === 'maintenance') maintenancePage();
  else if (page === 'messages') messagesPage();
  else if (page === 'policies') policiesPage();
  else if (page === 'commissioning') commissioningPage();
  else if (page === 'commission') commissionFlatPage(id);
  else if (page === 'devices') devicesPage();
  else if (page === 'control') controlPage();
  else if (page === 'support') supportPage();
  else if (page === 'more') morePage();
  else if (page === 'account') accountPage();
  else if (page === 'pair') pairPage(id, location.hash.split('/')[3] || '');
  else alertsPage();
  crumbs(page);
  decorate($('page'));
  // The new look's bars: their width from data-pct (the Content-Security-Policy allows no style="")
  for (const el of document.querySelectorAll('.v2 .meter i[data-pct]')) el.style.width = `${Math.max(0, Math.min(100, Number(el.dataset.pct)))}%`;
  for (const el of document.querySelectorAll('.v2 .tank i[data-pct]')) el.style.height = `${Math.max(0, Math.min(100, Number(el.dataset.pct)))}%`;
  fitSplits();
  if (keepFocus && $(keepFocus)) {
    const el = $(keepFocus);
    el.focus({ preventScroll: true });
    if (caret && typeof el.setSelectionRange === 'function') { try { el.setSelectionRange(caret[0], caret[1]); } catch { /* not a text box */ } }
  }
  restoreScroll(scrolled);
}

// Pages of a list and its detail (Alerts, Jobs, Maintenance, Commissioning) fit the window on a computer,
// their lists scrolling inside (the owner, 22 December 2026: they scrolled a little, pointlessly)
function fitSplits() {
  const strip = $('plain-note');
  document.documentElement.style.setProperty('--top-strip', `${strip && !strip.hidden ? strip.offsetHeight : 0}px`);
  const wide = matchMedia('(min-width: 1001px)').matches;
  // Alerts, Jobs and Commissioning; and Messages, Devices, the Log, Ask Luxeia and Maintenance (the owner,
  // 23 December 2026): each fills the window, its lists scrolling inside, unless it's one column on a narrow window
  for (const el of document.querySelectorAll('.v2 .split, .v2 .split--jobs, .v2 .split-cm, .v2 .split-msg, .v2 .split-dev, .v2 .split-sup, .v2 .log-card, .v2 .fit')) {
    const cols = getComputedStyle(el).display === 'grid' ? getComputedStyle(el).gridTemplateColumns.split(' ').length : 2;
    if (!wide || cols < 2 && !el.matches('.log-card, .fit')) { el.style.height = ''; continue; }
    const top = el.getBoundingClientRect().top + window.scrollY;
    const shell = document.querySelector('.main') || $('page');
    const below = parseFloat(getComputedStyle(shell).paddingBottom || 0) + 24;
    el.style.height = `${Math.max(300, Math.floor(window.innerHeight - top - below))}px`;
    // Whatever still runs past the window's foot (margins, the page's own padding) comes off it too
    const over = document.scrollingElement.scrollHeight - window.innerHeight;
    if (over > 0) el.style.height = `${Math.max(300, el.offsetHeight - over)}px`;
  }
}
window.addEventListener('resize', () => fitSplits());

// Where each scrolled list in the page is: by its class and its place among those with the same class
function scrollKey(el, all) {
  const cls = el.className && typeof el.className === 'string' ? el.className : el.tagName;
  const card = el.closest('[aria-labelledby]');
  const key = `${card ? card.getAttribute('aria-labelledby') : ''}|${cls}`;
  return `${key}|${all.filter((x) => x.key === key).length}`;
}
function scrollPlaces() {
  const out = [];
  const tagged = [];
  for (const el of [$('page'), ...$('page').querySelectorAll('*')]) {
    if (el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1) continue;
    const k = scrollKey(el, tagged);
    tagged.push({ key: k.slice(0, k.lastIndexOf('|')) });
    if (el.scrollTop || el.scrollLeft) out.push({ k, top: el.scrollTop, left: el.scrollLeft });
  }
  const doc = document.scrollingElement;
  if (doc && doc.scrollTop) out.push({ k: 'document', top: doc.scrollTop, left: 0 });
  return out;
}
function restoreScroll(places) {
  if (!places.length) return;
  const want = new Map(places.map((p) => [p.k, p]));
  const doc = want.get('document');
  if (doc && document.scrollingElement) document.scrollingElement.scrollTop = doc.top;
  const tagged = [];
  for (const el of [$('page'), ...$('page').querySelectorAll('*')]) {
    if (el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1) continue;
    const k = scrollKey(el, tagged);
    tagged.push({ key: k.slice(0, k.lastIndexOf('|')) });
    const p = want.get(k);
    if (p) { el.scrollTop = p.top; el.scrollLeft = p.left; }
  }
}

// The top bar: the menu group, the page it's under (if any) and this page
function crumbs(page) {
  const [group, icon, parent, parentName] = PLACES[page] || PLACES.alerts;
  const sep = '<svg class="ico crumbs__sep" aria-hidden="true"><use href="#i-chev-right"/></svg>';
  const here = $('title').textContent;
  const bname = s.b ? s.b.building.name : '';
  $('crumbs').innerHTML = `${ico(icon)}${bname ? `<span class="crumbs__building">${esc(bname)}</span>${sep}` : group ? `<span>${esc(group)}</span>${sep}` : ''}${parent ? `<a href="#/${parent}">${esc(parentName)}</a>${sep}` : ''}<span class="crumbs__here">${esc(here)}</span>`;
}

// What the reports page needs from the app
const REPORTS = {
  api, tz, today: todayISO,
  page: () => route().page,
  sub: () => route().id,
  navParts: () => navParts(route().page, route().id),
  buildingName: () => (s.b ? s.b.building.name : ''),
  setTitle: (t) => { $('title').textContent = t; crumbs('reports'); },
  setPage: (html) => { $('page').innerHTML = html; decorate($('page')); },
};

// The pages rebuilt to the approved UI kit (docs/ui-kit): their #page gets the class v2
const V2 = new Set(['account', 'inspection', 'control', 'flats', 'flat', 'alerts', 'jobs', 'job', 'maintenance', 'commissioning', 'commission', 'tenancies', 'messages', 'devices', 'policies', 'reports', 'log', 'staff', 'support', 'settings']);

const NO_MUTE = new Set(['leak', 'water_off', 'floor_offline', 'valve_offline', 'flood_unplugged', 'leak_guard', 'water_running']);
function escalationText(a) {
  const out = [];
  if (a.auto) out.push(`It acted by itself at ${time(new Date(a.auto * 1000))}`);
  if (a.luxeia) out.push(`Luxeia told at ${time(new Date(a.luxeia * 1000))}`);
  if (a.escalated) out.push(`More phones told at ${time(new Date(a.escalated * 1000))}`);
  return out.length ? `<div class="alert__esc">Nobody said they were on it: ${esc(out.join(' · '))}</div>` : '';
}

// The Alerts page (docs/ui-kit/alerts-light.html): open alerts on the left, the chosen one beside them
// with what to do and who's been told, snoozed and muted beneath
function alertWhere(a) { return `${a.flat ? `Flat ${a.flat} · ` : ''}Floor ${a.floor}${a.since ? ` · ${ago(a.since)}` : ''}`; }
function alertPill(a) { return a.level === 'red' ? '<span class="pill pill--urgent">Urgent</span>' : '<span class="pill pill--look">Needs a look</span>'; }
function alertTold(a) {
  const p = a.plan || {};
  if (a.on_it) return `${a.on_it} is on it`;
  if (p.told) return `Phones told ${time(new Date(p.told * 1000))}`;
  return p.send ? 'Phones not told yet' : 'No phone alert';
}
function alertTimeline(a) {
  const p = a.plan || {};
  const t = (sec) => (sec ? time(new Date(sec * 1000)) : '');
  const step = (state, at, title, sub) => `<li class="tl__step tl__step--${state}"><span class="tl__dot"></span><time>${esc(at)}</time><div><b>${esc(title)}</b><span>${esc(sub)}</span></div></li>`;
  const steps = [];
  if (!p.send) steps.push(step('wait', '', "Facilities' phones", 'This alert sends no phone alert (Settings, Phone alerts)'));
  else if (p.told) steps.push(step('done', t(p.told), "Facilities' phones", `${p.phones} phone${p.phones === 1 ? '' : 's'} told${p.repeat ? `, reminded every ${p.repeat} min until someone's on it` : ''}`));
  else steps.push(step('next', t((a.since || 0) + (p.delay || 0) * 60), "Facilities' phones", p.delay ? `Told if it lasts ${p.delay} min` : 'Being told now'));
  steps.push(a.on_it ? step('done', '', `${a.on_it} is on it`, 'Reminders and escalation stop') : step('next', '', 'Nobody has said they\'re on it yet', can('alerts') ? 'Press I\'m on it here or on a phone' : 'Facilities press I\'m on it'));
  const later = [['escalated', 'escalate', 'More phones'], ['luxeia', 'luxeia', 'Luxeia emailed'], ['auto', 'auto', 'The building acts by itself']];
  for (const [done, plan, title] of later) {
    if (a[done]) steps.push(step('done', t(a[done]), title, 'Nobody had said they were on it'));
    else if (p[plan]) steps.push(step('wait', t(p[plan]), title, `Only if nobody is on it${a.on_it ? ' · not needed' : ''}`));
  }
  return `<ul class="tl">${steps.join('')}</ul>`;
}

function alertsPage() {
  $('title').textContent = 'Alerts';
  const all = s.b.alerts;
  const live = all.filter((a) => !a.quiet);
  const quiet = all.filter((a) => a.quiet);
  const mutesAlone = (s.b.mutes || []).filter((m) => !all.some((a) => a.flat === m.flat && a.id === m.kind));
  const reds = live.filter((a) => a.level === 'red');
  const looks = live.filter((a) => a.level !== 'red');
  const level = ['red', 'amber'].includes(s.alertLevel) ? s.alertLevel : 'all';
  const floors = s.b.floors.map((f) => f.id);
  const floor = floors.includes(s.alertFloor) ? s.alertFloor : 'all';
  const shown = live.filter((a) => (level === 'all' || (level === 'red') === (a.level === 'red')) && (floor === 'all' || a.floor === floor));
  const sel = shown.find((a) => a.key === s.alertSel) || shown[0];
  const fixed = s.b.fixed_today;
  const oldest = looks.filter((a) => a.since).sort((x, y) => x.since - y.since)[0];
  const sub = [`${reds.length} need${reds.length === 1 ? 's' : ''} someone now`, `${looks.length} to look at`, ...(quiet.length + mutesAlone.length ? [`${quiet.length + mutesAlone.length} snoozed or muted`] : [])].join(' · ');
  const stat = (label, icon, tone, value, unit, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const snoozed = quiet.filter((a) => a.quiet === 'snoozed').length;
  const figures = can('view') ? `<div class="figures">
    ${stat('Need someone now', 'alert', 'red', reds.length, 'urgent', reds[0] ? (reds[0].flat ? `Flat ${reds[0].flat}` : `Floor ${reds[0].floor}`) + (reds.length > 1 ? ` and ${reds.length - 1} more` : '') : 'Nothing urgent', reds[0] ? alertTold(reds[0]) : '', reds.length ? ' stat--urgent' : '')}
    ${stat('To look at', 'bell', 'amber', looks.length, looks.length === 1 ? 'alert' : 'alerts', looks.length ? `${looks.filter((a) => a.on_it).length} being dealt with` : 'When you have a moment', oldest ? `Oldest ${ago(oldest.since).replace(/ ago$/, '')}` : '')}
    ${stat('Snoozed or muted', 'pause', '', quiet.length + mutesAlone.length, 'alerts', `${snoozed} snoozed`, `${quiet.length - snoozed + mutesAlone.length} muted`)}
    ${fixed ? stat('Fixed by itself today', 'check', 'green', fixed.count, fixed.count === 1 ? 'alert' : 'alerts', `${fixed.untold} before anyone was told`, fixed.last ? `Last ${time(new Date(fixed.last * 1000))}` : 'None yet') : ''}
  </div>` : '';
  const chips = `<div class="chips" role="group" aria-label="Show">${[['all', 'All', live.length], ['red', 'Urgent', reds.length], ['amber', 'To look at', looks.length]].map(([k, l, n]) => `<button type="button" class="chip${k === level ? ' is-on' : ''}" data-act="al-level" data-level="${k}" aria-pressed="${k === level}">${l} <b>${n}</b></button>`).join('')}</div>`;
  const byFloor = floors.length > 1 ? `<div class="view-by kit-push" role="group" aria-label="Floor">${[['all', 'Every floor'], ...floors.map((f) => [f, f])].map(([k, l]) => `<button type="button" class="${k === floor ? 'is-on' : ''}" data-act="al-floor" data-floor="${esc(k)}" aria-pressed="${k === floor}"${k === 'all' ? '' : ` aria-label="Floor ${esc(k)}"`}>${esc(l)}</button>`).join('')}</div>` : '';
  const rows = shown.map((a) => `<button type="button" class="row row--pick alert-row alert--${a.level}${a === sel ? ' is-selected' : ''}" data-act="al-pick" data-key="${esc(a.key)}" aria-pressed="${a === sel}">${alertPill(a)}<span class="row__main"><b class="alert__text">${esc(a.text)}</b><small class="alert__where">${esc(alertWhere(a))}</small></span><span class="t-small">${esc(alertTold(a))}</span>${ico('chev-right')}</button>`).join('');
  const list = `<section class="card card--scroll" aria-labelledby="al-list"><div class="card__head">${icoSq('bell')}<h3 id="al-list">Open alerts<small>Most urgent first</small></h3></div>
    <div class="card__scroll"><div class="list">${rows || `<div class="empty"><strong>Nothing needs you</strong><span>${live.length ? 'Nothing here with these filters.' : `${quiet.length ? "Apart from what's snoozed or muted below, every" : 'Every'} flat and floor is running as it should.`}</span></div>`}</div></div></section>`;
  let detail = '';
  if (sel) {
    const a = sel;
    const w = a.flat && (s.b.flats[a.flat] || {}).water;
    const off = a.id === 'leak' && w && w.valve === 'closed';
    const steps = String(a.do || '').split(/(?<=\.)\s+(?=[A-Z])/).filter(Boolean);
    const raised = a.since ? `raised ${time(new Date(a.since * 1000))} · ${ago(a.since)}` : '';
    const acts = [
      a.on_it || !can('alerts') ? '' : `<button type="button" class="btn btn--primary" data-act="on-it" data-key="${esc(a.key)}">I'm on it</button>`,
      a.flat ? `<a class="btn btn--secondary" href="#/flat/${encodeURIComponent(a.flat)}">Open flat ${esc(a.flat)}</a>` : '',
      unblockButton(a, a.floor),
      jobForAlert(a),
      can('alerts') ? `<button type="button" class="btn btn--quiet" data-act="alert-snooze" data-key="${esc(a.key)}">Snooze</button>` : '',
      can('settings') && a.flat && !NO_MUTE.has(a.id) ? `<button type="button" class="btn btn--quiet" data-act="alert-mute" data-key="${esc(a.key)}">Mute</button>` : '',
    ].join('');
    detail = `<section class="card alert-detail alert--${a.level}${a.level === 'red' ? ' card--urgent' : ''}" aria-labelledby="al-sel"><div class="card__head">${icoSq(a.id === 'leak' || a.id === 'water_running' ? 'drop' : a.level === 'red' ? 'alert' : 'bell', a.level === 'red' ? 'red' : 'amber')}<h3 id="al-sel">${esc(a.text)}<small>${esc([a.flat ? `Flat ${a.flat}` : '', `Floor ${a.floor}`, raised].filter(Boolean).join(' · '))}</small></h3>${alertPill(a)}</div>
      <div class="card__body detail">
        ${off ? `<div class="banner banner--ok">${ico('check')}<div><b>The water is already off</b>The flat's valve closed by itself when the sensor got wet.</div></div>` : ''}
        ${a.auto ? `<div class="banner banner--ok">${ico('check')}<div><b>The building acted by itself</b>At ${esc(time(new Date(a.auto * 1000)))}, as nobody had said they were on it.</div></div>` : ''}
        <div><span class="t-label">What to do</span>${steps.length > 1 ? `<ol class="steps">${steps.map((x) => `<li>${esc(x)}</li>`).join('')}</ol>` : `<p class="alert__do">${esc(a.do || '')}</p>`}</div>
        <div><span class="t-label">Who's been told</span>${alertTimeline(a)}</div>
        <div class="card__actions"><div class="kit-row alert__acts">${acts}${NO_MUTE.has(a.id) && a.flat && can('settings') ? '<span class="kit-note kit-push">Urgent water alerts can\'t be muted.</span>' : ''}</div></div>
      </div></section>`;
  } else {
    detail = `<section class="card alert-detail is-empty" aria-labelledby="al-sel"><div class="card__head">${icoSq('check', 'green')}<h3 id="al-sel">Nothing chosen<small>Choose an alert to see what to do</small></h3></div><div class="card__body"><div class="empty"><span>${live.length ? 'Choose one on the left.' : 'Nothing is open.'}</span></div></div></section>`;
  }
  const quietRows = [
    ...quiet.map((a) => `<div class="row row--quiet"><span class="pill pill--off">${a.quiet === 'muted' ? 'Muted' : 'Snoozed'}</span><span class="row__main"><b>${a.flat ? `Flat ${esc(a.flat)}: ` : ''}${esc(a.text)}</b><small>${a.quiet === 'muted' ? `Muted until ${esc(dateText(a.muted.until))} by ${esc(a.muted.by)} · “${esc(a.muted.reason)}”` : `Snoozed until ${esc(when(a.snoozed.until))} by ${esc(a.snoozed.by)} · “${esc(a.snoozed.reason)}”`}</small></span><span></span>
      ${a.quiet === 'muted' ? (can('settings') ? `<button type="button" class="btn btn--secondary btn--sm" data-act="alert-unmute" data-id="${esc(a.muted.id)}">Unmute</button>` : '<span></span>') : (can('alerts') ? `<button type="button" class="btn btn--secondary btn--sm" data-act="alert-wake" data-key="${esc(a.key)}">Wake it</button>` : '<span></span>')}</div>`),
    ...mutesAlone.map((m) => `<div class="row row--quiet"><span class="pill pill--off">Muted</span><span class="row__main"><b>Flat ${esc(m.flat)}: ${esc((s.b.alert_names || {})[m.kind] || m.kind)}</b><small>Muted until ${esc(dateText(m.until))} by ${esc(m.by)} · “${esc(m.reason)}” (not showing now)</small></span><span></span>
      ${can('settings') ? `<button type="button" class="btn btn--secondary btn--sm" data-act="alert-unmute" data-id="${esc(m.id)}">Unmute</button>` : '<span></span>'}</div>`),
  ];
  const quietCard = quietRows.length ? `<section class="card quiet" aria-labelledby="quiet-h"><div class="card__head">${icoSq('pause')}<h3 id="quiet-h">Snoozed and muted<small>They come back by themselves when the time's up</small></h3></div>
    <div class="card__body"><div class="list">${quietRows.join('')}</div></div></section>` : '';
  const head = can('settings') ? `<div class="toolbar--head"><a class="btn btn--secondary" href="#/settings">${ico('sliders')}Phone alert rules</a></div>` : '';
  $('page').innerHTML = `${head}<p class="lede page-sub">${esc(sub)}</p>${figures}<div class="kit-row al-filters">${chips}${byFloor}</div><div class="split">${list}${detail}</div>${quietCard}`;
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
    label: st.occupied ? 'Let' : 'Empty',
  };
}

// --- the live view (docs/live-view.md): flats coloured by what they're doing now ---------
const LIVE = {
  // Alerts, and tenancy and presence, as two (the owner, 23 December 2026: docs/ui-kit/heaters-colour-by.html)
  alerts: { label: 'Alerts', tones: ['urgent', 'look', 'calm'] },
  tenancy: { label: 'Tenancy and presence', tones: ['in', 'ok', 'away', 'void', 'voidin'] },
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

// --- the building (docs/apps.md › Facilities app, docs/ui-kit/overview-status.html): its
// figures, every floor at a glance, one floor's plan coloured by what matters, and what needs you
function flatTone(fid) {
  const st = s.b.flats[fid];
  if (!st) return 'offline';
  const alerts = st.alerts || [];
  if (alerts.some((a) => a.level === 'red')) return 'urgent';
  if (alerts.length) return 'look';
  if (!st.occupied) return 'void';
  if (st.away) return 'away';
  return 'ok';
}
const TONE_WORDS = { ok: 'Let, nobody in', in: 'Let, someone in', away: 'Away', void: 'Empty', voidin: 'Empty, but someone\'s in', look: 'Needs a look', urgent: 'Urgent', calm: 'Nothing open', offline: 'Not heard from' };
// A flat's colour in the chosen mode: its alerts, or its tenancy and whether someone's in (the room sensor)
function modeTone(fid, spec) {
  const st = s.b.flats[fid];
  if (!st) return 'offline';
  if (spec === LIVE.alerts) { const t = flatTone(fid); return t === 'urgent' || t === 'look' ? t : 'calm'; }
  const inNow = (st.environment || {}).presence === true;
  if (!st.occupied) return inNow ? 'voidin' : 'void';
  if (st.away) return 'away';
  return inNow ? 'in' : 'ok';
}
const FLOOR_TONE = (f) => (f.flats.some((x) => flatTone(x) === 'urgent') ? 'urgent' : f.flats.some((x) => flatTone(x) === 'look') || !f.online ? 'look' : 'ok');
// What a flat shows under its number, and its colour (a tone, or a band of the chosen reading)
function flatShown(fid, spec) {
  const st = s.b.flats[fid];
  if (!spec.bands) {
    const t = st && st.environment && st.environment.temperature != null ? deg(st.environment.temperature) : '';
    const tone = modeTone(fid, spec);
    const mm = st && st.maintenance ? 'Maintenance · ' : '';
    if (spec === LIVE.alerts) {
      const top = st && (st.alerts || [])[0];
      return { cls: `tone-${tone}`, sub: mm + (tone === 'offline' ? 'Not heard from' : top ? top.text : t) };
    }
    const words = { in: 'Let · someone in', ok: (st && (st.environment || {}).presence == null) ? 'Let · no sensor' : 'Let · nobody in', away: st && st.away ? `Away until ${dateText(st.away.back)}` : 'Away', void: 'Empty', voidin: 'Empty · someone in', offline: 'Not heard from' };
    return { cls: `tone-${tone}`, sub: mm + words[tone] };
  }
  const v = st ? spec.value(st) : null;
  return { cls: `live band-${v == null ? 'none' : band(spec, v)}${spec === LIVE.temperature && v != null ? ` band-t${band(spec, v)}` : ''}`, sub: v == null ? 'No reading' : `${spec.text(v)}${st && !st.occupied ? ' · empty' : ''}` };
}

function flatsPage() {
  $('title').textContent = 'Building';
  const b = s.b;
  const metric = LIVE[s.live_by] ? s.live_by : 'alerts';
  const spec = LIVE[metric];
  if (can('view')) loadPower();
  const floors = b.floors.filter((f) => f.flats.length);
  if (!floors.length) { $('page').innerHTML = '<div class="card empty"><strong>No flats to show</strong>The flats you look after appear here.</div>'; return; }
  const floor = floors.find((f) => f.id === s.plan_floor) || floors.find((f) => FLOOR_TONE(f) === 'urgent') || floors[0];
  s.plan_floor = floor.id;
  const occ = Object.values(b.occupancy || {});
  const nOcc = occ.filter(Boolean).length;
  const live = b.alerts.filter((a) => !a.quiet);
  const reds = live.filter((a) => a.level === 'red');
  const away = Object.values(b.flats).filter((x) => x && x.away).length;
  const up = floors.filter((f) => f.online).length;
  const temps = Object.values(b.flats).filter((x) => x && x.occupied && x.environment && x.environment.temperature != null).map((x) => x.environment.temperature);
  const avgT = temps.length ? temps.reduce((a, c) => a + c, 0) / temps.length : null;
  const cold = temps.filter((t) => t < 18).length;
  const p = s.power;
  const stat = (label, icon, tone, value, unit, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${value}<small>${unit}</small></div>
      <div class="stat__sub"><span>${left}</span><span>${right}</span></div></div>`;
  const figures = `<div class="figures">
    ${stat('Alerts', 'bell', 'red', reds.length || live.length, reds.length ? 'urgent' : live.length ? 'to look at' : 'nothing open', reds.length ? `${live.length - reds.length} to look at` : 'Nothing urgent', reds[0] ? esc(reds[0].flat ? `${reds[0].text}` : reds[0].text) : '', reds.length ? ' stat--urgent' : '')}
    ${stat('Flats let', 'key', '', nOcc, `/ ${occ.length}`, `${occ.length - nOcc} empty`, away ? `${away} away` : '', ' stat--dark')}
    ${can('view') ? stat('Power now', 'bolt', '', p ? kw(p.now_w).replace(/ \w+$/, '') : '–', p ? kw(p.now_w).split(' ')[1] : '', p ? `£${(p.today_kwh * p.price_p / 100).toFixed(2)} today` : 'Loading…', p && p.void_pounds >= 0.01 ? `<span class="up">£${p.void_pounds.toFixed(2)} avoidable</span>` : '') : ''}
    ${stat('Average temperature', 'thermo', '', avgT == null ? '–' : deg(Math.round(avgT * 10) / 10), 'let flats', cold ? `${cold} flat${cold === 1 ? '' : 's'} under 18°` : 'None under 18°', '')}
  </div>`;
  const stack = [...floors].reverse().map((f) => `<button type="button" class="stack__floor${f.id === floor.id ? ' is-on' : ''}" data-act="plan-floor" data-floor="${esc(f.id)}" aria-pressed="${f.id === floor.id}" aria-label="Floor ${esc(f.id)}">
      <b>${esc(f.id)}</b><span class="stack__slab" data-n="${f.flats.length}">${f.flats.map((x) => `<i class="${flatShown(x, spec).cls}"></i>`).join('')}</span><span class="dot dot--${FLOOR_TONE(f)}"></span></button>`).join('');
  // The floor drawn from its flats, in number order: two rows either side of the corridor, the stairs and riser at the end
  const half = Math.ceil(floor.flats.length / 2);
  const room = (fid) => {
    const sh = flatShown(fid, spec);
    const tone = spec.bands ? flatTone(fid) : modeTone(fid, spec);
    const pin = spec === LIVE.alerts && (tone === 'urgent' || tone === 'look') ? `<span class="room__pin room__pin--${tone}">${ico(((s.b.flats[fid] || {}).water || {}).leak ? 'drop' : 'alert')}</span>` : '';
    return `<a class="flat room ${sh.cls}${s.b.flats[fid] && !s.b.flats[fid].occupied ? ' flat--void' : ''}" href="#/flat/${encodeURIComponent(fid)}" data-flat="${esc(fid)}" aria-label="Flat ${esc(fid)}, ${esc(TONE_WORDS[tone])}${sh.sub ? `, ${spec.bands ? `${esc(spec.label)} ` : ''}${esc(sh.sub)}` : ''}">
      <span class="flat__id">${esc(fid)}</span><span class="room__sub">${esc(sh.sub)}</span>${pin}</a>`;
  };
  const legend = spec.bands
    ? spec.bands.map(([, label], i) => `<span><i class="lg band-${metric === 'temperature' ? `t${i}` : i}"></i>${esc(label)}</span>`).join('') + '<span><i class="lg band-none"></i>No reading</span>'
    : spec.tones.map((t) => `<span><i class="lg tone-${t}"></i>${esc(TONE_WORDS[t])}</span>`).join('');
  const fl = floor.flats.map((x) => s.b.flats[x]).filter(Boolean);
  const fOcc = fl.filter((x) => x.occupied).length;
  const fUrgent = floor.flats.filter((x) => flatTone(x) === 'urgent').length;
  const fLook = floor.flats.filter((x) => flatTone(x) === 'look').length;
  const mm = can('control') && floor.online ? `<button type="button" class="btn btn--secondary btn--sm" data-act="floor-mm" data-floor="${esc(floor.id)}">${floorInMaintenance(floor) ? 'End maintenance mode' : 'Maintenance mode'}<span class="sr"> for floor ${esc(floor.id)}</span></button>` : '';
  const plan = `<section class="card plan-card" aria-labelledby="plan-h">
    <div class="card__head">${icoSq('building')}<h3 id="plan-h">Floor ${esc(floor.id)}<small>${floor.flats.length} flats · ${fOcc} let${fUrgent ? ` · ${fUrgent} urgent` : ''}${fLook ? ` · ${fLook} need${fLook === 1 ? 's' : ''} a look` : ''}${floorMaintenanceWords(floor)}</small></h3>
      <div class="floors" role="group" aria-label="Floors">${floors.map((f) => `<button type="button" class="${f.id === floor.id ? 'is-on' : ''}" data-act="plan-floor" data-floor="${esc(f.id)}" aria-pressed="${f.id === floor.id}">${esc(f.id)}${FLOOR_TONE(f) !== 'ok' ? `<span class="dot dot--${FLOOR_TONE(f)}"></span>` : ''}</button>`).join('')}</div>
      ${mm}</div>
    <div class="card__body">
      <div class="kit-row"><span class="t-label">Colour by</span><div class="view-by" role="group" aria-label="Colour by" id="live-by">${Object.entries(LIVE).map(([k, v]) => `<button type="button" data-act="live-by" data-by="${k}" class="${k === metric ? 'is-on' : ''}" aria-pressed="${k === metric}">${esc(v.label)}</button>`).join('')}</div></div>
      ${floor.online ? '' : `<div class="banner banner--amber">${ico('refresh')}<div><b>Floor ${esc(floor.id)}'s controller isn't answering</b>Its flats keep running by themselves; what's shown is the last heard.</div></div>`}
      <div class="plan"><div class="plan__grid" data-cols="${half}">
        <div class="plan__row">${floor.flats.slice(0, half).map(room).join('')}</div>
        <div class="plan__corridor">Corridor</div>
        <div class="plan__row">${floor.flats.slice(half).map(room).join('')}${floor.flats.length % 2 ? '<span class="room room--blank" aria-hidden="true"></span>' : ''}</div>
        <div class="plan__core" aria-hidden="true"><span>Stairs</span><span>Lift · riser</span></div>
      </div><div class="hovercard" id="plan-card" hidden></div></div>
      <div class="plan-legend">${legend}</div>
    </div></section>`;
  const actRow = (t, title, sub, pill) => `<div class="act"><time>${esc(t)}</time><div><b>${title}</b><span>${sub}</span>${pill}</div></div>`;
  const needs = live.length ? [...live].sort((a, c) => (a.level === 'red' ? 0 : 1) - (c.level === 'red' ? 0 : 1) || (c.since || 0) - (a.since || 0)).map((a) => actRow(a.since ? time(new Date(a.since * 1000)) : '', `${a.flat ? `<a href="#/flat/${encodeURIComponent(a.flat)}">Flat ${esc(a.flat)}</a>: ` : ''}${esc(a.text)}`, a.on_it ? `${esc(a.on_it)} is on it` : esc(a.do || ''), `<span class="pill pill--${a.level === 'red' ? 'urgent' : 'look'}">${a.level === 'red' ? 'Urgent' : 'Needs a look'}</span>`)).join('')
    : '<div class="empty"><b>Nothing needs you</b><span>Every flat and floor is running as it should.</span></div>';
  if (!s.logLoaded && !s.logLoading) { s.logLoading = true; api('GET', '/api/log').then((r) => { s.logLoading = false; if (r.ok) { s.log = r.entries; s.logMatched = r.matched; s.logLoaded = true; if (route().page === 'flats') soon(); } }); }
  const happened = (s.log || []).slice(0, 12).map((e) => actRow(when(e.at), esc(e.what), `${e.flat ? `Flat ${esc(e.flat)} · ` : ''}${esc(e.by)}${e.reason ? ` · “${esc(e.reason)}”` : ''}`, '')).join('') || '<div class="empty"><span>Nothing yet today.</span></div>';
  const side = `<div class="side-col"><div class="side-col__inner">
      <section class="card card--scroll" aria-labelledby="needs-h"><div class="card__head">${icoSq('bell', 'red')}<h3 id="needs-h">Needs you<small>${live.length} open</small></h3><a class="btn btn--quiet btn--sm" href="#/alerts">All alerts</a></div>
        <div class="card__scroll"><div class="activity">${needs}</div></div></section>
      <section class="card card--scroll" aria-labelledby="happened-h"><div class="card__head">${icoSq('history')}<h3 id="happened-h">What happened<small>Newest first</small></h3><a class="btn btn--quiet btn--sm" href="#/log">Log</a></div>
        <div class="card__scroll"><div class="activity">${happened}</div></div></section></div></div>`;
  const building = `<section class="card" aria-labelledby="stack-h"><div class="card__head">${icoSq('layers')}<h3 id="stack-h">The building<small>Choose a floor</small></h3></div>
    <div class="card__body"><div class="stack">${stack}</div>
      <dl class="facts"><dt>Floors answering</dt><dd>${up} of ${floors.length}</dd><dt>Site bus</dt><dd>${b.bus ? 'All joined' : 'Reconnecting'}</dd></dl></div></section>`;
  const bars = (rows) => `<ul class="bars">${rows.map(([n, pct, v]) => `<li><span>${esc(n)}</span><span class="bar" role="img" aria-label="${esc(v)}"><i data-pct="${pct}"></i></span><b>${esc(v)}</b></li>`).join('')}</ul>`;
  const powerRow = !can('view') ? '' : !p ? '<section class="card"><div class="card__body"><p class="kit-note">Loading live power…</p></div></section>' : (() => {
    const fmax = Math.max(...p.floors.map((f) => f.now_w), 1);
    const circuits = Object.entries(p.circuits_now).sort((a, c) => c[1] - a[1]);
    const cmax = Math.max(circuits.length ? circuits[0][1] : 1, 1);
    return `<div class="power-row">
      <section class="card power-card" aria-labelledby="pf-h"><div class="card__head">${icoSq('bolt')}<h3 id="pf-h">Power by floor, now<small>Every flat that reports</small></h3></div><div class="card__body">${bars(p.floors.map((f) => [`Floor ${f.floor}`, Math.round(f.now_w / fmax * 100), kw(f.now_w)]))}</div></section>
      <section class="card" aria-labelledby="pc-h"><div class="card__head">${icoSq('bolt')}<h3 id="pc-h">Power by use, now<small>By circuit</small></h3></div><div class="card__body">${circuits.length ? bars(circuits.map(([c, w]) => [circuitName(c), Math.round(w / cmax * 100), kw(w)])) : '<p class="kit-note">No circuits reporting.</p>'}</div></section>
      <section class="card" aria-labelledby="pv-h"><div class="card__head">${icoSq('pound', 'amber')}<h3 id="pv-h">Empty flats using the most today<small>${p.void_kwh.toFixed(1)} kWh · £${p.void_pounds.toFixed(2)} avoidable today</small></h3></div>
        <div class="card__body">${p.void_flats.length ? `<div class="list">${p.void_flats.slice(0, 5).map((v) => `<div class="row row--3"><a href="#/flat/${encodeURIComponent(v.flat)}">Flat ${esc(v.flat)}</a><span></span><span class="row__value">${v.kwh.toFixed(2)} kWh</span></div>`).join('')}</div>` : '<p class="kit-note">None: no empty flat has used electricity today.</p>'}</div></section>
    </div>`;
  })();
  // The building's 3D model, when it has one (docs/building-3d.md): Plan or 3D, the choice in the address
  if (can('view') && s.model3d === undefined && !s.modelLoading) {
    s.modelLoading = true;
    api('GET', '/api/building-model').then((r) => { s.modelLoading = false; s.model3d = r.ok ? r.model : null; if (route().page === 'flats') render(); });
  }
  const in3d = Boolean(s.model3d) && route().id === '3d';
  const viewSwitch = s.model3d ? `<div class="view-by" role="group" aria-label="View"><a class="${in3d ? '' : 'is-on'}" href="#/flats" aria-current="${!in3d}">Plan</a><a class="${in3d ? 'is-on' : ''}" href="#/flats/3d" aria-current="${in3d}">3D</a></div>` : '';
  const controlBtn = can('control') && can('view') ? `<div class="toolbar--head"><a class="btn btn--secondary" href="#/control">${ico('sliders')}Control many flats</a></div>` : '';
  const lede = `<p class="lede">${nOcc} let · ${occ.length - nOcc} empty${away ? ` · ${away} away` : ''} · ${up === floors.length ? 'every floor answering' : `${floors.length - up} floor${floors.length - up === 1 ? '' : 's'} not answering`}</p>`;
  if (in3d) {
    $('page').innerHTML = `${controlBtn}${lede}${figures}<div class="overview">${levelsCard()}${plan3d(metric, spec, viewSwitch, legend)}${side}</div>${powerRow}`;
    for (const el of document.querySelectorAll('.v2 .bar i')) el.style.width = `${Math.max(2, Math.min(100, Number(el.dataset.pct)))}%`;
    show3d(spec);
    return;
  }
  if (s.b3dView) { s.b3dView.destroy(); s.b3dView = null; }
  $('page').innerHTML = `${controlBtn}${lede}${figures}<div class="overview">${building}${plan.replace('<div class="floors"', `${viewSwitch}<div class="floors"`)}${side}</div>${powerRow}`;
  for (const el of document.querySelectorAll('.v2 .bar i')) el.style.width = `${Math.max(2, Math.min(100, Number(el.dataset.pct)))}%`;
  for (const el of document.querySelectorAll('.v2 .stack__slab')) el.style.gridTemplateColumns = `repeat(${el.dataset.n}, minmax(0, 1fr))`;
  const grid = document.querySelector('.v2 .plan__grid');
  if (grid) grid.style.setProperty('--cols', grid.dataset.cols);
  wirePlanCard();
}

// Hovering (or moving the keyboard onto) a flat on the plan shows its card; it stays while the pointer is over it
function wirePlanCard() {
  const card = $('plan-card');
  if (!card) return;
  let hideT = null;
  const show = (a) => {
    clearTimeout(hideT);
    card.innerHTML = flatCardHtml(a.dataset.flat);
    const plan = card.parentElement.getBoundingClientRect();
    const r = a.getBoundingClientRect();
    card.hidden = false;
    const cw = card.offsetWidth, ch = card.offsetHeight;
    let left = r.right - plan.left + 10;
    if (left + cw > plan.width - 8) left = r.left - plan.left - cw - 10;
    if (left < 8) left = Math.max(8, Math.min(plan.width - cw - 8, r.left - plan.left));
    let top = r.top - plan.top;
    if (top + ch > plan.height - 8) top = Math.max(8, plan.height - ch - 8);
    card.style.left = `${left}px`;
    card.style.top = `${top}px`;
  };
  const hide = () => { hideT = setTimeout(() => { card.hidden = true; }, 220); };
  for (const a of document.querySelectorAll('.v2 .room[data-flat]')) {
    a.addEventListener('mouseenter', () => show(a));
    a.addEventListener('focus', () => show(a));
    a.addEventListener('mouseleave', hide);
    a.addEventListener('blur', hide);
  }
  card.addEventListener('mouseenter', () => clearTimeout(hideT));
  card.addEventListener('mouseleave', hide);
}

// --- the Building page in 3D (building3d.js, docs/building-3d.md) ------------------------
const levelFlats = (l) => [...new Set(l.rooms.filter((r) => r.flat != null && (r.kind === 'studio' || r.kind === 'bunk')).map((r) => String(r.flat)))];
const worstTone = (ids) => (ids.some((x) => flatTone(x) === 'urgent') ? 'urgent' : ids.some((x) => flatTone(x) === 'look') ? 'look' : 'ok');
function levelsCard() {
  const m = s.model3d;
  const lv = m.levels.find((l) => l.id === s.b3dLevel);
  const blocks = m.blocks.map((b) => {
    const rows = m.levels.filter((l) => l.block === b.id).sort((x, y) => y.ffl - x.ffl).map((l) => {
      const ids = levelFlats(l).filter((x) => s.b.flats[x] || s.b.occupancy[x] !== undefined);
      const known = l.plan !== false;
      const sub = !known ? '<span class="pill pill--off">Plan to come</span>' : l.deck ? `<span class="t-small">Flats ${ids.map(esc).join(', ')}</span>`
        : `<span class="t-small">${ids.length} flat${ids.length === 1 ? '' : 's'} · ${ids.filter((x) => flatTone(x) === 'void').length} empty</span>`;
      return `<button type="button" class="lvl${lv === l ? ' is-on' : ''}" data-act="b3d-level" data-level="${esc(l.id)}" aria-pressed="${lv === l}"><b>${esc(l.name)}</b>${sub}${known && ids.length ? `<span class="dot dot--${worstTone(ids)}"></span>` : ''}</button>`;
    }).join('');
    return `<div class="lvl-group">${esc(b.name || `Block ${b.id}`)}</div>${rows}`;
  }).join('');
  return `<div class="side-col levels-col"><div class="side-col__inner"><section class="card card--scroll" aria-labelledby="levels-h">
    <div class="card__head">${icoSq('layers')}<h3 id="levels-h">Floors<small>Choose one to look inside</small></h3></div>
    <div class="card__scroll"><button type="button" class="lvl lvl--all${lv ? '' : ' is-on'}" data-act="b3d-level" data-level="" aria-pressed="${!lv}"><b>Whole building</b><span class="t-small">${m.blocks.length > 1 ? `${m.blocks.length} blocks` : 'Every floor'}</span></button>${blocks}</div>
  </section></div></div>`;
}
function plan3d(metric, spec, viewSwitch, legend) {
  const m = s.model3d;
  const lv = m.levels.find((l) => l.id === s.b3dLevel);
  const same = lv ? m.levels.filter((l) => l !== lv && Math.abs(l.ffl - lv.ffl) < 0.01 && l.plan !== false && !l.deck) : [];
  const blockName = (id) => { const b = m.blocks.find((x) => x.id === id); return (b && b.name) || `Block ${id}`; };
  const title = lv ? `${m.blocks.length > 1 ? `${esc(blockName(lv.block))} · ` : ''}${esc(lv.name.toLowerCase().replace(/^./, (c) => c.toUpperCase()))}` : esc(m.name || 'The building');
  const sub = lv ? `${levelFlats(lv).length} flats${same.length ? ` · level with ${esc(blockName(same[0].block))}'s ${esc(same[0].name.toLowerCase())}` : ''} · floors above lifted off`
    : 'Drag to turn it · scroll to zoom · click a flat';
  const toCome = m.levels.some((l) => l.plan === false);
  return `<section class="card plan-card b3d-card" aria-labelledby="plan-h">
    <div class="card__head">${icoSq('cube')}<h3 id="plan-h">${title}<small>${sub}</small></h3>${viewSwitch}</div>
    <div class="card__body">
      <div class="kit-row"><span class="t-label">Colour by</span><div class="view-by" role="group" aria-label="Colour by" id="live-by">${Object.entries(LIVE).map(([k, v]) => `<button type="button" data-act="live-by" data-by="${k}" class="${k === metric ? 'is-on' : ''}" aria-pressed="${k === metric}">${esc(v.label)}</button>`).join('')}</div></div>
      <div class="plan b3d" id="b3d-slot" role="region" aria-label="The building in 3D: each flat's number is a button">
        <div class="plan-tools"><button type="button" class="icon-btn" data-act="b3d-zoom" data-f="0.2" aria-label="Zoom in">${ico('plus')}</button><button type="button" class="icon-btn" data-act="b3d-zoom" data-f="-0.25" aria-label="Zoom out">${ico('minus')}</button><button type="button" class="icon-btn" data-act="b3d-home" aria-label="Back to the starting view">${ico('refresh')}</button></div>
        <div class="hovercard b3d__card" id="b3d-card" hidden></div>
        <p class="b3d__note" id="b3d-note" hidden></p>
      </div>
      <div class="plan-legend">${legend}${toCome ? '<span><i class="lg lg-ghost"></i>Plan to come</span>' : ''}</div>
    </div></section>`;
}
// What the 3D view shows for a flat: its colour, its number and reading, and words for a screen reader
function flat3d(fid, spec) {
  const st = s.b.flats[fid];
  if (!st && s.b.occupancy[fid] === undefined) return { colour: null, label: { tone: 'void', text: esc(fid), sub: '', aria: `Flat ${esc(fid)}` } };
  const tone = spec.bands ? flatTone(fid) : modeTone(fid, spec);
  const sh = flatShown(fid, spec);
  let colour;
  if (!spec.bands) colour = { tone };
  else { const v = st ? spec.value(st) : null; colour = { band: v == null ? null : band(spec, v), temp: spec === LIVE.temperature }; }
  const sub = spec.bands ? sh.sub : tone === 'void' ? 'Empty' : st && st.environment && st.environment.temperature != null ? deg(st.environment.temperature) : '';
  return { colour, label: { tone, text: esc(fid), sub: esc(sub), aria: `Flat ${fid}, ${TONE_WORDS[tone]}${sh.sub ? `, ${sh.sub}` : ''}` } };
}
async function show3d(spec) {
  const slot = $('b3d-slot');
  const dark = document.documentElement.dataset.theme === 'dark' || (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
  const key = `${s.model3d && JSON.stringify(s.model3d).length}:${s.b3dLevel}:${dark}`;
  if (!s.b3dView || s.b3dKey !== key) {
    if (s.b3dView) { s.b3dView.destroy(); s.b3dView = null; }
    const mod = await import('./building3d.js');
    if (!$('b3d-slot') || route().id !== '3d') return;
    s.b3dView = mod.mount($('b3d-slot'), { model: s.model3d, dark, level: s.b3dLevel, onPick: (fid) => { s.b3dSel = s.b3dSel === fid ? '' : fid; render(); } });
    s.b3dKey = key;
    if (!s.b3dView) { const n = $('b3d-note'); n.hidden = false; n.textContent = "This computer can't draw in 3D. The floor plan shows the same: choose Plan."; return; }
  } else if (slot && s.b3dView.el.parentElement !== slot) slot.prepend(s.b3dView.el);
  const one = (fid) => flat3d(fid, spec);
  s.b3dView.recolour((fid) => one(fid).colour, (fid) => one(fid).label, s.b3dSel);
  const card = $('b3d-card');
  if (card && s.b3dSel && (s.b.flats[s.b3dSel] || s.b.occupancy[s.b3dSel] !== undefined)) { card.innerHTML = flatCardHtml(s.b3dSel); card.hidden = false; }
  window.__b3dDrawn = (window.__b3dDrawn || 0) + 1;
}

// A flat's card on the plan and in 3D: how it is, and Open flat
function flatCardHtml(fid) {
    const st = s.b.flats[fid];
    const tone = flatTone(fid);
    const env = (st && st.environment) || {};
    const h = st && st.heating;
    const w = st && st.water;
    const pill = { urgent: 'urgent', look: 'look', void: 'off', away: 'gold', ok: 'ok', offline: 'off' }[tone];
    const first = st && (st.alerts || [])[0];
    return `<div class="hovercard__head"><b>Flat ${esc(fid)}</b><span class="pill pill--${pill}">${esc(first ? (first.level === 'red' ? 'Urgent' : 'Needs a look') : TONE_WORDS[tone])}</span></div>
      ${first ? `<p class="kit-note">${esc(first.text)}</p>` : ''}
      <dl class="facts">${st ? `<dt>Tenancy</dt><dd>${st.occupied ? (st.away ? `Away until ${esc(dateText(st.away.back))}` : 'Let') : 'Empty'}</dd>` : ''}
        ${env.temperature != null ? `<dt>Room</dt><dd>${esc(deg(env.temperature))}${env.humidity != null ? ` · ${Math.round(env.humidity)}%` : ''}</dd>` : ''}
        ${h ? `<dt>Heating</dt><dd>Set ${esc(deg(h.target))}${h.heating ? ' · heating' : ''}</dd>` : ''}
        ${w && w.valve ? `<dt>Water</dt><dd>${w.valve === 'closed' ? 'Off' : 'On'}</dd>` : ''}</dl>
      <div class="kit-row"><a class="btn btn--primary btn--sm" href="#/flat/${encodeURIComponent(fid)}">Open flat</a>${can('jobs.manage') ? `<button type="button" class="btn btn--secondary btn--sm" data-act="job-new" data-where="flat:${esc(fid)}">Raise a job</button>` : ''}</div>`;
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
  // Permanent maintenance mode (commissioning): Luxeia's alone, ended only by Luxeia
  const luxeia = !extend && s.me && s.me.role === 'owner';
  return ask({ title, ok: extend ? 'Extend it' : 'Start maintenance mode', fields: [
    { html: extend ? '<p class="note">From now, how much longer the work should take.</p>' : '<p class="note">Everything is set by hand until it ends: the flat\'s screen and the controls here work the devices directly, the heaters\' own buttons are unlocked, and the building\'s settings wait. The leak shut-off still works. If it\'s left on past the time you give, facilities are told.</p>' },
    ...(luxeia ? [{ name: 'kind', label: 'How long', options: [{ value: 'planned', label: 'For the hours below' }, { value: 'permanent', label: 'Permanent: until Luxeia ends it (commissioning)' }], value: 'planned' }] : []),
    { name: 'hours', label: 'How long the work should take (hours)', type: 'number', step: '0.25', min: '0.25', value: hours, ...(luxeia ? { onlyWhen: ['kind', 'planned'] } : {}) },
    { ...reasonField, value: '' }],
    check: (x) => needReason(x) || (x.kind === 'permanent' || Number(x.hours) > 0 ? '' : 'Give the hours.') });
}
const mmBody = (v) => (v.kind === 'permanent' ? { permanent: true, reason: v.reason } : { hours: Number(v.hours), reason: v.reason });

// --- commissioning (docs/commissioning.md › In the facilities app) ------------------------
const CM_TONE = { todo: '', progress: 'amber', ready: 'gold', signed: 'green', attention: 'red' };
function cmChip(status, words) { return `<span class="chip cm-chip cm-${status}">${esc(words[status])}</span>`; }
const CM_PILL = { todo: 'off', progress: 'info', ready: 'gold', signed: 'ok', attention: 'urgent' };
const CM_TILE = { todo: '', progress: 'progress', ready: 'ready', signed: 'signed', attention: 'attention' };
const TICK = { ok: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>',
  no: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  wait: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" aria-hidden="true"><path d="M8 12h8"/></svg>' };
function cmChecks(sheet, scope) {
  const may = can('commission');
  const autoOk = sheet.auto.filter((a) => a.ok).length;
  const handOk = sheet.hand.filter((h) => h.done).length;
  const auto = sheet.auto.map((a) => `<div class="check-row"><span class="tick tick--${a.ok ? 'ok' : 'no'}">${a.ok ? TICK.ok : TICK.no}</span><div><b class="cm-text">${esc(a.text)}</b><small>${a.ok ? (a.at ? `Noted ${esc(when(a.at))}` : 'Passed') : esc(a.why)}</small></div><span></span></div>`).join('');
  const hand = sheet.hand.map((h) => `<div class="check-row" data-test="${esc(h.id)}"><span class="tick tick--${h.done ? 'ok' : 'wait'}">${h.done ? TICK.ok : TICK.wait}</span><div><b class="cm-text">${esc(h.text)}</b><small class="cm-who">${h.done ? `Ticked by ${esc(h.by)}, ${esc(when(h.at))}${h.note ? ` · “${esc(h.note)}”` : ''}` : 'Not ticked yet'}</small></div>
      ${may ? `<button type="button" class="btn ${h.done ? 'btn--quiet' : 'btn--secondary'} btn--sm" data-act="cm-tick" data-scope="${esc(scope)}" data-test="${esc(h.id)}" data-done="${h.done ? '0' : '1'}" aria-pressed="${h.done}" aria-label="${h.done ? 'Untick' : 'Tick'}: ${esc(h.text)}">${h.done ? 'Untick' : 'Tick it'}</button>` : '<span></span>'}</div>`).join('');
  return `<div><span class="t-label">Checked by the system · ${autoOk} of ${sheet.auto.length}</span><div class="checks">${auto || '<p class="kit-note">None.</p>'}</div></div>
    <div><span class="t-label">Tested on site · ${handOk} of ${sheet.hand.length}</span><div class="checks">${hand || '<p class="kit-note">None. The tests ticked on site are set in the page\'s head.</p>'}</div></div>`;
}
function cmSign(sheet, scope, words) {
  const what = scope === 'building' ? 'the building' : scope.startsWith('floor:') ? `floor ${scope.slice(6)}` : `flat ${scope.slice(5)}`;
  const open = scope.startsWith('flat:') ? `<a class="btn btn--secondary" href="#/flat/${encodeURIComponent(scope.slice(5))}">Open flat ${esc(scope.slice(5))}</a>` : '';
  if (!can('commission')) return `<div class="kit-row">${open}${sheet.signed ? `<span class="kit-note kit-push">Signed off by ${esc(sheet.signed.by)}, ${esc(when(sheet.signed.at))}.</span>` : ''}</div>`;
  if (sheet.signed) return `<div class="kit-row cm-signed"><button type="button" class="btn btn--secondary" data-act="cm-unsign" data-scope="${esc(scope)}">Undo the sign-off</button>${open}<span class="kit-note kit-push">Signed off by ${esc(sheet.signed.by)}, ${esc(when(sheet.signed.at))}${sheet.signed.note ? ` · “${esc(sheet.signed.note)}”` : ''}</span></div>`;
  return `<div class="kit-row"><button type="button" class="btn btn--primary" data-act="cm-sign" data-scope="${esc(scope)}"${sheet.status === 'ready' ? '' : ' aria-disabled="true"'}>Sign off ${esc(what)}</button>${open}
    <span class="kit-note kit-push">${sheet.status === 'ready' ? 'Every check has passed.' : `${sheet.done} of ${sheet.total} passed: sign off once they all have.`}</span></div>`;
}

// The Commissioning page (docs/ui-kit/commissioning.html): every flat as a tile, floor by floor; the chosen
// flat, floor or the building's sheet beside them. #/commission/<flat> opens it with that flat chosen.
function commissionFlatPage(fid) { s.cmSel = `flat:${fid}`; commissioningPage(); }

function commissioningPage() {
  $('title').textContent = 'Commissioning';
  if (!s.cm) {
    $('page').innerHTML = '<p class="lede">Loading…</p>';
    api('GET', '/api/commissioning').then((r) => { if (!['commissioning', 'commission'].includes(route().page)) return; if (r.ok) { s.cm = r; render(); } else $('page').innerHTML = `<div class="card empty"><strong>Commissioning can't be opened</strong>${esc(r.error || '')}</div>`; });
    return;
  }
  const m = s.cm;
  const c = m.counts;
  const pct = (a, b) => (b ? Math.round(a / b * 100) : 0);
  const flats = m.floors.flatMap((f) => f.flats);
  if (route().page === 'commission') s.cmSel = `flat:${route().id}`;
  const valid = (sel) => sel === 'building' ? !!m.building : sel && sel.startsWith('floor:') ? m.floors.some((f) => `floor:${f.floor}` === sel) : sel && flats.some((x) => `flat:${x.flat}` === sel);
  if (!valid(s.cmSel)) {
    const first = ['attention', 'ready', 'progress', 'todo'].map((st) => flats.find((x) => x.status === st)).find(Boolean);
    s.cmSel = first ? `flat:${first.flat}` : m.building ? 'building' : m.floors[0] ? `floor:${m.floors[0].floor}` : '';
  }
  const sel = s.cmSel;
  const stat = (label, icon, tone, value, unit, meter, left, right, extra = '', word = false) => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value${word ? ' stat__value--word' : ''}">${esc(value)}${unit ? `<small>${esc(unit)}</small>` : ''}</div>
      <div class="meter${meter[1] ? ` meter--${meter[1]}` : ''}"><i data-pct="${meter[0]}"></i></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const attention = flats.filter((x) => x.status === 'attention');
  const figures = `<div class="figures">
    ${stat('Flats signed off', 'home', '', c.flats_signed, `/ ${c.flats}`, [pct(c.flats_signed, c.flats), 'ok'], `${pct(c.flats_signed, c.flats)}%`, c.flats_ready ? `${c.flats_ready} ready to sign off` : '', ' stat--dark')}
    ${stat('Floors signed off', 'layers', '', c.floors_signed, `/ ${c.floors}`, [pct(c.floors_signed, c.floors), 'ok'], 'Each once all its flats are', '')}
    ${m.building ? stat('The building', 'building', '', m.words[m.building.status], '', [pct(m.building.done, m.building.total), m.building.status === 'signed' ? 'ok' : ''], `${m.building.done} of ${m.building.total} checks`, '', '', true) : ''}
    ${stat('Need a look', 'alert', 'red', c.flats_attention, c.flats_attention === 1 ? 'flat' : 'flats', [pct(c.flats_attention, c.flats), 'bad'], 'Signed off, now failing a check', attention.map((x) => x.flat).slice(0, 3).join(', '), c.flats_attention ? ' stat--urgent' : '')}
  </div>`;
  const cols = Math.max(1, ...m.floors.map((f) => f.flats.length));
  const floorsHtml = [...m.floors].reverse().map((f) => {
    const signed = f.flats.filter((x) => x.status === 'signed').length;
    return `<div class="cmfloor"><button type="button" class="cmfloor__name${sel === `floor:${f.floor}` ? ' is-on' : ''}" data-act="cm-pick" data-sel="floor:${esc(f.floor)}" aria-pressed="${sel === `floor:${f.floor}`}">Floor ${esc(f.floor)}<span class="dot dot--${f.status === 'signed' ? 'ok' : f.status === 'attention' ? 'urgent' : f.status === 'ready' ? 'look' : 'off'}" aria-hidden="true"></span></button>
      <div class="cmtiles" data-cols="${cols}">${f.flats.map((x) => `<a class="cmtile ${CM_TILE[x.status]}${sel === `flat:${x.flat}` ? ' sel' : ''}" href="#/commission/${encodeURIComponent(x.flat)}" aria-label="Flat ${esc(x.flat)}, ${esc(m.words[x.status])}, ${x.done} of ${x.total} passed"${sel === `flat:${x.flat}` ? ' aria-current="true"' : ''}>${esc(x.flat)}</a>`).join('')}</div>
      <span class="t-small">${signed} of ${f.flats.length}</span></div>`;
  }).join('');
  const building = m.building ? `<div class="cmfloor cmfloor--building"><button type="button" class="cmfloor__name${sel === 'building' ? ' is-on' : ''}" data-act="cm-pick" data-sel="building" aria-pressed="${sel === 'building'}">The building</button><span class="t-small cmfloor__words">${esc(m.words[m.building.status])}: its own checks, once every floor is signed off</span><span class="t-small">${m.building.done} of ${m.building.total}</span></div>` : '';
  const legend = ['signed', 'ready', 'progress', 'attention', 'todo'].map((k) => `<span><i class="cmkey ${CM_TILE[k] || 'todo'}"></i>${esc(m.words[k])}</span>`).join('');
  const left = `<section class="card cm-all" aria-labelledby="cm-flats"><div class="card__head">${icoSq('layers')}<h3 id="cm-flats">Every flat<small>Choose a flat, a floor or the building to see its sheet</small></h3></div>
    <div class="card__body"><div class="cm-floors">${floorsHtml}${building}</div><div class="card__actions"><div class="plan-legend">${legend}</div></div></div></section>`;
  // The chosen sheet: a floor's and the building's come with the page; a flat's is asked for
  let sheet = null, scope = sel, title = '', sub = '';
  if (sel.startsWith('flat:')) {
    const fid = sel.slice(5);
    if (s.cmFlat && s.cmFlat.sheet.flat === fid) { sheet = s.cmFlat.sheet; title = `Flat ${fid}`; sub = `Floor ${sheet.floor}`; }
    else {
      api('GET', `/api/commissioning/flat/${encodeURIComponent(fid)}`).then((r) => { if (r.ok && s.cmSel === sel) { s.cmFlat = r; render(); } else if (!r.ok) toast(r.error || "That flat's sheet can't be opened."); });
    }
  } else if (sel.startsWith('floor:')) { sheet = m.floors.find((f) => `floor:${f.floor}` === sel); title = `Floor ${sel.slice(6)}`; sub = `${sheet.flats.filter((x) => x.status === 'signed').length} of ${sheet.flats.length} flats signed off${sheet.version ? ` · controller ${sheet.version}` : ''}`; }
  else if (sel === 'building') { sheet = m.building; title = 'The building'; sub = 'Once every floor is signed off'; }
  let right;
  if (!sheet) right = `<section class="card cm-sheet" aria-labelledby="cm-sel"><div class="card__head">${icoSq('clipboard')}<h3 id="cm-sel">${esc(sel.startsWith('flat:') ? `Flat ${sel.slice(5)}` : 'Nothing chosen')}<small>Loading its sheet…</small></h3></div><div class="card__body"></div></section>`;
  else {
    const late = sheet.status === 'attention';
    if (sheet.signed) sub = `Signed off ${when(sheet.signed.at)} by ${sheet.signed.by}`;
    right = `<section class="card cm-sheet${late ? ' card--urgent' : ''}" aria-labelledby="cm-sel"><div class="card__head">${icoSq('clipboard', late ? 'red' : '')}<h3 id="cm-sel" class="cm-title">${esc(title)}<small>${esc(sub)}</small></h3><span class="pill pill--${CM_PILL[sheet.status] || 'off'}">${esc(m.words[sheet.status])}</span></div>
      <div class="card__body"><div class="cm-scroll">
        ${late ? `<div class="banner banner--red">${ico('alert')}<div><b>Signed off, now failing a check</b>It's flagged until the check passes again; nothing needs signing again.</div></div>` : ''}
        ${cmChecks(sheet, scope)}
        ${scope.startsWith('flat:') ? `<p class="kit-note">The flat's page has its controls, for the tests. The automatic checks follow what the flat's floor reports, live.</p>` : ''}
      </div>
      <div class="card__actions">${cmSign(sheet, scope, m.words)}</div></div></section>`;
  }
  const head = `<div class="toolbar--head"><a class="btn btn--secondary" href="/api/commissioning.csv" download>${ico('upload')}Download the record</a>${can('settings') ? `<button type="button" class="btn btn--secondary" data-act="cm-tests-open">${ico('sliders')}The tests ticked on site</button>` : ''}</div>`;
  $('page').innerHTML = `${head}<p class="lede page-sub">Each flat, floor and the building, checked off as it's set up: automatic checks, tests ticked on site, then a sign-off.</p>${figures}<div class="split-cm">${left}${right}</div>`;
  for (const t of document.querySelectorAll('.cmtiles[data-cols]')) t.style.gridTemplateColumns = `repeat(${t.dataset.cols}, minmax(0, 1fr))`;
}

async function commissionClick(act, el) {
  const scope = el.dataset.scope;
  const apply = (r) => { if (r.sheet) s.cmFlat = { sheet: r.sheet, words: r.words }; if (r.floors) s.cm = r; render(); };
  if (act === 'cm-pick') { s.cmSel = el.dataset.sel; if (route().page === 'commission') location.hash = '#/commissioning'; else render(); return true; }
  if (act === 'cm-tests-open') {
    const m = s.cm;
    const v = await ask({ title: 'The tests ticked on site', ok: 'Save the tests',
      fields: [{ html: '<p class="note">Change them to suit the building: one test a line. Tests kept keep their ticks.</p>' },
        ...['flat', 'floor', 'building'].map((k) => ({ name: k, label: k === 'flat' ? 'Each flat' : k === 'floor' ? 'Each floor' : 'The building', textarea: true, rows: Math.min(9, m.tests[k].length + 1), value: m.tests[k].map((t) => t.text).join('\n') }))] });
    if (!v) return true;
    const r = await api('PUT', '/api/commissioning/tests', Object.fromEntries(['flat', 'floor', 'building'].map((k) => [k, v[k].split('\n').map((x) => x.trim()).filter(Boolean)])));
    if (r.ok) { s.cm = r; s.cmFlat = null; toast('Saved.'); render(); } else toast(r.error);
    return true;
  }
  if (act === 'cm-tick') {
    const done = el.type === 'checkbox' ? el.checked : el.dataset.done === '1';
    let note = '';
    if (done && /leak|tool/.test(el.dataset.test)) {
      const v = await ask({ title: 'Passed', fields: [{ name: 'note', label: 'Anything to note (optional: readings, what was replaced)', value: '' }], ok: 'Tick it' });
      if (!v) { if (el.type === 'checkbox') el.checked = false; return true; }
      note = v.note;
    }
    const r = await api('POST', '/api/commissioning/tick', { scope, test: el.dataset.test, done, note });
    if (!r.ok) { toast(r.error || "That couldn't be saved."); if (el.type === 'checkbox') el.checked = !el.checked; return true; }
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
  // The Policies page (docs/ui-kit/policies.html): which wins, then each group's policies with a switch
  const p = s.pol;
  const OWN = "The building's own policies";
  const groups = [...new Set([...p.policies.map((x) => x.group), ...(p.can_make ? [OWN] : [])])];
  const customs = p.policies.filter((x) => x.custom);
  const ICON = { [OWN]: 'sliders' };
  const status = (x) => {
    if (x.fixed) return ['ok', 'Ready'];
    if (!x.on) return ['off', 'Switched off'];
    if (x.now) return [/^(none|0\b|nothing)/i.test(x.now) ? 'off' : 'ok', x.now.length > 34 ? `${x.now.slice(0, 32)}…` : x.now];
    if (x.acted != null) return ['ok', `${x.acted} in 30 days`];
    return ['off', 'Ready'];
  };
  const row = (x) => {
    const [tone, word] = status(x);
    const sw = x.fixed ? '<span class="t-small pol__fixed">Always on</span>'
      : x.switch && p.can_change ? `<label class="toggle${x.on ? ' is-on' : ''}"><input type="checkbox" class="toggle__input" data-act="pol-toggle" data-id="${esc(x.id)}"${x.on ? ' checked' : ''} aria-label="${esc(x.name)}"><i aria-hidden="true"></i></label>`
      : `<span class="t-small pol__fixed">${x.on ? 'On' : 'Off'}</span>`;
    const more = [x.what, x.acted != null && x.acted_words ? `${x.acted_words.includes(':') ? x.acted_words.split(':')[0].replace(/^./, (c) => c.toUpperCase()) : 'In the last 30 days'}: ${x.acted}${x.acted_words.includes(':') ? ` ${x.acted_words.split(':')[1].trim()}` : ''}` : ''].filter(Boolean).join(' · ');
    return `<div class="pol${x.on ? '' : ' is-off'}${x.custom ? ' pol--custom' : ''}">${x.custom && p.can_make ? `<span class="pol__order">${customs.indexOf(x) + 1}</span>` : ''}<div><b>${esc(x.name)}</b><small class="policy__what">${esc(more)}</small>${x.now ? `<small class="policy__now">${esc(x.now)}</small>` : ''}${x.link && !x.switch ? `<a class="policy__link t-small" href="${esc(x.link)}">Change it in ${esc(x.linkword)}</a>` : ''}
        ${x.custom && p.can_make ? `<span class="reg__links policy__tools"><button type="button" class="linkbtn" data-act="pol-edit" data-id="${esc(x.custom.id)}">Change<span class="sr"> ${esc(x.name)}</span></button>${customs.indexOf(x) > 0 ? `<button type="button" class="linkbtn" data-act="pol-up" data-id="${esc(x.custom.id)}">Move up<span class="sr"> ${esc(x.name)}</span></button>` : ''}<button type="button" class="linkbtn linkbtn--red" data-act="pol-delete" data-id="${esc(x.custom.id)}">Delete<span class="sr"> ${esc(x.name)}</span></button></span>` : ''}</div>
      <span class="pill pill--${tone}">${esc(word)}</span>${sw}</div>`;
  };
  const order = `<section class="card" aria-labelledby="pg-order"><div class="card__head">${icoSq('layers')}<h3 id="pg-order">Which wins<small>When two policies want different things, the first in this order wins</small></h3></div>
    <div class="card__body"><div class="order"><span>Maintenance mode</span><span>Facilities' own setting on a flat</span><span>The building's own policies</span><span>Empty-flat policies</span></div></div></section>`;
  const cards = groups.map((g) => { const id = `pg-${g.replace(/\W/g, '')}`; const ps = p.policies.filter((x) => x.group === g); return `<section class="card" aria-labelledby="${esc(id)}"><div class="card__head">${icoSq(ICON[g] || (/empty/i.test(g) ? 'home' : 'refresh'))}<h3 id="${esc(id)}">${esc(g)}<small>${g === OWN ? 'Made by Luxeia for this building · the first that applies wins; facilities\' own settings on a flat still win, and a tenant\'s boost still runs' : ps.length === 1 ? '1 policy' : `${ps.length} policies`}</small></h3>${g === OWN ? '<span class="tag">Luxeia only</span>' : ''}</div>
    <div class="card__body pol-list">${ps.map(row).join('') || '<p class="kit-note">None yet.</p>'}</div></section>`; }).join('');
  const head = p.can_make ? `<div class="toolbar--head"><button type="button" class="btn btn--gold" data-act="pol-new">${ico('plus')}Add a policy</button></div>` : '';
  $('page').innerHTML = `${head}<p class="lede page-sub">Everything the building does by itself, each with its own switch; the leak shut-off can't be switched off. ${p.empty_flats} empty flat${p.empty_flats === 1 ? '' : 's'} now · £${p.void_today.pounds.toFixed(2)} of electricity used in empty flats today.</p>
    ${p.maintenance.length ? `<div class="banner">${ico('wrench')}<div><b>In maintenance mode</b>The building leaves these alone: ${p.maintenance.map((fid) => `<a href="#/flat/${encodeURIComponent(fid)}">flat ${esc(fid)}</a>`).join(', ')}.</div></div>` : ''}
    ${order}${cards}`;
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
    opt('occupancy', 'Which flats', w.occupancy, [['any', 'Every flat'], ['empty', 'Empty flats'], ['occupied', 'Let flats']]),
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
  // The Devices page (docs/ui-kit/devices.html): every device, the chosen one beside them, firmware by model
  const d = s.dev;
  const group = (x) => (/radiator|climate|heater/.test(x.type) || /heater/i.test(x.kind) ? 'heaters' : /4pm|light/.test(x.type) ? 'lights'
    : /flood|watergate|valve|moisture/.test(x.type) ? 'water' : /_em_|pm_mini|1pm|meter/.test(x.type) || /meter/i.test(x.kind) ? 'meters' : /display|screen/.test(x.type) ? 'screens' : 'other');
  const bad = (x) => x.missing || (!x.online && !x.sleeps) || x.battery_low;
  const groups = [['all', 'All'], ['needs', 'Needs you'], ['heaters', 'Heaters'], ['lights', 'Lights'], ['water', 'Water'], ['meters', 'Meters'], ['screens', 'Screens'], ['update', 'Newer firmware']];
  const test = { all: () => true, needs: bad, update: (x) => x.update, offline: (x) => !x.online && !x.sleeps, battery: (x) => x.battery_low };
  const inGroup = (k) => (x) => (test[k] || ((y) => group(y) === k))(x);
  if (!groups.some(([k]) => k === s.devf) && !test[s.devf]) s.devf = 'all';
  const f = s.devf || 'all';
  const floors = s.b.floors.map((fl) => fl.id);
  const floor = floors.includes(s.devFloor) ? s.devFloor : 'all';
  const q = (s.devq || '').trim().toLowerCase();
  const list = d.devices.filter(inGroup(f)).filter((x) => floor === 'all' || floorOf(x.flat) === floor)
    .filter((x) => !q || `${x.flat} ${x.name} ${x.kind} ${x.model} ${x.firmware}`.toLowerCase().includes(q))
    .sort((x, y) => bad(y) - bad(x) || x.flat.localeCompare(y.flat, undefined, { numeric: true }) || String(x.name).localeCompare(String(y.name)));
  const key = (x) => `${x.flat}|${x.name}|${x.mac || ''}`;
  const sel = list.find((x) => key(x) === s.devSel) || list[0];
  if (sel) s.devSel = key(sel);
  const word = (x) => (x.missing ? ['urgent', 'Not found'] : x.online ? (x.battery_low ? ['look', 'Battery low'] : ['ok', 'Working']) : x.sleeps ? ['off', 'Asleep'] : ['off', 'Offline']);
  const offline = d.devices.filter((x) => !x.online && !x.sleeps && !x.missing);
  const answering = d.devices.filter((x) => x.online || x.sleeps).length;
  const flatsN = new Set(d.devices.map((x) => x.flat)).size;
  const perFlat = {}; for (const x of d.devices) perFlat[x.flat] = (perFlat[x.flat] || 0) + 1;
  const counts = Object.values(perFlat); const usual = counts.length ? counts.sort((a2, b2) => counts.filter((c) => c === b2).length - counts.filter((c) => c === a2).length)[0] : 0;
  const odd = Object.entries(perFlat).filter(([, n]) => n !== usual);
  const newer = d.devices.filter((x) => x.update);
  const models = {}; for (const x of d.devices) if (x.model) { const m = models[x.model] || (models[x.model] = { n: 0, fw: new Set(), latest: '', update: 0 }); m.n++; if (x.firmware) m.fw.add(x.firmware); if (x.latest && x.latest > m.latest) m.latest = x.latest; if (x.update) m.update++; }
  const pct = (a2, b2) => (b2 ? Math.round(a2 / b2 * 1000) / 10 : 0);
  const stat = (label, icon, tone, value, unit, meter, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div>
      <div class="meter${meter[1] ? ` meter--${meter[1]}` : ''}"><i data-pct="${meter[0]}"></i></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const figures = `<div class="figures">
    ${stat('Devices', 'cpu', '', d.devices.length, `in ${flatsN} flats`, [100, 'ok'], usual ? `${usual} a flat${odd.length ? `, ${odd.slice(0, 2).map(([fl, n]) => `${fl} has ${n}`).join(', ')}${odd.length > 2 ? '…' : ''}` : ''}` : '', '', ' stat--dark')}
    ${stat('Answering', 'signal', 'green', answering, `/ ${d.devices.length}`, [pct(answering, d.devices.length), 'ok'], `${pct(answering, d.devices.length)}%`, 'Live from the floors')}
    ${stat('Offline', 'alert', 'amber', offline.length, offline.length === 1 ? 'device' : 'devices', [pct(offline.length, d.devices.length), 'look'], offline[0] ? `${bare(offline[0].name, offline[0].flat)}, ${offline[0].flat}` : 'Every device answering', offline[1] ? `${bare(offline[1].name, offline[1].flat)}, ${offline[1].flat}` : '')}
    ${stat('Newer firmware', 'refresh', '', newer.length, newer.length === 1 ? 'device' : 'devices', [pct(newer.length, d.devices.length), ''], newer[0] ? `${newer[0].model} ${newer[0].latest}` : 'All up to date', newer.length ? 'Installed by Luxeia' : '')}
  </div>`;
  const chips = `<div class="chips" role="group" aria-label="Show">${groups.map(([k, l]) => `<button type="button" class="chip${f === k ? ' is-on' : ''}" data-act="dev-filter" data-f="${k}" aria-pressed="${f === k}">${l} <b>${d.devices.filter(inGroup(k)).length}</b></button>`).join('')}</div>`;
  const byFloor = floors.length > 1 ? `<div class="view-by kit-push" role="group" aria-label="Floor">${[['all', 'Every floor'], ...floors.map((x) => [x, x])].map(([k, l]) => `<button type="button" class="${k === floor ? 'is-on' : ''}" data-act="dev-floor" data-floor="${esc(k)}" aria-pressed="${k === floor}"${k === 'all' ? '' : ` aria-label="Floor ${esc(k)}"`}>${esc(l)}</button>`).join('')}</div>` : '';
  const rows = list.slice(0, 500).map((x) => { const [k, w] = word(x); return `<button type="button" class="row row--dev row--pick${x === sel ? ' is-selected' : ''}" data-act="devp-pick" data-key="${esc(key(x))}" aria-pressed="${x === sel}"><span class="pill pill--${k}">${esc(w)}</span><span class="row__main"><b>Flat ${esc(x.flat)} · ${esc(bare(x.name, x.flat))}</b><small>${esc(x.model || x.kind)}</small></span><span class="fw">${esc(x.firmware || '')}${x.update ? ` <b>→ ${esc(x.latest || 'newer')}</b>` : ''}</span><span class="row__value">${x.battery == null ? '' : `${Math.round(x.battery)}%`}</span></button>`; }).join('');
  const left = `<section class="card card--scroll devices" aria-labelledby="dv-list"><div class="card__head">${icoSq('cpu')}<h3 id="dv-list">Devices<small>Those needing you first · ${list.length} shown</small></h3><label class="input input--find">${ico('search')}<input id="devq" type="search" placeholder="Find a device" value="${esc(s.devq || '')}" aria-label="Find a flat, device or model"></label></div>
    <div class="card__scroll"><div class="list">${rows || '<div class="empty"><strong>Nothing here</strong><span>No devices match.</span></div>'}</div></div></section>`;
  let detail = '';
  if (sel) {
    const [k, w] = word(sel);
    const flat = s.b.flats[sel.flat] || {};
    const note = sel.missing ? 'The standard flat has it, but it isn\'t in this flat\'s area in its floor\'s Home Assistant. Add it to the area there, or change the standard flat if this flat doesn\'t have one.'
      : !sel.online && !sel.sleeps ? (group(sel) === 'meters' ? 'It\'s only a meter, so nothing stops working. Check its power: an empty flat\'s sockets may be switched off at the board.' : 'Check its power and network; the flat\'s page shows what it affects.')
      : sel.battery_low ? 'Change its battery before it stops reporting.' : sel.update ? 'Newer firmware is waiting. Luxeia installs firmware deliberately, as the devices\' own automatic updates are off.' : 'Nothing needs doing.';
    detail = `<section class="card dev-detail" aria-labelledby="dv-sel"><div class="card__head">${icoSq('cpu')}<h3 id="dv-sel">Flat ${esc(sel.flat)} · ${esc(bare(sel.name, sel.flat))}<small>${esc([sel.model || sel.kind, sel.firmware ? `firmware ${sel.firmware}` : ''].filter(Boolean).join(' · '))}</small></h3><span class="pill pill--${k}">${esc(w)}</span></div>
      <div class="card__body"><dl class="facts"><dt>What it is</dt><dd>${esc(sel.kind)}</dd><dt>Answering</dt><dd>${sel.missing ? 'Not found' : sel.online ? 'Yes' : sel.sleeps ? 'Asleep between reports' : 'No'}</dd>${sel.battery != null ? `<dt>Battery</dt><dd class="${sel.battery_low ? 'up' : ''}">${Math.round(sel.battery)}%</dd>` : ''}${sel.firmware ? `<dt>Firmware</dt><dd>${esc(sel.firmware)}${sel.update ? ` (${esc(sel.latest || 'newer')} waiting)` : ''}</dd>` : ''}<dt>The flat</dt><dd>${flat.occupied ? 'Let' : 'Empty'}</dd></dl>
        <p class="kit-note">${esc(note)}</p>
        <div class="card__actions"><div class="kit-row"><a class="btn btn--secondary btn--sm" href="#/flat/${encodeURIComponent(sel.flat)}/devices">Open flat ${esc(sel.flat)}</a>${can('jobs.manage') ? `<button type="button" class="btn btn--secondary btn--sm" data-act="job-new" data-where="flat:${esc(sel.flat)}">Raise a job</button>` : ''}</div></div></div></section>`;
  }
  const fwRows = Object.entries(models).sort((x, y) => y[1].update - x[1].update || y[1].n - x[1].n || x[0].localeCompare(y[0]));
  const fw = `<section class="card fw-card" aria-labelledby="dv-fw"><div class="card__head">${icoSq('refresh')}<h3 id="dv-fw">Firmware by model<small>Devices' own updates are off; Luxeia installs firmware deliberately</small></h3></div>
    <div class="card__body"><div class="table-wrap fw-wrap"><table class="table fwt"><thead><tr><th>Model</th><th class="num">Count</th><th>Installed</th><th>Newest</th><th>Status</th></tr></thead><tbody>
      ${fwRows.map(([m, v]) => `<tr><td><b>${esc(m)}</b></td><td class="num">${v.n}</td><td>${esc([...v.fw].sort().join(', ') || '–')}</td><td>${esc(v.latest || [...v.fw].sort().pop() || '–')}</td><td><span class="pill pill--${v.update ? 'look' : 'ok'}">${v.update ? `${v.update} to update` : 'Up to date'}</span></td></tr>`).join('') || '<tr><td colspan="5">No models reported.</td></tr>'}
    </tbody></table></div></div></section>`;
  const head = `<div class="toolbar--head"><a class="btn btn--secondary" href="/api/devices.csv" download>${ico('upload')}Download the list</a></div>`;
  $('page').innerHTML = `${head}<p class="lede page-sub">Every device the floors' Home Assistant found in the flats' areas: ${d.devices.length} in ${flatsN} flats.</p>${figures}<div class="kit-row dev-tools">${chips}${byFloor}</div>
    <div class="split-dev">${left}<div class="col2">${detail}${fw}</div></div>`;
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
  // Ask Luxeia (docs/ui-kit/support.html): the request on the left, the building's requests on the right
  const d = s.supDraft || (s.supDraft = { urgency: 'normal' });
  const form = `<section class="card support-form" aria-labelledby="sup-h"><div class="card__head">${icoSq('help')}<h3 id="sup-h">Ask for help<small>It becomes a support request; the answer comes to your email</small></h3></div>
    <div class="card__body">
      <div class="two"><label class="field"><span>It's about</span><select id="sup-kind">${Object.entries(SUPPORT_KINDS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
        <label class="field"><span>Which flat (optional)</span><select id="sup-flat"><option value="">Not one flat</option>${flats.map((f) => `<option value="${esc(f)}">Flat ${esc(f)}</option>`).join('')}</select></label></div>
      <label class="field"><span>How urgent</span><select id="sup-urgency">${Object.entries(SUPPORT_URGENCY).map(([k, v]) => `<option value="${k}"${d.urgency === k ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
      <label class="field"><span>In a few words</span><input id="sup-subject" type="text" maxlength="120" placeholder="For example: flat 3.04's heating won't come on"></label>
      <label class="field"><span>What's happening, and what you've tried</span><textarea id="sup-detail" rows="6" maxlength="4000"></textarea><small>It goes with your name and email (${esc(s.me.email)}), for the reply.</small></label>
      <div class="banner">${ico('help')}<div><b>Not for emergencies</b>For a leak, water or anything unsafe, deal with it on site first: the app's alerts say what to do. Urgent alerts nobody answers reach Luxeia by themselves.</div></div>
      <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--primary" data-act="sup-send">Send to Luxeia</button></div></div>
    </div></section>`;
  const reqs = s.sup.requests.map((r) => `<div class="supr msg"><span class="pill pill--${r.status === 'sent' ? 'info' : 'look'}">${r.status === 'sent' ? 'Sent' : 'Waiting to send'}</span>
      <div><b>${esc(r.id)} · ${esc(r.subject)}</b><small>${esc(SUPPORT_KINDS[r.kind] || r.kind)}${r.flat ? ` · flat ${esc(r.flat)}` : ''}${r.urgency !== 'normal' ? ` · ${esc(SUPPORT_URGENCY[r.urgency].split(':')[0])}` : ''} · asked by ${esc(r.name)} · ${esc(when(r.at))}</small><p class="supr__text">${esc(r.detail)}</p>
        ${r.status !== 'sent' ? `<small>${esc(r.why || '')}. It tries again every 10 minutes.</small>` : ''}</div>
      ${r.status !== 'sent' ? `<button type="button" class="btn btn--secondary btn--sm" data-act="sup-retry" data-id="${esc(r.id)}">Try again now</button>` : '<span></span>'}</div>`).join('');
  const list = `<section class="card card--scroll" aria-labelledby="sup-list"><div class="card__head">${icoSq('message')}<h3 id="sup-list">${can('staff') ? 'Requests from this building' : 'Your requests'}<small>Newest first</small></h3></div>
    <div class="card__scroll"><div class="msgs">${reqs || '<div class="empty"><span>None yet.</span></div>'}</div></div></section>`;
  $('page').innerHTML = `<p class="lede page-sub">Something the building can't sort out by itself? Tell Luxeia here: it goes to Luxeia's support team as a ticket, and the answer comes by email.</p><div class="split-sup">${form}${list}</div>`;
  $('sup-urgency').onchange = (e) => { d.urgency = e.target.value; };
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

// --- a flat's page (docs/ui-kit/flat-*.html): Overview, Devices, Tenancy and History tabs ------------
const FLAT_TABS = [['overview', 'Overview'], ['devices', 'Devices'], ['tenancy', 'Tenancy'], ['history', 'History']];
const flatTab = () => { const t = location.hash.split('/')[3] || 'overview'; return FLAT_TABS.some(([k]) => k === t) ? t : 'overview'; };
const actRow = (t, title, sub, pill = '') => `<div class="act"><time>${esc(t)}</time><div><b>${title}</b><span>${sub}</span>${pill}</div></div>`;
const logRow = (e) => actRow(when(e.at), esc(e.what), `${esc(e.by)}${e.reason ? ` · “${esc(e.reason)}”` : ''}`);
// What the flat's own figures say: today's hours, or a few days' days, from the reports (Home Assistant's statistics)
function flatReport(fid, days) {
  const key = `${fid}:${days}`;
  if (!can('reports') && !can('view')) return null;
  const hit = s.flatRep && s.flatRep[key];
  if (hit && (hit.loading || Date.now() - hit.at < 300000)) return hit.r || null;
  s.flatRep = s.flatRep || {};
  s.flatRep[key] = { loading: true, at: Date.now(), r: hit && hit.r };
  const last = todayISO();
  const d = new Date(`${last}T12:00:00Z`); d.setUTCDate(d.getUTCDate() - (days - 1));
  api('GET', `/api/reports?from=${d.toISOString().slice(0, 10)}&to=${last}`).then((r) => {
    s.flatRep[key] = { at: Date.now(), r: r.ok ? r.report : null };
    if (route().page === 'flat' && route().id === fid) soon();
  });
  return hit ? hit.r : null;
}
// This flat's row, and the floor's average occupied flat, for each bucket
function flatSeries(rep, fid, key) {
  if (!rep) return null;
  const row = rep.flats.find((f) => f.flat === fid);
  if (!row) return null;
  const mates = rep.flats.filter((f) => f.floor === row.floor && f.flat !== fid && f.occupied_hours > 0);
  const mine = row.series[key] || [];
  const avg = mine.map((_, i) => { const v = mates.map((m) => (m.series[key] || [])[i]).filter((x) => x != null); return v.length ? v.reduce((a, c) => a + c, 0) / v.length : null; });
  return { mine, avg, buckets: rep.range.buckets, period: rep.range.period };
}
const sum = (a) => (a || []).reduce((t, v) => t + (v || 0), 0);
function bucketWord(b, period) {
  const d = new Date(b * 1000);
  return period === 'hour' ? time(d).replace(':00', '') : new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: tz() }).format(d);
}
// A line chart (one or two lines) and a bar chart, drawn the same size with the same axis gutter, so charts side by side line up
// Every chart has its figures as a table (read by screen readers; the card stays the height it is)
function figTable(title, labels, cols) {
  const fmt = (v) => (v == null ? '–' : (Math.abs(v) >= 10 ? Math.round(v) : Math.round(v * 10) / 10));
  return `<table class="sr"><caption>${esc(title)}: the figures</caption><thead><tr><th scope="col">When</th>${cols.map((c) => `<th scope="col">${esc(c.name)}</th>`).join('')}</tr></thead>
    <tbody>${labels.map((l, i) => `<tr><th scope="row">${esc(l)}</th>${cols.map((c) => `<td>${fmt(c.data[i])}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
}
function lineChart(id, series, unit, labels, bars = null) {
  const W = 470, H = 170, L = 36, B = 150, T = 18;
  const vals = series.flatMap((x) => x.data).filter((v) => v != null);
  if (!vals.length) return `<p class="kit-note">No readings yet for this period.</p>`;
  const lo = Math.floor(Math.min(...vals) - 1), hi = Math.ceil(Math.max(...vals) + 1);
  const n = Math.max(...series.map((x) => x.data.length));
  const x = (i) => L + (n <= 1 ? 0 : i * (W - L) / (n - 1)), y = (v) => B - (v - lo) / (hi - lo || 1) * (B - T);
  const ticks = [lo, (lo + hi) / 2, hi];
  const path = (data) => data.map((v, i) => (v == null ? null : `${x(i).toFixed(1)} ${y(v).toFixed(1)}`)).filter(Boolean).map((pt, i) => `${i ? 'L' : 'M'}${pt}`).join(' ');
  const step = Math.ceil(n / 7);
  return `<svg viewBox="0 0 ${W} ${H + 12}" role="img" aria-labelledby="${id}"><g class="grid">${ticks.map((t) => `<line x1="${L}" x2="${W}" y1="${y(t)}" y2="${y(t)}"/>`).join('')}</g>
    <g class="axis">${ticks.map((t) => `<text x="0" y="${y(t) + 4}">${Math.round(t)}${unit}</text>`).join('')}${labels.map((l, i) => (i % step ? '' : `<text x="${x(i) - 8}" y="${H + 8}">${esc(l)}</text>`)).join('')}</g>
    ${bars ? (() => { const top = Math.max(...bars.map((v) => v || 0)) || 1, bw = Math.max(3, (W - L) / bars.length * 0.5); return bars.map((v, i) => (v ? `<rect class="f3 is-soft" x="${(x(i) - bw / 2).toFixed(1)}" y="${(B - v / top * 40).toFixed(1)}" width="${bw.toFixed(1)}" height="${(v / top * 40).toFixed(1)}" rx="2"/>` : '')).join(''); })() : ''}
    ${series.map((sr, k) => `<path class="s${k + 1} line" fill="none" stroke-width="${k ? 2 : 2.5}"${k ? ' stroke-dasharray="5 4"' : ''} d="${path(sr.data)}"/>`).join('')}</svg>${figTable(series[0].title || 'Chart', labels, [...series.map((sr, k) => ({ name: sr.name || (k ? 'Floor average' : 'This flat') + ` (${unit})`, data: sr.data })), ...(bars ? [{ name: 'Electricity (kWh)', data: bars }] : [])])}`;
}
function barChart(id, mine, avg, labels, unit, title = 'Chart') {
  const W = 470, H = 170, L = 36, B = 150, T = 18;
  const vals = [...mine, ...avg].filter((v) => v != null);
  if (!vals.length) return `<p class="kit-note">No readings yet for this period.</p>`;
  const top = Math.max(...vals) * 1.1 || 1, n = mine.length, slot = (W - L) / n, bw = Math.min(22, slot * 0.36);
  const y = (v) => B - (v || 0) / top * (B - T);
  const ticks = [0, top / 2, top];
  const step = Math.ceil(n / 7);
  return `<svg viewBox="0 0 ${W} ${H + 12}" role="img" aria-labelledby="${id}"><g class="grid">${ticks.map((t) => `<line x1="${L}" x2="${W}" y1="${y(t)}" y2="${y(t)}"/>`).join('')}</g>
    <g class="axis">${ticks.map((t) => `<text x="0" y="${y(t) + 4}">${t >= 10 ? Math.round(t) : t.toFixed(1)}${unit}</text>`).join('')}${labels.map((l, i) => (i % step ? '' : `<text x="${L + i * slot + 2}" y="${H + 8}">${esc(l)}</text>`)).join('')}</g>
    ${mine.map((v, i) => `<rect class="f1" x="${(L + i * slot + slot / 2 - bw - 1).toFixed(1)}" y="${y(v).toFixed(1)}" width="${bw.toFixed(1)}" height="${(B - y(v)).toFixed(1)}" rx="3"/>${avg[i] == null ? '' : `<rect class="f2 is-soft" x="${(L + i * slot + slot / 2 + 1).toFixed(1)}" y="${y(avg[i]).toFixed(1)}" width="${bw.toFixed(1)}" height="${(B - y(avg[i])).toFixed(1)}" rx="3"/>`}`).join('')}</svg>${figTable(title, labels, [{ name: 'This flat', data: mine }, { name: 'Floor average', data: avg }])}`;
}

function flatPage(fid) {
  const st = s.b.flats[fid];
  $('title').textContent = `Flat ${fid}`;
  if (!st) {
    $('page').innerHTML = `<div class="card empty"><strong>Not heard from yet</strong>Floor ${esc(floorOf(fid) || '?')}'s controller hasn't sent this flat's state.</div>`;
    return;
  }
  const tab = flatTab();
  const tenancy = (s.b.tenancies || []).find((t) => t.flat === fid && t.start <= todayISO() && todayISO() <= t.end);
  const all = s.b.floors.flatMap((f) => f.flats);
  const i = all.indexOf(fid);
  const prev = i > 0 ? all[i - 1] : null, next = i >= 0 && i < all.length - 1 ? all[i + 1] : null;
  const alerts = st.alerts || [];
  const red = alerts.some((a) => a.level === 'red');
  // The flat in a line of pills, under its title
  const pills = [
    `<span class="pill pill--plain ${st.occupied ? 'pill--gold' : 'pill--off'}">${st.occupied ? 'Let' : 'Empty'}</span>`,
    `<span class="tag">Floor ${esc(floorOf(fid))}</span>`,
    !can('tenancies') ? '' : tenancy ? `<span class="tag chip">Tenancy until ${esc(dateText(tenancy.end))}</span>` : '<span class="tag chip">No tenancy today</span>',
    ...alerts.slice(0, 2).map((a) => `<span class="pill pill--${a.level === 'red' ? 'urgent' : 'look'}">${esc(a.short || (a.level === 'red' ? 'Urgent' : 'Needs a look'))}</span>`),
    st.offline ? `<span class="pill pill--off">${st.offline} device${st.offline === 1 ? '' : 's'} not answering</span>` : '',
    st.maintenance ? '<span class="pill pill--look pill--plain">Maintenance mode</span>' : '',
    st.away ? `<span class="pill pill--gold">Away until ${esc(dateText(st.away.back))}</span>` : '',
    ...(st.policies || []).map((pid) => `<span class="tag">Policy: ${esc(policyName(pid))}</span>`),
  ].filter(Boolean).join('');
  const head = `<div class="kit-row chips flat-pills">${pills}</div>
    <div class="kit-row flat-tabs"><nav class="tabs" aria-label="Flat ${esc(fid)}">${FLAT_TABS.map(([k, label]) => `<a href="#/flat/${encodeURIComponent(fid)}/${k}" class="${k === tab ? 'is-on' : ''}"${k === tab ? ' aria-current="page"' : ''}>${esc(label)}${k === 'devices' ? ` · ${(st.devices || []).length}` : ''}</a>`).join('')}</nav>
      <span class="kit-row flat-step">${prev ? `<a class="btn btn--secondary btn--sm" href="#/flat/${encodeURIComponent(prev)}/${tab}">${ico('chev-left')}<span class="sr">Flat </span>${esc(prev)}</a>` : ''}${next ? `<a class="btn btn--secondary btn--sm" href="#/flat/${encodeURIComponent(next)}/${tab}"><span class="sr">Flat </span>${esc(next)}${ico('chev-right')}</a>` : ''}</span></div>`;
  // The page's own buttons, beside its title
  const acts = [];
  if (can('control') && !st.maintenance) acts.push(`<button type="button" class="btn btn--secondary" data-act="mm-start">${ico('wrench')}Maintenance mode</button>`);
  if (can('messages')) acts.push(`<button type="button" class="btn btn--secondary" data-act="msg-new" data-to="flat:${esc(fid)}">${ico('message')}Send a message</button>`);
  if (acts.length) $('page-actions').innerHTML = acts.join('');
  const body = { overview: flatOverview, devices: flatDevices, tenancy: flatTenancy, history: flatHistory }[tab](fid, st, tenancy, red);
  $('page').innerHTML = head + body;
  for (const el of document.querySelectorAll('.v2 .meter i[data-pct]')) el.style.width = `${Math.max(0, Math.min(100, Number(el.dataset.pct)))}%`;
  if (!s.flatLog || s.flatLog.fid !== fid) loadFlatLog(fid);
}

// What a flat's heating is set to: the building's temperature, or in maintenance mode what the heaters
// themselves are set to by hand (the owner, 22 December 2026: "set 12°" while its heater was at 30°
// confused). null when they differ or none says
// Each heater and towel rail on or off, by facilities (docs/ui-kit/heaters-colour-by.html): off stays off
// until turned back on, shown in amber with who and when
function powerRows(fid, list) {
  if (!list.length) return '';
  return `<div class="heat-switches">${list.map((x) => {
    const off = !!x.off_by;
    const when = off && x.off_by.at ? time(new Date(x.off_by.at * 1000)) : '';
    const said = !x.online ? 'Not responding' : off ? `Off since ${when}${x.off_by.by ? `, by ${x.off_by.by}` : ''}` : x.on ? 'On' : 'Off';
    return `<div class="heat-switch"><span class="heat-switch__name"><b>${esc(x.name)}</b><small>${esc(said)}${off && x.off_by.reason ? ` · ${esc(x.off_by.reason)}` : ''}</small>${off ? '<span class="pill pill--look">Off by facilities</span>' : ''}</span>
      ${can('control') && x.online ? `<button type="button" class="tog${off ? '' : ' is-on'}" role="switch" aria-checked="${!off}" aria-label="${esc(x.name)} on" data-act="heater-power" data-heater="${esc(x.entity)}" data-name="${esc(x.name)}" data-on="${off ? '1' : '0'}"></button>` : ''}</div>`;
  }).join('')}</div>`;
}

function heatSetting(st) {
  const h = st.heating;
  if (!h) return null;
  if (!st.maintenance) return h.target;
  const sets = (h.heaters || []).filter((x) => x.online && x.mode !== 'off' && x.set != null).map((x) => x.set);
  return sets.length && sets.every((v) => v === sets[0]) ? sets[0] : null;
}

const bare = (name, fid) => String(name || '').replace(new RegExp(`^${String(fid).replace('.', '\\.')}\\s+`), '');

function flatOverview(fid, st, tenancy) {
  const h = st.heating, v = st.ventilation, w = st.water, env = st.environment || {}, p = st.power || {};
  const pend = (k) => (s.pending.has(`${fid}:${k}`) ? ' is-busy' : '');
  const waterOff = w && (w.valve === 'closed' || w.latched || w.closed_by_facilities);
  const devs = st.devices || [];
  const banners = (st.alerts || []).map((a) => {
    const btn = unblockButton({ ...a, flat: fid }, floorOf(fid));
    return `<div class="banner banner--${a.level === 'red' ? 'red' : 'amber'} alert alert--${a.level}">${ico(a.level === 'red' ? 'alert' : 'bell')}<div><b class="alert__text">${esc(a.text)}</b><span class="alert__do">${esc(a.do)}</span></div>${btn}</div>`;
  }).join('');
  const away = st.away ? (() => {
    const a = st.away, warm = a.warm_from ? new Date(a.warm_from * 1000) : null;
    return `<div class="banner away-card">${ico('calendar')}<div><b>Going away</b><span>The tenant is away until ${esc(dateText(a.back))}${a.by ? `, set from ${esc(a.by)}` : ''}. The building keeps the heating low and the towel rail and lights off${warm ? `, and the heating comes back at ${esc(time(warm))} on ${esc(dateText(new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(warm)))}` : ''}.${a.controls_until ? ` The controls are open on the flat's screen until ${esc(time(new Date(a.controls_until * 1000)))}.` : ''}</span></div>${can('control') ? `<button type="button" class="btn btn--secondary btn--sm${pend('away')}" data-act="away-end">End going away</button>` : ''}</div>`;
  })() : '';
  const mm = st.maintenance ? (() => {
    const m = st.maintenance, late = !m.permanent && m.until * 1000 < now().getTime();
    const mayEnd = can('control') && (!m.permanent || (s.me && s.me.role === 'owner'));
    return `<section class="card mm-card${late ? ' mm-card--late card--look' : ''}" aria-labelledby="c-mm"><div class="card__head">${icoSq('wrench', late ? 'amber' : '')}<h3 id="c-mm">${m.permanent ? 'Permanent maintenance mode' : 'Maintenance mode'}<small>${m.scope === 'floor' ? `With the rest of floor ${esc(floorOf(fid))}` : 'This flat'}</small></h3></div>
      <div class="card__body"><p class="kit-note">Since ${esc(when(m.since))}${m.by ? ` (${esc(m.by)})` : ''}${m.reason ? `: “${esc(m.reason)}”` : ''}. ${m.permanent ? 'Until Luxeia ends it.' : late ? `<strong>It was planned to end at ${esc(when(m.until))}.</strong>` : `Planned to end at ${esc(when(m.until))}.`}</p>
      <p class="kit-note">Everything is set by hand: the flat's screen and the controls here work the devices directly, each heater and the towel rail can be set below, and the heaters' own buttons are unlocked. The building's settings wait until it ends; the leak shut-off still works.</p>
      ${mayEnd ? `<div class="kit-row"><button type="button" class="btn btn--primary btn--sm" data-act="mm-end">End maintenance mode</button>${m.permanent ? '' : '<button type="button" class="btn btn--secondary btn--sm" data-act="mm-extend">Extend it</button>'}</div>` : m.permanent && can('control') ? '<p class="kit-note">Only Luxeia ends permanent maintenance mode.</p>' : ''}</div></section>`;
  })() : '';
  // The five readings, only those the flat has
  const today = flatReport(fid, 1);
  const ts = (k) => flatSeries(today, fid, k);
  const kwh = ts('kwh'), lit = ts('litres');
  const meter = (pct, tone = '') => `<div class="meter${tone ? ` meter--${tone}` : ''}"><i data-pct="${Math.round(pct)}"></i></div>`;
  const stat = (label, icon, value, unit, bar, left, right, tone = '') => `<div class="stat"><div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div><div class="stat__value">${value}<small>${unit}</small></div>${bar}<div class="stat__sub"><span>${left}</span><span>${right}</span></div></div>`;
  const figs = [];
  const setTo = heatSetting(st);
  const none = (label, icon, why) => `<div class="stat stat--none"><div class="stat__top">${esc(label)}${icoSq(icon)}</div><div class="stat__value">–</div>${meter(0)}<div class="stat__sub"><span>${esc(why)}</span></div></div>`;
  if (!('temperature' in env)) figs.push(none('Room', 'thermo', 'No room temperature here'));
  else figs.push(stat('Room', 'thermo', env.temperature == null ? '–' : deg(env.temperature), setTo != null ? `set ${deg(setTo)}` : st.maintenance && h ? 'set by hand' : '', meter(env.temperature == null ? 0 : (env.temperature - 10) / 15 * 100, 'ok'), setTo != null && env.temperature != null ? (Math.abs(env.temperature - setTo) <= 1 ? 'Just right' : env.temperature < setTo ? 'Warming up' : 'Above its setting') : '', h ? (st.maintenance ? 'Maintenance mode' : `${deg(h.min)} to ${deg(h.max)}`) : ''));
  if (!('humidity' in env)) figs.push(none('Humidity', 'drop', 'No humidity sensor here'));
  else figs.push(stat('Humidity', 'drop', env.humidity == null ? '–' : Math.round(env.humidity), '%', meter(env.humidity || 0, env.humidity > 65 ? 'look' : 'ok'), env.humidity == null ? 'No reading' : env.humidity > 65 ? 'Damp' : env.humidity < 30 ? 'Dry' : 'Comfortable', '40–60%'));
  if (!('co2' in env)) figs.push(none('Air quality', 'wind', 'No air sensor in this flat'));
  else figs.push(stat('CO₂', 'wind', env.co2 == null ? '–' : Math.round(env.co2), 'ppm', meter((env.co2 || 0) / 20, env.co2 > 1000 ? 'look' : 'ok'), env.co2 == null ? 'No reading' : env.co2 > 1000 ? 'Stuffy' : 'Fresh', 'Stuffy above 1,000'));
  if (!('whole_flat' in p)) figs.push(none('Power now', 'bolt', 'No energy meter here'));
  else figs.push(stat('Power now', 'bolt', p.whole_flat == null ? '–' : Math.round(p.whole_flat), 'W', meter(Math.min(100, (p.whole_flat || 0) / 20)), kwh ? `${sum(kwh.mine).toFixed(1)} kWh today` : '', kwh ? `average ${sum(kwh.avg).toFixed(1)}` : ''));
  if (!(w && w.meter)) figs.push(none('Water today', 'drop', 'No water meter here'));
  else { const mine = lit ? sum(lit.mine) : null, avg = lit ? sum(lit.avg) : null; figs.push(stat('Water today', 'drop', mine == null ? '–' : Math.round(mine), 'litres', meter(avg ? Math.min(100, mine / (avg * 2) * 100) : 0, avg && mine > avg * 1.2 ? 'look' : ''), avg != null ? `Floor average ${Math.round(avg)}` : '', avg ? `<span class="${mine > avg ? 'up' : 'down'}">${mine > avg ? '+' : '−'}${Math.abs(Math.round((mine - avg) / avg * 100))}%</span>` : '')); }
  // Every flat's cards in the same place (the owner, 22 December 2026: "everything has a dedicated home"):
  // nine slots in a fixed order; one the flat lacks stays as a dashed outline saying so
  const slot = {};
  const cards = { push: (html) => { const id = (html.match(/aria-labelledby="(c-[a-z]+)"/) || [])[1]; slot[id] = html; } };
  const emptySlot = (id, icon, title, sub, what) => `<section class="card card--empty" aria-labelledby="${id}"><div class="card__head">${icoSq(icon)}<h3 id="${id}">${esc(title)}<small>${esc(sub)}</small></h3></div>
    <div class="card__body"><div class="empty-slot"><b>${esc(what[0])}</b><span>${esc(what[1])}</span></div></div></section>`;
  const area = 'its floor’s Home Assistant area';
  if (!devs.length) slot.none = (`<section class="card"><div class="card__head">${icoSq('cpu')}<h3>Devices</h3></div><div class="card__body"><p class="kit-note">No devices yet. Put the flat's devices in its area in its floor's Home Assistant: they show here by themselves.</p></div></section>`);
  if (h) {
    const set = h.override && h.override.target != null;
    cards.push(`<section class="card" aria-labelledby="c-heat"><div class="card__head">${icoSq('thermo')}<h3 id="c-heat">Heating<small>${st.maintenance ? 'Set by hand (maintenance mode)' : set ? 'Set by you' : st.occupied ? "The tenant's choice" : 'The building sets it'}</small></h3><span class="pill pill--${!h.online ? 'off' : h.heating ? 'ok' : 'off'}">${!h.online ? 'Not responding' : h.heating ? 'Heating' : 'Not heating'}</span></div>
      <div class="card__body"><div class="stat__value">${esc(deg(h.current))}<small>room</small></div>
      <dl class="facts">${(() => {
        // One heater: its setting is the flat's, so no line of its own (the owner, 22 December 2026)
        const hs = h.heaters || [], one = hs.length === 1 ? hs[0] : null;
        const setBtn = (x) => (st.maintenance && x.online && can('control') ? ` <button type="button" class="linkbtn${pend('heat')}" data-act="heater-set" data-heater="${esc(x.entity)}" data-name="${esc(bare(x.name, fid))}" data-set="${esc(x.set ?? '')}">Set it<span class="sr"> (${esc(bare(x.name, fid))})</span></button>` : '');
        if (st.maintenance) {
          const v = one ? (!one.online ? 'Not responding' : one.mode === 'off' ? 'Off' : `${esc(deg(one.set))}`) : setTo != null ? esc(deg(setTo)) : 'Each by hand, below';
          return `<dt>${one ? 'Heater set to' : 'Heaters set to'}</dt><dd class="heater-row">${v}${h.heating ? ' · heating' : ''}${one ? setBtn(one) : ''}</dd>`;
        }
        return `<dt>Keeping it at</dt><dd>${esc(deg(h.target))}${h.heating ? ' · heating' : ''}${one && one.online && one.by_room ? '<small class="t-small"> · worked from the room’s reading</small>' : ''}</dd>`;
      })()}
        <dt>Tenant can choose</dt><dd>${st.maintenance ? 'Anything, from the screen (maintenance mode)' : set ? 'No: set by you' : `${esc(deg(h.min))} to ${esc(deg(h.max))}`}</dd>
        ${(h.heaters || []).length < 2 ? '' : (h.heaters || []).map((x) => `<dt>${esc(bare(x.name, fid))}</dt><dd class="heater-row">${!x.online ? 'Not responding' : x.mode === 'off' ? 'Off' : `Set to ${esc(deg(x.set))}${x.reads != null ? ` · reads ${esc(deg(x.reads))}` : ''}`}${x.online && x.by_room && !st.maintenance ? '<small class="t-small"> · worked from the room’s reading</small>' : ''}${st.maintenance && x.online && can('control') ? ` <button type="button" class="linkbtn${pend('heat')}" data-act="heater-set" data-heater="${esc(x.entity)}" data-name="${esc(bare(x.name, fid))}" data-set="${esc(x.set ?? '')}">Set it<span class="sr"> (${esc(bare(x.name, fid))})</span></button>` : ''}</dd>`).join('')}</dl>
        ${powerRows(fid, (h.heaters || []).map((x) => ({ entity: x.entity, name: bare(x.name, fid), online: x.online, on: x.mode !== 'off', off_by: x.off_by })))}
        ${(h.heaters || []).length && can('control') && !st.maintenance ? '<p class="kit-note">The building sets each heater from the flat\'s temperature. To set heaters by hand, put the flat in maintenance mode.</p>' : ''}
      ${can('control') ? `<div class="card__actions"><span class="kit-note">${st.maintenance ? `Sets every heater to it now${(h.heaters || []).length > 1 ? '; set one heater by hand above' : ''}.` : 'Changing it here takes over from the tenant.'}</span><div class="kit-row"><button type="button" class="btn btn--secondary btn--sm${pend('heat')}" data-act="heat-fixed">Set a temperature</button><button type="button" class="btn btn--secondary btn--sm${pend('heat')}" data-act="heat-max">Set a maximum</button>${h.override ? `<button type="button" class="btn btn--quiet btn--sm${pend('heat')}" data-act="heat-clear">Give control back</button>` : ''}</div></div>` : ''}</div></section>`);
  }
  if (v) {
    // An MVHR with Boost, Purge and Bypass relays: just those three buttons (the owner, 21 December 2026)
    const mvhr = (v.modes || []).includes('purge') || !!v.bypass;
    cards.push(`<section class="card" aria-labelledby="c-air"><div class="card__head">${icoSq('wind')}<h3 id="c-air">Fresh air<small>Set by ${v.override ? 'you' : v.purge_until ? 'a purge you started' : st.occupied ? 'the tenant' : 'the building'}</small></h3><span class="pill pill--${v.online ? 'ok' : 'off'}">${v.online ? esc(MODES[v.mode] || v.mode || '–') : 'Not responding'}</span></div>
      <div class="card__body"><dl class="facts"><dt>Running</dt><dd>${v.online ? esc(MODES[v.mode] || v.mode || '–') : 'Not responding'}${v.purge_until ? ` · purging until ${esc(time(new Date(v.purge_until * 1000)))}` : v.boost_until ? ` · boost until ${esc(time(new Date(v.boost_until * 1000)))}` : ''}</dd>
        ${mvhr && v.relays ? ['boost', 'purge', 'bypass'].filter((k) => v.relays[k]).map((k) => `<dt>${k === 'boost' ? 'Boost works' : k === 'purge' ? 'Purge works' : 'Bypass works'}</dt><dd class="relay-row">${esc(v.relays[k])}</dd>`).join('') : ''}
        ${v.bypass ? `<dt>Summer bypass</dt><dd class="bypass-row">${v.bypass.open == null ? 'Not responding' : v.bypass.open ? 'Open' : 'Closed'}<small class="t-small"> · ${esc(BYPASS_SET[v.bypass.set] || '')}</small></dd>` : ''}</dl>
      ${can('control') ? (mvhr ? `<div class="card__actions"><span class="kit-note">${v.purge_until ? 'The MVHR runs a purge for its own set time.' : 'Boost runs for ' + esc(v.boost_minutes || 30) + ' minutes; a purge for the MVHR\'s own set time.'}</span><div class="kit-row mvhr-row">
        ${(v.modes || []).includes('boost') ? `<button type="button" class="btn btn--sm ${v.boost_until ? 'btn--primary' : 'btn--secondary'}${pend('air')}" data-act="air-boost" aria-pressed="${v.boost_until ? 'true' : 'false'}">Boost</button>` : ''}
        ${(v.modes || []).includes('purge') ? `<button type="button" class="btn btn--sm ${v.purge_until ? 'btn--primary' : 'btn--secondary'}${pend('air')}" data-act="air-purge" aria-pressed="${v.purge_until ? 'true' : 'false'}"${v.purge_until ? ' aria-disabled="true"' : ''}>Purge</button>` : ''}
        ${v.bypass ? `<button type="button" class="btn btn--sm ${v.bypass.open ? 'btn--primary' : 'btn--secondary'}${pend('air')}" data-act="air-bypass-toggle" aria-pressed="${v.bypass.open ? 'true' : 'false'}">Bypass</button>` : ''}
        ${v.override || (v.bypass && (v.bypass.set === 'open' || v.bypass.set === 'closed')) ? `<button type="button" class="btn btn--quiet btn--sm${pend('air')}" data-act="air-clear">Give control back</button>` : ''}</div></div>`
        : `<div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary btn--sm${pend('air')}" data-act="air-set">Set the fresh air</button>
        ${v.override ? `<button type="button" class="btn btn--quiet btn--sm${pend('air')}" data-act="air-clear">Give control back</button>` : ''}</div></div>`) : ''}</div></section>`);
  }
  if (w) {
    const note = !w.latched ? '' : w.valve == null
      ? (w.leak ? 'The sensor under the shower is wet. This flat has no water valve: turn the water off at its stopcock.' : 'The sensor is dry now. Clear the alert once the flat has been checked.')
      : (w.leak ? 'The sensor under the shower is wet. Dry it before turning the water back on.' : 'Off after a leak. The sensor is dry now.');
    cards.push(`<section class="card${w.latched ? ' card--urgent' : ''}" aria-labelledby="c-water"><div class="card__head">${icoSq('drop', w.latched ? 'red' : '')}<h3 id="c-water">Water<small>${w.valve == null ? 'No valve: the stopcock' : 'The flat’s valve'}</small></h3><span class="pill pill--${w.leak ? 'urgent' : waterOff ? 'look' : 'ok'}">${w.leak ? 'Leak' : waterOff ? 'Off' : 'On'}</span></div>
      <div class="card__body">${note ? `<p class="note note--red kit-note">${esc(note)}</p>` : ''}
      <dl class="facts">${w.valve == null ? '' : `<dt>Valve</dt><dd>${esc({ open: 'On', closed: 'Off', opening: 'Turning on…', closing: 'Turning off…' }[w.valve] || 'Not responding')}</dd>`}
        ${w.sensor ? `<dt>Leak sensor</dt><dd>${w.leak ? 'Wet' : 'Dry'}${w.sensor_battery != null ? ` · battery ${Math.round(w.sensor_battery)}%` : ''}</dd>` : ''}
        ${w.meter ? `<dt>Flow</dt><dd>${w.flow == null ? '–' : `${w.flow} L/min`}</dd>` : ''}</dl>
      ${!can('water') ? '' : w.valve == null ? (w.latched ? `<div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--primary btn--sm${pend('water')}" data-act="leak-clear">Clear the leak alert</button></div></div>` : '')
        : `<div class="card__actions"><div class="kit-row">${waterOff ? `<button type="button" class="btn btn--primary btn--sm${pend('water')}" data-act="water-on">Turn the water back on</button>` : `<button type="button" class="btn btn--danger-outline btn--sm${pend('water')}" data-act="water-off">Turn the water off</button>`}</div></div>`}</div></section>`);
  }
  if ((st.lights || []).length) {
    const on = st.lights.filter((l) => l.on).length;
    cards.push(`<section class="card" aria-labelledby="c-lights"><div class="card__head">${icoSq('bulb')}<h3 id="c-lights">Lights<small>${on} of ${st.lights.length} on</small></h3>${can('control') && st.lights.length > 1 ? `<button type="button" class="btn btn--quiet btn--sm${pend('lights')}" data-act="lights-off">All off</button>` : ''}</div>
      <div class="card__body"><div class="ltiles ltiles--${Math.min(4, st.lights.length)}">${st.lights.map((l) => `<button type="button" class="ltile${l.on ? ' is-on' : ''}${pend(`light:${l.circuit}`)}" data-act="light" data-circuit="${l.circuit}" aria-pressed="${l.on ? 'true' : 'false'}"${can('control') ? '' : ' disabled'}>${ico('bulb')}<b title="${esc(l.name)}">${esc(l.name)}</b><span>${l.on === null ? 'Not responding' : l.on ? 'On' : 'Off'}</span></button>`).join('')}</div></div></section>`);
  }
  if (st.towel_rail) {
    const t = st.towel_rail;
    cards.push(`<section class="card" aria-labelledby="c-towel"><div class="card__head">${icoSq('thermo')}<h3 id="c-towel">${st.cylinder ? 'Towel rail and hot water' : 'Towel rail'}<small>${t.until ? `Off by itself at ${esc(time(new Date(t.until * 1000)))}` : "Runs on the tenant's timer"}</small></h3><span class="pill pill--${!t.online ? 'off' : t.on ? 'ok' : 'off'}">${!t.online ? 'Not responding' : t.on ? 'On' : 'Off'}${t.reads != null ? ` · ${esc(deg(t.reads))}` : ''}</span></div>
      <div class="card__body"><dl class="facts"><dt>Now</dt><dd>${!t.online ? 'Not responding' : t.on ? 'On' : 'Off'}${t.reads != null ? ` · reads ${esc(deg(t.reads))}` : ''}</dd>${t.set != null ? `<dt>Set to</dt><dd>${esc(deg(t.set))}</dd>` : ''}<dt>Timer</dt><dd>${t.until ? `Off by itself at ${esc(time(new Date(t.until * 1000)))}` : 'Not running'}</dd></dl>${powerRows(fid, (t.entities || []).map((e) => ({ entity: e, name: 'Towel rail', online: t.online, on: !!t.on, off_by: t.off_by })))}
      ${!can('control') || !t.online ? '' : `<div class="card__actions"><div class="kit-row">${st.maintenance ? `<button type="button" class="btn btn--secondary btn--sm${pend('towel')}" data-act="towel-set" data-set="${esc(t.set ?? '')}" data-lo="${esc((t.range || [])[0] ?? 30)}" data-hi="${esc((t.range || [])[1] ?? 70)}">Set its temperature</button>` : ''}${t.on ? `<button type="button" class="btn btn--secondary btn--sm${pend('towel')}" data-act="towel-more">${esc(t.more)} more minutes</button><button type="button" class="btn btn--secondary btn--sm${pend('towel')}" data-act="towel-off">Turn off</button>` : `<button type="button" class="btn btn--secondary btn--sm${pend('towel')}" data-act="towel-on"${st.occupied || st.maintenance ? '' : ' disabled title="An empty flat\'s towel rail is kept off"'}>On for ${esc(t.minutes)} minutes</button>`}</div></div>`}</div></section>`);
    if (st.cylinder) slot['c-towel'] = slot['c-towel'].replace(/<\/div><\/section>$/, `<div class="slot-part">${cylinderCard(st, true)}</div></div></section>`);
  } else if (st.cylinder) slot['c-towel'] = cylinderCard(st);
  cards.push(`<section class="card" aria-labelledby="c-screen"><div class="card__head">${icoSq('monitor')}<h3 id="c-screen">Screen<small>Shelly Wall Display</small></h3><span class="pill pill--${st.screen ? 'ok' : 'off'}">${st.screen ? 'Set up' : 'Not set up'}</span></div>
    <div class="card__body"><p class="kit-note">${st.screen ? 'Set up. It keeps working when nobody lives here, so staff can use it, and carries on with the next tenancy.' : 'Not set up yet. A screen that isn\'t set up shows a code: type it in here.'}</p>
    ${!can('screens') ? '' : `<div class="card__actions"><div class="kit-row"><button type="button" class="btn ${st.screen ? 'btn--secondary' : 'btn--primary'} btn--sm${pend('screen')}" data-act="screen-pair">${st.screen ? 'Set up a replacement' : 'Set up its screen'}</button>${st.screen ? `<button type="button" class="btn btn--danger-outline btn--sm${pend('screen')}" data-act="screen-stop">Stop this screen</button>` : ''}</div></div>`}</div></section>`);
  // Air and sound, from the Ultimate Sensor (docs/ui-kit/flat-air-cylinder-light.html): each reading with what it means
  slot['c-airq'] = airAndSound(st);
  // Today, the flat's jobs and what happened: the same height, the lists scrolling inside
  const temp = ts('temp');
  const todayCard = can('reports') || can('view') ? `<section class="card" aria-labelledby="c-today"><div class="card__head">${icoSq('chart')}<h3 id="c-today">Today<small>The room’s temperature, and the flat’s electricity each hour</small></h3></div>
    <div class="card__body chart">${!today ? '<p class="kit-note">Loading today’s figures…</p>' : temp ? `${lineChart('c-today', [{ data: temp.mine, title: 'Today', name: 'Room (°)' }], '°', temp.buckets.map((b) => bucketWord(b, temp.period)), kwh ? kwh.mine : null)}<div class="legend"><span><i class="k1"></i>Room</span>${kwh ? `<span><i class="k3"></i>Electricity · ${sum(kwh.mine).toFixed(1)} kWh</span>` : ''}</div>` : '<p class="kit-note">This flat has no figures yet today.</p>'}</div></section>` : '';
  const jobs = s.j ? s.j.jobs.filter((j) => j.flat === fid && !CLOSED.has(j.status)) : [];
  const jobsCard = s.j && (jobs.length || can('jobs.manage')) ? `<section class="card card--scroll" aria-labelledby="c-jobs"><div class="card__head">${icoSq('wrench')}<h3 id="c-jobs">Jobs<small>${jobs.length} open</small></h3>${can('jobs.manage') ? `<button type="button" class="btn btn--quiet btn--sm" data-act="job-new" data-where="flat:${esc(fid)}">Raise one</button>` : ''}</div>
    <div class="card__scroll"><div class="activity">${jobs.map((j) => actRow(dueText(j), `<a href="${jobLink(j)}">${esc(j.title)}</a>`, `${esc(j.id)} · ${esc(j.assignee_name || 'Not given to anyone')}`, `<span class="pill pill--${{ P1: 'urgent', P2: 'look', P3: 'info', P4: 'off' }[j.priority] || 'info'}">${esc(j.priority)} · ${esc(s.j.statuses[j.status])}</span>`)).join('') || '<div class="empty"><span>No open jobs for this flat.</span></div>'}</div></div></section>` : '';
  const logCard = `<section class="card card--scroll" aria-labelledby="c-log"><div class="card__head">${icoSq('history')}<h3 id="c-log">What happened<small>This flat</small></h3><a class="btn btn--quiet btn--sm" href="#/flat/${encodeURIComponent(fid)}/history">History</a></div>
    <div class="card__scroll"><div class="activity" id="flat-log">${s.flatLog && s.flatLog.fid === fid ? (s.flatLog.entries.slice(0, 12).map(logRow).join('') || '<div class="empty"><span>Nothing yet.</span></div>') : '<div class="empty"><span>Loading…</span></div>'}</div></div></section>`;
  // Sound and damp, kept by the floor (luxeia_floor/logbook.py): only where the flat has a room sensor
  const evidence = [soundCard(fid, st), dampCard(fid, st)].filter(Boolean);
  const fill = (id, icon, title, sub, what) => slot[id] || emptySlot(id, icon, title, sub, what);
  const slots = [
    fill('c-heat', 'thermo', 'Heating', 'Heaters or a heating relay', ['No heating in this flat', `Nothing in ${area} heats it. Add its heaters to the area and they show here.`]),
    fill('c-lights', 'bulb', 'Lights', 'Lighting circuits', ['No lights the building switches', `Add the flat's lighting relay to ${area} and its circuits show here.`]),
    fill('c-air', 'wind', 'Fresh air', 'Ventilation (MVHR)', ['No fresh air unit in this flat', `Nothing in ${area} works the ventilation. Add the unit's relays to the area and it shows here.`]),
    fill('c-water', 'drop', 'Water', 'Valve, leak sensor and meter', ['No water valve, leak sensor or meter', `Add them to ${area} and they show here.`]),
    fill('c-towel', 'thermo', 'Towel rail and hot water', 'Towel rail · water cylinder', ['No towel rail or water cylinder', `Add them to ${area} and they show here.`]),
    slot['c-screen'],
    fill('c-airq', 'signal', 'Air and sound', 'Room sensor', ['No air and sound sensor', `An Ultimate Sensor (or one like it) in ${area} shows here.`]),
    jobsCard || emptySlot('c-jobs', 'wrench', 'Jobs', 'This flat', ['No open jobs', 'Jobs raised for this flat show here.']),
    logCard,
  ];
  return `${banners}${away}${mm}
    ${slot.none || ''}
    <div class="figures figures--5">${figs.join('')}</div>
    <div class="slots">${slots.join('')}</div>
    ${evidence.length ? `<div class="row-eq row-eq--${evidence.length}">${evidence.join('')}</div>` : ''}
    ${todayCard ? `<div class="row-eq row-eq--1">${todayCard}</div>` : ''}`;
}

function flatDevices(fid, st) {
  const devs = st.devices || [];
  if (!devs.length) return `<div class="card empty"><strong>No devices yet</strong>Put the flat's devices in its area in its floor's Home Assistant: they show here by themselves.</div>`;
  const offline = (d) => !d.online && !d.sleeps;
  const needs = (d) => offline(d) || (d.type === 'shelly_flood_gen4' && (st.water || {}).leak) || (d.battery != null && d.battery < 20);
  const f = s.devTab || 'all';
  const shown = devs.filter((d) => f === 'all' || (f === 'needs' ? needs(d) : offline(d)));
  const sel = devs.find((d) => d.mac === (s.devPick || {})[fid]) || devs.find(needs) || devs[0];
  const word = (d) => (d.type === 'shelly_flood_gen4' && (st.water || {}).leak ? ['urgent', 'Leak'] : offline(d) ? ['off', 'Offline'] : d.battery != null && d.battery < 20 ? ['look', 'Battery low'] : ['ok', 'Working']);
  const value = (d) => {
    const h = st.heating, heater = h && (h.heaters || []).find((x) => x.name === d.name);
    if (heater) return heater.mode === 'off' ? 'Off' : deg(heater.set);
    if (d.type === 'shelly_flood_gen4') return (st.water || {}).leak ? 'Wet' : 'Dry';
    if (d.type === 'watergate') return { open: 'Open', closed: 'Closed' }[(st.water || {}).valve] || '–';
    if (d.type === 'shelly_pro_4pm') return `${(st.lights || []).filter((l) => l.on).length} on`;
    if (d.type === 'shelly_pro_3') return st.ventilation ? (MODES[st.ventilation.mode] || '–') : '–';
    if (d.type === 'shelly_pro_em_50' && st.power) return watts(st.power.whole_flat);
    if (d.battery != null) return `${Math.round(d.battery)}%`;
    return '';
  };
  const rows = shown.map((d) => { const [k, w] = word(d); return `<button type="button" class="row row--pick${d === sel ? ' is-selected' : ''}" data-act="dev-pick" data-mac="${esc(d.mac)}" aria-pressed="${d === sel}"><span class="pill pill--${k}">${esc(w)}</span><span class="row__main"><b>${esc(bare(d.name, fid))}</b><small>${esc(d.model || d.type)}</small></span><span class="row__value">${esc(value(d))}</span>${ico('chev-right')}</button>`; }).join('') || '<div class="empty"><span>None.</span></div>';
  const [k, w] = word(sel);
  const heater = st.heating && (st.heating.heaters || []).find((x) => x.name === sel.name);
  const words = sel.name.toLowerCase().split(/\s+/).filter((x) => x.length > 3 && !/^\d/.test(x) && x !== 'flat');
  const mine = s.flatLog && s.flatLog.fid === fid ? s.flatLog.entries.filter((e) => words.some((x) => e.what.toLowerCase().includes(x))).slice(0, 6) : [];
  const detail = `<section class="card card--detail" aria-labelledby="dev-h"><div class="card__head">${icoSq(heater ? 'thermo' : 'cpu')}<h3 id="dev-h">${esc(bare(sel.name, fid))}<small>${esc(sel.model || sel.type)}${sel.firmware ? ` · firmware ${esc(sel.firmware)}` : ''}</small></h3><span class="pill pill--${k}">${esc(w)}</span></div>
    <div class="card__body">
      ${heater ? `<div class="stat__value detail__big">${heater.mode === 'off' ? 'Off' : esc(deg(heater.set))}<small>its setting</small></div><p class="kit-note">${heater.reads != null ? `Its own thermometer reads ${esc(deg(heater.reads))}${st.environment && st.environment.temperature != null ? `, the room ${esc(deg(st.environment.temperature))}` : ''}` : ''}${heater.by_room ? ": it's worked from the room's reading." : '.'}</p>` : ''}
      <dl class="facts"><dt>Answering</dt><dd>${sel.sleeps ? 'Sleeps between readings' : sel.online ? 'Yes' : 'No'}</dd>${sel.battery != null ? `<dt>Battery</dt><dd>${Math.round(sel.battery)}%</dd>` : ''}<dt>Firmware</dt><dd>${esc(sel.firmware || '–')}${sel.update && sel.latest ? ` · ${esc(sel.latest)} waiting` : ''}</dd><dt>Its make</dt><dd>${esc(sel.model || '–')}</dd></dl>
      ${heater ? `<div class="banner">${ico('help')}<div><b>The building keeps this heater at the flat's setting</b><span>A change here or at the heater is put back at once while “Put back changes made by hand” is on. Use the flat's heating to change it.</span></div></div>` : ''}
      ${sel.update ? `<div class="banner">${ico('refresh')}<div><b>Newer firmware is waiting</b><span>Devices' own updates are off; Luxeia installs firmware deliberately.</span></div></div>` : ''}
      <div><span class="t-label">This device, recently</span><div class="activity">${mine.map(logRow).join('') || '<div class="empty"><span>Nothing in the log about it lately.</span></div>'}</div></div>
      <div class="card__actions"><div class="kit-row"><a class="btn btn--secondary btn--sm" href="#/flat/${encodeURIComponent(fid)}/overview">Its controls</a><a class="btn btn--quiet btn--sm" href="#/flat/${encodeURIComponent(fid)}/history">Its full history</a></div></div>
    </div></section>`;
  const n = (fn) => devs.filter(fn).length;
  return `<div class="devices">
    <section class="card card--scroll" aria-labelledby="devs-h"><div class="card__head">${icoSq('cpu')}<h3 id="devs-h">Devices<small>${devs.length} in Flat ${esc(fid)}'s area</small></h3></div>
      <div class="card__body card__body--tight"><div class="chips" role="group" aria-label="Show">${[['all', 'All', devs.length], ['needs', 'Needs you', n(needs)], ['offline', 'Offline', n(offline)]].map(([key, label, c]) => `<button type="button" class="chip${f === key ? ' is-on' : ''}" data-act="dev-tab" data-f="${key}" aria-pressed="${f === key}">${label} <b>${c}</b></button>`).join('')}</div></div>
      <div class="card__scroll"><div class="list">${rows}</div></div>
      <div class="card__foot"><span>Needs you <b>${n(needs)}</b></span><span>Offline <b>${n(offline)}</b></span></div></section>
    ${detail}</div>`;
}

function flatTenancy(fid, st, tenancy) {
  if (!can('tenancies')) return `<div class="card empty"><strong>Tenancies aren't yours to see</strong>A facilities manager can see this flat's tenancy.</div>`;
  const t = tenancy;
  const cards = [];
  cards.push(`<section class="card" aria-labelledby="c-tenancy"><div class="card__head">${icoSq('key')}<h3 id="c-tenancy">Tenancy<small>${t ? esc(t.ref) : 'None today'}</small></h3><span class="pill pill--${t ? 'ok' : 'off'}">${t ? 'Current' : 'Empty'}</span></div>
    <div class="card__body">${t ? `<dl class="facts"><dt>From</dt><dd>${esc(dateText(t.start))}</dd><dt>To</dt><dd>${esc(dateText(t.end))}</dd><dt>Email</dt><dd>${t.email ? esc(t.email) : 'None'}</dd><dt>First name</dt><dd>${t.first_name ? esc(t.first_name) : 'None'}</dd></dl>` : '<p class="kit-note">No tenancy covers today, so the flat is empty: its screen still works for staff, and the empty-flat settings apply.</p>'}
    <div class="card__actions"><div class="kit-row">${t ? `<button type="button" class="btn btn--secondary btn--sm" data-act="tenancy-edit" data-id="${esc(t.id)}">Change</button>` : `<button type="button" class="btn btn--primary btn--sm" data-act="tenancy-add" data-flat="${esc(fid)}">Add a tenancy</button>`}</div></div></div></section>`);
  if (t) {
    const a = appStatus(t), wds = inviteWords(a, t);
    const canResend = a && t.email && !['no_email', 'no_address', 'later'].includes(a.invite);
    cards.push(`<section class="card" aria-labelledby="c-app"><div class="card__head">${icoSq('phone')}<h3 id="c-app">Students' app<small>Signed in with the tenancy's email</small></h3><span class="pill pill--${a && a.phones ? 'ok' : wds.tone === 'red' ? 'urgent' : wds.tone === 'amber' ? 'look' : 'off'}">${a && a.phones ? 'In use' : 'Not in use'}</span></div>
      <div class="card__body"><dl class="facts"><dt>Invite</dt><dd class="${wds.tone === 'red' ? 'up' : ''}">${esc(wds.text)}</dd><dt>Phones</dt><dd>${esc(phonesWords(a))}</dd><dt>Email</dt><dd>${t.email ? esc(t.email) : 'None'}</dd></dl>
      <div class="card__actions"><div class="kit-row">${canResend ? `<button type="button" class="btn btn--secondary btn--sm" data-act="app-invite" data-id="${esc(t.id)}">${a.invite === 'sent' ? 'Send the invite again' : 'Send the invite now'}</button>` : ''}${a && a.phones ? `<button type="button" class="btn btn--danger-outline btn--sm" data-act="app-signout" data-id="${esc(t.id)}">Sign out every phone</button>` : ''}</div></div></div></section>`);
  }
  const aw = st.away;
  cards.push(`<section class="card" aria-labelledby="c-away"><div class="card__head">${icoSq('calendar')}<h3 id="c-away">Going away<small>Set from the screen or the app</small></h3><span class="pill pill--${aw ? 'gold' : 'off'}">${aw ? `Away until ${esc(dateText(aw.back))}` : 'Not away'}</span></div>
    <div class="card__body"><p class="kit-note">While a tenant is away the building keeps the heating low and the towel rail and lights off, and warms the flat the day before they're back.</p>
    ${can('control') && st.occupied ? `<div class="card__actions"><div class="kit-row">${aw ? '<button type="button" class="btn btn--secondary btn--sm" data-act="away-end">End going away</button>' : '<button type="button" class="btn btn--secondary btn--sm" data-act="away-start">Start going away for them</button>'}</div></div>` : ''}</div></section>`);
  const list = (s.b.tenancies || []).filter((x) => x.flat === fid).sort((x, y) => y.start.localeCompare(x.start));
  const tone = { Current: 'ok', 'Starts soon': 'info', Ended: 'off' };
  return `<div class="grid3">${cards.join('')}</div>
    <section class="card" aria-labelledby="c-tns"><div class="card__head">${icoSq('history')}<h3 id="c-tns">Tenancies of this flat<small>Before, now and next</small></h3><button type="button" class="btn btn--primary btn--sm" data-act="tenancy-add" data-flat="${esc(fid)}">${ico('plus')}Add a tenancy</button></div>
      <div class="card__body">${list.length ? `<table class="table"><thead><tr><th>Reference</th><th>From</th><th>To</th><th>Status</th><th>Students' app</th><th class="num"><span class="sr">Change</span></th></tr></thead><tbody>${list.map((x) => `<tr><td><b>${esc(x.ref)}</b></td><td>${esc(dateText(x.start))}</td><td>${esc(dateText(x.end))}</td><td><span class="pill pill--${tone[tenancyStatus(x)]}">${esc(tenancyStatus(x))}</span></td><td>${esc(appShort(x)) || '–'}</td><td class="num"><button type="button" class="btn btn--quiet btn--sm" data-act="tenancy-edit" data-id="${esc(x.id)}" aria-label="Change tenancy ${esc(x.ref)}">Change</button></td></tr>`).join('')}</tbody></table>` : '<p class="kit-note">None yet.</p>'}</div></section>
    <div class="banner">${ico('help')}<div><b>The tenancy decides everything</b><span>The flat is let while a tenancy covers today: its screen, the tenant's app and the empty-flat settings follow by themselves. Nothing personal is kept beyond the reference and email.</span></div></div>`;
}

const HIST_KINDS = { all: ['Everything', null], heating: ['Heating', /heat|temperature|radiator|heater|towel|frost/i], water: ['Water', /water|leak|valve|flush/i], lights: ['Lights', /light/i], air: ['Fresh air', /ventilation|boost|purge|bypass|fresh air/i], tenancy: ['Tenancy', /tenanc|away|move|invite|phone/i] };
const HIST_WHO = { all: 'Everyone', tenant: 'Tenant', staff: 'Facilities', auto: 'Automatic' };
const whoOf = (e) => (/screen|app|tenant/i.test(e.by) ? 'tenant' : /system|building|automatic|itself/i.test(e.by) || !e.by ? 'auto' : 'staff');
function flatHistory(fid) {
  const days = s.histDays || 7;
  const rep = flatReport(fid, days);
  const ser = (k) => flatSeries(rep, fid, k);
  const temp = ser('temp'), kwh = ser('kwh'), lit = ser('litres');
  const labels = (x) => (x ? x.buckets.map((b) => bucketWord(b, x.period)) : []);
  const kind = s.histKind || 'all', who = s.histWho || 'all';
  const entries = (s.flatLog && s.flatLog.fid === fid ? s.flatLog.entries : []).filter((e) => (kind === 'all' || HIST_KINDS[kind][1].test(e.what)) && (who === 'all' || whoOf(e) === who));
  const chart = (id, icon, title, sub, inner, legend) => `<section class="card" aria-labelledby="${id}"><div class="card__head">${icoSq(icon)}<h3 id="${id}">${title}<small>${sub}</small></h3></div><div class="card__body chart">${!rep ? '<p class="kit-note">Loading…</p>' : inner}<div class="legend">${legend}</div></div></section>`;
  const whoPill = { tenant: 'gold', staff: 'ok', auto: 'info' };
  return `<div class="kit-row"><div class="chips" role="group" aria-label="What">${Object.entries(HIST_KINDS).map(([k, [label]]) => `<button type="button" class="chip${k === kind ? ' is-on' : ''}" data-act="hist-kind" data-k="${k}" aria-pressed="${k === kind}">${label}</button>`).join('')}</div>
      <div class="view-by kit-push" role="group" aria-label="Period">${[[1, 'Today'], [7, '7 days'], [30, '30 days']].map(([d, label]) => `<button type="button" class="${d === days ? 'is-on' : ''}" data-act="hist-days" data-d="${d}" aria-pressed="${d === days}">${label}</button>`).join('')}</div>
      <a class="btn btn--secondary btn--sm" href="/api/log.csv?flat=${encodeURIComponent(fid)}" download>${ico('upload')}Download CSV</a></div>
    <div class="grid3 grid3--charts">
      ${chart('h-temp', 'thermo', 'Temperature', 'The room against the floor’s average let flat', temp ? lineChart('h-temp', [{ data: temp.mine, title: 'Temperature' }, { data: temp.avg }], '°', labels(temp)) : '<p class="kit-note">No temperature readings.</p>', '<span><i class="k1"></i>This flat</span><span><i class="k2"></i>Floor average</span>')}
      ${chart('h-kwh', 'bolt', 'Electricity', 'kWh against the floor’s average let flat', kwh ? barChart('h-kwh', kwh.mine, kwh.avg, labels(kwh), '', 'Electricity in kWh') : '<p class="kit-note">No electricity meter.</p>', kwh ? `<span><i class="k1"></i>This flat · ${sum(kwh.mine).toFixed(1)} kWh</span><span><i class="k2"></i>Floor average · ${sum(kwh.avg).toFixed(1)}</span>` : '')}
      ${chart('h-water', 'drop', 'Water', 'Litres against the floor’s average let flat', lit ? barChart('h-water', lit.mine, lit.avg, labels(lit), '', 'Water in litres') : '<p class="kit-note">No water meter.</p>', lit ? `<span><i class="k1"></i>This flat · ${Math.round(sum(lit.mine))} litres</span><span><i class="k2"></i>Floor average · ${Math.round(sum(lit.avg))}</span>` : '')}
    </div>
    <section class="card card--scroll hist-log" aria-labelledby="h-log"><div class="card__head">${icoSq('history')}<h3 id="h-log">Everything that happened<small>Newest first · ${entries.length} shown</small></h3>
      <div class="chips" role="group" aria-label="Who">${Object.entries(HIST_WHO).map(([k, label]) => `<button type="button" class="chip${k === who ? ' is-on' : ''}" data-act="hist-who" data-w="${k}" aria-pressed="${k === who}">${label}</button>`).join('')}</div></div>
      <div class="card__scroll"><table class="table"><thead><tr><th>When</th><th>What, and why</th><th>Who</th></tr></thead><tbody>${entries.slice(0, 200).map((e) => `<tr><td class="nowrap">${esc(when(e.at))}</td><td><b>${esc(e.what)}</b>${e.reason ? `<div class="t-small">“${esc(e.reason)}”</div>` : ''}</td><td><span class="pill pill--${whoPill[whoOf(e)]}">${esc(HIST_WHO[whoOf(e)])}</span><div class="t-small">${esc(e.by)}</div></td></tr>`).join('') || '<tr><td colspan="3">Nothing matches.</td></tr>'}</tbody></table></div></section>`;
}

// Fetched once per visit to a flat; live updates keep it current after that
async function loadFlatLog(fid) {
  s.flatLog = { fid, entries: [] };
  const r = await api('GET', `/api/log?flat=${encodeURIComponent(fid)}`);
  if (!r.ok || !s.flatLog || s.flatLog.fid !== fid) return;
  s.flatLog.entries = r.entries;
  if (route().page === 'flat' && route().id === fid) soon();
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

// The Tenancies page (docs/ui-kit/tenancies.html)
const ENDING_DAYS = 30;  // "Ending soon": a current tenancy ending within this many days
function tenanciesPage() {
  $('title').textContent = 'Tenancies';
  const today = todayISO();
  const soonDay = new Date(Date.now() + ENDING_DAYS * 86400000).toISOString().slice(0, 10);
  const all = (s.b.tenancies || []).slice().sort((a, b) => a.flat.localeCompare(b.flat, undefined, { numeric: true }) || a.start.localeCompare(b.start));
  const current = all.filter((t) => t.start <= today && t.end >= today);
  const starting = all.filter((t) => t.start > today);
  const ending = current.filter((t) => t.end <= soonDay);
  const needs = all.filter((t) => t.end >= today && ['no_email', 'failed'].includes((appStatus(t) || {}).invite));
  const flats = Object.keys(s.b.flats).length;
  const occupied = new Set(current.map((t) => t.flat)).size;
  const pct = (a, b2) => (b2 ? Math.round(a / b2 * 100) : 0);
  const range = (ts, key) => { const d = [...new Set(ts.map((t) => t[key]))].sort(); return !d.length ? '' : d.length === 1 ? `On ${dateText(d[0])}` : `${dateText(d[0])} to ${dateText(d[d.length - 1])}`; };
  const stat = (label, icon, tone, value, unit, meter, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div>
      <div class="meter${meter[1] ? ` meter--${meter[1]}` : ''}"><i data-pct="${meter[0]}"></i></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const word = (n) => (n === 1 ? 'tenancy' : 'tenancies');
  const figures = `<div class="figures">
    ${stat('Current', 'key', '', occupied, `/ ${flats} flats`, [pct(occupied, flats), 'ok'], `${flats - occupied} empty`, `${pct(occupied, flats)}%`, ' stat--dark')}
    ${stat('Starting soon', 'calendar', '', starting.length, word(starting.length), [pct(starting.length, flats), ''], starting.length ? `Move-in ${range(starting, 'start').replace(/^On /, '')}` : 'None to come', '')}
    ${stat('Ending soon', 'clock', 'amber', ending.length, word(ending.length), [pct(ending.length, flats), 'look'], ending.length ? range(ending, 'end') : `None in ${ENDING_DAYS} days`, '')}
    ${stat("Can't be invited", 'phone', 'red', needs.length, word(needs.length), [pct(needs.length, flats), 'bad'], needs.length ? 'No email, or it couldn\'t send' : 'Every tenancy can be', needs.slice(0, 3).map((t) => `Flat ${t.flat}`).join(', '), needs.length ? ' stat--urgent' : '')}
  </div>`;
  const filters = [['all', 'All', all], ['current', 'Current', current], ['starting', 'Starting soon', starting], ['ending', 'Ending soon', ending], ['needs', 'Needs you', needs]];
  if (!filters.some(([k]) => k === s.tview)) s.tview = 'all';
  const q = (s.tfilter || '').trim().toLowerCase();
  const list = filters.find(([k]) => k === s.tview)[2].filter((t) => !q || t.flat.includes(q) || t.ref.toLowerCase().includes(q));
  const chips = `<div class="chips" role="group" aria-label="Show">${filters.map(([k, l, ts]) => `<button type="button" class="chip${s.tview === k ? ' is-on' : ''}" data-act="t-view" data-v="${k}" aria-pressed="${s.tview === k}">${l} <b>${ts.length}</b></button>`).join('')}</div>`;
  const pill = (t) => { const st = tenancyStatus(t); const end = st === 'Current' && t.end <= soonDay; return `<span class="pill pill--${end ? 'look' : st === 'Current' ? 'ok' : st === 'Ended' ? 'off' : 'info'}">${end ? 'Ends soon' : st}</span>`; };
  const app = (t) => { const a = appStatus(t); return a && ['no_email', 'failed'].includes(a.invite) && t.end >= today ? `<span class="up">${esc(appShort(t))}${a.invite === 'no_email' ? ': add one' : ''}</span>` : esc(appShort(t)); };
  const table = `<section class="card" aria-labelledby="t-all"><div class="card__head">${icoSq('key')}<h3 id="t-all">Every tenancy<small>Sorted by flat · ${list.length} shown</small></h3><a class="btn btn--secondary btn--sm" href="/api/tenancies.csv" download>${ico('upload')}Download</a></div>
    <div class="card__body">${list.length ? `<div class="table-wrap tn-wrap"><table class="table tn"><thead><tr><th>Flat</th><th>Reference</th><th>From</th><th>To</th><th class="st">Status</th><th class="appcol">Students' app</th><th class="acts"><span class="sr">Change</span></th></tr></thead><tbody>
      ${list.map((t) => `<tr><td><a href="#/flat/${encodeURIComponent(t.flat)}/tenancy">Flat ${esc(t.flat)}</a></td><td><b>${esc(t.ref)}</b></td><td>${esc(dateText(t.start))}</td><td>${esc(dateText(t.end))}</td>
        <td class="st">${pill(t)}</td><td class="appcol">${app(t)}</td><td class="acts"><button type="button" class="btn btn--quiet btn--sm" data-act="tenancy-edit" data-id="${esc(t.id)}" aria-label="Change tenancy ${esc(t.ref)}">Change</button></td></tr>`).join('')}
    </tbody></table></div>` : `<div class="empty"><strong>No tenancies found</strong><span>${q ? 'Nothing matches that.' : 'Add one, or import a spreadsheet.'}</span></div>`}</div></section>`;
  const signedIn = current.filter((t) => (appStatus(t) || {}).phones).length;
  const invited = current.filter((t) => { const a = appStatus(t) || {}; return !a.phones && a.invite === 'sent'; }).length;
  const cards = `<div class="grid3 t-cards">
    <section class="card" aria-labelledby="t-c-imp"><div class="card__head">${icoSq('upload')}<h3 id="t-c-imp">Import from a spreadsheet<small>Checked row by row before anything is saved</small></h3></div>
      <div class="card__body"><p class="kit-note">Flat, reference, start, end, email and first name in any order. You see what will be added, what's already here and what can't be, then choose.</p>
      <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary btn--sm" data-act="t-import">Choose a file</button><a class="btn btn--quiet btn--sm" href="/api/tenancies-template.csv" download>Download a template</a></div></div></div></section>
    <section class="card" aria-labelledby="t-c-out"><div class="card__head">${icoSq('calendar')}<h3 id="t-c-out">Move flats out<small>The end of a term in one go</small></h3></div>
      <div class="card__body"><p class="kit-note">Ends the chosen tenancies the day before, ${s.b.turnover && s.b.turnover.clean_job ? 'raises a move-out job for each, ' : ''}and the floors set the flats to empty by themselves.</p>
      <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary btn--sm" data-act="t-moveout">Choose flats</button></div></div></div></section>
    <section class="card" aria-labelledby="t-c-app"><div class="card__head">${icoSq('phone')}<h3 id="t-c-app">Students' app invites<small>Sent by themselves when a tenancy starts</small></h3></div>
      <div class="card__body"><dl class="facts"><dt>Signed in</dt><dd>${signedIn} of ${current.length}</dd><dt>Invited, not signed in</dt><dd>${invited}</dd><dt>Can't be invited</dt><dd>${needs.length}</dd></dl>
      <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary btn--sm" data-act="t-view" data-v="needs">See who needs you</button></div></div></div></section>
  </div>`;
  const head = `<div class="toolbar--head"><button type="button" class="btn btn--secondary" data-act="t-moveout">Move flats out</button><button type="button" class="btn btn--secondary" data-act="t-import">${ico('upload')}Import from a spreadsheet</button><button type="button" class="btn btn--gold" data-act="tenancy-add">${ico('plus')}Add a tenancy</button></div>`;
  $('page').innerHTML = `${head}<p class="lede page-sub">A flat is let while a tenancy covers today; its screen and the tenant's access follow.</p>
    ${importCard()}${figures}<div class="kit-row t-tools">${chips}<label class="input input--find kit-push">${ico('search')}<input id="tfilter" type="search" placeholder="Find a flat or reference" value="${esc(s.tfilter || '')}" aria-label="Find a flat or reference"></label></div>
    ${table}${cards}${turnoverCard()}`;
  $('tfilter').oninput = (e) => { s.tfilter = e.target.value; soon(); };
}

// --- importing tenancies and moving out (docs/tenancies.md) ----------------------------
const IMPORT_TONE = { add: ['Will be added', 'gold'], here: ['Already here', ''], problem: ['Not added', 'red'] };
function importCard() {
  const p = s.importPreview;
  if (!p) return '';
  const rows = [...p.rows].sort((a, b) => (a.result === 'problem' ? 0 : 1) - (b.result === 'problem' ? 0 : 1) || a.line - b.line);
  return `<section class="card import-card" aria-labelledby="t-imp"><div class="card__head">${icoSq('upload')}<h3 id="t-imp">Import from ${esc(p.name)}<small>Nothing is saved until you choose</small></h3></div><div class="card__body">
    <p class="kit-note">${p.counts.add} to add${p.counts.here ? ` · ${p.counts.here} already here` : ''}${p.counts.problem ? ` · <strong class="red">${p.counts.problem} with a problem</strong> (fix them in the spreadsheet and import it again, or add them by hand)` : ''}</p>
    <div class="table-wrap import-rows"><table class="table"><thead><tr><th>Row</th><th>Flat</th><th>Reference</th><th>From</th><th>To</th><th>What happens</th></tr></thead><tbody>
      ${rows.map((r) => { const [label, tone] = IMPORT_TONE[r.result]; return `<tr class="${r.result === 'problem' ? 'is-problem' : ''}"><td>${r.line}</td><td>${esc(r.flat)}</td><td>${esc(r.ref)}</td><td>${esc(r.start ? dateText(r.start) : '–')}</td><td>${esc(r.end ? dateText(r.end) : '–')}</td>
        <td><span class="pill pill--${tone === 'red' ? 'urgent' : tone === 'gold' ? 'gold' : 'off'}">${label}</span>${r.why && r.result === 'problem' ? ` <span class="t-small import-why">${esc(r.why)}</span>` : ''}</td></tr>`; }).join('')}
    </tbody></table></div>
    <div class="card__actions"><div class="kit-row">${p.counts.add ? `<button type="button" class="btn btn--primary" data-act="t-import-go">Add ${p.counts.add} tenanc${p.counts.add === 1 ? 'y' : 'ies'}</button>` : ''}<button type="button" class="btn btn--secondary" data-act="t-import-cancel">${p.counts.add ? 'Cancel' : 'Close'}</button></div></div>
  </div></section>`;
}

function turnoverCard() {
  if (!can('settings') || !s.b.turnover || !s.b.turnover.clean_title) return '';
  const t = s.b.turnover;
  const pr = { P1: 'Urgent', P2: 'High', P3: 'Normal', P4: 'Low' };
  return `<section class="card settings-card" aria-labelledby="t-set"><div class="card__head">${icoSq('sliders')}<h3 id="t-set">When flats move out<small>Moving out ends each flat's tenancy, so the flat goes to its empty-flat settings and the tenant's access stops. It can also raise a job for each flat.</small></h3></div><div class="card__body">
    <label class="setting" for="tv-on"><span class="setting__label">Raise a job for each flat</span><input id="tv-on" type="checkbox"${t.clean_job ? ' checked' : ''}></label>
    <label class="setting" for="tv-title"><span class="setting__label">The job</span><input id="tv-title" type="text" maxlength="100" value="${esc(t.clean_title)}"></label>
    <label class="setting" for="tv-detail"><span class="setting__label">What it involves</span><textarea id="tv-detail" rows="2" maxlength="1000">${esc(t.clean_detail)}</textarea></label>
    <label class="setting" for="tv-pr"><span class="setting__label">How urgent</span><select id="tv-pr">${Object.entries(pr).map(([k, v]) => `<option value="${k}"${k === t.clean_priority ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
    <label class="setting" for="tv-days"><span class="setting__label">Due this many days after the move-out</span><span class="unit"><input id="tv-days" type="number" min="0" max="60" step="1" value="${t.clean_days}"><span>days</span></span></label>
    <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary" data-act="t-turnover-save">Save</button></div></div></div></section>`;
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
      { html: '<p class="note">Save the spreadsheet as CSV with the columns Flat, Reference, Start, End and First name (the first name greets the tenant on their screen), and Email if you have them. Dates like 29/01/2027. <a href="/api/tenancies-template.csv" download>Download an example</a>.</p>' },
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

async function tenanciesClick(act, el) {
  if (act === 't-view') { s.tview = el.dataset.v; render(); return true; }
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
  // The Messages page (docs/ui-kit/messages.html): the messages on the left, sending one on the right
  const groups = [['showing', 'Showing now'], ['scheduled', 'Starting later'], ['ended', 'Ended']];
  const tab = groups.some(([k]) => k === s.msgTab) ? s.msgTab : 'showing';
  const count = (k) => s.msgs.messages.filter((m) => m.status === k).length;
  const flatsFor = (to) => (to === 'building' ? Object.keys(s.b.flats).length : to.startsWith('floor:') ? ((s.b.floors.find((f) => f.id === to.slice(6)) || {}).flats || []).length : 1);
  const list = s.msgs.messages.filter((m) => m.status === tab).slice(0, tab === 'ended' ? 30 : undefined);
  const row = (m) => `<div class="msgrow msg${m.level === 'important' ? ' msg--important' : ''}" data-msg="${esc(m.id)}"><span class="pill pill--${m.level === 'important' ? 'gold' : 'info'}">${m.level === 'important' ? 'Important' : 'Information'}</span>
      <div><b>${esc(toWords(m.to))}</b><p>${esc(m.text)}</p><small>${m.status === 'ended' ? `Ended ${esc(when(m.ended || m.until))}${m.ended_by ? ` by ${esc(m.ended_by)}` : ''}` : m.status === 'scheduled' ? `From ${esc(when(m.from))} until ${esc(when(m.until))}` : `Until ${esc(when(m.until))}`} · sent by ${esc(m.by)}</small></div>
      <div class="msgrow__end"><span class="t-small">To ${flatsFor(m.to)} flat${flatsFor(m.to) === 1 ? '' : 's'}</span>${m.status !== 'ended' && can('messages') ? `<button type="button" class="btn btn--quiet btn--sm btn--quiet-red" data-act="msg-end" aria-label="Take down the message to ${esc(toWords(m.to))}">Take it down</button>` : ''}</div></div>`;
  const left = `<section class="card card--scroll msgs-card" aria-labelledby="m-list"><div class="card__head">${icoSq('message')}<h3 id="m-list">Messages<small>On the screens now, later and before</small></h3></div>
    <div class="card__body msgs-tabs"><div class="tabs" role="tablist" aria-label="Messages">${groups.map(([k, l]) => `<button type="button" role="tab" class="${k === tab ? 'is-on' : ''}" data-act="msg-tab" data-tab="${k}" aria-selected="${k === tab}">${l} · ${count(k)}</button>`).join('')}</div></div>
    <div class="card__scroll"><div class="msgs">${list.map(row).join('') || `<div class="empty"><span>${tab === 'showing' ? 'No messages on the screens right now.' : 'None.'}</span></div>`}</div></div></section>`;
  const f = s.msgDraft || (s.msgDraft = { to: 'building', level: 'info', text: '', from: '', until: localInput(now().getTime() / 1000 + 86400) });
  const opts = whereOptions().map((o) => ({ value: o.value, label: o.value === 'building' ? 'Every flat in the building' : o.value.startsWith('floor:') ? `Every flat on floor ${o.value.slice(6)}` : o.label }));
  if (!opts.some((o) => o.value === f.to)) f.to = opts[0] ? opts[0].value : '';
  const right = can('messages') ? `<section class="card msg-send" aria-labelledby="m-send"><div class="card__head">${icoSq('plus')}<h3 id="m-send">Send a message<small>To one flat, a floor or the whole building</small></h3></div>
    <div class="card__body compose">
      <label class="field"><span>To</span><select id="msg-to" data-draft="to">${opts.map((o) => `<option value="${esc(o.value)}"${o.value === f.to ? ' selected' : ''}>${esc(o.label)}</option>`).join('')}</select></label>
      <div class="field"><span id="msg-level-l">How it shows</span><div class="view-by" role="group" aria-labelledby="msg-level-l">${[['info', 'Information: goes once read'], ['important', 'Important: stays until it ends']].map(([k, l]) => `<button type="button" class="${f.level === k ? 'is-on' : ''}" data-act="msg-level" data-level="${k}" aria-pressed="${f.level === k}">${l}</button>`).join('')}</div></div>
      <label class="field"><span>Message</span><textarea id="msg-text" class="input" rows="3" maxlength="400" data-draft="text" placeholder="Plain words, as the tenants will read them">${esc(f.text)}</textarea><small id="msg-count">${f.text.length} of 400 letters</small></label>
      <div class="two"><label class="field"><span>From (leave empty: now)</span><input id="msg-from" type="datetime-local" data-draft="from" value="${esc(f.from)}"></label><label class="field"><span>Until</span><input id="msg-until" type="datetime-local" data-draft="until" value="${esc(f.until)}"></label></div>
      <div class="field"><span>How it looks on a flat's screen</span>
        <div class="preview" aria-hidden="true"><div class="preview__bar"><span>Flat ${esc(f.to.startsWith('flat:') ? f.to.slice(5) : (Object.keys(s.b.flats).sort((a2, b2) => a2.localeCompare(b2, undefined, { numeric: true }))[0] || '1.01'))}</span><span>${esc(time(now()))}</span></div>
          <div class="preview__banner">${ico('message')}<div><b>From the building${f.level === 'important' ? ' · important' : ''}</b><span id="msg-preview">${esc(f.text || 'Your message')}</span></div></div>
          <div class="preview__tiles"><i></i><i></i><i></i><i></i></div></div></div>
      <div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--primary" data-act="msg-send">Send to ${flatsFor(f.to)} flat${flatsFor(f.to) === 1 ? '' : 's'}</button><button type="button" class="btn btn--quiet" data-act="msg-clear">Clear</button></div></div>
    </div></section>` : '';
  $('page').innerHTML = `<p class="lede page-sub">Messages show on the flats' screens until their end time; a tenant taps one to read it all. Important ones stay up until they end. Each is logged with who sent it.</p><div class="split-msg${right ? '' : ' split-msg--one'}">${left}${right}</div>`;
  for (const el of document.querySelectorAll('[data-draft]')) {
    el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => {
      f[el.dataset.draft] = el.value;
      if (el.dataset.draft === 'text') { $('msg-count').textContent = `${el.value.length} of 400 letters`; $('msg-preview').textContent = el.value || 'Your message'; }
      if (el.dataset.draft === 'to') render();
    });
  }
}

function localInput(sec) {
  const d = new Date(sec * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

async function messageDialog(to) {
  const opts = whereOptions().map((o) => ({ value: o.value, label: o.value === 'building' ? 'Every flat in the building' : o.value.startsWith('floor:') ? `Every flat on floor ${o.value.slice(6)}` : o.label }));
  const nowSec = now().getTime() / 1000;
  const v = await ask({
    title: 'Send a message to the screens',
    fields: [
      { name: 'to', label: 'Who it\'s for', options: opts, value: opts.some((o) => o.value === to) ? to : opts[0].value },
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
  if (act === 'msg-tab') { s.msgTab = el.dataset.tab; render(); return true; }
  if (act === 'msg-level') { s.msgDraft.level = el.dataset.level; render(); return true; }
  if (act === 'msg-clear') { s.msgDraft = null; render(); return true; }
  if (act === 'msg-send') {
    const f = s.msgDraft;
    const text = f.text.trim();
    if (!text) { toast('Write the message.'); $('msg-text').focus(); return true; }
    if (!f.until) { toast('Say until when.'); return true; }
    const r = await api('POST', '/api/messages', { to: f.to, level: f.level, text, from: f.from, until: f.until });
    if (!r.ok) { toast(r.error || "That couldn't be sent."); return true; }
    s.msgs = r;
    s.msgDraft = null;
    s.msgTab = r.message.status === 'showing' ? 'showing' : 'scheduled';
    toast(r.message.status === 'showing' ? `Sent: on the screens of ${toWords(r.message.to).toLowerCase()} now.` : `Saved: it shows from ${when(r.message.from)}.`);
    render();
    return true;
  }
  if (act === 'msg-new') await messageDialog(el.dataset.to);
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
  // The Log page (docs/ui-kit/log.html): figures for today, who and when as chips, a table of everything
  const f = s.logf || {};
  const focus = document.activeElement && document.activeElement.id;
  const SYS = /^(system|tenancies|tenancy|the site controller)$/i;
  const kindOf = (e) => (SYS.test(e.by || '') || !e.by ? 'auto' : /^flat /i.test(e.by) ? 'tenant' : /luxeia/i.test(e.by) ? 'luxeia' : 'staff');
  const WHO_PILL = { auto: ['info', 'Automatic'], tenant: ['gold', 'Tenant'], luxeia: ['off', 'Luxeia'], staff: ['ok', 'Facilities'] };
  const start = new Date(now()); start.setHours(0, 0, 0, 0);
  const today = s.log.filter((e) => e.at * 1000 >= start.getTime());
  const by = (k) => today.filter((e) => kindOf(e) === k);
  const names = (es) => { const c = {}; for (const e of es) c[e.by] = (c[e.by] || 0) + 1; return Object.entries(c).sort((x, y) => y[1] - x[1]).slice(0, 2).map(([n, v]) => `${n.replace(/ \(.*\)$/, '')} ${v}`).join(' · '); };
  const pct = (a2) => (today.length ? Math.round(a2 / today.length * 100) : 0);
  const stat = (label, icon, value, unit, p, left) => `<div class="stat"><div class="stat__top">${esc(label)}${icoSq(icon)}</div><div class="stat__value">${esc(value)}${unit ? `<small>${esc(unit)}</small>` : ''}</div><div class="meter"><i data-pct="${p}"></i></div><div class="stat__sub"><span>${esc(left)}</span><span></span></div></div>`;
  const putBack = by('auto').filter((e) => /put back/i.test(e.what)).length;
  const filtered = Object.values(f).some(Boolean);
  const figures = filtered ? '' : `<div class="figures">
    ${stat('Today', 'history', today.length, today.length === 1 ? 'entry' : 'entries', 100, s.logMatched > 500 ? 'The newest 500 shown' : 'Newest first below')}
    ${stat('By facilities', 'users', by('staff').length + by('luxeia').length, '', pct(by('staff').length + by('luxeia').length), names([...by('staff'), ...by('luxeia')]) || 'Nobody yet today')}
    ${stat('By tenants', 'key', by('tenant').length, '', pct(by('tenant').length), by('tenant').length ? 'From screens and the app' : 'Nothing yet today')}
    ${stat('By the building', 'refresh', by('auto').length, '', pct(by('auto').length), putBack ? `${putBack} put back by hand` : 'Its own changes, with why')}
  </div>`;
  const chips = `<div class="chips" role="group" aria-label="Who">${[['', 'Everyone'], ['people', 'Facilities and Luxeia'], ['tenants', 'Tenants'], ['system', 'Automatic']].map(([k, l]) => `<button type="button" class="chip${(f.who || '') === k ? ' is-on' : ''}" data-act="log-who" data-who="${k}" aria-pressed="${(f.who || '') === k}">${l}</button>`).join('')}</div>`;
  const days = `<div class="view-by" role="group" aria-label="When">${[['1', 'Today'], ['7', '7 days'], ['30', '30 days'], ['', 'Any time']].map(([k, l]) => `<button type="button" class="${(f.days || '') === k ? 'is-on' : ''}" data-act="log-days" data-days="${k}" aria-pressed="${(f.days || '') === k}">${l}</button>`).join('')}</div>`;
  const floors = s.b.floors.length > 1 ? `<div class="view-by" role="group" aria-label="Floor">${[['', 'Every floor'], ...s.b.floors.map((x) => [x.id, x.id])].map(([k, l]) => `<button type="button" class="${(f.floor || '') === k ? 'is-on' : ''}" data-act="log-floor" data-floor="${esc(k)}" aria-pressed="${(f.floor || '') === k}"${k ? ` aria-label="Floor ${esc(k)}"` : ''}>${esc(l)}</button>`).join('')}</div>` : '';
  const shown = s.log.slice(0, 500);
  const rows = shown.map((e) => { const [tone, word] = WHO_PILL[kindOf(e)]; return `<tr><td class="when">${esc(when(e.at))}</td><td class="where">${e.flat ? `<a href="#/flat/${encodeURIComponent(e.flat)}">Flat ${esc(e.flat)}</a>` : ''}</td><td><b>${esc(e.what)}</b>${e.reason ? `<div class="t-small">“${esc(e.reason)}”</div>` : ''}</td><td class="by"><span class="pill pill--${tone}">${word}</span><div class="t-small">${esc(e.by || 'system')}</div></td></tr>`; }).join('');
  const head = `<div class="toolbar--head"><a class="btn btn--secondary" href="/api/log.csv?${esc(logQuery())}" download>${ico('upload')}Download CSV</a></div>`;
  $('page').innerHTML = `${head}<p class="lede page-sub">Every action by facilities, Luxeia, tenants and the building itself, with the reason given. Nothing is ever removed.</p>${figures}
    <div class="kit-row log-filters">${chips}<label class="input input--find kit-push">${ico('search')}<input id="lf-q" type="search" value="${esc(f.q || f.flat || '')}" placeholder="Find a flat, word or person" aria-label="Find a flat, word or person"></label>${days}${filtered ? '<button type="button" class="btn btn--quiet btn--sm" data-act="log-clear">Clear</button>' : ''}</div>
    <section class="card card--scroll log-card" aria-labelledby="lg-h"><div class="card__head">${icoSq('history')}<h3 id="lg-h">Everything that happened<small>Newest first · ${s.logMatched > 500 ? `the newest 500 of ${s.logMatched}` : `${s.logMatched || shown.length} entr${(s.logMatched || shown.length) === 1 ? 'y' : 'ies'}`}${filtered ? ' matching' : ''}</small></h3>${floors}</div>
      <div class="card__scroll log-scroll"><table class="table logtable"><thead><tr><th class="when">When</th><th class="where">Where</th><th>What, and why</th><th class="by">Who</th></tr></thead><tbody>${rows || '<tr><td colspan="4">Nothing matches.</td></tr>'}</tbody></table></div></section>`;
  const set = (k, v) => { s.logf = { ...(s.logf || {}), [k]: v }; s.logLoaded = false; clearTimeout(s.logTimer); s.logTimer = setTimeout(() => render(), 250); };
  $('lf-q').oninput = (e) => { const v = e.target.value.trim(); const flat = /^\d+[.-]?\d*$/.test(v) && v.length >= 3; s.logf = { ...(s.logf || {}), q: flat ? '' : v, flat: flat ? v : '' }; s.logLoaded = false; clearTimeout(s.logTimer); s.logTimer = setTimeout(() => render(), 250); };
  s.logSet = set;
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
    const [a, b, u, x, t] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/notify'), api('GET', '/api/updates'), api('GET', '/api/security'), api('GET', '/api/texts')]);
    if (!a.ok || !b.ok) { $('page').innerHTML = '<p class="lede">These couldn\'t be loaded. Try again in a moment.</p>'; return; }
    s.settings = a; s.notify = b; s.updates = u; s.security = x; s.texts = t.ok ? t : null;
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
    ${textsCard()}
    ${clearCard()}
    ${securityCard()}
    ${updatesCard()}
    ${jobsSettingsCard()}
    ${groups.map((g) => `<section class="card settings-card" aria-labelledby="g-${esc(g)}"><h2 id="g-${esc(g)}">${esc(g)}</h2>
      ${s.settings.schema.filter((x) => x.group === g).map(fieldFor).join('')}</section>`).join('')}
    <div class="actions"><button type="button" class="btn btn--gold" data-act="save-settings">Save building settings</button>
      <button type="button" class="btn" data-act="reset-settings">Back to the defaults</button></div>`;
  sectionsAside($('page'));
  navParts('settings', route().id);
}

// Luxeia only, for commissioning: every job and the alerts' history cleared (the owner, 22 December 2026)
function clearCard() {
  if (!s.me || s.me.role !== 'owner') return '';
  return `<section class="card settings-card" aria-labelledby="s-clear"><h2 id="s-clear">Clear jobs and alerts</h2>
    <p class="note">For commissioning, when false reports fill the lists. Clears every job (with its photos) and the alerts' history, snoozes and mutes. Alerts that are still true now come straight back from the floors; nothing in the flats changes. Only Luxeia can do this, and it's logged.</p>
    <div class="kit-row"><label class="check"><input type="checkbox" id="clear-jobs" checked> Every job</label><label class="check"><input type="checkbox" id="clear-alerts" checked> The alerts' history</label></div>
    <button type="button" class="btn btn--danger" data-act="clear-history">Clear them…</button></section>`;
}

// Text alerts (docs/ui-kit/text-alerts-light.html): who gets a text for what, and the escalation order
function textsCard() {
  const t = s.texts;
  if (!t) return '';
  const hour = (h) => { const n = Number(h) % 24; return n === 0 ? 'midnight' : n === 12 ? 'noon' : n < 12 ? `${n}am` : `${n - 12}pm`; };
  const place = (n) => (n ? `${n}${n === 1 ? 'st' : n === 2 ? 'nd' : n === 3 ? 'rd' : 'th'}` : '');
  const rows = t.staff.map((p) => {
    const c = t.people[p.email] || {};
    const tick = (k, what) => `<td><span class="m-label" aria-hidden="true">${what}</span><input type="checkbox" data-f="${k}" aria-label="Text ${esc(p.name)} about ${what.toLowerCase()}"${c[k] ? ' checked' : ''}${p.mobile ? '' : ' disabled'}></td>`;
    return `<tr data-text="${esc(p.email)}"><td class="rules__name"><b>${esc(p.name)}</b><small class="muted"> ${esc(p.role_label)}</small></td>
      <td>${p.mobile ? esc(p.mobile.replace(/^\+44/, '0').replace(/^(\d{5})(\d+)$/, '$1 $2')) : '<span class="muted small">No mobile (add it on their Staff page)</span>'}</td>
      ${tick('water', 'Urgent water')}${tick('urgent', 'Other urgent')}${tick('look', 'Needs a look')}
      <td><span class="m-label" aria-hidden="true">Escalation</span><select data-f="order" aria-label="${esc(p.name)}'s place in the escalation"${p.mobile ? '' : ' disabled'}><option value="0">At once</option>${t.staff.map((_, i) => `<option value="${i + 1}"${c.order === i + 1 ? ' selected' : ''}>${place(i + 1)}</option>`).join('')}</select></td>
      <td>${p.mobile ? `<button type="button" class="btn btn--quiet btn--sm" data-act="test-text" data-email="${esc(p.email)}">Send a test<span class="sr"> text to ${esc(p.name)}</span></button>` : ''}</td></tr>`;
  }).join('');
  const state = !t.on ? '' : !t.available ? '<p class="note note--red">Texts aren\'t set up on Luxeia\'s update server yet, so the Home Assistant app\'s notifications are used.</p>'
    : t.failing ? `<p class="note note--amber">Texts can't be sent right now (${esc(t.failing)}), so the Home Assistant app's notifications are used, and Luxeia has been emailed. It keeps trying.</p>` : '';
  return `<section class="card settings-card" aria-labelledby="s-texts"><h2 id="s-texts">Text alerts</h2>
    ${state}
    <p class="note">Texts take the place of the Home Assistant app's notifications for facilities. Urgent alerts go to the 1st at once, then the 2nd after ${t.step} minutes with no reply, and so on; Luxeia is emailed by the escalation rules as before. Replying ON IT tells everyone.</p>
    <label class="check"><input type="checkbox" id="texts-on"${t.on ? ' checked' : ''}> Send text alerts</label>
    <div class="table-wrap"><table class="table rules"><thead><tr><th>Person</th><th>Mobile</th><th>Urgent water</th><th>Other urgent</th><th>Needs a look</th><th>Escalation</th><th><span class="sr">Test</span></th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="options">
      <label class="field"><span>Next in the escalation after (minutes with no reply)</span><span class="unit"><input id="texts-step" type="number" min="1" max="120" value="${t.step}"><span>min</span></span></label>
      <label class="field"><span>Needs a look: texted from</span><select id="texts-from">${Array.from({ length: 24 }, (_, h) => `<option value="${h}"${h === t.look_from ? ' selected' : ''}>${hour(h)}</option>`).join('')}</select></label>
      <label class="field"><span>until (else the next morning)</span><select id="texts-to">${Array.from({ length: 24 }, (_, h) => h + 1).map((h) => `<option value="${h}"${h === t.look_to ? ' selected' : ''}>${hour(h)}</option>`).join('')}</select></label>
    </div>
    <p class="note">Urgent alerts are texted any time. This month: ${t.month} text${t.month === 1 ? '' : 's'}, about ${t.pence < 100 ? `${t.pence}p` : `£${(t.pence / 100).toFixed(2)}`}. If texts can't be sent, it falls back to the Home Assistant app, and Luxeia is emailed.</p>
    <button type="button" class="btn btn--gold" data-act="save-texts">Save text alerts</button></section>`;
}

// Settings (docs/ui-kit/settings.html): its sections down the side, one shown at a time (#/settings/<section>),
// each card with the kit's heading; Find a setting narrows the sections to those that mention it
function sectionsAside(page) {
  const lede = page.querySelector(':scope > .lede');
  const bar = page.querySelector(':scope > .actions');
  const cards = [...page.querySelectorAll(':scope > .settings-card')].filter((c) => c.querySelector(':scope > h2[id]'));
  const ICON = (t) => (/phone|alert/i.test(t) ? 'bell' : /lockdown|security|access/i.test(t) ? 'shield' : /update/i.test(t) ? 'refresh' : /job/i.test(t) ? 'wrench' : /heat|towel/i.test(t) ? 'thermo'
    : /ventilation|air/i.test(t) ? 'wind' : /empty|polic/i.test(t) ? 'home' : /screen/i.test(t) ? 'monitor' : /report|price/i.test(t) ? 'chart' : /flat/i.test(t) ? 'key' : 'sliders');
  for (const c of cards) {
    const h = c.querySelector(':scope > h2[id]');
    const n = c.querySelectorAll('label.setting').length;
    const changed = [...c.querySelectorAll('.setting__default')].filter((x) => x.textContent.trim() !== 'Default').length;
    c.dataset.building = n && /^g-/.test(h.id) && !['g-jobs', 'g-updates'].includes(h.id) ? '1' : '';
    c.dataset.count = String(n || c.querySelectorAll('tr[data-rule], tr[data-esc], tr[data-auto]').length || '');
    const head = document.createElement('div');
    head.className = 'card__head';
    head.innerHTML = `<span class="ico-sq" aria-hidden="true"><svg class="ico" aria-hidden="true"><use href="#i-${ICON(h.textContent)}"/></svg></span>`;
    h.classList.add('set-title');
    if (n) { const sm = document.createElement('small'); sm.textContent = `${n} setting${n === 1 ? '' : 's'}${changed ? ` · ${changed} changed from ${changed === 1 ? 'its' : 'their'} default` : ''}`; h.appendChild(sm); }
    c.insertBefore(head, h); head.appendChild(h);
    const body = document.createElement('div');
    body.className = 'card__body';
    while (head.nextSibling) body.appendChild(head.nextSibling);
    c.appendChild(body);
    c.classList.add('set-card');
  }
  const ids = cards.map((c) => c.querySelector('h2[id]').id);
  const want = route().id && ids.includes(route().id) ? route().id : ids.includes(s.setSec) ? s.setSec : ids[0];
  // The menu lists the sections beneath Settings
  s.settingSections = cards.map((c) => { const h = c.querySelector('h2[id]'); return [h.id, h.firstChild.textContent.trim()]; });
  s.settingWant = want;
  s.setSec = want;
  const main = document.createElement('div');
  main.className = 'settings-main';
  for (const c of cards) { c.hidden = c.querySelector('h2[id]').id !== want; main.appendChild(c); }
  if (bar) { bar.classList.add('card__actions', 'set-bar'); const chosen = cards.find((c) => !c.hidden); bar.hidden = !(chosen && chosen.dataset.building); if (chosen && chosen.dataset.building) chosen.querySelector('.card__body').appendChild(bar); }
  const nav = document.createElement('nav');
  nav.className = 'card sec-nav settings-nav';
  nav.setAttribute('aria-label', 'Sections of the settings');
  nav.innerHTML = `<label class="input input--find set-find"><svg class="ico" aria-hidden="true"><use href="#i-search"/></svg><input id="set-find" type="search" placeholder="Find a setting" aria-label="Find a setting" value="${esc(s.setFind || '')}"></label>
    ${cards.map((c) => { const h = c.querySelector('h2[id]'); const name = h.firstChild.textContent.trim(); return `<a href="#/settings/${esc(encodeURIComponent(h.id))}" data-sec="${esc(h.id)}" class="${h.id === want ? 'is-on' : ''}"${h.id === want ? ' aria-current="page"' : ''}>${esc(name)}${c.dataset.count ? `<span>${esc(c.dataset.count)}</span>` : ''}</a>`; }).join('')}`;
  const wrap = document.createElement('div');
  wrap.className = 'settings-layout set-layout';
  wrap.append(nav, main);
  page.replaceChildren(...(lede ? [lede] : []), wrap);
  const find = () => {
    const q = (s.setFind || '').trim().toLowerCase();
    for (const c of cards) { const a = nav.querySelector(`[data-sec="${c.querySelector('h2[id]').id}"]`); a.hidden = !!q && !c.textContent.toLowerCase().includes(q); }
  };
  $('set-find').oninput = (e) => { s.setFind = e.target.value; find(); };
  find();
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
  if (j) return `<a class="btn btn--secondary" href="${jobLink(j)}">Job ${esc(j.id)}</a>`;
  return can('jobs.manage') ? `<button type="button" class="btn btn--secondary" data-act="job-from-alert" data-key="${esc(a.key)}">Make a job</button>` : '';
}

function flatJobsCard(fid) {
  if (!s.j) return '';
  const list = s.j.jobs.filter((j) => j.flat === fid && !CLOSED.has(j.status));
  if (!list.length && !can('jobs.manage')) return '';
  return `<section class="card" aria-labelledby="c-jobs"><h2 id="c-jobs">Jobs</h2>
    ${list.length ? `<ul class="joblist">${list.map((j) => `<li><a href="${jobLink(j)}">${esc(j.id)} · ${esc(j.title)}</a><span>${esc(s.j.statuses[j.status])} · ${esc(dueText(j))}</span></li>`).join('')}</ul>` : '<p class="note">No jobs open for this flat.</p>'}
    ${can('jobs.manage') ? `<div class="actions"><button type="button" class="btn" data-act="job-new" data-where="flat:${esc(fid)}">Raise a job</button></div>` : ''}</section>`;
}

// The Jobs page (docs/ui-kit/jobs-list.html, jobs-board.html): a list with the chosen job beside it, or a
// board of its stages. #/job/<id> opens it with that job chosen (phone links, the alerts' Job buttons).
const JOB_STEP = { open: 0, assigned: 0, in_progress: 1, waiting: 2, done: 3 };
const PR_PILL = { P1: 'urgent', P2: 'look', P3: 'info', P4: 'off' };
function jobPill(j) { return `<span class="pill pill--${PR_PILL[j.priority] || 'off'}" title="${esc(s.j.priorities[j.priority] || '')}">${esc(j.priority)}</span>`; }
function jobState(j) {
  if (overdue(j)) return ['urgent', 'Overdue'];
  return { open: ['off', 'To do'], assigned: ['off', 'To do'], in_progress: ['gold', 'In progress'], waiting: ['info', 'Waiting'], done: ['ok', 'Done'], cancelled: ['off', 'Cancelled'] }[j.status] || ['off', j.status];
}
function dayWord(sec) {
  const d = new Date(sec * 1000), t = now();
  const key = (x) => new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(x);
  if (key(d) === key(t)) return `today ${time(d)}`;
  if (key(d) === key(new Date(t.getTime() + 86400000))) return 'tomorrow';
  if (key(d) === key(new Date(t.getTime() - 86400000))) return 'yesterday';
  return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: tz() }).format(d);
}
function jobDue(j) {
  if (j.status === 'done') return `Done ${dayWord(j.closed)}`;
  if (j.status === 'cancelled') return `Cancelled ${dayWord(j.closed)}`;
  return overdue(j) ? `Was due ${dayWord(j.due)}` : `Due ${dayWord(j.due)}`;
}
function daysText(sec) { const d = Math.max(0, sec) / 86400; return d < 1 ? `${Math.max(1, Math.round(d * 24))} h` : `${Math.round(d)} day${Math.round(d) === 1 ? '' : 's'}`; }

function jobPage(id) { s.jsel = id; s.jview = 'list'; jobsPage(); }

function jobsPage() {
  $('title').textContent = 'Jobs';
  if (!s.j) { $('page').innerHTML = '<p class="lede">Loading…</p>'; loadJobs().then(() => ['jobs', 'job'].includes(route().page) && render()); return; }
  const all = s.j.jobs;
  const seeAll = can('view') || can('jobs.manage');
  const open = all.filter((j) => !CLOSED.has(j.status));
  const mine = open.filter((j) => j.assignee === s.me.email);
  const notGiven = open.filter((j) => !j.assignee);
  const late = open.filter(overdue);
  const done = all.filter((j) => CLOSED.has(j.status) && (seeAll || j.assignee === s.me.email));
  const filters = [...(seeAll ? [['open', 'Open', open]] : []), ['mine', 'Mine', mine], ...(seeAll ? [['unassigned', 'Not given', notGiven]] : []), ['done', 'Done', done]];
  if (!filters.some(([k]) => k === s.jfilter)) s.jfilter = seeAll ? 'open' : 'mine';
  const q = (s.jq || '').trim().toLowerCase();
  const match = (j) => !q || `${j.id} ${j.title} ${j.flat} ${j.floor} ${j.assignee_name}`.toLowerCase().includes(q);
  const view = s.jview === 'board' ? 'board' : 'list';
  const weekAgo = now().getTime() / 1000 - 7 * 86400;
  const doneWeek = done.filter((j) => j.status === 'done' && j.closed >= weekAgo);
  const onTime = doneWeek.filter((j) => j.closed <= j.due).length;
  const avg = doneWeek.length ? doneWeek.reduce((t, j) => t + (j.closed - j.created), 0) / doneWeek.length : 0;
  const waiting = open.filter((j) => j.status === 'waiting').sort((x, y) => (x.status_at || x.created) - (y.status_at || y.created));
  const firstLate = [...late].sort((x, y) => x.due - y.due)[0];
  const stat = (label, icon, tone, value, unit, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const nJobs = (n) => (n === 1 ? 'job' : 'jobs');
  const figures = seeAll ? `<div class="figures">
    ${stat('Open', 'wrench', '', open.length, nJobs(open.length), `${notGiven.length} not given to anyone`, `${open.filter((j) => j.priority === 'P1').length} urgent`)}
    ${stat('Overdue', 'clock', 'red', late.length, nJobs(late.length), firstLate ? `${firstLate.title}${firstLate.flat ? `, ${firstLate.flat}` : ''}` : 'Nothing overdue', firstLate ? daysText(now().getTime() / 1000 - firstLate.due) : '', late.length ? ' stat--urgent' : '')}
    ${stat('Waiting', 'pause', 'amber', waiting.length, nJobs(waiting.length), waiting[0] ? waiting[0].title : 'Nothing waiting', waiting[0] ? `Since ${dayWord(waiting[0].status_at || waiting[0].created)}` : '')}
    ${stat('Done this week', 'check', 'green', doneWeek.length, nJobs(doneWeek.length), doneWeek.length ? `On time ${onTime} of ${doneWeek.length}` : 'None yet', doneWeek.length ? `Average ${daysText(avg)}` : '')}
  </div>` : '';
  const chips = `<div class="chips" role="group" aria-label="Show">${filters.map(([k, label, l]) => `<button type="button" class="chip${s.jfilter === k ? ' is-on' : ''}" data-act="jobs-filter" data-f="${k}" aria-pressed="${s.jfilter === k}">${label} <b>${l.length}</b></button>`).join('')}</div>`;
  const tools = `<div class="kit-row jobs-tools">${chips}<label class="input input--find kit-push">${ico('search')}<input id="jq" type="search" placeholder="Find a job" value="${esc(s.jq || '')}" aria-label="Find a job, flat or person"></label>
    <div class="view-by" role="group" aria-label="Show as">${[['list', 'List'], ['board', 'Board']].map(([k, l]) => `<button type="button" class="${k === view ? 'is-on' : ''}" data-act="jobs-view" data-v="${k}" aria-pressed="${k === view}">${l}</button>`).join('')}</div></div>`;
  const head = `<div class="toolbar--head"><a class="btn btn--secondary" href="/api/jobs.csv" download>${ico('upload')}Download</a>${can('jobs.manage') ? `<button type="button" class="btn btn--gold" data-act="job-new">${ico('plus')}Raise a job</button>` : ''}</div>`;
  const sub = `<p class="lede page-sub">${esc([`${open.length} open`, ...(late.length ? [`${late.length} overdue`] : []), `${doneWeek.length} done this week`].join(' · '))}</p>`;
  let body;
  if (view === 'board') {
    const lanes = [['To do', (j) => ['open', 'assigned'].includes(j.status)], ['In progress', (j) => j.status === 'in_progress'], ['Waiting', (j) => j.status === 'waiting'], ['Done', (j) => j.status === 'done' && j.closed >= weekAgo]];
    const pool = (s.jfilter === 'mine' ? all.filter((j) => j.assignee === s.me.email) : s.jfilter === 'unassigned' ? all.filter((j) => !j.assignee) : all).filter(match).filter((j) => seeAll || j.assignee === s.me.email);
    body = `<div class="board">${lanes.map(([name, test]) => {
      const js = pool.filter(test).sort(name === 'Done' ? (x, y) => y.closed - x.closed : (x, y) => x.priority.localeCompare(y.priority) || x.due - y.due);
      return `<section class="lane" aria-label="${esc(name)}"><div class="lane__head"><b>${esc(name)}</b><span class="count count--gold">${js.length}</span></div><div class="lane__body">${js.map((j) => `<a class="jcard${overdue(j) ? ' jcard--late' : ''}" href="${jobLink(j)}"><span class="jcard__top">${jobPill(j)}<span class="t-small">${esc(j.id)}</span></span><b>${esc(j.title)}</b><span class="t-small">${esc(jobWhere(j))}</span>
        <span class="jcard__foot"><span class="avatar" aria-hidden="true">${esc(j.assignee_name ? initials(j.assignee_name) : '–')}</span><span class="t-small">${esc(j.assignee_name || 'Not given out')}</span><span class="t-small kit-push${overdue(j) ? ' up' : ''}">${esc(jobDue(j))}</span></span></a>`).join('') || '<p class="kit-note lane__empty">None</p>'}</div></section>`;
    }).join('')}</div>`;
  } else {
    let list = filters.find(([k]) => k === s.jfilter)[2].filter(match);
    list = [...list].sort(s.jfilter === 'done' ? (x, y) => y.closed - x.closed : (x, y) => x.priority.localeCompare(y.priority) || x.due - y.due);
    const chosen = all.find((j) => j.id === s.jsel);
    const sel = route().page === 'job' ? chosen : chosen && list.includes(chosen) ? chosen : list[0];
    s.jsel = sel ? sel.id : '';
    const heading = { open: ['Open jobs', "Most urgent first, then by when they're due"], mine: ['Your jobs', 'Given to you'], unassigned: ['Not given to anyone', 'Give each to someone'], done: ['Done', 'Newest first'] }[s.jfilter];
    const rows = list.map((j) => { const [k, w] = jobState(j); return `<button type="button" class="row row--job row--pick${overdue(j) ? ' row--late' : ''}${j === sel ? ' is-selected' : ''}" data-act="job-pick" data-id="${esc(j.id)}" aria-pressed="${j === sel}">${jobPill(j)}<span class="row__main"><b>${esc(j.title)}</b><small>${esc(`${j.id} · ${jobWhere(j)} · ${j.assignee_name || 'Not given out'}`)}</small></span><span class="pill pill--${k} pill--plain">${esc(w)}</span><span class="t-small due">${esc(jobDue(j))}</span></button>`; }).join('');
    const listCard = `<section class="card card--scroll jobs-list" aria-labelledby="j-list"><div class="card__head">${icoSq('wrench')}<h3 id="j-list">${esc(heading[0])}<small>${esc(heading[1])}</small></h3></div>
      <div class="card__scroll"><div class="list">${rows || `<div class="empty"><strong>${s.jfilter === 'mine' ? 'Nothing for you' : 'No jobs here'}</strong><span>${s.jfilter === 'mine' ? 'Jobs given to you show here.' : q ? 'Nothing matches that.' : ''}</span></div>`}</div></div></section>`;
    body = `<div class="split split--jobs">${listCard}${sel ? jobDetail(sel) : `<section class="card card--detail is-empty" aria-labelledby="j-sel"><div class="card__head">${icoSq('wrench')}<h3 id="j-sel">No job chosen<small>Choose one on the left</small></h3></div><div class="card__body"><div class="empty"><span>${route().page === 'job' ? "That job isn't one of yours. It may have been given to someone else." : 'Nothing to show.'}</span></div></div></section>`}</div>`;
  }
  $('page').innerHTML = `${head}${sub}${figures}${tools}${body}`;
  $('jq').oninput = (e) => { s.jq = e.target.value; soon(); };
}

function jobDetail(j) {
  const manage = can('jobs.manage');
  const work = canWork(j);
  const closed = CLOSED.has(j.status);
  const flatLink = j.flat && s.b.flats[j.flat] !== undefined ? `<a href="#/flat/${encodeURIComponent(j.flat)}">Flat ${esc(j.flat)}</a> · Floor ${esc(floorOf(j.flat) || j.floor)}` : esc(jobWhere(j));
  const step = JOB_STEP[j.status];
  const steps = ['To do', 'In progress', 'Waiting', 'Done'].map((l, i) => `<span class="${step === i ? 'is-on' : step != null && i < step && !(i === 2 && j.status === 'done') ? 'is-done' : ''}">${l}</span>`).join('');
  const acts = [];
  const primaryDone = j.status === 'in_progress' || (!work && manage);
  if (work && j.status !== 'in_progress') acts.push('<button type="button" class="btn btn--primary" data-act="job-start">Start</button>');
  if (work || (manage && !closed)) acts.push(`<button type="button" class="btn ${primaryDone && !acts.length ? 'btn--primary' : 'btn--secondary'}" data-act="job-done">Done</button>`);
  if (work && j.status !== 'waiting') acts.push('<button type="button" class="btn btn--secondary" data-act="job-wait">Waiting</button>');
  if (manage && !closed) acts.push('<button type="button" class="btn btn--secondary" data-act="job-give">Give to…</button>');
  if (manage || work) acts.push(`<button type="button" class="btn btn--secondary" data-act="job-photos">${ico('upload')}Add photos</button>`);
  if (j.source === 'turnover' && j.flat && (manage || work)) acts.unshift('<button type="button" class="btn btn--primary" data-act="job-inspect">Move-out inspection</button>');
  if (j.inspection) acts.push(`<a class="btn btn--quiet" href="#/inspection/${encodeURIComponent(j.inspection)}">Its inspection</a>`);
  if (manage) acts.push('<button type="button" class="btn btn--quiet" data-act="job-edit">Change</button>');
  if (manage && closed) acts.push('<button type="button" class="btn btn--secondary" data-act="job-reopen">Open it again</button>');
  if (manage && !closed) acts.push('<button type="button" class="btn btn--quiet btn--quiet-red kit-push" data-act="job-cancel">Cancel the job</button>');
  const mayNote = manage || (j.assignee === s.me.email && can('jobs.work'));
  const notes = [...j.notes].reverse().map((n) => `<div class="act"><time>${esc(dayWord(n.at).replace(/^today /, ''))}</time><div><b>${esc(n.text)}</b><span>${esc(n.by)}</span></div></div>`).join('');
  const raised = `${dayWord(j.created).replace(/^today /, 'Today ')} by ${j.by} · from ${(s.j.sources[j.source] || j.source).toLowerCase()}`;
  return `<section class="card card--detail job-detail" aria-labelledby="j-sel"><div class="card__head">${icoSq('wrench', j.priority === 'P1' ? 'red' : '')}<h3 id="j-sel">${esc(j.title)}<small>${esc(j.id)} · ${esc(s.j.statuses[j.status])}</small></h3>${jobPill(j)}</div>
    <div class="card__body detail">
      ${j.status === 'cancelled' ? '' : `<div class="jobsteps" aria-label="Where it's got to">${steps}</div>`}
      ${j.detail ? `<p class="job-detail__text">${esc(j.detail)}</p>` : ''}
      ${j.photos ? `<div class="job-photos">${Array.from({ length: j.photos }, (_, i) => `<a href="/api/jobs/${encodeURIComponent(j.id)}/photos/${i + 1}" target="_blank" rel="noopener" aria-label="Open photo ${i + 1} of ${esc(j.id)}"><img src="/api/jobs/${encodeURIComponent(j.id)}/photos/${i + 1}" alt="Photo ${i + 1} of ${esc(j.id)}" loading="lazy"></a>`).join('')}</div>` : ''}
      <dl class="facts"><dt>Where</dt><dd>${flatLink}</dd><dt>Given to</dt><dd>${esc(j.assignee_name || 'Nobody yet')}</dd>
        <dt>Due</dt><dd class="${overdue(j) ? 'up' : ''}">${esc(jobDue(j))}</dd><dt>Raised</dt><dd>${esc(raised)}</dd>
        ${j.closed ? `<dt>${j.status === 'done' ? 'Done' : 'Cancelled'}</dt><dd>${esc(when(j.closed))} by ${esc(j.closed_by)}</dd>` : ''}</dl>
      <div><span class="t-label">Notes</span>${notes ? `<div class="activity">${notes}</div>` : '<p class="kit-note">No notes yet.</p>'}</div>
      ${mayNote ? `<label class="field"><span>Add a note</span><textarea id="job-note" class="input" rows="2" maxlength="2000" placeholder="What you found, what you did, what's needed"></textarea></label>
        <div class="kit-row"><button type="button" class="btn btn--secondary btn--sm" data-act="job-note">Add the note</button></div>` : ''}
      ${acts.length ? `<div class="card__actions"><div class="kit-row job-actions">${acts.join('')}</div></div>` : ''}
    </div></section>`;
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
  // A leak's job done clears its leak alert (or says why it stays)
  toast(r.leak ? `${said} ${r.leak}` : said);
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
  const pct = (x, of) => (of ? Math.round(x / of * 100) : 0);
  const lateDays = checks.filter((c) => c.status === 'overdue' && c.last).map((c) => Math.round((now().getTime() - new Date(`${c.due}T12:00:00`).getTime()) / 86400000));
  const soonJobs = checks.filter((c) => c.status === 'soon' && checkJob(c)).length;
  const stat = (label, icon, tone, value, unit, meter, left, right, extra = '') => `<div class="stat${extra}">
      <div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div>
      <div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div>
      <div class="meter${meter[1] ? ` meter--${meter[1]}` : ''}"><i data-pct="${meter[0]}"></i></div>
      <div class="stat__sub"><span>${esc(left)}</span><span>${esc(right)}</span></div></div>`;
  const word = (x, one, many) => (x === 1 ? one : many);
  const lowest = m.batteries[0];
  const figures = `<div class="figures figures--5">
    ${stat('Overdue', 'clock', 'red', n('overdue'), word(n('overdue'), 'check', 'checks'), [pct(n('overdue'), checks.length), 'bad'], `${statLate} statutory`, lateDays.length ? `${Math.max(...lateDays)} day${Math.max(...lateDays) === 1 ? '' : 's'} late` : '', n('overdue') ? ' stat--urgent' : '')}
    ${stat('Due soon', 'calendar', 'amber', n('soon'), word(n('soon'), 'check', 'checks'), [pct(n('soon'), checks.length), 'look'], `Within ${m.settings.remind_days} days`, soonJobs ? `${soonJobs} job${soonJobs === 1 ? '' : 's'} raised` : '')}
    ${stat('Not recorded yet', 'help', '', n('never'), word(n('never'), 'check', 'checks'), [pct(n('never'), checks.length), ''], 'Give the date last done', '')}
    ${stat('Outlets to flush', 'drop', 'amber', m.flush.length, word(m.flush.length, 'flat', 'flats'), [pct(m.flush.length, Object.keys(s.b.flats).length), 'look'], `No water for ${m.settings.stagnation_days} days`, `${m.flush.filter((x) => flushJob(x.flat)).length} jobs`)}
    ${stat('Batteries low', 'bolt', low.length ? 'amber' : 'green', low.length, `of ${m.batteries.length}`, [m.batteries.length ? pct(m.batteries.length - low.length, m.batteries.length) : 0, low.length ? 'look' : 'ok'], 'Leak sensors', lowest ? `Lowest ${lowest.battery}%` : 'None reporting')}
  </div>`;
  const tab = ['register', 'flush', 'batteries'].includes(s.mtab) ? s.mtab : 'register';
  s.mfilter = s.mfilter || 'all';
  const tabs = `<div class="tabs" role="tablist" aria-label="Maintenance">${[['register', `Register · ${checks.length}`], ['flush', `Outlets to flush · ${m.flush.length}`], ['batteries', `Batteries · ${m.batteries.length}`]].map(([k, l]) => `<button type="button" role="tab" class="${k === tab ? 'is-on' : ''}" data-act="mt-tab" data-tab="${k}" aria-selected="${k === tab}">${esc(l)}</button>`).join('')}</div>`;
  const chips = tab === 'register' ? `<div class="chips kit-push" role="group" aria-label="Show">${[['all', 'All', checks.length], ['todo', 'Needs doing', checks.filter((c) => c.status !== 'ok').length], ['statutory', 'Statutory', checks.filter((c) => c.statutory).length]]
    .map(([k, label, c]) => `<button type="button" class="chip${s.mfilter === k ? ' is-on' : ''}" data-act="mt-filter" data-f="${k}" aria-pressed="${s.mfilter === k}">${label} <b>${c}</b></button>`).join('')}</div>` : '';
  const pill = { overdue: 'urgent', soon: 'look', never: 'off', ok: 'ok' };
  let card;
  if (tab === 'register') {
    const shown = checks.filter((c) => s.mfilter === 'all' || (s.mfilter === 'todo' ? c.status !== 'ok' : c.statutory));
    card = `<section class="card" aria-labelledby="m-reg"><div class="card__head">${icoSq('calendar')}<h3 id="m-reg">The register<small>A check's job is raised by itself ${m.settings.remind_days} days before it's due; finishing the job records it here</small></h3></div>
      <div class="card__body">${shown.length ? `<div class="table-wrap"><table class="table reg register"><thead><tr><th>Check</th><th>Where</th><th>How often</th><th>Last done</th><th>Next due</th><th class="status">Status</th><th class="acts"><span class="sr">Actions</span></th></tr></thead><tbody>
        ${shown.map((c) => { const job = checkJob(c); const small = [c.statutory ? 'Statutory' : '', c.scope, c.owner_name ? `Looked after by ${c.owner_name}` : ''].filter(Boolean).join(' · '); return `<tr data-check="${esc(c.id)}">
          <td><b>${esc(c.task)}</b>${small ? `<span class="t-small">${esc(small)}</span>` : ''}<span class="reg__links"><button type="button" class="linkbtn" data-act="mt-history" aria-label="History of ${esc(c.task)}">History${c.count ? ` (${c.count})` : ''}</button>${manage ? `<button type="button" class="linkbtn linkbtn--red" data-act="mt-remove" aria-label="Remove ${esc(c.task)}">Remove</button>` : ''}</span></td>
          <td>${esc(checkWhere(c))}</td><td>${esc(everyText(c.every))}</td>
          <td>${c.last ? esc(dateText(c.last)) : '–'}</td><td>${c.last ? esc(dateText(c.due)) : '–'}</td>
          <td class="status"><span class="pill pill--${pill[c.status]}">${CHECK_STATUS[c.status][0]}</span>${job ? `<a class="t-small joblink" href="${jobLink(job)}">${esc(job.id)}</a>` : ''}</td>
          <td class="acts">${manage ? `<button type="button" class="btn btn--secondary btn--sm" data-act="mt-record" aria-label="Record ${esc(c.task)} as done">Record it</button><button type="button" class="btn btn--quiet btn--sm" data-act="mt-edit" aria-label="Change ${esc(c.task)}">Change</button>` : ''}</td>
        </tr>`; }).join('')}</tbody></table></div>` : '<div class="empty"><strong>Nothing here</strong><span>Every check is up to date.</span></div>'}</div></section>`;
  } else if (tab === 'flush') {
    card = `<section class="card" aria-labelledby="m-flush"><div class="card__head">${icoSq('drop')}<h3 id="m-flush">Outlets to flush<small>No water drawn for ${m.settings.stagnation_days} days or more: water standing in the pipes is a legionella risk. ${m.settings.flush_jobs ? 'Each gets a job, which closes itself once water is drawn.' : 'Jobs for these are switched off.'}</small></h3></div>
      <div class="card__body">${m.flush.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>Flat</th><th>Last water drawn</th><th>The flat</th><th class="status">Job</th></tr></thead><tbody>
        ${m.flush.map((x) => { const j = flushJob(x.flat); return `<tr><td><a href="#/flat/${encodeURIComponent(x.flat)}">Flat ${esc(x.flat)}</a></td><td>${esc(when(x.last_flow))} (${x.days} days)</td><td>${x.occupied ? 'Let' : 'Empty'}</td><td class="status">${j ? `<a class="joblink" href="${jobLink(j)}">${esc(j.id)}</a>` : '–'}</td></tr>`; }).join('')}
      </tbody></table></div>` : '<div class="empty"><strong>None</strong><span>Water has been drawn in every flat recently.</span></div>'}</div></section>`;
  } else {
    const shownB = m.batteries.slice(0, s.mbatAll ? undefined : 12);
    card = `<section class="card" aria-labelledby="m-bat"><div class="card__head">${icoSq('bolt')}<h3 id="m-bat">Leak sensor batteries<small>Lowest first. ${low.length ? `${low.length} low: change ${low.length === 1 ? 'it' : 'them'} before the sensor stops reporting.` : 'None are low.'}</small></h3>${m.batteries.length > 12 ? `<button type="button" class="btn btn--quiet btn--sm" data-act="mt-batteries">${s.mbatAll ? 'Show the lowest only' : `Show all ${m.batteries.length}`}</button>` : ''}</div>
      <div class="card__body">${m.batteries.length ? `<div class="bat-grid">${shownB.map((b) => `<div class="bat"><a class="bat__flat" href="#/flat/${encodeURIComponent(b.flat)}">Flat ${esc(b.flat)}</a><span class="pill pill--${b.critical ? 'urgent' : b.low ? 'look' : 'ok'}">${b.critical ? 'Change now' : b.low ? 'Low' : 'Fine'}</span><span class="meter${b.critical ? '' : b.low ? ' meter--look' : ' meter--ok'} bat__meter" role="img" aria-label="${b.battery}%"><i data-pct="${b.battery}"></i></span><b class="bat__pct">${b.battery}%</b></div>`).join('')}</div>`
        : '<div class="empty"><span>No leak sensors are reporting their batteries yet.</span></div>'}</div></section>`;
  }
  const head = `<div class="toolbar--head">${can('settings') ? `<button type="button" class="btn btn--secondary" data-act="mt-settings">${ico('sliders')}Maintenance settings</button>` : ''}<a class="btn btn--secondary" href="/api/maintenance.csv" download>${ico('upload')}Download the register</a>${manage ? `<button type="button" class="btn btn--gold" data-act="mt-add">${ico('plus')}Add a check</button>` : ''}</div>`;
  const sub = [statLate ? `${statLate} statutory check${statLate === 1 ? '' : 's'} overdue` : '', `${checks.length} checks in the register`, `reminders ${m.settings.remind_days} days before`].filter(Boolean).join(' · ');
  // The page fits the window, the register scrolling inside; its settings are behind a button (the owner, 23 December 2026)
  $('page').innerHTML = `${head}<p class="lede page-sub">${esc(sub)}. A suggested UK register: change any line to match the building's own risk assessments. Fire tests are only recorded here; fire safety is wired and run separately.</p>${figures}<div class="kit-row mt-tools">${tabs}${chips}</div><div class="fit fit--one">${card}</div>`;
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
  if (act === 'mt-tab') { s.mtab = el.dataset.tab; render(); return true; }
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
    const m = s.m.settings;
    const tick = (name, label, on) => ({ html: `<label class="setting setting--tick"><span class="setting__label">${label}</span><input name="${name}" type="checkbox"${on ? ' checked' : ''}></label>` });
    const v = await ask({ title: 'Maintenance settings', ok: 'Save maintenance settings', fields: [
      { html: '<p class="note">When the building raises maintenance jobs by itself.</p>' },
      { name: 'remind', label: "Raise a check's job this many days before it's due", type: 'number', value: m.remind_days, min: 0, max: 90, step: 1 },
      tick('auto', 'Raise jobs for checks coming due', m.auto_jobs),
      { name: 'stag', label: "Flush a flat's outlets after this many days with no water", type: 'number', value: m.stagnation_days, min: 0.5, max: 60, step: 0.5 },
      tick('flush', 'Raise a job for each flat to flush', m.flush_jobs)] });
    if (!v) return true;
    const r = await api('PUT', '/api/maintenance-settings', { remind_days: parseFloat(v.remind), stagnation_days: parseFloat(v.stag), auto_jobs: v.auto === 'on', flush_jobs: v.flush === 'on' });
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
  // The Staff page (docs/ui-kit/staff.html): figures, everyone, then what each role can do
  const st = s.staff;
  const owner = s.me.role === 'owner';
  const groups = [...new Set(st.rights.map((r) => r.group))];
  const active = st.people.filter((p) => p.status === 'active');
  const week = now().getTime() / 1000 - 7 * 86400;
  const recent = active.filter((p) => p.last && p.last >= week).length;
  const phones = Object.keys(st.phones || {}).length;
  const contractors = active.filter((p) => p.role === 'contractor');
  const companies = new Set(contractors.map((p) => p.company || p.name)).size;
  const off = st.people.filter((p) => p.status !== 'active');
  const openJobs = s.j ? s.j.jobs.filter((j) => !CLOSED.has(j.status) && contractors.some((c) => c.email === j.assignee)).length : null;
  const stat = (label, icon, tone, value, unit, meter, left, extra = '') => `<div class="stat${extra}"><div class="stat__top">${esc(label)}${icoSq(icon, tone)}</div><div class="stat__value">${esc(value)}<small>${esc(unit)}</small></div><div class="meter${meter[1] ? ` meter--${meter[1]}` : ''}"><i data-pct="${meter[0]}"></i></div><div class="stat__sub"><span>${esc(left)}</span><span></span></div></div>`;
  const figures = `<div class="figures">
    ${stat('Staff', 'users', '', active.length, active.length === 1 ? 'person' : 'people', [100, 'ok'], `${recent} signed in this week`, ' stat--dark')}
    ${stat('Phones for alerts', 'phone', phones ? 'green' : 'amber', phones, phones === 1 ? 'phone' : 'phones', [phones ? 100 : 0, phones ? 'ok' : 'look'], phones ? 'Signed in to the facilities NUC' : 'Set up in Settings › Phone alerts')}
    ${stat('Contractors', 'wrench', '', companies, companies === 1 ? 'company' : 'companies', [active.length ? Math.round(contractors.length / active.length * 100) : 0, ''], openJobs == null ? `${contractors.length} account${contractors.length === 1 ? '' : 's'}` : `${openJobs} open job${openJobs === 1 ? '' : 's'}`)}
    ${stat('Switched off or ended', 'lock', off.length ? 'amber' : 'green', off.length, off.length === 1 ? 'account' : 'accounts', [st.people.length ? Math.round(off.length / st.people.length * 100) : 0, 'look'], off.length ? 'They can\'t sign in' : 'Everyone can sign in')}
  </div>`;
  const rolePill = (p) => `<span class="pill pill--${p.role === 'owner' ? 'off' : p.role === 'manager' ? 'gold' : p.role === 'contractor' ? 'info' : 'ok'}">${esc(p.role_label)}</span>`;
  const people = `<section class="card" aria-labelledby="st-all"><div class="card__head">${icoSq('users')}<h3 id="st-all">Everyone<small>Roles and floors are enforced by the building, not just hidden; contractors see only their jobs' flats, between their dates</small></h3></div>
    <div class="card__body"><div class="table-wrap"><table class="table st staff-table"><thead><tr><th scope="col">Name</th><th scope="col" class="role">Role</th><th scope="col">Floors</th><th scope="col">Access</th><th scope="col">Last signed in</th><th scope="col" class="acts"><span class="sr">Change</span></th></tr></thead><tbody>
      ${st.people.map((p) => `<tr class="${p.status !== 'active' ? 'is-off' : ''}">
        <td><div class="who"><span class="avatar" aria-hidden="true">${esc(initials(p.name))}</span><div><b>${esc(p.name)}${p.company ? ` · ${esc(p.company)}` : ''}</b><small>${esc(p.email)}</small></div></div></td>
        <td class="role">${rolePill(p)}</td><td>${esc(scopeText(p.scope))}</td>
        <td>${esc(accessText(p))}${p.access && p.status === 'active' ? `<div class="t-small">${esc(p.access)}</div>` : ''}</td>
        <td>${p.last ? esc(when(p.last)) : 'Never'}</td>
        <td class="acts">${canChange(p) ? `<button type="button" class="btn btn--quiet btn--sm" data-act="staff-edit" data-email="${esc(p.email)}" aria-label="Change ${esc(p.name)}'s account">Change</button>` : p.email === s.me.email ? '<span class="t-small">You</span>' : ''}</td></tr>`).join('')}
    </tbody></table></div></div></section>`;
  const roles = `<section class="card roles-card" aria-labelledby="s-roles"><div class="card__head">${icoSq('key')}<h3 id="s-roles">What each role can do<small>${owner ? 'Tick what each role can do. Luxeia\'s own role always has everything.' : 'Only Luxeia can change these.'}</small></h3></div>
    <div class="card__body"><div class="table-wrap"><table class="table rights matrix"><thead><tr><th scope="col">Can</th>${st.roles.map((r) => `<th scope="col">${esc(r.label)}</th>`).join('')}</tr></thead><tbody>
      ${groups.map((g) => `<tr class="matrix__group"><th colspan="${st.roles.length + 1}" scope="colgroup">${esc(g)}</th></tr>${st.rights.filter((x) => x.group === g).map((x) => `<tr><td>${esc(x.label)}</td>${st.roles.map((r) => `<td class="matrix__cell">${owner && !r.fixed ? `<input type="checkbox" data-role="${r.key}" data-right="${x.key}" aria-label="${esc(r.label)}: ${esc(x.label)}"${r.rights.includes(x.key) ? ' checked' : ''}>` : `<input type="checkbox" class="sr" data-role="${r.key}" data-right="${x.key}" aria-label="${esc(r.label)}: ${esc(x.label)}"${r.rights.includes(x.key) ? ' checked' : ''} disabled><span class="${r.rights.includes(x.key) ? 'yes' : 'no'}" aria-hidden="true">${r.rights.includes(x.key) ? '✓' : '—'}</span>`}</td>`).join('')}</tr>`).join('')}`).join('')}
    </tbody></table></div>
    ${owner ? '<div class="card__actions"><div class="kit-row"><button type="button" class="btn btn--secondary" data-act="roles-save">Save what each role can do</button></div></div>' : ''}</div></section>`;
  const head = `<div class="toolbar--head"><button type="button" class="btn btn--gold" data-act="staff-add">${ico('plus')}Add someone</button></div>`;
  $('page').innerHTML = `${head}<p class="lede page-sub">Who can use the facilities app, what they can do, and which floors they see.</p>${figures}${people}${roles}`;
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
    { name: 'mobile', label: 'Mobile, for text alerts (only used for alerts, never shown to students)', type: 'tel', value: p ? p.mobile || '' : '' },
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
      <a class="more__item" href="#/account">Your account</a>
      <button type="button" class="more__item" data-act="change-password">Change your password</button>
      <button type="button" class="more__item" data-act="theme">${esc(THEME_WORDS[s.me.theme || 'system'])}</button>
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

// Photos taken in the browser are made small first (1280px, JPEG), read as data: (the page's
// Content-Security-Policy allows no blob: images)
function shrinkPhoto(file) {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onerror = () => resolve(null);
    r.onload = () => {
      const img = new Image();
      img.onerror = () => resolve(null);
      img.onload = () => {
        const k = Math.min(1, 1280 / Math.max(img.naturalWidth, img.naturalHeight));
        const c = document.createElement('canvas');
        c.width = Math.round(img.naturalWidth * k);
        c.height = Math.round(img.naturalHeight * k);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        let q = 0.8, out = c.toDataURL('image/jpeg', q);
        while (out.length > 700000 && q > 0.4) { q -= 0.15; out = c.toDataURL('image/jpeg', q); }
        resolve(out);
      };
      img.src = r.result;
    };
    r.readAsDataURL(file);
  });
}
// A hidden file box, chosen from a button: the photos come back made small
function pickPhotos(max = 5) {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.multiple = true;
    input.hidden = true;
    input.id = 'photo-picker';
    input.addEventListener('change', async () => {
      const files = [...input.files].slice(0, max);
      input.remove();
      resolve((await Promise.all(files.map(shrinkPhoto))).filter(Boolean));
    });
    document.body.appendChild(input);
    input.click();
  });
}

async function jobsClick(act, el) {
  const id = route().page === 'job' ? route().id : s.jsel;
  const j = s.j && s.j.jobs.find((x) => x.id === id);
  if (act === 'job-photos' && j) {
    const photos = await pickPhotos();
    if (!photos.length) return true;
    const r = await api('POST', `/api/jobs/${encodeURIComponent(j.id)}/photos`, { photos });
    if (!r.ok) { toast(r.error || "The photos couldn't be added."); return true; }
    s.j = r;
    toast(`${photos.length} photo${photos.length === 1 ? '' : 's'} added to ${j.id}.`);
    render();
    return true;
  }
  if (act === 'job-inspect' && j) {
    const r = await api('POST', '/api/inspections', { job: j.id });
    if (!r.ok) { toast(r.error || "The inspection couldn't be opened."); return true; }
    s.ins = r.inspection;
    location.hash = `#/inspection/${encodeURIComponent(r.inspection.id)}`;
    return true;
  }
  if (act === 'jobs-filter') { s.jfilter = el.dataset.f; if (route().page === 'job') location.hash = '#/jobs'; else render(); return true; }
  if (act === 'jobs-view') { s.jview = el.dataset.v; if (route().page === 'job') location.hash = '#/jobs'; else render(); return true; }
  if (act === 'job-pick') {
    s.jsel = el.dataset.id;
    if (route().page === 'job') location.hash = `#/job/${encodeURIComponent(el.dataset.id)}`; else render();
    if (matchMedia('(max-width: 1000px)').matches) setTimeout(() => { const d = document.querySelector('.job-detail'); if (d) d.scrollIntoView({ block: 'start' }); }, 80);
    return true;
  }
  if (act === 'job-new') { await jobDialog(null, { where: el.dataset.where }); return true; }
  if (act === 'job-from-alert') {
    const a = s.b.alerts.find((x) => x.key === el.dataset.key);
    if (a) await jobDialog(null, { where: `flat:${a.flat}`, title: `${a.text}`, detail: a.do, source: 'alert', priority: a.level === 'red' ? 'P1' : 'P2', alert_key: a.key });
    return true;
  }
  if (act === 'change-password') { changePassword(); return true; }
  if (act === 'theme') { nextTheme(); return true; }
  if (act === 'me-save') {
    const name = $('me-name-in').value.trim();
    if (!name) { toast('Give your name.'); return true; }
    saveMe({ name, mobile: $('me-mobile').value.trim(), phone: $('me-phone').value.trim() }, 'Your details are saved.');
    return true;
  }
  if (act === 'me-choose') { saveMe({ [el.dataset.k]: el.dataset.v }); return true; }
  if (act === 'me-texts') { saveMe({ texts: s.me.texts === false }, s.me.texts === false ? 'Urgent alerts will be texted to you.' : "You won't be texted alerts."); return true; }
  if (act === 'me-picture') {
    squarePicture().then(async (data) => {
      if (!data) return;
      const r = await api('PUT', '/api/me/picture', { data });
      if (!r.ok) { toast(r.error || "That photo couldn't be used."); return; }
      s.me = r.me; applyMe(s.me); toast('Your picture is changed.'); render();
    });
    return true;
  }
  if (act === 'me-picture-off') {
    api('PUT', '/api/me/picture', { data: '' }).then((r) => { if (r.ok) { s.me = r.me; applyMe(s.me); toast('Your picture is taken away.'); render(); } else toast(r.error); });
    return true;
  }
  if (act === 'me-others-out') {
    api('POST', '/api/me/sign-out-others', {}).then((r) => toast(r.ok ? (r.signed_out ? `Signed out of ${r.signed_out} other device${r.signed_out === 1 ? '' : 's'}.` : 'You weren\'t signed in anywhere else.') : r.error));
    return true;
  }
  if (act === 'me-email') {
    ask({ title: 'Change your sign-in email', ok: 'Change it',
      fields: [{ html: '<p class="note">You sign in with it from now on. Your password confirms it’s you.</p>' },
        { name: 'email', label: 'Your new email', type: 'email', auto: 'email' },
        { name: 'password', label: 'Your password', type: 'password', auto: 'current-password' }],
      check: (x) => (!/^\S+@\S+\.\S+$/.test(x.email.trim()) ? "That email address doesn't look right." : !x.password ? 'Type your password.' : '') })
      .then(async (v) => {
        if (!v) return;
        const r = await api('PUT', '/api/me/email', { email: v.email.trim(), password: v.password });
        if (!r.ok) { toast(r.error); return; }
        s.me = r.me; applyMe(s.me); toast(`You sign in as ${r.me.email} now.`); render();
      });
    return true;
  }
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
  if (act.startsWith('ins-') && await inspectionClick(act, el)) return;
  if (act.startsWith('mt-') && await maintenanceClick(act, el)) return;
  if (act.startsWith('t-') && await tenanciesClick(act, el)) return;
  if (act.startsWith('msg-') && await messagesClick(act, el)) return;
  if (act.startsWith('cm-') && await commissionClick(act, el)) return;
  if (act.startsWith('bk-') && await controlClick(act, el)) return;
  if (act.startsWith('pol-') && act !== 'pol-toggle' && await policiesClick(act, el)) return;
  if (act === 'al-pick') { s.alertSel = el.dataset.key; render();
    if (matchMedia('(max-width: 1000px)').matches) { const d = document.querySelector('.alert-detail'); if (d) d.scrollIntoView({ block: 'start' }); }
    return; }
  if (act === 'al-level') { s.alertLevel = el.dataset.level; render(); return; }
  if (act === 'al-floor') { s.alertFloor = el.dataset.floor; render(); return; }
  if (act === 'dev-pick') { s.devPick = { ...(s.devPick || {}), [route().id]: el.dataset.mac }; render();
    // On a phone the detail is below the list: take them to it
    if (matchMedia('(max-width: 1000px)').matches) { const d = document.querySelector('.card--detail'); if (d) d.scrollIntoView({ block: 'start' }); }
    return; }
  if (act === 'dev-tab') { s.devTab = el.dataset.f; render(); return; }
  if (act === 'hist-kind') { s.histKind = el.dataset.k; render(); return; }
  if (act === 'hist-who') { s.histWho = el.dataset.w; render(); return; }
  if (act === 'hist-days') { s.histDays = Number(el.dataset.d); render(); return; }
  if (act === 'plan-floor') { s.plan_floor = el.dataset.floor; render(); return; }
  if (act === 'live-by') { s.live_by = el.dataset.by; render(); return; }
  if (act === 'b3d-level') { s.b3dLevel = el.dataset.level; s.b3dSel = ''; render(); return; }
  if (act === 'b3d-zoom') { if (s.b3dView) s.b3dView.zoom(Number(el.dataset.f)); return; }
  if (act === 'b3d-home') { if (s.b3dView) s.b3dView.home(); return; }
  if (act === 'dev-filter') { s.devf = el.dataset.f; render(); return; }
  if (act === 'dev-floor') { s.devFloor = el.dataset.floor; render(); return; }
  if (act === 'devp-pick') { s.devSel = el.dataset.key; render();
    if (matchMedia('(max-width: 1000px)').matches) { const d = document.querySelector('.dev-detail'); if (d) d.scrollIntoView({ block: 'start' }); }
    return; }
  if (act === 'sup-send') { await supportSend(); return; }
  if (act === 'sup-retry') { await supportSend(el.dataset.id); return; }
  if (act === 'log-clear') { s.logf = {}; s.logLoaded = false; render(); return; }
  if (act === 'log-who' || act === 'log-days' || act === 'log-floor') {
    const k = { 'log-who': 'who', 'log-days': 'days', 'log-floor': 'floor' }[act];
    s.logf = { ...(s.logf || {}), [k]: el.dataset[k] }; s.logLoaded = false; render(); return;
  }
  if (await alertsClick(act, el)) return;
  if (act === 'floor-mm') {
    const f = s.b.floors.find((x) => x.id === el.dataset.floor);
    const end = floorInMaintenance(f);
    let body = { action: end ? 'end' : 'start' };
    if (!end) {
      const v = await maintenanceDialog(`Floor ${f.id}: maintenance mode`);
      if (!v) return;
      body = { ...body, ...mmBody(v) };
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
    const r = await command(fid, 'maintenance.start', mmBody(v));
    if (r.ok && !r.toasted) toast(act === 'mm-start' ? `Flat ${fid} is in ${v.kind === 'permanent' ? 'permanent ' : ''}maintenance mode.` : 'Extended.');
    return;
  }
  if (act === 'heater-power') {
    const on = el.dataset.on === '1';
    let reason = '';
    if (!on && !st.maintenance) {
      const v = await ask({ title: `Turn ${el.dataset.name} off?`, ok: 'Turn it off', fields: [{ html: '<p class="note">It stays off until you turn it back on: the building, a schedule and the tenant won\'t turn it on. Frost protection still can.</p>' }, reasonField], check: needReason });
      if (!v) return;
      reason = v.reason;
    }
    await command(fid, 'heater.power', { heater: el.dataset.heater, name: el.dataset.name, on, reason }, `${fid}:heat`);
    return;
  }
  if (act === 'heater-set' || act === 'towel-set') {
    const heater = act === 'heater-set';
    const lo = heater ? 5 : Number(el.dataset.lo || 30), hi = heater ? 35 : Number(el.dataset.hi || 70);
    const v = await ask({ title: heater ? `${el.dataset.name}: set by hand` : `Flat ${fid}'s towel rail: set by hand`, ok: 'Set it',
      fields: [{ html: `<p class="note">The flat is in maintenance mode, so this goes straight to the ${heater ? 'heater' : 'towel rail'}, and nothing changes it back until maintenance mode ends.</p>` },
        { name: 'target', label: `Temperature (°, ${lo} to ${hi})`, type: 'number', step: '0.5', min: String(lo), max: String(hi), value: el.dataset.set || (heater ? 20 : 50) }],
      check: (x) => (Number(x.target) >= lo && Number(x.target) <= hi ? '' : `Choose between ${lo}° and ${hi}°.`) });
    if (!v) return;
    const r = await command(fid, heater ? 'heater.set' : 'towel_rail.set', heater ? { heater: el.dataset.heater, name: el.dataset.name, target: Number(v.target) } : { target: Number(v.target) }, `${fid}:${heater ? 'heat' : 'towel'}`);
    if (r.ok && !r.toasted) toast(`Set to ${Number(v.target)}°.`);
    return;
  }
  if (act === 'mm-end') {
    const r = await command(fid, 'maintenance.end', {});
    if (r.ok && !r.toasted) toast(`Flat ${fid} is out of maintenance mode. The building puts its own settings back.`);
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
      if (r.ok && !r.toasted) toast(`Flat ${fid}'s screen has stopped.`);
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
  if (act === 'clear-history') {
    const jobs = $('clear-jobs').checked, alerts = $('clear-alerts').checked;
    if (!jobs && !alerts) { toast('Choose what to clear.'); return; }
    const v = await ask({ title: 'Clear for good?', fields: [{ html: `<p class="note">${jobs ? 'Every job, open or closed, and its photos' : ''}${jobs && alerts ? ', and ' : ''}${alerts ? "the alerts' history, snoozes and mutes" : ''} will be gone. This can't be undone.</p>` },
      { name: 'confirm', label: `Type the building's name (${s.b.building.name}) to confirm` }], ok: 'Clear them', danger: true,
      check: (x) => (x.confirm.trim().toLowerCase() === s.b.building.name.trim().toLowerCase() ? '' : "That isn't the building's name.") });
    if (!v) return;
    const r = await api('POST', '/api/clear-history', { jobs, alerts, confirm: v.confirm });
    if (!r.ok) { toast(r.error || "That didn't work."); return; }
    toast(`Cleared: ${r.jobs} job${r.jobs === 1 ? '' : 's'} and ${r.alerts} alert record${r.alerts === 1 ? '' : 's'}.`);
    await load();
    return;
  }
  if (act === 'save-texts') {
    const people = {};
    for (const row of document.querySelectorAll('tr[data-text]')) {
      const f = (n) => row.querySelector(`[data-f="${n}"]`);
      people[row.dataset.text] = { water: f('water').checked, urgent: f('urgent').checked, look: f('look').checked, order: parseInt(f('order').value || '0', 10) };
    }
    const r = await api('PUT', '/api/texts', { on: $('texts-on').checked, step: parseInt($('texts-step').value || '10', 10), look_from: parseInt($('texts-from').value, 10), look_to: parseInt($('texts-to').value, 10), people });
    if (r.ok) { s.texts = r; toast('Text alerts saved.'); render(); } else toast(r.error);
    return;
  }
  if (act === 'test-text') {
    const r = await api('POST', '/api/texts/test', { email: el.dataset.email });
    toast(r.ok ? 'Test text sent. Check it arrived.' : r.error);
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
    // The button says so the moment it's tapped (the owner, 23 December 2026: the light switched at once
    // but the button waited for the live update); put back if the floor refuses
    const l = st.lights[Number(el.dataset.circuit)];
    const was = l.on;
    l.on = !was;
    render();
    const r = await command(fid, 'lights.set', { circuit: l.circuit, on: !was }, `${fid}:light:${l.circuit}`);
    if (!r.ok) { l.on = was; render(); }
  } else if (act === 'lights-off') {
    const was = st.lights.map((l) => l.on);
    for (const l of st.lights) if (l.on !== null) l.on = false;
    render();
    const r = await command(fid, 'lights.all', { on: false }, `${fid}:lights`);
    if (!r.ok) { st.lights.forEach((l, i) => { l.on = was[i]; }); render(); }
  } else if (act === 'water-off') {
    const v = await ask({ title: `Turn off flat ${fid}'s water?`, fields: [reasonField], ok: 'Turn it off', danger: true, check: needReason });
    if (v) await command(fid, 'water.close', { reason: v.reason }, `${fid}:water`);
  } else if (act === 'water-on') {
    if (st.water && st.water.leak) { toast('The sensor under the shower is still wet. Dry it first.'); return; }
    const v = await ask({ title: `Turn flat ${fid}'s water back on?`, fields: [{ html: '<p class="note">Check the shower tray is dry and nothing is leaking first.</p>' }, reasonField], ok: 'Turn it back on', check: needReason });
    if (v) {
      const r = await command(fid, 'water.reopen', { reason: v.reason }, `${fid}:water`);
      if (r.ok && !r.toasted) toast(`Flat ${fid}'s water is turning back on.`);
    }
  } else if (act === 'leak-clear') {
    if (st.water && st.water.leak) { toast('The sensor under the shower is still wet. Dry it first.'); return; }
    const v = await ask({ title: `Clear flat ${fid}'s leak alert?`, fields: [{ html: '<p class="note">This flat has no water valve. Check the shower tray is dry and nothing is leaking first.</p>' }, reasonField], ok: 'Clear it', check: needReason });
    if (v) {
      const r = await command(fid, 'water.reopen', { reason: v.reason }, `${fid}:water`);
      if (r.ok && !r.toasted) toast(`Flat ${fid}'s leak alert is cleared.`);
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
    const b = st.ventilation.bypass;
    if (b && (b.set === 'open' || b.set === 'closed')) await command(fid, 'ventilation.bypass', { open: null, reason: 'Given back from the facilities app' }, `${fid}:air`);
  } else if (act === 'air-boost') {
    if (st.ventilation.boost_until) await command(fid, 'ventilation.cancel_boost', {}, `${fid}:air`);
    else {
      const r = await command(fid, 'ventilation.boost', {}, `${fid}:air`);
      if (r.ok && !r.toasted) toast(`Boosting flat ${fid}'s fresh air for ${st.ventilation.boost_minutes || 30} minutes.`);
    }
  } else if (act === 'air-purge') {
    // A rapid air change (heat, odours, fumes): the relay is pulsed, the MVHR runs it for its own time
    if (st.ventilation.purge_until) { toast(`Flat ${fid}'s MVHR is already purging. It stops by itself.`); return; }
    const r = await command(fid, 'ventilation.purge', {}, `${fid}:air`);
    if (r.ok && !r.toasted) toast(`Flat ${fid}'s MVHR is purging. It stops by itself.`);
  } else if (act === 'air-bypass-toggle') {
    const open = !(st.ventilation.bypass || {}).open;
    const r = await command(fid, 'ventilation.bypass', { open, reason: 'Set from the facilities app' }, `${fid}:air`);
    if (r.ok && !r.toasted) toast(`Flat ${fid}'s summer bypass is ${open ? 'open' : 'closed'}.`);
  } else if (act === 'away-start') {
    const v = await ask({ title: `Going away for flat ${fid}`, ok: 'Start going away', fields: [
      { html: '<p class="note">The building keeps the heating low and the towel rail and lights off, and warms the flat the day before they\'re back. The tenant can end it from their screen.</p>' },
      { name: 'back', label: 'Back on', type: 'date', value: '' }],
      check: (x) => (!x.back ? 'Give the day they\'re back.' : x.back <= todayISO() ? 'Give a day after today.' : '') });
    if (!v) return;
    const r = await command(fid, 'away.start', { back: v.back, reason: 'Started from the facilities app' }, `${fid}:away`);
    if (r.ok && !r.toasted) toast(`Flat ${fid} is away until ${dateText(v.back)}.`);
  } else if (act === 'away-end') {
    const r = await command(fid, 'away.end', { reason: 'Ended from the facilities app' }, `${fid}:away`);
    if (r.ok && !r.toasted) toast(`Going away ended for flat ${fid}: its usual settings are back.`);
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
      { name: 'flat', label: 'Flat', options: flats.map((f) => ({ value: f, label: `Flat ${f}` })), value: t ? t.flat : (el.dataset.flat || flats[0]) },
      { name: 'ref', label: "Reference (Incresco's, not the tenant's name)", value: t ? t.ref : '' },
      { name: 'start', label: 'From', type: 'date', value: t ? t.start : todayISO() },
      { name: 'end', label: 'To', type: 'date', value: t ? t.end : '' },
      { name: 'email', label: 'Tenant\'s email, for the phone app (optional)', type: 'email', value: t ? t.email : '' },
      { name: 'first_name', label: 'Tenant\'s first name (their screen welcomes them by it)', value: t ? (t.first_name || '') : '' },
    ];
    if (t) fields.push({ html: '<button type="button" class="link" id="tenancy-remove">Remove this tenancy</button>' });
    const p = ask({ title: t ? `Tenancy ${t.ref}` : 'Add a tenancy', fields, check: (x) => (!x.ref.trim() ? 'Give the reference.' : !x.start || !x.end ? 'Give both dates.' : !x.first_name.trim() && (!t || t.first_name || x.end >= todayISO()) ? "Give the tenant's first name: their screen welcomes them by it." : '') });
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

// Light, dark or as the computer is, chosen by each person and kept with them (the owner, 22 December
// 2026). The stylesheets' own light and dark rules are switched on or off from here: the CSP allows no
// inline styles, but a script may change the rules' media
const THEME_WORDS = { system: 'Theme: as this computer', light: 'Theme: light', dark: 'Theme: dark' };
const THEME_NEXT = { system: 'light', light: 'dark', dark: 'system' };
function applyTheme(mode = 'system') {
  const root = document.documentElement;
  if (mode === 'system') delete root.dataset.theme; else root.dataset.theme = mode;
  root.style.colorScheme = mode === 'system' ? '' : mode;
  const walk = (rules) => {
    for (const r of rules) {
      if (r.media && r.cssRules) {
        if (!r.__media) r.__media = r.media.mediaText;
        const m = r.__media;
        const dark = /prefers-color-scheme:\s*dark/.test(m), light = /prefers-color-scheme:\s*light/.test(m);
        if (!dark && !light) { walk(r.cssRules); continue; }
        // Only a rule about nothing but the colour scheme is forced; one with a width too keeps it
        const rest = m.replace(/\(prefers-color-scheme:\s*(dark|light)\)/, '').replace(/^\s*and\s*|\s*and\s*$/g, '').trim();
        const on = mode === 'system' ? null : (dark ? mode === 'dark' : mode === 'light');
        r.media.mediaText = on === null ? m : on ? (rest || 'all') : 'not all';
        walk(r.cssRules);
      }
    }
  };
  for (const sheet of document.styleSheets) { try { walk(sheet.cssRules); } catch { /* another origin's sheet */ } }
  const btn = $('theme-btn');
  if (btn) { $('theme-words').textContent = THEME_WORDS[mode] || THEME_WORDS.system; btn.setAttribute('aria-label', `${THEME_WORDS[mode] || THEME_WORDS.system}. Change it`); btn.title = THEME_WORDS[mode] || THEME_WORDS.system; }
}

async function nextTheme() {
  const mode = THEME_NEXT[(s.me && s.me.theme) || 'system'];
  applyTheme(mode);
  if (s.me) s.me.theme = mode;
  const r = await api('PUT', '/api/me', { theme: mode });
  if (!r.ok) toast(r.error || "Your choice couldn't be kept. It'll be as before next time.");
  render();
}

// Your account (docs/ui-kit/your-account-light.html, the owner, 22 December 2026): each person's own
// details and choices, kept with their account so they follow them to any computer or phone
const TEXT_SCALE = { normal: '', larger: '112.5%', largest: '125%' };
function foldNav(folded) {
  document.body.classList.toggle('nav-folded', folded);
  $('nav-fold').setAttribute('aria-pressed', String(folded));
  $('nav-fold').setAttribute('aria-label', folded ? 'Open the menu' : 'Fold the menu');
  $('nav-fold').innerHTML = `<svg class="ico" aria-hidden="true"><use href="#i-${folded ? 'panel-open' : 'panel'}"/></svg>`;
  for (const a of document.querySelectorAll('.nav__item')) a.title = folded ? a.textContent.trim() : '';
}

function applyMe(me) {
  applyTheme(me.theme || 'system');
  foldNav(me.nav === 'folded');
  document.documentElement.style.fontSize = TEXT_SCALE[me.text_size] || '';
  const av = $('me-avatar');
  if (av) {
    av.textContent = me.picture ? '' : initials(me.name);
    av.classList.toggle('avatar--pic', !!me.picture);
    if (me.picture) { const img = new Image(); img.alt = ''; img.src = `/api/pictures/${me.picture_key}?v=${me.picture}`; av.appendChild(img); }
  }
  $('me-name').textContent = me.name;
}

function accountPage() {
  const me = s.me;
  $('title').textContent = 'Your account';
  $('page-actions').innerHTML = `<button type="button" class="btn btn--secondary" data-act="sign-out">${ico('logout')}Sign out</button>`;
  const seg = (name, value, opts) => `<div class="seg3" role="radiogroup" aria-label="${esc(name)}">${opts.map(([v, label]) => `<button type="button" role="radio" aria-checked="${v === value}" class="${v === value ? 'is-on' : ''}" data-act="me-choose" data-k="${esc(name === 'Light or dark' ? 'theme' : 'text_size')}" data-v="${v}">${esc(label)}</button>`).join('')}</div>`;
  const pic = me.picture ? `<img src="/api/pictures/${esc(me.picture_key)}?v=${me.picture}" alt="">` : esc(initials(me.name));
  const ago = (t) => { if (!t) return 'Not yet'; const d = Math.round((Date.now() / 1000 - t) / 86400); return d < 1 ? 'Today' : d === 1 ? 'Yesterday' : `${d} days ago`; };
  const mine = s.j ? s.j.jobs.filter((j) => j.assignee === me.email && !CLOSED.has(j.status)).length : null;
  $('page').innerHTML = `<p class="kit-note acct-lede">Your own details and choices. They go with you to any computer or phone you sign in on.</p>
  <div class="acct">
    <section class="card acct-me" aria-label="You"><div class="card__body">
      <div class="me-pic">${pic}<button type="button" class="me-pic__btn" data-act="me-picture" aria-label="Change your picture">${ico('upload')}</button></div>
      <div class="me-name"><b>${esc(me.name)}</b><span>${esc(me.role_label)}${me.scope.length ? ` · ${esc(scopeText(me.scope))}` : ' · Every floor'}</span></div>
      <div class="kit-row acct-pic-row"><button type="button" class="btn btn--secondary btn--sm" data-act="me-picture">${me.picture ? 'Change picture' : 'Add a picture'}</button>${me.picture ? '<button type="button" class="btn btn--quiet btn--sm" data-act="me-picture-off">Remove</button>' : ''}</div>
      <dl class="facts"><dt>Account since</dt><dd>${me.added ? esc(dateText(new Intl.DateTimeFormat('en-CA', { timeZone: tz() }).format(new Date(me.added * 1000)))) : '–'}</dd>
        <dt>Signed in</dt><dd>This device${me.since ? ` · ${esc(time(new Date(me.since * 1000)))}` : ''}</dd>${mine == null ? '' : `<dt>Your jobs</dt><dd>${mine} open</dd>`}</dl>
      <div class="card__actions"><span class="kit-note">Your role and floors are set by whoever adds staff.</span></div></div></section>
    <div class="acct-stack">
      <section class="card" aria-labelledby="a-details"><div class="card__head">${icoSq('user')}<h3 id="a-details">Your details<small>How you're shown, and how to reach you</small></h3></div>
        <div class="card__body"><label class="field"><span>Name</span><input id="me-name-in" autocomplete="name" value="${esc(me.name)}"></label>
        <label class="field"><span>Email, to sign in</span><div class="kit-row acct-email"><input id="me-email" value="${esc(me.email)}" readonly aria-readonly="true"><button type="button" class="btn btn--secondary btn--sm" data-act="me-email">Change it</button></div></label>
        <div class="acct-two"><label class="field"><span>Mobile, for text alerts</span><input id="me-mobile" type="tel" autocomplete="tel" value="${esc(me.mobile || '')}"></label>
        <label class="field"><span>Phone</span><input id="me-phone" type="tel" value="${esc(me.phone || '')}"></label></div>
        <div class="card__actions kit-row acct-end"><button type="button" class="btn btn--primary" data-act="me-save">Save your details</button></div></div></section>
      <section class="card" aria-labelledby="a-pass"><div class="card__head">${icoSq('lock')}<h3 id="a-pass">Password<small>${me.password_at ? `Changed ${esc(ago(me.password_at).toLowerCase())}` : 'As set when your account was made'}</small></h3></div>
        <div class="card__body"><span class="kit-note">At least 10 characters. Changing it signs you out everywhere else.</span>
        <div class="card__actions kit-row"><button type="button" class="btn btn--secondary" data-act="change-password">Change your password</button><button type="button" class="btn btn--quiet" data-act="me-others-out">Sign out of every other device</button></div></div></section>
    </div>
    <div class="acct-stack">
      <section class="card" aria-labelledby="a-look"><div class="card__head">${icoSq('monitor')}<h3 id="a-look">Appearance<small>Just for you</small></h3></div>
        <div class="card__body"><span class="t-label">Light or dark</span>${seg('Light or dark', me.theme || 'system', [['system', 'As this computer'], ['light', 'Light'], ['dark', 'Dark']])}
        <span class="t-label">Text size</span>${seg('Text size', me.text_size || 'normal', [['normal', 'Normal'], ['larger', 'Larger'], ['largest', 'Largest']])}
        <label class="field"><span>Open the app on</span><select id="me-start" data-act-change="me-start">${[['flats', 'Building'], ['alerts', 'Alerts'], ['jobs', 'Jobs']].map(([v, l]) => `<option value="${v}"${v === (me.start || 'flats') ? ' selected' : ''}>${l}</option>`).join('')}</select></label></div></section>
      <section class="card" aria-labelledby="a-alerts"><div class="card__head">${icoSq('bell')}<h3 id="a-alerts">Alerts for you<small>On top of the building's own rules</small></h3></div>
        <div class="card__body"><div class="sw"><span>Text me urgent alerts<small>${me.mobile ? `To ${esc(me.mobile)}, when the building sends texts` : 'Add your mobile first'}</small></span>
          <button type="button" class="tog${me.texts !== false ? ' is-on' : ''}" role="switch" aria-checked="${me.texts !== false}" aria-label="Text me urgent alerts" data-act="me-texts"></button></div>
          <p class="kit-note">Who gets which alerts is set in Settings › Text alerts; this lets you stop yours.</p></div></section>
    </div>
  </div>`;
}

async function saveMe(change, said) {
  const r = await api('PUT', '/api/me', change);
  if (!r.ok) { toast(r.error || "That didn't work."); return false; }
  s.me = r.me;
  applyMe(s.me);
  if (said) toast(said);
  render();
  return true;
}

// A square picture, made small in the browser (256 pixels)
function squarePicture() {
  return new Promise((resolve) => {
    const input = document.createElement('input');
    input.type = 'file'; input.accept = 'image/*'; input.hidden = true; input.id = 'me-picture-picker';
    input.addEventListener('change', () => {
      const f = input.files[0]; input.remove();
      if (!f) { resolve(null); return; }
      const rd = new FileReader();
      rd.onerror = () => resolve(null);
      rd.onload = () => {
        const img = new Image();
        img.onerror = () => resolve(null);
        img.onload = () => {
          const side = Math.min(img.naturalWidth, img.naturalHeight), c = document.createElement('canvas');
          c.width = c.height = 256;
          c.getContext('2d').drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, 0, 0, 256, 256);
          resolve(c.toDataURL('image/jpeg', 0.85));
        };
        img.src = rd.result;
      };
      rd.readAsDataURL(f);
    });
    document.body.appendChild(input);
    input.click();
  });
}

function signedIn(me) {
  s.me = me;
  applyMe(me);
  $('me-role').textContent = `${me.role_label}${me.scope.length ? ` · ${scopeText(me.scope)}` : ''}`;
  s.staff = null; s.j = null; s.jfilter = ''; s.m = null; s.msgs = null; s.importPreview = null; s.pol = null; s.dev = null; s.sup = null; s.cm = null; s.cmFlat = null; s.power = null; s.logf = {};
  $('signin').hidden = true;
  $('first').hidden = true;
  $('shell').hidden = false;
  if (!location.hash) location.replace(`#/${route().page}`);  // the page each person chose to open on
  connect();
  render();
  if (me.must_change) changePassword(true);
  else if (unseenNews(me).length) whatsNew(true);
  newsDot();
}

// What's new (docs/ui-kit/whats-new.html, the owner, 23 December 2026): once after an update, to each
// person, only when there's something new since they last saw it (kept on their account, not the
// computer); the megaphone at the top keeps the history
const newsFor = (me) => WHATS_NEW.map((e) => ({ ...e, lines: e.lines.filter((l) => l[2] !== 'luxeia' || me.role === 'owner') })).filter((e) => e.lines.length);
function unseenNews(me) {
  const all = newsFor(me);
  if (!me.seen) return all.slice(0, 1);   // someone new, or before What's new: the latest only
  return all.filter((e) => newer(e.version, me.seen));
}
function newsDot() { if (s.me) $('whats-new-dot').hidden = !unseenNews(s.me).length; }
function newsDate(iso) { return new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'long' }).format(new Date(`${iso}T12:00:00`)); }
function whatsNew(auto = false) {
  const me = s.me;
  const fresh = unseenNews(me);
  const list = auto ? fresh : newsFor(me);
  closeWhatsNew();
  const pop = document.createElement('div');
  pop.className = 'wn';
  pop.id = 'whats-new';
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-labelledby', 'wn-title');
  const KIND = { New: 'gold', Better: 'info', Fixed: 'green' };
  const since = me.seen && auto ? 'Since you last looked' : 'The latest changes to the app';
  pop.innerHTML = `<div class="wn__head">${icoSq('megaphone')}<div><h2 id="wn-title">What's new</h2><span>${since}</span></div>
      <button type="button" class="icon-btn" data-act="wn-close" aria-label="Close">${ico('x')}</button></div>
    <div class="wn__body">${list.map((e) => `<section class="wn__rel${fresh.includes(e) ? '' : ' is-old'}"><h3>Version ${esc(e.version)}<span>${esc(newsDate(e.date))}</span></h3>
      <ul>${e.lines.map(([k, words]) => `<li><span class="pill pill--${KIND[k] || 'info'}">${esc(k)}</span><span>${words}</span></li>`).join('')}</ul></section>`).join('')}</div>
    <div class="wn__foot"><span>Version ${esc(PAGE_VERSION || '–')} · build ${esc(PAGE_BUILD.slice(0, 6) || '–')}</span><button type="button" class="btn btn--gold" data-act="wn-done">Got it</button></div>`;
  document.body.appendChild(pop);
  // Just below the megaphone, its right edge near the button's
  const b = $('whats-new-btn').getBoundingClientRect();
  pop.style.top = `${Math.round(b.bottom + 10)}px`;
  pop.style.right = `${Math.max(16, Math.round(innerWidth - b.right - 24))}px`;
  pop.style.maxHeight = `${Math.round(innerHeight - b.bottom - 30)}px`;
  $('whats-new-btn').setAttribute('aria-expanded', 'true');
  pop.querySelector('[data-act="wn-done"]').focus({ preventScroll: true });
}
function closeWhatsNew() {
  const was = $('whats-new');
  if (was) was.remove();
  $('whats-new-btn').setAttribute('aria-expanded', 'false');
}
async function newsSeen() {
  closeWhatsNew();
  const newest = WHATS_NEW[0].version;
  if (!s.me || s.me.seen === newest) return;
  s.me.seen = newest;
  newsDot();
  await api('PUT', '/api/me', { seen: newest });
}
$('whats-new-btn').addEventListener('click', () => { if ($('whats-new')) newsSeen(); else whatsNew(false); });
document.addEventListener('click', (e) => {
  const act = e.target.closest('[data-act="wn-done"], [data-act="wn-close"]');
  if (act) { newsSeen(); return; }
  if ($('whats-new') && !e.target.closest('#whats-new, #whats-new-btn')) newsSeen();
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('whats-new')) newsSeen(); });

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
  const flat = Object.keys(s.b.flats).concat(...s.b.floors.map((f) => f.flats)).find((f) => { const w = q.toLowerCase().replace(/^flat\s*/, ''); return f.toLowerCase() === w || f.replace(/[.-]/g, '') === w; });
  const num = (q.match(/^(?:job[-\s]*)?(\d{1,6})$/i) || [])[1];
  const job = s.j && num ? s.j.jobs.find((j) => Number(j.id.replace(/\D/g, '')) === Number(num)) : null;
  if (flat) location.hash = `#/flat/${encodeURIComponent(flat)}`;
  else if (job && /job/i.test(q)) location.hash = jobLink(job);
  else if (job && !flat) location.hash = jobLink(job);
  else { toast(`No flat or job called “${q}” here.`); return; }
  $('find-q').value = '';
  $('find-q').blur();
});
$('theme-btn').addEventListener('click', () => nextTheme());
$('stale-reload').addEventListener('click', () => location.reload());
// Fold the menu to its icons (kept on this person's account, like light or dark)
$('nav-fold').addEventListener('click', async () => {
  const folded = !document.body.classList.contains('nav-folded');
  foldNav(folded);
  if (s.me) { s.me.nav = folded ? 'folded' : 'open'; await api('PUT', '/api/me', { nav: s.me.nav }); }
});
document.addEventListener('change', (e) => { if (e.target.id === 'me-start') { saveMe({ start: e.target.value }, 'The app opens on that page from now on.'); return; } const el = e.target.closest('[data-act="pol-toggle"]'); if (el) policyToggle(el); const t = e.target.closest('[data-act="cm-tick"]'); if (t) commissionClick('cm-tick', t); });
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

// --- control many flats (docs/control-many.md, the owner's approved mock-up docs/ui-kit/control-many-light.html) ---
const BK_ROWS = [
  ['maintenance', 'Maintenance mode', 'wrench', 'control', [['maintenance_start', 'Start'], ['maintenance_end', 'End']]],
  ['lights', 'Lights', 'bulb', 'control', [['lights_off', 'All off'], ['lights_on', 'All on']]],
  ['heating', 'Heating', 'thermo', 'control', [['heating_set', 'Set to'], ['heating_max', 'At most'], ['heating_back', 'Give it back to tenants']]],
  ['air', 'Fresh air', 'wind', 'control', [['boost', 'Boost'], ['purge', 'Purge'], ['bypass_open', 'Bypass open'], ['bypass_closed', 'Bypass closed'], ['bypass_building', 'Bypass to the building']]],
  ['towel', 'Towel rails', 'thermo', 'control', [['towel_off', 'Off'], ['towel_on', 'On for its usual time']]],
  ['water', 'Water', 'drop', 'water', [['water_off', 'Turn off'], ['water_on', 'Turn back on']]],
];
const BK_ONLY = [['all', 'Every flat'], ['occupied', 'Let'], ['empty', 'Empty'], ['maintenance', 'In maintenance']];
function bkState() {
  if (!s.bkf) s.bkf = { kind: 'building', block: '', floors: [], flats: '', only: 'all', rows: {}, hours: (s.b.maintenance_mode || {}).hours || 4, permanent: false, temp: 20, reason: '' };
  return s.bkf;
}
function bkFlats() {
  const f = bkState();
  const all = s.b.floors.flatMap((x) => x.flats);
  let flats = f.kind === 'building' ? all
    : f.kind === 'block' ? (((s.bk && s.bk.blocks) || []).find((b) => b.id === f.block) || { flats: [] }).flats.filter((x) => all.includes(x))
      : f.kind === 'floors' ? s.b.floors.filter((x) => f.floors.includes(x.id)).flatMap((x) => x.flats)
        : f.flats.split(/[\s,;]+/).map((x) => x.trim()).filter((x) => all.includes(x));
  const st = (x) => s.b.flats[x] || {};
  if (f.only === 'occupied') flats = flats.filter((x) => s.b.occupancy[x]);
  else if (f.only === 'empty') flats = flats.filter((x) => !s.b.occupancy[x]);
  else if (f.only === 'maintenance') flats = flats.filter((x) => st(x).maintenance);
  return [...new Set(flats)];
}
function bkScopeWords() {
  const f = bkState();
  const base = f.kind === 'building' ? 'Whole building' : f.kind === 'block' ? ((((s.bk && s.bk.blocks) || []).find((b) => b.id === f.block) || {}).name || 'A block')
    : f.kind === 'floors' ? `Floor${f.floors.length === 1 ? '' : 's'} ${f.floors.join(', ')}` : 'Chosen flats';
  return base + (f.only === 'all' ? '' : `, ${BK_ONLY.find(([k]) => k === f.only)[1].toLowerCase()} flats`);
}
function bkActions() {
  const f = bkState();
  return Object.values(f.rows).filter(Boolean).map((k) => ({ do: k, ...(k === 'maintenance_start' ? (f.permanent ? { permanent: true } : { hours: Number(f.hours) }) : {}),
    ...(k === 'heating_set' || k === 'heating_max' ? { target: Number(f.temp) } : {}) }));
}
function bkWhat(a) {
  if (a.do === 'maintenance_start') return a.permanent ? 'Permanent maintenance mode' : `Maintenance mode for ${a.hours} hours`;
  if (a.do === 'heating_set') return `Heating set to ${a.target}°`;
  if (a.do === 'heating_max') return `Heating at most ${a.target}°`;
  const row = BK_ROWS.find((r) => r[4].some(([k]) => k === a.do));
  return `${row[1]}: ${row[4].find(([k]) => k === a.do)[1].toLowerCase()}`;
}
function controlPage() {
  $('title').textContent = 'Control many flats';
  if (!s.bk && !s.bkLoading) {
    s.bkLoading = true;
    api('GET', '/api/bulk').then((r) => { s.bkLoading = false; s.bk = r.ok ? r : { blocks: [], floors: [], history: [] }; if (route().page === 'control') render(); });
  }
  if (!s.bk) { $('page').innerHTML = '<p class="lede">Loading…</p>'; return; }
  const f = bkState();
  const total = s.b.floors.reduce((n, x) => n + x.flats.length, 0);
  const opt = (kind, title, sub, extra = '') => `<button type="button" class="bk-opt${f.kind === kind && (kind !== 'block' || f.block === extra) ? ' is-on' : ''}" data-act="bk-kind" data-kind="${kind}" data-block="${esc(extra)}" aria-pressed="${f.kind === kind && (kind !== 'block' || f.block === extra)}"><i></i><span><b>${esc(title)}</b><small>${esc(sub)}</small></span></button>`;
  const blocks = s.bk.blocks || [];
  const flats = bkFlats();
  const inMm = flats.filter((x) => (s.b.flats[x] || {}).maintenance).length;
  const away = flats.filter((x) => (s.b.flats[x] || {}).away).length;
  const which = `<section class="card" aria-labelledby="bk-which"><div class="card__head">${icoSq('building')}<h3 id="bk-which">Which flats<small>${total} in the building</small></h3></div>
    <div class="card__body"><div class="bk-scope">
      ${opt('building', 'Whole building', `${blocks.length > 1 ? blocks.map((b) => b.name).join(' and ') + ' · ' : ''}${total} flats`)}
      ${blocks.map((b) => opt('block', b.name, `${b.flats.length} flats`, b.id)).join('')}
      ${opt('floors', 'Floors', f.kind === 'floors' && f.floors.length ? `Floor${f.floors.length === 1 ? '' : 's'} ${f.floors.join(', ')}` : 'Choose one or more')}
      ${f.kind === 'floors' ? `<div class="chips bk-floors" role="group" aria-label="Floors">${s.b.floors.map((x) => `<button type="button" class="chip${f.floors.includes(x.id) ? ' is-on' : ''}" data-act="bk-floor" data-floor="${esc(x.id)}" aria-pressed="${f.floors.includes(x.id)}">Floor ${esc(x.id)}</button>`).join('')}</div>` : ''}
      ${opt('flats', 'Flats I choose', 'Type their numbers')}
      ${f.kind === 'flats' ? `<label class="field"><span>Flat numbers</span><input id="bk-flats" value="${esc(f.flats)}" placeholder="For example 1.01, 1.02, 3.04" autocomplete="off"></label>` : ''}
    </div>
    <div><span class="t-label">Only these</span><div class="chips bk-only" role="group" aria-label="Only these">${BK_ONLY.map(([k, l]) => `<button type="button" class="chip${f.only === k ? ' is-on' : ''}" data-act="bk-only" data-only="${k}" aria-pressed="${f.only === k}">${l}</button>`).join('')}</div></div>
    <div class="card__actions"><span class="kit-note"><b>${flats.length} flat${flats.length === 1 ? '' : 's'}.</b>${inMm ? ` ${inMm} in maintenance mode.` : ''}${away ? ` ${away} away.` : ''}${blocks.length ? '' : ' Blocks show once the building has a 3D model.'}</span></div></div></section>`;
  const rows = BK_ROWS.filter((r) => can(r[3])).map(([id, label, icon, , choices]) => {
    const on = f.rows[id];
    const extra = id === 'maintenance' && on === 'maintenance_start'
      ? (f.permanent ? '' : `<label class="bk-num"><input id="bk-hours" type="number" min="0.25" step="0.25" value="${esc(f.hours)}" aria-label="Hours"><small>hours</small></label>`)
        + (s.me.role === 'owner' ? `<button type="button" class="chip${f.permanent ? ' is-on' : ''}" data-act="bk-permanent" aria-pressed="${f.permanent}">Permanent (Luxeia only)</button>` : '')
      : id === 'heating' && (on === 'heating_set' || on === 'heating_max') ? `<label class="bk-num"><input id="bk-temp" type="number" min="5" max="30" step="0.5" value="${esc(f.temp)}" aria-label="Temperature"><small>°</small></label>` : '';
    return `<div class="bk-row${on ? ' is-on' : ''}"><b>${ico(icon)}${esc(label)}</b><div class="kit-row">${choices.map(([k, l]) => `<button type="button" class="chip${on === k ? ' is-on' : ''}" data-act="bk-do" data-row="${id}" data-do="${k}" aria-pressed="${on === k}">${esc(l)}</button>`).join('')}${extra}</div></div>`;
  }).join('');
  const what = `<section class="card" aria-labelledby="bk-what"><div class="card__head">${icoSq('sliders')}<h3 id="bk-what">What to change<small>Choose one or more</small></h3></div><div class="card__body"><div class="bk-rows">${rows}</div></div></section>`;
  const acts = bkActions();
  const floorsUp = s.b.floors.filter((x) => x.online).length;
  const mmNote = acts.some((a) => a.do === 'maintenance_start') ? 'Everything in these flats is set by hand until it ends: their screens and the controls here work the devices directly, and heaters\' own buttons are unlocked. The leak shut-off still works.'
    : acts.some((a) => a.do === 'water_off') ? 'Their water is turned off at each flat\'s valve until someone turns it back on.' : '';
  const ready = flats.length && acts.length;
  const send = `<section class="card" aria-labelledby="bk-check"><div class="card__head">${icoSq('check')}<h3 id="bk-check">Before it's sent<small>Check, then send</small></h3></div>
    <div class="card__body"><dl class="facts"><dt>Flats</dt><dd>${esc(bkScopeWords())} · ${flats.length}</dd><dt>Change</dt><dd>${acts.length ? acts.map((a) => esc(bkWhat(a))).join('<br>') : 'Nothing chosen yet'}</dd>
      ${acts.some((a) => a.do === 'maintenance_start') ? `<dt>Already in maintenance</dt><dd>${inMm} · kept as they are</dd>` : ''}<dt>Floors answering</dt><dd>${floorsUp} of ${s.b.floors.length}</dd></dl>
      ${mmNote ? `<p class="kit-note">${esc(mmNote)}</p>` : ''}
      <label class="field"><span>Why (for the log)</span><input id="bk-reason" value="${esc(f.reason)}" autocomplete="off"></label>
      <div class="card__actions"><button type="button" class="btn btn--primary btn--lg bk-send${s.bkSending ? ' btn--busy' : ''}" data-act="bk-send"${ready ? '' : ' disabled'}>${ready ? `Send to ${flats.length} flat${flats.length === 1 ? '' : 's'}` : 'Choose flats and a change'}</button></div></div></section>`;
  const job = s.bk.history[0];
  const fl = job ? Object.entries(job.floors || {}) : [];
  const sending = `<section class="card" aria-labelledby="bk-prog"><div class="card__head">${icoSq('refresh')}<h3 id="bk-prog">${job && job.running ? 'Sending' : 'Last sent'}<small>Floor by floor, each flat ticked off as its floor confirms</small></h3>${job ? `<span class="pill pill--${job.running ? 'info' : job.failed.length || (job.missed || []).length ? 'look' : 'ok'}">${job.done} of ${job.total}</span>` : ''}</div>
    <div class="card__body">${job ? `<p class="kit-note"><b>${esc(job.what)}</b> · ${esc(job.scope)}</p><div class="meter"><i data-pct="${job.total ? Math.round(job.done / job.total * 100) : 0}"></i></div>
      <dl class="facts">${fl.map(([id, x]) => `<dt>Floor ${esc(id)}</dt><dd>${x.state === 'waiting' ? 'Waiting' : x.state === 'sending' ? 'Sending' : `${x.done} of ${x.total}${x.state === 'done' ? ' · done' : ' · not all reached'}`}</dd>`).join('')}</dl>
      ${job.skipped && job.skipped.length ? `<p class="kit-note">Kept as they were: flat${job.skipped.length === 1 ? '' : 's'} ${esc(job.skipped.join(', '))}.</p>` : ''}
      ${job.failed.length ? `<p class="kit-note bk-failed">Not reached, to send again: ${esc(job.failed.join('; '))}</p>` : ''}
      ${(job.missed || []).length ? `<p class="kit-note bk-failed">Devices not answering, so not changed (${job.missed.length} flat${job.missed.length === 1 ? '' : 's'}): ${esc(job.missed.join('; '))}</p>` : ''}` : '<p class="kit-note">Nothing sent yet.</p>'}
      <div class="card__actions"><span class="kit-note">A floor that doesn't answer is listed with its flats, to send again; nothing is guessed.</span></div></div></section>`;
  const hist = `<section class="card card--scroll" aria-labelledby="bk-hist"><div class="card__head">${icoSq('history')}<h3 id="bk-hist">Sent before<small>The last 20</small></h3></div>
    <div class="card__scroll"><div class="activity">${s.bk.history.length ? s.bk.history.map((h) => `<div class="act"><time>${esc(when(h.at))}</time><div><b>${esc(h.what)} · ${esc(h.scope)}</b><span>${h.done} of ${h.total} flats · ${esc(h.by)}${h.reason ? ` · “${esc(h.reason)}”` : ''}</span></div></div>`).join('') : '<p class="kit-note bk-none">Nothing sent yet.</p>'}</div></div></section>`;
  $('page').innerHTML = `<p class="lede page-sub">Change many flats at once: the whole building, a block, floors or the flats you choose. Every change is logged with your reason.</p>
    <div class="bk-grid">${which}${what}${send}</div><div class="bk-under">${sending}${hist}</div>`;
  const keep = (id, key) => { const el = $(id); if (el) el.oninput = (e) => { f[key] = e.target.value; if (key !== 'reason') soonBk(); }; };
  keep('bk-flats', 'flats'); keep('bk-hours', 'hours'); keep('bk-temp', 'temp'); keep('bk-reason', 'reason');
}
// Typing a flat number or a temperature redraws the summary once typing stops, keeping the box being typed in
function soonBk() { clearTimeout(s.bkTimer); s.bkTimer = setTimeout(() => { const id = document.activeElement && document.activeElement.id; const pos = document.activeElement && document.activeElement.selectionStart; render(); const el = id && $(id); if (el) { el.focus(); try { el.setSelectionRange(pos, pos); } catch { /* a number box */ } } }, 400); }
async function controlClick(act, el) {
  const f = bkState();
  if (act === 'bk-kind') { f.kind = el.dataset.kind; f.block = el.dataset.block || ''; render(); return true; }
  if (act === 'bk-floor') { const id = el.dataset.floor; f.floors = f.floors.includes(id) ? f.floors.filter((x) => x !== id) : [...f.floors, id]; render(); return true; }
  if (act === 'bk-only') { f.only = el.dataset.only; render(); return true; }
  if (act === 'bk-do') { const r = el.dataset.row; f.rows[r] = f.rows[r] === el.dataset.do ? '' : el.dataset.do; if (r === 'maintenance' && f.rows[r] !== 'maintenance_start') f.permanent = false; render(); return true; }
  if (act === 'bk-permanent') { f.permanent = !f.permanent; render(); return true; }
  if (act === 'bk-send') {
    const flats = bkFlats(); const acts = bkActions();
    if (!flats.length || !acts.length) return true;
    if (!f.reason.trim()) { toast('Say why, for the log.'); const r = $('bk-reason'); if (r) r.focus(); return true; }
    if (acts.some((a) => a.do === 'water_off')) {
      const ok = await ask({ title: `Turn off the water in ${flats.length} flats?`, fields: [{ html: '<p class="note">Each flat\'s valve closes, and stays closed until someone turns it back on.</p>' }], ok: 'Turn it off', danger: true });
      if (!ok) return true;
    }
    const scope = { kind: f.kind, block: f.block, floors: f.floors, flats: f.kind === 'flats' ? flats : [], only: f.only };
    s.bkSending = true; render();
    const r = await api('POST', '/api/bulk', { scope, scope_words: bkScopeWords(), actions: acts, reason: f.reason.trim() });
    s.bkSending = false;
    if (!r.ok) { toast(r.error || "That couldn't be sent."); render(); return true; }
    s.bk.history.unshift(r.job);
    f.rows = {}; f.reason = ''; f.permanent = false;
    toast(`Sending to ${r.job.total} flats.`);
    render();
    return true;
  }
  return false;
}

// --- a flat's air and sound, and its water cylinder (the owner's approved mock-up, 21 December 2026) ---
function airAndSound(st) {
  const e = st.environment || {};
  const keys = ['presence', 'co2', 'pm25', 'pm10', 'voc', 'nox', 'humidity', 'sound'];
  const extra = ['pm1', 'pm4', 'pm10', 'pm25', 'voc', 'nox', 'sound'].some((k) => k in e);
  if (!extra) return '';           // only where the flat has an Ultimate Sensor (or a sensor like it)
  const a = s.b.air || {};
  const lim = (k, d) => (a[k] != null ? a[k] : d);
  const band = (v, good, poor, words) => (v == null ? ['off', 'No reading'] : v < good ? ['ok', words[0]] : v <= poor ? ['look', words[1]] : ['urgent', words[2]]);
  const n = (v, d = 0) => (v == null ? '–' : Number(v).toFixed(d));
  const rows = [];
  const row = (icon, name, what, val, unit, [tone, word]) => rows.push(`<div class="aq-row"><span class="ico-sq">${ico(icon)}</span><div><b>${esc(name)}</b><small>${esc(what)}</small></div><div class="aq-v">${esc(val)}${unit ? `<small> ${esc(unit)}</small>` : ''}</div><span class="pill pill--${tone}">${esc(word)}</span></div>`);
  if ('presence' in e) row('user', 'Someone in the room', 'From the sensor\'s presence detection (its own “presence” reading). Used for empty-flat and welfare checks; never shown to tenants.', e.presence == null ? '–' : e.presence ? 'Yes' : 'No', '', e.presence == null ? ['off', 'No reading'] : e.presence ? ['ok', 'In'] : ['off', 'Nobody']);
  if ('co2' in e) row('wind', 'Carbon dioxide', `How stale the air is. Fresh below ${lim('co2_fresh', 800)}; open a window or boost above ${lim('co2_stale', 1000)}.`, n(e.co2), 'ppm', band(e.co2, lim('co2_fresh', 800), lim('co2_stale', 1000), ['Fresh', 'Getting stale', 'Stale']));
  if ('pm25' in e) row('dust', 'Fine dust (PM2.5)', `Tiny particles from cooking, candles or vaping. Clean below ${lim('pm25_good', 10)}; above ${lim('pm25_poor', 25)} is poor.`, n(e.pm25, 1), 'µg/m³', band(e.pm25, lim('pm25_good', 10), lim('pm25_poor', 25), ['Clean', 'Fair', 'Poor']));
  if ('pm10' in e) row('dust', 'Larger dust (PM10)', `Dust and pollen. Clean below ${lim('pm10_good', 20)}; above ${lim('pm10_poor', 50)} is poor.${'pm1' in e || 'pm4' in e ? ` PM1 ${n(e.pm1, 1)} · PM4 ${n(e.pm4, 1)} also read.` : ''}`, n(e.pm10, 1), 'µg/m³', band(e.pm10, lim('pm10_good', 20), lim('pm10_poor', 50), ['Clean', 'Fair', 'Poor']));
  if ('voc' in e) row('signal', 'Chemicals in the air (VOC)', `Smells from cleaning sprays, paint or cooking. 100 is the room's usual; above ${lim('voc_look', 250)} is something new in the air.`, n(e.voc), 'index', e.voc == null ? ['off', 'No reading'] : e.voc > lim('voc_look', 250) ? ['look', 'Something new'] : ['ok', 'Usual']);
  if ('nox' in e) row('signal', 'Fumes (NOx)', `Gases from burning: a hob, candles, smoke, traffic outside. 1 is clean; above ${lim('nox_look', 20)} is worth a look.`, n(e.nox), 'index', e.nox == null ? ['off', 'No reading'] : e.nox > lim('nox_look', 20) ? ['look', 'Worth a look'] : ['ok', 'Clean']);
  if ('humidity' in e) row('drop', 'Humidity', `Comfortable between ${lim('humidity_low', 40)} and ${lim('humidity_high', 70)}%; damp above that for long, mould can grow.`, n(e.humidity), '%', e.humidity == null ? ['off', 'No reading'] : e.humidity < lim('humidity_low', 40) ? ['info', 'Dry'] : e.humidity > lim('humidity_high', 70) ? ['look', 'Damp'] : ['ok', 'Comfortable']);
  if ('sound' in e) row('ear', 'Sound', `How loud the room is, measured, never recorded: the sensor hears levels only, no words. Quiet below ${lim('sound_quiet', 45)}; above ${lim('sound_loud', 70)} is loud.`, n(e.sound), 'dB', band(e.sound, lim('sound_quiet', 45), lim('sound_loud', 70), ['Quiet', 'Lively', 'Loud']));
  const worst = rows.some((r) => r.includes('pill--urgent')) ? ['urgent', 'Needs a look'] : rows.some((r) => r.includes('pill--look')) ? ['look', 'Worth a look'] : ['ok', 'All good'];
  return `<section class="card card--air" aria-labelledby="c-airq"><div class="card__head">${icoSq('wind')}<h3 id="c-airq">Air and sound<small>Room sensor</small></h3><span class="pill pill--${worst[0]}">${worst[1]}</span></div>
    <div class="card__body"><div class="aq">${rows.join('')}</div><div class="card__actions"><span class="kit-note">Each line is Home Assistant's own reading. The levels are the building's settings (Settings › Air and sound).</span></div></div></section>`;
}
// A flat's sound (docs/ui-kit/flat-sound-damp-light.html): tonight's levels and the loud spells logged.
// Levels only, never a recording.
function soundCard(fid, st) {
  const v = st.sound;
  if (!v) return '';
  const loud = v.loud_db || 70;
  const pts = v.tonight || [];
  let chart = '<p class="kit-note">Tonight’s levels start at 6pm.</p>';
  if (pts.length > 1) {
    const W = 600, H = 150, top = Math.max(loud + 10, ...pts.map((p) => p[1])), bottom = Math.min(30, ...pts.map((p) => p[1]));
    const t0 = pts[0][0], t1 = Math.max(pts[pts.length - 1][0], t0 + 6 * 3600);
    const x = (t) => ((t - t0) / (t1 - t0)) * W, y = (db) => H - ((db - bottom) / (top - bottom)) * H;
    const line = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`).join(' ');
    const ticks = [0, 2, 4, 6].map((h) => `<text x="${x(t0 + h * 3600).toFixed(0)}" y="${H + 18}" class="snd-tick" text-anchor="${h ? (h === 6 ? 'end' : 'middle') : 'start'}">${esc(time(new Date((t0 + h * 3600) * 1000)))}</text>`).join('');
    chart = `<svg class="snd-chart" viewBox="0 -14 ${W} ${H + 36}" role="img" aria-label="Sound tonight, every 10 minutes, against the loud level of ${loud} dB"><line x1="0" x2="${W}" y1="${y(loud).toFixed(1)}" y2="${y(loud).toFixed(1)}" class="snd-limit"/><text x="2" y="${(y(loud) - 5).toFixed(1)}" class="snd-tick">Loud above ${loud}</text><path d="${line}" class="snd-line"/>${ticks}</svg>
      <table class="sr"><caption>Sound tonight</caption><tr><th>Time</th><th>dB</th></tr>${pts.map((p) => `<tr><td>${esc(time(new Date(p[0] * 1000)))}</td><td>${p[1]}</td></tr>`).join('')}</table>`;
  }
  const rows = [...(v.going ? [v.going] : []), ...(v.spells || [])].slice(0, 4).map((x) => {
    const d = new Date(x.start * 1000);
    const name = x.now ? 'Tonight' : new Intl.DateTimeFormat('en-GB', { weekday: 'long', timeZone: tz() }).format(d);
    return `<div class="snd-row"><div><b>${esc(name)}</b><small>${esc(time(d))}, ${x.minutes} min</small></div><span>Above ${loud} dB, loudest ${x.peak}</span><span class="pill pill--${x.now ? 'look' : 'off'}">${x.now ? 'Now' : 'Ended'}</span></div>`;
  }).join('');
  const nowDb = v.now == null ? null : Math.round(v.now);
  const tone = nowDb != null && nowDb >= loud ? 'look' : 'ok';
  const hour = (h) => { const n = Number(h); return n === 0 ? 'midnight' : n === 12 ? 'noon' : n < 12 ? `${n}am` : `${n - 12}pm`; };
  return `<section class="card card--snd" aria-labelledby="c-snd"><div class="card__head">${icoSq('ear')}<h3 id="c-snd">Sound<small>Tonight, and loud spells logged</small></h3>${nowDb == null ? '' : `<span class="pill pill--${tone}">${nowDb} dB now</span>`}</div>
    <div class="card__body">${chart}<div class="snd-rows">${rows || '<p class="kit-note">No loud spells during quiet hours.</p>'}</div>
    <div class="card__actions"><span class="kit-note">Quiet hours ${hour(v.quiet_from)} to ${hour(v.quiet_to)}, loud above ${loud} dB for ${v.loud_minutes} minutes: the building’s settings. Levels only, never a recording.</span>
    <a class="btn btn--secondary btn--sm" href="/api/flats/${encodeURIComponent(fid)}/sound.csv" download>Download</a></div></div></section>`;
}

// A flat's damp and mould: the last 30 days' hours above the damp level, kept for evidence
function dampCard(fid, st) {
  const v = st.damp;
  if (!v || !v.days || !v.days.length) return '';
  const days = v.days;
  const hours = days.reduce((a, d) => a + (d.hours || 0), 0);
  const dampDays = days.filter((d) => (d.hours || 0) >= 4).length;
  const longest = days.reduce((a, d) => ((d.longest || 0) > (a.longest || 0) ? d : a), {});
  const boosts = days.reduce((a, d) => a + (d.boosts || 0), 0);
  const coldest = days.filter((d) => d.coldest != null).reduce((a, d) => (a == null || d.coldest < a ? d.coldest : a), null);
  const W = 600, H = 130, bw = W / 30, top = Math.max(6, ...days.map((d) => d.hours || 0));
  const bars = days.map((d, i) => {
    const h = ((d.hours || 0) / top) * H;
    return `<rect x="${(i * bw + 2).toFixed(1)}" y="${(H - Math.max(h, 2)).toFixed(1)}" width="${(bw - 4).toFixed(1)}" height="${Math.max(h, 2).toFixed(1)}" rx="2" class="dmp-bar${(d.hours || 0) >= 4 ? ' dmp-bar--bad' : ''}"/>`;
  }).join('');
  const dd = (iso) => new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' }).format(new Date(`${iso}T12:00:00Z`));
  const pct = Math.round((hours / (days.length * 24)) * 100);
  return `<section class="card card--dmp" aria-labelledby="c-dmp"><div class="card__head">${icoSq('drop')}<h3 id="c-dmp">Damp and mould<small>Humidity, ${days.length === 1 ? 'today so far' : `the last ${days.length} days`}</small></h3><span class="pill pill--${dampDays ? 'look' : 'ok'}">${dampDays} damp day${dampDays === 1 ? '' : 's'}</span></div>
    <div class="card__body"><svg class="dmp-chart" viewBox="0 0 ${W} ${H + 22}" role="img" aria-label="Hours above the damp level each day, in the table below">${bars}<text x="0" y="${H + 18}" class="snd-tick">${esc(dd(days[0].date))}</text><text x="${W / 2}" y="${H + 18}" class="snd-tick" text-anchor="middle">Hours above the damp level each day</text><text x="${W}" y="${H + 18}" class="snd-tick" text-anchor="end">Today</text></svg>
    <table class="sr"><caption>Damp each day</caption><tr><th>Day</th><th>Hours</th></tr>${days.map((d) => `<tr><td>${esc(d.date)}</td><td>${(d.hours || 0).toFixed(1)}</td></tr>`).join('')}</table>
    <dl class="facts"><dt>Above the damp level</dt><dd>${Math.round(hours)} hour${Math.round(hours) === 1 ? '' : 's'} in ${days.length} day${days.length === 1 ? '' : 's'} · ${pct}%</dd>
      <dt>Longest stretch</dt><dd>${longest.longest ? `${longest.longest.toFixed(1)} hours, ${esc(dd(longest.date))}` : 'None'}</dd>
      <dt>Damp days (4 hours or more)</dt><dd>${dampDays}</dd>
      <dt>Fresh air boosted after showers</dt><dd>${boosts}${boosts ? ', each ended once dry' : ''}</dd>
      ${coldest == null ? '' : `<dt>Coldest the room got</dt><dd>${coldest}°${coldest < 16 ? ' (cold walls make mould likelier)' : ''}</dd>`}</dl>
    <div class="card__actions"><span class="kit-note">Kept for every flat for 12 months, each day’s figures, as evidence if mould is reported.</span>
    <a class="btn btn--secondary btn--sm" href="/api/flats/${encodeURIComponent(fid)}/damp.csv" download>Download 12 months</a></div></div></section>`;
}

// --- a move-out inspection (docs/ui-kit/move-out-inspection-light.html) ------------------------
async function loadInspection(id) {
  const r = await api('GET', `/api/inspections/${encodeURIComponent(id)}`);
  s.ins = r.ok ? r.inspection : { id, missing: true };
  if (route().page === 'inspection') render();
}

function inspectionPage(id) {
  const ins = s.ins && s.ins.id === id ? s.ins : null;
  if (!ins) { $('title').textContent = 'Move-out inspection'; $('page').innerHTML = '<div class="card empty"><span>Opening…</span></div>'; loadInspection(id); return; }
  if (ins.missing) { $('title').textContent = 'Move-out inspection'; $('page').innerHTML = '<div class="card empty"><strong>That inspection isn\'t one of yours</strong>It may be for a flat you don\'t look after.</div>'; return; }
  const job = s.j && s.j.jobs.find((x) => x.id === ins.job);
  const manage = can('jobs.manage'), work = manage || (job && canWork(job));
  const signed = Boolean(ins.signed);
  const c = ins.counts;
  const t = ins.tenancy;
  $('title').textContent = `Move-out inspection · Flat ${ins.flat}`;
  const sub = [t ? `Tenancy ${t.ref} ended ${dateText(t.end)}` : 'No tenancy found for it', `started by ${ins.started_by}, ${when(ins.started_at)}`].join(' · ');
  const words = { good: ['Good', 'ok'], work: ['Needs work', 'look'], todo: ['To do', 'off'] };
  const items = ins.items.map((it) => {
    const [w, tone] = words[it.status];
    const pics = Array.from({ length: it.photos || 0 }, (_, k) => `<a href="/api/inspections/${encodeURIComponent(ins.id)}/items/${it.id}/photos/${k + 1}" target="_blank" rel="noopener" aria-label="Open photo ${k + 1}: ${esc(it.name)}"><img src="/api/inspections/${encodeURIComponent(ins.id)}/items/${it.id}/photos/${k + 1}" alt="Photo ${k + 1}: ${esc(it.name)}" loading="lazy"></a>`).join('');
    const btns = signed || !work ? '' : `<div class="kit-row ins-btns">
        <button type="button" class="btn btn--sm ${it.status === 'good' ? 'btn--primary' : 'btn--secondary'}" data-act="ins-set" data-n="${it.id}" data-v="good" aria-pressed="${it.status === 'good'}">Good<span class="sr">: ${esc(it.name)}</span></button>
        <button type="button" class="btn btn--sm ${it.status === 'work' ? 'btn--primary' : 'btn--secondary'}" data-act="ins-set" data-n="${it.id}" data-v="work" aria-pressed="${it.status === 'work'}">Needs work<span class="sr">: ${esc(it.name)}</span></button>
        <button type="button" class="btn btn--quiet btn--sm" data-act="ins-note" data-n="${it.id}">${it.note ? 'Change the note' : 'Add a note'}<span class="sr">: ${esc(it.name)}</span></button>
        <button type="button" class="btn btn--quiet btn--sm" data-act="ins-photos" data-n="${it.id}">${ico('upload')}Photos<span class="sr">: ${esc(it.name)}</span></button></div>`;
    return `<li class="ins-item"><div class="ins-item__head"><div><b>${esc(it.name)}</b><small>${esc(it.note || (it.status === 'todo' ? 'Not checked yet' : it.status === 'good' ? 'Nothing to note' : ''))}${it.job ? ` · <a href="#/job/${encodeURIComponent(it.job)}">${esc(it.job)}</a>` : ''}</small></div><span class="pill pill--${tone}">${w}</span></div>
      ${pics ? `<div class="job-photos">${pics}</div>` : ''}${btns}</li>`;
  }).join('');
  const r = ins.readings || {};
  const rd = [['Electricity, the tenancy', r.electricity], ['Water, the tenancy', r.water], ['Leaks', r.leaks], ['Damp days', r.damp_days], ['Devices', r.devices]]
    .filter(([, v]) => v).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('');
  const acts = [];
  if (manage && !signed && c.unraised) acts.push(`<button type="button" class="btn btn--secondary" data-act="ins-raise">Raise ${c.unraised === 1 ? 'a job for it' : `${c.unraised} jobs`}</button>`);
  if (work && !signed) acts.push(`<button type="button" class="btn btn--gold" data-act="ins-sign"${c.checked < c.total ? ' aria-disabled="true"' : ''}>Sign it off</button>`);
  if (manage && signed) acts.push('<button type="button" class="btn btn--secondary" data-act="ins-unsign">Undo the sign-off</button>');
  $('page').innerHTML = `<div class="toolbar--head"><a class="btn btn--secondary" href="/api/inspections/${encodeURIComponent(ins.id)}/report.pdf" download>${ico('upload')}Download the report (PDF)</a></div>
    <p class="lede page-sub">${esc(sub)}${signed ? ` · signed off by ${esc(ins.signed.by)}, ${esc(when(ins.signed.at))}` : ''}</p>
    <div class="split split--ins">
      <section class="card card--scroll" aria-labelledby="ins-rooms"><div class="card__head">${icoSq('clipboard')}<h3 id="ins-rooms">Room by room<small>${c.checked} of ${c.total} checked</small></h3><span class="pill pill--${c.work ? 'look' : c.checked === c.total ? 'ok' : 'off'}">${c.work ? `${c.work} need${c.work === 1 ? 's' : ''} work` : c.checked === c.total ? 'All good' : 'In progress'}</span></div>
        <div class="card__scroll"><ul class="ins-items">${items}</ul></div></section>
      <section class="card" aria-labelledby="ins-read"><div class="card__head">${icoSq('check')}<h3 id="ins-read">Read by itself<small>From the flat's devices</small></h3>${work && !signed ? '<button type="button" class="btn btn--quiet btn--sm" data-act="ins-readings">Read again</button>' : ''}</div>
        <div class="card__body"><dl class="facts">${rd || '<dt>Readings</dt><dd>None yet</dd>'}</dl>
        <div class="card__actions"><span class="kit-note">Ticked items and photos make the report; it's kept with the tenancy for two years after it's signed off, and downloads as a PDF for the deposit.</span>${acts.length ? `<div class="kit-row">${acts.join('')}</div>` : ''}</div></div></section>
    </div>`;
}

async function inspectionClick(act, el) {
  const ins = s.ins;
  if (!ins || !act.startsWith('ins-')) return false;
  const url = `/api/inspections/${encodeURIComponent(ins.id)}`;
  const done = (r, said) => { if (!r.ok) { toast(r.error || "That didn't work."); return; } s.ins = r.inspection; if (said) toast(said); render(); };
  if (act === 'ins-set') done(await api('PUT', `${url}/items/${el.dataset.n}`, { status: el.dataset.v }));
  else if (act === 'ins-note') {
    const it = ins.items.find((x) => String(x.id) === el.dataset.n);
    const v = await ask({ title: it.name, fields: [{ name: 'note', label: 'What you found (for the report)', textarea: true, rows: 3, value: it.note || '' }], ok: 'Save' });
    if (v) done(await api('PUT', `${url}/items/${el.dataset.n}`, { note: v.note }));
  } else if (act === 'ins-photos') {
    const photos = await pickPhotos();
    if (photos.length) done(await api('POST', `${url}/items/${el.dataset.n}/photos`, { photos }), `${photos.length} photo${photos.length === 1 ? '' : 's'} added.`);
  } else if (act === 'ins-readings') done(await api('POST', `${url}/readings`, {}), 'Read again from the flat\'s devices.');
  else if (act === 'ins-raise') {
    const r = await api('POST', `${url}/raise`, {});
    done(r, r.ok ? `${r.raised.length} job${r.raised.length === 1 ? '' : 's'} raised, with their photos.` : '');
  } else if (act === 'ins-sign') {
    if (ins.counts.checked < ins.counts.total) { toast(`Check every item first (${ins.counts.total - ins.counts.checked} still to do).`); return true; }
    done(await api('POST', `${url}/sign`, {}), 'Signed off. The report is ready to download.');
  } else if (act === 'ins-unsign') done(await api('POST', `${url}/sign`, { undo: true }), 'The sign-off is undone.');
  return true;
}

function cylinderCard(st, part = false) {
  const c = st.cylinder;
  const heating = c.power != null && c.power > 50;
  const pill = !c.online ? ['off', 'Not responding'] : c.on === false ? ['off', 'Supply off'] : heating ? ['ok', 'Heating water'] : ['off', 'Idle'];
  const pct = c.temperature == null ? 0 : Math.max(5, Math.min(100, Math.round((c.temperature - 10) / 55 * 100)));
  const inner = `<div class="cyl">${c.probe ? `<div class="tank" aria-hidden="true"><i data-pct="${pct}"></i></div>` : ''}<dl class="facts"><dt>Water</dt><dd>${c.probe ? (c.temperature == null ? 'No reading' : `${esc(deg(c.temperature))} · probe`) : 'No temperature probe yet'}</dd>
      <dt>Supply</dt><dd>${c.on == null ? 'Not responding' : c.on ? 'On' : 'Off'}</dd><dt>Using now</dt><dd>${c.power == null ? '–' : c.power >= 1000 ? `${(c.power / 1000).toFixed(1)} kW` : `${Math.round(c.power)} W${c.on && !heating ? ' · hot already' : ''}`}</dd></dl></div>`;
  // With a towel rail, the cylinder is the second half of its card (slot 5)
  if (part) return `<div class="slot-part__head"><h4 id="c-cyl">Water cylinder</h4><span class="pill pill--${pill[0]}">${pill[1]}</span></div>${inner}<p class="kit-note">Monitored only: the building never switches the cylinder.</p>`;
  return `<section class="card" aria-labelledby="c-cyl"><div class="card__head">${icoSq('flame')}<h3 id="c-cyl">Water cylinder<small>${c.probe ? 'Its supply switch and temperature probe' : 'Its supply switch'}</small></h3><span class="pill pill--${pill[0]}">${pill[1]}</span></div>
    <div class="card__body"><div class="cyl">${c.probe ? `<div class="tank" aria-hidden="true"><i data-pct="${pct}"></i></div>` : ''}<dl class="facts"><dt>Water</dt><dd>${c.probe ? (c.temperature == null ? 'No reading' : `${esc(deg(c.temperature))} · probe`) : 'No temperature probe yet'}</dd>
      <dt>Supply</dt><dd>${c.on == null ? 'Not responding' : c.on ? 'On' : 'Off'}</dd><dt>Using now</dt><dd>${c.power == null ? '–' : c.power >= 1000 ? `${(c.power / 1000).toFixed(1)} kW` : `${Math.round(c.power)} W${c.on && !heating ? ' · hot already' : ''}`}</dd></dl></div>
    <div class="card__actions"><span class="kit-note">${c.probe ? 'Monitored only: the building never switches the cylinder.' : 'Turn on its add-on\'s temperature in Home Assistant and it shows here within a minute.'}</span></div></div></section>`;
}
