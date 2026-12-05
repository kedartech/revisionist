"""Domestic group actions (GAC).

The toy table of ``tests/test_fourth_rounds.py`` with ``groups`` and ``group_actions``
on: Ilse holds the chancellery, Kara the command of the levy, Tomas Sudland. The world's
table lets the chancellery appeal to the Greens and suppress the Greys, and either office
concede to the Smiths; Sudland's Farmers have no table.
"""

import copy
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from revisionist.core import events as ev
from revisionist.core.ids import EntityId
from revisionist.core.project import project
from revisionist.core.realism import group_action, groups
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb
from revisionist.core.state import Rule, State
from revisionist.engine import realism_tick
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_remits import remitted
from tests.test_fourth_rounds import table
from tests.test_posts import ILSE, KARA, NORRA, TOMAS, key_id, seat, world
from tests.test_territory_model import CAMPAIGN, refused

World = dict[str, Any]

SUDLAND = key_id("sudland")

ACTS: list[dict[str, Any]] = [
    {
        "group": "greens",
        "verb": "appeal",
        "posts": ["norra_chancellery"],
        "moves": {"greens": 3, "greys": -1},
    },
    {
        "group": "smiths",
        "verb": "concede",
        "posts": ["norra_chancellery", "levy_command"],
        "moves": {"smiths": 2, "public": -1},
    },
    {
        "group": "greys",
        "verb": "suppress",
        "posts": ["norra_chancellery"],
        "moves": {"greys": -3, "public": -2},
    },
]


def tabled(*rules: str, acts: list[dict[str, Any]] | None = None) -> Callable[[World], None]:
    """``groups`` and ``rules`` on, and Norra's table of acts on its groups."""

    def change(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "groups", *rules})
        for n in w["groups"]:
            if n["nation"] == "norra":
                n["acts"] = copy.deepcopy(ACTS if acts is None else acts)

    return change


def acting(tmp: Path, *changes: Callable[[World], None]) -> Table:
    return table(tmp, tabled("group_actions"), *changes)


def act_on(
    verb: ActVerb, group: str, holder: EntityId, on: date, key: str = "k1", nation: EntityId = NORRA
) -> ActRequest:
    return request(verb, ActObject.GROUP, group_action.object_id(nation, group), holder, on, key)


def acted(g: Table) -> list[ev.GroupMoved]:
    return [m for m in g.payloads(ev.GroupMoved) if m.cause in group_action.CAUSE.values()]


def support(state: State, key: str) -> int:
    found = groups.support(state, NORRA, key)
    assert found is not None
    return found


# --- each verb ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("verb", "group", "cause"),
    [
        (ActVerb.APPEAL, "greens", groups.Cause.APPEALED),
        (ActVerb.CONCEDE, "smiths", groups.Cause.CONCEDED),
        (ActVerb.SUPPRESS, "greys", groups.Cause.SUPPRESSED),
    ],
)
def test_each_verb_moves_the_groups_by_the_table_at_its_round(
    tmp_path: Path, verb: ActVerb, group: str, cause: groups.Cause
) -> None:
    g = acting(tmp_path)
    before = g.state
    g.act(ILSE, act_on(verb, group, ILSE, g.today + timedelta(days=1)))
    assert acted(g) == []
    g.tick()
    moves: dict[str, int] = next(a["moves"] for a in ACTS if a["group"] == group)
    moved = acted(g)
    assert [(m.group, m.change, m.cause) for m in moved] == [
        (k, v, cause) for k, v in moves.items()
    ]
    assert before.in_world_date is not None
    assert all(m.on == before.in_world_date + timedelta(days=1) for m in moved)
    assert all(m.support == support(before, m.group) + m.change for m in moved)


def test_a_move_stays_within_support_bounds(tmp_path: Path) -> None:
    bottom = [
        {
            "group": "greys",
            "verb": "suppress",
            "posts": ["norra_chancellery"],
            "moves": {"greys": -3},
        }
    ]

    def low(w: World) -> None:
        for n in w["groups"]:
            for grp in n["groups"]:
                if grp["key"] == "greys":
                    grp["start"] = 1

    g = table(tmp_path, tabled("group_actions", acts=bottom), low)
    g.act(ILSE, act_on(ActVerb.SUPPRESS, "greys", ILSE, g.today + timedelta(days=1)))
    g.tick()
    (m,) = acted(g)
    assert (m.support, m.change) == (0, -1)


def test_a_declared_move_beyond_the_day_cap_is_not_a_world() -> None:
    with pytest.raises(ValidationError):
        groups.GroupAct(group="greens", verb=ActVerb.APPEAL, posts=("p",), moves={"greens": 9})
    with pytest.raises(ValidationError):
        groups.GroupAct(group="greens", verb=ActVerb.APPEAL, posts=("p",), moves={"greys": 1})
    with pytest.raises(ValidationError):
        groups.GroupAct(group="greens", verb=ActVerb.ASK, posts=("p",), moves={"greens": 1})


# --- refusals ----------------------------------------------------------------------------


