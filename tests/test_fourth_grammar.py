"""One bounded political-action grammar (GRM).

The toy world of ``tests/test_posts.py`` with ``office`` and ``political_actions`` on and
``office_remits`` off: Ilse holds the chancellery, Kara the command of the levy, Olav is a
colonel with no seat and Tomas holds Sudland. Authority is today's card and post only.
"""

from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, replay, state_hash
from revisionist.core.ids import EntityId
from revisionist.core.realism import political_action as pa
from revisionist.core.realism.effect import (
    ActObject,
    ActParams,
    ActRequest,
    ActVerb,
    Allocate,
    PoliticalAct,
)
from revisionist.core.state import Rule
from revisionist.core.visibility import private_to
from revisionist.engine import catchup, realism_tick
from revisionist.engine.store import load_state
from tests.test_office_question import BY_PERSON, Sitting, office_on
from tests.test_posts import COMMAND, ILSE, KARA, OLAV, TOMAS, seat, world
from tests.test_realism_command import card
from tests.test_territory_model import CAMPAIGN

World = dict[str, Any]


def grammar(w: World) -> None:
    w["rules"] = sorted({*w["rules"], "political_actions"})


def appoints(w: World) -> None:
    """Ilse's card may appoint and dismiss: a data-defined authority, no free text."""
    ilse = card(w, "ilse")
    ilse["authority"] = [*ilse["authority"], {"name": "appointments", "effects": ["appointment"]}]


def appoints_for(person: str) -> Callable[[World], None]:
    def change(w: World) -> None:
        c = card(w, person)
        c.setdefault("inner_circle", [{"person": "olav", "channel": "letter"}])
        c["authority"] = [
            *c.get("authority", []),
            {"name": "appointments", "effects": ["appointment"]},
        ]

    return change


def allocates(w: World) -> None:
    """Kara's card may allocate from the command she holds."""
    kara = card(w, "kara")
    kara["authority"] = [*kara["authority"], {"name": "pay", "effects": ["allocate"]}]


class Table(Sitting):
    @property
    def today(self) -> date:
        found = self.state.in_world_date
        assert found is not None
        return found

    def act(self, person: EntityId, request: ActRequest) -> None:
        realism_tick.cabinet_action(self.store, CAMPAIGN, seat(person), request)

    def filed(self) -> list[ev.Event]:
        return [e for e in self.store.read(CAMPAIGN) if e.kind == "political_act_filed"]

    def count(self) -> int:
        return len(list(self.store.read(CAMPAIGN)))


def table(tmp: Path, *changes: Callable[[World], None]) -> Table:
    tmp.mkdir(parents=True, exist_ok=True)
    return Table(world(tmp, office_on(BY_PERSON), grammar, *changes))


def request(
    verb: ActVerb,
    obj: ActObject,
    object_id: str,
    holder: EntityId,
    on: date,
    key: str = "k1",
    **params: Any,
) -> ActRequest:
    return ActRequest(
        key=key,
        verb=verb,
        object=obj,
        object_id=object_id,
        params=ActParams(**params),
        holder=holder,
        round=on,
    )


def ask_tomas(on: date, key: str = "k1", words: str = "Come to Norra.") -> ActRequest:
    return request(ActVerb.ASK, ActObject.PERSON, TOMAS, ILSE, on, key, words=words, cost=2)


# --- the matrix ----------------------------------------------------------------------


def test_the_matrix_is_josh_s_six_kinds_and_every_verb_once() -> None:
    assert set(pa.MATRIX) == set(ActObject)
    verbs = [v for vs in pa.MATRIX.values() for v in vs]
    assert sorted(verbs) == sorted(ActVerb)
    assert len(verbs) == len(set(verbs)) == 25
    assert pa.MATRIX[ActObject.POST] == {
        ActVerb.APPOINT,
        ActVerb.DISMISS,
        ActVerb.HAND_OVER,
        ActVerb.TAKE_BACK,
    }
    assert pa.MATRIX[ActObject.GROUP] == {ActVerb.APPEAL, ActVerb.CONCEDE, ActVerb.SUPPRESS}


def test_every_handler_takes_only_verbs_in_the_matrix() -> None:
    assert set(pa.HANDLERS) <= {v for vs in pa.MATRIX.values() for v in vs}


def test_every_pair_off_the_matrix_is_refused(tmp_path: Path) -> None:
    g = table(tmp_path, appoints)
    s, day = g.state, g.today
    ids = {
        ActObject.QUESTION: "q",
        ActObject.POST: COMMAND,
        ActObject.PERSON: TOMAS,
        ActObject.HOLDING: COMMAND,
        ActObject.AGREEMENT: "a",
        ActObject.GROUP: "greens",
    }
    for obj in ActObject:
        for verb in ActVerb:
            if verb in pa.MATRIX[obj]:
                continue
            r = request(verb, obj, ids[obj], ILSE, day, cost=1, person=OLAV, choice=True)
            assert not pa.allowed(s, seat(ILSE), r, day), (verb, obj)


