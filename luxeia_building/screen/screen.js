// The in-flat screen (docs/apps.md › In-flat screen). Talks only to the floor controller's
// gateway, signed in with this flat's key. Four pages, swiped or chosen from the bar along the
// bottom: Home (lights, heating, fresh air, the towel rail), Comfort (the towel rail's timer, fresh
// air, the room's readings, going away), Energy (today, this week against last) and Building
// (messages, the students' phone app, the water, reporting a problem). Going away takes over the
// whole screen until the tenant is back, or the controls are opened for a while.
//
// Set-up: a screen not set up shows a code that facilities type into their app. The key it's given
// is kept on the screen and sent as the live connection's first message, never in an address.

const KEY_STORE = 'luxeia_screen_key';
const SEEN_STORE = 'luxeia_screen_seen';  // messages read on this screen (not personal: the screen's own)
const PAIR_POLL_MS = 3000;     // a screen waiting to be set up asks this often
const NO_RESPONSE_MS = 8000;   // a tap that's heard nothing back by then says so
const HEAT_WAIT_MS = 700;      // − and + are sent once the taps pause
const DOWN_BANNER_MS = 3000;   // a blip shorter than this isn't worth a banner
const TOAST_MS = 5000;
const HOME_AFTER_MS = 120000;  // untouched this long, the screen goes back to Home
const ENERGY_EVERY_MS = 300000;
const PAGES = ['home', 'comfort', 'energy', 'building'];

const P = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const ICONS = {
  light: P('<path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3Z"/>'),
  heat: P('<path d="M14 14.8V5a2 2 0 1 0-4 0v9.8a4 4 0 1 0 4 0Z"/>'),
  air: P('<path d="M3 8h11a3 3 0 1 0-3-3M3 12h16a3 3 0 1 1-3 3M3 16h8"/>'),
  towel: P('<path d="M6 3v18M18 3v18M6 7h12M6 11h12M6 15h12M6 19h12"/>'),
  bag: P('<path d="M5 8h14l-1 13H6ZM9 8V6a3 3 0 0 1 6 0v2"/>'),
  bolt: P('<path d="M13 2 4 14h7l-1 8 9-12h-7Z"/>'),
  drop: P('<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11Z"/>'),
  message: P('<path d="M4 5.5h16v10.5H9.5L5.5 19.5V16H4Z"/><path d="M8 9.5h8M8 12.5h5"/>'),
  wrench: P('<path d="M14.5 6.5a4 4 0 0 0-5.3 5.3L3 18l3 3 6.2-6.2a4 4 0 0 0 5.3-5.3l-2.6 2.6-2.4-.6-.6-2.4Z"/>'),
  home: P('<path d="M3 11 12 4l9 7M5 10v10h14V10"/>'),
  flame: P('<path d="M12 3c2 4 6 6 6 11a6 6 0 0 1-12 0c0-3 2-5 3-7 1 2 2 3 3 3 0-3-1-5 0-7Z"/>'),
  building: P('<path d="M4 21V5l8-3 8 3v16M9 21v-5h6v5M8 8h2M14 8h2M8 12h2M14 12h2"/>'),
  close: P('<path d="m6 6 12 12M18 6 6 18"/>'),
  dots: P('<path d="M5 12h.01M12 12h.01M19 12h.01"/>'),
  tap: P('<path d="M4 9h9a3 3 0 0 1 3 3v2M4 6v6M16 18s1.5 1.6 1.5 2.5a1.5 1.5 0 0 1-3 0c0-.9 1.5-2.5 1.5-2.5Z"/>'),
  alert: P('<path d="M12 4 21 19.5H3Z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r="0.6"/>'),
  water: P('<path d="M12 3.5s-6 6.6-6 10.5a6 6 0 0 0 12 0c0-3.9-6-10.5-6-10.5Z"/><path d="m4 4 16 16"/>'),
  offline: P('<path d="M2.5 9a14 14 0 0 1 5-3M11 5.05A14 14 0 0 1 21.5 9M5.5 12.5a9.5 9.5 0 0 1 4-2.3M15.6 10.5a9.5 9.5 0 0 1 2.9 2M9 16a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r="1"/><path d="m3 3 18 18"/>'),
};
// What a problem can be about (the floor controller's policy.REPORTS), and what the flat must have
const REPORTS = [['heating', 'Heating', 'flame', 'heating'], ['water', 'Water or a leak', 'tap', 'water'], ['lights', 'Lights', 'light', 'lights'],
  ['air', 'Fresh air', 'air', 'ventilation'], ['towel_rail', 'Towel rail', 'towel', 'towel_rail'], ['other', 'Something else', 'dots', '']];

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const deg = (v) => (v == null ? '–' : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}°`);

const s = {
  key: '',
  ws: null,
  conn: 'connecting',   // connecting | open | down | refused
  downSince: 0,
  retry: 1000,
  refusedWhy: '',
  flat: null,
  offset: 0,            // the building's clock minus this screen's
  tz: 'Europe/London',
  ids: 0,
  waiting: new Map(),   // command id → resolve
  lights: new Map(),    // circuit → { want, timer }
  heat: null,           // { target, timer, sending }
  busy: new Set(),      // buttons whose command is on its way
  toastTimer: null,
  pair: null,           // { code, url, token } while waiting to be set up
  seen: new Set(),      // message ids read on this screen
  reading: '',          // the message open in the sheet
  page: 'home',
  touched: Date.now(),
  energy: null,         // the floor's answer for the Energy page
  energyAt: 0,
  back: '',             // the day chosen in the going-away sheet (YYYY-MM-DD)
};

for (const el of document.querySelectorAll('[data-icon]')) el.innerHTML = ICONS[el.dataset.icon] || '';

// --- messages from the building (docs/messages.md) -------------------------------
function readSeen() {
  try { return new Set(JSON.parse(localStorage.getItem(SEEN_STORE) || '[]')); } catch { return new Set(); }
}
function markSeen(id) {
  s.seen.add(id);
  // Only the messages still showing are kept, so the list never grows
  const live = new Set(((s.flat && s.flat.messages) || []).map((m) => m.id));
  try { localStorage.setItem(SEEN_STORE, JSON.stringify([...s.seen].filter((x) => live.has(x)))); } catch { /* this visit only */ }
}
// Important messages stay up until they end; others until they've been read here
function shownMessages() {
  return ((s.flat && s.flat.messages) || []).filter((m) => m.level === 'important' || !s.seen.has(m.id));
}
function clockText(sec) {
  try { return new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: s.tz }).format(new Date(sec * 1000)).replace(/\s/g, '').toLowerCase(); } catch { return ''; }
}
function sentText(sec) {
  try {
    const day = new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', timeZone: s.tz }).format(new Date(sec * 1000)).replace(',', '');
    return `Sent ${clockText(sec)}, ${day}`;
  } catch { return ''; }
}
function openMessage(id) {
  const all = (s.flat && s.flat.messages) || [];
  const m = all.find((x) => x.id === id) || shownMessages()[0];
  if (!m) { closeMessage(); return; }
  s.reading = m.id;
  $('message-kind').textContent = m.level === 'important' ? 'Important' : 'Message';
  $('message-kind').classList.toggle('is-important', m.level === 'important');
  $('message-text').textContent = m.text;
  $('message-when').textContent = sentText(m.from);
  const others = shownMessages().filter((x) => x.id !== m.id);
  $('msg-next').hidden = !others.length;
  $('message').hidden = false;
  $('msg-close').focus({ preventScroll: true });
}
function closeMessage() {
  s.reading = '';
  $('message').hidden = true;
}

// --- the key ---------------------------------------------------------------------
function readKey() {
  const m = location.hash.match(/key=([A-Za-z0-9_-]{10,})/);
  if (m) {
    try { localStorage.setItem(KEY_STORE, m[1]); } catch { /* kept for this visit only */ }
    history.replaceState(null, '', location.pathname + location.search);
    return m[1];
  }
  try { return localStorage.getItem(KEY_STORE) || ''; } catch { return ''; }
}

// --- the connection --------------------------------------------------------------
function connect() {
  if (!s.key) return refuse('not-set-up');
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/v1/live`);
  s.ws = ws;
  ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', key: s.key }));
  ws.onmessage = (e) => {
    let msg;
    try { msg = JSON.parse(e.data); } catch { return; }
    if (msg.type === 'hello') {
      s.conn = 'open';
      s.retry = 1000;
      clock(msg);
      if (s.page === 'energy') askEnergy(true);
    } else if (msg.type === 'flat') {
      clock(msg);
      s.flat = msg.flat;
      settle();
    } else if (msg.type === 'result' || msg.type === 'energy') {
      const done = s.waiting.get(msg.id);
      if (done) { s.waiting.delete(msg.id); done(msg); }
    }
    render();
  };
  ws.onclose = (e) => {
    if (s.ws !== ws) return;
    for (const done of s.waiting.values()) done({ ok: false, error: "Can't reach the building's system right now. Try again in a moment." });
    s.waiting.clear();
    if (e.code === 4003) return refuse('not-set-up');
    if (e.code === 4001) return refuse('replaced');
    if (s.conn !== 'down') { s.conn = 'down'; s.downSince = Date.now(); }
    setTimeout(connect, s.retry);
    s.retry = Math.min(s.retry * 2, 15000);
    setTimeout(render, DOWN_BANNER_MS);
    render();
  };
}

