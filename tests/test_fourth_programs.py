"""A nation's program and each person's own aims (PMG).

The toy world (``tests/worlds/territory-toy.yaml``) is played with ``political_programs``
on and one program for Norra: a pact with Sudland, the Greens above a line, and the hills
held. A measure is enacted the first day its outcome holds, once, whoever plays; a proposal
counts nothing. Ilse of Norra and Tomas of Sudland each hold three aims with conditions,
Tomas's against Norra's program; each stays private to the seat holding the person, so a
twin that moves one person's aim leaves the other seat's view byte for byte the same.
"""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from revisionist.core import events as ev
from revisionist.core import sealing
from revisionist.core.fold import FoldError
from revisionist.core.goals import ActOf
from revisionist.core.ids import EntityId, OrderId, SeatId, derived_id
from revisionist.core.ontology import Controller
from revisionist.core.project import project
from revisionist.core.realism import program
from revisionist.core.realism.agreement import Agreement, AgreementOffer, ClauseStatus
from revisionist.core.realism.effect import AgreementClause, ClauseType
from revisionist.core.realism.program import Measure, MeasureStatus, Program
from revisionist.core.roster import admits
from revisionist.core.state import State
from revisionist.core.world import WorldFile
from revisionist.engine import catchup
from revisionist.engine.store import load_state
from tests.test_adjacency_moves import START, fold, toy
from tests.test_realism_aims import (
    ILSE,
    NORRA,
    SUDLAND,
    TOMAS,
    Game,
    border,
    key_id,
    seat_of,
)
from tests.test_territory_model import CAMPAIGN, refused

World = dict[str, Any]
RULES = (
    "territories",
    "holders",
    "agreements",
    "groups",
    "contests",
    "aims",
    "political_actions",
    "political_programs",
)
PACT: World = {"check": "agreement_in_force", "between": ["norra", "sudland"]}
GREENS: World = {
    "check": "support_at",
    "nation": "norra",
    "group": "greens",
    "op": "ge",
    "value": 61,
}
HILLS: World = {"check": "holds_area", "area": "norra_hills", "holder": "norra"}
RECOVERY: World = {
    "key": "recovery",
    "nation": "norra",
    "public_summary": "Peace with Sudland, the Greens won over, the hills kept.",
    "measures": [
        {"key": "pact", "outcome_condition": PACT},
        {"key": "greens", "outcome_condition": GREENS},
        {"key": "hills", "outcome_condition": HILLS},
    ],
}


def rule(aim: int, condition: World) -> World:
    return {"aim": aim, "rule": f"Aim {aim} holds.", "condition": condition}


# [proposed] Each card's three aims: Ilse's carry Norra's program, Tomas's stand against it.
ILSE_AIMS = (
    rule(1, PACT),
    rule(2, {**GREENS, "value": 60}),
    rule(3, HILLS),
)
TOMAS_AIMS = (
    rule(1, {**PACT, "between": ["sudland", "ilse"]}),
    rule(2, {**GREENS, "op": "le", "value": 55}),
    rule(3, {**HILLS, "holder": "sudland"}),
)


def programs(
    ilse: tuple[World, ...] = ILSE_AIMS,
    tomas: tuple[World, ...] = TOMAS_AIMS,
    declared: tuple[World, ...] = (RECOVERY,),
    rules: tuple[str, ...] = RULES,
) -> Callable[[World], None]:
    def change(w: World) -> None:
        w["rules"] = list(rules)
        w["programs"] = list(declared)
        w["cards"][0]["aims"] = ["Make the pact.", "Win the Greens.", "Keep the hills."]
        w["cards"][0]["aim_rules"] = list(ilse)
        w["cards"][1]["aims"] = ["Keep Norra alone.", "Keep the Greens cold.", "Take the hills."]
        w["cards"][1]["aim_rules"] = list(tomas)

    return change


def world(tmp: Path, *changes: Callable[[World], None]) -> WorldFile:
    return toy(tmp, border, *(changes or (programs(),)))


def pact(on: date) -> Agreement:
    clause = AgreementClause(type=ClauseType.NO_ATTACK, binds=NORRA, nation=SUDLAND)
    return Agreement(agreement_id="pact", version="v1", parties=(SUDLAND, NORRA),
                     clauses=(clause,), made=on, statuses=(ClauseStatus.STANDING,))  # fmt: skip


def enactments(events: list[ev.Event]) -> list[tuple[str, str]]:
    return [
        (e.payload.program, e.payload.measure)
        for e in events
        if isinstance(e.payload, ev.MeasureEnacted)
    ]


