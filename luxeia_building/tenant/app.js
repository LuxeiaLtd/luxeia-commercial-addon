// The tenants' phone app (docs/tenant-app.md): their own flat's lights, heating, ventilation and
// water, their electricity and water use against the building's with tips, problems reported with
// photos and how each is going, the building's messages, and alerts on the phone even when the app's
// closed. Talks only to the building's site controller, which relays each tap to the flat's floor,
// where it's judged as from the screen.
//
// The flat has one language, shared with its screen (language.set); text size, contrast and motion
// are this phone's own. Every word goes through t() (i18n.js, which shares the screen's translations).

import { LANGS, RTL, locale, setLang, getLang, t } from './i18n.js';

const NO_RESPONSE_MS = 8000;
const HEAT_WAIT_MS = 700;
const SEEN_STORE = 'luxeia_tenant_seen';      // messages read on this phone (the building's, not personal)
const DISPLAY_STORE = 'luxeia_tenant_display'; // this phone's text size, contrast and motion
const LATER_STORE = 'luxeia_tenant_alerts_later'; // "Not now" on the alerts card, on this phone
const PHOTO_EDGE = 1280;
const PHOTOS_MAX = 3;

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const deg = (v) => (v == null ? '–' : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}°`);
const MODE_NAMES = { background: 'Low', normal: 'Normal', boost: 'Boost', purge: 'Purge' };
const P = (d) => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
const ICONS = {
  light: P('<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.45 1 1.15 1 1.9v.2h5v-.2c0-.75.4-1.45 1-1.9A6 6 0 0 0 12 3Z"/>'),
  alert: P('<path d="M12 4 21 19.5H3Z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r="0.6"/>'),
  water: P('<path d="M12 3.5s-6 6.6-6 10.5a6 6 0 0 0 12 0c0-3.9-6-10.5-6-10.5Z"/><path d="m4 4 16 16"/>'),
  offline: P('<path d="M2.5 9a14 14 0 0 1 5-3M11 5.05A14 14 0 0 1 21.5 9M5.5 12.5a9.5 9.5 0 0 1 4-2.3M15.6 10.5a9.5 9.5 0 0 1 2.9 2M9 16a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r="1"/><path d="m3 3 18 18"/>'),
  message: P('<path d="M4 5.5h16v10.5H9.5L5.5 19.5V16H4Z"/><path d="M8 9.5h8M8 12.5h5"/>'),
  bell: P('<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>'),
  globe: P('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3Z"/>'),
  heat: P('<path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0z"/>'),
  clock: P('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
  bag: P('<rect x="4" y="7" width="16" height="13" rx="2"/><path d="M9 7V5h6v2"/>'),
  drop: P('<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11Z"/>'),
  plug: P('<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0Z"/><path d="M12 17v4"/>'),
  close: P('<path d="m6 6 12 12M18 6 6 18"/>'),
  towel: P('<path d="M6 3v18M18 3v18M6 7h12M6 12h12M6 17h12"/>'),
};
// What a problem can be about (site.py's REPORT_KINDS), and what the flat must have for it
const REPORTS = [['heating', 'Heating', 'heating'], ['water', 'Water or a leak', ''], ['lights', 'Lights', 'lights'],
  ['air', 'Fresh air', 'ventilation'], ['towel_rail', 'Towel rail', 'towel_rail'], ['damp', 'Damp or mould', ''], ['other', 'Something else', '']];
const STAGES = [['received', 'Received'], ['on_it', "Someone's on it"], ['done', 'Done']];

const s = {
  me: null, flat: null, offset: 0, tz: 'Europe/London',
  ws: null, wsUp: false, retry: 1000, pollTimer: null,
  lights: new Map(), heat: null, boost: false, allOff: false,
  use: null, useDays: 7, email: '', seen: new Set(), toastTimer: null,
  display: { size: 0, contrast: false, calm: false },
  push: null,          // { key, on, prefs } from the building
  pushBusy: false,
  reports: null,       // the tenant's reports, and how each is going
  draft: { what: '', text: '', photos: [] },  // the report being written (photos as small JPEG data)
  sending: false,
  dim: new Map(),      // a dimmer being slid, before the light says so
  towel: null, towelTemp: null, boostFor: null,
  edit: null, saving: false,   // the schedule being changed
  tour: null, tourDone: false, tourAgain: false,
  sliding: false, awayBack: '',
};

async function api(method, path, body) {
  try {
    const r = await fetch(path, { method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401 && s.me) { signedOut(); return { ok: false, error: t('Sign in again.') }; }
    return { status: r.status, ...data, ok: r.ok && data.ok !== false };
  } catch {
    return { ok: false, error: t("You're offline, or the building can't be reached. It'll try again.") };
  }
}

function toast(text) {
  const el = $('toast');
  el.textContent = t(text);
  el.classList.add('is-shown');
  clearTimeout(s.toastTimer);
  s.toastTimer = setTimeout(() => el.classList.remove('is-shown'), 5000);
}

function now() { return new Date(Date.now() + s.offset); }
function fmt(d, opts) { try { return new Intl.DateTimeFormat(locale(), { timeZone: s.tz, ...opts }).format(d); } catch { return ''; } }
function timeText(sec) {
  const out = fmt(new Date(sec * 1000), { hour: 'numeric', minute: '2-digit', hourCycle: getLang() === 'en' ? 'h12' : 'h23' });
  return getLang() === 'en' ? out.replace(/\s/g, '').toLowerCase() : out;
}
function dayText(iso) { return fmt(new Date(`${iso}T12:00:00Z`), { day: 'numeric', month: 'long', year: 'numeric' }); }
function whenText(sec) { return `${fmt(new Date(sec * 1000), { weekday: 'long', day: 'numeric', month: 'long' })}, ${timeText(sec)}`; }

// --- this phone's text size, contrast and motion; the flat's language --------------------------
function readDisplay() {
  try { return { ...s.display, ...JSON.parse(localStorage.getItem(DISPLAY_STORE) || '{}') }; } catch { return s.display; }
}
function applyDisplay() {
  const h = document.documentElement;
  h.dataset.size = String(s.display.size || 0);
  h.classList.toggle('is-contrast', Boolean(s.display.contrast));
  h.classList.toggle('is-calm', Boolean(s.display.calm));
}
function saveDisplay() {
  try { localStorage.setItem(DISPLAY_STORE, JSON.stringify(s.display)); } catch { /* this visit only */ }
  applyDisplay();
}
function useLang(code) {
  setLang(code);
  const h = document.documentElement;
  h.lang = locale();
  // Arabic and Urdu read right to left, but the app keeps its layout (the owner, 22 December 2026)
  h.dir = 'ltr';
  h.classList.toggle('rtl-text', RTL.has(getLang()));
  for (const el of document.querySelectorAll('[data-t]')) {
    if (!el.dataset.en) el.dataset.en = el.textContent.trim();
    el.textContent = t(el.dataset.en);
  }
  for (const el of document.querySelectorAll('[data-t-label]')) {
    if (!el.dataset.enLabel) el.dataset.enLabel = el.getAttribute('aria-label');
    el.setAttribute('aria-label', t(el.dataset.enLabel));
  }
}

// --- signing in --------------------------------------------------------------------
function showSignIn(building) {
  $('app').hidden = true;
  $('signin').hidden = false;
  $('signin-building').textContent = building
    ? t("{building}: sign in with the email on your tenancy. There's no password: we email you a code.", { building })
    : t("Sign in with the email on your tenancy. There's no password: we email you a code.");
}

$('signin-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('signin-error').textContent = '';
  const go = $('signin-go');
  if ($('step-code').hidden) {
    const email = $('email').value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { $('signin-error').textContent = t('Give the email address on your tenancy.'); $('email').focus(); return; }
    go.disabled = true;
    const r = await api('POST', '/api/code', { email });
    go.disabled = false;
    if (!r.ok) { $('signin-error').textContent = t(r.error || "That didn't work. Try again."); return; }
    s.email = email;
    $('code-said').textContent = t(r.said);
    $('step-email').hidden = true;
    $('step-code').hidden = false;
    go.textContent = t('Sign in');
    $('code').value = '';
    $('code').focus();
  } else {
    const code = $('code').value.replace(/\D/g, '');
    if (code.length !== 6) { $('signin-error').textContent = t('The code is 6 numbers.'); $('code').focus(); return; }
    go.disabled = true;
    const r = await api('POST', '/api/sign-in', { email: s.email, code });
    go.disabled = false;
    if (!r.ok) { $('signin-error').textContent = t(r.error || "That code isn't right."); return; }
    await start();
  }
});
$('other-email').addEventListener('click', () => {
  $('step-code').hidden = true;
  $('step-email').hidden = false;
  $('signin-go').textContent = t('Send me a code');
  $('signin-error').textContent = '';
});

function signedOut() {
  s.me = null;
  if (s.ws) { const ws = s.ws; s.ws = null; ws.close(); }
  clearInterval(s.pollTimer);
  $('step-code').hidden = true;
  $('step-email').hidden = false;
  $('signin-go').textContent = t('Send me a code');
  showSignIn(s.building);
}

// --- the live connection -----------------------------------------------------------
function took(flat) {
  s.flat = flat;
  if (flat && flat.language && flat.language !== getLang()) useLang(flat.language);
}

function connect() {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live`);
  s.ws = ws;
  ws.onopen = () => { s.wsUp = true; s.retry = 1000; render(); };
  ws.onmessage = (ev) => {
    let m; try { m = JSON.parse(ev.data); } catch { return; }
    if (m.type === 'flat') { took(m.flat); if (m.now) s.offset = m.now * 1000 - Date.now(); render(); }
  };
  ws.onclose = (ev) => {
    if (s.ws !== ws) return;
    s.wsUp = false;
    if (ev.code === 4001) { signedOut(); return; }
    render();
    setTimeout(() => { if (s.me && s.ws === ws) connect(); }, s.retry);
    s.retry = Math.min(s.retry * 2, 30000);
  };
}

