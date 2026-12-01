// The war economy on screen (ECO): one figure per nation in the top strip; a tap on the
// seat's own opens a sheet of its components under the world's own resource names (income,
// pools, months of fuel, the territories that pay less than they print, with why); a tap on
// another nation's gives its figure and says it is read from the map; the seat's own lists the
// places it can raise a piece at and the pieces it is raising (realism-raise.js); the economy layer of the
// territory map fills each territory by its output in five fixed bands from the server's heat block.
// Another nation's components are never drawn: the server does not send them. No resource is
// named here: names, units and roles come from the seat's own `economy.own.income`.
// Nothing here touches the page on import.

import { h, svg } from '../dom.js';
import { shortDate } from '../realism-rules.js';
import { bar } from './realism-marks.js';
import { economyRaising } from './realism-raise.js';
import { codebreakingBlock } from './realism-reports.js';

const num = (n) => (Number.isInteger(n) ? String(n) : String(Number(Number(n).toFixed(2))));
const rel = (n) => n?.relation;

/** "Grain 10 tons" from an income row. */
const incomeLine = (r) => `${r.name} ${num(r.amount)}${r.unit ? ` ${r.unit}` : ''}`;

/** The world's names of the resources that have `role`, in the world's order: "Grain, Iron". */
function namesOf(income, role) {
  return (income ?? []).filter((r) => r.role === role).map((r) => r.name).join(', ');
}

const shortDay = (iso) => {
  const d = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', timeZone: 'UTC' });
};

/**
 * Why a territory pays less than it prints, in words, from what the seat is sent: the share
 * of each role it pays (`factors`), what it yields now against what the board prints, and the
 * map's own held-since line. `[]` for a territory that pays all it prints.
 */
export function shortfalls(own, printedByArea, areaByKey) {
  const roleOf = new Map((own?.income ?? []).map((r) => [r.key, r]));
  const out = [];
  for (const t of own?.territories ?? []) {
    const printed = printedByArea.get(t.area) ?? {};
    const a = areaByKey.get(t.area);
    const since = a?.held_since ? `, taken ${shortDay(a.held_since)}${a.taken_from ? ` from ${a.taken_from.name}` : ''}` : '';
    const lines = [];
    const keys = new Set([...Object.keys(printed), ...Object.keys(t.yields ?? {})]);
    for (const key of [...keys].sort()) {
      const res = roleOf.get(key);
      if (!res) continue;
      const want = Number(printed[key] ?? 0);
      const now = Number(t.yields?.[key] ?? 0);
      const share = Number(t.factors?.[res.role] ?? 1);
      const paid = now * share;
      if (paid >= want - 1e-9) continue;
      let why;
      if (now < want && share >= 1) why = 'its industry has moved, so it yields less than printed';
      else if (res.role === 'supply' && share < 1) why = `its links to you are not joined yet${since}`;
      else if (share <= 0) why = `it pays nothing yet${since}`;
      else why = `only ${num(Math.round(share * 100))} in 100 of it reaches you${since}`;
      lines.push({ resource: res.name, paid, want, why });
    }
    if (lines.length) out.push({ area: t.area, name: t.name, lines });
  }
  return out;
}

/** Months of fuel at the fuel bar's full length [proposed]. */
export const FUEL_BAR_MONTHS = 12;

let folded = false;

/** Whether the seat's own sheet keeps its components behind "More" (Beginner's room); set at each draw of the room. */
export function foldEconomy(on) { folded = Boolean(on); }

/**
 * The seat's own sheet: components under the world's names, then where the nation can raise a
 * piece and what it is raising (`onRaise(place)` opens a place's kinds, `onMap(area)` the map at
 * an area). `map` is the seat's map block.
 */
