"""Daily political rounds without online advantage (QDY).

The toy table of ``tests/test_fourth_grammar.py`` with ``political_rounds`` on: Ilse
holds the chancellery and decides on the command, Kara holds the command, Tomas holds
Sudland. A wake runs as many world days as the engine's next wake says; each of them is
one round.
"""

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, state_hash
from revisionist.core.ids import EntityId
from revisionist.core.project import project
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import political_round
from revisionist.core.realism.advance import Wake, next_wake
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb, PoliticalAct
from revisionist.core.realism.question import Question, QuestionChoice, QuestionStatus
from revisionist.core.visibility import Visibility
from revisionist.engine import realism_tick
from tests.test_fourth_grammar import Table, ask_tomas, grammar, request
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import COMMAND, ILSE, KARA, OLAV, TOMAS, seat, world
from tests.test_territory_model import CAMPAIGN, refused

World = dict[str, Any]


def rounds(w: World) -> None:
    w["rules"] = sorted({*w["rules"], "political_rounds"})


def table(
    tmp: Path,
    *changes: Callable[[World], None],
    claimed: tuple[EntityId, ...] = (ILSE, KARA, TOMAS),
) -> Table:
    tmp.mkdir(parents=True, exist_ok=True)
    return Table(world(tmp, office_on(BY_PERSON), grammar, rounds, *changes), claimed=claimed)


def closed(g: Table) -> list[date]:
    return [p.on for p in g.payloads(ev.PoliticalRoundClosed)]


def one_day_wakes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every wake one world day long, whatever the engine would have chosen."""

    def short(state: Any, today: date) -> Wake:
        wake = next_wake(state, today)
        return wake.model_copy(update={"to": today + timedelta(days=1), "collapsed_days": 0})

    monkeypatch.setattr("revisionist.engine.realism_tick.next_wake", short)


def asks_by_round(g: Table) -> list[tuple[date | None, str]]:
    """Each round's close and each ask the round routed, in log order."""
    out: list[tuple[date | None, str]] = []
    for e in g.store.read(CAMPAIGN):
        p = e.payload
        if isinstance(p, ev.PoliticalRoundClosed):
            out.append((p.on, "closed"))
        elif isinstance(p, ev.OrderRouted) and p.order.issuer == seat(ILSE):
            out.append((None, p.order.parts[0].ask or ""))
    return out


# --- the round cursor ----------------------------------------------------------------


def test_every_world_day_of_a_wake_closes_one_round(tmp_path: Path) -> None:
    g = table(tmp_path)
    start = g.today
    g.tick()
    days = (g.today - start).days
    assert days > 1
    assert closed(g) == [start + timedelta(days=n) for n in range(1, days + 1)]
    assert g.state.political_round == g.today


