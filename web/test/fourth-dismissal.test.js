// Dismissible notices and overlays (DMS), one test or more per rule, on the room and the frame
// built here: 1. a success notice on the status line can be dismissed and goes after five
// seconds; an error stays until it is dismissed; 2. a click outside a dismissible panel (the
// Game menu, the report form, the dossiers) closes it, sending nothing and keeping what was
// typed; a press that starts inside, a click on the panel's own edge and a panel that is not
// dismissible stay open; of two panels one over the other, the outside click closes the top one;
// 3. a panel that closes gives the keyboard back to the control that opened it, or to that
// control as the room redrew it, never to a control no longer in the page; the five seconds of
// a notice the room no longer shows are cancelled. Mutants: the success notice kept for ever; the
// draft dropped on close; focus put back on a control no longer in the page; a panel closed by
// a click outside it that is not dismissible; the error closed by Escape.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mock, test } from 'node:test';

import { buttons, installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
const { api } = await import('../js/api.js');
const { NOTICE_MS, realismRoom } = await import('../js/views/realism-room.js');
const { setRoomLayout } = await import('../js/views/realism-sheets.js');
const { dismissible, openPanel, reportDialog } = await import('../js/views/frame.js');
const { h } = await import('../js/dom.js');
const motion = await import('../js/motion.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

/** Lets the room's awaited calls and microtasks run; no timer, so the fake clock holds. */
const settle = async () => { for (let i = 0; i < 20; i += 1) await new Promise((r) => setImmediate(r)); };

function seat() {
  const rv = structuredClone(fixture);
  rv.map = structuredClone(fixture.territory_map);
  rv.documents = structuredClone(fixture.listing);
  rv.wake_tick = 1;
  rv.style = 'free';
  rv.battles = [];
  rv.wake = { ...rv.wake, deadline: '2999-01-01T00:00:00+00:00', you_committed: false, humans: 3, committed: 1 };
  return rv;
}

/** The whole map-first room as the page draws it; `calls` records every call it sends. */
function room({ layout = 'map', catchup = async () => ({}) } = {}) {
  const doc = installDom();
  setRoomLayout(layout);
  const calls = [];
  api.realism = async (action, body) => { calls.push(['realism', action, body]); return {}; };
  api.catchup = catchup;
  api.game = async (action) => { calls.push(['game', action]); return { reply: action === 'pause' ? 'The game is paused.' : '', leaders: [], notices: [] }; };
  const game = { id: `dms-${Math.random()}`, name: 'Autumn 1941', ruleset: 'realism', phase: 'play', host: true, view: { realism: seat(), seat: { name: 'Franklin D. Roosevelt' } } };
  const ctx = { me: { account: { handle: 'josh' }, game }, refresh: async () => doc.body.replaceChildren(realismRoom(ctx)), go: () => {}, signOut: () => {} };
  const root = realismRoom(ctx);
  Object.getPrototypeOf(root).scrollIntoView ??= function scrollIntoView() {};
  doc.body.append(root);
  return { doc, calls, ctx, now: () => doc.body.firstElementChild };
}

/** A press and its click at (x, y) that land on `el` itself: on a modal dialog, its backdrop. */
function clickOn(el, { x = 2, y = 2, downOn = el } = {}) {
  const ev = (type, target) => ({ type, target, clientX: x, clientY: y, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {} });
  el.dispatchEvent(ev('pointerdown', downOn));
  el.dispatchEvent(ev('click', el));
}

const statusOf = (root) => root.querySelector('.rl-status');
const menuOf = (root) => root.querySelector('dialog.rl-menu');

/** Opens the Game menu from its button, as a click with the keyboard on it does. */
function openMenu(root) {
  const btn = root.querySelector('.rl-menu-btn');
  btn.focus();
  btn.click();
  return menuOf(root);
}

/** Pauses the game from the menu: the reply is a success notice on the redrawn room's status line. */
async function pauseFromMenu(r) {
  buttons(openMenu(r.now()), 'Pause')[0].click();
  await settle();
  return statusOf(r.now());
}

// --- rule 1: a success notice goes after five seconds or when dismissed; an error stays ----

test('a success notice is on the status line with a Dismiss control, and goes after five seconds', async () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const r = room();
    await settle();
    const status = await pauseFromMenu(r);
    assert.match(words(status), /The game is paused\./);
    assert.ok(status.classList.contains('said'));
    assert.equal(buttons(status, 'Dismiss').length, 1, 'the notice can be dismissed');
    assert.equal(NOTICE_MS, 5000, 'five seconds');
    assert.equal(NOTICE_MS, motion.motionMs('notice-out'), 'the time is the motion sheet\'s');
    mock.timers.tick(NOTICE_MS - 1);
    assert.match(words(statusOf(r.now())), /The game is paused\./, 'still there just before five seconds');
    mock.timers.tick(1);
    assert.equal(words(statusOf(r.now())), '', 'gone at five seconds');
    assert.ok(!statusOf(r.now()).classList.contains('said'));
  } finally {
    mock.timers.reset();
  }
});

