"""Switch names for the government table (RSW).

Sixteen names join the rules a world may switch on, each read by a later item of the run.
Every one is off unless a world names it, and a world that names one without what it rests
on is refused when it compiles, never midway through a game. Declaring them changes no stored
game: the autumn-1941 game a stored log holds replays and wakes once as before, with no card
amended.
"""

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from revisionist.core import events as ev
from revisionist.core.fold import state_hash
from revisionist.core.ids import CampaignId, EntityId
from revisionist.core.project import project
from revisionist.core.state import MODEL_READ_RULES, Rule, State
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import WorldError, compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import realism_tick
from revisionist.engine.store import SqliteStore, load_state

ROOT = Path(__file__).resolve().parents[1]
CAMPAIGN = CampaignId("01ARZ3NDEKTSV4RRFFQ69G5FAV")
WORLD = cmp.load_world(cmp.world_path("autumn-1941"))
STORED = ev.Versions(engine="stored", schema_version="86")
"""The versions a game stored before the switches were declared carries."""

FOURTH_RUN = (
    "office_remits",
    "political_actions",
    "political_rounds",
    "political_programs",
    "arrangements",
    "delegations",
    "group_actions",
    "publication",
    "service_budgets",
    "service_raising",
    "force_loans",
    "political_opposition",
    "cabinet_command",
    "cabinet_crisis",
    "wake_narrative",
    "season_carry",
)

NEEDS: dict[str, frozenset[str]] = {
    "office_remits": frozenset({"posts"}),
    "political_actions": frozenset(),
    "political_rounds": frozenset({"political_actions"}),
    "political_programs": frozenset({"political_actions"}),
    "arrangements": frozenset({"political_rounds"}),
    "delegations": frozenset({"arrangements"}),
    "group_actions": frozenset({"political_rounds", "groups"}),
    "publication": frozenset({"arrangements"}),
    "service_budgets": frozenset({"political_rounds", "economy"}),
    "service_raising": frozenset({"service_budgets", "raising", "command", "posts"}),
    "force_loans": frozenset({"service_raising", "arrangements"}),
    "political_opposition": frozenset({"political_programs", "political_rounds", "group_actions"}),
    "cabinet_command": frozenset({"political_programs", "political_rounds", "service_raising"}),
    "cabinet_crisis": frozenset({"political_programs", "political_rounds", "arrangements"}),
    "wake_narrative": frozenset({"office_remits"}),
    "season_carry": frozenset({"office_remits"}),
}
"""What each name rests on, one step down. ``political_actions`` rests on ``office_remits``
once the remit item routes its check (VSC); until then the grammar checks today's authority
alone and its tests run with the remits off."""

ANSWERED = frozenset({"political_opposition", "cabinet_command"})
"""The names that also rest on the answers written on the world's cards."""

OLD_WORLDS = ("autumn-1941", "salt-strait-realism", "civil-war-1862")
"""The shipped worlds that were on main before the government table: none names a switch."""

# Recorded on 7cf048b2, before the switches were declared (the run's base after the Pacific
# label); a change to worlds/autumn-1941.yaml moves them and is re-recorded with it.
STORED_LOG = "5386639587488a7dfb6c701b2ff75bcb"
"""The compiled autumn-1941 log, as bytes a store holds: one JSON event per line."""
SEATED = "976c068f31bffcff920884ea4bfc5005"
"""``state_hash`` once Roosevelt is seated and play opens."""
SEATED_VIEW = "6233c9900f480960e98428435ebed6ec"
"""Roosevelt's seat's view then."""
WOKEN = "2a4eeb6e815c745e392e63512eb7f1dd"
"""``state_hash`` after one wake."""
WOKEN_VIEW = "eedb8ef97eb89b7a9c54a4911276db6c"
"""Roosevelt's seat's view after one wake."""


def _digest(text: str) -> str:
    return hashlib.blake2b(text.encode(), digest_size=16).hexdigest()


def _view(state: State) -> str:
    roosevelt = resolve_keys(WORLD, CAMPAIGN)["roosevelt"]
    (seat,) = (k for k, s in state.seats.items() if s.embodies == roosevelt)
    return _digest(json.dumps(project(state, seat).model_dump(mode="json"), sort_keys=True))


def _with(*names: str, world: WorldFile = WORLD) -> WorldFile:
    rules = (*world.rules, *(Rule(n) for n in names if Rule(n) not in world.rules))
    return world.model_copy(update={"rules": rules})


def _closure(name: str) -> tuple[str, ...]:
    out: list[str] = []

    def walk(n: str) -> None:
        for m in sorted(NEEDS.get(n, ())):
            walk(m)
        if n not in out:
            out.append(n)

    walk(name)
    return tuple(out)


def _problems(world: WorldFile) -> list[str]:
    try:
        compile_world(world, CAMPAIGN, STORED)
    except WorldError as exc:
        return list(exc.problems)
    return []


def _stored(tmp_path: Path, world: WorldFile = WORLD) -> SqliteStore:
    """A game stored in a file, written as a log from before the switches, then read back."""
    path = tmp_path / "stored.db"
    writer = SqliteStore(path)
    writer.append_all(compile_world(world, CAMPAIGN, STORED))
    writer.close()
    store = SqliteStore(path)
    keys = {k: EntityId(v) for k, v in resolve_keys(world, CAMPAIGN).items()}
    realism_tick.seat_player(store, CAMPAIGN, keys["roosevelt"])
    return store


# --- rule 1: sixteen names, each off by default --------------------------------------------


