"""The cabinet snapshot and the older response builders under office remits (VSA).

The toy world of ``tests/test_fourth_remits.py``: ``office_remits`` on, Ilse at the
chancellery, whose remit opens the nation's economy, groups and aims, and Kara at the
command of the levy, whose remit opens no channel. ``economy``, ``holders`` and ``groups``
are on so the economy block and its heat layer have something to read.
"""

import json
import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core.events import Event
from revisionist.core.goals import (
    AimRule,
    AllOf,
    Exposure,
    Goal,
    GoalKind,
    GoalSource,
    HoldsArea,
    SupportAt,
)
from revisionist.core.ids import EntityId, GoalId
from revisionist.core.project import project
from revisionist.core.realism import offers
from revisionist.core.state import Rule, State
from revisionist.core.visibility import Scope, Visibility
from revisionist.engine.web import (
    agenda_api,
    agreements_api,
    court,
    dossiers,
    economy_api,
    home_api,
    reach_groups,
    record_api,
    results,
    stakes,
    wake_api,
)
from revisionist.engine.web import realism_snapshot as rs
from tests import test_agreements as pacts
from tests.test_economy import yields
from tests.test_fourth_grammar import Table, appoints, grammar
from tests.test_fourth_grammar import table as plain_table
from tests.test_fourth_remits import (
    CHANCELLOR,
    GENERAL,
    OBSERVERS,
    WIM,
    _normal,
    cabinet,
    cabinet_table,
    greys,
    on_table,
    remitted,
)
from tests.test_fourth_remits import aims as own_aim
from tests.test_fourth_rounds import bill, questions, rounds
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import DAY, ILSE, KARA, seat, world
from tests.test_territory_model import CAMPAIGN
from tests.test_web_agreements import keep_out

World = dict[str, Any]


def books(w: World) -> None:
    """The nation's books open: the economy and its holders, and its groups."""
    w["rules"] = sorted({*w["rules"], "economy", "holders", "groups"})


def lend(*channels: str, acts: list[dict[str, Any]] | None = None) -> Callable[[World], None]:
    """The chancellor lends Kara ``channels`` and ``acts`` to a week after the first day."""

    def change(w: World) -> None:
        for r in w["remits"]:
            if r["post"] == "norra_chancellery":
                r["grants"] = [
                    {
                        "key": "books",
                        "to": "kara",
                        "channels": list(channels),
                        "acts": acts or [],
                        "until": str(DAY + timedelta(days=7)),
                    }
                ]

    return change


def offering(w: World) -> None:
    """Offers to the blocs on, and the chancellery's remit opens them."""
    w["rules"] = sorted({*w["rules"], "offers"})
    for r in w["remits"]:
        if r["post"] == "norra_chancellery":
            r["channels"] = sorted({*r["channels"], "offers"})


def game(tmp: Path, *changes: Callable[[World], None]) -> Table:
    return on_table(tmp, books, *changes)


def economy_of(g: Table, person: EntityId) -> bytes:
    """The seat's economy block but the nations' figures, which are public and the same for
    every seat of the game."""
    s = g.state
    found = economy_api.block(s, project(s, seat(person)))
    assert found is not None
    mine = {k: v for k, v in found.items() if k != "figures"}
    return json.dumps(mine, sort_keys=True).encode()


def heat_known(g: Table, person: EntityId) -> set[str]:
    s = g.state
    found = economy_api.block(s, project(s, seat(person)))
    assert found is not None and found["heat"] is not None
    return {e["territory_key"] for e in found["heat"]["entries"] if e["as_of"] is not None}


# --- rule 4: the economy block reads the seat's remit ------------------------------------


def test_a_seat_whose_remit_shuts_the_economy_reads_it_as_held_to_its_post(
    tmp_path: Path,
) -> None:
    """Mutant: ``block`` gates on ``at_post`` alone, so Kara reads the plain's output."""
    poor = game(tmp_path / "poor", yields("norra_plain", grain=1, levies=2000))
    rich = game(tmp_path / "rich", yields("norra_plain", grain=40, levies=2000))
    assert economy_of(poor, KARA) == economy_of(rich, KARA)
    assert economy_of(poor, ILSE) != economy_of(rich, ILSE)
    s = rich.state
    figures = [economy_api.block(s, project(s, seat(p)))["figures"] for p in (ILSE, KARA)]  # type: ignore[index]
    assert figures[0] == figures[1]
    assert heat_known(rich, KARA) == set()
    assert heat_known(rich, ILSE) == {"norra_hills", "norra_plain"}