test('Dismiss takes the notice away at once and gives the keyboard to the Game button', async () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const r = room();
    await settle();
    const status = await pauseFromMenu(r);
    const x = buttons(status, 'Dismiss')[0];
    assert.ok(x, 'a Dismiss control');
    x.focus();
    x.click();
    assert.equal(words(statusOf(r.now())), '');
    assert.ok(document.activeElement.isConnected, 'the keyboard is still in the page');
    assert.equal(document.activeElement, r.now().querySelector('.rl-menu-btn'), 'an empty status line is not drawn, so it cannot hold the keyboard');
  } finally {
    mock.timers.reset();
  }
});

test('an error stays on the status line past five seconds and goes only when dismissed', async () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const down = async () => { throw Object.assign(new Error('The server did not answer.'), { status: 500 }); };
    const r = room({ catchup: down });
    await settle();
    const status = statusOf(r.now());
    assert.ok(status.classList.contains('error'));
    assert.match(words(status), /The server did not answer\./);
    mock.timers.tick(NOTICE_MS * 12);
    assert.match(words(statusOf(r.now())), /The server did not answer\./, 'an error does not time out');
    const esc = { type: 'keydown', key: 'Escape', target: r.now(), defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
    r.now().dispatchEvent(esc);
    clickOn(r.now());
    assert.match(words(statusOf(r.now())), /The server did not answer\./, 'Escape and a click elsewhere leave it');
    const x = buttons(statusOf(r.now()), 'Dismiss')[0];
    assert.ok(x, 'an error has a Dismiss control');
    x.click();
    assert.equal(words(statusOf(r.now())), '');
  } finally {
    mock.timers.reset();
  }
});

// --- rule 2: a click outside closes a dismissible panel only, sending nothing, keeping drafts

test('a click outside the Game menu closes it and sends nothing', async () => {
  const r = room();
  await settle();
  const menu = openMenu(r.now());
  assert.ok(menu.open);
  const hours = menu.querySelector('input[id="rl-wake-hours"]');
  hours.value = '12';
  const before = r.calls.length;
  clickOn(menu);
  assert.equal(menu.open, false, 'closed');
  assert.deepEqual(r.calls.slice(before).filter(([, a]) => a === 'wake-hours'), [], 'the hours were not sent');
  assert.equal(hours.value, '12', 'what was typed stays');
});

test('a click inside the panel, on its own edge, or a press that starts inside it does not close it', async () => {
  installDom();
  const field = h('input', { type: 'text' });
  const d = dismissible(h('dialog', { class: 'sheet' }, h('p', {}, 'Words'), field));
  d.getBoundingClientRect = () => ({ left: 100, top: 100, right: 500, bottom: 400, width: 400, height: 300 });
  document.body.append(d);
  d.showModal();
  d.dispatchEvent({ type: 'click', target: field, clientX: 150, clientY: 150 });
  assert.ok(d.open, 'a click on a field');
  clickOn(d, { x: 102, y: 102 });
  assert.ok(d.open, 'a click on the panel\'s own padding');
  clickOn(d, { x: 10, y: 10, downOn: field });
  assert.ok(d.open, 'a press on the field let go outside');
  clickOn(d, { x: 10, y: 10 });
  assert.equal(d.open, false, 'a click outside');
});

test('the What happened sheet, which holds the wake, stays open on a click outside it', async () => {
  const r = room();
  await settle();
  const hap = r.now().querySelector('dialog.rl-hap');
  assert.ok(hap?.open, 'the sheet a new wake opens with is up');
  assert.equal(hap.getAttribute('data-dismiss'), null, 'not marked dismissible');
  clickOn(hap);
  assert.ok(hap.open, 'a click outside leaves it');
});

