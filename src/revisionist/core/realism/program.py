"""A nation's program: its measures and how far they have come (PMG).

With ``political_programs`` on, a world declares programs with the cards: each a key, the
nation, a public summary and a bounded list of measures. A measure is enacted on the first
day its outcome condition holds in state. A condition reads only resolved outcomes (an
agreement in force, support at a line, a holding), never who is playing or what has been
filed, so a proposal counts nothing and a seat played or away moves a program alike.

``walk`` emits each enactment once; the fold refuses a second, so a replay or a repeated
tick cannot count a measure twice. A program carries no person and no aim: a person's aims
stay on his card, private to the seat holding him.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.goals import (
    MAX_DEPTH,
    MAX_PARTS,
    ActOf,
    Ordered,
    WinCondition,
    depth,
    goal_met,
    leaves,
)
from revisionist.core.ids import EntityId

if TYPE_CHECKING:
    from revisionist.core.events import MeasureEnacted
    from revisionist.core.state import State

MAX_MEASURES = 8

UNCOUNTED = (ActOf, Ordered)
"""Checks a measure may not read: they ask who is human, so presence would move them."""


class MeasureStatus(StrEnum):
    PENDING = "pending"
    ENACTED = "enacted"


class Measure(Model):
    """One measure of a program and whether it has been enacted."""

    key: Label
    outcome_condition: WinCondition
    status: MeasureStatus = MeasureStatus.PENDING

    @model_validator(mode="after")
    def _bounded(self) -> Measure:
        if (
            depth(self.outcome_condition) > MAX_DEPTH
            or len(leaves(self.outcome_condition)) > MAX_PARTS
        ):
            raise ValueError(
                f"a measure's condition has at most {MAX_PARTS} checks, {MAX_DEPTH} deep"
            )
        if any(isinstance(leaf, UNCOUNTED) for leaf in leaves(self.outcome_condition)):
            raise ValueError("a measure's condition reads outcomes, not who acted")
        return self


class Program(Model):
    """A nation's public program: what it means to pass, in plain words and as measures."""

    key: Label
    nation: EntityId
    public_summary: str = Field(min_length=1, max_length=280)
    measures: tuple[Measure, ...] = Field(min_length=1, max_length=MAX_MEASURES)

    @model_validator(mode="after")
    def _keyed(self) -> Program:
        keys = [m.key for m in self.measures]
        if len(set(keys)) != len(keys):
            raise ValueError("a program names each measure once")
        return self

    def measure(self, key: str) -> Measure | None:
        return next((m for m in self.measures if m.key == key), None)


def enacted(program: Program) -> int:
    """How many of the program's measures are enacted."""
    return sum(m.status is MeasureStatus.ENACTED for m in program.measures)


def walk(state: State, day: date) -> list[MeasureEnacted]:
    """Each pending measure whose outcome holds today, enacted, programs in key order."""
    from revisionist.core.events import MeasureEnacted
    from revisionist.core.state import Rule

    if Rule.POLITICAL_PROGRAMS not in state.rules:
        return []
    return [
        MeasureEnacted(program=p.key, measure=m.key, on=day)
        for p in sorted(state.programs.values(), key=lambda p: p.key)
        for m in p.measures
        if m.status is MeasureStatus.PENDING and goal_met(state, m.outcome_condition)
    ]


__all__ = [
    "MAX_MEASURES",
    "Measure",
    "MeasureStatus",
    "Program",
    "enacted",
    "walk",
]
