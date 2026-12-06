"""One cabinet crisis (CRS), with ``cabinet_crisis`` on.

The world declares one bounded crisis: the crisis mandate that starts it, the offices
that answer it (each a role with its permitted choices and a silent default), a count
of rounds, and an outcome table. The crisis starts the day its mandate is first issued,
once. Each round runs on the daily political clock in three steps: it is set, its due
day is fixed in the walk of the first wake after it was set (so every seat reads the
last result before it chooses, whatever the wake length), and on its due day it is
drawn. Each seat holding a role files its own sealed choice; a later one replaces it.
The draw reads every role's choice, or its default for a role nobody chose for, in a
fixed order, and the outcome's weights from the world table, with a draw keyed on the
campaign, the crisis and the round. An outcome enacts only the program measures it
declares and sends one dated paper to the nation's seats, the same whoever chose.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, DocumentId, EntityId, SeatId, derived_id

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.state import State
    from revisionist.core.visibility import Scope

MAX_ROUNDS = 6
MAX_NOTICE_DAYS = 30
MAX_ROLES = 6
MAX_CHOICES = 6
MAX_OUTCOMES = 8
MAX_WEIGHT = 100
REFUSAL = "That choice cannot be made."


class CrisisStatus(StrEnum):
    WAITING = "waiting"
    """The round is set; its due day is fixed in the next wake's walk."""
    OPEN = "open"
    """The round's due day is fixed."""
    CLOSED = "closed"


class CrisisRole(Model):
    """An office's part in the crisis: the post that holds it, what it may choose, and
    what stands when its holder does not choose."""

    key: Label
    post: AssetId
    choices: tuple[Label, ...] = Field(min_length=1, max_length=MAX_CHOICES)
    default: Label

    @model_validator(mode="after")
    def _shape(self) -> CrisisRole:
        if len(set(self.choices)) != len(self.choices):
            raise ValueError(f"role {self.key}: a choice is named twice")
        if self.default not in self.choices:
            raise ValueError(f"role {self.key}: the default is not one of its choices")
        return self


class CrisisMeasure(Model):
    program: Label
    measure: Label


class CrisisOutcome(Model):
    key: Label
    text: str = Field(min_length=1, max_length=200)
    enact: tuple[CrisisMeasure, ...] = ()
    ends: bool = False
    """The crisis closes with this outcome, before its last round."""


class CrisisRow(Model):
    """A line of the outcome table: a role's choice adds weight to an outcome."""

    role: Label
    choice: Label
    outcome: Label
    weight: int = Field(ge=0, le=MAX_WEIGHT)


class Crisis(Model):
    key: Label
    name: str = Field(min_length=1, max_length=60)
    nation: EntityId
    mandate: Label
    """The key of the crisis mandate whose first issue starts it."""
    rounds: int = Field(ge=1, le=MAX_ROUNDS)
    notice_days: int = Field(ge=0, le=MAX_NOTICE_DAYS)
    roles: tuple[CrisisRole, ...] = Field(min_length=1, max_length=MAX_ROLES)
    outcomes: tuple[CrisisOutcome, ...] = Field(min_length=1, max_length=MAX_OUTCOMES)
    table: tuple[CrisisRow, ...] = ()
    fallback: Label
    """The outcome when no outcome has weight."""

    @model_validator(mode="after")
    def _shape(self) -> Crisis:
        roles = {r.key: r for r in self.roles}
        outcomes = {o.key for o in self.outcomes}
        if len(roles) != len(self.roles) or len(outcomes) != len(self.outcomes):
            raise ValueError(f"crisis {self.key}: a role or an outcome is named twice")
        if self.fallback not in outcomes:
            raise ValueError(f"crisis {self.key}: the fallback is not an outcome")
        for row in self.table:
            role = roles.get(row.role)
            if role is None or row.choice not in role.choices or row.outcome not in outcomes:
                raise ValueError(f"crisis {self.key}: a table row names no declared choice")
        return self

    def role(self, key: str) -> CrisisRole | None:
        return next((r for r in self.roles if r.key == key), None)

    def outcome(self, key: str) -> CrisisOutcome | None:
        return next((o for o in self.outcomes if o.key == key), None)


class CrisisResult(Model):
    round: int = Field(ge=1, le=MAX_ROUNDS)
    outcome: Label
    on: date


class CrisisRun(Model):
    """The crisis as it stands: its current round, that round's step, and every result."""

    crisis: Label
    round: int = Field(ge=1, le=MAX_ROUNDS)
    status: CrisisStatus
    ready: int = Field(ge=0)
    """The first wake whose walk may fix the round's due day."""
    due: date | None = None
    results: tuple[CrisisResult, ...] = ()

    @model_validator(mode="after")
    def _shape(self) -> CrisisRun:
        if (self.status is CrisisStatus.OPEN) != (self.due is not None):
            raise ValueError(f"crisis {self.crisis}: a due day only on an open round")
        done = len(self.results)
        if done != (self.round if self.status is CrisisStatus.CLOSED else self.round - 1):
            raise ValueError(f"crisis {self.crisis}: round {self.round} with {done} results")
        return self


