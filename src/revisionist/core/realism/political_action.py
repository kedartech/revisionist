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
same rule. Programs and produced resources are holdings, arrangements are questions
(a change to one is raised by a portfolio holder and settled by ``settle`` at the round
after its question is decided, ARG),
delegation is a hand-over on a post (``hand_over`` and ``take_back``, made by
``delegation`` with ``delegations`` on, DLG), publication is publish or withhold on a
holding. An act naming a grant of ``delegation`` is taken on its lender's authority, as
he holds it at the act's round, and only on the thing and verbs the grant lends.

Where an existing effect carries the act, an adapter here makes it. An appeal, a
concession or a suppression of a domestic group moves it by the world's table
(``group_action``, GAC), and a publish or a withhold goes through ``publication``
(PWH). A verb with no handler is refused like any act the seat may not take, never
accepted as a stub that does nothing. A nation's question (``question``, QDY) takes
every question verb, each taking effect at its round. Every refusal is the same words
(``REFUSAL``), so none says whether the object exists, whether another seat touched
it, or which check failed. The office question, posts, office and route code are
called read only.
"""

from collections.abc import Callable
from datetime import date, timedelta
from functools import partial

from revisionist.core import events as ev
from revisionist.core.ids import AssetId, EntityId, OrderId, SeatId, derived_id
from revisionist.core.ontology import EntityKind, EntityStatus
from revisionist.core.realism import (
    arrangement,
    cabinet_command,
    delegation,
    force_loan,
    group_action,
    office,
    political_round,
    posts,
    publication,
    remits,
    service_budget,
    service_raising,
)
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
from revisionist.core.realism.question import (
    Question,
    QuestionChoice,
    QuestionStatus,
    QuestionWay,
)
from revisionist.core.realism.route import route
from revisionist.core.realism.war import polity_of
from revisionist.core.state import RemovalWay, Rule, State
from revisionist.core.visibility import Scope, Visibility, private_to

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


def order_key(state: State, act: PoliticalAct) -> tuple[str, date, str, str, str, str]:
    """Where an act falls among its round's acts: (campaign, round, object, actor), and
    by key between one actor's acts on one object, so arrival never orders them."""
    r = act.request
    return (state.campaign_id, r.round, r.object.value, r.object_id, act.actor, r.key)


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
    question: the member's sealed choice, as the office question takes it. On a nation's
    question, every question verb (QDY)."""
    me = _holder(state, seat)
    if me is None:
        return None
    if delegation.named(state, request):
        return _lent(state, seat, me, request)
    if request.object_id in state.questions:
        return _nation_question(state, seat, request, me)
    if request.verb is V.RAISE:
        return _change(state, request, me)
    if request.verb not in (V.DECIDE, V.VOTE):
        return None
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


def _lent(state: State, seat: SeatId, me: EntityId, request: ActRequest) -> list[ev.Payload] | None:
    """An act under a grant (DLG), taken on its lender's authority as he holds it at the
    act's round, when the grant lends this verb on this thing that day; else None."""
    d = delegation.held(state, me, request, request.round)
    if d is None or request.verb not in delegation.authority(
        state, d.grantor, request.object, request.object_id
    ):
        return None
    if request.object_id in state.questions:
        return _nation_question(state, seat, request, d.grantor)
    return _change(state, request, d.grantor) if request.verb is V.RAISE else None


def _nation_question(
    state: State, seat: SeatId, request: ActRequest, me: EntityId
) -> list[ev.Payload] | None:
    """A verb on a nation's question (QDY), taking effect at the act's round: the agenda
    verbs by a manager, ``decide`` and ``vote`` by a member, each on a question still
    open (``raise`` on one still pending), ``me`` being whose authority it is taken on.
    A choice is sealed until the due round."""
    q = state.questions[request.object_id]
    on_day = request.round
    if request.verb in (V.DECIDE, V.VOTE):
        wanted = QuestionWay.PERSON if request.verb is V.DECIDE else QuestionWay.COUNCIL
        choice = request.params.choice
        if q.status is not QuestionStatus.OPEN or me not in q.deciders or q.way is not wanted:
            return None
        if choice is None:
            return None
        cast = QuestionChoice(
            question=q.key, person=me, seat=seat, version=q.version, choice=choice, cast=on_day
        )
        return [ev.QuestionChoiceCast(choice=cast)]
    if me not in q.managers:
        return None
    moved = _agenda(q, request, on_day)
    return [ev.QuestionSet(question=moved)] if moved is not None else None


def _change(state: State, request: ActRequest, me: EntityId) -> list[ev.Payload] | None:
    """``raise`` on a change to its nation's arrangement (ARG), by a holder of one of its
    portfolio offices as the arrangement stands at the act's round, put as a question to
    that day's consent holders."""
    a = next(
        (a for a in state.arrangements.values() if a.proposal(request.object_id) is not None),
        None,
    )
    if a is None:
        return None
    holder = partial(posts.holder, state)
    if me not in {holder(o) for o in a.portfolio}:
        return None
    found = arrangement.raised(a, request.object_id, holder, request.round)
    if found is None:
        return None
    moved, q = found
    return [ev.ArrangementSet(arrangement=moved, proposal=request.object_id, question=q)]


