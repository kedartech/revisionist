// The wake's narrative: the news every seat reads, then the seat's own account under its own
// heading, in one sheet that types itself the way the opening's crawl does. The server sends it
// on a catch-up page as `narrative` ({ news, account }, each { text, sources } or null) when the
// game writes one; a wake with none keeps the What happened window (realism-happened.js). Text
// goes in through h(), never as markup; the typing's timers come from web/js/motion.js.

import { h } from '../dom.js';
import { motionMs, reducedMotion, timers as pageTimers } from '../motion.js';
import { typedParagraph, typist } from './realism-crawl.js';

export const CHARS_PER_SECOND = 1000 / motionMs('wake-char');
export const PAUSE_MS = motionMs('wake-pause');
export const TITLE = 'What happened';
export const NEWS_HEAD = 'The news';
export const OWN_HEAD = 'Your own account';
export const SKIP_LABEL = 'Show all';

// a sheet built but never put in the page stops asking after this many pauses (two minutes)
const MAX_WAITS = 200;

/** The paragraphs of one block: its text split on blank lines, each trimmed, none empty. */
const paragraphsOf = (block) => (typeof block?.text === 'string'
  ? block.text.split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean)
  : []);

/**
 * The narrative on catch-up page `page` as `{ news, account }`, each a list of paragraphs; null
 * when the page has none, or when neither part has a word (the window is then the fallback).
 */
export function wakeNarrative(page) {
  const told = page?.narrative;
  if (!told || typeof told !== 'object') return null;
  const news = paragraphsOf(told.news);
  const account = paragraphsOf(told.account);
  return news.length || account.length ? { news, account } : null;
}

/**
 * The narrative as plain sections, for a page of What you missed: no typing, the news and then
 * the account under its heading. `id` keeps the headings' ids apart from the room's.
 */
export function narrativeBlocks(narrative, id) {
  const part = (cls, head, paras) => (paras.length
    ? h('section', { class: cls, 'aria-labelledby': `${id}-${cls}` },
      h('h4', { id: `${id}-${cls}` }, head), paras.map((p) => h('p', {}, p)))
    : null);
  return [part('rl-wn-news', NEWS_HEAD, narrative.news), part('rl-wn-own', OWN_HEAD, narrative.account)];
}

/**
 * A `<dialog class="rl-wn">` with the news, then the seat's own account under its heading, each
 * paragraph typed at CHARS_PER_SECOND with PAUSE_MS between them. "Show all" gives the whole text
 * at once; "To the desk" calls `onClose()` at any time, typing or not. Under reduced motion every
 * paragraph is whole at once and there is no Show all. `play`, the wake's playback, goes above
 * the buttons. `at` ({ i, n }) is where the typing stands and is kept up to date, so a sheet the
 * room draws again goes on from there. The typing waits while the sheet is not open and stops
 * for good once the sheet has been in the page and is taken out of it, or is closed.
 */
export function narrativeSheet({ narrative, play = null, onClose, timers = pageTimers, at = { i: 0, n: 0 } }) {
  const still = reducedMotion();
  const all = [...narrative.news, ...narrative.account];
  const done = still || at.i >= all.length;
  const paras = all.map((text) => typedParagraph(text, done, 'rl-wn'));
  const news = paras.slice(0, narrative.news.length);
  const own = paras.slice(narrative.news.length);
  const section = (cls, head, ps) => (ps.length
    ? h('section', { class: cls, 'aria-labelledby': `${cls}-title` },
      h('h3', { id: `${cls}-title` }, head), ps.map((p) => p.el))
    : null);
  let type = null;
  const skip = done ? null : h('button', { type: 'button', class: 'rl-wn-skip', onclick: () => type?.all() }, SKIP_LABEL);
  const desk = h('button', { type: 'button', class: 'rl-wn-desk', onclick: () => { type?.stop(); onClose(); } }, 'To the desk');
  const d = h('dialog', { class: 'rl-wn', 'aria-labelledby': 'rl-wn-title' },
    h('h2', { id: 'rl-wn-title' }, TITLE),
    section('rl-wn-news', NEWS_HEAD, news),
    section('rl-wn-own', OWN_HEAD, own),
    play,
    h('div', { class: 'rl-wn-actions' },
      skip,
      desk));
  if (done) return d;
  let placed = false;
  let waits = 0;
  const hold = () => {
    if (d.isConnected) placed = true;
    else if (placed || waits >= MAX_WAITS) return 'stop';
    if (d.isConnected && d.open) return undefined;
    waits += 1;
    return 'wait';
  };
  type = typist(paras, timers, {
    charMs: 1000 / CHARS_PER_SECOND,
    pauseMs: PAUSE_MS,
    at,
    hold,
    // Show all goes once nothing is left to show; the focus it had moves on to To the desk
    onEnd: () => {
      const had = globalThis.document?.activeElement === skip;
      skip.setAttribute('hidden', '');
      if (had) desk.focus();
    },
  });
  d.addEventListener('close', () => type.stop());
  return d;
}
