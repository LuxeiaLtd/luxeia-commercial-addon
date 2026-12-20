// The tenants' phone app (docs/tenant-app.md): their own flat's lights,
// heating, ventilation and water, their electricity and water use, and the
// building's messages. Talks only to the building's site controller, which
// relays each tap to the flat's floor, where it's judged as from the screen.

const NO_RESPONSE_MS = 8000;
const HEAT_WAIT_MS = 700;
const SEEN_STORE = 'luxeia_tenant_seen';  // messages read on this phone (the building's, not personal)

const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const deg = (v) => (v == null ? '–' : `${Number(v).toFixed(Number.isInteger(Number(v)) ? 0 : 1)}°`);
const MODE_NAMES = { background: 'Low', normal: 'Normal', boost: 'Boost', purge: 'Purge' };
const ICONS = {
  light: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.45 1 1.15 1 1.9v.2h5v-.2c0-.75.4-1.45 1-1.9A6 6 0 0 0 12 3Z"/></svg>',
  alert: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 21 19.5H3Z"/><path d="M12 10v4.5"/><circle cx="12" cy="17" r="0.6"/></svg>',
  water: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5s-6 6.6-6 10.5a6 6 0 0 0 12 0c0-3.9-6-10.5-6-10.5Z"/><path d="m4 4 16 16"/></svg>',
  offline: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 9a14 14 0 0 1 5-3M11 5.05A14 14 0 0 1 21.5 9M5.5 12.5a9.5 9.5 0 0 1 4-2.3M15.6 10.5a9.5 9.5 0 0 1 2.9 2M9 16a4.5 4.5 0 0 1 6 0"/><circle cx="12" cy="19" r="1"/><path d="m3 3 18 18"/></svg>',
  message: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5.5h16v10.5H9.5L5.5 19.5V16H4Z"/><path d="M8 9.5h8M8 12.5h5"/></svg>',
};

const s = {
  me: null, flat: null, offset: 0, tz: 'Europe/London',
  ws: null, wsUp: false, retry: 1000, pollTimer: null,
  lights: new Map(), heat: null, boost: false, allOff: false,
  use: null, useDays: 7, email: '', seen: new Set(), toastTimer: null,
};

async function api(method, path, body) {
  try {
    const r = await fetch(path, { method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : {}, body: body ? JSON.stringify(body) : undefined });
    const data = await r.json().catch(() => ({}));
    if (r.status === 401 && s.me) { signedOut(); return { ok: false, error: 'Sign in again.' }; }
    return { status: r.status, ...data, ok: r.ok && data.ok !== false };
  } catch {
    return { ok: false, error: "You're offline, or the building can't be reached. It'll try again." };
  }
}

function toast(text) {
  const t = $('toast');
  t.textContent = text;
  t.classList.add('is-shown');
  clearTimeout(s.toastTimer);
  s.toastTimer = setTimeout(() => t.classList.remove('is-shown'), 5000);
}

function now() { return new Date(Date.now() + s.offset); }
function fmt(d, opts) { try { return new Intl.DateTimeFormat('en-GB', { timeZone: s.tz, ...opts }).format(d); } catch { return ''; } }
function timeText(sec) { return fmt(new Date(sec * 1000), { hour: 'numeric', minute: '2-digit', hour12: true }).replace(/\s/g, '').toLowerCase(); }
function dayText(iso) { return fmt(new Date(`${iso}T12:00:00Z`), { day: 'numeric', month: 'long', year: 'numeric' }); }

// --- signing in --------------------------------------------------------------------
function showSignIn(building) {
  $('app').hidden = true;
  $('signin').hidden = false;
  $('signin-building').textContent = building ? `${building}: sign in with the email on your tenancy. There's no password: we email you a code.` : "Sign in with the email on your tenancy. There's no password: we email you a code.";
}

$('signin-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('signin-error').textContent = '';
  const go = $('signin-go');
  if ($('step-code').hidden) {
    const email = $('email').value.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) { $('signin-error').textContent = 'Give the email address on your tenancy.'; $('email').focus(); return; }
    go.disabled = true;
    const r = await api('POST', '/api/code', { email });
    go.disabled = false;
    if (!r.ok) { $('signin-error').textContent = r.error || 'That didn\'t work. Try again.'; return; }
    s.email = email;
    $('code-said').textContent = r.said;
    $('step-email').hidden = true;
    $('step-code').hidden = false;
    go.textContent = 'Sign in';
    $('code').value = '';
    $('code').focus();
  } else {
    const code = $('code').value.replace(/\D/g, '');
    if (code.length !== 6) { $('signin-error').textContent = 'The code is 6 numbers.'; $('code').focus(); return; }
    go.disabled = true;
    const r = await api('POST', '/api/sign-in', { email: s.email, code });
    go.disabled = false;
    if (!r.ok) { $('signin-error').textContent = r.error || 'That code isn\'t right.'; return; }
    await start();
  }
});
$('other-email').addEventListener('click', () => {
  $('step-code').hidden = true;
  $('step-email').hidden = false;
  $('signin-go').textContent = 'Send me a code';
  $('signin-error').textContent = '';
});

