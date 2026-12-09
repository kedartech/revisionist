"""A bounded moving opposition (OPM).

With ``political_opposition`` on, a world may give at most ``MOST`` people nobody plays an
``opposition`` on their cards: a cadence, a reaction delay and an ordered list of moves on
their nation's questions (raise one, amend it, hold it back or force its decision). On a
day its cadence falls on, or ``delay_days`` after a question in its own picture was raised,
the opponent takes the first of its moves the grammar allows it, through the same check
and the same sealed filing as a player's act (GRM), for the round ``delay_days`` on. The
act stays sealed to the opponent's seat until that round resolves it in the fixed order.

A person a player has claimed has no seat of their own to move from, so is played, not
moved. What an opponent reacts to is its own picture: the questions whose changes reach
its seat, never another seat's sealed act. Code decides from the world's order, or from an
injected ``Choose`` in tests; no model is asked.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Self

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import EntityId, SeatId
from revisionist.core.realism.effect import ActObject, ActParams, ActRequest, ActVerb, act_slot

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.realism.question import Question
    from revisionist.core.state import State

MOST = 2
"""The most opponents a world names [proposed]."""
MOST_MOVES = 8
"""The most moves one opponent holds [proposed]."""
VERBS = frozenset({ActVerb.RAISE, ActVerb.AMEND, ActVerb.HOLD_BACK, ActVerb.FORCE_DECISION})
"""The verbs an opponent may take: a question's agenda, never a vote or a decision."""


class Move(Model):
    """One move an opponent may take: a verb on one of its nation's questions, and for
    ``amend`` the words the motion is put in."""

    verb: ActVerb
    question: Label = Field(min_length=1)
    words: str = Field(default="", max_length=300)

    @model_validator(mode="after")
    def _bounded(self) -> Self:
        if self.verb not in VERBS:
            raise ValueError(f"an opponent may not {self.verb.value}")
        if (self.verb is ActVerb.AMEND) != bool(self.words):
            raise ValueError("an amend move, and only an amend move, carries words")
        return self


class Opposition(Model):
    """How a person nobody plays moves against the government: from ``start`` every
    ``every_days``, and ``delay_days`` after a question it sees is raised, taking the first
    of ``moves`` it may. World-authored; read with ``political_opposition`` on."""

    start: date
    every_days: int = Field(ge=1, le=60)
    delay_days: int = Field(ge=1, le=30)
    """The reaction delay, and how far ahead the act is filed: one constant, whatever
    the cause."""
    moves: tuple[Move, ...] = Field(min_length=1, max_length=MOST_MOVES)


Choose = Callable[[EntityId, Sequence[Move]], Move | None]
"""Picks one of the moves an opponent may take today, or none. The closed set it picks
from is what the grammar allows; a pick outside it files nothing."""


def first(person: EntityId, allowed: Sequence[Move]) -> Move | None:
    """The world's order: the first move the opponent may take."""
    return allowed[0] if allowed else None


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.POLITICAL_OPPOSITION in state.rules


def opponents(state: State) -> list[tuple[EntityId, Opposition]]:
    """Each person whose card carries an opposition, by person; none with the rule off."""
    if not on(state):
        return []
    return [
        (person, card.opposition)
        for person, card in sorted(state.cards.items())
        if card.opposition is not None
    ]


def people(state: State) -> list[EntityId]:
    """The opponents, who need a seat to move from."""
    return [person for person, _ in opponents(state)]


def picture(state: State, seat: SeatId) -> list[Question]:
    """The questions whose changes reach ``seat``, by key: what the opponent sees."""
    from revisionist.core.realism import political_round

    return [
        q
        for _, q in sorted(state.questions.items())
        if seat in political_round.question_scope(state, q).known_by
    ]


def stirred(state: State, opposition: Opposition, seat: SeatId, day: date) -> bool:
    """Whether the opponent moves on ``day``: its cadence falls on it, or a question in
    its picture was raised ``delay_days`` before."""
    if day >= opposition.start and (day - opposition.start).days % opposition.every_days == 0:
        return True
    seen = day - timedelta(days=opposition.delay_days)
    return any(q.raised_on == seen for q in picture(state, seat))


def key(day: date) -> str:
    """The key an opponent files under on ``day``: one act a day."""
    return f"opposition-{day.isoformat()}"


def request(person: EntityId, opposition: Opposition, move: Move, day: date) -> ActRequest:
    """The move as the opponent files it on ``day``, for the round ``delay_days`` on."""
    return ActRequest(
        key=key(day),
        verb=move.verb,
        object=ActObject.QUESTION,
        object_id=move.question,
        params=ActParams(words=move.words),
        holder=person,
        round=day + timedelta(days=opposition.delay_days),
    )


def walk(state: State, day: date, choose: Choose = first) -> list[ev.Payload]:
    """Each unplayed opponent's move on ``day``, filed as a sealed act; nothing with
    ``political_opposition`` off, for a claimed opponent, or for one not stirred."""
    from revisionist.core.realism import actors, political_action

    out: list[ev.Payload] = []
    for person, opposition in opponents(state):
        seat = actors.seat_of(state, person)
        if seat is None or not stirred(state, opposition, seat, day):
            continue
        if act_slot(seat, key(day)) in state.political_acts:
            continue  # one act a day: filed already, on a wake that ran this day twice
        allowed = [
            m
            for m in opposition.moves
            if political_action.allowed(state, seat, request(person, opposition, m, day), day)
        ]
        move = choose(person, allowed)
        if move is None or move not in allowed:
            continue
        out += political_action.cabinet_action(
            state, seat, request(person, opposition, move, day), day
        )
    return out


__all__ = [
    "MOST",
    "MOST_MOVES",
    "VERBS",
    "Choose",
    "Move",
    "Opposition",
    "first",
    "key",
    "on",
    "opponents",
    "people",
    "picture",
    "request",
    "stirred",
    "walk",
]
