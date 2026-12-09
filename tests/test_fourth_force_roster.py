"""The cabinet world's forces: the kinds a service may raise and the roster it starts with.

The services raise kinds by service, not by the ground a kind moves on: the War Department
raises the air groups as well as the army, both services raise transports, and the navy alone
raises fleets and escorts. Every starting formation is audited below, and a game stored from
the shipped Autumn 1941 file reads none of it."""

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from revisionist.core import events as ev
from revisionist.core.fold import _granted, state_hash
from revisionist.core.ids import CampaignId, EntityId, FeatureId
from revisionist.core.state import Rule, State
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import WorldError, compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import realism_tick
from revisionist.engine.realism_tick import run_realism_tick
from revisionist.engine.store import MemoryStore, load_state

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = CampaignId("01ARZ3NDEKTSV4RRFFQ69G5FAV")
CABINET_PATH = ROOT / "worlds" / "autumn-1941-cabinet.yaml"
SHIPPED = cmp.load_world(cmp.world_path("autumn-1941"))
CABINET = cmp.load_world(cmp.world_path("autumn-1941-cabinet"))
KEYS = {k: EntityId(v) for k, v in resolve_keys(CABINET, CAMPAIGN).items()}

SHIPPED_DIGEST = "09a0be5e660c1fe5ca7b2b0b53eaef54"
"""blake2b-128 of worlds/autumn-1941.yaml's bytes on the item's base; this item leaves it."""

DOMAINS = frozenset({"land", "sea", "air", "envoy"})

ELIGIBLE = {
    "infantry": ("army",),
    "armour": ("army",),
    "garrison": ("army",),
    "battle_fleet": ("navy",),
    "carrier_force": ("navy",),
    "submarines": ("navy",),
    "escort": ("navy",),
    "transport": ("army", "navy"),
    "fighters": ("army", "navy"),
    "bombers": ("army",),
    "envoy": (),
}
"""Who may raise each kind. In 1941 the air groups were the War Department's, and both
departments ran transports; the domain says nothing about the service."""

COMMANDER = {
    "us_atlantic_fleet": ("roosevelt", "king"),
    "atlantic_fleet_carriers": ("roosevelt", "king"),
    "us_pacific_fleet": ("roosevelt", "knox"),
    "pacific_fleet_carriers": ("roosevelt", "knox"),
    "pacific_submarine_force": ("roosevelt", "knox"),
    "hawaiian_department": ("stimson",),
    "hawaiian_air_force": ("stimson",),
    "eighteenth_bombardment_wing": ("stimson",),
}
"""Every American starting force, with the cards that command it."""