function signedOut() {
  s.me = null;
  if (s.ws) { const ws = s.ws; s.ws = null; ws.close(); }
  clearInterval(s.pollTimer);
  $('step-code').hidden = true;
  $('step-email').hidden = false;
  $('signin-go').textContent = 'Send me a code';
  showSignIn(s.building);
}

// --- the live connection -----------------------------------------------------------
function connect() {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/live`);
  s.ws = ws;
  ws.onopen = () => { s.wsUp = true; s.retry = 1000; render(); };
  ws.onmessage = (ev) => {
    let m; try { m = JSON.parse(ev.data); } catch { return; }
    if (m.type === 'flat') { s.flat = m.flat; if (m.now) s.offset = m.now * 1000 - Date.now(); render(); }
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

async function refresh() {
  const r = await api('GET', '/api/flat');
  if (r.ok) { s.flat = r.flat; s.offset = r.now * 1000 - Date.now(); s.tz = r.tz || s.tz; render(); }
}

async function start() {
  const me = await api('GET', '/api/me');
  s.building = me.building || s.building;
  if (!me.ok) { showSignIn(s.building); return; }
  s.me = me;
  s.tz = me.tz || s.tz;
  s.offset = (me.now || Date.now() / 1000) * 1000 - Date.now();
  $('signin').hidden = true;
  $('app').hidden = false;
  $('flat-name').textContent = `Flat ${me.flat}`;
  $('building-name').textContent = me.building;
  try { s.seen = new Set(JSON.parse(localStorage.getItem(SEEN_STORE) || '[]')); } catch { s.seen = new Set(); }
  await refresh();
  connect();
  clearInterval(s.pollTimer);
  s.pollTimer = setInterval(() => { if (!s.wsUp && s.me) refresh(); }, 20000);
  if (!location.hash) location.hash = '#/home';
  render();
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
  if (l.on === null) { toast(`${l.name} isn't responding. The wall switch still works; if it stays like this, tell building management.`); return; }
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
  if (next === cur) { toast(dir > 0 ? `${deg(hi)} is the warmest it goes.` : `${deg(h.min)} is the lowest it goes.`); return; }
  clearTimeout(s.heat && s.heat.timer);
  s.heat = { target: next, timer: setTimeout(async () => { s.heat.sending = true; render(); await send('heating.set', { target: next }); s.heat = null; await refresh(); }, HEAT_WAIT_MS) };
  render();
}

async function tapBoost() {
  const v = s.flat.ventilation;
  if (!v) return;
  if (!v.online) { toast("The ventilation isn't responding right now."); return; }
  if (v.override) { toast('Building management have set your ventilation for now.'); return; }
  if (v.purge_until && v.mode === 'purge') { toast('Building management are clearing the air for a few minutes. Boost works again after.'); return; }
  s.boost = true;
  render();
  await send(v.boost_until ? 'ventilation.cancel_boost' : 'ventilation.boost');
  s.boost = false;
  await refresh();
}

document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]');
  if (!el) return;
  const a = el.dataset.act;
  if (a === 'sign-out') { await api('POST', '/api/sign-out'); signedOut(); return; }
  if (!s.flat) return;
  if (a === 'light') tapLight(Number(el.dataset.circuit));
  else if (a === 'all-off') { s.allOff = true; render(); await send('lights.all', { on: false }); s.allOff = false; await refresh(); }
  else if (a === 'warmer') nudgeHeat(1);
  else if (a === 'cooler') nudgeHeat(-1);
  else if (a === 'boost') tapBoost();
  else if (a === 'use-days') { s.useDays = Number(el.dataset.days); s.use = null; render(); }
  else if (a === 'msg-read') { location.hash = '#/messages'; }
});