// This page's version and build (the owner, 23 December 2026): a phone on an older build than the
// building now serves reloads onto it, at most once a minute, as the flat's screen does
const PAGE_BUILD = (document.querySelector('meta[name="luxeia-build"]') || {}).content || '';
const PAGE_VERSION = (document.querySelector('meta[name="luxeia-version"]') || {}).content || '';
function checkBuild(app) {
  if (!app || !app.build || !PAGE_BUILD || app.build === PAGE_BUILD) return;
  const last = Number(sessionStorage.getItem('luxeia-reloaded') || 0);
  if (Date.now() - last < 60000) return;
  sessionStorage.setItem('luxeia-reloaded', String(Date.now()));
  location.reload();
}

async function refresh() {
  const r = await api('GET', '/api/flat');
  checkBuild(r.app);
  if (r.ok) { took(r.flat); s.offset = r.now * 1000 - Date.now(); s.tz = r.tz || s.tz; render(); }
}

async function start() {
  const me = await api('GET', '/api/me');
  s.building = me.building || s.building;
  if (!me.ok) { showSignIn(s.building); return; }
  s.me = me;
  checkBuild(me.app);
  s.tz = me.tz || s.tz;
  s.offset = (me.now || Date.now() / 1000) * 1000 - Date.now();
  $('signin').hidden = true;
  $('app').hidden = false;
  $('building-name').textContent = me.building;
  try { s.seen = new Set(JSON.parse(localStorage.getItem(SEEN_STORE) || '[]')); } catch { s.seen = new Set(); }
  await refresh();
  connect();
  clearInterval(s.pollTimer);
  s.pollTimer = setInterval(() => { if (!s.wsUp && s.me) refresh(); }, 20000);
  if (!location.hash) location.hash = '#/home';
  loadPush();
  render();
}

// --- alerts on this phone (web push, sent by the building: push.py) -------------------------
const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
const standalone = () => window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const canPush = () => 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;

async function loadPush() {
  const r = await api('GET', '/api/push');
  if (r.ok) { s.push = r; render(); }
}

async function pushOn() {
  if (s.pushBusy) return;
  if (!canPush()) {
    toast(isIos() && !standalone() ? 'On an iPhone, add this app to your Home Screen first (Share, then Add to Home Screen), then open it from there.' : "This phone's browser can't show alerts.");
    return;
  }
  s.pushBusy = true;
  render();
  try {
    const perm = await Notification.requestPermission();
    if (perm !== 'granted') { toast("Alerts are switched off for this app in your phone's settings. Turn them on there, then try again."); return; }
    const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    await navigator.serviceWorker.ready;
    const key = Uint8Array.from(atob(s.push.key.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
    const sub = (await reg.pushManager.getSubscription()) || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }));
    const r = await api('POST', '/api/push', { subscription: sub.toJSON(), prefs: s.push.prefs });
    if (!r.ok) { toast(r.error || "Alerts couldn't be turned on. Try again."); return; }
    s.push = { ...s.push, on: true, prefs: r.prefs };
    toast('Alerts are on for this phone.');
  } catch {
    toast("Alerts couldn't be turned on. Try again.");
  } finally {
    s.pushBusy = false;
    render();
  }
}

async function pushOff() {
  s.pushBusy = true;
  render();
  try {
    const reg = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistration('/') : null;
    const sub = reg && await reg.pushManager.getSubscription();
    if (sub) await sub.unsubscribe();
  } catch { /* the building forgets it either way */ }
  const r = await api('DELETE', '/api/push');
  s.pushBusy = false;
  if (r.ok) { s.push = { ...s.push, on: false }; toast('Alerts are off for this phone.'); }
  render();
}

async function pushPref(name) {
  const prefs = { ...s.push.prefs, [name]: !s.push.prefs[name] };
  s.push = { ...s.push, prefs };
  render();
  if (s.push.on) {
    const r = await api('PUT', '/api/push', { prefs });
    if (r.ok) s.push = { ...s.push, prefs: r.prefs };
  }
}

// --- commands ----------------------------------------------------------------------
async function send(command, body = {}) {
  let slow;
  const late = new Promise((res) => { slow = setTimeout(() => res({ ok: false, late: true }), NO_RESPONSE_MS); });
  const r = await Promise.race([api('POST', '/api/command', { command, ...body }), late]);
  clearTimeout(slow);
  if (r.late) toast("No response yet from your flat's system. If nothing changes, try again in a moment; the wall switches always work.");
  else if (!r.ok) toast(r.error || "That didn't work. Try again in a moment.");
  return r;
}

async function tapLight(circuit) {
  const l = s.flat.lights.find((x) => x.circuit === circuit);
  if (!l) return;
  if (l.on === null) { toast(t("{name} isn't responding. The wall switch still works; if it stays like this, tell building management.", { name: l.name })); return; }
  const want = !(s.lights.has(circuit) ? s.lights.get(circuit) : l.on);
  s.lights.set(circuit, want);
  render();
  await send('lights.set', { circuit, on: want });
  s.lights.delete(circuit);
  await refresh();
}

function nudgeHeat(dir) {
  const h = s.flat.heating;
  if (!h) return;
  if (!h.online) { toast("The heating isn't responding right now."); return; }
  if (h.override && h.override.target != null) { toast('Building management have set your heating for now.'); return; }
  const hi = h.override && h.override.max != null ? Math.min(h.max, h.override.max) : h.max;
  const cur = s.heat ? s.heat.target : h.target;
  const next = Math.min(hi, Math.max(h.min, Math.round((cur + dir * h.step) * 10) / 10));
  if (next === cur) { toast(dir > 0 ? t('{deg} is the warmest it goes.', { deg: deg(hi) }) : t('{deg} is the lowest it goes.', { deg: deg(h.min) })); return; }
  clearTimeout(s.heat && s.heat.timer);
  s.heat = { target: next, timer: setTimeout(async () => { s.heat.sending = true; render(); await send('heating.set', { target: next }); s.heat = null; await refresh(); }, HEAT_WAIT_MS) };
  render();
}

async function tapBoost(minutes) {
  const v = s.flat.ventilation;
  if (!v) return;
  if (!v.online) { toast("The ventilation isn't responding right now."); return; }
  if (v.override) { toast('Building management have set your ventilation for now.'); return; }
  if (v.purge_until && v.mode === 'purge') { toast('Building management are clearing the air for a few minutes. Boost works again after.'); return; }
  s.boost = true;
  render();
  await send(v.boost_until || v.shower ? 'ventilation.cancel_boost' : 'ventilation.boost', v.boost_until || v.shower ? {} : { minutes: Number(minutes) || v.boost_minutes });
  s.boost = false;
  await refresh();
}

async function chooseLang(code) {
  useLang(code);
  render();
  const r = await send('language.set', { language: code });
  if (r.ok) toast('Your flat\'s language is changed, on its screen too.');
}

// --- reporting a problem, with photos -------------------------------------------------------
// Photos are made small on the phone (at most 1280px, JPEG) before they're sent
// (read as data: not blob:, which the page's Content-Security-Policy doesn't allow)
function readFile(file) {
  return new Promise((resolve) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => resolve(null);
    r.readAsDataURL(file);
  });
}
async function shrink(file) {
  const url = await readFile(file);
  if (!url) return null;
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, PHOTO_EDGE / Math.max(img.naturalWidth, img.naturalHeight));
      const c = document.createElement('canvas');
      c.width = Math.round(img.naturalWidth * k);
      c.height = Math.round(img.naturalHeight * k);
      c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
      let q = 0.8;
      let out = c.toDataURL('image/jpeg', q);
      while (out.length > 700000 && q > 0.4) { q -= 0.15; out = c.toDataURL('image/jpeg', q); }
      resolve(out);
    };
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

async function addPhotos(files) {
  for (const f of files) {
    if (s.draft.photos.length >= PHOTOS_MAX) { toast(t('At most {n} photos.', { n: PHOTOS_MAX })); break; }
    const data = await shrink(f);
    if (data) s.draft.photos.push(data); else toast('A photo couldn\'t be read. Try another.');
  }
  render(true);
}

async function sendReport() {
  const box = $('report-text');
  if (box) s.draft.text = box.value;
  if (!s.draft.what) { toast("Choose what it's about."); return; }
  if (s.sending) return;
  s.sending = true;
  render();
  const r = await api('POST', '/api/report', { what: s.draft.what, text: s.draft.text, photos: s.draft.photos });
  s.sending = false;
  if (!r.ok) { toast(r.error || "That couldn't be sent. Try again."); render(); return; }
  s.reports = r.reports;
  s.draft = { what: '', text: '', photos: [] };
  toast("Sent. Facilities have it with your flat number, and they'll be in touch.");
  render();
}

async function loadReports() {
  const r = await api('GET', '/api/reports');
  if (r.ok) { s.reports = r.reports; if (tab() === 'building') render(); }
}

