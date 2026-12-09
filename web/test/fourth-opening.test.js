// The opening without a cast flash (OTR), one test or more per rule: 1. Begin fades into the
// chosen seat's opening, never another seat's text: the shared paragraph while the server sets
// the game up, then the seat's own two from its own room view once Begin has answered, with the
// setting's crawl as the fallback; 2. Continue enters the room without the cast showing again:
// the opening covers the page until the room has drawn; 3. reduced motion and a failed refresh
// keep every control usable and call no model; 4. the fade to black after Begin and the fade in
// are listed motions, played through web/js/motion.js.
// Mutants: remount the cast before the room answers; take another seat's opening; strand
// Continue on a failed refresh; a fade not listed in motion.js.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, test } from 'node:test';

import { buttons, installDom, words } from './dom-fake.js';

const proto = Object.getPrototypeOf(installDom().createElement('div'));
// the fake has no animations: `animate` is recorded
let played = [];
proto.animate = function animate(frames, opts) {
  const a = { el: this, frames, opts, onfinish: null, cancel() {} };
  played.push(a);
  return a;
};
let reduce = false;
globalThis.matchMedia = (q) => ({ matches: q.includes('reduce') ? reduce : false, media: q, addEventListener() {} });
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };

const motion = await import('../js/motion.js');
const { api } = await import('../js/api.js');
const { realismCast } = await import('../js/views/realism-cast.js');
const crawlView = await import('../js/views/realism-crawl.js');

const read = (rel) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8');
const cast = JSON.parse(read('test/fixtures/realism-cast.json'));
const settle = async () => { for (let i = 0; i < 6; i += 1) await new Promise((r) => setImmediate(r)); };

// [proposed] fixture text, not production prose
const SHARED = 'Shared: the autumn of 1941, and the war is two years old.';
const OWN = ['Mine: the Oval Office, and the neutrality act on the desk.', 'Mine: what the President fears is a second front.'];
const OTHERS = ['Other: the Wilhelmstrasse at dusk.', 'Other: a cable from Tokyo.', 'Other: the Admiralty war room.'];
const MINE = cast.roster[1].name;

/** The host's cast screen before Begin; every other person's dossier carries an opening of its own. */
function hostGame({ shared = [SHARED] } = {}) {
  const roster = structuredClone(cast.roster).map((c, i) => ({
    ...c,
    dossier: { ...(c.dossier ?? {}), opening_paragraphs: c.name === MINE ? [] : [SHARED, OTHERS[i], OTHERS[(i + 1) % 3]] },
  }));
  return {
    id: 'g-otr',
    name: 'Autumn 1941',
    host: true,
    waiting: 0,
    date: '1941-10-01',
    phase: 'session_zero',
    ruleset: 'realism',
    view: { roster, seat: { name: MINE }, setting: { ...structuredClone(cast.setting), opening_paragraphs: shared } },
  };
}

/** What `/api/me` says once Begin has answered: the seat's own room view, and a roster that is not its. */
function afterBegin({ own = [SHARED, ...OWN], id = 'g-otr' } = {}) {
  return {
    account: { handle: 'host' },
    game: {
      id,
      name: 'Autumn 1941',
      phase: 'play',
      ruleset: 'realism',
      view: {
        roster: [{ name: 'Someone else', dossier: { opening_paragraphs: [SHARED, ...OTHERS.slice(0, 2)] } }],
        realism: {
          setting: { ...structuredClone(cast.setting), opening_paragraphs: [SHARED] },
          dossier: { ...structuredClone(cast.roster[1].dossier), opening_paragraphs: own },
        },
      },
    },
  };
}

/** A promise with its resolve and reject in hand. */
function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

let calls = [];
const realApi = { me: api.me, newGame: api.newGame, game: api.game, realism: api.realism };

/** The host's cast screen in a page, with Begin and `/api/me` answering as given and a refresh that waits on `room`. */
function mount({ game = hostGame(), begin = { refused: false, reply: 'Begun.' }, me = afterBegin(), room = null } = {}) {
  const doc = installDom();
  calls = [];
  api.newGame = async (action, body) => {
    calls.push(['newGame', action, body]);
    if (action !== 'begin') throw new Error(`no ${action} in this test`);
    if (begin instanceof Error) throw begin;
    return begin;
  };
  api.me = async () => {
    calls.push(['me']);
    if (me instanceof Error) throw me;
    return me;
  };
  api.game = async (...a) => { calls.push(['game', ...a]); throw new Error('no game call in this test'); };
  api.realism = async (...a) => { calls.push(['realism', ...a]); throw new Error('no realism call in this test'); };
  const refreshes = [];
  const refresh = () => {
    refreshes.push(1);
    return room ? room.promise : Promise.resolve();
  };
  const screen = realismCast({ me: { account: { handle: 'host' }, game }, refresh, signOut() {}, go() {} });
  doc.body.append(screen);
  return { doc, screen, refreshes };
}

