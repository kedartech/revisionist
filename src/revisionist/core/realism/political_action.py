"""One bounded grammar of political acts (GRM), read with ``political_actions`` on.

A seat acts on one of six kinds of thing, with the verbs ``MATRIX`` lets that kind take:
a question, a post, a person, a holding, an agreement or a domestic group. Each act is
typed (verb, object kind and id, parameters), names the person, grant and round the seat
believes it acts under, and carries a key that makes a retry harmless.

``cabinet_action`` checks the act against today's card and post authority (and, with
``office_remits`` on, against ``remits.authorizes``: the seat's post's remit or a live
grant lent to its person) and files it as
a sealed intent for its round; ``due`` lists a round's acts in the fixed order of
``order_key`` (campaign, round, object, actor), never in the order they arrived; and
``resolve`` turns one act into the existing effects it stands for, checked again by the
same rule. Programs and produced resources are holdings, arrangements are questions,
delegation is a hand-over on a post, publication is publish or withhold on a holding.

Where an existing effect carries the act, an adapter here makes it. The verbs whose
effects later items own (the daily rounds for the rest of a question's states, the
arrangements, delegations, groups, publication and raising) have no handler yet: they
are refused like any act the seat may not take, never accepted as a stub that does
nothing. Every refusal is the same words (``REFUSAL``), so none says whether the object
exists, whether another seat touched it, or which check failed. The office question,
posts, office and route code are called read only.
"""

from collections.abc import Callable
from datetime import date

from revisionist.core import events as ev
from revisionist.core.ids import AssetId, EntityId, OrderId, SeatId, derived_id
from revisionist.core.ontology import EntityKind, EntityStatus
from revisionist.core.realism import office, posts, remits
from revisionist.core.realism.agenda import Ask
from revisionist.core.realism.effect import (
    ActObject,
    ActRequest,
    ActVerb,
    Allocate,
    Appointment,
    Deal,
    Effect,
    PoliticalAct,
    Route,
    RoutedOrder,
    act_slot,
)
from revisionist.core.realism.route import route
from revisionist.core.realism.war import polity_of
from revisionist.core.state import RemovalWay, Rule, State
from revisionist.core.visibility import Scope, private_to

V = ActVerb

MATRIX: dict[ActObject, frozenset[ActVerb]] = {
    ActObject.QUESTION: frozenset(
        {V.RAISE, V.SCHEDULE, V.HOLD_BACK, V.AMEND, V.FORCE_DECISION, V.DECIDE, V.VOTE}
    ),
    ActObject.POST: frozenset({V.APPOINT, V.DISMISS, V.HAND_OVER, V.TAKE_BACK}),
    ActObject.PERSON: frozenset({V.ASK, V.OFFER, V.PRESS, V.THREATEN}),
    ActObject.HOLDING: frozenset({V.ALLOCATE, V.ORDER, V.PUBLISH, V.WITHHOLD}),
    ActObject.AGREEMENT: frozenset({V.PROPOSE, V.SIGN, V.BREAK}),
    ActObject.GROUP: frozenset({V.APPEAL, V.CONCEDE, V.SUPPRESS}),
}
"""Josh's accepted list: which verbs each kind of thing takes. Any other pair is refused."""

REFUSAL = "That act cannot be taken."
"""The one text of every refusal: unknown, hidden, unauthorized, stale or expired."""


class ActRefusedError(ValueError):
    """An act refused, always with ``REFUSAL``, and with no event."""

    def __init__(self) -> None:
        super().__init__(REFUSAL)


Plan = Callable[[State, SeatId, ActRequest, date], list[ev.Payload] | None]
"""A verb's handler: the existing effects the act stands for today, or None when the
seat may not take it. The same call checks it at filing and at its round."""


def on(state: State) -> bool:
    return Rule.POLITICAL_ACTIONS in state.rules


def order_key(state: State, act: PoliticalAct) -> tuple[str, date, str, str, str]:
    """Where an act falls among its round's acts: (campaign, round, object, actor)."""
    r = act.request
    return (state.campaign_id, r.round, r.object.value, r.object_id, act.actor)


def scope(act: PoliticalAct) -> Scope:
    """A filed act is its seat's alone."""
    return private_to(act.actor)


def _holder(state: State, seat: SeatId) -> EntityId | None:
    held = state.seats.get(seat)
    return held.embodies if held is not None else None


def _order_id(state: State, seat: SeatId, request: ActRequest) -> OrderId:
    return OrderId(derived_id("political_act", state.campaign_id, seat, request.key))


def _routed(
    state: State,
    seat: SeatId,
    request: ActRequest,
    day: date,
    ask: Ask,
    routes: frozenset[Route],
) -> list[ev.Payload] | None:
    """The act as an ordinary order of one part, when today's route takes it one of
    ``routes``; the route itself decides authority from the card and its post."""
    part = route(state, seat, ask, day).part
    if part is None or part.route not in routes:
        return None
    order = RoutedOrder(
        order_id=_order_id(state, seat, request), issuer=seat, filed=day, parts=(part,)
    )
    return [ev.OrderRouted(order=order)]


def _said(request: ActRequest) -> str:
    return request.params.words or request.verb.value.replace("_", " ")


COMMAND = frozenset({Route.COMMAND})
ANY_ROUTE = frozenset(Route)