def settle(state: State, day: date) -> list[ev.Payload]:
    """Every change whose question was decided before ``day``, settled at the start of
    ``day``'s round, before its acts, nation by nation and in key order (ARG)."""
    out: list[ev.Payload] = []
    for nation in sorted(state.arrangements):
        a = state.arrangements[nation]
        for key in arrangement.waiting(a, state.questions, day):
            outcome = state.questions[key].outcome
            a = arrangement.settled(a, key, outcome is True)
            out.append(ev.ArrangementSet(arrangement=a, proposal=key))
    return out


def arrangement_scope(state: State, nation: EntityId) -> Scope:
    """An arrangement's changes go to the seats of its nation, or to no seat."""
    held = office.seats(state, nation) or frozenset({office.engine_only(state)})
    return Scope(visibility=Visibility.RESTRICTED, known_by=held)


def _agenda(q: Question, request: ActRequest, on_day: date) -> Question | None:
    """The question as an agenda verb leaves it at ``on_day``, or None when it may not."""
    if request.verb is V.RAISE:
        if q.status is not QuestionStatus.PENDING:
            return None
        due = max(q.due, on_day + timedelta(days=q.notice_days))
        return q.model_copy(
            update={
                "status": QuestionStatus.OPEN,
                "raised_on": on_day,
                "due": due,
                "hold_until": max(q.hold_until, due),
            }
        )
    floor = q.floor()
    if q.status is not QuestionStatus.OPEN or floor is None:
        return None
    if request.verb is V.SCHEDULE:
        day = request.params.day
        if day is None or day < max(floor, on_day) or day > q.hold_until or day == q.due:
            return None
        return q.model_copy(update={"due": day})
    if request.verb is V.HOLD_BACK:
        if q.held or q.hold_until <= q.due:
            return None
        return q.model_copy(update={"due": q.hold_until, "held": True})
    if request.verb is V.AMEND:
        words = request.params.words
        if not words or words == q.text:
            return None
        return q.model_copy(update={"text": words, "version": q.version + 1})
    if request.verb is V.FORCE_DECISION:
        due = max(floor, on_day)
        return q.model_copy(update={"due": due}) if due < q.due else None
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
    ordinary order its authority commands; ``allocate`` on a nation's budget, its
    service's request or the month's split (BGT); ``order`` on a nation's budget with
    ``service_raising`` on, a raising by a service or its answer (RAI); ``order`` on an
    office of a budget's chain with ``force_loans`` on, a force loan or a step on one
    (LON); and with ``cabinet_command`` on and a measure named, a cabinet aim for a force
    (CMR)."""
    if request.verb is V.ALLOCATE and EntityId(request.object_id) in state.economy.budgets:
        return service_budget.act(state, _holder(state, seat), request, day)
    if request.verb is V.ORDER and EntityId(request.object_id) in state.economy.budgets:
        if request.params.measure is not None:
            return cabinet_command.act(state, seat, request, day)
        return service_raising.act(state, seat, request, day)
    if request.verb is V.ORDER and force_loan.handles(state, request):
        return force_loan.act(state, seat, request, day)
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


def _paper(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``publish`` a paper the seat holds, or, as a censor of its nation, ``publish`` or
    ``withhold`` a waiting publication, with ``publication`` on (PWH)."""
    return publication.act(state, seat, request, day)


def _group(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``appeal``, ``concede`` or ``suppress`` a group of the seat's own nation, by the
    world's table (GAC)."""
    return group_action.act(state, seat, _holder(state, seat), request, day)


def _propose(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``propose`` an agreement, a foreign counterpart's included, through today's deal
    route and its checks."""
    deal = request.params.effect
    if not isinstance(deal, Deal) or deal.accept or deal.publish is not None:
        return None
    return _routed(state, seat, request, day, Ask(ask=_said(request), effect=deal), ANY_ROUTE)


HANDLERS: dict[ActVerb, Plan] = {
    V.RAISE: _question,
    V.SCHEDULE: _question,
    V.HOLD_BACK: _question,
    V.AMEND: _question,
    V.FORCE_DECISION: _question,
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
    V.PUBLISH: _paper,
    V.WITHHOLD: _paper,
    V.APPEAL: _group,
    V.CONCEDE: _group,
    V.SUPPRESS: _group,
}
"""The verbs an existing effect carries. The rest wait on the items that own them."""


def _plan(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """The act's effects if the seat may take it today, else None. Every check rests on
    the seat's own holder, grant and round, and on the object as the seat may see it."""
    if not on(state) or _holder(state, seat) != request.holder or request.round < day:
        return None
    lent = delegation.named(state, request)
    if not lent and not remits.authorizes(state, seat, request, day):
        return None
    if request.verb not in MATRIX[request.object]:
        return None
    if request.verb in delegation.LENDING:
        return delegation.act(state, _holder(state, seat), request)
    handler = HANDLERS.get(request.verb)
    return handler(state, seat, request, day) if handler is not None else None


def allowed(state: State, seat: SeatId, request: ActRequest, day: date) -> bool:
    """The preview: whether the seat may take the act today. Not a reservation."""
    return _fileable(state, seat, request, day)


def _fileable(state: State, seat: SeatId, request: ActRequest, day: date) -> bool:
    """Whether the act may be filed today: taken by the same rule as at its round, and for
    a round still open."""
    if political_round.shut(state, request.round, day):
        return False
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
    if not _fileable(state, actor, request, day):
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
    "arrangement_scope",
    "cabinet_action",
    "due",
    "on",
    "order_key",
    "resolve",
    "scope",
    "settle",
]
