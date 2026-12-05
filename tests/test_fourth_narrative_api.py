"""Each wake's narrative in the seat's catch-up reply (NAP).

The narrated cabinet of ``tests/test_fourth_narrative.py``: Ilse and Kara hold offices of
Norra, Tomas plays another nation. A page of the ``catchup`` reply carries the wake's news
and the asking seat's own account, as a writer wrote them, or says the wake has none.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.ids import SeatId
from revisionist.core.state import NarrativeBlock
from revisionist.engine import campaign as cmp
from revisionist.engine import realism_tick
from revisionist.engine import wake as wk
from revisionist.engine import wake_narrative as nar
from revisionist.engine.prose import Brief, Draft
from revisionist.engine.web import catchup_api
from revisionist.engine.web.catchup_api import CatchupPage
from revisionist.engine.web.realism_api import NarrativeText, WakeNarrative
from tests.test_fourth_grammar import Table
from tests.test_fourth_narrative import Scribe, on
from tests.test_fourth_remits import cabinet_table
from tests.test_posts import ILSE, KARA, TOMAS, seat
from tests.test_territory_model import CAMPAIGN

FIXTURES = Path(__file__).parents[1] / "web" / "test" / "fixtures"
START = datetime(2026, 1, 5, 9, tzinfo=UTC)


def _told(b: Brief) -> Draft:
    """Each block names its reader, so a block read by the wrong seat shows in the bytes."""
    who = b.reader or "every seat"
    return Draft(text=f"The {b.audience} account for {who}.", sources=tuple(f.ref for f in b.facts))


def _wakes(g: Table, writer: Any, count: int = 2) -> None:
    """``count`` wakes closed and the next opened, as the runner does, with ``writer``."""
    for i in range(count):
        st = g.state
        when = START + timedelta(days=i)
        if st.wake is not None and not st.wake.closed:
            wk.close_wake(g.store, CAMPAIGN, when, None)
        realism_tick.run_realism_tick(g.store, CAMPAIGN, versions=cmp.versions(), narrator=writer)
        wk.open_wake(g.store, CAMPAIGN, when)


def _reply(g: Table, who: SeatId, **body: Any) -> dict[str, Any]:
    st = g.state
    assert st.wake is not None
    asked = {"first": 0, "last": st.wake.number, **body}
    return catchup_api.reply(st, list(g.store.read(CAMPAIGN)), who, asked)


def _blocks(g: Table) -> list[NarrativeBlock]:
    return [
        e.payload.block
        for e in g.store.read(CAMPAIGN)
        if isinstance(e.payload, ev.WakeNarrativeWritten)
    ]


def _name(g: Table, person: Any) -> str:
    return g.state.entities[person].name


ULID = re.compile(r"\b[0-9A-HJKMNP-TV-Z]{26}\b")


def _ids_out(reply: dict[str, Any]) -> str:
    """The reply's bytes with each id named by the order it first appears: two games built
    alike draw different ids, and only what the ids point at may differ."""
    raw = json.dumps(reply, sort_keys=True)
    seen: dict[str, str] = {}
    return ULID.sub(lambda m: seen.setdefault(m.group(0), f"id{len(seen)}"), raw)


def _plain(page: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in page.items() if k != "narrative"}


# --- the pair ----------------------------------------------------------------------------


def test_each_page_carries_the_news_and_the_seats_own_account_in_wake_order(
    tmp_path: Path,
) -> None:
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told))
    pages = _reply(g, seat(KARA))["pages"]
    assert [p["number"] for p in pages] == [0, 1]
    for p in pages:
        told = p["narrative"]
        assert told is not None
        assert told["news"]["text"] == "The public account for every seat."
        assert _name(g, KARA) in told["account"]["text"]
        assert set(told) == set(WakeNarrative.__annotations__)
        assert set(told["account"]) == set(NarrativeText.__annotations__)


def test_the_page_carries_the_block_its_wake_number_names(tmp_path: Path) -> None:
    g = on(tmp_path)
    _wakes(g, Scribe(answer=lambda b: Draft(text=f"{b.audience} " + "x" * len(b.facts))))
    mine = {b.wake: b.text for b in _blocks(g) if b.seat_id is None and not b.fallback}
    pages = _reply(g, seat(ILSE))["pages"]
    assert {p["number"]: p["narrative"]["news"]["text"] for p in pages} == mine


# --- a forged or colleague's request -----------------------------------------------------


def test_a_seat_named_in_the_body_is_ignored_for_the_asking_seats_own_pair(
    tmp_path: Path,
) -> None:
    """Mutant: the pair is read for a seat the body names. Kara names Ilse and still reads
    her own account, never Ilse's."""
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told))
    forged = _reply(g, seat(KARA), seat=str(seat(ILSE)), seat_id=str(seat(ILSE)))
    assert forged == _reply(g, seat(KARA))
    assert f"account for {_name(g, ILSE)}" not in json.dumps(forged)
    assert all(_name(g, KARA) in p["narrative"]["account"]["text"] for p in forged["pages"])


def test_a_colleague_of_the_same_nation_never_reads_the_other_seats_account(
    tmp_path: Path,
) -> None:
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told))
    ilse = [b for b in _blocks(g) if b.seat_id == seat(ILSE)]
    assert ilse
    for who in (KARA, TOMAS):
        raw = json.dumps(_reply(g, seat(who)))
        for b in ilse:
            assert b.text not in raw and b.key not in raw


