"""Each office's own remit (VSC).

The toy world of ``tests/test_fourth_grammar.py`` with ``office_remits`` on: Ilse holds
the chancellery, Kara the command of the levy, Olav is a colonel with no seat. What a
seat reads of its nation and which acts it takes rest on its post's remit; the posts are
named only in this world's data.
"""

import copy
import re
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from revisionist.core import events as ev
from revisionist.core.ids import AssetId, EntityId, FeatureId
from revisionist.core.project import held_to, project
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import remits
from revisionist.core.realism.economy import Pools
from revisionist.core.realism.effect import ActObject, ActVerb
from revisionist.core.realism.remits import CHANNELS, Acts, Channel, Grant, Remit
from revisionist.core.realism.territory import mark_key
from revisionist.core.state import Rule, State
from revisionist.core.world_compile import WorldError, object_id
from revisionist.engine import realism_tick
from revisionist.engine.advise import advise
from revisionist.engine.store import MemoryStore
from tests.fog_twins import _Asked
from tests.test_fourth_grammar import Table, appoints, ask_tomas, grammar, request, table
from tests.test_office_question import BY_PERSON, green_row, office_on
from tests.test_posts import (
    CHANCELLERY,
    COMMAND,
    DAY,
    ILSE,
    KARA,
    NORRA,
    OLAV,
    TOMAS,
    key_id,
    seat,
    world,
)
from tests.test_territory_model import CAMPAIGN

World = dict[str, Any]


def remitted(*decls: dict[str, Any]) -> Callable[[World], None]:
    """``office_remits`` on, Ilse at the chancellery, and the remits ``decls``."""

    def change(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "office_remits"})
        for c in w["cards"]:
            if c["person"] == "ilse":
                c["post"] = "norra_chancellery"
        w["remits"] = copy.deepcopy(list(decls))

    return change


CHANCELLOR = {
    "post": "norra_chancellery",
    "channels": ["economy", "groups", "aims"],
    "acts": [
        {"object": "person", "verbs": ["ask", "offer"]},
        {"object": "post", "verbs": ["appoint", "dismiss"]},
    ],
}
GENERAL = {"post": "levy_command", "acts": [{"object": "holding", "verbs": ["order"]}]}


def lent(until_days: int) -> Callable[[World], None]:
    """The chancellor lends Kara his asks until ``until_days`` after the first day."""

    def change(w: World) -> None:
        for r in w["remits"]:
            if r["post"] == "norra_chancellery":
                r["grants"] = [
                    {
                        "key": "envoy",
                        "to": "kara",
                        "acts": [{"object": "person", "verbs": ["ask"]}],
                        "channels": ["groups"],
                        "until": str(DAY + timedelta(days=until_days)),
                    }
                ]

    return change


def on_table(tmp: Path, *changes: Callable[[World], None]) -> Table:
    return table(tmp, appoints, remitted(CHANCELLOR, GENERAL), *changes)


# --- authority --------------------------------------------------------------------------


def test_the_remit_is_folded_by_its_post(tmp_path: Path) -> None:
    s = on_table(tmp_path).state
    assert Rule.OFFICE_REMITS in s.rules
    assert set(s.remits) == {CHANCELLERY, COMMAND}
    assert remits.remit_of(s, ILSE) == s.remits[CHANCELLERY]
    assert remits.remit_of(s, OLAV) is None


def test_an_act_in_the_remit_is_filed(tmp_path: Path) -> None:
    g = on_table(tmp_path)
    g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))
    assert len(g.filed()) == 1


def test_an_act_outside_the_remit_is_refused_though_the_card_allows_it(tmp_path: Path) -> None:
    narrow = {"post": "norra_chancellery", "acts": [{"object": "person", "verbs": ["ask"]}]}
    g = table(tmp_path, appoints, remitted(narrow, GENERAL))
    r = request(ActVerb.DISMISS, ActObject.POST, COMMAND, ILSE, g.today)
    assert not pa.allowed(g.state, seat(ILSE), r, g.today)
    before = g.count()
    with pytest.raises(pa.ActRefusedError) as raised:
        g.act(ILSE, r)
    assert str(raised.value) == pa.REFUSAL
    assert g.count() == before
    wide = on_table(tmp_path / "wide")
    assert pa.allowed(wide.state, seat(ILSE), r, wide.today)


