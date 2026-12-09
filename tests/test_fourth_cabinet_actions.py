"""The cabinet act route: ``cabinet-act`` files one political act on a thing of the
seat's cabinet board.

The cabinet game of ``tests/test_fourth_cabinet_snapshot.py``: daily rounds and the army
bill before Norra; Ilse at the chancellery may schedule, hold back, amend, force and vote on
it, and Kara's remit holds no vote on it unless the chancellor lends her his.
"""

import json
import math
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core.fold import state_hash
from revisionist.core.ids import EntityId, SeatId, derived_id
from revisionist.core.project import project
from revisionist.core.realism.effect import ActVerb
from revisionist.engine.store import StoreError
from revisionist.engine.web import cabinet_api, held, server
from tests.test_fourth_cabinet_snapshot import board, lend, sitting
from tests.test_fourth_grammar import Table
from tests.test_fourth_grammar import table as plain_table
from tests.test_fourth_rounds import HOLD, question_log, until
from tests.test_posts import DAY, ILSE, KARA, seat
from tests.test_territory_model import CAMPAIGN
from tests.test_web import Web, web  # noqa: F401
from tests.test_web_realism import Realism, make_host, post
from tests.test_web_wake import begin, state_of

REFUSED = "That cannot be done now."


def bill_id(g: Table, person: EntityId) -> str:
    (item,) = board(g, person)["questions"]["items"]
    found: str = item["id"]
    return found


def send(g: Table, person: EntityId, **body: Any) -> dict[str, Any]:
    return cabinet_api.reply(g.store, g.state, seat(person), body)


def vote(g: Table, person: EntityId, rid: str = "r1", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "object_kind": "question",
        "object_id": bill_id(g, person),
        "verb": "vote",
        "params": {"choice": True},
        "request_id": rid,
    }
    return send(g, person, **{**body, **extra})


def acts(g: Table) -> list[Any]:
    return [e for e in g.store.read(CAMPAIGN) if e.kind == "political_act_filed"]


def test_an_act_on_the_board_is_sealed_for_the_next_round(tmp_path: Path) -> None:
    """Rule 1. Mutant: the act is filed for today's round."""
    g = sitting(tmp_path)
    out = vote(g, ILSE)
    assert not out["refused"], out
    day = g.today + timedelta(days=1)
    assert out["reply"] == f"Sealed for the round of {day.day} {day:%B %Y}."
    (filed,) = acts(g)
    assert filed.actor == seat(ILSE)
    act = filed.payload.act.request
    assert (act.verb, act.object_id, act.round, act.holder) == (
        ActVerb.VOTE,
        "army_bill",
        day,
        ILSE,
    )
    assert out["cabinet"] == board(g, ILSE)


def test_the_seat_is_the_session_s_never_the_body_s(tmp_path: Path) -> None:
    """Rule 1. Mutant: a seat, holder or round in the body is trusted."""
    g = sitting(tmp_path)
    forged = vote(
        g,
        ILSE,
        seat=str(seat(KARA)),
        holder=str(KARA),
        round=str(DAY + timedelta(days=30)),
    )
    assert not forged["refused"], forged
    (filed,) = acts(g)
    assert filed.actor == seat(ILSE)
    assert filed.payload.act.request.holder == ILSE
    assert filed.payload.act.request.round == g.today + timedelta(days=1)


def test_an_id_from_another_seat_s_board_is_unknown(tmp_path: Path) -> None:
    """Rule 4: ids are salted per seat. Mutant: the id is read without the seat."""
    g = sitting(tmp_path, lend(acts=[{"object": "question", "verbs": ["vote"]}]))
    out = vote(g, KARA, object_id=bill_id(g, ILSE))
    assert out == {**out, "reply": REFUSED, "refused": True}
    assert acts(g) == []
    assert not vote(g, KARA)["refused"]


def test_a_second_send_under_one_request_id_files_once_and_says_the_same(
    tmp_path: Path,
) -> None:
    """Rule 3. Mutant: the request id is not the act's key."""
    g = sitting(tmp_path)
    first, again = vote(g, ILSE), vote(g, ILSE)
    assert first["reply"] == again["reply"] and not again["refused"]
    assert len(acts(g)) == 1


