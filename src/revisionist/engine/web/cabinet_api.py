"""The cabinet board as one seat may see it, with ``office_remits`` on (VSA).

``cabinet_snapshot`` lists six kinds of thing: the nation's questions, its programs, its
groups, its arrangements, the delegations of the seat's own remit and the publications.
Each list is read from what the seat may read: a question by the question's own scope
(``political_round.question_scope``), groups and arrangements from the seat's ``View``
and only through a channel its remit or a live grant opens (``project.held_to``), and a
delegation from the seat's own remit and the grants lent to its person. Programs are the
engine's (``State.programs`` holds no seat's reading) and no publication is kept, so both
lists are sent as unavailable rather than filled.

No list names a person: a delegation says what it lends and to when, not to whom, so the
board does not bring back the peer faces and roster claims the projection hides. Every id
is derived from the campaign, the seat, the kind and the key, so it is salted per seat
and carries no sequence. The verbs offered are those the rules' own checks allow the seat
today for the next round that takes acts: the grammar's preview for a question
(``political_action.allowed``), the remit for anything else (``remits.authorizes``), each
on the seat's own remit or a grant live today. Nothing here files an act.
"""

from collections.abc import Callable
from datetime import date, timedelta

from revisionist.core.ids import SeatId, derived_id
from revisionist.core.project import held_to
from revisionist.core.realism import agreement, groups, political_round, remits
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.effect import ActObject, ActParams, ActRequest, ActVerb
from revisionist.core.realism.political_round import question_scope
from revisionist.core.realism.question import Question, QuestionStatus
from revisionist.core.realism.remits import Channel
from revisionist.core.realism.war import polity_of
from revisionist.core.state import State, View
from revisionist.engine.web.realism_api import CabinetObject, CabinetSection, CabinetSnapshot

PREVIEW = "cabinet-preview"
"""The key of the requests the board asks the rules about; never filed."""

PREVIEW_WORDS = "-"
"""The words an ``amend`` preview proposes, so the check judges the seat, not the text."""


def object_id(state: State, seat: SeatId, kind: str, key: str) -> str:
    """The id ``seat`` sees ``key`` of ``kind`` under: the same on every read, another for
    every other seat."""
    return derived_id(state.campaign_id, "cabinet", seat, kind, key)


def _closed() -> CabinetSection:
    return CabinetSection(available=False, items=[])


def next_round(state: State, today: date) -> date:
    """The first round that still takes acts: today's with rounds off, else the day after
    today or after the last round closed, whichever is later."""
    if not political_round.on(state):
        return today
    last = state.political_round
    return (today if last is None else max(last, today)) + timedelta(days=1)


def _verbs(
    state: State,
    seat: SeatId,
    kind: ActObject,
    key: str,
    today: date,
    allowed: Callable[[ActRequest], bool],
) -> list[str]:
    """The verbs on ``key`` of ``kind`` that ``allowed`` passes for the seat, on its own
    remit or under a grant live today."""
    me = state.seats.get(seat)
    if me is None:
        return []
    lent = [g.key for g in remits.grants_to(state, me.embodies, today)]
    out: list[str] = []
    for verb in sorted(pa.MATRIX[kind]):
        probe = ActRequest(
            key=PREVIEW,
            verb=verb,
            object=kind,
            object_id=key,
            params=ActParams(
                choice=True if verb in (ActVerb.DECIDE, ActVerb.VOTE) else None,
                words=PREVIEW_WORDS if verb is ActVerb.AMEND else "",
            ),
            holder=me.embodies,
            round=next_round(state, today),
        )
        if any(allowed(probe.model_copy(update={"grant": g})) for g in (None, *lent)):
            out.append(verb.value)
    return out


def _remit_verbs(state: State, seat: SeatId, kind: ActObject, key: str, today: date) -> list[str]:
    """The verbs on ``kind`` the seat's remit or a live grant to its person holds."""
    return _verbs(state, seat, kind, key, today, lambda r: remits.authorizes(state, seat, r, today))


