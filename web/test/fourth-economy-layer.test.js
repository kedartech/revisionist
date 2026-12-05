// The readable economy map and the region jump: the Economy layer fills each land territory
// the seat knows by one of five fixed bands from the server's heat entries (`economy.heat`),
// never from the board's printed yields and never scaled to the largest value; a territory the
// seat does not know is drawn plainly, apart from one it knows yields nothing; a sea zone or a
// territory the heat block does not name is not drawn. The layer takes no pointer, keeps the
// pieces on it, and has a key and a list with the numbers. The old pips and holder stripes are
// not drawn on it. One Jump to control takes the map to any declared region.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };

const eco = await import('../js/views/realism-economy.js');
const { territoryDrawing, territoryView } = await import('../js/views/realism-territory.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const SHAPES = JSON.parse(readFileSync(new URL('./fixtures/toy.map.json', import.meta.url)));
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');
const DESK = { width: 960, height: 740 };
const SCALE = [0, 1, 5, 10, 20];

const map = () => structuredClone(fixture.territory_map);
const heat = () => structuredClone(fixture.economy.heat);
const draw = (opts = {}, m = map()) => territoryDrawing(m, SHAPES, { px: DESK, layer: 'economy', heat: heat(), ...opts });
const view = (opts = {}, m = map()) => territoryView(m, SHAPES, { px: DESK, mode: 'map', heat: heat(), ...opts });
const fill = (pic, key) => pic.querySelectorAll('path.rl-heat-fill').find((p) => p.getAttribute('data-area') === key);
const group = (el, label) => el.querySelectorAll('[role="group"]').find((g) => g.getAttribute('aria-label') === label);
const layerWords = (v) => group(v, 'Layer')?.querySelectorAll('button').map(words) ?? [];

// --- Rule 1: five fixed labelled bands from the heat entries; unknown, zero and unavailable apart

test('the five bands come from the public edges alone, each labelled; a scale that is not five rising edges gives none', () => {
  const bands = eco.heatBands(SCALE);
  assert.deepEqual(bands.map((b) => b.label), ['Under 1', '1 to 5', '5 to 10', '10 to 20', '20 and over']);
  assert.deepEqual(bands.map((b) => b.band), [1, 2, 3, 4, 5]);
  assert.equal(eco.heatBands([0, 1, 5, 10]), null, 'four edges');
  assert.equal(eco.heatBands([0, 5, 1, 10, 20]), null, 'not rising');
  assert.equal(eco.heatBands(null), null);
  assert.equal(eco.heatBands([0, 1, 5, 10, 'x']), null);
});

test('each known territory is filled by its band from the heat entry; zero, unknown and a sea zone are told apart', () => {
  const pic = draw();
  assert.equal(fill(pic, 'norra_hills').getAttribute('data-band'), '2', '4 a month is in 1 to 5');
  assert.equal(fill(pic, 'norra_plain').getAttribute('data-band'), '3', '6 a month is in 5 to 10, not the top band');
  assert.ok(fill(pic, 'norra_plain').classList.contains('rl-heat-b3'));
  const zero = fill(pic, 'isle');
  assert.equal(zero.getAttribute('data-heat'), 'zero');
  assert.equal(zero.getAttribute('data-band'), null, 'a known zero is not a band');
  const unknown = fill(pic, 'sudland_coast');
  assert.equal(unknown.getAttribute('data-heat'), 'unknown', 'not known is not zero');
  assert.ok(unknown.classList.contains('rl-heat-unknown'));
  assert.equal(unknown.getAttribute('data-band'), null, 'an unknown territory is never filled with a band');
  assert.equal(fill(pic, 'the_gulf'), undefined, 'a sea zone has no output and nothing is drawn on it');
  assert.equal(fill(pic, 'open_sea'), undefined);
});

test('the bands read the heat entries, never the printed yields, and the last band is open-ended', () => {
  const m = map();
  for (const a of m.areas) a.yields = { grain: 9999 };
  const h = heat();
  h.entries.find((e) => e.territory_key === 'norra_hills').value = 25;
  const pic = draw({ heat: h }, m);
  assert.equal(fill(pic, 'norra_hills').getAttribute('data-band'), '5', '25 is in 20 and over');
  assert.equal(fill(pic, 'norra_plain').getAttribute('data-band'), '3', 'the yields do not move a band');
  const top = heat();
  top.entries.find((e) => e.territory_key === 'norra_plain').value = 400;
  assert.equal(fill(draw({ heat: top }), 'norra_hills').getAttribute('data-band'), '2', 'a large value elsewhere does not move a band');
});

test('with no heat block, or no scale, only the Economy layer goes: the map still draws', () => {
  const none = view({ heat: null });
  assert.ok(none.querySelector('svg.rl-tm-svg'), 'the map is drawn');
  assert.ok(!layerWords(none).includes('Economy'), 'the layer is not offered');
  const noScale = heat();
  noScale.scale = [];
  assert.ok(!layerWords(view({ heat: noScale })).includes('Economy'), 'an absent scale hides the layer');
  const asked = view({ heat: null, layer: 'economy' });
  assert.equal(asked.querySelectorAll('path.rl-heat-fill').length, 0, 'asked for anyway, it draws no fill');
  assert.ok(asked.querySelector('svg.rl-tm-svg'));
  assert.ok(layerWords(view()).includes('Economy'), 'with heat it is offered');
});

test('the key names each band with its edges and how many territories are in it, then zero, unknown and not drawn', () => {
  const v = view({ layer: 'economy' });
  const key = v.querySelector('.rl-heat-key');
  assert.ok(key, 'a key under the map');
  const rows = key.querySelectorAll('li').map(words);
  assert.deepEqual(rows, [
    'Under 1: 0 territories',
    '1 to 5: 1 territory',
    '5 to 10: 1 territory',
    '10 to 20: 0 territories',
    '20 and over: 0 territories',
    'Nothing: 1 territory',
    'Unknown to you: 1 territory',
  ]);
  assert.match(words(key), /output a month/i);
  assert.match(words(key), /sea zones? .*not drawn/i);
  assert.equal(view({ layer: 'military' }).querySelector('.rl-heat-key'), null, 'only on the Economy layer');
});

// --- Rule 2: one Jump to control reaches every declared region ------------------------------

const pacific = () => {
  const m = map();
  m.regions = m.regions.map((r) => (r.key === 'waters' ? { key: 'pacific', name: 'Pacific', parent: null } : r));
  for (const a of m.areas) if (a.region === 'waters') a.region = 'pacific';
  return m;
};

test('one Jump to control lists the whole map and every declared region, the Pacific by its own name', () => {
  const v = territoryView(pacific(), SHAPES, { px: DESK, frame: 'north', overlay: true });
  const jumps = v.querySelectorAll('select.rl-tm-jump');
  assert.equal(jumps.length, 1, 'one control');
  const jump = jumps[0];
  assert.equal(jump.getAttribute('aria-label'), 'Jump to region');
  assert.deepEqual(jump.querySelectorAll('option').map((o) => o.value), ['', 'mainland', 'north', 'south', 'pacific']);
  assert.deepEqual(jump.querySelectorAll('option').map(words), ['Whole map', 'The Mainland', 'The North', 'The South', 'Pacific']);
  assert.deepEqual(jump.querySelectorAll('option[selected]').map(words), ['The North']);
  assert.equal(v.querySelectorAll('select.rl-tm-fold-region').length, 0, 'no second region control on a phone');
  assert.equal(group(v, 'Region').querySelectorAll('button').length, 0, 'no row of region buttons');
});

test('choosing a region in Jump to frames the map on it', () => {
  const frames = [];
  const v = territoryView(pacific(), SHAPES, { px: DESK, frame: 'north', onFrame: (f) => frames.push(f) });
  v.querySelector('select.rl-tm-jump').dispatchEvent({ type: 'change', target: { value: 'pacific' } });
  assert.deepEqual(frames, ['pacific']);
  const there = territoryDrawing(pacific(), SHAPES, { px: DESK, frame: 'pacific' });
  assert.deepEqual(there.getAttribute('viewBox').split(' ').map(Number), [100, 0, 200, 200], 'the Pacific frame is its areas\' box');
});

// --- Rule 3: the layer takes no pointer, keeps the pieces, and has words and a list ---------

test('the fills take no pointer and are hidden from a screen reader; the pieces stay on the layer, over them', () => {
  const pic = draw();
  const layer = pic.querySelector('g.rl-heat');
  assert.equal(layer.getAttribute('pointer-events'), 'none');
  assert.equal(layer.getAttribute('aria-hidden'), 'true');
  assert.match(read('css/c-economy.css'), /\.rl-heat\s*\{[^}]*pointer-events:\s*none/);
  const military = territoryDrawing(map(), SHAPES, { px: DESK, layer: 'military', heat: heat() });
  const marks = (el) => el.querySelectorAll('g.rl-tm-mark').length + el.querySelectorAll('g.rl-tm-stack').length;
  assert.ok(marks(military) > 0);
  assert.equal(marks(pic), marks(military), 'every piece is drawn on the Economy layer');
  const frame = pic.querySelector('g.rl-tm-frame');
  const kids = frame.children;
  assert.ok(kids.indexOf(layer) < kids.indexOf(frame.querySelector('g.rl-tm-over')), 'the fills lie under the pieces and labels');
  assert.equal(military.querySelector('g.rl-heat'), null, 'and only on the Economy layer');
});

test('each land area names its output in words on the Economy layer', () => {
  const pic = draw();
  const label = (key) => pic.querySelectorAll('path.rl-area').find((p) => p.getAttribute('data-area') === key).getAttribute('aria-label');
  assert.match(label('norra_plain'), /output 6 a month, 5 to 10, as of 2 Apr$/);
  assert.match(label('isle'), /output nothing a month, as of 2 Apr$/);
  assert.match(label('sudland_coast'), /output unknown to you$/);
  assert.doesNotMatch(label('the_gulf'), /output/);
});

test('List on the Economy layer has a table of each territory\'s output and band', () => {
  const v = view({ layer: 'economy', mode: 'list' });
  const table = v.querySelector('table.rl-heat-list');
  assert.ok(table);
  const rows = table.querySelectorAll('tbody tr').map((r) => r.children.map(words));
  assert.deepEqual(rows, [
    ['The Isle', '0', 'Nothing', '2 Apr'],
    ['The Norra Hills', '4', '1 to 5', '2 Apr'],
    ['The Norra Plain', '6', '5 to 10', '2 Apr'],
    ['The Sudland Coast', 'Unknown', 'Unknown to you', ''],
  ]);
  assert.ok(v.querySelector('table.rl-area-list'), 'the board\'s own list stays');
});

// --- Rule 4: no pips, no stripes on the layer, five fixed band classes, no ramp ------------

test('the Economy layer draws no pips and no holder stripes or dots', () => {
  const held = map();
  const holders = new Map(fixture.economy_areas.map((a) => [a.key, a.holder]));
  for (const a of held.areas) a.holder = holders.get(a.key) ?? null;
  const military = territoryDrawing(held, SHAPES, { px: DESK, layer: 'military', heat: heat() });
  assert.ok(military.querySelectorAll('path.rl-hold').length > 0, 'the Military layer keeps its holder patterns');
  const pic = draw({}, held);
  assert.equal(pic.querySelectorAll('g.rl-eco-pips').length, 0);
  assert.equal(pic.querySelectorAll('circle.rl-eco-pip').length, 0);
  assert.equal(pic.querySelectorAll('path.rl-hold').length, 0, 'no holder pattern over the fills');
  assert.equal(pic.querySelectorAll('pattern').length, 0);
  assert.equal(eco.economyPips, undefined, 'the pips are gone from the module');
});

test('each band is a fixed class in thermal tokens: no inline colour, no ramp, no gradient', () => {
  const pic = draw();
  for (const p of pic.querySelectorAll('path.rl-heat-fill')) {
    assert.equal(p.getAttribute('fill'), null);
    assert.equal(p.getAttribute('style'), null);
    assert.equal(p.getAttribute('fill-opacity'), null);
  }
  const css = read('css/c-economy.css').replace(/\/\*[\s\S]*?\*\//g, '');
  for (const n of [1, 2, 3, 4, 5]) assert.match(css, new RegExp(`\\.rl-heat-b${n}\\s*\\{[^}]*fill:[^;}]*var\\(--`), `band ${n}`);
  assert.doesNotMatch(css, /\.rl-heat-b6/);
  assert.doesNotMatch(css, /gradient/i);
  assert.doesNotMatch(css, /#[0-9a-f]{3,8}\b/i);
  assert.doesNotMatch(css, /rgba?\(/);
});
