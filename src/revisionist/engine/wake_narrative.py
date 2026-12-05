"""Each closed wake's narrative (``wake_narrative``): the public news once, then each
played seat's own account.

Two inputs, never mixed. The news is written once from the wake's public facts and every
seat reads it. A seat's account is written from what its own projected view holds and
what was sealed to it alone, one call for that seat, and is told to that seat alone: the
event is scoped ``private_to(seat)``, never to the seat's nation, so a colleague of one
nation reads none of it.

A writer's draft stands only when it has text, names no source outside its brief and
states no figure its facts lack. A refused or failed draft gets one second call; after
that, or when the game's model ceiling would be passed, the block is the plain account
built from the facts, and the wake's close is never held for it.

Each block is keyed by game, wake, seat, prompt version and the seat's projection (its
remit channels and the facts it read), so a reload or a retried tick finds the block and
calls nobody, and a grant that changes what the seat reads gives a new key.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from revisionist.core import events as ev
from revisionist.core._base import Model
from revisionist.core.events import CallCost, Event
from revisionist.core.ids import CampaignId, SeatId
from revisionist.core.ontology import Controller, SeatKind
from revisionist.core.project import project
from revisionist.core.realism import remits
from revisionist.core.realism.document import DocumentView
from revisionist.core.realism.prose import numbers_in
from revisionist.core.state import NarrativeBlock, State
from revisionist.core.visibility import Visibility
from revisionist.engine import catchup
from revisionist.engine.llm import TransportError
from revisionist.engine.prose import Brief, Draft, Fact, NarrativeWriter

log = logging.getLogger(__name__)

MAX_FACTS = 12
"""Facts a brief carries at most, newest kept [proposed]."""
MAX_TEXT = 2000
"""Characters a drafted block may run to [proposed]."""
ATTEMPTS = 2
"""Calls a block may take: one draft and one second draft."""
PURPOSE = "narrative"
"""The purpose its costs are logged under, counted against the game's model ceiling."""

NOT_NEWS = frozenset(
    {
        "tick_opened",
        "tick_stage_completed",
        "tick_closed",
        "cost_logged",
        "wake_opened",
        "wake_committed",
        "wake_closed",
        "wake_narrative_written",
        "date_advanced",
        "seat_created",
        "agent_assigned",
        "seat_status_set",
        "character_listed",
        "character_claimed",
        "session_zero_opened",
        "play_style_set",
    }
)
"""Kinds that record the engine's own running or the table's setting up, never something
that happened in the world."""


class PublicView(Model):
    """What the news is written from: the wake's public facts."""

    game: CampaignId
    wake: int
    facts: tuple[Fact, ...] = ()


class SeatView(Model):
    """What one seat's account is written from: its own view's facts and its channels."""

    game: CampaignId
    wake: int
    seat: SeatId
    reader: str = ""
    channels: tuple[str, ...] = ()
    facts: tuple[Fact, ...] = ()


class WakeKey(Model):
    """The game, wake and prompt version a narrative is written under."""

    game: CampaignId
    wake: int
    version: str


def _digest(*parts: object) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
    return "nar-" + hashlib.sha256(raw.encode()).hexdigest()[:40]


def news_key(key: WakeKey) -> str:
    return _digest(key.game, key.wake, None, key.version)


def account_key(key: WakeKey, view: SeatView) -> str:
    """The account's key: the seat's projection is part of it, so a changed remit or
    grant (or a fact the seat now reads) is a new account, not the cached one."""
    projection = (view.channels, tuple(f.ref for f in view.facts))
    return _digest(key.game, key.wake, view.seat, key.version, projection)


@dataclass
class Allowance:
    """What the game may still spend on model calls this wake. Once a call would pass it
    nothing more is called."""

    left_usd: float
    shut: bool = False

    def take(self, usd: float) -> bool:
        if self.shut or usd > self.left_usd:
            self.shut = True
            return False
        self.left_usd -= usd
        return True

    def settle(self, booked: float, usd: float) -> None:
        """Settle a call booked at its cap to what it cost."""
        self.left_usd += max(booked - usd, 0.0)


@dataclass
class Built:
    """A seat's pair, and what building it wrote and cost."""

    news: NarrativeBlock
    account: NarrativeBlock
    written: list[NarrativeBlock] = field(default_factory=list)
    costs: list[CallCost] = field(default_factory=list)


# --- facts ---------------------------------------------------------------------------