function refuse(why) {
  // No key, a wrong one, or this flat's screen was stopped or replaced: show a
  // set-up code for facilities to type in (or scan), and wait for a new key
  s.conn = 'refused';
  s.refusedWhy = why;
  s.flat = null;
  if (why !== 'not-set-up' || s.key) { try { localStorage.removeItem(KEY_STORE); } catch { /* fine */ } }
  s.key = '';
  render();
  startPairing();
}

async function startPairing() {
  if (s.pair && s.pair.starting) return;
  s.pair = { starting: true };
  for (;;) {
    try {
      const r = await fetch('/api/v1/pair', { method: 'POST' });
      const p = await r.json();
      if (r.ok && p.ok) {
        s.pair = { code: p.code, url: p.url, token: p.token };
        render();
        return waitForKey(p.token);
      }
    } catch { /* the floor controller isn't answering yet */ }
    s.pair = { starting: true, trouble: true };
    render();
    await new Promise((res) => setTimeout(res, 10000));
  }
}

async function waitForKey(token) {
  for (;;) {
    await new Promise((res) => setTimeout(res, PAIR_POLL_MS));
    if (!s.pair || s.pair.token !== token) return;
    try {
      const r = await fetch(`/api/v1/pair/${encodeURIComponent(token)}`);
      if (r.status === 404) { s.pair = null; return startPairing(); } // the code ran out: a new one
      const p = await r.json();
      if (p.status === 'ready') {
        try { localStorage.setItem(KEY_STORE, p.key); } catch { /* kept for this visit */ }
        s.key = p.key;
        s.pair = null;
        s.conn = 'connecting';
        render();
        return connect();
      }
    } catch { /* keep waiting */ }
  }
}

function qrSvg(text) {
  if (!text || typeof qrcode !== 'function') return '';
  const qr = qrcode(0, 'M');
  qr.addData(text);
  qr.make();
  const n = qr.getModuleCount();
  let d = '';
  for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (qr.isDark(r, c)) d += `M${c},${r}h1v1h-1z`;
  return `<svg viewBox="-2 -2 ${n + 4} ${n + 4}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true"><path d="${d}" fill="#111111"/></svg>`;
}

// Set up again: a new key typed into the address starts over with it
window.addEventListener('hashchange', () => {
  if (!/key=/.test(location.hash)) return;
  s.key = readKey();
  s.flat = null;
  s.conn = 'connecting';
  const old = s.ws;
  s.ws = null;
  if (old) old.close();
  render();
  connect();
});

function clock(msg) {
  if (typeof msg.now === 'number') s.offset = msg.now * 1000 - Date.now();
  if (msg.tz) s.tz = msg.tz;
}

