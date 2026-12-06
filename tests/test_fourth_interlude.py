"""The one authored second season (SND): winter 1941-42 after the government table.

``worlds/continuations/autumn-1941-cabinet.yaml`` is the only successor definition. It
is checked against the source world and the successor it makes; a stray field, an
unknown person or law, and a third link are refused. The successor opens a short gap
after the source's last deciding day, with nothing played in the gap, every card's aims
reset to what the file binds, and no continuation of its own. Its opening is written to
each claimed seat, private to it, from what the season carried and nothing revealed.
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from revisionist.core.fold import replay
from revisionist.core.ids import CampaignId, EntityId, SeatId, derived_id
from revisionist.core.state import Carry
from revisionist.core.visibility import private_to
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import interlude, realism_tick, season, session_zero
from revisionist.engine.store import MemoryStore, load_state

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "autumn-1941-cabinet"
SUCCESSOR = "autumn-1941-cabinet-winter"
FILE = ROOT / "worlds" / "continuations" / f"{SOURCE}.yaml"
OLD_WORLD = ROOT / "worlds" / "autumn-1941.yaml"
OLD_WORLD_SHA256 = "df0203affd68ed83cfcb145866418b94de02ae62eb3f4655ceb5a86a57e98176"
"""worlds/autumn-1941.yaml as it stood before SND."""

CAMPAIGN = CampaignId("snd-autumn-1941-cabinet")
PLAYED = ("roosevelt", "stimson", "churchill")


@pytest.fixture(scope="module")
def source() -> WorldFile:
    return cmp.load_world(cmp.world_path(SOURCE))


@pytest.fixture(scope="module")
def cont() -> interlude.Continuation:
    return interlude.load(FILE)


@pytest.fixture(scope="module")
def successor(cont: interlude.Continuation, source: WorldFile) -> WorldFile:
    return interlude.successor_world(cont, source)


def _raw() -> dict[str, Any]:
    raw = yaml.safe_load(FILE.read_text(encoding="utf-8"))
    assert isinstance(raw, dict)
    return raw


def _from(raw: dict[str, Any]) -> interlude.Continuation:
    return interlude.Continuation.model_validate(raw)


def _carry(*laws: str) -> Carry:
    return Carry(source=CAMPAIGN, tick=0, laws=laws)


def _seat(campaign: CampaignId, world: WorldFile, person: str) -> SeatId:
    return SeatId(derived_id(campaign, "seat", resolve_keys(world, campaign)[person]))


def _claim(store: MemoryStore, campaign: CampaignId, world: WorldFile, *persons: str) -> None:
    ids = resolve_keys(world, campaign)
    for person in persons:
        name = load_state(store, campaign).entities[EntityId(ids[person])].name
        session_zero.claim(store, campaign, _seat(campaign, world, person), name)


def _ended(source: WorldFile) -> MemoryStore:
    """The government table played by three seats and ended."""
    store = MemoryStore()
    store.append_all(compile_world(source, CAMPAIGN, cmp.versions()))
    _claim(store, CAMPAIGN, source, *PLAYED)
    realism_tick.open_play(store, CAMPAIGN)
    season.end_season(store, CAMPAIGN)
    return store


# --- the item's keeps --------------------------------------------------------------------


def test_the_autumn_1941_world_is_byte_identical() -> None:
    assert hashlib.sha256(OLD_WORLD.read_bytes()).hexdigest() == OLD_WORLD_SHA256


def test_the_successor_is_defined_only_in_the_continuation_file() -> None:
    worlds = {p.stem for p in (ROOT / "worlds").glob("*.yaml")}
    assert SUCCESSOR not in worlds
    assert interlude.successors() == {SOURCE: SUCCESSOR}


def test_the_government_table_names_its_one_successor(source: WorldFile) -> None:
    assert source.continuation == SUCCESSOR
    assert {"season_carry", "wake_narrative"} <= set(source.rules)


# --- rule 1: one successor definition ----------------------------------------------------


def test_the_dates_aims_and_prose_are_marked_proposed(cont: interlude.Continuation) -> None:
    """None of it is approved yet: the file says so until it is."""
    assert cont.proposed is True
    assert "[proposed]" in FILE.read_text(encoding="utf-8")


def test_the_file_is_sound_against_source_and_successor(
    cont: interlude.Continuation, source: WorldFile
) -> None:
    assert interlude.problems(cont, source) == []


def test_the_successor_opens_after_a_short_gap(
    cont: interlude.Continuation, source: WorldFile, successor: WorldFile
) -> None:
    end = interlude.last_day(source)
    assert end is not None and successor.start_date is not None
    assert (successor.start_date - end).days == cont.gap_days
    assert 1 <= cont.gap_days <= interlude.MAX_GAP_DAYS


def test_nothing_is_played_in_the_gap(successor: WorldFile) -> None:
    """Mutant: keep the source's dated entries, and the gap fires history and battles."""
    start = successor.start_date
    assert start is not None
    assert successor.crisis is None
    assert all(h.on_date >= start for h in successor.schedule)
    assert all(q.due >= start for q in successor.questions)
    assert all(c.opens >= start for c in successor.conferences)
    assert all(lg.since > start for f in successor.features for lg in f.legs)


