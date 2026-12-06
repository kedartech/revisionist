"""The season carry (SNC): what a season hands its successor, fixed before the reveal.

With ``season_carry`` on, ending the season logs one ``season_carried`` event ahead
of the reveal's grants. It holds the typed carry: the forces, their places and
strength, as the season left them, never what the reveal would add. With the rule
off, ending a season logs no carry at all. A world that names its continuation lets the
host make one successor season: a campaign of its own, compiled from that world, that
takes the carry under its own ids and none of the source's knowledge.
"""

from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, replay
from revisionist.core.ids import AssetId, CampaignId, EntityId, derived_id
from revisionist.core.realism import kinds
from revisionist.core.world_compile import WorldError, compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import season, season_carry
from revisionist.engine.store import load_state
from tests.test_fourth_remits import CHANCELLOR, remitted
from tests.test_posts import CHANCELLERY, OLAV, game, world
from tests.test_territory_model import CAMPAIGN


def _carry(w: dict[str, Any]) -> None:
    w["rules"] = sorted({*w["rules"], "season_carry"})


def _ended(tmp_path: Path, *tweaks: Any) -> list[ev.Event]:
    g = game(tmp_path, remitted(CHANCELLOR), *tweaks)
    season.end_season(g.store, g.state.campaign_id)
    return list(g.store.read(g.state.campaign_id))


def test_ending_a_season_logs_the_carry_ahead_of_the_reveal(tmp_path: Path) -> None:
    log = _ended(tmp_path, _carry)
    kinds = [e.payload.kind for e in log]
    assert kinds.count("season_carried") == 1
    ended = kinds.index("season_ended")
    carried = kinds.index("season_carried")
    end = log[ended].payload
    assert isinstance(end, ev.SeasonEnded)
    revealed = end.revealed
    assert carried < ended - revealed, "the carry is fixed before any reveal grant"


def test_the_carry_holds_the_forces_as_the_season_left_them(tmp_path: Path) -> None:
    log = _ended(tmp_path, _carry)
    carried = next(e for e in log if e.payload.kind == "season_carried")
    before = replay(log[: log.index(carried)])
    carry = carried.payload.carry  # type: ignore[union-attr]
    forces = {k for k, f in before.features.items() if kinds.is_force(before, f)}
    assert forces and forces != set(before.features), "the toy has an envoy, not a force"
    assert {f.feature_id for f in carry.forces} == forces
    for f in carry.forces:
        assert f.places == before.features[f.feature_id].places
        assert f.tier == before.features[f.feature_id].tier


def test_the_folded_state_keeps_the_carry(tmp_path: Path) -> None:
    log = _ended(tmp_path, _carry)
    state = replay(log)
    carried = next(e for e in log if e.payload.kind == "season_carried")
    assert state.carry == carried.payload.carry  # type: ignore[union-attr]


def test_the_carry_holds_offices_and_pools_and_no_reveal(tmp_path: Path) -> None:
    log = _ended(tmp_path, _carry)
    carried = next(e for e in log if e.payload.kind == "season_carried")
    before = replay(log[: log.index(carried)])
    carry = carried.payload.carry  # type: ignore[union-attr]
    assert carry.source == before.campaign_id and carry.tick == before.tick
    assert carry.day == before.in_world_date
    assert carry.offices == {
        k: a.controller for k, a in before.assets.items() if a.kind == "office"
    }
    assert carry.pools == before.economy.pools
    assert carry.holders == before.holders


def test_a_second_carry_does_not_fold(tmp_path: Path) -> None:
    log = _ended(tmp_path, _carry)
    carried = next(e for e in log if e.payload.kind == "season_carried")
    carried_state = replay(log[: log.index(carried) + 1])
    with pytest.raises(FoldError, match="already carried"):
        apply(carried_state, carried.model_copy(update={"seq": carried.seq + 1}))
    with pytest.raises(FoldError, match="as it ends"):
        apply(replay(log), carried.model_copy(update={"seq": log[-1].seq + 1}))


def test_without_the_rule_no_carry_is_logged(tmp_path: Path) -> None:
    log = _ended(tmp_path)
    assert all(e.payload.kind != "season_carried" for e in log)
    assert replay(log).carry is None


# --- the successor season --------------------------------------------------------------


def _continued(w: dict[str, Any]) -> None:
    w["continuation"] = w["world"]


def _next(w: Any) -> tuple[str, Any]:
    return w.world, w