def test_each_verb_is_refused_to_an_office_the_table_does_not_name(tmp_path: Path) -> None:
    g = acting(tmp_path)
    day = g.today + timedelta(days=1)
    before = g.count()
    for verb, group in ((ActVerb.APPEAL, "greens"), (ActVerb.SUPPRESS, "greys")):
        with pytest.raises(pa.ActRefusedError):
            g.act(KARA, act_on(verb, group, KARA, day))
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, act_on(ActVerb.CONCEDE, "greens", KARA, day))  # not declared
    assert g.count() == before
    g.act(KARA, act_on(ActVerb.CONCEDE, "smiths", KARA, day))
    assert len(g.filed()) == 1


def test_a_suppression_across_the_border_is_refused(tmp_path: Path) -> None:
    g = acting(tmp_path)
    day = g.today + timedelta(days=1)
    with pytest.raises(pa.ActRefusedError):
        g.act(TOMAS, act_on(ActVerb.SUPPRESS, "greys", TOMAS, day))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, act_on(ActVerb.SUPPRESS, "farmers", ILSE, day, nation=SUDLAND))
    s = g.state
    chancellery_table = s.groups.acts[NORRA][2].model_copy(
        update={"group": "farmers", "moves": {"farmers": -3}}
    )
    foreign = s.model_copy(
        update={
            "groups": s.groups.model_copy(
                update={"acts": {**s.groups.acts, SUDLAND: (chancellery_table,)}}
            )
        }
    )
    r = act_on(ActVerb.SUPPRESS, "farmers", ILSE, day, nation=SUDLAND)
    assert not pa.allowed(foreign, seat(ILSE), r, g.today)
    assert pa.allowed(s, seat(ILSE), act_on(ActVerb.SUPPRESS, "greys", ILSE, day), g.today)


def test_every_refusal_is_the_same_words_and_no_event(tmp_path: Path) -> None:
    g = acting(tmp_path)
    day = g.today + timedelta(days=1)
    cases = {
        "unknown group": act_on(ActVerb.APPEAL, "nobody", ILSE, day),
        "unknown nation": act_on(ActVerb.APPEAL, "greens", ILSE, day, nation=EntityId("nowhere")),
        "no nation": request(ActVerb.APPEAL, ActObject.GROUP, "greens", ILSE, day),
        "stale holder": act_on(ActVerb.APPEAL, "greens", KARA, day),
        "stale round": act_on(ActVerb.APPEAL, "greens", ILSE, g.today - timedelta(days=1)),
        "expired grant": act_on(ActVerb.APPEAL, "greens", ILSE, day).model_copy(
            update={"grant": "old"}
        ),
        "unauthorized": act_on(ActVerb.SUPPRESS, "greys", KARA, day),
    }
    said: set[str] = set()
    before = g.count()
    for name, r in cases.items():
        actor = KARA if name == "unauthorized" else ILSE
        with pytest.raises(pa.ActRefusedError) as raised:
            g.act(actor, r)
        said.add(str(raised.value))
    assert said == {pa.REFUSAL}
    assert g.count() == before


def test_the_switch_off_takes_no_act_and_keeps_the_old_groups(tmp_path: Path) -> None:
    off = table(tmp_path / "off", tabled())
    plain = table(tmp_path / "plain", tabled(acts=[]))
    assert Rule.GROUP_ACTIONS not in off.state.rules
    assert off.state.groups == plain.state.groups
    assert off.state.groups.acts == {}
    with pytest.raises(pa.ActRefusedError):
        off.act(ILSE, act_on(ActVerb.APPEAL, "greens", ILSE, off.today + timedelta(days=1)))


def test_the_world_is_refused_for_a_table_outside_the_nation(tmp_path: Path) -> None:
    bad = [
        {"group": "greens", "verb": "appeal", "posts": ["nowhere"], "moves": {"greens": 1}},
        {
            "group": "smiths",
            "verb": "concede",
            "posts": ["norra_chancellery"],
            "moves": {"farmers": 1, "smiths": 1},
        },
        {
            "group": "greens",
            "verb": "appeal",
            "posts": ["norra_chancellery"],
            "moves": {"greens": 2},
        },
    ]
    problems = refused(
        world(tmp_path, tabled("group_actions", "political_actions", "political_rounds", acts=bad))
    )
    joined = "\n".join(problems)
    assert "nowhere is not an office" in joined
    assert "farmers is not a group of norra" in joined
    assert "a verb on a group is declared twice" in joined


def test_a_table_naming_another_nations_office_is_refused(tmp_path: Path) -> None:
    def sudland_table(w: World) -> None:
        w["rules"] = sorted(
            {*w["rules"], "groups", "group_actions", "political_actions", "political_rounds"}
        )
        for n in w["groups"]:
            if n["nation"] == "sudland":
                n["acts"] = [
                    {
                        "group": "farmers",
                        "verb": "suppress",
                        "posts": ["norra_chancellery"],
                        "moves": {"farmers": -1},
                    }
                ]

    assert any(
        "norra_chancellery is not its office" in p for p in refused(world(tmp_path, sudland_table))
    )


# --- sealed, ordered, retried ------------------------------------------------------------


