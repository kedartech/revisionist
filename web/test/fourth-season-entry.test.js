// The second season from an ended game: the host's continuation comes only from the
// server, entering it starts the seat clean, and the new season says what it starts from.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { api } from '../js/api.js';
import {
  BASELINE, CANNOT_FORGET, GAP, SEQUEL_TITLE, heldLine, openingInto, sequelView,
} from '../js/views/realism-opening.js';
import { NEXT_SEASON, finishedList, forgetSeason, nextSeason, revealLinkLabel } from '../js/views/realism-reveal.js';
import { uiFor } from '../js/views/realism-room.js';
import { buttons, installDom, words } from './dom-fake.js';

const WEB = fileURLToPath(new URL('..', import.meta.url));
const read = (f) => readFileSync(join(WEB, f), 'utf8');
const uncomment = (s) => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
const cast = JSON.parse(read('test/fixtures/realism-cast.json'));
const settle = () => new Promise((r) => setImmediate(r));

const SOURCE = { id: 'c-autumn', name: 'Autumn 1941: the cabinet', sequel: true };
const RECEIPT = {
  reply: 'The next season is open. Invite the table, then choose who you will play.',
  refused: false, game: 'c-winter', next: '/api/new/opening',
};
const PREVIEW = {
  text: 'Winter has come to Washington. The talks with Japan are over.',
  held_for_you: 'Franklin D. Roosevelt',
  source: { id: 'c-autumn', name: 'Autumn 1941: the cabinet' },
};

function dom() {
  const doc = installDom();
  doc.createDocumentFragment = () => doc.createElement('div');
  return doc;
}