def _question_verbs(state: State, seat: SeatId, q: Question, today: date) -> list[str]:
    """The verbs the grammar's preview allows the seat on ``q`` today; ``schedule`` is
    asked about the latest day a hold may move it to."""

    def allowed(r: ActRequest) -> bool:
        if r.verb is ActVerb.SCHEDULE:
            r = r.model_copy(update={"params": r.params.model_copy(update={"day": q.hold_until})})
        return pa.allowed(state, seat, r, today)

    return _verbs(state, seat, ActObject.QUESTION, q.key, today, allowed)


def _questions(state: State, seat: SeatId, today: date) -> CabinetSection:
    shown = [
        q for k, q in sorted(state.questions.items()) if seat in question_scope(state, q).known_by
    ]
    return CabinetSection(
        available=True,
        items=[
            CabinetObject(
                id=object_id(state, seat, "question", q.key),
                label=q.title,
                status=q.status.value,
                due=q.due.isoformat() if q.status is not QuestionStatus.DECIDED else None,
                actions=_question_verbs(state, seat, q, today),
            )
            for q in shown
        ],
    )


def _groups(state: State, view: View, today: date) -> CabinetSection:
    seat = view.viewer
    own = polity_of(state, view.me.embodies)
    if not groups.on(state) or own is None or held_to(state, seat, Channel.GROUPS):
        return _closed()
    return CabinetSection(
        available=True,
        items=[
            CabinetObject(
                id=object_id(state, seat, "group", g.key),
                label=g.name,
                status=g.kind,
                due=None,
                actions=_remit_verbs(state, seat, ActObject.GROUP, g.key, today),
            )
            for g in groups.of(view, own)
        ],
    )


def _arrangements(state: State, view: View, today: date) -> CabinetSection:
    seat = view.viewer
    if not agreement.on(state) or held_to(state, seat, Channel.AGREEMENTS):
        return _closed()
    made = sorted(view.agreements.made.values(), key=lambda x: (x.made, x.agreement_id))
    return CabinetSection(
        available=True,
        items=[
            CabinetObject(
                id=object_id(state, seat, "arrangement", x.agreement_id),
                label=x.wording,
                status="published" if x.published is not None else "sealed",
                due=None,
                actions=_remit_verbs(state, seat, ActObject.AGREEMENT, x.agreement_id, today),
            )
            for x in made
        ],
    )


def _delegations(state: State, seat: SeatId, today: date) -> CabinetSection:
    """What the seat's remit lends ("lent") and what is lent to its person ("held"), each
    to its last day; to whom and from whom are not said."""
    me = state.seats.get(seat)
    if me is None:
        return _closed()
    own = remits.remit_of(state, me.embodies)
    lent = [("lent", g) for g in (own.grants if own is not None else ()) if g.until >= today]
    held = [("held", g) for g in remits.grants_to(state, me.embodies, today)]
    return CabinetSection(
        available=True,
        items=[
            CabinetObject(
                id=object_id(state, seat, f"delegation-{status}", g.key),
                label=", ".join(
                    sorted(c.value for c in g.channels) + [a.object.value for a in g.acts]
                ),
                status=status,
                due=g.until.isoformat(),
                actions=[],
            )
            for status, g in sorted([*lent, *held], key=lambda t: (t[0], t[1].until, t[1].key))
        ],
    )


def cabinet_snapshot(state: State, view: View) -> CabinetSnapshot | None:
    """The seat's cabinet board; None with ``office_remits`` off, so an older game is sent
    what it was before."""
    today = view.in_world_date
    if not remits.on(state) or today is None:
        return None
    seat = view.viewer
    return CabinetSnapshot(
        questions=_questions(state, seat, today),
        programs=_closed(),
        groups=_groups(state, view, today),
        arrangements=_arrangements(state, view, today),
        delegations=_delegations(state, seat, today),
        publications=_closed(),
    )


__all__ = ["cabinet_snapshot", "next_round", "object_id"]
