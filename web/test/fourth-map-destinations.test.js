// Map destinations without an extra client veto (RCM). A picked piece lights every area the
// server offers it in `mark.piece.moves`; a non-shortcut area files its public area key, a place
// the form offers there files that place (the shortcut), and an area the server does not offer
// lights nothing and drafts nothing.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
const { theatreBoard, forgetShapes } = await import('../js/views/realism-theatre.js');
const { forgetMarks } = await import('../js/views/realism-territory.js');
const { piecePanel } = await import('../js/views/realism-board.js');
const rules = await import('../js/realism-rules.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const SHAPES = JSON.parse(readFileSync(new URL('./fixtures/toy.map.json', import.meta.url)));
const TMAP = fixture.territory_map;
const LEVY = 'The Norra Levy';

/** The toy world's form as a 1941 fleet form offers it: places as destinations, with the area each lies in for each force. */
function placeForm({ choices, areas } = {}) {
  return {
    name: 'move_piece',
    label: 'Move a piece',
    summary: 'Send a piece to a place.',
    pipeline: 'field_order',
    params: [
      { name: 'force', label: 'Which piece', kind: 'enum', lo: null, hi: null, places: [], areas: {}, choices: [
        { value: 'norra_levy', label: 'The Norra Levy' }, { value: 'norra_kites', label: 'The Norra Kites' }] },
      { name: 'to', label: 'To', kind: 'enum', lo: null, hi: null, places: [], choices: choices ?? [
        { value: 'gulf_roads', label: 'The Gulf Roads' }, { value: 'sudby', label: 'Sudby' },
        { value: 'sudby_quay', label: 'Sudby Quay' }, { value: 'norrhavn', label: 'Norrhavn' }],
      areas: areas ?? {
        norra_levy: { gulf_roads: 'the_gulf', sudby: 'sudland_coast', sudby_quay: 'sudland_coast', norrhavn: 'norra_plain' },
        norra_kites: { gulf_roads: 'the_gulf', sudby: 'sudland_coast', sudby_quay: 'sudland_coast', norrhavn: 'norra_plain' },
      } },
    ],
  };
}

function seat(lever = placeForm()) {
  return {
    ...fixture,
    map: structuredClone(TMAP),
    desk: { ...fixture.desk, levers: [lever] },
    court: { load_limit: 2, ring: [], chambers: [], paths: [] },
    clock: { ...fixture.clock, world_date: '1900-04-02' },
    orders: { orders: [] },
  };
}

async function room(rv) {
  const ui = { piece: null, theatre: { mode: 'map', scope: 'reports' } };
  const acts = [];
  const was = globalThis.fetch;
  globalThis.fetch = async (url) => ({ ok: true, status: 200, json: async () => (url === '/api/realism/map' ? { reply: '', refused: false, file: TMAP.file, map: SHAPES } : {}) });
  const r = {
    ui,
    acts,
    view: null,
    draw() {
      r.view?.remove();
      r.view = theatreBoard(rv, ui, {
        pick: (p) => { if (p.theatre) ui.theatre = p.theatre; if (p.piece !== undefined) ui.piece = p.piece; r.draw(); },
        act: (message, action, body, then) => { acts.push({ message, action, body, then }); },
      });
      document.body.append(r.view);
      return r.view;
    },
  };
  try {
    forgetShapes();
    forgetMarks();
    r.draw();
    await new Promise((ok) => setTimeout(ok, 0));
    await new Promise((ok) => setTimeout(ok, 0));
  } finally { globalThis.fetch = was; }
  r.draw();
  return r;
}
const pickLevy = (r) => { r.ui.piece = { kind: 'force', name: LEVY }; return r.draw(); };
const lit = (view) => view.querySelectorAll('g.rl-map-target').map((g) => g.getAttribute('data-area')).sort();
const litArea = (view, key) => view.querySelectorAll('g.rl-map-target').find((g) => g.getAttribute('data-area') === key);
const chip = (view) => view.querySelector('.rl-pup-chip');
const sendIt = (view) => chip(view).querySelectorAll('button').find((b) => words(b) === 'Send it');
/** The panel's "What" line. */
const what = (panel) => words(panel.querySelectorAll('dd')[0]);
const filed = (r) => r.acts.filter((a) => a.action === 'lever').map((a) => a.body);


const narrow = (choices, areas = {}) => placeForm({ choices, areas });

test('a non-shortcut area the piece\'s moves offer is lit although the form lists no place there, and files its area key', async () => {
  const r = await room(seat(narrow([{ value: 'sudby', label: 'Sudby' }], { norra_levy: { sudby: 'sudland_coast' } })));
  pickLevy(r);
  assert.deepEqual(lit(r.view), ['isle', 'sudland_coast']);
  litArea(r.view, 'isle').click();
  assert.doesNotMatch(words(chip(r.view)), /Filed as/);
  sendIt(r.view).click();
  assert.deepEqual(filed(r), [{ lever: 'move_piece', params: { force: 'norra_levy', to: 'isle' } }]);
});

test('an area the server does not offer is not lit and picking it drafts and files nothing', async () => {
  const r = await room(seat());
  pickLevy(r);
  assert.equal(litArea(r.view, 'the_gulf'), undefined);
  r.view.querySelector('path.rl-area[data-area="the_gulf"]')?.click();
  assert.equal(chip(r.view), null);
  assert.equal(filed(r).length, 0);
});

test('a shortcut area still files the exact place key the form offers there', async () => {
  const r = await room(seat());
  pickLevy(r);
  litArea(r.view, 'sudland_coast').click();
  assert.match(words(chip(r.view)), /Filed as Sudby, the first of 2 places/);
  sendIt(r.view).click();
  assert.deepEqual(filed(r), [{ lever: 'move_piece', params: { force: 'norra_levy', to: 'sudby' } }]);
});
