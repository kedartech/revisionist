"""Task-bound cross-service force loans (LON).

With ``force_loans`` on, an office of a nation's budget may ask another office of the same
budget for a force for a task until an end day. The request names the lender's post, the
task and the force class (land, sea or air); the lender picks the piece. The lender keeps
command of it and the duty of carrying the task out: a loan never moves a piece between
cards and never lets the borrower order it. It is an obligation the borrower can watch.

The course of a loan, every step a political act (``order`` on the lender's post) filed
sealed for its round and resolved there in ``political_action.order_key`` order:

- asked: the lender lends a piece of the class or refuses, by the due day; silence takes
  the world's lender default (lend the first piece of the class he commands, by id, else
  refuse).
- refused: the borrower may appeal once, by the due day, to the actual common superior of
  the two posts in the budget's chain (member office, then its service's office, then the
  splitting office); the appeal charges the world's standing cost once per loan, as the
  superior's regard of the borrower. With no common superior there is no appeal and the
  refusal closes the request.
- appealed: the superior orders the loan or refuses it by the due day; silence takes the
  world's superior default.
- ordered: the lender picks the piece by the due day; silence lends the first piece of the
  class, else the request closes.
- lent: until the end day, when it expires; the borrower may end it as done, the lender
  may take it back.

A refusal reads the same whatever its reason (no piece of the class, a piece not his, a
lender's no): the loan's status ``refused`` or ``closed``, and nothing of the lender's
pieces. One request is open per borrower and lender post. At filing an act is refused only
on the seat's own holder, grant and round, with ``political_action.REFUSAL``.

Worked example (``tests/test_fourth_loans.py``): Kara, the army's chief, asks the
admiralty on 12 May for a sea force to screen the river mouth until 30 May. Olav, the
admiral, lends the cruiser on 14 May: the loan is lent and runs to 30 May, the cruiser is
still Olav's to command, and Kara is told the cruiser, its kind and where it is. On
30 May the loan expires.
"""

from __future__ import annotations

from datetime import date, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import Field

from revisionist.core._base import Label, Model
from revisionist.core.ids import AssetId, EntityId, FeatureId, SeatId, derived_id
from revisionist.core.realism.kinds import FIGHTS, Domain

if TYPE_CHECKING:
    from revisionist.core import events as ev
    from revisionist.core.realism.effect import ActRequest
    from revisionist.core.realism.service_budget import Budget
    from revisionist.core.state import State
    from revisionist.core.visibility import Scope


class LenderDefault(StrEnum):
    """What a silent lender's request comes to on its due day."""

    LEND = "lend"
    REFUSE = "refuse"


class SuperiorDefault(StrEnum):
    """What a silent superior's appeal comes to on its due day."""

    ORDER = "order"
    REFUSE = "refuse"


class Terms(Model):
    """A nation's loan terms: the days each answer waits, the longest loan, the standing
    an appeal costs the borrower with the superior, and what silence comes to.
    World-authored; the values are [proposed] until Josh sets them."""

    nation: EntityId
    reply_days: int = Field(ge=1, le=60)
    longest_days: int = Field(ge=1, le=365)
    """No loan runs past this many days from its round: no indefinite loans."""
    standing_cost: int = Field(ge=1, le=5)
    lender_default: LenderDefault
    superior_default: SuperiorDefault


class Status(StrEnum):
    ASKED = "asked"
    """Waiting for the lender until ``due``."""
    REFUSED = "refused"
    """Refused, for whatever reason; open to one appeal until ``due``."""
    APPEALED = "appealed"
    """Waiting for the common superior until ``due``."""
    ORDERED = "ordered"
    """The superior ordered it; waiting for the lender's piece until ``due``."""
    LENT = "lent"
    """The piece is on the task until ``ends``; still the lender's to command."""
    DONE = "done"
    """Ended by the borrower: the task is done."""
    REVOKED = "revoked"
    """Taken back by the lender."""
    EXPIRED = "expired"
    """Its end day came."""
    CLOSED = "closed"
    """Refused with no appeal left."""


OPEN = frozenset({Status.ASKED, Status.REFUSED, Status.APPEALED, Status.ORDERED, Status.LENT})
"""A loan still binding or still to be answered: one per borrower and lender post."""