function ask(message) {
  return new Promise((resolve) => {
    if (!s.ws || s.ws.readyState !== WebSocket.OPEN || s.conn !== 'open') {
      resolve({ ok: false, error: "Can't reach the building's system right now. Try again in a moment." });
      return;
    }
    const id = ++s.ids;
    const timer = setTimeout(() => { s.waiting.delete(id); resolve({ ok: false, timeout: true }); }, message.type === 'energy' ? 30000 : NO_RESPONSE_MS);
    s.waiting.set(id, (r) => { clearTimeout(timer); resolve(r); });
    s.ws.send(JSON.stringify({ ...message, id }));
  });
}
const send = (command, body = {}) => ask({ type: 'command', command, ...body });

// What was asked for has happened: stop showing it as on its way
function settle() {
  const f = s.flat;
  if (!f) return;
  for (const [c, p] of s.lights) {
    if (f.lights[c] && f.lights[c].on === p.want) { clearTimeout(p.timer); s.lights.delete(c); }
  }
  if (s.heat && !s.heat.timer && !s.heat.sending && f.heating && f.heating.target === s.heat.target) s.heat = null;
}

// --- taps ------------------------------------------------------------------------
function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.classList.add('is-shown');
  clearTimeout(s.toastTimer);
  s.toastTimer = setTimeout(() => t.classList.remove('is-shown'), TOAST_MS);
}

function setLight(c, want) {
  const light = s.flat.lights[c];
  const old = s.lights.get(c);
  if (old) clearTimeout(old.timer);
  const p = { want };
  // Heard back but the light hasn't changed by now: say so
  p.timer = setTimeout(() => {
    if (s.lights.get(c) === p) {
      s.lights.delete(c);
      toast(`No response from ${light.name}. It may be switched off at the wall.`);
      render();
    }
  }, NO_RESPONSE_MS);
  s.lights.set(c, p);
  return p;
}

async function tapLight(c) {
  const light = s.flat.lights[c];
  if (light.on === null) {
    toast(`${light.name} isn't responding. Check it's switched on at the wall.`);
    return;
  }
  const p = setLight(c, !light.on);
  render();
  const r = await send('lights.set', { circuit: c, on: p.want });
  if (!r.ok && s.lights.get(c) === p) {
    clearTimeout(p.timer);
    s.lights.delete(c);
    toast(r.error || `No response from ${light.name}. It may be switched off at the wall.`);
    render();
  }
}

async function allOff() {
  const on = s.flat.lights.filter((l) => l.on);
  if (!on.length) { toast('All the lights are already off.'); return; }
  const pending = on.map((l) => [l.circuit, setLight(l.circuit, false)]);
  render();
  const r = await send('lights.all', { on: false });
  if (!r.ok) {
    for (const [c, p] of pending) if (s.lights.get(c) === p) { clearTimeout(p.timer); s.lights.delete(c); }
    toast(r.error || 'Some lights didn\'t respond. They may be switched off at the wall.');
    render();
  }
}

function heatAllowed() {
  const h = s.flat.heating;
  if (!h) return false;
  if (h.override && h.override.target != null) { toast('The heating is set by building management.'); return false; }
  if (!s.flat.occupied) { toast('While the flat is empty, the building sets the heating.'); return false; }
  if (!h.online) { toast("The heating isn't responding. Building management have been told."); return false; }
  return true;
}

function nudgeHeat(dir) {
  if (!heatAllowed()) return;
  const h = s.flat.heating;
  const from = s.heat ? s.heat.target : h.target;
  const next = Math.round((from + dir * h.step) * 100) / 100;
  if (next < h.min || next > h.max) {
    toast(`The heating can be set between ${deg(h.min)} and ${deg(h.max)}.`);
    return;
  }
  if (s.heat && s.heat.timer) clearTimeout(s.heat.timer);
  s.heat = { target: next, sending: false, timer: setTimeout(sendHeat, HEAT_WAIT_MS) };
  render();
}

async function sendHeat() {
  const h = s.heat;
  if (!h) return;
  h.timer = null;
  h.sending = true;
  render();
  const r = await send('heating.set', { target: h.target });
  if (s.heat !== h) return;
  h.sending = false;
  if (!r.ok) {
    s.heat = null;
    toast(r.error || "The heating didn't respond. Try again in a moment.");
  }
  settle();
  render();
}

// A button whose command is on its way pulses; anything it says back is a toast
async function busy(name, command, body, done) {
  if (s.busy.has(name)) return;
  s.busy.add(name);
  render();
  const r = await send(command, body);
  s.busy.delete(name);
  if (!r.ok) toast(r.error || "That didn't go through. Try again in a moment.");
  else if (done) done(r);
  render();
}

function tapBoost() {
  const v = s.flat.ventilation;
  if (!v) return;
  if (v.override) { toast('The ventilation is set by building management.'); return; }
  if (!v.online) { toast("The ventilation isn't responding. Building management have been told."); return; }
  if (v.purge_until && v.mode === 'purge') { toast('Building management are clearing the air for a few minutes. Boost works again after.'); return; }
  busy('boost', v.boost_until ? 'ventilation.cancel_boost' : 'ventilation.boost', {});
}

function tapTowel(more) {
  const t = s.flat.towel_rail;
  if (!t) return;
  if (!t.online) { toast("The towel rail isn't responding. Building management have been told."); return; }
  if (!s.flat.occupied) { toast('While the flat is empty, the towel rail is kept off.'); return; }
  busy('towel', more ? 'towel_rail.more' : t.on ? 'towel_rail.off' : 'towel_rail.on', {});
}