def test_every_aim_is_reset_to_what_the_file_binds(
    cont: interlude.Continuation, source: WorldFile, successor: WorldFile
) -> None:
    """Mutant: omit the aim reset, and an autumn aim rule, deadline or answer survives."""
    start = successor.start_date
    assert start is not None
    before = {c.person: c for c in source.cards}
    for card in successor.cards:
        binding = cont.new_aim_bindings.get(card.person)
        assert card.aims == (binding.aims if binding else ())
        assert card.aim_rules == (binding.aim_rules if binding else ())
        assert not set(card.aim_rules) & set(before[card.person].aim_rules)
        assert all(r.deadline is None or r.deadline > start for r in card.aim_rules)
        kept = set(binding.keep_answers) if binding else set()
        assert {a.key for a in card.answers} <= kept


def test_a_card_with_no_binding_has_no_aim(cont: interlude.Continuation, source: WorldFile) -> None:
    raw = _raw()
    del raw["new_aim_bindings"]["rayburn"]
    world = interlude.successor_world(_from(raw), source)
    rayburn = next(c for c in world.cards if c.person == "rayburn")
    assert rayburn.aims == () and rayburn.aim_rules == () and rayburn.answers == ()


# --- rule 3: references and one link -----------------------------------------------------


def test_an_undeclared_field_is_refused(tmp_path: Path) -> None:
    raw = _raw()
    raw["gap_events"] = [{"on": "1941-12-10", "text": "A battle no one played."}]
    bad = tmp_path / f"{SOURCE}.yaml"
    bad.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(interlude.InterludeError, match="gap_events"):
        interlude.load(bad)


def test_an_undeclared_field_in_a_branch_is_refused() -> None:
    raw = _raw()
    raw["opening_by_scope"]["public"][0]["reveals"] = "japan_policy"
    with pytest.raises(ValidationError, match="reveals"):
        _from(raw)


@pytest.mark.parametrize("section", ["opening_by_scope", "new_aim_bindings"])
def test_an_unknown_person_is_refused(section: str, source: WorldFile) -> None:
    raw = _raw()
    raw[section]["lindbergh"] = copy.deepcopy(raw[section]["hull"])
    found = interlude.problems(_from(raw), source)
    assert any("lindbergh" in p and section in p for p in found)


def test_an_unplayable_person_is_refused(source: WorldFile) -> None:
    unplayable = next(c.person for c in source.cards if not c.playable)
    raw = _raw()
    raw["opening_by_scope"][unplayable] = [{"text": "Not a seat."}]
    assert any(unplayable in p for p in interlude.problems(_from(raw), source))


def test_an_unknown_law_is_refused(source: WorldFile) -> None:
    raw = _raw()
    raw["opening_by_scope"]["public"][0]["passed"] = "repeal_of_the_draft"
    assert any("repeal_of_the_draft" in p for p in interlude.problems(_from(raw), source))