def test_a_request_id_reused_with_other_params_refuses_with_no_side_effect(
    tmp_path: Path,
) -> None:
    """Rule 4. Mutant: a reused id files the new params, or answers the old receipt."""
    g = sitting(tmp_path)
    vote(g, ILSE)
    before = state_hash(g.state)
    out = vote(g, ILSE, params={"choice": False})
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    assert state_hash(g.state) == before


def test_a_retry_after_the_state_moved_returns_the_original_receipt(tmp_path: Path) -> None:
    """Rule 4. Mutant: the retry is checked again as a new act on the moved state."""
    g = sitting(tmp_path)
    first = vote(g, ILSE)
    g.tick()
    later = vote(g, ILSE)
    assert later["reply"] == first["reply"] and not later["refused"]
    assert len(acts(g)) == 1


def test_a_request_id_from_another_seat_is_another_request(tmp_path: Path) -> None:
    """Rule 4. Mutant: the receipt is looked up by request id alone."""
    g = sitting(tmp_path, lend(acts=[{"object": "question", "verbs": ["vote"]}]))
    vote(g, ILSE, rid="same")
    assert not vote(g, KARA, rid="same")["refused"]
    assert sorted(e.actor for e in acts(g)) == sorted([seat(ILSE), seat(KARA)])


