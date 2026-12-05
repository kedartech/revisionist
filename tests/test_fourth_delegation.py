"""A post holder's revocable, bounded grant (DLG).

The toy table of ``tests/test_fourth_arrangements.py`` with ``delegations`` on and the
army bill of ``tests/test_fourth_rounds.py`` open: Ilse holds the chancellery, which her
arrangement lets delegate, manages the bill's agenda and sits on its council with Kara and
Olav. Kara holds the command and is played; Olav holds no post. Ilse lends Kara some of
what she holds on the bill; Kara's acts under the grant are taken on Ilse's authority.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply
from revisionist.core.ids import EntityId
from revisionist.core.realism import delegation as dlg
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.delegation import Delegation
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb, Handover
from revisionist.core.state import State
from tests.test_fourth_arrangements import arranged, norra
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_rounds import START, World, bill, one_day_wakes, questions, table, until
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import CHANCELLERY, COMMAND, ILSE, KARA, OLAV, TOMAS, world
from tests.test_territory_model import CAMPAIGN, created, refused

V = ActVerb
Q = ActObject.QUESTION
P = ActObject.POST
BILL = "army_bill"
DAY = START + timedelta(days=1)


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def delegating(w: World) -> None:
    w["rules"] = sorted({*w["rules"], "delegations"})


def board(tmp: Path, *more: Any, delegate: tuple[str, ...] = ("norra_chancellery",)) -> Table:
    return table(
        tmp,
        questions(bill()),
        arranged(norra(delegation=list(delegate))),
        delegating,
        *more,
    )


def hand(
    to: EntityId,
    verbs: frozenset[ActVerb],
    on: date = DAY,
    days: int = 10,
    key: str = "h1",
    holder: EntityId = ILSE,
    post: str = str(CHANCELLERY),
    report: bool = False,
    thing: str = BILL,
) -> ActRequest:
    terms = Handover(
        object=Q, object_id=thing, verbs=verbs, until=on + timedelta(days=days), report=report
    )
    return request(V.HAND_OVER, P, post, holder, on, key=key, person=to, handover=terms)


def take(which: str, on: date, key: str = "t1", holder: EntityId = ILSE) -> ActRequest:
    return request(V.TAKE_BACK, P, str(CHANCELLERY), holder, on, key=key, delegation=which)


def under(
    grant: str, verb: ActVerb, person: EntityId, on: date, key: str = "u1", **params: Any
) -> ActRequest:
    r = request(verb, Q, BILL, person, on, key=key, **params)
    return r.model_copy(update={"grant": grant})


def lent(g: Table) -> Delegation:
    (only,) = g.state.delegations.values()
    return only


def granted(tmp: Path, verbs: frozenset[ActVerb] = frozenset({V.SCHEDULE}), **kw: Any) -> Table:
    """The grant handed over at ``DAY`` and folded; the next open round is ``NEXT``."""
    g = board(tmp)
    g.act(ILSE, hand(KARA, verbs, **kw))
    until(g, DAY)
    return g


NEXT = DAY + timedelta(days=1)


# --- off by default ---------------------------------------------------------------------


def test_a_world_without_delegations_stores_none_and_refuses_hand_over(tmp_path: Path) -> None:
    g = table(tmp_path / "g", questions(bill()), arranged(norra(delegation=["norra_chancellery"])))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, hand(KARA, frozenset({V.SCHEDULE})))
    (tmp_path / "w").mkdir()
    _, state = created(world(tmp_path / "w", office_on(BY_PERSON)))
    assert state.delegations == {}
    assert "delegations" not in state.model_dump(mode="json")


def test_delegations_need_arrangements(tmp_path: Path) -> None:
    from tests.test_fourth_grammar import grammar
    from tests.test_fourth_rounds import rounds

    off = world(tmp_path, office_on(BY_PERSON), grammar, rounds, delegating)
    assert any("delegations" in p and "arrangements" in p for p in refused(off))


# --- handing over ------------------------------------------------------------------------


def test_a_hand_over_lends_a_subset_and_moves_no_post(tmp_path: Path) -> None:
    g = granted(tmp_path, frozenset({V.SCHEDULE, V.VOTE}))
    d = lent(g)
    assert (d.grantor_post, d.grantor, d.grantee, d.object_id) == (CHANCELLERY, ILSE, KARA, BILL)
    assert (d.verbs, d.starts, d.ends) == (
        frozenset({V.SCHEDULE, V.VOTE}),
        DAY,
        DAY + timedelta(days=10),
    )
    s = g.state
    from revisionist.core.realism import posts

    assert (posts.holder(s, CHANCELLERY), posts.holder(s, COMMAND)) == (ILSE, KARA)


def test_a_superset_of_the_holder_s_own_authority_is_refused(tmp_path: Path) -> None:
    """Grant escalation. Mutant: allow any verb the matrix names on the object."""
    g = board(tmp_path)
    for i, verbs in enumerate(({V.DECIDE}, {V.SCHEDULE, V.DECIDE}, {V.APPOINT})):
        with pytest.raises(pa.ActRefusedError):
            g.act(ILSE, hand(KARA, frozenset(verbs), key=f"x{i}"))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, hand(KARA, frozenset({V.SCHEDULE}), days=dlg.MAX_DAYS + 1, key="long"))
    until(g, DAY + timedelta(days=1))
    assert g.state.delegations == {}


def test_only_an_office_the_arrangement_lets_delegate_hands_over(tmp_path: Path) -> None:
    g = board(tmp_path, delegate=("levy_command",))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, hand(KARA, frozenset({V.VOTE})))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, hand(TOMAS, frozenset({V.VOTE}), post=str(COMMAND), key="h2"))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, hand(ILSE, frozenset({V.AMEND}), holder=KARA, post=str(COMMAND), key="h3"))
    until(g, DAY + timedelta(days=1))
    assert g.state.delegations == {}


def test_a_grant_is_lent_only_within_the_nation(tmp_path: Path) -> None:
    g = board(tmp_path)
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, hand(TOMAS, frozenset({V.VOTE})))
    until(g, DAY + timedelta(days=1))
    assert g.state.delegations == {}


def test_no_re_delegation(tmp_path: Path) -> None:
    """Recursive grant. Kara's command may delegate too, so only re-lending refuses her.

    Mutant: a grantee lends on what he holds under a grant."""
    g = board(tmp_path, delegate=("norra_chancellery", "levy_command"))
    g.act(ILSE, hand(KARA, frozenset({V.SCHEDULE})))
    until(g, DAY)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, under(lent(g).delegation_id, V.HAND_OVER, KARA, NEXT))
    on = DAY + timedelta(days=2)
    with pytest.raises(pa.ActRefusedError):
        g.act(
            KARA,
            hand(OLAV, frozenset({V.SCHEDULE}), on=on, holder=KARA, post=str(COMMAND), key="h9"),
        )
    until(g, on + timedelta(days=1))
    assert len(g.state.delegations) == 1


# --- acting under a grant -----------------------------------------------------------------


def test_the_grantee_acts_only_with_what_was_lent(tmp_path: Path) -> None:
    g = granted(tmp_path, frozenset({V.HOLD_BACK}))
    key = lent(g).delegation_id
    on = NEXT
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, under(key, V.SCHEDULE, KARA, on, key="no"))
    g.act(KARA, under(key, V.HOLD_BACK, KARA, on))
    until(g, on + timedelta(days=1))
    assert g.state.questions[BILL].held


def test_a_grantor_who_leaves_his_post_ends_the_grant(tmp_path: Path) -> None:
    """Holder change. Mutant: the grant keeps authorizing after its maker loses the post."""
    g = granted(tmp_path, frozenset({V.HOLD_BACK}))
    d = lent(g)
    s = g.state
    from revisionist.core.realism import posts

    assert dlg.live(s, d, DAY + timedelta(days=1))
    gone = _holder_moved(s, OLAV)
    assert posts.holder(gone, CHANCELLERY) == OLAV
    assert not dlg.live(gone, d, DAY + timedelta(days=1))
    assert [p.delegation.closed for p in _walked(gone, DAY + timedelta(days=1))] == [
        DAY + timedelta(days=1)
    ]


def _holder_moved(state: State, to: EntityId) -> State:
    from revisionist.core.realism import posts

    for p in posts.change(state, CHANCELLERY, to, DAY, posts.PostCause.APPOINTED):
        state = _fold(state, p)
    return state


def _fold(state: State, p: ev.Payload) -> State:
    from tests.fixtures import envelope

    return apply(
        state, envelope(state.last_seq + 1, p).model_copy(update={"campaign_id": CAMPAIGN})
    )


def _walked(state: State, day: date) -> list[ev.DelegationSet]:
    return [p for p in dlg.walk(state, day) if isinstance(p, ev.DelegationSet)]


def test_an_expired_grant_authorizes_nothing_and_is_closed(tmp_path: Path) -> None:
    """Mutant: keep the expired right."""
    g = granted(tmp_path, frozenset({V.HOLD_BACK}), days=1)
    key = lent(g).delegation_id
    after = DAY + timedelta(days=3)
    until(g, after)
    assert lent(g).closed == DAY + timedelta(days=2)
    with pytest.raises(pa.ActRefusedError) as expired:
        g.act(KARA, under(key, V.HOLD_BACK, KARA, after))
    with pytest.raises(pa.ActRefusedError) as unknown:
        g.act(KARA, under("NOSUCHGRANT", V.HOLD_BACK, KARA, after, key="u2"))
    assert str(expired.value) == str(unknown.value) == pa.REFUSAL


# --- revocation ----------------------------------------------------------------------------


def test_a_revocation_lands_after_the_notice_and_earlier_acts_stand(tmp_path: Path) -> None:
    g = granted(tmp_path, frozenset({V.HOLD_BACK}), days=30)
    key = lent(g).delegation_id
    told = NEXT
    act_on = told + timedelta(days=1)
    g.act(KARA, under(key, V.HOLD_BACK, KARA, act_on))
    g.act(ILSE, take(key, told))
    until(g, told + timedelta(days=1))
    d = lent(g)
    assert (d.told, d.revoked_on) == (told, told + timedelta(days=dlg.NOTICE_DAYS))
    until(g, act_on + timedelta(days=1))
    assert g.state.questions[BILL].held
    sets = g.payloads(ev.DelegationSet)
    assert [p.on for p in sets][:2] == [DAY, told]
    assert d.revoked_on is not None
    until(g, d.revoked_on + timedelta(days=1))
    assert lent(g).closed == d.revoked_on


def test_only_the_grant_s_maker_takes_it_back_and_only_once(tmp_path: Path) -> None:
    g = granted(tmp_path, frozenset({V.HOLD_BACK}), days=30)
    key = lent(g).delegation_id
    on = NEXT
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, take(key, on, holder=KARA))
    g.act(ILSE, take(key, on))
    until(g, on + timedelta(days=1))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, take(key, on + timedelta(days=1), key="t2"))


# --- the log ---------------------------------------------------------------------------------


def test_the_fold_refuses_a_changed_grant(tmp_path: Path) -> None:
    g = granted(tmp_path)
    d = lent(g)
    wider = d.model_copy(update={"verbs": frozenset({V.SCHEDULE, V.VOTE})})
    with pytest.raises(FoldError):
        _fold(g.state, ev.DelegationSet(delegation=wider, on=DAY))
    twice = d.model_copy(update={"closed": DAY})
    closed = _fold(g.state, ev.DelegationSet(delegation=twice, on=DAY))
    with pytest.raises(FoldError):
        _fold(closed, ev.DelegationSet(delegation=twice, on=DAY))


def test_the_grant_is_told_only_to_its_two_seats(tmp_path: Path) -> None:
    g = granted(tmp_path)
    from revisionist.engine.realism_tick import _scope_of

    sc = _scope_of(g.state, ev.DelegationSet(delegation=lent(g), on=DAY))
    from tests.test_posts import seat

    assert sc.known_by == frozenset({seat(ILSE), seat(KARA)})


# --- fog -------------------------------------------------------------------------------------


def _seen(g: Table, person: EntityId) -> list[str]:
    """Every event the person's seat may read, less the tick's whole-state digest, which
    moves with any hidden event of any item."""
    from tests.test_posts import seat

    mine = seat(person)
    return [
        e.payload.model_dump_json()
        for e in g.store.read(CAMPAIGN)
        if e.scope.visible_to(mine) and e.kind != "tick_closed"
    ]


def test_an_outsider_sees_the_same_world_whether_or_not_a_grant_was_made(
    tmp_path: Path,
) -> None:
    """Hidden grant twins: Tomas's events and refusals are identical."""
    made, none = board(tmp_path / "a"), board(tmp_path / "b")
    made.act(ILSE, hand(KARA, frozenset({V.HOLD_BACK})))
    for g in (made, none):
        until(g, NEXT)
    key = lent(made).delegation_id
    assert _seen(made, TOMAS) == _seen(none, TOMAS)
    texts = []
    for g in (made, none):
        with pytest.raises(pa.ActRefusedError) as no:
            g.act(TOMAS, under(key, V.HOLD_BACK, TOMAS, NEXT + timedelta(days=1)))
        texts.append(str(no.value))
    assert texts == [pa.REFUSAL, pa.REFUSAL]