// --- going away ---------------------------------------------------------------------
// Days as YYYY-MM-DD in the building's time zone; worked out on noon UTC, so no clock change moves them
function todayHere() {
  try { return new Intl.DateTimeFormat('en-CA', { timeZone: s.tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now()); } catch { return now().toISOString().slice(0, 10); }
}
function addDays(iso, n) {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
function dayWords(iso, weekday = true) {
  try { return new Intl.DateTimeFormat('en-GB', { ...(weekday ? { weekday: 'long' } : {}), day: 'numeric', month: 'long', timeZone: 'UTC' }).format(new Date(`${iso}T12:00:00Z`)).replace(',', ''); } catch { return iso; }
}
function openAwaySheet() {
  s.back = addDays(todayHere(), 7);
  $('away-sheet').hidden = false;
  showBack();
}
function showBack() {
  $('back-day').textContent = dayWords(s.back);
  fit($('back-day'), 16);
}
function moveBack(n) {
  const next = addDays(s.back, n);
  if (next <= todayHere()) { toast('Choose a day after today.'); return; }
  s.back = next;
  showBack();
}

function openReport() {
  const f = s.flat;
  $('choices').innerHTML = REPORTS.filter(([, , , needs]) => !needs || (needs === 'lights' ? (f.lights || []).length : f[needs]))
    .map(([what, name, icon]) => `<button type="button" class="choice" data-action="report" data-what="${what}"><span data-icon="${icon}">${ICONS[icon]}</span>${esc(name)}</button>`).join('');
  $('report').hidden = false;
}

function closeSheets() {
  $('report').hidden = true;
  $('away-sheet').hidden = true;
}

// --- pages: tapped in the bar, or swiped ----------------------------------------------
function show(page) {
  if (!PAGES.includes(page)) return;
  s.page = page;
  if (page === 'energy') askEnergy(false);
  render();
}
let swipe = null;
$('pages').addEventListener('pointerdown', (e) => { swipe = { x: e.clientX, y: e.clientY, t: Date.now() }; });
$('pages').addEventListener('pointerup', (e) => {
  if (!swipe) return;
  const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
  swipe = null;
  if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.4) return;
  const i = PAGES.indexOf(s.page) + (dx < 0 ? 1 : -1);
  if (i >= 0 && i < PAGES.length) show(PAGES[i]);
});
document.addEventListener('pointerdown', () => { s.touched = Date.now(); }, true);

async function askEnergy(force) {
  // Asked again every few minutes while the page shows, or a minute after an answer that wasn't ready
  const wait = s.energy && !s.energy.ok ? 60000 : ENERGY_EVERY_MS;
  if (!force && (s.asking || (s.energy && Date.now() - s.energyAt < wait))) return;
  s.asking = true;
  s.energyAt = Date.now();
  const r = await ask({ type: 'energy' });
  s.asking = false;
  if (!r.ok && s.energy && s.energy.ok) return;  // keep the last good figures through a blip
  s.energy = r;
  render();
}

document.addEventListener('click', (e) => {
  const tab = e.target.closest('[data-tab]');
  if (tab && s.flat) { show(tab.dataset.tab); return; }
  const el = e.target.closest('[data-action]');
  if (!el || !s.flat || s.conn === 'refused') return;
  const a = el.dataset.action;
  if (a === 'message') openMessage(el.dataset.id);
  else if (a === 'msg-close' || a === 'msg-next') {
    const was = s.reading;
    if (was) markSeen(was);
    const next = shownMessages().find((x) => x.id !== was);
    if (a === 'msg-next' && next) openMessage(next.id); else closeMessage();
    render();
  } else if (a === 'light') tapLight(Number(el.dataset.circuit));
  else if (a === 'all-off') allOff();
  else if (a === 'warmer') nudgeHeat(1);
  else if (a === 'cooler') nudgeHeat(-1);
  else if (a === 'boost') tapBoost();
  else if (a === 'towel') tapTowel(false);
  else if (a === 'towel-more') tapTowel(true);
  else if (a === 'away-open') openAwaySheet();
  else if (a === 'back-earlier') moveBack(-1);
  else if (a === 'back-later') moveBack(1);
  else if (a === 'away-start') busy('away', 'away.start', { back: s.back }, () => { closeSheets(); s.page = 'home'; });
  else if (a === 'away-end') busy('away', 'away.end', {}, () => toast('Welcome back. Your flat is back to your own settings.'));
  else if (a === 'away-controls') busy('away', 'away.controls', {}, () => { s.page = 'home'; });
  else if (a === 'away-resume') busy('away', 'away.resume', {});
  else if (a === 'report-open') openReport();
  else if (a === 'report') busy('report', 'report', { what: el.dataset.what }, () => { closeSheets(); toast("Sent. Facilities have it with your flat number, and they'll be in touch."); });
  else if (a === 'sheet-close') closeSheets();
});

// --- drawing ---------------------------------------------------------------------
function now() { return new Date(Date.now() + s.offset); }

function timeText(d) {
  try {
    const t = new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: s.tz }).format(d);
    return t.replace(/\s/g, '').toLowerCase();
  } catch { return ''; }
}

function dayText(d) {
  try {
    return new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', timeZone: s.tz }).format(d).replace(',', '');
  } catch { return ''; }
}

function hourHere(d) {
  try { return Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hour12: false, timeZone: s.tz }).format(d)) % 24; } catch { return d.getHours(); }
}

function theme() {
  const forced = new URLSearchParams(location.search).get('theme');
  const h = hourHere(now());
  // Dark at night, so a bedroom screen isn't a bright white square at 2am
  const want = forced === 'dark' || forced === 'light' ? forced : (h >= 20 || h < 7 ? 'dark' : 'light');
  if (document.documentElement.dataset.theme !== want) document.documentElement.dataset.theme = want;
}

// Shrinks a number until it fits its space, so it's never cut off whatever the screen (the
// heating's once lost its degree sign at 720px)
function fit(el, smallest = 18) {
  el.style.fontSize = '';
  let size = parseFloat(getComputedStyle(el).fontSize);
  while (el.scrollWidth > el.clientWidth + 0.5 && size > smallest) {
    size -= 1;
    el.style.fontSize = `${size}px`;
  }
}
window.addEventListener('resize', () => render());
// The space for the page changes (a banner comes or goes, the fonts arrive): the light tiles are sized again
if (window.ResizeObserver) {
  new ResizeObserver(() => { if (s.flat && s.page === 'home' && $('tiles').children.length) sizeLights(s.fill); }).observe($('pages'));
}
// Sizes that fit are measured again once the fonts arrive, as they're wider than the stand-in
if (document.fonts) document.fonts.addEventListener('loadingdone', () => render());

function notice(title, text) {
  $('app').hidden = true;
  $('away').hidden = true;
  $('notice').hidden = false;
  $('notice-title').textContent = title;
  $('notice-text').textContent = text;
  $('pair').hidden = true;
}

