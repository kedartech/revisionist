"""The baseline politician's trial: the political cards of the shipped 1941 world played
as they stand for four wakes, through the engine's own entry points, with no model call.

The actors are the political cards the playable rule admits, in the world's card order.
Each wake one of them is away, in turn from the first; every other seat tries its forms in
card order, starting one further along each wake, until one files, then commits. Every
form is filled the same way: the first choice of each list, the lowest number, a fixed
line of text, the first person of the inner circle. A refusal is what the seat is told
at submission; what it sees of a filed order is its own order tracker at the next wake.
The away seat is played by its aide at the close. Ids are drawn from the campaign, so a
second run gives the same tables; ``docs/fourth-run-baseline-table.md`` carries them as
measured when it was written, and a test holds who plays and the American offices on it to
a fresh run.

The six American offices the government table plays are put to the rule and to the claim
on a fresh game; the cards that are not admitted are recorded as gaps, not played.

Run as a script, it prints the tables the document carries:
``uv run --frozen python tests/test_fourth_baseline_table.py``.
"""

import itertools
import logging
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import replay
from revisionist.core.ids import CampaignId, EntityId, OrderId, SeatId, derived_id
from revisionist.core.project import project
from revisionist.core.realism.card import CardPath, Lever, ParamKind, SeatCard
from revisionist.core.roster import Floor, admits
from revisionist.core.state import State
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import ids as engine_ids
from revisionist.engine import realism_tick, runner, session_zero, wake
from revisionist.engine.session_zero import StepRefusedError
from revisionist.engine.store import EventStore, MemoryStore, load_state
from revisionist.engine.web import catchup_api, map_api, realism_snapshot

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "fourth-run-baseline-table.md"
BEGIN, END = "<!-- trial:begin -->", "<!-- trial:end -->"
LEDGER = "### Each seat in each wake"
WORLD = "autumn-1941"
CAMPAIGN = CampaignId("01KBTR0000000000000000GTR1")
T0 = datetime(2030, 1, 1, tzinfo=UTC)
WAKES = 4
AMERICAN = ("roosevelt", "wallace", "hull", "stimson", "knox", "rayburn")
"""The six offices the government table plays, as the shipped world carries them."""
TEXT = "As ordered."
MARK_SECRET = "12" * 32
"""The map's mark key, as the tests' conftest sets it."""


# --- named fixtures: ids from the campaign, and a transport that may not be called -------


class Ids:
    """Order and event ids drawn in sequence from the campaign, in place of fresh ones."""

    def __init__(self) -> None:
        self.count = itertools.count()

    def __call__(self) -> str:
        return derived_id(CAMPAIGN, "baseline-trial", next(self.count))


@contextmanager
def drawn_ids() -> Iterator[None]:
    """Every ``revisionist`` module that imported ``new_id`` draws from ``Ids`` meanwhile."""
    real = engine_ids.new_id
    drawn = Ids()
    swapped = [
        m
        for name, m in list(sys.modules.items())
        if name.startswith("revisionist") and getattr(m, "new_id", None) is real
    ]
    for m in swapped:
        m.new_id = drawn  # type: ignore[attr-defined]
    try:
        yield
    finally:
        for m in swapped:
            m.new_id = real  # type: ignore[attr-defined]


class Dropped(logging.Handler):
    """The aide's orders the wake's close drops, by seat, as the engine logs them."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[tuple[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.msg == "aide order for %s dropped: %s":
            seat, why = record.args  # type: ignore[misc]
            self.lines.append((str(seat), str(why)))


@contextmanager
def dropped_by_aide() -> Iterator[Dropped]:
    found = Dropped()
    logger = logging.getLogger(wake.__name__)
    logger.addHandler(found)
    try:
        yield found
    finally:
        logger.removeHandler(found)


class NoModel:
    """The tick's transport factory. The trial plays offline: each call is counted and
    refused, so a call shows as a count and a failed tick, never as a model's answer."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> Any:
        self.calls += 1
        raise AssertionError("the baseline trial makes no model call")