const crawlOf = (doc) => doc.body.querySelector('dialog.rl-intro');
const said = (dialog) => dialog.querySelectorAll('.rl-intro-crawl .rl-intro-said').map(words);
const beginIn = (screen) => buttons(screen, 'Begin the game')[0];

beforeEach(() => {
  played = [];
  reduce = false;
});

// an opening a failed assertion left open would keep typing on the page's timers
afterEach(() => {
  for (const d of globalThis.document?.body?.querySelectorAll('dialog') ?? []) d.close();
});

process.on('exit', () => Object.assign(api, realApi));

// --- rule 1: the chosen seat's opening -----------------------------------------------------

test('Begin opens on the shared paragraph, then adds the seat\'s own two once Begin has answered', async () => {
  const pending = deferred();
  const { doc, screen } = mount();
  api.newGame = async (action) => { calls.push(['newGame', action]); return pending.promise; };
  beginIn(screen).click();
  const dialog = crawlOf(doc);
  try {
    assert.ok(dialog?.open, 'the opening is over the page while Begin runs');
    assert.deepEqual(said(dialog), [SHARED], 'only the shared paragraph before Begin answers');
    assert.equal(buttons(dialog, 'Continue')[0].disabled, true);
  } finally {
    pending.resolve({ refused: false, reply: 'Begun.' });
  }
  await settle();
  assert.deepEqual(said(dialog), [SHARED, ...OWN], 'the seat\'s own two follow the shared one, once each');
  assert.equal(buttons(dialog, 'Continue')[0].disabled, false);
  dialog.close();
});

test('the wrong-seat fixture: no other seat\'s opening is ever shown, before or after Begin', async () => {
  const { doc, screen } = mount();
  beginIn(screen).click();
  const dialog = crawlOf(doc);
  await settle();
  const shown = said(dialog).join('\n');
  for (const other of OTHERS) assert.ok(!shown.includes(other), `not shown: ${other}`);
  assert.deepEqual(said(dialog), [SHARED, ...OWN]);
  dialog.close();
});

test('an answer for another game adds nothing; the seat with no opening of its own keeps what it read', async () => {
  for (const me of [afterBegin({ id: 'another-game' }), afterBegin({ own: [] })]) {
    const { doc, screen } = mount({ me });
    beginIn(screen).click();
    await settle();
    const dialog = crawlOf(doc);
    assert.deepEqual(said(dialog), [SHARED]);
    assert.equal(buttons(dialog, 'Continue')[0].disabled, false);
    dialog.close();
  }
});

test('a world with no shared opening plays the setting\'s crawl as before', async () => {
  const { doc, screen } = mount({ game: hostGame({ shared: [] }), me: afterBegin({ own: [] }) });
  beginIn(screen).click();
  await settle();
  assert.deepEqual(said(crawlOf(doc)), crawlView.crawlParagraphs(cast.setting));
  crawlOf(doc).close();
});

test('the seat\'s paragraphs type after the ones before them, at the crawl\'s pace', () => {
  installDom();
  const queue = [];
  const timers = { set(fn, ms) { queue.push({ fn, ms }); return queue.length; }, clear() {} };
  const dialog = crawlView.introCrawl({ title: 'T', paragraphs: ['Ab'], timers });
  document.body.append(dialog);
  dialog.showModal();
  while (queue.length) queue.shift().fn();
  assert.equal(crawlView.extendCrawl(dialog, ['Ab', 'Cd']), 1, 'a paragraph already there is not added again');
  assert.deepEqual(queue.map((q) => q.ms), [crawlView.PAUSE_MS], 'the pause, then the new paragraph types');
  while (queue.length) queue.shift().fn();
  assert.deepEqual(dialog.querySelectorAll('.rl-intro-typed').map(words), ['Ab', 'Cd']);
  assert.equal(crawlView.extendCrawl(dialog, []), 0);
});

// --- rule 2: Continue enters the room with no cast between ---------------------------------

test('the delayed response: Continue keeps the opening over the page until the room has drawn', async () => {
  const room = deferred();
  const { doc, screen, refreshes } = mount({ room });
  beginIn(screen).click();
  await settle();
  const dialog = crawlOf(doc);
  buttons(dialog, 'Continue')[0].click();
  await settle();
  assert.equal(refreshes.length, 1, 'the room is asked for once');
  assert.ok(dialog.isConnected && dialog.open, 'the cast does not show while the room is pending');
  assert.equal(words(dialog.querySelector('.rl-intro-status')), 'Opening your desk…', 'the pressed Continue is answered');
  room.resolve();
  await settle();
  assert.ok(!dialog.isConnected, 'the opening goes once the room is there');
  assert.equal(refreshes.length, 1);
});