def _page_fact(page: DocumentView) -> Fact:
    figures = tuple(str(b.value) for b in page.body if isinstance(b.value, int))
    return Fact(ref=str(page.doc_id), kind=page.kind.value, title=page.title[:120], figures=figures)


def _event_fact(e: Event) -> Fact:
    return Fact(ref=str(e.event_id), kind=e.payload.kind)


def _news(e: Event, wake: int) -> bool:
    """Something that happened in tick ``wake`` and that a seat's catch-up may be fed:
    a kind catch-up never feeds (what an envelope hides) is never a fact here either."""
    kind = e.payload.kind
    return e.tick == wake and kind not in NOT_NEWS and kind not in catchup.NEVER


def this_wake(events: Sequence[Event], wake: int) -> list[Event]:
    """The events of tick ``wake`` from its opening on; the world's compiling and the
    table's setting up, before any tick opened, are not news."""
    opened = [i for i, e in enumerate(events) if e.tick == wake and e.payload.kind == "tick_opened"]
    return list(events[opened[-1] :]) if opened else []


def _newest(facts: Iterable[Fact]) -> tuple[Fact, ...]:
    out = list(dict.fromkeys(facts))
    return tuple(out[-MAX_FACTS:])


def public_view(
    state: State, events: Sequence[Event], wake: int, since: date, until: date
) -> PublicView:
    """The wake's public facts: public pages issued in ``since``..``until`` and the public
    events of tick ``wake``."""
    pages = sorted(
        (
            d.view
            for d in state.documents.values()
            if d.view.scope.visibility is Visibility.PUBLIC and since <= d.view.issued <= until
        ),
        key=lambda v: (v.issued, v.doc_id),
    )
    happened = (
        e
        for e in this_wake(events, wake)
        if _news(e, wake) and e.scope.visibility is Visibility.PUBLIC
    )
    facts = _newest([*(_page_fact(p) for p in pages), *(_event_fact(e) for e in happened)])
    return PublicView(game=state.campaign_id, wake=wake, facts=facts)


def seat_view(
    state: State, events: Sequence[Event], seat: SeatId, wake: int, since: date, until: date
) -> SeatView:
    """``seat``'s own facts: the non-public pages its projected view received in
    ``since``..``until``, and the events of tick ``wake`` sealed to it alone."""
    view = project(state, seat)
    pages = sorted(
        (
            p
            for p in view.documents.values()
            if p.scope.visibility is not Visibility.PUBLIC and since <= p.arrives <= until
        ),
        key=lambda v: (v.arrives, v.doc_id),
    )
    sealed = (
        e
        for e in this_wake(events, wake)
        if _news(e, wake)
        and e.scope.visibility is not Visibility.PUBLIC
        and e.scope.known_by == frozenset({seat})
    )
    facts = _newest([*(_page_fact(p) for p in pages), *(_event_fact(e) for e in sealed)])
    me = view.desk
    person = state.entities.get(view.me.embodies) if view.me.embodies is not None else None
    reader = ", ".join(x for x in (person.name if person else "", me.office if me else "") if x)
    channels = tuple(sorted(c.value for c in remits.project(state, seat, until)))
    return SeatView(
        game=state.campaign_id,
        wake=wake,
        seat=seat,
        reader=reader[:120],
        channels=channels,
        facts=facts,
    )


def human_seats(state: State) -> tuple[SeatId, ...]:
    """The player seats a person holds; an unplayed seat has no account written."""
    return tuple(
        sorted(
            s.seat_id
            for s in state.seats.values()
            if s.kind is SeatKind.PLAYER and s.controller is Controller.HUMAN
        )
    )


# --- writing ---------------------------------------------------------------------------


def refusal(brief: Brief, draft: Draft) -> str | None:
    """Why ``draft`` cannot stand for ``brief``, or None when it can."""
    text = draft.text.strip()
    if not text:
        return "returned no text"
    if len(text) > MAX_TEXT:
        return f"ran to {len(text)} characters, over {MAX_TEXT}"
    stray = [s for s in draft.sources if s not in brief.refs]
    if stray:
        return f"names sources outside its brief: {', '.join(stray[:3])}"
    stated = {n for f in brief.facts for n in (*f.figures, *numbers_in(f.title))}
    invented = [n for n in numbers_in(text) if n not in stated]
    if invented:
        return f"states figures not in its facts: {', '.join(invented[:3])}"
    return None


