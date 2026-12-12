// Cached map shapes: the map file never changes in play, so its borders are worked out once
// per file and each area's, backdrop ring's and border's projected path once per file and
// projection. A redraw, a pan or a zoom reuses them, and the drawing is the same as one made
// with nothing cached.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { installDom } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
const { territoryDrawing, forgetLands, forgetMarks } = await import('../js/views/realism-territory.js');
const { borders, regionFrames } = await import('../js/realism-rules.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const TOY = JSON.parse(readFileSync(new URL('./fixtures/toy.map.json', import.meta.url)));
const GLOBE = JSON.parse(readFileSync(new URL('../../worlds/maps/autumn-1941-globe.json', import.meta.url)));
const TMAP = fixture.territory_map;
const DESK = { width: 960, height: 740 };

/** The drawing as text: every element, its attributes and its text, ids made from the drawing count left out. */
function serial(node) {
  if (node.tagName === undefined) return node.data ?? '';
  const attrs = [...node.attrs].map(([k, v]) => `${k}="${v.replace(/rl-(tm-clip|hp)-\d+/g, 'rl-$1-N')}"`).join(' ');
  return `<${node.tagName} ${attrs}>${node.childNodes.map(serial).join('')}</${node.tagName}>`;
}

/** `shapes` with its vertices counted as they are read. */
function counted(shapes) {
  const reads = { n: 0 };
  const vertices = new Proxy(shapes.vertices, {
    get(target, key) {
      if (typeof key === 'string' && /^\d+$/.test(key)) reads.n += 1;
      return target[key];
    },
  });
  return { shapes: { ...shapes, vertices }, reads };
}

/** A territory map block for the globe file: every area as land, one region. */
const globeMap = () => ({
  ...structuredClone(TMAP),
  coords: GLOBE.coords,
  box: GLOBE.box,
  areas: Object.keys(GLOBE.areas).map((key) => ({ key, name: key, kind: 'land', region: 'all' })),
  regions: [{ key: 'all', name: 'All' }],
  marks: [],
  orders: [],
});

test('the borders of a map file are worked out once and shared, frozen', () => {
  const shapes = structuredClone(TOY);
  const first = borders(shapes);
  assert.equal(borders(shapes), first);
  assert.ok(Object.isFrozen(first));
  assert.deepEqual(first, borders(structuredClone(TOY)));
});

test('a second drawing of the same map file reads none of its vertices, at another zoom too', () => {
  const { shapes, reads } = counted(structuredClone(TOY));
  territoryDrawing(TMAP, shapes, { px: DESK });
  assert.ok(reads.n > 0);
  reads.n = 0;
  territoryDrawing(TMAP, shapes, { px: DESK });
  territoryDrawing(TMAP, shapes, { px: DESK, zoom: 2 });
  assert.equal(reads.n, 0);
});

test('another projection box draws its paths afresh', () => {
  const { shapes, reads } = counted(structuredClone(GLOBE));
  const map = globeMap();
  territoryDrawing(map, shapes, { px: DESK });
  reads.n = 0;
  territoryDrawing({ ...map, box: [-100, -40, 200, 70] }, shapes, { px: DESK });
  assert.ok(reads.n > 0);
});

test('the drawing is the same with the paths cached as with nothing cached', () => {
  for (const [map, file, opts] of [
    [TMAP, TOY, {}],
    [TMAP, TOY, { layer: 'economy' }],
    [globeMap(), GLOBE, {}],
    [globeMap(), GLOBE, { coast: { rings: [[[-80, 30], [-70, 30], [-70, 40], [-80, 40]]] } }],
  ]) {
    const warm = structuredClone(file);
    territoryDrawing(map, warm, { px: DESK, ...opts });
    const cached = serial(territoryDrawing(map, warm, { px: DESK, ...opts }));
    const cold = serial(territoryDrawing(map, structuredClone(file), { px: DESK, ...opts }));
    assert.ok(cached.includes('rl-area'));
    assert.equal(cached, cold);
  }
});

test('each region frame is the box around every vertex of its areas, as before the boxes were kept', () => {
  const map = { ...globeMap(), regions: [{ key: 'all', name: 'All', parent: null }, { key: 'some', name: 'Some', parent: 'all' }] };
  map.areas = map.areas.map((a, i) => ({ ...a, region: i % 3 ? 'all' : 'some' }));
  const shapes = structuredClone(GLOBE);
  const naive = (region) => {
    const pts = map.areas.filter((a) => (region === 'all' ? true : a.region === region)).flatMap((a) => shapes.areas[a.key].rings.flat().map((i) => shapes.vertices[i]));
    const b = { west: Infinity, south: Infinity, east: -Infinity, north: -Infinity };
    for (const [x, y] of pts) {
      b.west = Math.min(b.west, x); b.south = Math.min(b.south, y); b.east = Math.max(b.east, x); b.north = Math.max(b.north, y);
    }
    return b;
  };
  for (let round = 0; round < 2; round += 1) {
    const frames = regionFrames(map, shapes);
    assert.deepEqual(frames.get('all'), naive('all'));
    assert.deepEqual(frames.get('some'), naive('some'));
  }
});

test('a redraw in the same slot moves the land over and draws the same map; a new layer draws it afresh', () => {
  forgetLands();
  forgetMarks();
  const shapes = structuredClone(TOY);
  const areaNode = (root) => root.querySelector('.rl-area');
  const first = areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test' }));
  const again = territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test' });
  assert.equal(areaNode(again), first);
  assert.equal(serial(again), serial(territoryDrawing(TMAP, structuredClone(TOY), { px: DESK })));
  const kept = areaNode(again);
  const economy = areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test', layer: 'economy' }));
  assert.notEqual(economy, kept);
  const renamed = { ...TMAP, areas: TMAP.areas.map((a, i) => (i ? a : { ...a, name: `${a.name} (renamed)` })) };
  assert.notEqual(areaNode(territoryDrawing(renamed, shapes, { px: DESK, slot: 'test', layer: 'economy' })), economy);
  forgetLands();
});

test('no layer named and the Military layer named draw the same land, so the slot keeps it across both', () => {
  // the room's view names the layer it resolved, the theatre's own redraw names none
  forgetLands();
  forgetMarks();
  const shapes = structuredClone(TOY);
  const areaNode = (root) => root.querySelector('.rl-area');
  const named = areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test', layer: 'military' }));
  assert.equal(areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test' })), named);
  assert.equal(areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test', layer: 'military' })), named);
  assert.notEqual(areaNode(territoryDrawing(TMAP, shapes, { px: DESK, slot: 'test', layer: 'diplomatic' })), named);
  forgetLands();
});