/** A browser storage with `entries`, read and written as the page's would be. */
function storage(entries = {}) {
  const map = new Map(Object.entries(entries));
  return {
    map,
    get length() { return map.size; },
    key: (i) => [...map.keys()][i] ?? null,
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
}

/** api.game answering each call from `answers` in turn; returns the calls made. */
function serve(...answers) {
  const calls = [];
  const was = api.game;
  api.game = async (action, body) => {
    calls.push([action, body]);
    const a = answers.length > 1 ? answers.shift() : answers[0];
    if (a instanceof Error) throw a;
    return typeof a === 'function' ? a() : a;
  };
  return { calls, restore: () => { api.game = was; } };
}

function row(game, answer, store = storage()) {
  const doc = dom();
  const entered = [];
  const server = serve(answer);
  const el = nextSeason(game, { storage: store, enter: (r) => entered.push(r) });
  if (el) doc.body.append(el);
  return { el, entered, server, store };
}

// --- rule 1: the action comes from the server and the reveal stays reachable ------------

test('only a row the server offers carries the continuation, and every row keeps its reveal', () => {
  dom();
  const list = finishedList({
    me: { finished: [SOURCE, { id: 'c-1941', name: 'Autumn 1941' }, { id: 'c-w', name: 'Winter 1941-42', sequel: 'yes' }] },
    go() {},
  });
  const items = list.querySelectorAll('li');
  assert.equal(items.length, 3);
  assert.equal(buttons(list, NEXT_SEASON).length, 1);
  assert.equal(buttons(items[0], NEXT_SEASON).length, 1);
  for (const li of items) assert.match(li.querySelector('a').getAttribute('href'), /^#reveal\//, 'the reveal stays one click away');
  assert.equal(nextSeason({ id: 'c-1941', name: 'Autumn 1941' }, {}), null);
});

test('an old ended game renders as before', () => {
  dom();
  const list = finishedList({ me: { finished: [{ id: 'c-1941', name: 'Autumn 1941' }] }, go() {} });
  const li = list.querySelector('li');
  assert.equal(words(li), 'Autumn 1941See the reveal');
  assert.equal(li.querySelectorAll('button').length, 0);
});

test('the host enters only on the server receipt, and a double click asks once', async () => {
  let release;
  const held = new Promise((r) => { release = r; });
  const { el, entered, server } = row(SOURCE, () => held.then(() => RECEIPT));
  try {
    const [button] = buttons(el, NEXT_SEASON);
    button.click();
    button.click();
    await settle();
    assert.deepEqual(server.calls, [['sequel', { game: 'c-autumn' }]]);
    assert.ok(button.disabled);
    assert.deepEqual(entered, [], 'nothing moves before the receipt');
    release();
    await settle();
    await settle();
    assert.deepEqual(entered, [RECEIPT]);
    assert.match(words(el), /The next season is open/);
  } finally {
    server.restore();
  }
});

test('a refusal shows the server words and the host can try again', async () => {
  const { el, entered, server } = row(SOURCE, { reply: 'Only the host can do that.', refused: true });
  try {
    const [button] = buttons(el, NEXT_SEASON);
    button.click();
    await settle();
    assert.match(words(el), /Only the host can do that\./);
    assert.ok(!button.disabled);
    assert.deepEqual(entered, []);
    button.click();
    await settle();
    assert.equal(server.calls.length, 2);
  } finally {
    server.restore();
  }
});

test('a reply with no successor of its own is not a receipt', async () => {
  for (const answer of [{ reply: 'ok', refused: false }, { ...RECEIPT, game: 'c-autumn' }, new Error('The game server didn\'t respond.')]) {
    const { el, entered, server } = row(SOURCE, answer);
    try {
      buttons(el, NEXT_SEASON)[0].click();
      await settle();
      assert.deepEqual(entered, []);
      assert.ok(!buttons(el, NEXT_SEASON)[0].disabled);
    } finally {
      server.restore();
    }
  }
});

test('after a reload the server offers nothing more, so the row is the reveal alone', () => {
  dom();
  const list = finishedList({ me: { finished: [{ id: 'c-autumn', name: SOURCE.name }] }, go() {} });
  assert.equal(buttons(list, NEXT_SEASON).length, 0);
  assert.equal(list.querySelector('a').getAttribute('href'), '#reveal/c-autumn');
});

// --- rule 2: the old seat's private caches stay behind -----------------------------------

test('entering clears what the device kept for the ended seat, and nothing else', async () => {
  const store = storage({
    'rv.chat.seen.c-autumn': '{"aide":3}', 'rv.happened.c-autumn': '4', 'rv.chat.seen.press.c-autumn': '{}',
    'rv.intro.c-autumn': 'crawl', 'rv.chat.seen.c-autumn-2': '{}', 'rv.chat.seen.c-other': '{}',
    'revisionist.board': 'capital', 'revisionist.theme': 'dark',
  });
  uiFor('c-autumn').drafts = { letter: 'a private draft' };
  const { el, server } = row(SOURCE, RECEIPT, store);
  try {
    buttons(el, NEXT_SEASON)[0].click();
    await settle();
    await settle();
    assert.deepEqual([...store.map.keys()].sort(),
      ['revisionist.board', 'revisionist.theme', 'rv.chat.seen.c-autumn-2', 'rv.chat.seen.c-other']);
    assert.notEqual(uiFor('c-autumn').drafts.letter, 'a private draft', 'the room keeps no draft of the ended seat');
  } finally {
    server.restore();
  }
});

test('a refusal clears nothing', async () => {
  const store = storage({ 'rv.chat.seen.c-autumn': '{}' });
  const { el, server } = row(SOURCE, { reply: 'The season has not ended yet.', refused: true }, store);
  try {
    buttons(el, NEXT_SEASON)[0].click();
    await settle();
    assert.equal(store.map.size, 1);
  } finally {
    server.restore();
  }
});

test('forgetSeason leaves blocked storage and an empty id alone', () => {
  assert.equal(forgetSeason(undefined, 'c-autumn'), 0);
  const store = storage({ a: '1' });
  assert.equal(forgetSeason(store, ''), 0);
  assert.equal(store.map.size, 1);
});

// --- rule 3: the new season names what it starts from, and offers no third --------------

async function into(answer) {
  const doc = dom();
  const was = api.newGame;
  const holder = doc.createElement('div');
  const flat = doc.createElement('div');
  flat.setAttribute('hidden', '');
  doc.body.append(holder, flat);
  try {
    api.newGame = async () => answer;
    await openingInto(holder, flat, { roster: cast.roster, onTake() {}, onRead() {}, onPitched() {} });
  } finally {
    api.newGame = was;
  }
  return holder;
}

const OPENING = { reply: '', refused: false, opening: cast.opening, ready_made: true, world: 'autumn-1941' };

test('the second season labels its baseline, its written gap and the reveal no one forgets', async () => {
  const holder = await into({ ...OPENING, sequel: PREVIEW });
  const seq = holder.querySelector('.rl-sequel');
  assert.ok(seq);
  const all = words(seq);
  for (const line of [SEQUEL_TITLE, BASELINE, GAP, PREVIEW.text, CANNOT_FORGET, heldLine('Franklin D. Roosevelt')]) {
    assert.ok(all.includes(line), line);
  }
  const back = seq.querySelector('a');
  assert.equal(back.getAttribute('href'), '#reveal/c-autumn');
  assert.equal(words(back), revealLinkLabel(PREVIEW.source.name));
  assert.ok(holder.querySelector('.rl-op'), 'the claim steps follow, fresh');
});

test('no third season is offered from the second', async () => {
  const holder = await into({ ...OPENING, sequel: PREVIEW });
  assert.equal(buttons(holder, NEXT_SEASON).length, 0);
  assert.doesNotMatch(words(holder), /next season/i);
  const view = sequelView(PREVIEW);
  assert.equal(view.querySelectorAll('button').length, 0);
});

test('a first season shows no sequel block, and missing parts leave no stray words', async () => {
  assert.equal((await into(OPENING)).querySelector('.rl-sequel'), null);
  dom();
  const bare = sequelView({ text: '', held_for_you: null });
  assert.equal(bare.querySelector('a'), null);
  assert.doesNotMatch(words(bare), /\b(null|undefined)\b/);
  assert.ok(!words(bare).includes(heldLine('')));
});

test('a pitched second season keeps its sequel block over the flat cast', async () => {
  const holder = await into({ ...OPENING, ready_made: false, sequel: PREVIEW });
  assert.ok(holder.querySelector('.rl-sequel'));
  assert.equal(holder.querySelector('.rl-op'), null);
});

test('the preview text is text, never markup', () => {
  dom();
  const view = sequelView({ ...PREVIEW, text: '<img src=x onerror=alert(1)>' });
  assert.equal(view.querySelectorAll('img').length, 0);
  assert.ok(words(view).includes('<img src=x onerror=alert(1)>'));
});

test('the new styles take colours from the tokens and add no motion', () => {
  const css = uncomment(read('css/fourth-room.css'));
  assert.match(css, /\.rl-sequel\b/);
  assert.match(css, /\.rv-next\b/);
  assert.doesNotMatch(css, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
  for (const f of ['js/views/realism-reveal.js', 'js/views/realism-opening.js']) {
    assert.doesNotMatch(uncomment(read(f)), /innerHTML|setTimeout|animate\(/);
  }
});