# --- the record ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Attempt:
    lever: str
    filed: bool
    said: str
    """What the seat was told when it was refused; empty when the form filed."""


@dataclass(frozen=True)
class Row:
    """One seat in one wake."""

    wake: int
    day: date
    actor: str
    present: bool
    attempts: tuple[Attempt, ...]
    aide_orders: int
    """Orders the aide filed for the seat when it was away; 0 when it was present."""
    aide_dropped: tuple[str, ...]
    """Why each order the aide drew up for the away seat was not filed."""
    seen: tuple[str, ...]
    """What the seat is shown at the next wake: its own tracker line for the order it filed,
    or, away, its catch-up page's line for each order its aide filed."""


@dataclass(frozen=True)
class Close:
    wake: int
    how: str
    aide_played: int


@dataclass(frozen=True)
class Office:
    """One of the six American cards, put to the rule and to the claim."""

    key: str
    name: str
    office: str
    why_not: tuple[str, ...]
    claim: str


@dataclass(frozen=True)
class Trial:
    actors: tuple[str, ...]
    rows: tuple[Row, ...]
    closes: tuple[Close, ...]
    offices: tuple[Office, ...]
    model_calls: int
    log: tuple[ev.Payload, ...]
    """The game's events, for counting from the record alone."""


# --- the measurement -----------------------------------------------------------------------


def compiled() -> tuple[WorldFile, list[ev.Event], State, dict[str, EntityId]]:
    decl = cmp.load_world(cmp.world_path(WORLD))
    events = compile_world(decl, CAMPAIGN, cmp.versions())
    keys = {k: EntityId(v) for k, v in resolve_keys(decl, CAMPAIGN).items()}
    return decl, events, replay(events), keys


def seat_of(person: EntityId) -> SeatId:
    return SeatId(derived_id(CAMPAIGN, "seat", person))


def actors(decl: WorldFile, state: State, keys: dict[str, EntityId]) -> tuple[str, ...]:
    """The political cards the playable rule admits, in the world's card order."""
    out: list[str] = []
    for c in decl.cards:
        card = state.cards[keys[c.person]]
        if card.path is not CardPath.POLITICAL:
            continue
        if admits(state, card, Floor()):
            continue
        out.append(c.person)
    return tuple(out)


def filled(card: SeatCard, lever: Lever) -> dict[str, str]:
    """The form filled the trial's one way."""
    given: dict[str, str] = {}
    for p in lever.params:
        if p.kind is ParamKind.ENUM:
            given[p.name] = p.choices[0]
        elif p.kind is ParamKind.INT:
            given[p.name] = str(p.lo)
        elif p.kind is ParamKind.TEXT:
            given[p.name] = TEXT
        else:
            given[p.name] = str(card.inner_circle[0].person)
    return given


def attempt(
    store: EventStore, seat: SeatId, card: SeatCard, start: int
) -> tuple[tuple[Attempt, ...], OrderId | None]:
    """Try the card's forms in order from ``start`` until one files."""
    tried: list[Attempt] = []
    levers = card.levers[start % len(card.levers) :] + card.levers[: start % len(card.levers)]
    for lever in levers:
        try:
            order = realism_tick.file_order(store, CAMPAIGN, seat, lever.name, filled(card, lever))
        except ValueError as refused:
            tried.append(Attempt(lever.name, False, str(refused)))
            continue
        tried.append(Attempt(lever.name, True, ""))
        return tuple(tried), order.order_id
    return tuple(tried), None


def seen(store: EventStore, seat: SeatId, order_ids: Sequence[OrderId]) -> tuple[str, ...]:
    """What the seat's own response shows of each order: its tracker line, or its hold."""
    state = load_state(store, CAMPAIGN)
    shown = realism_snapshot.seat_realism(
        state, seat, set(), set(), None, events=store.read(CAMPAIGN)
    )
    tracked = {t["id"]: t for t in shown["orders"]["orders"]}
    held = project(state, seat).held
    out: list[str] = []
    for oid in order_ids:
        if oid in tracked:
            t = tracked[oid]
            out.append(t["status"] + (f", with {t['with_person']}" if t["with_person"] else ""))
        elif oid in held:
            out.append("held")
        else:
            out.append("not shown")
    return tuple(out)


