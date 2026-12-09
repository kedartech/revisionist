"""Task-bound cross-service force loans (LON).

The raising table of ``tests/test_fourth_raising.py`` (the budget of
``tests/test_fourth_budgets.py``, Dag at the hill wing under the army) with
``arrangements`` and ``force_loans`` on. Norra's loan terms: an answer waits 4 days, no
loan runs past 60 days, an appeal costs the borrower 1 of the superior's regard, a silent
lender lends and a silent superior orders. Kara, at the levy command (the army's office),
commands the levy, a land piece; Olav holds the admiralty (the navy's office); Ilse the
chancellery, which splits the budget.

Worked example: on 10 May Olav asks the levy command for a land force to hold the harbour
until 30 May, for the 12 May round. The request waits for Kara until 16 May. Kara lends
the levy on 14 May: the loan is lent and runs to 30 May, the levy stays Kara's to command
and is never Olav's, and Olav is shown the levy, its kind and where it is. On 30 May the
loan expires and nothing has moved.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply
from revisionist.core.ids import FeatureId
from revisionist.core.realism import force_loan as fl
from revisionist.core.realism import ladder
from revisionist.core.realism import political_action as pa
from revisionist.core.state import Rule, State
from tests.test_fourth_arrangements import arranged
from tests.test_fourth_budgets import ADMIRALTY, PLAYED, H, V, admiralty, budgeted, economic
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_raising import DAG, LEVY_COMMAND, lower, raising
from tests.test_fourth_rounds import World, one_day_wakes, table, until
from tests.test_posts import CHANCELLERY, ILSE, KARA, OLAV, TOMAS, seat
from tests.test_realism_command import LEVY
from tests.test_territory_model import CAMPAIGN, refused

MAY_10, MAY_12, MAY_14 = date(1900, 5, 10), date(1900, 5, 12), date(1900, 5, 14)
MAY_16, MAY_20, MAY_30 = date(1900, 5, 16), date(1900, 5, 20), date(1900, 5, 30)
TASK = "hold_the_harbour"


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def terms(**fields: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "nation": "norra",
        "reply_days": 4,
        "longest_days": 60,
        "standing_cost": 1,
        "lender_default": "lend",
        "superior_default": "order",
    }
    return {**found, **fields}


def loaning(*declared: dict[str, Any]) -> Any:
    def edit(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "force_loans"})
        w["loans"] = list(declared or (terms(),))

    return edit


def board(tmp: Path, *changes: Any) -> Table:
    return table(
        tmp,
        admiralty,
        economic,
        budgeted(),
        raising(),
        lower,
        arranged(),
        loaning(),
        *changes,
        claimed=(*PLAYED, DAG),
    )


def ask(
    person: Any, on: date, lender: Any, key: str = "l1", force: str = "land", ends: date = MAY_30
) -> Any:
    return request(V.ORDER, H, lender, person, on, key=key, task=TASK, force=force, day=ends)


def step(person: Any, on: date, lender: Any, lid: str, key: str, **params: Any) -> Any:
    return request(V.ORDER, H, lender, person, on, key=key, loan=lid, **params)


def loans(state: State) -> list[fl.Loan]:
    return sorted(state.force_loans.values(), key=lambda x: x.loan_id)


def commanders(state: State, fid: FeatureId) -> set[Any]:
    return {p for p, c in state.cards.items() if any(fid in d.forces for d in c.authority)}


def asked(tmp: Path, *changes: Any, by: Any = OLAV, of: Any = LEVY_COMMAND) -> tuple[Table, str]:
    g = board(tmp, *changes)
    until(g, MAY_10)
    g.act(by, ask(by, MAY_12, of))
    until(g, MAY_12)
    (x,) = loans(g.state)
    return g, x.loan_id


# --- declaring ------------------------------------------------------------------------


def test_loan_terms_need_the_rule_and_a_budgeted_nation_once(tmp_path: Path) -> None:
    from tests.test_posts import world

    def off(w: World) -> None:
        w["rules"] = [r for r in w["rules"] if r != "force_loans"]
        w["loans"] = [terms(), terms(), terms(nation="tomas")]

    problems = refused(
        world(tmp_path, admiralty, economic, budgeted(), raising(), arranged(), loaning(), off)
    )
    assert "rules: loan terms need force_loans" in problems
    assert "loan terms norra: named twice" in problems
    assert "loan terms tomas: tomas has no budget" in problems


def test_off_the_rule_holds_no_loan_state(tmp_path: Path) -> None:
    from tests.test_fourth_raising import board as raising_board

    g = raising_board(tmp_path)
    until(g, MAY_10)
    assert g.state.loan_terms == {} and g.state.force_loans == {}
    assert "loan_terms" not in g.state.model_dump(mode="json")
    assert "force_loans" not in g.state.model_dump(mode="json")
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND))


# --- the worked example ---------------------------------------------------------------


def test_the_lender_picks_the_piece_keeps_command_and_the_loan_expires(tmp_path: Path) -> None:
    g, lid = asked(tmp_path)
    (x,) = loans(g.state)
    assert (x.status, x.due, x.piece_id, x.lender_post, x.task) == (
        fl.Status.ASKED,
        MAY_16,
        None,
        LEVY_COMMAND,
        TASK,
    )
    had = commanders(g.state, LEVY)
    assert KARA in had and OLAV not in had
    g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", piece_id=LEVY))
    until(g, MAY_14)
    (x,) = loans(g.state)
    assert (x.status, x.piece_id, x.due, x.ends) == (fl.Status.LENT, LEVY, MAY_30, MAY_30)
    assert commanders(g.state, LEVY) == had
    until(g, date(1900, 5, 29))
    assert loans(g.state)[0].status is fl.Status.LENT
    until(g, MAY_30)
    (x,) = loans(g.state)
    assert x.status is fl.Status.EXPIRED
    assert commanders(g.state, LEVY) == had


def test_the_lender_is_shown_the_task_and_the_borrower_the_piece_alone(tmp_path: Path) -> None:
    g, lid = asked(tmp_path)
    assert fl.seen_by(g.state, seat(KARA))[lid].task == TASK
    g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", piece_id=LEVY))
    until(g, MAY_14)
    (shown,) = fl.progress(g.state, seat(OLAV))
    levy = g.state.features[LEVY]
    assert (shown.status, shown.piece_id, shown.at, shown.ends) == (
        fl.Status.LENT,
        LEVY,
        levy.places[0],
        MAY_30,
    )
    assert set(shown.model_dump()) == {"loan_id", "status", "piece_id", "kind", "at", "ends"}
    assert fl.progress(g.state, seat(KARA)) == []


def test_a_lent_loan_ends_when_the_borrower_is_done_or_the_lender_takes_it_back(
    tmp_path: Path,
) -> None:
    for sub, who, want in (("done", OLAV, fl.Status.DONE), ("back", KARA, fl.Status.REVOKED)):
        g, lid = asked(tmp_path / sub)
        g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", piece_id=LEVY))
        until(g, MAY_14)
        had = commanders(g.state, LEVY)
        g.act(who, step(who, MAY_16, LEVY_COMMAND, lid, "e1", choice=False))
        until(g, MAY_16)
        (x,) = loans(g.state)
        assert x.status is want and commanders(g.state, LEVY) == had
        with pytest.raises(pa.ActRefusedError):
            g.act(OLAV, step(OLAV, MAY_20, LEVY_COMMAND, lid, "e2", choice=False))


def test_the_borrower_may_not_lend_or_end_what_is_not_lent(tmp_path: Path) -> None:
    g, lid = asked(tmp_path)
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, step(OLAV, MAY_14, LEVY_COMMAND, lid, "o1", piece_id=LEVY))
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, step(OLAV, MAY_14, LEVY_COMMAND, lid, "o2", choice=False))


def test_no_loan_runs_past_the_longest_or_without_an_end_day(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    for key, ends in (("a", date(1900, 7, 12)), ("b", MAY_12)):
        with pytest.raises(pa.ActRefusedError):
            g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND, key=key, ends=ends))
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND, key="c", force="space"))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, ask(KARA, MAY_12, LEVY_COMMAND, key="d"))


# --- refusal and appeal ---------------------------------------------------------------


def _regard(state: State, of: Any, toward: Any) -> int:
    return ladder.regard_of(state.relationships, of, toward)


def test_a_refusal_is_appealed_once_to_the_common_superior_and_charged_once(
    tmp_path: Path,
) -> None:
    g, lid = asked(tmp_path)
    g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", choice=False))
    until(g, MAY_14)
    (x,) = loans(g.state)
    assert (x.status, x.due) == (fl.Status.REFUSED, date(1900, 5, 18))
    before = _regard(g.state, ILSE, OLAV)
    g.act(OLAV, step(OLAV, date(1900, 5, 15), LEVY_COMMAND, lid, "p1", choice=True))
    g.act(OLAV, step(OLAV, date(1900, 5, 15), LEVY_COMMAND, lid, "p2", choice=True))
    until(g, date(1900, 5, 15))
    (x,) = loans(g.state)
    assert (x.status, x.superior, x.charged) == (fl.Status.APPEALED, CHANCELLERY, True)
    assert _regard(g.state, ILSE, OLAV) == before - 1
    assert fl.scope(g.state, x).known_by == {seat(OLAV), seat(KARA), seat(ILSE)}
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, step(OLAV, MAY_16, LEVY_COMMAND, lid, "p3", choice=True))
    g.act(ILSE, step(ILSE, MAY_16, LEVY_COMMAND, lid, "i1", choice=True))
    until(g, MAY_16)
    (x,) = loans(g.state)
    assert (x.status, x.due) == (fl.Status.ORDERED, MAY_20)
    until(g, MAY_20)
    (x,) = loans(g.state)
    assert (x.status, x.piece_id) == (fl.Status.LENT, LEVY)
    assert _regard(g.state, ILSE, OLAV) == before - 1
    appeals = [p for p in g.payloads(ev.LoanSet) if p.loan.status is fl.Status.APPEALED]
    assert len(appeals) == 1


def test_only_the_actual_common_superior_rules_on_an_appeal(tmp_path: Path) -> None:
    """Dag, under the levy command, borrows of the admiralty: the nearest office over both
    is the chancellery, not Dag's own chief."""
    g, lid = asked(tmp_path, by=DAG, of=ADMIRALTY)
    g.act(OLAV, step(OLAV, MAY_14, ADMIRALTY, lid, "o1", choice=False))
    until(g, MAY_14)
    g.act(DAG, step(DAG, date(1900, 5, 15), ADMIRALTY, lid, "d1", choice=True))
    until(g, date(1900, 5, 15))
    (x,) = loans(g.state)
    assert (x.status, x.superior) == (fl.Status.APPEALED, CHANCELLERY)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, step(KARA, MAY_16, ADMIRALTY, lid, "k1", choice=True))
    g.act(ILSE, step(ILSE, MAY_16, ADMIRALTY, lid, "i1", choice=False))
    until(g, MAY_16)
    assert loans(g.state)[0].status is fl.Status.CLOSED


