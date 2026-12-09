"""Papers published, and withheld by the offices a nation's arrangement lets censor (PWH).

With ``publication`` on, a seat may ``publish`` a paper it holds: a document in its own
scope, arrived by the act's round, by its own person or by someone of its own nation.
What prints is never the paper itself but a derivative: the body lines the seat names
by label and nothing else, under a headline in the seat's own words, signed by the
seat's person, open to all. The original stays as it was, sealed to whoever held it.

Where the nation's arrangement names censor offices with a holder, a publication waits
for them until its due day, told to the publisher's seat and the censors' seats alone.
A holder of a censor office may ``withhold`` it (or ``publish`` it, to let it pass) at a
round on or before that day; the choices are sealed and read only on the due day, so
the order they arrived in never matters. One withholding stops it. Failing any choice,
the nation's declared review (``Review.silent``) decides, the same for a censor who was
away as for one who chose nothing; with no review declared, nothing prints. Where no
censor office has a holder, a publication prints at its round. The same fields go out
whichever way it was decided, so no notice says who chose, or whether anyone did.

A publication is named by its paper and the lines released, so naming the same lines
again prints nothing new. No readership, leak or foreign broadcast is modelled.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from revisionist.core._base import Label, Model
from revisionist.core.ids import DocumentId, EntityId, SeatId, derived_id
from revisionist.core.realism.card import ChannelKind
from revisionist.core.realism.document import (
    BodyField,
    Classification,
    Document,
    DocumentKind,
    DocumentTruth,
    DocumentView,
)
from revisionist.core.visibility import PUBLIC, Scope, Visibility, private_to

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.realism.effect import ActRequest
    from revisionist.core.state import State

REVIEW_DAYS = 1
"""The days a publication waits for its censors where its nation declares no review."""


class Silent(StrEnum):
    """What a publication comes to when no censor chose by its due day."""

    RELEASE = "release"
    LAPSE = "lapse"


class Review(Model):
    """A nation's review of publications: the days its censors have, and what their
    silence comes to. World-authored."""

    nation: EntityId
    review_days: int = Field(ge=1, le=60)
    silent: Silent


class Status(StrEnum):
    PENDING = "pending"
    RELEASED = "released"
    WITHHELD = "withheld"
    LAPSED = "lapsed"


DECIDED = frozenset({Status.RELEASED, Status.WITHHELD, Status.LAPSED})


class Publication(Model):
    """A paper put out by a seat, as it now stands. ``source`` is engine only: no seat is
    told it, and the printed page does not carry it."""

    publication_id: Label
    nation: EntityId
    publisher: SeatId
    source: DocumentId
    page: DocumentView
    """The page as it prints: the released lines only, open to all."""
    censors: frozenset[EntityId]
    """The persons holding a censor office when it was put out: the people told of it
    with the publisher, by whatever seat each has."""
    status: Status
    round: date
    due: date


class CensorChoice(Model):
    """A censor's sealed choice on a waiting publication: ``release`` to let it pass."""

    publication_id: Label
    seat: SeatId
    person: EntityId
    release: bool
    cast: date

    @property
    def slot(self) -> str:
        return choice_slot(self.publication_id, self.seat)


def choice_slot(publication_id: str, seat: SeatId) -> str:
    return f"{publication_id}/{seat}"


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.PUBLICATION in state.rules


def _holder(state: State, seat: SeatId) -> EntityId | None:
    held = state.seats.get(seat)
    return held.embodies if held is not None else None


def censors(state: State, nation: EntityId) -> frozenset[EntityId]:
    """The persons holding a censor office of the nation, as its arrangement stands."""
    from revisionist.core.realism import posts

    a = state.arrangements.get(nation)
    if a is None:
        return frozenset()
    held = (posts.holder(state, office) for office in a.censor)
    return frozenset(p for p in held if p is not None)


def scope(state: State, publication: Publication) -> Scope:
    """A publication is told to its publisher's seat and its censors' seats, played or
    not, and to nobody else."""
    told = {s.seat_id for s in state.seats.values() if s.embodies in publication.censors}
    return Scope(
        visibility=Visibility.RESTRICTED, known_by=frozenset({*told, publication.publisher})
    )


def choice_scope(choice: CensorChoice) -> Scope:
    """A censor's choice is its seat's alone."""
    return private_to(choice.seat)


def readable(doc: Document, seat: SeatId, on_day: date) -> bool:
    """Whether the seat holds the paper on ``on_day``: in its own scope, and arrived."""
    view = doc.view
    return seat in view.scope.known_by and view.arrives <= on_day


def _lines(doc: Document, labels: tuple[Label, ...]) -> tuple[BodyField, ...] | None:
    """The released lines in the paper's own order, or None when a label is not one of
    its lines, is named twice, or none is named."""
    if not labels or len(set(labels)) != len(labels):
        return None
    have = {f.label for f in doc.view.body}
    if not set(labels) <= have:
        return None
    wanted = set(labels)
    return tuple(f for f in doc.view.body if f.label in wanted)


def publication_id(state: State, source: DocumentId, labels: tuple[Label, ...]) -> str:
    return derived_id(state.campaign_id, "publication", source, *sorted(labels))