MANIFEST = {
    "us_atlantic_fleet": ("usa", "battle_fleet"),
    "atlantic_fleet_carriers": ("usa", "carrier_force"),
    "us_pacific_fleet": ("usa", "battle_fleet"),
    "pacific_fleet_carriers": ("usa", "carrier_force"),
    "pacific_submarine_force": ("usa", "submarines"),
    "home_fleet": ("uk", "battle_fleet"),
    "home_fleet_carrier": ("uk", "carrier_force"),
    "uboat_arm": ("germany", "submarines"),
    "combined_fleet": ("japan", "battle_fleet"),
    "first_air_fleet": ("japan", "carrier_force"),
    "sixth_fleet": ("japan", "submarines"),
    "army_group_centre": ("germany", "infantry"),
    "second_panzer_group": ("germany", "armour"),
    "third_panzer_group": ("germany", "armour"),
    "soviet_western_front": ("ussr", "infantry"),
    "hawaiian_department": ("usa", "garrison"),
    "hawaiian_air_force": ("usa", "fighters"),
    "eighteenth_bombardment_wing": ("usa", "bombers"),
    "western_approaches": ("uk", "battle_fleet"),
    "home_forces": ("uk", "infantry"),
    "bomber_command": ("uk", "bombers"),
    "replacement_army": ("germany", "garrison"),
    "luftwaffe_centre": ("germany", "fighters"),
    "general_defence_command": ("japan", "garrison"),
    "southern_army": ("japan", "infantry"),
    "eleventh_air_fleet": ("japan", "bombers"),
    "baltic_fleet": ("ussr", "battle_fleet"),
    "baltic_submarines": ("ussr", "submarines"),
    "northern_fleet": ("ussr", "battle_fleet"),
    "leningrad_front": ("ussr", "infantry"),
    "italian_army": ("italy", "infantry"),
    "chinese_army": ("china", "infantry"),
    "mediterranean_fleet": ("uk", "battle_fleet"),
    "tenth_submarine_flotilla": ("uk", "submarines"),
    "western_desert_force": ("uk", "infantry"),
    "tobruk_garrison": ("uk", "garrison"),
    "italian_fleet": ("italy", "battle_fleet"),
    "italian_army_libya": ("italy", "infantry"),
    "xx_corps": ("italy", "armour"),
    "afrika_korps": ("germany", "armour"),
    "ninth_war_area": ("china", "infantry"),
    "eleventh_army": ("japan", "infantry"),
    "finnish_army": ("finland_state", "infantry"),
    "india_command": ("uk", "infantry"),
    "australian_home_forces": ("uk", "garrison"),
    "east_indies_station": ("uk", "battle_fleet"),
    "south_atlantic_station": ("uk", "battle_fleet"),
    "far_eastern_front": ("ussr", "infantry"),
    "transbaikal_front": ("ussr", "infantry"),
    "central_asian_district": ("ussr", "garrison"),
    "gondar_garrison": ("italy", "garrison"),
    "free_french_africa": ("free_france", "garrison"),
    "force_publique": ("belgium", "garrison"),
    "ethiopian_army": ("ethiopia_state", "garrison"),
    "mexican_army": ("mexico_state", "garrison"),
    "guatemalan_army": ("guatemala", "garrison"),
    "venezuelan_army": ("venezuela", "garrison"),
    "peruvian_army": ("peru", "garrison"),
    "brazilian_army": ("brazil", "garrison"),
    "argentine_army": ("argentina", "garrison"),
    "chilean_army": ("chile_state", "garrison"),
    "saudi_army": ("saudi_arabia", "garrison"),
    "liberian_frontier_force": ("liberia_state", "garrison"),
    "afghan_army": ("afghanistan_state", "garrison"),
    "tibetan_army": ("tibet", "garrison"),
    "mongolian_army": ("mongolia_state", "garrison"),
    "moscow_mission": ("uk", "envoy"),
    "kurusu_mission": ("japan", "envoy"),
}
"""Every starting formation of the cabinet world, by key: its side and its kind."""


def _raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(CABINET_PATH.read_text())
    return data


def _problems(raw: dict[str, Any]) -> list[str]:
    try:
        world = WorldFile.model_validate(raw)
        world = world.model_copy(
            update={"map_data": CABINET.map_data, "developments": CABINET.developments}
        )
        compile_world(world, CAMPAIGN, cmp.versions())
    except WorldError as exc:
        return list(exc.problems)
    return []


def _kind(raw: dict[str, Any], key: str) -> dict[str, Any]:
    found: list[dict[str, Any]] = [k for k in raw["piece_kinds"] if k["key"] == key]
    (kind,) = found
    return kind


def _pieces(raw: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in raw["features"] if f["kind"] == "piece"]


def duplicates(raw: dict[str, Any]) -> list[str]:
    """The formations a world names twice: one name on two pieces."""
    seen: dict[str, int] = {}
    for p in _pieces(raw):
        seen[p["name"]] = seen.get(p["name"], 0) + 1
    return sorted(n for n, count in seen.items() if count > 1)


def _commanders(state: State, fid: FeatureId) -> set[EntityId]:
    return {p for p, c in state.cards.items() if any(fid in d.forces for d in c.authority)}


