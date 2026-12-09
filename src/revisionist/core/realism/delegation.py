"""A post's holder lends part of his own authority on one thing (DLG), read with
``delegations`` on.

The holder of an office his nation's arrangement lets delegate (``Permission.DELEGATION``)
may hand over, to one other person of his nation, some of the verbs he himself holds
today on one named thing: a question of his nation, or a change to its arrangement he
may raise as a portfolio holder. He names the verbs, the last day they authorize (no
further than ``MAX_DAYS`` ahead) and whether the person lent them reads the thing as its
acts leave it. Nothing else is lent: no post, card, form or feed moves, and the holder
keeps his office and every verb he lent.

A grant authorizes the person lent it from its round to its last day, while the person
who made it still holds the post, until its revocation lands. A grant is never lent on:
an act under a grant is never a hand-over, and only what a person holds himself can be
lent. A revocation (``take_back``) is told to the person lent it at its own round and
lands ``NOTICE_DAYS`` later, so an act he filed for a round before that still stands. On
the day a grant no longer authorizes, the walker closes it, the same for every seat
whoever plays it; an act filed for a later round then resolves to nothing, and nothing
already done is undone.

Every act here is a sealed intent resolved at its round by ``political_action``; every
refusal is that module's one text. A report (``report``) shows only the thing as its
resolved acts have left it, never a sealed act still waiting.
"""

from __future__ import annotations

from collections.abc import Hashable
from datetime import date, timedelta
from typing import TYPE_CHECKING

from pydantic import Field, model_validator

from revisionist.core._base import Model
from revisionist.core.ids import AssetId, EntityId, SeatId, derived_id
from revisionist.core.ontology import EntityKind
from revisionist.core.realism.effect import MAX_LENT_VERBS, ActObject, ActRequest, ActVerb
from revisionist.core.realism.question import Question, QuestionWay
from revisionist.core.visibility import Scope, Visibility

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.state import State

NOTICE_DAYS = 7
"""The standing notice floor: a revocation lands a wake after it is told. [proposed]"""
MAX_DAYS = 60
"""The furthest past its round a grant may run. [proposed]"""
MAX_OPEN = 8
"""The grants one post may have open at once."""

V = ActVerb
AGENDA = frozenset({V.RAISE, V.SCHEDULE, V.HOLD_BACK, V.AMEND, V.FORCE_DECISION})


class Delegation(Model):
    """Part of a post holder's authority on one thing, lent to one person. Only ``told``,
    ``revoked_on`` and ``closed`` move; the rest is as it was handed over."""

    delegation_id: str = Field(min_length=1, max_length=60)
    nation: EntityId
    grantor_post: AssetId
    grantor: EntityId
    """The person who held the post and lent it; the grant ends when he no longer does."""
    grantee: EntityId
    object: ActObject
    object_id: str = Field(min_length=1, max_length=80)
    verbs: frozenset[ActVerb] = Field(min_length=1, max_length=MAX_LENT_VERBS)
    starts: date
    ends: date
    """The last day it authorizes anything."""
    report: bool = False
    """Whether the person lent it reads the thing as its resolved acts left it."""
    told: date | None = None
    """The round its revocation was told to the person lent it."""
    revoked_on: date | None = None
    """The first day it no longer authorizes, ``NOTICE_DAYS`` after ``told``."""
    closed: date | None = None
    """The day the walker closed it."""

    @model_validator(mode="after")
    def _bounded(self) -> Delegation:
        if self.ends < self.starts or self.ends > self.starts + timedelta(days=MAX_DAYS):
            raise ValueError(f"delegation {self.delegation_id}: out of its bounds")
        if (self.told is None) != (self.revoked_on is None):
            raise ValueError(f"delegation {self.delegation_id}: revoked without notice")
        if self.told is not None and self.revoked_on != self.told + timedelta(days=NOTICE_DAYS):
            raise ValueError(f"delegation {self.delegation_id}: revoked inside its notice")
        if self.grantor == self.grantee:
            raise ValueError(f"delegation {self.delegation_id}: lent to its own holder")
        return self

    def terms(self) -> tuple[Hashable, ...]:
        """What no later event changes."""
        return (
            self.delegation_id,
            self.nation,
            self.grantor_post,
            self.grantor,
            self.grantee,
            self.object,
            self.object_id,
            self.verbs,
            self.starts,
            self.ends,
            self.report,
        )

    def runs(self, day: date) -> bool:
        """Whether its own dates let it authorize on ``day``."""
        if self.closed is not None or not self.starts <= day <= self.ends:
            return False
        return self.revoked_on is None or day < self.revoked_on


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.DELEGATIONS in state.rules


