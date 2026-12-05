"""Monthly service budgets (BGT).

The toy table of ``tests/test_fourth_rounds.py`` with ``territories``, ``holders``,
``economy`` and ``service_budgets`` on. Norra earns output 10 and manpower 2000 on the
first of each month, from 1 May (the game starts on 2 April 1900). Its budget: the
chancellery (Ilse) sets the split; the army's office is the levy command (Kara), the
navy's a new admiralty (Olav). Requests fall due on the 3rd, the split on the 10th. The
world's first split gives the army half and the navy three tenths; every army seat is
kept at output 2 and manpower 100, every navy seat at 1 and 50.

Worked example: on 10 April nothing has been paid, so both services are held, the army
short of 2 and 100, the navy of 1 and 50, and no seat is allotted anything. On 10 May the
free balance is 10 and 2000: the army's envelope takes 5 and 1000, the navy's 3 and 600,
each seat is topped up to its floor, and 2 and 400 stay the nation's. On 10 June the pools
are 20 and 4000 and the envelopes hold 8 and 1600, so the free balance is 12 and 2400:
last month's split gives the army 6 and 1200 and the navy 3.6 and 720.
"""

from datetime import date
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply
from revisionist.core.ids import EntityId
from revisionist.core.realism import economy
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import service_budget as sb
from revisionist.core.realism.economy import Pools
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb
from revisionist.core.realism.service_budget import Budget, Purse
from revisionist.core.state import State
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_rounds import World, one_day_wakes, table, until
from tests.test_posts import ILSE, KARA, NORRA, OLAV, TOMAS, asset_id, seat, world
from tests.test_realism_command import card
from tests.test_territory_model import CAMPAIGN, refused

V = ActVerb
H = ActObject.HOLDING
ADMIRALTY = asset_id("norra_admiralty")
APR_10, MAY_3, MAY_10, JUNE_10 = (
    date(1900, 4, 10),
    date(1900, 5, 3),
    date(1900, 5, 10),
    date(1900, 6, 10),
)
EVERY_RANK = range(6)


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def floors(output: float, manpower: float) -> list[dict[str, Any]]:
    return [{"rank": r, "output": output, "manpower": manpower} for r in EVERY_RANK]


def norra(**fields: Any) -> dict[str, Any]:
    found: dict[str, Any] = {
        "nation": "norra",
        "splitter": "norra_chancellery",
        "request_day": 3,
        "split_day": 10,
        "services": [
            {
                "key": "army",
                "office": "levy_command",
                "members": ["levy_command"],
                "share": 0.5,
                "floors": floors(2, 100),
            },
            {
                "key": "navy",
                "office": "norra_admiralty",
                "members": ["norra_admiralty"],
                "share": 0.3,
                "floors": floors(1, 50),
            },
        ],
    }
    return {**found, **fields}


def admiralty(w: World) -> None:
    """Olav holds the admiralty, an office of his own."""
    w["assets"].append(
        {
            "key": "norra_admiralty",
            "kind": "office",
            "name": "Admiral of the Norra Fleet",
            "tier": 3,
            "controller": "olav",
        }
    )
    card(w, "olav").update(post="norra_admiralty", playable=True)
    w["roster"].append(
        {"entity": "olav", "pitch": "The admiral.", "reach": "The fleet.", "composite": True}
    )


def economic(w: World) -> None:
    w["rules"] = sorted({*w["rules"], "territories", "holders", "economy"})


def budgeted(*declared: dict[str, Any]) -> Any:
    def edit(w: World) -> None:
        w["rules"] = sorted({*w["rules"], "service_budgets"})
        w["budgets"] = list(declared or (norra(),))

    return edit


PLAYED = (ILSE, KARA, OLAV, TOMAS)


def board(tmp: Path, *declared: dict[str, Any]) -> Table:
    return table(tmp, admiralty, economic, budgeted(*declared), claimed=PLAYED)


def budget(state: State) -> Budget:
    return state.economy.budgets[NORRA]


def service(state: State, key: str) -> sb.Service:
    found = budget(state).service(key)
    assert found is not None
    return found


def asking(
    person: EntityId, on: date, output: float, manpower: float, key: str = "r1"
) -> ActRequest:
    return request(
        V.ALLOCATE, H, NORRA, person, on, key=key, ask=Purse(output=output, manpower=manpower)
    )


