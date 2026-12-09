"""A bounded moving opposition (OPM).

The toy table of ``tests/test_fourth_rounds.py`` with ``political_opposition`` on: Olav of
Norra, whom nobody plays, manages Norra's army bill alongside Ilse and is the one
opponent. From 3 April every three days, and a day after a bill he can see is raised, he
takes the first of his moves the grammar lets him: raise the bill (refused, it is already
open), else hold it back. The act is filed sealed for the next day's round, through the
same check a player's act goes through, and the round resolves it. Code picks; a test may
inject the pick; no model is asked.
"""

from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from revisionist.core import events as ev
from revisionist.core import sealing
from revisionist.core.fold import state_hash
from revisionist.core.ids import EntityId
from revisionist.core.realism import opposition
from revisionist.core.realism.advance import next_wake
from revisionist.core.realism.effect import ActVerb, PoliticalAct
from revisionist.core.realism.opposition import Move, Opposition
from revisionist.core.realism.question import QuestionStatus
from revisionist.core.state import Rule
from revisionist.core.visibility import Visibility
from revisionist.core.world_compile import WorldError
from revisionist.engine import realism_tick
from revisionist.engine.store import load_state
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_group_actions import tabled
from tests.test_fourth_rounds import DUE, HOLD, START, Q, bill, questions, table
from tests.test_posts import ILSE, KARA, OLAV, TOMAS, seat
from tests.test_territory_model import CAMPAIGN

World = dict[str, Any]

FIRST = START + timedelta(days=1)
"""3 April: Olav's first day."""
HOLD_BACK: World = {"verb": "hold_back", "question": "army_bill"}
RAISE: World = {"verb": "raise", "question": "army_bill"}
FORCE: World = {"verb": "force_decision", "question": "army_bill"}


def opposed(
    *moves: World,
    start: date = FIRST,
    every_days: int = 3,
    delay_days: int = 1,
    on: bool = True,
) -> Callable[[World], None]:
    """Olav an opponent with ``moves``; ``political_opposition`` and what it rests on on,
    unless ``on`` is false. The switch also needs a card with answers: Olav's one answer is
    a quiet deal far after the table's days."""

    def change(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "political_programs", "group_actions"})
        if on:
            w["rules"] = sorted({*w["rules"], "political_opposition"})
        olav = next(c for c in w["cards"] if c["person"] == "olav")
        olav["opposition"] = {
            "start": start.isoformat(),
            "every_days": every_days,
            "delay_days": delay_days,
            "moves": list(moves or (RAISE, HOLD_BACK)),
        }
        olav["aims"] = ["Bring the cabinet down."]
        olav["authority"] = [{"name": "talks", "effects": ["deal"]}]
        olav["answers"] = [
            {
                "key": "quiet",
                "aim": 1,
                "when": {"every_days": 90, "start": "1900-12-01"},
                "act": {
                    "effect": {
                        "kind": "deal",
                        "counterparty": "kara",
                        "ask": ["quiet"],
                        "offer": ["quiet"],
                    }
                },
                "delay_days": 0,
                "cooldown_days": 90,
            }
        ]

    return change


def board(
    tmp: Path,
    *changes: Callable[[World], None],
    claimed: tuple[EntityId, ...] = (ILSE, KARA, TOMAS),
) -> Table:
    return table(
        tmp,
        tabled("group_actions"),
        questions(bill(managers=["ilse", "olav"])),
        *(changes or (opposed(),)),
        claimed=claimed,
    )


