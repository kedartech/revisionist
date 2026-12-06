// The wake narrative, read as it is typed (NAC). Rules: 1. the wake's news, then the seat's own
// account under its own heading, in one sheet; a wake with a narrative draws no What happened
// window, a wake with none draws that window as before, never both, once a wake either way;
// 2. Show all and reduced motion give the whole text at once, and To the desk works while it
// types; 3. a redraw, a reload or another seat drops the typing and never shows another seat's
// account; 4. the typing's timers go through web/js/motion.js (h26-motion.test.js holds the
// list). Mutants: the account typed before the news; To the desk held until the typing ends;
// the narrative kept for the next seat at the same desk.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { beforeEach, test } from 'node:test';

import { buttons, installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
let reduce = false;
globalThis.matchMedia = (q) => ({ matches: q.includes('reduce') ? reduce : false, media: q, addEventListener() {} });

const motion = await import('../js/motion.js');
const { api, ApiError } = await import('../js/api.js');
const { realismRoom, uiFor } = await import('../js/views/realism-room.js');
const { missedSheet } = await import('../js/views/realism-happened.js');
const wn = await import('../js/views/realism-wake-narrative.js');

const fixture = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
// setImmediate, so a test that mocks setTimeout can still let the replies in
const flush = () => new Promise((resolve) => setImmediate(resolve));

const NEWS = 'Congress sat late.\n\nThe Senate passed the bill by four votes.';
const OWN = 'Your whip held the waverers.';
const told = (news = NEWS, account = OWN) => ({
  news: news === null ? null : { text: news, sources: [] },
  account: account === null ? null : { text: account, sources: [] },
});
const page = (number, extra = {}) => ({
  number, opened: '20 October 1941', days_passed: 6, papers: 5, filed: [], settled: [], steps: [], ...extra,
});

/** Timers a test runs by hand: `tick(ms)` runs what came due, in order. */
function handTimers() {
  let now = 0;
  let next = 1;
  const due = new Map();
  const t = {
    set: (fn, ms) => { const id = next++; due.set(id, { at: now + ms, fn }); return id; },
    clear: (id) => { due.delete(id); },
    get pending() { return due.size; },
    tick(ms) {
      const end = now + ms;
      for (;;) {
        const [id, first] = [...due].sort((a, b) => a[1].at - b[1].at)[0] ?? [];
        if (!first || first.at > end) break;
        due.delete(id);
        now = first.at;
        first.fn();
      }
      now = end;
    },
  };
  return t;
}

/** What a reader sees typed so far in `el`: the typed spans, paragraph by paragraph. */
const typed = (el) => [...el.querySelectorAll('.rl-wn-typed')].map((s) => s.textContent).join('|');
const sheetOf = (narrative, more = {}) => {
  const d = wn.narrativeSheet({ narrative, onClose: () => d.close(), ...more });
  document.body.append(d);
  d.showModal();
  return d;
};

beforeEach(() => {
  reduce = false;
});

// --- reading the page -----------------------------------------------------------------------

test('a page\'s narrative is read into the news and the account, each in paragraphs', () => {
  const n = wn.wakeNarrative(page(3, { narrative: told() }));
  assert.deepEqual(n, { news: ['Congress sat late.', 'The Senate passed the bill by four votes.'], account: ['Your whip held the waverers.'] });
  assert.deepEqual(wn.wakeNarrative(page(3, { narrative: told(null) })), { news: [], account: [OWN] });
});

test('a page with no narrative, a null one or one with no words has none', () => {
  assert.equal(wn.wakeNarrative(page(3)), null);
  assert.equal(wn.wakeNarrative(page(3, { narrative: null })), null);
  assert.equal(wn.wakeNarrative(page(3, { narrative: told(null, null) })), null);
  assert.equal(wn.wakeNarrative(page(3, { narrative: told('  ', '\n') })), null);
  assert.equal(wn.wakeNarrative(page(3, { narrative: { news: 'bare words', account: 7 } })), null);
  assert.equal(wn.wakeNarrative(null), null);
});

// --- rule 1: news, then the seat's own account -----------------------------------------------

test('the sheet holds the news, then the seat\'s own account under its own heading', () => {
  reduce = true;
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })));
  assert.equal(d.tagName.toLowerCase(), 'dialog');
  assert.ok(d.classList.contains('rl-wn'));
  assert.ok(!d.classList.contains('rl-hap'), 'not the What happened window');
  const heads = [...d.querySelectorAll('h3')].map((x) => x.textContent);
  assert.deepEqual(heads, [wn.NEWS_HEAD, wn.OWN_HEAD]);
  const text = words(d);
  assert.ok(text.indexOf('Congress sat late.') < text.indexOf(wn.OWN_HEAD), 'the news comes first');
  assert.ok(text.indexOf(wn.OWN_HEAD) < text.indexOf(OWN), 'the account under its heading');
  assert.ok(d.querySelector('section.rl-wn-own'), 'the account is its own section');
});