def test_a_verb_owned_by_a_later_item_is_refused_not_accepted_as_a_stub(tmp_path: Path) -> None:
    g = table(tmp_path, appoints)
    day = g.today
    later = [v for vs in pa.MATRIX.values() for v in vs if v not in pa.HANDLERS]
    assert ActVerb.HAND_OVER in later and ActVerb.TAKE_BACK in later
    for verb in later:
        obj = next(o for o, vs in pa.MATRIX.items() if verb in vs)
        r = request(verb, obj, COMMAND, ILSE, day, person=OLAV)
        before = g.count()
        with pytest.raises(pa.ActRefusedError):
            g.act(ILSE, r)
        assert g.count() == before


# --- one refusal ---------------------------------------------------------------------


def test_unknown_unauthorized_stale_and_expired_refuse_with_the_same_bytes(
    tmp_path: Path,
) -> None:
    g = table(tmp_path)  # no appointment authority
    day = g.today
    cases = {
        "unknown person": request(
            ActVerb.ASK, ActObject.PERSON, "NOBODY", ILSE, day, words="x", cost=1
        ),
        "unknown post": request(ActVerb.DISMISS, ActObject.POST, "NOWHERE", ILSE, day),
        "unauthorized": request(ActVerb.DISMISS, ActObject.POST, COMMAND, ILSE, day),
        "stale holder": request(ActVerb.ASK, ActObject.PERSON, TOMAS, KARA, day, cost=1),
        "stale round": ask_tomas(day - timedelta(days=1)),
        "expired grant": ask_tomas(day).model_copy(update={"grant": "old"}),
        "foreign post": request(ActVerb.APPOINT, ActObject.POST, COMMAND, TOMAS, day, person=OLAV),
    }
    said: set[bytes] = set()
    before = g.count()
    for name, r in cases.items():
        actor = TOMAS if name == "foreign post" else ILSE
        with pytest.raises(pa.ActRefusedError) as raised:
            g.act(actor, r)
        said.add(str(raised.value).encode())
    assert said == {pa.REFUSAL.encode()}
    assert g.count() == before


def test_the_switch_off_refuses_and_the_fold_takes_no_act(tmp_path: Path) -> None:
    g = Table(world(tmp_path, office_on(BY_PERSON)))
    s = g.state
    assert Rule.POLITICAL_ACTIONS not in s.rules
    assert "political_acts" not in s.model_dump(mode="json")
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, ask_tomas(g.today))
    act = PoliticalAct(request=ask_tomas(g.today), actor=seat(ILSE), filed=g.today)
    g.add(ev.PoliticalActFiled(act=act), private_to(seat(ILSE)))
    with pytest.raises(FoldError, match="political_actions"):
        _ = g.state


# --- filing, retry, fog --------------------------------------------------------------


def test_an_act_is_filed_sealed_to_its_seat_and_a_retry_files_nothing(tmp_path: Path) -> None:
    g = table(tmp_path)
    r = ask_tomas(g.today + timedelta(days=1))
    g.act(ILSE, r)
    (filed,) = g.filed()
    assert filed.scope == private_to(seat(ILSE))
    assert "political_act_filed" in catchup.NEVER
    g.act(ILSE, r)  # the same act under the same key: harmless
    assert len(g.filed()) == 1
    with pytest.raises(pa.ActRefusedError) as raised:
        g.act(ILSE, ask_tomas(r.round, words="Stay away."))  # same key, other words
    assert str(raised.value) == pa.REFUSAL
    assert len(g.filed()) == 1


def test_the_same_key_from_another_seat_is_another_act(tmp_path: Path) -> None:
    g = table(tmp_path)
    on = g.today + timedelta(days=1)
    g.act(ILSE, ask_tomas(on))
    g.act(TOMAS, request(ActVerb.ASK, ActObject.PERSON, ILSE, TOMAS, on, words="No.", cost=0))
    assert {e.actor for e in g.filed()} == {seat(ILSE), seat(TOMAS)}
    assert len(g.state.political_acts) == 2


def test_another_seat_reads_nothing_of_a_filed_act(tmp_path: Path) -> None:
    g = table(tmp_path)
    g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))
    for other in (KARA, TOMAS):
        seen = catchup.seat_events(g.store, CAMPAIGN, seat(other), 0, 99)
        assert not [e for e in seen if e.event.kind == "political_act_filed"]
    mine = catchup.seat_events(g.store, CAMPAIGN, seat(ILSE), 0, 99)
    assert not [e for e in mine if e.event.kind == "political_act_filed"]  # never fed, even home


def test_a_filed_act_replays_to_the_same_state(tmp_path: Path) -> None:
    g = table(tmp_path)
    g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))
    once = load_state(g.store, CAMPAIGN)
    again = replay(g.store.read(CAMPAIGN))
    assert state_hash(once) == state_hash(again)


# --- the round -----------------------------------------------------------------------


