"""Cabinet aims guide the commanders nobody plays (CMR), read with ``cabinet_command`` on.

A service's secretary (the holder of its own office in the nation's budget, BGT) sets the
aim for a force of his own service; the President (the holder of the budget's splitting
office) may set it for any service, and his aim overrules a secretary's. An aim is a
political act (``order`` on the nation's budget, naming the service, a ``move_force``
effect and a measure of the nation's program, PMG), filed sealed for its round and
resolved there in ``political_action.order_key`` order. A President's aim on a force
stands against any secretary's on it, so the two resolve alike whichever was filed first.

An aim may only send its force to the area its measure names (``holds_area``, also
inside ``all_of`` and ``any_of``), or a place within it; a measure naming no area allows
a posture alone. Nothing here judges whether the aim is wise.

Each aim becomes one task, a sealed, dated intent kept engine only, for the first holder
of a member post of the service whom nobody plays. At its due round (the round after the
aim) a task resolves in the fixed (campaign, round, object, actor) order:

- a commander a human now plays is never ordered: the task lapses, with no order and no
  paper (a seat claimed between the aim and the round included);
- otherwise the task is an ordinary order of one part, routed from the commander's own
  seat by today's route, taken only as a command: the card's authority decides whether
  the force is his, never this module;
- a force the route will not take as his, or an objective it has no way to, is refused.

Either way the commander reports upward the same day on a dated paper to the seats of
his chain (the aim's filer, the service's office and the splitting office): the force,
the objective, the measure and whether he gave the order or why not. A paper says
"ordered", never that the objective was taken, and carries no other sealed act.

With the switch off nothing here runs and the old unplayed-people step (``answering``)
is unchanged. [proposed] defaults: due one round after the aim; first eligible
commander by person id; no distortion, shirking or private simulation.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, DocumentId, EntityId, FeatureId, SeatId, derived_id
from revisionist.core.realism.effect import MoveForce

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.goals import WinCondition
    from revisionist.core.realism.agenda import Ask
    from revisionist.core.realism.effect import ActRequest
    from revisionist.core.realism.service_budget import Budget, Service
    from revisionist.core.state import State
    from revisionist.core.visibility import Scope

DUE_DAYS = 1  # [proposed] a task is due at the round after its aim


class Status(StrEnum):
    PENDING = "pending"
    """Sealed, waiting for its due round."""
    ORDERED = "ordered"
    """The commander gave the order at the due round."""
    REFUSED = "refused"
    """The commander could not: the force is not his, or there is no way there."""
    LAPSED = "lapsed"
    """A human plays the commander now, or a newer aim replaced it: no order, no paper."""


class Reason(StrEnum):
    COMMAND = "the force is not under my command"
    WAY = "there is no way to the objective"


class Aim(Model):
    """A cabinet aim for one force, as it stands: engine only, told by its tasks' papers."""

    aim_id: Label
    nation: EntityId
    service: Label
    force: FeatureId
    to: EntityId | None = None
    effect: MoveForce
    program: Label
    measure: Label
    by: SeatId
    by_post: AssetId
    overrule: bool
    """Set by the President (the splitting office): stands against any secretary's."""
    set_on: date


class Task(Model):
    """One aim's task for one unplayed commander: a sealed, dated intent."""

    task_id: Label
    aim_id: Label
    commander: EntityId
    seat: SeatId
    due: date
    status: Status = Status.PENDING
    reason: Reason | None = None


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.CABINET_COMMAND in state.rules


def aim_id(state: State, nation: EntityId, service: str, force: FeatureId) -> str:
    return derived_id(state.campaign_id, "cabinet_aim", nation, service, force)


def report_id(state: State, task: Task) -> DocumentId:
    return DocumentId(derived_id(state.campaign_id, "cabinet_report", task.task_id))


def _holder_of(state: State, post: AssetId) -> EntityId | None:
    from revisionist.core.realism import posts

    return posts.holder(state, post)


def _areas(condition: WinCondition) -> set[EntityId]:
    from revisionist.core.goals import AllOf, AnyOf, HoldsArea

    if isinstance(condition, HoldsArea):
        return {condition.area}
    if isinstance(condition, AllOf | AnyOf):
        return {a for c in condition.conditions for a in _areas(c)}
    return set()


def allowed_objective(state: State, nation: EntityId, program: str, measure: str) -> set[EntityId]:
    """The areas a measure of the nation's program lets an aim send a force to, and every
    place within them; empty for a measure naming no area (a posture alone)."""
    p = state.programs.get(program)
    m = p.measure(measure) if p is not None and p.nation == nation else None
    if m is None:
        return set()
    areas = _areas(m.outcome_condition)
    within = {e for e, v in state.entities.items() if getattr(v, "within", None) in areas}
    return areas | within


def _program_of(state: State, nation: EntityId, measure: str) -> str | None:
    """The first program of the nation (by key) with a measure of that key."""
    for p in sorted(state.programs.values(), key=lambda p: p.key):
        if p.nation == nation and p.measure(measure) is not None:
            return p.key
    return None