def test_the_sixteen_names_follow_the_rules_before_them() -> None:
    values = [r.value for r in Rule]
    assert values[-len(FOURTH_RUN) :] == list(FOURTH_RUN)
    assert values[-len(FOURTH_RUN) - 1] == "raising"


def test_none_of_the_sixteen_leans_on_a_live_models_reading() -> None:
    assert not {r.value for r in MODEL_READ_RULES} & set(FOURTH_RUN)


def test_every_name_is_off_by_default() -> None:
    assert State(campaign_id=CAMPAIGN).rules == frozenset()
    assert WorldFile.model_fields["rules"].default == ()
    assert ev.CampaignCreated.model_fields["rules"].default == frozenset()


@pytest.mark.parametrize("stem", OLD_WORLDS)
def test_a_world_from_before_names_none_of_them(stem: str) -> None:
    raw = yaml.safe_load((ROOT / "worlds" / f"{stem}.yaml").read_text())
    assert not set(raw.get("rules") or ()) & set(FOURTH_RUN)


def test_a_compiled_world_that_names_none_has_none_on(tmp_path: Path) -> None:
    rules = load_state(_stored(tmp_path), CAMPAIGN).rules
    assert not {r.value for r in rules} & set(FOURTH_RUN)


# --- rule 3: an inconsistent combination is refused when the world compiles ----------------


def test_the_matrix_names_every_switch() -> None:
    assert set(NEEDS) == set(FOURTH_RUN)


@pytest.mark.parametrize("name", FOURTH_RUN)
def test_each_switch_with_what_it_rests_on_compiles(name: str) -> None:
    assert _problems(_with(*_closure(name))) == []


@pytest.mark.parametrize(
    ("name", "missing"),
    sorted((n, m) for n, needs in NEEDS.items() for m in needs if m in FOURTH_RUN),
)
def test_a_switch_without_a_switch_it_rests_on_is_refused(name: str, missing: str) -> None:
    rest = [n for n in _closure(name) if n != missing]
    assert f"rules: {name} needs {missing}" in _problems(_with(*rest))


@pytest.mark.parametrize(
    ("name", "missing"),
    sorted((n, m) for n, needs in NEEDS.items() for m in needs if m not in FOURTH_RUN),
)
def test_a_switch_without_a_rule_from_before_it_rests_on_is_refused(
    name: str, missing: str
) -> None:
    base = WORLD.model_copy(update={"rules": tuple(r for r in WORLD.rules if r.value != missing)})
    rest = [n for n in _closure(name) if n != missing]
    assert f"rules: {name} needs {missing}" in _problems(_with(*rest, world=base))


@pytest.mark.parametrize("name", sorted(ANSWERED))
def test_a_switch_that_rests_on_answers_is_refused_without_them(name: str) -> None:
    cards = tuple(c.model_copy(update={"answers": ()}) for c in WORLD.cards)
    bare = WORLD.model_copy(update={"cards": cards})
    assert f"rules: {name} needs a card with answers" in _problems(
        _with(*_closure(name), world=bare)
    )


def test_a_switch_that_rests_on_no_answers_compiles_without_them() -> None:
    cards = tuple(c.model_copy(update={"answers": ()}) for c in WORLD.cards)
    bare = WORLD.model_copy(update={"cards": cards})
    assert _problems(_with(*_closure("cabinet_crisis"), world=bare)) == []


def test_the_red_fixture_lists_every_missing_switch_at_once() -> None:
    problems = _problems(_with("force_loans", "wake_narrative"))
    assert "rules: force_loans needs service_raising" in problems
    assert "rules: force_loans needs arrangements" in problems
    assert "rules: wake_narrative needs office_remits" in problems


# --- rules 2 and 4: an old world and a stored game are as before -------------------------


def test_the_old_world_compiles_to_the_same_bytes() -> None:
    log = "\n".join(e.model_dump_json() for e in compile_world(WORLD, CAMPAIGN, STORED))
    assert _digest(log) == STORED_LOG


def test_a_stored_game_replays_and_wakes_once_as_before(tmp_path: Path) -> None:
    store = _stored(tmp_path)
    seated = load_state(store, CAMPAIGN)
    assert (state_hash(seated), _view(seated)) == (SEATED, SEATED_VIEW)
    before = len(list(store.read(CAMPAIGN)))
    realism_tick.run_realism_tick(store, CAMPAIGN)
    woken = list(store.read(CAMPAIGN))[before:]
    assert [e for e in woken if isinstance(e.payload, ev.CardAmended)] == []
    after = load_state(store, CAMPAIGN)
    assert after.tick == 1
    assert (state_hash(after), _view(after)) == (WOKEN, WOKEN_VIEW)


def test_with_every_name_on_a_game_plays_as_with_them_off(tmp_path: Path) -> None:
    """Naming all sixteen changes only the rules list, the daily political round closing
    on each day walked, and the wake's narrative written: the two readers that act with
    nobody acting."""

    def played(name: str, world: WorldFile) -> dict[str, object]:
        (tmp_path / name).mkdir()
        store = _stored(tmp_path / name, world)
        realism_tick.run_realism_tick(store, CAMPAIGN)
        own = ("political_round_closed", "wake_narrative_written")
        extra = sum(e.kind in own for e in store.read(CAMPAIGN))
        dumped = load_state(store, CAMPAIGN).model_dump(mode="json")
        dumped.pop("rules")
        dumped.pop("political_round", None)
        dumped.pop("narratives", None)
        dumped["last_seq"] = int(str(dumped["last_seq"])) - extra
        return dumped

    assert played("on", _with(*FOURTH_RUN)) == played("off", WORLD)