def test_two_games_that_differ_in_one_seats_account_read_alike_to_its_colleague(
    tmp_path: Path,
) -> None:
    """The twin: Ilse's account differs and nothing else; Kara's whole reply is the same."""

    def writer(secret: str) -> Scribe:
        def answer(b: Brief) -> Draft:
            if b.audience == "private" and b.reader.startswith(ilse):
                return Draft(text=f"Ilse alone reads {secret}.")
            return _told(b)

        return Scribe(answer=answer)

    a, b = on(tmp_path / "a"), on(tmp_path / "b")
    ilse = _name(a, ILSE)
    _wakes(a, writer("the first secret"))
    _wakes(b, writer("the second secret"))
    assert [x.text for x in _blocks(a)] != [x.text for x in _blocks(b)]
    assert _ids_out(_reply(a, seat(KARA))) == _ids_out(_reply(b, seat(KARA)))
    assert _ids_out(_reply(a, seat(ILSE))) != _ids_out(_reply(b, seat(ILSE)))


# --- a wake with no narrative ------------------------------------------------------------


def test_a_wake_the_writer_failed_says_it_has_no_narrative_and_keeps_its_steps(
    tmp_path: Path,
) -> None:
    """Mutant: a page with no narrative drops its steps. The cache-miss game (no writer, so
    every block is the plain fallback) reads as the written game does but for the pair."""
    written, missed = on(tmp_path / "w"), on(tmp_path / "m")
    _wakes(written, Scribe(answer=_told))
    _wakes(missed, None)
    assert _blocks(missed) and all(x.fallback for x in _blocks(missed))
    got, lost = _reply(written, seat(ILSE)), _reply(missed, seat(ILSE))
    assert [p["narrative"] for p in lost["pages"]] == [None, None]
    assert all(p["narrative"] is not None for p in got["pages"])
    assert (got["first"], got["last"]) == (lost["first"], lost["last"])
    assert [_plain(p) for p in got["pages"]] == [_plain(p) for p in lost["pages"]]
    assert any(p["steps"] for p in lost["pages"])


def test_the_seats_saved_cursor_still_names_its_range(tmp_path: Path) -> None:
    """A range named by an old client, and none named, read as before; only the pair is new."""
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told), count=3)
    st = g.state
    log = list(g.store.read(CAMPAIGN))
    one = catchup_api.reply(st, log, seat(ILSE), {"first": 1, "last": 1})
    assert [p["number"] for p in one["pages"]] == [1]
    assert one["pages"][0]["narrative"] is not None
    plain = catchup_api.reply(st, log, seat(ILSE), {})
    assert (plain["first"], plain["last"]) == (0, st.wake.number - 1 if st.wake else 0)


def test_with_the_switch_off_a_page_is_the_old_page_with_no_narrative_key(
    tmp_path: Path,
) -> None:
    g = cabinet_table(tmp_path)
    _wakes(g, Scribe(answer=_told))
    for p in _reply(g, seat(ILSE))["pages"]:
        assert "narrative" not in p
        assert set(p) <= set(CatchupPage.__annotations__)


def test_the_narrative_key_is_optional_on_the_page(tmp_path: Path) -> None:
    """Additive: an old reply with no ``narrative`` is still a valid page, and every key
    the old seat fixture's page holds is still sent."""
    assert "narrative" in CatchupPage.__optional_keys__
    old = json.loads((FIXTURES / "realism-seat.json").read_text())["catchup_page"]
    assert "narrative" not in old
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told))
    assert set(old) <= set(CatchupPage.__annotations__)
    for p in _reply(g, seat(ILSE))["pages"]:
        assert CatchupPage.__required_keys__ <= set(p)
        assert {k: type(v) for k, v in _plain(p).items()} == {k: type(old[k]) for k in _plain(p)}


# --- reading writes nothing --------------------------------------------------------------


def test_reading_the_reply_twice_writes_nothing_and_calls_no_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mutant: the reply writes a missing narrative. The writer and the builder refuse, and
    the log is the same length after two reads of a game with every narrative missing."""
    g = on(tmp_path)
    _wakes(g, None)

    def refuse(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a read wrote a narrative")

    monkeypatch.setattr(nar, "build", refuse)
    monkeypatch.setattr(nar, "narrate", refuse)
    before = len(list(g.store.read(CAMPAIGN)))
    first = _reply(g, seat(ILSE))
    again = _reply(g, seat(ILSE))
    assert first == again
    assert len(list(g.store.read(CAMPAIGN))) == before


# --- sources -----------------------------------------------------------------------------


def test_a_source_the_seat_does_not_hold_is_not_sent(tmp_path: Path) -> None:
    """Mutant: the sources are sent as stored. A ref the seat does not hold, put on its own
    account, is dropped; the ones it holds are kept in order."""
    g = on(tmp_path)
    _wakes(g, Scribe(answer=_told))
    st = g.state
    mine = [b for b in st.narratives.values() if b.seat_id == seat(KARA) and not b.fallback]
    news = next(b for b in mine if b.sources)
    held = list(news.sources)
    assert held
    stray = "01J0000000000000000000STRAY"
    forged = news.model_copy(update={"sources": (stray, *held)})
    st = st.model_copy(update={"narratives": {**st.narratives, news.key: forged}})
    log = list(g.store.read(CAMPAIGN))
    asked = {"first": news.wake, "last": news.wake}
    (page,) = catchup_api.reply(st, log, seat(KARA), asked)["pages"]
    sent = page["narrative"]["account"]["sources"]
    assert stray not in sent
    assert sent == held