def test_rounds_off_closes_no_round_and_files_for_today(tmp_path: Path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    g = Table(world(tmp_path, office_on(BY_PERSON), grammar))
    g.act(ILSE, ask_tomas(g.today))
    g.tick()
    assert closed(g) == []
    assert g.state.political_round is None


def test_a_round_already_closed_takes_no_act(tmp_path: Path) -> None:
    g = table(tmp_path)
    with pytest.raises(pa.ActRefusedError) as today:
        g.act(ILSE, ask_tomas(g.today))
    assert not pa.allowed(g.state, seat(ILSE), ask_tomas(g.today), g.today)
    g.tick()
    with pytest.raises(pa.ActRefusedError) as closed_round:
        g.act(ILSE, ask_tomas(g.today, key="k2"))
    assert str(today.value) == str(closed_round.value) == pa.REFUSAL
    assert g.filed() == []


def test_the_fold_refuses_an_act_for_a_closed_round_and_a_round_closed_twice(
    tmp_path: Path,
) -> None:
    g = table(tmp_path)
    g.tick()
    s = g.state
    today = g.today
    late = PoliticalAct(request=ask_tomas(today), actor=seat(ILSE), filed=today)
    filed = list(g.store.read(CAMPAIGN))[-1]
    s = s.model_copy(update={"last_seq": filed.seq - 1})
    with pytest.raises(FoldError, match="closed round"):
        apply(s, filed.model_copy(update={"payload": ev.PoliticalActFiled(act=late)}))
    with pytest.raises(FoldError, match="closed"):
        apply(s, filed.model_copy(update={"payload": ev.PoliticalRoundClosed(on=today)}))


def test_a_round_needs_the_rule(tmp_path: Path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    g = Table(world(tmp_path, office_on(BY_PERSON), grammar))
    last = list(g.store.read(CAMPAIGN))[-1]
    shut = ev.PoliticalRoundClosed(on=g.today + timedelta(days=1))
    with pytest.raises(FoldError, match="political_rounds"):
        apply(
            g.state.model_copy(update={"last_seq": last.seq - 1}),
            last.model_copy(update={"payload": shut}),
        )
    assert political_round.walk(g.state, g.today + timedelta(days=1)) == []


# --- sealed until the round ----------------------------------------------------------


def test_an_act_filed_after_done_changes_nothing_visible_before_its_round(
    tmp_path: Path,
) -> None:
    quiet = table(tmp_path / "quiet")
    acted = table(tmp_path / "acted")
    later = acted.today + timedelta(days=3)
    acted.act(ILSE, ask_tomas(later))
    for person in (KARA, TOMAS):
        assert project(acted.state, seat(person)) == project(quiet.state, seat(person))
    assert [e.kind for e in acted.store.read(CAMPAIGN)][-1] == "political_act_filed"
    assert acted.payloads(ev.OrderRouted) == []
    acted.tick()
    seen = asks_by_round(acted)
    ask_at = seen.index((None, "Come to Norra."))
    assert seen[ask_at - 1] == (later - timedelta(days=1), "closed")
    assert seen[ask_at + 1] == (later, "closed")


def test_two_acts_on_one_object_filed_either_way_round_alike(tmp_path: Path) -> None:
    on_day = table(tmp_path / "x").today + timedelta(days=1)
    first = ask_tomas(on_day, key="a", words="Come to Norra.")
    second = ask_tomas(on_day, key="b", words="Stay in Sudland.")
    games, replies = [], []
    for name, order in (("ab", (first, second)), ("ba", (second, first))):
        g = table(tmp_path / name)
        said: dict[str, str] = {}
        for r in order:
            try:
                realism_tick.cabinet_action(g.store, CAMPAIGN, seat(ILSE), r)
                said[r.key] = "filed"
            except pa.ActRefusedError as refused:
                said[r.key] = str(refused)
        g.tick()
        games.append(g)
        replies.append(said)
    ab, ba = games
    assert replies[0] == replies[1]
    assert state_hash(ab.state) == state_hash(ba.state)
    assert asks_by_round(ab) == asks_by_round(ba)
    assert project(ab.state, seat(ILSE)) == project(ba.state, seat(ILSE))


# --- wakes of any length -------------------------------------------------------------


def test_one_long_wake_and_one_day_wakes_round_alike(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    long = table(tmp_path / "long")
    start = long.today
    long.act(ILSE, ask_tomas(start + timedelta(days=2), key="a"))
    long.act(ILSE, ask_tomas(start + timedelta(days=4), key="b", words="Bring the levy."))
    long.tick()
    days = (long.today - start).days
    assert days >= 4
    one_day_wakes(monkeypatch)
    short = table(tmp_path / "short")
    short.act(ILSE, ask_tomas(start + timedelta(days=2), key="a"))
    short.act(ILSE, ask_tomas(start + timedelta(days=4), key="b", words="Bring the levy."))
    for _ in range(days):
        short.tick()
    assert short.today == long.today
    assert asks_by_round(short) == asks_by_round(long)


# --- silent and played seats ---------------------------------------------------------


def test_an_act_rounds_alike_for_a_played_and_an_unplayed_seat(tmp_path: Path) -> None:
    played = table(tmp_path / "played")
    code = table(tmp_path / "code", claimed=(ILSE, KARA))
    on_day = played.today + timedelta(days=1)
    for g in (played, code):
        g.act(ILSE, ask_tomas(on_day))
        g.tick()
    assert asks_by_round(played) == asks_by_round(code)


def test_a_silent_decider_is_decided_for_on_the_same_day_played_or_not(tmp_path: Path) -> None:
    played = table(tmp_path / "played")
    code = table(tmp_path / "code", claimed=(KARA, TOMAS))
    made = []
    for g in (played, code):
        opened = g.ask()
        decided = g.until_decided()
        made.append((opened.question.sits, decided.removed, closed(g)[-1]))
    assert made[0] == made[1]


def test_a_decision_filed_daily_still_waits_for_the_sitting(tmp_path: Path) -> None:
    """No quicker removal: a decision filed for the first round after the question opens
    is refused, and one filed for the sitting removes on the sitting's day, not before."""
    g = table(tmp_path)
    opened = g.ask()
    q = opened.question
    early = request(ActVerb.DECIDE, ActObject.QUESTION, q.question_id, ILSE, g.today, choice=True)
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, early)
    tomorrow = early.model_copy(update={"round": g.today + timedelta(days=1), "key": "t"})
    g.act(ILSE, tomorrow)
    g.act(ILSE, early.model_copy(update={"round": q.sits, "key": "s"}))
    made = g.until_decided()
    assert made.removed is True
    posted = [e for e in g.store.read(CAMPAIGN) if isinstance(e.payload, ev.OfficeQuestionDecided)]
    rounds_before = [
        p.on
        for e in g.store.read(CAMPAIGN)
        if isinstance(p := e.payload, ev.PoliticalRoundClosed) and e.seq < posted[0].seq
    ]
    assert max(rounds_before) >= q.sits
    assert not g.state.office_questions
    assert COMMAND in {p.post for p in g.payloads(ev.PostChanged)}


# --- questions -----------------------------------------------------------------------
#
# Norra's army bill: Ilse manages its agenda; Ilse, Kara and Olav vote on it (Olav has no
# seat); it is due on 6 April, may be held back to 12 April at the latest, and a silent
# member counts as against. The pardon is Ilse's alone to decide, carried if she is silent.

V = ActVerb
Q = ActObject.QUESTION
START = date(1900, 4, 2)
DUE, HOLD = date(1900, 4, 6), date(1900, 4, 12)


def bill(**changes: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "key": "army_bill",
        "nation": "norra",
        "title": "The army bill",
        "text": "Raise two more regiments.",
        "managers": ["ilse"],
        "deciders": ["ilse", "kara", "olav"],
        "way": "council",
        "notice_days": 2,
        "due": DUE.isoformat(),
        "hold_until": HOLD.isoformat(),
        "default": False,
    }
    return {**found, **changes}


PARDON = bill(key="pardon", title="The pardon", deciders=["ilse"], way="person", default=True)


def questions(*declared: dict[str, Any]) -> Callable[[World], None]:
    def change(w: World) -> None:
        w["questions"] = list(declared)

    return change


def board(
    tmp: Path,
    *declared: dict[str, Any],
    claimed: tuple[EntityId, ...] = (ILSE, KARA, TOMAS),
) -> Table:
    return table(tmp, questions(*(declared or (bill(),))), claimed=claimed)


def asking(verb: ActVerb, person: EntityId, on: date, key: str = "k1", **params: Any) -> ActRequest:
    return request(verb, Q, params.pop("question", "army_bill"), person, on, key=key, **params)


def until(g: Table, day: date) -> None:
    while g.today < day:
        g.tick()


def question(g: Table, key: str = "army_bill") -> Question:
    return g.state.questions[key]


def decided(g: Table) -> list[tuple[str, bool | None, date | None]]:
    return [
        (p.question.key, p.question.outcome, p.question.decided_on)
        for p in g.payloads(ev.QuestionSet)
        if p.question.status is QuestionStatus.DECIDED
    ]


def question_log(g: Table) -> list[tuple[str, Any]]:
    """Each round's close and each question change, in log order."""
    out: list[tuple[str, Any]] = []
    for e in g.store.read(CAMPAIGN):
        p = e.payload
        if isinstance(p, ev.PoliticalRoundClosed):
            out.append(("closed", p.on))
        elif isinstance(p, ev.QuestionSet):
            out.append(("set", p.question))
        elif isinstance(p, ev.QuestionChoiceCast):
            out.append(("cast", p.choice))
    return out


def refusal(g: Table, person: EntityId, r: ActRequest) -> str:
    with pytest.raises(pa.ActRefusedError) as refused_with:
        g.act(person, r)
    return str(refused_with.value)


def test_questions_need_political_rounds(tmp_path: Path) -> None:
    off = world(tmp_path, office_on(BY_PERSON), grammar, questions(bill()))
    assert "rules: questions need political_rounds" in refused(off)


def test_a_question_is_checked_when_the_world_compiles(tmp_path: Path) -> None:
    bad = (
        bill(nation="ilse"),
        bill(key="lone", way="person"),
        bill(key="late", hold_until="1900-04-05"),
        bill(key="nobody", deciders=["tomas"]),
        bill(key="army_bill"),
    )
    problems = refused(_world(tmp_path, *bad))
    assert "question army_bill: ilse is not a polity" in problems
    assert "question lone: one person decides it alone" in problems
    assert "question late: held back to before it is due" in problems
    assert "question nobody: tomas is not of its nation" in problems
    assert "question army_bill: named twice" in problems


def _world(tmp: Path, *declared: dict[str, Any]) -> Any:
    return world(tmp, office_on(BY_PERSON), grammar, rounds, questions(*declared))


def test_a_declared_question_opens_on_the_start_date(tmp_path: Path) -> None:
    q = question(board(tmp_path, bill(), bill(key="later", raised=False)))
    assert (q.status, q.raised_on, q.due, q.hold_until, q.version) == (
        QuestionStatus.OPEN,
        START,
        DUE,
        HOLD,
        0,
    )
    assert q.deciders == frozenset({ILSE, KARA, OLAV})
    later = question(board(tmp_path / "b", bill(), bill(key="later", raised=False)), "later")
    assert (later.status, later.raised_on) == (QuestionStatus.PENDING, None)


def test_a_council_decides_on_its_due_round_by_majority(tmp_path: Path) -> None:
    g = board(tmp_path)
    g.act(ILSE, asking(V.VOTE, ILSE, DUE, choice=True))
    g.act(KARA, asking(V.VOTE, KARA, DUE, choice=True))
    until(g, DUE + timedelta(days=1))
    assert decided(g) == [("army_bill", True, DUE)]
    log = question_log(g)
    at = next(i for i, (k, _) in enumerate(log) if k == "set")
    assert [v for k, v in log[:at] if k == "closed"][-1] == DUE - timedelta(days=1)
    assert log[at + 1] == ("closed", DUE)


def test_choices_cast_early_still_wait_for_the_due_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    tomorrow = START + timedelta(days=1)
    for person in (ILSE, KARA):
        g.act(person, asking(V.VOTE, person, tomorrow, choice=True))
    until(g, DUE + timedelta(days=1))
    assert decided(g) == [("army_bill", True, DUE)]


def test_every_silent_member_takes_the_world_default(tmp_path: Path) -> None:
    g = board(tmp_path)
    g.act(ILSE, asking(V.VOTE, ILSE, DUE, choice=True))
    until(g, DUE + timedelta(days=1))
    assert decided(g) == [("army_bill", False, DUE)]
    quiet = board(tmp_path / "q", bill(default=True))
    until(quiet, DUE + timedelta(days=1))
    assert decided(quiet) == [("army_bill", True, DUE)]


def test_one_person_decides_her_own_question(tmp_path: Path) -> None:
    g = board(tmp_path, PARDON)
    g.act(ILSE, asking(V.DECIDE, ILSE, DUE, question="pardon", choice=False))
    until(g, DUE + timedelta(days=1))
    assert decided(g) == [("pardon", False, DUE)]
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, asking(V.VOTE, KARA, DUE, question="pardon", choice=True))


def test_raise_opens_a_pending_question_after_its_notice(tmp_path: Path) -> None:
    g = board(tmp_path, bill(raised=False, due="1900-04-03"))
    on = START + timedelta(days=2)
    g.act(ILSE, asking(V.RAISE, ILSE, on))
    until(g, on + timedelta(days=3))
    raised, done = (p.question for p in g.payloads(ev.QuestionSet))
    assert (raised.status, raised.raised_on, raised.due) == (
        QuestionStatus.OPEN,
        on,
        on + timedelta(days=2),
    )
    assert (done.outcome, done.decided_on) == (False, on + timedelta(days=2))


def test_schedule_moves_the_due_round_within_notice_and_hold(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, asking(V.SCHEDULE, ILSE, on, day=date(1900, 4, 9)))
    for bad, key in ((START + timedelta(days=1), "early"), (HOLD + timedelta(days=1), "late")):
        assert refusal(g, ILSE, asking(V.SCHEDULE, ILSE, on, key=key, day=bad)) == pa.REFUSAL
    until(g, date(1900, 4, 10))
    assert question(g).due == date(1900, 4, 9)
    assert decided(g) == [("army_bill", False, date(1900, 4, 9))]


def test_hold_back_is_once_and_to_the_declared_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one_day_wakes(monkeypatch)
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, asking(V.HOLD_BACK, ILSE, on))
    until(g, on + timedelta(days=1))
    q = question(g)
    assert (q.status, q.due, q.held) == (QuestionStatus.OPEN, HOLD, True)
    assert refusal(g, ILSE, asking(V.HOLD_BACK, ILSE, g.today + timedelta(days=1), key="k2"))
    until(g, HOLD + timedelta(days=1))
    assert decided(g) == [("army_bill", False, HOLD)]


