// Which area a point lies in.

const boxesOf = new WeakMap();

/**
 * The box around area `key` of map file `shapes` (`{ west, south, east, north }` in the file's
 * units), worked out once per file and area; null for an area the file does not have.
 */
export function areaBox(shapes, key) {
  const area = shapes?.areas?.[key];
  if (!area) return null;
  if (!boxesOf.has(shapes)) boxesOf.set(shapes, new Map());
  const boxes = boxesOf.get(shapes);
  if (!boxes.has(key)) {
    const box = { west: Infinity, south: Infinity, east: -Infinity, north: -Infinity };
    for (const ring of area.rings) {
      for (const i of ring) {
        const [x, y] = shapes.vertices[i];
        box.west = Math.min(box.west, x);
        box.south = Math.min(box.south, y);
        box.east = Math.max(box.east, x);
        box.north = Math.max(box.north, y);
      }
    }
    boxes.set(key, Object.freeze(box));
  }
  return boxes.get(key);
}

/**
 * Whether point `xy` (map file units) lies in area `key` of `shapes`: inside an odd number of its rings.
 * A point outside the area's box (kept per map file) is outside without a ring test.
 */
export function inArea(shapes, key, [x, y]) {
  const box = areaBox(shapes, key);
  if (box && (x < box.west || x > box.east || y < box.south || y > box.north)) return false;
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

/**
 * The first of areas `keys` under point `xy` of the drawing made with projection `proj`, or null.
 * The point is turned back into map coordinates first: the area test runs on the map file's own.
 */
export function areaAt(shapes, proj, xy, keys) {
  const at = proj.invert(xy);
  return keys.find((key) => inArea(shapes, key, at)) ?? null;
}