document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  const a = el.dataset.act;
  if (a === 'sign-out') { await api('POST', '/api/sign-out'); signedOut(); return; }
  if (a === 'settings') { location.hash = location.hash === '#/settings' ? '#/home' : '#/settings'; return; }
  if (a === 'size') { s.display.size = Number(el.dataset.value); saveDisplay(); render(); return; }
  if (a === 'contrast') { s.display.contrast = !s.display.contrast; saveDisplay(); render(); return; }
  if (a === 'calm') { s.display.calm = !s.display.calm; saveDisplay(); render(); return; }
  if (a === 'push-on') { pushOn(); return; }
  if (a === 'push-off') { pushOff(); return; }
  if (a === 'push-later') { try { localStorage.setItem(LATER_STORE, String(Date.now())); } catch { /* fine */ } render(); return; }
  if (a === 'pref') { pushPref(el.dataset.pref); return; }
  if (a === 'report-what') { const box = $('report-text'); if (box) s.draft.text = box.value; s.draft.what = el.dataset.what; render(); return; }
  if (a === 'photo-add') { $('photo-input').click(); return; }
  if (a === 'photo-remove') { const box = $('report-text'); if (box) s.draft.text = box.value; s.draft.photos.splice(Number(el.dataset.n), 1); render(); return; }
  if (a === 'report-send') { sendReport(); return; }
  if (!s.flat) return;
  if (a === 'lang') chooseLang(el.dataset.lang);
  else if (a === 'light') tapLight(Number(el.dataset.circuit));
  else if (a === 'all-off') { s.allOff = true; render(); await send('lights.all', { on: false }); s.allOff = false; await refresh(); }
  else if (a === 'warmer') nudgeHeat(1);
  else if (a === 'cooler') nudgeHeat(-1);
  else if (a === 'boost') tapBoost(el.dataset.m);
  else if (a === 'boost-for') { s.boostFor = Number(el.dataset.m); render(); }
  else if (a === 'towel-on' || a === 'towel-off' || a === 'towel-more') {
    s.towel = a !== 'towel-off';
    render();
    await send(a === 'towel-on' ? 'towel_rail.on' : a === 'towel-off' ? 'towel_rail.off' : 'towel_rail.more');
    s.towel = null;
    await refresh();
  } else if (a === 'towel-warmer' || a === 'towel-cooler') {
    const tr = s.flat.towel_rail;
    const next = clampT((s.towelTemp != null ? s.towelTemp : tr.temperature) + (a === 'towel-warmer' ? 1 : -1), 30, tr.max_temperature || 60);
    s.towelTemp = next;
    render();
    clearTimeout(s.towelTimer);
    s.towelTimer = setTimeout(async () => { await send('towel_rail.temperature', { temperature: next }); s.towelTemp = null; await refresh(); }, HEAT_WAIT_MS);
  } else if (a === 'sched-on') {
    const kind = el.dataset.kind;
    const cur = kind === 'heating' ? s.flat.heating.schedule : s.flat.towel_rail.schedule;
    if (!cur) return;
    const r = await send('schedule.set', { [kind]: { ...cur, on: !cur.on } });
    if (r.ok) toast(cur.on ? t('Schedule off.') : t('Schedule on.'));
    await refresh();
  } else if (a === 'away-start') {
    s.awayBack = ($('away-back') || {}).value || '';
    const r = await send('away.start', { back: s.awayBack });
    if (r.ok) toast("You're away: the building looks after your flat.");
    await refresh();
  } else if (a === 'away-end') { await send('away.end'); await refresh(); }
  else if (a.startsWith('ed-')) editClick(a, el);
  else if (a === 'tour-next') { s.tour += 1; if (s.tour >= tourSteps().length) endTour(); else render(true); }
  else if (a === 'tour-skip') endTour();
  else if (a === 'tour-again') { s.tourAgain = true; s.tourDone = false; s.tour = null; location.hash = '#/home'; render(true); }
  else if (a === 'use-days') { s.useDays = Number(el.dataset.days); s.use = null; render(); }
  else if (a === 'msg-read') { location.hash = '#/building'; }
});
document.addEventListener('change', async (e) => {
  // A dimmer let go: the light to that brightness
  if (e.target.dataset.dim != null) {
    const c = Number(e.target.dataset.dim);
    const pct = Number(e.target.value);
    s.dim.set(c, pct);
    s.sliding = false;
    await send('lights.set', { circuit: c, on: true, brightness: pct });
    s.dim.delete(c);
    await refresh();
    return;
  }
  // A time or length in the schedule being changed
  if (e.target.dataset.ed && s.edit) {
    const [i, key] = e.target.dataset.ed.split(':');
    const list = s.edit.kind === 'heating' ? s.edit.periods : s.edit.slots;
    if (list[Number(i)]) list[Number(i)][key] = key === 'minutes' ? Number(e.target.value) : e.target.value;
    return;
  }
  if (e.target.id === 'photo-input') { const box = $('report-text'); if (box) s.draft.text = box.value; addPhotos([...e.target.files]); e.target.value = ''; }
});
document.addEventListener('input', (e) => {
  if (e.target.id === 'report-text') s.draft.text = e.target.value;
  if (e.target.dataset.dim != null) s.sliding = true;  // no redraw under a finger on a dimmer
});

