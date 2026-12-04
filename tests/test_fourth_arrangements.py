"""A nation's arrangement, changed only by consent (ARG).

The toy table of ``tests/test_fourth_rounds.py`` with ``arrangements`` on: the
chancellery (Ilse) consents to every change in council, and both the chancellery and the
command (Kara) hold a portfolio, so either may raise a change. A change raised on a round
is decided on its due round by the consent holders of the day it was raised, and takes
effect at the next round.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, state_hash
from revisionist.core.ids import EntityId
from revisionist.core.realism import arrangement as arr
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.arrangement import Arrangement, Permission
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb
from revisionist.core.realism.question import QuestionStatus
from revisionist.core.state import State
from revisionist.engine import realism_tick
from revisionist.engine.store import load_state
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_rounds import START, World, one_day_wakes, rounds, table, until
from tests.test_fourth_switches import CAMPAIGN as CAMPAIGN_1941
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import CHANCELLERY, COMMAND, ILSE, KARA, NORRA, TOMAS, world
from tests.test_territory_model import CAMPAIGN, created, refused

V = ActVerb
Q = ActObject.QUESTION
NOTICE = 2


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def change(key: str, permission: str = "consent", **moves: list[str]) -> dict[str, Any]:
    return {
        "key": key,
        "title": f"The {key.replace('_', ' ')}",
        "text": "Change who holds a permission.",
        "permission": permission,
        "give": moves.get("give", []),
        "take": moves.get("take", []),
        "notice_days": NOTICE,
        "default": False,
    }


SHARE = change("share_consent", give=["levy_command"])
CENSOR = change("censor_command", "censor", give=["levy_command"])
HAND_OVER = change("hand_consent", give=["levy_command"], take=["norra_chancellery"])


def norra(*changes: dict[str, Any], **fields: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "nation": "norra",
        "way": "council",
        "consent": ["norra_chancellery"],
        "portfolio": ["norra_chancellery", "levy_command"],
        "changes": list(changes or (SHARE,)),
    }
    return {**found, **fields}


def arranged(*declared: dict[str, Any]) -> Any:
    def edit(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "arrangements"})
        w["arrangements"] = list(declared or (norra(),))

    return edit


def board(tmp: Path, *declared: dict[str, Any]) -> Table:
    return table(tmp, arranged(*declared))


def raising(
    person: EntityId, on: date, which: str = "share_consent", key: str = "k1"
) -> ActRequest:
    return request(V.RAISE, Q, which, person, on, key=key)


def voting(person: EntityId, on: date, which: str, choice: bool, key: str = "v1") -> ActRequest:
    return request(V.VOTE, Q, which, person, on, key=key, choice=choice)


def now(g: Table) -> Arrangement:
    return g.state.arrangements[NORRA]


def sets(g: Table) -> list[tuple[str, int, bool]]:
    """Each arrangement change in log order: the change, the version after, settled."""
    out = []
    for p in g.payloads(ev.ArrangementSet):
        found = p.arrangement.proposal(p.proposal)
        assert found is not None
        out.append((p.proposal, p.arrangement.version, found.settled))
    return out


# --- declaring ------------------------------------------------------------------------


def test_the_world_declares_each_permission_by_office(tmp_path: Path) -> None:
    g = board(tmp_path)
    a = now(g)
    assert (a.consent, a.portfolio, a.delegation, a.censor) == (
        frozenset({CHANCELLERY}),
        frozenset({CHANCELLERY, COMMAND}),
        frozenset(),
        frozenset(),
    )
    assert (a.version, [p.key for p in a.proposals]) == (0, ["share_consent"])


def test_an_arrangement_needs_its_rule_and_names_only_its_nations_offices(
    tmp_path: Path,
) -> None:
    def no_rule(w: World) -> None:
        w["arrangements"] = [norra()]

    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
    off = world(tmp_path / "a", office_on(BY_PERSON), rounds, no_rule)
    assert "rules: arrangements need the arrangements rule" in refused(off)
    bad = world(
        tmp_path / "b",
        office_on(BY_PERSON),
        rounds,
        arranged(
            norra(
                change("odd", give=["levy_command"], take=["levy_command"]),
                change("empty"),
                consent=["norra"],
            )
        ),
    )
    problems = refused(bad)
    assert "arrangement norra: norra is not an office" in problems
    assert "arrangement norra: change odd gives and takes one office" in problems
    assert "arrangement norra: change empty gives or takes nothing" in problems


def test_a_world_without_arrangements_stores_none(tmp_path: Path) -> None:
    _, state = created(world(tmp_path, office_on(BY_PERSON)))
    assert state.arrangements == {}
    assert "arrangements" not in state.model_dump(mode="json")


# --- consent ---------------------------------------------------------------------------


def test_a_change_carried_takes_effect_whole_at_the_next_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on))
    until(g, on + timedelta(days=1))
    q = g.state.questions["share_consent"]
    assert (q.status, q.deciders, q.due) == (
        QuestionStatus.OPEN,
        frozenset({ILSE}),
        on + timedelta(days=NOTICE),
    )
    assert now(g).consent == frozenset({CHANCELLERY})
    g.act(ILSE, voting(ILSE, q.due, "share_consent", True))
    until(g, q.due + timedelta(days=2))
    assert g.state.questions["share_consent"].outcome is True
    assert now(g).consent == frozenset({CHANCELLERY, COMMAND})
    assert now(g).version == 1
    assert sets(g) == [("share_consent", 0, False), ("share_consent", 1, True)]


def test_the_change_s_holder_does_not_consent_to_it(tmp_path: Path) -> None:
    """Kara raises giving her own office consent; only the chancellery decides it."""
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on))
    until(g, on + timedelta(days=1))
    due = g.state.questions["share_consent"].due
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, voting(KARA, due, "share_consent", True))
    until(g, due + timedelta(days=2))
    assert g.state.questions["share_consent"].outcome is False
    assert now(g).consent == frozenset({CHANCELLERY})


def test_a_change_refused_leaves_every_permission_as_it_was(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, raising(ILSE, on))
    until(g, on + timedelta(days=1))
    due = g.state.questions["share_consent"].due
    g.act(ILSE, voting(ILSE, due, "share_consent", False))
    until(g, due + timedelta(days=2))
    a = now(g)
    assert (a.consent, a.version) == (frozenset({CHANCELLERY}), 0)
    assert a.proposal("share_consent") == a.proposal("share_consent").model_copy(  # type: ignore[union-attr]
        update={"against": 0, "settled": True}
    )


def test_only_a_portfolio_holder_raises_and_only_once(tmp_path: Path) -> None:
    g = board(tmp_path, norra(portfolio=["levy_command"]))
    on = START + timedelta(days=1)
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, raising(ILSE, on))
    with pytest.raises(pa.ActRefusedError):
        g.act(TOMAS, raising(TOMAS, on))
    g.act(KARA, raising(KARA, on))
    until(g, on + timedelta(days=1))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, raising(KARA, g.today + timedelta(days=1), key="k2"))


def test_two_changes_carried_together_never_mix(tmp_path: Path) -> None:
    """Both raised against the same arrangement and carried on one round: the first in
    key order takes effect, the second finds it changed and is void."""
    g = board(tmp_path, norra(SHARE, HAND_OVER))
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on, "share_consent"))
    g.act(KARA, raising(KARA, on, "hand_consent", key="k2"))
    until(g, on + timedelta(days=1))
    due = on + timedelta(days=NOTICE)
    for n, which in enumerate(("share_consent", "hand_consent")):
        g.act(ILSE, voting(ILSE, due, which, True, key=f"v{n}"))
    until(g, due + timedelta(days=2))
    assert all(g.state.questions[k].outcome for k in ("hand_consent", "share_consent"))
    a = now(g)
    assert (a.consent, a.version) == (frozenset({COMMAND}), 1)
    assert sets(g)[-2:] == [("hand_consent", 1, True), ("share_consent", 1, True)]


def test_a_change_raised_against_an_arrangement_since_moved_is_void(tmp_path: Path) -> None:
    """Both raised on version 0 and both carried: the censor change, first in key order,
    moves the arrangement, so the consent change finds it moved and takes nothing."""
    g = board(tmp_path, norra(SHARE, CENSOR))
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on, "share_consent"))
    g.act(KARA, raising(KARA, on, "censor_command", key="k2"))
    until(g, on + timedelta(days=1))
    due = on + timedelta(days=NOTICE)
    for n, which in enumerate(("share_consent", "censor_command")):
        g.act(ILSE, voting(ILSE, due, which, True, key=f"v{n}"))
    until(g, due + timedelta(days=2))
    a = now(g)
    assert (a.censor, a.consent, a.version) == (
        frozenset({COMMAND}),
        frozenset({CHANCELLERY}),
        1,
    )
    assert sets(g)[-2:] == [("censor_command", 1, True), ("share_consent", 1, True)]


def test_each_permission_moves_alone(tmp_path: Path) -> None:
    g = board(tmp_path, norra(CENSOR))
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on, "censor_command"))
    until(g, on + timedelta(days=1))
    g.act(ILSE, voting(ILSE, on + timedelta(days=NOTICE), "censor_command", True))
    until(g, on + timedelta(days=NOTICE + 2))
    a = now(g)
    assert (a.censor, a.consent, a.portfolio) == (
        frozenset({COMMAND}),
        frozenset({CHANCELLERY}),
        frozenset({CHANCELLERY, COMMAND}),
    )
    assert a.offices(Permission.CENSOR) == frozenset({COMMAND})


# --- the fold --------------------------------------------------------------------------


def test_the_fold_takes_a_change_only_as_the_arrangement_makes_it(tmp_path: Path) -> None:
    g = board(tmp_path)
    s: State = g.state
    last = list(g.store.read(CAMPAIGN))[-1]
    a = now(g)
    forged = a.model_copy(update={"consent": frozenset({COMMAND})})
    with pytest.raises(FoldError, match="raised with its question"):
        apply(
            s.model_copy(update={"last_seq": last.seq - 1}),
            last.model_copy(
                update={"payload": ev.ArrangementSet(arrangement=forged, proposal="share_consent")}
            ),
        )
    with pytest.raises(ValueError, match="not waiting to settle"):
        arr.settled(a, "share_consent", True)


# --- order, absence and revalidation ---------------------------------------------------


def carry_both(tmp: Path, order: tuple[str, ...]) -> Table:
    g = board(tmp, norra(SHARE, HAND_OVER))
    on = START + timedelta(days=1)
    for which in order:
        g.act(KARA, raising(KARA, on, which, key=f"k-{which}"))
    until(g, on + timedelta(days=1))
    due = on + timedelta(days=NOTICE)
    for which in order:
        g.act(ILSE, voting(ILSE, due, which, True, key=f"v-{which}"))
    until(g, due + timedelta(days=2))
    return g


def test_filing_a_then_b_or_b_then_a_ends_the_same(tmp_path: Path) -> None:
    ab = carry_both(tmp_path / "ab", ("share_consent", "hand_consent"))
    ba = carry_both(tmp_path / "ba", ("hand_consent", "share_consent"))
    assert sets(ab) == sets(ba)
    assert now(ab) == now(ba)
    assert ab.payloads(ev.ArrangementSet) == ba.payloads(ev.ArrangementSet)


def refused_change(tmp: Path, *, absent: bool) -> Table:
    g = board(tmp)
    on = START + timedelta(days=1)
    g.act(KARA, raising(KARA, on))
    until(g, on + timedelta(days=1))
    due = g.state.questions["share_consent"].due
    assert due is not None
    if not absent:
        g.act(ILSE, voting(ILSE, due, "share_consent", False))
    until(g, due + timedelta(days=2))
    return g


def test_an_absent_consent_holder_s_default_fires_on_its_due_day(tmp_path: Path) -> None:
    """Ilse never acts: the change's default (refuse) decides it on its due day, and every
    outward notice is the one a refusal she filed would have made."""
    gone = refused_change(tmp_path / "gone", absent=True)
    there = refused_change(tmp_path / "there", absent=False)
    q = gone.state.questions["share_consent"]
    assert (q.outcome, q.decided_on) == (False, q.due)
    assert q == there.state.questions["share_consent"]
    assert gone.payloads(ev.ArrangementSet) == there.payloads(ev.ArrangementSet)
    assert (now(gone).consent, now(gone).version) == (frozenset({CHANCELLERY}), 0)


def test_a_refused_change_shows_no_one_how_its_voters_chose(tmp_path: Path) -> None:
    g = refused_change(tmp_path, absent=False)
    events = list(g.store.read(CAMPAIGN))
    choices = [(e.scope, e.payload) for e in events if isinstance(e.payload, ev.QuestionChoiceCast)]
    assert choices
    assert all(scope.known_by == {p.choice.seat} for scope, p in choices)
    for e in events:
        if isinstance(e.payload, ev.ArrangementSet):
            assert "choice" not in e.payload.model_dump_json()


def test_an_act_due_after_a_change_is_judged_under_the_new_arrangement(
    tmp_path: Path,
) -> None:
    """Kara files a second raise for the round her portfolio is taken away: that round
    settles the change first, so her filed act is refused there and raises nothing."""
    drop = change("drop_command", "portfolio", take=["levy_command"])
    g = board(tmp_path, norra(drop, SHARE))
    on = START + timedelta(days=1)
    g.act(ILSE, raising(ILSE, on, "drop_command"))
    until(g, on + timedelta(days=1))
    due = on + timedelta(days=NOTICE)
    g.act(ILSE, voting(ILSE, due, "drop_command", True))
    g.act(KARA, raising(KARA, due + timedelta(days=1), "share_consent", key="k2"))
    until(g, due + timedelta(days=3))
    assert now(g).portfolio == frozenset({CHANCELLERY})
    assert "share_consent" not in g.state.questions
    assert [k for k, _, _ in sets(g)] == ["drop_command", "drop_command"]


def test_a_stored_1941_game_wakes_with_no_amendment_and_the_same_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_fourth_switches import SEATED, WOKEN, _stored

    monkeypatch.undo()  # the shipped wake length, as the stored game had it
    store = _stored(tmp_path)
    assert state_hash(load_state(store, CAMPAIGN_1941)) == SEATED
    before = len(list(store.read(CAMPAIGN_1941)))
    realism_tick.run_realism_tick(store, CAMPAIGN_1941)
    woken = list(store.read(CAMPAIGN_1941))[before:]
    assert [e for e in woken if isinstance(e.payload, ev.CardAmended)] == []
    after = load_state(store, CAMPAIGN_1941)
    assert (after.arrangements, state_hash(after)) == ({}, WOKEN)
