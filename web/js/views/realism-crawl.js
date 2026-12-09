// The opening crawl (split out of realism-intro.js): the scene-setting paragraphs, typed
// out letter by letter while the host's Begin runs and to every other player on first
// entry, and the phrases that say what Begin is doing. After Begin the seat's own opening
// paragraphs join the crawl (`extendCrawl`).

import { h } from '../dom.js';
import { fadeIn, motionMs, reducedMotion, timers } from '../motion.js';

const CRAWL_MAX = 3;

const lines = (xs) => (Array.isArray(xs) ? xs.filter((x) => typeof x === 'string' && x.trim()).map((x) => x.trim()) : []);

/** The setting's crawl paragraphs: trimmed, empty ones dropped, at most three. */
export function crawlParagraphs(setting) {
  return lines(setting?.crawl).slice(0, CRAWL_MAX);
}

/**
 * Opening paragraphs `list` (the server's `opening_paragraphs`): trimmed, empty ones dropped, at
 * most three; `fallback` when none is left.
 */
export function openingParagraphs(list, fallback = []) {
  const found = lines(list).slice(0, CRAWL_MAX);
  return found.length ? found : fallback;
}

// The typing pace, from the room's motion sheet. [proposed] until Josh has read a crawl at this pace.
export const CHARS_PER_SECOND = 1000 / motionMs('crawl-char');
export const PAUSE_MS = motionMs('crawl-pause');

const realTimers = timers;

// A paragraph is three spans: the whole text for a screen reader, then the typed part and
// the part still to type, both hidden from it. The part still to type keeps its place unseen,
// so lines do not reflow and nothing below moves while the text comes in. `cls` names the
// spans (`<cls>-said`, `<cls>-typed`, `<cls>-untyped`): the crawl's, or the wake narrative's.
export function typedParagraph(text, whole, cls = 'rl-intro') {
  const typed = h('span', { class: `${cls}-typed`, 'aria-hidden': 'true' }, whole ? text : '');
  const rest = h('span', { class: `${cls}-untyped`, 'aria-hidden': 'true' }, whole ? '' : text);
  const el = h('p', {}, h('span', { class: `${cls}-said sr-only` }, text), typed, rest);
  return { el, chars: [...text], typed, rest };
}

const paragraph = (text, whole) => typedParagraph(text, whole);

/**
 * Types each paragraph of `paras` (`typedParagraph`s) a character per timer, `charMs` apart
 * (the crawl's pace by default), with `pauseMs` between paragraphs; one timer is out at a time,
 * set through `timers`. `at` ({ i, n }: the paragraph and the characters of it typed) is where
 * typing stands and is kept up to date, so a sheet drawn again goes on from there. Before each
 * step `hold()` may answer 'stop' (nothing more is typed) or 'wait' (ask again after a pause).
 * `skip()` finishes the paragraph being typed and starts the pause; `all()` shows every
 * paragraph whole at once; `stop()` drops the pending timer; `add(more)` types `more` after
 * the rest. `onEnd()` is called once the last paragraph is whole.
 */
export function typist(paras, timers, { charMs = 1000 / CHARS_PER_SECOND, pauseMs = PAUSE_MS, at = { i: 0, n: 0 }, hold, onEnd } = {}) {
  let timer = null;
  let typing = at.n > 0;
  const later = (fn, ms) => {
    timer = timers.set(() => {
      timer = null;
      const held = hold?.();
      if (held === 'stop') return;
      if (held === 'wait') later(fn, pauseMs);
      else fn();
    }, ms);
  };
  const stop = () => {
    if (timer !== null) timers.clear(timer);
    timer = null;
  };
  const show = (p, n) => {
    p.typed.textContent = p.chars.slice(0, n).join('');
    p.rest.textContent = p.chars.slice(n).join('');
  };
  const next = () => {
    typing = false;
    at.i += 1;
    at.n = 0;
    if (at.i < paras.length) later(type, pauseMs);
    else onEnd?.();
  };
  function type() {
    typing = true;
    at.n += 1;
    show(paras[at.i], at.n);
    if (at.n < paras[at.i].chars.length) later(type, charMs);
    else next();
  }
  const skip = () => {
    if (!typing) return;
    stop();
    at.n = paras[at.i].chars.length;
    show(paras[at.i], at.n);
    next();
  };
  const all = () => {
    const left = at.i < paras.length;
    stop();
    typing = false;
    for (const p of paras) show(p, p.chars.length);
    at.i = paras.length;
    at.n = 0;
    if (left) onEnd?.();
  };
  const add = (more) => {
    const idle = at.i >= paras.length && timer === null;
    paras.push(...more);
    if (idle && more.length) later(type, pauseMs);
  };
  paras.forEach((p, k) => {
    if (k < at.i) show(p, p.chars.length);
    else if (k === at.i) show(p, at.n);
  });
  if (at.i < paras.length) later(type, charMs);
  return { skip, all, stop, add };
}

