"""The web client's HTTP server: the static client in ``web/`` and a JSON API.

Stdlib ``http.server``, one thread per request; every request opens its own store
connection, as the Discord bot's calls do. Bind it to a private address (the
tailnet): it speaks plain HTTP.

Every seat command goes through ``WebHandlers``, the Discord bot's own command
code, so the web and Discord replies cannot drift. Reads go through
``snapshot.seat_snapshot``, which is built from the seat's own view and scanned
for hidden canaries before it is sent.
"""

import json
import logging
import mimetypes
import threading
from collections.abc import Callable
from datetime import date, datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from revisionist.core.ids import CampaignId, DocumentId, EntityId, OrderId, SeatId
from revisionist.core.ontology import EntityKind, Persona, Phase
from revisionist.core.project import project
from revisionist.core.realism.agenda import Ask
from revisionist.core.realism.card import ChannelKind
from revisionist.core.realism.pipeline import Order, OrderStatus, StepAction
from revisionist.core.realism.pipelines import held_due, step_allowed, waiting_on_human
from revisionist.core.state import State
from revisionist.engine import (
    aide,
    aide_help,
    build,
    cast,
    counsel,
    directive,
    maps,
    notice,
    odds,
    orders_reader,
    realism_tick,
    session_zero,
    withdraw,
)
from revisionist.engine import campaign as cmp
from revisionist.engine import scheduler as sch
from revisionist.engine import wake as wk
from revisionist.engine.discord import handlers as dh
from revisionist.engine.discord.tables import Invites, Link, SeatLinks
from revisionist.engine.ids import new_id
from revisionist.engine.llm import Transport, TransportError
from revisionist.engine.pg_store import PostgresEventStore
from revisionist.engine.pitch import PITCH_MAX, PendingCard, PitchError, read_pitch
from revisionist.engine.store import load_state
from revisionist.engine.tick import NotInPlayError
from revisionist.engine.web import accounts as web_accounts
from revisionist.engine.web import (
    agenda_api,
    agreements_api,
    battles_api,
    cabinet_api,
    catchup_api,
    conferences_api,
    court,
    destinations,
    dossiers,
    guard,
    home_api,
    limits,
    locks_api,
    map_api,
    new_game_api,
    reach_groups,
    realism_snapshot,
    record_api,
    reports,
    results,
    reveal,
    season_api,
    snapshot,
    stakes,
    wake_api,
    worker,
)
from revisionist.engine.web import (
    held as held_orders,
)
from revisionist.engine.web import realism_api as api
from revisionist.engine.web.accounts import (
    SESSION_DAYS,
    Account,
    AccountError,
    Accounts,
    WebSeats,
)
from revisionist.engine.web.handlers import NOT_LINKED, WebHandlers

log = logging.getLogger("revisionist.web")

COOKIE = guard.COOKIE
READY = ("autumn-1941", "engine-v2-slice-1941", "autumn-1941-cabinet")
"""[proposed] The ready-made realism worlds a web account may start."""
OFFERED = ("autumn-1941", "autumn-1941-cabinet")
"""[proposed] Those the new-game screen lists: the slice is started by name only."""
MODEL_DOWN = "The model cannot be reached just now. Try again in a minute."
BUSY = "The game is busy with another change. Try again in a moment."
HELP_KEPT = 40
"""Lines of each seat's talk with its aide kept in memory [proposed]."""
SEALED_BY_COMMIT = frozenset(
    {
        "lever",
        "sign",
        "option",
        "file",
        "step",
        "answer",
        "battle",
        "contingency",
        "agreement-publish",
        "conference-call",
        "conference-vote",
        "ask",
        "offer",
        "move",
        "office-vote",
        "send-anyway",
        "cabinet-act",
    }
)
"""Actions that file or change an order, or answer another seat's request: held for the
next wake once the seat has committed this one, or while it is closing."""
SEALED = "Your orders for this wake are sealed. They go out when the wake closes."
"""The refusal when an order cannot be held (no ``web_held_orders`` table yet)."""
GAME_ACTIONS = ("pause", "resume", "end", "leave", "wake-hours", "handover-list", "handover")
HOST_ONLY: dict[str, dict[str, Any]] = {
    "handover-list": {"leaders": []},
    "handover": {"code": None, "from_wake": None},
}
"""The rest of a host-only action's reply shape, when someone else asks."""
GAME_OPEN = ("reveal", "notice-address", "sequel")
"""Game-menu actions for any signed-in account, with a seat in a game in play or not.
``sequel`` checks the named game's own host record."""
NEW_GAME_ACTIONS = (
    "worlds",
    "timeline",
    "figures",
    "ready",
    "pitch",
    "cast",
    "start",
    "pick",
    "unpick",
    "style",
    "invite",
    "begin",
    "opening",
)
"""Every ``/api/new/<action>``: ``App.new_game`` answers any other as no such call."""
REALISM_ACTIONS = (
    "catchup",
    "map",
    "check",
    "odds",
    "read",
    "flag",
    "lever",
    "directive",
    "sign",
    "aide",
    "consult",
    "help",
    "step",
    "advance",
    "commit",
    "close",
    "style",
    "option",
    "answer",
    "order",
    "agreement-offer",
    "file",
    "withdraw",
    "ask",
    "battle",
    "contingency",
    "agreement-publish",
    "move",
    "conference-call",
    "conference-vote",
    "report",
    "reports",
    "report-mark",
    "aim-check",
    "aim-set",
    "offer",
    "office-vote",
    "send-anyway",
    "cabinet-act",
)
"""Every ``/api/realism/<action>``: ``App.realism`` answers any other as no such call."""


