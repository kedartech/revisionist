"""Papers published, and withheld by the offices an arrangement lets censor (PWH).

The toy table of ``tests/test_fourth_arrangements.py`` with ``publication`` on: Ilse
holds the chancellery, Kara the command of the levy, Tomas Sudland. Ilse holds a paper
from Olav with an open line and a line she would keep; where the arrangement names the
command a censor, Kara may let a publication pass or withhold it by its due day.
"""

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from revisionist.core import events as ev
from revisionist.core.fold import FoldError, apply, state_hash
from revisionist.core.ids import DocumentId, EntityId, EventId, derived_id
from revisionist.core.realism import political_action as pa
from revisionist.core.realism import publication as pub
from revisionist.core.realism.card import ChannelKind
from revisionist.core.realism.document import (
    BodyField,
    DocumentKind,
    DocumentTruth,
    DocumentView,
)
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb
from revisionist.core.state import State
from revisionist.core.visibility import PUBLIC, Scope, Visibility
from revisionist.engine import campaign as cmp
from revisionist.engine import catchup
from tests.test_fourth_arrangements import arranged, norra
from tests.test_fourth_grammar import Table, request
from tests.test_fourth_rounds import START, one_day_wakes, table, until
from tests.test_posts import ILSE, KARA, OLAV, TOMAS, seat
from tests.test_territory_model import CAMPAIGN, created, refused

V = ActVerb
H = ActObject.HOLDING
World = dict[str, Any]
REVIEW = 2
LINES = (
    BodyField(label="rifles", value=400, unit="rifles"),
    BodyField(label="aim", value="take Sudland by spring"),
    BodyField(label="men", value=1200, unit="men"),
)


@pytest.fixture(autouse=True)
def _one_day(monkeypatch: pytest.MonkeyPatch) -> None:
    one_day_wakes(monkeypatch)


def publishing(silent: str | None = "lapse", censor: tuple[str, ...] = ("levy_command",)) -> Any:
    """``publication`` on, the command a censor, and Norra's review declared."""
    arrange = arranged(norra(censor=list(censor)))

    def edit(w: World) -> None:
        arrange(w)
        w["rules"] = sorted({*w["rules"], "publication"})
        if silent is not None:
            w["reviews"] = [{"nation": "norra", "review_days": REVIEW, "silent": silent}]

    return edit


def board(tmp: Path, **kw: Any) -> Table:
    g = table(tmp, publishing(**kw))
    plant(g)
    return g


def plant(g: Table, known_by: tuple[EntityId, ...] = (ILSE, TOMAS)) -> DocumentId:
    """Olav's paper, told to Ilse's seat and, unseen by her, to Tomas's."""
    state = g.state
    doc_id = DocumentId(derived_id(CAMPAIGN, "olav-paper"))
    view = DocumentView(
        doc_id=doc_id,
        kind=DocumentKind.REPORT,
        author=OLAV,
        issued=g.today,
        arrives=g.today,
        channel=ChannelKind.LETTER,
        title="Olav to the chancellery, private",
        body=LINES,
        scope=Scope(
            visibility=Visibility.RESTRICTED, known_by=frozenset(seat(p) for p in known_by)
        ),
    )
    g.store.append_all(
        [
            ev.Event(
                event_id=EventId(derived_id(CAMPAIGN, "olav-paper-event")),
                campaign_id=CAMPAIGN,
                seq=state.last_seq + 1,
                tick=state.tick,
                scope=view.scope,
                payload=ev.DocumentIssued(document=view, truth=DocumentTruth(doc_id=doc_id)),
                versions=cmp.versions(),
            )
        ]
    )
    return doc_id


PAPER = DocumentId(derived_id(CAMPAIGN, "olav-paper"))


def putting(
    person: EntityId, on: date, fields: tuple[str, ...] = ("rifles",), key: str = "p1"
) -> ActRequest:
    return request(V.PUBLISH, H, PAPER, person, on, key=key, fields=fields, words="The rifles")