// --- drawing -----------------------------------------------------------------------
function tab() { return (location.hash.replace(/^#\//, '') || 'home').split('/')[0]; }
function messages() { return (s.flat && s.flat.messages) || []; }
function unread() { return messages().filter((m) => !s.seen.has(m.id)).length; }

function render() {
  if (!s.me) return;
  const t = tab();
  for (const a of document.querySelectorAll('.tabs a')) {
    if (a.dataset.tab === t) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  }
  const n = unread();
  $('msg-dot').hidden = !n;
  $('msg-dot').textContent = n;
  const env = (s.flat && s.flat.environment) || {};
  $('env').innerHTML = `<div class="top__temp">${env.temperature == null ? '' : esc(deg(env.temperature))}</div><div class="top__sub">${env.humidity == null ? '' : `Humidity ${Math.round(env.humidity)}%`}</div>`;
  const keep = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.act;
  if (t === 'use') usePage(); else if (t === 'messages') messagesPage(); else homePage();
  if (keep) { const el = document.querySelector(`[data-act="${keep}"]`); if (el) el.focus({ preventScroll: true }); }
}

function homePage() {
  const f = s.flat;
  if (!f) { $('page').innerHTML = `<div class="card"><p class="card__status">${s.wsUp ? 'Opening…' : "Can't reach your flat's system right now. It'll try again by itself."}</p></div>`; return; }
  if (!f.occupied) { $('page').innerHTML = '<div class="card"><p class="card__status">Your flat is shown as empty, so there\'s nothing to control here.</p></div>'; return; }
  const banners = (f.alerts || []).map((a) => `<div class="banner banner--${a.level === 'red' ? 'red' : 'amber'}" role="alert">${a.id === 'leak' || a.id === 'water_off' ? ICONS.water : ICONS.alert}<span>${esc(a.text)}</span></div>`);
  if (!f.reachable || !s.wsUp && !s.flat) banners.push(`<div class="banner banner--amber">${ICONS.offline}<span>Your floor's system isn't answering right now, so changes can't be made from here. It'll try again; the wall switches still work.</span></div>`);
  const newest = messages().filter((m) => !s.seen.has(m.id));
  if (newest.length) banners.push(`<button type="button" class="banner banner--message" data-act="msg-read" aria-label="${newest.length} new message${newest.length === 1 ? '' : 's'} from your building: ${esc(newest[0].text)}">${ICONS.message}<span><strong>${newest[0].level === 'important' ? 'Important: ' : ''}</strong>${esc(newest[0].text.length > 140 ? `${newest[0].text.slice(0, 137)}…` : newest[0].text)}${newest.length > 1 ? ` <strong>+${newest.length - 1} more</strong>` : ''}</span></button>`);
  const lights = f.lights.map((l) => {
    const p = s.lights.has(l.circuit);
    const on = p ? s.lights.get(l.circuit) : l.on;
    const offline = l.on === null && !p;
    const state = offline ? 'Not responding' : p ? (on ? 'Turning on…' : 'Turning off…') : on ? 'On' : 'Off';
    return `<button type="button" class="tile${on && !offline ? ' is-on' : ''}${offline ? ' is-offline' : ''}${p ? ' is-pending' : ''}" data-act="light" data-circuit="${l.circuit}" aria-pressed="${on ? 'true' : 'false'}" aria-label="${esc(l.name)}, ${esc(state.replace('…', ''))}">${ICONS.light}<span class="tile__name">${esc(l.name)}</span><span class="tile__state">${esc(state)}</span></button>`;
  }).join('');
  // Only what this flat's devices can do: a part it hasn't got is left out (every building differs)
  const cards = [];
  if ((f.lights || []).length) {
    cards.push(`<section class="card" aria-labelledby="h-lights"><h2 id="h-lights">Lights</h2><div class="tiles">${lights}</div>
      ${f.lights.length > 1 ? `<button type="button" class="button button--wide${s.allOff ? ' is-pending' : ''}" data-act="all-off">All lights off</button>` : ''}</section>`);
  }
  const h = f.heating;
  if (h) {
    const target = s.heat ? s.heat.target : h.target;
    const locked = (h.override && h.override.target != null) || !h.online;
    let hs;
    if (!h.online) hs = "The heating isn't responding";
    else if (h.override && h.override.target != null) hs = 'Set by building management';
    else if (s.heat) hs = s.heat.sending ? 'Setting…' : `Set to ${deg(target)}`;
    else if (h.current != null) hs = `Now ${deg(h.current)}${h.heating ? ' · warming up' : ''}`;
    else hs = '';
    cards.push(`<section class="card" aria-labelledby="h-heat"><h2 id="h-heat">Heating</h2>
      <div class="heat"><button type="button" class="round" data-act="cooler" aria-label="Lower the heating" aria-disabled="${locked}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14"/></svg></button>
        <output class="heat__target${s.heat ? ' is-pending' : ''}" aria-live="polite" aria-label="Heating set to ${esc(deg(target))}">${esc(deg(target))}</output>
        <button type="button" class="round" data-act="warmer" aria-label="Raise the heating" aria-disabled="${locked}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg></button></div>
      <p class="card__status">${esc(hs)}</p></section>`);
  }
  const v = f.ventilation;
  if (v) {
    const left = v.boost_until ? Math.max(1, Math.ceil((v.boost_until * 1000 - now().getTime()) / 60000)) : 0;
    const purging = Boolean(v.purge_until) && v.mode === 'purge';
    const mode = !v.online ? 'Not responding' : v.override ? `${MODE_NAMES[v.mode] || 'Set'} · set by building management` : purging ? 'Clearing the air · building management' : left ? `Boosting · ${left} min left` : (MODE_NAMES[v.mode] || '–');
    cards.push(`<section class="card" aria-labelledby="h-air"><h2 id="h-air">Ventilation</h2>
      <div class="row"><span class="row__value">${esc(mode)}</span></div>
      <button type="button" class="button button--gold button--wide${left ? ' is-active' : ''}${s.boost ? ' is-pending' : ''}" data-act="boost" aria-disabled="${!v.online || !!v.override || purging}">${left ? 'Stop boost' : `Boost for ${esc(String(v.boost_minutes || 30))} min`}</button></section>`);
  }
  const w = f.water;
  if (w && w.valve != null) {
    const water = w.latched || w.leak ? 'Off: water was found under your shower. Building management will turn it back on once it\'s safe.' : w.valve === 'closed' ? 'Off: building management have turned it off.' : w.valve === 'open' ? 'On' : 'Not known right now';
    cards.push(`<section class="card" aria-labelledby="h-water"><h2 id="h-water">Water</h2><p>${esc(water)}</p></section>`);
  }
  const env = f.environment || {};
  const facts = [['temperature', 'Temperature', (x) => deg(x)], ['humidity', 'Humidity', (x) => `${Math.round(x)}%`], ['co2', 'CO₂', (x) => `${Math.round(x)}`]]
    .filter(([k]) => k in env).map(([k, label, fmt]) => `<div class="fact"><span>${label}</span><strong>${env[k] == null ? '–' : esc(fmt(env[k]))}</strong></div>`);
  if (facts.length) {
    cards.push(`<section class="card" aria-labelledby="h-air2"><h2 id="h-air2">Your air</h2><div class="facts">${facts.join('')}</div>
      ${env.co2 != null && env.co2 > 1500 ? `<p class="card__status">The air is stuffy: open a window${v ? ' or boost the ventilation' : ''} for a while.</p>` : ''}</section>`);
  }
  if (!cards.length) cards.push('<section class="card"><p class="card__status">There\'s nothing in your flat to control from here yet.</p></section>');
  $('page').innerHTML = `${banners.join('')}${cards.join('')}
    <section class="card"><p class="card__status">Your access ends with your tenancy, on ${esc(dayText(s.me.ends))}.</p>
      <button type="button" class="button button--wide" data-act="sign-out">Sign out of this phone</button></section>`;
}

function chart(series, avg, unit) {
  const vals = series.map((v) => v || 0);
  const max = Math.max(...vals, avg || 0, 0.001);
  const n = vals.length;
  const W = 320; const H = 110; const bw = W / n;
  const bars = vals.map((v, i) => `<rect class="bar" x="${(i * bw + bw * 0.15).toFixed(1)}" y="${(H - 16 - (v / max) * (H - 24)).toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${((v / max) * (H - 24)).toFixed(1)}" rx="2"></rect>`).join('');
  const ay = avg != null ? (H - 16 - (avg / max) * (H - 24)).toFixed(1) : null;
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Each day's ${unit}, in the table below">${bars}${ay != null ? `<line class="avg" x1="0" x2="${W}" y1="${ay}" y2="${ay}"></line>` : ''}</svg>`;
}

function compare(mine, avg, what) {
  if (mine === 0) return `<p class="compare">No ${what} used in these days.</p>`;
  if (mine == null || avg == null || !avg) return '';
  const pct = Math.round((mine - avg) / avg * 100);
  if (Math.abs(pct) < 5) return `<p class="compare">About the same ${what} as the average flat here.</p>`;
  return `<p class="compare">${Math.abs(pct)}% ${pct < 0 ? 'less' : 'more'} ${what} than the average flat here.</p>`;
}

function usePage() {
  if (!s.use) {
    $('page').innerHTML = '<div class="card"><p class="card__status">Working out your figures…</p></div>';
    api('GET', `/api/usage?days=${s.useDays}`).then((r) => { if (tab() !== 'use') return; s.use = r; render(); });
    return;
  }
  const u = s.use;
  const seg = `<div class="seg" role="group" aria-label="How far back">${[[7, 'Last 7 days'], [30, 'Last 30 days']].map(([d, l]) => `<button type="button" data-act="use-days" data-days="${d}" aria-pressed="${s.useDays === d}">${l}</button>`).join('')}</div>`;
  if (!u.ok) { $('page').innerHTML = `${seg}<div class="card"><p class="card__status">${esc(u.error || "Your figures can't be shown right now.")}</p></div>`; return; }
  if (u.missing && u.kwh == null) { $('page').innerHTML = `${seg}<div class="card"><p class="card__status">There are no figures for your flat yet. They start from the day your tenancy began.</p></div>`; return; }
  const days = (u.series.kwh || []).length;
  const at = (i) => new Date(((u.buckets || [])[i] || 0) * 1000);
  const label = (i) => (u.period === 'hour' ? `${fmt(at(i), { weekday: 'short' })} ${timeText(at(i).getTime() / 1000)}` : fmt(at(i), { weekday: 'short', day: 'numeric', month: 'short' }));
  const table = (key, unit, dp) => `<details><summary>The figures</summary><table><thead><tr><th>Day</th><th>${unit}</th></tr></thead><tbody>${(u.series[key] || []).map((v, i) => `<tr><td>${esc(label(i))}</td><td>${v == null ? '–' : Number(v).toFixed(dp)}</td></tr>`).join('')}</tbody></table></details>`;
  const avgPerBin = (tot) => (tot != null && days ? tot / days : null);
  $('page').innerHTML = `${seg}
    <p class="card__status">${esc(dayText(u.first))} to ${esc(dayText(u.last))}${u.days < s.useDays ? ' (since your tenancy began)' : ''}</p>
    <section class="card" aria-labelledby="h-el"><h2 id="h-el">Electricity</h2>
      <div class="big">${u.kwh == null ? '–' : `${u.kwh.toFixed(1)} kWh`}</div>
      <p class="card__status">${u.cost == null ? '' : `About £${u.cost.toFixed(2)}`}${u.carbon_kg == null ? '' : ` · ${u.carbon_kg} kg CO₂e`}</p>
      ${compare(u.kwh, u.average.kwh, 'electricity')}
      ${chart(u.series.kwh || [], avgPerBin(u.average.kwh), 'electricity in kWh')}
      ${table('kwh', 'kWh', 2)}</section>
    <section class="card" aria-labelledby="h-wa"><h2 id="h-wa">Water</h2>
      <div class="big">${u.litres == null ? '–' : `${Math.round(u.litres).toLocaleString('en-GB')} litres`}</div>
      <p class="card__status">${u.water_cost == null ? '' : `About £${u.water_cost.toFixed(2)}`}</p>
      ${compare(u.litres, u.average.litres, 'water')}
      ${chart(u.series.litres || [], avgPerBin(u.average.litres), 'water in litres')}
      ${table('litres', 'Litres', 0)}</section>
    <p class="card__status">Each bar is ${u.period === 'hour' ? 'an hour' : 'a day'}. The dashed line is the average flat in the building. Bills are worked out by the building's own contract; these are a guide.</p>`;
}

function messagesPage() {
  const list = messages();
  $('page').innerHTML = list.length ? `<ul class="msgs">${list.map((m) => `<li class="msg${m.level === 'important' ? ' is-important' : ''}">
      <span class="msg__kind">${m.level === 'important' ? 'Important' : 'From your building'}</span>
      <p class="msg__text">${esc(m.text)}</p><span class="msg__when">Sent ${esc(timeText(m.from))}, ${esc(fmt(new Date(m.from * 1000), { weekday: 'long', day: 'numeric', month: 'long' }))}</span></li>`).join('')}</ul>`
    : '<div class="card"><p class="empty">No messages from your building right now.</p></div>';
  let changed = false;
  for (const m of list) if (!s.seen.has(m.id)) { s.seen.add(m.id); changed = true; }
  if (changed) {
    const live = new Set(list.map((m) => m.id));
    try { localStorage.setItem(SEEN_STORE, JSON.stringify([...s.seen].filter((x) => live.has(x)))); } catch { /* this visit only */ }
    $('msg-dot').hidden = true;
  }
}

window.addEventListener('hashchange', () => { if (tab() === 'use') s.use = null; render(); window.scrollTo(0, 0); });
setInterval(() => { if (s.me && tab() === 'home') render(); }, 30000);  // the boost's minutes left
start();