def test_a_report_never_shows_a_sealed_pending_act(tmp_path: Path) -> None:
    """Report-scope twins: Ilse's sealed vote for the due round is not in Kara's report."""
    from tests.test_fourth_rounds import DUE
    from tests.test_posts import seat

    voted, quiet = (granted(tmp_path / x, frozenset({V.HOLD_BACK}), report=True) for x in "ab")
    voted.act(ILSE, request(V.VOTE, Q, BILL, ILSE, DUE, key="v1", choice=True))
    for g in (voted, quiet):
        until(g, NEXT)
    reports = [dlg.report(g.state, seat(KARA), NEXT) for g in (voted, quiet)]
    assert reports[0] == reports[1]
    assert [q.key for q in reports[0]] == [BILL]
    assert dlg.report(voted.state, seat(TOMAS), NEXT) == ()


def test_filing_order_changes_nothing(tmp_path: Path) -> None:
    """A-then-B and B-then-A: Kara's act under the grant and Ilse's revocation, one round."""
    out = []
    for name, ilse_first in (("a", True), ("b", False)):
        g = granted(tmp_path / name, frozenset({V.HOLD_BACK}), days=30)
        key = lent(g).delegation_id
        acts = [
            (ILSE, take(key, NEXT)),
            (KARA, under(key, V.HOLD_BACK, KARA, NEXT)),
        ]
        for person, r in acts if ilse_first else reversed(acts):
            g.act(person, r)
        until(g, NEXT + timedelta(days=1))
        out.append((g.state.questions[BILL], g.state.delegations))
    assert out[0] == out[1]
    assert out[0][0].held
