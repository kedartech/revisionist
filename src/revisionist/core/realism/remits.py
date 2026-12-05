"""Each office's own remit (VSC), read with ``office_remits`` on.

The world declares, for each office asset, what its holder reads of his nation's books
beyond what every seat reads, and which kinds of political act he may take. Every seat
reads public facts, its own orders and acts and the papers that reached it; a channel
the remit does not open reads as it does to a commander held to his post (PVW). Two
seats of one nation never share their private views because the nation matches, and an
office with no remit opens nothing and takes no act.

A remit may lend part of itself to one person until a day (a grant): the acts and
channels it lends are the remit's own, and from the day after ``until`` it authorizes
nothing new. Nothing here names an office: a new post in a new world is data only.

``project`` gives the channels a seat reads, ``authorizes`` whether a typed act rests on
the seat's remit or a live grant. With ``office_remits`` off every channel reads as
before and ``authorizes`` is the grammar's own check (no grant), unchanged.
"""

from collections.abc import Iterable
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, NamedTuple

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, EntityId, SeatId
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb

if TYPE_CHECKING:
    from revisionist.core.state import State


class Channel(StrEnum):
    """A nation-wide channel a remit may open; each is closed to a seat whose remit does
    not open it. The names are typed scope labels."""

    ECONOMY = "economy"
    """The nation's pools, moved yields and trade lines (``economy.seen_by``)."""
    GROUPS = "groups"
    """The nation's groups, their true support and points spent (``groups.seen_by``)."""
    OFFERS = "offers"
    """The priced offers to the nation's blocs (``offers.seen_by``)."""
    AGREEMENTS = "agreements"
    """Agreements sealed to the nation, offered and made (``agreement.seen_by``)."""
    FIGURES = "figures"
    """The nation's sealed quantities."""
    REPORTS = "reports"
    """Detection reports beyond the seat's own reach (``detect.seen_by``)."""
    AIMS = "aims"
    """Whether an aim resting on the nation's own facts holds (``goals.at_post``)."""
    FORCES = "forces"
    """The steps and refused steps of the nation's pieces the seat does not command."""


class Acts(Model):
    """The verbs a remit may take on one kind of thing."""

    object: ActObject
    verbs: frozenset[ActVerb] = Field(min_length=1)


class Grant(Model):
    """Part of a remit lent to one person, to the end of ``until``. Not lent on."""

    key: Label
    to: EntityId
    acts: tuple[Acts, ...] = ()
    channels: frozenset[Channel] = frozenset()
    until: date
    """The last day the grant authorizes anything."""


class Remit(Model):
    """What one office's holder reads and may do beyond what every seat has."""

    post: AssetId
    channels: frozenset[Channel] = frozenset()
    acts: tuple[Acts, ...] = ()
    grants: tuple[Grant, ...] = ()

    @model_validator(mode="after")
    def _bounded(self) -> "Remit":
        keys = [g.key for g in self.grants]
        if len(set(keys)) != len(keys):
            raise ValueError(f"remit {self.post}: a grant is named twice")
        mine = _pairs(self.acts)
        for g in self.grants:
            if not _pairs(g.acts) <= mine or not g.channels <= self.channels:
                raise ValueError(f"remit {self.post}: grant {g.key} lends what it does not hold")
        return self


def _pairs(acts: tuple[Acts, ...]) -> frozenset[tuple[ActObject, ActVerb]]:
    return frozenset((a.object, v) for a in acts for v in a.verbs)


def on(state: "State") -> bool:
    from revisionist.core.state import Rule

    return Rule.OFFICE_REMITS in state.rules


def _person(state: "State", seat: SeatId) -> EntityId | None:
    held = state.seats.get(seat)
    return held.embodies if held is not None else None


def remit_of(state: "State", person: EntityId) -> Remit | None:
    """The remit of the post ``person`` holds today, if it has one."""
    card = state.cards.get(person)
    if card is None or card.post is None:
        return None
    return state.remits.get(card.post)


def grants_to(state: "State", person: EntityId, day: date | None) -> tuple[Grant, ...]:
    """The grants lent to ``person`` that are live on ``day``; none without a day."""
    if day is None:
        return ()
    return tuple(
        g for r in state.remits.values() for g in r.grants if g.to == person and day <= g.until
    )