// Square light tiles, as big as the space allows: along the top of Home, or filling it when the
// flat has nothing else (the number in a row is whatever makes them biggest)
function sizeLights(fill) {
  const g = $('tiles');
  const n = g.children.length;
  if (!n) return;
  const card = g.closest('.card');
  const cs = getComputedStyle(card);
  const gap = Math.max(8, Math.round(Math.min(innerWidth, innerHeight) * 0.018));
  const w = card.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const head = card.querySelector('.card__head').offsetHeight + parseFloat(getComputedStyle(g).marginTop);
  const page = $('pages').clientHeight;
  const portrait = innerHeight > innerWidth * 1.3;
  const share = portrait ? 0.5 : $('app').classList.contains('has-banner') ? 0.42 : 0.46;
  // What the cards below need at the least: each quick card its heading and button, the heating
  // its − and +, so a banner never squeezes them into each other
  const quick = [...document.querySelectorAll('#home-stack .card')].filter((c) => !c.hidden);
  const one = (c) => {
    const q = getComputedStyle(c);
    return parseFloat(q.paddingTop) + parseFloat(q.paddingBottom) + parseFloat(q.rowGap || 0)
      + c.querySelector('.card__head').offsetHeight + parseFloat(getComputedStyle(c.querySelector('.action')).minHeight);
  };
  const gapPx = parseFloat(getComputedStyle($('home-bottom')).rowGap || 0);
  const stackMin = quick.reduce((t, c) => t + one(c), 0) + gapPx * Math.max(0, quick.length - 1);
  const heat = document.querySelector('.card.heating');
  const heatMin = heat.hidden ? 0 : parseFloat(getComputedStyle(heat.querySelector('.round')).height) + heat.querySelector('.card__head').offsetHeight + 24;
  const below = portrait ? stackMin + heatMin + gapPx : Math.max(stackMin, heatMin);
  const room = page - below - parseFloat(getComputedStyle(document.querySelector('.page--home')).rowGap || 0);
  const h = (fill ? card.clientHeight : Math.min(page * share, room)) - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) - head;
  let best = { sq: 0, cols: n };
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols);
    const sq = Math.floor(Math.min((w - gap * (cols - 1)) / cols, (h - gap * (rows - 1)) / rows));
    if (sq > best.sq) best = { sq, cols };
  }
  const widthOnly = Math.floor((w - gap * (best.cols - 1)) / best.cols);
  // Squares, unless that leaves them too small to read (the smallest screen with banners showing):
  // then as wide as they can be, and only as tall as there's room for
  const tooSmall = best.sq < 64;
  g.style.setProperty('--sq', `${Math.max(best.sq, 40)}px`);
  g.style.setProperty('--sqw', `${tooSmall ? widthOnly : Math.max(best.sq, 40)}px`);
  g.style.setProperty('--cols', best.cols);
  g.style.setProperty('--tg', `${gap}px`);
  g.style.setProperty('--jc', !tooSmall && best.sq < widthOnly - 1 ? 'center' : 'space-between');
  // Smaller tiles drop what doesn't fit: a smaller bulb, then no bulb, then (only as wide strips) the
  // On/Off line; the colour still says which are on, and a screen reader hears it
  g.classList.toggle('is-small', best.sq < 125);
  g.classList.toggle('is-compact', best.sq < 100);
  g.classList.toggle('is-tiny', best.sq < 48);
  // A name wraps never, and is made smaller rather than cut off; every name takes the same size, so they match
  const names = [...g.querySelectorAll('.tile__name')];
  names.forEach((el) => { el.style.fontSize = ''; });
  names.forEach((el) => fit(el, 9));
  const size = Math.min(...names.map((el) => parseFloat(getComputedStyle(el).fontSize)));
  names.forEach((el) => { el.style.fontSize = `${size}px`; });
}