def choosing(person: EntityId, on: date, pid: str, release: bool, key: str = "c1") -> ActRequest:
    return request(V.PUBLISH if release else V.WITHHOLD, H, pid, person, on, key=key)


def only(g: Table) -> pub.Publication:
    (found,) = g.state.publications.values()
    return found


def printed(g: Table) -> list[DocumentView]:
    return [
        p.document
        for p in g.payloads(ev.DocumentIssued)
        if p.document.doc_id != PAPER and p.document.scope == PUBLIC
    ]


def notices(g: Table, person: EntityId = ILSE) -> list[str]:
    """Every publication event the person's seat may read, in log order."""
    mine = seat(person)
    return [
        e.payload.model_dump_json()
        for e in g.store.read(CAMPAIGN)
        if isinstance(e.payload, ev.PublicationSet) and mine in e.scope.known_by
    ]


# --- publishing ------------------------------------------------------------------------


def test_with_no_censor_a_paper_prints_its_chosen_lines_at_its_round(tmp_path: Path) -> None:
    g = board(tmp_path, censor=())
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    (page,) = printed(g)
    assert [f.label for f in page.body] == ["rifles"]
    assert (page.author, page.scope, page.title) == (ILSE, PUBLIC, "The rifles")
    assert page.doc_id != PAPER and page.issued == on
    assert only(g).status is pub.Status.RELEASED


def test_the_page_carries_no_hidden_line_reader_or_source(tmp_path: Path) -> None:
    """The source names Tomas as a hidden reader and carries Ilse's aim: neither, nor the
    source's id, title or author, is on the page or in its public event."""
    g = board(tmp_path, censor=())
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on, ("rifles", "men")))
    until(g, on + timedelta(days=1))
    (page,) = printed(g)
    text = page.model_dump_json()
    for secret in ("take Sudland", PAPER, "Olav to the chancellery", OLAV, seat(TOMAS)):
        assert secret not in text
    assert [f.label for f in page.body] == ["rifles", "men"]
    assert len(page.body) == 2
    public = [e for e in g.store.read(CAMPAIGN) if e.scope == PUBLIC]
    assert all(PAPER not in e.model_dump_json() for e in public)


def test_the_source_stays_sealed_and_whole(tmp_path: Path) -> None:
    g = board(tmp_path, censor=())
    before = g.state.documents[PAPER]
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    assert g.state.documents[PAPER] == before
    assert g.state.documents[PAPER].view.scope.visibility is Visibility.RESTRICTED


def test_a_release_named_twice_prints_once(tmp_path: Path) -> None:
    g = board(tmp_path, censor=())
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    g.act(ILSE, putting(ILSE, on, ("rifles",), key="p2"))
    until(g, on + timedelta(days=1))
    g.act(ILSE, putting(ILSE, g.today + timedelta(days=1), ("rifles",), key="p3"))
    until(g, g.today + timedelta(days=1))
    assert len(printed(g)) == 1
    assert len(g.state.publications) == 1


def test_an_act_filed_after_done_changes_nothing_before_its_round(tmp_path: Path) -> None:
    g = board(tmp_path, censor=())
    seen = notices(g)
    g.act(ILSE, putting(ILSE, START + timedelta(days=2)))
    assert g.state.publications == {}
    assert notices(g) == seen and printed(g) == []


def test_only_a_holder_of_the_paper_publishes_and_only_its_own_lines(tmp_path: Path) -> None:
    """Kara never held the paper; Tomas holds it but is not of Norra; a line the paper
    lacks, a line named twice, or none, is refused alike."""
    g = board(tmp_path, censor=())
    on = START + timedelta(days=1)
    for person, fields in (
        (KARA, ("rifles",)),
        (TOMAS, ("rifles",)),
        (ILSE, ("guns",)),
        (ILSE, ("rifles", "rifles")),
        (ILSE, ()),
    ):
        with pytest.raises(pa.ActRefusedError) as refused:
            g.act(person, putting(person, on, fields))
        assert str(refused.value) == str(pa.ActRefusedError())


