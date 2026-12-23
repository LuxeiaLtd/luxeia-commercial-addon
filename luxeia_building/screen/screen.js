// The in-flat screen (docs/apps.md › In-flat screen). Talks only to the floor controller's
// gateway, signed in with this flat's key. Four pages, swiped or chosen from the bar along the
// bottom: Home (lights, heating, fresh air, the towel rail), Comfort (the towel rail's timer, fresh
// air, the room's readings, going away), Energy (today, this week against last) and Building
// (messages, the students' phone app, the water, reporting a problem). Going away takes over the
// whole screen until the tenant is back, or the controls are opened for a while.
//
// Nothing is ever a banner (the owner, 22 December 2026): alerts, the fresh-air nudge and messages
// pop up over the screen until dismissed; an urgent one leaves a red glow round the edge and comes
// back now and then until it's sorted. A new tenancy's screen shows a welcome first: the flat's
// language (cycling until one's chosen), then a short tour.
//
// Set-up: a screen not set up shows a code that facilities type into their app. The key it's given
// is kept on the screen and sent as the live connection's first message, never in an address.

import { LANGS, RTL, locale, setLang, getLang, t, translateStatic } from './i18n.js';

const KEY_STORE = 'luxeia_screen_key';
const SEEN_STORE = 'luxeia_screen_seen';      // messages read on this screen (not personal: the screen's own)
const DISPLAY_STORE = 'luxeia_screen_display';  // this screen's text size and display (the screen's own)
const POPS_STORE = 'luxeia_screen_pops';      // when each pop-up was last dismissed on this screen
const PAIR_POLL_MS = 3000;     // a screen waiting to be set up asks this often
const NO_RESPONSE_MS = 8000;   // a tap that's heard nothing back by then says so
const HEAT_WAIT_MS = 700;      // − and + are sent once the taps pause
const DOWN_SAY_MS = 3000;      // a blip shorter than this isn't worth saying
const TOAST_MS = 5000;
const HOME_AFTER_MS = 120000;  // untouched this long, the screen goes back to Home
const ENERGY_EVERY_MS = 300000;
const CYCLE_MS = 3000;         // the welcome's greeting changes language this often, until one's chosen
const CYCLE_FOR_MS = 60000;    // and settles on English after a minute untouched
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
  globe: P('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3Z"/>'),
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
  reading: '',          // the message open in its pop-up
  pop: '',              // the alert or nudge open in its pop-up (its key)
  popMore: false,       // its "What happens next" shown
  dismissed: {},        // pop-up key → when it was last dismissed on this screen
  page: 'home',
  touched: Date.now(),
  energy: null,         // the floor's answer for the Energy page
  energyAt: 0,
  back: '',             // the day chosen in the going-away sheet (YYYY-MM-DD)
  display: { size: 0, contrast: false, calm: false },  // this screen's own
  welcome: null,        // { step, chosen, cycle, started, timer } while the move-in welcome shows
  welcomed: false,      // finished here (the floor forgets the welcome a moment later)
};

for (const el of document.querySelectorAll('[data-icon]')) el.innerHTML = ICONS[el.dataset.icon] || '';

