// A realism game choosing its people: the cast as cards that open a dossier, everyone else
// who held power as a searchable table, and the host's invite and Begin. Begin plays the
// opening crawl while the server sets the game up. A ready-made game opens on a nation, a
// path and a person, with the cards behind "Show everyone". After Begin the page fades to
// black and the seat's own opening fades in. Units: realism-castcard.js,
// realism-castlist.js, realism-castdossier.js, realism-crawl.js, realism-intro.js,
// realism-opening.js.

import { api } from '../api.js';
import { h, reply } from '../dom.js';
import { fadeToBlack } from '../motion.js';
import { castLine } from '../realism-rules.js';
import { browserStorage } from '../theme.js';
import { header } from './frame.js';
import { castCard } from './realism-castcard.js';
import { castDossier } from './realism-castdossier.js';
import { alreadyPlayed, castList, figureGroups, searchState } from './realism-castlist.js';
import { beginStatus, crawlParagraphs, extendCrawl, introCrawl, markReady, openingParagraphs } from './realism-crawl.js';
import { markIntro } from './realism-intro.js';
import { openingInto } from './realism-opening.js';

export { alreadyPlayed, figureGroups, searchState };

/** One pick at a time: a redraw gives fresh buttons, so the guard cannot live on a button. */
export function pickLock() {
  const lock = {
    busy: false,
    async run(fn) {
      if (lock.busy) return false;
      lock.busy = true;
      try {
        await fn();
        return true;
      } finally {
        lock.busy = false;
      }
    },
  };
  return lock;
}

const picks = pickLock();

/** Said in the confirm step before a pick. */
export const CONFIRM_NOTE = 'You can change your mind until the host begins the game.';

/** How long the client waits on Begin before it gives up the crawl and says so. */
export const BEGIN_WAIT_MS = 5 * 60 * 1000;
export const BEGIN_SLOW = 'The game is taking longer than usual to begin. Reload the page in a minute to see whether it has.';
/** The opening's status line once Continue is pressed, while the room is drawn under it. */
export const ENTERING = 'Opening your desk…';

/** Pick `name`; the reply goes in `out`. One pick at a time across redraws. */
function pick(out, name, refresh) {
  return picks.run(async () => {
    out.replaceChildren(h('p', { class: 'muted' }, `Drawing up the papers for ${name}…`));
    try {
      const r = await api.newGame('pick', { name });
      out.replaceChildren(reply(r.reply));
      if (!r.refused) await refresh?.();
    } catch (ex) {
      out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
    }
  });
}

/** Give up the person this seat plays; the reply goes in `out`. Shares the pick lock. */
export function release(out, refresh) {
  return picks.run(async () => {
    try {
      const r = await api.newGame('unpick', {});
      out.replaceChildren(reply(r.reply));
      if (!r.refused) await refresh?.();
    } catch (ex) {
      out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
    }
  });
}

/** "Choose someone else", behind one confirm step. `onRelease` runs only on Yes. */
export function releaseControl({ name, onRelease }) {
  const box = h('div', { class: 'release' });
  const ask = () => {
    const yes = h('button', { type: 'button' }, 'Yes, choose again');
    const keep = h('button', { type: 'button', class: 'primary' }, `Keep ${name}`);
    yes.addEventListener('click', () => onRelease());
    keep.addEventListener('click', () => {
      offer();
      box.querySelector('button')?.focus();
    });
    box.replaceChildren(h('p', {}, `Give up ${name} and choose again?`), h('div', { class: 'row' }, keep, yes));
    keep.focus();
  };
  const offer = () => {
    const open = h('button', { type: 'button' }, 'Choose someone else');
    open.addEventListener('click', ask);
    box.replaceChildren(open);
  };
  offer();
  return box;
}

async function issue(out, button) {
  const was = button.textContent;
  button.disabled = true;
  button.textContent = 'Issuing…';
  out.replaceChildren();
  try {
    const r = await api.newGame('invite', {});
    out.replaceChildren(reply(r.reply), r.code ? h('p', { class: 'code' }, h('strong', {}, r.code)) : null);
  } catch (ex) {
    out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
  } finally {
    button.disabled = false;
    button.textContent = was;
  }
}

