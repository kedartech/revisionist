"""The cabinet world: six playable American offices on one table, in their own world file.

The shipped Autumn 1941 file stays as it is, so stored games read no new card data; the
cabinet file is a full copy of it that differs only in the American cabinet's data."""

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from revisionist.core import events as ev
from revisionist.core.fold import replay, state_hash
from revisionist.core.ids import CampaignId, EntityId, FeatureId, SeatId, derived_id
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import remits
from revisionist.core.realism.effect import ActObject as O
from revisionist.core.realism.effect import ActParams, ActRequest, MoveForce
from revisionist.core.realism.effect import ActVerb as V
from revisionist.core.realism.remits import Channel
from revisionist.core.roster import Floor, admits
from revisionist.core.state import Rule, State
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import realism_tick, session_zero
from revisionist.engine.realism_tick import run_realism_tick
from revisionist.engine.store import MemoryStore, load_state

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = CampaignId("01ARZ3NDEKTSV4RRFFQ69G5FAV")
SHIPPED = cmp.load_world(cmp.world_path("autumn-1941"))
CABINET = cmp.load_world(cmp.world_path("autumn-1941-cabinet"))
KEYS = {k: EntityId(v) for k, v in resolve_keys(CABINET, CAMPAIGN).items()}

TODAY = date(1941, 9, 1)
"""The world's first day; a political act filed today is taken in the next day's round."""
SIX = ("roosevelt", "wallace", "hull", "stimson", "knox", "rayburn")
OFFICES = {
    "roosevelt": "us_presidency",
    "wallace": "us_vice_presidency",
    "hull": "state_department",
    "stimson": "war_department",
    "knox": "navy_department",
    "rayburn": "house_speakership",
}
OPPONENTS = ("wheeler", "nomura")
NEW_SWITCHES = {
    Rule.OFFICE_REMITS,
    Rule.POLITICAL_ACTIONS,
    Rule.POLITICAL_ROUNDS,
    Rule.POLITICAL_PROGRAMS,
    Rule.ARRANGEMENTS,
    Rule.DELEGATIONS,
    Rule.GROUP_ACTIONS,
    Rule.PUBLICATION,
    Rule.POLITICAL_OPPOSITION,
    Rule.CABINET_CRISIS,
    Rule.SERVICE_BUDGETS,
    Rule.SERVICE_RAISING,
    Rule.FORCE_LOANS,
    Rule.WAKE_NARRATIVE,
    Rule.SEASON_CARRY,
}
NOT_LANDED: set[Rule] = set()
"""Rules whose items have not landed; the cabinet world must leave them off."""

CHANNELS = {
    "roosevelt": {Channel.ECONOMY, Channel.FIGURES, Channel.REPORTS},
    "wallace": set(),
    "hull": {Channel.OFFERS, Channel.AGREEMENTS, Channel.REPORTS},
    "stimson": {Channel.FORCES, Channel.REPORTS},
    "knox": {Channel.FORCES, Channel.REPORTS},
    "rayburn": {Channel.GROUPS},
}
NATION_WIDE = {Channel.ECONOMY, Channel.GROUPS, Channel.OFFERS, Channel.AGREEMENTS, Channel.AIMS}

# Top-level sections the cabinet copy may change, and how. Every other section is equal.
ADDED_ONLY = {"assets", "pipelines", "mandates", "roster", "schedule"}
NEW_SECTIONS = {
    "remits",
    "programs",
    "questions",
    "arrangements",
    "crisis",
    "budgets",
    "raisings",
    "loans",
    "continuation",
}
NEW_KINDS = {"transport", "escort"}
"""The kinds the force roster adds; every old kind keeps its fields and gains the services
that raise it (``eligible_services``)."""