def model_down(exc: TransportError) -> str:
    """What the player is told when a model call fails, by what failed. Logged in full."""
    log.warning("model call failed: %s", exc)
    why = str(exc)
    if "budget" in why:
        return "The model ran past its spending limit for this step. Try again."
    if "timed out" in why:
        return "The model took too long to answer. Try again."
    if "limit" in why:
        return "The model is at its usage limit just now. Try again in a few minutes."
    return MODEL_DOWN


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class App:
    """What every request needs: the database, the model transport, a clock."""

    def __init__(
        self,
        dsn: str,
        static: Path,
        *,
        transport_factory: Callable[[], Transport],
        clock: Callable[[], datetime],
        briefings: Path,
        secure_cookie: bool = False,
        offline_prose: bool = False,
        template_aide: bool = False,
    ) -> None:
        map_api.mark_secret()  # Refuse to start before serving any unprotected seat keys.
        self.dsn = dsn
        self.static = static.resolve()
        self.clock = clock
        self.secure_cookie = secure_cookie
        self.offline_prose = offline_prose
        self.template_aide = template_aide
        """The aide's brief and help desk from templates while prose keeps the transport."""
        self.transport_factory = transport_factory
        self.briefings = briefings
        self.handlers = WebHandlers(
            dsn, transport_factory=transport_factory, clock=clock, briefings=briefings
        )
        self.signin = limits.SigninThrottle(self.open, self.clock)
        self._lock = threading.Lock()
        self._briefs: dict[tuple[CampaignId, SeatId], tuple[int, dict[str, Any]]] = {}
        """Each seat's aide brief and the wake (``state.tick``) it was read at: one model
        call per seat per wake. Lost on a restart, which only means one more call."""
        self._pitches: dict[str, PendingCard] = {}
        """The setting card each account is choosing a start point from. Lost on a
        restart, which only means reading the pitch again."""
        self._help: dict[tuple[CampaignId, SeatId], list[dict[str, str]]] = {}
        """Each seat's talk with its aide's help desk, oldest first. Lost on a restart."""
        self._readings: dict[tuple[CampaignId, SeatId], orders_reader.Reading] = {}
        """Each seat's latest order reading, until it is signed. Lost on a restart, which
        only means reading it again."""
        self.odds = odds.Service()
        """The odds work for the whole server (ODS): a fixed pool, a bounded queue, a cache
        for the wake and a per-seat limit. Lost on a restart, which only means computing
        again."""
        self.spawn: Callable[[Callable[[], None]], None] = lambda run: threading.Thread(
            target=run, daemon=True
        ).start()

    def open(self) -> PostgresEventStore:
        store = cmp.open_store(self.dsn)
        assert isinstance(store, PostgresEventStore)
        return store

    def limited(
        self, store: PostgresEventStore, account: Account, action: str
    ) -> dict[str, Any] | None:
        """The limits' refusal of one action, as the reply to send, or None. The game is not
        looked up yet, so no campaign is named."""
        refusal = limits.check(store, account.account_id, None, action, self.clock())
        return refusal.reply() if isinstance(refusal, limits.Refusal) else None

    # --- reads -----------------------------------------------------------------

    def state_for(self, account: Account) -> dict[str, Any]:
        """The signed-in account's home: its game, its seat and what the seat sees."""
        store = self.open()
        try:
            now = self.clock()
            out: dict[str, Any] = {
                "account": {
                    "handle": account.handle,
                    "codes_left": Accounts(store.conn).codes_left(account.account_id),
                },
                "game": None,
                "live": [],
                "finished": [
                    {"id": s.campaign_id, "name": sch.campaign_name(store, s.campaign_id)}
                    | season_api.offer(store, account.account_id, s.campaign_id)
                    for s in WebSeats(store.conn).finished_for(account.account_id)
                ],
            }
            live = sch.live_campaigns(store, now)
            out["live"] = [{"id": c, "name": sch.campaign_name(store, c)} for c in live]
            link = self.handlers._game_of(store, account.account_id, "report")
            if isinstance(link, str):
                return out
            state = load_state(store, link.campaign_id)
            game = snapshot.campaign_info(store, state)
            game |= snapshot.schedule_info(store, link.campaign_id, now)
            game["live"] = link.campaign_id in live
            seat_view = snapshot.seat_snapshot(store, state, link.seat_id)
            game["ruleset"] = state.ruleset
            if state.ruleset == "realism":
                seats = WebSeats(store.conn)
                game["host"] = seats.host(link.campaign_id) == account.account_id
                game["waiting"] = sum(
                    1 for s in seats.for_campaign(link.campaign_id) if s.seat_id not in state.seats
                )
            if (
                state.ruleset == "realism"
                and state.phase is Phase.PLAY
                and link.seat_id in state.seats
            ):
                wake_at = None if game["paused"] else game["next_tick_at"]
                log_now = list(store.read(link.campaign_id))
                game["withdrawable"] = withdraw.withdrawable(
                    state,
                    log_now,
                    link.seat_id,
                    sealed=held_orders.closing(store, link.campaign_id)
                    or wk.joining(state, link.seat_id),
                )
                seat_view["realism"] = realism_snapshot.seat_realism(
                    state,
                    link.seat_id,
                    realism_snapshot.read_ids(log_now, link.seat_id),
                    realism_snapshot.flagged_ids(log_now, link.seat_id),
                    wake_at,
                    destinations.place_keys(state, log_now),
                    game["withdrawable"],
                    held_orders.held_battles(store, link.campaign_id, link.seat_id),
                    odds.ended(self.odds, state, link.seat_id, log_now),
                    log_now,
                )
                seat_view["realism"]["counsel"] = realism_snapshot.counsel_lines(
                    project(state, link.seat_id), log_now, link.seat_id
                )
                seat_view["realism"]["wake_tick"] = state.tick
                seat_view["realism"]["wake"] = wake_api.wake_header(
                    state, link.seat_id, host=game["host"]
                )
                seat_view["realism"]["agenda"] = agenda_api.agenda(state, link.seat_id, log_now)
                seat_view["realism"]["results"] = results.results(state, link.seat_id)
                seat_view["realism"]["reach"] = reach_groups.reach(state, link.seat_id)
                seat_view["realism"]["stakes"] = stakes.seat_stakes(state, link.seat_id, log_now)
                seat_view["realism"]["court"] = court.seat_court(state, link.seat_id)
                seat_view["realism"]["style"] = agenda_api.seat_style(state, link.seat_id)
                seat_view["realism"]["brief"] = self._brief_for(
                    link.campaign_id, link.seat_id, state.tick
                )
                seat_view["realism"]["help"] = self._help_thread(link.campaign_id, link.seat_id)
                seat_view["realism"]["record"] = record_api.record_block(
                    state, log_now, link.seat_id
                )
                seat_view["realism"]["setting"] = dossiers.setting(state, log_now)
                own = state.seats[link.seat_id].embodies
                seat_view["realism"]["dossier"] = dossiers.for_people(state, log_now).get(
                    own, dossiers.empty_dossier()
                ) | {"opening_paragraphs": dossiers.opening_for(state, log_now, own)}
                now_open = state.wake.number if state.wake and not state.wake.closed else None
                game["held"] = held_orders.listing(store, link.campaign_id, link.seat_id, now_open)
            out["game"] = game | {"view": seat_view}
            return snapshot.checked(state, link.seat_id, out)
        finally:
            store.close()

    # --- realism actions -------------------------------------------------------

    def realism(self, account: Account, action: str, body: dict[str, Any]) -> dict[str, Any]:
        """One ``/api/realism/<action>``. A refusal is a reply, not an error."""
        store = self.open()
        try:
            checked = limits.check(
                store, account.account_id, None, f"realism/{action}", self.clock()
            )
            if isinstance(checked, limits.Refusal):
                return checked.reply()
            templated = isinstance(checked, limits.TemplateMode)
            link = self.handlers._game_of(store, account.account_id, "status")
            if isinstance(link, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, link)
            state = load_state(store, link.campaign_id)
            if state.ruleset != "realism":
                raise ApiError(HTTPStatus.BAD_REQUEST, "This game does not use the realism rules.")
            if state.phase is not Phase.PLAY or link.seat_id not in state.seats:
                raise ApiError(HTTPStatus.BAD_REQUEST, "The game is not in play yet.")
            seat, cid = link.seat_id, link.campaign_id
            wake = state.wake
            later = (
                action in SEALED_BY_COMMIT
                and wake is not None
                and (
                    (not wake.closed and seat in wake.committed)
                    or held_orders.closing(store, cid)
                    or wk.joining(state, seat)
                )
            )
            if action not in REALISM_ACTIONS:
                raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
            try:
                if later:
                    return snapshot.checked(
                        state, seat, self._hold(store, state, seat, action, body)
                    )
                if action in ("report", "reports", "report-mark"):
                    host = WebSeats(store.conn).host(cid) == account.account_id
                    filed = reports.action(
                        store, state, seat, account.account_id, host, action, body, self.clock()
                    )
                    return snapshot.checked(state, seat, filed)
                if action == "catchup":
                    pages = catchup_api.reply(
                        state,
                        list(store.read(cid)),
                        seat,
                        body,
                        held_orders.dropped(store, cid, seat),
                    )
                    return snapshot.checked(state, seat, pages)
                if action == "map":
                    return snapshot.checked(
                        state, seat, dict(map_api.map_reply(state, body.get("shapes") is not False))
                    )
                if action == "check":  # files nothing, so never held by a commit (LKD)
                    return snapshot.checked(state, seat, dict(self._check(state, seat, body)))
                if action in ("aim-check", "aim-set"):  # no order: never held by a commit
                    key, values = stakes.aim_args(body)
                    found = (
                        stakes.aim_check(state, seat, key, values)
                        if action == "aim-check"
                        else stakes.aim_set(store, cid, seat, key, values)
                    )
                    out = stakes.aim_reply(found, setting=action == "aim-set")
                    return snapshot.checked(state, seat, out)
                if action == "cabinet-act":
                    return snapshot.checked(
                        state, seat, cabinet_api.reply(store, state, seat, body)
                    )
                if action == "odds":  # files nothing, so never held by a commit (ODS)
                    return snapshot.checked(state, seat, odds.reply(self.odds, state, seat, body))
                if action == "read":
                    doc_id = DocumentId(_text(body, "doc_id", 64))
                    try:
                        page = realism_snapshot.document(project(state, seat), doc_id)
                    except KeyError:
                        raise ApiError(HTTPStatus.NOT_FOUND, "No such document.") from None
                    realism_tick.mark_read(store, cid, seat, doc_id)
                    flagged = doc_id in realism_snapshot.flagged_ids(store.read(cid), seat)
                    page["item"]["flagged"] = flagged
                    return snapshot.checked(state, seat, dict(page))
                if action == "flag":
                    doc_id = DocumentId(_text(body, "doc_id", 64))
                    if doc_id not in project(state, seat).documents:
                        raise ApiError(HTTPStatus.NOT_FOUND, "No such document.")
                    flag = body.get("flagged")
                    if not isinstance(flag, bool):
                        raise ValueError("flagged is true or false.")
                    realism_tick.set_flag(store, cid, seat, doc_id, flag)
                    return snapshot.checked(state, seat, {"flagged": flag})
                if action == "lever":
                    order = realism_tick.file_order(
                        store, cid, seat, _text(body, "lever", 120), _params(body)
                    )
                    reply = _filed_reply(store, cid, state, seat, order)
                elif action in ("directive", "sign"):
                    asked = directive.Proposal(
                        person=_contact(state, seat, _text(body, "to", 120)),
                        channel=_channel(body),
                        text=_text(body, "text", directive.TEXT_MAX, required=False),
                        **(
                            {"lever": _text(body, "lever", 120), "params": _params(body)}
                            if action == "sign"
                            else {}
                        ),
                    )
                    if action == "directive":
                        read = directive.propose(
                            store,
                            cid,
                            seat,
                            asked.person,
                            asked.channel,
                            asked.text,
                            directive.ClaudeDirectiveReader(self.transport_factory()),
                        )
                        shown = realism_snapshot.proposal(project(state, seat), read)
                        said = (
                            f"Your aide reads this as: {shown['label']}."
                            if shown["label"]
                            else str(shown["reason"])
                        )
                        out = {"reply": said, "refused": not read.lever, "proposal": shown}
                        if not read.lever:
                            out["help"] = self._aide_explains(
                                store,
                                state,
                                seat,
                                f"I wrote to {shown['to']}: {asked.text}",
                                str(shown["reason"]),
                            )
                        return snapshot.checked(state, seat, out)
                    order = directive.sign(store, cid, seat, asked)
                    reply = _filed_reply(store, cid, state, seat, order)
                elif action == "aide":
                    kept = self._brief_for(cid, seat, state.tick)
                    if kept is not None and body.get("again") is not True:
                        out = {"reply": "Your aide has read your papers.", "refused": False}
                        return snapshot.checked(state, seat, out | {"brief": kept})
                    writer: aide.AideWriter = (
                        aide.TemplateAide()
                        if self.offline_prose or self.template_aide or templated
                        else aide.ClaudeAide(self.transport_factory())
                    )
                    try:
                        held = aide.aide_for(store, cid, seat, writer)
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    brief = realism_snapshot.aide_brief(project(state, seat), held)
                    with self._lock:
                        self._briefs[(cid, seat)] = (state.tick, brief)
                    out = {"reply": "Your aide has read your papers.", "refused": False}
                    return snapshot.checked(state, seat, out | {"brief": brief})
                elif action == "consult":
                    person = _reachable(state, seat, _text(body, "to", 120))
                    try:
                        answered = counsel.consult(
                            store,
                            cid,
                            seat,
                            person,
                            _text(body, "question", counsel.QUESTION_MAX),
                            counsel.ClaudeCounsellor(self.transport_factory()),
                        )
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    reply = f"{answered.person} has answered."
                elif action == "help":
                    question = _text(body, "question", aide_help.QUESTION_MAX)
                    filed_as = reports.from_question(
                        store, state, seat, account.account_id, question, self.clock()
                    )
                    thread = (
                        self._aide_explains(store, state, seat, question, templated=templated)
                        if filed_as is None
                        else self._aide_note(state, seat, filed_as, question)
                    )
                    out = {"reply": "", "refused": False, "help": thread}
                    return snapshot.checked(state, seat, out)
                elif action == "step":
                    try:
                        taken = StepAction(_text(body, "action", 20))
                    except ValueError:
                        names = ", ".join(a.value for a in StepAction)
                        raise ValueError(f"The action is one of {names}.") from None
                    ref = _text(body, "order_id", 64)
                    _offered_step(state, seat, ref, taken)
                    order = realism_tick.take_step(store, cid, seat, ref, taken, _params(body))
                    if order.issuer != seat:
                        due = held_due(state, order)
                        assert due is not None
                        reply = _KEPT.format(day=f"{due.day} {due:%B %Y}")
                    else:
                        reply = (
                            f"{_lever_label(state, seat, order.lever)}: {_DONE[taken]}. "
                            f"{_STANDING[order.status]}"
                        )
                elif action == "advance":
                    host = WebSeats(store.conn).host(cid) == account.account_id
                    try:
                        done = wake_api.advance(
                            store, cid, seat, self.clock(), host=host, tools=self._tools()
                        )
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    return snapshot.checked(state, seat, dict(done))
                elif action in ("commit", "close"):
                    try:
                        if action == "commit":
                            done = wake_api.commit(
                                store, cid, seat, self.clock(), tools=self._tools()
                            )
                        else:
                            done = wake_api.close(
                                store,
                                cid,
                                self.clock(),
                                host=WebSeats(store.conn).host(cid) == account.account_id,
                                tools=self._tools(),
                            )
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    return snapshot.checked(state, seat, dict(done))
                elif action == "style":
                    done = agenda_api.set_style(store, cid, seat, _text(body, "style", 20))
                    return snapshot.checked(state, seat, dict(done))
                elif action == "option":
                    done = agenda_api.pick_option(store, cid, seat, _text(body, "pick", 120))
                    return snapshot.checked(state, seat, dict(done))
                elif action == "answer" and "verdict" in body:  # an incident (DFR)
                    item, verdict = _text(body, "item", 64), _text(body, "verdict", 20)
                    done = agenda_api.answer_incident(store, cid, seat, item, verdict)
                    return snapshot.checked(state, seat, dict(done))
                elif action == "answer":
                    accept = body.get("accept")
                    if not isinstance(accept, bool):
                        raise ValueError("accept is true or false.")
                    done = agenda_api.answer(store, cid, seat, _text(body, "item", 64), accept)
                    return snapshot.checked(state, seat, dict(done))
                elif action == "order":
                    try:
                        reading = orders_reader.read_order(
                            state,
                            seat,
                            _text(body, "to", 120, required=False),
                            _text(body, "channel", 20, required=False),
                            _text(body, "text", directive.TEXT_MAX),
                            self.transport_factory(),
                        )
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    with self._lock:
                        self._readings[(cid, seat)] = reading
                    out = {
                        "reply": reading.shown["reason"] or "Your aide has read your order.",
                        "refused": not reading.asks,
                        "proposal": reading.shown,
                    }
                    if reading.version:  # a treaty: its terms, the clauses the aide's reading
                        out |= agreements_api.reading_reply(
                            state, seat, reading, True, str(out["reply"])
                        )
                    return snapshot.checked(state, seat, out)
                elif action == "agreement-offer":
                    reading = agreements_api.offer_reading(state, seat, body)
                    with self._lock:
                        self._readings[(cid, seat)] = reading
                    offered = agreements_api.reading_reply(state, seat, reading, False)
                    return snapshot.checked(state, seat, dict(offered))
                elif action == "file":
                    with self._lock:
                        signed = self._readings.get((cid, seat))
                    done = orders_reader.file_order(store, cid, seat, signed)
                    if not done["refused"]:
                        with self._lock:
                            self._readings.pop((cid, seat), None)
                    return snapshot.checked(state, seat, dict(done))
                elif action == "withdraw":
                    return snapshot.checked(state, seat, self._withdraw(store, state, seat, body))
                elif action == "ask":
                    held_id = OrderId(_text(body, "order_id", 64))
                    made = realism_tick.ask_order(store, cid, seat, held_id)
                    reply = locks_api.asked_reply(state, seat, made)
                elif action == "send-anyway":  # a held order sent without leave (DFR)
                    held_id = OrderId(_text(body, "order_id", 64))
                    reply = locks_api.sent_reply(state, held_id)
                    realism_tick.send_anyway(store, cid, seat, held_id)
                elif action in ("battle", "contingency"):
                    asks, label = _battle_asks(state, seat, action, body)
                    realism_tick.commit_order(store, cid, seat, asks)
                    reply = f"Sent: {label}."  # [proposed]
                elif action == "move":  # a move of post (PPR)
                    ask = locks_api.move_ask(state, seat, *_move_args(body))
                    check = locks_api.check_asks(state, seat, (ask,))
                    realism_tick.commit_order(store, cid, seat, (ask,))
                    reply = check["reason"] if check["check"] != "allowed" else f"Sent: {ask.ask}."
                elif action == "agreement-publish":
                    asks, label = agreements_api.publish_asks(state, seat, body)
                    realism_tick.commit_order(store, cid, seat, asks)
                    reply = f"Sent: {label}."  # [proposed]
                elif action == "conference-call":
                    args, _ = conferences_api.call_args(state, seat, body)
                    reply = conferences_api.call(store, cid, seat, args)
                elif action == "conference-vote":
                    args, _ = conferences_api.vote_args(state, seat, body)
                    reply = conferences_api.vote(store, cid, seat, args)
                elif action == "office-vote":
                    args, _ = agenda_api.office_vote_args(state, seat, body)
                    reply = agenda_api.office_vote(store, cid, seat, args)
                elif action == "offer":
                    home_api.refuse_at_post(state, seat)
                    priced = realism_tick.make_offer(store, cid, seat, *_offer_args(body))
                    reply = home_api.offered(state, priced)
                else:
                    raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
            except (ValueError, KeyError, NotInPlayError, counsel.CounselRefusedError) as exc:
                text = str(exc.args[0]) if isinstance(exc, KeyError) and exc.args else str(exc)
                out = {"reply": text, "refused": True}
                if isinstance(exc, counsel.CounselRefusedError) and exc.thread is not None:
                    out["thread"] = exc.thread
                if action in ("lever", "sign", "directive"):
                    out["help"] = self._aide_note(state, seat, _refused_note(text))
                return snapshot.checked(state, seat, out)
            return snapshot.checked(state, seat, {"reply": reply, "refused": False})
        finally:
            store.close()

    def _check(self, state: State, seat: SeatId, body: dict[str, Any]) -> api.LockCheck:
        """The check before sending (LKD): a form's lever and terms, a draft offer to a bloc
        (PRR), or else the seat's latest reading of a written order. Files nothing."""
        if "lever" in body:
            return locks_api.check_form(state, seat, _text(body, "lever", 120), _params(body))
        if "price" in body:  # a draft offer to a bloc (PRR)
            return locks_api.check_offer(state, seat, *_offer_args(body))
        if "move" in body:  # a move of post (PPR)
            return locks_api.check_move(state, seat, *_move_args(body))
        with self._lock:
            reading = self._readings.get((state.campaign_id, seat))
        if reading is not None and reading.vote is not None:
            return locks_api.ALLOWED
        return locks_api.check_asks(state, seat, reading.asks if reading is not None else ())

    def _withdraw(
        self, store: PostgresEventStore, state: State, seat: SeatId, body: dict[str, Any]
    ) -> dict[str, Any]:
        """Take back one of the seat's own orders: one filed in the open wake, or one still
        held for the next. Raises ``ValueError`` with the reason when it cannot be."""
        cid = state.campaign_id
        order_id, held_id = body.get("order_id"), body.get("held_id")
        if (order_id is None) == (held_id is None):
            raise ValueError("Name the order to withdraw.")
        if held_id is not None:
            if isinstance(held_id, bool) or not isinstance(held_id, int):
                raise ValueError("held_id is a number.")
            if not held_orders.drop(store, cid, seat, held_id):
                raise ValueError("There is no such held order of yours to withdraw.")
            return {"reply": "Withdrawn. It will not be filed.", "refused": False}
        if not isinstance(order_id, str):
            raise ValueError("order_id is text.")
        sealed = held_orders.closing(store, cid) or wk.joining(state, seat)
        order = withdraw.withdraw_order(store, cid, seat, order_id, sealed=sealed)
        label = _lever_label(state, seat, order.lever)
        return {"reply": f"{label}: withdrawn.", "refused": False}

    def _hold(
        self,
        store: PostgresEventStore,
        state: State,
        seat: SeatId,
        action: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Keep a sealed action for the next wake, checked as far as this wake allows.
        Raises ``ValueError`` on one that would be refused now."""
        cid, wake = state.campaign_id, state.wake
        assert wake is not None
        reading = None
        if action == "file":
            with self._lock:
                reading = self._readings.get((cid, seat))
        args, label = _held_args(store, state, seat, action, body, reading)
        kept = "file" if action == "move" else action  # a move of post is a written order
        held_id = held_orders.hold(store, cid, seat, wake.number, kept, args, label)
        if held_id is None:
            return {"reply": SEALED, "refused": True}
        if action == "file":
            with self._lock:
                self._readings.pop((cid, seat), None)
        return {"reply": held_orders.HELD, "refused": False, "held": held_id}

    def _tools(self) -> wake_api.TickTools:
        return wake_api.TickTools(self.offline_prose, self.transport_factory, self.briefings)

    def _help_thread(self, cid: CampaignId, seat: SeatId) -> list[dict[str, str]]:
        with self._lock:
            return list(self._help.get((cid, seat), []))

    def _aide_note(
        self, state: State, seat: SeatId, text: str, asked: str = "", lever: str = ""
    ) -> list[dict[str, str]]:
        """Add a line from the aide (after the player's question, if any); the thread."""
        on = state.in_world_date.isoformat() if state.in_world_date else ""
        lines = [{"from": "you", "text": asked, "on": on}] if asked else []
        note = {"from": "aide", "text": text, "on": on}
        if lever:
            note |= {"lever": lever, "label": _lever_label(state, seat, lever)}
        with self._lock:
            kept = self._help.setdefault((state.campaign_id, seat), [])
            kept += [*lines, note]
            del kept[:-HELP_KEPT]
            return list(kept)

    def _aide_explains(
        self,
        store: PostgresEventStore,
        state: State,
        seat: SeatId,
        asked: str,
        failed: str = "",
        *,
        templated: bool = False,
    ) -> list[dict[str, str]]:
        """The aide answers a question, or explains what just failed; the thread.
        ``templated``: the game is past what a wake may spend, so the template answers."""
        helper: aide_help.Helper = (
            aide_help.TemplateHelper()
            if self.offline_prose or self.template_aide or templated
            else aide_help.ClaudeHelper(self.transport_factory())
        )
        said = aide_help.answer(project(state, seat), asked, helper, failed)
        if said.cost is not None:
            cmp.log_cost(store, state.campaign_id, "aide", [said.cost], seat)
        return self._aide_note(state, seat, said.text, "" if failed else asked, said.lever)

    def _brief_for(self, cid: CampaignId, seat: SeatId, wake: int) -> dict[str, Any] | None:
        with self._lock:
            kept = self._briefs.get((cid, seat))
        return kept[1] if kept is not None and kept[0] == wake else None

    # --- the game menu ---------------------------------------------------------

    def game(self, account: Account, action: str, body: dict[str, Any]) -> dict[str, Any]:
        """One ``/api/game/<action>``: the host pauses, resumes, ends the game, sets
        its wake hours, or lists the leaders nobody plays and hands one to a new player
        (``handover-list``, ``handover``); any other player leaves it. Ending retires it
        as ``/retire`` does on Discord: it never ticks again, and the log is kept, but
        every seat stays as finished, for the reveal. Leaving unlinks only the player's
        own seat; the person stays in the game, run by the code from the next wake.
        ``reveal`` reads a game that has ended; ``sequel`` opens an ended game's one
        successor, for its host only;
        ``notice-address`` reads or sets where the account's wake notices go. A
        refusal is a reply, not an error."""
        store = self.open()
        try:
            refused = self.limited(store, account, f"game/{action}")
            if refused is not None:
                return refused
            if action == "reveal":  # the game is over: no seat in play to look up
                return self._reveal(store, account, _text(body, "game", 64))
            if action == "sequel":  # the game is over too; its host record decides
                return season_api.create(
                    store, account.account_id, CampaignId(_text(body, "game", 64)), self.clock()
                )
            if action == "notice-address":  # the account's own, in a game or not
                return notice.address_action(store.conn, account.account_id, body)
            link = self.handlers._game_of(store, account.account_id, "report")
            if isinstance(link, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, link)
            if action not in GAME_ACTIONS:
                raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
            cid = link.campaign_id
            host = WebSeats(store.conn).host(cid) == account.account_id
            name = sch.campaign_name(store, cid)
            if action == "leave":
                if host:
                    return {
                        "reply": "The host cannot leave a game. End it instead.",
                        "refused": True,
                    }
                if not self._hand_back(store, cid, link.seat_id):
                    return {"reply": BUSY, "refused": True}
                WebSeats(store.conn).unlink(cid, link.seat_id)
                with self._lock:
                    self._briefs.pop((cid, link.seat_id), None)
                log.info("a player left %s (%s) on the web", name, cid)
                return {"reply": f"You have left {name}.", "refused": False}
            if not host:
                return {"reply": "Only the host can do that.", "refused": True} | HOST_ONLY.get(
                    action, {}
                )
            if action == "handover-list":
                return wake_api.handover_list(load_state(store, cid))
            if action == "handover":
                return wake_api.handover(store, cid, body, self.clock())
            if action == "wake-hours":
                hours = body.get("hours")
                if not isinstance(hours, int) or isinstance(hours, bool):
                    return {"reply": "Give the hours as a whole number.", "refused": True}
                return dict(wake_api.set_wake_hours(store, cid, hours))
            table = sch.register(store, self.clock())
            if action == "pause":
                table.pause(cid, "paused by host on the web")
                return {
                    "reply": f"{name} is paused. Nothing moves until you resume.",
                    "refused": False,
                }
            if action == "resume":
                table.resume(cid)
                return {"reply": f"{name} is running again.", "refused": False}
            table.retire(cid, self.clock())
            links = SeatLinks(store.conn)
            for seat in links.users(cid):
                links.unlink(cid, seat)
            WebSeats(store.conn).finish_campaign(cid, self.clock())
            log.info("game ended on the web: %s (%s)", name, cid)
            return {"reply": f"{name} has ended. Its record is kept.", "refused": False}
        finally:
            store.close()

    def _hand_back(self, store: PostgresEventStore, cid: CampaignId, seat: SeatId) -> bool:
        """A player leaving a realism game in play hands the leader to the code at the
        next close and seals the open wake for the seat. False while a wake is closing."""
        state = load_state(store, cid)
        if state.ruleset != "realism" or state.phase is not Phase.PLAY:
            return True
        return wake_api.leave(store, cid, seat, self.clock(), tools=self._tools())

    def _reveal(self, store: PostgresEventStore, account: Account, game: str) -> dict[str, Any]:
        """An ended game's reveal, for an account that held a seat in it. Not through
        ``snapshot.checked``: showing what was hidden is the point of it."""
        held = WebSeats(store.conn).finished_for(account.account_id)
        if not any(s.campaign_id == game for s in held):
            return {"reply": "That game's record is not open to you.", "refused": True}
        cid = CampaignId(game)
        return dict(reveal.build(load_state(store, cid), store.read(cid)))

    # --- a new game ------------------------------------------------------------

    def new_game(self, account: Account, action: str, body: dict[str, Any]) -> dict[str, Any]:
        """One ``/api/new/<action>``: start a realism game, read its opening, choose its
        people, invite the others and begin. A refusal is a reply, not an error."""
        store = self.open()
        try:
            refused = self.limited(store, account, f"new/{action}")
            if refused is not None:
                return refused
            if action == "worlds":
                decls = [(k, cmp.load_world(cmp.world_path(k))) for k in OFFERED]
                return {"worlds": [{"key": k, "name": d.name, "start": d.start} for k, d in decls]}
            if action == "timeline":
                return {"timeline": new_game_api.timeline()}
            link = self.handlers.seat_of(store, account.account_id)
            if action == "figures":
                if link is not None and new_game_api.ready_made(store, link.campaign_id):
                    return {"reply": new_game_api.SET_BY_WORLD, "refused": True}
                try:
                    found = new_game_api.figures(
                        _date(body),
                        _text(body, "search", 120, required=False),
                        self.transport_factory(),
                    )
                except TransportError as exc:
                    return {"reply": model_down(exc), "refused": True}
                return {"reply": "", "refused": False, "figures": found}
            if action in ("ready", "pitch", "cast", "start"):
                if link is not None:
                    return {"reply": dh.ALREADY_SEATED, "refused": True}
                if action == "start":
                    try:
                        started = new_game_api.start(
                            store,
                            account.account_id,
                            _date(body),
                            self.transport_factory(),
                            _text(body, "world", 64, required=False) or None,
                        )
                    except TransportError as exc:
                        return {"reply": model_down(exc), "refused": True}
                    return dict(started)
                return self._start(store, account, action, body)
            if link is None:
                raise ApiError(HTTPStatus.BAD_REQUEST, NOT_LINKED)
            if action == "opening":
                state = load_state(store, link.campaign_id)
                if state.ruleset != "realism" or state.phase is not Phase.SESSION_ZERO:
                    raise ApiError(HTTPStatus.BAD_REQUEST, "This game is not choosing its people.")
                world = dossiers.world_key(store.read(link.campaign_id))
                out = {
                    "reply": "",
                    "refused": False,
                    "opening": new_game_api.opening(state),
                    "ready_made": new_game_api.ready_made(store, link.campaign_id),
                    "world": world,
                    "nation_keys": realism_snapshot.nation_keys(state, world),
                }
                sequel = season_api.preview(store, state, link.seat_id)
                if sequel is not None:
                    out["sequel"] = sequel
                return out
            # The scheduler's per-game lock: no other choice, release or Begin lands between
            # Begin's check for waiting players and its last write, and no pass runs a tick
            # on a game half begun.
            table = sch.ScheduleTable(store.conn)
            if not table.try_lock(link.campaign_id):
                return {"reply": BUSY, "refused": True}
            try:
                return self._session_zero(
                    store, account, link.campaign_id, link.seat_id, action, body
                )
            finally:
                table.unlock(link.campaign_id)
        finally:
            store.close()

    def _session_zero(
        self,
        store: PostgresEventStore,
        account: Account,
        cid: CampaignId,
        seat: SeatId,
        action: str,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Pick, unpick, style, invite or begin, with the game's lock held."""
        state = load_state(store, cid)
        if state.ruleset != "realism" or state.phase is not Phase.SESSION_ZERO:
            raise ApiError(HTTPStatus.BAD_REQUEST, "This game is not choosing its people.")
        if action == "pick":
            name = _text(body, "name", 120)
            waits = season_api.held(store, state, seat, name, self.clock())
            if waits is not None:
                return {"reply": waits, "refused": True}
            out = self._pick(store, state, seat, name)
            if not out["refused"]:
                season_api.claimed(store, load_state(store, cid))
            return out
        if action == "unpick":
            named = _text(body, "name", 120, required=False)
            return self._unpick(store, state, account, seat, named)
        if action == "style":
            return dict(agenda_api.set_style(store, cid, seat, _text(body, "style", 20)))
        if action not in NEW_GAME_ACTIONS:
            raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
        if WebSeats(store.conn).host(cid) != account.account_id:
            return {"reply": "Only the host can do that.", "refused": True}
        if action == "invite":
            code = Invites(store.conn).issue(cid, SeatId(new_id()), self.clock())
            return {
                "reply": "Send this code to one player privately. It works once.",
                "refused": False,
                "code": code,
            }
        waiting = [
            s for s in WebSeats(store.conn).for_campaign(cid) if s.seat_id not in state.seats
        ]
        if waiting:
            return {"reply": f"Still to choose: {len(waiting)} player(s).", "refused": True}
        try:
            realism_tick.open_play(store, cid)
        except session_zero.StepRefusedError as exc:
            return {"reply": str(exc), "refused": True}
        wake_api.start_play(store, cid, self.clock(), tools=self._tools())
        self.spawn(lambda: self._build_rest(cid))
        return {
            "reply": "The game has begun. The rest of the cast is being drawn up "
            "and will act on their own.",
            "refused": False,
        }

    def _start(
        self, store: PostgresEventStore, account: Account, action: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        """A ready-made world, a pitch read into start points, or the cast for one."""
        if action == "pitch":
            pitch = _text(body, "text", PITCH_MAX)
            try:
                card, costs = read_pitch(pitch, self.transport_factory())
            except PitchError as exc:
                return {"reply": exc.reason, "refused": True}
            except TransportError as exc:
                return {"reply": model_down(exc), "refused": True}
            with self._lock:
                self._pitches[account.account_id] = PendingCard(
                    pitch=pitch, card=card, costs=tuple(costs)
                )
            points = [{"label": p.label, "focus": p.focus} for p in card.start_points]
            return {
                "reply": card.reading,
                "refused": False,
                "card": {"reading": card.reading, "start_points": points},
            }
        if action == "ready":
            key = _text(body, "world", 40)
            if key not in READY:
                return {"reply": "There is no such game to start.", "refused": True}
            cid = cmp.new_campaign(store, cmp.load_world(cmp.world_path(key)))
        else:
            with self._lock:
                pending = self._pitches.get(account.account_id)
            if pending is None:
                return {"reply": "Write your pitch first.", "refused": True}
            choice = body.get("choice")
            starts = pending.card.start_points
            if not isinstance(choice, int) or not 1 <= choice <= len(starts):
                return {"reply": "Choose one of the start points.", "refused": True}
            try:
                world, costs = cast.draft_cast(
                    pending.card, starts[choice - 1], self.transport_factory()
                )
            except session_zero.SessionZeroError:
                log.warning("cast refused for %s", account.account_id)
                return {"reply": "The cast could not be drawn up. Try again.", "refused": True}
            except TransportError as exc:
                return {"reply": model_down(exc), "refused": True}
            cid = cmp.new_campaign(store, world)
            cmp.log_cost(store, cid, "session_zero", [*pending.costs, *costs])
            with self._lock:
                self._pitches.pop(account.account_id, None)
        WebSeats(store.conn).start(cid, SeatId(new_id()), account.account_id)
        return {"reply": "The cast is assembled. Choose who you will play.", "refused": False}

    def _pick(
        self, store: PostgresEventStore, state: State, seat: SeatId, name: str
    ) -> dict[str, Any]:
        """Take a person from the cast, building their card first if no one has. A game
        made from a ready-made world takes only its roster's people and makes no model call."""
        if seat in state.seats:
            return {"reply": f"You already play {state.seats[seat].name}.", "refused": True}
        person = next(
            (c for c in state.roster if state.entities[c].name.casefold() == name.casefold()),
            None,
        )
        if person is None and new_game_api.ready_made(store, state.campaign_id):
            return {"reply": new_game_api.OFF_ROSTER, "refused": True}
        if person is None:
            # Not on the roster: the record may still place them. The pick adds them to the
            # world, but a realism claim waits for a card, so it refuses; the card is built
            # below and the claim retried. A failed build leaves them on the roster without
            # a card, which the roster path above and ``build_rest`` at the begin both mend.
            try:
                held = session_zero.pick(
                    store, state.campaign_id, seat, name, self.transport_factory()
                )
            except session_zero.StepRefusedError as exc:
                added = set(load_state(store, state.campaign_id).roster) - set(state.roster)
                if not added:
                    return {"reply": str(exc), "refused": True}
                (person,) = added
            except TransportError as exc:
                return {"reply": model_down(exc), "refused": True}
            else:
                return {"reply": f"You are {held}.", "refused": False}
            state = load_state(store, state.campaign_id)
        if person not in state.cards:
            try:
                build.build_figure(store, state.campaign_id, person, self.transport_factory())
            except build.BuildError:
                log.warning("card for %s refused in %s", person, state.campaign_id)
                return {
                    "reply": f"The papers for {state.entities[person].name} could not be "
                    "drawn up. Try again.",
                    "refused": True,
                }
            except TransportError as exc:
                return {"reply": model_down(exc), "refused": True}
        try:
            held = session_zero.claim(store, state.campaign_id, seat, state.entities[person].name)
        except session_zero.StepRefusedError as exc:
            return {"reply": str(exc), "refused": True}
        return {"reply": f"You are {held}.", "refused": False}

    def _unpick(
        self, store: PostgresEventStore, state: State, account: Account, seat: SeatId, named: str
    ) -> dict[str, Any]:
        """Give up the caller's person, or, for the host, the person ``named``."""
        own = seat
        if named:
            held = next(
                (
                    s.seat_id
                    for s in state.seats.values()
                    if state.entities[s.embodies].name.casefold() == named.casefold()
                ),
                None,
            )
            if held is None:
                return {"reply": f"No player holds {named}.", "refused": True}
            if held != seat and WebSeats(store.conn).host(state.campaign_id) != account.account_id:
                return {"reply": "Only the host can do that.", "refused": True}
            seat = held
        try:
            name = session_zero.release(store, state.campaign_id, seat)
        except session_zero.StepRefusedError as exc:
            return {"reply": str(exc), "refused": True}
        if seat != own:
            return {"reply": f"{name} is free again.", "refused": False}
        return {"reply": f"You no longer play {name}. Choose again.", "refused": False}

    def _build_rest(self, campaign_id: CampaignId) -> None:
        store = self.open()
        try:
            failed = build.build_rest(store, campaign_id, self.transport_factory())
            if failed:
                log.warning("not built in %s: %s", campaign_id, ", ".join(failed))
        except Exception:
            log.exception("building the rest of the cast failed in %s", campaign_id)
        finally:
            store.close()


NOT_OFFERED = held_orders.NOT_OFFERED
"""The refusal of a step action the seat was not offered, the same for every action."""


def _offered_step(state: State, seat: SeatId, ref: str, taken: StepAction) -> Order:
    """The order ``seat`` would act at (``realism_tick.stepped_order``), when its step
    offers the seat ``taken``: pass and stall only on an order from up its chain. Raises
    ``ValueError(NOT_OFFERED)`` otherwise, so no step index or action name reaches it."""
    order = realism_tick.stepped_order(state, seat, ref)
    if not waiting_on_human(state, order) or taken not in step_allowed(state, order):
        raise ValueError(NOT_OFFERED)
    return order


_KEPT = "Your decision is kept until {day}. You can change it until then."  # [proposed]
"""The reply to a choice at a step the seat holds on another seat's order (SHS)."""
_DONE: dict[StepAction, str] = {
    StepAction.PASS: "you passed it on",
    StepAction.EXPEDITE: "you pressed it forward",
    StepAction.AMEND: "you amended it",
    StepAction.STALL: "you held it back",
    StepAction.LEAK: "you let word of it out",
    StepAction.REFUSE: "you refused it",
}
_STANDING: dict[OrderStatus, str] = {
    OrderStatus.MOVING: "It is still moving.",
    OrderStatus.ENACTED: "It has been carried out.",
    OrderStatus.REFUSED: "It has been refused.",
    OrderStatus.LAPSED: "It has lapsed.",
    OrderStatus.WITHDRAWN: "It has been withdrawn.",
}


def _filed_reply(
    store: PostgresEventStore, cid: CampaignId, state: State, seat: SeatId, order: Order
) -> str:
    """What the seat is told of a form order it filed: the reason a lock holds it, else
    who it went to."""
    hold = load_state(store, cid).held.get(order.order_id)
    if hold is not None:
        return hold.reason
    first = state.pipelines[order.pipeline].steps[0]
    who = state.entities[first.person].name
    return f"Sent to {who}: {_lever_label(state, seat, order.lever)}."


def _lever_label(state: State, seat: SeatId, name: str) -> str:
    card = state.cards[state.seats[seat].embodies]
    found = next((x for x in card.levers if x.name == name), None)
    return (
        realism_snapshot.lever_label(found) if found is not None else realism_snapshot.words(name)
    )


def _held_args(
    store: PostgresEventStore,
    state: State,
    seat: SeatId,
    action: str,
    body: dict[str, Any],
    reading: orders_reader.Reading | None,
) -> tuple[dict[str, Any], str]:
    """What a held action keeps, and its label for the seat. Checked as the action
    itself checks, against this wake; raises ``ValueError`` as it would."""
    if action in ("lever", "sign"):
        lever, params = _text(body, "lever", 120), _params(body)
        realism_tick.draft_order(state, seat, lever, params)
        args: dict[str, Any] = {"lever": lever, "params": params}
        if action == "sign":
            to = _contact(state, seat, _text(body, "to", 120))
            text = _text(body, "text", directive.TEXT_MAX, required=False)
            args |= {"to": to, "channel": _channel(body).value, "text": text}
        return args, _lever_label(state, seat, lever)
    if action == "step":
        order_id, params = _text(body, "order_id", 64), _params(body)
        try:
            taken = StepAction(_text(body, "action", 20))
        except ValueError:
            raise ValueError(
                f"The action is one of {', '.join(a.value for a in StepAction)}."
            ) from None
        order = _offered_step(state, seat, order_id, taken)
        label = f"{_lever_label(state, order.issuer, order.lever)}: {_DONE[taken]}"
        return {"order_id": order_id, "action": taken.value, "params": params}, label
    if action == "option":
        chosen = agenda_api.offered(store, state.campaign_id, seat, _text(body, "pick", 120))
        kept = {
            "asks": [a.model_dump(mode="json") for a in chosen.asks],
            "forecast": agenda_api.told(chosen).model_dump(mode="json"),
        }
        return kept, chosen.label
    if action == "battle":
        asks, label, area = battles_api.battle_asks(state, seat, body)
        return {"asks": [a.model_dump(mode="json") for a in asks], "area": area}, label
    if action == "contingency":
        asks, label = battles_api.contingency_asks(state, seat, body)
        return {"asks": [a.model_dump(mode="json") for a in asks]}, label
    if action == "agreement-publish":
        asks, label = agreements_api.publish_asks(state, seat, body)
        return {"asks": [a.model_dump(mode="json") for a in asks]}, label
    if action == "move":
        ask = locks_api.move_ask(state, seat, *_move_args(body))
        return {"asks": [ask.model_dump(mode="json")]}, ask.ask
    if action == "conference-call":
        return conferences_api.call_args(state, seat, body)
    if action == "conference-vote":
        return conferences_api.vote_args(state, seat, body)
    if action == "office-vote":
        return agenda_api.office_vote_args(state, seat, body)
    if action == "cabinet-act":
        return cabinet_api.act_args(state, seat, body)
    if action == "ask":
        order_id = _text(body, "order_id", 64)
        return {"order_id": order_id}, locks_api.ask_label(state, seat, order_id)
    if action == "send-anyway":
        order_id = _text(body, "order_id", 64)
        return {"order_id": order_id}, locks_api.send_label(state, seat, order_id)
    if action == "offer":
        bloc, measure, price = _offer_args(body)
        label = home_api.offer_label(state, seat, bloc, measure, price)
        return {"bloc": bloc, "measure": measure, "price": price}, label
    if action == "file":
        if reading is None or not reading.asks:
            raise ValueError(orders_reader.NOTHING)
        who = reading.shown["person"]
        label = f"Your order to {who}" if who else "Your order"
        filed: dict[str, Any] = {"asks": [a.model_dump(mode="json") for a in reading.asks]}
        if reading.forms:  # each ask a form of the seat's gives, filed as that form
            filed["forms"] = [[f[0], f[1]] if f is not None else None for f in reading.forms]
        return filed, label
    if "verdict" in body:  # an incident (DFR)
        item, verdict = _text(body, "item", 64), _text(body, "verdict", 20)
        label = locks_api.incident_label(state, seat, item, verdict)
        return {"item": item, "verdict": verdict}, label
    accept = body.get("accept")
    if not isinstance(accept, bool):
        raise ValueError("accept is true or false.")
    label = "Your answer to a request: " + ("accept" if accept else "decline")
    return {"item": _text(body, "item", 64), "accept": accept}, label


def _battle_asks(
    state: State, seat: SeatId, action: str, body: dict[str, Any]
) -> tuple[list[Ask], str]:
    """The asks of a ``battle`` or ``contingency`` action and its label (BTD)."""
    if action == "battle":
        asks, label, _ = battles_api.battle_asks(state, seat, body)
        return asks, label
    return battles_api.contingency_asks(state, seat, body)


def _offer_args(body: dict[str, Any]) -> tuple[str, str, str]:
    """The bloc, the measure and the price of an ``offer`` or a draft offer's check."""
    return _text(body, "bloc", 64), _text(body, "measure", 64), _text(body, "price", 64)


def _move_args(body: dict[str, Any]) -> tuple[str, str, str]:
    """The person, the post and the move of a ``move`` or a move's check (PPR)."""
    return _text(body, "person", 64), _text(body, "post", 64), _text(body, "move", 20)


def _refused_note(reason: str) -> str:
    """The aide's line when an order is refused on filing: why, and what to do."""
    line = f"That order did not go through: {reason.rstrip('.')}."
    if "reach" in reason:
        return line + " Choose someone under Your staff and contacts, by a way that reaches them."
    if "parameter" in reason or "choice" in reason or "range" in reason or "lever" in reason:
        return line + " Open the form under Standard forms and fill in every line from its choices."
    return line + " Ask me below how to set it up, and I will point you to the right form."


def _text(body: dict[str, Any], key: str, limit: int, *, required: bool = True) -> str:
    value = body.get(key, "")
    if not isinstance(value, str):
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} must be text.")
    value = value.strip()
    if required and not value:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} is empty.")
    if len(value) > limit:
        raise ApiError(HTTPStatus.BAD_REQUEST, f"{key} is longer than {limit} characters.")
    return value


def _bug(h: WebHandlers, account_id: str, notes: str) -> str:
    """The seat action ``bug``, filed as a player report of the kind bug."""

    def work(store: PostgresEventStore, link: Link) -> str:
        state = load_state(store, link.campaign_id)
        return reports.seat_bug(store, state, link.seat_id, account_id, notes, h.clock())

    return h._as_seat(account_id, "bug", work)


SEAT_ACTIONS: dict[str, Callable[[WebHandlers, str, dict[str, Any]], str]] = {
    "join": lambda h, a, b: h.join(a, _text(b, "code", 40)),
    "roster": lambda h, a, b: h.character(a, "roster"),
    "search": lambda h, a, b: h.character(a, "search", _text(b, "text", 400)),
    "claim": lambda h, a, b: h.character(a, "claim", _text(b, "name", 120)),
    "pick": lambda h, a, b: h.character(a, "pick", _text(b, "name", 120)),
    "goal": lambda h, a, b: h.goal(
        a, _route(b), _text(b, "text", 280, required=_route(b) == "own")
    ),
    "confirm": lambda h, a, b: h.goal(a, "confirm", _text(b, "label", 8)),
    "history": lambda h, a, b: h.history(a),
    "agent": lambda h, a, b: h.agent(
        a,
        Persona(
            name=_text(b, "name", 60),
            role=_text(b, "role", 60),
            voice=_text(b, "voice", 200, required=False),
            backstory=_text(b, "backstory", 400, required=False),
            relationship=_text(b, "relationship", 200, required=False),
        ),
    ),
    "order": lambda h, a, b: h.order(
        a,
        _text(b, "text", 4000),
        _visibility(b),
        _text(b, "spin", 280, required=False) or None,
    ),
    "ask": lambda h, a, b: h.advise(a, _text(b, "question", 1000)),
    "dossier": lambda h, a, b: h.dossier(a),
    "dispatch": lambda h, a, b: h.dispatch(a),
    "status": lambda h, a, b: h.status(a),
    "report": lambda h, a, b: h.report(a),
    "bug": lambda h, a, b: _bug(h, a, _text(b, "notes", reports.WORDS_MAX)),
}


def _params(body: dict[str, Any]) -> dict[str, str]:
    """Order parameters as the CLI passes them: every value a string."""
    raw = body.get("params", {})
    if not isinstance(raw, dict) or not all(isinstance(v, str | int) for v in raw.values()):
        raise ApiError(HTTPStatus.BAD_REQUEST, "params is a JSON object of names and values.")
    return {str(k): str(v) for k, v in raw.items()}


def _contact(state: State, seat: SeatId, name: str) -> EntityId:
    """The contact on the seat's card called ``name``. Raises ``ValueError``."""
    card = state.cards[state.seats[seat].embodies]
    for c in card.inner_circle:
        if state.entities[c.person].name == name:
            return c.person
    raise ValueError("That person is not within your reach.")


def _reachable(state: State, seat: SeatId, name: str) -> EntityId:
    """The person called ``name`` the seat can see, the inner circle first; whether a
    channel reaches them is counsel's to decide. Raises ``ValueError``, also when the
    name fits more than one person outside the inner circle."""
    try:
        return _contact(state, seat, name)
    except ValueError:
        pass
    found = [
        e
        for e, who in project(state, seat).entities.items()
        if who.kind is EntityKind.PERSON and who.name == name
    ]
    if len(found) > 1:
        raise ValueError(f"More than one person is called {name}.")
    if not found:
        raise ValueError("That person is not within your reach.")
    return found[0]


def _channel(body: dict[str, Any]) -> ChannelKind:
    try:
        return ChannelKind(_text(body, "channel", 20))
    except ValueError:
        raise ValueError("Choose how the directive is to travel.") from None


def _date(body: dict[str, Any]) -> date:
    try:
        return date.fromisoformat(_text(body, "date", 10))
    except ValueError:
        raise ApiError(HTTPStatus.BAD_REQUEST, "date is YYYY-MM-DD.") from None


def _route(body: dict[str, Any]) -> str:
    route = body.get("route")
    if route not in ("history", "could_have", "own"):
        raise ApiError(HTTPStatus.BAD_REQUEST, "route is history, could_have or own.")
    return str(route)


def _visibility(body: dict[str, Any]) -> str:
    vis = body.get("visibility", "private")
    if vis not in ("private", "public", "covert"):
        raise ApiError(HTTPStatus.BAD_REQUEST, "visibility is private, public or covert.")
    return str(vis)


REFUSALS = frozenset(
    {
        dh.BROKEN,
        dh.MODEL_DOWN,
        dh.WITHHELD,
        dh.NOT_LINKED,
        dh.NO_GAME,
        dh.PICK_FIRST,
        dh.BAD_CODE,
        dh.ALREADY_SEATED,
        dh.ASKED_OUT,
        dh.EMPTY_ORDER,
    }
)


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "revisionist-web"
        sys_version = ""
        protocol_version = "HTTP/1.1"
        timeout = guard.IDLE_S
        secure = app.secure_cookie

        @property
        def throttle(self) -> limits.SigninThrottle:
            """The sign-in and address counts, which ``limits.address`` reads."""
            return app.signin

        def log_message(self, format: str, *args: Any) -> None:
            log.info("%s %s", self.address_string(), format % args)

        # --- plumbing ----------------------------------------------------------

        def _send_json(self, status: HTTPStatus, payload: Any, cookie: str | None = None) -> None:
            body, zipped = guard.compress(self, json.dumps(payload, ensure_ascii=False).encode())
            guard.json_headers(self, status, len(body), cookie, zipped)
            self.end_headers()
            self.wfile.write(body)

        def _cookie(self, token: str, max_age: int) -> str:
            return guard.cookie(token, max_age, app.secure_cookie)

        def _token(self) -> str | None:
            jar = SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie", ""))
            except Exception:
                return None
            morsel = jar.get(COOKIE)
            return morsel.value if morsel else None

        def _account(self) -> Account | None:
            token = self._token()
            if not token:
                return None
            store = app.open()
            try:
                return Accounts(store.conn).session(token, app.clock())
            finally:
                store.close()

        def _need_account(self) -> Account:
            account = self._account()
            if account is None:
                raise ApiError(HTTPStatus.UNAUTHORIZED, "Sign in first.")
            return account

        def _address_refused(self, what: str) -> bool:
            """Send the limits' refusal of a sign-up, sign-in or recovery, if there is one."""
            refusal = limits.address(self, what)
            if refusal is None:
                return False
            self._send_json(HTTPStatus.OK, refusal.reply())
            return True

        # --- verbs -------------------------------------------------------------

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            try:
                guard.served(self.headers)
                if path == "/api/me":
                    account = self._account()
                    if account is None:
                        self._send_json(HTTPStatus.OK, {"account": None})
                        return
                    self._send_json(HTTPStatus.OK, app.state_for(account))
                    return
                if path.startswith("/maps/"):
                    self._map_object(path.removeprefix("/maps/"))
                    return
                if path == "/.well-known/assetlinks.json":
                    self._assetlinks()
                    return
                if path.startswith("/api/"):
                    raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
                self._static(path)
            except (ApiError, guard.RefusedError) as exc:
                self._send_json(exc.status, {"error": exc.message})
            except snapshot.WithheldError:
                log.warning("snapshot withheld: canary hit")
                self._send_json(HTTPStatus.OK, {"error": dh.WITHHELD})
            except Exception:
                log.exception("GET %s failed", path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": dh.BROKEN})

        def do_POST(self) -> None:
            path = urlsplit(self.path).path
            try:
                guard.same_origin(self.headers)
                body = guard.body(self.headers, self.rfile, guard.json_body)
                if path == "/api/signup":
                    self._signup(body)
                elif path == "/api/signin":
                    self._signin(body)
                elif path == "/api/recover":
                    self._recover(body)
                elif path == "/api/signout":
                    self._signout()
                elif path == "/api/signout-all":
                    self._signout_all()
                elif path.startswith("/api/seat/"):
                    action = path.removeprefix("/api/seat/")
                    run = SEAT_ACTIONS.get(action)
                    if run is None:
                        raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
                    account = self._need_account()
                    store = app.open()
                    try:
                        refused = app.limited(store, account, f"seat/{action}")
                    finally:
                        store.close()
                    if refused is not None:
                        self._send_json(HTTPStatus.OK, refused)
                        return
                    reply = str(run(app.handlers, account.account_id, body))
                    self._send_json(HTTPStatus.OK, {"reply": reply, "refused": reply in REFUSALS})
                elif path.startswith("/api/new/"):
                    account = self._need_account()
                    out = app.new_game(account, path.removeprefix("/api/new/"), body)
                    self._send_json(HTTPStatus.OK, out)
                elif path.startswith("/api/game/"):
                    account = self._need_account()
                    out = app.game(account, path.removeprefix("/api/game/"), body)
                    self._send_json(HTTPStatus.OK, out)
                elif path.startswith("/api/realism/"):
                    account = self._need_account()
                    out = app.realism(account, path.removeprefix("/api/realism/"), body)
                    self._send_json(HTTPStatus.OK, out)
                else:
                    raise ApiError(HTTPStatus.NOT_FOUND, "No such call.")
            except (ApiError, guard.RefusedError) as exc:
                guard.closing(self, exc)
                self._send_json(exc.status, {"error": exc.message})
            except snapshot.WithheldError:
                log.warning("realism reply withheld: canary hit")
                self._send_json(HTTPStatus.OK, {"error": dh.WITHHELD})
            except AccountError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception:
                log.exception("POST %s failed", path)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": dh.BROKEN})

        # --- accounts ----------------------------------------------------------

        def _signup(self, body: dict[str, Any]) -> None:
            if self._address_refused("signup"):
                return
            handle = _text(body, "handle", 32)
            password = body.get("password")
            if not isinstance(password, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, "password must be text.")
            store = app.open()
            try:
                accounts = Accounts(store.conn)
                account, codes = accounts.create(handle, password)
                token = accounts.open_session(account.account_id, app.clock())
            finally:
                store.close()
            log.info("web account created: %s", account.account_id)
            self._send_json(
                HTTPStatus.CREATED,
                {"handle": account.handle, "codes": codes},
                cookie=self._cookie(token, SESSION_DAYS * 86400),
            )

        def _signin(self, body: dict[str, Any]) -> None:
            if self._address_refused("signin"):
                return
            handle = _text(body, "handle", 32)
            password = body.get("password")
            if not isinstance(password, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, "password must be text.")
            if app.signin.throttled(handle):
                raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, "Too many tries. Wait 15 minutes.")
            store = app.open()
            try:
                accounts = Accounts(store.conn)
                account = accounts.sign_in(handle, password)
                if account is None:
                    app.signin.failed(handle)
                    raise ApiError(HTTPStatus.UNAUTHORIZED, "That handle and password don't match.")
                token = accounts.open_session(account.account_id, app.clock())
            finally:
                store.close()
            self._send_json(
                HTTPStatus.OK,
                {"handle": account.handle},
                cookie=self._cookie(token, SESSION_DAYS * 86400),
            )

        def _recover(self, body: dict[str, Any]) -> None:
            if self._address_refused("recover"):
                return
            handle = _text(body, "handle", 32)
            code = _text(body, "code", 20)
            password = body.get("password")
            if not isinstance(password, str):
                raise ApiError(HTTPStatus.BAD_REQUEST, "password must be text.")
            if app.signin.throttled(handle):
                raise ApiError(HTTPStatus.TOO_MANY_REQUESTS, "Too many tries. Wait 15 minutes.")
            store = app.open()
            try:
                accounts = Accounts(store.conn)
                got = accounts.recover(handle, code, password)
                if got is None:
                    app.signin.failed(handle)
                    raise ApiError(HTTPStatus.UNAUTHORIZED, "That handle and code don't match.")
                account, codes = got
                token = accounts.open_session(account.account_id, app.clock())
            finally:
                store.close()
            self._send_json(
                HTTPStatus.OK,
                {"handle": account.handle, "codes": codes},
                cookie=self._cookie(token, SESSION_DAYS * 86400),
            )

        def _signout(self) -> None:
            token = self._token()
            if token:
                store = app.open()
                try:
                    Accounts(store.conn).close_session(token)
                finally:
                    store.close()
            self._send_json(HTTPStatus.OK, {"ok": True}, cookie=self._cookie("", 0))

        # --- map objects and install files -------------------------------------

        def _map_object(self, name: str) -> None:
            """The map object a signed-in account's game names, by its hash."""
            account = self._need_account()
            sha256 = name.removesuffix(".json") if name.endswith(".json") else ""
            store = app.open()
            try:
                link = app.handlers._game_of(store, account.account_id, "status")
                board = None if isinstance(link, str) else load_state(store, link.campaign_id).map
            finally:
                store.close()
            data = None
            if board is not None and board.sha256 == sha256:
                data = maps.map_object(sha256, board.file)
            if data is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
            body, zipped = guard.compress(self, data)
            guard.map_headers(self, len(body), zipped)
            self.end_headers()
            self.wfile.write(body)

        def _assetlinks(self) -> None:
            data = guard.assetlinks()
            if data is None:
                raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
            body, zipped = guard.compress(self, data)
            guard.static_headers(
                self, HTTPStatus.OK, "application/json; charset=utf-8", len(body), ".json", zipped
            )
            self.end_headers()
            self.wfile.write(body)

        def _signout_all(self) -> None:
            account = self._need_account()
            store = app.open()
            try:
                Accounts(store.conn).close_all(account.account_id)
            finally:
                store.close()
            self._send_json(HTTPStatus.OK, {"ok": True}, cookie=self._cookie("", 0))

        # --- static ------------------------------------------------------------

        def _static(self, path: str) -> None:
            rel = path.lstrip("/") or "index.html"
            target = (app.static / rel).resolve()
            if not target.is_relative_to(app.static) or not target.is_file():
                # A client-side route: hand back the shell, which routes itself.
                if "." in Path(rel).name:
                    raise ApiError(HTTPStatus.NOT_FOUND, "Not found.")
                target = app.static / "index.html"
            data = target.read_bytes()
            if path == "/sw.js":
                data = worker.script(app.static, data)
            kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if kind.startswith("text/") or kind in ("application/javascript",):
                kind += "; charset=utf-8"
            if target.suffix == ".js":
                kind = "text/javascript; charset=utf-8"
            if target.suffix == ".webmanifest":
                kind = guard.MANIFEST_TYPE
            data, zipped = guard.compress(self, data)
            guard.static_headers(
                self,
                HTTPStatus.OK,
                kind,
                len(data),
                target.suffix,
                zipped,
                worker=path == "/sw.js",
            )
            self.end_headers()
            self.wfile.write(data)

    return Handler


def serve(app: App, host: str, port: int) -> None:
    mimetypes.add_type("font/woff2", ".woff2")
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    server = ThreadingHTTPServer((host, port), make_handler(app))
    server.daemon_threads = True
    stop = threading.Event()
    threading.Thread(
        target=web_accounts.sweep_daily, args=(app.open, app.clock, stop), daemon=True
    ).start()
    log.info("web client on http://%s:%d/", host, port)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()


__all__ = ["App", "make_handler", "serve"]
