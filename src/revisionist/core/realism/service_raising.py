"""Service raising and explicit command ownership (RAI).

With ``service_raising`` on, a nation's services raise their own pieces from their own
budget (BGT) and the new piece goes to one named commander, never to every commander of
its domain. A kind names the services that may raise it (``eligible_services``), apart
from its domain: a naval air wing is the navy's, an army air wing the army's.

The world's raising plan for a nation sorts each kind by its cost and lead time into
three sizes. The holder of the budget's splitting office (the government) raises the
largest; a service's own office (its chief) raises any other eligible kind from the
service's envelope; a member office (a lower commander) raises a small kind from its own
allotment, and anything else is a request upward, due an answer within the plan's reply
days. A silent answerer takes the plan's default on the due day, the same for a human,
an aide and code.

Every act is a political act (``order`` on the nation's budget) filed sealed for its
round and resolved there in ``political_action.order_key`` order. At filing an act is
refused only on the seat's own holder, grant and round, and on a kind its service may not
raise. Whether a budget covers the cost is found at the round and recorded on the
raising, which carries its funding and its assignment from then on, so completion infers
nothing. A raising is told only to the seats of its own chain: the raiser's, its
service's office and the splitting office.

Worked example (``tests/test_fourth_raising.py``): the army's envelope holds 5 and 1000
with 2 and 100 allotted to each of its two offices, so 1 and 800 are free. The army chief
raises an army air wing (cost 1 and 50) on 12 May for the 12 May round: the envelope
falls to 4 and 950, the wing stands at the hillfort on 17 May (lead 5 days) and its
command is the chief's alone; the admiral's seat sees nothing of it.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, EntityId, FeatureId, SeatId, derived_id
from revisionist.core.realism.service_budget import Budget, Finite, Purse, Service

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.realism.effect import ActRequest
    from revisionist.core.realism.kinds import PieceKind
    from revisionist.core.state import State
    from revisionist.core.visibility import Scope


class Bound(Model):
    """A size's line: cost in output and manpower, and lead days."""

    output: Finite = 0
    manpower: Finite = 0
    lead_days: int = Field(ge=1)


class Size(StrEnum):
    SMALL = "small"
    SERVICE = "service"
    LARGEST = "largest"


class Default(StrEnum):
    """What a silent answerer's request comes to on its due day."""

    APPROVE = "approve"
    REFUSE = "refuse"


class Plan(Model):
    """A nation's raising plan: its sizes, the days a request waits for its answer, and
    what a silent answer comes to. World-authored."""

    nation: EntityId
    small: Bound
    """A kind within this line on all three counts is small."""
    largest: Bound
    """A kind at or past this line on any count is the largest."""
    reply_days: int = Field(ge=1, le=60)
    default: Default


class Level(StrEnum):
    GOVERNMENT = "government"
    CHIEF = "chief"
    LOWER = "lower"


class Status(StrEnum):
    ASKED = "asked"
    """A request upward, waiting for its answer until ``due``."""
    UNDER_WAY = "under_way"
    """Paid for; the piece stands on ``due``."""
    DONE = "done"
    REFUSED = "refused"
    """Refused, or not covered by the budget at its round: nothing was spent."""
    CANCELLED = "cancelled"
    """Called off before its piece stood: what it cost went back."""


class Raising(Model):
    """One raising as it stands. ``office`` and ``purse`` say what paid for it: the
    allotment of ``office``, or with ``office`` None the service's envelope. ``post`` or
    ``person`` says who commands the piece: the holder of ``post`` on the day it stands,
    else ``person``."""

    raising_id: Label
    nation: EntityId
    service: Label
    kind: Label
    place: EntityId
    raiser: SeatId
    """The seat that filed it."""
    raiser_post: AssetId
    """The office it was filed from; the chain it is told to starts there."""
    level: Level
    status: Status
    filed: date
    """Its round."""
    due: date
    """The answer's due day while asked; the day the piece stands while under way."""
    office: AssetId | None = None
    purse: Purse = Purse()
    post: AssetId | None = None
    person: EntityId | None = None
    commander: EntityId | None = None
    """Who took command on the day it stood (None while it has not, or for nobody)."""
    piece_id: FeatureId


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.SERVICE_RAISING in state.rules


def size(plan: Plan, kind: PieceKind) -> Size:
    """Where ``kind`` falls in the nation's plan by its cost and lead days."""
    output = kind.cost.output if kind.cost is not None else 0
    manpower = kind.cost.manpower if kind.cost is not None else 0
    lead = kind.lead_days or 0
    big = plan.largest
    if output >= big.output or manpower >= big.manpower or lead >= big.lead_days:
        return Size.LARGEST
    low = plan.small
    if output <= low.output and manpower <= low.manpower and lead <= low.lead_days:
        return Size.SMALL
    return Size.SERVICE


def cost(kind: PieceKind) -> Purse:
    if kind.cost is None:
        return Purse()
    return Purse(output=kind.cost.output, manpower=kind.cost.manpower)


def raising_id(state: State, seat: SeatId, key: str) -> str:
    return derived_id(state.campaign_id, "service_raising", seat, key)