def test_amend_rewrites_the_motion_and_voids_choices_cast_on_the_old_one(tmp_path: Path) -> None:
    g = board(tmp_path)
    tomorrow = START + timedelta(days=1)
    for person in (ILSE, KARA):
        g.act(person, asking(V.VOTE, person, tomorrow, choice=True))
    g.act(ILSE, asking(V.AMEND, ILSE, tomorrow + timedelta(days=1), key="k2", words="One more."))
    until(g, DUE + timedelta(days=1))
    q = question(g)
    assert (q.text, q.version) == ("One more.", 1)
    assert decided(g) == [("army_bill", False, DUE)]


def test_force_decision_brings_the_due_round_forward_but_not_past_notice(tmp_path: Path) -> None:
    g = board(tmp_path, bill(due="1900-04-11"))
    on = START + timedelta(days=1)
    g.act(ILSE, asking(V.FORCE_DECISION, ILSE, on))
    until(g, START + timedelta(days=5))
    assert decided(g) == [("army_bill", False, START + timedelta(days=2))]


def test_choices_are_sealed_and_question_changes_go_to_its_nation(tmp_path: Path) -> None:
    g = board(tmp_path)
    g.act(KARA, asking(V.VOTE, KARA, DUE, choice=True))
    until(g, DUE + timedelta(days=1))
    by_kind = {e.kind: e.scope for e in g.store.read(CAMPAIGN)}
    cast = by_kind["question_choice_cast"]
    assert (cast.visibility, cast.known_by) == (Visibility.PRIVATE, frozenset({seat(KARA)}))
    told = by_kind["question_set"]
    assert (told.visibility, told.known_by) == (
        Visibility.RESTRICTED,
        frozenset({seat(ILSE), seat(KARA)}),
    )