test('a part the writer did not write is left out with its heading', () => {
  reduce = true;
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told(NEWS, null) })));
  assert.equal(d.querySelector('section.rl-wn-own'), null);
  assert.doesNotMatch(words(d), new RegExp(wn.OWN_HEAD));
});

test('the sheet holds none of what the What happened window builds', () => {
  reduce = true;
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })));
  for (const sel of ['.rl-hap-lines', '.rl-hap-when', '.rl-hap-papers', '.rl-moves', '.rl-brief', '.rl-hap-actions']) {
    assert.equal(d.querySelector(sel), null, sel);
  }
  assert.doesNotMatch(words(d), /days have passed|new papers in your tray/);
});

test('the text is built with h(), never from markup', () => {
  reduce = true;
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told('<img src=x onerror=alert(1)>') })));
  assert.equal(d.querySelectorAll('img').length, 0);
  assert.match(words(d), /<img src=x onerror=alert\(1\)>/);
});

// --- the typing: pace, order, Show all --------------------------------------------------------

test('the news types first at forty characters a second, then a 600 ms pause, then the account', () => {
  assert.equal(wn.CHARS_PER_SECOND, 40);
  assert.equal(wn.PAUSE_MS, 600);
  const t = handTimers();
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told('Ab', 'Cd') })), { timers: t });
  assert.equal(typed(d), '|', 'nothing typed yet');
  t.tick(25);
  assert.equal(typed(d), 'A|');
  t.tick(25);
  assert.equal(typed(d), 'Ab|', 'the news is whole before any of the account');
  t.tick(599);
  assert.equal(typed(d), 'Ab|', 'the pause between paragraphs');
  t.tick(1);
  t.tick(25);
  assert.equal(typed(d), 'Ab|Cd');
  assert.equal(t.pending, 0, 'no timer left once it is all typed');
});

test('every paragraph of the news is typed before the account\'s first character', () => {
  const t = handTimers();
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: t });
  const own = d.querySelector('section.rl-wn-own .rl-wn-typed');
  const news = [...d.querySelectorAll('section.rl-wn-news .rl-wn-typed')];
  for (let k = 0; k < 400 && !own.textContent; k += 1) {
    t.tick(25);
    if (own.textContent) assert.deepEqual(news.map((s) => s.textContent), NEWS.split('\n\n'));
  }
  assert.ok(own.textContent, 'the account came');
});

test('Show all gives the whole text at once, stops the timers and goes', () => {
  const t = handTimers();
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: t });
  t.tick(100);
  const skip = buttons(d, wn.SKIP_LABEL)[0];
  assert.ok(skip && !skip.hasAttribute('hidden'), 'Show all is there while it types');
  skip.click();
  assert.equal(typed(d), 'Congress sat late.|The Senate passed the bill by four votes.|Your whip held the waverers.');
  assert.equal(t.pending, 0);
  assert.ok(skip.hasAttribute('hidden'), 'nothing left to show');
});

test('Show all, pressed from the keyboard, leaves the focus on To the desk', () => {
  const t = handTimers();
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: t });
  const skip = buttons(d, wn.SKIP_LABEL)[0];
  skip.focus();
  skip.click();
  assert.equal(document.activeElement, buttons(d, 'To the desk')[0]);
});

test('To the desk works while the text is still typing', () => {
  const t = handTimers();
  let closed = 0;
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: t, onClose: () => { closed += 1; d.close(); } });
  t.tick(50);
  const desk = buttons(d, 'To the desk')[0];
  assert.equal(desk.disabled, false);
  desk.click();
  assert.equal(closed, 1);
  assert.equal(d.open, false);
  assert.equal(t.pending, 0, 'closing stops the typing');
});

test('under reduced motion every paragraph is whole at once, with no timer and no Show all', () => {
  reduce = true;
  const t = handTimers();
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: t });
  assert.equal(typed(d), 'Congress sat late.|The Senate passed the bill by four votes.|Your whip held the waverers.');
  assert.equal(t.pending, 0);
  assert.equal(buttons(d, wn.SKIP_LABEL).length, 0);
});