function render() {
  theme();
  const f = s.flat;
  if (s.conn === 'refused') {
    if (s.pair && s.pair.code) {
      notice('Set up this screen', "In the facilities app, open this flat, choose Set up its screen and type this code. Or scan the square with a phone.");
      $('pair').hidden = false;
      if ($('pair-code').textContent !== s.pair.code) {
        $('pair-code').textContent = s.pair.code;
        $('pair-qr').innerHTML = qrSvg(s.pair.url);
        $('pair-qr').hidden = !s.pair.url;
      }
      return;
    }
    return notice('Set up this screen', s.pair && s.pair.trouble ? "Can't reach the building's system for a set-up code yet. Trying again…" : 'Getting a set-up code…');
  }
  if (!f) {
    return s.conn === 'down' && Date.now() - s.downSince >= DOWN_BANNER_MS
      ? notice("Can't reach the building's system", 'Trying again…')
      : notice('Opening…', '');
  }
  $('notice').hidden = true;
  $('app').hidden = false;
  if (s.page !== 'home' && Date.now() - s.touched > HOME_AFTER_MS) s.page = 'home';

  const d = now();
  const flatName = /^flat\b/i.test(f.flat) ? f.flat : `Flat ${f.flat}`;
  $('flat-name').textContent = flatName;
  $('time').textContent = timeText(d);
  // An empty flat's screen still works (staff use it there): it just says the flat is empty
  $('day').textContent = f.occupied ? dayText(d) : `${dayText(d)} · Empty flat`;
  const env = f.environment || {};
  $('env').innerHTML = env.temperature == null ? '' : `<span data-icon="heat">${ICONS.heat}</span>${esc(deg(env.temperature))}`
    + (env.humidity == null ? '' : `<small>· ${esc(Math.round(env.humidity))}%</small>`);

  // Going away takes over the whole screen, unless the controls are open for a while
  const away = f.away && !f.away.controls_until;
  $('away').hidden = !away;
  if (away) {
    $('away-flat').textContent = flatName;
    $('away-day').textContent = dayText(d);
    $('away-time').textContent = timeText(d);
    $('away-back').textContent = `Back on ${dayWords(f.away.back)}`;
    fit($('away-back'), 18);
    for (const b of $('away').querySelectorAll('.action')) b.classList.toggle('is-pending', s.busy.has('away'));
  }

  // Banners: the water and anything else for the tenant, going away with the controls open, messages, the connection
  const banners = [...(f.alerts || [])].sort((a, b) => (b.level === 'red') - (a.level === 'red')).map((a) => {
    const icon = a.id === 'leak' || a.id === 'water_off' ? ICONS.water : ICONS.alert;
    return `<div class="banner banner--${a.level === 'red' ? 'red' : 'amber'}" role="alert">${icon}<span>${esc(a.text)}</span></div>`;
  });
  if (s.conn === 'down' && Date.now() - s.downSince >= DOWN_BANNER_MS) {
    banners.push(`<div class="banner banner--amber">${ICONS.offline}<span>Can't reach the building's system. Trying again… The wall switches still work.</span></div>`);
  }
  if (f.away && f.away.controls_until) {
    banners.push(`<div class="banner banner--away">${ICONS.bag}<span class="banner__text"><b>Still away until ${esc(dayWords(f.away.back))}</b> · back to the away settings at ${esc(clockText(f.away.controls_until))}</span>`
      + `<button type="button" class="pill pill--gold" data-action="away-resume">Back to away</button></div>`);
  }
  const msgs = shownMessages();
  if (msgs.length) {
    const m = msgs[0];
    const more = msgs.length > 1 ? ` <span class="banner__more">+${msgs.length - 1} more</span>` : '';
    banners.push(`<button type="button" class="banner banner--message${m.level === 'important' ? ' is-important' : ''}" data-action="message" data-id="${esc(m.id)}"`
      + ` aria-label="${m.level === 'important' ? 'Important message' : 'Message'} from your building: ${esc(m.text)}. Tap to read${msgs.length > 1 ? ` (${msgs.length} messages)` : ''}">`
      + `${ICONS.message}<span class="banner__text">${esc(m.text)}</span>${more}</button>`);
  }
  if (s.reading && !((f.messages || []).some((x) => x.id === s.reading))) closeMessage();  // it ended while open
  // The most important first, and only as many as leave room for the controls (messages are on the
  // Building page too, with a dot on its name)
  $('banners').innerHTML = banners.slice(0, innerHeight < 600 ? 2 : 3).join('');
  $('app').classList.toggle('has-banner', banners.length > 0);

  // The page shown, and the bar
  for (const p of document.querySelectorAll('.page')) p.hidden = p.dataset.page !== s.page;
  for (const t of document.querySelectorAll('.tab')) {
    const cur = t.dataset.tab === s.page;
    t.classList.toggle('is-current', cur);
    t.setAttribute('aria-current', cur ? 'page' : 'false');
    t.setAttribute('aria-label', t.querySelector('.tab__name').textContent + (t.dataset.tab === 'building' && msgs.length ? `, ${msgs.length} new message${msgs.length > 1 ? 's' : ''}` : ''));
  }
  $('tab-dot').hidden = !msgs.length;

  if (s.page === 'home') drawHome(f);
  else if (s.page === 'comfort') drawComfort(f);
  else if (s.page === 'energy') { drawEnergy(f); askEnergy(false); }
  else drawBuilding(f, msgs);
}

function lightTile(l) {
  const p = s.lights.get(l.circuit);
  const on = p ? p.want : l.on;
  const offline = l.on === null && !p;
  const state = offline ? 'Not responding' : p ? (p.want ? 'Turning on…' : 'Turning off…') : on ? 'On' : 'Off';
  const cls = ['tile', on && !offline ? 'is-on' : '', offline ? 'is-offline' : '', p ? 'is-pending' : ''].join(' ');
  return `<button type="button" class="${cls}" data-action="light" data-circuit="${l.circuit}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${esc(l.name)}, ${esc(state.replace('…', ''))}">`
    + `<span class="tile__bulb">${ICONS.light}</span><span><span class="tile__name">${esc(l.name)}</span><span class="tile__state">${esc(state)}</span></span></button>`;
}

function heatingStatus(f) {
  const h = f.heating;
  const target = s.heat ? s.heat.target : h.target;
  if (!h.online) return "The heating isn't responding";
  if (h.override && h.override.target != null) return 'Set by building management';
  if (!f.occupied) return h.current != null ? `Room ${deg(h.current)} · set for an empty flat` : 'Set for an empty flat';
  if (s.heat) return s.heat.sending || !s.heat.timer ? 'Setting…' : `Set to ${deg(target)}`;
  let out;
  if (h.current != null && h.heating) out = `<span class="warm">Warming up</span> · room ${deg(h.current)}`;
  else if (h.current != null) out = Math.abs(h.current - target) <= 0.5 ? `Room ${deg(h.current)} · just right` : `Room ${deg(h.current)}`;
  else out = '';
  if (h.override && h.override.max != null) out += `${out ? ' · ' : ''}up to ${deg(h.override.max)}`;
  return out;
}

function boostButton(v, el, withSmall) {
  const left = v.boost_until ? Math.max(1, Math.ceil((v.boost_until * 1000 - now().getTime()) / 60000)) : 0;
  const purging = Boolean(v.purge_until) && v.mode === 'purge';
  el.innerHTML = left ? `Stop the boost${withSmall ? `<small>Ends by itself at ${esc(clockText(v.boost_until))}</small>` : ''}` : `Boost for ${v.boost_minutes || 30} min`;
  el.classList.toggle('action--gold', !left);
  el.classList.toggle('is-pending', s.busy.has('boost'));
  el.setAttribute('aria-disabled', !v.online || v.override || purging ? 'true' : 'false');
  return { left, purging };
}
function airWord(v, left, purging) {
  return !v.online ? 'Not responding' : v.override ? 'Building management' : purging ? 'Clearing the air' : left ? 'Boosting' : 'Normal';
}
const forTime = (m) => `On for ${m >= 60 && m % 60 === 0 ? `${m / 60} hour${m > 60 ? 's' : ''}` : `${m} min`}`;
function towelButton(t, el, withSmall) {
  el.innerHTML = t.on ? `Turn off${withSmall && t.until ? `<small>Goes off by itself at ${esc(clockText(t.until))}</small>` : ''}` : forTime(t.minutes);
  el.classList.toggle('action--gold', !t.on);
  el.classList.toggle('is-pending', s.busy.has('towel'));
  el.setAttribute('aria-disabled', !t.online || !s.flat.occupied ? 'true' : 'false');
}
function towelWord(t) {
  return !t.online ? 'Not responding' : `${t.on ? 'On' : 'Off'}${t.reads != null ? ` · ${deg(Math.round(t.reads))}` : ''}`;
}