/** A dossier dialog over `root` for a cast member or a listed figure, removed once closed. */
function openDossier(root, person, { canPlay, out, refresh }) {
  const dialog = castDossier({
    person,
    dossier: person.dossier ?? null,
    canPlay,
    confirmNote: CONFIRM_NOTE,
    onPlay: () => {
      if (dialog.open) dialog.close();
      pick(out, person.name, refresh);
    },
    onClose: () => {
      if (dialog.open) dialog.close();
      dialog.remove();
    },
  });
  root.append(dialog);
  dialog.showModal();
  dialog.scrollTop = 0; // focus lands on Play at the foot; the reader starts at the name
}

export const PLAY_STYLES = [
  { value: 'beginner', label: 'Beginner', line: 'Your aide offers a few ready orders for each matter.' },
  { value: 'guided', label: 'Guided', line: 'Your aide offers a plan for each matter; you write the orders.' },
  { value: 'free', label: 'Free', line: 'You write every order yourself.' },
];

export function playStyle() {
  const out = h('div', { class: 'outcome', role: 'status', 'aria-live': 'polite' });
  const choices = PLAY_STYLES.map((s) => {
    const radio = h('input', { type: 'radio', name: 'play-style', id: `style-${s.value}`, value: s.value, checked: s.value === 'beginner' });
    radio.addEventListener('change', async () => {
      try {
        const r = await api.newGame('style', { style: s.value });
        out.replaceChildren(reply(r.reply));
      } catch (ex) {
        out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
      }
    });
    return h('div', { class: 'style-choice' },
      radio, h('label', { for: `style-${s.value}` }, s.label), h('p', { class: 'hint' }, s.line));
  });
  return h('fieldset', { class: 'play-style' }, h('legend', {}, 'How you play'), choices, out);
}

/** `api.newGame('begin')`, or a rejection with `BEGIN_SLOW` once `BEGIN_WAIT_MS` has passed. */
async function beginOrGiveUp() {
  let timer = null;
  const slow = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error(BEGIN_SLOW)), BEGIN_WAIT_MS);
  });
  try {
    return await Promise.race([api.newGame('begin', {}), slow]);
  } finally {
    clearTimeout(timer);
  }
}

/**
 * The seat's own opening paragraphs, from its own view of `game` once Begin has made it a room
 * (`realism.dossier.opening_paragraphs`); none for a view of another game or a failed read.
 * Reads the seat's view only: no model, and no other seat's text.
 */
async function seatOpening(game) {
  try {
    const me = await api.me();
    if (me?.game?.id !== game.id) return [];
    return openingParagraphs(me.game.view?.realism?.dossier?.opening_paragraphs);
  } catch {
    return [];
  }
}

/**
 * Begin, with the opening over the page while the server works: the page fades to black, and
 * the shared opening paragraph (the setting's crawl where the world has none) fades in. Continue
 * is held until Begin has answered (`ready: false`, then `markReady`); by then the seat's own
 * paragraphs have joined the crawl. A refused, failed or too-slow Begin closes the crawl at once
 * and says why; the crawl never holds a player on a failure. Once Begin succeeds the crawl
 * counts as seen, so the room opens on the player's splash. Continue keeps the crawl over the
 * page until the room has drawn, so the cast never shows between the two.
 */
async function beginWithCrawl(game, out, button, refresh) {
  const paragraphs = openingParagraphs(game.view.setting?.opening_paragraphs, crawlParagraphs(game.view.setting));
  button.disabled = true;
  out.replaceChildren(h('p', { class: 'muted' }, 'Beginning…'), beginStatus());
  let crawl = null;
  let ready = false;
  const closeCrawl = () => {
    if (crawl?.open) crawl.close();
    crawl?.remove();
  };
  const enter = async () => {
    crawl?.querySelector('.rl-intro-status')?.replaceChildren(ENTERING);
    try {
      await refresh?.();
    } catch (ex) {
      out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
    } finally {
      closeCrawl();
    }
  };
  if (paragraphs.length) {
    crawl = introCrawl({
      title: game.name,
      paragraphs,
      ready: false,
      onDone: () => {
        if (ready) enter();
        else closeCrawl();
      },
    });
    document.body.append(crawl);
    crawl.showModal();
    fadeToBlack(crawl, crawl.querySelector('.rl-intro-crawl'));
    const status = crawl.querySelector('.rl-intro-status');
    status?.replaceChildren('Setting up the game…');
    status?.before(beginStatus());
  }
  try {
    const r = await beginOrGiveUp();
    if (r.refused) {
      closeCrawl();
      out.replaceChildren(reply(r.reply));
      return;
    }
    ready = true;
    markIntro(browserStorage(window), game.id, 'crawl');
    if (crawl) extendCrawl(crawl, await seatOpening(game));
    // a browser may close a dialog on a repeated Esc even while its cancel is held
    if (crawl?.isConnected && crawl.open) markReady(crawl);
    else {
      closeCrawl();
      await refresh?.();
    }
  } catch (ex) {
    closeCrawl();
    out.replaceChildren(h('p', { class: 'form-error' }, ex.message));
  } finally {
    button.disabled = false;
  }
}