// --- this screen's text size, contrast and motion; the flat's language -------------------
function readDisplay() {
  try { return { ...s.display, ...JSON.parse(localStorage.getItem(DISPLAY_STORE) || '{}') }; } catch { return s.display; }
}
function applyDisplay() {
  const h = document.documentElement;
  h.dataset.size = String(s.display.size || 0);
  h.classList.toggle('is-contrast', Boolean(s.display.contrast));
  h.classList.toggle('is-calm', Boolean(s.display.calm));
}
const calm = () => s.display.calm || matchMedia('(prefers-reduced-motion: reduce)').matches;
function useLang(code) {
  if (!setLang(code) && document.documentElement.lang) return;
  const h = document.documentElement;
  h.lang = locale();
  // Arabic and Urdu read right to left, but the screen keeps its layout (the owner, 22 December 2026:
  // mirroring flipped the whole screen): each line of text takes its own direction (.rtl-text)
  h.dir = 'ltr';
  h.classList.toggle('rtl-text', RTL.has(getLang()));
  translateStatic(document);
}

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
// A new message pops up over the screen until it's dismissed, important or not (the owner, 21 December
// 2026: a banner pushed the whole screen down); after that it's on the Building page only
function shownMessages() {
  return ((s.flat && s.flat.messages) || []).filter((m) => !s.seen.has(m.id));
}
function clockText(sec) {
  try {
    const out = new Intl.DateTimeFormat(locale(), { hour: 'numeric', minute: '2-digit', hourCycle: getLang() === 'en' ? 'h12' : 'h23', timeZone: s.tz }).format(new Date(sec * 1000));
    return getLang() === 'en' ? out.replace(/\s/g, '').toLowerCase() : out;
  } catch { return ''; }
}
function sentText(sec) {
  try {
    const day = new Intl.DateTimeFormat(locale(), { weekday: 'long', day: 'numeric', month: 'long', timeZone: s.tz }).format(new Date(sec * 1000)).replace(',', '');
    return t('Sent {time}, {day}', { time: clockText(sec), day });
  } catch { return ''; }
}
function openMessage(id) {
  const all = (s.flat && s.flat.messages) || [];
  const m = all.find((x) => x.id === id) || shownMessages()[0];
  if (!m) { closeMessage(); return; }
  s.reading = m.id;
  $('message-kind').textContent = m.level === 'important' ? t('Important') : t('Message');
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

// --- pop-ups: alerts and the fresh-air nudge (never a banner) -------------------------
function readPops() {
  try { return JSON.parse(localStorage.getItem(POPS_STORE) || '{}') || {}; } catch { return {}; }
}
function savePops() {
  try { localStorage.setItem(POPS_STORE, JSON.stringify(s.dismissed)); } catch { /* this visit only */ }
}
// What's waiting to pop up: the flat's alerts for its tenant (urgent first), then the nudge
function popItems(f) {
  const out = [...(f.alerts || [])].sort((a, b) => (b.level === 'red') - (a.level === 'red'))
    .map((a) => ({ key: `${a.id}:${Math.round(a.since || 0)}`, kind: 'alert', ...a }));
  for (const p of f.prompts || []) out.push({ key: `${p.id}:${Math.round(p.since || 0)}`, kind: 'prompt', level: 'amber', ...p });
  return out;
}
// Due: never dismissed here, or dismissed longer ago than the building says to wait (red every 20
// minutes, amber at most hourly: Settings › Screens)
function popDue(item, f) {
  const at = s.dismissed[item.key];
  if (!at) return true;
  const again = ((f.again || {})[item.level === 'red' ? 'red' : 'amber'] || (item.level === 'red' ? 20 : 60)) * 60000;
  return Date.now() - at >= again;
}
// What each pop-up says, and does
function popContent(item, f) {
  const v = f.ventilation;
  const boost = v && v.online && !v.override ? { label: t('Boost for {m} min', { m: v.boost_minutes || 30 }), act: 'pop-boost' } : null;
  if (item.kind === 'prompt') {
    return { level: 'amber', kind: t('Fresh air'),
      title: item.why === 'damp' ? t('The air is damp') : t("The air's getting stale"),
      text: v ? t('Boost the fresh air for 30 minutes, or open a window for a few minutes. Fresh air helps you sleep and keeps damp away.')
        : t('Open a window for a few minutes. Fresh air helps you sleep and keeps damp away.'),
      main: boost, other: { label: t('Not now'), act: 'pop-close' } };
  }
  const red = item.level === 'red';
  const when = item.since ? clockText(item.since) : '';
  const kind = `${red ? t('Urgent') : t('For your information')}${when ? ` · ${when}` : ''}`;
  const C = {
    leak: item.valve === false
      ? { title: t('Water under your shower'), text: t('Building management have been told and are on their way.'),
        steps: [t("Turn the shower off and don't run any taps."), t('Mop up what you can with a towel.'), t("If water keeps coming, turn it off at your flat's stopcock.")],
        more: t('Building management will check the flat and make it safe. You don\'t need to do anything else.') }
      : { title: t('Water under your shower'), text: t('The water to your flat has been turned off to stop a leak. Building management know and are on their way.'),
        steps: [t("Turn the shower off and don't run any taps."), t('Mop up what you can with a towel.'), t('Leave the bathroom door open so it dries.')],
        more: t('Building management will check the flat and turn the water back on once it\'s dry. You don\'t need to do anything else.') },
    water_off: { title: t('Your water is off'), text: t("The water to your flat is turned off. Building management know and will turn it back on once it's safe.") },
    damp: { title: t('Your flat is damp'), text: t('The air has been damp for hours. Boost the fresh air or open a window for a while.'), main: boost },
    heating_offline: { title: t("Your heating isn't responding"), text: t('Building management have been told.') },
    water_running: { title: t('Water has been running for a while'), text: t('Check no tap or shower is left on. Building management have been told.') },
  }[item.id] || { title: t(item.text), text: '' };
  return { level: red ? 'red' : 'amber', kind, ...C, other: C.more ? { label: t('What happens next'), act: 'pop-more' } : (C.main ? { label: t('Not now'), act: 'pop-close' } : null),
    main: C.main || { label: t('Got it'), act: 'pop-close' } };
}
function openPop(item, f) {
  const c = popContent(item, f);
  s.pop = item.key;
  $('pop-kind').textContent = c.kind;
  $('pop-kind').className = `sheet__kind is-${c.level}`;
  $('pop-title').textContent = c.title;
  $('pop-text').textContent = s.popMore && c.more ? c.more : c.text;
  $('pop-text').hidden = !(s.popMore && c.more ? c.more : c.text);
  $('pop-steps').innerHTML = (c.steps || []).map((x) => `<li>${esc(x)}</li>`).join('');
  $('pop-steps').hidden = !(c.steps || []).length || (s.popMore && c.more);
  const other = s.popMore ? null : c.other;
  $('pop-other').hidden = !other;
  if (other) { $('pop-other').textContent = other.label; $('pop-other').dataset.action = other.act; }
  $('pop-main').textContent = c.main.label;
  $('pop-main').dataset.action = c.main.act;
  $('pop-main').classList.toggle('is-pending', s.busy.has('boost') && c.main.act === 'pop-boost');
  $('pop').hidden = false;
}
function closePop() {
  if (s.pop) { s.dismissed[s.pop] = Date.now(); savePops(); }
  s.pop = '';
  s.popMore = false;
  $('pop').hidden = true;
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
      // The floor has newer screen files (an update): load them, at most once a minute
      const mine = (document.querySelector('meta[name="luxeia-build"]') || {}).content;
      // Its version and build, small, on the Building page (the owner, 23 December 2026)
      const ver = (document.querySelector('meta[name="luxeia-version"]') || {}).content;
      if ($('screen-version')) $('screen-version').textContent = `v${ver || '–'} · ${(mine || '–').slice(0, 6)}${msg.floor ? ` · floor ${msg.floor}` : ''}`;
      if (msg.build && mine && msg.build !== mine) {
        const last = Number(sessionStorage.getItem('luxeia_reloaded') || 0);
        if (Date.now() - last > 60000) { sessionStorage.setItem('luxeia_reloaded', String(Date.now())); location.reload(); return; }
      }
      s.conn = 'open';
      s.retry = 1000;
      clock(msg);
      if (s.page === 'energy') askEnergy(true);
    } else if (msg.type === 'flat') {
      clock(msg);
      s.flat = msg.flat;
      // The flat's language, as its screen or the tenant's phone last set it
      if (!s.welcome || s.welcome.chosen) useLang(s.flat.language || 'en');
      settle();
    } else if (msg.type === 'result' || msg.type === 'energy') {
      const done = s.waiting.get(msg.id);
      if (done) { s.waiting.delete(msg.id); done(msg); }
    }
    render();
  };
  ws.onclose = (e) => {
    if (s.ws !== ws) return;
    for (const done of s.waiting.values()) done({ ok: false, error: t("Can't reach the building's system right now. Try again in a moment.") });
    s.waiting.clear();
    if (e.code === 4003) return refuse('not-set-up');
    if (e.code === 4001) return refuse('replaced');
    if (s.conn !== 'down') { s.conn = 'down'; s.downSince = Date.now(); }
    setTimeout(connect, s.retry);
    s.retry = Math.min(s.retry * 2, 15000);
    setTimeout(render, DOWN_SAY_MS);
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
      resolve({ ok: false, error: t("Can't reach the building's system right now. Try again in a moment.") });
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
  const el = $('toast');
  el.textContent = t(text);
  el.classList.add('is-shown');
  clearTimeout(s.toastTimer);
  s.toastTimer = setTimeout(() => el.classList.remove('is-shown'), TOAST_MS);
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
      toast(t('No response from {name}. It may be switched off at the wall.', { name: light.name }));
      render();
    }
  }, NO_RESPONSE_MS);
  s.lights.set(c, p);
  return p;
}

