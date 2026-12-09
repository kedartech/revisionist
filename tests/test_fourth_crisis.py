"""One cabinet crisis (CRS).

The arrangement table of ``tests/test_fourth_arrangements.py`` with ``political_programs``
and ``cabinet_crisis`` on. Norra has one program with two measures that no day's state
carries by itself. The world's one crisis, the levy question, starts with a crisis
mandate to Ilse on the history event of 3 April. Two roles answer it: the chancellery
(Ilse), which may back or stall the general, and the levy command (Kara), which may
comply or resign. Two rounds, two days from a round's fixing to its draw.

Worked example: the history event fires on 3 April and the mandate reaches Ilse; the
crisis is set that day and its first round fixed in the next wake's walk, on 4 April,
due 6 April. Ilse backs the general and Kara complies; the table gives only the outcome
"resolved" weight, so the draw is certain, the crisis closes on 6 April, the reform
measure is enacted and one dated paper reaches the Norra seats.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, replay, state_hash
from revisionist.core.realism import cabinet_crisis as crs
from revisionist.core.realism.program import MeasureStatus
from revisionist.core.state import Rule
from revisionist.engine import realism_tick
from revisionist.engine.realism_tick import _scope_of
from tests.test_fourth_arrangements import arranged
from tests.test_fourth_cabinet_command import _event
from tests.test_fourth_grammar import Table, grammar
from tests.test_fourth_rounds import World, one_day_wakes, rounds, until
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import ILSE, KARA, NORRA, TOMAS, seat, world
from tests.test_territory_model import CAMPAIGN, refused

APR_3, APR_4, APR_6, APR_8, APR_9 = (date(1900, 4, d) for d in (3, 4, 6, 8, 9))
ALIVE = {"check": "entity_is", "entity": "ilse", "status": "active"}
NEVER = {"check": "entity_is", "entity": "ilse", "status": "dissolved"}
REFORM: World = {
    "key": "reform",
    "nation": "norra",
    "public_summary": "The levy reformed.",
    "measures": [
        {"key": "reform", "outcome_condition": NEVER},
        {"key": "purge", "outcome_condition": NEVER},
    ],
}
CRISIS: World = {
    "key": "levy_question",
    "name": "The levy question",
    "nation": "norra",
    "mandate": "levy_crisis",
    "rounds": 2,
    "notice_days": 2,
    "roles": [
        {
            "key": "chancellery",
            "post": "norra_chancellery",
            "choices": ["back", "stall"],
            "default": "stall",
        },
        {
            "key": "command",
            "post": "levy_command",
            "choices": ["comply", "resign"],
            "default": "resign",
        },
    ],
    "outcomes": [
        {
            "key": "resolved",
            "text": "The general complies.",
            "enact": [{"program": "reform", "measure": "reform"}],
            "ends": True,
        },
        {
            "key": "split",
            "text": "The cabinet splits.",
            "enact": [{"program": "reform", "measure": "purge"}],
        },
        {"key": "drift", "text": "Nothing is settled."},
    ],
    "table": [
        {"role": "chancellery", "choice": "back", "outcome": "resolved", "weight": 50},
        {"role": "command", "choice": "comply", "outcome": "resolved", "weight": 50},
        {"role": "chancellery", "choice": "stall", "outcome": "drift", "weight": 50},
        {"role": "command", "choice": "resign", "outcome": "split", "weight": 50},
    ],
    "fallback": "drift",
}


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def crisis(rule: bool = True, **fields: Any) -> Any:
    def edit(w: World) -> None:
        extra = {"political_programs", "cabinet_crisis"} if rule else {"political_programs"}
        w["rules"] = sorted({*w["rules"], *extra})
        w["programs"] = [REFORM]
        w["schedule"] = [
            {
                "key": "levy_mutiny",
                "name": "The levy mutinies",
                "on_date": "1900-04-03",
                "condition": ALIVE,
            }
        ]
        w["mandates"] = [
            {
                "key": "levy_crisis",
                "kind": "crisis",
                "trigger": {"on": "history", "history": "levy_mutiny"},
                "to": ["ilse"],
                "text": "The levy has mutinied. Settle it.",
                "condition": ALIVE,
                "days": 14,
            }
        ]
        w["crisis"] = {**CRISIS, **fields}

    return edit


class Crisis(Table):
    def pick(self, person: Any, role: str, choice: str) -> ev.CrisisChoiceFiled:
        return realism_tick.choose_crisis(
            self.store, CAMPAIGN, seat(person), "levy_question", role, choice
        )

    def run(self) -> crs.CrisisRun:
        return self.state.crisis_runs["levy_question"]

    def papers(self) -> list[ev.DocumentIssued]:
        return [p for p in self.payloads(ev.DocumentIssued) if "levy question" in p.document.title]


def game(tmp: Path, **fields: Any) -> Crisis:
    tmp.mkdir(parents=True, exist_ok=True)
    w = world(tmp, office_on(BY_PERSON), grammar, rounds, arranged(), crisis(**fields))
    return Crisis(w, claimed=(ILSE, KARA, TOMAS))


def opened(g: Crisis) -> crs.CrisisRun:
    """Tick until the current round's due day is fixed, before it is drawn."""
    for _ in range(10):
        run = g.state.crisis_runs.get("levy_question")
        if run is not None and run.status is crs.CrisisStatus.OPEN:
            return run
        g.tick()
    raise AssertionError("the round never opened")


