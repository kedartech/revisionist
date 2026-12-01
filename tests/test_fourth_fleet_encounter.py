"""A fleet that enters a sea zone where another power's fleet stands (BEX).

Playtest 3 reported that a fleet entered an enemy sea zone and nothing seemed to happen.
The game's log was not supplied, so the encounter is rebuilt twice.

In the shipped 1941 world, on 1 September 1941, the United States is at war with nobody;
a sea zone has no holder. The US Atlantic Fleet, at Norfolk (the Western Atlantic), is sent
one step into the Mid-Ocean Gap, where Germany's U-boat arm stands. No battle opens: a
battle needs two powers there at war with no armistice between them. With a war between
the two declared, the same entry opens the existing battle, the fleet attacking.

In the toy world (``tests/worlds/territory-toy.yaml``) a third power, Ostmark, sends its
galleys from the Open Sea into the Gulf, where Sudland's galleys stand, through the whole
day walk: at peace no battle; at war the battle opens the day they step in; a kind that may
not attack steps in and opens none; galleys in a port fight in the zone the port opens on.
Last, Norra's and Sudland's galleys stand in the Gulf with Ostmark's, at peace, first in id
order: the two at war fight, and Ostmark's galleys join neither side.
"""

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import replay
from revisionist.core.ids import EntityId, FeatureId
from revisionist.core.realism import battle, territory
from revisionist.core.realism.war import War, hostile, war_id_for
from revisionist.core.state import State
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from tests.test_adjacency_moves import Logged, World, day, entity, piece
from tests.test_battles import payloads, toy
from tests.test_territory_model import CAMPAIGN

# --- Rule 1: the reported encounter, rebuilt in the shipped 1941 world ------------------

ENTERS = date(1941, 9, 4)
"""The day the Atlantic Fleet is taken to step into the Mid-Ocean Gap (three days a step)."""


def keys() -> dict[str, EntityId]:
    return {k: EntityId(v) for k, v in resolve_keys(_world(), CAMPAIGN).items()}


def _world() -> Any:
    return cmp.load_world(cmp.world_path("autumn-1941"))


def start() -> State:
    """The 1941 world compiled, as it stands on its first day."""
    return replay(compile_world(_world(), CAMPAIGN, cmp.versions()))


def moved(state: State, k: dict[str, EntityId]) -> State:
    """The US Atlantic Fleet standing at the North Atlantic place, in the Mid-Ocean Gap."""
    fleet = state.features[FeatureId(k["us_atlantic_fleet"])]
    stepped = fleet.model_copy(update={"places": (k["north_atlantic"],), "as_of": ENTERS})
    return state.model_copy(update={"features": {**state.features, fleet.feature_id: stepped}})


def at_war(state: State, a: EntityId, b: EntityId) -> State:
    war = War(war_id=war_id_for(a, b), a=a, b=b, since=ENTERS, declared_by=a)
    return state.model_copy(update={"wars": {**state.wars, war.war_id: war}})


def opened_in(out: list[Any], area: EntityId) -> list[Any]:
    return [p for p in out if isinstance(p, ev.BattleOpened) and p.battle.area == area]


def test_the_shipped_world_opens_with_the_united_states_at_war_with_nobody() -> None:
    k, state = keys(), start()
    for other in ("germany", "japan", "italy", "uk", "ussr"):
        assert not hostile(state, k["usa"], k[other]), other
    gap = k["mid_ocean_gap"]
    assert territory.holder(state, gap) is None  # a sea zone is nobody's: no enemy sea
    assert [f.feature_id for f in battle.fighting(state)[gap]] == [FeatureId(k["uboat_arm"])]
    fleet = state.features[FeatureId(k["us_atlantic_fleet"])]
    assert battle.fighting_area(state, fleet) == k["western_atlantic"]
    assert battle.may_attack(state, fleet)


def test_the_atlantic_fleet_entering_the_u_boats_zone_at_peace_opens_no_battle() -> None:
    k, before = keys(), start()
    after = moved(before, k)
    gap = k["mid_ocean_gap"]
    assert battle.fighting_area(after, after.features[FeatureId(k["us_atlantic_fleet"])]) == gap
    assert opened_in(battle.walk(before, after, ENTERS), gap) == []