def _question(
    state: State, seat: SeatId, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """``decide`` (one person removes) or ``vote`` (a council's member) on an office
    question: the member's sealed choice, as the office question takes it."""
    q = state.office_questions.get(request.object_id)
    choice = request.params.choice
    if q is None or choice is None:
        return None
    way = office.removal(state, q.post)
    wanted = RemovalWay.PERSON if request.verb is V.DECIDE else RemovalWay.COUNCIL
    if way is None or way.way is not wanted:
        return None
    try:
        return [office.choose(state, seat, q.question_id, choice, day)]
    except ValueError:
        return None


def _office_name(state: State, post: AssetId) -> str | None:
    kept = state.posts.get(post)
    if kept is not None:
        return kept.part.office
    who = posts.holder(state, post)
    return state.cards[who].office if who is not None else None


def _post(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``appoint`` or ``dismiss`` on a post of the seat's own nation, as an appointment
    the seat's own authority must command."""
    if Rule.POSTS not in state.rules or request.object_id not in state.assets:
        return None
    post = AssetId(request.object_id)
    name = _office_name(state, post)
    me = _holder(state, seat)
    if name is None or me is None or office.nation(state, post) != polity_of(state, me):
        return None
    if request.verb is V.APPOINT:
        person = request.params.person
        if person is None or not _person(state, person) or person == posts.holder(state, post):
            return None
        if polity_of(state, person) != polity_of(state, me):
            return None
        effect: Effect = Appointment(person=person, office=name, appoint=True)
    else:
        sitting = posts.holder(state, post)
        if sitting is None or request.params.person not in (None, sitting):
            return None
        effect = Appointment(person=sitting, office=name, appoint=False)
    return _routed(state, seat, request, day, Ask(ask=_said(request), effect=effect), COMMAND)


def _person(state: State, who: EntityId) -> bool:
    found = state.entities.get(who)
    return (
        found is not None
        and found.kind is EntityKind.PERSON
        and found.status is EntityStatus.ACTIVE
    )


def _approach(
    state: State, seat: SeatId, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """``ask``, ``offer``, ``press``, ``threaten``: words to one person, at home or abroad,
    with the cost the seat declares, routed as today's asks to a person are."""
    who = EntityId(request.object_id)
    if not _person(state, who) or who == _holder(state, seat):
        return None
    if request.params.cost is None:
        return None
    ask = Ask(ask=_said(request), target=who)
    return _routed(state, seat, request, day, ask, ANY_ROUTE)


def _holding(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``allocate`` or ``order`` on a holding the seat's person or nation controls, as an
    ordinary order its authority commands."""
    held = state.assets.get(AssetId(request.object_id))
    me = _holder(state, seat)
    effect = request.params.effect
    if held is None or me is None or effect is None:
        return None
    if held.controller not in (me, polity_of(state, me)):
        return None
    if (request.verb is V.ALLOCATE) != isinstance(effect, Allocate):
        return None
    return _routed(state, seat, request, day, Ask(ask=_said(request), effect=effect), COMMAND)


def _propose(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``propose`` an agreement, a foreign counterpart's included, through today's deal
    route and its checks."""
    deal = request.params.effect
    if not isinstance(deal, Deal) or deal.accept or deal.publish is not None:
        return None
    return _routed(state, seat, request, day, Ask(ask=_said(request), effect=deal), ANY_ROUTE)


HANDLERS: dict[ActVerb, Plan] = {
    V.DECIDE: _question,
    V.VOTE: _question,
    V.APPOINT: _post,
    V.DISMISS: _post,
    V.ASK: _approach,
    V.OFFER: _approach,
    V.PRESS: _approach,
    V.THREATEN: _approach,
    V.ALLOCATE: _holding,
    V.ORDER: _holding,
    V.PROPOSE: _propose,
}
"""The verbs an existing effect carries. The rest wait on the items that own them."""


def _plan(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """The act's effects if the seat may take it today, else None. Every check rests on
    the seat's own holder, grant and round, and on the object as the seat may see it."""
    if not on(state) or _holder(state, seat) != request.holder:
        return None
    if not remits.authorizes(state, seat, request, day) or request.round < day:
        return None
    if request.verb not in MATRIX[request.object]:
        return None
    handler = HANDLERS.get(request.verb)
    return handler(state, seat, request, day) if handler is not None else None


def allowed(state: State, seat: SeatId, request: ActRequest, day: date) -> bool:
    """The preview: whether the seat may take the act today. Not a reservation."""
    return _plan(state, seat, request, day) is not None


def cabinet_action(
    state: State, actor: SeatId, request: ActRequest, day: date
) -> tuple[ev.Payload, ...]:
    """The act filed as a sealed intent for its round, scoped by ``scope``; nothing for a
    retry of the same act under the same key. Raises ``ActRefusedError`` otherwise."""
    kept = state.political_acts.get(act_slot(actor, request.key))
    if kept is not None:
        if kept.request != request or not on(state):
            raise ActRefusedError
        return ()
    if _plan(state, actor, request, day) is None:
        raise ActRefusedError
    return (ev.PoliticalActFiled(act=PoliticalAct(request=request, actor=actor, filed=day)),)


def due(state: State, day: date) -> list[PoliticalAct]:
    """The acts whose round is ``day``, in the order they resolve."""
    found = [a for a in state.political_acts.values() if a.request.round == day]
    return sorted(found, key=lambda a: order_key(state, a))


def resolve(state: State, act: PoliticalAct, day: date) -> list[ev.Payload]:
    """The act's effects at its round, checked again by the same rule; nothing when the
    seat may no longer take it."""
    return _plan(state, act.actor, act.request, day) or []


__all__ = [
    "HANDLERS",
    "MATRIX",
    "REFUSAL",
    "ActRefusedError",
    "allowed",
    "cabinet_action",
    "due",
    "on",
    "order_key",
    "resolve",
    "scope",
]