BAD: tuple[dict[str, Any], ...] = (
    {"object_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
    {"object_kind": "person"},
    {"object_kind": None},
    {"verb": "decide"},
    {"verb": "launch"},
    {"verb": None},
    {"request_id": ""},
    {"request_id": "x" * 41},
    {"request_id": "a b"},
    {"request_id": 7},
    {"params": {"choice": "yes"}},
    {"params": {"choice": True, "cost": 1.5}},
    {"params": {"choice": True, "cost": math.nan}},
    {"params": {"choice": True, "cost": math.inf}},
    {"params": {"choice": True, "cost": True}},
    {"params": {"choice": True, "cost": -1}},
    {"params": {"choice": True, "day": "tomorrow"}},
    {"params": {"choice": True, "words": "w" * 301}},
    {"params": {"choice": True, "effective": "1900-01-01"}},
    {"params": []},
)


@pytest.mark.parametrize("bad", BAD, ids=[json.dumps(b)[:40] for b in BAD])
def test_every_malformed_or_unknown_request_is_refused_in_the_one_text(
    tmp_path: Path, bad: dict[str, Any]
) -> None:
    """Rule 4: unknown, unauthorized and malformed, non-finite and over-precise numbers
    included. Mutant: a refusal carries its own reason."""
    g = sitting(tmp_path)
    before = state_hash(g.state)
    out = vote(g, ILSE, **bad)
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    assert state_hash(g.state) == before


def test_an_unauthorized_act_is_refused_in_the_one_text(tmp_path: Path) -> None:
    """Rule 4: Kara sits on the council, but her remit holds no vote."""
    g = sitting(tmp_path)
    out = vote(g, KARA)
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    assert acts(g) == []


def test_an_expired_grant_is_refused_in_the_one_text(tmp_path: Path) -> None:
    """Rule 4. Mutant: a grant past its last day still lends its verb."""
    g = sitting(tmp_path, lend(acts=[{"object": "question", "verbs": ["vote"]}]))
    until(g, DAY + timedelta(days=8))
    out = vote(g, KARA)
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    assert acts(g) == []


def test_a_stale_append_is_refused_in_the_one_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 3: a store that moved under the append refuses, and nothing is filed.

    Mutant: ``StoreError`` escapes as a server error."""
    g = sitting(tmp_path)

    def raced(*_: Any) -> None:
        raise StoreError("the log moved")

    monkeypatch.setattr(g.store, "append_all", raced)
    out = vote(g, ILSE)
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    monkeypatch.undo()
    assert acts(g) == []


def test_the_route_is_refused_with_the_cabinet_off(tmp_path: Path) -> None:
    """Catch-up: with ``office_remits`` off the route files nothing and sends no board."""
    g = plain_table(tmp_path)
    out = send(
        g,
        ILSE,
        object_kind="question",
        object_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        verb="vote",
        params={"choice": True},
        request_id="r1",
    )
    assert out == {"reply": REFUSED, "refused": True, "cabinet": None}


def test_a_sealed_act_tells_another_seat_of_the_nation_nothing_before_its_round(
    tmp_path: Path,
) -> None:
    """Rule 5 and the same-nation twin: Kara's board and refusal read alike whether Ilse
    voted or not. Mutant: the choice is served to the nation."""
    quiet, voted = sitting(tmp_path / "quiet"), sitting(tmp_path / "voted")
    vote(voted, ILSE)
    assert board(quiet, KARA) == board(voted, KARA)
    assert vote(quiet, KARA) == vote(voted, KARA)
    view = project(voted.state, seat(KARA))
    assert "army_bill" not in json.dumps(board(voted, KARA))
    assert len(view.entities) == len(project(quiet.state, seat(KARA)).entities)


def test_two_acts_filed_either_way_round_alike(tmp_path: Path) -> None:
    """Rule 2: resolution is keyed on round, object and actor, never arrival.

    Mutant: the round resolves the acts in the order they were filed."""
    granted = lend(acts=[{"object": "question", "verbs": ["vote"]}])
    hold: dict[str, Any] = {"verb": "hold_back", "params": {}, "request_id": "h"}
    games, replies = [], []
    for name, first in (("ab", ILSE), ("ba", KARA)):
        g = sitting(tmp_path / name, granted)
        said = []
        for person in (first, KARA if first == ILSE else ILSE):
            if person == ILSE:
                said.append(vote(g, ILSE, **hold)["reply"])
            else:
                said.append(vote(g, KARA, params={"choice": False})["reply"])
        until(g, HOLD + timedelta(days=1))
        games.append(g)
        replies.append(sorted(said))
    ab, ba = games
    assert replies[0] == replies[1]
    assert state_hash(ab.state) == state_hash(ba.state)
    assert question_log(ab) == question_log(ba)


def test_the_act_is_registered_and_sealed_by_commit() -> None:
    """Rule 2. Mutant: the action is left out of ``SEALED_BY_COMMIT``."""
    assert cabinet_api.ACT in server.REALISM_ACTIONS
    assert cabinet_api.ACT in server.SEALED_BY_COMMIT


def test_a_held_act_files_when_the_next_wake_opens(tmp_path: Path) -> None:
    """Rule 2: an act held after the seat is done files through the held queue's filer."""
    g = sitting(tmp_path)
    body = {
        "object_kind": "question",
        "object_id": bill_id(g, ILSE),
        "verb": "vote",
        "params": {"choice": True},
        "request_id": "held",
    }
    args, label = cabinet_api.act_args(g.state, seat(ILSE), body)
    assert label == "Vote: The army bill"
    assert held.file_one(g.store, CAMPAIGN, seat(ILSE), cabinet_api.ACT, args) is None
    assert len(acts(g)) == 1
    assert held.file_one(g.store, CAMPAIGN, seat(ILSE), cabinet_api.ACT, args) is None
    assert len(acts(g)) == 1


def test_a_held_act_refused_when_it_files_says_the_one_text(tmp_path: Path) -> None:
    g = sitting(tmp_path, lend(acts=[{"object": "question", "verbs": ["vote"]}]))
    body = {
        "object_kind": "question",
        "object_id": bill_id(g, KARA),
        "verb": "vote",
        "params": {"choice": True},
        "request_id": "late",
    }
    args, _ = cabinet_api.act_args(g.state, seat(KARA), body)
    until(g, DAY + timedelta(days=8))
    assert held.file_one(g.store, CAMPAIGN, seat(KARA), cabinet_api.ACT, args) == REFUSED
    assert acts(g) == []


def logged(game: Realism) -> int:
    store = game.web.app.open()
    try:
        return len(list(store.read(game.campaign)))
    finally:
        store.close()


def fdr_seat(game: Realism) -> SeatId:
    return SeatId(derived_id(game.campaign, "seat", EntityId(game.ids["roosevelt"])))


@pytest.fixture
def cabinet(web: Web) -> tuple[Realism, Any]:  # noqa: F811
    game = Realism(web, "autumn-1941-cabinet")
    fdr = game.seat("frank", "roosevelt")
    game.seat("henry", "stimson")
    make_host(game, fdr)
    begin(game)
    return game, fdr


def test_the_route_answers_through_the_server_in_the_one_text(
    cabinet: tuple[Realism, Any],
) -> None:
    """Rule 1 over HTTP: an id the seat was never shown is refused in words, not an error,
    and the reply carries the seat's board."""
    _, fdr = cabinet
    status, out = post(
        fdr,
        cabinet_api.ACT,
        object_kind="question",
        object_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        verb="decide",
        params={"choice": True},
        request_id="r1",
    )
    assert status == 200, out
    assert (out["reply"], out["refused"]) == (REFUSED, True)
    assert out["cabinet"]["questions"]["available"]


def test_after_the_commit_the_act_is_held_for_the_next_wake(
    cabinet: tuple[Realism, Any],
) -> None:
    """Rule 2 over HTTP: an act sent after the seat is done is held, not filed, whatever
    the act. Mutant: the action is left out of ``SEALED_BY_COMMIT``."""
    game, fdr = cabinet
    status, out = post(fdr, "commit")
    assert status == 200 and not out["refused"], out
    before = logged(game)
    shown = cabinet_api.cabinet_snapshot(state_of(game), project(state_of(game), fdr_seat(game)))
    assert shown is not None
    status, out = post(
        fdr,
        cabinet_api.ACT,
        object_kind="question",
        object_id=shown["questions"]["items"][0]["id"],
        verb="vote",
        params={"choice": True},
        request_id="r1",
    )
    assert status == 200, out
    assert out["reply"] == "Held for the next wake." and "held" in out, out
    assert logged(game) == before


def test_over_http_the_seat_is_the_session_s_never_the_body_s(
    cabinet: tuple[Realism, Any],
) -> None:
    """Rule 1 over HTTP: a seat named in the body is ignored; the act and the board sent
    back are the session seat's. Mutant: the route reads the seat from the body."""
    game, fdr = cabinet
    me = fdr_seat(game)
    other = SeatId(derived_id(game.campaign, "seat", EntityId(game.ids["stimson"])))
    mine = cabinet_api.cabinet_snapshot(state_of(game), project(state_of(game), me))
    theirs = cabinet_api.cabinet_snapshot(state_of(game), project(state_of(game), other))
    assert mine is not None and mine != theirs
    status, out = post(
        fdr,
        cabinet_api.ACT,
        seat=str(other),
        object_kind="question",
        object_id=mine["questions"]["items"][0]["id"],
        verb="vote",
        params={"choice": True},
        request_id="r1",
    )
    assert status == 200, out
    assert out["cabinet"] == json.loads(json.dumps(mine))


@pytest.mark.parametrize("key", server.OFFERED)
def test_each_offered_world_starts_a_game(web: Web, key: str) -> None:  # noqa: F811
    """Rule 6: a host creates one game from each offered key; the shipped world stays first,
    and a date with no world named still starts it."""
    assert server.OFFERED[:2] == ("autumn-1941", "autumn-1941-cabinet")
    client, _ = web.signed_up("ada")
    status, out = client.call("/api/new/worlds", {})
    assert status == 200 and [w["key"] for w in out["worlds"]] == list(server.OFFERED)
    status, out = client.call("/api/new/start", {"date": "1941-09-01", "world": key})
    assert status == 200 and not out["refused"], out
    status, out = client.call("/api/new/opening", {})
    assert status == 200 and out["world"] == key, out


def test_a_date_with_no_world_named_starts_the_shipped_world(web: Web) -> None:  # noqa: F811
    client, _ = web.signed_up("ada")
    status, out = client.call("/api/new/start", {"date": "1941-09-01"})
    assert status == 200 and not out["refused"], out
    assert client.call("/api/new/opening", {})[1]["world"] == "autumn-1941"