def test_a_post_without_a_remit_takes_no_act(tmp_path: Path) -> None:
    g = table(tmp_path, appoints, remitted(GENERAL))
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))


def test_a_remit_does_not_lift_the_grammar_s_own_checks(tmp_path: Path) -> None:
    g = on_table(tmp_path)
    stale = ask_tomas(g.today - timedelta(days=1))
    assert not pa.allowed(g.state, seat(ILSE), stale, g.today)
    other = ask_tomas(g.today).model_copy(update={"holder": KARA})
    assert not pa.allowed(g.state, seat(ILSE), other, g.today)


def test_a_live_grant_authorizes_what_it_lends_and_no_more(tmp_path: Path) -> None:
    g = on_table(tmp_path, lent(10))
    s, day = g.state, g.today
    ask = request(ActVerb.ASK, ActObject.PERSON, ILSE, KARA, day, words="Come.", cost=1)
    ask = ask.model_copy(update={"grant": "envoy"})
    assert pa.allowed(s, seat(KARA), ask, day)
    offer = ask.model_copy(update={"verb": ActVerb.OFFER})
    assert not pa.allowed(s, seat(KARA), offer, day)  # the remit's, not lent
    unnamed = ask.model_copy(update={"grant": "other"})
    assert not pa.allowed(s, seat(KARA), unnamed, day)
    assert not pa.allowed(s, seat(KARA), ask.model_copy(update={"grant": None}), day)


def test_a_grant_authorizes_nothing_after_its_last_day(tmp_path: Path) -> None:
    g = on_table(tmp_path, lent(2))
    s, day = g.state, g.today
    ask = request(ActVerb.ASK, ActObject.PERSON, ILSE, KARA, day, words="Come.", cost=1)
    ask = ask.model_copy(update={"grant": "envoy"})
    last = day + timedelta(days=2)
    assert remits.authorizes(s, seat(KARA), ask, last)
    assert not remits.authorizes(s, seat(KARA), ask, last + timedelta(days=1))


def test_with_the_switch_off_a_grant_refuses_and_no_remit_is_read(tmp_path: Path) -> None:
    g = table(tmp_path, appoints)
    s, day = g.state, g.today
    assert Rule.OFFICE_REMITS not in s.rules and not s.remits
    plain = ask_tomas(day)
    assert remits.authorizes(s, seat(ILSE), plain, day)
    assert not remits.authorizes(s, seat(ILSE), plain.model_copy(update={"grant": "g"}), day)
    assert remits.project(s, seat(ILSE), day) == frozenset(Channel)


# --- visibility ------------------------------------------------------------------------


def test_a_seat_reads_only_the_channels_its_remit_opens(tmp_path: Path) -> None:
    s = on_table(tmp_path).state
    assert remits.project(s, seat(ILSE), s.in_world_date) == {
        Channel.ECONOMY,
        Channel.GROUPS,
        Channel.AIMS,
    }
    assert remits.project(s, seat(KARA), s.in_world_date) == frozenset()
    assert not held_to(s, seat(ILSE), Channel.ECONOMY)
    assert held_to(s, seat(KARA), Channel.ECONOMY)
    assert held_to(s, seat(ILSE), Channel.OFFERS)


def test_two_seats_of_one_nation_do_not_share_a_closed_view(tmp_path: Path) -> None:
    """The chancellery's remit opens the groups; the command's does not, though Kara's
    nation is Ilse's. Ilse reads them as she does with the switch off."""
    s = on_table(tmp_path, green_row(3)).state
    ilse, kara = project(s, seat(ILSE)), project(s, seat(KARA))
    assert ilse.groups.declared and ilse.groups != kara.groups
    off = table(tmp_path / "off", appoints, green_row(3)).state
    assert ilse.groups == project(off, seat(ILSE)).groups
    assert project(off, seat(KARA)).groups == ilse.groups


def test_a_grant_opens_its_channels_to_the_person_while_live(tmp_path: Path) -> None:
    g = on_table(tmp_path, lent(3))
    s, day = g.state, g.today
    assert remits.project(s, seat(KARA), day) == {Channel.GROUPS}
    assert remits.project(s, seat(KARA), day + timedelta(days=4)) == frozenset()


