// The cabinet board, one test or more per rule, on the served responses of a real compiled test
// world (fixtures/fourth-cabinet.json, written by tests/test_fourth_cabinet_board_fixture.py):
// four cabinet seats, two offices added by world data alone, a seat that holds no office and a
// seat of another nation. 1. every seat's cabinet is drawn by one component tree from its own
// lists, in the server's order, each item with its label, standing and due day; 2. each verb the
// server permits on an item is one control, and only those: no verb it did not send, none on an
// item it sent none for; 3. a list that is empty, one the seat's office does not read, one not
// yet read and one that could not be read each say so in their own words, and a shut list tells
// nothing of what it holds; 4. an office added by data alone is drawn on the same tree, and no
// post's name is drawn. Also: a response with no cabinet draws the board as before, and a
// cabinet alone opens the board. Mutants: a seat's office widens what is drawn; a control for a
// verb the server did not send; a count drawn for a shut list; a post's name in the board.
//
// Acting on the board: 5. a verb opens its panel in the item, naming the thing, the verb, its due
// day and that the act is sealed for the next round, with the choice or words the verb takes;
// sealing posts the server's own id, kind and verb with a request id, and nothing is shown done
// before the server's receipt, which is drawn on the item as it came and is the status line's
// success notice for five seconds; 6. a refused act keeps the
// draft and shows the server's reply as it came, whatever the reason; a repeat of an unanswered
// or refused act sends the same request id, and the next act a new one; a draft whose verb the
// server no longer sends is gone; 7. the board's picks, drafts and receipts are kept for one
// seat and start clean for another. Mutants: a control the server did not permit; success shown
// before the receipt; a refusal reworded by the client; a fresh request id on a repeat; one
// seat's drafts or receipts drawn for the next.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { mock, test } from 'node:test';

import { fire, installDom, words } from './dom-fake.js';

installDom();
globalThis.window = globalThis;
globalThis.CSS = { escape: (s) => s };
const cap = await import('../js/views/realism-capital.js');

const seats = JSON.parse(readFileSync(new URL('./fixtures/fourth-cabinet.json', import.meta.url)));
const old = JSON.parse(readFileSync(new URL('./fixtures/realism-seat.json', import.meta.url)));
const CABINET = ['Ilse Varg', 'Kara Lind', 'Vera Dahl', 'Wim Berg'];
const BY_DATA = ['Pia Holm', 'Rolf Lind'];
const ORDER = ['questions', 'programs', 'groups', 'arrangements', 'delegations', 'publications'];

function board(rv) {
  installDom();
  const el = cap.capitalBoard(rv, {}, {});
  document.body.append(el);
  return el;
}

const cabinetOf = (rv) => board(rv).querySelector('.rl-cab');
const listOf = (el, name) => el.querySelector(`.rl-cab-list[data-list="${name}"]`);

/** The drawn tree as plain data: each element's tag, class, attributes and words. */
function shape(el) {
  if (!el) return null;
  return {
    tag: el.tagName,
    attrs: [...el.attrs].sort(),
    kids: el.childNodes.map((c) => (c.tagName ? shape(c) : c.textContent)),
  };
}

test('the fixture is the served response of every seat it names', () => {
  assert.deepEqual(Object.keys(seats).sort(), [...CABINET, ...BY_DATA, 'Tomas Brand', 'Ulf Sand'].sort());
  for (const rv of Object.values(seats)) assert.deepEqual(Object.keys(rv.cabinet).sort(), [...ORDER].sort());
});

// --- rule 1: one tree from the seat's own lists -------------------------------------------------

