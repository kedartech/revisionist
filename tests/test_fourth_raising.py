"""Service raising and explicit command ownership (RAI).

The budget table of ``tests/test_fourth_budgets.py`` with ``raising`` and
``service_raising`` on, and the Hillfort of ``tests/test_piece_kinds.py`` as Norra's air
base. Three kinds: the army air wing (the army's, cost 1 and 50, 5 days), the naval air
wing (the navy's, the same cost) and the great wing (the army's, 4 and 100, 10 days). The
plan: small is within 1, 60 and 5 days; the largest is at 4, 500 or 20 days; a request
waits 7 days and a silent answer approves.

Dag commands the hill wing, a second member office of the army.

Worked example: on 10 May the army's envelope holds 5 and 1000 with 2 and 100 allotted to
each of the levy command and the hill wing, so 1 and 800 are free. Kara, the army's chief,
raises an army air wing for the 12 May round: the envelope falls to 4 and 950, the wing
stands at the Hillfort on 17 May, and it is Kara's alone; Olav, the admiral, is told
nothing of it.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply
from revisionist.core.ids import FeatureId
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import service_raising as sr
from revisionist.core.realism.service_budget import Purse
from revisionist.core.state import State
from tests.test_fourth_budgets import (
    ADMIRALTY,
    PLAYED,
    H,
    V,
    admiralty,
    budgeted,
    economic,
    service,
)
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_rounds import World, one_day_wakes, table, until
from tests.test_piece_kinds import raising_site
from tests.test_posts import ILSE, KARA, NORRA, OLAV, asset_id, key_id, seat
from tests.test_realism_command import card
from tests.test_territory_model import CAMPAIGN, refused

MAY_10, MAY_12, MAY_17 = date(1900, 5, 10), date(1900, 5, 12), date(1900, 5, 17)
JUNE_10, JUNE_12 = date(1900, 6, 10), date(1900, 6, 12)
LEVY_COMMAND = asset_id("levy_command")
ARMY_WING, NAVY_WING, GREAT = "army_air_wing", "naval_air_wing", "great_wing"
MID = "mid_wing"
DAG = key_id("dag")
HILL_WING = asset_id("hill_wing")


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def _wing(
    key: str, name: str, services: list[str], output: float, men: float, days: int
) -> dict[str, Any]:
    return {
        "key": key,
        "name": name,
        "domain": "air",
        "days_per_step": {"hills": 1, "plain": 1, "shallows": 1, "deep": 1},
        "range_steps": 2,
        "cost": {"output": output, "manpower": men},
        "lead_days": days,
        "raised_at": "air",
        "eligible_services": services,
    }


def plan(**fields: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "nation": "norra",
        "small": {"output": 1, "manpower": 60, "lead_days": 5},
        "largest": {"output": 4, "manpower": 500, "lead_days": 20},
        "reply_days": 7,
        "default": "approve",
    }
    return {**found, **fields}


def raising(*plans: dict[str, Any]) -> Any:
    def edit(w: World) -> None:
        raising_site(w)
        w["rules"] = sorted({*w["rules"], "raising", "command", "posts", "service_raising"})
        w["piece_kinds"] = [
            *w["piece_kinds"],
            _wing(ARMY_WING, "Army Air Wing", ["army"], 1, 50, 5),
            _wing(NAVY_WING, "Naval Air Wing", ["navy"], 1, 50, 5),
            _wing(GREAT, "Great Wing", ["army"], 4, 100, 10),
            _wing(MID, "Mid Wing", ["army"], 2, 50, 8),
        ]
        w["raisings"] = list(plans or (plan(),))
        card(w, "kara")["authority"] = [
            *card(w, "kara").get("authority", []),
            {"name": "the_army_wings", "effects": ["move_force"], "forces": []},
        ]
        card(w, "olav")["authority"] = [
            {"name": "the_fleet_wings", "effects": ["move_force"], "forces": []},
        ]

    return edit


def lower(w: World) -> None:
    """Dag holds the hill wing, a lower office of the army kept at 2 and 100 like the
    levy command."""
    w["entities"].append({"key": "dag", "kind": "person", "name": "Dag Lund", "parent": "norra"})
    w["assets"].append(
        {
            "key": "hill_wing",
            "kind": "office",
            "name": "Commander of the Hill Wing",
            "tier": 4,
            "controller": "dag",
        }
    )
    w["cards"].append(
        {
            "person": "dag",
            "office": "Commander of the Hill Wing",
            "principals": ["kara"],
            "horizon_days": 14,
            "post": "hill_wing",
            "playable": True,
            "inner_circle": [{"person": "kara", "channel": "telephone"}],
            "authority": [{"name": "the_hill_wings", "effects": ["move_force"], "forces": []}],
        }
    )
    w["roster"].append(
        {"entity": "dag", "pitch": "The hill wing.", "reach": "The hills.", "composite": True}
    )
    (army,) = [s for b in w["budgets"] for s in b["services"] if s["key"] == "army"]
    army["members"] = [*army["members"], "hill_wing"]


def board(tmp: Path, *changes: Any) -> Table:
    return table(
        tmp, admiralty, economic, budgeted(), raising(), lower, *changes, claimed=(*PLAYED, DAG)
    )


def order(
    person: Any, on: date, kind: str, svc: str, key: str = "o1", place: str = "hillfort"
) -> Any:
    return request(V.ORDER, H, NORRA, person, on, key=key, kind=kind, place=place, service=svc)


def answer(person: Any, on: date, rid: str, yes: bool, key: str = "a1", to: Any = None) -> Any:
    return request(V.ORDER, H, NORRA, person, on, key=key, raising=rid, choice=yes, person=to)


def raisings(state: State) -> list[sr.Raising]:
    return sorted(state.service_raisings.values(), key=lambda r: r.raising_id)


def forces(state: State, person: Any) -> set[FeatureId]:
    return {f for d in state.cards[person].authority for f in d.forces}


def commanders(state: State, fid: FeatureId) -> set[Any]:
    return {p for p, c in state.cards.items() if any(fid in d.forces for d in c.authority)}


# --- declaring ------------------------------------------------------------------------


def test_a_plan_and_eligible_services_need_the_rule_and_a_budgets_services(
    tmp_path: Path,
) -> None:
    def off(w: World) -> None:
        w["rules"] = [r for r in w["rules"] if r != "service_raising"]

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    from tests.test_posts import world

    problems = refused(world(tmp_path / "a", admiralty, economic, budgeted(), raising(), off))
    assert "rules: raising plans and services that raise need service_raising" in problems

    def bad(w: World) -> None:
        w["piece_kinds"][-1]["eligible_services"] = ["marines"]
        w["raisings"] = [plan(small={"output": 9, "manpower": 1, "lead_days": 1}), plan()]

    problems = refused(world(tmp_path / "b", admiralty, economic, budgeted(), raising(), bad))
    assert "piece kind mid_wing: marines is no budget's service" in problems
    assert "raising plan norra: named twice" in problems
    assert "raising plan norra: its small line passes its largest" in problems


def test_a_kind_falls_in_a_size_by_cost_and_lead_days(tmp_path: Path) -> None:
    g = board(tmp_path)
    p = g.state.raising_plans[NORRA]
    kinds = g.state.kinds
    assert kinds is not None
    assert sr.size(p, kinds.pieces[ARMY_WING]) is sr.Size.SMALL
    assert sr.size(p, kinds.pieces[GREAT]) is sr.Size.LARGEST


# --- the chief ------------------------------------------------------------------------


def test_the_chief_raises_from_the_envelope_and_the_piece_is_his_alone(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    before = service(g.state, "army").envelope
    olav_had = forces(g.state, OLAV)
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    until(g, MAY_12)
    (r,) = raisings(g.state)
    assert (r.status, r.level, r.office, r.purse) == (
        sr.Status.UNDER_WAY,
        sr.Level.CHIEF,
        None,
        Purse(output=1, manpower=50),
    )
    assert service(g.state, "army").envelope == before.less(Purse(output=1, manpower=50))
    until(g, MAY_17)
    (r,) = raisings(g.state)
    assert r.status is sr.Status.DONE and r.commander == KARA
    assert r.piece_id in g.state.features
    assert commanders(g.state, r.piece_id) == {KARA}
    assert forces(g.state, OLAV) == olav_had
    assert forces(g.state, ILSE).isdisjoint({r.piece_id})


def test_the_navy_raises_a_naval_wing_and_the_army_may_not(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(OLAV, order(OLAV, MAY_12, NAVY_WING, "navy", key="n1"))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, order(KARA, MAY_12, NAVY_WING, "army", key="n2"))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, order(KARA, MAY_12, NAVY_WING, "navy", key="n3"))
    until(g, MAY_17)
    (r,) = raisings(g.state)
    assert (r.service, r.commander) == ("navy", OLAV)
    assert commanders(g.state, r.piece_id) == {OLAV}


def test_the_chief_may_not_raise_the_largest_and_the_government_may(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, JUNE_10)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, order(KARA, JUNE_12, GREAT, "army", key="g1"))
    g.act(ILSE, order(ILSE, JUNE_12, GREAT, "army", key="g2"))
    until(g, JUNE_12)
    (r,) = raisings(g.state)
    assert (r.level, r.status) == (sr.Level.GOVERNMENT, sr.Status.UNDER_WAY)


def test_a_raising_not_covered_at_its_round_is_refused_and_nothing_is_spent(
    tmp_path: Path,
) -> None:
    """On 10 June the army's envelope is 11 and 2200 with 2 and 100 allotted to each of its
    two offices, so 7 and 2000 are free: one great wing of four is covered at the round,
    the first in act order, and the others spend nothing."""
    g = board(tmp_path)
    until(g, JUNE_10)
    before = service(g.state, "army")
    for n in range(4):
        g.act(ILSE, order(ILSE, JUNE_12, GREAT, "army", key=f"g{n}"))
    until(g, JUNE_12)
    states = [r.status for r in raisings(g.state)]
    assert states.count(sr.Status.UNDER_WAY) == 1 and states.count(sr.Status.REFUSED) == 3
    spent = before.envelope.less(service(g.state, "army").envelope)
    assert spent == Purse(output=4, manpower=100)
    assert service(g.state, "army").allotted == before.allotted


def test_the_raising_is_told_only_to_its_chain(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    until(g, MAY_12)
    (r,) = raisings(g.state)
    assert sr.scope(g.state, r).known_by == {seat(KARA), seat(ILSE)}
    assert sr.seen_by(g.state, seat(OLAV)) == {}


def test_a_raising_set_without_the_rule_or_for_a_foreign_service_does_not_fold(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    until(g, MAY_17)
    (r,) = raisings(g.state)
    s = g.state
    last = next(e for e in reversed(list(g.store.read(CAMPAIGN))) if e.seq == s.last_seq)
    wrong = r.model_copy(update={"raising_id": "x", "service": "navy"})
    for made, why in ((r, "already"), (wrong, "may not raise")):
        with pytest.raises(FoldError, match=why):
            apply(
                s.model_copy(update={"last_seq": last.seq - 1}),
                last.model_copy(update={"payload": ev.RaisingSet(raising=made, on=MAY_17)}),
            )


def test_off_the_rule_changes_nothing(tmp_path: Path) -> None:
    from tests.test_fourth_budgets import board as budget_board

    g = budget_board(tmp_path)
    until(g, MAY_10)
    assert g.state.raising_plans == {} and g.state.service_raisings == {}
    assert ADMIRALTY in g.state.assets
    assert LEVY_COMMAND in g.state.assets


# --- the lower office -----------------------------------------------------------------


def test_a_lower_office_raises_a_small_kind_from_its_own_allotment(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    army = service(g.state, "army")
    g.act(DAG, order(DAG, MAY_12, ARMY_WING, "army"))
    until(g, MAY_12)
    (r,) = raisings(g.state)
    assert (r.level, r.status, r.office) == (sr.Level.LOWER, sr.Status.UNDER_WAY, HILL_WING)
    after = service(g.state, "army")
    assert after.allotted[HILL_WING] == army.allotted[HILL_WING].less(r.purse)
    assert after.allotted[LEVY_COMMAND] == army.allotted[LEVY_COMMAND]
    until(g, MAY_17)
    (r,) = raisings(g.state)
    assert commanders(g.state, r.piece_id) == {DAG}


def test_a_lower_office_asks_upward_and_the_chiefs_answer_is_taken(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, JUNE_10)
    g.act(DAG, order(DAG, JUNE_12, MID, "army"))
    until(g, JUNE_12)
    (r,) = raisings(g.state)
    assert (r.status, r.due) == (sr.Status.ASKED, date(1900, 6, 19))
    assert sr.scope(g.state, r).known_by == {seat(DAG), seat(KARA), seat(ILSE)}
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, answer(OLAV, date(1900, 6, 14), r.raising_id, True, key="x"))
    g.act(KARA, answer(KARA, date(1900, 6, 14), r.raising_id, True))
    until(g, date(1900, 6, 14))
    (r,) = raisings(g.state)
    assert (r.status, r.office, r.post) == (sr.Status.UNDER_WAY, None, HILL_WING)
    until(g, date(1900, 6, 22))
    (r,) = raisings(g.state)
    assert r.status is sr.Status.DONE and commanders(g.state, r.piece_id) == {DAG}


def test_a_refused_request_spends_nothing(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, JUNE_10)
    g.act(DAG, order(DAG, JUNE_12, MID, "army"))
    until(g, JUNE_12)
    army = service(g.state, "army")
    (r,) = raisings(g.state)
    g.act(KARA, answer(KARA, date(1900, 6, 14), r.raising_id, False))
    until(g, date(1900, 6, 22))
    (r,) = raisings(g.state)
    assert r.status is sr.Status.REFUSED
    assert service(g.state, "army").envelope == army.envelope
    assert r.piece_id not in g.state.features


@pytest.mark.parametrize("default", ["approve", "refuse"])
def test_a_silent_answer_takes_the_plans_default_on_the_due_day(
    tmp_path: Path, default: str
) -> None:
    def defaulting(w: World) -> None:
        w["raisings"] = [plan(default=default)]

    g = board(tmp_path, defaulting)
    until(g, JUNE_10)
    g.act(DAG, order(DAG, JUNE_12, MID, "army"))
    until(g, date(1900, 6, 18))
    (r,) = raisings(g.state)
    assert r.status is sr.Status.ASKED
    until(g, date(1900, 6, 19))
    (r,) = raisings(g.state)
    want = sr.Status.UNDER_WAY if default == "approve" else sr.Status.REFUSED
    assert r.status is want
    assert len([p for p in g.payloads(ev.RaisingSet) if p.on == date(1900, 6, 19)]) == 1


def test_a_raising_called_off_before_it_stands_gives_back_what_it_cost(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    army = service(g.state, "army")
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    until(g, MAY_12)
    (r,) = raisings(g.state)
    g.act(KARA, answer(KARA, date(1900, 5, 14), r.raising_id, False))
    until(g, MAY_17)
    (r,) = raisings(g.state)
    assert r.status is sr.Status.CANCELLED
    assert service(g.state, "army").envelope == army.envelope
    assert r.piece_id not in g.state.features


def test_command_follows_the_post_to_its_holder_on_the_day_it_stands(tmp_path: Path) -> None:
    from revisionist.core.realism import posts
    from revisionist.engine import realism_tick

    g = board(tmp_path)
    until(g, MAY_10)
    g.act(DAG, order(DAG, MAY_12, ARMY_WING, "army"))
    until(g, MAY_12)
    realism_tick.change_post(g.store, CAMPAIGN, HILL_WING, OLAV, posts.PostCause.APPOINTED)
    until(g, MAY_17)
    (r,) = raisings(g.state)
    assert r.commander == OLAV and commanders(g.state, r.piece_id) == {OLAV}


# --- sealed, ordered, told to its chain -----------------------------------------------


def test_filing_a_then_b_and_b_then_a_give_the_same_outcome(tmp_path: Path) -> None:
    """Two great wings for one round with room for one: whichever is filed first, the
    same one is paid for and the same one refused."""

    def run(sub: str, keys: tuple[str, str]) -> list[tuple[str, sr.Status]]:
        g = board(tmp_path / sub)
        until(g, JUNE_10)
        for k in keys:
            g.act(ILSE, order(ILSE, JUNE_12, GREAT, "army", key=k))
        until(g, JUNE_12)
        return sorted((r.raiser + r.kind + str(r.filed), r.status) for r in raisings(g.state))

    ab, ba = run("ab", ("a", "b")), run("ba", ("b", "a"))
    assert ab == ba
    assert sorted(s for _, s in ab) == [sr.Status.REFUSED, sr.Status.UNDER_WAY]


def test_an_act_filed_after_done_changes_nothing_before_its_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    army = service(g.state, "army")
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    assert g.state.service_raisings == {}
    assert service(g.state, "army") == army


def test_the_other_services_raising_leaves_the_admirals_view_byte_identical(
    tmp_path: Path,
) -> None:
    from revisionist.core.project import project

    def run(sub: str, raise_one: bool) -> tuple[str, str]:
        g = board(tmp_path / sub)
        until(g, MAY_10)
        if raise_one:
            g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
        until(g, MAY_12)
        on_round = project(g.state, seat(OLAV)).model_dump_json()
        until(g, MAY_17)
        return on_round, project(g.state, seat(OLAV)).model_dump_json()

    assert run("quiet", False) == run("raised", True)


def test_a_piece_stands_once(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, order(KARA, MAY_12, ARMY_WING, "army"))
    until(g, date(1900, 5, 20))
    done = [p for p in g.payloads(ev.RaisingSet) if p.raising.status is sr.Status.DONE]
    (r,) = raisings(g.state)
    assert len(done) == 1
    assert len([p for p in g.payloads(ev.FeatureSet) if p.feature.feature_id == r.piece_id]) == 1


def test_an_approved_request_goes_to_the_chiefs_named_assignee(tmp_path: Path) -> None:
    """Kara approves the hill wing's request and names Olav: the piece is Olav's alone, not
    the raiser's and not every commander of the air."""
    g = board(tmp_path)
    until(g, JUNE_10)
    g.act(DAG, order(DAG, JUNE_12, MID, "army"))
    until(g, JUNE_12)
    (r,) = raisings(g.state)
    g.act(KARA, answer(KARA, date(1900, 6, 14), r.raising_id, True, to=OLAV))
    until(g, date(1900, 6, 22))
    (r,) = raisings(g.state)
    assert r.status is sr.Status.DONE
    assert commanders(g.state, r.piece_id) == {OLAV}