def test_with_the_switch_off_every_view_is_as_before(tmp_path: Path) -> None:
    s = table(tmp_path, appoints).state
    for who in (ILSE, KARA):
        assert not any(held_to(s, seat(who), c) for c in Channel)


def _sealed_to(s: State, payload: ev.Payload) -> set[str]:
    return {str(x) for x in realism_tick._scope_of(s, payload).known_by}


def _step(s: State, mark: str) -> ev.StepRefused:
    there = EntityId("somewhere")
    return ev.StepRefused(mark=mark, nation=NORRA, area=there, to=there, on=DAY, reason="fuel")


def _levy_mark(s: State) -> str:
    levy = s.features[FeatureId(object_id(CAMPAIGN, "feature", "norra_levy"))]
    return mark_key(s, NORRA, levy)


def test_a_nation_s_true_figures_are_sealed_to_the_seats_whose_remit_reads_them(
    tmp_path: Path,
) -> None:
    """The same event, logged in a game with the switch on and in one with it off: the
    command's remit does not read the economy, so Kara's seat is not told of it."""
    figures = ev.EconomySet(polity=NORRA, pools=Pools(), on=DAY)
    on = on_table(tmp_path).state
    off = table(tmp_path / "off", appoints).state
    assert _sealed_to(on, figures) == {seat(ILSE)}
    assert _sealed_to(off, figures) == {seat(ILSE), seat(KARA)}


def test_a_piece_s_step_is_sealed_to_its_commanders_and_the_remits_that_read_forces(
    tmp_path: Path,
) -> None:
    """Neither remit reads forces: a step of the levy reaches only the seats commanding it,
    and a step of a piece nobody at the table commands reaches no seat of the nation."""
    s = on_table(tmp_path).state
    commanding = _sealed_to(s, _step(s, _levy_mark(s)))
    assert commanding and commanding <= {seat(ILSE), seat(KARA)}
    nobody = _sealed_to(s, _step(s, "another-piece"))
    assert not nobody & {seat(ILSE), seat(KARA)}


def test_a_grant_of_forces_opens_only_events_logged_while_it_lives(tmp_path: Path) -> None:
    def forces(w: World) -> None:
        for r in w["remits"]:
            if r["post"] == "norra_chancellery":
                r["channels"] = [*r["channels"], "forces"]
                r["grants"] = [
                    {"key": "watch", "to": "kara", "channels": ["forces"], "until": str(DAY)}
                ]

    g = on_table(tmp_path, forces)
    s = g.state
    assert _sealed_to(s, _step(s, "another-piece")) == {seat(ILSE), seat(KARA)}
    later = s.model_copy(update={"in_world_date": DAY + timedelta(days=1)})
    assert _sealed_to(later, _step(later, "another-piece")) == {seat(ILSE)}


def test_every_nation_sealed_event_names_a_row_of_the_channel_table() -> None:
    """Each branch of the event scope that seals by nation goes through a remit channel,
    and its event kind is a row of ``remits.CHANNELS``."""
    source = Path(realism_tick.__file__).read_text()
    body = source[
        source.index("def _scope_of(") : source.index("\ndef ", source.index("def _scope_of("))
    ]
    rows = {r.source.removeprefix("event ") for r in CHANNELS if r.source.startswith("event ")}
    sealed: set[str] = set()
    for branch in re.split(r"\n    if ", body)[1:]:
        if "_nation_scope(" in branch:
            raise AssertionError(f"a branch seals by nation with no channel: {branch[:80]}")
        if not re.search(r"_remit_scope\(|parties_scope\(|conference\.scope\(", branch):
            continue
        for name in re.findall(r"ev\.(\w+)", branch.split(":", 1)[0]):
            sealed.add(getattr(ev, name).model_fields["kind"].default)
    assert sealed and sealed <= rows, sealed - rows
    for r in CHANNELS:
        assert (r.channel is None) == bool(r.why), r