test('every seat draws its cabinet lists in the server order, each item with its standing and due day', () => {
  for (const [name, rv] of Object.entries(seats)) {
    const el = cabinetOf(rv);
    assert.ok(el, name);
    assert.deepEqual(el.querySelectorAll('.rl-cab-list').map((l) => l.getAttribute('data-list')), ORDER, name);
    for (const list of ORDER) {
      const items = rv.cabinet[list].items;
      const drawn = listOf(el, list).querySelectorAll('li.rl-cab-item');
      assert.equal(drawn.length, rv.cabinet[list].available ? items.length : 0, `${name} ${list}`);
      drawn.forEach((li, i) => {
        assert.equal(words(li.querySelector('.rl-cap-pname')), items[i].label);
        assert.match(words(li), new RegExp(items[i].status));
      });
    }
  }
  const bill = cabinetOf(seats['Ilse Varg']).querySelector('li.rl-cab-item');
  assert.match(words(bill), /The army bill/);
  assert.match(words(bill), /due 6 April 1900/);
});

test('what is drawn is the cabinet the server sent, whatever office the seat holds', () => {
  // the seat with the most to read lends its other parts to the one with least, and back
  const [most, least] = [seats['Ilse Varg'], seats['Rolf Lind']];
  for (const [rv, other] of [[most, least], [least, most]]) {
    const lent = { ...other, cabinet: rv.cabinet };
    assert.deepEqual(shape(cabinetOf(lent)), shape(cabinetOf(rv)));
  }
  const drawn = Object.values(seats).map((rv) => shape(cabinetOf(rv)));
  assert.ok(new Set(drawn.map((s) => JSON.stringify(s))).size > 1, 'the seats see different boards');
});

// --- rule 2: a control for each permitted verb, and no other -----------------------------------

test('each verb the server permits on an item is one control, and there is no other', () => {
  for (const [name, rv] of Object.entries(seats)) {
    const el = cabinetOf(rv);
    assert.deepEqual(el.querySelectorAll('a'), [], name);
    assert.deepEqual(el.querySelectorAll('[tabindex]'), [], name);
    const sent = [];
    for (const list of ORDER) {
      const items = rv.cabinet[list].available ? rv.cabinet[list].items : [];
      listOf(el, list).querySelectorAll('li.rl-cab-item').forEach((li, i) => {
        const verbs = li.querySelectorAll('button.rl-cab-verb').map((b) => b.getAttribute('data-verb'));
        assert.deepEqual(verbs, items[i].actions, `${name} ${items[i].label}`);
        if (!items[i].actions.length) assert.equal(li.querySelector('.rl-cab-verbs'), null);
        sent.push(...items[i].actions);
      });
    }
    assert.equal(el.querySelectorAll('button').length, sent.length, name);
  }
  assert.deepEqual(cabinetOf(seats['Kara Lind']).querySelectorAll('button'), []);
  const bill = cabinetOf(seats['Ilse Varg']).querySelector('li.rl-cab-item');
  assert.deepEqual(bill.querySelectorAll('button').map(words), ['Amend', 'Force decision', 'Hold back', 'Schedule', 'Vote']);
});

test('a verb on a list the act route takes no kind for draws no control, so none is dead', () => {
  const rv = structuredClone(ilse());
  rv.cabinet.programs = { available: true, items: [{ ...billOf(rv), id: 'p-1', label: 'A program' }] };
  const li = cabinetOf(rv).querySelector('.rl-cab-list[data-list="programs"] li.rl-cab-item');
  assert.deepEqual(li.querySelectorAll('button'), []);
});

test('a list the seat does not read draws no control even when the response carries verbs in it', () => {
  const rv = seats['Rolf Lind'];
  const held = { available: false, items: seats['Ilse Varg'].cabinet.questions.items };
  assert.deepEqual(cabinetOf({ ...rv, cabinet: { ...rv.cabinet, questions: held } }).querySelectorAll('button'), []);
});

// --- rule 3: empty, shut, unread and unreadable -------------------------------------------------