test('Begin itself redraws nothing: the page is asked for once, after Continue', async () => {
  const { doc, screen, refreshes } = mount();
  beginIn(screen).click();
  await settle();
  assert.equal(refreshes.length, 0, 'no redraw of the cast under the opening');
  buttons(crawlOf(doc), 'Continue')[0].click();
  await settle();
  assert.equal(refreshes.length, 1);
});

// --- rule 3: reduced motion, a failed refresh, no model ------------------------------------

test('a failed refresh closes the opening, says why and leaves Begin usable', async () => {
  const room = deferred();
  const { doc, screen } = mount({ room });
  beginIn(screen).click();
  await settle();
  const dialog = crawlOf(doc);
  buttons(dialog, 'Continue')[0].click();
  room.reject(new Error('The game server is not answering.'));
  await settle();
  assert.ok(!dialog.isConnected, 'no opening left stranded over the page');
  assert.match(words(screen), /The game server is not answering\./);
  assert.equal(beginIn(screen).disabled, false);
});

test('a failed read of the seat\'s opening still readies Continue on what was shown', async () => {
  const { doc, screen } = mount({ me: new Error('offline') });
  beginIn(screen).click();
  await settle();
  const dialog = crawlOf(doc);
  assert.ok(dialog?.open, 'the opening stays over the page');
  assert.deepEqual(said(dialog), [SHARED]);
  assert.equal(buttons(dialog, 'Continue')[0].disabled, false);
  dialog.close();
});

test('reduced motion: every paragraph whole, no fade played, Continue ready; no call but Begin and the seat\'s own view', async () => {
  reduce = true;
  const { doc, screen } = mount();
  beginIn(screen).click();
  await settle();
  const dialog = crawlOf(doc);
  assert.deepEqual(dialog.querySelectorAll('.rl-intro-typed').map(words), [SHARED, ...OWN]);
  assert.deepEqual(played, []);
  assert.equal(buttons(dialog, 'Continue')[0].disabled, false);
  assert.deepEqual(calls.map((c) => c.slice(0, 2)), [['newGame', 'begin'], ['me']]);
  dialog.close();
});

test('a refused Begin closes the opening at once and says why', async () => {
  const { doc, screen } = mount({ begin: { refused: true, reply: 'Not everyone is seated.' } });
  beginIn(screen).click();
  await settle();
  assert.equal(crawlOf(doc), null);
  assert.match(words(screen), /Not everyone is seated\./);
  assert.deepEqual(calls.map((c) => c[1] ?? c[0]), ['begin']);
});

// --- rule 4: the fades are listed motions --------------------------------------------------

test('Begin fades to black, then the words fade in; the seat\'s own paragraphs fade in as they come', async () => {
  const { doc, screen } = mount();
  beginIn(screen).click();
  const dialog = crawlOf(doc);
  const black = played.filter((p) => p.el === dialog);
  assert.equal(black.length, 1, 'one fade to black');
  assert.equal(black[0].opts.duration, motion.motionMs('opening-black'));
  assert.deepEqual(black[0].frames.map((f) => f.opacity), [0, 1]);
  const words0 = played.filter((p) => p.el === dialog.querySelector('.rl-intro-crawl'));
  assert.equal(words0.length, 1, 'the words fade in once');
  assert.equal(words0[0].opts.duration, motion.motionMs('opening-in'));
  assert.equal(words0[0].opts.delay, motion.motionMs('opening-black'), 'after the page is black');
  await settle();
  const mine = played.filter((p) => p.el.matches?.('p') && OWN.includes(words(p.el.querySelector('.rl-intro-said'))));
  assert.equal(mine.length, OWN.length);
  for (const p of mine) assert.equal(p.opts.duration, motion.motionMs('opening-in'));
  dialog.close();
});

test('the two fades are on the motion sheet, at the splash\'s fade time, with their reduced-motion state', () => {
  const sheet = read('../docs/web-design/motion.md');
  for (const name of ['opening-black', 'opening-in']) {
    const m = motion.MOTIONS[name];
    assert.ok(m, name);
    assert.equal(m.ms, 600, `${name} [proposed] at the splash's 600 ms`);
    assert.ok(m.shows && m.reduced, name);
    assert.match(sheet, new RegExp(`^\\| \`${name}\` \\|`, 'm'), `${name} on the sheet`);
  }
  assert.match(read('css/p5-intro.css'), /--rl-intro-fade: 600ms;/);
});