def statuses(state: State) -> dict[str, MeasureStatus]:
    return {m.key: m.status for m in state.programs["recovery"].measures}


def game(w: WorldFile, both: bool = True) -> Game:
    """Ilse seated by a player, and with ``both``, Tomas taken up by another."""
    g = Game(w, ILSE)
    if both:
        g.hand(TOMAS, Controller.HUMAN)
    return g


@pytest.fixture
def played(tmp_path: Path) -> Game:
    return game(world(tmp_path))


# --- rule 1: a world-authored program of bounded measures --------------------------------


def test_a_program_is_declared_with_the_cards_its_measures_pending(played: Game) -> None:
    p = played.state.programs["recovery"]
    assert p.nation == NORRA
    assert [m.key for m in p.measures] == ["pact", "greens", "hills"]
    assert set(statuses(played.state).values()) == {MeasureStatus.PENDING}
    assert program.enacted(p) == 0


def test_a_program_carries_no_person_and_no_aim() -> None:
    assert set(Program.model_fields) == {"key", "nation", "public_summary", "measures"}
    assert set(Measure.model_fields) == {"key", "outcome_condition", "status"}


def test_with_the_switch_off_a_program_is_refused(tmp_path: Path) -> None:
    off = tuple(r for r in RULES if r != "political_programs")
    assert "rules: programs need political_programs" in refused(
        world(tmp_path, programs(rules=off))
    )


def test_with_no_program_the_game_holds_none(tmp_path: Path) -> None:
    g = game(world(tmp_path, programs(declared=())))
    g.tick()
    assert g.state.programs == {}
    assert "programs" not in g.state.model_dump(mode="json")


def test_a_program_names_a_polity_and_each_measure_once(tmp_path: Path) -> None:
    twice = {**RECOVERY, "nation": "ilse", "measures": [RECOVERY["measures"][0]] * 2}
    problems = refused(world(tmp_path, programs(declared=(RECOVERY, twice))))
    assert "program recovery: named twice" in problems
    assert "program recovery: ilse is not a polity" in problems
    assert "program recovery: a measure is named twice" in problems


def test_a_measure_names_what_the_world_declares(tmp_path: Path) -> None:
    unknown = {**RECOVERY, "measures": [{"key": "pact", "outcome_condition": {
        **PACT, "between": ["norra", "atlantis"]}}]}  # fmt: skip
    problems = refused(world(tmp_path, programs(declared=(unknown,))))
    assert any(p.startswith("program recovery measure pact") for p in problems)


def test_a_measure_reads_outcomes_never_who_acted(tmp_path: Path) -> None:
    acted: World = {"check": "act_of", "person": "ilse", "lever": "keep_support"}
    by_person = {**RECOVERY, "measures": [{"key": "act", "outcome_condition": acted}]}
    assert "program recovery measure act: a measure reads outcomes, not who acted" in refused(
        world(tmp_path, programs(declared=(by_person,)))
    )
    with pytest.raises(ValidationError, match="reads outcomes, not who acted"):
        Measure(key="act", outcome_condition=ActOf(person=ILSE, lever="keep_support"))


def test_a_proposal_is_not_an_enactment(played: Game) -> None:
    state = played.state
    day = state.in_world_date or START
    offer = AgreementOffer(offer_id=OrderId("01ARZ3NDEKTSV4RRFFQ69G5FC4"), version="v1",
                           parties=(NORRA, SUDLAND), by=NORRA, filed=day,
                           expires=day)  # fmt: skip
    offered = state.agreements.model_copy(update={"offers": {offer.offer_id: offer}})
    state = state.model_copy(update={"agreements": offered})
    assert ("recovery", "pact") not in enactments_of(program.walk(state, day))
    made = state.agreements.model_copy(update={"made": {"pact": pact(day)}})
    state = state.model_copy(update={"agreements": made})
    assert ("recovery", "pact") in enactments_of(program.walk(state, day))


def enactments_of(made: list[ev.MeasureEnacted]) -> list[tuple[str, str]]:
    return [(m.program, m.measure) for m in made]


# --- rule 3: progress moves once, by the tick, whoever plays ----------------------------


def test_the_tick_enacts_a_measure_once_and_a_replay_counts_it_once(played: Game) -> None:
    first = played.tick()
    assert enactments(first) == [("recovery", "hills")]  # Norra holds the hills
    assert enactments(played.tick()) == []
    assert program.enacted(played.state.programs["recovery"]) == 1
    again = load_state(played.store, CAMPAIGN)
    assert statuses(again) == statuses(played.state)
    assert program.enacted(again.programs["recovery"]) == 1