def test_a_seventh_office_reads_by_its_data_alone(tmp_path: Path) -> None:
    """A test-only office no rule names: Kara moves to it and reads what its remit says."""

    def admiralty(w: World) -> None:
        w["assets"].append(
            {"key": "test_admiralty", "kind": "office", "name": "Admiralty", "tier": 3}
        )
        for a in w["assets"]:
            if a["key"] in ("levy_command", "test_admiralty"):
                a["controller"] = "kara" if a["key"] == "test_admiralty" else "olav"
        for c in w["cards"]:
            if c["person"] == "kara":
                c["post"] = "test_admiralty"
        w["remits"].append({"post": "test_admiralty", "channels": ["offers"]})

    s = on_table(tmp_path, admiralty).state
    assert remits.project(s, seat(KARA), s.in_world_date) == {Channel.OFFERS}
    root = Path(remits.__file__).parents[2]
    assert not any("test_admiralty" in f.read_text() for f in root.rglob("*.py"))


# --- noninterference: twin games that differ in one peer secret --------------------------

VERA, WIM, ULF = key_id("vera"), key_id("wim"), key_id("ulf")
CABINET = (ILSE, KARA, VERA, WIM)
"""Four seats of Norra, each holding an office with its own remit."""
OBSERVERS = (*CABINET, ULF, TOMAS)
"""The cabinet, a seat of Norra that holds no office, and a seat of another nation."""


def _citizen(w: World, key: str, name: str, office: str | None) -> None:
    w["entities"].append({"key": key, "kind": "person", "name": name, "parent": "norra"})
    face: World = {
        "person": key,
        "office": "Citizen of Norra",
        "playable": True,
        "principals": ["ilse"],
        "horizon_days": 14,
        "inner_circle": [{"person": "ilse", "channel": "letter"}],
    }
    if office is not None:
        w["assets"].append(
            {"key": office, "kind": "office", "name": name, "tier": 3, "controller": key}
        )
        face["post"] = office
    w["cards"].append(face)
    w["roster"].append({"entity": key, "pitch": name, "reach": name, "composite": True})


def cabinet(w: World) -> None:
    """Two more offices of Norra, each with a remit of its own, and Ulf, who holds none."""
    _citizen(w, "vera", "Vera Dahl", "test_envoys")
    _citizen(w, "wim", "Wim Berg", "test_treasury")
    _citizen(w, "ulf", "Ulf Sand", None)
    w["rules"] = sorted({*w["rules"], "groups"})
    w["remits"] = [
        *w["remits"],
        {"post": "test_envoys", "channels": ["agreements", "offers"]},
        {"post": "test_treasury", "channels": ["figures"]},
    ]


def greys(support: int) -> Callable[[World], None]:
    """The Greys' true support in Norra."""

    def change(w: World) -> None:
        for nation in w["groups"]:
            for g in nation["groups"]:
                if g["key"] == "greys":
                    g["start"] = g["baseline"] = support

    return change


def aims(words: str) -> Callable[[World], None]:
    """Ilse's own aim."""

    def change(w: World) -> None:
        for c in w["cards"]:
            if c["person"] == "ilse":
                c["aims"] = [words]

    return change


def expired(w: World) -> None:
    """Ilse lent Vera the groups to the day before play began."""
    for r in w["remits"]:
        if r["post"] == "norra_chancellery":
            r["grants"] = [
                {
                    "key": "lapsed",
                    "to": "vera",
                    "channels": ["groups"],
                    "until": str(DAY - timedelta(days=1)),
                }
            ]


def cabinet_table(tmp: Path, *changes: Callable[[World], None]) -> Table:
    tmp.mkdir(parents=True, exist_ok=True)
    decl = world(
        tmp,
        office_on(BY_PERSON),
        grammar,
        appoints,
        remitted(CHANCELLOR, GENERAL),
        cabinet,
        *changes,
    )
    return Table(decl, claimed=OBSERVERS)


RANDOM_ID = re.compile(rb"\b[0-9A-HJKMNP-TV-Z]{26}\b")


def _normal(raw: bytes) -> bytes:
    """``raw`` with the random event ids (the only volatile part) made one token."""
    return RANDOM_ID.sub(b"ID", raw)


def prompt(g: Table, person: EntityId) -> bytes:
    """The prompt the seat's agent would be sent, as the adviser and narrator read it."""
    t = _Asked()
    copy = MemoryStore()
    copy.append_all(list(g.store.read(CAMPAIGN)))
    advise(copy, CAMPAIGN, seat(person), "What now?", t)
    (req,) = t.requests
    return req.prompt.encode()