AGENDA = (V.RAISE, V.SCHEDULE, V.HOLD_BACK, V.AMEND, V.FORCE_DECISION, V.DECIDE, V.VOTE)


def _params(verb: ActVerb) -> dict[str, Any]:
    by_verb: dict[ActVerb, dict[str, Any]] = {
        V.SCHEDULE: {"day": date(1900, 4, 9)},
        V.AMEND: {"words": "One more."},
        V.DECIDE: {"choice": True, "question": "pardon"},
        V.VOTE: {"choice": True},
        V.RAISE: {"question": "later"},
    }
    return by_verb.get(verb, {})


def _fixture(tmp: Path) -> Table:
    return board(tmp, bill(), PARDON, bill(key="later", raised=False))


@pytest.mark.parametrize("verb", AGENDA)
def test_every_question_verb_is_refused_alike_to_an_outsider_and_on_no_question(
    tmp_path: Path, verb: ActVerb
) -> None:
    """Unauthorized and fog twin: Tomas, of Sudland, and a question that does not exist
    read the same refusal, and nothing is filed."""
    g = _fixture(tmp_path)
    on = START + timedelta(days=1)
    before = g.count()
    outsider = refusal(g, TOMAS, asking(verb, TOMAS, on, **_params(verb)))
    unknown = refusal(g, ILSE, asking(verb, ILSE, on, **{**_params(verb), "question": "none"}))
    assert outsider == unknown == pa.REFUSAL
    assert g.count() == before