def _raw(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(path.read_text())
    return data


def _by(items: list[dict[str, Any]], field: str) -> dict[str, dict[str, Any]]:
    return {i[field]: i for i in items}


def _key(item: dict[str, Any]) -> str:
    return str(item.get("key") or item.get("entity") or item.get("person"))


# --- the copy -----------------------------------------------------------------------


def test_the_cabinet_file_differs_from_the_shipped_one_only_in_the_cabinet() -> None:
    old = _raw(ROOT / "worlds" / "autumn-1941.yaml")
    new = _raw(ROOT / "worlds" / "autumn-1941-cabinet.yaml")
    assert set(new) - set(old) == NEW_SECTIONS
    assert set(old) <= set(new)
    for section in sorted(
        set(old) - ADDED_ONLY - {"world", "name", "rules", "cards", "piece_kinds"}
    ):
        assert new[section] == old[section], section
    old_kinds, new_kinds = _by(old["piece_kinds"], "key"), _by(new["piece_kinds"], "key")
    assert set(new_kinds) - set(old_kinds) == NEW_KINDS
    for k, kind in old_kinds.items():
        assert {f: v for f, v in new_kinds[k].items() if f != "eligible_services"} == kind, k
    for section in sorted(ADDED_ONLY):
        before = {_key(i): i for i in old[section]}
        after = {_key(i): i for i in new[section]}
        assert {k: after[k] for k in before} == before, section
    old_cards, new_cards = _by(old["cards"], "person"), _by(new["cards"], "person")
    assert set(new_cards) == set(old_cards)
    changed = {p for p in old_cards if new_cards[p] != old_cards[p]}
    assert changed == (set(SIX) - {"roosevelt"}) | set(OPPONENTS)
    for p in OPPONENTS:
        assert {k: v for k, v in new_cards[p].items() if k != "opposition"} == old_cards[p]


def test_the_cabinet_file_adds_only_landed_switches_and_the_shipped_file_none() -> None:
    assert set(CABINET.rules) - set(SHIPPED.rules) == NEW_SWITCHES
    assert set(SHIPPED.rules) <= set(CABINET.rules)
    assert not (NOT_LANDED | NEW_SWITCHES) & set(SHIPPED.rules)
    assert not NOT_LANDED & set(CABINET.rules)


def test_the_cabinet_dossiers_differ_only_in_the_six_offices() -> None:
    old = _raw(ROOT / "worlds" / "dossiers" / "autumn-1941.yaml")
    new = _raw(ROOT / "worlds" / "dossiers" / "autumn-1941-cabinet.yaml")
    assert new["world"] == "autumn-1941-cabinet"
    assert {k: v for k, v in new.items() if k not in ("world", "people")} == {
        k: v for k, v in old.items() if k not in ("world", "people")
    }
    old_people, new_people = old["people"], new["people"]
    assert set(new_people) == set(old_people) | set(SIX)
    assert {p: v for p, v in new_people.items() if p not in SIX} == {
        p: v for p, v in old_people.items() if p not in SIX
    }
    assert all(new_people[p]["arena"] and new_people[p]["bio"] for p in SIX)


AMENDED = ("allies", "opposes", "answers", "voice", "addressed_as")
"""The card fields a stored game takes from its world file at each wake."""


def test_the_cabinet_file_keeps_every_field_a_stored_game_rereads() -> None:
    old = {c.person: c for c in SHIPPED.cards}
    for card in CABINET.cards:
        for field in AMENDED:
            assert getattr(card, field) == getattr(old[card.person], field), (card.person, field)


# --- the six offices ------------------------------------------------------------------


def _compiled(world: WorldFile = CABINET) -> State:
    return replay(compile_world(world, CAMPAIGN, cmp.versions()))


def _card(world: WorldFile, person: str) -> Any:
    return next(c for c in world.cards if c.person == person)


@pytest.mark.parametrize("person", SIX)
def test_each_office_is_admitted_to_the_roster(person: str) -> None:
    state = _compiled()
    assert admits(state, state.cards[KEYS[person]], Floor()) == ()


@pytest.mark.parametrize("person", SIX)
def test_each_office_holds_its_own_post(person: str) -> None:
    card = _card(CABINET, person)
    assert card.playable
    assert card.post == OFFICES[person]
    holder = next(a for a in CABINET.assets if a.key == OFFICES[person]).controller
    assert holder == person


def test_each_office_has_a_lever_through_a_pipeline_no_other_office_uses() -> None:
    forms = {p: {lv.pipeline for lv in _card(CABINET, p).levers} for p in SIX}
    assert all(forms.values())
    for p in SIX:
        others = set().union(*(forms[q] for q in SIX if q != p))
        assert forms[p] - others, p


def test_each_office_has_three_aims_of_its_own_that_a_rule_can_judge() -> None:
    aims = {p: _card(CABINET, p).aims for p in SIX}
    for p in SIX:
        card = _card(CABINET, p)
        assert len(card.aims) >= 3, p
        judged = {r.aim for r in card.aim_rules if r.condition is not None}
        assert {1, 2, 3} <= judged, p
    assert len({tuple(a) for a in aims.values()}) == len(SIX)


def test_the_vice_president_holds_a_standing_job_of_his_own() -> None:
    card = _card(CABINET, "wallace")
    boards = next(a for a in card.authority if a.name == "economic_defense")
    assert "Economic Defense Board" in boards.summary
    assert "Supply Priorities and Allocations Board" in boards.summary
    assert {lv.pipeline for lv in card.levers} == {"vp_boards"}


def test_ordinary_legislators_stay_unplayed() -> None:
    for person in ("nye", "wheeler", "mccormack"):
        card = next((c for c in CABINET.cards if c.person == person), None)
        assert card is None or not card.playable, person


def test_the_opponents_move_within_bounds() -> None:
    for person in OPPONENTS:
        card = _card(CABINET, person)
        assert card.opposition is not None
        assert card.opposition.moves
        assert _card(SHIPPED, person).opposition is None


# --- four people at the table -----------------------------------------------------------


def _seat(person: str) -> SeatId:
    return SeatId(derived_id(CAMPAIGN, "seat", KEYS[person]))


def _table(four: tuple[str, ...]) -> State:
    store = MemoryStore()
    store.append_all(compile_world(CABINET, CAMPAIGN, cmp.versions()))
    for p in four:
        session_zero.claim(store, CAMPAIGN, _seat(p), p)
    realism_tick.open_play(store, CAMPAIGN)
    return load_state(store, CAMPAIGN)


EXECUTIVE = ("roosevelt", "wallace", "hull", "stimson")
SERVICES = ("knox", "rayburn", "hull", "wallace")


@pytest.mark.parametrize("four", [EXECUTIVE, SERVICES])
def test_four_people_claim_four_offices_and_the_other_two_run_as_unclaimed(
    four: tuple[str, ...],
) -> None:
    state = _table(four)
    assert state.in_world_date == TODAY
    humans = cmp.human_seats(state)
    assert {_seat(p) for p in four} == set(humans)
    for p in set(SIX) - set(four):
        assert _seat(p) not in state.seats
        assert KEYS[p] in state.cards


@pytest.mark.parametrize("four", [EXECUTIVE, SERVICES])
def test_each_claimed_office_reads_only_its_own_remit(four: tuple[str, ...]) -> None:
    state = _table(four)
    for p in four:
        assert remits.project(state, _seat(p), TODAY) == CHANNELS[p], p


def test_no_nation_wide_channel_opens_to_two_offices() -> None:
    for channel in NATION_WIDE:
        assert sum(channel in CHANNELS[p] for p in SIX) <= 1, channel


def _move(force: str, to: str) -> MoveForce:
    return MoveForce(force=FeatureId(KEYS[force]), to=KEYS[to])


def _ask(verb: V, obj: O, object_id: str, holder: str, **params: Any) -> ActRequest:
    return ActRequest(
        key="act",
        verb=verb,
        object=obj,
        object_id=object_id,
        params=ActParams(**params),
        holder=KEYS[holder],
        round=date(1941, 9, 2),
    )


def _acts() -> dict[str, tuple[ActRequest, ActRequest]]:
    """Each office's one lawful act and one it may not take."""
    fleet = _move("us_pacific_fleet", "norfolk")
    army = _move("hawaiian_department", "pearl_harbor_base")
    return {
        "roosevelt": (
            _ask(V.DISMISS, O.POST, KEYS["navy_department"], "roosevelt"),
            _ask(V.RAISE, O.QUESTION, "house_merchant_ships", "roosevelt"),
        ),
        "wallace": (
            _ask(V.VOTE, O.QUESTION, "senate_merchant_ships", "wallace", choice=True),
            _ask(V.ASK, O.PERSON, KEYS["nomura"], "wallace", words="Come.", cost=1),
        ),
        "hull": (
            _ask(V.ASK, O.PERSON, KEYS["nomura"], "hull", words="Come and see me.", cost=1),
            _ask(V.THREATEN, O.PERSON, KEYS["nomura"], "hull", words="Or else.", cost=1),
        ),
        "stimson": (
            _ask(V.ORDER, O.HOLDING, KEYS["war_department"], "stimson", effect=army),
            _ask(V.ORDER, O.HOLDING, KEYS["war_department"], "stimson", effect=fleet),
        ),
        "knox": (
            _ask(V.ORDER, O.HOLDING, KEYS["navy_department"], "knox", effect=fleet),
            _ask(V.ORDER, O.HOLDING, KEYS["navy_department"], "knox", effect=army),
        ),
        "rayburn": (
            _ask(V.SCHEDULE, O.QUESTION, "house_merchant_ships", "rayburn", day=date(1941, 11, 20)),
            _ask(V.ASK, O.PERSON, KEYS["nomura"], "rayburn", words="Come.", cost=1),
        ),
    }


@pytest.mark.parametrize("four", [EXECUTIVE, SERVICES])
def test_each_claimed_office_takes_its_lawful_act_and_is_refused_another(
    four: tuple[str, ...],
) -> None:
    state = _table(four)
    acts = _acts()
    for p in four:
        lawful, denied = acts[p]
        assert pa.allowed(state, _seat(p), lawful, TODAY), p
        assert not pa.allowed(state, _seat(p), denied, TODAY), p


def test_war_navy_state_and_speaker_each_hold_a_permission_the_others_lack() -> None:
    state = _table(("hull", "stimson", "knox", "rayburn"))
    acts = _acts()
    lawful = {p: acts[p][0] for p in ("hull", "stimson", "knox", "rayburn")}
    for p, act in lawful.items():
        for q in lawful:
            ours = act.model_copy(update={"holder": KEYS[q]})
            took = pa.allowed(state, _seat(q), ours, TODAY)
            assert took is (p == q), (p, q)


# --- stored games -------------------------------------------------------------------


def _stored() -> MemoryStore:
    store = MemoryStore()
    store.append_all(compile_world(SHIPPED, CAMPAIGN, cmp.versions()))
    realism_tick.seat_player(store, CAMPAIGN, KEYS["roosevelt"])
    return store


def test_a_stored_autumn_game_takes_no_amendment_with_the_cabinet_file_present(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (ROOT / "worlds" / "autumn-1941-cabinet.yaml").exists()
    stored, twin = _stored(), _stored()
    with monkeypatch.context() as mp:
        mp.setattr(cmp, "load_world", lambda _path: SHIPPED)
        run_realism_tick(twin, CAMPAIGN)
    run_realism_tick(stored, CAMPAIGN)
    assert state_hash(load_state(stored, CAMPAIGN)) == state_hash(load_state(twin, CAMPAIGN))
    assert [e for e in stored.read(CAMPAIGN) if isinstance(e.payload, ev.CardAmended)] == []
