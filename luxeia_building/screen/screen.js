// The in-flat screen (docs/apps.md › In-flat screen). Talks only to the
// floor controller's gateway, signed in with this flat's key: lights,
// heating, ventilation boost, and the water when it matters.
//
// Set-up: open /screen/#key=lxf_… once on the Wall Display. The key is kept
// on the screen and wiped from the address, and sent as the live
// connection's first message, never in an address that could be logged.

const KEY_STORE = 'luxeia_screen_key';
const SEEN_STORE = 'luxeia_screen_seen';  // messages read on this screen (not personal: the screen's own)
const PAIR_POLL_MS = 3000;     // a screen waiting to be set up asks this often
const NO_RESPONSE_MS = 8000;   // a tap that's heard nothing back by then says so
const HEAT_WAIT_MS = 700;      // − and + are sent once the taps pause
const DOWN_BANNER_MS = 3000;   // a blip shorter than this isn't worth a banner
const TOAST_MS = 5000;

const ICONS = {
  light: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.45 1 1.15 1 1.9v.2h5v-.2c0-.75.4-1.45 1-1.9A6 6 0 0 0 12 3Z"/></svg>',
  alert: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 21 19.5H3Z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r="0.6"/></svg>',
  water: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5s-6 6.6-6 10.5a6 6 0 0 0 12 0c0-3.9-6-10.5-6-10.5Z"/><path d="m4 4 16 16"/></svg>',
  message: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5h16v10.5H9.5L5.5 19.5V16H4Z"/><path d="M8 9.5h8M8 12.5h5"/></svg>',
  offline: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 9a14 14 0 0 1 5-3M11 5.05A14 14 0 0 1 21.5 9M5.5 12.5a9.5 9.5 0 0 1 4-2.3M15.6 10.5a9.5 9.5 0 0 1 2.9 2M9 16a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r="1"/><path d="m3 3 18 18"/></svg>',
};