async function tapLight(c) {
  const light = s.flat.lights[c];
  if (light.on === null) {
    toast(t("{name} isn't responding. Check it's switched on at the wall.", { name: light.name }));
    return;
  }
  const p = setLight(c, !light.on);
  render();
  const r = await send('lights.set', { circuit: c, on: p.want });
  if (!r.ok && s.lights.get(c) === p) {
    clearTimeout(p.timer);
    s.lights.delete(c);
    toast(r.error || t('No response from {name}. It may be switched off at the wall.', { name: light.name }));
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
    toast(r.error || "Some lights didn't respond. They may be switched off at the wall.");
    render();
  }
}

function heatAllowed() {
  const h = s.flat.heating;
  if (!h) return false;
  if (h.override && h.override.target != null) { toast('The heating is set by building management.'); return false; }
  if (!s.flat.occupied && !s.flat.manual) { toast('While the flat is empty, the building sets the heating.'); return false; }
  if (!h.online) { toast("The heating isn't responding. Building management have been told."); return false; }
  return true;
}

function nudgeHeat(dir) {
  if (!heatAllowed()) return;
  const h = s.flat.heating;
  const from = s.heat ? s.heat.target : h.target;
  const next = Math.round((from + dir * h.step) * 100) / 100;
  if (next < h.min || next > h.max) {
    toast(t('The heating can be set between {low} and {high}.', { low: deg(h.min), high: deg(h.max) }));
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

function tapBoost(done) {
  const v = s.flat.ventilation;
  if (!v) return;
  if (v.override) { toast('The ventilation is set by building management.'); return; }
  if (!v.online) { toast("The ventilation isn't responding. Building management have been told."); return; }
  if (v.purge_until && v.mode === 'purge') { toast('Building management are clearing the air for a few minutes. Boost works again after.'); return; }
  busy('boost', v.boost_until || v.shower ? 'ventilation.cancel_boost' : 'ventilation.boost', {}, done);
}

function tapTowel(more) {
  const tr = s.flat.towel_rail;
  if (!tr) return;
  if (!tr.online) { toast("The towel rail isn't responding. Building management have been told."); return; }
  if (!s.flat.occupied && !s.flat.manual) { toast('While the flat is empty, the towel rail is kept off.'); return; }
  busy('towel', more ? 'towel_rail.more' : tr.on ? 'towel_rail.off' : 'towel_rail.on', {});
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
  try { return new Intl.DateTimeFormat(locale(), { ...(weekday ? { weekday: 'long' } : {}), day: 'numeric', month: 'long', timeZone: 'UTC' }).format(new Date(`${iso}T12:00:00Z`)).replace(',', ''); } catch { return iso; }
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
    .map(([what, name, icon]) => `<button type="button" class="choice" data-action="report" data-what="${what}"><span data-icon="${icon}">${ICONS[icon]}</span>${esc(t(name))}</button>`).join('');
  $('report').hidden = false;
}

// Language and display: the flat's language (its screen and the tenant's phone share it), and this
// screen's own text size, contrast and motion
function openDisplay() {
  drawDisplay();
  $('display').hidden = false;
}
function drawDisplay() {
  const lang = getLang();
  $('lang-grid').innerHTML = LANGS.map(([code, name]) => `<button type="button" class="opt${code === lang ? ' is-on' : ''}" data-action="lang" data-lang="${code}" lang="${code}" aria-pressed="${code === lang}">${esc(name)}</button>`).join('');
  const opt = (act, val, on, label, cls = '') => `<button type="button" class="opt${on ? ' is-on' : ''}${cls}" data-action="${act}" data-value="${val}" aria-pressed="${on}">${esc(t(label))}</button>`;
  $('size-grid').innerHTML = [opt('size', 0, !s.display.size, 'Standard'), opt('size', 1, s.display.size === 1, 'Larger', ' opt--l'), opt('size', 2, s.display.size === 2, 'Largest', ' opt--xl')].join('');
  $('look-grid').innerHTML = [opt('contrast', 1, s.display.contrast, 'High contrast'), opt('calm', 1, s.display.calm, 'Less motion')].join('');
}
function chooseLang(code) {
  useLang(code);
  if (s.welcome) { s.welcome.chosen = code; stopCycle(); }
  send('language.set', { language: code });
  render();
}
function saveDisplay() {
  try { localStorage.setItem(DISPLAY_STORE, JSON.stringify(s.display)); } catch { /* this visit only */ }
  applyDisplay();
  render();
}

function closeSheets() {
  $('report').hidden = true;
  $('away-sheet').hidden = true;
  $('display').hidden = true;
}

// --- the move-in welcome (the owner, 22 December 2026) ----------------------------------
// A new tenancy's screen: hello (by first name, where facilities gave one) and the flat's language,
// the greeting cycling through the languages until one's chosen; then a short tour, each step
// lighting up what it's about. Done or skipped, the floor forgets it.
const TOUR = [
  { target: '.card.lights', title: 'Tap a light to switch it', text: 'Your wall switches work too. All off switches every light off at once, handy when you go out.', label: 'Your lights' },
  { target: '.card.heating', title: 'Your heating', text: 'Tap − or + to choose your temperature. The building keeps your flat there.', label: 'Heating' },
  { target: '.card.air', title: 'Fresh air', text: 'Boost clears steam and smells quickly. It also boosts by itself after a shower.', label: 'Fresh air' },
  { target: '[data-tab="building"]', title: 'Your flat on your phone', text: 'The Building page has messages from building management, your phone app and Report a problem.', label: 'Building' },
];
function startWelcome() {
  s.welcome = { step: 0, chosen: '', cycle: 0, started: Date.now(), timer: null };
  if (!calm()) s.welcome.timer = setInterval(cycle, CYCLE_MS);
}
function cycle() {
  const w = s.welcome;
  if (!w || w.chosen || w.step) return stopCycle();
  if (Date.now() - w.started >= CYCLE_FOR_MS) { w.cycle = 0; stopCycle(); drawWelcome(); return; }
  w.cycle = (w.cycle + 1) % LANGS.length;
  drawWelcome();
}
function stopCycle() {
  if (s.welcome && s.welcome.timer) { clearInterval(s.welcome.timer); s.welcome.timer = null; }
}
function tourSteps() {
  return TOUR.filter((x) => { const el = document.querySelector(x.target); return el && !el.hidden && el.offsetParent !== null; });
}
function drawWelcome() {
  const w = s.welcome;
  const f = s.flat;
  if (!w || !f) return;
  const steps = tourSteps();
  const total = steps.length + 1;
  const dots = (i) => Array.from({ length: total }, (_, n) => `<i class="${n === i ? 'is-on' : ''}"></i>`).join('');
  if (!w.step) {
    // Before a language is chosen the greeting shows in each in turn, with its button lit
    const shown = w.chosen || (w.timer ? LANGS[w.cycle][0] : getLang());
    const name = (f.welcome && f.welcome.name) || '';
    $('wl-kind').textContent = t('Welcome to your new home', {}, shown);
    $('wl-hello').textContent = name ? t('Hello {name}', { name }, shown) : t('Welcome', {}, shown);
    $('wl-text').textContent = t('This screen runs your flat: the lights, the heating, fresh air and more. First, which language would you like?', {}, shown);
    // Written in its own direction, but always lined up on the left while it cycles (the owner, 22
    // December 2026: the text jumped from side to side with Arabic and Urdu)
    for (const el of [$('wl-kind'), $('wl-hello'), $('wl-text')]) { el.lang = shown; el.dir = RTL.has(shown) ? 'rtl' : 'ltr'; el.style.textAlign = 'left'; }
    $('wl-langs').innerHTML = LANGS.map(([code, nm]) => `<button type="button" class="opt${code === shown ? ' is-on' : ''}" data-action="wl-lang" data-lang="${code}" lang="${code}" aria-pressed="${code === (w.chosen || '')}">${esc(nm)}</button>`).join('');
    $('wl-langs').hidden = false;
    $('wl-dots').innerHTML = dots(0);
    $('wl-next').textContent = t('Next');
    $('wl-skip').hidden = true;
    $('welcome').hidden = false;
    $('welcome').classList.remove('is-tour');
    $('spot').hidden = true;
    return;
  }
  // The tour: the page it's about, what it's about lit up, and its words beside it
  if (s.page !== (w.step === steps.length ? s.page : 'home')) s.page = 'home';
  const st = steps[w.step - 1];
  $('welcome').classList.add('is-tour');
  $('wl-kind').textContent = t('{n} of {all} · {what}', { n: w.step + 1, all: total, what: t(st.label) });
  $('wl-hello').textContent = t(st.title);
  $('wl-text').textContent = t(st.text);
  for (const el of [$('wl-kind'), $('wl-hello'), $('wl-text')]) { el.lang = locale(); el.dir = ''; el.style.textAlign = ''; }
  $('wl-langs').hidden = true;
  $('wl-dots').innerHTML = dots(w.step);
  $('wl-next').textContent = w.step === steps.length ? t('Done') : t('Next');
  $('wl-skip').hidden = w.step === steps.length;
  $('wl-skip').textContent = t('Skip');
  $('welcome').hidden = false;
  requestAnimationFrame(() => placeSpot(st.target));
}
function placeSpot(sel) {
  const el = document.querySelector(sel);
  const spot = $('spot');
  if (!el) { spot.hidden = true; return; }
  const r = el.getBoundingClientRect();
  const pad = 6;
  Object.assign(spot.style, { left: `${r.left - pad}px`, top: `${r.top - pad}px`, width: `${r.width + pad * 2}px`, height: `${r.height + pad * 2}px` });
  spot.hidden = false;
  // The words go wherever there's most room: below what's lit, else above it
  const box = $('welcome-box');
  const below = innerHeight - r.bottom, above = r.top;
  box.style.top = below >= above ? `${Math.min(r.bottom + 16, innerHeight - box.offsetHeight - 8)}px` : `${Math.max(8, r.top - box.offsetHeight - 16)}px`;
}
function nextWelcome() {
  const w = s.welcome;
  if (!w) return;
  if (!w.step && !w.chosen) { w.chosen = getLang(); stopCycle(); send('language.set', { language: w.chosen }); }
  if (w.step >= tourSteps().length) return finishWelcome();
  w.step += 1;
  drawWelcome();
}
function finishWelcome() {
  stopCycle();
  s.welcome = null;
  s.welcomed = true;
  $('welcome').hidden = true;
  $('spot').hidden = true;
  $('welcome-box').style.top = '';
  send('welcome.done', {});
  render();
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
  if (!swipe || s.welcome) return;
  const dx = e.clientX - swipe.x, dy = e.clientY - swipe.y;
  swipe = null;
  if (Math.abs(dx) < 60 || Math.abs(dx) < Math.abs(dy) * 1.4) return;
  const i = PAGES.indexOf(s.page) + (dx < 0 ? 1 : -1);
  if (i >= 0 && i < PAGES.length) show(PAGES[i]);
});
document.addEventListener('pointerdown', () => {
  s.touched = Date.now();
  // Any touch on the welcome stops its greeting cycling, on the language showing
  if (s.welcome && s.welcome.timer) { stopCycle(); drawWelcome(); }
}, true);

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
  if (tab && s.flat && !s.welcome) { show(tab.dataset.tab); return; }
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
  } else if (a === 'pop-close') { closePop(); render(); }
  else if (a === 'pop-more') { s.popMore = true; render(); }
  else if (a === 'pop-boost') tapBoost(() => { closePop(); toast('Boosting the fresh air.'); });
  else if (a === 'light') tapLight(Number(el.dataset.circuit));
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
  else if (a === 'display-open') openDisplay();
  else if (a === 'lang') { chooseLang(el.dataset.lang); drawDisplay(); }
  else if (a === 'size') { s.display.size = Number(el.dataset.value); saveDisplay(); drawDisplay(); }
  else if (a === 'contrast') { s.display.contrast = !s.display.contrast; saveDisplay(); drawDisplay(); }
  else if (a === 'calm') { s.display.calm = !s.display.calm; saveDisplay(); drawDisplay(); }
  else if (a === 'wl-lang') { chooseLang(el.dataset.lang); drawWelcome(); }
  else if (a === 'wl-next') nextWelcome();
  else if (a === 'wl-skip') finishWelcome();
  else if (a === 'sheet-close') closeSheets();
});