def splitting(on: date, key: str = "s1", **shares: float) -> ActRequest:
    return request(V.ALLOCATE, H, NORRA, ILSE, on, key=key, shares=shares)


def pools(state: State) -> Pools:
    return state.economy.pools.get(NORRA, Pools())


def conserved(state: State) -> None:
    """One ledger: the envelopes are part of the pools, and the allotments of each envelope."""
    b = budget(state)
    held = pools(state)
    reserved = b.reserved()
    assert reserved.output <= held.output and reserved.manpower <= held.manpower
    for s in b.services:
        assert s.envelope.covers(sb.total(s.allotted.values()))


# --- declaring ------------------------------------------------------------------------


def test_the_world_declares_each_nations_budget_by_office_and_rank(tmp_path: Path) -> None:
    g = board(tmp_path)
    b = budget(g.state)
    assert [(s.key, s.office, s.share) for s in b.services] == [
        ("army", asset_id("levy_command"), 0.5),
        ("navy", ADMIRALTY, 0.3),
    ]
    assert service(g.state, "army").floor(3) == Purse(output=2, manpower=100)
    assert (b.request_day, b.split_day, b.split, b.month) == (3, 10, {}, None)


def test_a_budget_needs_its_rule_offices_of_its_nation_and_a_whole_to_give(tmp_path: Path) -> None:
    def no_rule(w: World) -> None:
        w["budgets"] = [norra()]

    for sub in ("a", "b", "c"):
        (tmp_path / sub).mkdir()
    base = (admiralty, economic)
    off = world(tmp_path / "a", *base, no_rule)
    assert "rules: budgets need the service_budgets rule" in refused(off)
    bad = norra(request_day=3, split_day=6, splitter="norra")
    bad["services"][1]["share"] = 0.6
    bad["services"][1]["office"] = "nowhere"
    problems = refused(world(tmp_path / "b", *base, budgeted(bad)))
    assert "budget norra: norra is not an office" in problems
    assert "budget norra: nowhere is not an office" in problems
    assert "budget norra: the first split gives out more than the whole" in problems
    assert "budget norra: the split falls due 7 days or more after the requests" in problems
    infinite = norra()
    infinite["services"][0]["floors"] = floors(float("inf"), 1)
    with pytest.raises(ValueError, match="finite"):
        world(tmp_path / "c", *base, budgeted(infinite))


def test_a_part_is_rounded_down_so_no_split_gives_out_more_than_there_is() -> None:
    whole = Purse(output=1, manpower=10)
    thirds = [whole.part(1 / 3) for _ in range(3)]
    assert thirds[0] == Purse(output=0.333333, manpower=3.333333)
    assert whole.covers(sb.total(thirds))


def test_amounts_are_finite_and_never_negative() -> None:
    for bad in (float("inf"), float("nan"), -1.0):
        with pytest.raises(ValueError):
            Purse(output=bad)
    with pytest.raises(ValueError):
        sb.Floor(rank=0, floor=Purse(manpower=float("inf")))


# --- the month ------------------------------------------------------------------------


def test_with_no_income_every_service_is_held_and_nothing_is_allotted(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, APR_10)
    army, navy = service(g.state, "army"), service(g.state, "navy")
    assert (army.held, army.shortfall, army.allotted) == (True, Purse(output=2, manpower=100), {})
    assert (navy.held, navy.shortfall, navy.allotted) == (True, Purse(output=1, manpower=50), {})
    assert budget(g.state).reserved() == Purse()
    conserved(g.state)