class Loan(Model):
    """One loan as it stands. ``piece`` is set when the lender picks it; ``superior`` is
    the post an appeal went to; ``charged`` says the appeal's standing cost was paid."""

    loan_id: Label
    nation: EntityId
    borrower: SeatId
    """The seat that asked; told every step."""
    borrower_post: AssetId
    lender_post: AssetId
    task: Label
    force: Domain
    ends: date
    status: Status
    filed: date
    due: date
    """The day the step waiting now takes its default; ``ends`` while lent."""
    piece_id: FeatureId | None = None
    superior: AssetId | None = None
    charged: bool = False


class Progress(Model):
    """What the borrower is shown of a lent piece: which, what kind, where, until when.
    Nothing else of the lender's."""

    loan_id: Label
    status: Status
    piece_id: FeatureId | None = None
    kind: Label | None = None
    at: EntityId | None = None
    ends: date


def on(state: State) -> bool:
    from revisionist.core.state import Rule

    return Rule.FORCE_LOANS in state.rules


def loan_id(state: State, seat: SeatId, key: str) -> str:
    return derived_id(state.campaign_id, "force_loan", seat, key)


def _post(state: State, seat: SeatId) -> AssetId | None:
    held = state.seats.get(seat)
    card = state.cards.get(held.embodies) if held is not None else None
    return card.post if card is not None else None


def _budget(state: State, post: AssetId) -> Budget | None:
    """The budget whose chain ``post`` is in."""
    for b in state.economy.budgets.values():
        if post == b.splitter or any(post == s.office or post in s.members for s in b.services):
            return b
    return None


def above(b: Budget, post: AssetId) -> tuple[AssetId, ...]:
    """The posts over ``post`` in ``b``'s chain, nearest first: a member's service office,
    then the splitting office."""
    if post == b.splitter:
        return ()
    for s in b.services:
        if post == s.office:
            return (b.splitter,)
    for s in b.services:
        if post in s.members:
            return (s.office, b.splitter)
    return ()


def superior(b: Budget, borrower: AssetId, lender: AssetId) -> AssetId | None:
    """The nearest post over both, or None: then there is no appeal."""
    over = set(above(b, lender))
    return next((p for p in above(b, borrower) if p in over), None)


def _seats_of(state: State, post: AssetId | None) -> set[SeatId]:
    from revisionist.core.realism import posts

    if post is None:
        return set()
    who = posts.holder(state, post)
    return {x.seat_id for x in state.seats.values() if who is not None and x.embodies == who}


def _commands(state: State, post: AssetId) -> frozenset[FeatureId]:
    """The pieces the holder of ``post`` commands today."""
    from revisionist.core.realism import posts

    who = posts.holder(state, post)
    card = state.cards.get(who) if who is not None else None
    if card is None:
        return frozenset()
    return frozenset(f for dm in card.authority for f in dm.forces)


def eligible(state: State, loan: Loan) -> list[FeatureId]:
    """The pieces of the loan's class its lender commands today, by id."""
    from revisionist.core.realism import kinds

    out: list[FeatureId] = []
    for fid in sorted(_commands(state, loan.lender_post)):
        f = state.features.get(fid)
        if f is not None and kinds.domain(state, f) is loan.force:
            out.append(fid)
    return out


def _set(loan: Loan, day: date, **update: object) -> ev.LoanSet:
    from revisionist.core import events as ev

    return ev.LoanSet(loan=loan.model_copy(update=update), on=day)


def _refused(state: State, loan: Loan, day: date) -> ev.LoanSet:
    """Refused, whatever the reason: open to one appeal when there is a superior to hear
    it and none was made, else closed."""
    terms = state.loan_terms.get(loan.nation)
    b = state.economy.budgets.get(loan.nation)
    over = superior(b, loan.borrower_post, loan.lender_post) if b is not None else None
    if terms is None or over is None or loan.superior is not None:
        return _set(loan, day, status=Status.CLOSED, due=day)
    return _set(loan, day, status=Status.REFUSED, due=day + timedelta(days=terms.reply_days))


def _lend(state: State, loan: Loan, piece: FeatureId | None, day: date) -> ev.LoanSet:
    """The piece on the task until its end day, or, with no piece of the class to lend,
    the same refusal as a lender's no."""
    if piece is None or piece not in eligible(state, loan):
        return _refused(state, loan, day)
    if loan.ends <= day:
        return _set(loan, day, status=Status.EXPIRED, piece_id=piece, due=day)
    return _set(loan, day, status=Status.LENT, piece_id=piece, due=loan.ends)