// --- drawing ---------------------------------------------------------------------
function now() { return new Date(Date.now() + s.offset); }

function timeText(d) {
  try {
    const out = new Intl.DateTimeFormat(locale(), { hour: 'numeric', minute: '2-digit', hourCycle: getLang() === 'en' ? 'h12' : 'h23', timeZone: s.tz }).format(d);
    return getLang() === 'en' ? out.replace(/\s/g, '').toLowerCase() : out;
  } catch { return ''; }
}

function dayText(d) {
  try {
    return new Intl.DateTimeFormat(locale(), { weekday: 'long', day: 'numeric', month: 'long', timeZone: s.tz }).format(d).replace(',', '');
  } catch { return ''; }
}

function hourHere(d) {
  try { return Number(new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: s.tz }).format(d)) % 24; } catch { return d.getHours(); }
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
// The space for the page changes (the fonts arrive, the text size changes): the light tiles are sized again
if (window.ResizeObserver) {
  new ResizeObserver(() => { if (s.flat && s.page === 'home' && $('tiles').children.length) sizeLights(s.fill); }).observe($('pages'));
}
// Sizes that fit are measured again once the fonts arrive, as they're wider than the stand-in
if (document.fonts) document.fonts.addEventListener('loadingdone', () => render());

function notice(title, text) {
  $('app').hidden = true;
  $('away').hidden = true;
  $('notice').hidden = false;
  $('notice-title').textContent = t(title);
  $('notice-text').textContent = text ? t(text) : '';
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
  const share = portrait ? 0.5 : 0.46;
  // What the cards below need at the least: each quick card its heading and button, the heating
  // its − and +, so nothing squeezes them into each other
  const quick = [...document.querySelectorAll('#home-stack .card')].filter((c) => !c.hidden);
  const one = (c) => {
    const q = getComputedStyle(c);
    return parseFloat(q.paddingTop) + parseFloat(q.paddingBottom) + parseFloat(q.rowGap || 0)
      + c.querySelector('.card__head').offsetHeight + parseFloat(getComputedStyle(c.querySelector('.action')).minHeight);
  };
  const gapPx = parseFloat(getComputedStyle($('home-bottom')).rowGap || 0);
  const stackMin = quick.reduce((tot, c) => tot + one(c), 0) + gapPx * Math.max(0, quick.length - 1);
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
  // Squares, unless that leaves them too small to read (the smallest screen at the largest text):
  // then as wide as they can be, and only as tall as there's room for
  const tooSmall = best.sq < 64;
  g.style.setProperty('--sq', `${Math.max(best.sq, 40)}px`);
  g.style.setProperty('--sqw', `${tooSmall ? widthOnly : Math.max(best.sq, 40)}px`);
  g.style.setProperty('--cols', best.cols);
  g.style.setProperty('--tg', `${gap}px`);
  // Squares that don't fill the width start from the left, in line with the card's heading (the owner, 21 December 2026)
  g.style.setProperty('--jc', !tooSmall && best.sq < widthOnly - 1 ? 'start' : 'space-between');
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
      notice('Set up this screen', 'In the facilities app, open this flat, choose Set up its screen and type this code. Or scan the square with a phone.');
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
    return s.conn === 'down' && Date.now() - s.downSince >= DOWN_SAY_MS
      ? notice("Can't reach the building's system", 'Trying again…')
      : notice('Opening…', '');
  }
  $('notice').hidden = true;
  $('app').hidden = false;
  if (s.page !== 'home' && Date.now() - s.touched > HOME_AFTER_MS && !s.welcome) s.page = 'home';

  const d = now();
  const flatName = /^flat\b/i.test(f.flat) ? f.flat : t('Flat {flat}', { flat: f.flat });
  $('flat-name').textContent = flatName;
  $('time').textContent = timeText(d);
  // An empty flat's screen still works (staff use it there): it just says the flat is empty
  $('day').textContent = f.occupied ? dayText(d) : `${dayText(d)} · ${t('Empty flat')}`;
  // The top bar's chip: the connection when it's gone (never a banner), back to away while the
  // controls are open, else the room's temperature
  const env = f.environment || {};
  const down = s.conn === 'down' && Date.now() - s.downSince >= DOWN_SAY_MS;
  const chip = $('env');
  chip.className = `chip${down ? ' chip--warn' : f.away && f.away.controls_until ? ' chip--gold' : ''}`;
  if (down) {
    chip.innerHTML = `<span data-icon="offline">${ICONS.offline}</span>${esc(t('Reconnecting…'))}`;
    chip.setAttribute('aria-label', t("Can't reach the building's system. Trying again… The wall switches still work."));
    chip.removeAttribute('data-action');
  } else if (f.away && f.away.controls_until) {
    chip.innerHTML = `<span data-icon="bag">${ICONS.bag}</span>${esc(t('Back to away'))}`;
    chip.setAttribute('aria-label', t('Still away until {day}. Back to the away settings at {time}', { day: dayWords(f.away.back), time: clockText(f.away.controls_until) }));
    chip.dataset.action = 'away-resume';
  } else {
    chip.innerHTML = env.temperature == null ? '' : `<span data-icon="heat">${ICONS.heat}</span>${esc(deg(env.temperature))}`
      + (env.humidity == null ? '' : `<small>· ${esc(Math.round(env.humidity))}%</small>`);
    chip.setAttribute('aria-label', t('Inside your flat'));
    chip.removeAttribute('data-action');
  }

  // Going away takes over the whole screen, unless the controls are open for a while
  const away = f.away && !f.away.controls_until;
  $('away').hidden = !away;
  if (away) {
    $('away-flat').textContent = flatName;
    $('away-day').textContent = dayText(d);
    $('away-time').textContent = timeText(d);
    $('away-back').textContent = t('Back on {day}', { day: dayWords(f.away.back) });
    fit($('away-back'), 18);
    for (const b of $('away').querySelectorAll('.action')) b.classList.toggle('is-pending', s.busy.has('away'));
  }

  // The move-in welcome comes first, once for each new tenancy
  if (f.welcome && !s.welcome && !s.welcomed && !away) startWelcome();
  if (!f.welcome) s.welcomed = false;
  if (s.welcome && !f.welcome) { stopCycle(); s.welcome = null; $('welcome').hidden = true; $('spot').hidden = true; }

  // Pop-ups, one at a time: urgent alerts, then messages, then the rest and the fresh-air nudge.
  // An urgent one dismissed leaves the screen's edge glowing red and comes back until it's sorted
  const items = popItems(f);
  const live = new Set(items.map((x) => x.key));
  for (const k of Object.keys(s.dismissed)) if (!live.has(k)) delete s.dismissed[k];
  if (s.pop && !live.has(s.pop)) { s.pop = ''; s.popMore = false; $('pop').hidden = true; }
  const msgs = shownMessages();
  if (s.reading && !((f.messages || []).some((x) => x.id === s.reading))) closeMessage();  // it ended while open
  const blocked = Boolean(s.welcome) || away || !$('report').hidden || !$('away-sheet').hidden || !$('display').hidden;
  const due = items.filter((x) => popDue(x, f));
  const urgent = due.filter((x) => x.level === 'red');
  if (s.pop) openPop(items.find((x) => x.key === s.pop), f);
  else if (!blocked && !s.reading) {
    const next = urgent[0] || (msgs.length ? null : due[0]);
    if (next) openPop(next, f);
    else if (msgs.length) openMessage(msgs[0].id);
  }
  // One that arrives while another's open: Next message
  if (s.reading) $('msg-next').hidden = !msgs.some((x) => x.id !== s.reading);
  $('glow').hidden = !items.some((x) => x.level === 'red') || Boolean(s.pop && items.find((x) => x.key === s.pop && x.level === 'red'));

  // The page shown, and the bar
  for (const p of document.querySelectorAll('.page')) p.hidden = p.dataset.page !== s.page;
  for (const tb of document.querySelectorAll('.tab')) {
    const cur = tb.dataset.tab === s.page;
    tb.classList.toggle('is-current', cur);
    tb.setAttribute('aria-current', cur ? 'page' : 'false');
    const name = tb.querySelector('.tab__name').textContent;
    tb.setAttribute('aria-label', tb.dataset.tab === 'building' && msgs.length ? t('{page}, {n} new messages', { page: name, n: msgs.length }) : name);
  }
  $('tab-dot').hidden = !msgs.length;
  $('lang-btn').setAttribute('aria-label', t('Language and display'));

  if (s.page === 'home') drawHome(f);
  else if (s.page === 'comfort') drawComfort(f);
  else if (s.page === 'energy') { drawEnergy(f); askEnergy(false); }
  else drawBuilding(f, msgs);
  if (s.welcome) drawWelcome();
}

