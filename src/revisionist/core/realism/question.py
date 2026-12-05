"""A nation's open question: a motion put to one person or a council (QDY).

With ``political_rounds`` on, a world declares questions with the cards: each a key, the
nation, the motion, who manages its agenda, who decides it and how, its notice, its due
day, the latest day it may be held back to, and the default a silent member counts as.
The agenda verbs move a question (``political_action``); each world day the walker
decides every open question due that day (``political_round.walk``).

A question is decided on its due round and never before, however early its members
choose: a member's choice is sealed to his seat until then, and a member who has not
chosen, played or not, counts as the world's default. A hold moves the due day once, to
the declared latest day, so no seat holds a question back for ever. ``OfficeQuestion``
(removal from a post) is a different thing and keeps its own sitting.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.ids import EntityId, SeatId

MAX_MEMBERS = 12
MAX_NOTICE_DAYS = 60


class QuestionWay(StrEnum):
    """Who decides: one person (``decide``) or a council by majority (``vote``)."""

    PERSON = "person"
    COUNCIL = "council"


class QuestionStatus(StrEnum):
    PENDING = "pending"
    """Declared but not raised: nothing is decided until a manager raises it."""
    OPEN = "open"
    DECIDED = "decided"


class Question(Model):
    """One question and where it stands. Only the agenda moves: its status, motion text,
    due day, hold and outcome. Its nation, members, way, notice, latest day and default
    are the world's and never change."""

    key: Label
    nation: EntityId
    title: str = Field(min_length=1, max_length=140)
    text: str = Field(min_length=1, max_length=600)
    """The motion as it stands; ``amend`` rewrites it."""
    managers: frozenset[EntityId] = Field(min_length=1, max_length=MAX_MEMBERS)
    """Who may raise, schedule, hold back, amend or force a decision."""
    deciders: frozenset[EntityId] = Field(min_length=1, max_length=MAX_MEMBERS)
    way: QuestionWay
    notice_days: int = Field(ge=1, le=MAX_NOTICE_DAYS)
    """The fewest days from raising to deciding."""
    due: date
    hold_until: date
    """The latest day a hold may move it to."""
    default: bool
    """What a member who has not chosen counts as, and the outcome of a tied council."""
    status: QuestionStatus = QuestionStatus.OPEN
    raised_on: date | None = None
    held: bool = False
    version: int = Field(default=0, ge=0)
    """How many times the motion has been amended; a choice counts only on its version."""
    outcome: bool | None = None
    decided_on: date | None = None

    @model_validator(mode="after")
    def _whole(self) -> Question:
        if self.way is QuestionWay.PERSON and len(self.deciders) != 1:
            raise ValueError("one person decides it alone")
        if self.hold_until < self.due:
            raise ValueError("held back to before it is due")
        if (self.raised_on is None) != (self.status is QuestionStatus.PENDING):
            raise ValueError("a question is raised once it is open")
        if (self.outcome is None) != (self.status is not QuestionStatus.DECIDED):
            raise ValueError("only a decided question has an outcome")
        if (self.decided_on is None) != (self.outcome is None):
            raise ValueError("an outcome has its day")
        return self

    def floor(self) -> date | None:
        """The first day it may be decided: its notice after raising."""
        if self.raised_on is None:
            return None
        return self.raised_on + timedelta(days=self.notice_days)

    def terms(self) -> tuple[object, ...]:
        """What the world fixed and no act changes."""
        return (
            self.key,
            self.nation,
            self.title,
            self.managers,
            self.deciders,
            self.way,
            self.notice_days,
            self.default,
        )


class QuestionChoice(Model):
    """A member's choice on a question, sealed to his seat. A later choice of his
    replaces it; an amendment voids it."""

    question: Label
    person: EntityId
    seat: SeatId
    version: int = Field(ge=0)
    choice: bool
    cast: date

    @property
    def slot(self) -> str:
        return choice_slot(self.question, self.person)


def choice_slot(question: str, person: EntityId) -> str:
    return f"{question}:{person}"


__all__ = [
    "MAX_MEMBERS",
    "MAX_NOTICE_DAYS",
    "Question",
    "QuestionChoice",
    "QuestionStatus",
    "QuestionWay",
    "choice_slot",
]