def _page(
    state: State, pid: str, author: EntityId, title: str, lines: tuple[BodyField, ...], day: date
) -> DocumentView:
    doc_id = DocumentId(derived_id(state.campaign_id, "published", pid))
    return DocumentView(
        doc_id=doc_id,
        kind=DocumentKind.PRESS,
        author=author,
        issued=day,
        arrives=day,
        channel=ChannelKind.PRESS,
        classification=Classification.OPEN,
        title=title.strip()[:60] or "A published paper",
        body=lines,
        scope=PUBLIC,
    )


def _publish(state: State, seat: SeatId, request: ActRequest) -> list[ev.Payload] | None:
    """A seat's paper put out at the act's round: waiting for the nation's censors where
    any office of theirs has a holder, else printed at once."""
    from revisionist.core import events as ev
    from revisionist.core.realism.war import polity_of

    me = _holder(state, seat)
    doc = state.documents.get(DocumentId(request.object_id))
    if me is None or doc is None or not readable(doc, seat, request.round):
        return None
    nation = polity_of(state, me)
    if nation is None or (doc.view.author != me and polity_of(state, doc.view.author) != nation):
        return None
    lines = _lines(doc, request.params.fields)
    if lines is None:
        return None
    pid = publication_id(state, doc.view.doc_id, request.params.fields)
    if pid in state.publications:
        return []
    day = request.round
    page = _page(state, pid, me, request.params.words, lines, day)
    now = censors(state, nation)
    waits = bool(now)
    review = state.publication_reviews.get(nation)
    due = day + timedelta(days=review.review_days if review is not None else REVIEW_DAYS)
    publication = Publication(
        publication_id=pid,
        nation=nation,
        publisher=seat,
        source=doc.view.doc_id,
        page=page,
        censors=now,
        status=Status.PENDING if waits else Status.RELEASED,
        round=day,
        due=due if waits else day,
    )
    out: list[ev.Payload] = [ev.PublicationSet(publication=publication, on=day)]
    if not waits:
        out.append(_printed(page))
    return out


def _printed(page: DocumentView) -> ev.DocumentIssued:
    from revisionist.core import events as ev

    return ev.DocumentIssued(document=page, truth=DocumentTruth(doc_id=page.doc_id))


def _choose(state: State, seat: SeatId, request: ActRequest) -> list[ev.Payload] | None:
    """A censor's sealed choice on a waiting publication of its nation, at a round on or
    before its due day; the choice is read on that day."""
    from revisionist.core import events as ev
    from revisionist.core.realism.effect import ActVerb

    me = _holder(state, seat)
    found = state.publications.get(request.object_id)
    if me is None or found is None or found.status is not Status.PENDING:
        return None
    if request.round > found.due or me not in censors(state, found.nation):
        return None
    choice = CensorChoice(
        publication_id=found.publication_id,
        seat=seat,
        person=me,
        release=request.verb is ActVerb.PUBLISH,
        cast=request.round,
    )
    return [ev.CensorChoiceCast(choice=choice)]


def act(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``publish`` a paper, or ``publish`` or ``withhold`` a waiting publication as its
    censor; None when the seat may not."""
    from revisionist.core.realism.effect import ActVerb

    if not on(state):
        return None
    if request.object_id in state.publications:
        return _choose(state, seat, request)
    if request.verb is ActVerb.PUBLISH:
        return _publish(state, seat, request)
    return None


def _outcome(state: State, found: Publication) -> Status:
    """A waiting publication on its due day: withheld by any current censor's choice,
    printed when one let it pass or none is left, else as its nation's review says."""
    now = censors(state, found.nation)
    chosen = [
        c
        for c in state.censor_choices.values()
        if c.publication_id == found.publication_id and c.person in now
    ]
    publisher = _holder(state, found.publisher)
    source = state.documents.get(found.source)
    if publisher is None or source is None or not readable(source, found.publisher, found.due):
        return Status.LAPSED
    if any(not c.release for c in chosen):
        return Status.WITHHELD
    if chosen or not now:
        return Status.RELEASED
    review = state.publication_reviews.get(found.nation)
    if review is not None and review.silent is Silent.RELEASE:
        return Status.RELEASED
    return Status.LAPSED


def walk(state: State, day: date) -> list[ev.Payload]:
    """Every publication due on or before ``day`` decided, in id order."""
    from revisionist.core import events as ev

    if not on(state):
        return []
    out: list[ev.Payload] = []
    for pid in sorted(state.publications):
        found = state.publications[pid]
        if found.status is not Status.PENDING or found.due > day:
            continue
        status = _outcome(state, found)
        page = found.page
        if status is Status.RELEASED:
            page = page.model_copy(update={"issued": day, "arrives": day})
        out.append(
            ev.PublicationSet(
                publication=found.model_copy(update={"status": status, "page": page}), on=day
            )
        )
        if status is Status.RELEASED:
            out.append(_printed(page))
    return out


__all__ = [
    "DECIDED",
    "CensorChoice",
    "Publication",
    "Review",
    "Silent",
    "Status",
    "act",
    "censors",
    "choice_scope",
    "choice_slot",
    "on",
    "publication_id",
    "readable",
    "scope",
    "walk",
]