def test_the_world_split_gives_each_envelope_its_share_and_keeps_the_rest(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    army, navy = service(g.state, "army"), service(g.state, "navy")
    assert army.envelope == Purse(output=5, manpower=1000)
    assert navy.envelope == Purse(output=3, manpower=600)
    assert army.allotted == {asset_id("levy_command"): Purse(output=2, manpower=100)}
    assert navy.allotted == {ADMIRALTY: Purse(output=1, manpower=50)}
    assert not army.held and not navy.held
    assert pools(g.state) == Pools(output=10, manpower=2000)
    conserved(g.state)


def test_a_new_month_splits_only_the_free_balance_and_keeps_every_floor(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, JUNE_10)
    army, navy = service(g.state, "army"), service(g.state, "navy")
    assert army.added == Purse(output=6, manpower=1200)
    assert navy.added == Purse(output=3.6, manpower=720)
    assert army.envelope == Purse(output=11, manpower=2200)
    assert army.allotted == {asset_id("levy_command"): Purse(output=2, manpower=100)}
    assert pools(g.state) == Pools(output=20, manpower=4000)
    assert len([p for p in g.payloads(ev.BudgetSet) if p.on == JUNE_10]) == 1
    conserved(g.state)


def test_the_splitters_split_is_taken_on_its_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_3)
    g.act(ILSE, splitting(MAY_10, army=0.2, navy=0.6))
    until(g, MAY_10)
    assert service(g.state, "army").envelope == Purse(output=2, manpower=400)
    assert service(g.state, "navy").envelope == Purse(output=6, manpower=1200)
    assert budget(g.state).split == {"army": 0.2, "navy": 0.6}


def test_a_silent_splitter_keeps_last_months_split(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_3)
    g.act(ILSE, splitting(MAY_10, army=0.2, navy=0.6))
    until(g, JUNE_10)
    # 20 and 4000 less the 8 and 1600 set aside in May
    assert service(g.state, "army").added == Purse(output=2.4, manpower=480)
    assert service(g.state, "navy").added == Purse(output=7.2, manpower=1440)