def piece_id(state: State, raising: str) -> FeatureId:
    return FeatureId(derived_id(state.campaign_id, "raised", raising))


def _post(state: State, seat: SeatId) -> AssetId | None:
    held = state.seats.get(seat)
    card = state.cards.get(held.embodies) if held is not None else None
    return card.post if card is not None else None


def level(b: Budget, s: Service, post: AssetId) -> Level | None:
    """What ``post`` is to service ``s`` of budget ``b``."""
    if post == b.splitter:
        return Level.GOVERNMENT
    if post == s.office:
        return Level.CHIEF
    if post in s.members:
        return Level.LOWER
    return None


def _free(s: Service) -> Purse:
    """What the envelope holds beyond its allotments."""
    from revisionist.core.realism.service_budget import total

    return s.envelope.less(total(s.allotted.values()))


def _with(b: Budget, s: Service) -> Budget:
    return b.model_copy(update={"services": tuple(s if x.key == s.key else x for x in b.services)})


def _debit(s: Service, office: AssetId | None, purse: Purse) -> Service | None:
    """The service after paying ``purse`` from ``office``'s allotment, or from the free
    envelope with ``office`` None; None when that does not cover it."""
    if office is None:
        if not _free(s).covers(purse):
            return None
        return s.model_copy(update={"envelope": s.envelope.less(purse)})
    held = s.allotted.get(office, Purse())
    if not held.covers(purse):
        return None
    allotted = {**s.allotted, office: held.less(purse)}
    return s.model_copy(update={"envelope": s.envelope.less(purse), "allotted": allotted})


def _credit(s: Service, office: AssetId | None, purse: Purse) -> Service:
    """The service after ``purse`` goes back where it was paid from."""
    if office is None:
        return s.model_copy(update={"envelope": s.envelope + purse})
    allotted = {**s.allotted, office: s.allotted.get(office, Purse()) + purse}
    return s.model_copy(update={"envelope": s.envelope + purse, "allotted": allotted})


def _assignee(state: State, person: EntityId) -> tuple[AssetId | None, EntityId | None]:
    """Command bound to the office ``person`` holds, else to the person."""
    card = state.cards.get(person)
    if card is not None and card.post is not None:
        return card.post, None
    return None, person


def _answerer(kind_size: Size) -> Level:
    return Level.GOVERNMENT if kind_size is Size.LARGEST else Level.CHIEF


def _fund(
    state: State, r: Raising, b: Budget, s: Service, office: AssetId | None, day: date
) -> list[ev.Payload]:
    """Pay for ``r`` from ``office`` (None: the envelope) at ``day``: under way to stand
    after its lead days, or refused with nothing spent."""
    from revisionist.core import events as ev

    assert state.kinds is not None
    kind = state.kinds.pieces[r.kind]
    paid = _debit(s, office, cost(kind))
    if paid is None:
        return [ev.RaisingSet(raising=r.model_copy(update={"status": Status.REFUSED}), on=day)]
    due = day + timedelta(days=kind.lead_days or 0)
    moved = r.model_copy(
        update={"status": Status.UNDER_WAY, "due": due, "office": office, "purse": cost(kind)}
    )
    return [ev.BudgetSet(budget=_with(b, paid), on=day), ev.RaisingSet(raising=moved, on=day)]


def _new(
    state: State, seat: SeatId, post: AssetId, request: ActRequest, b: Budget, day: date
) -> list[ev.Payload] | None:
    """A new raising by the seat of ``post``: paid at its round at its level, or, from a
    lower office past its own size or allotment, a request upward."""
    from revisionist.core import events as ev

    p = request.params
    plan = state.raising_plans.get(b.nation)
    s = b.service(p.service) if p.service is not None else None
    kinds = state.kinds.pieces if state.kinds is not None else {}
    kind = kinds.get(p.kind) if p.kind is not None else None
    if plan is None or s is None or kind is None or p.place is None or p.raising is not None:
        return None
    if s.key not in kind.eligible_services or kind.cost is None or kind.raised_at is None:
        return None
    at = level(b, s, post)
    kind_size = size(plan, kind)
    if at is None or (at is Level.CHIEF and kind_size is Size.LARGEST):
        return None
    from revisionist.core.realism.resolvers.production import own_base, place_id

    place = place_id(state, p.place)
    if place not in state.entities or own_base(state, b.nation, kind, place)[0] is None:
        return None
    rid = raising_id(state, seat, request.key)
    if rid in state.service_raisings:
        return None
    holder_post, holder_person = post, None
    r = Raising(
        raising_id=rid,
        nation=b.nation,
        service=s.key,
        kind=kind.key,
        place=place,
        raiser=seat,
        raiser_post=post,
        level=at,
        status=Status.ASKED,
        filed=request.round,
        due=request.round + timedelta(days=plan.reply_days),
        post=holder_post,
        person=holder_person,
        piece_id=piece_id(state, rid),
    )
    if at is not Level.LOWER:
        return _fund(state, r, b, s, None, day)
    if kind_size is Size.SMALL and s.allotted.get(post, Purse()).covers(cost(kind)):
        return _fund(state, r, b, s, post, day)
    return [ev.RaisingSet(raising=r, on=day)]


