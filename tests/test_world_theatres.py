"""Every placed location in Autumn 1941 sits in a theatre, and each theatre groups places."""

from collections import Counter

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import replay, state_hash
from revisionist.core.ids import CampaignId, EntityId
from revisionist.core.ontology import EntityKind
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import realism_tick
from revisionist.engine.realism_tick import run_realism_tick
from revisionist.engine.store import MemoryStore, load_state

CAMPAIGN = CampaignId("01ARZ3NDEKTSV4RRFFQ69G5FAV")
AUTUMN = cmp.load_world(cmp.world_path("autumn-1941"))
KEYS = {k: EntityId(v) for k, v in resolve_keys(AUTUMN, CAMPAIGN).items()}
MAX_THEATRES = 12
"""The eight theatres of the five war regions and the four the whole globe adds [proposed] (WGD)."""
PLACED = [d for d in AUTUMN.entities if d.kind is EntityKind.LOCATION and d.at is not None]


def test_every_placed_location_has_a_theatre() -> None:
    assert [d.key for d in PLACED if not d.theatre] == []


def test_every_placed_location_lies_within_an_area() -> None:
    areas = {t.key for t in AUTUMN.territories} | {z.key for z in AUTUMN.sea_zones}
    assert PLACED
    assert [d.key for d in PLACED if d.within not in areas] == []


def test_between_five_and_twelve_theatres_and_none_with_fewer_than_two_places() -> None:
    counts = Counter(d.theatre for d in PLACED)
    assert 5 <= len(counts) <= MAX_THEATRES
    assert {t: n for t, n in counts.items() if n < 2} == {}


def test_only_places_carry_a_theatre() -> None:
    assert [d.key for d in AUTUMN.entities if d.theatre and d not in PLACED] == []


def test_the_world_compiles_and_each_place_keeps_its_theatre() -> None:
    state = replay(compile_world(AUTUMN, CAMPAIGN, cmp.versions()))
    ids = resolve_keys(AUTUMN, CAMPAIGN)
    for d in PLACED:
        assert state.entities[EntityId(ids[d.key])].theatre == d.theatre


REGION_LABELS = {
    "eastern_front": "The Eastern Front",
    "europe": "Europe",
    "atlantic": "The Atlantic",
    "war_zone": "The war zone",
    "mediterranean": "The Mediterranean and the Middle East",
    "pacific": "Pacific",
    "americas": "The Americas",
    "africa": "Africa and Arabia",
    "inner_asia": "India and Inner Asia",
    "australasia": "Australasia",
    "southern_seas": "The Southern and Polar Seas",
}


def test_the_pacific_region_is_labelled_pacific() -> None:
    assert {r.key: r.name for r in AUTUMN.regions} == REGION_LABELS


def _pacific_members(world: WorldFile) -> set[str]:
    land = {d.key for d in world.territories if d.region == "pacific"}
    sea = {d.key for d in world.sea_zones if d.region == "pacific"}
    return land | sea


def test_the_pacific_region_keeps_its_key_and_its_members() -> None:
    assert [r.key for r in AUTUMN.regions] == list(REGION_LABELS)
    members = _pacific_members(AUTUMN)
    assert members
    assert members == _pacific_members(_with_label(AUTUMN, "China"))


def _with_label(world: WorldFile, name: str) -> WorldFile:
    regions = tuple(
        r.model_copy(update={"name": name}) if r.key == "pacific" else r for r in world.regions
    )
    return world.model_copy(update={"regions": regions})


def _stored(world: WorldFile) -> MemoryStore:
    store = MemoryStore()
    store.append_all(compile_world(world, CAMPAIGN, cmp.versions()))
    realism_tick.seat_player(store, CAMPAIGN, KEYS["churchill"])
    return store


def _wake(store: MemoryStore, world: WorldFile, mp: pytest.MonkeyPatch) -> str:
    mp.setattr(cmp, "load_world", lambda _path: world)
    run_realism_tick(store, CAMPAIGN)
    return state_hash(load_state(store, CAMPAIGN))


def test_a_stored_game_takes_no_amendment_and_keeps_its_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = _with_label(AUTUMN, "China")
    stored = _stored(old)
    twin = _stored(old)
    kept = _wake(twin, old, monkeypatch)
    with monkeypatch.context() as mp:
        shipped = _wake(stored, AUTUMN, mp)
    assert shipped == kept
    assert [e for e in stored.read(CAMPAIGN) if isinstance(e.payload, ev.CardAmended)] == []