class CrisisChoice(Model):
    """A seat's sealed choice for one role in one round."""

    crisis: Label
    round: int = Field(ge=1, le=MAX_ROUNDS)
    role: Label
    seat_id: SeatId
    choice: Label
    on: date


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.CABINET_CRISIS in state.rules


def slot(crisis: str, round_: int, role: str) -> str:
    """A role's place for its round's choice: a later choice replaces the earlier."""
    return f"{crisis}:{round_}:{role}"


def order_key(state: State, choice: CrisisChoice) -> tuple[str, int, str, str]:
    """The fixed order choices are read in: campaign, round, object, actor."""
    return (str(state.campaign_id), choice.round, choice.crisis, choice.role)


def follows(was: CrisisRun | None, run: CrisisRun) -> bool:
    """Whether ``run`` is the one next step from ``was``: started once, a round's due day
    fixed once, a round drawn once and only after it was open."""
    if was is None:
        return run.round == 1 and run.status is CrisisStatus.WAITING
    if was.status is CrisisStatus.WAITING:
        return (
            run.status is CrisisStatus.OPEN
            and run.round == was.round
            and run.results == was.results
        )
    if was.status is CrisisStatus.OPEN:
        drawn = run.results[: len(was.results)] == was.results
        if not drawn or len(run.results) != len(was.results) + 1:
            return False
        last = run.results[-1]
        if last.round != was.round or was.due is None or last.on < was.due:
            return False
        if run.status is CrisisStatus.CLOSED:
            return run.round == was.round
        return run.status is CrisisStatus.WAITING and run.round == was.round + 1
    return False


def _started(state: State, crisis: Crisis) -> bool:
    """The linked crisis mandate has reached a seat. The mandate id is formed as
    ``mandates.issue_due`` forms it."""
    if crisis.mandate not in state.templates:
        return False
    ids = {derived_id(state.campaign_id, "mandate", crisis.mandate, s) for s in state.seats}
    return any(m in state.mandates for m in ids)


def holds(state: State, seat: SeatId, role: CrisisRole) -> bool:
    from revisionist.core.realism import posts

    held = state.seats.get(seat)
    return held is not None and posts.holder(state, role.post) == held.embodies


def choose(
    state: State, seat: SeatId, crisis_key: str, role_key: str, choice: str, day: date
) -> ev.CrisisChoiceFiled:
    """The seat's sealed choice for its role in the current round. Raises ``ValueError``
    with the seat's words when the seat does not hold the role (holder), the choice is
    not the role's (grant), or no round is open (round)."""
    from revisionist.core import events as ev

    crisis = state.crises.get(crisis_key)
    run = state.crisis_runs.get(crisis_key)
    role = crisis.role(role_key) if crisis is not None else None
    if not on(state) or crisis is None or role is None or not holds(state, seat, role):
        raise ValueError(REFUSAL)
    if choice not in role.choices or run is None or run.status is CrisisStatus.CLOSED:
        raise ValueError(REFUSAL)
    filed = CrisisChoice(
        crisis=crisis_key, round=run.round, role=role_key, seat_id=seat, choice=choice, on=day
    )
    return ev.CrisisChoiceFiled(choice=filed)


def picks(state: State, crisis: Crisis, round_: int) -> dict[str, str]:
    """Each role's choice for the round, or its default: the same for a human, an aide
    and code, since the walker reads only what was filed."""
    filed = [
        c
        for r in crisis.roles
        if (c := state.crisis_choices.get(slot(crisis.key, round_, r.key))) is not None
    ]
    chosen = {c.role: c.choice for c in sorted(filed, key=lambda c: order_key(state, c))}
    return {r.key: chosen.get(r.key, r.default) for r in crisis.roles}


def weights(crisis: Crisis, picked: dict[str, str]) -> list[tuple[str, int]]:
    """Each outcome's weight from the world table for these choices, in declared order."""
    return [
        (
            o.key,
            sum(
                r.weight
                for r in crisis.table
                if r.outcome == o.key and picked.get(r.role) == r.choice
            ),
        )
        for o in crisis.outcomes
    ]


def draw(state: State, crisis: Crisis, round_: int, picked: dict[str, str]) -> CrisisOutcome:
    from revisionist.core.realism.resolvers import friction

    weighed = weights(crisis, picked)
    total = sum(w for _, w in weighed)
    fallback = crisis.outcome(crisis.fallback)
    assert fallback is not None  # the crisis's validator holds it
    if total == 0:
        return fallback
    roll = friction(state, "crisis", crisis.key, round_, n=total)
    for key, w in weighed:
        if roll < w:
            found = crisis.outcome(key)
            assert found is not None
            return found
        roll -= w
    return fallback