def delegation_id(state: State, post: AssetId, key: str) -> str:
    """A grant's id: derived from its post and the hand-over's key, never from a count."""
    return derived_id("delegation", state.campaign_id, post, key)


def _holds(state: State, d: Delegation) -> bool:
    from revisionist.core.realism import posts

    return posts.holder(state, d.grantor_post) == d.grantor


def live(state: State, d: Delegation, day: date) -> bool:
    """Whether the grant authorizes on ``day``: in its dates, not yet revoked, and its
    maker still holding the post."""
    return d.runs(day) and _holds(state, d)


def _remit_verbs(state: State, person: EntityId, obj: ActObject) -> frozenset[ActVerb] | None:
    """With ``office_remits`` on, the verbs on ``obj`` the person's own remit holds."""
    from revisionist.core.realism import remits

    if not remits.on(state):
        return None
    own = remits.remit_of(state, person)
    if own is None:
        return frozenset()
    return frozenset(v for a in own.acts if a.object is obj for v in a.verbs)


def authority(state: State, person: EntityId, obj: ActObject, object_id: str) -> frozenset[ActVerb]:
    """The verbs ``person`` holds himself today on one question of his nation or one change
    to its arrangement: never what he holds under a grant."""
    from revisionist.core.realism import posts
    from revisionist.core.realism.war import polity_of

    if obj is not ActObject.QUESTION:
        return frozenset()
    found: frozenset[ActVerb] = frozenset()
    q = state.questions.get(object_id)
    if q is not None:
        if person in q.managers:
            found |= AGENDA
        if person in q.deciders:
            found |= {V.DECIDE if q.way is QuestionWay.PERSON else V.VOTE}
    else:
        nation = polity_of(state, person)
        a = state.arrangements.get(nation) if nation is not None else None
        if a is not None and a.proposal(object_id) is not None:
            if person in {posts.holder(state, o) for o in a.portfolio}:
                found = frozenset({V.RAISE})
    remit = _remit_verbs(state, person, obj)
    return found if remit is None else found & remit


def held(
    state: State, person: EntityId | None, request: ActRequest, day: date
) -> Delegation | None:
    """The grant ``request`` names, if it lends ``person`` this verb on this thing today."""
    if not on(state) or request.grant is None or person is None:
        return None
    d = state.delegations.get(request.grant)
    if d is None or d.grantee != person or not live(state, d, day):
        return None
    if (d.object, d.object_id) != (request.object, request.object_id):
        return None
    return d if request.verb in d.verbs and request.verb not in LENDING else None


LENDING = frozenset({V.HAND_OVER, V.TAKE_BACK})


def named(state: State, request: ActRequest) -> bool:
    """Whether the act claims a grant of this kind rather than a remit's."""
    return on(state) and request.grant is not None and request.grant in state.delegations


def acting(state: State, person: EntityId, request: ActRequest) -> EntityId:
    """Whose authority the act is taken on: the lender's under a grant, else the seat's
    own person's."""
    d = state.delegations.get(request.grant or "") if named(state, request) else None
    return d.grantor if d is not None else person


def _open(state: State, post: AssetId) -> int:
    return sum(1 for d in state.delegations.values() if d.grantor_post == post and d.closed is None)


