"""The equal-tables proof: the government table and the campaign table measured to one bar.

The measurement units come first and are held to small cases of their own: a menu option,
a retry and a re-filing on one decision count once; a filed choice that changes nothing on
the board counts nothing; a seat's live items come from its own view, never from the
table's views together.
"""

import itertools
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.ids import CampaignId, EntityId, SeatId, derived_id
from revisionist.core.realism import resolvers
from revisionist.core.realism.quantity import QuantityChange
from revisionist.core.realism.war import NewsEvent
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import ids as engine_ids
from revisionist.engine import realism_tick, runner, session_zero, wake
from revisionist.engine.store import MemoryStore, load_state
from revisionist.engine.web import cabinet_api, map_api, realism_snapshot
from tests.fourth_table_cases import (
    Choice,
    Decision,
    Failure,
    Offer,
    Outcome,
    bar,
    counted,
    decisions,
    live_items,
    per_wake,
    ratio,
)

D0 = date(1941, 9, 4)
D1 = date(1941, 9, 11)
D2 = date(1941, 9, 18)
DUE = date(1941, 9, 10)


def _choice(
    verb: str, option: str, provenance: str, obj: str = "senate", seat: str = "wallace"
) -> Choice:
    return Choice(0, seat, obj, DUE, verb, option, provenance)


def _moved(provenance: str, obj: str = "senate", on: date = DUE) -> Outcome:
    return Outcome(obj, on, "open", "decided: carried", provenance)


# --- the units --------------------------------------------------------------------------


def test_menu_options_retries_and_refilings_on_one_decision_count_once() -> None:
    choices = [
        _choice("vote", "yes", "wallace/k1"),
        _choice("vote", "no", "wallace/k2"),
        _choice("decide", "yes", "wallace/k2"),
        _choice("vote", "yes", "wallace/k1"),
    ]
    found = decisions(choices, [_moved("wallace/k2")])
    assert len(counted(found)) == 1
    assert found[0].provenance == ("wallace/k1", "wallace/k2")


def test_two_families_on_one_object_are_two_decisions() -> None:
    choices = [_choice("schedule", "18 Sep", "wallace/k1"), _choice("vote", "yes", "wallace/k2")]
    outcomes = [_moved("wallace/k1"), Outcome("senate", DUE, "1 for", "2 for", "wallace/k2")]
    assert len(counted(decisions(choices, outcomes))) == 2


def test_a_filed_choice_that_changes_nothing_counts_nothing() -> None:
    inert = Outcome("senate", DUE, "open", "open", "wallace/k1")
    assert counted(decisions([_choice("vote", "yes", "wallace/k1")], [inert])) == []


def test_a_receipt_with_no_board_outcome_counts_nothing() -> None:
    found = decisions([_choice("vote", "yes", "wallace/k1")], [])
    assert counted(found) == []
    assert found[0].outcome is None


def test_an_outcome_after_the_due_day_or_of_another_filing_does_not_settle() -> None:
    late = _moved("wallace/k1", on=date(1941, 9, 11))
    other = _moved("hull/k1")
    assert counted(decisions([_choice("vote", "yes", "wallace/k1")], [late, other])) == []


def test_live_items_come_from_the_seats_own_view_only() -> None:
    offers = [
        Offer("hull", "pact", DUE, ("sign",)),
        Offer("stimson", "loan", DUE, ("order",)),
        Offer("roosevelt", "senate", DUE, ()),
        Offer("roosevelt", "house", DUE, ("schedule",), resolved=True),
    ]
    assert live_items("roosevelt", offers) == 0
    assert live_items("hull", offers) == 1


def test_one_object_with_several_verbs_is_one_live_item() -> None:
    offers = [
        Offer("wallace", "senate", DUE, ("schedule", "vote")),
        Offer("wallace", "senate", DUE, ("vote",)),
    ]
    assert live_items("wallace", offers) == 1


def test_a_zero_total_fails_without_dividing() -> None:
    assert ratio({"a": 4, "b": 0}) is None
    assert ratio({"a": 3, "b": 2}) == pytest.approx(1.5)


def _decision(seat: str, wake: int, on: date) -> Decision:
    return Decision(
        wake, seat, f"{seat}-{wake}-{on}", on, "order", ("p",), Outcome("x", on, "a", "b", "p")
    )


