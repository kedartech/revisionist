"""The second season from the web: only the host of an ended game opens its one
successor, once, and each player's preview of it is drawn from the successor alone.

A real server over Postgres, driven over HTTP (``tests.test_web``). The government
table is started ready-made, played by two accounts and ended; no model is called.
"""

import json
import threading
from datetime import timedelta
from typing import Any

import psycopg
import pytest

from revisionist.core.ids import CampaignId
from revisionist.engine import campaign as cmp
from revisionist.engine import interlude, season, season_carry
from revisionist.engine.store import load_state
from revisionist.engine.web import season_api
from revisionist.engine.web.accounts import WebSeats
from revisionist.engine.web.handlers import JOINED_ZERO
from tests.test_web import Client, Web, web  # noqa: F401

SOURCE = "autumn-1941-cabinet"
SUCCESSOR = "autumn-1941-cabinet-winter"
ROOSEVELT = "Franklin D. Roosevelt"
STIMSON = "Henry L. Stimson"


def new(client: Client, action: str, /, **body: Any) -> dict[str, Any]:
    status, out = client.call(f"/api/new/{action}", body)
    assert status == 200, out
    return dict(out)


def sequel(client: Client, game: str) -> tuple[int, dict[str, Any]]:
    status, out = client.call("/api/game/sequel", {"game": game})
    return status, out if isinstance(out, dict) else {"raw": out}


@pytest.fixture
def table(web: Web) -> Web:  # noqa: F811
    web.app.spawn = lambda run: run()
    return web


def played(web: Web) -> tuple[Client, Client, CampaignId]:  # noqa: F811
    """The host plays Roosevelt and the guest Stimson; the season ends."""
    host, _ = web.signed_up("hostess")
    assert not new(host, "ready", world=SOURCE)["refused"]
    assert new(host, "pick", name=ROOSEVELT)["reply"] == f"You are {ROOSEVELT}."
    code = new(host, "invite")["code"]
    guest, _ = web.signed_up("guest")
    assert guest.seat("join", code=code) == JOINED_ZERO
    assert new(guest, "pick", name=STIMSON)["reply"] == f"You are {STIMSON}."
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    store = cmp.open_store(web.db.app_dsn)
    try:
        season.end_season(store, cid)
    finally:
        store.close()  # type: ignore[attr-defined]
    return host, guest, cid


def successors(web: Web, source: CampaignId) -> list[str]:  # noqa: F811
    with psycopg.connect(web.db.app_dsn) as conn:
        rows = conn.execute(
            "SELECT campaign_id FROM events WHERE seq = 0 AND campaign_id <> %s", (source,)
        ).fetchall()
    return sorted(str(r[0]) for r in rows)


def hosts(web: Web, campaign: str) -> list[str]:  # noqa: F811
    with psycopg.connect(web.db.app_dsn) as conn:
        rows = conn.execute(
            "SELECT account_id FROM web_hosts WHERE campaign_id = %s", (campaign,)
        ).fetchall()
    return [str(r[0]) for r in rows]


# --- who may open it ----------------------------------------------------------------------


def test_the_host_opens_the_one_successor(table: Web) -> None:
    host, _, cid = played(table)
    status, out = sequel(host, cid)
    assert status == 200 and not out["refused"], out
    to = season_carry.successor_id(cid, SUCCESSOR)
    assert out == {
        "reply": season_api.OPENED,
        "refused": False,
        "game": to,
        "next": season_api.NEXT,
    }
    assert successors(table, cid) == [to]
    assert host.me()["game"]["id"] == to


def test_asking_again_returns_the_same_successor(table: Web) -> None:
    host, _, cid = played(table)
    _, first = sequel(host, cid)
    _, again = sequel(host, cid)
    assert again == first
    assert successors(table, cid) == [first["game"]]


def test_a_player_who_is_not_the_host_cannot_open_it(table: Web) -> None:
    _, guest, cid = played(table)
    status, out = sequel(guest, cid)
    assert status == 200 and out["refused"] and "host" in out["reply"]
    assert successors(table, cid) == []


def test_a_player_who_has_left_cannot_open_it(table: Web) -> None:
    """The guest leaves before the end; the game is not theirs to continue."""
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world=SOURCE)["refused"]
    new(host, "pick", name=ROOSEVELT)
    code = new(host, "invite")["code"]
    guest, _ = table.signed_up("guest")
    guest.seat("join", code=code)
    new(guest, "pick", name=STIMSON)
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    status, out = guest.call("/api/game/leave", {})
    assert status == 200 and not out["refused"], out
    store = cmp.open_store(table.db.app_dsn)
    try:
        season.end_season(store, cid)
    finally:
        store.close()  # type: ignore[attr-defined]
    _, out = sequel(guest, cid)
    assert out["refused"]
    assert successors(table, cid) == []


def test_an_account_with_no_seat_cannot_name_any_game(table: Web) -> None:
    """Mutant: trust the game the body names, and a stranger opens a successor."""
    _, _, cid = played(table)
    stranger, _ = table.signed_up("stranger")
    _, out = sequel(stranger, cid)
    assert out["refused"]
    assert successors(table, cid) == []