def measure(g: Table, key: str) -> MeasureStatus:
    found = g.state.programs["reform"].measure(key)
    assert found is not None
    return found.status


# --- the world: one crisis, declared by hand, behind its switch --------------------------


def test_the_crisis_compiles_into_the_state(tmp_path: Path) -> None:
    g = game(tmp_path)
    assert Rule.CABINET_CRISIS in g.state.rules
    (declared,) = g.state.crises.values()
    assert declared.key == "levy_question"
    assert [r.key for r in declared.roles] == ["chancellery", "command"]
    assert "levy_question" not in g.state.crisis_runs


def test_a_crisis_needs_its_switch(tmp_path: Path) -> None:
    w = world(tmp_path, office_on(BY_PERSON), grammar, rounds, arranged(), crisis(rule=False))
    assert "rules: a crisis needs cabinet_crisis" in refused(w)


@pytest.mark.parametrize(
    ("fields", "words"),
    [
        ({"mandate": "nothing"}, "nothing is no crisis mandate"),
        ({"fallback": "nowhere"}, "the fallback is not an outcome"),
        (
            {"table": [{"role": "command", "choice": "sulk", "outcome": "drift", "weight": 1}]},
            "a table row names no declared choice",
        ),
        (
            {
                "outcomes": [
                    {
                        "key": "drift",
                        "text": "x",
                        "enact": [{"program": "reform", "measure": "nope"}],
                    }
                ]
            },
            "nope is no measure of norra",
        ),
    ],
)
def test_a_bad_crisis_is_refused_at_compile(
    tmp_path: Path, fields: dict[str, Any], words: str
) -> None:
    with pytest.raises(Exception, match=words):
        game(tmp_path, **fields)


# --- the worked example -------------------------------------------------------------------


def test_the_worked_example(tmp_path: Path) -> None:
    g = game(tmp_path)
    opened(g)
    begun, fixed = (p.run for p in g.payloads(ev.CrisisSet))
    assert begun.status is crs.CrisisStatus.WAITING and begun.round == 1
    assert fixed.status is crs.CrisisStatus.OPEN and fixed.due == APR_6
    assert fixed.ready == begun.ready
    assert g.run() == fixed
    g.pick(ILSE, "chancellery", "back")
    g.pick(KARA, "command", "comply")
    until(g, APR_8)
    run = g.run()
    assert run.status is crs.CrisisStatus.CLOSED
    assert [(r.round, r.outcome) for r in run.results] == [(1, "resolved")]
    assert measure(g, "reform") is MeasureStatus.ENACTED
    assert measure(g, "purge") is MeasureStatus.PENDING
    (paper,) = g.papers()
    assert paper.document.issued == run.results[0].on
    assert seat(ILSE) in paper.document.scope.known_by
    assert seat(KARA) in paper.document.scope.known_by
    assert seat(TOMAS) not in paper.document.scope.known_by


def test_a_seat_that_never_chooses_takes_its_default(tmp_path: Path) -> None:
    """Nobody chooses: stall and resign stand, so drift and split weigh even, round one
    is drawn and round two follows, and the crisis closes after its last round."""
    g = game(tmp_path)
    until(g, APR_9 + (APR_9 - APR_3))
    run = g.run()
    assert run.status is crs.CrisisStatus.CLOSED
    assert [r.round for r in run.results] == [1, 2]
    assert all(r.outcome in {"drift", "split"} for r in run.results)
    assert len(g.papers()) == 2