@pytest.mark.parametrize("verb", AGENDA)
def test_every_question_verb_files_once_under_one_key(tmp_path: Path, verb: ActVerb) -> None:
    g = _fixture(tmp_path)
    r = asking(verb, ILSE, START + timedelta(days=1), **_params(verb))
    g.act(ILSE, r)
    after = g.count()
    g.act(ILSE, r)
    assert g.count() == after


@pytest.mark.parametrize("verb", AGENDA)
def test_every_question_verb_is_refused_once_its_question_is_decided(
    tmp_path: Path, verb: ActVerb
) -> None:
    """Stale: the question was decided on its due round; an act on it is refused, and one
    on a question still pending is refused by every verb but raise."""
    g = _fixture(tmp_path)
    until(g, HOLD + timedelta(days=1))
    which = "later" if verb is V.RAISE else _params(verb).get("question", "army_bill")
    if verb is V.RAISE:
        g.act(ILSE, asking(V.RAISE, ILSE, g.today + timedelta(days=1), question="later"))
        until(g, g.today + timedelta(days=2))
    r = asking(verb, ILSE, g.today + timedelta(days=1), key="late", **_params(verb))
    assert question(g, which).status is not QuestionStatus.PENDING
    assert refusal(g, ILSE, r) == pa.REFUSAL


