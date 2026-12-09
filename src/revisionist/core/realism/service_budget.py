"""Monthly service budgets (BGT).

With ``service_budgets`` on, a world declares each nation's budget with the cards: the
office that sets the month's split (``splitter``), the services, the office that files
each service's request, the offices whose holders are its seats, and a floor of output
and manpower for each rank. Each month, on ``request_day``, every service office's
sealed request is opened to the splitter; on ``split_day`` the splitter's split of the
nation's free output and manpower is set. Both are political acts (``allocate`` on the
nation's budget), resolved at their round; a silent service's request is what its
envelope last received, a silent splitter's split is last month's, and the first
month's is the one the world declares.

One ledger: an envelope is a part of the nation's pools set aside for its service,
never added to them, and the free balance is what no envelope holds, so a split can
never give out more than the nation has. Within an envelope each active seat (the
holder of one of the service's offices) is topped up to its rank's floor. When the
envelope cannot cover the floors, the service is held: no seat is topped up, none is
cut, and the shortfall is the splitter's to see alone. A service's office sees its own
envelope and whether it is held, never another service's figure or the free balance.
Fuel is not budgeted: it stays the nation's stock.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import date
from typing import TYPE_CHECKING, Annotated

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, EntityId, SeatId

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.realism.effect import ActRequest
    from revisionist.core.state import State
    from revisionist.core.visibility import Scope

Finite = Annotated[float, Field(ge=0, allow_inf_nan=False)]
"""An amount of a budget: finite and never negative, at the ledger's precision."""
Share = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
"""A part of the nation's free balance."""

MIN_GAP_DAYS = 7  # [proposed] one wake of seven world days (Josh 30 Nov)
"""Days from the request round to the split round, so the splitter reads both requests
at a wake opening before his split falls due."""
PRECISION = 1_000_000
"""The pools are kept to six places; a part is rounded down to them, so no rounding
gives out more than there is."""
MAX_SERVICES = 6


class Purse(Model):
    """Output and manpower: what a budget moves."""

    output: Finite = 0
    manpower: Finite = 0

    def __add__(self, other: Purse) -> Purse:
        return Purse(
            output=round(self.output + other.output, 6),
            manpower=round(self.manpower + other.manpower, 6),
        )

    def less(self, other: Purse) -> Purse:
        """What is left of this after ``other``; nothing below zero."""
        return Purse(
            output=max(0.0, round(self.output - other.output, 6)),
            manpower=max(0.0, round(self.manpower - other.manpower, 6)),
        )

    def covers(self, other: Purse) -> bool:
        return self.output >= other.output and self.manpower >= other.manpower

    def part(self, share: float) -> Purse:
        return Purse(output=_down(self.output * share), manpower=_down(self.manpower * share))


def _down(x: float) -> float:
    return math.floor(round(x * PRECISION, 3)) / PRECISION


def total(purses: Iterable[Purse]) -> Purse:
    out = Purse()
    for p in purses:
        out = out + p
    return out


class Floor(Model):
    """What an active seat of ``rank`` is kept at, within its service's envelope."""

    rank: int = Field(ge=0, le=5)
    floor: Purse


class Service(Model):
    """One service of a nation's budget, as it stands."""

    key: Label
    office: AssetId
    """The office that files the service's request."""
    members: frozenset[AssetId] = Field(min_length=1)
    """The offices whose holders are the service's seats."""
    share: Share
    """The first month's share, when no month has been split."""
    floors: tuple[Floor, ...] = ()
    envelope: Purse = Purse()
    """What the nation has set aside for the service, its allotments included."""
    allotted: dict[AssetId, Purse] = Field(default_factory=dict)
    """Each member office's allotment within the envelope."""
    request: Purse | None = None
    """The request opened on ``asked``; sealed to the splitter."""
    asked: date | None = None
    added: Purse = Purse()
    """What the envelope received at the last split: a silent service's request."""
    held: bool = False
    """New allotments stop: the envelope does not cover the floors."""
    shortfall: Purse = Purse()
    """What the floors lack; the splitter's to see alone."""

    def floor(self, rank: int) -> Purse:
        return next((f.floor for f in self.floors if f.rank == rank), Purse())


class Budget(Model):
    """A nation's budget: the services and the month's split as they stand."""

    nation: EntityId
    splitter: AssetId
    request_day: int = Field(ge=2, le=28)
    split_day: int = Field(ge=2, le=28)
    services: tuple[Service, ...] = Field(min_length=1, max_length=MAX_SERVICES)
    split: dict[Label, Share] = Field(default_factory=dict)
    """The split the splitter last set; empty before he sets one."""
    split_on: date | None = None
    """The split round ``split`` was set for."""
    month: date | None = None
    """The split round of the last month split."""

    @model_validator(mode="after")
    def _shape(self) -> Budget:
        if self.split_day - self.request_day < MIN_GAP_DAYS:
            raise ValueError(f"a split falls due {MIN_GAP_DAYS} days or more after the requests")
        keys = [s.key for s in self.services]
        if len(set(keys)) != len(keys):
            raise ValueError("a service is declared once")
        if not _parts(self.split, keys) or not _parts(
            {s.key: s.share for s in self.services}, keys
        ):
            raise ValueError("a split names only the services and gives out at most the whole")
        return self

    def service(self, key: str) -> Service | None:
        return next((s for s in self.services if s.key == key), None)

    def reserved(self) -> Purse:
        return total(s.envelope for s in self.services)