function drawHome(f) {
  const lights = f.lights || [];
  const has = { lights: lights.length > 0, heating: Boolean(f.heating), air: Boolean(f.ventilation), towel: Boolean(f.towel_rail) };
  const bottom = has.heating || has.air || has.towel;
  const home = document.querySelector('.page--home');
  home.classList.toggle('no-lights', !has.lights);
  home.classList.toggle('no-bottom', !bottom);
  home.style.gridTemplateRows = has.lights && bottom ? '' : 'minmax(0, 1fr)';
  document.querySelector('.card.lights').hidden = !has.lights;
  $('home-bottom').hidden = !bottom && has.lights;
  $('nothing').hidden = has.lights || bottom;
  document.querySelector('.card.heating').hidden = !has.heating;
  document.querySelector('.card.air').hidden = !has.air;
  document.querySelector('.card.towel').hidden = !has.towel;
  $('home-stack').hidden = !has.air && !has.towel;
  $('home-bottom').className = ['home__bottom', !has.heating ? 'no-heating' : '', has.heating && !has.air && !has.towel ? 'just-heating' : ''].join(' ');
  $('all-off').hidden = lights.length < 2;

  // Lights
  $('tiles').innerHTML = lights.map(lightTile).join('');
  s.fill = !bottom;
  if (has.lights) sizeLights(s.fill);

  // Heating
  const h = f.heating;
  if (h) {
    const target = s.heat ? s.heat.target : h.target;
    const locked = (h.override && h.override.target != null) || !h.online || !f.occupied;
    const t = $('target');
    t.textContent = deg(target);
    t.classList.toggle('is-pending', Boolean(s.heat));
    fit(t);
    for (const b of document.querySelectorAll('[data-action="warmer"],[data-action="cooler"]')) b.setAttribute('aria-disabled', locked ? 'true' : 'false');
    $('heating-status').innerHTML = heatingStatus(f);
  }
  // Fresh air: a boost
  const v = f.ventilation;
  if (v) {
    const { left, purging } = boostButton(v, $('boost'), true);
    const word = airWord(v, left, purging);
    $('air-mode').textContent = word;
    $('air-mode').classList.toggle('is-on', Boolean(left || purging));
  }
  // The towel rail: on for a while
  const tr = f.towel_rail;
  if (tr) {
    $('towel-now').textContent = towelWord(tr);
    $('towel-now').classList.toggle('is-on', Boolean(tr.on));
    towelButton(tr, $('towel'), true);
  }
}

function drawComfort(f) {
  const page = document.querySelector('.page--comfort');
  const tr = f.towel_rail, v = f.ventilation;
  $('comfort-towel').hidden = !tr;
  $('comfort-air').hidden = !v;
  page.classList.toggle('one-top', Boolean(tr) !== Boolean(v));
  page.classList.toggle('no-top', !tr && !v);
  if (tr) {
    $('ct-reads').textContent = tr.reads != null ? `Reads ${deg(Math.round(tr.reads))}` : '';
    const left = tr.until ? Math.max(0, tr.until * 1000 - now().getTime()) : 0;
    $('ct-state').innerHTML = !tr.online ? 'Not responding' : tr.on ? `On<small>${tr.until ? `Turns off by itself at ${esc(clockText(tr.until))}` : 'On until you turn it off'}</small>` : `Off<small>A tap warms it for ${forTime(tr.minutes).replace('On for ', '')}</small>`;
    $('ct-state').classList.toggle('is-on', Boolean(tr.on));
    $('ct-bar').hidden = !tr.until;
    $('ct-bar').firstElementChild.style.width = `${Math.min(100, Math.round(left / (Math.max(tr.minutes, 1) * 60000) * 100))}%`;
    const busyCls = s.busy.has('towel') ? ' is-pending' : '';
    $('ct-buttons').innerHTML = tr.on
      ? `<button type="button" class="action${busyCls}" data-action="towel-more">+${tr.more} min</button><button type="button" class="action${busyCls}" data-action="towel">Turn off</button>`
      : `<button type="button" class="action action--gold${busyCls}" data-action="towel">${forTime(tr.minutes)}</button>`;
  }
  if (v) {
    const { left, purging } = boostButton(v, $('ca-boost'), false);
    $('ca-state').innerHTML = left ? `Boosting<small>Until ${esc(clockText(v.boost_until))}</small>` : purging ? 'Clearing the air<small>By building management, for a few minutes</small>' : esc(airWord(v, left, purging));
    $('ca-state').classList.toggle('is-on', Boolean(left || purging));
    $('ca-bar').hidden = !left;
    $('ca-bar').firstElementChild.style.width = `${Math.min(100, Math.round((left * 60000) / ((v.boost_minutes || 30) * 60000) * 100))}%`;
  }
  // The room's readings: only those it has a sensor for
  const env = f.environment || {};
  const reads = [];
  if (env.temperature != null) reads.push(`<div class="read"><b>${esc(deg(env.temperature))}</b><span>Temperature</span></div>`);
  if (env.humidity != null) reads.push(`<div class="read${env.humidity >= 70 ? ' is-bad' : ''}"><b>${esc(Math.round(env.humidity))}%</b><span>Humidity${env.humidity >= 70 ? ' · open a window' : ''}</span></div>`);
  if (env.co2 != null) {
    const stuffy = env.co2 >= 1200;
    reads.push(`<div class="read ${stuffy ? 'is-bad' : 'is-good'}"><b>${stuffy ? 'Stuffy' : 'Fresh'}</b><span>Air quality${stuffy ? ' · open a window' : ''}</span></div>`);
  }
  $('readings').hidden = !reads.length;
  $('reads').innerHTML = reads.join('');
  $('reads').style.setProperty('--n', String(Math.max(reads.length, 1)));
  // Going away: only for a flat someone lives in
  $('away-card').hidden = !f.occupied;
  const rows = [tr || v ? 'minmax(0, 1fr)' : '', reads.length ? 'minmax(0, 0.8fr)' : '', f.occupied ? 'auto' : ''].filter(Boolean);
  page.style.gridTemplateRows = rows.join(' ') || 'minmax(0, 1fr)';
}