test('an empty list, a shut one, one not read yet and one that could not be read each say so', () => {
  const texts = [cap.CABINET_EMPTY, cap.CABINET_SHUT, cap.CABINET_UNREAD, cap.CABINET_BAD];
  assert.equal(new Set(texts).size, 4);
  const rv = seats['Ulf Sand'];
  const el = cabinetOf(rv);
  assert.equal(words(listOf(el, 'delegations').querySelector('.rl-cab-none')), cap.CABINET_EMPTY);
  assert.equal(words(listOf(el, 'groups').querySelector('.rl-cab-none')), cap.CABINET_SHUT);
  const { groups, ...rest } = rv.cabinet;
  const unread = cabinetOf({ ...rv, cabinet: rest });
  assert.equal(words(listOf(unread, 'groups').querySelector('.rl-cab-none')), cap.CABINET_UNREAD);
  const bad = cabinetOf({ ...rv, cabinet: { ...rv.cabinet, groups: { available: true, items: 'x' } } });
  assert.equal(words(listOf(bad, 'groups').querySelector('.rl-cab-none')), cap.CABINET_BAD);
});

test('a shut list draws its one line and nothing of what it holds', () => {
  const rv = seats['Rolf Lind'];
  const held = seats['Ilse Varg'].cabinet.groups.items;
  const forged = { ...rv, cabinet: { ...rv.cabinet, groups: { available: false, items: held } } };
  for (const seat of [rv, forged]) {
    const list = listOf(cabinetOf(seat), 'groups');
    assert.deepEqual(list.children.map(words), ['Groups', cap.CABINET_SHUT]);
    assert.doesNotMatch(words(list), /\d/);
  }
});

// --- rule 4: an office added by data alone, and no post's name ----------------------------------

test('an office added by world data alone is drawn on the same tree', () => {
  const el = cabinetOf(seats['Pia Holm']);
  assert.deepEqual(el.querySelectorAll('.rl-cab-list').map((l) => l.getAttribute('data-list')), ORDER);
  assert.equal(listOf(el, 'groups').querySelectorAll('li.rl-cab-item').length, 4);
});

test('no post and no person is named on the cabinet board', () => {
  const names = new Set();
  for (const [person, rv] of Object.entries(seats)) {
    names.add(person);
    if (rv.posts?.post?.name) names.add(rv.posts.post.name);
    for (const n of rv.posts?.moved_by ?? []) names.add(n);
    for (const m of rv.posts?.moves ?? []) names.add(m.office);
  }
  for (const [person, rv] of Object.entries(seats)) {
    const text = words(cabinetOf(rv));
    for (const n of names) assert.ok(!text.includes(n), `${person}'s board names ${n}`);
  }
});

// --- the board before the cabinet, and the switch -----------------------------------------------

test('a response with no cabinet draws the board as it did, with no cabinet', () => {
  assert.equal(old.cabinet, undefined);
  assert.equal(cabinetOf(old), null);
  assert.equal(cap.hasCapital(old), cap.capitalQuestions(old).length > 0);
});

test('a seat with a cabinet and no question of its capital has the board to switch to', () => {
  for (const [name, rv] of Object.entries(seats)) assert.equal(cap.hasCapital(rv), true, name);
  const ulf = seats['Ulf Sand'];
  assert.equal(cap.capitalQuestions(ulf).length, 0);
  const { cabinet, ...none } = ulf;
  assert.equal(cap.hasCapital(none), false);
});

// --- rules 5 and 6: acting on an item -----------------------------------------------------------

// The server's own words (src/revisionist/engine/web/cabinet_api.py RECEIVED and REFUSED).
const RECEIPT = 'Sealed for the round of 7 April 1900.';
const REFUSED = 'That cannot be done now.';

/** The Capital board of `rv` on board state `state`, its cabinet acts kept in `sent` for `reply` to answer. */
function acting(rv, state = {}) {
  installDom();
  const sent = [];
  const el = cap.capitalBoard(rv, state, { cabinetAct: (body, settle) => sent.push({ body, settle }) });
  document.body.append(el);
  const item = (label) => el.querySelectorAll('li.rl-cab-item').find((li) => words(li.querySelector('.rl-cap-pname')) === label);
  const verb = (label, v) => item(label).querySelector(`button.rl-cab-verb[data-verb="${v}"]`);
  const key = (k) => el.querySelector(`[data-key="${k}"]`);
  return { el, sent, item, verb, key, state };
}

