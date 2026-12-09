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
on the seat's own remit or a grant live today.

``reply`` files one act on a thing of the board (``cabinet-act``): the seat comes from
the session, the thing from its salted id among those the seat may see, and the holder,
grant and round from the state just loaded, never from the body. The act is a sealed
intent for the next round, resolved there in the grammar's fixed order. Every refusal,
whatever its reason, is the one ``REFUSED`` text, so a refusal tells nothing of a thing
the seat may not see.
"""

import re
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from revisionist.core.ids import CampaignId, SeatId, derived_id
from revisionist.core.project import held_to, project
from revisionist.core.realism import agreement, groups, political_round, remits
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.effect import ActObject, ActParams, ActRequest, ActVerb, act_slot
from revisionist.core.realism.political_round import question_scope
from revisionist.core.realism.question import Question, QuestionStatus
from revisionist.core.realism.remits import Channel
from revisionist.core.realism.war import polity_of
from revisionist.core.state import State, View
from revisionist.engine import realism_tick
from revisionist.engine.store import EventStore, StoreError, load_state
from revisionist.engine.web.realism_api import CabinetObject, CabinetSection, CabinetSnapshot

ACT = "cabinet-act"
"""The realism action that files a political act on a thing of the cabinet board."""

REFUSED = "That cannot be done now."  # [proposed]
"""The one reply to every refused act: unknown, unauthorized, stale, expired or malformed."""

RECEIVED = "Sealed for the round of {day}."  # [proposed]

KINDS = {
    "question": ActObject.QUESTION,
    "group": ActObject.GROUP,
    "arrangement": ActObject.AGREEMENT,
}
"""The board's lists an act may name, by the ``object_kind`` the request gives."""

REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
WORDS_MAX = 300
COST_MAX = 100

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


def _seen(state: State, view: View, kind: str, today: date) -> dict[str, tuple[str, str]]:
    """The things of ``kind`` on the seat's board, by the id the seat sees: key and label."""
    seat = view.viewer
    found: list[tuple[str, str]] = []
    if kind == "question":
        found = [
            (q.key, q.title)
            for q in state.questions.values()
            if seat in question_scope(state, q).known_by
        ]
    elif kind == "group":
        own = polity_of(state, view.me.embodies)
        if groups.on(state) and own is not None and not held_to(state, seat, Channel.GROUPS):
            found = [(g.key, g.name) for g in groups.of(view, own)]
    elif kind == "arrangement":
        if agreement.on(state) and not held_to(state, seat, Channel.AGREEMENTS):
            found = [(x.agreement_id, x.wording) for x in view.agreements.made.values()]
    return {object_id(state, seat, kind, key): (key, label) for key, label in found}


def _params(raw: Any) -> ActParams:
    """The act's choice, words, cost and day, each checked at the boundary: a cost is a
    whole number and a day a calendar date. Raises ``ValueError``."""
    if not isinstance(raw, dict) or not set(raw) <= {"choice", "words", "cost", "day"}:
        raise ValueError(REFUSED)
    choice, words = raw.get("choice"), raw.get("words", "")
    cost, day = raw.get("cost"), raw.get("day")
    if choice is not None and not isinstance(choice, bool):
        raise ValueError(REFUSED)
    if not isinstance(words, str) or len(words.strip()) > WORDS_MAX:
        raise ValueError(REFUSED)
    if cost is not None and (
        isinstance(cost, bool) or not isinstance(cost, int) or not 0 <= cost <= COST_MAX
    ):
        raise ValueError(REFUSED)
    if day is not None and not isinstance(day, str):
        raise ValueError(REFUSED)
    try:
        when = date.fromisoformat(day) if day is not None else None
    except ValueError:
        raise ValueError(REFUSED) from None
    return ActParams(choice=choice, words=words.strip(), cost=cost, day=when)


def act_args(state: State, seat: SeatId, body: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """The act ``body`` asks for, checked against what the seat sees today, as the args
    ``act`` files and a label. Raises ``ValueError(REFUSED)``."""
    today = state.in_world_date
    if today is None or not pa.on(state) or not remits.on(state) or seat not in state.seats:
        raise ValueError(REFUSED)
    kind, verb, rid = body.get("object_kind"), body.get("verb"), body.get("request_id")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(REFUSED)
    if not isinstance(rid, str) or REQUEST_ID.fullmatch(rid) is None:
        raise ValueError(REFUSED)
    try:
        taken = ActVerb(str(verb))
    except ValueError:
        raise ValueError(REFUSED) from None
    seen = _seen(state, project(state, seat), kind, today).get(str(body.get("object_id")))
    if seen is None:
        raise ValueError(REFUSED)
    key, label = seen
    params = _params(body.get("params", {}))
    args = {
        "object_kind": kind,
        "key": key,
        "verb": taken.value,
        "params": params.model_dump(mode="json"),
        "request_id": rid,
    }
    return args, f"{taken.value.replace('_', ' ').capitalize()}: {label}"


def _when(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def act(store: EventStore, campaign_id: CampaignId, seat: SeatId, args: dict[str, Any]) -> str:
    """File the act of ``args`` for the seat from the state just loaded, on its own remit or
    the first grant live today that allows it; the original receipt for a retry under the
    same request id. Raises ``ValueError(REFUSED)``."""
    state = load_state(store, campaign_id)
    today, me = state.in_world_date, state.seats.get(seat)
    if today is None or me is None or not pa.on(state) or not remits.on(state):
        raise ValueError(REFUSED)
    kind, verb = KINDS[args["object_kind"]], ActVerb(args["verb"])
    params = ActParams.model_validate(args["params"])
    kept = state.political_acts.get(act_slot(seat, args["request_id"]))
    if kept is not None:
        asked = kept.request
        if (asked.verb, asked.object, asked.object_id, asked.params) != (
            verb,
            kind,
            args["key"],
            params,
        ):
            raise ValueError(REFUSED)
        return RECEIVED.format(day=_when(asked.round))
    base = ActRequest(
        key=args["request_id"],
        verb=verb,
        object=kind,
        object_id=args["key"],
        params=params,
        holder=me.embodies,
        round=next_round(state, today),
    )
    lent = [g.key for g in remits.grants_to(state, me.embodies, today)]
    tried = (base.model_copy(update={"grant": g}) for g in (None, *lent))
    request = next((r for r in tried if pa.allowed(state, seat, r, today)), None)
    if request is None:
        raise ValueError(REFUSED)
    try:
        realism_tick.cabinet_action(store, campaign_id, seat, request)
    except (pa.ActRefusedError, StoreError):
        raise ValueError(REFUSED) from None
    return RECEIVED.format(day=_when(request.round))


def reply(store: EventStore, state: State, seat: SeatId, body: dict[str, Any]) -> dict[str, Any]:
    """The ``cabinet-act`` call: the receipt or the one refusal, and the seat's board read
    again after it."""
    try:
        args, _ = act_args(state, seat, body)
        said, refused = act(store, state.campaign_id, seat, args), False
    except ValueError:
        said, refused = REFUSED, True
    after = load_state(store, state.campaign_id)
    return {
        "reply": said,
        "refused": refused,
        "cabinet": cabinet_snapshot(after, project(after, seat)),
    }


__all__ = [
    "ACT",
    "REFUSED",
    "act",
    "act_args",
    "cabinet_snapshot",
    "next_round",
    "object_id",
    "reply",
]