def test_an_answer_kept_for_an_aim_not_bound_is_refused(source: WorldFile) -> None:
    raw = _raw()
    raw["new_aim_bindings"]["roosevelt"]["aims"] = raw["new_aim_bindings"]["roosevelt"]["aims"][:1]
    raw["new_aim_bindings"]["roosevelt"]["aim_rules"] = raw["new_aim_bindings"]["roosevelt"][
        "aim_rules"
    ][:1]
    found = interlude.problems(_from(raw), source)
    assert any("escorts_shoot_on_sight" in p for p in found)


def test_a_deadline_inside_the_gap_is_refused(source: WorldFile) -> None:
    raw = _raw()
    raw["new_aim_bindings"]["hull"]["aim_rules"][0]["deadline"] = "1941-12-10"
    assert any("deadline" in p for p in interlude.problems(_from(raw), source))


def test_the_file_must_reset_aims(source: WorldFile) -> None:
    raw = _raw()
    raw["allowed_changes"] = ["start_date", "past_dated", "crisis"]
    assert any("allowed_changes" in p for p in interlude.problems(_from(raw), source))


def test_a_gap_longer_than_short_is_refused() -> None:
    raw = _raw()
    raw["gap_days"] = interlude.MAX_GAP_DAYS + 1
    with pytest.raises(ValidationError, match="gap_days"):
        _from(raw)


def test_the_successor_names_no_continuation(successor: WorldFile) -> None:
    """Mutant: carry the source's ``continuation`` over, and the chain runs longer."""
    assert successor.continuation is None


def test_a_third_link_is_refused(cont: interlude.Continuation, source: WorldFile) -> None:
    """A file continuing the successor, or a successor that is itself continued."""
    chain = {SOURCE: SUCCESSOR, SUCCESSOR: "spring-1942-cabinet"}
    assert any("third season" in p for p in interlude.problems(cont, source, chain))
    winter = source.model_copy(update={"world": SUCCESSOR, "continuation": "spring-1942-cabinet"})
    third = cont.model_copy(update={"source": SUCCESSOR, "successor_key": "spring-1942-cabinet"})
    found = interlude.problems(third, winter, {SOURCE: SUCCESSOR})
    assert any("itself a second season" in p for p in found)


def test_a_continuation_of_another_source_is_refused(
    cont: interlude.Continuation, source: WorldFile
) -> None:
    other = source.model_copy(update={"world": "autumn-1941", "continuation": None})
    found = interlude.problems(cont, other, {})
    assert any("continues" in p for p in found)
    assert any("names None" in p for p in found)


# --- rule 2: the scoped opening, from carried facts ------------------------------------


def test_every_scope_has_an_opening_that_always_holds(cont: interlude.Continuation) -> None:
    assert interlude.PUBLIC_SCOPE in cont.opening_by_scope
    for branches in cont.opening_by_scope.values():
        assert branches[-1].law() is None


@pytest.mark.parametrize(
    ("laws", "says", "not_says"),
    [
        ((), "the revision never became law", "The revised Neutrality Act stands"),
        (("neutrality_revision",), "The revised Neutrality Act stands", "never became law"),
    ],
)
def test_the_public_opening_matches_the_carried_law(
    cont: interlude.Continuation, laws: tuple[str, ...], says: str, not_says: str
) -> None:
    public = interlude.opening(cont, _carry(*laws))[interlude.PUBLIC_SCOPE]
    assert says in public and not_says not in public


@pytest.mark.parametrize("passed", [False, True])
def test_every_branch_prose_matches_its_condition(
    cont: interlude.Continuation, passed: bool
) -> None:
    """Each conditional branch is chosen exactly when its law stands as it says."""
    for scope, branches in cont.opening_by_scope.items():
        for b in branches:
            law = b.law()
            if law is None:
                continue
            chosen = interlude.opening(cont, _carry(law) if passed else _carry())[scope]
            if (b.passed is not None) == passed:
                assert chosen == b.text.strip(), f"{scope} {law}"
            else:
                assert chosen != b.text.strip(), f"{scope} {law}"


