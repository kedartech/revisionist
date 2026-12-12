// Quicker drop targets: while a piece is carried, the area under the finger is found on every
// pointer move. Each area's box is kept per map file and a point outside it is not tested
// against the area's rings; the answer is the same as testing every ring.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const { areaAt, inArea } = await import('../js/map/hit.js');
const { territoryProjection, boxOf } = await import('../js/realism-rules.js');

const GLOBE = JSON.parse(readFileSync(new URL('../../worlds/maps/autumn-1941-globe.json', import.meta.url)));
const TOY = JSON.parse(readFileSync(new URL('./fixtures/toy.map.json', import.meta.url)));

/** The test before the boxes: an odd number of ring crossings, every ring tried. */
function slowInArea(shapes, key, [x, y]) {
  const rings = shapes?.areas?.[key]?.rings ?? [];
  let inside = false;
  for (const ring of rings) {
    const pts = ring.map((i) => shapes.vertices[i]);
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i, i += 1) {
      const [xi, yi] = pts[i];
      const [xj, yj] = pts[j];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}

/** Points over the whole box on a grid, plus each area's label point and its vertices' corners. */
function samples(shapes, across = 48, down = 24) {
  const [west, south, east, north] = shapes.box;
  const pts = [];
  for (let i = 0; i <= across; i += 1) {
    for (let j = 0; j <= down; j += 1) pts.push([west + ((east - west) * i) / across, south + ((north - south) * j) / down]);
  }
  for (const area of Object.values(shapes.areas)) {
    if (area.label) pts.push(area.label);
    const v = area.rings.flat().map((i) => shapes.vertices[i]);
    if (!v.length) continue;
    const xs = v.map(([x]) => x);
    const ys = v.map(([, y]) => y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    pts.push([x0, y0], [x1, y1], [x0, y1], [x1, y0], [(x0 + x1) / 2, (y0 + y1) / 2], v[0]);
  }
  return pts;
}

for (const [name, file] of [['the 1941 globe map', GLOBE], ['the toy map', TOY]]) {
  test(`every area of ${name} answers as the ring test does, at every sample point`, () => {
    const shapes = structuredClone(file);
    const keys = Object.keys(shapes.areas);
    let inside = 0;
    for (const pt of samples(shapes)) {
      for (const key of keys) {
        const want = slowInArea(shapes, key, pt);
        assert.equal(inArea(shapes, key, pt), want, `${key} at ${pt}`);
        if (want) inside += 1;
      }
    }
    assert.ok(inside > 0);
  });
}

test('the area under a point of the drawing is the same as before the boxes', () => {
  const shapes = structuredClone(GLOBE);
  const proj = territoryProjection(shapes.coords, boxOf(shapes.box));
  const keys = Object.keys(shapes.areas);
  let found = 0;
  for (const pt of samples(shapes, 30, 15)) {
    const xy = proj.point(pt);
    const want = keys.find((key) => slowInArea(shapes, key, proj.invert(xy))) ?? null;
    const got = areaAt(shapes, proj, xy, keys);
    assert.equal(got, want);
    if (got) found += 1;
  }
  assert.ok(found > 0);
});

test('a point outside an area\'s box reads none of the area\'s vertices once its box is kept', () => {
  const shapes = structuredClone(GLOBE);
  let reads = 0;
  const counted = {
    ...shapes,
    vertices: new Proxy(shapes.vertices, {
      get(t, k) {
        if (typeof k === 'string' && /^\d+$/.test(k)) reads += 1;
        return t[k];
      },
    }),
  };
  const key = Object.keys(shapes.areas)[0];
  const [west, south] = shapes.box;
  const away = [west - 50, south - 50];
  assert.equal(inArea(counted, key, away), false);
  reads = 0;
  assert.equal(inArea(counted, key, away), false);
  assert.equal(reads, 0);
});
