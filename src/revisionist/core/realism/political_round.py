"""Daily political rounds (QDY).

With ``political_rounds`` on, every world day the walker walks is one political round.
A seat's act is a sealed intent dated for a round (``political_action``); the walker
resolves a round's acts on that day in the fixed order of ``political_action.order_key``
and then closes the round (``political_round_closed``). The last round closed is the
round cursor: no act is filed for it or for any round before it, so an act filed once a
wake is done reaches nothing before the next day walked, and a seat that is there when
others are not gains no earlier round. Every seat files the same way, whether a person,
the aide or the engine plays it, and a round closes whether or not anyone acted in it.

Rounds start on the first day walked with the rule on; no round before it is closed or
resolved. With the rule off nothing here runs, and a round is the day its act names.

A nation's question (``question``) is decided here, on its due round, after that round's
acts and before it closes: each member's sealed choice on the motion as it stands, and
for every member who has not chosen, played or not, the world's default. A council
carries a motion by a majority of all its members; with none either way the default
holds. Nothing is decided early, so no seat that chose first, or watched, gains by it.
"""

from datetime import date

from revisionist.core import events as ev
from revisionist.core.realism import office
from revisionist.core.realism.question import (
    Question,
    QuestionStatus,
    QuestionWay,
    choice_slot,
)
from revisionist.core.state import Rule, State
from revisionist.core.visibility import Scope, Visibility


def on(state: State) -> bool:
    return Rule.POLITICAL_ROUNDS in state.rules


def shut(state: State, round_on: date, today: date) -> bool:
    """Whether the round of ``round_on`` takes no more acts: with rounds on, today's
    round and every round up to the last one closed."""
    if not on(state):
        return False
    last = state.political_round
    return round_on <= (today if last is None else max(last, today))


def outcome(state: State, q: Question) -> bool:
    """The question's outcome from its members' choices on its motion as it stands, a
    silent member counting as the default."""
    yes = 0
    for person in sorted(q.deciders):
        found = state.question_choices.get(choice_slot(q.key, person))
        chose = found.choice if found is not None and found.version == q.version else q.default
        yes += chose
    if q.way is QuestionWay.PERSON:
        return yes == 1
    members = len(q.deciders)
    if 2 * yes > members:
        return True
    if 2 * (members - yes) > members:
        return False
    return q.default


def decide(state: State, day: date) -> list[ev.Payload]:
    """Every open question due by ``day``, decided, in key order."""
    out: list[ev.Payload] = []
    for key in sorted(state.questions):
        q = state.questions[key]
        if q.status is not QuestionStatus.OPEN or q.due > day:
            continue
        done = q.model_copy(
            update={
                "status": QuestionStatus.DECIDED,
                "outcome": outcome(state, q),
                "decided_on": day,
            }
        )
        out.append(ev.QuestionSet(question=done))
    return out


def question_scope(state: State, q: Question) -> Scope:
    """A question's changes go to the seats of its nation, or to no seat."""
    held = office.seats(state, q.nation) or frozenset({office.engine_only(state)})
    return Scope(visibility=Visibility.RESTRICTED, known_by=held)


def walk(state: State, day: date) -> list[ev.Payload]:
    """The day's questions decided and its round closed, after its acts have resolved;
    nothing with rounds off."""
    if not on(state):
        return []
    return [*decide(state, day), ev.PoliticalRoundClosed(on=day)]


__all__ = ["decide", "on", "outcome", "question_scope", "shut", "walk"]