// Each open crawl's typist, for `extendCrawl`.
const typists = new WeakMap();

const SKIP_KEYS = new Set(['Enter', ' ']);

/**
 * `<dialog class="rl-intro" aria-labelledby="rl-intro-title">`: an h2 `title` (the game's
 * name), the paragraphs inside `.rl-intro-crawl`, a `p.rl-intro-status[role=status]` the
 * caller writes progress into, and a "Continue" button. Continue, and the dialog's `cancel`
 * (Esc), call `onDone()` once, and only once the dialog is ready: `ready: false` holds both
 * until `markReady(dialog)`. Each paragraph types itself out after the one before it; a
 * click, Enter or Space finishes the paragraph being typed and does not touch Continue.
 * Closing the dialog stops the typing. Under reduced motion every paragraph is whole at once
 * and no timer is set. `timers` is `{ set(fn, ms), clear(id) }`, the page's timers by default.
 */
export function introCrawl({ title, paragraphs = [], ready = true, onDone, timers = realTimers } = {}) {
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    onDone?.();
  };
  const still = reducedMotion();
  const paras = paragraphs.map((text) => paragraph(text, still));
  const typing = still ? null : typist(paras, timers);
  const dialog = h('dialog', {
    class: 'rl-intro',
    'aria-labelledby': 'rl-intro-title',
    'data-ready': ready ? '' : undefined,
    oncancel: (e) => {
      e.preventDefault();
      if (dialog.hasAttribute('data-ready')) finish();
    },
    onclose: () => typing?.stop(),
    onclick: () => typing?.skip(),
    onkeydown: (e) => {
      if (SKIP_KEYS.has(e.key)) typing?.skip();
    },
  },
    h('h2', { id: 'rl-intro-title' }, title ?? ''),
    h('div', { class: 'rl-intro-crawl' }, paras.map((p) => p.el)),
    h('p', { class: 'rl-intro-status', role: 'status', 'aria-live': 'polite' }),
    h('button', { type: 'button', class: 'rl-intro-continue', disabled: !ready, onclick: finish }, 'Continue'));
  if (typing) typists.set(dialog, typing);
  return dialog;
}

/**
 * Adds `paragraphs` the crawl `dialog` does not already hold to its end: each fades in and types
 * after the ones before it (whole at once under reduced motion). Answers how many were added.
 */
export function extendCrawl(dialog, paragraphs) {
  const box = dialog?.querySelector('.rl-intro-crawl');
  if (!box) return 0;
  const held = new Set([...box.querySelectorAll('.rl-intro-said')].map((s) => s.textContent));
  const typing = typists.get(dialog);
  const added = lines(paragraphs).filter((t) => !held.has(t)).map((t) => paragraph(t, !typing));
  for (const p of added) {
    box.append(p.el);
    fadeIn(p.el);
  }
  typing?.add(added);
  return added.length;
}

/** Begin has finished: enable Continue, say so in the status line, and drop the phrases. */
export function markReady(dialog, text = 'Ready. Continue when you are.') {
  if (!dialog) return;
  dialog.setAttribute('data-ready', '');
  const cont = dialog.querySelector('.rl-intro-continue');
  if (cont) cont.disabled = false;
  dialog.querySelector('.rl-intro-status')?.replaceChildren(text);
  dialog.querySelector('.rl-intro-phrases')?.remove();
  cont?.focus();
}

/** The phrases shown while Begin runs, one at a time in the stylesheet. */
export const BEGIN_PHRASES = Object.freeze([
  'Drawing up the opening papers.',
  'Seating the cabinet and the staff.',
  'Setting the calendar.',
  "Sorting the first day's in-tray.",
  'Briefing your aide.',
  'Opening the first day.',
]);

/** A list of `phrases` (the Begin phrases by default), hidden from screen readers. */
export function beginStatus(phrases = BEGIN_PHRASES) {
  return h('ul', { class: 'rl-intro-phrases', 'aria-hidden': 'true' },
    phrases.map((p) => h('li', {}, p)));
}
