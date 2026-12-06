"""The second season from the web: the host of an ended game opens its one successor,
and the table's claims and preview in it.

Only the account that started the source game from the web (``web_hosts``) may open
its successor, and only once: the successor's id comes from the source and its
continuation, the event append and the host record land in one transaction, and a
second or simultaneous request returns the same game. No one is claimed for them.

In the successor, a person waits for the account that played them last season until
``CLAIM_HOURS`` after it opened, unless that account has claimed someone else; then the
claims go first come, first served. The preview is the successor's own public opening
and the name of the person the caller played last season, nothing the season before
revealed.
"""

from datetime import datetime, timedelta
from typing import Any

from psycopg import errors

from revisionist.core.ids import CampaignId, SeatId
from revisionist.core.state import State
from revisionist.engine import interlude, season_carry
from revisionist.engine.ids import new_id
from revisionist.engine.pg_store import PostgresEventStore
from revisionist.engine.scheduler import campaign_name
from revisionist.engine.store import StoreError, load_state
from revisionist.engine.web.accounts import WebSeats
from revisionist.engine.web.dossiers import world_key

CLAIM_HOURS = 48
"""How long a person waits for the account that played them in the season before."""
OPENED = "The next season is open. Invite the table, then choose who you will play."
NEXT = "/api/new/opening"
"""Where the host goes next: the successor's Session Zero."""
NOT_HOST = "Only the host can do that."
HELD = "That person is held for the one who played them last season, until the claims open."


def _refused(reply: str) -> dict[str, Any]:
    return {"reply": reply, "refused": True}


def _receipt(to: CampaignId) -> dict[str, Any]:
    return {"reply": OPENED, "refused": False, "game": to, "next": NEXT}


def create(
    store: PostgresEventStore, account_id: str, source: CampaignId, now: datetime
) -> dict[str, Any]:
    """Open the successor of ``source`` for its host. The host check reads the source
    game's own host record, never who the caller says it is."""
    seats = WebSeats(store.conn)
    if not source or seats.host(source) != account_id:
        return _refused(NOT_HOST)
    try:
        with store.conn.transaction():
            to = interlude.create(store, source)
            if seats.host(to) is None:
                seats.start(to, SeatId(new_id()), account_id, at=now)
    except interlude.InterludeError as e:
        return _refused(str(e))
    except (StoreError, errors.UniqueViolation):
        # A simultaneous request made it first; asked again, create writes nothing.
        to = interlude.create(store, source)
    if seats.host(to) != account_id:
        return _refused(NOT_HOST)
    return _receipt(to)


def offer(store: PostgresEventStore, account_id: str, source: CampaignId) -> dict[str, bool]:
    """``{"sequel": True}`` for an ended game's row when ``account_id`` is its host and may
    open its one successor now: the season ended with a carry, its world names a next
    season, and none is open yet. Otherwise empty, and the row stays as it was."""
    seats = WebSeats(store.conn)
    if seats.host(source) != account_id:
        return {}
    name = world_key(store.read(source))
    successor = interlude.successors().get(name) if name else None
    if successor is None or seats.host(season_carry.successor_id(source, successor)):
        return {}
    if load_state(store, source).carry is None:
        return {}
    return {"sequel": True}


def _last_season(store: PostgresEventStore, state: State) -> dict[str, str]:
    """Each person's name and the account that played them in the season before, from
    the web; empty for a first season."""
    if state.continued_from is None:
        return {}
    before = load_state(store, state.continued_from)
    played = WebSeats(store.conn).played_by(state.continued_from)
    out: dict[str, str] = {}
    for seat_id, seat in before.seats.items():
        account = played.get(seat_id)
        entity = before.entities.get(seat.embodies)
        if account is not None and entity is not None:
            out[entity.name] = account
    return out


def held(
    store: PostgresEventStore, state: State, seat: SeatId, name: str, now: datetime
) -> str | None:
    """The refusal when ``name`` waits for another account, else None."""
    wanted = name.strip().casefold()
    holder = next(
        (a for n, a in _last_season(store, state).items() if n.casefold() == wanted), None
    )
    if holder is None:
        return None
    seats = WebSeats(store.conn)
    accounts = seats.accounts(state.campaign_id)
    if accounts.get(seat) == holder:
        return None
    opened = seats.started(state.campaign_id)
    if opened is None or now >= opened + timedelta(hours=CLAIM_HOURS):
        return None
    if any(a == holder and s in state.seats for s, a in accounts.items()):
        return None  # they took someone else
    return HELD


def preview(store: PostgresEventStore, state: State, seat: SeatId) -> dict[str, Any] | None:
    """The successor's public opening and who the caller played last season, with the
    ended game (``source``: id and name) for its reveal when the caller played in it;
    None for a first season."""
    source = state.continued_from
    if source is None:
        return None
    before = load_state(store, source)
    name = world_key(store.read(source))
    if before.carry is None or name is None:
        return None
    texts = interlude.opening(interlude.load(interlude.path(name)), before.carry)
    me = WebSeats(store.conn).accounts(state.campaign_id).get(seat)
    mine = next((n for n, a in _last_season(store, state).items() if me and a == me), None)
    out: dict[str, Any] = {"text": texts.get(interlude.PUBLIC_SCOPE, ""), "held_for_you": mine}
    if mine is not None:
        out["source"] = {"id": source, "name": campaign_name(store, source)}
    return out


def claimed(store: PostgresEventStore, state: State) -> int:
    """Write each newly claimed seat's own opening in a second season."""
    if state.continued_from is None:
        return 0
    return interlude.write_openings(store, state.campaign_id)


__all__ = [
    "CLAIM_HOURS",
    "HELD",
    "NEXT",
    "NOT_HOST",
    "OPENED",
    "claimed",
    "create",
    "held",
    "offer",
    "preview",
]