def test_a_live_grant_of_the_economy_opens_its_heat(tmp_path: Path) -> None:
    """Two seats of one nation under different grants see heat only for their own.

    Mutant: the heat layer gates on ``at_post`` alone, so the shut seat reads it too."""
    lent = game(tmp_path / "lent", lend("economy"))
    shut = game(tmp_path / "shut", lend("groups"))
    assert heat_known(lent, KARA) == {"norra_hills", "norra_plain"}
    assert heat_known(shut, KARA) == set()


def home_of(g: Table, person: EntityId) -> dict[str, Any]:
    s = g.state
    found = home_api.block(s, project(s, seat(person)))
    assert found is not None
    return dict(found)


def test_a_seat_whose_remit_shuts_the_groups_reads_the_home_sheet_as_held_to_its_post(
    tmp_path: Path,
) -> None:
    """Rule 4: Kara's remit shuts the groups, so her home sheet holds the public band and
    places only. Mutant: ``block`` gates on ``at_post`` alone, so she reads the chambers
    and the nation's standing."""
    g = game(tmp_path, offering)
    ilse, kara = home_of(g, ILSE), home_of(g, KARA)
    assert ilse["chambers"] and ilse["standing"] is not None and "offers" in ilse
    assert (kara["groups"], kara["chambers"], kara["standing"]) == ([], [], None)
    assert "offers" not in kara and "promises" not in kara
    assert kara["standings"] == ilse["standings"]


def test_a_live_grant_of_the_groups_opens_the_home_sheet(tmp_path: Path) -> None:
    """Rule 4. Mutant: the grants lent to the seat's person are not read."""
    kara = home_of(game(tmp_path, offering, lend("groups")), KARA)
    assert kara["chambers"] and kara["standing"] is not None


def test_without_the_offers_channel_the_home_sheet_holds_no_offer(tmp_path: Path) -> None:
    """Rule 4: groups lent without offers. Mutant: the offers gate on the groups alone."""
    kara = home_of(game(tmp_path, offering, lend("groups")), KARA)
    assert "offers" not in kara and "promises" not in kara
    with pytest.raises(offers.OffersError):
        home_api.refuse_at_post(game(tmp_path / "b", offering, lend("groups")).state, seat(KARA))


def test_a_party_whose_remit_shuts_the_agreements_is_refused_as_if_none_exists(
    tmp_path: Path,
) -> None:
    """Rule 4: the agreements world of ``tests/test_agreements.py`` with ``office_remits``
    on; Tomas holds no post, so no remit opens the agreements to him. Mutant: the publish
    gates on ``at_post`` alone."""
    g = pacts.game(tmp_path)
    x = pacts.in_force(g, keep_out())
    s = g.state
    assert s.cards[s.seats[pacts.TOMAS].embodies].post is None
    agreements_api.publish_asks(s, pacts.TOMAS, {"agreement": x.agreement_id})
    held = s.model_copy(update={"rules": type(s.rules)({*s.rules, Rule.OFFICE_REMITS})})
    with pytest.raises(ValueError, match=r"no such agreement"):
        agreements_api.publish_asks(held, pacts.TOMAS, {"agreement": x.agreement_id})


# --- the cabinet board --------------------------------------------------------------------

SECTIONS = ("questions", "programs", "groups", "arrangements", "delegations", "publications")


def served(g: Table, person: EntityId) -> dict[str, Any]:
    return rs.seat_realism(g.state, seat(person), set(), set(), None)


def board(g: Table, person: EntityId) -> dict[str, Any]:
    found: dict[str, Any] = served(g, person)["cabinet"]
    return found


def agenda(w: World) -> None:
    """The chancellery may move and vote on the nation's questions; the levy command may only
    decide them, which a question with a council never lets it."""
    for r in w["remits"]:
        verbs = ["schedule", "hold_back", "amend", "force_decision", "vote"]
        if r["post"] == "levy_command":
            verbs = ["decide"]
        r["acts"] = [*r.get("acts", []), {"object": "question", "verbs": verbs}]