def _first(state: State, loan: Loan) -> FeatureId | None:
    found = eligible(state, loan)
    return found[0] if found else None


def _new(
    state: State, seat: SeatId, post: AssetId, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """A request to the lender's post: of an office of the same budget, for a task and a
    class of force, until an end day within the nation's longest loan."""
    from revisionist.core import events as ev

    p = request.params
    lender = AssetId(request.object_id)
    b = _budget(state, post)
    terms = state.loan_terms.get(b.nation) if b is not None else None
    if b is None or terms is None or lender == post or _budget(state, lender) is not b:
        return None
    if p.task is None or p.force is None or p.day is None or p.piece_id is not None:
        return None
    if p.choice is not None or p.force not in {d.value for d in FIGHTS}:
        return None
    if not request.round < p.day <= request.round + timedelta(days=terms.longest_days):
        return None
    if _seats_of(state, lender) & {seat}:
        return None
    if any(
        x.borrower_post == post and x.lender_post == lender and x.status in OPEN
        for x in state.force_loans.values()
    ):
        return None
    lid = loan_id(state, seat, request.key)
    if lid in state.force_loans:
        return None
    loan = Loan(
        loan_id=lid,
        nation=b.nation,
        borrower=seat,
        borrower_post=post,
        lender_post=lender,
        task=p.task,
        force=Domain(p.force),
        ends=p.day,
        status=Status.ASKED,
        filed=request.round,
        due=request.round + timedelta(days=terms.reply_days),
    )
    return [ev.LoanSet(loan=loan, on=day)]


def _appeal(state: State, loan: Loan, day: date) -> list[ev.Payload]:
    """The borrower's one appeal to the common superior: the standing cost charged once,
    as the superior's regard of the borrower, told to the two of them alone."""
    from revisionist.core.realism import ladder, posts

    terms = state.loan_terms[loan.nation]
    b = state.economy.budgets[loan.nation]
    over = superior(b, loan.borrower_post, loan.lender_post)
    assert over is not None
    out: list[ev.Payload] = []
    if not loan.charged:
        judge = posts.holder(state, over)
        asker = posts.holder(state, loan.borrower_post)
        if judge is not None and asker is not None and judge != asker:
            seats = frozenset({loan.borrower, *_seats_of(state, over)})
            out.extend(ladder.regard(state, judge, asker, terms.standing_cost, seats=seats))
    due = day + timedelta(days=terms.reply_days)
    out.append(_set(loan, day, status=Status.APPEALED, superior=over, charged=True, due=due))
    return out


def _answer(
    state: State, seat: SeatId, post: AssetId, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """A step on a loan by one of its offices: the lender's piece or no, the borrower's
    appeal or its end as done, the superior's order or no, the lender taking it back."""
    p = request.params
    loan = state.force_loans.get(p.loan or "")
    if loan is None or loan.lender_post != AssetId(request.object_id):
        return None
    if p.task is not None or p.force is not None or p.day is not None:
        return None
    late = request.round > loan.due
    if post == loan.lender_post and loan.status in (Status.ASKED, Status.ORDERED) and not late:
        if p.piece_id is not None and p.choice is None:
            if p.piece_id not in eligible(state, loan):
                return None
            return [_lend(state, loan, p.piece_id, day)]
        if p.choice is False and p.piece_id is None and loan.status is Status.ASKED:
            return [_refused(state, loan, day)]
        return None
    if post == loan.lender_post and loan.status is Status.LENT and p.choice is False:
        return [_set(loan, day, status=Status.REVOKED, due=day)] if p.piece_id is None else None
    if p.piece_id is not None or p.choice is None:
        return None
    if seat == loan.borrower and loan.status is Status.LENT and p.choice is False:
        return [_set(loan, day, status=Status.DONE, due=day)]
    if seat == loan.borrower and loan.status is Status.REFUSED and p.choice and not late:
        if loan.superior is not None:
            return None
        return _appeal(state, loan, day)
    if loan.status is Status.APPEALED and post == loan.superior and not late:
        terms = state.loan_terms[loan.nation]
        if not p.choice:
            return [_set(loan, day, status=Status.CLOSED, due=day)]
        due = day + timedelta(days=terms.reply_days)
        return [_set(loan, day, status=Status.ORDERED, due=due)]
    return None


def act(state: State, seat: SeatId, request: ActRequest, day: date) -> list[ev.Payload] | None:
    """``order`` on a post with ``force_loans`` on: a new request for a loan, or a step on
    one; None when the seat may not."""
    post = _post(state, seat)
    if not on(state) or post is None or request.params.effect is not None:
        return None
    if request.params.loan is None:
        return _new(state, seat, post, request, day)
    return _answer(state, seat, post, request, day)


def handles(state: State, request: ActRequest) -> bool:
    """Whether an ``order`` on a holding is a loan's: ``force_loans`` on, a post of a
    budget's chain as the object, and no typed order."""
    return (
        on(state)
        and request.params.effect is None
        and _budget(state, AssetId(request.object_id)) is not None
    )


def walk(state: State, day: date) -> list[ev.Payload]:
    """With ``force_loans`` on, after the round's acts, in loan id order: each step whose
    answer fell due today and was not given takes its default, and each loan whose end
    day came expires. Nothing twice: a loan leaves the step as it moves."""
    if not on(state):
        return []
    out: list[ev.Payload] = []
    for lid in sorted(state.force_loans):
        loan = state.force_loans[lid]
        if loan.status not in OPEN or loan.due > day:
            continue
        out.extend(_default(state, loan, day))
    return out


def _default(state: State, loan: Loan, day: date) -> list[ev.Payload]:
    terms = state.loan_terms.get(loan.nation)
    if loan.status is Status.LENT:
        return [_set(loan, day, status=Status.EXPIRED, due=day)]
    if terms is None or loan.status is Status.REFUSED:
        return [_set(loan, day, status=Status.CLOSED, due=day)]
    if loan.status is Status.ASKED:
        if terms.lender_default is LenderDefault.REFUSE:
            return [_refused(state, loan, day)]
        return [_lend(state, loan, _first(state, loan), day)]
    if loan.status is Status.APPEALED:
        if terms.superior_default is SuperiorDefault.REFUSE:
            return [_set(loan, day, status=Status.CLOSED, due=day)]
        due = day + timedelta(days=terms.reply_days)
        return [_set(loan, day, status=Status.ORDERED, due=due)]
    return [_lend(state, loan, _first(state, loan), day)]


def scope(state: State, loan: Loan) -> Scope:
    """A loan is told to its offices: the seat that asked, the seats holding the lender's
    post today, and once appealed the seats holding the superior's. Never the nation's."""
    from revisionist.core.visibility import Scope, Visibility

    seats = {loan.borrower, *_seats_of(state, loan.lender_post), *_seats_of(state, loan.superior)}
    return Scope(visibility=Visibility.RESTRICTED, known_by=frozenset(seats))


def seen_by(state: State, seat: SeatId) -> dict[str, Loan]:
    """The loans ``seat`` is told of, as their offices are held today."""
    return {lid: x for lid, x in state.force_loans.items() if seat in scope(state, x).known_by}


def progress(state: State, seat: SeatId) -> list[Progress]:
    """What the borrowing seat is shown of its loans: each loan's status and, once a piece
    is picked, that piece's kind and place. Nothing of the lender's other pieces."""
    from revisionist.core.realism import kinds

    out: list[Progress] = []
    for lid in sorted(state.force_loans):
        loan = state.force_loans[lid]
        if loan.borrower != seat:
            continue
        f = state.features.get(loan.piece_id) if loan.piece_id is not None else None
        k = kinds.of(state, f) if f is not None else None
        out.append(
            Progress(
                loan_id=lid,
                status=loan.status,
                piece_id=loan.piece_id,
                kind=k.key if k is not None else (f.kind.value if f is not None else None),
                at=f.places[0] if f is not None else None,
                ends=loan.ends,
            )
        )
    return out


__all__ = [
    "OPEN",
    "LenderDefault",
    "Loan",
    "Progress",
    "Status",
    "SuperiorDefault",
    "Terms",
    "above",
    "act",
    "eligible",
    "handles",
    "loan_id",
    "on",
    "progress",
    "scope",
    "seen_by",
    "superior",
    "walk",
]
