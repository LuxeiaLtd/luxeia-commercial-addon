// Reports (docs/reports.md): electricity, water, comfort, heating and
// occupancy, and how alerts were handled, for any days, from the site
// controller's /api/reports. Charts are drawn here in SVG (the page's
// Content-Security-Policy allows no inline styles and no outside files);
// every chart has its figures as a table too, and every table downloads.

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const nf = (v, dp = 0) => (v == null || Number.isNaN(v) ? '–' : Number(v).toLocaleString('en-GB', { minimumFractionDigits: dp, maximumFractionDigits: dp }));
const money = (v) => (v == null ? '–' : `£${nf(v, v >= 1000 ? 0 : 2)}`);
const kwh = (v) => (v == null ? '–' : `${nf(v, v < 10 ? 1 : 0)} kWh`);
const litres = (v) => (v == null ? '–' : v >= 10000 ? `${nf(v / 1000, 1)} m³` : `${nf(v)} litres`);
const kg = (v) => (v == null ? '–' : v >= 1000 ? `${nf(v / 1000, 2)} tonnes` : `${nf(v)} kg`);
const pct = (v) => (v == null ? '–' : `${nf(v, Math.abs(v) < 10 ? 1 : 0)}%`);
const hrs = (v) => (v == null ? '–' : `${nf(v, v < 10 && v % 1 ? 1 : 0)} h`);
const deg = (v) => (v == null ? '–' : `${nf(v, 1)}°`);
const mins = (m) => (m == null ? '–' : m < 1 ? 'under a minute' : m < 90 ? `${nf(m)} min` : `${nf(m / 60, 1)} h`);