def test_without_the_rule_nothing_publishes(tmp_path: Path) -> None:
    def edit(w: World) -> None:
        arranged(norra())(w)

    g = table(tmp_path, edit)
    plant(g)
    with pytest.raises(pa.ActRefusedError):
        g.act(ILSE, putting(ILSE, START + timedelta(days=1)))


# --- censoring -------------------------------------------------------------------------


def test_a_censor_withholds_and_nothing_prints(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    p = only(g)
    assert (p.status, p.due) == (pub.Status.PENDING, on + timedelta(days=REVIEW))
    assert printed(g) == []
    g.act(KARA, choosing(KARA, p.due, p.publication_id, release=False))
    until(g, p.due + timedelta(days=1))
    assert only(g).status is pub.Status.WITHHELD
    assert printed(g) == []
    assert g.state.documents[PAPER].view.body == LINES


def test_a_censor_lets_it_pass_and_it_prints_on_its_due_day(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    p = only(g)
    g.act(KARA, choosing(KARA, p.due, p.publication_id, release=True))
    until(g, p.due + timedelta(days=1))
    (page,) = printed(g)
    assert (only(g).status, page.issued) == (pub.Status.RELEASED, p.due)


def test_only_a_current_censor_may_choose(tmp_path: Path) -> None:
    """Ilse publishes and does not hold a censor office; Tomas is of another nation."""
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    pid = only(g).publication_id
    for person in (ILSE, TOMAS):
        with pytest.raises(pa.ActRefusedError):
            g.act(person, choosing(person, g.today + timedelta(days=1), pid, release=False))


def test_a_choice_after_the_due_day_is_refused(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    p = only(g)
    with pytest.raises(pa.ActRefusedError):
        g.act(KARA, choosing(KARA, p.due + timedelta(days=1), p.publication_id, False))


@pytest.mark.parametrize(("silent", "status"), [("lapse", "lapsed"), ("release", "released")])
def test_a_silent_censor_gets_the_nation_s_default(
    tmp_path: Path, silent: str, status: str
) -> None:
    g = board(tmp_path, silent=silent)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=REVIEW + 1))
    assert only(g).status.value == status
    assert len(printed(g)) == (status == "released")


def test_with_no_review_declared_the_default_is_deny(tmp_path: Path) -> None:
    g = board(tmp_path, silent=None)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=pub.REVIEW_DAYS + 1))
    assert only(g).status is pub.Status.LAPSED
    assert printed(g) == []


def test_an_absent_censor_seat_fires_the_same_default_with_the_same_notices(
    tmp_path: Path,
) -> None:
    """Kara unclaimed (away) and Kara claimed but silent: the same outcome on the same
    day, and the publisher is told the same in the same words."""
    out = []
    for n, claimed in enumerate(((ILSE, KARA, TOMAS), (ILSE, TOMAS))):
        g = table(tmp_path / str(n), publishing(silent="release"), claimed=claimed)
        plant(g)
        on = START + timedelta(days=1)
        g.act(ILSE, putting(ILSE, on))
        until(g, on + timedelta(days=REVIEW + 1))
        out.append((notices(g), [p.model_dump() for p in printed(g)], only(g)))
    assert out[0] == out[1]


def test_a_then_b_and_b_then_a_give_the_same_outcome(tmp_path: Path) -> None:
    """Two censors: the command withholds and the chancellery lets it pass, filed in both
    orders; one withholding stops it either way, and the logs end alike."""
    hashes, kinds = [], []
    for n in range(2):
        g = table(tmp_path / str(n), publishing(censor=("levy_command", "norra_chancellery")))
        plant(g, known_by=(KARA, TOMAS))
        on = START + timedelta(days=1)
        g.act(KARA, putting(KARA, on))
        until(g, on + timedelta(days=1))
        p = only(g)
        moves = [
            (KARA, choosing(KARA, p.due, p.publication_id, False, "a")),
            (ILSE, choosing(ILSE, p.due, p.publication_id, True, "b")),
        ]
        for person, act in moves if n == 0 else reversed(moves):
            g.act(person, act)
        until(g, p.due + timedelta(days=1))
        assert only(g).status is pub.Status.WITHHELD
        hashes.append(state_hash(g.state))
        kinds.append([e.kind for e in g.store.read(CAMPAIGN)])
    assert kinds[0] == kinds[1]
    assert hashes[0] == hashes[1]