@pytest.mark.parametrize("verb", AGENDA)
def test_every_question_verb_changes_its_question(tmp_path: Path, verb: ActVerb) -> None:
    """The positive fixture: each verb, taken by the seat that may, moves its question."""
    g = _fixture(tmp_path)
    which = _params(verb).get("question", "army_bill")
    before = question(g, which)
    on = START + timedelta(days=1)
    g.act(ILSE, asking(verb, ILSE, on, **_params(verb)))
    until(g, on + timedelta(days=1))
    changed = [
        p
        for p in g.payloads(ev.QuestionSet)
        if p.question.key == which and p.question.status is not QuestionStatus.DECIDED
    ]
    cast = [p for p in g.payloads(ev.QuestionChoiceCast) if p.choice.question == which]
    assert (changed and changed[-1].question != before) or cast


def test_two_question_acts_filed_either_way_round_alike(tmp_path: Path) -> None:
    on = START + timedelta(days=1)
    first = asking(V.SCHEDULE, ILSE, on, key="a", day=date(1900, 4, 9))
    second = asking(V.HOLD_BACK, ILSE, on, key="b")
    vote_k = asking(V.VOTE, KARA, on, key="c", choice=True)
    games, replies = [], []
    for name, order in (("ab", (first, second, vote_k)), ("ba", (vote_k, second, first))):
        g = board(tmp_path / name)
        said: dict[str, str] = {}
        for r in order:
            person = KARA if r.key == "c" else ILSE
            try:
                g.act(person, r)
                said[r.key] = "filed"
            except pa.ActRefusedError as refused_with:
                said[r.key] = str(refused_with)
        until(g, HOLD + timedelta(days=1))
        games.append(g)
        replies.append(said)
    ab, ba = games
    assert replies[0] == replies[1]
    assert state_hash(ab.state) == state_hash(ba.state)
    assert question_log(ab) == question_log(ba)


def test_one_long_wake_and_one_day_wakes_decide_alike(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def play(g: Table) -> None:
        g.act(ILSE, asking(V.VOTE, ILSE, DUE, choice=True))
        g.act(ILSE, asking(V.HOLD_BACK, ILSE, START + timedelta(days=3), key="h"))
        g.act(KARA, asking(V.VOTE, KARA, START + timedelta(days=1), key="v", choice=True))

    long = board(tmp_path / "long")
    play(long)
    until(long, HOLD + timedelta(days=1))
    one_day_wakes(monkeypatch)
    short = board(tmp_path / "short")
    play(short)
    while short.today < long.today:
        short.tick()
    assert short.today == long.today
    assert question_log(short) == question_log(long)
    assert decided(long) == [("army_bill", True, HOLD)]


def test_a_silent_member_is_decided_for_alike_played_or_not(tmp_path: Path) -> None:
    played = board(tmp_path / "played")
    code = board(tmp_path / "code", claimed=(ILSE, TOMAS))
    for g in (played, code):
        g.act(ILSE, asking(V.VOTE, ILSE, DUE, choice=True))
        until(g, DUE + timedelta(days=1))
    assert decided(played) == decided(code) == [("army_bill", False, DUE)]


def test_the_fold_keeps_questions_to_their_rule_and_their_members(tmp_path: Path) -> None:
    g = board(tmp_path)
    last = list(g.store.read(CAMPAIGN))[-1]
    state = g.state.model_copy(update={"last_seq": last.seq - 1})

    def fold(s: Any, payload: ev.Payload) -> Any:
        return apply(s, last.model_copy(update={"payload": payload}))

    q = question(g)
    done = q.model_copy(
        update={"status": QuestionStatus.DECIDED, "outcome": True, "decided_on": DUE}
    )
    after = fold(state, ev.QuestionSet(question=done))
    with pytest.raises(FoldError, match="question army_bill is not open"):
        fold(after.model_copy(update={"last_seq": last.seq - 1}), ev.QuestionSet(question=done))
    stranger = QuestionChoice(
        question="army_bill", person=TOMAS, seat=seat(TOMAS), version=0, choice=True, cast=DUE
    )
    with pytest.raises(FoldError, match="does not decide question army_bill"):
        fold(state, ev.QuestionChoiceCast(choice=stranger))
    with pytest.raises(FoldError, match="keeps its key, nation, members and terms"):
        fold(state, ev.QuestionSet(question=q.model_copy(update={"default": True})))