// The page's icons and the kit's icon square (as app.js draws them)
const ico = (name) => `<svg class="ico" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const icoSq = (name, tone = '') => `<span class="ico-sq${tone ? ` ico-sq--${tone}` : ''}" aria-hidden="true">${ico(name)}</span>`;
const ICONS = [[/electric|kwh|baseload|appliance|went on|use/i, 'bolt'], [/water|litre|leak/i, 'drop'], [/cost|£|money|avoidable/i, 'pound'], [/carbon/i, 'wind'],
  [/occup|let|empty|flat-days/i, 'key'], [/alert|“i|acted|action/i, 'bell'], [/comfort|temperature|warm|cold|damp|humid|co₂|air/i, 'thermo'],
  [/heating|radiator/i, 'thermo'], [/floor/i, 'layers'], [/stands out|found/i, 'alert'], [/flat/i, 'home']];
const iconFor = (title) => (ICONS.find(([re]) => re.test(title)) || [null, 'chart'])[1];

export const REPORT_TABS = [
  ['overview', 'Overview'], ['energy', 'Electricity'], ['water', 'Water'], ['comfort', 'Comfort'],
  ['occupancy', 'Heating and tenancy'], ['operations', 'Alerts and actions'],
];
const PRESETS = [['yesterday', 'Yesterday'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['month', 'This month'], ['lastmonth', 'Last month']];
const LEVELS = { bad: ['Needs someone', 'finding--bad'], warn: ['Worth a look', 'finding--warn'], info: ['Note', 'finding--info'], good: ['Good', 'finding--good'] };
const APPLIANCES = { fridge: 'Fridge', washer_dryer: 'Washer-dryer', microwave: 'Microwave', dishwasher: 'Dishwasher', oven: 'Oven' };

const CHARTS = {};    // each chart's figures, for its hover
const SORT_KEYS = {};
const DEFAULT_SORT = {}; // each table's column sort keys (functions can't go in data- attributes)
const r = { range: null, data: null, loading: false, error: '', tab: 'overview', sort: {}, expanded: {}, drawn: '', ctx: null };

// --- dates, in the building's time zone ---------------------------------------------
function iso(d) { return d.toISOString().slice(0, 10); }
function addDays(isoDay, n) { const d = new Date(`${isoDay}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + n); return iso(d); }
function presetRange(p, today) {
  if (p === 'yesterday') { const y = addDays(today, -1); return [y, y]; }
  if (p === 'month') return [`${today.slice(0, 8)}01`, today];
  if (p === 'lastmonth') {
    const first = `${today.slice(0, 8)}01`;
    const end = addDays(first, -1);
    return [`${end.slice(0, 8)}01`, end];
  }
  const n = Number(p);
  return [addDays(today, -n), addDays(today, -1)];
}
function rangeText(a, b) {
  const f = (x, opts) => new Intl.DateTimeFormat('en-GB', { ...opts, timeZone: 'UTC' }).format(new Date(`${x}T12:00:00Z`));
  if (a === b) return f(a, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
  return `${f(a, { day: 'numeric', month: 'short', year: a.slice(0, 4) === b.slice(0, 4) ? undefined : 'numeric' })} to ${f(b, { day: 'numeric', month: 'short', year: 'numeric' })}`;
}
function bucketLabel(t, period, tz, long = false) {
  const d = new Date(t * 1000);
  const fmt = (o) => new Intl.DateTimeFormat('en-GB', { ...o, timeZone: tz }).format(d);
  if (period === 'hour') return fmt({ hour: 'numeric', hourCycle: 'h12' }).replace(/\s/g, '').toLowerCase() + (long ? `, ${fmt({ day: 'numeric', month: 'short' })}` : '');
  if (period === 'month') return fmt({ month: long ? 'long' : 'short', year: 'numeric' });
  return long ? fmt({ weekday: 'short', day: 'numeric', month: 'short' }) : fmt({ day: 'numeric', month: 'short' });
}

// --- loading ----------------------------------------------------------------------
async function fetchReport(force = false) {
  const [a, b] = r.range;
  if (r.data && !force && r.data.range.first === a && r.data.range.last === b) return;
  r.loading = true; r.error = ''; r.drawn = '';
  draw();
  const res = await r.ctx.api('GET', `/api/reports?from=${a}&to=${b}`);
  r.loading = false;
  if (res.ok) { r.data = res.report; } else { r.error = res.error || "The report couldn't be made. Try again in a moment."; }
  r.drawn = '';
  draw();
}

// --- the page ----------------------------------------------------------------------
export function reportsPage(ctx) {
  r.ctx = ctx;
  // #/reports/<tab> opens that tab (the menu lists them beneath Reports)
  const want = ctx.sub && ctx.sub();
  if (want && REPORT_TABS.some(([k]) => k === want)) r.tab = want;
  ctx.setTitle('Reports');
  const today = ctx.today();
  if (!r.range) r.range = presetRange('7', today);
  if (!r.data && !r.loading && !r.error) { fetchReport(); return; }
  draw();
}

function draw() {
  const ctx = r.ctx;
  if (!ctx || ctx.page() !== 'reports') return;
  const key = JSON.stringify([r.range, r.tab, r.loading, r.error, r.data && r.data.range.start, r.data && r.data.range.end, r.sort, r.expanded]);
  if (key === r.drawn) return; // live updates elsewhere mustn't redraw a report someone's reading
  r.drawn = key;
  const [a, b] = r.range;
  const preset = PRESETS.find(([p]) => { const [x, y] = presetRange(p, ctx.today()); return x === a && y === b; });
  const q = `from=${a}&to=${b}`;
  const head = `<div class="reports-bar">
      <div class="view-by" role="group" aria-label="Which days">
        ${PRESETS.map(([p, label]) => `<button type="button" class="seg__btn${preset && preset[0] === p ? ' is-on' : ''}" data-act="report-preset" data-preset="${p}" aria-pressed="${preset && preset[0] === p}">${label}</button>`).join('')}
      </div>
      <form class="reports-custom" id="report-custom">
        <label><span class="sr">From</span><input type="date" name="from" value="${a}" max="${ctx.today()}" aria-label="From"></label>
        <span aria-hidden="true">to</span>
        <label><span class="sr">To</span><input type="date" name="to" value="${b}" max="${ctx.today()}" aria-label="To"></label>
        <button type="submit" class="btn btn--secondary btn--sm">Show</button>
      </form>
      <div class="reports-out">
        <details class="menu"><summary class="btn btn--secondary">${ico('upload')}Download every figure</summary>
          <div class="menu__list">
            <a href="/api/reports/flats.csv?${q}" download aria-label="Download every flat as a spreadsheet">Every flat (spreadsheet)</a>
            <a href="/api/reports/periods.csv?${q}" download aria-label="Download every flat by ${r.data && r.data.range.period === 'hour' ? 'hour' : 'day'} as a spreadsheet">Every flat, ${r.data && r.data.range.period === 'hour' ? 'hour' : 'day'} by ${r.data && r.data.range.period === 'hour' ? 'hour' : 'day'} (spreadsheet)</a>
            <a href="/api/reports/alerts.csv?${q}" download aria-label="Download every alert as a spreadsheet">Every alert (spreadsheet)</a>
          </div>
        </details>
        <button type="button" class="btn btn--secondary" data-act="report-print">Print or save as PDF</button>
      </div>
    </div>
    <p class="lede page-sub reports-range"><strong>${esc(rangeText(a, b))}</strong>${r.data ? ` · ${esc(ctx.buildingName())}${r.data.range.period === 'hour' ? ' · by the hour' : ''}` : ''}</p>
    <div class="tabs" role="tablist" aria-label="Report">
      ${REPORT_TABS.map(([k, label]) => `<button type="button" role="tab" id="tab-${k}" class="tab${r.tab === k ? ' is-on' : ''}" aria-selected="${r.tab === k}" aria-controls="report-body" data-act="report-tab" data-tab="${k}">${label}</button>`).join('')}
    </div>`;
  let body;
  if (r.loading) body = '<div class="card empty" role="status"><strong>Working out the report…</strong>Every floor is adding up its figures. A long period can take a few seconds.</div>';
  else if (r.error) body = `<div class="card empty" role="alert"><strong>The report couldn't be made</strong>${esc(r.error)}</div>`;
  else if (!r.data) body = '';
  else body = ({ overview, energy, water, comfort, occupancy, operations }[r.tab] || overview)(r.data, ctx);
  ctx.setPage(`${head}<div id="report-body" role="tabpanel" aria-labelledby="tab-${r.tab}" class="report-body">${body}</div>`);
  wire();
}

// --- pieces ------------------------------------------------------------------------
function tile(label, value, sub = '', tone = '') {
  const t = { bad: 'red', warn: 'amber', good: 'green' }[tone] || '';
  return `<div class="stat tile${tone === 'bad' ? ' stat--urgent' : ''}"><div class="stat__top"><span class="rp-label">${esc(label)}</span>${icoSq(iconFor(label), t)}</div><strong class="stat__value tile__value">${value}</strong>${sub ? `<div class="stat__sub tile__sub"><span>${sub}</span></div>` : ''}</div>`;
}
function change(v, upIsBad = true) {
  if (v == null) return 'no earlier figures to compare';
  const up = v > 0;
  const tone = Math.abs(v) < 1 ? '' : (up === upIsBad ? 'delta--bad' : 'delta--good');
  return `<span class="delta ${tone}">${up ? '▲' : v < 0 ? '▼' : ''} ${pct(Math.abs(v))}</span> on the previous ${esc(nf(r.data.range.days))} days`;
}
function missing(d) {
  return d.missing.length ? `<div class="banner banner--red" role="alert"><strong>Some figures are missing.</strong> ${d.missing.map(esc).join(' ')}</div>` : '';
}
function flagChips(row, kinds) {
  const fl = row.flags.filter((f) => !kinds || kinds.includes(f.kind));
  return fl.map((f) => `<span class="flag flag--${f.level}" title="${esc(f.text)}">${esc(f.text)}</span>`).join('') || '<span class="muted">–</span>';
}
function findings(d) {
  return `<ul class="findings">${d.findings.map((f) => {
    const [label, cls] = LEVELS[f.level] || LEVELS.info;
    const pill = { bad: 'urgent', warn: 'look', good: 'ok', info: 'info' }[f.level] || 'info';
    return `<li class="rp-find finding ${cls}"><span class="pill pill--${pill} finding__level">${label}</span><span>${esc(f.text)}${f.flats ? ` ${f.flats.slice(0, 4).map((x) => `<a href="#/flat/${encodeURIComponent(x)}">Open ${esc(x)}</a>`).join(' ')}` : ''}</span></li>`;
  }).join('')}</ul>`;
}
function card(title, inner, extra = '') {
  return `<section class="card report-card${extra}"><div class="card__head">${icoSq(iconFor(title), /stands out/i.test(title) ? 'amber' : '')}<h3>${esc(title)}</h3></div><div class="card__body">${inner}</div></section>`;
}

// A sortable table. cols: [label, key, format, {num}]
const SHOWN = 15;
function table(id, rows, cols, defaultSort) {
  SORT_KEYS[id] = cols.map((c) => c[1]);
  DEFAULT_SORT[id] = defaultSort;
  const all = r.expanded[id] || rows.length <= SHOWN + 3;
  const sort = r.sort[id] || defaultSort;
  const [key, dir] = sort || [];
  const sorted = key ? [...rows].sort((x, y) => {
    const a = typeof key === 'function' ? key(x) : x[key], b = typeof key === 'function' ? key(y) : y[key];
    if (a == null) return 1; if (b == null) return -1;
    return (a < b ? -1 : a > b ? 1 : 0) * (dir === 'desc' ? -1 : 1);
  }) : rows;
  return `<div class="table-wrap"><table class="table report-table" id="${id}">
    <thead><tr>${cols.map(([label, k, , o = {}], i) => {
      const cur = key === k;
      const aria = cur ? (dir === 'desc' ? 'descending' : 'ascending') : 'none';
      return `<th scope="col" class="${o.num ? 'num' : ''}" aria-sort="${aria}"><button type="button" class="th-sort" data-act="report-sort" data-table="${id}" data-col="${i}">${esc(label)}${cur ? (dir === 'desc' ? ' ↓' : ' ↑') : ''}</button></th>`;
    }).join('')}</tr></thead>
    <tbody>${(all ? sorted : sorted.slice(0, SHOWN)).map((row) => `<tr>${cols.map(([label, k, f, o = {}]) => `<td class="${o.num ? 'num' : ''}" data-label="${esc(label)}">${f ? f(row) : esc(row[k])}</td>`).join('')}</tr>`).join('')}</tbody>
  </table></div>${all ? '' : `<p class="more"><button type="button" class="btn btn--secondary btn--sm" data-act="report-more" data-table="${id}">Show all ${rows.length}</button> <span class="muted">Showing the first ${SHOWN}, ${typeof key === 'function' ? 'most to look at first' : `${esc(cols.find((c) => c[1] === key)?.[0] || '')}${dir === 'desc' ? ' highest first' : ' lowest first'}`}. Sort by any column.</span></p>`}`;
}

// --- charts --------------------------------------------------------------------------
function niceMax(v) {
  if (!v || v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 5, 10].map((m) => m * p).find((m) => m >= v);
}
function ticks(max) { return [0, 0.25, 0.5, 0.75, 1].map((f) => max * f); }
function tickText(v) { return v >= 10000 ? `${nf(v / 1000)}k` : nf(v, v < 10 && v % 1 ? 1 : 0); }

// Columns, stacked when there's more than one series. series: [{name, values, cls}]
function columns(id, d, series, unit, fmt, ctx, W = 760) {
  const bks = d.range.buckets;
  const n = bks.length;
  if (!n) return '<p class="muted">No figures for these days.</p>';
  const H = W < 700 ? 220 : 240, L = 44, R = 8, T = 10, B = 28;
  const totals = bks.map((_, i) => series.reduce((s, x) => s + (x.values[i] || 0), 0));
  const max = niceMax(Math.max(...totals));
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const slot = (W - L - R) / n;
  const bw = Math.max(2, Math.min(36, slot * 0.7));
  const every = Math.ceil(n / 10);
  let svg = ticks(max).map((t) => `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text class="tick" x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${tickText(t)}</text>`).join('');
  bks.forEach((b, i) => {
    const x = L + slot * i + (slot - bw) / 2;
    let base = 0;
    series.forEach((s, j) => {
      const v = s.values[i];
      if (!v) return;
      const top = y(base + v), bottom = y(base);
      const h = Math.max(0, bottom - top - (j ? 2 : 0)); // a 2px gap between stacked parts
      const last = j === series.length - 1 || series.slice(j + 1).every((z) => !z.values[i]);
      svg += last && h > 4
        ? `<path class="${s.cls}" d="M${x},${bottom - (j ? 2 : 0)}V${top + 4}a4,4 0 0 1 4,-4h${bw - 8}a4,4 0 0 1 4,4V${bottom - (j ? 2 : 0)}Z"/>`
        : `<rect class="${s.cls}" x="${x}" y="${top}" width="${bw}" height="${h}"/>`;
      base += v;
    });
    if (i % every === 0) svg += `<text class="tick" x="${L + slot * i + slot / 2}" y="${H - 8}" text-anchor="middle">${esc(bucketLabel(b, d.range.period, ctx.tz()))}</text>`;
    svg += `<rect class="hit" x="${L + slot * i}" y="${T}" width="${slot}" height="${H - T - B}" data-chart="${id}" data-i="${i}"/>`;
  });
  svg += `<line class="axis" x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}"/>`;
  CHARTS[id] = { d, series, fmt, unit };
  const legend = series.length > 1 ? `<div class="legend">${series.map((s) => `<span class="legend__item"><span class="key ${s.cls}"></span>${esc(s.name)}</span>`).join('')}</div>` : '';
  return `${legend}<div class="chart" id="${id}"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`${series.map((s) => s.name).join(', ')} in ${unit}, ${bucketLabel(bks[0], d.range.period, ctx.tz(), true)} to ${bucketLabel(bks[n - 1], d.range.period, ctx.tz(), true)}`)}">${svg}</svg><div class="tip" hidden></div></div>
    ${figures(d, series, fmt, ctx)}`;
}

function line(id, d, values, unit, fmt, refs, ctx) {
  const bks = d.range.buckets;
  const n = bks.length;
  const vals = values.filter((v) => v != null);
  if (!vals.length) return '<p class="muted">No figures for these days.</p>';
  const W = 760, H = 220, L = 44, R = 92, T = 12, B = 28;
  const lo = Math.floor(Math.min(...vals, ...refs.map((x) => x.value)) - 1);
  const hi = Math.ceil(Math.max(...vals, ...refs.map((x) => x.value)) + 1);
  const y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
  const x = (i) => L + (n === 1 ? (W - L - R) / 2 : (W - L - R) * i / (n - 1));
  const step = Math.max(1, Math.round((hi - lo) / 4));
  let svg = '';
  for (let t = lo; t <= hi; t += step) svg += `<line class="grid" x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"/><text class="tick" x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t}${unit}</text>`;
  for (const ref of refs) svg += `<line class="ref" x1="${L}" x2="${W - R}" y1="${y(ref.value)}" y2="${y(ref.value)}"/><text class="tick" x="${W - R + 6}" y="${y(ref.value) + 4}">${esc(ref.label)}</text>`;
  let path = '';
  values.forEach((v, i) => { if (v == null) return; path += `${path && values[i - 1] != null ? 'L' : 'M'}${x(i)},${y(v)}`; });
  svg += `<path class="line s1-stroke" d="${path}"/>`;
  const every = Math.ceil(n / 10);
  bks.forEach((b, i) => {
    if (i % every === 0) svg += `<text class="tick" x="${x(i)}" y="${H - 8}" text-anchor="middle">${esc(bucketLabel(b, d.range.period, ctx.tz()))}</text>`;
    const w = (W - L - R) / Math.max(n - 1, 1);
    svg += `<rect class="hit" x="${x(i) - w / 2}" y="${T}" width="${w}" height="${H - T - B}" data-chart="${id}" data-i="${i}"/>`;
  });
  const lastI = values.map((v, i) => (v != null ? i : -1)).filter((i) => i >= 0).pop();
  svg += `<circle class="dot s1" cx="${x(lastI)}" cy="${y(values[lastI])}" r="4"/>`;
  const series = [{ name: 'Average', values, cls: 's1' }];
  CHARTS[id] = { d, series, fmt, unit, noTotal: true };
  return `<div class="chart" id="${id}"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`Average across flats, in ${unit}`)}">${svg}</svg><div class="tip" hidden></div></div>${figures(d, series, fmt, ctx)}`;
}

// Horizontal bars, one per row: [{label, value, text}]
function bars(rows, fmt, W = 760) {
  const max = niceMax(Math.max(...rows.map((x) => x.value || 0)));
  const rowH = 30, L = 90, R = W < 700 ? 150 : 110;
  const H = rows.length * rowH + 4;
  const svg = rows.map((row, i) => {
    const w = row.value ? Math.max(2, (W - L - R) * row.value / max) : 0;
    const yy = i * rowH + 6;
    return `<text class="tick tick--label" x="${L - 10}" y="${yy + 13}" text-anchor="end">${esc(row.label)}</text>
      ${w > 4 ? `<path class="s1" d="M${L},${yy}h${w - 4}a4,4 0 0 1 4,4v10a4,4 0 0 1 -4,4h-${w - 4}Z"/>` : (w ? `<rect class="s1" x="${L}" y="${yy}" width="${w}" height="18"/>` : '')}
      <text class="tick tick--value" x="${L + w + 8}" y="${yy + 13}">${esc(row.text != null ? row.text : fmt(row.value))}</text>`;
  }).join('');
  return `<svg class="bars" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(rows.map((x) => `${x.label}: ${x.text != null ? x.text : fmt(x.value)}`).join('; '))}">${svg}</svg>`;
}

// One whole split into parts: [{name, value, cls}]
function segmented(parts, fmt, W = 760) {
  const total = parts.reduce((s, p) => s + (p.value || 0), 0);
  if (!total) return '<p class="muted">No figures.</p>';
  const H = 22;
  let x = 0;
  const shown = parts.filter((p) => p.value > 0);
  const svg = shown.map((p, i) => {
    const w = (W - 2 * (shown.length - 1)) * p.value / total;
    const out = `<rect class="${p.cls}" x="${x}" y="0" width="${Math.max(w, 1)}" height="${H}" rx="${i === 0 || i === shown.length - 1 ? 4 : 0}"/>`;
    x += w + 2;
    return out;
  }).join('');
  return `<svg class="segbar" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(parts.map((p) => `${p.name} ${fmt(p.value)}`).join(', '))}">${svg}</svg>
    <div class="legend">${parts.map((p) => `<span class="legend__item"><span class="key ${p.cls}"></span>${esc(p.name)} <strong>${fmt(p.value)}</strong> <span class="muted">${pct(p.value / total * 100)}</span></span>`).join('')}</div>`;
}

// The chart's figures as a table, for screen readers and anyone who wants the numbers
function figures(d, series, fmt, ctx) {
  return `<details class="figures"><summary>Show the figures</summary><div class="table-wrap"><table class="table">
    <thead><tr><th scope="col">${d.range.period === 'hour' ? 'Hour' : d.range.period === 'month' ? 'Month' : 'Day'}</th>${series.map((s) => `<th scope="col" class="num">${esc(s.name)}</th>`).join('')}${series.length > 1 ? '<th scope="col" class="num">Total</th>' : ''}</tr></thead>
    <tbody>${d.range.buckets.map((b, i) => `<tr><td>${esc(bucketLabel(b, d.range.period, ctx.tz(), true))}</td>${series.map((s) => `<td class="num">${fmt(s.values[i])}</td>`).join('')}${series.length > 1 ? `<td class="num">${fmt(series.reduce((t, s) => t + (s.values[i] || 0), 0))}</td>` : ''}</tr>`).join('')}</tbody>
  </table></div></details>`;
}

// --- the tabs ------------------------------------------------------------------------
function energySeries(d) {
  return [
    { name: 'Lighting', values: d.series.lighting, cls: 's1' },
    { name: 'Sockets', values: d.series.sockets, cls: 's2' },
    { name: 'Rest of the flat', values: d.series.rest, cls: 's3' },
  ];
}

function overview(d, ctx) {
  const t = d.totals, o = d.occupancy, ops = d.operations;
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Electricity', kwh(t.kwh), change(t.energy_change))}
      ${tile('Water', litres(t.litres), change(t.water_change))}
      ${tile('Cost', money(t.cost_total), `${money(t.cost)} electricity · ${money(t.water_cost)} water`)}
      ${tile('Carbon', kg(t.carbon_total_kg), 'CO₂e, electricity and water')}
      ${tile('Let', pct(o.rate), `${nf(o.occupied_days)} of ${nf(o.flat_days)} flat-days let`)}
      ${tile('Alerts', nf(ops.alerts), ops.acked ? `“I'm on it” in a median of ${mins(ops.ack_median_min)}` : 'none acknowledged', ops.red ? 'bad' : '')}
    </div>
    ${card('What stands out', findings(d))}
    <div class="report-grid">
      ${card('Electricity', columns('ov-energy', d, energySeries(d), 'kWh', kwh, ctx, 480))}
      ${card('Water', columns('ov-water', d, [{ name: 'Water', values: d.series.water, cls: 's1' }], 'litres', litres, ctx, 480))}
    </div>`;
}

function energy(d, ctx) {
  const t = d.totals;
  const apps = Object.entries(t.appliances || {});
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Electricity used', kwh(t.kwh), change(t.energy_change))}
      ${tile('Cost', money(t.cost), `at ${nf(d.settings.electricity_price, 2)}p a kWh`)}
      ${tile('Carbon', kg(t.carbon_kg), `CO₂e at ${d.settings.electricity_carbon} kg a kWh`)}
      ${tile('A let flat, a day', kwh(t.avg_kwh_per_occupied_day), 'the average')}
      ${tile('Used by empty flats', kwh(t.void_kwh), t.void_cost ? money(t.void_cost) : 'nothing to speak of', t.void_cost ? 'warn' : '')}
      ${tile('Typical overnight baseload', t.baseload_median_w == null ? '–' : `${nf(t.baseload_median_w)} W`, 'a flat, 1am to 5am')}
    </div>
    ${card(`Electricity, ${d.range.period === 'hour' ? 'hour' : d.range.period === 'month' ? 'month' : 'day'} by ${d.range.period === 'hour' ? 'hour' : d.range.period === 'month' ? 'month' : 'day'}`, columns('en-days', d, energySeries(d), 'kWh', kwh, ctx))}
    <div class="report-grid">
      ${card('What it went on', `${segmented(energySeries(d).map((s, i) => ({ ...s, value: [t.lighting, t.sockets, t.rest][i] })), kwh, 480)}
        ${apps.length ? `<h3 class="sub">Of the sockets: appliances</h3>${bars(apps.map(([k, v]) => ({ label: APPLIANCES[k] || k, value: v, text: `${kwh(v)} · ${pct(t.kwh ? v / t.kwh * 100 : null)} of all` })), kwh, 480)}` : ''}
        <p class="note">Rest of the flat is the whole-flat meter less lighting and sockets: the radiator, hob and hot water.</p>`)}
      ${card('By floor', bars(d.floors.map((f) => ({ label: `Floor ${f.floor}`, value: f.kwh, text: f.answered ? `${kwh(f.kwh)} · ${money(f.cost)}` : "didn't answer" })), kwh, 480))}
    </div>
    ${card('Every flat', table('t-energy', d.flats, [
      ['Flat', 'flat', (x) => `<a href="#/flat/${encodeURIComponent(x.flat)}">${esc(x.flat)}</a>`],
      ['Floor', 'floor'],
      ['To look at', (x) => -x.flags.filter((f) => f.kind.startsWith('energy') || f.kind === 'baseload' || f.kind === 'gaps').length, (x) => flagChips(x, ['energy_high', 'energy_void', 'baseload', 'gaps'])],
      ['kWh', 'kwh', (x) => nf(x.kwh, 1), { num: true }],
      ['Cost', 'cost', (x) => money(x.cost), { num: true }],
      ['kWh a let day', 'kwh_per_occupied_day', (x) => nf(x.kwh_per_occupied_day, 2), { num: true }],
      ['Against average', 'kwh_vs_avg', (x) => (x.kwh_vs_avg == null ? '–' : `${x.kwh_vs_avg > 0 ? '+' : ''}${pct(x.kwh_vs_avg)}`), { num: true }],
      ['Lighting', 'lighting', (x) => nf(x.lighting, 1), { num: true }],
      ['Sockets', 'sockets', (x) => nf(x.sockets, 1), { num: true }],
      ['Rest', 'rest', (x) => nf(x.rest, 1), { num: true }],
      ['Baseload', 'baseload_w', (x) => (x.baseload_w == null ? '–' : `${nf(x.baseload_w)} W`), { num: true }],
      ['Peak', 'peak_w', (x) => (x.peak_w == null ? '–' : `${nf(x.peak_w / 1000, 1)} kW`), { num: true }],
      ['While empty', 'void_kwh', (x) => nf(x.void_kwh, 1), { num: true }],
    ], ['kwh', 'desc']), ' report-card--table')}`;
}

// Most to look at first (a possible leak above all), then most used
const WATER_LOOK = (x) => -(x.flags.filter((f) => f.kind.startsWith('water')).reduce((n, f) => n + (f.level === 'bad' ? 100 : 1), 0) * 1e7 + (x.litres || 0));

function water(d, ctx) {
  const t = d.totals;
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Water used', litres(t.litres), change(t.water_change))}
      ${tile('Cost', money(t.water_cost), `at £${nf(d.settings.water_price, 2)} a m³ with sewerage`)}
      ${tile('Carbon', kg(t.water_carbon_kg), 'CO₂e, supply and treatment')}
      ${tile('A let flat, a day', litres(t.avg_litres_per_occupied_day), 'the average')}
      ${tile('Used by empty flats', litres(t.void_litres), t.void_litres ? 'check for leaks or visits' : 'none', t.void_litres ? 'warn' : '')}
      ${tile('Hours water never stopped', hrs(t.flow_hours), 'across all flats: drips and running toilets', t.flow_hours ? 'warn' : '')}
    </div>
    ${card(`Water, ${d.range.period === 'hour' ? 'hour' : 'day'} by ${d.range.period === 'hour' ? 'hour' : 'day'}`, columns('wa-days', d, [{ name: 'Water', values: d.series.water, cls: 's1' }], 'litres', litres, ctx))}
    ${card('By floor', bars(d.floors.map((f) => ({ label: `Floor ${f.floor}`, value: f.litres, text: f.answered ? `${litres(f.litres)} · ${money(f.water_cost)}` : "didn't answer" })), litres))}
    ${card('Every flat', table('t-water', d.flats, [
      ['Flat', 'flat', (x) => `<a href="#/flat/${encodeURIComponent(x.flat)}">${esc(x.flat)}</a>`],
      ['Floor', 'floor'],
      ['To look at', WATER_LOOK, (x) => flagChips(x, ['water_leak', 'water_high', 'water_void'])],
      ['Litres', 'litres', (x) => nf(x.litres), { num: true }],
      ['Cost', 'water_cost', (x) => money(x.water_cost), { num: true }],
      ['Litres a let day', 'litres_per_occupied_day', (x) => nf(x.litres_per_occupied_day), { num: true }],
      ['Against average', 'litres_vs_avg', (x) => (x.litres_vs_avg == null ? '–' : `${x.litres_vs_avg > 0 ? '+' : ''}${pct(x.litres_vs_avg)}`), { num: true }],
      ['Never stopped', 'flow_hours', (x) => hrs(x.flow_hours), { num: true }],
      ['Longest run', 'flow_longest', (x) => hrs(x.flow_longest), { num: true }],
      ['While empty', 'void_litres', (x) => nf(x.void_litres), { num: true }],
      ['Water off', 'water_off_hours', (x) => hrs(x.water_off_hours), { num: true }],
    ], [WATER_LOOK, 'asc']), ' report-card--table')}`;
}

function comfort(d, ctx) {
  const t = d.totals, s = d.settings, l = d.limits;
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Average temperature', deg(t.temp_mean), 'across every flat')}
      ${tile('Cold hours', hrs(t.cold_hours), `below ${l.too_cold}° while let`, t.cold_hours ? 'bad' : '')}
      ${tile('Overheating hours', hrs(t.hot_hours), `above ${s.overheat}° while let`, t.hot_hours ? 'warn' : '')}
      ${tile('Damp hours', hrs(t.damp_hours), `humidity above ${l.damp_humidity}%`, t.damp_hours ? 'warn' : '')}
      ${tile('Stuffy hours', hrs(t.co2_hours), `CO₂ above ${nf(s.co2_high)} ppm while let`, t.co2_hours ? 'warn' : '')}
    </div>
    ${card('Average temperature', line('co-temp', d, d.series.temperature, '°', deg, [{ value: s.overheat, label: `Overheating ${s.overheat}°` }, { value: l.too_cold, label: `Too cold ${l.too_cold}°` }], ctx))}
    ${card('Every flat', table('t-comfort', d.flats, [
      ['Flat', 'flat', (x) => `<a href="#/flat/${encodeURIComponent(x.flat)}">${esc(x.flat)}</a>`],
      ['Floor', 'floor'],
      ['To look at', (x) => -x.flags.filter((f) => ['damp', 'cold', 'overheat', 'co2'].includes(f.kind)).length, (x) => flagChips(x, ['damp', 'cold', 'overheat', 'co2'])],
      ['Average', 'temp_mean', (x) => deg(x.temp_mean), { num: true }],
      ['Lowest', 'temp_min', (x) => deg(x.temp_min), { num: true }],
      ['Highest', 'temp_max', (x) => deg(x.temp_max), { num: true }],
      ['Cold', 'cold_hours', (x) => hrs(x.cold_hours), { num: true }],
      ['Overheating', 'hot_hours', (x) => `${hrs(x.hot_hours)}${x.overheat_pct ? ` (${pct(x.overheat_pct)})` : ''}`, { num: true }],
      ['Humidity', 'humidity_mean', (x) => (x.humidity_mean == null ? '–' : `${nf(x.humidity_mean)}%`), { num: true }],
      ['Damp', 'damp_hours', (x) => hrs(x.damp_hours), { num: true }],
      ['CO₂', 'co2_mean', (x) => (x.co2_mean == null ? '–' : `${nf(x.co2_mean)} ppm`), { num: true }],
      ['Stuffy', 'co2_hours', (x) => hrs(x.co2_hours), { num: true }],
    ], [(x) => -x.flags.filter((f) => ['damp', 'cold', 'overheat', 'co2'].includes(f.kind)).length, 'asc']), ' report-card--table')}
    <p class="note">Overheating follows the usual guide for homes: no more than 3% of the hours a flat is let above ${s.overheat}°. Every limit is in Settings › Reports.</p>`;
}

function occupancy(d, ctx) {
  const t = d.totals, o = d.occupancy;
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Let', pct(o.rate), `${nf(o.occupied_days)} of ${nf(o.flat_days)} flat-days let`)}
      ${tile('Tenancies', `${nf(o.starts)} started`, `${nf(o.ends)} ended`)}
      ${tile('Empty all period', nf(o.empty_all_period.length), o.empty_all_period.length ? `flats ${o.empty_all_period.map(esc).join(', ')}` : 'every flat let')}
      ${tile('Heating on', hrs(t.heating_hours), 'radiators heating, all flats')}
      ${tile('Ventilation boosted', hrs(t.boost_hours), 'all flats')}
      ${tile('Someone at home', hrs(o.presence_hours), 'by the flats’ sensors')}
    </div>
    ${d.series.occupancy.some((v) => v != null) ? card('Flats let', line('oc-rate', d, d.series.occupancy, '%', pct, [], ctx)) : ''}
    ${card('Every flat', table('t-occ', d.flats, [
      ['Flat', 'flat', (x) => `<a href="#/flat/${encodeURIComponent(x.flat)}">${esc(x.flat)}</a>`],
      ['Floor', 'floor'],
      ['Occupied days', 'occupied_days', (x) => nf(x.occupied_days), { num: true }],
      ['Heating', 'heating_hours', (x) => hrs(x.heating_hours), { num: true }],
      ['Heating an occupied day', (x) => (x.occupied_days ? x.heating_hours / x.occupied_days : null), (x) => (x.occupied_days ? hrs(x.heating_hours / x.occupied_days) : '–'), { num: true }],
      ['Someone at home', 'presence_hours', (x) => hrs(x.presence_hours), { num: true }],
      ['Boost', 'boost_hours', (x) => hrs(x.boost_hours), { num: true }],
      ['Leak showing', 'leak_hours', (x) => hrs(x.leak_hours), { num: true }],
      ['Device not responding', 'offline_hours', (x) => hrs(x.offline_hours), { num: true }],
      ['Figures for', 'coverage', (x) => pct(x.coverage), { num: true }],
    ], ['heating_hours', 'desc']), ' report-card--table')}`;
}

function operations(d, ctx) {
  const ops = d.operations;
  return `${missing(d)}
    <div class="tiles rp-figures">
      ${tile('Alerts', nf(ops.alerts), `${nf(ops.red)} needed someone at once`, ops.red ? 'bad' : '')}
      ${tile('Time to “I’m on it”', mins(ops.ack_median_min), ops.acked ? `median of ${nf(ops.acked)}; 9 in 10 within ${mins(ops.ack_p90_min)}` : 'nobody tapped it yet')}
      ${tile('Leaks', nf(ops.leaks), 'water turned off by the system', ops.leaks ? 'bad' : '')}
      ${tile('Still open', nf(ops.open), 'raised in this period, not yet resolved', ops.open ? 'warn' : '')}
      ${tile('Facilities actions', nf(ops.actions), `${nf(ops.people.length)} people · ${nf(ops.log_entries)} log entries`)}
    </div>
    ${card('Alerts by kind', ops.kinds.length ? table('t-kinds', ops.kinds, [
      ['Alert', 'name'],
      ['How many', 'count', (x) => nf(x.count), { num: true }],
      ['Needed someone', 'red', (x) => nf(x.red), { num: true }],
      ['“I’m on it”, median', 'ack_median_min', (x) => mins(x.ack_median_min), { num: true }],
      ['9 in 10 within', 'ack_p90_min', (x) => mins(x.ack_p90_min), { num: true }],
      ['Resolved, median', 'resolve_median_min', (x) => mins(x.resolve_median_min), { num: true }],
    ], ['count', 'desc']) : '<p class="muted">No alerts in this period.</p>', ' report-card--table')}
    <div class="report-grid">
      ${card('Flats with most alerts', ops.top_flats.length ? bars(ops.top_flats.map((x) => ({ label: `Flat ${x.flat}`, value: x.count, text: nf(x.count) })), nf, 480) : '<p class="muted">None.</p>')}
      ${card('Who did what', ops.people.length ? bars(ops.people.map((x) => ({ label: x.name.length > 12 ? `${x.name.slice(0, 11)}…` : x.name, value: x.actions, text: `${nf(x.actions)} actions` })), nf, 480) : '<p class="muted">No actions by facilities.</p>')}
    </div>`;
}

// --- interaction ---------------------------------------------------------------------
function wire() {
  const form = document.getElementById('report-custom');
  if (form) form.addEventListener('submit', (e) => {
    e.preventDefault();
    const f = new FormData(form);
    let a = f.get('from'), b = f.get('to');
    if (!a || !b) return;
    if (a > b) [a, b] = [b, a];
    r.range = [a, b];
    fetchReport();
  });
  for (const chart of document.querySelectorAll('.report-body .chart')) {
    const tip = chart.querySelector('.tip');
    const svg = chart.querySelector('svg');
    const show = (e) => {
      const hit = e.target.closest('.hit');
      if (!hit) { tip.hidden = true; return; }
      const c = CHARTS[hit.dataset.chart];
      const i = Number(hit.dataset.i);
      const rows = c.series.map((s) => `<span class="tip__row"><span class="key ${s.cls}"></span>${esc(s.name)} <strong>${c.fmt(s.values[i])}</strong></span>`).join('');
      const total = c.series.length > 1 && !c.noTotal ? `<span class="tip__row tip__total">Total <strong>${c.fmt(c.series.reduce((t, s) => t + (s.values[i] || 0), 0))}</strong></span>` : '';
      tip.innerHTML = `<span class="tip__head">${esc(bucketLabel(c.d.range.buckets[i], c.d.range.period, r.ctx.tz(), true))}</span>${rows}${total}`;
      tip.hidden = false;
      const box = chart.getBoundingClientRect();
      const hb = hit.getBoundingClientRect();
      const left = Math.min(box.width - tip.offsetWidth - 4, Math.max(4, hb.left - box.left + hb.width / 2 - tip.offsetWidth / 2));
      tip.style.left = `${left}px`;
      tip.style.top = '4px';
      for (const h of svg.querySelectorAll('.hit.is-on')) h.classList.remove('is-on');
      hit.classList.add('is-on');
    };
    svg.addEventListener('mousemove', show);
    svg.addEventListener('mouseleave', () => { tip.hidden = true; for (const h of svg.querySelectorAll('.hit.is-on')) h.classList.remove('is-on'); });
  }
}

export function reportsClick(act, el) {
  if (act === 'report-tab') { r.tab = el.dataset.tab; history.replaceState(null, '', `#/reports/${r.tab}`); draw(); if (r.ctx && r.ctx.navParts) r.ctx.navParts(); return true; }
  if (act === 'report-preset') { r.range = presetRange(el.dataset.preset, r.ctx.today()); fetchReport(); return true; }
  if (act === 'report-print') { window.print(); return true; }
  if (act === 'report-more') { r.expanded[el.dataset.table] = true; draw(); return true; }
  if (act === 'report-sort') {
    const id = el.dataset.table;
    const colIndex = Number(el.dataset.col);
    const key = (SORT_KEYS[id] || [])[colIndex];
    const cur = r.sort[id] || DEFAULT_SORT[id];
    r.sort[id] = [key, cur && cur[0] === key && cur[1] === 'desc' ? 'asc' : 'desc'];
    draw();
    document.querySelector(`#${id} [data-col="${colIndex}"]`)?.focus();
    return true;
  }
  return false;
}

export function reportsReset() { r.drawn = ''; }