def _compiled() -> State:
    store = MemoryStore()
    store.append_all(compile_world(CABINET, CAMPAIGN, cmp.versions()))
    return load_state(store, CAMPAIGN)


# --- rule 1: transports and escorts, raised by service and not by domain ----------------


def test_the_cabinet_world_declares_transports_and_escorts_at_sea() -> None:
    kinds = {k.key: k for k in CABINET.piece_kinds}
    assert {"transport", "escort"} <= set(kinds)
    assert kinds["transport"].domain == kinds["escort"].domain == "sea"
    assert set(kinds["transport"].carries) == {"infantry", "armour", "garrison"}
    assert not kinds["transport"].may_attack
    assert any(a.facing == "submarines" for a in kinds["escort"].against)


def test_each_kind_names_the_services_that_raise_it_apart_from_its_domain() -> None:
    kinds = {k.key: k for k in CABINET.piece_kinds}
    assert {k: tuple(v.eligible_services) for k, v in kinds.items()} == ELIGIBLE
    assert not any(set(k.eligible_services) & DOMAINS for k in kinds.values())
    assert kinds["fighters"].domain == "air" and "army" in kinds["fighters"].eligible_services


def test_a_missing_kind_is_refused() -> None:
    raw = _raw()
    raw["piece_kinds"] = [k for k in raw["piece_kinds"] if k["key"] != "submarines"]
    assert any("unknown piece kind submarines" in p for p in _problems(raw))


def test_a_service_no_budget_names_is_refused() -> None:
    raw = _raw()
    _kind(raw, "fighters")["eligible_services"] = ["air"]
    assert "piece kind fighters: air is no budget's service" in _problems(raw)


# --- rule 2: formations once each, raising lines by command level ----------------------


def test_no_formation_is_named_twice_and_a_copied_fleet_is_caught() -> None:
    raw = _raw()
    assert duplicates(raw) == []
    (fleet,) = (p for p in _pieces(raw) if p["key"] == "us_pacific_fleet")
    raw["features"].append({**fleet, "key": "pacific_fleet"})
    assert duplicates(raw) == ["US Pacific Fleet"]


def test_the_split_fleets_stay_split_and_are_not_doubled() -> None:
    pieces = {p["key"]: p for p in _pieces(_raw())}
    for fleet, carriers in (
        ("us_pacific_fleet", "pacific_fleet_carriers"),
        ("us_atlantic_fleet", "atlantic_fleet_carriers"),
    ):
        assert (pieces[fleet]["piece"], pieces[carriers]["piece"]) == (
            "battle_fleet",
            "carrier_force",
        )
        assert pieces[fleet]["places"] == pieces[carriers]["places"]


def test_every_starting_formation_is_in_the_manifest_and_its_references_hold() -> None:
    raw = _raw()
    pieces = _pieces(raw)
    assert {p["key"]: (p["side"], p["piece"]) for p in pieces} == MANIFEST
    kinds = {k["key"] for k in raw["piece_kinds"]}
    entities = {e["key"] for e in raw["entities"]}
    places = entities | {z["key"] for z in raw["sea_zones"]}
    for p in pieces:
        assert p["piece"] in kinds, p["key"]
        assert p["side"] in entities, p["key"]
        assert set(p["places"]) <= places, p["key"]
    forces = {
        f for c in raw["cards"] for d in c.get("authority") or () for f in d.get("forces", ())
    }
    assert forces <= {p["key"] for p in pieces}