def test_a_retry_returns_the_first_filing_and_another_seats_key_is_its_own(tmp_path: Path) -> None:
    g = acting(tmp_path)
    day = g.today + timedelta(days=1)
    r = act_on(ActVerb.CONCEDE, "smiths", ILSE, day)
    g.act(ILSE, r)
    count = g.count()
    assert pa.cabinet_action(g.state, seat(ILSE), r, g.today) == ()
    g.act(ILSE, r)
    assert g.count() == count
    g.act(KARA, act_on(ActVerb.CONCEDE, "smiths", KARA, day))
    assert len(g.filed()) == 2
    g.tick()
    assert [m.group for m in acted(g)] == ["smiths", "public", "smiths", "public"]


def test_a_seat_takes_one_act_on_a_group_a_round_whatever_the_filing_order(tmp_path: Path) -> None:
    day = acting(tmp_path / "x").today + timedelta(days=1)
    a = act_on(ActVerb.SUPPRESS, "greys", ILSE, day, key="a")
    b = act_on(ActVerb.SUPPRESS, "greys", ILSE, day, key="b")
    games, replies = [], []
    for name, order in (("ab", (a, b)), ("ba", (b, a))):
        g = acting(tmp_path / name)
        said: dict[str, str] = {}
        for r in order:
            try:
                realism_tick.cabinet_action(g.store, CAMPAIGN, seat(ILSE), r)
                said[r.key] = "filed"
            except pa.ActRefusedError as no:
                said[r.key] = str(no)
        g.tick()
        games.append(g)
        replies.append(said)
    ab, ba = games
    assert replies[0] == replies[1] == {"a": "filed", "b": "filed"}
    assert ab.state.groups == ba.state.groups
    assert acted(ab) == acted(ba)
    assert [m.group for m in acted(ab)] == ["greys", "public"]


def test_an_act_changes_nothing_another_seat_sees_before_its_round(tmp_path: Path) -> None:
    quiet = acting(tmp_path / "quiet")
    busy = acting(tmp_path / "busy")
    busy.act(ILSE, act_on(ActVerb.APPEAL, "greens", ILSE, busy.today + timedelta(days=3)))
    for person in (KARA, TOMAS):
        assert project(busy.state, seat(person)) == project(quiet.state, seat(person))
    assert acted(busy) == []


def test_a_group_act_adds_no_counter_and_shows_no_ballot(tmp_path: Path) -> None:
    quiet = acting(tmp_path / "quiet")
    busy = acting(tmp_path / "busy")
    busy.act(ILSE, act_on(ActVerb.APPEAL, "greens", ILSE, busy.today + timedelta(days=1)))
    quiet.tick()
    busy.tick()
    q, b = quiet.state.groups, busy.state.groups
    assert q.model_copy(update={"support": b.support}) == b
    assert b.support != q.support
    seen = groups.seen_by(busy.state, seat(ILSE))
    assert seen.acts == {}
    assert all(m.model_dump().keys() == ev.GroupMoved.model_fields.keys() for m in acted(busy))


# --- office remits -----------------------------------------------------------------------


CHANCELLOR = {
    "post": "norra_chancellery",
    "channels": ["groups"],
    "acts": [{"object": "group", "verbs": ["appeal", "concede", "suppress"]}],
}
GENERAL = {"post": "levy_command", "acts": [{"object": "group", "verbs": ["concede"]}]}


def test_with_remits_a_result_reaches_only_the_offices_that_open_the_groups(tmp_path: Path) -> None:
    quiet = acting(tmp_path / "quiet", remitted(CHANCELLOR, GENERAL))
    busy = acting(tmp_path / "busy", remitted(CHANCELLOR, GENERAL))
    busy.act(ILSE, act_on(ActVerb.SUPPRESS, "greys", ILSE, busy.today + timedelta(days=1)))
    quiet.tick()
    busy.tick()
    kara_quiet = project(quiet.state, seat(KARA)).model_dump_json().encode()
    kara_busy = project(busy.state, seat(KARA)).model_dump_json().encode()
    assert kara_quiet == kara_busy
    assert project(busy.state, seat(ILSE)).groups != project(quiet.state, seat(ILSE)).groups
    scopes = [e.scope for e in busy.store.read(CAMPAIGN) if e.payload in acted(busy)]
    assert scopes and all(seat(KARA) not in s.known_by and seat(ILSE) in s.known_by for s in scopes)


def test_with_remits_an_act_outside_the_remit_is_refused(tmp_path: Path) -> None:
    g = acting(tmp_path, remitted(CHANCELLOR, GENERAL))
    day = g.today + timedelta(days=1)
    g.act(KARA, act_on(ActVerb.CONCEDE, "smiths", KARA, day))
    narrow = {
        "post": "norra_chancellery",
        "channels": ["groups"],
        "acts": [{"object": "person", "verbs": ["ask"]}],
    }
    h = acting(tmp_path / "narrow", remitted(narrow, GENERAL))
    with pytest.raises(pa.ActRefusedError):
        h.act(ILSE, act_on(ActVerb.APPEAL, "greens", ILSE, day))