const MODE_NAMES = { background: 'Low', normal: 'Normal', boost: 'Boost' };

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
  boost: false,         // a boost command is on its way
  toastTimer: null,
  pair: null,           // { code, url, token } while waiting to be set up
  seen: new Set(),      // message ids read on this screen
  reading: '',          // the message open in the sheet
};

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
function sentText(sec) {
  try {
    const d = new Date(sec * 1000);
    const t = new Intl.DateTimeFormat('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: s.tz }).format(d).replace(/\s/g, '').toLowerCase();
    const day = new Intl.DateTimeFormat('en-GB', { weekday: 'long', day: 'numeric', month: 'long', timeZone: s.tz }).format(d).replace(',', '');
    return `Sent ${t}, ${day}`;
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
    } else if (msg.type === 'flat') {
      clock(msg);
      s.flat = msg.flat;
      settle();
    } else if (msg.type === 'result') {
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

function send(command, body = {}) {
  return new Promise((resolve) => {
    if (!s.ws || s.ws.readyState !== WebSocket.OPEN || s.conn !== 'open') {
      resolve({ ok: false, error: "Can't reach the building's system right now. Try again in a moment." });
      return;
    }
    const id = ++s.ids;
    const timer = setTimeout(() => { s.waiting.delete(id); resolve({ ok: false, timeout: true }); }, NO_RESPONSE_MS);
    s.waiting.set(id, (r) => { clearTimeout(timer); resolve(r); });
    s.ws.send(JSON.stringify({ type: 'command', id, command, ...body }));
  });
}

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

async function tapBoost() {
  const v = s.flat.ventilation;
  if (!v) return;
  if (v.override) { toast('The ventilation is set by building management.'); return; }
  if (!v.online) { toast("The ventilation isn't responding. Building management have been told."); return; }
  s.boost = true;
  render();
  const r = await send(v.boost_until ? 'ventilation.cancel_boost' : 'ventilation.boost', {});
  s.boost = false;
  if (!r.ok) toast(r.error || "The ventilation didn't respond. Try again in a moment.");
  render();
}

document.addEventListener('click', (e) => {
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

// Shrinks the heating number until it fits between − and +, so it's never
// cut off, whatever the screen (it once lost its degree sign at 720px)
function fit(el, smallest = 18) {
  el.style.fontSize = '';
  let size = parseFloat(getComputedStyle(el).fontSize);
  while (el.scrollWidth > el.clientWidth + 0.5 && size > smallest) {
    size -= 1;
    el.style.fontSize = `${size}px`;
  }
}
window.addEventListener('resize', () => render());
// Sizes that fit (fit()) are measured again once the fonts arrive, as they're wider than the stand-in
if (document.fonts) document.fonts.addEventListener('loadingdone', () => render());

function notice(title, text) {
  $('app').hidden = true;
  $('notice').hidden = false;
  $('notice-title').textContent = title;
  $('notice-text').textContent = text;
  $('pair').hidden = true;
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
  // An empty flat's screen still works (staff use it there): it just says the flat is empty
  $('notice').hidden = true;
  $('app').hidden = false;

  const d = now();
  $('time').textContent = timeText(d);
  $('day').textContent = f.occupied ? dayText(d) : `${dayText(d)} · Empty flat`;
  const env = f.environment || {};
  $('env').innerHTML = `<div class="top__temp">${env.temperature == null ? '' : esc(deg(env.temperature))}</div>`
    + `<div class="top__humidity">${env.humidity == null ? '' : `Humidity ${esc(Math.round(env.humidity))}%`}</div>`;

  // Banners: the water and anything else for the tenant, then the connection
  const banners = (f.alerts || []).map((a) => {
    const icon = a.id === 'leak' || a.id === 'water_off' ? ICONS.water : ICONS.alert;
    return `<div class="banner banner--${a.level === 'red' ? 'red' : 'amber'}" role="alert">${icon}<span>${esc(a.text)}</span></div>`;
  });
  // Messages from the building: one banner, the newest important first, opening to read
  const msgs = shownMessages();
  if (msgs.length) {
    const m = msgs[0];
    const more = msgs.length > 1 ? ` <span class="banner__more">+${msgs.length - 1} more</span>` : '';
    banners.push(`<button type="button" class="banner banner--message${m.level === 'important' ? ' is-important' : ''}" data-action="message" data-id="${esc(m.id)}"`
      + ` aria-label="${m.level === 'important' ? 'Important message' : 'Message'} from your building: ${esc(m.text)}. Tap to read${msgs.length > 1 ? ` (${msgs.length} messages)` : ''}">`
      + `${ICONS.message}<span class="banner__text">${esc(m.text)}</span>${more}</button>`);
  }
  if (s.reading && !((f.messages || []).some((x) => x.id === s.reading))) closeMessage();  // it ended while open
  if (s.conn === 'down' && Date.now() - s.downSince >= DOWN_BANNER_MS) {
    banners.push(`<div class="banner banner--amber">${ICONS.offline}<span>Can't reach the building's system. Trying again… The wall switches still work.</span></div>`);
  }
  $('banners').innerHTML = banners.join('');
  $('app').classList.toggle('has-banner', banners.length > 0);

  // Only the cards for what this flat has (every building's flats differ); the rest share the screen
  const has = { lights: (f.lights || []).length > 0, heating: Boolean(f.heating), air: Boolean(f.ventilation) };
  const grid = document.querySelector('.grid');
  const shown = Object.keys(has).filter((k) => has[k]);
  grid.className = ['grid', ...Object.keys(has).filter((k) => !has[k] && shown.length === 2).map((k) => `no-${k}`),
    ...(shown.length < 2 ? ['just-one', `just-${shown[0] || 'none'}`] : [])].join(' ');
  for (const k of Object.keys(has)) document.querySelector(`.card.${k}`).hidden = !has[k];
  $('nothing').hidden = shown.length > 0;
  $('all-off').hidden = (f.lights || []).length < 2;

  // Lights
  $('tiles').innerHTML = (f.lights || []).map((l) => {
    const p = s.lights.get(l.circuit);
    const on = p ? p.want : l.on;
    const offline = l.on === null && !p;
    const state = offline ? 'Not responding' : p ? (p.want ? 'Turning on…' : 'Turning off…') : on ? 'On' : 'Off';
    const cls = ['tile', on && !offline ? 'is-on' : '', offline ? 'is-offline' : '', p ? 'is-pending' : ''].join(' ');
    return `<button type="button" class="${cls}" data-action="light" data-circuit="${l.circuit}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${esc(l.name)}, ${esc(state.replace('…', ''))}">`
      + `${ICONS.light}<span class="tile__name">${esc(l.name)}</span><span class="tile__state">${esc(state)}</span></button>`;
  }).join('');
  // A name wraps only between words; a word too long for its tile is made smaller, never split,
  // and every name takes the same size, so they still match
  const names = [...document.querySelectorAll('.tile__name')];
  names.forEach((el) => fit(el, 11));
  const size = Math.min(...names.map((el) => parseFloat(getComputedStyle(el).fontSize)));
  names.forEach((el) => { el.style.fontSize = `${size}px`; });

  // Heating
  const h = f.heating;
  if (h) {
  const target = s.heat ? s.heat.target : h.target;
  const empty = !f.occupied;
  const locked = (h.override && h.override.target != null) || !h.online || empty;
  const t = $('target');
  t.textContent = deg(target);
  t.classList.toggle('is-pending', Boolean(s.heat));
  fit(t);
  for (const b of document.querySelectorAll('[data-action="warmer"],[data-action="cooler"]')) b.setAttribute('aria-disabled', locked ? 'true' : 'false');
  let status;
  if (!h.online) status = "The heating isn't responding";
  else if (h.override && h.override.target != null) status = 'Set by building management';
  else if (empty) status = h.current != null ? `Now ${deg(h.current)} · set for an empty flat` : 'Set for an empty flat';
  else if (s.heat) status = s.heat.sending || !s.heat.timer ? 'Setting…' : `Set to ${deg(target)}`;
  else if (h.current != null && h.heating) status = `Now ${deg(h.current)} · warming up`;
  else if (h.current != null) status = `Now ${deg(h.current)}`;
  else status = '';
  if (!locked && h.override && h.override.max != null && !s.heat) status += `${status ? ' · ' : ''}up to ${deg(h.override.max)}`;
  $('heating-status').textContent = status;
  }

  // Ventilation
  const v = f.ventilation;
  if (!v) return;
  const boost = $('boost');
  const left = v.boost_until ? Math.max(1, Math.ceil((v.boost_until * 1000 - now().getTime()) / 60000)) : 0;
  $('air-mode').textContent = !v.online ? 'Not responding'
    : v.override ? `${MODE_NAMES[v.mode] || 'Set'} · set by building management`
    : left ? `Boosting · ${left} min left`
    : (MODE_NAMES[v.mode] || '–');
  boost.textContent = left ? 'Stop boost' : `Boost for ${v.boost_minutes || 30} min`;
  boost.classList.toggle('is-active', Boolean(left));
  boost.classList.toggle('is-pending', s.boost);
  boost.setAttribute('aria-disabled', !v.online || v.override ? 'true' : 'false');
}

s.key = readKey();
s.seen = readSeen();
render();
connect();
// Opened inside the floor's Home Assistant page (a Wall Display opens only those: the floor
// controller's screen_page.py): tell it the screen is here, so it stops trying again
if (window.parent !== window) { try { window.parent.postMessage('luxeia-screen', '*'); } catch { /* fine */ } }
setInterval(render, 15000);  // the clock, the boost's minutes left, night and day