@pytest.mark.parametrize("first", [False, True])
def test_a_withholding_stands_against_a_release_by_the_same_seat(
    tmp_path: Path, first: bool
) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    p = only(g)
    g.act(KARA, choosing(KARA, p.due, p.publication_id, first, key="c1"))
    g.act(KARA, choosing(KARA, p.due, p.publication_id, not first, key="c2"))
    until(g, p.due + timedelta(days=1))
    assert only(g).status is pub.Status.WITHHELD
    assert printed(g) == []


def test_choices_are_sealed_to_the_censor_and_a_publication_to_its_seats(
    tmp_path: Path,
) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    g.act(KARA, choosing(KARA, g.today + timedelta(days=1), only(g).publication_id, False))
    until(g, only(g).due + timedelta(days=1))
    for e in g.store.read(CAMPAIGN):
        if isinstance(e.payload, ev.CensorChoiceCast):
            assert e.scope.known_by == frozenset({seat(KARA)})
        if isinstance(e.payload, ev.PublicationSet):
            assert e.scope.known_by == frozenset({seat(ILSE), seat(KARA)})
    tomas = catchup.seat_events(g.store, CAMPAIGN, seat(TOMAS), 0, 999)
    assert not [e for e in tomas if e.event.kind in ("publication_set", "censor_choice_cast")]


# --- the fold --------------------------------------------------------------------------


def _decided(state: State, status: pub.Status) -> ev.PublicationSet:
    found = next(iter(state.publications.values()))
    return ev.PublicationSet(publication=found.model_copy(update={"status": status}), on=found.due)


def test_a_decided_publication_does_not_move_again(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=REVIEW + 1))
    with pytest.raises(FoldError):
        apply(g.state, _event(g.state, _decided(g.state, pub.Status.RELEASED)))


def test_the_fold_refuses_a_choice_by_one_not_a_censor(tmp_path: Path) -> None:
    g = board(tmp_path)
    on = START + timedelta(days=1)
    g.act(ILSE, putting(ILSE, on))
    until(g, on + timedelta(days=1))
    p = only(g)
    bad = ev.CensorChoiceCast(
        choice=pub.CensorChoice(
            publication_id=p.publication_id, seat=seat(ILSE), person=ILSE, release=True, cast=on
        )
    )
    with pytest.raises(FoldError):
        apply(g.state, _event(g.state, bad))


def _event(state: State, payload: ev.Payload) -> ev.Event:
    return ev.Event(
        event_id=EventId(derived_id(CAMPAIGN, "probe", state.last_seq)),
        campaign_id=CAMPAIGN,
        seq=state.last_seq + 1,
        tick=state.tick,
        scope=PUBLIC,
        payload=payload,
        versions=cmp.versions(),
    )


# --- the world -------------------------------------------------------------------------


def test_a_review_needs_the_rule_and_a_polity(tmp_path: Path) -> None:
    from tests.test_posts import world

    def no_rule(w: World) -> None:
        w["reviews"] = [{"nation": "norra", "review_days": 2, "silent": "lapse"}]

    def no_polity(w: World) -> None:
        publishing()(w)
        w["reviews"] = [{"nation": "ilse", "review_days": 2, "silent": "lapse"}]

    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
    assert refused(world(tmp_path / "a", no_rule)) == (
        "rules: reviews of publications need the publication rule",
    )
    assert any("not a polity" in p for p in refused(world(tmp_path / "b", no_polity)))


def test_a_world_without_publication_stores_none(tmp_path: Path) -> None:
    from tests.test_office_question import BY_PERSON, office_on
    from tests.test_posts import world

    _, state = created(world(tmp_path, office_on(BY_PERSON)))
    dumped = state.model_dump(mode="json")
    for key in ("publications", "censor_choices", "publication_reviews"):
        assert key not in dumped