def sitting(tmp: Path, *changes: Callable[[World], None]) -> Table:
    """The cabinet game with daily rounds and the army bill before Norra."""
    return game(tmp, rounds, questions(bill()), agenda, *changes)


def test_an_old_world_is_sent_no_cabinet(tmp_path: Path) -> None:
    """Rule 3. Mutant: the cabinet key is sent with ``office_remits`` off."""
    old = plain_table(tmp_path)
    assert "cabinet" not in served(old, ILSE)


def test_every_list_is_sent_and_a_list_the_seat_cannot_read_is_marked_so(tmp_path: Path) -> None:
    """Rule 2: programs are the engine's and no publication is kept; Kara's remit shuts the
    groups. Mutant: a closed list carries an item."""
    g = sitting(tmp_path)
    ilse, kara = board(g, ILSE), board(g, KARA)
    assert tuple(ilse) == SECTIONS
    for name in ("programs", "publications"):
        assert ilse[name] == {"available": False, "items": []}
    assert kara["groups"] == {"available": False, "items": []}
    assert ilse["groups"]["available"] and ilse["groups"]["items"]


def test_a_question_carries_its_status_due_day_and_the_seats_own_verbs(tmp_path: Path) -> None:
    """Rule 1: Ilse manages the open bill and sits on its council; Kara sits on it, but her
    remit holds no vote.

    Mutant: a verb is offered that the grammar's preview refuses."""
    g = sitting(tmp_path)
    (mine,) = board(g, ILSE)["questions"]["items"]
    (hers,) = board(g, KARA)["questions"]["items"]
    assert (mine["label"], mine["status"]) == ("The army bill", "open")
    assert mine["due"] == bill()["due"]
    assert mine["actions"] == ["amend", "force_decision", "hold_back", "schedule", "vote"]
    assert hers["actions"] == []


def test_a_verb_the_remit_holds_but_the_grammar_refuses_is_not_offered(tmp_path: Path) -> None:
    """Rule 1: Kara's remit holds ``decide``, but a question with a council is voted, not
    decided. Mutant: the verbs are read from the remit alone."""
    g = sitting(tmp_path)
    (hers,) = board(g, KARA)["questions"]["items"]
    assert "decide" not in hers["actions"]


def test_a_live_grant_of_an_act_offers_its_verb(tmp_path: Path) -> None:
    """Rule 1: the chancellor lends Kara his vote on questions.

    Mutant: the grants lent to the seat's person are not read."""
    g = sitting(tmp_path, lend(acts=[{"object": "question", "verbs": ["vote"]}]))
    (hers,) = board(g, KARA)["questions"]["items"]
    assert hers["actions"] == ["vote"]


def test_ids_are_salted_per_seat_and_carry_no_key_or_sequence(tmp_path: Path) -> None:
    """Rule 5. Mutant: the id is derived without the seat."""
    g = sitting(tmp_path)
    (mine,) = board(g, ILSE)["questions"]["items"]
    (hers,) = board(g, KARA)["questions"]["items"]
    assert mine["id"] != hers["id"]
    assert re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", mine["id"])
    assert "army_bill" not in json.dumps(board(g, ILSE))


def test_a_delegation_names_no_person(tmp_path: Path) -> None:
    """Rule 5: the chancellor's lent groups are on both boards, to whom and from whom unsaid.

    Mutant: the delegation's label names the person it is lent to."""
    g = sitting(tmp_path, lend("groups"))
    (lent,) = board(g, ILSE)["delegations"]["items"]
    (held,) = board(g, KARA)["delegations"]["items"]
    assert (lent["status"], held["status"]) == ("lent", "held")
    assert lent["label"] == held["label"] == "groups"
    assert lent["due"] == held["due"] == str(DAY + timedelta(days=7))
    text = json.dumps([board(g, ILSE), board(g, KARA)])
    s = g.state
    for person in (ILSE, KARA):
        assert s.entities[person].name not in text
        assert str(person) not in text
    assert board(g, KARA)["groups"]["available"]