test('a screen reader reads each paragraph whole while it types', () => {
  const d = sheetOf(wn.wakeNarrative(page(3, { narrative: told() })), { timers: handTimers() });
  assert.deepEqual([...d.querySelectorAll('.rl-wn-said')].map((s) => s.textContent), [...NEWS.split('\n\n'), OWN]);
  for (const s of d.querySelectorAll('.rl-wn-typed, .rl-wn-untyped')) assert.equal(s.getAttribute('aria-hidden'), 'true');
});

// --- rule 3: a stale sheet types no more ------------------------------------------------------

test('a sheet taken out of the page types no more, and one not yet open waits', () => {
  const t = handTimers();
  const n = wn.wakeNarrative(page(3, { narrative: told() }));
  const d = wn.narrativeSheet({ narrative: n, onClose: () => {}, timers: t });
  document.body.append(d);
  t.tick(200);
  assert.equal(typed(d), '||', 'not open: nothing typed');
  d.showModal();
  t.tick(600 + 25);
  assert.ok(typed(d).startsWith('C'), 'typing once open');
  d.remove();
  const was = typed(d);
  t.tick(5000);
  assert.equal(typed(d), was);
  assert.equal(t.pending, 0);
});

test('a sheet drawn again goes on from where the typing stood', () => {
  const t = handTimers();
  const n = wn.wakeNarrative(page(3, { narrative: told('Abcd', 'Ef') }));
  const at = { i: 0, n: 0 };
  const one = sheetOf(n, { timers: t, at });
  t.tick(50);
  one.remove();
  const two = sheetOf(n, { timers: t, at });
  assert.equal(typed(two), 'Ab|');
  t.tick(50);
  assert.equal(typed(two), 'Abcd|');
});

// --- the room ---------------------------------------------------------------------------------

/** The whole room for a game; `catchup(body)` answers each catchup call. */
function room(catchup, { id = `g-${Math.random()}`, seat = 'Franklin D. Roosevelt', store = new Map() } = {}) {
  const doc = installDom();
  const asked = [];
  globalThis.localStorage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => { store.set(k, v); },
    removeItem: (k) => { store.delete(k); },
  };
  globalThis.sessionStorage = globalThis.localStorage;
  api.realism = async () => ({});
  api.game = async () => ({ reply: '', leaders: [] });
  api.catchup = async (body = {}) => { asked.push(body); return catchup(body); };
  const rv = { ...fixture, documents: fixture.listing, wake_tick: 1 };
  const me = { account: { handle: 'josh' }, game: { id, name: 'Autumn 1941', view: { realism: rv, seat: { name: seat } } } };
  const draw = () => {
    const root = realismRoom({ me, refresh: async () => {}, go: () => {} });
    Object.getPrototypeOf(root).scrollIntoView ??= function scrollIntoView() {};
    doc.body.replaceChildren(root);
    return root;
  };
  const root = draw();
  return { root, asked, draw, store, now: () => doc.body.querySelector('.realism-screen') };
}

const latest = (narrative) => async (body) => (body.first === 3 ? { first: 3, last: 3, pages: [page(3, narrative === undefined ? {} : { narrative })] } : { first: 4, last: 3, pages: [] });

test('a wake with a narrative opens the narrative sheet and draws no What happened window', async () => {
  reduce = true;
  const r = room(latest(told()));
  await flush();
  const live = r.now();
  const sheet = live.querySelector('dialog.rl-wn');
  assert.ok(sheet?.open, 'the narrative sheet is up');
  assert.equal(live.querySelector('dialog.rl-hap'), null);
  assert.match(words(sheet), /The Senate passed the bill by four votes\./);
});

test('a wake with no narrative opens the What happened window alone', async () => {
  for (const n of [undefined, null, told(null, null)]) {
    uiFor('other');
    const r = room(latest(n));
    await flush();
    const live = r.now();
    assert.ok(live.querySelector('dialog.rl-hap')?.open, `${JSON.stringify(n)}: the window is up`);
    assert.equal(live.querySelector('dialog.rl-wn'), null);
  }
});

test('a catch-up the server did not answer or refused falls back to the What happened window', async () => {
  for (const status of [0, 400, 500]) {
    uiFor('other');
    const r = room(async () => { throw new ApiError(status, 'No.'); });
    await flush();
    const live = r.now();
    const shown = [...live.querySelectorAll('dialog.rl-hap, dialog.rl-wn')].filter((d) => !d.classList.contains('rl-missed'));
    assert.equal(shown.length, 1, `status ${status}`);
    assert.ok(live.querySelector('dialog.rl-hap')?.open);
  }
});

