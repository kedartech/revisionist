"""Cabinet aims guide the commanders nobody plays (CMR).

The raising table of ``tests/test_fourth_raising.py`` with ``political_programs`` and
``cabinet_command`` on, and one program for Norra whose measure is the plain held. Dag
holds the hill wing, a member office of the army, commands the Norra Levy, and nobody
plays him. Kara is the army's secretary; Ilse holds the chancellery, the President's
office over every service; Olav is the navy's.

Worked example: on 10 May Kara aims the Norra Levy at Norrhavn under the plain
measure for the 12 May round. The aim stands that day, Dag is tasked for 13 May, and
on 13 May the order goes from Dag's seat as a command, with a dated report to Kara and
Ilse and nothing to Olav.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, state_hash
from revisionist.core.ids import EntityId, SeatId
from revisionist.core.realism import cabinet_command as cc
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.effect import MoveForce, Route
from revisionist.core.state import Rule, State
from revisionist.engine import wake
from tests.test_fourth_budgets import ADMIRALTY, PLAYED, H, V, admiralty, budgeted, economic
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_raising import DAG, lower, raising
from tests.test_fourth_rounds import World, one_day_wakes, table, until
from tests.test_posts import ILSE, KARA, NORRA, OLAV, key_id, seat
from tests.test_realism_command import LEVY, card
from tests.test_territory_model import CAMPAIGN

MAY_10, MAY_12, MAY_13, MAY_14 = (date(1900, 5, d) for d in (10, 12, 13, 14))
MAY_16, MAY_18 = date(1900, 5, 16), date(1900, 5, 18)
HILLFORT, PLAIN, NORRHAVN = (EntityId(key_id(k)) for k in ("hillfort", "norra_plain", "norrhavn"))
DEFENCE: World = {
    "key": "defence",
    "nation": "norra",
    "public_summary": "The plain kept.",
    "measures": [
        {
            "key": "plain",
            "outcome_condition": {"check": "holds_area", "area": "norra_plain", "holder": "norra"},
        }
    ],
}


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def cabinet(rule: bool = True) -> Any:
    def edit(w: World) -> None:
        extra = {"political_programs", "cabinet_command"} if rule else {"political_programs"}
        w["rules"] = sorted({*w["rules"], *extra})
        w["programs"] = [DEFENCE]
        dag = card(w, "dag")
        dag["authority"] = [
            {"name": "the_levy", "effects": ["move_force"], "forces": ["norra_levy"]}
        ]
        dag["aims"] = ["Keep the plain."]
        dag["answers"] = [
            {
                "key": "hold",
                "aim": 1,
                "when": {"every_days": 365, "start": "1901-01-01"},
                "act": {"effect": {"kind": "move_force", "force": "norra_levy", "to": "norrhavn"}},
                "delay_days": 0,
                "cooldown_days": 365,
            }
        ]

    return edit


def board(tmp: Path, rule: bool = True) -> Table:
    """Dag stays unplayed: only the four of the budget table are claimed."""
    return table(
        tmp, admiralty, economic, budgeted(), raising(), lower, cabinet(rule), claimed=PLAYED
    )


def aiming(
    person: Any, on: date, to: EntityId = NORRHAVN, svc: str = "army", key: str = "c1"
) -> Any:
    effect = MoveForce(force=LEVY, to=to)
    return request(
        V.ORDER, H, NORRA, person, on, key=key, service=svc, measure="plain", effect=effect
    )


def tasks(state: State) -> list[cc.Task]:
    return sorted(state.cabinet_tasks.values(), key=lambda t: t.task_id)


def routed(g: Table, issuer: SeatId) -> list[ev.OrderRouted]:
    return [p for p in g.payloads(ev.OrderRouted) if p.order.issuer == issuer]


def reports(g: Table) -> list[ev.DocumentIssued]:
    return [p for p in g.payloads(ev.DocumentIssued) if p.document.title.startswith("Report on")]


def dag_seat(state: State) -> SeatId:
    (task,) = tasks(state)
    return task.seat


def outcome(doc: ev.DocumentIssued) -> str:
    return next(str(f.value) for f in doc.document.body if f.label == "Outcome")


# --- setting the aim ------------------------------------------------------------------


def test_the_secretary_aims_his_service_and_the_unplayed_commander_orders_it(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_12)
    (aim,) = g.state.cabinet_aims.values()
    assert (aim.service, aim.force, aim.to, aim.measure, aim.overrule) == (
        "army",
        LEVY,
        NORRHAVN,
        "plain",
        False,
    )
    until(g, MAY_14)
    (task,) = tasks(g.state)
    assert (task.commander, task.status, task.reason) == (DAG, cc.Status.ORDERED, None)
    (order,) = routed(g, task.seat)
    (part,) = order.order.parts
    assert part.route is Route.COMMAND
    assert part.effect == MoveForce(force=LEVY, to=NORRHAVN)
    (doc,) = reports(g)
    assert doc.document.author == DAG
    assert doc.document.scope.known_by == {seat(KARA), seat(ILSE)}
    assert outcome(doc) == "Ordered"


def test_only_a_services_secretary_or_the_president_may_aim_its_force(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, aiming(OLAV, MAY_12, svc="navy", key="n1"))
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, aiming(OLAV, MAY_12, svc="army", key="n2"))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, aiming(KARA, MAY_12, svc="navy", key="n3"))
    g.act(ILSE, aiming(ILSE, MAY_12, key="p1"))
    until(g, MAY_12)
    (aim,) = g.state.cabinet_aims.values()
    assert aim.overrule and aim.by == seat(ILSE)


def test_the_objective_lies_within_the_measures_area(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, aiming(KARA, MAY_12, to=HILLFORT))
    assert NORRHAVN in cc.allowed_objective(g.state, NORRA, "defence", "plain")
    assert HILLFORT not in cc.allowed_objective(g.state, NORRA, "defence", "plain")


def _overruled(tmp: Path, first: Any, second: Any) -> tuple[Any, ...]:
    g = board(tmp)
    until(g, MAY_10)
    g.act(first, aiming(first, MAY_12, to=PLAIN if first == ILSE else NORRHAVN, key="f1"))
    until(g, MAY_12)
    g.act(second, aiming(second, MAY_14, to=PLAIN if second == ILSE else NORRHAVN, key="f2"))
    until(g, MAY_14)
    (aim,) = g.state.cabinet_aims.values()
    return (aim.by, aim.by_post, aim.to, aim.overrule)


def test_the_presidents_overrule_stands_whichever_is_filed_first(tmp_path: Path) -> None:
    after = _overruled(tmp_path / "a", KARA, ILSE)
    before = _overruled(tmp_path / "b", ILSE, KARA)
    assert after == before
    assert after[0] == seat(ILSE) and after[2] == PLAIN and after[3]


# --- the task -------------------------------------------------------------------------


def test_a_commander_claimed_before_his_round_gets_no_order(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_12)
    (task,) = tasks(g.state)
    assert task.status is cc.Status.PENDING and task.due == MAY_13
    assert cc.tasked(g.state, DAG)
    wake.hand_over(g.store, CAMPAIGN, DAG)
    until(g, MAY_16)
    assert [t.status for t in tasks(g.state)] == [cc.Status.LAPSED]
    assert routed(g, task.seat) == []
    assert reports(g) == []


def test_an_unreachable_objective_is_refused_and_reported_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_12)
    monkeypatch.setattr("revisionist.core.realism.routing.travel_days", lambda *_: None)
    until(g, MAY_14)
    (task,) = tasks(g.state)
    assert (task.status, task.reason) == (cc.Status.REFUSED, cc.Reason.WAY)
    assert routed(g, task.seat) == []
    (doc,) = reports(g)
    assert outcome(doc) == f"Not ordered: {cc.Reason.WAY}"


def test_a_force_outside_the_commanders_card_is_refused_and_reported_so(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_12)
    (task,) = tasks(g.state)
    state = g.state
    dag = state.cards[DAG]
    stripped = dag.model_copy(update={"authority": ()})
    alone = state.model_copy(update={"cards": {**state.cards, DAG: stripped}})
    out = cc.resolve(alone, task, MAY_13)
    assert not any(isinstance(p, ev.OrderRouted) for p in out)
    (done,) = [p.task for p in out if isinstance(p, ev.CabinetTaskSet)]
    assert (done.status, done.reason) == (cc.Status.REFUSED, cc.Reason.COMMAND)
    (doc,) = [p for p in out if isinstance(p, ev.DocumentIssued)]
    assert outcome(doc) == f"Not ordered: {cc.Reason.COMMAND}"


def test_the_same_history_gives_the_same_order_and_report(tmp_path: Path) -> None:
    def run(tmp: Path) -> list[dict[str, Any]]:
        g = board(tmp)
        until(g, MAY_10)
        g.act(KARA, aiming(KARA, MAY_12))
        until(g, MAY_14)
        kinds = (ev.CabinetAimSet, ev.CabinetTaskSet, ev.OrderRouted, ev.DocumentIssued)
        return [
            e.payload.model_dump(mode="json")
            for e in g.store.read(CAMPAIGN)
            if isinstance(e.payload, kinds)
        ]

    first, second = run(tmp_path / "a"), run(tmp_path / "b")
    assert first == second
    assert any(p["kind"] == "order_routed" for p in first)


def test_aims_and_tasks_are_engine_only(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_14)
    kinds = (ev.CabinetAimSet, ev.CabinetTaskSet)
    found = [e for e in g.store.read(CAMPAIGN) if isinstance(e.payload, kinds)]
    assert found
    for e in found:
        assert not (e.scope.known_by & {seat(KARA), seat(ILSE), seat(OLAV)})


# --- the switch -----------------------------------------------------------------------


def test_with_the_switch_off_an_aim_is_refused_and_nothing_is_kept(tmp_path: Path) -> None:
    g = board(tmp_path, rule=False)
    until(g, MAY_10)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_14)
    dumped = g.state.model_dump(mode="json")
    assert "cabinet_aims" not in dumped and "cabinet_tasks" not in dumped
    assert cc.walk(g.state, MAY_14) == [] and not cc.tasked(g.state, DAG)


def test_an_aim_without_the_rule_or_for_a_foreign_force_does_not_fold(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, aiming(KARA, MAY_12))
    until(g, MAY_12)
    (aim,) = g.state.cabinet_aims.values()
    off = g.state.model_copy(update={"rules": g.state.rules - {Rule.CABINET_COMMAND}})
    with pytest.raises(FoldError):
        apply(off, _event(g.state, ev.CabinetAimSet(aim=aim, on=MAY_12)))
    stray = aim.model_copy(update={"service": "marines"})
    with pytest.raises(FoldError):
        apply(g.state, _event(g.state, ev.CabinetAimSet(aim=stray, on=MAY_12)))
    assert ADMIRALTY  # the navy's office stands in the table


def _event(state: State, payload: Any) -> Any:
    from revisionist.core.events import Event
    from revisionist.core.ids import EventId, derived_id
    from revisionist.core.visibility import PUBLIC
    from revisionist.engine import campaign as cmp

    return Event(
        event_id=EventId(derived_id(CAMPAIGN, "x", str(state.last_seq + 1))),
        campaign_id=CAMPAIGN,
        seq=state.last_seq + 1,
        tick=state.tick,
        scope=PUBLIC,
        payload=payload,
        versions=cmp.versions(),
    )


def test_a_stored_1941_game_wakes_with_no_amendment_and_the_same_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from revisionist.engine import realism_tick
    from revisionist.engine.store import load_state
    from tests.test_fourth_switches import CAMPAIGN as CAMPAIGN_1941
    from tests.test_fourth_switches import SEATED, WOKEN, _stored

    monkeypatch.undo()  # the shipped wake length, as the stored game had it
    store = _stored(tmp_path)
    assert state_hash(load_state(store, CAMPAIGN_1941)) == SEATED
    before = len(list(store.read(CAMPAIGN_1941)))
    realism_tick.run_realism_tick(store, CAMPAIGN_1941)
    woken = list(store.read(CAMPAIGN_1941))[before:]
    assert [e for e in woken if isinstance(e.payload, ev.CardAmended)] == []
    after = load_state(store, CAMPAIGN_1941)
    assert (after.cabinet_aims, after.cabinet_tasks, state_hash(after)) == ({}, {}, WOKEN)