export function ownSheet(economy, map, { levers, act, onRaise = null, onMap = null } = {}) {
  const own = economy.own;
  const income = own.income ?? [];
  const areas = new Map((map?.areas ?? []).map((a) => [a.key, a]));
  const printed = new Map((map?.areas ?? []).map((a) => [a.key, a.yields ?? {}]));
  const less = shortfalls(own, printed, areas);
  const pools = [['output', own.pools?.output], ['manpower', own.pools?.manpower]]
    .filter(([, v]) => v !== undefined)
    .map(([role, v]) => h('li', { 'data-pool': role }, `${namesOf(income, role) || role}: ${num(v)} in the pool`));
  const fuel = namesOf(income, 'fuel');
  const fuelLine = own.fuel_months === null || own.fuel_months === undefined
    ? `${fuel || 'Fuel'}: no stock is kept in this game`
    : `${fuel || 'Fuel'} lasts ${num(own.fuel_months)} months at this income`;
  const stock = own.pools?.fuel;
  const months = Number(own.fuel_months);
  const fuelBar = own.fuel_months === null || own.fuel_months === undefined || !Number.isFinite(months) ? null
    : bar({ value: months, limit: FUEL_BAR_MONTHS, name: `${fuel || 'Fuel'} lasts`, unit: 'months', num: false, extra: 'rl-eco-fuelbar' });
  const stockMark = stock === undefined ? null : h('span', { class: 'rl-eco-stock' }, `${fuel || 'Fuel'} stock ${num(stock)}`);
  const parts = [
    h('h4', {}, 'Income'),
    h('ul', { class: 'rl-eco-income' }, income.map((r) => h('li', { 'data-resource': r.key }, incomeLine(r)))),
    h('h4', {}, 'Pools'),
    h('ul', { class: 'rl-eco-pools' }, pools),
    h('div', { class: 'rl-eco-fuelrow' }, stockMark, fuelBar, h('p', { class: 'rl-eco-fuel' }, fuelLine)),
    h('h4', {}, 'Territories that pay less than they print'),
    less.length
      ? h('ul', { class: 'rl-eco-less' }, less.map((t) => h('li', { 'data-area': t.area },
        h('strong', {}, t.name),
        t.lines.map((l) => h('span', { class: 'rl-eco-line' },
          bar({ value: l.paid, limit: l.want, name: `${l.resource} in ${t.name}`, words: `${l.resource} in ${t.name}: pays ${num(l.paid)} of ${num(l.want)} printed` }),
          h('span', { class: 'rl-eco-why' }, ` ${l.resource}: pays ${num(l.paid)} of ${num(l.want)} printed, because ${l.why}.`))))))
      : h('p', { class: 'muted rl-eco-none' }, 'Every territory you hold pays what it prints.'),
  ];
  const components = folded ? h('details', { class: 'rl-eco-more' }, h('summary', {}, 'More'), parts) : parts;
  return h('section', { class: 'rl-eco-sheet', 'aria-label': `${own.nation.name}: the war economy`, 'data-nation': own.nation.key },
    h('h3', {}, `${own.nation.name}: your war economy`),
    h('p', { class: 'muted' }, `Counted for ${economy.day}.`),
    components,
    economyRaising(own, { onRaise, onMap }),
    codebreakingBlock(levers, act));
}

/**
 * Another nation's sheet: its figure, and that it is read from the map; with `onOffer`, a
 * "Make an offer" that calls `onOffer(nation)`.
 */
export function otherSheet(figure, { onOffer = null } = {}) {
  return h('section', { class: 'rl-eco-sheet rl-eco-other', 'aria-label': `${figure.nation.name}: war economy`, 'data-nation': figure.nation.key },
    h('h3', {}, figure.nation.name),
    h('p', { class: 'rl-eco-figure' }, `War-economy figure ${num(figure.figure)}`),
    h('p', { class: 'muted' }, 'Read from the map: what it holds, at what the board prints. You see no more of it.'),
    onOffer ? h('button', { type: 'button', class: 'rl-btn rl-eco-offer', onclick: () => onOffer(figure.nation) }, 'Make an offer') : null);
}

