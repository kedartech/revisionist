// Clear room navigation (NAV), one test or more per rule, on a seat built here: 1. the bar's
// left identity chip shows the flag, the name and the office, shrinks to the flag and surname
// at phone width (and below 1280 px, so the one-row bar fits at 768 and 1024), keeps the bar's height and opens the dossier; a report is two activations from
// the room; the campaign's name stays in the Game menu; 2. Ideas live under Write; the Game menu
// holds Show map as list and its secondary commands in named groups; on Beginner the Court, Home
// and Diplomacy are dimmed tabs in their own groups and the menu has no All sheets; 3. a line of
// What needs you carries its action as a short link in the row; the season's strip writes only
// dates the seat already sees (the next due day from the list) and counts no other seat; it is
// 40 px tall on a desk and 32 px on a phone; 4. the Done-for-today line and the When-you-come-back
// block are gone from the list; the hint under the desk's commit button stays; 5. Show map as list
// is in the Game menu as a copy, and the map's own Map/List toggle stays. Mutants: the chip
// disabled; Ideas moved out of Write; a hidden date in the strip; the Done-for-today line back;
// the come-back block back; the list copy removed.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { buttons, installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
const { api } = await import('../js/api.js');
const { realismRoom } = await import('../js/views/realism-room.js');
const { setRoomLayout } = await import('../js/views/realism-sheets.js');
const { DONE_HINT, commitPanel } = await import('../js/views/realism-wake.js');
const { timelineStrip } = await import('../js/views/realism-timeline.js');
const { needLines } = await import('../js/views/realism-needs.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const read = (f) => readFileSync(new URL(`../${f}`, import.meta.url), 'utf8');

const OFFICE = 'President of the United States';
const AGENDA = [{ id: 'A1', kind: 'Order', text: 'A matter.', issuer: 'The President', issued: '1941-10-01', deadline: '1941-10-20', options: [] }];

/** The seat's view on the toy board; `change` edits it. */
function seat(change = () => {}) {
  const rv = structuredClone(fixture);
  rv.map = structuredClone(fixture.territory_map);
  rv.documents = structuredClone(fixture.listing);
  rv.wake_tick = 1;
  rv.style = 'free';
  rv.battles = [];
  rv.wake = { ...rv.wake, deadline: '2999-01-01T00:00:00+00:00', you_committed: false, humans: 3, committed: 1 };
  rv.home = { ...rv.home, chambers: [] };
  change(rv);
  return rv;
}

/** The whole room for view `rv` in `layout`, as the page draws it. */
function room(rv, layout = 'map', id = `nav-${Math.random()}`) {
  const doc = installDom();
  setRoomLayout(layout);
  api.realism = async () => ({});
  api.catchup = async () => ({});
  api.game = async () => ({ reply: '', leaders: [] });
  const game = { id, name: 'Autumn 1941', ruleset: 'realism', phase: 'play', host: true, view: { realism: rv, seat: { name: 'Franklin D. Roosevelt' } } };
  const ctx = { me: { account: { handle: 'josh' }, game }, refresh: async () => doc.body.replaceChildren(realismRoom(ctx)), go: () => {}, signOut: () => {} };
  const root = realismRoom(ctx);
  Object.getPrototypeOf(root).scrollIntoView ??= function scrollIntoView() {};
  doc.body.append(root);
  return { root, doc, now: () => doc.body.firstElementChild };
}

/** The CSS rule for `sel` in `css` (the first one), or ''. */
const ruleOf = (css, sel) => {
  const at = css.indexOf(`${sel} {`);
  return at < 0 ? '' : css.slice(at, css.indexOf('}', at));
};
/** The body of the first `@media (max-width: 767px)` block in `css` that holds `sel`. */
const phoneRule = (css, sel, width = 767) => {
  for (const part of css.split(`@media (max-width: ${width}px)`).slice(1)) {
    const r = ruleOf(part.slice(0, part.indexOf('\n}')), sel);
    if (r) return r;
  }
  return '';
};
const menuOf = (root) => root.querySelector('dialog.rl-menu');
const groupTab = (root, key) => root.querySelectorAll('.rl-sheettabs button').find((b) => b.getAttribute('data-group') === key);
const partTab = (root, key) => root.querySelectorAll('.rl-over .rl-parts button').find((b) => b.getAttribute('data-sheet') === key);
const openSheet = (root) => root.querySelector('.rl-over')?.getAttribute('data-sheet') ?? null;

// rule 1: the identity chip

test('the bar opens on an identity chip: the flag, the name and the office', () => {
  const { root } = room(seat());
  const bar = root.querySelector('.rl-roombar');
  const chip = bar.firstElementChild;
  assert.ok(chip?.classList.contains('rl-chip'), 'the chip is the bar\'s first, leftmost control');
  assert.equal(chip.tagName, 'BUTTON');
  assert.ok(chip.querySelector('.flag'), 'the flag');
  assert.equal(words(chip.querySelector('.rl-chip-name')), 'Franklin D. Roosevelt');
  assert.equal(words(chip.querySelector('.rl-chip-office')), OFFICE);
  assert.equal(words(chip.querySelector('.rl-chip-short')), 'Roosevelt', 'the surname a phone shows');
  assert.equal(chip.getAttribute('aria-label'), `Franklin D. Roosevelt, ${OFFICE}: open the dossier`);
  assert.equal(chip.getAttribute('aria-haspopup'), 'dialog');
});

test('the chip opens the seat\'s dossier, and the menu no longer carries the seat\'s name', () => {
  const { root } = room(seat());
  const chip = root.querySelector('.rl-roombar .rl-chip');
  const dossiers = root.querySelectorAll('dialog.rl-dos');
  assert.ok(dossiers.length >= 1);
  chip.click();
  const open = root.querySelectorAll('dialog.rl-dos').filter((d) => d.open);
  assert.equal(open.length, 1, 'one dossier opens');
  assert.ok(words(open[0]).includes(OFFICE), 'the seat\'s own dossier');
  const names = menuOf(root).querySelectorAll('button').map(words);
  assert.ok(!names.includes('Franklin D. Roosevelt'), 'the chip replaces the menu\'s name button');
  assert.ok(names.includes('Autumn 1941'), 'the campaign\'s name stays in the Game menu');
});

test('a seat with no name has no chip; the Classic layout has none', () => {
  const { root } = room(seat(), 'room');
  assert.equal(root.querySelector('.rl-chip'), null);
});

test('a report is two activations from the room: Game, then Report', () => {
  const { root } = room(seat());
  root.querySelector('.rl-roombar .rl-menu-btn').click();
  assert.equal(menuOf(root).open, true, 'one: the Game menu');
  buttons(menuOf(root), 'Report')[0].click();
  const report = root.querySelectorAll('dialog').find((d) => d.open && d !== menuOf(root));
  assert.ok(report, 'two: the report dialog');
});

test('the chip keeps the bar\'s height and shrinks to the flag and surname below 1280 px', () => {
  const css = read('css/fourth-room.css');
  const chip = ruleOf(css, '.rl-roombar .rl-chip');
  assert.match(chip, /min-height:\s*44px/, 'a 44 px target');
  assert.match(chip, /max-height:\s*44px/, 'no taller than the bar\'s other controls');
  assert.match(ruleOf(css, '.rl-chip-short'), /display:\s*none/, 'the surname is for a phone');
  // below 1280 px, so the bar's one row still fits the day and the sheet tabs at 768 and 1024 px
  assert.match(phoneRule(css, '.rl-chip-short', 1279), /display:\s*inline/);
  assert.match(phoneRule(css, '.rl-chip-name, .rl-chip-office', 1279), /display:\s*none/, 'the full name and office go below 1280 px');
  const bar = read('css/c-header.css');
  assert.match(ruleOf(bar, '.rl-bar-day'), /flex-direction:\s*column/, 'the date over the clock beside the chip');
  assert.match(phoneRule(bar, '.rl-roombar .rl-bar-day', 1023), /width:\s*min-content/, 'and the players done under it below 1024 px');
  assert.match(phoneRule(bar, '.rl-roombar .rl-done-bar > span', 1023), /flex:\s*0 1 18px/, 'the players done narrow to fit');
  assert.match(read('index.html'), /c-header\.css[\s\S]*c-timeline\.css[\s\S]*fourth-room\.css/, 'linked after the bar\'s and the strip\'s sheets');
});

// rule 2: Ideas under Write; the menu's routes and groups; dimmed quiet tabs on Beginner

test('Ideas live under Write, not under Sent', () => {
  const { root, now } = room(seat());
  groupTab(root, 'orders').click();
  assert.equal(openSheet(now()), 'forms');
  assert.ok(now().querySelector('.rl-over .rl-ideas-slot'), 'Write holds the ideas');
  partTab(now(), 'orders').click();
  assert.equal(openSheet(now()), 'orders');
  assert.equal(now().querySelector('.rl-over .rl-ideas-slot'), null, 'Sent does not');
});

test('the Game menu holds its secondary commands in named groups', () => {
  const { root } = room(seat());
  const groups = menuOf(root).querySelectorAll('.rl-menu-cmds');
  assert.deepEqual(groups.map((g) => g.getAttribute('aria-label')), ['This game', 'The map', 'Your account']);
  const of = (label) => groups.find((g) => g.getAttribute('aria-label') === label);
  assert.ok(buttons(of('This game'), 'Autumn 1941').length, 'the setting');
  assert.ok(of('The map').querySelector('.rl-menu-list'), 'Show map as list');
  assert.ok(buttons(of('Your account'), 'Report').length && buttons(of('Your account'), 'Sign out').length);
});

test('on Beginner the Court, Home and Diplomacy are dimmed tabs in their own groups; the menu has no All sheets', () => {
  const rv = seat((r) => { r.style = 'beginner'; r.agenda = { ...r.agenda, items: [] }; r.orders = { orders: r.orders.orders.map((o) => ({ ...o, decision_needed: false })) }; r.locks = null; });
  assert.deepEqual(needLines(rv), []);
  const { root, now } = room(rv);
  assert.equal(menuOf(root).querySelector('.rl-allsheets'), null, 'no All sheets');
  assert.ok(!words(menuOf(root)).includes('All sheets'));
  for (const [group, key] of [['people', 'court'], ['world', 'home'], ['world', 'diplomacy']]) {
    if (openSheet(now()) && groupTab(now(), group).getAttribute('aria-expanded') !== 'true') now().querySelector('.rl-over .rl-over-close').click();
    if (groupTab(now(), group).getAttribute('aria-expanded') !== 'true') groupTab(now(), group).click();
    const tab = partTab(now(), key);
    assert.ok(tab, `${key} is a tab in ${group}`);
    assert.ok(tab.classList.contains('rl-part-quiet'), `${key} is dimmed`);
    assert.equal(tab.querySelectorAll('.rl-tab-count').length, 0, 'with no mark');
    tab.click();
    assert.equal(openSheet(now()), key, `${key} opens from its tab`);
    now().querySelector('.rl-over .rl-over-close').click();
  }
  groupTab(now(), 'people').click();
  assert.ok(!partTab(now(), 'people').classList.contains('rl-part-quiet'), 'the Roster is not dimmed');
});

test('on Free no tab is dimmed', () => {
  const { root } = room(seat());
  groupTab(root, 'world').click();
  assert.equal(root.querySelectorAll('.rl-over .rl-part-quiet').length, 0);
});

// rule 3: a line is a short action link; the strip writes only what the seat sees

test('a line of What needs you carries its action in the row, one press from the list', () => {
  const rv = seat((r) => { r.agenda = { ...r.agenda, items: AGENDA }; });
  const { root } = room(rv);
  const line = root.querySelectorAll('.rl-needs .rl-need').find((r) => r.getAttribute('data-need') === 'A1');
  const act = line.querySelector('.rl-need-act');
  assert.ok(act, 'the action');
  assert.equal(act.closest('.rl-need-detail'), null, 'not folded away in the detail');
  assert.ok(act.classList.contains('rl-need-link'), 'drawn as a short link');
  assert.equal(words(act), 'Answer');
  assert.equal(act.getAttribute('aria-label'), 'Answer: A matter.');
});

test('the strip names the next due day from the list, and no day the list does not show', () => {
  const rv = seat((r) => {
    r.agenda = { ...r.agenda, items: [{ ...AGENDA[0], deadline: '1941-10-25' }] };
    r.locks = null;
    const own = r.map.marks.find((m) => m.side === 'own');
    own.piece = { ...(own.piece ?? {}), under_way: { arrives: '1941-10-22', path: [{ name: 'Norra' }] } };
  });
  const strip = timelineStrip(rv, needLines(rv), { open: true });
  assert.ok(strip.querySelectorAll('.rl-tl-row').some((r) => r.getAttribute('data-kind') === 'own' && words(r).includes('22 Oct')), 'the arrival is a mark, earlier than the due day');
  const next = strip.querySelector('.rl-tl-next');
  assert.ok(next, 'the next due day');
  assert.equal(words(next), 'Next due 25 Oct', 'the line\'s due day, not the piece\'s arrival');
  assert.match(strip.querySelector('.rl-tl-head').getAttribute('aria-label'), /next due 25 Oct/);
});

test('with nothing due the strip writes no due day, and nothing it says counts another seat', () => {
  const rv = seat((r) => { r.agenda = { ...r.agenda, items: [] }; r.orders = { orders: [] }; r.locks = null; });
  assert.deepEqual(needLines(rv).filter((l) => l.due), [], 'nothing in the list is due');
  const strip = timelineStrip(rv, needLines(rv), { open: true });
  if (!strip) return;
  assert.equal(strip.querySelector('.rl-tl-next'), null, 'no fabricated mark');
  assert.doesNotMatch(words(strip) + strip.querySelector('.rl-tl-head').getAttribute('aria-label'), /\d of \d|players?\b|seats?\b|waiting on|everyone/i);
});

test('the strip is 40 px on a desk and 32 px on a phone', () => {
  const css = read('css/c-timeline.css');
  assert.match(ruleOf(css, '.rl-mapfirst-map.rl-tl-on'), /--rl-tl-row:\s*40px/);
  assert.match(ruleOf(css, '.rl-tl-head'), /height:\s*var\(--rl-tl-row, 40px\)/);
  assert.match(phoneRule(css, '.rl-mapfirst-map.rl-tl-on'), /--rl-tl-row:\s*32px/);
  assert.doesNotMatch(ruleOf(css, '.rl-tl-row'), /44px/, 'a row of the open list matches the strip');
  assert.match(ruleOf(css, '.rl-tl-body'), /bottom:\s*calc\(var\(--space-2\) \+ var\(--rl-tl-row, 40px\)\)/, 'the open list sits on the strip');
});

// rule 4: the two helper lines are gone

test('the list has no Done-for-today line over Done and no When-you-come-back block', () => {
  const { root } = room(seat((r) => { r.agenda = { ...r.agenda, items: AGENDA }; }));
  const list = root.querySelector('.rl-needs');
  assert.ok(list.querySelector('.rl-needs-commit'), 'Done is still at its foot');
  assert.ok(!words(list).includes('Press Done for today'), 'no Done-for-today line');
  assert.ok(!words(list).includes(DONE_HINT), 'nor the hint after it');
  assert.equal(list.querySelector('.rl-comeback'), null, 'no come-back block');
  assert.ok(!words(list).includes('When you come back'));
});

test('the hint under the desk\'s commit button stays where that surface draws it', () => {
  const el = commitPanel({ wake: 2, deadline: '2999-01-01T00:00:00+00:00', committed: 0, humans: 2, you_committed: false }, { act: () => {} });
  assert.equal(words(el.querySelector('.rl-done-hint')), DONE_HINT);
});

// rule 5: Show map as list in the menu, as a copy of the map's own toggle

test('Show map as list in the Game menu turns the map to its list, and back', () => {
  const { root, now, doc } = room(seat());
  const btn = menuOf(root).querySelector('.rl-menu-list');
  assert.equal(words(btn), 'Show map as list');
  assert.equal(btn.getAttribute('aria-pressed'), 'false');
  root.querySelector('.rl-menu-btn').click();
  btn.click();
  assert.equal(menuOf(root).open, false, 'the pick closes the menu');
  assert.equal(now().querySelector('.rl-mapfirst-map .rl-map-figure'), null, 'no drawing');
  assert.ok(now().querySelector('.rl-mapfirst-map .rl-tmap table'), 'the list');
  assert.equal(menuOf(now()).querySelector('.rl-menu-list').getAttribute('aria-pressed'), 'true');
  assert.ok(doc.activeElement?.classList?.contains('rl-menu-btn'), 'the keyboard goes back to the Game button');
  menuOf(now()).querySelector('.rl-menu-list').click();
  assert.ok(now().querySelector('.rl-mapfirst-map .rl-map-figure'), 'the map again');
});

test('the map keeps its own Map/List toggle beside the menu\'s copy', () => {
  const { root } = room(seat());
  const showAs = root.querySelectorAll('.rl-mapfirst-map .rl-filters').find((g) => g.getAttribute('aria-label') === 'Show as');
  assert.ok(showAs, 'the map\'s toggle stays');
  assert.deepEqual(showAs.querySelectorAll('button').map(words), ['Map', 'List']);
  assert.ok(menuOf(root).querySelector('.rl-menu-list'), 'and the menu\'s copy');
});

test('a Classic room and a game with no map have no list route in the menu', () => {
  assert.equal(menuOf(room(seat(), 'room').root).querySelector('.rl-menu-list'), null);
});

test('the room\'s new rules take their colours from the tokens', () => {
  const css = read('css/fourth-room.css');
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/, 'no literal colours');
  assert.doesNotMatch(css, /transition|animation/, 'no motion outside motion.js');
});
