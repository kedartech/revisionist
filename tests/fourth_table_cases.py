"""The units the equal-tables proof counts with, kept apart from the games that feed them.

A seat's **live item** is a choice its own view offers now whose dated consequence is still
unresolved. A **decision** is one consequential choice: an actor's choices on one object, due
on one day, in one family of verbs, count once however many menu options, retries or
re-filings carried them. A decision counts only when the board shows an attributable change
by its due day: its own outcome record, with different values before and after. A receipt,
a refusal or an unchanged board counts nothing.

The pass mark (Josh, 30 Nov): every seat has at least one live item at every wake opening,
makes at least two decisions a wake, sees at least one outcome a wake after the opening one,
and the largest seat total over the game is at most 1.5 times the smallest; a zero total
fails without dividing.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

RATIO = 1.5
"""The largest seat total over the smallest, at most (Josh, 30 Nov)."""
LIVE_FLOOR = 1
"""Live items each seat has at each wake opening, at least (Josh, 30 Nov)."""
DECISION_FLOOR = 2
"""Decisions each seat makes each wake, at least (Josh, 30 Nov)."""
OUTCOME_FLOOR = 1
"""Outcomes each seat sees each wake after the opening one, at least (Josh, 30 Nov)."""

FAMILY: Mapping[str, str] = {
    "raise": "agenda",
    "schedule": "agenda",
    "hold_back": "agenda",
    "amend": "agenda",
    "force_decision": "agenda",
    "decide": "choice",
    "vote": "choice",
    "appoint": "post",
    "dismiss": "post",
    "hand_over": "grant",
    "take_back": "grant",
    "ask": "approach",
    "offer": "approach",
    "press": "approach",
    "threaten": "approach",
    "allocate": "allocation",
    "order": "order",
    "publish": "paper",
    "withhold": "paper",
    "suppress": "paper",
    "propose": "agreement",
    "sign": "agreement",
    "break": "agreement",
    "appeal": "appeal",
    "concede": "appeal",
}
"""Each verb's decision family: two verbs of one family on one object and due day are
alternative answers to one decision, not two decisions. A card's own form is family
``form``."""


@dataclass(frozen=True)
class Offer:
    """One thing a seat's own view shows at a wake opening."""

    seat: str
    object: str
    due: date | None
    actions: tuple[str, ...]
    """The verbs or forms the view lets the seat take on it now; empty when none."""
    resolved: bool = False


@dataclass(frozen=True)
class Choice:
    """One choice a seat filed: one menu option, one retry or one re-filing."""

    wake: int
    seat: str
    object: str
    due: date
    verb: str
    option: str
    """What was picked within the verb: a ballot side, a form's filling; never counted."""
    provenance: str
    """The record of the filing: an order id or a sealed act's slot."""


@dataclass(frozen=True)
class Outcome:
    """A change the board records on an object, with what caused it."""

    object: str
    on: date
    before: str
    after: str
    provenance: str


@dataclass(frozen=True)
class Decision:
    wake: int
    seat: str
    object: str
    due: date
    family: str
    provenance: tuple[str, ...]
    outcome: Outcome | None
    """The board's change that settles it; None while it has none."""


@dataclass(frozen=True)
class Failure:
    """One place the pass mark is not met."""

    rule: str
    seat: str
    wake: int | None
    detail: str


def family(verb: str) -> str:
    return FAMILY.get(verb, "form")


def live_items(seat: str, offers: Iterable[Offer]) -> int:
    """The seat's live items: from its own view only, each object once."""
    return len(
        {(o.object, o.due) for o in offers if o.seat == seat and o.actions and not o.resolved}
    )


def settles(outcome: Outcome, provenance: Iterable[str], due: date) -> bool:
    """The outcome is the decision's own, lands by its due day and changes the board."""
    return (
        outcome.provenance in set(provenance)
        and outcome.on <= due
        and outcome.before != outcome.after
    )


def decisions(choices: Sequence[Choice], outcomes: Sequence[Outcome]) -> list[Decision]:
    """The choices grouped into decisions, each with the outcome that settles it."""
    grouped: dict[tuple[str, str, date, str], list[Choice]] = {}
    for c in choices:
        grouped.setdefault((c.seat, c.object, c.due, family(c.verb)), []).append(c)
    out: list[Decision] = []
    for (seat, obj, due, fam), cs in grouped.items():
        provenance = tuple(dict.fromkeys(c.provenance for c in cs))
        found = next(
            (o for o in outcomes if o.object == obj and settles(o, provenance, due)),
            None,
        )
        out.append(Decision(min(c.wake for c in cs), seat, obj, due, fam, provenance, found))
    return out


def counted(found: Iterable[Decision]) -> list[Decision]:
    """The decisions that count: those the board settled."""
    return [d for d in found if d.outcome is not None]


def per_wake(found: Iterable[Decision], seats: Sequence[str], wakes: int) -> dict[str, list[int]]:
    """Counted decisions by seat and wake."""
    table = {s: [0] * wakes for s in seats}
    for d in counted(found):
        if d.seat in table and 0 <= d.wake < wakes:
            table[d.seat][d.wake] += 1
    return table


def ratio(totals: Mapping[str, int]) -> float | None:
    """The largest total over the smallest; None when a seat has none."""
    if not totals or min(totals.values()) <= 0:
        return None
    return max(totals.values()) / min(totals.values())


def seen_outcomes(
    seat: str, wake: int, found: Iterable[Decision], wake_days: Sequence[date]
) -> int:
    """Outcomes of the seat's decisions that land in the world days the wake covers."""
    start = wake_days[wake]
    end = wake_days[wake + 1] if wake + 1 < len(wake_days) else date.max
    return sum(
        1
        for d in counted(found)
        if d.seat == seat and d.outcome is not None and start < d.outcome.on <= end
    )


def bar(
    seats: Sequence[str],
    wakes: int,
    offers: Mapping[int, Sequence[Offer]],
    found: Sequence[Decision],
    wake_days: Sequence[date],
) -> list[Failure]:
    """Every place the pass mark fails, wake by wake and over the game."""
    fails: list[Failure] = []
    table = per_wake(found, seats, wakes)
    for n in range(wakes):
        for s in seats:
            live = live_items(s, offers.get(n, ()))
            if live < LIVE_FLOOR:
                fails.append(Failure("live item", s, n, f"{live} live at the opening"))
            if table[s][n] < DECISION_FLOOR:
                fails.append(Failure("decisions", s, n, f"{table[s][n]} counted"))
            if n > 0:
                seen = seen_outcomes(s, n - 1, found, wake_days)
                if seen < OUTCOME_FLOOR:
                    fails.append(Failure("outcome", s, n, f"{seen} seen"))
    for d in found:
        if d.outcome is None:
            fails.append(
                Failure("unresolved", d.seat, d.wake, f"{d.object} due {d.due.isoformat()}")
            )
    totals = {s: sum(table[s]) for s in seats}
    r = ratio(totals)
    if r is None:
        zero = [s for s in seats if totals[s] <= 0]
        fails.append(Failure("ratio", ", ".join(zero), None, "a seat has no counted decision"))
    elif r > RATIO:
        fails.append(Failure("ratio", "", None, f"{r:.2f} over {RATIO}"))
    return fails