const ilse = () => seats['Ilse Varg'];
const BILL = 'The army bill';
const billOf = (rv) => rv.cabinet.questions.items[0];

test('a verb opens its panel in the item: the thing, the verb, its due day and the sealed round', () => {
  const b = acting(ilse());
  assert.equal(b.item(BILL).querySelector('.rl-cab-panel'), null);
  b.verb(BILL, 'vote').click();
  const panel = b.item(BILL).querySelector('.rl-cab-panel');
  assert.ok(panel);
  assert.match(words(panel), /Vote: The army bill/);
  assert.match(words(panel), /Due 6 April 1900\./);
  assert.match(words(panel), new RegExp(cap.CABINET_ROUND));
  assert.equal(b.verb(BILL, 'vote').getAttribute('aria-expanded'), 'true');
  assert.deepEqual(panel.querySelectorAll('button').map(words), ['For', 'Against', cap.CABINET_SEAL, cap.CABINET_NOT_NOW]);
  b.key('cab-cancel').click();
  assert.equal(b.item(BILL).querySelector('.rl-cab-panel'), null);
  assert.equal(b.state.cab, null);
});

test('only the verbs that take a choice or words ask for them', () => {
  for (const [v, field] of [['vote', 'choice'], ['force_decision', null], ['hold_back', null], ['schedule', null], ['amend', 'words']]) {
    const b = acting(ilse());
    b.verb(BILL, v).click();
    const panel = b.item(BILL).querySelector('.rl-cab-panel');
    assert.equal(panel.querySelector('.rl-cab-choice') !== null, field === 'choice', v);
    assert.equal(panel.querySelector('textarea') !== null, field === 'words', v);
  }
});

test('sealing posts the server id, kind and verb with a request id, and shows nothing done before the receipt', () => {
  const b = acting(ilse());
  b.verb(BILL, 'vote').click();
  b.key('cab-seal').click();
  assert.equal(b.sent.length, 0, 'a vote with no choice is not sent');
  assert.equal(words(b.item(BILL).querySelector('.rl-cab-need')), cap.CABINET_NEED_CHOICE);
  b.key('cab-choice:against').click();
  b.key('cab-seal').click();
  assert.equal(b.sent.length, 1);
  const { body } = b.sent[0];
  assert.deepEqual(Object.keys(body).sort(), ['object_id', 'object_kind', 'params', 'request_id', 'verb']);
  assert.equal(body.object_kind, 'question');
  assert.equal(body.object_id, billOf(ilse()).id);
  assert.equal(body.verb, 'vote');
  assert.deepEqual(body.params, { choice: false });
  assert.match(body.request_id, /^[A-Za-z0-9_-]{1,40}$/);
  // sent, not answered: the draft stands and nothing says it is done
  assert.ok(b.item(BILL).querySelector('.rl-cab-panel'));
  assert.equal(b.item(BILL).querySelector('.rl-cab-sealed'), null);
  assert.doesNotMatch(words(b.el), /Sealed for/);
  b.sent[0].settle({ reply: RECEIPT, refused: false });
  assert.equal(b.item(BILL).querySelector('.rl-cab-panel'), null);
  assert.equal(words(b.item(BILL).querySelector('.rl-cab-sealed')), `Vote: ${RECEIPT}`);
});

