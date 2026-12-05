// Compact order forms: a one-choice enum is a fixed value, not a selector; a real choice stays a
// selector; the submitted value is the key, never the label; the place picker still reads the
// fixed force. Run: node --test web/test/
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { fire, installDom, words } from './dom-fake.js';

installDom();
const { standardForms } = await import('../js/views/realism-forms.js');

const WEB = fileURLToPath(new URL('..', import.meta.url));
const read = (f) => readFileSync(join(WEB, f), 'utf8');
const fixture = JSON.parse(read('test/fixtures/realism-seat.json'));
const fleetLever = fixture.desk.levers.find((l) => l.name === 'move_fleet');
const SOLE = { value: 'soviet_pacific_fleet', label: 'The Soviet Pacific Fleet' };
const KING = [
  { value: 'us_atlantic_fleet', label: 'The Atlantic Fleet' },
  { value: 'atlantic_fleet_carriers', label: 'The Atlantic Fleet carriers' },
];

/** The fixture's fleet form with `choices` as its force choices; `places` as its destinations. */
function lever(choices, places = null) {
  const l = structuredClone(fleetLever);
  l.params.find((p) => p.name === 'force').choices = choices;
  const to = l.params.find((p) => p.name === 'to');
  if (places) to.places = places;
  for (const p of to.places) {
    p.days = Object.fromEntries(choices.map((c) => [c.value, 3]));
    p.reach = Object.fromEntries(choices.map((c) => [c.value, { tier: 'sustained', base: p.value, reason: null }]));
  }
  return l;
}

function draw(l) {
  const filed = [];
  const forms = standardForms({ ...fixture.desk, levers: [l] }, { onSubmit: (v) => filed.push(v), entities: [] });
  return { item: forms.querySelector('.rl-instrument'), filed };
}

const submit = (item) => {
  const form = item.querySelector('form');
  const query = form.querySelector.bind(form);
  form.querySelector = (s) => (s.startsWith('#') ? form.querySelectorAll('[id]').find((e) => e.id === s.slice(1)) ?? null : query(s));
  fire(form, 'submit');
};

test('a one-choice force is a fixed value with no selector', () => {
  const { item } = draw(lever([SOLE]));
  assert.equal(item.querySelector('select[name="force"]'), null);
  const fixed = item.querySelector('.rl-fixed');
  assert.ok(fixed, 'a fixed value');
  assert.match(words(fixed), /The Soviet Pacific Fleet/);
});

test('a one-choice force is submitted by its key, not its label', () => {
  const { item, filed } = draw(lever([SOLE]));
  const to = item.querySelector('input[name="to"]');
  to.value = 'norfolk';
  submit(item);
  assert.equal(filed.length, 1);
  assert.equal(filed[0].params.force, SOLE.value);
});

test('the place picker reads the fixed force: days show with no pick', () => {
  const { item } = draw(lever([SOLE]));
  assert.equal(item.querySelector('.rl-places-hint'), null);
  const days = item.querySelectorAll('.rl-place-days');
  assert.ok(days.length > 0);
  assert.ok(words(days[0]).length > 0);
});

test('a two-choice force stays a selector with both choices', () => {
  const { item } = draw(lever(KING));
  const select = item.querySelector('select[name="force"]');
  assert.ok(select, 'a selector');
  const values = select.querySelectorAll('option').map((o) => o.value).filter(Boolean);
  assert.deepEqual(values, KING.map((c) => c.value));
  assert.equal(item.querySelector('.rl-fixed'), null);
});

test('a two-choice force submits the key of the choice, not its label', () => {
  const { item, filed } = draw(lever(KING));
  const select = item.querySelector('select[name="force"]');
  select.value = KING[1].value;
  fire(select, 'change');
  const r = item.querySelectorAll('.rl-places input[type="radio"]').find((x) => x.value === 'norfolk');
  r.checked = true;
  fire(r, 'change');
  submit(item);
  assert.equal(filed[0].params.force, 'atlantic_fleet_carriers');
  assert.notEqual(filed[0].params.force, KING[1].label);
});

test('a one-shortcut destination with many places is not a singleton', () => {
  const l = lever(KING);
  const to = l.params.find((p) => p.name === 'to');
  to.choices = [to.choices[0]];
  const { item } = draw(l);
  assert.ok(item.querySelectorAll('.rl-places input[type="radio"]').length > 1);
  assert.equal(item.querySelector('.rl-fixed'), null);
});

test('a one-choice param that is not the force is also fixed and still submitted', () => {
  const l = structuredClone(fixture.desk.levers.find((x) => x.params.some((p) => p.name === 'intel')));
  const intel = l.params.find((p) => p.name === 'intel');
  assert.equal(intel.choices.length, 1);
  const { item } = draw(l);
  assert.equal(item.querySelector('select[name="intel"]'), null);
  assert.ok(item.querySelector('.rl-fixed'));
});

test('the fixed value wraps at phone width and takes only token colours', () => {
  const css = read('css/fourth-room.css');
  const rule = /\.rl-fixed\s*\{[^}]*\}/.exec(css)?.[0] ?? '';
  assert.match(rule, /overflow-wrap:\s*anywhere|word-break/);
  assert.match(rule, /min-width:\s*0/);
  assert.doesNotMatch(rule, /#[0-9a-fA-F]{3,8}\b/);
});