def test_the_raising_lines_set_what_each_level_may_raise() -> None:
    (plan,) = CABINET.raisings
    assert plan.nation == "usa"
    small, largest = plan.small, plan.largest
    kinds = {k.key: k for k in CABINET.piece_kinds}
    within = {
        k
        for k, v in kinds.items()
        if v.cost is not None
        and v.lead_days is not None
        and v.cost.output <= small.output
        and v.cost.manpower <= small.manpower
        and v.lead_days <= small.lead_days
    }
    at_top = {
        k
        for k, v in kinds.items()
        if v.cost is not None
        and v.lead_days is not None
        and (
            v.cost.output >= largest.output
            or v.cost.manpower >= largest.manpower
            or v.lead_days >= largest.lead_days
        )
    }
    assert {"escort", "transport", "garrison"} <= within
    assert {"battle_fleet", "carrier_force"} <= at_top
    assert not within & at_top


# --- rule 3: the budget conserves and every force has its seat ----------------------------


def test_the_budget_gives_out_no_more_than_the_whole_and_its_seats_hold_offices() -> None:
    (budget,) = CABINET.budgets
    assert budget.nation == "usa" and budget.splitter == "us_presidency"
    assert sum(s.share for s in budget.services) <= 1
    assert {s.key: s.office for s in budget.services} == {
        "army": "war_department",
        "navy": "navy_department",
    }
    offices = {a.key for a in CABINET.assets if a.kind == "office"}
    assert {m for s in budget.services for m in s.members} <= offices


def test_every_american_force_is_commanded_by_its_intended_cards() -> None:
    state = _compiled()
    ids = resolve_keys(CABINET, CAMPAIGN)
    for key, people in COMMANDER.items():
        assert _commanders(state, FeatureId(ids[key])) == {KEYS[p] for p in people}, key
    american = {p["key"] for p in _pieces(_raw()) if p["side"] == "usa"}
    assert american == set(COMMANDER)


def test_a_raised_piece_is_its_commanders_alone() -> None:
    state = _compiled()
    ids = resolve_keys(CABINET, CAMPAIGN)
    escort = state.features[FeatureId(ids["us_atlantic_fleet"])].model_copy(
        update={"feature_id": FeatureId("raised_escort")}
    )
    state = state.model_copy(update={"features": {**state.features, escort.feature_id: escort}})
    granted = _granted(state, escort, KEYS["king"])
    assert _commanders(granted, escort.feature_id) == {KEYS["king"]}


# --- rule 4: the switches, and nothing reaches a stored game ------------------------------


def test_the_cabinet_world_switches_on_raising_by_service_and_loans() -> None:
    assert {Rule.SERVICE_BUDGETS, Rule.SERVICE_RAISING, Rule.FORCE_LOANS} <= set(CABINET.rules)
    assert len(CABINET.loans) == 1 and CABINET.loans[0].nation == "usa"
    assert _problems(_raw()) == []


def test_the_shipped_file_is_unchanged_and_names_none_of_it() -> None:
    shipped = (ROOT / "worlds" / "autumn-1941.yaml").read_bytes()
    assert hashlib.blake2b(shipped, digest_size=16).hexdigest() == SHIPPED_DIGEST
    assert not {"transport", "escort"} & {k.key for k in SHIPPED.piece_kinds}
    assert not {Rule.SERVICE_BUDGETS, Rule.SERVICE_RAISING, Rule.FORCE_LOANS} & set(SHIPPED.rules)


def _stored() -> MemoryStore:
    store = MemoryStore()
    store.append_all(compile_world(SHIPPED, CAMPAIGN, cmp.versions()))
    realism_tick.seat_player(store, CAMPAIGN, KEYS["roosevelt"])
    return store


def test_a_stored_autumn_game_wakes_once_with_no_amendment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stored, twin = _stored(), _stored()
    with monkeypatch.context() as mp:
        mp.setattr(cmp, "load_world", lambda _path: SHIPPED)
        run_realism_tick(twin, CAMPAIGN)
    run_realism_tick(stored, CAMPAIGN)
    assert state_hash(load_state(stored, CAMPAIGN)) == state_hash(load_state(twin, CAMPAIGN))
    assert [e for e in stored.read(CAMPAIGN) if isinstance(e.payload, ev.CardAmended)] == []