def test_the_host_cannot_name_a_game_it_did_not_host(table: Web) -> None:
    host, _, cid = played(table)
    with psycopg.connect(table.db.app_dsn) as conn:
        conn.execute("DELETE FROM web_hosts WHERE campaign_id = %s", (cid,))
    _, out = sequel(host, cid)
    assert out["refused"] and "host" in out["reply"]
    assert successors(table, cid) == []


def test_a_season_still_in_play_has_no_successor(table: Web) -> None:
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world=SOURCE)["refused"]
    new(host, "pick", name=ROOSEVELT)
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    _, out = sequel(host, cid)
    assert out["refused"] and out["reply"] == "The season has not ended yet."
    assert successors(table, cid) == []


def test_a_world_with_no_next_season_offers_none(table: Web) -> None:
    """Catch-up: an ended game whose world declares no successor gets no sequel."""
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world="autumn-1941")["refused"]
    new(host, "pick", name=ROOSEVELT)
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    store = cmp.open_store(table.db.app_dsn)
    try:
        season.end_season(store, cid)
    finally:
        store.close()  # type: ignore[attr-defined]
    _, out = sequel(host, cid)
    assert out["refused"]
    assert successors(table, cid) == []


def test_two_requests_at_once_make_one_successor(table: Web) -> None:
    host, _, cid = played(table)
    other = table.client()
    other.cookie = host.cookie
    start = threading.Barrier(2)
    outs: list[dict[str, Any]] = []

    def ask(client: Client) -> None:
        start.wait()
        outs.append(sequel(client, cid)[1])

    threads = [threading.Thread(target=ask, args=(c,)) for c in (host, other)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(outs) == 2
    assert all(not o["refused"] for o in outs), outs
    assert outs[0]["game"] == outs[1]["game"]
    assert successors(table, cid) == [outs[0]["game"]]
    assert len(hosts(table, outs[0]["game"])) == 1


def test_a_failure_between_the_log_and_the_host_leaves_nothing_half_made(
    table: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    host, _, cid = played(table)
    real = WebSeats.start

    def broken(self: WebSeats, *args: Any, **kwargs: Any) -> None:
        raise RuntimeError("forced: the host record cannot be written")

    monkeypatch.setattr(WebSeats, "start", broken)
    status, _ = sequel(host, cid)
    assert status == 500
    assert successors(table, cid) == []
    assert hosts(table, season_carry.successor_id(cid, SUCCESSOR)) == []
    monkeypatch.setattr(WebSeats, "start", real)
    _, out = sequel(host, cid)
    assert not out["refused"], out
    assert successors(table, cid) == [out["game"]]


def test_the_source_season_is_not_written(table: Web) -> None:
    host, _, cid = played(table)
    store = cmp.open_store(table.db.app_dsn)
    try:
        before = len(list(store.read(cid)))
    finally:
        store.close()  # type: ignore[attr-defined]
    sequel(host, cid)
    store = cmp.open_store(table.db.app_dsn)
    try:
        assert len(list(store.read(cid))) == before
    finally:
        store.close()  # type: ignore[attr-defined]


# --- the preview and the claims -----------------------------------------------------------


def opened(web: Web) -> tuple[Client, Client, CampaignId, str]:  # noqa: F811
    """The host opens the successor and invites the guest into it."""
    host, guest, cid = played(web)
    _, out = sequel(host, cid)
    assert not out["refused"], out
    code = new(host, "invite")["code"]
    assert guest.seat("join", code=code) == JOINED_ZERO
    return host, guest, cid, out["game"]


def test_no_one_is_claimed_for_them(table: Web) -> None:
    _, _, _, to = opened(table)
    store = cmp.open_store(table.db.app_dsn)
    try:
        assert load_state(store, CampaignId(to)).seats == {}
    finally:
        store.close()  # type: ignore[attr-defined]


def test_the_preview_is_the_successor_s_and_names_the_seat_s_own_person(table: Web) -> None:
    """Mutant: build the preview from the ended season's reveal, and its hidden aims show."""
    host, guest, cid, to = opened(table)
    store = cmp.open_store(table.db.app_dsn)
    try:
        carry = load_state(store, cid).carry
        cont = interlude.load(interlude.path(SOURCE))
        succ = load_state(store, CampaignId(to))
    finally:
        store.close()  # type: ignore[attr-defined]
    assert carry is not None
    texts = interlude.opening(cont, carry)
    for client, person, other in ((host, ROOSEVELT, "roosevelt"), (guest, STIMSON, "hull")):
        out = new(client, "opening")
        assert out["opening"]["nations"], out
        preview = out["sequel"]
        assert preview["text"] == texts[interlude.PUBLIC_SCOPE]
        assert preview["held_for_you"] == person
        assert texts.get(other, "\0") not in json.dumps(out)
    reveal_status, revealed = host.call("/api/game/reveal", {"game": cid})
    assert reveal_status == 200
    hidden = {json.dumps(v) for k, v in revealed.items() if k not in ("reply", "refused")}
    blob = json.dumps(new(guest, "opening"))
    assert not any(h in blob for h in hidden if len(h) > 40)
    assert succ.continued_from == cid


def test_a_first_season_has_no_sequel_preview(table: Web) -> None:
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world=SOURCE)["refused"]
    assert "sequel" not in new(host, "opening")


def test_a_person_waits_for_last_season_s_player_until_the_deadline(table: Web) -> None:
    host, guest, _, _ = opened(table)
    out = new(guest, "pick", name=ROOSEVELT)
    assert out["refused"] and "held" in out["reply"], out
    assert new(host, "pick", name=ROOSEVELT)["reply"] == f"You are {ROOSEVELT}."
    assert new(guest, "pick", name=STIMSON)["reply"] == f"You are {STIMSON}."


def test_after_the_deadline_the_claims_go_in_order(table: Web) -> None:
    _, guest, _, _ = opened(table)
    table.game.clock.now += timedelta(hours=season_api.CLAIM_HOURS)
    assert new(guest, "pick", name=ROOSEVELT)["reply"] == f"You are {ROOSEVELT}."


def test_a_person_s_last_player_claiming_another_frees_them(table: Web) -> None:
    host, guest, _, _ = opened(table)
    assert new(host, "pick", name="Cordell Hull")["reply"] == "You are Cordell Hull."
    assert new(guest, "pick", name=ROOSEVELT)["reply"] == f"You are {ROOSEVELT}."


# --- the ended-game row and the route back ------------------------------------------------


def ended(web: Web) -> tuple[Client, Client, CampaignId]:  # noqa: F811
    """The season ends, then the host ends the game: both seats move to ``finished``."""
    host, guest, cid = played(web)
    status, out = host.call("/api/game/end", {})
    assert status == 200 and not out["refused"], out
    return host, guest, cid


def row(client: Client, game: str) -> dict[str, Any]:
    rows = [f for f in client.me()["finished"] if f["id"] == game]
    assert len(rows) == 1, rows
    return dict(rows[0])


def test_only_the_host_s_ended_row_offers_the_next_season(table: Web) -> None:
    """Mutant: drop the host check, and the guest's row offers it too."""
    host, guest, cid = ended(table)
    assert row(host, cid)["sequel"] is True
    assert "sequel" not in row(guest, cid)


def test_the_offer_is_gone_once_the_successor_is_open(table: Web) -> None:
    """Mutant: keep offering after the one successor exists."""
    host, _, cid = ended(table)
    _, out = sequel(host, cid)
    assert not out["refused"], out
    assert "sequel" not in row(host, cid)


def test_a_game_ended_before_its_season_did_offers_none(table: Web) -> None:
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world=SOURCE)["refused"]
    new(host, "pick", name=ROOSEVELT)
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    assert not host.call("/api/game/end", {})[1]["refused"]
    assert row(host, cid) == {"id": cid, "name": row(host, cid)["name"]}