def test_the_same_choices_draw_the_same_way(tmp_path: Path) -> None:
    def played(where: Path) -> str:
        g = game(where)
        opened(g)
        g.pick(ILSE, "chancellery", "stall")
        g.pick(KARA, "command", "comply")
        until(g, APR_9 + (APR_9 - APR_3))
        return state_hash(g.state)

    assert played(tmp_path / "a") == played(tmp_path / "b")


def test_a_later_choice_replaces_the_earlier(tmp_path: Path) -> None:
    g = game(tmp_path)
    opened(g)
    g.pick(ILSE, "chancellery", "stall")
    g.pick(ILSE, "chancellery", "back")
    g.pick(KARA, "command", "comply")
    assert crs.picks(g.state, g.state.crises["levy_question"], 1) == {
        "chancellery": "back",
        "command": "comply",
    }


# --- refusals -----------------------------------------------------------------------------


def test_a_seat_without_the_role_or_the_choice_is_refused(tmp_path: Path) -> None:
    g = game(tmp_path)
    with pytest.raises(ValueError, match=crs.REFUSAL):
        g.pick(ILSE, "chancellery", "back")  # no round yet
    opened(g)
    with pytest.raises(ValueError, match=crs.REFUSAL):
        g.pick(KARA, "chancellery", "back")  # not her post
    with pytest.raises(ValueError, match=crs.REFUSAL):
        g.pick(ILSE, "chancellery", "comply")  # not a choice of the role
    with pytest.raises(ValueError, match=crs.REFUSAL):
        g.pick(TOMAS, "command", "comply")


def test_the_fold_refuses_a_step_out_of_order(tmp_path: Path) -> None:
    g = game(tmp_path)
    opened(g)
    run = g.run()
    again = run.model_copy(update={"status": crs.CrisisStatus.WAITING, "due": None})
    with pytest.raises(FoldError, match="does not follow"):
        apply(g.state, _event(g.state, ev.CrisisSet(run=again)))
    early = crs.CrisisChoice(
        crisis="levy_question",
        round=2,
        role="command",
        seat_id=seat(KARA),
        choice="comply",
        on=APR_6,
    )
    with pytest.raises(FoldError, match="is not open"):
        apply(g.state, _event(g.state, ev.CrisisChoiceFiled(choice=early)))


# --- who sees what ------------------------------------------------------------------------


def test_a_choice_is_sealed_and_the_crisis_engine_only(tmp_path: Path) -> None:
    g = game(tmp_path)
    opened(g)
    filed = g.pick(KARA, "command", "comply")
    scope = _scope_of(g.state, filed)
    assert scope.known_by == frozenset({seat(KARA)})
    set_scope = _scope_of(g.state, ev.CrisisSet(run=g.run()))
    assert seat(ILSE) not in set_scope.known_by
    assert seat(KARA) not in set_scope.known_by


# --- the switch off ------------------------------------------------------------------------


def test_with_the_switch_off_the_walk_does_nothing(tmp_path: Path) -> None:
    g = game(tmp_path)
    off = g.state.model_copy(update={"rules": g.state.rules - {Rule.CABINET_CRISIS}})
    assert crs.walk(off, APR_4) == []
    assert NORRA in g.state.entities


# --- the contract's pairs -----------------------------------------------------------------


def _played(where: Path, *steps: tuple[Any, str, str]) -> Crisis:
    g = game(where)
    opened(g)
    for person, role, choice in steps:
        g.pick(person, role, choice)
    until(g, APR_8)
    return g


def _told(g: Crisis) -> list[tuple[Any, ...]]:
    """What the seats were told of the crisis: each paper's date, body and readers."""
    return [(p.document.issued, p.document.body, p.document.scope.known_by) for p in g.papers()]


def test_filing_three_times_equals_filing_once(tmp_path: Path) -> None:
    once = _played(tmp_path / "a", (ILSE, "chancellery", "back"), (KARA, "command", "comply"))
    thrice = _played(
        tmp_path / "b",
        *[(ILSE, "chancellery", "back")] * 3,
        (KARA, "command", "comply"),
    )
    assert thrice.run() == once.run()
    assert _told(thrice) == _told(once)