def test_with_no_common_superior_a_refusal_closes(tmp_path: Path) -> None:
    g, lid = asked(tmp_path, by=ILSE)
    g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", choice=False))
    until(g, MAY_14)
    (x,) = loans(g.state)
    assert x.status is fl.Status.CLOSED
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, step(ILSE, date(1900, 5, 15), LEVY_COMMAND, lid, "i1", choice=True))


def test_one_open_request_per_borrower_and_lender(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND, key="a"))
    g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND, key="b"))
    until(g, MAY_12)
    assert len(loans(g.state)) == 1
    with pytest.raises(pa.ActRefusedError):
        g.act(OLAV, ask(OLAV, MAY_14, LEVY_COMMAND, key="c"))


# --- silence --------------------------------------------------------------------------


@pytest.mark.parametrize("default", ["lend", "refuse"])
def test_a_silent_lender_takes_the_worlds_default_on_the_due_day(
    tmp_path: Path, default: str
) -> None:
    def defaulting(w: World) -> None:
        w["loans"] = [terms(lender_default=default)]

    g, _ = asked(tmp_path, defaulting)
    until(g, date(1900, 5, 15))
    assert loans(g.state)[0].status is fl.Status.ASKED
    until(g, MAY_16)
    (x,) = loans(g.state)
    want = (fl.Status.LENT, LEVY) if default == "lend" else (fl.Status.REFUSED, None)
    assert (x.status, x.piece_id) == want
    assert len([p for p in g.payloads(ev.LoanSet) if p.on == MAY_16]) == 1