test('an amendment is sent with its words, and none is sent without them', () => {
  const b = acting(ilse());
  b.verb(BILL, 'amend').click();
  const box = b.item(BILL).querySelector('textarea');
  assert.equal(box.getAttribute('maxlength'), '300');
  b.key('cab-seal').click();
  assert.equal(b.sent.length, 0);
  assert.equal(words(b.item(BILL).querySelector('.rl-cab-need')), cap.CABINET_NEED_WORDS);
  box.value = '  Half the sum, in two years.  ';
  fire(box, 'input');
  b.key('cab-seal').click();
  assert.deepEqual(b.sent[0].body.params, { words: 'Half the sum, in two years.' });
  assert.equal(b.sent[0].body.verb, 'amend');
});

test('a verb that takes nothing is sent with no params', () => {
  const b = acting(ilse());
  b.verb(BILL, 'hold_back').click();
  b.key('cab-seal').click();
  assert.deepEqual(b.sent[0].body.params, {});
});

test('a refusal keeps the draft and shows the reply as it came, whatever it says', () => {
  for (const reply of [REFUSED, 'Any other words the server sends.']) {
    const b = acting(ilse());
    b.verb(BILL, 'schedule').click();
    b.key('cab-seal').click();
    b.sent[0].settle({ reply, refused: true });
    const panel = b.item(BILL).querySelector('.rl-cab-panel');
    assert.ok(panel, 'the draft stays');
    assert.equal(words(panel.querySelector('.rl-cab-refused')), reply);
    assert.equal(b.item(BILL).querySelector('.rl-cab-sealed'), null);
  }
});

test('a repeat of an unanswered or refused act sends the same request id, and the next act a new one', () => {
  const b = acting(ilse());
  b.verb(BILL, 'schedule').click();
  b.key('cab-seal').click();
  b.key('cab-seal').click(); // no answer yet
  b.sent[1].settle({ reply: REFUSED, refused: true });
  b.key('cab-seal').click();
  const ids = b.sent.map((s) => s.body.request_id);
  assert.equal(new Set(ids).size, 1, 'one act, one request id');
  b.sent[2].settle({ reply: RECEIPT, refused: false });
  b.verb(BILL, 'schedule').click();
  b.key('cab-seal').click();
  assert.notEqual(b.sent[3].body.request_id, ids[0]);
});

test('an answer to a draft the seat has since closed changes nothing on the board', () => {
  const b = acting(ilse());
  b.verb(BILL, 'schedule').click();
  b.key('cab-seal').click();
  b.key('cab-cancel').click();
  b.sent[0].settle({ reply: RECEIPT, refused: false });
  assert.equal(b.item(BILL).querySelector('.rl-cab-sealed'), null);
  assert.equal(b.item(BILL).querySelector('.rl-cab-panel'), null);
});

test('a draft whose verb the server no longer sends is gone, and so is its control', () => {
  const state = {};
  acting(ilse(), state).verb(BILL, 'vote').click();
  assert.equal(state.cab.verb, 'vote');
  const rv = structuredClone(ilse());
  billOf(rv).actions = ['amend'];
  const b = acting(rv, state);
  assert.equal(b.item(BILL).querySelector('.rl-cab-panel'), null);
  assert.equal(b.verb(BILL, 'vote'), null);
  assert.equal(state.cab, null);
});

test('the keyboard goes to the panel on open and back to the verb on Not now', () => {
  const b = acting(ilse());
  b.verb(BILL, 'vote').click();
  assert.equal(document.activeElement, b.key('cab-choice:for'));
  b.key('cab-cancel').click();
  assert.equal(document.activeElement, b.verb(BILL, 'vote'));
  b.verb(BILL, 'hold_back').click();
  assert.equal(document.activeElement, b.key('cab-seal'));
});

// --- rule 7: one seat's board state -------------------------------------------------------------