def test_a_world_with_no_next_season_keeps_its_row_as_it_was(table: Web) -> None:
    host, _ = table.signed_up("hostess")
    assert not new(host, "ready", world="autumn-1941")["refused"]
    new(host, "pick", name=ROOSEVELT)
    assert not new(host, "begin")["refused"]
    cid = CampaignId(host.me()["game"]["id"])
    store = cmp.open_store(table.db.app_dsn)
    try:
        season.end_season(store, cid)
    finally:
        store.close()  # type: ignore[attr-defined]
    assert not host.call("/api/game/end", {})[1]["refused"]
    assert sorted(row(host, cid)) == ["id", "name"]


def test_the_preview_links_back_only_for_last_season_s_players(table: Web) -> None:
    """Mutant: name the source to anyone in the successor, and a newcomer learns it."""
    host, guest, cid = ended(table)
    assert not sequel(host, cid)[1]["refused"]
    code = new(host, "invite")["code"]
    assert guest.seat("join", code=code) == JOINED_ZERO
    back = {"id": cid, "name": row(host, cid)["name"]}
    assert new(host, "opening")["sequel"]["source"] == back
    assert new(guest, "opening")["sequel"]["source"] == back
    newcomer, _ = table.signed_up("newcomer")
    assert newcomer.seat("join", code=new(host, "invite")["code"]) == JOINED_ZERO
    preview = new(newcomer, "opening")["sequel"]
    assert "source" not in preview and preview["held_for_you"] is None
    assert cid not in json.dumps(new(newcomer, "opening"))


def test_each_claimed_seat_gets_its_own_opening(table: Web) -> None:
    host, guest, _, to = opened(table)
    new(host, "pick", name=ROOSEVELT)
    new(guest, "pick", name=STIMSON)
    store = cmp.open_store(table.db.app_dsn)
    try:
        notes = [e for e in store.read(CampaignId(to)) if e.payload.kind == "narration_written"]
    finally:
        store.close()  # type: ignore[attr-defined]
    assert len(notes) == 2