function lightTile(l) {
  const p = s.lights.get(l.circuit);
  const on = p ? p.want : l.on;
  const offline = l.on === null && !p;
  const state = offline ? t('Not responding') : p ? (p.want ? t('Turning on…') : t('Turning off…')) : on ? t('On') : t('Off');
  const cls = ['tile', on && !offline ? 'is-on' : '', offline ? 'is-offline' : '', p ? 'is-pending' : ''].join(' ');
  return `<button type="button" class="${cls}" data-action="light" data-circuit="${l.circuit}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${esc(l.name)}, ${esc(state.replace('…', ''))}">`
    + `<span class="tile__bulb">${ICONS.light}</span><span><span class="tile__name">${esc(l.name)}</span><span class="tile__state">${esc(state)}</span></span></button>`;
}

function heatingStatus(f) {
  const h = f.heating;
  const target = s.heat ? s.heat.target : h.target;
  if (!h.online) return esc(t("The heating isn't responding"));
  if (h.override && h.override.target != null) return esc(t('Set by building management'));
  if (!f.occupied && !f.manual) return esc(h.current != null ? t('Room {deg} · set for an empty flat', { deg: deg(h.current) }) : t('Set for an empty flat'));
  if (s.heat) return esc(s.heat.sending || !s.heat.timer ? t('Setting…') : t('Set to {deg}', { deg: deg(target) }));
  let out;
  if (h.current != null && h.heating) out = `<span class="warm">${esc(t('Warming up'))}</span> · ${esc(t('room {deg}', { deg: deg(h.current) }))}`;
  else if (h.current != null) out = esc(Math.abs(h.current - target) <= 0.5 ? t('Room {deg} · just right', { deg: deg(h.current) }) : t('Room {deg}', { deg: deg(h.current) }));
  else out = '';
  if (h.override && h.override.max != null) out += `${out ? ' · ' : ''}${esc(t('up to {deg}', { deg: deg(h.override.max) }))}`;
  return out;
}