@pytest.fixture(autouse=True)
def one_day_wakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every wake one world day long, whatever the engine would have chosen."""
    wake = next_wake

    def short(state: Any, today: date) -> Any:
        return wake(state, today).model_copy(
            update={"to": today + timedelta(days=1), "collapsed_days": 0}
        )

    monkeypatch.setattr("revisionist.engine.realism_tick.next_wake", short)


def acts_of(g: Table, person: EntityId) -> list[PoliticalAct]:
    return [
        e.payload.act
        for e in g.filed()
        if isinstance(e.payload, ev.PoliticalActFiled)
        and g.state.seats[e.payload.act.actor].embodies == person
    ]


def days(g: Table, n: int) -> None:
    for _ in range(n):
        g.tick()


# --- the opponent moves ------------------------------------------------------------


def test_an_unplayed_opponent_files_its_first_allowed_move_sealed_for_a_later_round(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    days(g, 1)
    assert g.today == FIRST
    (act,) = acts_of(g, OLAV)
    assert (act.request.verb, act.request.round, act.filed) == (
        ActVerb.HOLD_BACK,
        FIRST + timedelta(days=1),
        FIRST,
    )
    assert not g.state.questions["army_bill"].held
    days(g, 1)
    q = g.state.questions["army_bill"]
    assert (q.held, q.due) == (True, HOLD)


def test_an_opponent_initiates_a_pending_question(tmp_path: Path) -> None:
    """Initiative, not a nudge: the bill sits pending until Olav raises it."""
    g = table(
        tmp_path,
        tabled("group_actions"),
        questions(bill(managers=["ilse", "olav"], raised=False)),
        opposed(RAISE, HOLD_BACK),
        claimed=(ILSE, KARA, TOMAS),
    )
    assert g.state.questions["army_bill"].status is QuestionStatus.PENDING
    days(g, 1)
    assert [a.request.verb for a in acts_of(g, OLAV)] == [ActVerb.RAISE]
    assert g.state.questions["army_bill"].status is QuestionStatus.PENDING
    days(g, 1)
    q = g.state.questions["army_bill"]
    assert (q.status, q.raised_on) == (QuestionStatus.OPEN, FIRST + timedelta(days=1))


def test_a_question_outside_the_opponents_picture_stirs_nothing(tmp_path: Path) -> None:
    """Sudland's border bill, raised on 2 April, is not Olav's to see: with his cadence far
    off, the day after it he does not move, though raising his own pending bill is open
    to him. Norra's bill raised the same day moves him."""
    border = bill(
        key="border_bill",
        nation="sudland",
        title="The border bill",
        managers=["tomas"],
        deciders=["tomas"],
        way="person",
    )
    late = opposed(RAISE, HOLD_BACK, start=date(1900, 6, 1))
    unseen = table(
        tmp_path / "unseen",
        tabled("group_actions"),
        questions(bill(managers=["ilse", "olav"], raised=False), border),
        late,
        claimed=(ILSE, KARA, TOMAS),
    )
    seen_ = table(
        tmp_path / "seen",
        tabled("group_actions"),
        questions(bill(managers=["ilse", "olav"]), border),
        late,
        claimed=(ILSE, KARA, TOMAS),
    )
    days(unseen, 1)
    days(seen_, 1)
    assert unseen.state.questions["border_bill"].raised_on == START
    assert acts_of(unseen, OLAV) == []
    assert [a.request.verb for a in acts_of(seen_, OLAV)] == [ActVerb.HOLD_BACK]


def test_initiative_runs_on_the_cadence_before_anything_to_react_to(tmp_path: Path) -> None:
    """Not a purely reactive baseline: with a two-day reaction delay the bill raised on
    2 April would stir Olav on 4 April, but his cadence moves him on 3 April."""
    g = board(tmp_path, opposed(HOLD_BACK, delay_days=2))
    days(g, 1)
    assert [(a.filed, a.request.round) for a in acts_of(g, OLAV)] == [
        (FIRST, FIRST + timedelta(days=2))
    ]


def test_the_reaction_delay_is_one_constant_whoever_raised_the_question(
    tmp_path: Path,
) -> None:
    g = board(tmp_path, opposed(HOLD_BACK, start=date(1900, 6, 1), delay_days=1))
    days(g, 1)
    (o_seat,) = [s.seat_id for s in g.state.seats.values() if s.embodies == OLAV]
    (_, held) = opposition.opponents(g.state)[0]
    assert opposition.stirred(g.state, held, o_seat, START + timedelta(days=1))
    assert not opposition.stirred(g.state, held, o_seat, START + timedelta(days=2))
    two = held.model_copy(update={"delay_days": 2})
    assert opposition.stirred(g.state, two, o_seat, START + timedelta(days=2))