def item(id_: str, label: str, status: str, due: str | None, *actions: str) -> dict[str, Any]:
    return {"actions": list(actions), "due": due, "id": id_, "label": label, "status": status}


SHUT: dict[str, Any] = {"available": False, "items": []}


def test_the_board_is_exactly_its_typed_fields_for_each_seat(tmp_path: Path) -> None:
    """The exact board two seats of one nation are sent, ids included (they are derived, so
    stable per game). Mutants: the board serializes a remit or a question as the state holds
    it; a verb the seat holds no remit or grant for is offered; a peer is named on a
    delegation."""
    g = sitting(tmp_path, lend("economy", acts=[{"object": "question", "verbs": ["vote"]}]))
    bill_ = "The army bill"
    assert board(g, ILSE) == {
        "questions": {
            "available": True,
            "items": [
                item(
                    "MSF21VDDDQ6FJX3495QSY416ND",
                    bill_,
                    "open",
                    "1900-04-06",
                    *("amend", "force_decision", "hold_back", "schedule", "vote"),
                )
            ],
        },
        "programs": SHUT,
        "groups": {
            "available": True,
            "items": [
                item("P23STCBTMFZJXSMN161NBV01JS", "The Smiths' Guild", "guild", None),
                item("A34DX1PQYRPSXVXPK2TW8TXFHF", "The Greens", "party", None),
                item("DE3H8132Z4GT59DJXDD889GZ03", "The Greys", "party", None),
                item("8NG8NVPRMNJD0JZJ4RHF58Q7PX", "The Norra Public", "public", None),
            ],
        },
        "arrangements": SHUT,
        "delegations": {
            "available": True,
            "items": [
                item("B5PC5RB5Y0W554TQSQDDNKV74V", "economy, question", "lent", "1900-04-09")
            ],
        },
        "publications": SHUT,
    }
    assert board(g, KARA) == {
        "questions": {
            "available": True,
            "items": [item("C28PTWBGETVXVANAR3FDSNVGP6", bill_, "open", "1900-04-06", "vote")],
        },
        "programs": SHUT,
        "groups": SHUT,
        "arrangements": SHUT,
        "delegations": {
            "available": True,
            "items": [
                item("FKJN3YKRBZQR70DZ4AA11ASWQP", "economy, question", "held", "1900-04-09")
            ],
        },
        "publications": SHUT,
    }


# --- the whole served response -----------------------------------------------------------


def whole(g: Table, person: EntityId) -> dict[str, bytes]:
    return whole_of(g.state, list(g.store.read(CAMPAIGN)), person)


def whole_of(s: State, log: list[Event], person: EntityId) -> dict[str, bytes]:
    """Each part of the ``view.realism`` block ``/api/me`` sends the seat, as the server
    builds it (``server.py``), with the random event ids made one token."""
    who = seat(person)
    parts: dict[str, Any] = {
        "realism": rs.seat_realism(s, who, set(), set(), None, events=log),
        "counsel": rs.counsel_lines(project(s, who), log, who),
        "wake": wake_api.wake_header(s, who, host=False),
        "agenda": agenda_api.agenda(s, who, log),
        "results": results.results(s, who),
        "reach": reach_groups.reach(s, who),
        "stakes": stakes.seat_stakes(s, who, log),
        "court": court.seat_court(s, who),
        "record": record_api.record_block(s, log, who),
        "setting": dossiers.setting(s, log),
    }
    return {
        k: _normal(json.dumps(v, sort_keys=True, default=str).encode()) for k, v in parts.items()
    }


def served_told(
    a: Table, b: Table, observers: tuple[EntityId, ...] = OBSERVERS
) -> dict[EntityId, set[str]]:
    """For each observer whose served response differs between the games, the parts that do."""
    out: dict[EntityId, set[str]] = {}
    for p in observers:
        x, y = whole(a, p), whole(b, p)
        diff = {k for k in x if x[k] != y[k]}
        if diff:
            out[p] = diff
    return out


def test_true_group_support_reaches_no_served_part_of_a_seat_whose_remit_shuts_it(
    tmp_path: Path,
) -> None:
    """Rules 3 and 4: the whole served response, not the cabinet key alone. Only Ilse, whose
    remit opens the groups, is told. Kara commands at her post as well, so the home sheet's
    own remit gate is held by the home sheet tests above; this one holds every other part."""
    a = cabinet_table(tmp_path / "a", greys(30))
    b = cabinet_table(tmp_path / "b", greys(45))
    assert set(served_told(a, b)) == {ILSE}