def _hand_over(state: State, me: EntityId, request: ActRequest) -> list[ev.Payload] | None:
    from revisionist.core import events as ev
    from revisionist.core.realism import posts
    from revisionist.core.realism.war import polity_of

    terms = request.params.handover
    grantee = request.params.person
    post = AssetId(request.object_id)
    nation = polity_of(state, me)
    a = state.arrangements.get(nation) if nation is not None else None
    if terms is None or grantee is None or a is None or nation is None:
        return None
    if post not in a.delegation or posts.holder(state, post) != me or grantee == me:
        return None
    found = state.entities.get(grantee)
    if found is None or found.kind is not EntityKind.PERSON or polity_of(state, grantee) != nation:
        return None
    if not terms.verbs <= authority(state, me, terms.object, terms.object_id):
        return None
    key = delegation_id(state, post, request.key)
    if key in state.delegations or _open(state, post) >= MAX_OPEN:
        return None
    if not request.round <= terms.until <= request.round + timedelta(days=MAX_DAYS):
        return None
    d = Delegation(
        delegation_id=key,
        nation=nation,
        grantor_post=post,
        grantor=me,
        grantee=grantee,
        object=terms.object,
        object_id=terms.object_id,
        verbs=terms.verbs,
        starts=request.round,
        ends=terms.until,
        report=terms.report,
    )
    return [ev.DelegationSet(delegation=d, on=request.round)]


def _take_back(state: State, me: EntityId, request: ActRequest) -> list[ev.Payload] | None:
    from revisionist.core import events as ev

    which = request.params.delegation
    d = state.delegations.get(which) if which is not None else None
    if d is None or d.grantor_post != request.object_id or d.grantor != me:
        return None
    if d.told is not None or not live(state, d, request.round):
        return None
    told = request.round
    moved = d.model_copy(update={"told": told, "revoked_on": told + timedelta(days=NOTICE_DAYS)})
    return [ev.DelegationSet(delegation=moved, on=told)]


def act(state: State, me: EntityId | None, request: ActRequest) -> list[ev.Payload] | None:
    """``hand_over`` or ``take_back`` on the seat's own post, on its own authority, at the
    act's round; None when the seat may not take it."""
    if not on(state) or me is None or request.grant is not None:
        return None
    if request.verb is V.HAND_OVER:
        return _hand_over(state, me, request)
    if request.verb is V.TAKE_BACK:
        return _take_back(state, me, request)
    return None


def walk(state: State, day: date) -> list[ev.Payload]:
    """Every open grant that no longer authorizes on ``day`` closed, in id order: its
    last day passed, its revocation landed, or its maker no longer holds the post."""
    from revisionist.core import events as ev

    if not on(state):
        return []
    out: list[ev.Payload] = []
    for key in sorted(state.delegations):
        d = state.delegations[key]
        if d.closed is None and day >= d.starts and not live(state, d, day):
            out.append(ev.DelegationSet(delegation=d.model_copy(update={"closed": day}), on=day))
    return out


def scope(state: State, d: Delegation) -> Scope:
    """A grant is told to the seats of its maker and of the person lent it, played or
    not, and to nobody else."""
    from revisionist.core.realism import office

    told = frozenset(
        s.seat_id for s in state.seats.values() if s.embodies in (d.grantor, d.grantee)
    )
    return Scope(
        visibility=Visibility.RESTRICTED, known_by=told or frozenset({office.engine_only(state)})
    )


def lent_to(state: State, person: EntityId, day: date) -> tuple[Delegation, ...]:
    """The grants that authorize ``person`` on ``day``, in id order."""
    return tuple(
        state.delegations[k]
        for k in sorted(state.delegations)
        if state.delegations[k].grantee == person and live(state, state.delegations[k], day)
    )


def report(state: State, seat: SeatId, day: date) -> tuple[Question, ...]:
    """Each question a live grant to the seat's person lets him read, as its resolved acts
    left it: no sealed act or choice still waiting appears."""
    held_by = state.seats.get(seat)
    if held_by is None or not on(state):
        return ()
    keys = sorted(
        {
            d.object_id
            for d in lent_to(state, held_by.embodies, day)
            if d.report and d.object_id in state.questions
        }
    )
    return tuple(state.questions[k] for k in keys)


__all__ = [
    "AGENDA",
    "LENDING",
    "MAX_DAYS",
    "MAX_OPEN",
    "NOTICE_DAYS",
    "Delegation",
    "act",
    "acting",
    "authority",
    "delegation_id",
    "held",
    "lent_to",
    "live",
    "named",
    "on",
    "report",
    "scope",
    "walk",
]
