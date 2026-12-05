"""The economy heat layer as the seat sees it (EHV).

The ``economy`` block carries ``heat``: the band edges, five of them, public and fixed, and
for every land territory of the board the output it yields a month, the day that reading
is of, or None for both when the seat does not know it. ``economy_api.economy_heat`` makes
it from the seat's ``View`` alone.

The toy world (``tests/worlds/territory-toy.yaml``) is played with ``territories``,
``holders`` and ``economy`` on. Ilse sits for Norra, which holds the hills (no yields) and
the plain (grain 10, levies 2000); Tomas sits for Sudland, which holds the coast (grain 6,
iron 2) and the Isle. Grain and iron are the output role.
"""

import json
from pathlib import Path
from typing import Any

from revisionist.core.project import project
from revisionist.core.realism import economy
from revisionist.core.state import State
from revisionist.engine.advise import advise
from revisionist.engine.llm import Reply, Request
from revisionist.engine.store import MemoryStore
from revisionist.engine.web import economy_api
from revisionist.engine.web import realism_api as api
from revisionist.engine.web import realism_snapshot as rs
from tests import test_economy as te
from tests import test_realism_locks as toy_locks
from tests.test_adjacency_moves import START, Logged, World, entity, seat
from tests.test_web_economy import fixture_game
from tests.test_web_post_view import _at_wake

NORRA, SUDLAND = te.NORRA, te.SUDLAND
ISLE, COAST, PLAIN, HILLS = te.ISLE, te.COAST, te.PLAIN, te.HILLS
SCALE = [0.0, 1.0, 5.0, 10.0, 20.0]


def heat(state: State, who: str = "ilse") -> dict[str, Any] | None:
    out = economy_api.block(state, project(state, seat(who)))
    assert out is not None
    return dict(out["heat"]) if out["heat"] is not None else None


def entries(state: State, who: str = "ilse") -> dict[str, dict[str, Any]]:
    found = heat(state, who)
    assert found is not None
    return {e["territory_key"]: dict(e) for e in found["entries"]}


def values(state: State, who: str = "ilse") -> dict[str, float | None]:
    return {k: e["value"] for k, e in entries(state, who).items()}


def response(state: State, who: str = "ilse") -> bytes:
    """The seat's whole realism block as the server sends it."""
    block = rs.seat_realism(state, seat(who), set(), set(), None)
    return json.dumps(block, sort_keys=True, default=str).encode()


class _Asked:
    def __init__(self) -> None:
        self.requests: list[Request] = []

    def call(self, request: Request) -> Reply:
        self.requests.append(request)
        return Reply({"text": ""}, request.model, 0, 0, 0, 0.0)


def prompt(g: Logged, who: str = "ilse") -> bytes:
    """The prompt the seat's agent is sent for a question: the seat's view as a model
    reads it."""
    store = MemoryStore()
    store.append_all(g.log)
    asked = _Asked()
    advise(store, g.state.campaign_id, seat(who), "What now?", asked)
    (req,) = asked.requests
    return req.prompt.encode()


# --- Rule 4: heat exists only for the seat's own nation's territories ------------------


def test_the_seats_own_territories_carry_their_output_and_every_other_is_unknown(
    tmp_path: Path,
) -> None:
    state = te.game(tmp_path).state
    shown = entries(state)
    assert set(shown) == {PLAIN, HILLS, COAST, ISLE}  # land only, no sea zone
    assert shown[PLAIN] == {"territory_key": PLAIN, "value": 10.0, "as_of": START.isoformat()}
    for key in (COAST, ISLE):
        assert shown[key] == {"territory_key": key, "value": None, "as_of": None}
    assert values(state, "tomas") == {PLAIN: None, HILLS: None, COAST: 8.0, ISLE: 0.0}


# --- Rule 2: unknown differs from known zero; the scale is fixed and public -------------


def test_a_known_territory_that_yields_no_output_is_zero_not_unknown(tmp_path: Path) -> None:
    g = te.game(tmp_path, te.RICH_ISLE)
    te.taken(g, ISLE, NORRA, START)  # the taker gets no output for the lag
    shown = entries(g.state)
    assert shown[HILLS] == {"territory_key": HILLS, "value": 0.0, "as_of": START.isoformat()}
    assert shown[ISLE] == {"territory_key": ISLE, "value": 0.0, "as_of": START.isoformat()}
    assert shown[COAST]["value"] is None