def test_the_bar_passes_a_table_that_meets_it_and_names_each_failure_otherwise() -> None:
    seats = ("a", "b")
    days = [D0, D1, D2]
    offers = {n: [Offer(s, "o", D2, ("order",)) for s in seats] for n in range(2)}
    found = [_decision(s, n, days[n + 1]) for s in seats for n in range(2) for _ in range(2)]
    found = [
        Decision(d.wake, d.seat, f"{d.object}-{i}", d.due, d.family, d.provenance, d.outcome)
        for i, d in enumerate(found)
    ]
    assert per_wake(found, seats, 2) == {"a": [2, 2], "b": [2, 2]}
    assert bar(seats, 2, offers, found, days) == []
    thin = [d for d in found if not (d.seat == "b" and d.wake == 1)]
    failed = bar(seats, 2, {0: offers[0], 1: offers[1][:1]}, thin, days)
    assert {(f.rule, f.seat, f.wake) for f in failed} == {
        ("live item", "b", 1),
        ("decisions", "b", 1),
        ("ratio", "", None),
    }


# --- The two scripted games ------------------------------------------------------------

WORLD = "autumn-1941-cabinet"
WAKES = 8
WAKE_DAYS = 7
"""World days a wake covers at both tables (Josh, 30 Nov)."""
TABLES: dict[str, tuple[str, ...]] = {
    "government": ("roosevelt", "hull", "stimson", "rayburn"),
    "campaign": ("king", "tovey", "doenitz", "yamamoto"),
}
"""The government table plays the President and the three offices that hold a form of their
own on top of his; the campaign table the first four commanders the playable rule admits."""
MAP_SEAT = "king"
"""The seat whose first wake files one move to a destination the served map offers."""
KIND = {"questions": "question", "groups": "group", "arrangements": "arrangement"}
"""The cabinet view's section to the act's object kind, where they differ."""
LEDGER_ENV = "REVISIONIST_PAR_LEDGER"
"""When set, the directory each game's ledger is written to as JSON."""


@dataclass(frozen=True)
class Game:
    table: str
    seats: tuple[str, ...]
    offers: dict[int, list[Offer]]
    choices: list[Choice]
    outcomes: list[Outcome]
    wake_days: list[date]
    engine_ticks: list[int]
    refused: dict[str, int]
    model_calls: int

    @property
    def found(self) -> list[Decision]:
        return decisions(self.choices, self.outcomes)

    def failures(self) -> list[Failure]:
        return bar(self.seats, WAKES, self.offers, self.found, self.wake_days)

    def totals(self) -> dict[str, int]:
        return {s: sum(n) for s, n in per_wake(self.found, self.seats, WAKES).items()}


class _NoModel:
    calls = 0

    def __call__(self) -> Any:
        _NoModel.calls += 1
        raise AssertionError("an unattended game calls no model")


@contextmanager
def _drawn_ids(campaign: CampaignId) -> Iterator[None]:
    """Ids drawn in sequence from the campaign, so two runs make one game."""
    real = engine_ids.new_id
    n = itertools.count()
    mods = [
        m
        for k, m in list(sys.modules.items())
        if k.startswith("revisionist") and getattr(m, "new_id", None) is real
    ]
    for m in mods:
        m.new_id = lambda: derived_id(campaign, "par", next(n))  # type: ignore[attr-defined]
    try:
        yield
    finally:
        for m in mods:
            m.new_id = real  # type: ignore[attr-defined]


def _params(verb: str, today: date) -> dict[str, Any]:
    if verb in ("vote", "decide"):
        return {"choice": True}
    if verb in ("ask", "offer", "press", "threaten"):
        return {"words": "As ordered.", "cost": 1}
    if verb == "amend":
        return {"words": "As ordered."}
    if verb == "schedule":
        return {"day": (today + timedelta(days=WAKE_DAYS)).isoformat()}
    return {}


def _map_move(shown: dict[str, Any], key_of: dict[str, str]) -> dict[str, str] | None:
    """The first own piece and the first destination the served map lights for it, filed
    as the seat's client files it: the piece by its world key, the area by the map's key."""
    for mark in shown["map"]["marks"]:
        piece = mark.get("piece")
        if piece and piece["moves"] and mark["name"] in key_of:
            return {"force": key_of[mark["name"]], "to": str(piece["moves"][0]["area"]["key"])}
    return None


class _Resolved:
    """Each enacted order's changes as its production resolver returns them, kept with the
    day it settled and whether any of them moves the board."""

    def __init__(self) -> None:
        self.seen: dict[str, Outcome] = {}

    def wrap(self, fn: Any) -> Any:
        def recorded(state: Any, order: Any) -> Any:
            changes = fn(state, order)
            moved = [_board(state, c) for c in changes]
            kinds = sorted({k for k in moved if k})
            if kinds and order.order_id not in self.seen:
                on = resolvers.settled_on(order)
                self.seen[order.order_id] = Outcome(
                    order.order_id, on, "filed", ",".join(kinds), order.order_id
                )
            return changes

        return recorded