function boostButton(v, el, withSmall) {
  const left = v.boost_until ? Math.max(1, Math.ceil((v.boost_until * 1000 - now().getTime()) / 60000)) : 0;
  const purging = Boolean(v.purge_until) && v.mode === 'purge';
  if (v.shower && !left) el.innerHTML = esc(t('Boosting · Stop'));
  else el.innerHTML = left ? `${esc(t('Stop the boost'))}${withSmall ? `<small>${esc(t('Ends by itself at {time}', { time: clockText(v.boost_until) }))}</small>` : ''}` : esc(t('Boost for {m} min', { m: v.boost_minutes || 30 }));
  el.classList.toggle('action--gold', !left && !v.shower);
  el.classList.toggle('is-pending', s.busy.has('boost'));
  el.setAttribute('aria-disabled', !v.online || v.override || purging ? 'true' : 'false');
  return { left, purging };
}
function airWord(v, left, purging) {
  return !v.online ? t('Not responding') : v.override ? t('Building management') : purging ? t('Clearing the air') : left ? t('Boosting') : v.shower ? t('After a shower') : t('Normal');
}
const durText = (m) => (m >= 60 && m % 60 === 0 ? (m === 60 ? t('1 hour') : t('{n} hours', { n: m / 60 })) : t('{n} min', { n: m }));
const forTime = (m) => t('On for {time}', { time: durText(m) });
function towelButton(tr, el, withSmall) {
  el.innerHTML = tr.on ? `${esc(t('Turn off'))}${withSmall && tr.until ? `<small>${esc(t('Goes off by itself at {time}', { time: clockText(tr.until) }))}</small>` : ''}` : esc(forTime(tr.minutes));
  el.classList.toggle('action--gold', !tr.on);
  el.classList.toggle('is-pending', s.busy.has('towel'));
  el.setAttribute('aria-disabled', !tr.online || (!s.flat.occupied && !s.flat.manual) ? 'true' : 'false');
}
function towelWord(tr) {
  return !tr.online ? t('Not responding') : `${tr.on ? t('On') : t('Off')}${tr.reads != null ? ` · ${deg(Math.round(tr.reads))}` : ''}`;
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
    const locked = (h.override && h.override.target != null) || !h.online || (!f.occupied && !f.manual);
    const el = $('target');
    el.textContent = deg(target);
    el.classList.toggle('is-pending', Boolean(s.heat));
    fit(el);
    for (const b of document.querySelectorAll('[data-action="warmer"],[data-action="cooler"]')) b.setAttribute('aria-disabled', locked ? 'true' : 'false');
    $('heating-status').innerHTML = heatingStatus(f);
  }
  // Fresh air: a boost (or the shower's, stopped from here)
  const v = f.ventilation;
  if (v) {
    const { left, purging } = boostButton(v, $('boost'), true);
    const word = airWord(v, left, purging);
    $('air-mode').textContent = word;
    $('air-mode').classList.toggle('is-on', Boolean(left || purging || v.shower));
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
    $('ct-reads').textContent = tr.reads != null ? t('Reads {deg}', { deg: deg(Math.round(tr.reads)) }) : '';
    const left = tr.until ? Math.max(0, tr.until * 1000 - now().getTime()) : 0;
    $('ct-state').innerHTML = !tr.online ? esc(t('Not responding')) : tr.on
      ? `${esc(t('On'))}<small>${esc(tr.until ? t('Turns off by itself at {time}', { time: clockText(tr.until) }) : t('On until you turn it off'))}</small>`
      : `${esc(t('Off'))}<small>${esc(t('A tap warms it for {time}', { time: durText(tr.minutes) }))}</small>`;
    $('ct-state').classList.toggle('is-on', Boolean(tr.on));
    $('ct-bar').hidden = !tr.until;
    $('ct-bar').firstElementChild.style.width = `${Math.min(100, Math.round(left / (Math.max(tr.minutes, 1) * 60000) * 100))}%`;
    const busyCls = s.busy.has('towel') ? ' is-pending' : '';
    $('ct-buttons').innerHTML = tr.on
      ? `<button type="button" class="action${busyCls}" data-action="towel-more">+${tr.more} min</button><button type="button" class="action${busyCls}" data-action="towel">${esc(t('Turn off'))}</button>`
      : `<button type="button" class="action action--gold${busyCls}" data-action="towel">${esc(forTime(tr.minutes))}</button>`;
  }
  if (v) {
    const { left, purging } = boostButton(v, $('ca-boost'), false);
    $('ca-state').innerHTML = left ? `${esc(t('Boosting'))}<small>${esc(t('Until {time}', { time: clockText(v.boost_until) }))}</small>`
      : purging ? `${esc(t('Clearing the air'))}<small>${esc(t('By building management, for a few minutes'))}</small>`
        : v.shower ? `${esc(t('Boosting'))}<small>${esc(t('After a shower, until the air is dry'))}</small>` : esc(airWord(v, left, purging));
    $('ca-state').classList.toggle('is-on', Boolean(left || purging || v.shower));
    $('ca-bar').hidden = !left;
    $('ca-bar').firstElementChild.style.width = `${Math.min(100, Math.round((left * 60000) / ((v.boost_minutes || 30) * 60000) * 100))}%`;
  }
  // The room's readings: only those it has a sensor for
  const env = f.environment || {};
  const reads = [];
  if (env.temperature != null) reads.push(`<div class="read"><b>${esc(deg(env.temperature))}</b><span>${esc(t('Temperature'))}</span></div>`);
  if (env.humidity != null) reads.push(`<div class="read${env.humidity >= 70 ? ' is-bad' : ''}"><b>${esc(Math.round(env.humidity))}%</b><span>${esc(t('Humidity'))}${env.humidity >= 70 ? ` · ${esc(t('open a window'))}` : ''}</span></div>`);
  if (env.co2 != null) {
    const stuffy = env.co2 >= 1200;
    reads.push(`<div class="read ${stuffy ? 'is-bad' : 'is-good'}"><b>${esc(stuffy ? t('Stuffy') : t('Fresh'))}</b><span>${esc(t('Air quality'))}${stuffy ? ` · ${esc(t('open a window'))}` : ''}</span></div>`);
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
    plot.innerHTML = `<p>${esc(t('Working out your figures…'))}</p>`;
    return;
  }
  if (!e.ok) {
    $('fe-value').textContent = $('fw-value').textContent = '–';
    $('fe-note').textContent = t(e.error || "Your figures can't be worked out just now.");
    $('fw-note').textContent = '';
    plot.innerHTML = `<p>${esc(t(e.error || "Your figures can't be worked out just now. Try again in a minute."))}</p>`;
    return;
  }
  const days = e.days || [];
  const today = days[days.length - 1] || {};
  const compare = (mine, avg, what) => {
    if (mine == null || avg == null || !avg) return esc(t('Compared with the average flat on your floor once there are figures for both'));
    const diff = Math.round(((mine - avg) / avg) * 100);
    if (Math.abs(diff) < 10) return esc(t('About the same as the average flat on your floor'));
    const key = what === 'electricity' ? (diff < 0 ? '{pct}% less electricity than the average flat on your floor' : '{pct}% more electricity than the average flat on your floor')
      : (diff < 0 ? '{pct}% less water than the average flat on your floor' : '{pct}% more water than the average flat on your floor');
    return esc(t(key, { pct: Math.abs(diff) })).replace(String(Math.abs(diff)) + '%', `<b>${Math.abs(diff)}%</b>`);
  };
  $('fe-value').innerHTML = today.kwh == null ? '–' : `${esc(today.kwh.toFixed(1))}<small>kWh</small>`;
  $('fe-note').innerHTML = compare(today.kwh, e.average && e.average.kwh, 'electricity');
  $('fw-value').innerHTML = today.litres == null ? '–' : `${esc(Math.round(today.litres))}<small>${esc(t('litres'))}</small>`;
  $('fw-note').innerHTML = compare(today.litres, e.average && e.average.litres, 'water');
  // This week (the last 7 days) beside the same days last week
  const thisWeek = days.slice(-7), lastWeek = days.slice(-14, -7);
  const max = Math.max(1, ...thisWeek.map((x) => x.kwh || 0), ...lastWeek.map((x) => x.kwh || 0));
  const top = Math.ceil(max / 2) * 2;
  const W = 640, H = 220, base = H - 30, room = H - 50, bw = 30;
  const name = (iso, i) => (i === thisWeek.length - 1 ? t('Today') : new Intl.DateTimeFormat(locale(), { weekday: 'short', timeZone: 'UTC' }).format(new Date(`${iso}T12:00:00Z`)));
  let bars = '';
  for (const v of [0, top / 2, top]) {
    const y = base - (v / top) * room;
    bars += `<line x1="30" x2="${W}" y1="${y}" y2="${y}" stroke="var(--grid)"/><text x="22" y="${y + 4}" text-anchor="end" font-size="13" fill="currentColor">${v}</text>`;
  }
  thisWeek.forEach((day, i) => {
    const x = 40 + i * ((W - 60) / 7);
    const last = (lastWeek[i] || {}).kwh || 0, mine = day.kwh || 0;
    bars += `<rect class="bar-last" x="${x}" y="${base - (last / top) * room}" width="${bw}" height="${(last / top) * room}" rx="5"/>`;
    bars += `<rect class="bar-this" x="${x + bw + 4}" y="${base - (mine / top) * room}" width="${bw}" height="${(mine / top) * room}" rx="5"/>`;
    bars += `<text x="${x + bw + 2}" y="${H - 8}" text-anchor="middle" font-size="15" font-weight="${i === thisWeek.length - 1 ? 700 : 500}" fill="currentColor">${esc(name(day.date, i))}</text>`;
  });
  plot.innerHTML = `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet" font-family="Montserrat" role="img" aria-label="${esc(t('Electricity each day this week and last'))}">${bars}</svg>`;
  // Every chart has its figures as a table too
  $('chart-table').innerHTML = `<caption>${esc(t('Electricity each day, kWh'))}</caption><tr><th>${esc(t('Day'))}</th><th>${esc(t('This week'))}</th><th>${esc(t('Last week'))}</th></tr>`
    + thisWeek.map((day, i) => `<tr><td>${esc(name(day.date, i))}</td><td>${day.kwh ?? '–'}</td><td>${(lastWeek[i] || {}).kwh ?? '–'}</td></tr>`).join('');
}