def test_the_scale_is_the_five_fixed_edges_whatever_the_board_yields(tmp_path: Path) -> None:
    (tmp_path / "rich").mkdir()
    (tmp_path / "poor").mkdir()
    rich = te.game(tmp_path / "rich", te.yields(PLAIN, grain=1000, levies=2000))
    poor = te.game(tmp_path / "poor", te.yields(PLAIN, grain=0.5, levies=2000))
    for state in (rich.state, poor.state):
        shown = heat(state)
        assert shown is not None and shown["scale"] == SCALE
    assert values(rich.state)[PLAIN] == 1000.0
    assert list(economy_api.HEAT_SCALE) == SCALE


def _twins(tmp: Path, hidden: bool) -> Logged:
    """Sudland's coast and Isle each print 30 of output; in the hidden twin Sudland moves
    the Isle's iron to the coast, which then yields more than any territory prints."""
    tmp.mkdir()
    g = te.game(tmp, te.yields(COAST, grain=30), te.yields(ISLE, iron=30))
    if hidden:
        g.add([economy.move_yield(g.state, entity(ISLE), entity(COAST), "iron", 30, START)])
    return g


def test_a_hidden_high_output_changes_nothing_in_another_nations_response(
    tmp_path: Path,
) -> None:
    plain, hidden = _twins(tmp_path / "a", False), _twins(tmp_path / "b", True)
    assert values(hidden.state, "tomas")[COAST] == 60.0  # the twin carries a real change
    assert values(plain.state, "tomas")[COAST] == 30.0
    assert response(plain.state) == response(hidden.state)
    assert prompt(plain) == prompt(hidden)
    shown = heat(hidden.state)
    assert shown is not None and shown["scale"] == SCALE
    assert entries(hidden.state)[COAST] == {"territory_key": COAST, "value": None, "as_of": None}


# --- Rule 3: a map with no output yields has no heat layer -----------------------------


def _no_yields(w: World) -> None:
    for t in w["territories"]:
        t.pop("yields", None)


def test_a_map_with_no_output_yields_has_no_heat_layer(tmp_path: Path) -> None:
    state = te.game(tmp_path, _no_yields).state
    out = economy_api.block(state, project(state, seat("ilse")))
    assert out is not None and out["own"] is not None
    assert out["heat"] is None


# --- Rule 1: values only for output the seat's view knows ------------------------------


def test_a_commander_held_to_his_post_knows_no_territorys_output(tmp_path: Path) -> None:
    state = _at_wake(tmp_path / "on", 1, "territories", "holders", "economy", "post_view")
    kara, ilse = toy_locks.seat(toy_locks.KARA), toy_locks.seat(toy_locks.ILSE)
    at_post = economy_api.block(state, project(state, kara))
    minister = economy_api.block(state, project(state, ilse))
    assert at_post is not None and minister is not None
    assert at_post["heat"] is not None and minister["heat"] is not None
    assert any(e["value"] for e in minister["heat"]["entries"])
    assert at_post["heat"]["scale"] == SCALE
    assert {e["territory_key"] for e in at_post["heat"]["entries"]} == {
        e["territory_key"] for e in minister["heat"]["entries"]
    }
    assert all(e["value"] is None and e["as_of"] is None for e in at_post["heat"]["entries"])


# --- Rule 5: one function, no wider than the block's own territories ------------------


def test_the_heat_is_the_output_the_blocks_own_territories_give(tmp_path: Path) -> None:
    state = fixture_game(tmp_path)
    view = project(state, seat("ilse"))
    out = economy_api.block(state, view)
    assert out is not None and out["own"] is not None and out["heat"] is not None
    day = view.in_world_date
    assert day is not None
    assert out["heat"] == economy_api.economy_heat(view, day, economy_api.HEAT_SCALE, post=False)
    output = {
        k
        for k, r in (view.kinds.resources if view.kinds else {}).items()
        if r.role.value == "output"
    }
    held = {
        t["area"]: round(
            sum(v for k, v in t["yields"].items() if k in output) * t["factors"]["output"], 6
        )
        for t in out["own"]["territories"]
    }
    known = {
        e["territory_key"]: e["value"] for e in out["heat"]["entries"] if e["value"] is not None
    }
    assert known == held
    assert known[PLAIN] == 6.0 and known[HILLS] == 4.0


def test_the_heat_shapes_are_the_typed_ones(tmp_path: Path) -> None:
    shown = heat(te.game(tmp_path).state)
    assert shown is not None
    assert set(shown) == set(api.EconomyHeat.__annotations__)
    for e in shown["entries"]:
        assert set(e) == set(api.EconomyHeatEntry.__annotations__)