test('the board state is kept for one seat and starts clean for another', () => {
  const kept = cap.seatState(null, 'Ilse Varg');
  assert.deepEqual(kept, { seat: 'Ilse Varg' });
  const b = acting(ilse(), kept);
  b.verb(BILL, 'schedule').click();
  b.key('cab-seal').click();
  b.sent[0].settle({ reply: RECEIPT, refused: false });
  b.verb(BILL, 'vote').click();
  assert.equal(cap.seatState(kept, 'Ilse Varg'), kept);
  const next = cap.seatState(kept, 'Ulf Sand');
  assert.deepEqual(next, { seat: 'Ulf Sand' });
  // the same object handed back to the first seat's board after another seat drew nothing of it
  const again = acting(ilse(), cap.seatState(next, 'Ilse Varg'));
  assert.equal(again.item(BILL).querySelector('.rl-cab-sealed'), null);
  assert.equal(again.item(BILL).querySelector('.rl-cab-panel'), null);
});

// --- in the room --------------------------------------------------------------------------------

/** The room of game `gameId` on the seat fixture with Ilse Varg's cabinet, for `person`; acts answered by `answer`. */
async function room(person, answer, gameId = `fourth-cabinet-${Math.random()}`) {
  const { api } = await import('../js/api.js');
  const { realismRoom } = await import('../js/views/realism-room.js');
  const { setRoomLayout } = await import('../js/views/realism-sheets.js');
  const doc = installDom();
  setRoomLayout('map');
  const rv = structuredClone(old);
  rv.map = structuredClone(old.territory_map);
  rv.documents = structuredClone(old.listing);
  rv.wake_tick = 1;
  rv.style = 'free';
  rv.battles = [];
  rv.wake = { ...rv.wake, deadline: '2999-01-01T00:00:00+00:00', you_committed: false, humans: 1, committed: 0 };
  rv.cabinet = structuredClone(ilse().cabinet);
  const sent = [];
  api.realism = async (action, body) => { sent.push([action, body]); return answer(action, body); };
  api.catchup = async () => ({});
  api.game = async () => ({ reply: '', leaders: [] });
  const game = { id: gameId, name: 'Norra', ruleset: 'realism', phase: 'play', host: true, view: { realism: rv, seat: { name: person } } };
  const ctx = { me: { account: { handle: 'josh' }, game }, refresh: async () => doc.body.replaceChildren(realismRoom(ctx)), go: () => {}, signOut: () => {} };
  const root = realismRoom(ctx);
  Object.getPrototypeOf(root).scrollIntoView ??= function scrollIntoView() {};
  doc.body.append(root);
  fire(doc.body.querySelector('[data-board="capital"]'), 'click');
  const item = () => doc.body.querySelectorAll('li.rl-cab-item').find((li) => words(li.querySelector('.rl-cap-pname')) === BILL);
  return { doc, sent, item, ctx };
}

const settled = () => new Promise((r) => setTimeout(r, 0));

test('in the room an act goes out as cabinet-act, and the receipt stands on the item after the room is read again', async () => {
  const r = await room('Ilse Varg', () => ({ reply: RECEIPT, refused: false }));
  fire(r.item().querySelector('button[data-verb="schedule"]'), 'click');
  fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  const [action, body] = r.sent.find(([a]) => a === 'cabinet-act');
  assert.equal(action, 'cabinet-act');
  assert.deepEqual({ ...body, request_id: 'x' }, { object_kind: 'question', object_id: billOf(ilse()).id, verb: 'schedule', params: {}, request_id: 'x' });
  assert.equal(words(r.item().querySelector('.rl-cab-sealed')), `Schedule: ${RECEIPT}`);
  assert.equal(r.item().querySelector('.rl-cab-panel'), null);
});

test('in the room a refusal keeps the draft with the server reply, and the repeat is the same act', async () => {
  const r = await room('Ilse Varg', () => ({ reply: REFUSED, refused: true }));
  fire(r.item().querySelector('button[data-verb="hold_back"]'), 'click');
  fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  assert.equal(words(r.item().querySelector('.rl-cab-refused')), REFUSED);
  fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  const ids = r.sent.filter(([a]) => a === 'cabinet-act').map(([, b]) => b.request_id);
  assert.equal(ids.length, 2);
  assert.equal(ids[0], ids[1]);
});