def caught_up(store: EventStore, seat: SeatId, number: int) -> tuple[str, ...]:
    """What the away seat's catch-up page for the wake says its aide filed."""
    state = load_state(store, CAMPAIGN)
    body = {"first": number, "last": number}
    (page,) = catchup_api.reply(state, list(store.read(CAMPAIGN)), seat, body)["pages"]
    return tuple(page.get("aide_filed", ()))


def filed_count(row: Row) -> int:
    return sum(a.filed for a in row.attempts)


def denied_count(row: Row) -> int:
    return sum(not a.filed for a in row.attempts)


def offices(events: list[ev.Event], state: State, keys: dict[str, EntityId]) -> tuple[Office, ...]:
    """Each American card put to the rule, and claimed on a fresh game of its own."""
    out: list[Office] = []
    for key in AMERICAN:
        person = keys[key]
        store = MemoryStore()
        store.append_all(events)
        name = state.entities[person].name
        try:
            session_zero.claim(store, CAMPAIGN, seat_of(person), name)
            claim = "claimed"
        except StepRefusedError as refused:
            claim = str(refused)
        why = admits(state, state.cards[person], Floor())
        out.append(Office(key, name, state.cards[person].office, why, claim))
    return tuple(out)


def play() -> Trial:
    """The trial, from a fresh compile of the shipped world."""
    decl, events, state, keys = compiled()
    who = actors(decl, state, keys)
    store = MemoryStore()
    store.append_all(events)
    calls = NoModel()
    tick: dict[str, Any] = {
        "offline": True,
        "transport_factory": calls,
        "briefings": Path(),
        "warn": lambda _m: None,
    }
    with (
        tempfile.TemporaryDirectory(prefix="baseline-trial-") as briefings,
        drawn_ids(),
        dropped_by_aide() as dropped,
        pytest.MonkeyPatch.context() as env,
    ):
        tick["briefings"] = Path(briefings)
        env.setenv(map_api.MARK_SECRET_ENV, MARK_SECRET)
        for key in who:
            session_zero.claim(store, CAMPAIGN, seat_of(keys[key]), state.entities[keys[key]].name)
        realism_tick.open_play(store, CAMPAIGN)
        runner.play_tick(store, CAMPAIGN, now=T0, **tick)
        rows: list[Row] = []
        closes: list[Close] = []
        for n in range(WAKES):
            now = load_state(store, CAMPAIGN)
            assert now.wake is not None and now.in_world_date is not None
            number, day, deadline = now.wake.number, now.in_world_date, now.wake.deadline
            away = who[n % len(who)]
            filed: dict[str, tuple[tuple[Attempt, ...], OrderId | None]] = {}
            dropped.lines.clear()
            for key in who:
                if key == away:
                    continue
                seat = seat_of(keys[key])
                filed[key] = attempt(store, seat, now.cards[keys[key]], n)
                wake.commit(store, CAMPAIGN, seat, deadline)
            runner.play_tick(store, CAMPAIGN, now=deadline, **tick)
            log = [e.payload for e in store.read(CAMPAIGN)]
            by_aide = {
                p.seat_id: p.aide_orders
                for p in log
                if isinstance(p, ev.WakeCommitted) and p.wake == number and p.by_aide
            }
            closed = next(p for p in log if isinstance(p, ev.WakeClosed) and p.wake == number)
            closes.append(Close(number, closed.how or "", len(closed.timed_out)))
            for key in who:
                seat = seat_of(keys[key])
                if key == away:
                    aide = by_aide.get(seat, ())
                    told = caught_up(store, seat, number)
                    lost = tuple(why for by, why in dropped.lines if by == seat)
                    rows.append(Row(number, day, key, False, (), len(aide), lost, told))
                    continue
                tried, order = filed[key]
                shown = seen(store, seat, [order]) if order is not None else ()
                rows.append(Row(number, day, key, True, tried, 0, (), shown))
    record = tuple(e.payload for e in store.read(CAMPAIGN))
    found = offices(events, state, keys)
    return Trial(who, tuple(rows), tuple(closes), found, calls.calls, record)