@pytest.mark.parametrize("default", ["order", "refuse"])
def test_a_silent_superior_takes_the_worlds_default_on_the_due_day(
    tmp_path: Path, default: str
) -> None:
    def defaulting(w: World) -> None:
        w["loans"] = [terms(superior_default=default)]

    g, lid = asked(tmp_path, defaulting)
    g.act(KARA, step(KARA, MAY_14, LEVY_COMMAND, lid, "k1", choice=False))
    until(g, MAY_14)
    g.act(OLAV, step(OLAV, date(1900, 5, 15), LEVY_COMMAND, lid, "p1", choice=True))
    until(g, date(1900, 5, 18))
    assert loans(g.state)[0].status is fl.Status.APPEALED
    until(g, date(1900, 5, 19))
    want = fl.Status.ORDERED if default == "order" else fl.Status.CLOSED
    assert loans(g.state)[0].status is want


def test_an_absent_lender_with_no_piece_of_the_class_reads_as_a_refusal(tmp_path: Path) -> None:
    """A twin: Kara refuses a land loan on the due day with the levy in hand, or is silent
    on a sea loan with no sea piece at all. Olav is told the same either way."""

    def run(sub: str, force: str, refuse: bool) -> dict[str, Any]:
        g = board(tmp_path / sub)
        until(g, MAY_10)
        g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND, force=force))
        until(g, MAY_12)
        (x,) = loans(g.state)
        if refuse:
            g.act(KARA, step(KARA, MAY_16, LEVY_COMMAND, x.loan_id, "k1", choice=False))
        until(g, MAY_16)
        shown = fl.seen_by(g.state, seat(OLAV))[x.loan_id]
        return shown.model_dump(exclude={"loan_id", "force"})

    assert run("refused", "land", refuse=True) == run("absent", "sea", refuse=False)