test('a panel that is not dismissible stays open on a click outside it', () => {
  installDom();
  const held = h('dialog', { class: 'sheet' }, h('p', {}, 'Playing the wake'));
  document.body.append(held);
  held.showModal();
  clickOn(held);
  assert.ok(held.open);
});

test('the report form closed by a click outside sends nothing and keeps the draft, over a redraw too', async () => {
  installDom();
  const sent = [];
  api.realism = async (action, body) => { sent.push([action, body]); return { reply: 'Filed.' }; };
  const d = reportDialog();
  document.body.append(d);
  openPanel(d);
  const notes = d.querySelector('textarea[id="bug-notes"]');
  notes.value = 'The map froze.';
  notes.dispatchEvent({ type: 'input', target: notes });
  clickOn(d);
  assert.equal(d.open, false, 'closed');
  assert.deepEqual(sent, [], 'nothing filed');
  assert.equal(notes.value, 'The map froze.', 'the draft stays in the form');
  const again = reportDialog();
  assert.equal(again.querySelector('textarea[id="bug-notes"]').value, 'The map froze.', 'and in the form the next draw makes');
  again.querySelector('form').dispatchEvent({ type: 'submit', target: again, preventDefault() {} });
  await settle();
  assert.equal(sent.length, 1, 'the explicit File it sends');
  assert.equal(reportDialog().querySelector('textarea[id="bug-notes"]').value, '', 'a filed report leaves no draft');
});

// --- rule 3: focus goes back to a control in the page; a stale notice timer is cancelled ----

test('of two panels one over the other, a click outside closes the top one and the keyboard goes back into the one under it', () => {
  installDom();
  const opener = h('button', { type: 'button' }, 'Open the dossier');
  const under = dismissible(h('dialog', { class: 'sheet' }, opener));
  const top = dismissible(h('dialog', { class: 'sheet' }, h('p', {}, 'The dossier')));
  document.body.append(under, top);
  openPanel(under);
  opener.focus();
  openPanel(top);
  clickOn(top);
  assert.equal(top.open, false);
  assert.ok(under.open, 'the panel under it stays');
  assert.equal(document.activeElement, opener);
});

test('a panel closed after the room redrew puts the keyboard on its control as redrawn, never on one gone from the page', async () => {
  const r = room();
  await settle();
  const old = r.now().querySelector('.rl-menu-btn');
  await pauseFromMenu(r); // the menu closes and the room is drawn again
  assert.ok(!old.isConnected, 'the old Game button left the page');
  assert.ok(document.activeElement.isConnected, 'the keyboard is on a control in the page');
  assert.equal(document.activeElement, r.now().querySelector('.rl-menu-btn'), 'the Game button as redrawn');
});

test('a panel closed by its own control gives the keyboard back to the control that opened it', async () => {
  const r = room();
  await settle();
  const menu = openMenu(r.now());
  const close = buttons(menu, 'Close')[0];
  close.focus();
  close.click();
  assert.equal(document.activeElement, r.now().querySelector('.rl-menu-btn'));
});

test('a notice the room drew before a redraw keeps its own five seconds: the old room\'s timer is cancelled', async () => {
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    const r = room();
    await settle();
    await pauseFromMenu(r);
    mock.timers.tick(4000);
    await pauseFromMenu(r); // the same words again, in a room drawn anew
    mock.timers.tick(1500);
    assert.match(words(statusOf(r.now())), /The game is paused\./, 'the first room\'s five seconds do not end the second notice');
    mock.timers.tick(3500);
    assert.equal(words(statusOf(r.now())), '', 'the second notice goes at its own five seconds');
  } finally {
    mock.timers.reset();
  }
});

test('the room\'s dismissible panels are marked, and the notice\'s control takes the theme\'s colours', async () => {
  const r = room();
  await settle();
  const marked = (d) => d?.getAttribute('data-dismiss') === 'outside';
  assert.ok(marked(menuOf(r.now())), 'the Game menu');
  assert.ok(marked(r.now().querySelector('dialog.rl-dos')), 'a dossier');
  const css = read('css/fourth-room.css');
  const rule = css.slice(css.indexOf('.rl-status .rl-dismiss {'), css.indexOf('}', css.indexOf('.rl-status .rl-dismiss {')));
  assert.ok(rule.length > 0, 'the Dismiss control is styled');
  assert.doesNotMatch(rule, /#[0-9a-f]{3,8}\b|rgb\(/i, 'colours from the tokens only');
  assert.doesNotMatch(css, /z-index/, 'no new layer');
});
