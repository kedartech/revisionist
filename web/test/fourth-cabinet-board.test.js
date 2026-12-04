// The cabinet board, one test or more per rule, on the served responses of a real compiled test
// world (fixtures/fourth-cabinet.json, written by tests/test_fourth_cabinet_board_fixture.py):
// four cabinet seats, two offices added by world data alone, a seat that holds no office and a
// seat of another nation. 1. every seat's cabinet is drawn by one component tree from its own
// lists, in the server's order, each item with its label, standing and due day; 2. no action is
// drawn: the verbs the server permits are words, not controls, and only the verbs it sent; 3. a
// list that is empty, one the seat's office does not read, one not yet read and one that could
// not be read each say so in their own words, and a shut list tells nothing of what it holds;
// 4. an office added by data alone is drawn on the same tree, and no post's name is drawn. Also:
// a response with no cabinet draws the board as before, and a cabinet alone opens the board.
// Mutants: a seat's office widens what is drawn; a verb drawn as a control, or one the server did
// not send; a count drawn for a shut list; a post's name in the board.
// Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { installDom, words } from './dom-fake.js';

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

// --- rule 2: no action --------------------------------------------------------------------------

test('no cabinet item is a control, and its verbs are only those the server permits', () => {
  for (const [name, rv] of Object.entries(seats)) {
    const el = cabinetOf(rv);
    assert.deepEqual(el.querySelectorAll('button'), [], name);
    assert.deepEqual(el.querySelectorAll('a'), [], name);
    assert.deepEqual(el.querySelectorAll('[tabindex]'), [], name);
    assert.deepEqual(el.querySelectorAll('[onclick]'), [], name);
    for (const list of ORDER) {
      const items = rv.cabinet[list].available ? rv.cabinet[list].items : [];
      listOf(el, list).querySelectorAll('li.rl-cab-item').forEach((li, i) => {
        const verbs = li.querySelector('.rl-cab-verbs');
        if (!items[i].actions.length) return assert.equal(verbs, null, `${name} ${items[i].label}`);
        assert.equal(words(verbs), `Open to you: ${items[i].actions.map((v) => v.replace(/_/g, ' ')).join(', ')}`);
      });
    }
  }
  assert.equal(cabinetOf(seats['Kara Lind']).querySelector('.rl-cab-verbs'), null);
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