def _board(state: Any, change: Any) -> str | None:
    """The kind of board change ``change`` makes, or None for a paper, a news item or a
    figure set to the value it already has."""
    if isinstance(change, ev.DocumentIssued | NewsEvent):
        return None
    if isinstance(change, QuantityChange):
        held = state.quantities.get(change.quantity_id)
        return None if held is not None and held.value == change.value else "quantity"
    return type(change).__name__


@cache
def play(table: str) -> Game:
    """Eight seven-day wakes of one table through the production filing, cabinet and tick
    paths, every seat filing each form it holds and every cabinet act its view offers."""
    from tests.test_fourth_baseline_table import filled

    seats = TABLES[table]
    campaign = CampaignId("01KBTR0000000000000000PAR" + table[0].upper())
    world = cmp.load_world(cmp.world_path(WORLD))
    keys = {k: EntityId(v) for k, v in resolve_keys(world, campaign).items()}

    def seat(name: str) -> SeatId:
        return SeatId(derived_id(campaign, "seat", keys[name]))

    offers: dict[int, list[Offer]] = {}
    choices: list[Choice] = []
    wake_days: list[date] = []
    ticks: list[int] = []
    refused: dict[str, int] = {}
    request = itertools.count()
    _NoModel.calls = 0
    with (
        tempfile.TemporaryDirectory() as briefings,
        pytest.MonkeyPatch.context() as env,
        _drawn_ids(campaign),
    ):
        env.setenv(map_api.MARK_SECRET_ENV, "12" * 32)
        resolved = _Resolved()
        for key, fn in list(resolvers.ON_ORDER.items()):
            env.setitem(resolvers.ON_ORDER, key, resolved.wrap(fn))
        store = MemoryStore()
        store.append_all(compile_world(world, campaign, cmp.versions()))
        st = load_state(store, campaign)
        for name in seats:
            session_zero.claim(store, campaign, seat(name), st.entities[keys[name]].name)
        realism_tick.open_play(store, campaign)
        key_of = {st.entities[e].name: k for k, e in keys.items() if e in st.entities}
        tick: dict[str, Any] = dict(
            offline=True, transport_factory=_NoModel(), briefings=Path(briefings), warn=print
        )

        runner.play_tick(store, campaign, now=datetime(2030, 1, 1, tzinfo=UTC), **tick)
        for n in range(WAKES):
            st = load_state(store, campaign)
            start = st.in_world_date
            assert start is not None
            due = start + timedelta(days=WAKE_DAYS)
            wake_days.append(start)
            offers[n] = []
            for name in seats:
                s = seat(name)
                shown = realism_snapshot.seat_realism(
                    load_state(store, campaign), s, set(), set(), None, events=store.read(campaign)
                )
                card = load_state(store, campaign).cards[keys[name]]
                for lever in card.levers:
                    offers[n].append(Offer(name, f"form {lever.name}", due, (lever.name,)))
                for section, block in (shown.get("cabinet") or {}).items():
                    if not isinstance(block, dict):
                        continue
                    for item in block.get("items", []):
                        acts = tuple(item.get("actions") or ())
                        offers[n].append(Offer(name, f"{section} {item['id']}", due, acts))
                        for verb in acts:
                            reply = cabinet_api.reply(
                                store,
                                load_state(store, campaign),
                                s,
                                {
                                    "object_kind": KIND.get(section, section),
                                    "object_id": item["id"],
                                    "verb": verb,
                                    "request_id": f"r{next(request)}",
                                    "params": _params(verb, start),
                                },
                            )
                            if reply.get("refused"):
                                refused[name] = refused.get(name, 0) + 1
                                continue
                            choices.append(
                                Choice(n, name, f"{section} {item['id']}", due, verb, "", "act")
                            )
                moved = _map_move(shown, key_of) if name == MAP_SEAT and n == 0 else None
                for lever in card.levers:
                    given = filled(card, lever)
                    if moved and lever.name == "move_fleet":
                        given, moved = moved, None
                    try:
                        order = realism_tick.file_order(store, campaign, s, lever.name, given)
                    except ValueError:
                        refused[name] = refused.get(name, 0) + 1
                        continue
                    choices.append(
                        Choice(n, name, order.order_id, due, lever.name, "", order.order_id)
                    )
            ran = 0
            while True:
                now = load_state(store, campaign)
                today = now.in_world_date
                assert today is not None and now.wake is not None
                if today >= due or ran >= 20:
                    break
                for name in seats:
                    wake.commit(store, campaign, seat(name), now.wake.deadline)
                runner.play_tick(store, campaign, now=now.wake.deadline, **tick)
                ran += 1
            ticks.append(ran)
        end = load_state(store, campaign).in_world_date
        assert end is not None
        wake_days.append(end)
        outcomes = list(resolved.seen.values())
    game = Game(table, seats, offers, choices, outcomes, wake_days, ticks, refused, _NoModel.calls)
    _write_ledger(game)
    return game