def _parts(split: dict[str, float], keys: list[str]) -> bool:
    return set(split) <= set(keys) and round(sum(split.values()), 6) <= 1


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.SERVICE_BUDGETS in state.rules


def _post(state: State, person: EntityId) -> AssetId | None:
    card = state.cards.get(person)
    return card.post if card is not None else None


def _with(b: Budget, s: Service) -> Budget:
    return b.model_copy(update={"services": tuple(s if x.key == s.key else x for x in b.services)})


def act(
    state: State, person: EntityId | None, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """``allocate`` on a nation's budget by ``person``: his service's request on its
    request round, or the split on the split round; None when he may not."""
    from revisionist.core import events as ev

    b = state.economy.budgets.get(EntityId(request.object_id))
    post = _post(state, person) if person is not None else None
    if not on(state) or b is None or post is None:
        return None
    ask, shares, when = request.params.ask, request.params.shares, request.round
    if post == b.splitter and when.day == b.split_day and ask is None and shares:
        if not _parts(shares, [s.key for s in b.services]):
            return None
        made = b.model_copy(update={"split": dict(shares), "split_on": when})
        return [ev.BudgetSet(budget=made, on=day)]
    found = next((s for s in b.services if s.office == post), None)
    if found is None or when.day != b.request_day or ask is None or shares:
        return None
    made = _with(b, found.model_copy(update={"request": ask, "asked": when}))
    return [ev.BudgetSet(budget=made, on=day)]


def _active(state: State, s: Service) -> list[tuple[AssetId, Purse]]:
    """Each member office held today, and its holder's rank floor, in id order."""
    from revisionist.core.realism import posts

    out = []
    for post in sorted(s.members):
        who = posts.holder(state, post)
        card = state.cards.get(who) if who is not None else None
        if card is not None:
            out.append((post, s.floor(card.reach.rank)))
    return out


def _allot(state: State, s: Service, added: Purse) -> Service:
    """The service after its envelope takes ``added``: every active seat topped up to its
    floor, or, when the envelope cannot cover that, held with the shortfall and no seat
    touched."""
    envelope = s.envelope + added
    spare = envelope.less(total(s.allotted.values()))
    tops = {post: floor.less(s.allotted.get(post, Purse())) for post, floor in _active(state, s)}
    need = total(tops.values())
    common = {"envelope": envelope, "added": added}
    if not spare.covers(need):
        return s.model_copy(update={**common, "held": True, "shortfall": need.less(spare)})
    allotted = dict(s.allotted)
    for post, top in tops.items():
        allotted[post] = allotted.get(post, Purse()) + top
    return s.model_copy(
        update={**common, "allotted": allotted, "held": False, "shortfall": Purse()}
    )


def _split(state: State, b: Budget, day: date) -> Budget:
    from revisionist.core.realism.economy import Pools

    pools = state.economy.pools.get(b.nation, Pools())
    free = Purse(output=pools.output, manpower=pools.manpower).less(b.reserved())
    shares = b.split if b.split else {s.key: s.share for s in b.services}
    services = tuple(_allot(state, s, free.part(shares.get(s.key, 0.0))) for s in b.services)
    return b.model_copy(update={"services": services, "split": dict(shares), "month": day})


def _requests(b: Budget, day: date) -> Budget:
    """Every service's request for ``day``: the one filed, else what it last received."""
    services = tuple(
        s if s.asked == day else s.model_copy(update={"request": s.added, "asked": day})
        for s in b.services
    )
    return b.model_copy(update={"services": services})


def walk(state: State, day: date) -> list[ev.Payload]:
    """With ``service_budgets`` on, after the round's acts: each nation's requests opened
    on its request day and its month split on its split day, in nation id order."""
    from revisionist.core import events as ev

    out: list[ev.Payload] = []
    for nation in sorted(state.economy.budgets):
        b = state.economy.budgets[nation]
        if day.day == b.request_day:
            out.append(ev.BudgetSet(budget=_requests(b, day), on=day))
        elif day.day == b.split_day:
            out.append(ev.BudgetSet(budget=_split(state, b, day), on=day))
    return out


def scope(state: State, nation: EntityId) -> Scope:
    """A budget as it stands is sealed to the seat holding its splitting office; to no
    seat while that office is vacant."""
    from revisionist.core.realism import office, posts
    from revisionist.core.visibility import private_to

    b = state.economy.budgets.get(nation)
    who = posts.holder(state, b.splitter) if b is not None else None
    seat = next((s.seat_id for s in state.seats.values() if s.embodies == who), None)
    return private_to(seat if seat is not None else office.engine_only(state))


def seen_by(state: State, seat: SeatId) -> dict[EntityId, Budget]:
    """What ``seat`` sees of the budgets: the whole budget from the splitting office; from
    a service's office that service alone, without its shortfall; nothing otherwise."""
    held = state.seats.get(seat)
    post = _post(state, held.embodies) if held is not None else None
    if post is None:
        return {}
    out: dict[EntityId, Budget] = {}
    for nation, b in state.economy.budgets.items():
        if post == b.splitter:
            out[nation] = b
            continue
        own = next((s for s in b.services if s.office == post), None)
        if own is not None:
            out[nation] = b.model_copy(
                update={
                    "services": (own.model_copy(update={"shortfall": Purse()}),),
                    "split": {},
                    "split_on": None,
                }
            )
    return out


__all__ = [
    "MAX_SERVICES",
    "MIN_GAP_DAYS",
    "Budget",
    "Finite",
    "Floor",
    "Purse",
    "Service",
    "Share",
    "act",
    "on",
    "scope",
    "seen_by",
    "total",
    "walk",
]