def reads(g: Table, person: EntityId) -> dict[str, bytes]:
    """The whole view and the whole prompt of ``person``'s seat."""
    s = g.state
    return {
        "view": _normal(project(s, seat(person)).model_dump_json().encode()),
        "prompt": _normal(prompt(g, person)),
    }


def told(a: Table, b: Table, observers: tuple[EntityId, ...] = OBSERVERS) -> set[EntityId]:
    """The observers whose view or prompt is not the same bytes in the two games."""
    return {p for p in observers if reads(a, p) != reads(b, p)}


SECRETS: dict[str, tuple[Callable[[World], None], Callable[[World], None], set[EntityId]]] = {
    "true group support": (greys(30), greys(45), {ILSE}),
    "a private aim": (aims("Hold the Norra Plain."), aims("Take the Sudland Coast."), {ILSE}),
}
"""Each peer secret: its two values, and the seats whose remit or own card opens it."""


@pytest.mark.parametrize("secret", list(SECRETS))
def test_a_peer_secret_reaches_only_the_seats_whose_remit_opens_it(
    secret: str, tmp_path: Path
) -> None:
    low, high, owners = SECRETS[secret]
    a = cabinet_table(tmp_path / "a", low)
    b = cabinet_table(tmp_path / "b", high)
    assert told(a, b) == owners


def test_a_sealed_act_reaches_no_other_seat(tmp_path: Path) -> None:
    a = cabinet_table(tmp_path / "a")
    b = cabinet_table(tmp_path / "b")
    b.act(ILSE, ask_tomas(b.today + timedelta(days=1)))
    assert b.filed()
    assert told(a, b) <= {ILSE}


def test_an_expired_grant_opens_nothing(tmp_path: Path) -> None:
    a = cabinet_table(tmp_path / "a", expired, greys(30))
    b = cabinet_table(tmp_path / "b", expired, greys(45))
    assert told(a, b) == {ILSE}


def test_a_refusal_reads_the_same_whatever_a_peer_has_filed(tmp_path: Path) -> None:
    """Vera's remit takes no ask: her ask of Tomas is refused in the same words whether
    or not Ilse has a sealed ask of him filed."""
    a = cabinet_table(tmp_path / "a")
    b = cabinet_table(tmp_path / "b")
    b.act(ILSE, ask_tomas(b.today + timedelta(days=1)))
    said: list[bytes] = []
    for g in (a, b):
        mine = ask_tomas(g.today + timedelta(days=1)).model_copy(update={"holder": VERA})
        before = g.count()
        with pytest.raises(pa.ActRefusedError) as raised:
            g.act(VERA, mine)
        assert g.count() == before
        said.append(str(raised.value).encode())
    assert said == [pa.REFUSAL.encode()] * 2


def test_a_peer_seat_s_face_and_claim_read_the_same_whether_it_is_played(
    tmp_path: Path,
) -> None:
    """Wim's seat claimed by a person in one game and left to the code in the other: no
    other seat's view or prompt tells which."""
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
    assert not told(a, b, others)


# --- the world file --------------------------------------------------------------------


def test_a_remit_needs_the_switch(tmp_path: Path) -> None:
    def no_switch(w: World) -> None:
        w["rules"] = [r for r in w["rules"] if r != "office_remits"]

    with pytest.raises(WorldError, match="remits need office_remits"):
        on_table(tmp_path, no_switch)


def test_a_remit_on_a_thing_that_is_not_an_office_is_refused(tmp_path: Path) -> None:
    def on_force(w: World) -> None:
        w["remits"].append({"post": "norra_levy"})

    with pytest.raises(WorldError, match="is not an office"):
        on_table(tmp_path, on_force)


def test_a_grant_lending_what_the_remit_lacks_is_refused() -> None:
    with pytest.raises(ValidationError, match="lends what it does not hold"):
        Remit(
            post=AssetId("a"),
            acts=(Acts(object=ActObject.PERSON, verbs=frozenset({ActVerb.ASK})),),
            grants=(
                Grant(
                    key="g",
                    to=EntityId("p"),
                    acts=(Acts(object=ActObject.POST, verbs=frozenset({ActVerb.APPOINT})),),
                    until=date(1900, 1, 1),
                ),
            ),
        )