def test_a_scripted_choice_is_taken_and_one_outside_the_allowed_set_files_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pick is injected through the tick: no model, and a pick the grammar did not
    offer (a mutant bypassing permissions) files nothing."""
    walk = opposition.walk
    seen: list[list[ActVerb]] = []

    def last(person: EntityId, allowed: Sequence[Move]) -> Move | None:
        seen.append([m.verb for m in allowed])
        return allowed[-1]

    def bypass(person: EntityId, allowed: Sequence[Move]) -> Move | None:
        return Move(verb=ActVerb.RAISE, question="army_bill")  # refused by the grammar

    monkeypatch.setattr(opposition, "walk", lambda state, day: walk(state, day, choose=last))
    g = board(tmp_path, opposed(RAISE, HOLD_BACK, FORCE))
    days(g, 1)
    assert seen == [[ActVerb.HOLD_BACK, ActVerb.FORCE_DECISION]]
    assert [a.request.verb for a in acts_of(g, OLAV)] == [ActVerb.FORCE_DECISION]

    monkeypatch.setattr(opposition, "walk", lambda state, day: walk(state, day, choose=bypass))
    g = board(tmp_path / "bypass", opposed(RAISE, HOLD_BACK, FORCE))
    days(g, 4)
    assert acts_of(g, OLAV) == []


def test_an_opponent_files_at_most_once_a_day(tmp_path: Path) -> None:
    g = board(tmp_path)
    days(g, 1)
    assert len(acts_of(g, OLAV)) == 1
    picks: list[EntityId] = []

    def again(person: EntityId, allowed: Sequence[Move]) -> Move | None:
        picks.append(person)
        return allowed[-1] if allowed else None

    (o_seat,) = [s.seat_id for s in g.state.seats.values() if s.embodies == OLAV]
    assert opposition.stirred(g.state, opposition.opponents(g.state)[0][1], o_seat, FIRST)
    assert opposition.walk(g.state, FIRST, choose=again) == []
    assert picks == []


# --- red twins: claimed, off, private ---------------------------------------------------


def test_a_claimed_opponent_is_played_and_not_moved(tmp_path: Path) -> None:
    def playable(w: World) -> None:
        next(c for c in w["cards"] if c["person"] == "olav")["playable"] = True
        w["roster"].append(
            {
                "entity": "olav",
                "pitch": "The colonel who wants the bill held.",
                "reach": "The Norra Levy.",
                "composite": True,
            }
        )

    g = board(tmp_path, opposed(), playable, claimed=(ILSE, KARA, TOMAS, OLAV))
    days(g, 4)
    assert acts_of(g, OLAV) == []
    assert opposition.people(g.state) == [OLAV]


def test_with_the_switch_off_nobody_moves_and_the_card_carries_nothing(
    tmp_path: Path,
) -> None:
    g = board(tmp_path, opposed(on=False))
    days(g, 4)
    assert acts_of(g, OLAV) == []
    assert g.state.cards[OLAV].opposition is None
    assert opposition.opponents(g.state) == []


def test_with_the_switch_off_a_card_carrying_an_opposition_moves_nobody(
    tmp_path: Path,
) -> None:
    """The rule, not only the compiler, keeps the opponent still: the same state with
    the switch taken out files nothing on a day his cadence falls on."""
    g = board(tmp_path)
    days(g, 1)
    later = FIRST + timedelta(days=3)
    assert opposition.walk(g.state, later) != []
    off = g.state.model_copy(update={"rules": g.state.rules - {Rule.POLITICAL_OPPOSITION}})
    assert off.cards[OLAV].opposition is not None
    assert opposition.opponents(off) == []
    assert opposition.walk(off, later) == []


def seen(g: Table, person: EntityId) -> list[tuple[str, str]]:
    """What ``person``'s seat may read of the log: what is no admin read, and what is
    scoped to it and sealed to nobody else. A tick's closing state hash is left out: it is
    a digest of the whole state, sealed acts included, for any act and not only Olav's."""
    me = seat(person)
    return [
        (e.kind, e.payload.model_dump_json())
        for e in g.store.read(CAMPAIGN)
        if e.kind != "tick_closed"
        and (
            not sealing.needs_admin_read(e)
            or (
                e.scope.visibility is not Visibility.PUBLIC
                and me in e.scope.known_by
                and sealing.seal_holder(e) in (None, me)
            )
        )
    ]