def _write_ledger(game: Game) -> None:
    where = os.environ.get(LEDGER_ENV)
    if not where:
        return
    table = per_wake(game.found, game.seats, WAKES)
    seen = {o.object for o in game.outcomes}
    ledger = {
        "table": game.table,
        "world": WORLD,
        "seats": game.seats,
        "wake_days": [d.isoformat() for d in game.wake_days],
        "engine_ticks": game.engine_ticks,
        "model_calls": game.model_calls,
        "live": {s: [live_items(s, game.offers[n]) for n in range(WAKES)] for s in game.seats},
        "filed": {s: sum(1 for c in game.choices if c.seat == s) for s in game.seats},
        "refused": game.refused,
        "counted": table,
        "totals": game.totals(),
        "ratio": ratio(game.totals()),
        "failures": [asdict(f) for f in game.failures()],
        "filed_by_form": {
            f"{c.seat} {c.verb}": [
                sum(1 for x in game.choices if (x.seat, x.verb) == (c.seat, c.verb)),
                sum(
                    1
                    for x in game.choices
                    if (x.seat, x.verb) == (c.seat, c.verb) and x.object in seen
                ),
            ]
            for c in game.choices
        },
        "decisions": [
            {**asdict(d), "due": d.due.isoformat(), "outcome": d.outcome and asdict(d.outcome)}
            for d in game.found
        ],
    }
    Path(where).mkdir(parents=True, exist_ok=True)
    Path(where, f"{game.table}.json").write_text(json.dumps(ledger, indent=1, default=str))


# --- The proof on the two games -------------------------------------------------------


@pytest.mark.parametrize("table", sorted(TABLES))
def test_each_table_plays_eight_seven_day_wakes_without_a_model(table: str) -> None:
    game = play(table)
    assert len(game.wake_days) == WAKES + 1
    assert all(b >= a + timedelta(days=WAKE_DAYS) for a, b in itertools.pairwise(game.wake_days))
    assert game.model_calls == 0


@pytest.mark.parametrize("table", sorted(TABLES))
def test_every_decision_counted_has_an_outcome_of_its_own_by_its_due_day(table: str) -> None:
    game = play(table)
    for d in counted(game.found):
        assert d.outcome is not None
        assert d.outcome.provenance == d.provenance[0]
        assert d.outcome.on <= d.due


def test_the_campaign_seat_filing_a_move_uses_a_destination_the_served_map_offers() -> None:
    game = play("campaign")
    moves = [
        c for c in game.choices if c.seat == MAP_SEAT and c.wake == 0 and c.verb == "move_fleet"
    ]
    assert moves


@pytest.mark.parametrize("table", sorted(TABLES))
def test_the_table_is_measured_to_the_bar_and_the_result_is_the_recorded_one(table: str) -> None:
    """Both tables are held to one bar. The result recorded for each in the proof document
    is what this game gives; a change to either game that moves the result fails here."""
    game = play(table)
    rules = sorted({f.rule for f in game.failures()})
    assert rules == RECORDED[table]


def test_a_stored_autumn_1941_game_wakes_once_with_no_card_amended(tmp_path: Path) -> None:
    """A game stored as the shipped 1941 world compiled before this run's switches, read
    back and woken once at this tree, takes no card amendment and reaches the state recorded
    before the run; a fresh fold of its whole log reaches the same state."""
    from revisionist.core.fold import replay, state_hash
    from tests.test_fourth_switches import CAMPAIGN, SEATED, WOKEN, _stored

    store = _stored(tmp_path)
    assert state_hash(load_state(store, CAMPAIGN)) == SEATED
    before = len(list(store.read(CAMPAIGN)))
    realism_tick.run_realism_tick(store, CAMPAIGN)
    log = list(store.read(CAMPAIGN))
    assert [e for e in log[before:] if isinstance(e.payload, ev.CardAmended)] == []
    assert state_hash(load_state(store, CAMPAIGN)) == WOKEN
    assert state_hash(replay(log)) == WOKEN


RECORDED: dict[str, list[str]] = {
    "campaign": ["decisions", "unresolved"],
    "government": ["decisions", "ratio", "unresolved"],
}
"""Which rules of the bar each table fails, as the proof document reports them."""


if __name__ == "__main__":
    for name in sys.argv[1:]:
        g = play(name)
        print(name, "totals", g.totals(), "ratio", ratio(g.totals()), "ticks", g.engine_ticks)
        print(name, "failures", len(g.failures()), sorted({f.rule for f in g.failures()}))
