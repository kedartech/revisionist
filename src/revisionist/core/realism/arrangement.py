"""A nation's arrangement, changed only by consent (ARG).

With ``arrangements`` on, a world declares each nation's arrangement with the cards:
which offices hold each of four permissions, how the offices that consent decide, and
the changes that may be put to them. ``consent`` is whose holders decide a change;
``delegation`` who may hand a portfolio over; ``censor`` who may withhold a
publication; ``portfolio`` which offices hold a portfolio, and so may propose a change.

A change (``ArrangementDelta``) gives or takes one permission from named offices of the
nation, never anything else: no person, nation or office is made or unmade by it. An
office holding a portfolio raises a declared change as a question, decided on its round
by the holders of the consent offices as the arrangement stands when it is raised, never
as it would stand after. A change carried takes effect whole at the next round, and only
on the arrangement it was raised against: once another change has taken effect, it is
void, so two changes carried together never mix. A change refused or void leaves every
permission as it was.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from enum import StrEnum

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, EntityId
from revisionist.core.realism.question import (
    MAX_MEMBERS,
    MAX_NOTICE_DAYS,
    Question,
    QuestionStatus,
    QuestionWay,
)

MAX_PROPOSALS = 24


class Permission(StrEnum):
    CONSENT = "consent"
    DELEGATION = "delegation"
    CENSOR = "censor"
    PORTFOLIO = "portfolio"


Offices = frozenset[AssetId]


class ArrangementDelta(Model):
    """One permission given to some offices and taken from others."""

    permission: Permission
    give: Offices = Field(default=frozenset(), max_length=MAX_MEMBERS)
    take: Offices = Field(default=frozenset(), max_length=MAX_MEMBERS)

    @model_validator(mode="after")
    def _whole(self) -> ArrangementDelta:
        if not self.give and not self.take:
            raise ValueError("a change gives or takes")
        if self.give & self.take:
            raise ValueError("a change gives and takes one office")
        return self


class Proposal(Model):
    """A declared change and where it stands. Only ``against`` (the version it was raised
    against) and ``settled`` move; the rest is the world's."""

    key: Label
    """Also the key of the question it becomes once raised."""
    title: str = Field(min_length=1, max_length=140)
    text: str = Field(min_length=1, max_length=600)
    delta: ArrangementDelta
    notice_days: int = Field(ge=1, le=MAX_NOTICE_DAYS)
    hold_days: int = Field(default=0, ge=0, le=MAX_NOTICE_DAYS)
    """How far past its due day a hold may move its question."""
    default: bool
    """What a consenting holder who has not chosen counts as."""
    against: int | None = None
    settled: bool = False

    @model_validator(mode="after")
    def _raised_first(self) -> Proposal:
        if self.settled and self.against is None:
            raise ValueError("a change is settled once raised")
        return self

    def terms(self) -> tuple[object, ...]:
        return (
            self.key,
            self.title,
            self.text,
            self.delta,
            self.notice_days,
            self.hold_days,
            self.default,
        )


class Arrangement(Model):
    """Which offices of ``nation`` hold each permission, how the consent offices decide,
    and the changes that may be put to them."""

    nation: EntityId
    way: QuestionWay
    consent: Offices = Field(min_length=1, max_length=MAX_MEMBERS)
    delegation: Offices = Field(default=frozenset(), max_length=MAX_MEMBERS)
    censor: Offices = Field(default=frozenset(), max_length=MAX_MEMBERS)
    portfolio: Offices = Field(default=frozenset(), max_length=MAX_MEMBERS)
    proposals: tuple[Proposal, ...] = Field(default=(), max_length=MAX_PROPOSALS)
    version: int = Field(default=0, ge=0)
    """How many changes have taken effect."""

    @model_validator(mode="after")
    def _whole(self) -> Arrangement:
        if self.way is QuestionWay.PERSON and len(self.consent) != 1:
            raise ValueError("one office consents alone")
        keys = [p.key for p in self.proposals]
        if len(keys) != len(set(keys)):
            raise ValueError("a change is named twice")
        return self

    def offices(self, permission: Permission) -> Offices:
        found: Offices = getattr(self, permission.value)
        return found

    def proposal(self, key: str) -> Proposal | None:
        return next((p for p in self.proposals if p.key == key), None)

    def terms(self) -> tuple[object, ...]:
        """What no act changes: the nation, its way, and each change as declared."""
        return (self.nation, self.way, tuple(p.terms() for p in self.proposals))

    def with_proposal(self, proposal: Proposal, **update: object) -> Arrangement:
        kept = tuple(proposal if p.key == proposal.key else p for p in self.proposals)
        return self.model_copy(update={"proposals": kept, **update})