def test_a_second_enactment_is_refused_by_the_fold(played: Game) -> None:
    played.tick()
    (made,) = [e.payload for e in played.store.read(CAMPAIGN) if isinstance(
        e.payload, ev.MeasureEnacted)]  # fmt: skip
    with pytest.raises(FoldError, match="enacted twice"):
        fold(played.state, [made])
    with pytest.raises(FoldError, match="no measure"):
        fold(played.state, [made.model_copy(update={"measure": "harbour"})])


def test_an_agreement_made_enacts_its_measure_the_next_day(played: Game) -> None:
    played.tick()
    day = played.state.in_world_date
    assert day is not None
    played.land(ev.AgreementMade(agreement=pact(day)))
    assert enactments(played.tick()) == [("recovery", "pact")]
    assert statuses(played.state)["pact"] is MeasureStatus.ENACTED
    assert statuses(played.state)["greens"] is MeasureStatus.PENDING


def test_a_measure_moves_alike_whoever_plays(tmp_path: Path) -> None:
    alone = game(world(tmp_path), both=False)
    both = game(world(tmp_path))
    assert enactments(alone.tick()) == enactments(both.tick())
    assert statuses(alone.state) == statuses(both.state)


def test_an_enactment_is_engine_only(played: Game) -> None:
    (made,) = [e for e in played.tick() if isinstance(e.payload, ev.MeasureEnacted)]
    held = SeatId(derived_id(CAMPAIGN, "engine-only", "program"))
    assert made.scope.known_by == frozenset({held})
    assert sealing.needs_admin_read(made)
    assert "measure_enacted" in catchup.NEVER
    assert "measure_enacted" not in catchup.FEED_KINDS
    for person in (ILSE, TOMAS):
        assert (
            "recovery" not in project(played.state, seat_of(played.state, person)).model_dump_json()
        )


# --- rule 2: each person's aims stay his own --------------------------------------------


def test_each_card_holds_three_aims_with_conditions_and_the_roster_admits_them(
    played: Game,
) -> None:
    state = played.state
    for person in (ILSE, TOMAS):
        card = state.cards[person]
        assert sum(r is not None for r in card.aim_rules) == 3
        assert not any("aims with conditions" in why for why in admits(state, card, None))


def test_opposed_aims_each_reach_only_the_seat_holding_the_person(played: Game) -> None:
    played.tick()
    state = played.state
    for person in (ILSE, TOMAS):
        seen = project(state, seat_of(state, person)).goals.values()
        assert {g.person for g in seen} == {person}
        assert len(seen) == 3


TWINS = [
    # (the person who looks, the other person, the other's aim, its line in each twin)
    *(
        (looks, other, aim, moved)
        for looks, other in (("ilse", "tomas"), ("tomas", "ilse"))
        for aim, moved in (
            (1, ({**PACT}, {**PACT, "between": ["sudland", "ilse"]})),
            (2, ({**GREENS, "value": 0}, {**GREENS, "value": 100})),
            (3, ({**HILLS}, {**HILLS, "holder": "sudland"})),
        )
    )
]


@pytest.mark.parametrize(("looks", "other", "aim", "moved"), TWINS)
def test_another_seats_aim_moves_through_a_shared_figure_and_the_view_does_not(
    tmp_path: Path, looks: str, other: str, aim: int, moved: tuple[World, World]
) -> None:
    """Both twins hold the pact, the same Greens and Norra in the hills. Only the other
    person's aim differs, so it is met in one twin and not in the other."""
    views: list[str] = []
    held: list[bool] = []
    for line in moved:
        aims: dict[str, tuple[World, ...]] = {"ilse": ILSE_AIMS, "tomas": TOMAS_AIMS}
        aims[other] = tuple(rule(aim, line) if r["aim"] == aim else r for r in aims[other])
        (tmp_path / line_dir(len(views))).mkdir()
        g = game(world(tmp_path / line_dir(len(views)), programs(aims["ilse"], aims["tomas"])))
        g.tick()
        day = g.state.in_world_date
        assert day is not None
        g.land(ev.AgreementMade(agreement=pact(day)))  # the shared figure, in both twins
        g.tick()
        state = g.state
        them = EntityId(key_id(other))
        (goal,) = [x for x in state.goals.values() if x.person == them and x.aim == aim]
        held.append(goal.holding)
        views.append(project(state, seat_of(state, EntityId(key_id(looks)))).model_dump_json())
    assert held == [True, False]
    assert views[0] == views[1]


def line_dir(n: int) -> str:
    return f"twin{n}"