def project(state: "State", seat: SeatId, day: date | None) -> frozenset[Channel]:
    """The channels ``seat`` reads on ``day``: every one with ``office_remits`` off; else
    those its post's remit and its live grants open."""
    if not on(state):
        return frozenset(Channel)
    person = _person(state, seat)
    if person is None:
        return frozenset()
    own = remit_of(state, person)
    lent = (c for g in grants_to(state, person, day) for c in g.channels)
    return frozenset((*(own.channels if own is not None else ()), *lent))


def readers(state: "State", seats: Iterable[SeatId], channel: Channel) -> frozenset[SeatId]:
    """Those of ``seats`` that read ``channel`` today: all of them with ``office_remits``
    off. An event sealed to a nation is sealed to these, so a grant given later opens no
    event already logged."""
    day = state.in_world_date
    return frozenset(s for s in seats if channel in project(state, s, day))


class Row(NamedTuple):
    """One nation-wide channel: where it is read or sealed, the file that owns that, and
    the channel a seat's remit must open for it (None: every seat of the nation keeps it,
    for the reason in ``why``)."""

    source: str
    owner: str
    channel: Channel | None
    why: str = ""


CHANNELS: tuple[Row, ...] = (
    Row("event piece_stepped", "engine/realism_tick.py", Channel.FORCES),
    Row("event step_refused", "engine/realism_tick.py", Channel.FORCES),
    Row("event economy_set", "engine/realism_tick.py", Channel.ECONOMY),
    Row("event trade_set", "engine/realism_tick.py", Channel.ECONOMY),
    Row("event yield_changed", "engine/realism_tick.py", Channel.ECONOMY),
    Row("event group_moved", "engine/realism_tick.py", Channel.GROUPS),
    Row("event offer_made", "engine/realism_tick.py", Channel.OFFERS),
    Row("event offer_settled", "engine/realism_tick.py", Channel.OFFERS),
    Row("event agreement_offered", "core/realism/agreement.py", Channel.AGREEMENTS),
    Row("event agreement_made", "core/realism/agreement.py", Channel.AGREEMENTS),
    Row("event clause_judged", "core/realism/agreement.py", Channel.AGREEMENTS),
    Row("event conference_called", "core/realism/conference.py", Channel.AGREEMENTS),
    Row("event conference_tallied", "core/realism/conference.py", Channel.AGREEMENTS),
    Row("event contest_moved", "core/realism/contests.py", Channel.GROUPS),
    Row("event contest_decided", "core/realism/contests.py", Channel.GROUPS),
    Row(
        "event office_question_opened",
        "core/realism/office.py",
        None,
        "a public office's business; identity and public office are not secret",
    ),
    Row("view economy", "core/realism/economy.py", Channel.ECONOMY),
    Row("view groups", "core/realism/groups.py", Channel.GROUPS),
    Row("view offers", "core/realism/offers.py", Channel.OFFERS),
    Row("view agreements", "core/realism/agreement.py", Channel.AGREEMENTS),
    Row("view conferences", "core/realism/conference.py", Channel.AGREEMENTS),
    Row("view reports", "core/realism/detect.py", Channel.REPORTS),
    Row("view quantities", "core/project.py", Channel.FIGURES),
    Row("view goals", "core/project.py", Channel.AIMS),
    Row("paper agreement", "core/realism/agreement.py", Channel.AGREEMENTS),
    Row(
        "paper area held",
        "core/realism/holders.py",
        None,
        "an area's holder is public on the map; the paper is an arrived paper",
    ),
    Row(
        "paper battle with no commander",
        "core/realism/battle.py",
        None,
        "an arrived paper; the side's commanders get it when any seat commands it",
    ),
)
"""Every existing source that reads or seals by nation. Whether an office reads a row is
its remit's decision (world data): the row's channel open in its remit or a live grant."""


def authorizes(state: "State", actor: SeatId, action: ActRequest, day: date) -> bool:
    """Whether ``action`` rests on ``actor``'s authority on ``day``. Off: no grant, as the
    grammar has it. On: the verb on its kind of thing is in the remit of the post the
    seat's person holds, or, under a grant, in that live grant lent to him."""
    if not on(state):
        return action.grant is None
    person = _person(state, actor)
    if person is None or person != action.holder:
        return False
    pair = (action.object, action.verb)
    if action.grant is None:
        own = remit_of(state, person)
        return own is not None and pair in _pairs(own.acts)
    return any(
        g.key == action.grant and pair in _pairs(g.acts) for g in grants_to(state, person, day)
    )


__all__ = [
    "CHANNELS",
    "Acts",
    "Channel",
    "Grant",
    "Remit",
    "Row",
    "authorizes",
    "grants_to",
    "on",
    "project",
    "readers",
    "remit_of",
]
