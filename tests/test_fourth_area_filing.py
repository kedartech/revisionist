"""The order form files a movement to any public board area (ZON).

With ``territories`` on, a movement form's destination takes the key of any territory or sea
zone on the board, not only the form's own choices or a place with a position. Every case
files through ``draft_order`` and ``file_order``, as the lever route does.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import replay
from revisionist.core.ids import derived_id
from revisionist.core.realism.pipeline import Order, OrderStatus
from revisionist.core.realism.resolvers import movement
from revisionist.core.state import State
from revisionist.core.world import WorldFile
from revisionist.engine import realism_tick
from revisionist.engine.store import MemoryStore
from tests import test_adjacency_moves as adj
from tests.test_territory_model import CAMPAIGN, created

SHORTCUTS = {"isle", "sudby", "norrhavn", "open_sea"}


def claimed(events: list[ev.Event], *people: str) -> list[ev.Event]:
    more = list(events)
    for person in people:
        last = more[-1]
        payload = ev.CharacterClaimed(seat_id=adj.seat(person), entity_id=adj.entity(person))
        more.append(
            last.model_copy(
                update={
                    "seq": last.seq + 1,
                    "event_id": derived_id(CAMPAIGN, "event", str(last.seq + 1)),
                    "payload": payload,
                }
            )
        )
    return more


def stored(world: WorldFile) -> tuple[MemoryStore, State]:
    events = claimed(created(world)[0], "ilse", "tomas")
    store = MemoryStore()
    store.append_all(events)
    return store, replay(events)


def filed_game(tmp: Path, *changes: Callable[[adj.World], None]) -> tuple[MemoryStore, State]:
    return stored(adj.toy(tmp, adj.levers, *changes))


def file(store: MemoryStore, by: str, force: str, to: str) -> Order:
    return realism_tick.file_order(
        store, CAMPAIGN, adj.seat(by), "move_piece", {"force": force, "to": to}
    )


def reached(state: State, order: Order) -> State:
    """The piece after the order is enacted and thirty days are walked."""
    done = order.model_copy(update={"status": OrderStatus.ENACTED})
    sent = adj.fold_changes(state, movement.order_changes(state, done))
    return adj.walk(sent, adj.day(1), adj.day(30))[0]


def galleys_without_the_shortcut(w: adj.World) -> None:
    """Sudland's galleys on the form, with the open sea no longer one of its choices."""
    for card in w["cards"]:
        for lever in card["levers"]:
            for p in lever["params"]:
                if p["name"] == "force":
                    p["choices"] = [*dict.fromkeys([*p["choices"], "sudland_galleys"])]
                else:
                    p["choices"] = [c for c in p["choices"] if c != "open_sea"]


def logged(store: MemoryStore) -> list[ev.Event]:
    return list(store.read(CAMPAIGN))


def test_a_sea_zone_that_is_no_shortcut_files_and_the_piece_reaches_it(tmp_path: Path) -> None:
    store, state = filed_game(tmp_path, galleys_without_the_shortcut)
    card = state.cards[state.seats[adj.seat("tomas")].embodies]
    (to,) = [p for p in card.levers[0].params if p.name == "to"]
    assert "open_sea" not in to.choices
    order = file(store, "tomas", "sudland_galleys", "open_sea")
    assert order.params["to"] == "open_sea"
    assert any(isinstance(e.payload, ev.OrderDrafted) for e in logged(store))
    assert adj.where(state, "sudland_galleys") == adj.entity("the_gulf")
    assert adj.where(reached(state, order), "sudland_galleys") == adj.entity("open_sea")


def test_a_territory_that_is_no_shortcut_files(tmp_path: Path) -> None:
    store, state = filed_game(tmp_path)
    order = file(store, "ilse", "norra_levy", "sudland_coast")
    assert order.params["to"] == "sudland_coast"
    assert adj.where(reached(state, order), "norra_levy") == adj.entity("sudland_coast")


@pytest.mark.parametrize("to", ["atlantis", "norra", "ilse", "norra_levy", ""])
def test_a_key_that_is_no_board_area_is_refused_and_nothing_is_logged(
    tmp_path: Path, to: str
) -> None:
    store, _ = filed_game(tmp_path)
    before = len(logged(store))
    with pytest.raises(ValueError, match="is not a place on the map"):
        file(store, "ilse", "norra_levy", to)
    assert len(logged(store)) == before


def test_a_force_the_seat_does_not_own_is_still_refused(tmp_path: Path) -> None:
    store, _ = filed_game(tmp_path)
    before = len(logged(store))
    with pytest.raises(ValueError):
        file(store, "ilse", "sudland_levy", "the_gulf")
    assert len(logged(store)) == before


def test_a_land_piece_filed_to_a_sea_zone_still_meets_the_reach_check(tmp_path: Path) -> None:
    store, _ = filed_game(tmp_path)
    before = len(logged(store))
    with pytest.raises(ValueError, match="cannot stand in The Open Sea"):
        file(store, "ilse", "norra_levy", "open_sea")
    assert len(logged(store)) == before


def test_without_territories_an_area_key_is_no_place(tmp_path: Path) -> None:
    def off(w: adj.World) -> None:
        w["rules"] = []

    store, _ = stored(adj.toy(tmp_path, adj.levers, off))
    with pytest.raises(ValueError, match="is not a place on the map"):
        file(store, "ilse", "norra_levy", "the_gulf")


def test_a_nonmovement_enum_does_not_widen(tmp_path: Path) -> None:
    _store, state = filed_game(tmp_path)
    form = next(x for x in state.cards[state.seats[adj.seat("ilse")].embodies].levers if x.params)
    assert form.resolver == "movement"
    with pytest.raises(ValueError, match="is not one of"):
        realism_tick.draft_order(
            state, adj.seat("ilse"), "move_piece", {"force": "the_gulf", "to": "sudby"}
        )