function drawEnergy() {
  const e = s.energy;
  const plot = $('chart');
  if (!e) {
    $('fe-value').textContent = '…';
    $('fw-value').textContent = '…';
    $('fe-note').textContent = $('fw-note').textContent = '';
    plot.innerHTML = '<p>Working out your figures…</p>';
    return;
  }
  if (!e.ok) {
    $('fe-value').textContent = $('fw-value').textContent = '–';
    $('fe-note').textContent = e.error || "Your figures can't be worked out just now.";
    $('fw-note').textContent = '';
    plot.innerHTML = `<p>${esc(e.error || "Your figures can't be worked out just now. Try again in a minute.")}</p>`;
    return;
  }
  const days = e.days || [];
  const today = days[days.length - 1] || {};
  const compare = (mine, avg, what) => {
    if (mine == null || avg == null || !avg) return `Compared with the average flat on your floor once there are figures for both`;
    const diff = Math.round(((mine - avg) / avg) * 100);
    if (Math.abs(diff) < 10) return `About the same as the average flat on your floor`;
    return `<b>${Math.abs(diff)}% ${diff < 0 ? 'less' : 'more'}</b> ${what} than the average flat on your floor`;
  };
  $('fe-value').innerHTML = today.kwh == null ? '–' : `${esc(today.kwh.toFixed(1))}<small>kWh</small>`;
  $('fe-note').innerHTML = compare(today.kwh, e.average && e.average.kwh, 'electricity');
  $('fw-value').innerHTML = today.litres == null ? '–' : `${esc(Math.round(today.litres))}<small>litres</small>`;
  $('fw-note').innerHTML = compare(today.litres, e.average && e.average.litres, 'water');
  // This week (the last 7 days) beside the same days last week
  const thisWeek = days.slice(-7), lastWeek = days.slice(-14, -7);
  const max = Math.max(1, ...thisWeek.map((x) => x.kwh || 0), ...lastWeek.map((x) => x.kwh || 0));
  const top = Math.ceil(max / 2) * 2;
  const W = 640, H = 220, base = H - 30, room = H - 50, bw = 30;
  const name = (iso, i) => (i === thisWeek.length - 1 ? 'Today' : new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' }).format(new Date(`${iso}T12:00:00Z`)));
  let bars = '';
  for (const v of [0, top / 2, top]) {
    const y = base - (v / top) * room;
    bars += `<line x1="30" x2="${W}" y1="${y}" y2="${y}" stroke="var(--grid)"/><text x="22" y="${y + 4}" text-anchor="end" font-size="13" fill="currentColor">${v}</text>`;
  }
  thisWeek.forEach((d, i) => {
    const x = 40 + i * ((W - 60) / 7);
    const last = (lastWeek[i] || {}).kwh || 0, mine = d.kwh || 0;
    bars += `<rect class="bar-last" x="${x}" y="${base - (last / top) * room}" width="${bw}" height="${(last / top) * room}" rx="5"/>`;
    bars += `<rect class="bar-this" x="${x + bw + 4}" y="${base - (mine / top) * room}" width="${bw}" height="${(mine / top) * room}" rx="5"/>`;
    bars += `<text x="${x + bw + 2}" y="${H - 8}" text-anchor="middle" font-size="15" font-weight="${i === thisWeek.length - 1 ? 700 : 500}" fill="currentColor">${name(d.date, i)}</text>`;
  });
  plot.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" font-family="Montserrat" role="img" aria-label="Electricity each day this week and last">${bars}</svg>`;
  // Every chart has its figures as a table too
  $('chart-table').innerHTML = `<caption>Electricity each day, kWh</caption><tr><th>Day</th><th>This week</th><th>Last week</th></tr>`
    + thisWeek.map((d, i) => `<tr><td>${esc(name(d.date, i))}</td><td>${d.kwh ?? '–'}</td><td>${(lastWeek[i] || {}).kwh ?? '–'}</td></tr>`).join('');
}

function drawBuilding(f, shown) {
  const all = [...(f.messages || [])].sort((a, b) => b.from - a.from);
  $('msg-list').innerHTML = all.length ? all.map((m) => {
    const isNew = shown.some((x) => x.id === m.id);
    return `<button type="button" class="msg" data-action="message" data-id="${esc(m.id)}" aria-label="${isNew ? 'New message' : 'Message'}: ${esc(m.text)}">`
      + `<b class="${isNew ? 'is-new' : ''}">${esc(m.text)}</b><time>${esc(sentText(m.from))}</time></button>`;
  }).join('') : '<p>No messages from building management just now.</p>';
  // The students' phone app, where the building has one
  const page = document.querySelector('.page--building');
  page.classList.toggle('no-app', !f.app);
  $('app-card').hidden = !f.app;
  if (f.app && $('app-qr').dataset.for !== f.app) {
    $('app-qr').innerHTML = qrSvg(f.app);
    $('app-qr').dataset.for = f.app;
  }
  const w = f.water;
  const off = w && (w.leak || w.latched || w.valve === 'closed');
  $('water-tile').className = `tile-row${off ? ' tile-row--bad' : ''}`;
  $('water-tile').innerHTML = !w ? '' : `<span class="tile-row__icon">${off ? ICONS.alert : ICONS.drop}</span>`
    + `<span><b>${off ? 'Water off' : 'Water on'}</b><span>${w.leak || w.latched ? 'A leak was found' : off ? 'Turned off by building management' : 'No leaks'}</span></span>`;
  document.querySelector('.building__row').classList.toggle('just-report', !w);
}

s.key = readKey();
s.seen = readSeen();
render();
connect();
// Opened inside the floor's Home Assistant page (a Wall Display opens only those: the floor
// controller's screen_page.py): tell it the screen is here, so it stops trying again
if (window.parent !== window) { try { window.parent.postMessage('luxeia-screen', '*'); } catch { /* fine */ } }
setInterval(render, 15000);  // the clock, the timers' minutes, night and day, back to Home