def walk(state: State, day: date) -> list[ev.Payload]:
    """Each crisis's one step for the day: started, its round's due day fixed, or drawn."""
    from revisionist.core import events as ev

    if not on(state):
        return []
    out: list[ev.Payload] = []
    for key in sorted(state.crises):
        crisis = state.crises[key]
        run = state.crisis_runs.get(key)
        if run is None:
            if _started(state, crisis):
                begun = CrisisRun(
                    crisis=key, round=1, status=CrisisStatus.WAITING, ready=state.tick + 1
                )
                out.append(ev.CrisisSet(run=begun))
        elif run.status is CrisisStatus.WAITING and state.tick >= run.ready:
            due = day + timedelta(days=crisis.notice_days)
            out.append(
                ev.CrisisSet(run=run.model_copy(update={"status": CrisisStatus.OPEN, "due": due}))
            )
        elif run.status is CrisisStatus.OPEN and run.due is not None and day >= run.due:
            out.extend(_resolve(state, crisis, run, day))
    return out


def _resolve(state: State, crisis: Crisis, run: CrisisRun, day: date) -> list[ev.Payload]:
    from revisionist.core import events as ev
    from revisionist.core.realism.program import MeasureStatus

    outcome = draw(state, crisis, run.round, picks(state, crisis, run.round))
    results = (*run.results, CrisisResult(round=run.round, outcome=outcome.key, on=day))
    if outcome.ends or run.round == crisis.rounds:
        after = CrisisRun(
            crisis=crisis.key,
            round=run.round,
            status=CrisisStatus.CLOSED,
            ready=run.ready,
            results=results,
        )
    else:
        after = CrisisRun(
            crisis=crisis.key,
            round=run.round + 1,
            status=CrisisStatus.WAITING,
            ready=state.tick + 1,
            results=results,
        )
    out: list[ev.Payload] = [ev.CrisisSet(run=after)]
    for ref in outcome.enact:
        program = state.programs.get(ref.program)
        measure = program.measure(ref.measure) if program is not None else None
        if measure is not None and measure.status is MeasureStatus.PENDING:
            out.append(ev.MeasureEnacted(program=ref.program, measure=ref.measure, on=day))
    out.extend(_paper(state, crisis, run.round, outcome, day))
    return out


def paper_id(state: State, crisis: str, round_: int) -> DocumentId:
    return DocumentId(derived_id(state.campaign_id, "crisis", crisis, round_))


def _paper(
    state: State, crisis: Crisis, round_: int, outcome: CrisisOutcome, day: date
) -> list[ev.Payload]:
    """The round's result, told to the nation's seats: never who chose what."""
    from revisionist.core import events as ev
    from revisionist.core.realism import office
    from revisionist.core.realism.card import ChannelKind
    from revisionist.core.realism.document import (
        BodyField,
        Classification,
        DocumentKind,
        DocumentTruth,
        DocumentView,
    )
    from revisionist.core.visibility import Scope, Visibility

    doc_id = paper_id(state, crisis.key, round_)
    if doc_id in state.documents:
        return []
    seats = office.seats(state, crisis.nation) or frozenset({office.engine_only(state)})
    title = f"{crisis.name}: round {round_}"
    view = DocumentView(
        doc_id=doc_id,
        kind=DocumentKind.MEMO,
        author=crisis.nation,
        issued=day,
        arrives=day,
        channel=ChannelKind.CABLE,
        classification=Classification.CONFIDENTIAL,  # [proposed]
        title=title if len(title) <= 60 else title[:59] + "\N{HORIZONTAL ELLIPSIS}",
        body=(
            BodyField(label="Round", value=f"{round_} of {crisis.rounds}"),
            BodyField(label="Outcome", value=outcome.text[:120]),
            BodyField(label="Dated", value=day.isoformat()),
        ),
        scope=Scope(visibility=Visibility.RESTRICTED, known_by=seats),
    )
    return [ev.DocumentIssued(document=view, truth=DocumentTruth(doc_id=doc_id))]


def scope(state: State) -> Scope:
    """The crisis's steps are engine only: a seat learns of a round from its paper."""
    from revisionist.core.realism import office
    from revisionist.core.visibility import private_to

    return private_to(office.engine_only(state))


__all__ = [
    "MAX_ROUNDS",
    "REFUSAL",
    "Crisis",
    "CrisisChoice",
    "CrisisMeasure",
    "CrisisOutcome",
    "CrisisResult",
    "CrisisRole",
    "CrisisRow",
    "CrisisRun",
    "CrisisStatus",
    "choose",
    "draw",
    "follows",
    "holds",
    "on",
    "order_key",
    "paper_id",
    "picks",
    "scope",
    "slot",
    "walk",
    "weights",
]