def test_the_filing_order_does_not_matter(tmp_path: Path) -> None:
    ab = _played(tmp_path / "a", (ILSE, "chancellery", "stall"), (KARA, "command", "comply"))
    ba = _played(tmp_path / "b", (KARA, "command", "comply"), (ILSE, "chancellery", "stall"))
    assert ab.run() == ba.run()
    assert _told(ab) == _told(ba)


@pytest.mark.parametrize(
    ("absent", "present", "default"),
    [
        ("chancellery", (KARA, "command", "comply"), (ILSE, "chancellery", "stall")),
        ("command", (ILSE, "chancellery", "back"), (KARA, "command", "resign")),
    ],
)
def test_an_absent_seat_takes_its_default_on_the_due_day(
    tmp_path: Path, absent: str, present: tuple[Any, str, str], default: tuple[Any, str, str]
) -> None:
    """A silent office and an office that files its default are told the same, the same
    day: the walker reads only what was filed."""
    silent = _played(tmp_path / "a", present)
    filed = _played(tmp_path / "b", present, default)
    assert silent.run() == filed.run()
    assert silent.run().results[0].on == APR_6
    assert _told(silent) == _told(filed)
    assert absent in {r.key for r in silent.state.crises["levy_question"].roles}


def test_every_outcome_can_be_drawn(tmp_path: Path) -> None:
    """The fallback when no row weighs, and each outcome when the table gives it alone."""
    g = game(tmp_path)
    declared = g.state.crises["levy_question"]
    assert crs.draw(g.state, declared, 1, {"chancellery": "x", "command": "y"}).key == "drift"
    for outcome in ("resolved", "split", "drift"):
        alone = declared.model_copy(
            update={"table": tuple(r for r in declared.table if r.outcome == outcome)}
        )
        picked = {r.role: r.choice for r in alone.table}
        assert crs.draw(g.state, alone, 1, picked).key == outcome


def test_twins_differing_in_one_private_choice_look_alike_until_the_draw(
    tmp_path: Path,
) -> None:
    def seen(g: Crisis, person: Any) -> list[str]:
        return [
            e.payload.model_dump_json()
            for e in g.store.read(CAMPAIGN)
            if e.scope.visible_to(seat(person)) and not isinstance(e.payload, ev.CrisisChoiceFiled)
        ]

    def twin(where: Path, choice: str) -> Crisis:
        g = game(where)
        opened(g)
        g.pick(ILSE, "chancellery", choice)
        return g

    back, stall = twin(tmp_path / "a", "back"), twin(tmp_path / "b", "stall")
    for person in (KARA, TOMAS):
        assert seen(back, person) == seen(stall, person)


def test_the_crisis_starts_once(tmp_path: Path) -> None:
    g = _played(tmp_path, (ILSE, "chancellery", "back"), (KARA, "command", "comply"))
    begun = [p for p in g.payloads(ev.CrisisSet) if p.run.status is crs.CrisisStatus.WAITING]
    assert len(begun) == 1
    until(g, APR_9 + (APR_9 - APR_3))
    assert len(g.papers()) == 1


def test_no_round_is_drawn_before_its_due_day(tmp_path: Path) -> None:
    g = game(tmp_path)
    run = opened(g)
    assert run.due is not None
    assert crs.walk(g.state, run.due - (APR_4 - APR_3)) == []
    early = run.model_copy(
        update={
            "status": crs.CrisisStatus.CLOSED,
            "due": None,
            "results": (crs.CrisisResult(round=1, outcome="drift", on=APR_3),),
        }
    )
    with pytest.raises(FoldError, match="does not follow"):
        apply(g.state, _event(g.state, ev.CrisisSet(run=early)))


def test_the_crisis_replays_exactly(tmp_path: Path) -> None:
    g = _played(tmp_path, (ILSE, "chancellery", "back"))
    assert state_hash(replay(g.store.read(CAMPAIGN))) == state_hash(g.state)


def test_an_old_world_has_no_crisis(tmp_path: Path) -> None:
    g = Table(
        world(tmp_path, office_on(BY_PERSON), grammar, rounds, arranged()),
        claimed=(ILSE, KARA, TOMAS),
    )
    until(g, APR_9)
    assert not g.state.crises and not g.state.crisis_runs
    assert not g.payloads(ev.CrisisSet)