function drawBuilding(f, shown) {
  const all = [...(f.messages || [])].sort((a, b) => b.from - a.from);
  $('msg-list').innerHTML = all.length ? all.map((m) => {
    const isNew = shown.some((x) => x.id === m.id);
    return `<button type="button" class="msg" data-action="message" data-id="${esc(m.id)}" aria-label="${esc(isNew ? t('New message') : t('Message'))}: ${esc(m.text)}">`
      + `<b class="${isNew ? 'is-new' : ''}">${esc(m.text)}</b><time>${esc(sentText(m.from))}</time></button>`;
  }).join('') : `<p>${esc(t('No messages from building management just now.'))}</p>`;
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
    + `<span><b>${esc(off ? t('Water off') : t('Water on'))}</b><span>${esc(w.leak || w.latched ? t('A leak was found') : off ? t('Turned off by building management') : t('No leaks'))}</span></span>`;
  document.querySelector('.building__row').classList.toggle('just-report', !w);
}

s.key = readKey();
s.seen = readSeen();
s.dismissed = readPops();
s.display = readDisplay();
applyDisplay();
useLang('en');
render();
connect();
// Opened inside the floor's Home Assistant page (a Wall Display opens only those: the floor
// controller's screen_page.py): tell it the screen is here, so it stops trying again
if (window.parent !== window) { try { window.parent.postMessage('luxeia-screen', '*'); } catch { /* fine */ } }
setInterval(render, 15000);  // the clock, the timers' minutes, night and day, pop-ups due again, back to Home