function hostPanel(game, refresh) {
  const out = h('div', { class: 'outcome', role: 'status', 'aria-live': 'polite' });
  const invite = h('button', { type: 'button' }, 'Invite a player');
  invite.addEventListener('click', () => issue(out, invite));
  const begin = h('button', { type: 'button', class: 'primary', disabled: game.waiting > 0 }, 'Begin the game');
  begin.addEventListener('click', () => {
    if (!begin.disabled) beginWithCrawl(game, out, begin, refresh);
  });
  return h('aside', { class: 'aside-card', 'aria-label': 'Host' },
    h('span', { class: 'eyebrow' }, 'You are the host'),
    h('p', {}, castLine(game.waiting)),
    h('div', { class: 'row' }, invite, begin),
    h('p', { class: 'hint' }, 'Each code seats one player. Anyone in the cast no player takes is drawn up after the game begins and acts on their own.'),
    out);
}

export function realismCast(ctx) {
  const { me, refresh } = ctx;
  const game = me.game;
  const view = game.view;
  const mine = view.seat?.name ?? null;
  const out = h('div', { class: 'outcome', role: 'status', 'aria-live': 'polite' });
  const castNames = view.roster.map((c) => c.name);
  const screen = h('div', { class: 'screen' });
  const open = (person, canPlay) => openDossier(screen, person, { canPlay, out, refresh });
  const cards = view.roster.map((c) => castCard(c, { mine, onOpen: () => open(c, !c.taken && !mine) }));
  const lead = h('p', {}, mine
    ? 'Waiting for the host to begin. You can close this tab; your place is kept.'
    : 'Open a card to read who they are, then play them.');
  const others = h('div', { class: 'rl-cast-others' });
  const steps = h('div', { class: 'rl-op-holder' });
  const flat = h('div', { class: 'rl-cast-flat', hidden: !mine },
    h('section', { class: 'rl-cast', 'aria-labelledby': 'rl-cast-title' },
      h('h2', { id: 'rl-cast-title' }, 'The cast'),
      h('div', { class: 'rl-cast-cards' }, cards)),
    mine ? null : others);
  if (!mine) {
    steps.append(h('p', { class: 'muted' }, 'Reading who can be played…'));
    openingInto(steps, flat, {
      roster: view.roster,
      lead,
      onTake: (name) => pick(out, name, refresh),
      onRead: (name) => {
        const c = view.roster.find((x) => x.name === name);
        if (c) open(c, !c.taken);
      },
      onPitched: () => {
        if (!game.date) return;
        others.replaceChildren(castList({
          cast: castNames,
          load: (query) => api.newGame('figures', query ? { date: game.date, search: query } : { date: game.date }),
          onOpen: (row) => open(row, true),
          onDraw: (name) => pick(out, name, refresh),
        }));
      },
    });
  }
  screen.append(
    header({ ...ctx, game, role: 'Choosing the cast' }),
    h('div', { class: 'sz sz-solo' },
      h('main', { class: 'sz-main' },
        h('div', { class: 'sz-inner' },
          h('div', { class: 'step-head' },
            h('h1', {}, mine ? `You are ${mine}` : 'Choose who you will play'),
            lead),
          h('div', { class: 'split' },
            h('div', {},
              out,
              steps,
              flat,
              mine ? playStyle() : null,
              mine ? releaseControl({ name: mine, onRelease: () => release(out, refresh) }) : null),
            game.host ? hostPanel(game, refresh) : null)))));
  return screen;
}