def _successor(tmp_path: Path, *before: Any) -> tuple[Any, CampaignId]:
    """An ended season whose world names itself as its continuation, and its successor."""
    g = game(tmp_path, remitted(CHANCELLOR), _carry, _continued)
    for step in before:
        step(g)
    season.end_season(g.store, g.state.campaign_id)
    nxt = world(tmp_path, remitted(CHANCELLOR), _carry, _continued)
    return g, season_carry.create(g.store, g.state.campaign_id, nxt.world, nxt)


def test_a_successor_is_its_own_campaign_continuing_the_source(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    assert to == season_carry.successor_id(CAMPAIGN, g.state.continuation or "")
    assert to != CAMPAIGN
    nxt = load_state(g.store, to)
    assert nxt.continued_from == CAMPAIGN
    assert nxt.tick == 0 and nxt.carry is None
    assert load_state(g.store, CAMPAIGN).carry is not None, "the source is left as it ended"


def test_a_successor_takes_the_posts_as_the_season_left_them(tmp_path: Path) -> None:
    g, to = _successor(tmp_path, lambda g: g.move(CHANCELLERY, OLAV))
    post = AssetId(derived_id(to, "asset", "norra_chancellery"))
    olav, ilse = (EntityId(derived_id(to, "entity", k)) for k in ("olav", "ilse"))
    nxt = load_state(g.store, to)
    assert nxt.posts[post].holder == olav
    assert nxt.cards[olav].post == post and nxt.cards[ilse].post is None
    fresh = replay(compile_world(world(tmp_path, remitted(CHANCELLOR)), to, cmp.versions()))
    assert fresh.cards[ilse].post == post, "the world alone seats Ilse"


def test_a_successor_names_only_its_own_ids(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    log = list(g.store.read(to))
    continued = log[-1].payload
    assert isinstance(continued, ev.SeasonContinued)
    assert continued.carry.source == CAMPAIGN
    body = continued.carry.model_dump_json(exclude={"source"})
    old = set(resolve_keys(world(tmp_path, remitted(CHANCELLOR)), CAMPAIGN).values())
    assert not any(i in body for i in old)


def test_a_successor_carries_no_reveal(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    nxt = load_state(g.store, to)
    fresh = replay(compile_world(world(tmp_path, remitted(CHANCELLOR), _carry), to, cmp.versions()))
    scopes = {k: a.scope for k, a in nxt.assets.items()}
    assert scopes == {k: a.scope for k, a in fresh.assets.items()}
    assert {k: f.scope for k, f in nxt.facts.items()} == {
        k: f.scope for k, f in fresh.facts.items()
    }


def test_asking_again_returns_the_same_successor(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    n = len(list(g.store.read(to)))
    again = season_carry.create(
        g.store, CAMPAIGN, *_next(world(tmp_path, remitted(CHANCELLOR), _carry, _continued))
    )
    assert again == to and len(list(g.store.read(to))) == n


def test_no_successor_before_the_season_ends(tmp_path: Path) -> None:
    g = game(tmp_path, remitted(CHANCELLOR), _carry, _continued)
    with pytest.raises(season_carry.CarryError, match="not ended"):
        season_carry.create(
            g.store, CAMPAIGN, *_next(world(tmp_path, remitted(CHANCELLOR), _carry, _continued))
        )


def test_no_successor_for_another_world_or_none(tmp_path: Path) -> None:
    g = game(tmp_path, remitted(CHANCELLOR), _carry)
    season.end_season(g.store, CAMPAIGN)
    with pytest.raises(season_carry.CarryError, match="names no next season"):
        season_carry.create(
            g.store, CAMPAIGN, *_next(world(tmp_path, remitted(CHANCELLOR), _carry))
        )


def test_a_successor_has_no_successor(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    with pytest.raises(season_carry.CarryError, match="already a second season"):
        season_carry.create(
            g.store, to, *_next(world(tmp_path, remitted(CHANCELLOR), _carry, _continued))
        )


def test_a_season_is_continued_once(tmp_path: Path) -> None:
    g, to = _successor(tmp_path)
    log = list(g.store.read(to))
    with pytest.raises(FoldError, match="already continued"):
        apply(replay(log), log[-1].model_copy(update={"seq": log[-1].seq + 1}))


def test_a_continuation_needs_the_rule(tmp_path: Path) -> None:
    with pytest.raises(WorldError, match="continuation needs season_carry"):
        compile_world(world(tmp_path, remitted(CHANCELLOR), _continued), CAMPAIGN, cmp.versions())
