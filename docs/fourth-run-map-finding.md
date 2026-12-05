# Fourth run: should the map move to a library?

Finding for the map-library item. Written on 30 Nov 2026 from the code at `de36462f`. No source,
package or lock file was changed, nothing was installed or downloaded, and no library was run.
Time box: 45 minutes, kept. The held replay notes were not read or resolved.

## Recommendation

Keep the present client. Do not add a map library in this run. The map is drawn as SVG by
`web/js/views/realism-territory.js`, moved by the gesture module `web/js/map/gestures.js`, and the whole
selection, fog and keyboard behaviour sits on that SVG. A library would replace the surface those three
things rest on and gives back only pan and zoom, which the project already has.

If the lag and heat layers (the economy layer) turn out too slow on a real phone, the cheaper answer is the
canvas layer already measured in the third run (`docs/web-design/map-spike/RESULTS.md`), with the marks kept
in SVG, not a library. That is later work and needs Josh's word.

## What the present seams are (anchors)

| Concern | Where it lives |
|---|---|
| Drawing | `territoryDrawing` in `web/js/views/realism-territory.js`: one `svg` with a `viewBox`, a clip, area paths with `data-area`, and layers for marks, orders, courses, raisings, battles, weather, holds |
| Pan, pinch, wheel, keys | `gestures` in `web/js/map/gestures.js`: pointer handlers (`pointerdown` at about line 311, `pointermove` at 331), a wheel handler and a key handler (`+`, `-`, arrows) at the end of the file |
| Tap versus drag | `TAP_PX` (8) and `TAP_MS` (300) in `gestures.js`; a press that moves under `TAP_PX` is a tap, which calls `onTap` |
| Picking a piece up | `opts.grab(target)` reads `data-grab` from the pressed element; `carrying` in the territory view drops it on the lit area through `litAt` |
| Which area a point is in | `web/js/map/hit.js`: `inArea` (ring test on the map file's own coordinates) and `areaAt`, which turns the point back with `proj.invert` first |
| Projection | `web/js/map/projection.js`: `projection`, and `PROJECTIONS` with forward and inverse functions; `territoryProjection` in the territory view picks one |
| View window | `web/js/map/view.js`: `windowAt`, `clampCentre`, `centreFor`, `unitsPerPx` |
| Fog | There is no fog code in the map. The view draws only `map.areas`, `map.marks` and `map.targets` the server sent for the seat; the territory view filters `map.areas` to those present in `shapes.areas`. Fog is therefore a property of the response, not of the renderer |
| Accessibility | Each area, mark, stack, target and capital is an SVG element with `aria-label`, `aria-pressed` or `aria-expanded` and `tabindex` through `activate`; `nav.step` moves focus along the lit targets with arrow keys; `areaTable` and `markTable` give a text table of what is drawn; `territoryView` offers region and layer pickers as real buttons and selects |
| Reduced motion | `reducedMotion()` in the territory view, and `opts.reduced` passed to `gestures` |
| Layers | `opts.layer` is `economy` or `diplomatic` or the default; `economyPips` from `realism-economy.js` draws the economy layer's counters |

The map is already text-equivalent: every drawn count has a label and a table (the plan's rule that
everything counted is drawn with a text equivalent).

## Matrix

"Keep" is the present SVG client. "Library" means a general web-map or SVG-pan library of the usual kind
(a tile or vector map engine, or a d3-style projection and zoom toolkit). No specific package was run or
vetted here; the right-hand column says what would have to be shown.

| Requirement | Keep present client | Library | Evidence still owed for a library |
|---|---|---|---|
| Selection: tap an area, tap or carry a piece, fan a stack | Works today. Hit test is `areaAt` on the map file's rings, so a tap on a thin sea zone or an area lit by the server uses the server's own geometry. Tap versus drag is one tested constant | Needs its own hit test; most engines pick on rendered features, which would not know "lit by the server" or piece carrying. The `[data-grab]` lift and `litAt` drop would be rewritten | A prototype that carries a piece across a drag and drops it on a server-lit area |
| Projection | Own module with forward and inverse; the third run's spike measured Equal Earth, Natural Earth and Miller; the surface lane's Miller item changes it in place | Engines ship Web Mercator by default; the game's map is a 360-degree custom box centred at 54 degrees east with sea zones stored as corners. A custom projection is possible but is the work the project has already done | That the library takes this map file's box and the one-degree edge cutting without a new data build |
| Fog | Not a renderer concern; only seat-permitted areas and marks arrive | A library holds a full feature set and hides by style. That moves the question "was a hidden area ever sent to the browser" from the server's response to the client's styling, which is the wrong place under the plan's rule that everything shown comes from the permitted view | A fog twin showing no hidden feature reaches the library's source at all |
| Accessibility | Real focusable elements, labels, arrow-key target stepping, text tables | Canvas or WebGL engines draw no focusable element; the labels, key stepping and tables would all be rebuilt beside the map. SVG-based toolkits keep it | A keyboard-only run of the whole selection path on the library |
| Reduced motion and the motion sheet | `gestures` obeys `opts.reduced`; motion goes through `web/js/motion.js` and a test pins every timer to a sheet row | A library animates on its own timers, outside the motion sheet and its test | That the library's easing can be turned off and routed through the motion module |
| Lag and heat layers | Marks stay SVG. Third run measured the drawing cost: both SVG methods ran about 11 to 12 frames a second at 1440 by 900 in the container and the canvas method about 40 unslowed. That points at the land and border paths, not the marks | A library's vector layers would draw land faster but bring the layer data model with them | A real mid-range phone measurement (see below) |
| Bundle and build | None: `web/package.json` says no build step; static ES modules only | Needs either a build step or a vendored file, and a new package under the plan's vetting rule | Package vetting and a size measure |
| Offline and service worker | `web/sw.js` caches the modules | A tile engine wants network tiles or large vendored data | Offline run |
| Cost to adopt | None | Rewrites `gestures.js`, `hit.js`, `projection.js`, the view's drawing and the tests that pin them, in a run that has no item for it | Written plan and Josh's approval |

## Review counterexamples (one per rule of the item)

1. Rule: inspect the present seams before proposing replacement. Counterexample sought: a requirement the
   present seams cannot meet. Searched `gestures.js`, `hit.js`, `projection.js` and the territory view for a
   missing pinch, wheel, key, tap or carry path; all five exist. The only gap found is performance of the
   full-map drawing, already measured in the third run's spike. No counterexample against keeping.
2. Rule: compare keep-current and library against selection, projection, fog and accessibility. Counterexample
   sought: one of the four where a library clearly wins. Projection is the nearest, but the projection work
   is already built and tested here. None found without a library prototype, which this item may not make.
3. Rule: end with a recommendation and the unresolved evidence, with no dependency added. This file adds none;
   `git diff --stat` for the item shows only this file.

## Unresolved evidence

- No frame time on a real phone. The third run's figures came from a slowed desktop Chromium in a container
  with no GPU, and its own notes say the slowdown does not reach the raster threads.
- No measurement of the lag and heat layers themselves. The economy layer's counters came after the spike.
  What would decide it is a drawing of the economy layer on the built 1941 map at 390 by 844, on a phone.
- No library was prototyped, installed or vetted, so the right-hand column above is argument from how such
  libraries usually work, not a measurement.
- Held replay feedback may change this. It cannot authorize work in this item and was not consulted.

## What Josh would need to decide later

Only if the phone measurement shows the SVG drawing too slow: whether to take the canvas layer for land and
borders (no new package) before any library is considered.