/**
 * The strip's chips and the sheet under them: `economyStrip(rv)`. One button per nation, the
 * seat's own marked; a tap opens that nation's sheet below, a second tap closes it; `onOffer`
 * puts "Make an offer" on another nation's sheet. `null`
 * when the game keeps no economy.
 */
export function economyStrip(rv, { act, onOffer = null } = {}) {
  const economy = rv.economy;
  if (!economy?.figures?.length) return null;
  let open = null;
  const sheet = h('div', { class: 'rl-eco-slot' });
  const chips = h('div', { class: 'rl-eco-chips', role: 'group', 'aria-label': 'War economy by nation' });
  const draw = () => {
    chips.replaceChildren(...economy.figures.map((f) => h('button', {
      type: 'button', class: `rl-eco-chip rl-eco-${rel(f.nation) ?? 'neutral'}`, 'aria-expanded': String(open === f.nation.key),
      'data-nation': f.nation.key, onclick: () => { open = open === f.nation.key ? null : f.nation.key; draw(); },
    }, h('span', { class: 'rl-eco-name' }, rel(f.nation) === 'own' ? `${f.nation.name} (yours)` : f.nation.name),
    ' ', h('span', { class: 'rl-eco-num' }, num(f.figure)))));
    const f = economy.figures.find((x) => x.nation.key === open);
    if (!f) sheet.replaceChildren();
    else sheet.replaceChildren(rel(f.nation) === 'own' && economy.own ? ownSheet(economy, rv.map, { levers: rv.desk?.levers, act }) : otherSheet(f, { onOffer }));
  };
  draw();
  return h('div', { class: 'rl-eco' }, chips, sheet);
}

/** The heat layer's band count: the public scale has this many edges, lowest first. */
const BANDS = 5;

/**
 * The heat layer's bands from the public scale `scale` (five rising edges, the last band open
 * above its edge): [{ band, low, high, label }], or null for anything else. Nothing here looks
 * at a value on the board, so no band is scaled to the largest of them.
 */
export function heatBands(scale) {
  if (!Array.isArray(scale) || scale.length !== BANDS) return null;
  if (!scale.every((e) => typeof e === 'number' && Number.isFinite(e))) return null;
  if (scale.some((e, i) => i > 0 && e <= scale[i - 1])) return null;
  return scale.map((low, i) => {
    const high = i + 1 < BANDS ? scale[i + 1] : null;
    const label = i === 0 ? `Under ${num(high)}` : high === null ? `${num(low)} and over` : `${num(low)} to ${num(high)}`;
    return { band: i + 1, low, high, label };
  });
}

/** The band a known output falls in: the last whose low edge it reaches, else the first. */
const bandOf = (bands, value) => [...bands].reverse().find((b) => value >= b.low) ?? bands[0];

/**
 * The heat layer from the economy block's `heat`: { bands, by } where `by` maps a territory key
 * to { value, as_of, state, band }; state is 'band', 'zero' (known, yields nothing) or 'unknown'
 * (the seat does not know it). A territory the block does not name is not in `by`. Null when the
 * block is missing or its scale is not five rising edges: the layer is then not offered.
 */
export function heatLayer(heat) {
  const bands = heatBands(heat?.scale);
  if (!bands || !Array.isArray(heat.entries)) return null;
  const by = new Map();
  for (const e of heat.entries) {
    const known = typeof e.value === 'number' && Number.isFinite(e.value);
    const state = !known ? 'unknown' : e.value === 0 ? 'zero' : 'band';
    by.set(e.territory_key, { value: known ? e.value : null, as_of: known ? e.as_of ?? null : null, state, band: state === 'band' ? bandOf(bands, e.value) : null });
  }
  return { bands, by };
}