# --- sealed, ordered, told to its offices ---------------------------------------------


def test_filing_a_then_b_and_b_then_a_give_the_same_outcome(tmp_path: Path) -> None:
    def run(sub: str, order: tuple[Any, Any]) -> list[tuple[str, fl.Status, Any]]:
        g = board(tmp_path / sub)
        until(g, MAY_10)
        for who in order:
            g.act(who, ask(who, MAY_12, LEVY_COMMAND, key="a"))
        until(g, MAY_16)
        return sorted((x.borrower, x.status, x.piece_id) for x in loans(g.state))

    assert run("ab", (OLAV, DAG)) == run("ba", (DAG, OLAV))


def test_an_act_filed_changes_nothing_before_its_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(OLAV, ask(OLAV, MAY_12, LEVY_COMMAND))
    assert g.state.force_loans == {}


def test_a_loan_is_told_to_its_offices_alone(tmp_path: Path) -> None:
    g, _ = asked(tmp_path)
    (x,) = loans(g.state)
    assert fl.scope(g.state, x).known_by == {seat(OLAV), seat(KARA)}
    assert fl.seen_by(g.state, seat(DAG)) == {}
    assert fl.seen_by(g.state, seat(ILSE)) == {}


def test_a_loan_set_without_the_rule_or_after_it_ended_does_not_fold(tmp_path: Path) -> None:
    g, _ = asked(tmp_path)
    until(g, MAY_30)
    (x,) = loans(g.state)
    assert x.status is fl.Status.EXPIRED
    s = g.state
    last = next(e for e in reversed(list(g.store.read(CAMPAIGN))) if e.seq == s.last_seq)
    again = x.model_copy(update={"status": fl.Status.LENT})
    off = s.model_copy(update={"rules": s.rules - {Rule.FORCE_LOANS}})
    for state, why in ((s, "already"), (off, "force_loans rule")):
        with pytest.raises(FoldError, match=why):
            apply(
                state.model_copy(update={"last_seq": last.seq - 1}),
                last.model_copy(update={"payload": ev.LoanSet(loan=again, on=MAY_30)}),
            )


def test_the_rest_of_the_nation_is_never_told(tmp_path: Path) -> None:
    g, _ = asked(tmp_path)
    assert fl.seen_by(g.state, seat(TOMAS)) == {}
    told = [e for e in g.store.read(CAMPAIGN) if e.kind == "loan_set"]
    assert told and all(seat(TOMAS) not in e.scope.known_by for e in told)