// --- drawing -----------------------------------------------------------------------
// The screen's four pages (the owner, 23 December 2026: docs/ui-kit/student-app.html), the schedule
// editors (#/schedule/heating, #/schedule/towel), and the old addresses alerts on phones still use
const OLD = { use: 'energy', messages: 'building', report: 'building' };
function tab() { const t0 = (location.hash.replace(/^#\//, '') || 'home').split('/')[0]; return OLD[t0] || t0; }
function sub() { return (location.hash.replace(/^#\//, '').split('/')[1]) || ''; }
function messages() { return (s.flat && s.flat.messages) || []; }
function unread() { return messages().filter((m) => !s.seen.has(m.id)).length; }
// Bars' widths can't be written in the page (its Content-Security-Policy allows no inline styles)
function widths() {
  for (const el of document.querySelectorAll('[data-w]')) el.style.width = `${el.dataset.w}%`;
  for (const el of document.querySelectorAll('[data-l]')) el.style.left = `${el.dataset.l}%`;
}

function render(force = false) {
  if (!s.me) return;
  const tb = tab();
  for (const a of document.querySelectorAll('.tabs a')) {
    if (a.dataset.tab === tb) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  $('settings-btn').setAttribute('aria-pressed', String(tb === 'settings'));
  $('flat-name').textContent = t('Flat {flat}', { flat: s.me.flat });
  const n = unread();
  $('msg-dot').hidden = !n;
  $('msg-dot').textContent = n;
  const env = (s.flat && s.flat.environment) || {};
  $('env').innerHTML = `<div class="top__temp">${env.temperature == null ? '' : esc(deg(env.temperature))}</div><div class="top__sub">${env.humidity == null ? '' : esc(t('Humidity {pct}%', { pct: Math.round(env.humidity) }))}</div>`;
  const keep = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.act;
  const typing = document.activeElement && document.activeElement.id === 'report-text';
  if (typing && tb === 'building' && !force) return;  // live updates never redraw under someone's typing
  // …nor under someone changing a schedule, or sliding a dimmer
  if (!force && (tb === 'schedule' || s.sliding)) return;
  // Maintenance mode: the app's controls are paused for the work (the owner, 22 December 2026); its
  // language and display can still be changed
  const paused = Boolean(s.flat && s.flat.manual) && tb !== 'settings';
  document.querySelector('.tabs').hidden = paused || tb === 'schedule';
  if (paused) pausedPage();
  else if (tb === 'energy') usePage(); else if (tb === 'building') buildingPage(); else if (tb === 'comfort') comfortPage();
  else if (tb === 'schedule') scheduleEditor(sub()); else if (tb === 'settings') settingsPage(); else homePage();
  maybeTour();
  widths();
  if (typing && $('report-text')) { const box = $('report-text'); box.focus({ preventScroll: true }); box.setSelectionRange(box.value.length, box.value.length); }
  if (keep) { const el = document.querySelector(`[data-act="${keep}"]`); if (el) el.focus({ preventScroll: true }); }
}

function pausedPage() {
  $('page').innerHTML = `<section class="card card--notify card--paused" aria-labelledby="h-paused"><div class="row"><h2 id="h-paused">${esc(t('Work in your flat'))}</h2><span class="ic">${ICONS.bell}</span></div>
    <p>${esc(t("Building management are working in your flat, so its controls are paused here until they've finished. Your heating, water and lights carry on as they are."))}</p>
    <a class="button button--wide" href="#/settings">${esc(t('Language and display'))}</a></section>`;
}

function alertsCard() {
  if (!s.push || s.push.on) return '';
  try { if (Date.now() - Number(localStorage.getItem(LATER_STORE) || 0) < 14 * 86400000) return ''; } catch { /* show it */ }
  const ios = isIos() && !standalone();
  return `<section class="card card--notify" aria-labelledby="h-notify"><div class="row"><h3 id="h-notify">${esc(t('Get alerts on this phone'))}</h3><span class="ic">${ICONS.bell}</span></div>
    <p>${esc(t("A leak in your flat, messages from building management and news on problems you've reported, even when the app's closed."))}</p>
    ${ios ? `<p class="note">${esc(t('On an iPhone, add this app to your Home Screen first (Share, then Add to Home Screen), then open it from there.'))}</p>` : ''}
    <button type="button" class="button button--gold button--wide${s.pushBusy ? ' is-pending' : ''}" data-act="push-on"${ios ? ' aria-disabled="true"' : ''}>${esc(t('Turn on alerts'))}</button>
    <button type="button" class="link" data-act="push-later">${esc(t('Not now'))}</button></section>`;
}

function homePage() {
  const f = s.flat;
  if (!f) { $('page').innerHTML = `<div class="card"><p class="card__status">${esc(s.wsUp ? t('Opening…') : t("Can't reach your flat's system right now. It'll try again by itself."))}</p></div>`; return; }
  if (!f.occupied) { $('page').innerHTML = `<div class="card"><p class="card__status">${esc(t("Your flat is shown as empty, so there's nothing to control here."))}</p></div>`; return; }
  const banners = (f.alerts || []).map((a) => `<div class="banner banner--${a.level === 'red' ? 'red' : 'amber'}" role="alert">${a.id === 'leak' || a.id === 'water_off' ? ICONS.water : ICONS.alert}<span>${esc(t(a.text))}</span></div>`);
  if (!f.reachable) banners.push(`<div class="banner banner--amber">${ICONS.offline}<span>${esc(t("Your floor's system isn't answering right now, so changes can't be made from here. It'll try again; the wall switches still work."))}</span></div>`);
  const newest = messages().filter((m) => !s.seen.has(m.id));
  if (newest.length) {
    const more = newest.length > 1 ? ` <strong>${esc(t('+{n} more', { n: newest.length - 1 }))}</strong>` : '';
    banners.push(`<button type="button" class="banner banner--message" data-act="msg-read" aria-label="${esc(t('{n} new messages from your building', { n: newest.length }))}: ${esc(newest[0].text)}">${ICONS.message}<span><strong>${newest[0].level === 'important' ? esc(t('Important')) + ': ' : ''}</strong>${esc(newest[0].text.length > 140 ? `${newest[0].text.slice(0, 137)}…` : newest[0].text)}${more}</span></button>`);
  }
  // Only what this flat's devices can do: a part it hasn't got is left out (every building differs)
  const cards = [alertsCard()];
  if ((f.lights || []).length) cards.push(lightsCard(f));
  if (f.heating) cards.push(heatingCard(f.heating));
  const small = [f.ventilation ? airCard(f.ventilation) : '', f.towel_rail ? towelCard(f.towel_rail) : ''].filter(Boolean);
  if (small.length) cards.push(`<div class="pair${small.length === 1 ? ' pair--one' : ''}">${small.join('')}</div>`);
  if (cards.length === 1) cards.push(`<section class="card"><p class="card__status">${esc(t("There's nothing in your flat to control from here yet."))}</p></section>`);
  $('page').innerHTML = `${banners.join('')}${cards.join('')}`;
}

// Lights: a tap switches one; a light that dims has a slider under it (the owner, 23 December 2026)
function lightsCard(f) {
  const tiles = f.lights.map((l) => {
    const p = s.lights.has(l.circuit);
    const on = p ? s.lights.get(l.circuit) : l.on;
    const offline = l.on === null && !p;
    const pct = l.dims && on ? (s.dim.has(l.circuit) ? s.dim.get(l.circuit) : l.brightness || 100) : null;
    const state = offline ? t('Not responding') : p ? (on ? t('Turning on…') : t('Turning off…')) : on ? (pct != null ? t('On · {pct}%', { pct }) : t('On')) : t('Off');
    const tile = `<button type="button" class="tile${on && !offline ? ' is-on' : ''}${offline ? ' is-offline' : ''}${p ? ' is-pending' : ''}" data-act="light" data-circuit="${l.circuit}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${esc(l.name)}, ${esc(state.replace('…', ''))}">${ICONS.light}<span class="tile__name">${esc(l.name)}</span><span class="tile__state">${esc(state)}</span></button>`;
    if (!l.dims || offline) return tile;
    return `<div class="dimmable${on ? ' is-on' : ''}">${tile}<label class="dimmer"><span class="visually-hidden">${esc(t('How bright: {name}', { name: l.name }))}</span>
      <input type="range" min="1" max="100" step="1" value="${pct ?? 100}" data-dim="${l.circuit}" aria-label="${esc(t('How bright: {name}', { name: l.name }))}"></label></div>`;
  }).join('');
  return `<section class="card" aria-labelledby="h-lights"><div class="card__head"><h2 id="h-lights">${esc(t('Lights'))}</h2>
      ${f.lights.length > 1 ? `<button type="button" class="link${s.allOff ? ' is-pending' : ''}" data-act="all-off">${esc(t('All off'))}</button>` : ''}</div><div class="tiles">${tiles}</div></section>`;
}

// Heating: half degrees, how it's doing, and what the schedule does next
function heatingCard(h) {
  const target = s.heat ? s.heat.target : h.target;
  const locked = (h.override && h.override.target != null) || !h.online;
  let hs;
  if (!h.online) hs = t("The heating isn't responding");
  else if (h.override && h.override.target != null) hs = t('Set by building management');
  else if (s.heat) hs = s.heat.sending ? t('Setting…') : t('Set to {deg}', { deg: deg(target) });
  else if (h.current != null) hs = h.heating ? t('Now {deg} · warming up', { deg: deg(h.current) }) : t('Now {deg}', { deg: deg(h.current) });
  else hs = '';
  const next = h.next && !locked ? `<a class="next" href="#/schedule/heating">${ICONS.clock}<span>${esc(t('On your schedule: {deg} at {time}', { deg: deg(h.next.target), time: timeText(h.next.at) }))}</span><b>${esc(t('Change'))}</b></a>` : '';
  return `<section class="card" aria-labelledby="h-heat"><h2 id="h-heat">${esc(t('Heating'))}</h2>
    <div class="heat"><button type="button" class="round" data-act="cooler" aria-label="${esc(t('Lower the heating'))}" aria-disabled="${locked}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/></svg></button>
      <output class="heat__target${s.heat ? ' is-pending' : ''}" aria-live="polite" aria-label="${esc(t('Heating set to {deg}', { deg: deg(target) }))}">${esc(deg(target))}</output>
      <button type="button" class="round" data-act="warmer" aria-label="${esc(t('Raise the heating'))}" aria-disabled="${locked}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button></div>
    <p class="card__status">${esc(hs)}</p>${next}</section>`;
}

// Fresh air: Boost, for how long (the building's longest at most)
function airCard(v) {
  const left = v.boost_until ? Math.max(1, Math.ceil((v.boost_until * 1000 - now().getTime()) / 60000)) : 0;
  const purging = Boolean(v.purge_until) && v.mode === 'purge';
  const mode = !v.online ? t('Not responding') : v.override ? t('{mode} · set by building management', { mode: t(MODE_NAMES[v.mode] || 'Set') })
    : purging ? t('Clearing the air · building management') : left ? t('Boosting · {n} min left', { n: left }) : v.shower ? t('Boosting after a shower') : t(MODE_NAMES[v.mode] || '–');
  const lengths = [15, 30, 60].filter((m) => m <= (v.boost_max || 60));
  const pick = lengths.includes(s.boostFor) ? s.boostFor : (lengths.includes(v.boost_minutes) ? v.boost_minutes : lengths[lengths.length - 1]);
  const off = !v.online || !!v.override || purging;
  const chips = left || v.shower || off ? '' : `<div class="minis" role="group" aria-label="${esc(t('How long'))}">${lengths.map((m) => `<button type="button" class="mini${m === pick ? ' is-on' : ''}" data-act="boost-for" data-m="${m}" aria-pressed="${m === pick}">${esc(t('{n} min', { n: m }))}</button>`).join('')}</div>`;
  return `<section class="card card--small" aria-labelledby="h-air"><h2 id="h-air">${esc(t('Fresh air'))}</h2>
    <p class="small__state">${esc(mode)}</p>
    <button type="button" class="button button--gold button--wide${left ? ' is-active' : ''}${s.boost ? ' is-pending' : ''}" data-act="boost" data-m="${pick}" aria-disabled="${off}">${esc(left || v.shower ? t('Stop the boost') : t('Boost for {m} min', { m: pick }))}</button>${chips}</section>`;
}

// The towel rail: on for a while, more time, off, and how warm (never above the building's highest)
function towelCard(tr) {
  const on = s.towel != null ? s.towel : tr.on;
  const until = tr.until && on ? t('Goes off by itself at {time}', { time: timeText(tr.until) }) : '';
  const temp = s.towelTemp != null ? s.towelTemp : tr.temperature;
  return `<section class="card card--small" aria-labelledby="h-towel"><h2 id="h-towel">${esc(t('Towel rail'))}</h2>
    <p class="small__state">${esc(tr.online === false ? t('Not responding') : on ? t('On · {deg}', { deg: deg(temp) }) : t('Off'))}</p>
    ${on ? `<button type="button" class="button button--wide" data-act="towel-off">${esc(t('Turn off'))}</button>
      <button type="button" class="link link--centre" data-act="towel-more">${esc(t('+{n} min', { n: tr.more || 30 }))}</button>`
    : `<button type="button" class="button button--gold button--wide" data-act="towel-on">${esc(t('On for {n} min', { n: tr.minutes || 60 }))}</button>`}
    <div class="stepper" role="group" aria-label="${esc(t('Towel rail temperature'))}"><button type="button" data-act="towel-cooler" aria-label="${esc(t('Cooler'))}">−</button><b>${esc(deg(temp))}</b><button type="button" data-act="towel-warmer" aria-label="${esc(t('Warmer'))}">+</button></div>
    ${until ? `<p class="small__note">${esc(until)}</p>` : ''}</section>`;
}

// Monday is 0, as the floor counts them; the names in the flat's own language
function dayName(d, style = 'short') { return fmt(new Date(Date.UTC(2024, 0, 1 + d, 12)), { weekday: style, timeZone: 'UTC' }); }
function hm(text) { const [h, m] = String(text).split(':').map(Number); return h * 60 + m; }
function clockText(text) { const m = hm(text); return timeText(Date.UTC(2024, 0, 1, Math.floor(m / 60), m % 60) / 1000 - 0); }
function weekBars(rows) {
  return `<div class="week">${[0, 1, 2, 3, 4, 5, 6].map((d) => `<div class="week__d"><span>${esc(dayName(d))}</span><i class="week__bar">${rows(d).map(([a, b]) => `<b data-l="${(a / 1440 * 100).toFixed(2)}" data-w="${((b - a) / 1440 * 100).toFixed(2)}"></b>`).join('')}</i></div>`).join('')}
    <div class="week__axis"><span></span><span>${esc(clockText('00:00'))}</span><span>${esc(clockText('12:00'))}</span><span>${esc(clockText('23:59'))}</span></div></div>`;
}
function heatSummary(h) {
  if (!h || !h.periods) return t('Not set up yet');
  const first = h.periods[0];
  const head = first ? t('{deg} from {from} to {to}', { deg: deg(first.target), from: clockText(first.from), to: clockText(first.to) }) + (h.periods.length > 1 ? ` +${h.periods.length - 1}` : '') : '';
  return [head, t('Otherwise {rest}', { rest: deg(h.rest) })].filter(Boolean).join(' · ');
}

function comfortPage() {
  const f = s.flat;
  if (!f) { homePage(); return; }
  const h = f.heating, tr = f.towel_rail;
  const rows = [];
  if (h) {
    const hs = h.schedule;
    rows.push(`<div class="sched"><span class="ic">${ICONS.heat}</span><a class="sched__text" href="#/schedule/heating"><b>${esc(t('Heating'))}</b><small>${esc(hs ? heatSummary(hs) : t('Not set up yet'))}</small></a>
      ${hs ? toggle('sched-on', hs.on, t('Heating schedule'), '', ' data-kind="heating" data-quiet="1"') : `<a class="pill pill--gold" href="#/schedule/heating">${esc(t('Set it up'))}</a>`}</div>`);
    if (hs && hs.on) rows.push(weekBars((d) => hs.periods.filter((p) => p.days.includes(d)).map((p) => [hm(p.from), hm(p.to)])));
  }
  if (tr) {
    const ts = tr.schedule;
    const first = ts && ts.slots[0];
    const said = first ? t('{time} for {n} min at {deg}', { time: clockText(first.at), n: first.minutes, deg: deg(first.temperature) }) + (ts.slots.length > 1 ? ` +${ts.slots.length - 1}` : '') : t('Not set up yet');
    rows.push(`<div class="sched"><span class="ic">${ICONS.towel}</span><a class="sched__text" href="#/schedule/towel"><b>${esc(t('Towel rail'))}</b><small>${esc(said)}</small></a>
      ${ts ? toggle('sched-on', ts.on, t('Towel rail schedule'), '', ' data-kind="towel" data-quiet="1"') : `<a class="pill pill--gold" href="#/schedule/towel">${esc(t('Set it up'))}</a>`}</div>`);
  }
  const cards = [];
  if (rows.length) cards.push(`<section class="card" aria-labelledby="h-sched"><h2 id="h-sched">${esc(t('Your schedules'))}</h2>${rows.join('')}</section>`);
  const env = f.environment || {};
  const facts = [['temperature', 'Temperature', (x) => deg(x)], ['humidity', 'Humidity', (x) => `${Math.round(x)}%`], ['co2', 'CO₂', (x) => `${Math.round(x)}`]]
    .filter(([k]) => k in env).map(([k, label, f2]) => `<div class="fact"><span>${esc(t(label))}</span><strong>${env[k] == null ? '–' : esc(f2(env[k]))}</strong></div>`);
  if (facts.length) {
    cards.push(`<section class="card" aria-labelledby="h-room"><h2 id="h-room">${esc(t('Your room'))}</h2><div class="facts">${facts.join('')}</div>
      ${env.co2 != null && env.co2 > 1500 ? `<p class="card__status">${esc(f.ventilation ? t('The air is stuffy: open a window or boost the ventilation for a while.') : t('The air is stuffy: open a window for a while.'))}</p>` : ''}</section>`);
  }
  // Going away: the building keeps the flat warm enough and dry, and warm again for the day back
  if (f.away) {
    cards.push(`<section class="card" aria-labelledby="h-away"><h2 id="h-away">${esc(t('Going away?'))}</h2><p class="card__status">${esc(t('Back on {day}', { day: dayText(f.away.back) }))}</p>
      <button type="button" class="button button--gold button--wide" data-act="away-end">${esc(t("I'm back"))}</button></section>`);
  } else {
    const tomorrow = new Date(now().getTime() + 2 * 86400000).toISOString().slice(0, 10);
    cards.push(`<section class="card" aria-labelledby="h-away"><h2 id="h-away">${esc(t('Going away?'))}</h2>
      <p class="note">${esc(t("The building looks after your flat while you're gone, warm again for when you're back"))}</p>
      <label class="field"><span>${esc(t('When are you back?'))}</span><input type="date" id="away-back" value="${esc(s.awayBack || tomorrow)}"></label>
      <button type="button" class="button button--wide" data-act="away-start">${esc(t('Start going away'))}</button></section>`);
  }
  $('page').innerHTML = cards.join('') || `<div class="card"><p class="card__status">${esc(t("There's nothing in your flat to control from here yet."))}</p></div>`;
}

function buildingPage() {
  if (!s.reports) loadReports();
  const f = s.flat || {};
  const list = messages();
  const msgs = list.length ? `<ul class="msgs">${list.map((m) => `<li class="msg${m.level === 'important' ? ' is-important' : ''}">
      <span class="msg__kind">${esc(m.level === 'important' ? t('Important') : t('From your building'))}</span>
      <p class="msg__text">${esc(m.text)}</p><span class="msg__when">${esc(t('Sent {when}', { when: whenText(m.from) }))}</span></li>`).join('')}</ul>`
    : `<p class="empty">${esc(t('No messages from your building right now.'))}</p>`;
  let changed = false;
  for (const m of list) if (!s.seen.has(m.id)) { s.seen.add(m.id); changed = true; }
  if (changed) {
    const live = new Set(list.map((m) => m.id));
    try { localStorage.setItem(SEEN_STORE, JSON.stringify([...s.seen].filter((x) => live.has(x)))); } catch { /* this visit only */ }
    $('msg-dot').hidden = true;
  }
  const w = f.water;
  const water = w && w.valve != null ? `<section class="card" aria-labelledby="h-water"><h2 id="h-water">${esc(t('Water'))}</h2><p>${esc(w.latched || w.leak ? t("Off: water was found under your shower. Building management will turn it back on once it's safe.")
    : w.valve === 'closed' ? t('Off: building management have turned it off.') : w.valve === 'open' ? t('On') : t('Not known right now'))}</p></section>` : '';
  $('page').innerHTML = `<section class="card" aria-labelledby="h-msgs"><h2 id="h-msgs">${esc(t('Messages from building management'))}</h2>${msgs}</section>${water}${reportHtml()}`;
}

// --- the schedule editors (docs/ui-kit/student-app.html) --------------------------------------
function clampT(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }
function startEdit(kind) {
  const f = s.flat;
  if (kind === 'heating') {
    const h = f.heating;
    const warm = clampT(21, h.min, h.max);
    s.edit = { kind, ...(h.schedule ? JSON.parse(JSON.stringify(h.schedule)) : { on: true, rest: clampT(18, h.min, h.max), periods: [
      { days: [0, 1, 2, 3, 4], from: '07:00', to: '09:00', target: warm }, { days: [0, 1, 2, 3, 4], from: '17:00', to: '23:00', target: warm },
      { days: [5, 6], from: '09:00', to: '23:00', target: warm }] }) };
  } else {
    const tr = f.towel_rail;
    s.edit = { kind, ...(tr.schedule ? JSON.parse(JSON.stringify(tr.schedule)) : { on: true, slots: [{ days: [0, 1, 2, 3, 4, 5, 6], at: '07:00', minutes: 45, temperature: tr.temperature, on: true }] }) };
  }
}
function dayChips(i, days) {
  return `<div class="days" role="group" aria-label="${esc(t('Days'))}">${[0, 1, 2, 3, 4, 5, 6].map((d) => `<button type="button" class="day${days.includes(d) ? ' is-on' : ''}" data-act="ed-day" data-i="${i}" data-d="${d}" aria-pressed="${days.includes(d)}" aria-label="${esc(dayName(d, 'long'))}">${esc(dayName(d, 'narrow'))}</button>`).join('')}</div>`;
}
function scheduleEditor(kind) {
  const f = s.flat;
  if (!f || !['heating', 'towel'].includes(kind) || (kind === 'heating' ? !f.heating : !f.towel_rail)) { location.hash = '#/comfort'; return; }
  if (!s.edit || s.edit.kind !== kind) startEdit(kind);
  const e = s.edit;
  const back = `<div class="ed-head"><a class="round round--small" href="#/comfort" aria-label="${esc(t('Back'))}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></a>
    <h1>${esc(t(kind === 'heating' ? 'Heating schedule' : 'Towel rail schedule'))}</h1>${toggle('ed-on', e.on, t('On'), '')}</div>`;
  let body;
  if (kind === 'heating') {
    const h = f.heating;
    body = e.periods.map((p, i) => `<section class="card period"><div class="card__head"><h2>${esc(t('Warm time {n}', { n: i + 1 }))}</h2><button type="button" class="link link--red" data-act="ed-remove" data-i="${i}">${esc(t('Remove'))}</button></div>
        ${dayChips(i, p.days)}
        <div class="times"><label><span>${esc(t('From'))}</span><input type="time" value="${esc(p.from)}" data-ed="${i}:from"></label><label><span>${esc(t('To'))}</span><input type="time" value="${esc(p.to)}" data-ed="${i}:to"></label>
        <div class="stepper" role="group" aria-label="${esc(t('Temperature'))}"><button type="button" data-act="ed-temp" data-i="${i}" data-dir="-1" aria-label="${esc(t('Cooler'))}">−</button><b>${esc(deg(p.target))}</b><button type="button" data-act="ed-temp" data-i="${i}" data-dir="1" aria-label="${esc(t('Warmer'))}">+</button></div></div></section>`).join('')
      + (e.periods.length < 6 ? `<button type="button" class="add" data-act="ed-add">${esc(t('Add a warm time'))}</button>` : '')
      + `<section class="card period"><div class="card__head"><h2>${esc(t('The rest of the day'))}</h2></div><p class="note">${esc(t('Cooler, to save energy'))}</p>
        <div class="stepper" role="group" aria-label="${esc(t('The rest of the day'))}"><button type="button" data-act="ed-rest" data-dir="-1" aria-label="${esc(t('Cooler'))}">−</button><b>${esc(deg(e.rest))}</b><button type="button" data-act="ed-rest" data-dir="1" aria-label="${esc(t('Warmer'))}">+</button></div></section>
      <p class="info">${esc(t('The building keeps heating between {lo} and {hi}. A change on the screen or here lasts until your next scheduled time.', { lo: deg(h.min), hi: deg(h.max) }))}</p>`;
  } else {
    const tr = f.towel_rail;
    const lengths = [15, 30, 45, 60, 90, 120, 150, 180].filter((m) => m <= (tr.max_minutes || 180));
    body = e.slots.map((sl, i) => `<section class="card period"><div class="card__head"><h2>${esc(t('Time {n}', { n: i + 1 }))}</h2>${toggle('ed-slot-on', sl.on !== false, t('On'), '', ` data-i="${i}"`)}</div>
        ${dayChips(i, sl.days)}
        <div class="times"><label><span>${esc(t('Starts at'))}</span><input type="time" value="${esc(sl.at)}" data-ed="${i}:at"></label>
        <label><span>${esc(t('For'))}</span><select data-ed="${i}:minutes">${lengths.map((m) => `<option value="${m}"${m === sl.minutes ? ' selected' : ''}>${esc(t('{n} min', { n: m }))}</option>`).join('')}</select></label>
        <div class="stepper" role="group" aria-label="${esc(t('Temperature'))}"><button type="button" data-act="ed-temp" data-i="${i}" data-dir="-1" aria-label="${esc(t('Cooler'))}">−</button><b>${esc(deg(sl.temperature))}</b><button type="button" data-act="ed-temp" data-i="${i}" data-dir="1" aria-label="${esc(t('Warmer'))}">+</button></div></div>
        <button type="button" class="link link--red" data-act="ed-remove" data-i="${i}">${esc(t('Remove'))}</button></section>`).join('')
      + (e.slots.length < 6 ? `<button type="button" class="add" data-act="ed-add">${esc(t('Add a time'))}</button>` : '')
      + `<p class="info">${esc(t("At most {hours} hours at a time and {deg}, set by the building. Off while you're away or the flat is empty.", { hours: (tr.max_minutes || 180) / 60, deg: deg(tr.max_temperature || 60) }))}</p>`;
  }
  $('page').innerHTML = `${back}${body}<div class="ed-foot"><a class="button" href="#/comfort">${esc(t('Cancel'))}</a><button type="button" class="button button--gold${s.saving ? ' is-pending' : ''}" data-act="ed-save">${esc(t('Save'))}</button></div>`;
}
async function editClick(a, el) {
  const e = s.edit;
  if (!e) return;
  const i = Number(el.dataset.i);
  const list = e.kind === 'heating' ? e.periods : e.slots;
  if (a === 'ed-on') e.on = !e.on;
  else if (a === 'ed-slot-on') list[i].on = list[i].on === false;
  else if (a === 'ed-day') { const d = Number(el.dataset.d); const days = list[i].days; list[i].days = days.includes(d) ? days.filter((x) => x !== d) : [...days, d].sort(); }
  else if (a === 'ed-remove') list.splice(i, 1);
  else if (a === 'ed-add') {
    if (e.kind === 'heating') list.push({ days: [0, 1, 2, 3, 4], from: '12:00', to: '14:00', target: clampT(21, s.flat.heating.min, s.flat.heating.max) });
    else list.push({ days: [0, 1, 2, 3, 4, 5, 6], at: '19:00', minutes: 30, temperature: s.flat.towel_rail.temperature, on: true });
  } else if (a === 'ed-temp') {
    const dir = Number(el.dataset.dir);
    if (e.kind === 'heating') { const h = s.flat.heating; list[i].target = clampT(Math.round((list[i].target + dir * h.step) * 10) / 10, h.min, h.max); }
    else list[i].temperature = clampT(list[i].temperature + dir, 30, s.flat.towel_rail.max_temperature || 60);
  } else if (a === 'ed-rest') { const h = s.flat.heating; e.rest = clampT(Math.round((e.rest + Number(el.dataset.dir) * h.step) * 10) / 10, h.min, h.max); }
  else if (a === 'ed-save') {
    s.saving = true; render(true);
    const { kind, ...data } = e;
    const r = await send('schedule.set', { [kind]: data });
    s.saving = false;
    if (r.ok) { toast('Schedule saved.'); s.edit = null; location.hash = '#/comfort'; await refresh(); return; }
  }
  render(true);
}

// --- the first-time tour, once per tenancy (docs/ui-kit/student-tour.html) ----------------------
function tourSteps() {
  const f = s.flat || {};
  const steps = [{ id: 'welcome' }];
  if ((f.lights || []).length || f.heating) steps.push({ id: 'controls', tab: 'home', sel: '#h-lights, #h-heat', title: 'Lights and heating', text: "Tap a light to switch it; slide a dimmer to set how bright. Heating goes up and down in half degrees, within the building's range." });
  if (f.heating || f.towel_rail) steps.push({ id: 'schedules', tab: 'comfort', sel: '#h-sched', title: 'Set it and forget it', text: 'Warm the flat for when you get up and get home, and have a warm towel ready in the morning. Your schedules run by themselves.' });
  if (f.ventilation || f.towel_rail) steps.push({ id: 'air', tab: 'home', sel: '#h-air, #h-towel', title: 'Fresh air, the towel rail and going away', text: 'Boost the fresh air after a shower, warm the towel rail, and tell the building when you go away (Comfort).' });
  steps.push({ id: 'pages', tab: 'home', sel: '.tabs', title: "Four pages, like your room's screen", text: 'Home for the controls, Comfort for schedules and going away, Energy for your use, Building for messages and reporting a problem. See this tour again from the globe.' });
  return steps;
}
function maybeTour() {
  const f = s.flat;
  const urgent = f && (f.alerts || []).some((a) => a.level === 'red');
  if (s.tour == null && f && f.occupied && !f.manual && (f.tour || s.tourAgain) && !s.tourDone && !urgent) s.tour = 0;
  if (urgent && s.tour != null) { s.tour = null; drawTour(); return; }
  drawTour();
}
function drawTour() {
  for (const el of document.querySelectorAll('.tour-lift')) el.classList.remove('tour-lift');
  const old = $('tour');
  if (s.tour == null) { if (old) old.remove(); return; }
  const steps = tourSteps();
  const step = steps[s.tour];
  if (!step) { endTour(); return; }
  if (step.tab && tab() !== step.tab) { location.hash = `#/${step.tab}`; return; }
  const box = old || Object.assign(document.createElement('div'), { id: 'tour' });
  box.className = `tour${step.id === 'welcome' ? ' tour--welcome' : ''}`;
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  const n = steps.length;
  if (step.id === 'welcome') {
    box.innerHTML = `<div class="tour__dim"></div><div class="tour__welcome"><img src="app/mark.svg" alt=""><h2 id="tour-title">${esc(t('Welcome to Flat {flat}', { flat: s.me.flat }))}</h2>
      <p>${esc(t('Your flat on your phone. A quick look round takes under a minute.'))}</p>
      <button type="button" class="button button--gold" data-act="tour-next">${esc(t('Show me round'))}</button><button type="button" class="link" data-act="tour-skip">${esc(t('Not now'))}</button></div>`;
  } else {
    const targets = [...document.querySelectorAll(step.sel)].map((el) => el.closest('.card, .tabs, .pair') || el);
    for (const el of targets) el.classList.add('tour-lift');
    const last = s.tour === n - 1;
    box.innerHTML = `<div class="tour__dim"></div><div class="tour__tip"><span class="tour__step">${esc(t('Step {n} of {m}', { n: s.tour + 1, m: n }))}</span><h2 id="tour-title">${esc(t(step.title))}</h2><p>${esc(t(step.text))}</p>
      <div class="tour__foot"><span class="tour__dots">${steps.map((_, k) => `<i class="${k === s.tour ? 'is-on' : ''}"></i>`).join('')}</span>${last ? '' : `<button type="button" class="link" data-act="tour-skip">${esc(t('Skip'))}</button>`}
      <button type="button" class="button button--gold" data-act="tour-next">${esc(t(last ? 'Done' : 'Next'))}</button></div></div>`;
    const tip = box.querySelector('.tour__tip');
    if (targets.length) {
      // The parts it's about, all in view, with the card in whichever space has room: below them, else above
      const top = Math.min(...targets.map((el) => el.getBoundingClientRect().top)) + scrollY;
      const bottom = Math.max(...targets.map((el) => el.getBoundingClientRect().bottom)) + scrollY;
      const head = (document.querySelector('.top') || { offsetHeight: 0 }).offsetHeight;
      const foot = targets.some((el) => el.matches('.tabs')) ? 0 : (document.querySelector('.tabs') || { offsetHeight: 0 }).offsetHeight;
      const room = 250;
      if (!targets.some((el) => el.matches('.tabs'))) {
        if (bottom - top + room + head + foot + 30 <= innerHeight) scrollTo(0, Math.max(0, top - head - 12));
        else scrollTo(0, Math.max(0, bottom - (innerHeight - foot - 12)));
      }
      const t2 = top - scrollY, b2 = bottom - scrollY;
      const below = innerHeight - foot - b2 >= room;
      tip.classList.toggle('is-above', !below);
      tip.style.top = below ? `${Math.round(b2 + 14)}px` : '';
      tip.style.bottom = below ? '' : `${Math.round(innerHeight - Math.max(t2, head + room) + 14)}px`;
    }
  }
  box.setAttribute('aria-labelledby', 'tour-title');
  if (!old) document.body.appendChild(box);
}
function endTour() {
  s.tour = null;
  s.tourDone = true;
  s.tourAgain = false;
  drawTour();
  send('tour.done');
}

function opt(act, val, on, label, extra = '') {
  return `<button type="button" class="opt${on ? ' is-on' : ''}" data-act="${act}" data-value="${val}" aria-pressed="${on}"${extra}>${esc(label)}</button>`;
}
function toggle(act, on, label, small, extra = '') {
  return `<button type="button" class="switch" data-act="${act}" role="switch" aria-checked="${on}"${extra}><span>${esc(label)}${small ? `<small>${esc(small)}</small>` : ''}</span><i class="switch__track${on ? ' is-on' : ''}"></i></button>`;
}

function settingsPage() {
  const lang = getLang();
  const langs = LANGS.map(([code, name]) => `<button type="button" class="opt${code === lang ? ' is-on' : ''}" data-act="lang" data-lang="${code}" lang="${code}" aria-pressed="${code === lang}">${esc(name)}</button>`).join('');
  const p = (s.push && s.push.prefs) || { messages: true, reports: true, air: false };
  const on = Boolean(s.push && s.push.on);
  const ios = isIos() && !standalone();
  const pushRows = on || !s.push ? [
    toggle('pref', true, t('A leak or the water turned off'), t('Always on while alerts are on'), ' aria-disabled="true" data-pref="alerts"'),
    toggle('pref', p.messages, t('Messages from building management'), '', ' data-pref="messages"'),
    toggle('pref', p.reports, t("News on problems you've reported"), '', ' data-pref="reports"'),
    toggle('pref', p.air, t('Fresh-air reminders'), t("When your room's air gets stale"), ' data-pref="air"'),
  ].join('') : '';
  $('page').innerHTML = `
    <section class="card" aria-labelledby="h-lang"><h2 id="h-lang">${esc(t('Language · your flat'))}</h2><div class="opts opts--4">${langs}</div>
      <p class="note">${esc(t("Changing it here changes your flat's screen too."))}</p></section>
    <section class="card" aria-labelledby="h-size"><h2 id="h-size">${esc(t('Text size · this phone'))}</h2>
      <div class="opts">${opt('size', 0, !s.display.size, t('Standard'))}${opt('size', 1, s.display.size === 1, t('Larger'), ' data-l="1"')}${opt('size', 2, s.display.size === 2, t('Largest'), ' data-l="2"')}</div>
      ${toggle('contrast', s.display.contrast, t('High contrast'), t('Stronger colours and outlines'))}
      ${toggle('calm', s.display.calm, t('Less motion'), t("Follows your phone's own setting too"))}</section>
    <section class="card" aria-labelledby="h-alerts"><h2 id="h-alerts">${esc(t('Alerts on this phone'))}</h2>
      ${pushRows}
      ${on ? `<button type="button" class="button button--wide${s.pushBusy ? ' is-pending' : ''}" data-act="push-off">${esc(t('Turn off alerts on this phone'))}</button>`
    : `<button type="button" class="button button--gold button--wide${s.pushBusy ? ' is-pending' : ''}" data-act="push-on"${ios ? ' aria-disabled="true"' : ''}>${esc(t('Turn on alerts'))}</button>`}
      ${ios ? `<p class="note">${esc(t('On an iPhone, add this app to your Home Screen first (Share, then Add to Home Screen), then open it from there.'))}</p>` : ''}</section>
    <section class="card" aria-labelledby="h-more"><h2 id="h-more">${esc(t('Your flat on your phone'))}</h2>
      <button type="button" class="button button--wide" data-act="tour-again">${esc(t('Show me round again'))}</button>
      <p class="card__status">${esc(t('Your access ends with your tenancy, on {day}.', { day: dayText(s.me.ends) }))}</p>
      <button type="button" class="button button--wide" data-act="sign-out">${esc(t('Sign out of this phone'))}</button></section>
    <p class="version" id="app-version" lang="en" dir="ltr">v${esc(PAGE_VERSION || '–')} · ${esc(PAGE_BUILD.slice(0, 6) || '–')}</p>`;
  for (const el of document.querySelectorAll('[data-act="pref"]')) {
    if (el.dataset.pref === 'alerts') { el.disabled = true; continue; }
    if (!on) el.setAttribute('aria-disabled', 'true');
  }
}

function reportHtml() {
  const f = s.flat || {};
  const kinds = REPORTS.filter(([, , needs]) => !needs || (needs === 'lights' ? (f.lights || []).length : f[needs]));
  const chips = kinds.map(([what, name]) => `<button type="button" class="opt${s.draft.what === what ? ' is-on' : ''}" data-act="report-what" data-what="${what}" aria-pressed="${s.draft.what === what}">${esc(t(name))}</button>`).join('');
  const photos = s.draft.photos.map((p, i) => `<div class="photo"><img src="${p}" alt="${esc(t('Photo {n}', { n: i + 1 }))}"><button type="button" class="photo__x" data-act="photo-remove" data-n="${i}" aria-label="${esc(t('Remove photo {n}', { n: i + 1 }))}">${ICONS.close}</button></div>`).join('');
  const add = s.draft.photos.length < PHOTOS_MAX ? `<button type="button" class="photo photo--add" data-act="photo-add">${esc(t('+ Photo'))}</button>` : '';
  const list = (s.reports || []).map((r) => {
    const at = STAGES.findIndex(([k]) => k === r.stage);
    const steps = STAGES.map(([k, name], i) => `<span class="${i <= at ? 'is-on' : ''}"${i === at ? ' aria-current="step"' : ''}>${esc(t(name))}</span>`).join('');
    const sub = [whenText(r.created), r.from === 'screen' ? t('from the screen') : '', r.photos ? t('{n} photos', { n: r.photos }) : '',
      r.stage === 'done' && r.closed ? t('done {day}', { day: fmt(new Date(r.closed * 1000), { day: 'numeric', month: 'long' }) }) : ''].filter(Boolean).join(' · ');
    return `<li class="rep"><b>${esc(t(r.title))}</b>${r.text ? `<p>${esc(r.text)}</p>` : ''}<small>${esc(sub)}</small><div class="steps" aria-label="${esc(t('How it\'s going'))}">${steps}</div></li>`;
  }).join('');
  return `
    <section class="card" aria-labelledby="h-report"><h2 id="h-report">${esc(t('Report a problem'))}</h2>
      <div class="opts" role="group" aria-label="${esc(t("What it's about"))}">${chips}</div>
      <label class="field field--area"><span>${esc(t("What's happening (optional)"))}</span><textarea id="report-text" rows="3" maxlength="500">${esc(s.draft.text)}</textarea></label>
      <div class="photos">${photos}${add}</div>
      <input type="file" id="photo-input" accept="image/*" multiple hidden>
      <button type="button" class="button button--gold button--wide${s.sending ? ' is-pending' : ''}" data-act="report-send">${esc(t('Send to facilities'))}</button>
      <p class="note">${esc(t('For an emergency, call the number by your door.'))}</p></section>
    <section class="card" aria-labelledby="h-reports"><h2 id="h-reports">${esc(t('Your reports'))}</h2>
      ${s.reports == null ? `<p class="card__status">${esc(t('Opening…'))}</p>` : list ? `<ul class="reps">${list}</ul>` : `<p class="empty">${esc(t("You haven't reported anything yet."))}</p>`}</section>`;
}

function chart(series, avg, unit) {
  const vals = series.map((v) => v || 0);
  const max = Math.max(...vals, avg || 0, 0.001);
  const n = vals.length;
  const W = 320; const H = 110; const bw = W / n;
  const bars = vals.map((v, i) => `<rect class="bar" x="${(i * bw + bw * 0.15).toFixed(1)}" y="${(H - 16 - (v / max) * (H - 24)).toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${((v / max) * (H - 24)).toFixed(1)}" rx="2"></rect>`).join('');
  const ay = avg != null ? (H - 16 - (avg / max) * (H - 24)).toFixed(1) : null;
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(t("Each day's {unit}, in the table below", { unit: t(unit) }))}">${bars}${ay != null ? `<line class="avg" x1="0" x2="${W}" y1="${ay}" y2="${ay}"></line>` : ''}</svg>`;
}

function compare(mine, avg, what) {
  if (mine === 0) return `<p class="compare">${esc(t(what === 'electricity' ? 'No electricity used in these days.' : 'No water used in these days.'))}</p>`;
  if (mine == null || avg == null || !avg) return '';
  const pct = Math.round((mine - avg) / avg * 100);
  if (Math.abs(pct) < 5) return `<p class="compare">${esc(t(what === 'electricity' ? 'About the same electricity as the average flat here.' : 'About the same water as the average flat here.'))}</p>`;
  const key = `{pct}% ${pct < 0 ? 'less' : 'more'} ${what} than the average flat here.`;
  return `<p class="compare">${esc(t(key, { pct: Math.abs(pct) }))}</p>`;
}

// Tips from the flat's own figures and settings (never a guess at money saved)
function tips(u) {
  const f = s.flat || {};
  const out = [];
  const h = f.heating;
  if (h && h.target != null && h.target > 21 && !(h.override && h.override.target != null)) {
    out.push(['heat', t('A degree lower saves about 10%'), t('Your heating is at {deg}; 21° keeps most people comfortable.', { deg: deg(h.target) })]);
  }
  if (u.damp_hours > 0) {
    out.push(['drop', t('Your flat was damp for {n} hours', { n: Math.round(u.damp_hours) }), t('Boost the fresh air after a shower, or open a window for a few minutes. It keeps mould away.')]);
  }
  if (u.kwh != null && u.average && u.average.kwh && u.kwh > u.average.kwh * 1.15) {
    out.push(['plug', t('Lights and sockets left on?'), t('All lights off on the screen or here switches every light off when you go out.')]);
  }
  if (f.towel_rail) out.push(['clock', t('The towel rail runs on a timer'), t('An hour after a shower is usually enough.')]);
  if (!f.away) out.push(['bag', t('Going home for the weekend?'), t('Set Going away on your flat\'s screen and the building keeps it warm enough and dry while you\'re gone.')]);
  return out.slice(0, 3);
}

function bar(label, value, max, unit, cls = '') {
  const w = max ? Math.max(2, Math.round((value / max) * 100)) : 0;
  return `<div class="hbar"><span>${esc(label)}</span><i class="hbar__track"><b class="hbar__fill${cls}" data-w="${w}"></b></i><span class="hbar__v">${esc(value.toFixed(1))}${unit ? ` ${esc(unit)}` : ''}</span></div>`;
}

function usePage() {
  if (!s.use) {
    $('page').innerHTML = `<div class="card"><p class="card__status">${esc(t('Working out your figures…'))}</p></div>`;
    api('GET', `/api/usage?days=${s.useDays}`).then((r) => { if (tab() !== 'energy') return; s.use = r; render(); });
    return;
  }
  const u = s.use;
  const seg = `<div class="seg" role="group" aria-label="${esc(t('How far back'))}">${[[7, 'Last 7 days'], [30, 'Last 30 days']].map(([d, l]) => `<button type="button" data-act="use-days" data-days="${d}" aria-pressed="${s.useDays === d}">${esc(t(l))}</button>`).join('')}</div>`;
  if (!u.ok) { $('page').innerHTML = `${seg}<div class="card"><p class="card__status">${esc(t(u.error || "Your figures can't be shown right now."))}</p></div>`; return; }
  if (u.missing && u.kwh == null) { $('page').innerHTML = `${seg}<div class="card"><p class="card__status">${esc(t('There are no figures for your flat yet. They start from the day your tenancy began.'))}</p></div>`; return; }
  const days = (u.series.kwh || []).length;
  const at = (i) => new Date(((u.buckets || [])[i] || 0) * 1000);
  const label = (i) => (u.period === 'hour' ? `${fmt(at(i), { weekday: 'short' })} ${timeText(at(i).getTime() / 1000)}` : fmt(at(i), { weekday: 'short', day: 'numeric', month: 'short' }));
  const table = (key, unit, dp) => `<details><summary>${esc(t('The figures'))}</summary><table><thead><tr><th>${esc(t('Day'))}</th><th>${esc(unit)}</th></tr></thead><tbody>${(u.series[key] || []).map((v, i) => `<tr><td>${esc(label(i))}</td><td>${v == null ? '–' : Number(v).toFixed(dp)}</td></tr>`).join('')}</tbody></table></details>`;
  const avgPerBin = (tot) => (tot != null && days ? tot / days : null);
  // Against the building: their flat beside the average occupied flat, over the same days
  let against = '';
  if (u.kwh != null && u.average && u.average.kwh) {
    const top = Math.max(u.kwh, u.average.kwh);
    const pct = Math.round((u.kwh - u.average.kwh) / u.average.kwh * 100);
    const words = Math.abs(pct) < 5 ? t('About the same as the average flat.') : t(pct < 0 ? '{pct}% less than the average flat.' : '{pct}% more than the average flat.', { pct: Math.abs(pct) });
    against = `<section class="card" aria-labelledby="h-vs"><h2 id="h-vs">${esc(t(s.useDays === 7 ? 'This week, against the building' : 'These 30 days, against the building'))}</h2>
      <div class="hbars">${bar(t('Your flat'), u.kwh, top, 'kWh')}${bar(t('Building average'), u.average.kwh, top, 'kWh', ' hbar__fill--avg')}</div>
      <p class="note"><b>${esc(words)}</b>${u.cost == null ? '' : ` ${esc(t('About £{cost}.', { cost: u.cost.toFixed(2) }))}`}</p></section>`;
  }
  const went = (u.went || []).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const wentCard = went.length > 1 ? `<section class="card" aria-labelledby="h-went"><h2 id="h-went">${esc(t('Where yours went'))}</h2>
    <div class="hbars">${went.map(([k, v]) => bar(t(k), v, went[0][1], '')).join('')}</div><p class="note">${esc(t('In kWh, from your flat\'s own meters.'))}</p></section>` : '';
  const tipList = tips(u);
  const tipsCard = tipList.length ? `<section class="card" aria-labelledby="h-tips"><h2 id="h-tips">${esc(t('Tips for you'))}</h2>
    ${tipList.map(([ic, head, text]) => `<div class="tip"><span class="ic">${ICONS[ic]}</span><span><b>${esc(head)}</b>${esc(text)}</span></div>`).join('')}</section>` : '';
  $('page').innerHTML = `${seg}
    <p class="card__status">${esc(t('{first} to {last}', { first: dayText(u.first), last: dayText(u.last) }))}${u.days < s.useDays ? ` ${esc(t('(since your tenancy began)'))}` : ''}</p>
    ${against}${wentCard}${tipsCard}
    <section class="card" aria-labelledby="h-el"><h2 id="h-el">${esc(t('Electricity'))}</h2>
      <div class="big">${u.kwh == null ? '–' : `${u.kwh.toFixed(1)} kWh`}</div>
      <p class="card__status">${u.cost == null ? '' : esc(t('About £{cost}', { cost: u.cost.toFixed(2) }))}${u.carbon_kg == null ? '' : ` · ${u.carbon_kg} kg CO₂e`}</p>
      ${compare(u.kwh, u.average.kwh, 'electricity')}
      ${chart(u.series.kwh || [], avgPerBin(u.average.kwh), 'electricity in kWh')}
      ${table('kwh', 'kWh', 2)}</section>
    <section class="card" aria-labelledby="h-wa"><h2 id="h-wa">${esc(t('Water'))}</h2>
      <div class="big">${u.litres == null ? '–' : esc(t('{n} litres', { n: Math.round(u.litres).toLocaleString(locale()) }))}</div>
      <p class="card__status">${u.water_cost == null ? '' : esc(t('About £{cost}', { cost: u.water_cost.toFixed(2) }))}</p>
      ${compare(u.litres, u.average.litres, 'water')}
      ${chart(u.series.litres || [], avgPerBin(u.average.litres), 'water in litres')}
      ${table('litres', t('Litres'), 0)}</section>
    <p class="card__status">${esc(t(u.period === 'hour' ? "Each bar is an hour. The dashed line is the average flat in the building. Bills are worked out by the building's own contract; these are a guide." : "Each bar is a day. The dashed line is the average flat in the building. Bills are worked out by the building's own contract; these are a guide."))}</p>`;
}

for (const el of document.querySelectorAll('[data-icon]')) el.innerHTML = ICONS[el.dataset.icon] || '';
window.addEventListener('hashchange', () => { if (tab() === 'energy') s.use = null; if (tab() === 'building') loadReports(); if (tab() !== 'schedule') s.edit = null; render(true); window.scrollTo(0, 0); });
setInterval(() => { if (s.me && tab() === 'home') render(); }, 30000);  // the boost's minutes left
s.display = readDisplay();
applyDisplay();
useLang('en');
start();