const flushed = async () => { for (let i = 0; i < 50; i += 1) await Promise.resolve(); };

test('in the room the receipt is also the status line\'s success notice, gone after five seconds', async () => {
  const { NOTICE_MS } = await import('../js/views/realism-room.js');
  const r = await room('Ilse Varg', () => ({ reply: RECEIPT, refused: false }));
  mock.timers.enable({ apis: ['setTimeout'] });
  try {
    fire(r.item().querySelector('button[data-verb="schedule"]'), 'click');
    fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
    await flushed();
    const status = () => r.doc.body.querySelector('.rl-status');
    assert.ok(status().classList.contains('said'), 'mutant: no success notice for a sealed act');
    assert.match(words(status()), new RegExp(RECEIPT.replace('.', '\\.')));
    mock.timers.tick(NOTICE_MS - 1);
    assert.match(words(status()), new RegExp(RECEIPT.replace('.', '\\.')), 'still there just before five seconds');
    mock.timers.tick(1);
    assert.ok(!status().classList.contains('said'), 'gone at five seconds');
    assert.equal(words(r.item().querySelector('.rl-cab-sealed')), `Schedule: ${RECEIPT}`, 'the receipt stays on the item');
  } finally {
    mock.timers.reset();
  }
});

test('in the room a refused act puts no success notice on the status line', async () => {
  const r = await room('Ilse Varg', () => ({ reply: REFUSED, refused: true }));
  fire(r.item().querySelector('button[data-verb="hold_back"]'), 'click');
  fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  assert.ok(!r.doc.body.querySelector('.rl-status').classList.contains('said'), 'mutant: a refusal shown as success');
});

test('a call that fails keeps the draft and its request id, and shows no receipt', async () => {
  const r = await room('Ilse Varg', () => { throw new Error('The server could not be reached.'); });
  fire(r.item().querySelector('button[data-verb="schedule"]'), 'click');
  fire(r.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  assert.ok(r.item().querySelector('.rl-cab-panel'));
  assert.equal(r.item().querySelector('.rl-cab-sealed'), null);
});

test('in the same game the next seat starts clean: no draft and no receipt of the seat before', async () => {
  const id = `fourth-cabinet-${Math.random()}`;
  const answer = () => ({ reply: RECEIPT, refused: false });
  const first = await room('Ilse Varg', answer, id);
  fire(first.item().querySelector('button[data-verb="schedule"]'), 'click');
  fire(first.doc.body.querySelector('button[data-key="cab-seal"]'), 'click');
  await settled();
  fire(first.item().querySelector('button[data-verb="vote"]'), 'click');
  const next = await room('Ulf Sand', answer, id);
  assert.equal(next.item().querySelector('.rl-cab-sealed'), null, 'mutant: one seat\'s receipt drawn for the next');
  assert.equal(next.item().querySelector('.rl-cab-panel'), null, 'mutant: one seat\'s draft drawn for the next');
  const back = await room('Ilse Varg', answer, id);
  assert.equal(back.item().querySelector('.rl-cab-sealed'), null, 'a seat change starts the board again, receipts too');
});

test('at phone width the act panel keeps to one column and its words wrap', () => {
  const css = readFileSync(new URL('../css/fourth-room.css', import.meta.url), 'utf8');
  assert.match(css, /\.rl-cab-verbs[^{]*\{[^}]*flex-wrap:\s*wrap/);
  assert.match(css, /\.rl-cab-panel[^{]*\{[^}]*overflow-wrap:\s*anywhere/);
  const phone = css.slice(css.indexOf('@media (max-width: 767px)'));
  assert.ok(css.includes('@media (max-width: 767px)'), 'the board has a phone block');
  assert.match(phone, /\.rl-cab-choice[^{]*\{[^}]*flex-direction:\s*column/);
});
