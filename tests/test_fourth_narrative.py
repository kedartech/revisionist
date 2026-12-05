"""Each wake's narrative, public then private (NAR).

The cabinet of ``tests/test_fourth_remits.py`` with ``wake_narrative`` on: Ilse, Kara,
Vera and Wim hold offices of Norra, Ulf holds none, Tomas plays another nation. Each
closed wake writes the news once and each played seat's own account, sealed to that seat.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, replay, state_hash
from revisionist.core.ids import SeatId
from revisionist.core.ontology import Controller, SeatKind
from revisionist.core.project import project
from revisionist.core.realism.document import DocumentKind, DocumentView
from revisionist.core.state import NarrativeBlock, Rule
from revisionist.core.visibility import Visibility
from revisionist.engine import catchup, realism_tick
from revisionist.engine import wake_narrative as nar
from revisionist.engine.llm import TransportError
from revisionist.engine.prose import Brief, ClaudeNarrativeWriter, Draft
from revisionist.engine.web import limits
from tests.test_fourth_grammar import Table, appoints, grammar
from tests.test_fourth_remits import (
    CHANCELLOR,
    GENERAL,
    OBSERVERS,
    VERA,
    cabinet,
    cabinet_table,
    remitted,
)
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import ILSE, KARA, TOMAS, seat, world
from tests.test_territory_model import CAMPAIGN

World = dict[str, Any]


def narrated(w: World) -> None:
    w["rules"] = sorted({*w["rules"], "wake_narrative"})


@dataclass
class Scribe:
    """A writer that answers each brief with ``answer(brief)`` and keeps every brief."""

    answer: Callable[[Brief], Draft] = field(
        default=lambda b: Draft(
            text=f"A {b.audience} account.", sources=tuple(f.ref for f in b.facts[:1])
        )
    )
    max_usd: float = 0.05
    briefs: list[Brief] = field(default_factory=list)

    def write(self, brief: Brief) -> Draft:
        self.briefs.append(brief)
        return self.answer(brief)


def _tick(g: Table, writer: Any = None) -> None:
    realism_tick.run_realism_tick(g.store, CAMPAIGN, narrator=writer)


def _written(g: Table) -> list[ev.Event]:
    return [e for e in g.store.read(CAMPAIGN) if isinstance(e.payload, ev.WakeNarrativeWritten)]


def _block(e: ev.Event) -> NarrativeBlock:
    assert isinstance(e.payload, ev.WakeNarrativeWritten)
    return e.payload.block


def on(tmp: Path, *changes: Callable[[World], None]) -> Table:
    return cabinet_table(tmp, narrated, *changes)


# --- the switch ------------------------------------------------------------------------


def test_with_the_switch_off_no_narrative_is_written(tmp_path: Path) -> None:
    g = cabinet_table(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    assert _written(g) == []
    assert scribe.briefs == []
    assert project(g.state, seat(ILSE)).narratives == ()


def test_the_fold_refuses_a_block_with_the_switch_off(tmp_path: Path) -> None:
    g = cabinet_table(tmp_path)
    block = NarrativeBlock(wake=0, key="k", text="News.", version="v")
    g.add(ev.WakeNarrativeWritten(block=block))
    with pytest.raises(FoldError, match="wake_narrative"):
        replay(list(g.store.read(CAMPAIGN)))


# --- public then private -----------------------------------------------------------------


def test_a_closed_wake_writes_the_news_once_and_one_account_per_played_seat(
    tmp_path: Path,
) -> None:
    g = on(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    blocks = [_block(e) for e in _written(g)]
    news = [b for b in blocks if b.seat_id is None]
    accounts = sorted(str(b.seat_id) for b in blocks if b.seat_id is not None)
    assert len(news) == 1
    assert accounts == sorted(str(seat(p)) for p in OBSERVERS)
    assert [b.audience for b in scribe.briefs].count("public") == 1


def test_an_account_is_sealed_to_its_seat_alone_not_its_nation(tmp_path: Path) -> None:
    g = on(tmp_path)
    _tick(g, Scribe())
    for e in _written(g):
        b = _block(e)
        if b.seat_id is None:
            assert e.scope.visibility is Visibility.PUBLIC
        else:
            assert e.scope.visibility is Visibility.PRIVATE
            assert e.scope.known_by == frozenset({b.seat_id})


def test_a_seat_reads_the_news_and_its_own_account_and_no_colleagues(tmp_path: Path) -> None:
    g = on(tmp_path)
    _tick(g, Scribe())
    for person in (ILSE, KARA, TOMAS):
        mine = project(g.state, seat(person)).narratives
        assert [b.seat_id for b in mine] == [None, seat(person)]
    assert all(b.seat_id != seat(KARA) for b in project(g.state, seat(ILSE)).narratives)


def test_the_news_brief_holds_only_public_facts(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    s = g.state
    public_docs = {
        str(d.view.doc_id)
        for d in s.documents.values()
        if d.view.scope.visibility is Visibility.PUBLIC
    }
    events = {str(e.event_id): e for e in g.store.read(CAMPAIGN)}
    (news,) = [b for b in scribe.briefs if b.audience == "public"]
    for f in news.facts:
        assert f.ref in public_docs or events[f.ref].scope.visibility is Visibility.PUBLIC
    assert news.reader == "" and news.channels == ()


def test_a_private_brief_is_built_from_that_seats_view(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    s = g.state
    for b in scribe.briefs:
        if b.audience != "private":
            continue
        reader = next(p for p in OBSERVERS if s.entities[p].name in b.reader)
        view = project(s, seat(reader))
        events = {str(e.event_id): e for e in g.store.read(CAMPAIGN)}
        for f in b.facts:
            assert f.ref in {str(d) for d in view.documents} or events[f.ref].scope.known_by == {
                seat(reader)
            }


def test_the_writer_is_sent_a_brief_only(tmp_path: Path) -> None:
    g = on(tmp_path)
    w = ClaudeNarrativeWriter(transport=None)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Brief"):
        w.request(g.state)  # type: ignore[arg-type]


# --- refusal, fallback, ceiling ------------------------------------------------------------


def test_a_draft_with_an_invented_figure_is_asked_again_then_falls_back(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe(answer=lambda b: Draft(text="Some 31337 men marched.", sources=()))
    _tick(g, scribe)
    blocks = [_block(e) for e in _written(g)]
    assert all(b.fallback for b in blocks)
    assert len(scribe.briefs) == 2 * len(blocks)
    assert all("31337" not in b.text for b in blocks)


def test_a_draft_naming_a_source_outside_its_brief_is_refused() -> None:
    brief = Brief(audience="public")
    assert "outside" in (nar.refusal(brief, Draft(text="News.", sources=("elsewhere",))) or "")
    assert nar.refusal(brief, Draft(text="", sources=())) == "returned no text"
    assert nar.refusal(brief, Draft(text="Quiet news.")) is None


def test_a_failed_call_is_tried_once_more_and_the_close_goes_on(tmp_path: Path) -> None:
    g = on(tmp_path)

    def broken(b: Brief) -> Draft:
        raise TransportError("down")

    scribe = Scribe(answer=broken)
    _tick(g, scribe)
    blocks = [_block(e) for e in _written(g)]
    assert blocks and all(b.fallback for b in blocks)
    assert any(isinstance(e.payload, ev.TickClosed) for e in g.store.read(CAMPAIGN))


def test_no_call_is_made_once_it_would_pass_the_ceiling(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe(max_usd=limits.CEILING_USD + 1)
    _tick(g, scribe)
    assert scribe.briefs == []
    assert all(_block(e).fallback for e in _written(g))


def test_the_allowance_shuts_on_the_first_call_it_cannot_cover() -> None:
    a = nar.Allowance(left_usd=0.1)
    assert a.take(0.06)
    assert not a.take(0.06)
    assert not a.take(0.01)


def test_the_narratives_cost_is_logged_against_the_ceiling(tmp_path: Path) -> None:
    g = on(tmp_path)
    cost = ev.CallCost(call_class="prose", model="m", input_tokens=1, output_tokens=1, usd=0.01)
    _tick(g, Scribe(answer=lambda b: Draft(text="Quiet.", cost=cost)))
    logged = [
        e.payload
        for e in g.store.read(CAMPAIGN)
        if isinstance(e.payload, ev.CostLogged) and e.payload.purpose == nar.PURPOSE
    ]
    assert len(logged) == len(OBSERVERS)
    assert nar.PURPOSE in limits.PLAYER_PURPOSES


# --- the cache -------------------------------------------------------------------------------


def test_a_reload_or_retry_finds_each_block_and_calls_nobody(tmp_path: Path) -> None:
    g = on(tmp_path)
    _tick(g, Scribe())
    log = list(g.store.read(CAMPAIGN))
    closed = max(i for i, e in enumerate(log) if isinstance(e.payload, ev.TickClosed))
    s = replay(log[:closed])
    today = s.in_world_date
    assert today is not None
    again = Scribe()
    commits: list[nar.Built] = []
    wrote = nar.narrate(
        s,
        log[:closed],
        today - timedelta(days=6),
        today,
        again,
        _version(g),
        nar.Allowance(left_usd=1.0),
        lambda b, _seat: commits.append(b),
    )
    assert (wrote, commits, again.briefs) == (0, [], [])


def _version(g: Table) -> str:
    return _block(_written(g)[0]).version


def test_a_changed_remit_is_a_new_account_key() -> None:
    key = nar.WakeKey(game=CAMPAIGN, wake=3, version="v")
    one = nar.SeatView(game=CAMPAIGN, wake=3, seat=SeatId("S"), channels=("groups",))
    two = one.model_copy(update={"channels": ("figures", "groups")})
    assert nar.account_key(key, one) != nar.account_key(key, two)
    assert nar.news_key(key) == nar.news_key(key)


def test_the_view_serves_the_last_account_written_of_a_wake(tmp_path: Path) -> None:
    g = on(tmp_path)
    reads = ("agreements", "offers")
    old = NarrativeBlock(
        wake=0, seat_id=seat(VERA), key="a", text="Old.", version="v", channels=reads
    )
    new = old.model_copy(update={"key": "b", "text": "New."})
    g.add(ev.WakeNarrativeWritten(block=old))
    g.add(ev.WakeNarrativeWritten(block=new))
    assert [b.text for b in project(g.state, seat(VERA)).narratives] == ["New."]


def test_a_duplicate_key_is_refused(tmp_path: Path) -> None:
    g = on(tmp_path)
    b = NarrativeBlock(wake=0, key="k", text="News.", version="v")
    g.add(ev.WakeNarrativeWritten(block=b))
    g.add(ev.WakeNarrativeWritten(block=b))
    with pytest.raises(FoldError, match="duplicate"):
        replay(list(g.store.read(CAMPAIGN)))


def test_the_news_names_no_channels() -> None:
    with pytest.raises(ValidationError, match="names no channels"):
        NarrativeBlock(wake=0, key="k", text="News.", version="v", channels=("groups",))
    NarrativeBlock(
        wake=0, seat_id=SeatId("S"), key="k", text="Mine.", version="v", channels=("groups",)
    )


def test_the_narrative_replays_to_the_same_state(tmp_path: Path) -> None:
    g = on(tmp_path)
    _tick(g, Scribe())
    assert state_hash(replay(list(g.store.read(CAMPAIGN)))) == state_hash(g.state)
    assert Rule.WAKE_NARRATIVE in g.state.rules


# --- who is written for ----------------------------------------------------------------------


def test_exactly_one_call_per_played_seat_and_one_shared_news(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    assert [b.audience for b in scribe.briefs].count("public") == 1
    assert [b.audience for b in scribe.briefs].count("private") == len(OBSERVERS)


def test_an_unplayed_seat_has_no_account_and_no_call(tmp_path: Path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    decl = world(
        tmp_path,
        office_on(BY_PERSON),
        grammar,
        appoints,
        remitted(CHANCELLOR, GENERAL),
        cabinet,
        narrated,
    )
    g = Table(decl, claimed=(ILSE, TOMAS))
    scribe = Scribe()
    _tick(g, scribe)
    assert [b.audience for b in scribe.briefs].count("private") == 2
    accounts = {_block(e).seat_id for e in _written(g)} - {None}
    assert accounts == {seat(ILSE), seat(TOMAS)}


def test_a_colleague_of_the_same_nation_reads_no_account_through_catch_up(tmp_path: Path) -> None:
    g = on(tmp_path)
    _tick(g, Scribe())
    for person in (ILSE, KARA):
        fed = catchup.seat_events(g.store, CAMPAIGN, seat(person), 0, 99)
        assert not [e for e in fed if e.event.kind == "wake_narrative_written"]
    assert "wake_narrative_written" in catchup.NEVER


def test_an_account_written_from_channels_the_seat_does_not_read_is_not_served(
    tmp_path: Path,
) -> None:
    g = on(tmp_path)
    then = NarrativeBlock(
        wake=0, seat_id=seat(VERA), key="a", text="Then.", version="v", channels=("groups",)
    )
    g.add(ev.WakeNarrativeWritten(block=then))
    assert project(g.state, seat(VERA)).narratives == ()
    now = then.model_copy(update={"key": "b", "text": "Now.", "channels": ("agreements", "offers")})
    g.add(ev.WakeNarrativeWritten(block=now))
    assert [b.text for b in project(g.state, seat(VERA)).narratives] == ["Now."]


def test_a_seat_the_engine_plays_has_no_account(tmp_path: Path) -> None:
    g = on(tmp_path)
    s = g.state
    mine = s.seats[seat(ILSE)]
    ai = mine.model_copy(update={"seat_id": SeatId("AI"), "controller": Controller.AI})
    outlet = mine.model_copy(update={"seat_id": SeatId("PAPER"), "kind": SeatKind.OUTLET})
    more = s.model_copy(update={"seats": {**s.seats, ai.seat_id: ai, outlet.seat_id: outlet}})
    played = nar.human_seats(more)
    assert seat(ILSE) in played
    assert SeatId("AI") not in played and SeatId("PAPER") not in played


def test_no_brief_holds_a_kind_catch_up_never_feeds(tmp_path: Path) -> None:
    g = on(tmp_path)
    scribe = Scribe()
    _tick(g, scribe)
    _tick(g, scribe)
    kinds = {f.kind for b in scribe.briefs for f in b.facts}
    assert "news_reported" not in kinds  # the engine's structured news, read by no seat
    assert not kinds & catchup.NEVER
    assert any(b.facts for b in scribe.briefs if b.audience == "private")


def test_a_long_page_title_is_cut_to_fit_a_fact() -> None:
    fields: dict[str, Any] = {
        "doc_id": "D1",
        "kind": DocumentKind.MEMO,
        "title": "T" * 300,
        "body": (),
    }
    page = DocumentView.model_construct(**fields)
    assert len(nar._page_fact(page).title) == 120