Holder = Callable[[AssetId], EntityId | None]
"""Who holds an office today, or nobody."""


def applied(a: Arrangement, delta: ArrangementDelta) -> Arrangement | None:
    """``a`` with ``delta`` taken whole, one version on; None when it does not fit: an
    office given what it holds, or taken what it lacks, or a way left without consent."""
    held = a.offices(delta.permission)
    if delta.give & held or not delta.take <= held:
        return None
    now = (held - delta.take) | delta.give
    try:
        return Arrangement.model_validate(
            {**a.model_dump(), delta.permission.value: now, "version": a.version + 1}
        )
    except ValueError:
        return None


def deciders(a: Arrangement, holder: Holder) -> frozenset[EntityId]:
    """The holders of the consent offices today; a vacant office has no say."""
    return frozenset(p for p in (holder(o) for o in sorted(a.consent)) if p is not None)


def raised(
    a: Arrangement, key: str, holder: Holder, on_day: date
) -> tuple[Arrangement, Question] | None:
    """The change ``key`` raised on ``on_day`` against ``a`` as it stands: its question,
    for the consent holders of today, and the arrangement marking it raised. None when
    it was raised before or the consent offices have nobody to decide."""
    found = a.proposal(key)
    people = deciders(a, holder)
    if found is None or found.against is not None or not people:
        return None
    if a.way is QuestionWay.PERSON and len(people) != 1:
        return None
    due = on_day + timedelta(days=found.notice_days)
    question = Question(
        key=found.key,
        nation=a.nation,
        title=found.title,
        text=found.text,
        managers=people,
        deciders=people,
        way=a.way,
        notice_days=found.notice_days,
        due=due,
        hold_until=due + timedelta(days=found.hold_days),
        default=found.default,
        status=QuestionStatus.OPEN,
        raised_on=on_day,
    )
    return a.with_proposal(found.model_copy(update={"against": a.version})), question


def settled(a: Arrangement, key: str, carried: bool) -> Arrangement:
    """The change ``key`` settled: taken whole when carried on the version it was raised
    against and it fits, else void, every permission as it was."""
    found = a.proposal(key)
    if found is None or found.against is None or found.settled:
        raise ValueError(f"change {key} is not waiting to settle")
    done = found.model_copy(update={"settled": True})
    taken = applied(a, found.delta) if carried and found.against == a.version else None
    if taken is None:
        return a.with_proposal(done)
    return taken.with_proposal(done)


def waiting(a: Arrangement, questions: dict[str, Question], day: date) -> list[str]:
    """The raised changes whose question was decided before ``day``, in key order."""
    out: list[str] = []
    for p in sorted(a.proposals, key=lambda p: p.key):
        q = questions.get(p.key)
        if p.against is None or p.settled or q is None or q.decided_on is None:
            continue
        if q.decided_on < day:
            out.append(p.key)
    return out


__all__ = [
    "MAX_PROPOSALS",
    "Arrangement",
    "ArrangementDelta",
    "Holder",
    "Permission",
    "Proposal",
    "applied",
    "deciders",
    "raised",
    "settled",
    "waiting",
]