def test_the_same_entry_at_war_opens_the_battle_the_fleet_attacking() -> None:
    k, before = keys(), start()
    after = at_war(moved(before, k), k["usa"], k["germany"])
    opened = opened_in(battle.walk(before, after, ENTERS), k["mid_ocean_gap"])
    assert len(opened) == 1
    b = opened[0].battle
    assert (b.attacker.nation, b.defender.nation) == (k["usa"], k["germany"])
    assert b.attacker.pieces == (FeatureId(k["us_atlantic_fleet"]),)
    assert b.defender.pieces == (FeatureId(k["uboat_arm"]),)
    assert b.came_from == {FeatureId(k["us_atlantic_fleet"]): k["western_atlantic"]}


# --- Rule 2: hostile contact fights; neutral or prohibited contact does not ---------------

GULF = "the_gulf"


def ostmark(*, war: bool, kind: str = "galley") -> Callable[[World], None]:
    """A third power, Ostmark, whose galleys stand in the Open Sea; at war with Sudland when
    ``war``, else with nobody."""

    def change(w: World) -> None:
        w["entities"] += [
            {"key": "ostmark", "kind": "polity", "name": "Ostmark"},
            {"key": "otto", "kind": "person", "name": "Otto Kell", "parent": "ostmark"},
            {"key": "far_reach", "kind": "location", "name": "The Far Reach", "at": [180, 250]}
            | {"within": "open_sea"},
        ]
        w["features"].append(
            {
                "key": "ostmark_galleys",
                "kind": "piece",
                "piece": kind,
                "name": "The Ostmark Galleys",
                "side": "ostmark",
                "places": ["far_reach"],
                "tier": 3,
                "source": "toy",
            }
        )
        w["cards"].append(
            {"person": "otto", "office": "Admiral of Ostmark", "principals": ["ostmark"]}
            | {"playable": True, "horizon_days": 14}
        )
        w["roster"].append(
            {"entity": "otto", "pitch": "The admiral.", "reach": "A fleet.", "composite": True}
        )
        if war:
            w["wars"].append(
                {"a": "ostmark", "b": "sudland", "since": "1900-03-01"} | {"source": "toy"}
            )

    return change


def into_the_gulf(
    tmp: Path, *changes: Callable[[World], None]
) -> tuple[Logged, date, list[ev.Event]]:
    """Ostmark's galleys sent into the Gulf and twenty days walked; the game, the day they
    stepped in and the events."""
    g = Logged(toy(tmp, *changes), "ilse", "tomas", "otto")
    g.send("otto", "ostmark_galleys", "gulf_roads")
    out = g.walk(day(1), day(20))
    (step,) = [
        p
        for p in payloads(out, ev.PieceStepped)
        if p.entered == entity(GULF) and p.left == entity("open_sea")
    ]
    return g, step.on, out


def test_a_neutral_fleet_enters_and_no_battle_opens(tmp_path: Path) -> None:
    g, _, out = into_the_gulf(tmp_path, ostmark(war=False))
    assert battle.fighting_area(g.state, piece(g.state, "ostmark_galleys")) == entity(GULF)
    assert payloads(out, ev.BattleOpened) == []
    assert not g.state.battles
    assert piece(g.state, "ostmark_galleys").tier == 3
    assert piece(g.state, "sudland_galleys").tier == 3


def test_a_fleet_at_war_enters_and_the_battle_opens_that_day(tmp_path: Path) -> None:
    _, stepped, out = into_the_gulf(tmp_path, ostmark(war=True))
    opened = payloads(out, ev.BattleOpened)
    assert [(o.battle.area, o.on) for o in opened] == [(entity(GULF), stepped)]
    b = opened[0].battle
    assert (b.attacker.nation, b.defender.nation) == (entity("ostmark"), entity("sudland"))
    assert b.attacker.pieces == (FeatureId(entity("ostmark_galleys")),)
    assert b.defender.pieces == (FeatureId(entity("sudland_galleys")),)
    assert b.came_from == {FeatureId(entity("ostmark_galleys")): entity("open_sea")}


def no_attack(w: World) -> None:
    """A kind of galley that may not attack, with ``kinds_in_battle`` on."""
    (galley,) = [k for k in w["piece_kinds"] if k["key"] == "galley"]
    w["piece_kinds"].append({**galley, "key": "tender", "name": "Tender", "may_attack": False})
    w["rules"] = [*w["rules"], "kinds_in_battle"]