def unpublic(parts: dict[str, bytes]) -> dict[str, bytes]:
    """``parts`` without what every seat of the game is sent alike: the map's printed
    yields (public geography) and the nations' war-economy figures."""
    realism = json.loads(parts["realism"])
    realism.pop("map")
    realism["economy"].pop("figures")
    return {**parts, "realism": json.dumps(realism, sort_keys=True).encode()}


def test_the_nation_s_output_reaches_no_served_part_of_a_seat_whose_remit_shuts_the_economy(
    tmp_path: Path,
) -> None:
    """Rule 4, the economy over the whole served response: Kara's remit shuts the economy,
    so a richer plain changes nothing she is sent but the public map and figures, which
    every seat is sent alike; Ilse's remit opens it. Mutant: the economy block
    gates on ``at_post`` alone."""
    poor = game(tmp_path / "poor", yields("norra_plain", grain=1, levies=2000))
    rich = game(tmp_path / "rich", yields("norra_plain", grain=40, levies=2000))
    assert unpublic(whole(poor, KARA)) == unpublic(whole(rich, KARA))
    assert unpublic(whole(poor, ILSE)) != unpublic(whole(rich, ILSE))


def test_a_peer_s_private_aim_reaches_no_other_seat_s_served_response(tmp_path: Path) -> None:
    """The aim twin: Ilse's own aim differs; every other seat's stakes, counsel, counts and
    replies are the same bytes. Mutant: the stakes list every seat's goals of the nation."""
    a = cabinet_table(tmp_path / "a", own_aim("Hold the Norra Plain."))
    b = cabinet_table(tmp_path / "b", own_aim("Take the Sudland Coast."))
    assert set(served_told(a, b)) == {ILSE}


def test_a_peer_seat_s_face_and_claim_are_not_served(tmp_path: Path) -> None:
    """Rule 5, the private-peer fixture: Wim's seat claimed in one game and left to the code
    in the other; no other seat's served response tells which. Mutant: the cabinet board
    lists the holders of the nation's offices."""
    a = cabinet_table(tmp_path / "a")
    (tmp_path / "b").mkdir()
    decl = world(
        tmp_path / "b",
        office_on(BY_PERSON),
        grammar,
        appoints,
        remitted(CHANCELLOR, GENERAL),
        cabinet,
    )
    others = tuple(p for p in OBSERVERS if p != WIM)
    b = Table(decl, claimed=others)
    assert served_told(a, b, others) == {}


# --- the stakes read the remit's aims channel ---------------------------------------------


def nation_aim(person: EntityId) -> tuple[Goal, AimRule]:
    """An aim of ``person`` on the true support of Norra's greys, which a seat reads only
    through the aims channel, beside a public check."""
    support = SupportAt(nation=EntityId("norra"), group="greys", op="ge", value=50)
    held = HoldsArea(area=EntityId("norra_plain"), holder=EntityId("norra"))
    both = AllOf(conditions=(held, support))
    goal = Goal(
        goal_id=GoalId("g"),
        seat_id=seat(person),
        text="t",
        condition=both,
        kind=GoalKind.UNDOABLE,
        clock_id=None,
        scope=Scope(visibility=Visibility.PUBLIC),
        person=person,
        source=GoalSource.POST,
        aim=1,
    )
    return goal, AimRule(condition=both, rule="r", sees=(Exposure.PUBLIC, Exposure.OWN))


def test_a_seat_whose_remit_shuts_the_aims_is_not_told_whether_its_aim_on_the_nation_holds(
    tmp_path: Path,
) -> None:
    """Rule 4: Kara's remit does not open the aims, so her stakes read the support check as
    hidden, as the feed does (``project.untold_goals``); Ilse's opens them.

    Mutant: the stakes gate on ``at_post`` alone."""
    s = cabinet_table(tmp_path).state
    assert stakes._hidden(s, *nation_aim(KARA)) == [False, True]
    assert stakes._hidden(s, *nation_aim(ILSE)) == [False, False]