def test_a_branch_tests_one_law() -> None:
    with pytest.raises(ValidationError, match="one law"):
        interlude.Branch(passed="a", not_passed="b", text="Both.")


def test_a_scope_whose_last_branch_may_fail_is_refused(source: WorldFile) -> None:
    raw = _raw()
    raw["opening_by_scope"]["hull"] = [{"passed": "neutrality_revision", "text": "Only then."}]
    assert any("hold always" in p for p in interlude.problems(_from(raw), source))


# --- the successor, end to end -----------------------------------------------------------


@pytest.fixture(scope="module")
def played(source: WorldFile, successor: WorldFile) -> tuple[MemoryStore, CampaignId, int]:
    store = _ended(source)
    to = interlude.create(store, CAMPAIGN)
    _claim(store, to, successor, "roosevelt", "hull")
    written = interlude.write_openings(store, to)
    return store, to, written


def test_the_successor_is_made_from_the_file(
    played: tuple[MemoryStore, CampaignId, int], successor: WorldFile
) -> None:
    store, to, _ = played
    state = load_state(store, to)
    assert state.continued_from == CAMPAIGN
    assert state.in_world_date == successor.start_date
    assert state.continuation is None


def test_each_seat_gets_its_own_opening_privately(
    played: tuple[MemoryStore, CampaignId, int],
    cont: interlude.Continuation,
    successor: WorldFile,
) -> None:
    store, to, written = played
    assert written == 2
    notes = [e for e in store.read(to) if e.payload.kind == "narration_written"]
    by_seat = {e.payload.seat_id: e for e in notes}  # type: ignore[union-attr]
    roosevelt, hull = (_seat(to, successor, p) for p in ("roosevelt", "hull"))
    assert set(by_seat) == {roosevelt, hull}
    for seat, e in by_seat.items():
        assert seat is not None
        assert e.scope == private_to(SeatId(seat))
    own = interlude.opening(cont, load_state(store, CAMPAIGN).carry or _carry())
    assert own["roosevelt"] in by_seat[roosevelt].payload.text  # type: ignore[union-attr]
    assert own["roosevelt"] not in by_seat[hull].payload.text  # type: ignore[union-attr]
    assert own["hull"] in by_seat[hull].payload.text  # type: ignore[union-attr]


def test_the_opening_says_what_was_actually_carried(
    played: tuple[MemoryStore, CampaignId, int],
) -> None:
    store, to, _ = played
    carry = load_state(store, CAMPAIGN).carry
    assert carry is not None
    text = next(iter(interlude.openings(store, to).values()))
    if "neutrality_revision" in carry.laws:
        assert "The revised Neutrality Act stands" in text
    else:
        assert "never became law" in text


def test_the_successor_holds_no_hidden_reveal(
    played: tuple[MemoryStore, CampaignId, int], successor: WorldFile
) -> None:
    """Mutant: add a hidden reveal, and the successor logs a grant the fresh world lacks."""
    store, to, _ = played
    log = list(store.read(to))
    fresh = compile_world(successor, to, cmp.versions())
    added = {e.payload.kind for e in log[len(fresh) :]}
    assert added <= {"season_continued", "character_claimed", "play_style_set", "narration_written"}
    nxt, clean = load_state(store, to), replay(fresh)
    assert {k: f.scope for k, f in nxt.facts.items()} == {
        k: f.scope for k, f in clean.facts.items()
    }
    assert {k: a.scope for k, a in nxt.assets.items()} == {
        k: a.scope for k, a in clean.assets.items()
    }


def test_asking_again_writes_nothing(
    played: tuple[MemoryStore, CampaignId, int],
) -> None:
    store, to, _ = played
    n = len(list(store.read(to)))
    assert interlude.create(store, CAMPAIGN) == to
    assert interlude.write_openings(store, to) == 0
    assert len(list(store.read(to))) == n


def test_the_successor_has_no_successor(
    played: tuple[MemoryStore, CampaignId, int],
) -> None:
    store, to, _ = played
    with pytest.raises(interlude.InterludeError):
        interlude.create(store, to)
