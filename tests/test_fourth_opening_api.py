"""The fourth run's seat-specific opening data and the commanders-first path order.

A sidecar may hold one shared opening paragraph and two paragraphs for each chosen person.
A seat is served the shared paragraph and its own person's two, from the sidecar alone; a
host with no person gets the shared paragraph only; a world without the fields, or a corrupt
sidecar, keeps the setting crawl. The ready-made opening lists military paths before
political ones without changing who may be taken."""

from pathlib import Path
from typing import Any, cast

import pytest
import yaml

from revisionist.core.world_compile import object_id
from revisionist.engine import campaign as cmp
from revisionist.engine.llm import RecordedTransport
from revisionist.engine.store import MemoryStore, load_state
from revisionist.engine.web import dossiers, new_game_api
from revisionist.engine.web.dossiers import SidecarError
from tests.handwritten import CAST
from tests.test_web import Client, Web, web  # noqa: F401

WORLD = "autumn-1941"
SHARED = "[proposed] The whole table opens on one public morning."
CHURCHILL = ["[proposed] Churchill one.", "[proposed] Churchill two."]
ROOSEVELT = ["[proposed] Roosevelt one.", "[proposed] Roosevelt two."]


def write_sidecar(tmp: Path, people: dict[str, Any], **setting: Any) -> Path:
    doc = {
        "world": WORLD,
        "setting": {"crawl": ["Crawl one."], "dates": []} | setting,
        "people": people,
    }
    (tmp / f"{WORLD}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return tmp


def two_people(tmp: Path) -> Path:
    return write_sidecar(
        tmp,
        {
            "churchill": {"bio": "A.", "opening": CHURCHILL},
            "roosevelt": {"bio": "B.", "opening": ROOSEVELT},
        },
        shared_opening=SHARED,
    )


def campaign() -> tuple[Any, list[Any]]:
    store = MemoryStore()
    cid = cmp.new_campaign(store, cmp.load_world(cmp.world_path(WORLD)))
    return load_state(store, cid), list(store.read(cid))


def entity(state: Any, key: str) -> Any:
    return object_id(state.campaign_id, "entity", key)


@pytest.fixture
def aimed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(dossiers, "SIDECAR_DIR", tmp_path)
    return tmp_path


# --- the sidecar --------------------------------------------------------------------


def test_a_seat_gets_the_shared_paragraph_and_its_own_persons_two(aimed: Path) -> None:
    two_people(aimed)
    state, events = campaign()
    assert dossiers.opening_for(state, events, entity(state, "churchill")) == [SHARED, *CHURCHILL]
    assert dossiers.opening_for(state, events, entity(state, "roosevelt")) == [SHARED, *ROOSEVELT]


def test_one_persons_opening_never_carries_anothers(aimed: Path) -> None:
    two_people(aimed)
    state, events = campaign()
    mine = dossiers.opening_for(state, events, entity(state, "churchill"))
    assert not set(mine) & set(ROOSEVELT)
    assert dossiers.opening_for(state, events, entity(state, "stalin")) == []


def test_no_selected_person_gives_the_public_paragraph_only(aimed: Path) -> None:
    two_people(aimed)
    state, events = campaign()
    assert dossiers.opening_for(state, events, None) == []
    assert dossiers.setting(state, events)["opening_paragraphs"] == [SHARED]
    shown = repr(dossiers.setting(state, events))
    assert not any(text in shown for text in CHURCHILL + ROOSEVELT)


def test_the_roster_dossiers_hold_no_persons_opening(aimed: Path) -> None:
    two_people(aimed)
    state, events = campaign()
    out = dossiers.for_people(state, events)
    assert out and all(d["opening_paragraphs"] == [] for d in out.values())


def test_a_shared_only_sidecar_keeps_the_crawl_for_every_seat(aimed: Path) -> None:
    write_sidecar(aimed, {"churchill": {"bio": "A."}}, shared_opening=SHARED)
    state, events = campaign()
    assert dossiers.opening_for(state, events, entity(state, "churchill")) == []
    assert dossiers.setting(state, events)["crawl"] == ["Crawl one."]


def test_a_sidecar_without_openings_serves_none(aimed: Path) -> None:
    write_sidecar(aimed, {"churchill": {"bio": "A."}})
    state, events = campaign()
    assert dossiers.opening_for(state, events, entity(state, "churchill")) == []
    assert dossiers.setting(state, events)["opening_paragraphs"] == []


@pytest.mark.parametrize(
    "opening",
    [["only one"], ["a", "b", "c"], "not a list", ["a", 7], ["a", "x" * 321]],
)
def test_a_corrupt_person_opening_is_refused_and_serves_nothing(aimed: Path, opening: Any) -> None:
    write_sidecar(aimed, {"churchill": {"bio": "A.", "opening": opening}}, shared_opening=SHARED)
    with pytest.raises(SidecarError):
        dossiers.load(WORLD, aimed, aimed)
    state, events = campaign()
    assert dossiers.opening_for(state, events, entity(state, "churchill")) == []
    assert dossiers.setting(state, events) == dossiers.empty_setting()
    assert dossiers.for_people(state, events) == {}


def test_a_shared_opening_over_the_bound_is_refused_not_cut(aimed: Path) -> None:
    write_sidecar(aimed, {}, shared_opening="x" * 321)
    with pytest.raises(SidecarError) as caught:
        dossiers.load(WORLD, aimed, aimed)
    assert "shared_opening is over 320" in str(caught.value)


def test_the_opening_is_bounded_at_three_paragraphs() -> None:
    assert dossiers.OPENING_PARAGRAPHS == 3
    assert dossiers.empty_dossier()["opening_paragraphs"] == []


# --- served by the room ---------------------------------------------------------------


def new(client: Client, action: str, /, **body: Any) -> dict[str, Any]:
    status, out = client.call(f"/api/new/{action}", body)
    assert status == 200, out
    return dict(out)


class Silent:
    """A transport that fails the test on any model call."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        raise AssertionError("a model call was made")

    def __getattr__(self, name: str) -> Any:
        self.calls += 1
        raise AssertionError(f"a model call was made: {name}")


@pytest.fixture
def cast_web(web: Web) -> Web:  # noqa: F811
    transport = RecordedTransport(CAST)
    web.app.transport_factory = lambda: transport
    web.app.spawn = lambda run: run()
    return web


def test_begin_serves_the_chosen_persons_opening_with_no_model_call(
    cast_web: Web, aimed: Path
) -> None:
    two_people(aimed)
    client, _ = cast_web.signed_up("ada")
    assert not new(client, "ready", world=WORLD)["refused"]
    setup = client.me()["game"]["view"]
    assert setup["setting"]["opening_paragraphs"] == [SHARED]
    assert not any(text in repr(setup["roster"]) for text in CHURCHILL + ROOSEVELT)
    assert not new(client, "pick", name="Winston Churchill")["refused"]
    silent = Silent()
    cast_web.app.transport_factory = lambda: cast(Any, silent)
    assert not new(client, "begin")["refused"]
    game = client.me()["game"]
    assert game["phase"] == "play"
    block = game["view"]["realism"]
    assert block["dossier"]["opening_paragraphs"] == [SHARED, *CHURCHILL]
    assert silent.calls == 0
    assert block["setting"]["crawl"] == ["Crawl one."]


def test_the_roster_route_stays_closed_while_the_game_plays(cast_web: Web, aimed: Path) -> None:
    two_people(aimed)
    client, _ = cast_web.signed_up("ada")
    assert not new(client, "ready", world=WORLD)["refused"]
    assert not new(client, "pick", name="Winston Churchill")["refused"]
    assert not new(client, "begin")["refused"]
    view = client.me()["game"]["view"]
    assert view["roster"] == []
    assert "setting" not in view
    assert not any(text in repr(view) for text in ROOSEVELT)


def test_a_game_made_before_the_fields_keeps_the_crawl(cast_web: Web, aimed: Path) -> None:
    write_sidecar(aimed, {"churchill": {"bio": "A."}})
    client, _ = cast_web.signed_up("ada")
    assert not new(client, "ready", world=WORLD)["refused"]
    assert not new(client, "pick", name="Winston Churchill")["refused"]
    assert not new(client, "begin")["refused"]
    block = client.me()["game"]["view"]["realism"]
    assert block["dossier"]["opening_paragraphs"] == []
    assert block["setting"]["crawl"] == ["Crawl one."]


# --- commanders first -------------------------------------------------------------------


def test_a_ready_made_world_offers_military_before_political() -> None:
    state, _ = campaign()
    opening = new_game_api.opening(state)
    for nation in opening["nations"]:
        paths = [p["path"] for p in nation["paths"]]
        assert paths == sorted(paths, key=lambda p: (p is None, p != "military"))
    usa = next(n for n in opening["nations"] if n["name"] == "United States")
    assert [p["path"] for p in usa["paths"]] == ["military", "political"]


def test_the_path_order_changes_nothing_else_about_the_offer() -> None:
    state, _ = campaign()
    opening = new_game_api.opening(state)
    names = {p["name"] for n in opening["nations"] for path in n["paths"] for p in path["persons"]}
    assert {"Franklin D. Roosevelt", "Ernest J. King"} <= names
    assert opening["seats_left"] == opening["seats_max"]
    assert all(not p["taken"] for n in opening["nations"] for q in n["paths"] for p in q["persons"])