# --- the tables --------------------------------------------------------------------------


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def render(trial: Trial) -> str:
    """The tables ``docs/fourth-run-baseline-table.md`` carries between its markers."""
    _, _, state, keys = compiled()

    def name(key: str) -> str:
        return state.entities[keys[key]].name

    out = [
        "### Who the trial plays",
        "",
        "| Seat | Office | Forms on the card | Forms the trial tried |",
        "|---|---|---|---|",
    ]
    for k in trial.actors:
        card = state.cards[keys[k]]
        tried = {a.lever for r in trial.rows if r.actor == k for a in r.attempts}
        out.append(f"| {name(k)} | {card.office} | {len(card.levers)} | {len(tried)} |")
    out += [
        "",
        "### The six American offices",
        "",
        "| Card | Office | Admitted by the rule | Why not | What the claim answers |",
        "|---|---|---|---|---|",
    ]
    for o in trial.offices:
        admitted = "no" if o.why_not else "yes"
        why = "; ".join(o.why_not) or "-"
        out.append(f"| {o.name} | {o.office} | {admitted} | {why} | {_cell(o.claim)} |")
    out += [
        "",
        LEDGER,
        "",
        "| Wake | Day | Seat | Present | Forms tried | Filed | Refused | What the seat was told"
        " | Seen at the next wake | Aide orders | Aide orders dropped |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in trial.rows:
        forms = ", ".join(f"`{a.lever}`" for a in r.attempts) or "-"
        told = "; ".join(_cell(a.said) for a in r.attempts if not a.filed) or "-"
        out.append(
            f"| {r.wake} | {r.day.isoformat()} | {name(r.actor)} | {'yes' if r.present else 'away'}"
            f" | {forms} | {filed_count(r)} | {denied_count(r)} | {told}"
            f" | {'; '.join(r.seen) or '-'} | {r.aide_orders}"
            f" | {'; '.join(_cell(d) for d in r.aide_dropped) or '-'} |"
        )
    out += [
        "",
        "### Counts per wake",
        "",
        "| Wake | Seats | Present | Forms tried | Filed | Refused | Away | Aide orders"
        " | Aide orders dropped | Closed by |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in trial.closes:
        rows = [r for r in trial.rows if r.wake == c.wake]
        out.append(
            f"| {c.wake} | {len(rows)} | {sum(r.present for r in rows)}"
            f" | {sum(len(r.attempts) for r in rows)} | {sum(filed_count(r) for r in rows)}"
            f" | {sum(denied_count(r) for r in rows)} | {sum(not r.present for r in rows)}"
            f" | {sum(r.aide_orders for r in rows)} | {sum(len(r.aide_dropped) for r in rows)}"
            f" | {c.how} |"
        )
    out += ["", f"Model calls: {trial.model_calls}."]
    return "\n".join(out) + "\n"


# --- the tests ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def trial() -> Trial:
    return play()


@pytest.fixture(scope="module")
def game() -> tuple[WorldFile, list[ev.Event], State, dict[str, EntityId]]:
    return compiled()


POLITICAL = (
    "roosevelt", "churchill", "stalin", "hitler", "konoe", "tojo", "mussolini", "chiang", "ryti",
)  # fmt: skip


def test_the_actors_are_the_political_cards_the_rule_admits(
    game: tuple[WorldFile, list[ev.Event], State, dict[str, EntityId]],
) -> None:
    decl, _, state, keys = game
    found = actors(decl, state, keys)
    assert found == POLITICAL
    assert all(not admits(state, state.cards[keys[k]], Floor()) for k in found)
    assert all(keys[k] in state.roster for k in found)


def test_the_partial_american_cards_are_not_played_and_say_why(trial: Trial) -> None:
    by_key = {o.key: o for o in trial.offices}
    assert [o.key for o in trial.offices] == list(AMERICAN)
    assert by_key["roosevelt"].why_not == () and by_key["roosevelt"].claim == "claimed"
    for key in AMERICAN[1:]:
        office = by_key[key]
        assert office.why_not, key
        assert office.claim == f"No one called '{office.name}' is on the roster."
        assert key not in trial.actors


def test_four_wakes_hold_a_row_for_every_seat_and_one_away_seat_each(trial: Trial) -> None:
    assert [c.wake for c in trial.closes] == list(range(WAKES))
    for n in range(WAKES):
        rows = [r for r in trial.rows if r.wake == n]
        assert [r.actor for r in rows] == list(trial.actors)
        away = [r.actor for r in rows if not r.present]
        assert away == [trial.actors[n]]
    assert len(trial.rows) == WAKES * len(trial.actors)


def test_the_away_seat_is_played_by_its_aide_and_the_wake_still_closes(trial: Trial) -> None:
    for c in trial.closes:
        assert c.how == "deadline"
        assert c.aide_played == 1
        (away,) = [r for r in trial.rows if r.wake == c.wake and not r.present]
        assert away.attempts == ()
        assert away.aide_orders == 1
        assert len(away.seen) == away.aide_orders and all(away.seen)
    assert all(not r.aide_dropped and not r.aide_orders for r in trial.rows if r.present)


def test_filed_and_refused_counts_match_what_the_log_records(
    trial: Trial, game: tuple[WorldFile, list[ev.Event], State, dict[str, EntityId]]
) -> None:
    _, _, _, keys = game
    aide = {
        oid
        for p in trial.log
        if isinstance(p, ev.WakeCommitted) and p.by_aide
        for oid in p.aide_orders
    }
    for r in trial.rows:
        seat = seat_of(keys[r.actor])
        logged = [
            o for o in _filed(trial.log) if o[0] == seat and o[1] == r.day and o[2] not in aide
        ]
        assert filed_count(r) == len(logged), (r.wake, r.actor)
        assert denied_count(r) == len(r.attempts) - len(logged), (r.wake, r.actor)
        assert all(a.said for a in r.attempts if not a.filed)
        assert all(not a.said for a in r.attempts if a.filed)


def test_a_refused_form_is_counted_as_refused_not_as_an_action(trial: Trial) -> None:
    refused = [r for r in trial.rows if denied_count(r)]
    assert refused, "the trial meets no refusal"
    for r in refused:
        assert filed_count(r) <= 1
        assert filed_count(r) + denied_count(r) == len(r.attempts)


def test_every_filed_order_is_seen_by_its_seat(trial: Trial) -> None:
    for r in trial.rows:
        if r.present:
            assert len(r.seen) == filed_count(r), (r.wake, r.actor)
        assert all(s != "not shown" for s in r.seen), (r.wake, r.actor)


def test_the_trial_makes_no_model_call(trial: Trial) -> None:
    assert trial.model_calls == 0


def test_two_runs_give_the_same_tables(trial: Trial) -> None:
    assert render(play()) == render(trial)


def test_the_document_carries_who_plays_and_the_american_offices_of_a_fresh_run(
    trial: Trial,
) -> None:
    """The page's wake tables are the baseline as measured when it was written; who plays
    and what the six American cards answer are held to a fresh run."""
    assert DOC.exists(), "the baseline document is missing"
    text = DOC.read_text()
    assert BEGIN in text and END in text, "the document has no trial tables"
    published = text.split(BEGIN, 1)[1].split(END, 1)[0].strip("\n") + "\n"
    assert LEDGER in published
    assert published.split(LEDGER)[0] == render(trial).split(LEDGER)[0]


def _filed(log: Sequence[ev.Payload]) -> list[tuple[SeatId, date, OrderId]]:
    """Each order the record shows filed: its seat, its day and its id."""
    out: list[tuple[SeatId, date, OrderId]] = []
    for p in log:
        if isinstance(p, ev.OrderDrafted):
            out.append((p.order.issuer, p.order.filed, p.order.order_id))
        elif isinstance(p, ev.OrderHeld):
            out.append((p.held.issuer, p.held.filed, p.held.order_id))
    return out


if __name__ == "__main__":
    sys.stdout.write(render(play()))