def test_requests_open_sealed_to_the_splitter_and_a_silent_one_is_its_last_envelope(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    g.act(KARA, asking(KARA, date(1900, 6, 3), 9, 900))
    until(g, date(1900, 6, 3))
    army, navy = service(g.state, "army"), service(g.state, "navy")
    assert army.request == Purse(output=9, manpower=900)
    assert navy.request == Purse(output=3, manpower=600)
    opened = [e for e in g.store.read(CAMPAIGN) if e.kind == "budget_set"]
    assert opened and all(e.scope.known_by == frozenset({seat(ILSE)}) for e in opened)


def test_filing_order_changes_no_outcome(tmp_path: Path) -> None:
    def played(sub: str, first: EntityId) -> list[Budget]:
        g = board(tmp_path / sub)
        until(g, MAY_10)
        asks = {
            KARA: asking(KARA, date(1900, 6, 3), 9, 900),
            OLAV: asking(OLAV, date(1900, 6, 3), 4, 80),
        }
        for who in sorted(asks, key=lambda p: p != first):
            g.act(who, asks[who])
        until(g, date(1900, 6, 3))
        return [p.budget for p in g.payloads(ev.BudgetSet)]

    assert played("a", KARA) == played("b", OLAV)


def test_retries_and_refilings_keep_one_ledger_month_after_month(tmp_path: Path) -> None:
    g = board(tmp_path / "on")
    plain = table(tmp_path / "off", admiralty, economic, claimed=PLAYED)
    until(g, MAY_3)
    first = splitting(MAY_10, army=0.2, navy=0.6)
    g.act(ILSE, first)
    g.act(ILSE, first)
    g.act(ILSE, splitting(MAY_10, key="s2", army=0.4, navy=0.4))
    until(g, MAY_10)
    assert budget(g.state).split == {"army": 0.4, "navy": 0.4}
    assert service(g.state, "army").envelope == Purse(output=4, manpower=800)
    last = budget(g.state).reserved()
    for month in (6, 7, 8):
        on = date(1900, month, 10)
        until(g, on)
        until(plain, on)
        conserved(g.state)
        assert pools(g.state) == plain.state.economy.pools[NORRA]
        now = budget(g.state).reserved()
        assert now.covers(last)
        last = now


def test_a_silent_splitter_looks_to_the_services_like_one_who_kept_his_split(
    tmp_path: Path,
) -> None:
    def month(sub: str, played: bool) -> State:
        g = board(tmp_path / sub)
        until(g, MAY_10)
        if played:
            g.act(ILSE, splitting(JUNE_10, army=0.5, navy=0.3))
        until(g, JUNE_10)
        assert [p.on for p in g.payloads(ev.BudgetSet)][-1] == JUNE_10
        return g.state

    played, silent = month("a", True), month("b", False)
    for person in (KARA, OLAV, TOMAS):
        assert (
            economy.seen_by(played, seat(person)).model_dump_json()
            == economy.seen_by(silent, seat(person)).model_dump_json()
        )


def test_a_filed_split_changes_nothing_before_its_round(tmp_path: Path) -> None:
    quiet, filed = board(tmp_path / "a"), board(tmp_path / "b")
    for g in (quiet, filed):
        until(g, MAY_3)
    filed.act(ILSE, splitting(MAY_10, army=0.2, navy=0.6))
    eve = date(1900, 5, 9)
    for g in (quiet, filed):
        until(g, eve)
    assert budget(quiet.state) == budget(filed.state)
    for person in PLAYED:
        assert economy.seen_by(quiet.state, seat(person)) == economy.seen_by(
            filed.state, seat(person)
        )
    for g in (quiet, filed):
        until(g, MAY_10)
    assert service(quiet.state, "army").envelope != service(filed.state, "army").envelope


def test_only_the_named_offices_may_ask_or_split_and_only_on_their_round(tmp_path: Path) -> None:
    g = board(tmp_path)
    wrong = (
        (KARA, request(V.ALLOCATE, H, NORRA, KARA, MAY_10, key="x", shares={"army": 1.0})),
        (ILSE, asking(ILSE, MAY_3, 1, 1)),
        (KARA, asking(KARA, MAY_10, 1, 1)),
        (ILSE, splitting(MAY_3, army=0.5)),
        (ILSE, splitting(MAY_10, army=0.7, navy=0.4)),
        (ILSE, splitting(MAY_10, marines=0.1)),
        (TOMAS, asking(TOMAS, MAY_3, 1, 1)),
    )
    for who, req in wrong:
        with pytest.raises(pa.ActRefusedError) as refused_act:
            g.act(who, req)
        assert str(refused_act.value) == pa.REFUSAL


# --- what each office sees ------------------------------------------------------------


def test_a_service_office_sees_its_envelope_and_held_and_nothing_else(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, APR_10)
    seen = economy.seen_by(g.state, seat(KARA)).budgets[NORRA]
    (army,) = seen.services
    assert (army.key, army.held, army.shortfall, seen.split) == ("army", True, Purse(), {})
    assert economy.seen_by(g.state, seat(ILSE)).budgets[NORRA] == budget(g.state)
    assert NORRA not in economy.seen_by(g.state, seat(TOMAS)).budgets


def test_the_army_sees_the_same_whatever_the_navy_holds(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, MAY_10)
    state = g.state
    b = budget(state)
    navy = service(state, "navy").model_copy(update={"envelope": Purse(output=0.5, manpower=7)})
    twin = state.model_copy(
        update={
            "economy": state.economy.model_copy(
                update={
                    "budgets": {NORRA: b.model_copy(update={"services": (b.services[0], navy)})}
                }
            )
        }
    )
    assert (
        economy.seen_by(state, seat(KARA)).model_dump_json()
        == economy.seen_by(twin, seat(KARA)).model_dump_json()
    )


# --- the switch -----------------------------------------------------------------------


def test_off_the_economy_emits_its_old_events_only(tmp_path: Path) -> None:
    g = table(tmp_path, admiralty, economic, claimed=PLAYED)
    until(g, MAY_10)
    assert g.payloads(ev.BudgetSet) == []
    assert g.state.economy.budgets == {}
    assert "budgets" not in g.state.economy.model_dump()


def test_the_fold_takes_a_budget_only_for_a_nation_that_declared_one(tmp_path: Path) -> None:
    g = board(tmp_path)
    until(g, date(1900, 4, 4))
    s: State = g.state
    last = next(e for e in reversed(list(g.store.read(CAMPAIGN))) if e.kind == "budget_set")
    b = budget(s)
    army = b.services[0]
    forged = (
        (b.model_copy(update={"nation": TOMAS}), "declared no budget"),
        (b.model_copy(update={"split_day": 20}), "not as declared"),
        (
            b.model_copy(
                update={
                    "services": (
                        army.model_copy(
                            update={"allotted": {asset_id("levy_command"): Purse(output=1)}}
                        ),
                        *b.services[1:],
                    )
                }
            ),
            "allots more than its envelope",
        ),
    )
    for made, why in forged:
        with pytest.raises(FoldError, match=why):
            apply(
                s.model_copy(update={"last_seq": last.seq - 1}),
                last.model_copy(update={"payload": ev.BudgetSet(budget=made, on=APR_10)}),
            )