test('the narrative sheet shows once a wake: closed, it does not come back on a redraw or a new room', async () => {
  reduce = true;
  const store = new Map();
  const r = room(latest(told()), { id: 'g-once', store });
  await flush();
  buttons(r.now().querySelector('dialog.rl-wn'), 'To the desk')[0].click();
  r.draw();
  await flush();
  assert.equal(r.now().querySelector('dialog.rl-wn'), null);
  uiFor('other');
  const again = room(latest(told()), { id: 'g-once', store });
  await flush();
  assert.equal(again.now().querySelector('dialog.rl-wn'), null);
  assert.equal(again.now().querySelector('dialog.rl-hap'), null);
});

test('another seat at the same game never sees the first seat\'s account', async () => {
  reduce = true;
  const a = room(latest(told()), { id: 'g-seats' });
  await flush();
  assert.match(words(a.now()), /Your whip held the waverers/);
  // the next seat in this browser: its catch-up has no narrative for this wake
  const b = room(latest(null), { id: 'g-seats', seat: 'Henry L. Stimson' });
  await flush();
  assert.doesNotMatch(words(b.now()), /Your whip held the waverers|Congress sat late/);
  assert.ok(b.now().querySelector('dialog.rl-hap')?.open, 'its own fallback');
  assert.equal(b.now().querySelector('dialog.rl-wn'), null);
});

test('a redraw while the text types goes on from where it stood, and the old sheet stops', async () => {
  // real timers: the room's own polls run on them too, and the pace is checked above by hand
  const later = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const text = 'Abcdefghijklmnopqrstuvwxyz';
  const r = room(latest(told(text, 'Ij')));
  await flush();
  const first = r.now().querySelector('dialog.rl-wn');
  await later(120);
  const stood = typed(first).split('|')[0];
  assert.ok(stood.length > 0 && stood.length < text.length, `part typed: ${stood}`);
  r.draw();
  await flush();
  const second = r.now().querySelector('dialog.rl-wn');
  assert.ok(second && second !== first, 'drawn again');
  const from = typed(second).split('|')[0];
  assert.ok(from.startsWith(stood) && from.length >= stood.length, `not typed again from the start: ${from}`);
  const old = typed(first);
  await later(80);
  assert.equal(typed(first), old, 'the old sheet types no more');
  assert.ok(typed(second).split('|')[0].length > from.length, 'the new one goes on');
  buttons(second, 'To the desk')[0].click();
});

test('the wake\'s playback goes inside the narrative sheet, above its buttons', async () => {
  reduce = true;
  const steps = [{ kind: 'day', day: '1941-10-15', at: 0 }];
  const r = room(async (body) => (body.first === 3
    ? { first: 3, last: 3, pages: [page(3, { narrative: told(), steps })] }
    : { first: 4, last: 3, pages: [] }));
  await flush();
  const sheet = r.now().querySelector('dialog.rl-wn');
  const played = sheet.querySelector('section.rl-plb');
  if (played) {
    const kids = sheet.children;
    assert.ok(kids.indexOf(played) < kids.indexOf(sheet.querySelector('.rl-wn-actions')));
  }
  assert.equal(r.now().querySelector('dialog.rl-plb-dialog'), null, 'not a second dialog over it');
});

// --- what you missed --------------------------------------------------------------------------

test('a missed wake with a narrative is told by its narrative, its plain lines left out', () => {
  const sheet = missedSheet({
    pages: [page(2, { narrative: told(), settled: [fixture.record.orders[0].id], papers: 2 }), page(3, { narrative: null, papers: 1 })],
    record: fixture.record,
    onClose: () => {},
  });
  const [two, three] = sheet.querySelectorAll('section.rl-missed-page');
  assert.match(words(two), /Congress sat late\..*Your own account.*Your whip held the waverers\./s);
  assert.equal(two.querySelector('.rl-hap-lines'), null);
  assert.doesNotMatch(words(two), /new papers reached your tray/);
  assert.match(words(three), /1 new paper reached your tray\./);
});

test('the typing\'s pace comes from the motion module', () => {
  assert.equal(wn.CHARS_PER_SECOND, 1000 / motion.motionMs('wake-char'));
  assert.equal(wn.PAUSE_MS, motion.motionMs('wake-pause'));
});