def plain(brief: Brief) -> str:
    """The account built from the facts alone, for a draft that cannot stand."""
    told = [f.title or f.kind.replace("_", " ") for f in brief.facts]
    if brief.audience == "public":
        head = "News of the wake: "
        none = "No news reached the public this wake."
    else:
        head = (f"For {brief.reader}. " if brief.reader else "") + "What reached you this wake: "
        none = (
            f"For {brief.reader}. " if brief.reader else ""
        ) + "Nothing reached you alone this wake."
    return (head + "; ".join(told) + ".") if told else none


def _write(
    brief: Brief, writer: NarrativeWriter | None, allowance: Allowance, costs: list[CallCost]
) -> tuple[str, tuple[str, ...], bool]:
    """Text, sources, and whether it is the plain account."""
    for _ in range(ATTEMPTS if writer is not None else 0):
        assert writer is not None
        booked = writer.max_usd
        if not allowance.take(booked):
            log.warning("narrative not called: the game's model ceiling would be passed")
            break
        try:
            draft = writer.write(brief)
        except TransportError as err:
            log.warning("narrative writer failed: %s", err)
            allowance.settle(booked, 0.0)
            continue
        if draft.cost is not None:
            costs.append(draft.cost)
        allowance.settle(booked, booked if draft.cost is None else draft.cost.usd)
        why = refusal(brief, draft)
        if why is None:
            return draft.text.strip(), draft.sources, False
        log.warning("narrative draft refused: %s", why)
    return plain(brief), tuple(f.ref for f in brief.facts), True


def build(
    public: PublicView,
    seat: SeatView,
    wake_key: WakeKey,
    writer: NarrativeWriter | None,
    *,
    cache: Mapping[str, NarrativeBlock] | None = None,
    allowance: Allowance | None = None,
) -> Built:
    """The seat's pair for the wake: the news (written once; found in ``cache`` after)
    and the seat's own account. Each brief carries one input only."""
    cache = cache if cache is not None else {}
    allowance = allowance if allowance is not None else Allowance(left_usd=float("inf"))
    written: list[NarrativeBlock] = []
    costs: list[CallCost] = []

    def block(
        key: str, seat_id: SeatId | None, brief: Brief, channels: tuple[str, ...]
    ) -> NarrativeBlock:
        found = cache.get(key)
        if found is not None:
            return found
        text, sources, fallback = _write(brief, writer, allowance, costs)
        made = NarrativeBlock(
            wake=wake_key.wake,
            seat_id=seat_id,
            key=key,
            text=text,
            sources=sources,
            version=wake_key.version,
            channels=channels,
            fallback=fallback,
        )
        written.append(made)
        return made

    news = block(news_key(wake_key), None, Brief(audience="public", facts=public.facts), ())
    mine = Brief(audience="private", reader=seat.reader, channels=seat.channels, facts=seat.facts)
    account = block(account_key(wake_key, seat), seat.seat, mine, seat.channels)
    return Built(news=news, account=account, written=written, costs=costs)


def narrate(
    state: State,
    events: Sequence[Event],
    since: date,
    until: date,
    writer: NarrativeWriter | None,
    version: str,
    allowance: Allowance,
    commit: Callable[[Built, SeatId], None],
) -> int:
    """Build every played seat's pair for the wake of tick ``state.tick`` and hand each
    seat's new blocks to ``commit`` before the next seat is built. Returns the blocks
    written. The caller checks the ``wake_narrative`` switch."""
    key = WakeKey(game=state.campaign_id, wake=state.tick, version=version)
    public = public_view(state, events, state.tick, since, until)
    cache = dict(state.narratives)
    count = 0
    for seat in human_seats(state):
        built = build(
            public,
            seat_view(state, events, seat, state.tick, since, until),
            key,
            writer,
            cache=cache,
            allowance=allowance,
        )
        for b in built.written:
            cache[b.key] = b
        count += len(built.written)
        if built.written:
            commit(built, seat)
    return count


def event_for(block: NarrativeBlock) -> ev.WakeNarrativeWritten:
    return ev.WakeNarrativeWritten(block=block)


__all__ = [
    "ATTEMPTS",
    "MAX_FACTS",
    "MAX_TEXT",
    "PURPOSE",
    "Allowance",
    "Built",
    "PublicView",
    "SeatView",
    "WakeKey",
    "account_key",
    "build",
    "event_for",
    "human_seats",
    "narrate",
    "news_key",
    "plain",
    "public_view",
    "refusal",
    "seat_view",
    "this_wake",
]