def test_a_round_s_acts_come_in_the_fixed_order_not_the_order_filed(tmp_path: Path) -> None:
    g = table(tmp_path)
    on = g.today + timedelta(days=1)
    g.act(ILSE, ask_tomas(on, key="a"))
    g.act(TOMAS, request(ActVerb.ASK, ActObject.PERSON, ILSE, TOMAS, on, key="b", cost=0))
    g.act(ILSE, ask_tomas(on + timedelta(days=1), key="c"))
    s = g.state
    found = pa.due(s, on)
    expected = sorted(["a", "b"], key=lambda k: TOMAS if k == "a" else ILSE)
    assert [a.request.key for a in found] == expected
    assert [pa.order_key(s, a) for a in found] == sorted(pa.order_key(s, a) for a in found)
    assert pa.order_key(s, found[0])[:3] == (CAMPAIGN, on, "person")


def test_an_ask_lands_at_its_round_as_an_ordinary_ask(tmp_path: Path) -> None:
    g = table(tmp_path)
    g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))
    g.tick()
    (routed,) = [p for p in g.payloads(ev.OrderRouted) if p.order.issuer == seat(ILSE)]
    (part,) = routed.order.parts
    assert part.target == TOMAS and part.ask == "Come to Norra."


def test_an_act_its_seat_may_no_longer_take_lands_nothing(tmp_path: Path) -> None:
    g = table(tmp_path)
    g.act(ILSE, ask_tomas(g.today + timedelta(days=1)))
    s = g.state
    (act,) = s.political_acts.values()
    moved = s.model_copy(
        update={
            "seats": {
                **s.seats,
                seat(ILSE): s.seats[seat(ILSE)].model_copy(update={"embodies": KARA}),
            }
        }
    )
    assert pa.resolve(moved, act, act.request.round) == []
    assert pa.resolve(s, act, act.request.round)


def test_dismissal_needs_the_card_s_authority(tmp_path: Path) -> None:
    plain = table(tmp_path / "plain")
    on_day = plain.today
    r = request(ActVerb.DISMISS, ActObject.POST, COMMAND, ILSE, on_day)
    assert not pa.allowed(plain.state, seat(ILSE), r, on_day)
    g = table(tmp_path / "with", appoints)
    assert pa.allowed(g.state, seat(ILSE), r, on_day)
    (made,) = pa.resolve(g.state, PoliticalAct(request=r, actor=seat(ILSE), filed=on_day), on_day)
    assert isinstance(made, ev.OrderRouted)
    (part,) = made.order.parts
    assert part.effect is not None and part.effect.kind == "appointment"


def test_a_holding_takes_only_its_own_kind_of_order(tmp_path: Path) -> None:
    g = table(tmp_path, allocates)
    s, day = g.state, g.today
    give = Allocate(recipient=OLAV, what="pay", amount=1, unit="crowns")
    allocate = request(ActVerb.ALLOCATE, ActObject.HOLDING, COMMAND, KARA, day, effect=give)
    assert pa.allowed(s, seat(KARA), allocate, day)
    as_order = allocate.model_copy(update={"verb": ActVerb.ORDER})
    assert not pa.allowed(s, seat(KARA), as_order, day)  # an allocation is not an order
    assert not pa.allowed(s, seat(KARA), allocate.model_copy(update={"object_id": "NONE"}), day)


def test_a_post_of_another_nation_is_out_of_reach(tmp_path: Path) -> None:
    g = table(tmp_path, appoints, appoints_for("tomas"))
    day = g.today
    mine = request(ActVerb.DISMISS, ActObject.POST, COMMAND, ILSE, day)
    theirs = mine.model_copy(update={"holder": TOMAS})
    assert pa.allowed(g.state, seat(ILSE), mine, day)
    assert not pa.allowed(g.state, seat(TOMAS), theirs, day)


def test_a_vote_on_a_question_decided_by_one_person_is_refused(tmp_path: Path) -> None:
    g = table(tmp_path)
    g.ask()
    q = next(iter(g.state.office_questions))
    day = g.today
    vote = request(ActVerb.VOTE, ActObject.QUESTION, q, ILSE, day, choice=True)
    decide = request(ActVerb.DECIDE, ActObject.QUESTION, q, ILSE, day, key="d", choice=True)
    assert not pa.allowed(g.state, seat(ILSE), vote, day)
    assert pa.allowed(g.state, seat(ILSE), decide, day)
    assert not pa.allowed(g.state, seat(KARA), decide.model_copy(update={"holder": KARA}), day)


def test_a_decision_filed_for_the_sitting_decides_it(tmp_path: Path) -> None:
    g = table(tmp_path)
    opened = g.ask()
    sits = opened.question.sits
    g.act(
        ILSE,
        request(
            ActVerb.DECIDE, ActObject.QUESTION, opened.question.question_id, ILSE, sits, choice=True
        ),
    )
    made = g.until_decided()
    assert made.removed is True
