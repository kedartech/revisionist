"""The destination view contract (RCH): what a seat is offered as a movement's destination.

On a territory map, each own piece's lit moves are the complete set of areas offered, and
the key each move carries is the value the lever route files. A form's own destinations
stay as shortcuts beside them, never as the whole set. On a point map the form offers every
located place, its own choices among them. Every offer is drawn from the seat's own view:
a piece the seat cannot see changes neither the offer nor the reply to a filing, and the
engine's check at filing stays the authority. Every filing here goes through the lever
route.
"""

import json
from pathlib import Path
from typing import Any

from revisionist.core.ids import EntityId
from tests import test_adjacency_moves as adj
from tests.test_web import Client, Web, web  # noqa: F401
from tests.test_web_destinations import AUTHORED, fdr, param  # noqa: F401
from tests.test_web_map import set_feature
from tests.test_web_realism import Realism, post, realism_of

AREAS = ("norra_hills", "norra_plain", "sudland_coast", "isle", "the_gulf", "open_sea")
SHORTCUTS = ["isle", "sudby", "norrhavn", "open_sea"]
"""The toy form's own destinations: two areas and two places with a position."""
FORCES = {
    "The Norra Levy": "norra_levy",
    "The Norra Kites": "norra_kites",
    "The Norra Herald": "norra_herald",
}


def territory_game(web: Web, tmp: Path, handle: str = "ada") -> tuple[Realism, Client]:  # noqa: F811
    """The toy territory world served, with ``handle`` seated as Ilse of Norra."""
    adj.toy(tmp, adj.levers)
    game = Realism(web, str(tmp / "world.yaml"))
    client = game.seat(handle, "ilse")
    game.open_play()
    return game, client


def own_pieces(client: Client) -> dict[str, dict[str, Any]]:
    marks = realism_of(client)["map"]["marks"]
    return {m["name"]: m["piece"] for m in marks if m["piece"] is not None}


def lit(client: Client) -> dict[str, list[str]]:
    """Each own piece's force key and the area keys its moves offer."""
    return {
        FORCES[name]: [m["area"]["key"] for m in piece["moves"]]
        for name, piece in own_pieces(client).items()
    }


def file(client: Client, force: str, to: str) -> dict[str, Any]:
    status, out = post(client, "lever", lever="move_piece", params={"force": force, "to": to})
    assert status == 200, out
    return dict(out)


def filed_to(client: Client) -> list[tuple[str, str]]:
    return [
        (str(o["params"]["force"]), str(o["params"]["to"]))
        for o in realism_of(client)["orders"]["orders"]
    ]


# --- Rule 1: the seat's lit moves are the whole area offer, filed by area key ----------


def test_every_lit_area_files_by_its_key_and_every_other_area_is_refused(
    web: Web,  # noqa: F811
    tmp_path: Path,
) -> None:
    _, ada = territory_game(web, tmp_path)
    offered = lit(ada)
    standing = {FORCES[n]: p["area"]["key"] for n, p in own_pieces(ada).items()}
    assert set(offered) == set(FORCES.values())
    sent: list[tuple[str, str]] = []
    refused = 0
    for force, areas in offered.items():
        assert areas, force
        for key in areas:
            out = file(ada, force, key)
            assert out["refused"] is False, (force, key, out)
            sent.append((force, key))
        for key in sorted(set(AREAS) - set(areas) - {standing[force]}):
            out = file(ada, force, key)
            assert out["refused"] is True, (force, key, out)
            refused += 1
    assert refused and filed_to(ada) == sent


def test_the_offer_reaches_areas_no_form_choice_names(
    web: Web,  # noqa: F811
    tmp_path: Path,
) -> None:
    _, ada = territory_game(web, tmp_path)
    to = param(ada, "move_piece", "to")
    for force, areas in lit(ada).items():
        named = set(SHORTCUTS) | set(to["areas"].get(force, {}).values())
        beyond = set(areas) - named
        assert beyond, force
    # the hills and the gulf have no place of their own and are no choice of the form
    assert "norra_hills" in lit(ada)["norra_levy"]
    assert "the_gulf" in lit(ada)["norra_herald"]
    out = file(ada, "norra_herald", "the_gulf")
    assert out["refused"] is False, out
    (order,) = realism_of(ada)["orders"]["orders"]
    assert order["params"] == {"force": "norra_herald", "to": "the_gulf"}
    assert order["terms"][-1] == "To: The gulf"


def test_a_point_form_offers_every_located_place(fdr: tuple[Realism, Client]) -> None:  # noqa: F811
    game, ada = fdr
    to = param(ada, "move_fleet", "to")
    located = {e.key for e in game.decl.entities if e.at is not None}
    assert {p["value"] for p in to["places"]} == located
    assert len(located) > len(AUTHORED)


# --- Rule 2: a form's own destinations stay, as shortcuts -----------------------------


def test_the_forms_own_destinations_stay_as_shortcuts(
    web: Web,  # noqa: F811
    tmp_path: Path,
) -> None:
    _, ada = territory_game(web, tmp_path)
    to = param(ada, "move_piece", "to")
    assert [c["value"] for c in to["choices"]] == SHORTCUTS
    for force in FORCES.values():
        assert to["areas"].get(force) == {"sudby": "sudland_coast", "norrhavn": "norra_plain"}
    assert "sudland_coast" in lit(ada)["norra_levy"]
    out = file(ada, "norra_levy", "sudby")
    assert out["refused"] is False, out
    assert filed_to(ada) == [("norra_levy", "sudby")]


def test_a_point_forms_own_choices_stay_among_its_places(fdr: tuple[Realism, Client]) -> None:  # noqa: F811
    _, ada = fdr
    to = param(ada, "move_fleet", "to")
    groups = {p["value"]: p["group"] for p in to["places"]}
    for key in AUTHORED:
        assert groups.get(key) == "own", key


# --- Rule 3: no hidden piece shows in the offer or in the reply to a filing -----------


def test_an_unseen_enemy_on_the_way_changes_no_offer_and_no_reply(
    web: Web,  # noqa: F811
    tmp_path: Path,
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    _, ada = territory_game(web, tmp_path / "a", "ada")
    held, bea = territory_game(web, tmp_path / "b", "bea")
    before = json.dumps(realism_of(bea), sort_keys=True)
    hills = (EntityId(held.ids["norra_hills"]),)
    set_feature(held, "sudland_levy", places=hills)
    assert json.dumps(realism_of(bea), sort_keys=True) == before
    assert lit(bea) == lit(ada)
    # the levy's way to the coast runs through the hills the hidden enemy stands in
    assert "sudland_coast" in lit(bea)["norra_levy"]
    for force, key in (("norra_levy", "sudland_coast"), ("norra_levy", "norra_hills")):
        assert file(bea, force, key) == file(ada, force, key)