/** A territory's output in words, for its name on the map: '' for one the layer does not name. */
export function heatWords(layer, key) {
  const t = layer?.by.get(key);
  if (!t) return '';
  if (t.state === 'unknown') return 'output unknown to you';
  const on = t.as_of ? `, as of ${shortDate(t.as_of)}` : '';
  return t.state === 'zero' ? `output nothing a month${on}` : `output ${num(t.value)} a month, ${t.band.label}${on}`;
}

const heatClass = (t) => (t.state === 'band' ? `rl-heat-fill rl-heat-b${t.band.band}` : `rl-heat-fill rl-heat-${t.state}`);

/**
 * The fills: one path per land area the layer names, by its band, or plainly for a known zero or
 * an unknown. `pathOf(key)` is the area's outline. The group takes no pointer and no screen
 * reader: the area under it keeps its tap and carries the words (`heatWords`).
 */
export function heatFills(layer, areas, pathOf) {
  return svg('g', { class: 'rl-heat', 'pointer-events': 'none', 'aria-hidden': 'true' },
    areas.filter((a) => a.kind === 'land' && layer.by.has(a.key)).map((a) => {
      const t = layer.by.get(a.key);
      return svg('path', {
        d: pathOf(a.key), class: heatClass(t), 'data-area': a.key, 'data-heat': t.state, 'data-band': t.band?.band ?? null,
      });
    }));
}

const territories = (n) => `${n} ${n === 1 ? 'territory' : 'territories'}`;

/**
 * The layer's key, under the map: each band with its edges and how many of the board's land
 * areas are in it, then the known zeros and the unknown; the swatches repeat the fills.
 */
export function heatKey(layer, areas) {
  const land = areas.filter((a) => a.kind === 'land' && layer.by.has(a.key)).map((a) => layer.by.get(a.key));
  const count = (pred) => land.filter(pred).length;
  const row = (cls, label, n) => h('li', {},
    svg('svg', { class: 'rl-heat-swatch', viewBox: '0 0 16 16', width: 16, height: 16, 'aria-hidden': 'true', focusable: 'false' },
      svg('rect', { class: cls, x: 1, y: 1, width: 14, height: 14 })),
    ` ${label}: ${territories(n)}`);
  return h('section', { class: 'rl-heat-key', 'aria-label': 'Economy layer key' },
    h('p', { class: 'muted' }, 'Output a month of each territory, as your own books know it, in five fixed bands.'),
    h('ul', { role: 'list' },
      layer.bands.map((b) => row(`rl-heat-fill rl-heat-b${b.band}`, b.label, count((t) => t.band === b))),
      row('rl-heat-fill rl-heat-zero', 'Nothing', count((t) => t.state === 'zero')),
      row('rl-heat-fill rl-heat-unknown', 'Unknown to you', count((t) => t.state === 'unknown'))),
    h('p', { class: 'muted' }, 'Sea zones and territories with no output reading are not drawn.'));
}

/** The layer as a table, for List: each territory the layer names, its output, band and day. */
export function heatTable(layer, areas) {
  const bandWords = (t) => (t.state === 'unknown' ? 'Unknown to you' : t.state === 'zero' ? 'Nothing' : t.band.label);
  const rows = areas.filter((a) => a.kind === 'land' && layer.by.has(a.key)).sort((p, q) => (p.name < q.name ? -1 : p.name > q.name ? 1 : 0));
  return h('table', { class: 'rl-map-list rl-heat-list' },
    h('caption', {}, 'Output a month of each territory, as you know it'),
    h('thead', {}, h('tr', {}, ['Territory', 'Output a month', 'Band', 'As of'].map((c) => h('th', { scope: 'col' }, c)))),
    h('tbody', {}, rows.map((a) => {
      const t = layer.by.get(a.key);
      return h('tr', { 'data-area': a.key },
        h('th', { scope: 'row' }, a.name),
        h('td', {}, t.value === null ? 'Unknown' : num(t.value)),
        h('td', {}, bandWords(t)),
        h('td', {}, t.as_of ? shortDate(t.as_of) : ''));
    })));
}