def test_the_opponents_intent_stays_sealed_until_its_round_resolves(tmp_path: Path) -> None:
    """Twins that differ only in Olav's pick: what Ilse may read is the same the day he
    files, and differs once the round resolves the act."""
    hold = board(tmp_path / "hold", opposed(HOLD_BACK))
    force = board(tmp_path / "force", opposed(FORCE))
    days(hold, 1)
    days(force, 1)
    assert [a.request.verb for a in acts_of(hold, OLAV)] == [ActVerb.HOLD_BACK]
    assert [a.request.verb for a in acts_of(force, OLAV)] == [ActVerb.FORCE_DECISION]
    assert seen(hold, ILSE) == seen(force, ILSE)
    assert "political_act_filed" not in [k for k, _ in seen(hold, ILSE)][-20:]
    days(hold, 1)
    days(force, 1)
    assert seen(hold, ILSE) != seen(force, ILSE)
    assert hold.state.questions["army_bill"].held
    assert force.state.questions["army_bill"].status is QuestionStatus.DECIDED


def test_a_private_sealed_cabinet_act_leaves_the_opponents_moves_the_same(
    tmp_path: Path,
) -> None:
    """Twins that differ in one sealed act of Ilse's, due on 5 April: Olav's acts and dates,
    and what Kara may read, are the same until it resolves."""
    quiet = board(tmp_path / "quiet")
    acted = board(tmp_path / "acted")
    acted.act(
        ILSE,
        request(ActVerb.AMEND, Q, "army_bill", ILSE, date(1900, 4, 5), words="Raise one."),
    )

    def olav(g: Table) -> list[tuple[str, date, date]]:
        return [(a.request.verb.value, a.filed, a.request.round) for a in acts_of(g, OLAV)]

    for _ in range(2):
        quiet.tick()
        acted.tick()
        assert olav(quiet) == olav(acted) != []
        assert seen(quiet, KARA) == seen(acted, KARA)
        assert seen(quiet, OLAV) == seen(acted, OLAV)


# --- the world file ---------------------------------------------------------------------


def test_more_than_two_opponents_are_refused(tmp_path: Path) -> None:
    def three(w: World) -> None:
        for person in ("ilse", "kara", "tomas"):
            card = next(c for c in w["cards"] if c["person"] == person)
            card["opposition"] = {
                "start": FIRST.isoformat(),
                "every_days": 3,
                "delay_days": 1,
                "moves": [HOLD_BACK],
            }

    with pytest.raises(WorldError, match="at most 2 opponents"):
        board(tmp_path, opposed(), three)


def test_a_move_on_a_question_the_opponent_does_not_manage_is_refused(
    tmp_path: Path,
) -> None:
    with pytest.raises(WorldError, match="olav does not manage it"):
        table(
            tmp_path,
            tabled("group_actions"),
            questions(bill()),
            opposed(),
        )
    with pytest.raises(WorldError, match="opposition raise no_bill: no such question"):
        board(tmp_path / "none", opposed({"verb": "raise", "question": "no_bill"}))


@pytest.mark.parametrize("verb", ["vote", "decide", "schedule"])
def test_an_opponent_takes_only_agenda_verbs(verb: str) -> None:
    with pytest.raises(ValidationError, match="an opponent may not"):
        Move(verb=ActVerb(verb), question="army_bill")
    with pytest.raises(ValidationError, match="carries words"):
        Move(verb=ActVerb.AMEND, question="army_bill")
    assert Opposition(start=FIRST, every_days=1, delay_days=1, moves=(Move(**HOLD_BACK),))


def test_due_and_hold_dates_are_the_toy_bills() -> None:
    assert (DUE, HOLD) == (date(1900, 4, 6), date(1900, 4, 12))


# --- stored games -----------------------------------------------------------------------


def test_a_stored_1941_game_wakes_with_no_amendment_and_the_same_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_fourth_switches import CAMPAIGN as CAMPAIGN_1941
    from tests.test_fourth_switches import SEATED, WOKEN, _stored

    monkeypatch.undo()  # the shipped wake length, as the stored game had it
    store = _stored(tmp_path)
    assert state_hash(load_state(store, CAMPAIGN_1941)) == SEATED
    before = len(list(store.read(CAMPAIGN_1941)))
    realism_tick.run_realism_tick(store, CAMPAIGN_1941)
    woken = list(store.read(CAMPAIGN_1941))[before:]
    assert [e for e in woken if isinstance(e.payload, ev.CardAmended)] == []
    after = load_state(store, CAMPAIGN_1941)
    assert state_hash(after) == WOKEN
    assert all(c.opposition is None for c in after.cards.values())