def test_a_fleet_that_may_not_attack_enters_and_opens_no_battle_that_day(tmp_path: Path) -> None:
    world = (ostmark(war=True, kind="tender"), no_attack)
    _, stepped, out = into_the_gulf(tmp_path, *world)
    (opened,) = payloads(out, ev.BattleOpened)
    assert opened.on == stepped + timedelta(days=1)  # the next day Sudland, standing, attacks
    assert opened.battle.attacker.nation == entity("sudland")


# --- Location: a fleet in port stands in the zone the port opens on ------------------------


def norra_galleys_in_port(w: World) -> None:
    """Norra's galleys docked at Norrhavn, the port on the Gulf; Sudland's out in the Open
    Sea, sent back into the Gulf."""
    w["features"].append(
        {
            "key": "norra_galleys",
            "kind": "piece",
            "piece": "galley",
            "name": "The Norra Galleys",
            "side": "norra",
            "places": ["norrhavn"],
            "tier": 2,
            "source": "toy",
        }
    )
    w["entities"].append(
        {"key": "far_reach", "kind": "location", "name": "The Far Reach", "at": [180, 250]}
        | {"within": "open_sea"}
    )
    (galleys,) = [f for f in w["features"] if f["key"] == "sudland_galleys"]
    galleys["places"] = ["far_reach"]


def test_a_fleet_entering_a_zone_meets_the_enemy_in_its_port(tmp_path: Path) -> None:
    g = Logged(toy(tmp_path, norra_galleys_in_port), "ilse", "tomas")
    assert battle.fighting_area(g.state, piece(g.state, "norra_galleys")) == entity(GULF)
    g.send("tomas", "sudland_galleys", "gulf_roads")
    out = g.walk(day(1), day(10))
    (opened,) = payloads(out, ev.BattleOpened)
    b = opened.battle
    assert b.area == entity(GULF)
    assert (b.attacker.nation, b.defender.nation) == (entity("sudland"), entity("norra"))
    assert b.defender.pieces == (FeatureId(entity("norra_galleys")),)


# --- A neutral fleet standing among two powers at war does not keep them from fighting ----


def all_in_the_gulf(*, neutral: bool) -> Callable[[World], None]:
    """Norra's and Sudland's galleys in the Gulf from the start, and Ostmark's with them
    when ``neutral``. Ostmark's galleys come first in id order."""

    def change(w: World) -> None:
        ostmark(war=False)(w)
        w["features"].append(
            {
                "key": "norra_galleys",
                "kind": "piece",
                "piece": "galley",
                "name": "The Norra Galleys",
                "side": "norra",
                "places": ["gulf_roads"],
                "tier": 2,
                "source": "toy",
            }
        )
        (galleys,) = [f for f in w["features"] if f["key"] == "ostmark_galleys"]
        if neutral:
            galleys["places"] = ["gulf_roads"]
        else:
            w["features"].remove(galleys)

    return change


@pytest.mark.parametrize("neutral", [False, True])
def test_two_powers_at_war_in_one_zone_fight_whoever_else_stands_there(
    tmp_path: Path, neutral: bool
) -> None:
    g = Logged(toy(tmp_path, all_in_the_gulf(neutral=neutral)), "ilse", "tomas", "otto")
    here = battle.fighting(g.state)[entity(GULF)]
    assert len(here) == (3 if neutral else 2)
    if neutral:
        assert here[0].feature_id == FeatureId(entity("ostmark_galleys"))
    today = [p for p in battle.walk(g.state, g.state, day(1)) if isinstance(p, ev.BattleOpened)]
    assert [o.battle.area for o in today] == [entity(GULF)]
    b = today[0].battle
    assert (b.attacker.nation, b.defender.nation) == (entity("norra"), entity("sudland"))
    assert b.attacker.pieces == (FeatureId(entity("norra_galleys")),)
    assert b.defender.pieces == (FeatureId(entity("sudland_galleys")),)
    found = payloads(g.walk(day(1), day(10)), ev.BattleOpened)
    assert [(o.battle.area, o.on) for o in found] == [(entity(GULF), day(1))]