def _member_of(state: State, budget: Budget, force: FeatureId) -> Service | None:
    """The service whose office or member posts are held by a person whose card commands
    ``force``; the first by key."""
    for s in sorted(budget.services, key=lambda s: s.key):
        for post in sorted({s.office, *s.members}):
            who = _holder_of(state, post)
            card = state.cards.get(who) if who is not None else None
            if card is not None and any(force in d.forces for d in card.authority):
                return s
    return None


def _played(state: State, person: EntityId) -> bool:
    """A human plays ``person`` now, or takes him up at the next close."""
    from revisionist.core.ontology import Controller
    from revisionist.core.state import controller_after

    return controller_after(state, person) is Controller.HUMAN


def act(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """An aim filed by a service's secretary for his own service, or by the President
    for any; None when the seat may not set it. Checked alike at filing and at the round.
    A secretary's aim on a force the President has aimed is taken and does nothing, so
    no refusal rests on another seat's act."""
    from revisionist.core import events as ev

    if not on(state):
        return None
    nation = EntityId(request.object_id)
    budget = state.economy.budgets.get(nation)
    params = request.params
    effect = params.effect
    held = state.seats.get(seat)
    if budget is None or held is None or not isinstance(effect, MoveForce):
        return None
    if params.service is None or params.measure is None:
        return None
    service = budget.service(params.service)
    force = state.features.get(effect.force)
    if service is None or force is None or force.side != nation:
        return None
    me = held.embodies
    overrule = _holder_of(state, budget.splitter) == me
    if overrule:
        post = budget.splitter
    elif _holder_of(state, service.office) == me:
        post = service.office
    else:
        return None
    if _member_of(state, budget, effect.force) != service:
        return None
    program = _program_of(state, nation, params.measure)
    if program is None:
        return None
    if effect.to is not None and effect.to not in allowed_objective(
        state, nation, program, params.measure
    ):
        return None
    key = aim_id(state, nation, service.key, effect.force)
    kept = state.cabinet_aims.get(key)
    if kept is not None and kept.overrule and not overrule:
        return []  # the President's aim stands: filed, it changes nothing at its round
    aim = Aim(
        aim_id=key,
        nation=nation,
        service=service.key,
        force=effect.force,
        to=effect.to,
        effect=effect,
        program=program,
        measure=params.measure,
        by=seat,
        by_post=post,
        overrule=overrule,
        set_on=day,
    )
    return [ev.CabinetAimSet(aim=aim, on=day)]


def _acting_seat(state: State, person: EntityId) -> SeatId:
    """The seat code acts from for a person nobody plays: an AI-run seat of his, else the
    AI seat ``actors.unseated`` makes for him."""
    from revisionist.core.ontology import Controller

    held = sorted(
        s.seat_id
        for s in state.seats.values()
        if s.embodies == person and s.controller is Controller.AI
    )
    return held[0] if held else SeatId(derived_id(state.campaign_id, "seat", person))


def _commander(state: State, aim: Aim) -> EntityId | None:
    """The commander a task goes to: the first holder (by person id) of a member post of
    the aim's service whom nobody plays and whose card commands the force; else the first
    such holder at all, who will report why not; None when every holder is played or
    there is none."""
    budget = state.economy.budgets.get(aim.nation)
    service = budget.service(aim.service) if budget is not None else None
    if service is None:
        return None
    holders = sorted(
        {
            who
            for post in service.members
            if (who := _holder_of(state, post)) is not None
            and who in state.cards
            and not _played(state, who)
        }
    )
    if not holders:
        return None
    for who in holders:
        if any(aim.force in d.forces for d in state.cards[who].authority):
            return who
    return holders[0]


def tasked(state: State, person: EntityId) -> bool:
    """Whether a pending task waits on ``person``: a commander with one takes no
    initiative of his own (his card's answers wait) until it resolves."""
    return on(state) and any(
        t.commander == person and t.status is Status.PENDING for t in state.cabinet_tasks.values()
    )


def _ask(aim: Aim) -> Ask:
    from revisionist.core.realism.agenda import Ask

    return Ask(ask=f"Cabinet aim for {aim.measure}", effect=aim.effect)


def walk(state: State, day: date) -> list[ev.Payload]:
    """The day's new tasks: each aim without a task for its current setting gets one (and
    an AI seat for its commander), due ``DUE_DAYS`` on; a pending task of an older setting
    lapses. ``due`` and ``resolve`` take them at their round."""
    from revisionist.core import events as ev
    from revisionist.core.realism import actors

    if not on(state):
        return []
    out: list[ev.Payload] = []
    for aim in sorted(state.cabinet_aims.values(), key=lambda a: a.aim_id):
        tid = derived_id(
            state.campaign_id, "cabinet_task", aim.aim_id, aim.set_on.isoformat(), aim.by
        )
        kept = state.cabinet_tasks.get(aim.aim_id)
        if kept is not None and kept.task_id == tid:
            continue
        who = _commander(state, aim)
        if kept is not None and kept.status is Status.PENDING:
            out.append(ev.CabinetTaskSet(task=kept.model_copy(update={"status": Status.LAPSED})))
        if who is None:
            continue
        out.extend(actors.unseated(state, [who]))
        task = Task(
            task_id=tid,
            aim_id=aim.aim_id,
            commander=who,
            seat=_acting_seat(state, who),
            due=day + timedelta(days=DUE_DAYS),
            status=Status.PENDING,
        )
        out.append(ev.CabinetTaskSet(task=task))
    return out


def due(state: State, day: date) -> list[Task]:
    """The tasks due today, in the fixed (campaign, round, object, actor) order."""
    if not on(state):
        return []
    found = [
        t
        for t in state.cabinet_tasks.values()
        if t.status is Status.PENDING and t.due == day and t.aim_id in state.cabinet_aims
    ]
    return sorted(
        found,
        key=lambda t: (
            state.campaign_id,
            t.due,
            state.cabinet_aims[t.aim_id].force,
            t.seat,
            t.task_id,
        ),
    )


def resolve(state: State, task: Task, day: date) -> list[ev.Payload]:
    """One due task: lapsed for a commander a human plays now; else the order from his
    seat as a command, or refused; and the dated report upward."""
    from revisionist.core import events as ev
    from revisionist.core.ids import OrderId
    from revisionist.core.realism import routing
    from revisionist.core.realism.effect import Route, RoutedOrder
    from revisionist.core.realism.route import route

    aim = state.cabinet_aims[task.aim_id]
    if _played(state, task.commander) or task.seat not in state.seats:
        return [ev.CabinetTaskSet(task=task.model_copy(update={"status": Status.LAPSED}))]
    out: list[ev.Payload] = []
    force = state.features.get(aim.force)
    part = route(state, task.seat, _ask(aim), day).part
    reason: Reason | None = None
    if force is None or part is None or part.route is not Route.COMMAND:
        reason = Reason.COMMAND
    elif aim.to is not None and routing.travel_days(state, force, aim.to) is None:
        reason = Reason.WAY
    if reason is None and part is not None:
        oid = OrderId(derived_id("cabinet_task", state.campaign_id, task.task_id))
        order = RoutedOrder(order_id=oid, issuer=task.seat, filed=day, parts=(part,))
        out.append(ev.OrderRouted(order=order))
        done = task.model_copy(update={"status": Status.ORDERED})
    else:
        done = task.model_copy(update={"status": Status.REFUSED, "reason": reason})
    out.append(ev.CabinetTaskSet(task=done))
    out.extend(_report(state, aim, done, day))
    return out


def chain(state: State, aim: Aim) -> frozenset[SeatId]:
    """The seats with a desk an aim's papers go to: its filer's, and the seats holding its
    service's office and the splitting office today."""
    from revisionist.core.realism import actors

    seats = {aim.by}
    budget = state.economy.budgets.get(aim.nation)
    service = budget.service(aim.service) if budget is not None else None
    if budget is not None and service is not None:
        for post in (service.office, budget.splitter):
            who = _holder_of(state, post)
            seats.update(s.seat_id for s in state.seats.values() if s.embodies == who)
    return frozenset(seats) & actors.readers(state)


def _report(state: State, aim: Aim, task: Task, day: date) -> list[ev.Payload]:
    from revisionist.core import events as ev
    from revisionist.core.realism.card import ChannelKind
    from revisionist.core.realism.document import (
        BodyField,
        Classification,
        DocumentKind,
        DocumentTruth,
        DocumentView,
    )
    from revisionist.core.visibility import Scope, Visibility

    doc_id = report_id(state, task)
    seats = chain(state, aim)
    if doc_id in state.documents or not seats:
        return []
    force = state.features[aim.force].name if aim.force in state.features else "the force"
    place = state.entities.get(aim.to) if aim.to is not None else None
    where = place.name if place is not None else "where it stands"
    said = "Ordered" if task.status is Status.ORDERED else f"Not ordered: {task.reason}"
    title = f"Report on {force}"
    view = DocumentView(
        doc_id=doc_id,
        kind=DocumentKind.REPORT,
        author=task.commander,
        issued=day,
        arrives=day,
        channel=ChannelKind.CABLE,
        classification=Classification.CONFIDENTIAL,  # [proposed]
        title=title if len(title) <= 60 else title[:59] + "\N{HORIZONTAL ELLIPSIS}",
        body=(
            BodyField(label="Force", value=force[:120]),
            BodyField(label="Objective", value=where[:120]),
            BodyField(label="Measure", value=aim.measure),
            BodyField(label="Outcome", value=said),
            BodyField(label="Dated", value=day.isoformat()),
        ),
        scope=Scope(visibility=Visibility.RESTRICTED, known_by=seats),
    )
    return [ev.DocumentIssued(document=view, truth=DocumentTruth(doc_id=doc_id))]


def scope(state: State) -> Scope:
    """Aims and tasks are engine only: what a seat learns of them is its papers."""
    from revisionist.core.realism import office
    from revisionist.core.visibility import private_to

    return private_to(office.engine_only(state))


__all__ = [
    "DUE_DAYS",
    "Aim",
    "Reason",
    "Status",
    "Task",
    "act",
    "aim_id",
    "allowed_objective",
    "chain",
    "due",
    "on",
    "resolve",
    "scope",
    "tasked",
    "walk",
]