def _answer(
    state: State, seat: SeatId, post: AssetId, request: ActRequest, b: Budget, day: date
) -> list[ev.Payload] | None:
    """An answer to a request upward by its answerer, or a raising called off by its
    raiser before its piece stands."""
    from revisionist.core import events as ev

    p = request.params
    r = state.service_raisings.get(p.raising or "")
    if r is None or r.nation != b.nation or p.kind is not None or p.place is not None:
        return None
    s = b.service(r.service)
    plan = state.raising_plans.get(b.nation)
    kinds = state.kinds.pieces if state.kinds is not None else {}
    if s is None or plan is None or r.kind not in kinds:
        return None
    if r.raiser == seat and p.choice is False and r.status is Status.UNDER_WAY:
        back = _credit(s, r.office, r.purse)
        moved = r.model_copy(update={"status": Status.CANCELLED})
        return [ev.BudgetSet(budget=_with(b, back), on=day), ev.RaisingSet(raising=moved, on=day)]
    if r.status is not Status.ASKED or p.choice is None or request.round > r.due:
        return None
    if level(b, s, post) is not _answerer(size(plan, kinds[r.kind])):
        return None
    if not p.choice:
        return [ev.RaisingSet(raising=r.model_copy(update={"status": Status.REFUSED}), on=day)]
    to_post, to_person = _assignee(state, p.person) if p.person is not None else (r.post, None)
    assigned = r.model_copy(update={"post": to_post, "person": to_person})
    return _fund(state, assigned, b, s, None, day)


def act(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``order`` on a nation's budget with ``service_raising`` on: a new raising, an
    answer to a request upward, or a raising called off; None when the seat may not."""
    b = state.economy.budgets.get(EntityId(request.object_id))
    post = _post(state, seat)
    if not on(state) or b is None or post is None or request.params.effect is not None:
        return None
    if request.params.raising is None:
        return _new(state, seat, post, request, b, day)
    return _answer(state, seat, post, request, b, day)


def _stand(state: State, r: Raising, day: date) -> list[ev.Payload]:
    """The raising done and its piece standing: command to the holder of its post today,
    else its person."""
    from revisionist.core import events as ev
    from revisionist.core.realism import posts
    from revisionist.core.realism.resolvers.production import raised_piece

    assert state.kinds is not None
    who = posts.holder(state, r.post) if r.post is not None else r.person
    done = r.model_copy(update={"status": Status.DONE, "commander": who})
    piece = raised_piece(state, r.piece_id, r.nation, state.kinds.pieces[r.kind], r.place, day)
    return [ev.RaisingSet(raising=done, on=day), ev.FeatureSet(feature=piece)]


def walk(state: State, day: date) -> list[ev.Payload]:
    """With ``service_raising`` on, after the round's acts, in raising id order: each
    request whose answer fell due today and was not given takes its plan's default, and
    each raising due to stand today stands. Nothing twice: a raising leaves both states
    as it moves."""
    if not on(state):
        return []
    out: list[ev.Payload] = []
    for rid in sorted(state.service_raisings):
        r = state.service_raisings[rid]
        if r.status is Status.UNDER_WAY and r.due <= day:
            out.extend(_stand(state, r, day))
        elif r.status is Status.ASKED and r.due <= day:
            out.extend(_default(state, r, day))
    return out


def _default(state: State, r: Raising, day: date) -> list[ev.Payload]:
    from revisionist.core import events as ev

    plan = state.raising_plans.get(r.nation)
    b = state.economy.budgets.get(r.nation)
    s = b.service(r.service) if b is not None else None
    if plan is None or b is None or s is None or plan.default is Default.REFUSE:
        return [ev.RaisingSet(raising=r.model_copy(update={"status": Status.REFUSED}), on=day)]
    return _fund(state, r, b, s, None, day)


def scope(state: State, r: Raising) -> Scope:
    """A raising is told to its chain: the seat that filed it, and the seats holding its
    service's office and the splitting office today. Never the nation's."""
    from revisionist.core.realism import posts
    from revisionist.core.visibility import Scope, Visibility

    seats = {r.raiser}
    b = state.economy.budgets.get(r.nation)
    s = b.service(r.service) if b is not None else None
    if b is not None and s is not None:
        for post in (s.office, b.splitter):
            who = posts.holder(state, post)
            seats.update(x.seat_id for x in state.seats.values() if x.embodies == who)
    return Scope(visibility=Visibility.RESTRICTED, known_by=frozenset(seats))


def seen_by(state: State, seat: SeatId) -> dict[str, Raising]:
    """The raisings ``seat`` is told of, as their chain is today."""
    return {rid: r for rid, r in state.service_raisings.items() if seat in scope(state, r).known_by}


__all__ = [
    "Bound",
    "Default",
    "Level",
    "Plan",
    "Raising",
    "Size",
    "Status",
    "act",
    "cost",
    "level",
    "on",
    "piece_id",
    "raising_id",
    "scope",
    "seen_by",
    "size",
    "walk",
]
