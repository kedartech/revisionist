"""The effect vocabulary, routes and fidelity (engine v2; spec §8.2-8.3).

One closed set of typed effects works on any object in the world. A seat's
order is read into parts, each one effect, and each part is routed:

- ``command``: inside the seat's authority; an executor carries it out with a
  fidelity, and no one approves it;
- ``process``: it needs an institution, so it runs a pipeline;
- ``influence``: it is aimed at the person who holds the power.

Where no code rule covers a part, the estimator returns effects from this same
vocabulary, inside the bounds the types set here (a disposition moves at most
``DISPOSITION_CAP`` per order, a figure by at most ``FIGURE_CAP`` percent, a group at
home by at most ``GROUP_DAY_CAP`` points). Pure data:
routing and resolving are the engine's.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from revisionist.core._base import Label, Model
from revisionist.core.ids import (
    EntityId,
    FactId,
    FeatureId,
    OrderId,
    PipelineId,
    QuantityId,
    SeatId,
)
from revisionist.core.realism.service_budget import Purse, Share

DISPOSITION_CAP = 2
"""The most one order may move a disposition, either way (spec §8.3)."""

FIGURE_CAP = 10
"""Percent a figure may move per order, either way."""

GROUP_DAY_CAP = 3  # [proposed] plan, GRP Defaults
"""The most one seat's writing moves a group in one world day, either way; and the most
one group nudge may propose."""


class Route(StrEnum):
    COMMAND = "command"
    PROCESS = "process"
    INFLUENCE = "influence"


class Fidelity(StrEnum):
    """How an executor carried out a command (spec §8.2)."""

    FULL = "full"
    LOOSE = "loose"
    SLOW = "slow"
    PARTIAL = "partial"


class EffectKind(StrEnum):
    MOVE_FORCE = "move_force"
    ENGAGEMENT = "engagement"
    ALLOCATE = "allocate"
    APPOINTMENT = "appointment"
    MEASURE = "measure"
    STATEMENT = "statement"
    INVESTIGATE = "investigate"
    DEAL = "deal"
    DISPOSITION = "disposition"
    DISCLOSURE = "disclosure"
    FIGURE = "figure"
    GROUP = "group"


class Posture(StrEnum):
    PATROL = "patrol"
    ESCORT = "escort"
    HOLD = "hold"
    ATTACK = "attack"
    WITHDRAW = "withdraw"


class Engagement(StrEnum):
    HOLD_FIRE = "hold_fire"
    DEFEND = "defend"
    ESCORT = "escort"
    SHOOT_ON_SIGHT = "shoot_on_sight"


class MoveForce(Model):
    """Move a force, posture it, or both."""

    kind: Literal["move_force"] = "move_force"
    force: FeatureId
    to: EntityId | None = None
    """A place. None: it stays where it is."""
    posture: Posture | None = None

    @model_validator(mode="after")
    def _does_something(self) -> "MoveForce":
        if self.to is None and self.posture is None:
            raise ValueError("a force order moves the force or postures it")
        return self


class ContingencyKind(StrEnum):
    """What a force does in a battle with no decision from its seat (BDC)."""

    HOLD = "hold"
    """Hold, and go back only when its side breaks (the default)."""
    HOLD_FAST = "hold_fast"
    """Hold at all costs: never forced back."""
    FALL_BACK = "fall_back"
    """Fall back to ``to`` when the enemy in contact is ``OUTNUMBERED`` times its side."""
    WITHDRAW_BELOW = "withdraw_below"
    """Withdraw when its strength falls below ``below``: to ``to``, else as a broken side."""


class Contingency(Model):
    """A force's standing order for a battle, set through the engagement effect (BDC)."""

    kind: ContingencyKind
    to: EntityId | None = None
    """The adjacent area it goes to: required to fall back, optional to withdraw."""
    below: int | None = Field(default=None, ge=1, le=5)
    """Withdraw below: the strength under which it leaves."""

    @model_validator(mode="after")
    def _shape(self) -> "Contingency":
        named = {
            ContingencyKind.HOLD: (False, False),
            ContingencyKind.HOLD_FAST: (False, False),
            ContingencyKind.FALL_BACK: (True, False),
            ContingencyKind.WITHDRAW_BELOW: (None, True),
        }[self.kind]
        to, below = named
        if to is not None and (self.to is not None) != to:
            raise ValueError(f"a {self.kind.value} contingency {'names' if to else 'has no'} area")
        if (self.below is not None) != below:
            raise ValueError(
                f"a {self.kind.value} contingency {'names' if below else 'has no'} figure"
            )
        return self


class SetEngagement(Model):
    kind: Literal["engagement"] = "engagement"
    force: FeatureId | None = None
    """None: every force under the seat's command in the zone."""
    zone: Label
    rule: Engagement
    contingency: Contingency | None = None
    """With ``battles`` on: the force's contingency for a battle (BDC). None leaves it as
    it was; an order that only sets a contingency passes the force's current rule."""
    concealed: bool | None = None
    """With ``reports`` on: True conceals the force, False lifts it (IOR). None leaves it
    as it was."""

    late_fields: ClassVar[frozenset[str]] = frozenset({"contingency", "concealed"})


class IntelOrder(StrEnum):
    """The intelligence orders an existing effect kind carries (IOR). A patrol is the
    patrol posture and a concealment the engagement's ``concealed``; neither is here."""

    RECON = "recon"
    """An investigate: a reconnaissance flight by ``piece`` over ``target``, an area."""
    AGENT = "agent"
    """An investigate: an agent placed in ``target``, an area."""
    CODEBREAKING = "codebreaking"
    """An allocate: codebreaking funded from the issuer's output pool."""


class Allocate(Model):
    """Money or materiel to a recipient."""

    kind: Literal["allocate"] = "allocate"
    recipient: EntityId
    what: Label
    amount: int = Field(ge=0)
    unit: Label
    intel: IntelOrder | None = None
    """With ``reports`` on: ``codebreaking`` funds the issuer's codebreaking (IOR)."""

    late_fields: ClassVar[frozenset[str]] = frozenset({"intel"})

    @model_validator(mode="after")
    def _intel(self) -> "Allocate":
        if self.intel not in (None, IntelOrder.CODEBREAKING):
            raise ValueError(f"an allocate funds codebreaking, not {self.intel}")
        return self


class Appointment(Model):
    kind: Literal["appointment"] = "appointment"
    person: EntityId
    office: Label
    appoint: bool = True
    """False: a dismissal."""


class ClauseKind(StrEnum):
    MONEY = "money"
    POWER = "power"
    LIMIT = "limit"


class Clause(Model):
    """One clause of a measure. The votes resolver scores each bloc against each."""

    kind: ClauseKind
    subject: Label
    amount: int | None = Field(default=None, ge=0)
    """Money clauses only: the sum, in the measure's unit."""

    @model_validator(mode="after")
    def _money_has_amount(self) -> "Clause":
        if (self.kind is ClauseKind.MONEY) != (self.amount is not None):
            raise ValueError("a money clause, and only a money clause, names an amount")
        return self


class ProposeMeasure(Model):
    """A bill, treaty or declaration, as a set of clauses."""

    kind: Literal["measure"] = "measure"
    title: Label
    clauses: tuple[Clause, ...] = Field(min_length=1, max_length=12)


class MakeStatement(Model):
    kind: Literal["statement"] = "statement"
    theme: Label
    audience: EntityId | None = None
    """None: the public."""


class Investigate(Model):
    kind: Literal["investigate"] = "investigate"
    target: EntityId
    question: Label
    intel: IntelOrder | None = None
    """With ``reports`` on: ``recon`` flies ``flier`` over the area ``target``; ``agent``
    places an agent there (IOR). None: an inquiry, as before."""
    flier: FeatureId | None = None
    """A reconnaissance flight's own air piece. None for every other investigate."""

    late_fields: ClassVar[frozenset[str]] = frozenset({"intel", "flier"})

    @model_validator(mode="after")
    def _intel(self) -> "Investigate":
        if self.intel is IntelOrder.CODEBREAKING:
            raise ValueError("codebreaking is funded by an allocate, not an investigate")
        if (self.intel is IntelOrder.RECON) != (self.flier is not None):
            raise ValueError("a recon flight, and only a recon flight, names its flier")
        return self


MAX_PARTIES = 8  # [proposed] AGR audit: an order holds at most 8 parts
"""The most nations one agreement names, the offering nation's own included."""


class ClauseType(StrEnum):
    """The clauses the rules can check (AGR rule 2), and the one they cannot."""

    PLACE = "place"
    """A named piece is (``present``), or is not, in a named area or region by a date."""
    KEEP_OUT = "keep_out"
    """No piece of the bound party enters a named area."""
    NO_WAR = "no_war"
    """No war declared on a named nation."""
    NO_ATTACK = "no_attack"
    """No attack on a named nation."""
    DEFEND = "defend"
    """War declared, within ``days``, on whoever newly attacks a named nation."""
    FORM = "form"
    """A named form enacted by a date."""
    AID = "aid"
    """An aid share of at least ``share`` per cent to a named nation."""
    VOTE = "vote"
    """A vote for (``present``) or against a named conference text: judged by the
    conference item, never here."""
    UNCHECKED = "unchecked"
    """Wording that fits no type: kept, and never judged."""
    ARMISTICE = "armistice"
    """No battle between the bound party and a named nation for ``days`` (PEA)."""
    END_WAR = "end_war"
    """The war between the bound party and a named nation ends; the bound party's pieces
    leave that nation's ground (PEA)."""
    NO_SEPARATE_PEACE = "no_separate_peace"
    """For a pact: no peace with a named enemy while another party's war with it goes on
    (PEA)."""


PEACE_CLAUSES = frozenset({ClauseType.ARMISTICE, ClauseType.END_WAR})
"""The clauses whose acceptance is a question of peace (PEA)."""

_CLAUSE_NEEDS: dict[ClauseType, tuple[str, ...]] = {
    ClauseType.PLACE: ("force", "on"),
    ClauseType.KEEP_OUT: ("area",),
    ClauseType.NO_WAR: ("nation",),
    ClauseType.NO_ATTACK: ("nation",),
    ClauseType.DEFEND: ("nation", "days"),
    ClauseType.FORM: ("form", "on"),
    ClauseType.AID: ("nation", "share"),
    ClauseType.VOTE: ("text",),
    ClauseType.UNCHECKED: ("text",),
    ClauseType.ARMISTICE: ("nation", "days"),
    ClauseType.END_WAR: ("nation",),
    ClauseType.NO_SEPARATE_PEACE: ("nation",),
}


class AgreementClause(Model):
    """One clause of an agreement (AGR rule 1): the party it binds, what it binds them to,
    and its date, or None for a standing clause."""

    type: ClauseType
    binds: EntityId
    on: date | None = None
    """The day it is judged; None: standing, judged each day."""
    force: FeatureId | None = None
    area: EntityId | None = None
    region: Label | None = None
    present: bool = True
    nation: EntityId | None = None
    days: int | None = Field(default=None, ge=0, le=60)
    form: Label | None = None
    share: int | None = Field(default=None, ge=1, le=100)
    text: str = Field(default="", max_length=300)
    """The wording of an unchecked clause; the text's key for a vote clause."""

    @model_validator(mode="after")
    def _fields(self) -> "AgreementClause":
        missing = [f for f in _CLAUSE_NEEDS[self.type] if getattr(self, f) in (None, "")]
        if missing:
            raise ValueError(f"a {self.type.value} clause names its {', '.join(missing)}")
        if self.type is ClauseType.PLACE and (self.area is None) == (self.region is None):
            raise ValueError("a place clause names an area or a region")
        peace = (*PEACE_CLAUSES, ClauseType.NO_SEPARATE_PEACE)
        if self.type in peace and self.nation == self.binds:
            raise ValueError("a peace clause names another nation than the one it binds")
        if self.type is ClauseType.ARMISTICE and not self.days:
            raise ValueError("an armistice names its days")
        return self


class Deal(Model):
    """Offer a deal, or accept one."""

    # With ``parties``, an offer of an agreement (AGR): one part per other named nation,
    # each aimed at the person who answers for it. Its fields are hidden from every model's
    # schema, so a recorded call keeps its key.

    kind: Literal["deal"] = "deal"
    counterparty: EntityId
    offer: tuple[Label, ...] = Field(default=(), max_length=4)
    ask: tuple[Label, ...] = Field(default=(), max_length=4)
    accept: bool = False
    parties: SkipJsonSchema[tuple[EntityId, ...]] = Field(default=(), max_length=MAX_PARTIES)
    """The nations an agreement would bind, the offering nation's own included. Empty for
    a deal of the old kind."""
    wording: SkipJsonSchema[str] = Field(default="", max_length=600)
    clauses: SkipJsonSchema[tuple[AgreementClause, ...]] = Field(default=(), max_length=8)
    envoy: SkipJsonSchema[FeatureId | None] = None
    """The envoy piece that carries the offer, where one does (ENV)."""
    publish: SkipJsonSchema[Label | None] = None
    """An order to publish the agreement with this id: nothing else is asked."""

    late_fields: ClassVar[frozenset[str]] = frozenset(
        {"parties", "wording", "clauses", "envoy", "publish"}
    )

    @model_validator(mode="after")
    def _has_terms(self) -> "Deal":
        if self.publish is not None:
            if self.parties or self.clauses or self.offer or self.ask or self.accept:
                raise ValueError("an order to publish an agreement asks nothing else")
            return self
        if self.parties:
            if len(set(self.parties)) != len(self.parties) or len(self.parties) < 2:
                raise ValueError("an agreement names two or more nations, each once")
            if self.counterparty not in self.parties:
                raise ValueError("an offer's counterparty is one of its parties")
            if not (self.clauses or self.wording.strip()):
                raise ValueError("an agreement has wording or clauses")
            if any(c.binds not in self.parties for c in self.clauses):
                raise ValueError("a clause binds one of the parties")
            if any(c.type in PEACE_CLAUSES and c.nation not in self.parties for c in self.clauses):
                raise ValueError("an armistice or an end to a war is between parties")
            if self.offer or self.ask or self.accept:
                raise ValueError("an agreement is offered by its clauses alone")
            return self
        if self.clauses or self.wording:
            raise ValueError("an agreement names its parties")
        if not self.accept and not (self.offer or self.ask):
            raise ValueError("an offer names what is offered or asked")
        return self


class ShiftDisposition(Model):
    """How ``of`` regards ``toward``. Feeds resolvers; never sets a quantity."""

    kind: Literal["disposition"] = "disposition"
    of: EntityId
    toward: EntityId
    change: int = Field(ge=-DISPOSITION_CAP, le=DISPOSITION_CAP)

    @model_validator(mode="after")
    def _moves(self) -> "ShiftDisposition":
        if self.change == 0 or self.of == self.toward:
            raise ValueError("a disposition change moves one party toward another")
        return self


class Disclosure(Model):
    """Reveal a fact to the public, or conceal it."""

    kind: Literal["disclosure"] = "disclosure"
    fact: FactId
    reveal: bool = True


class MoveFigure(Model):
    """A figure no resolver computes, moved by a percent of its value. Only the
    estimator returns it: a seat never orders one."""

    kind: Literal["figure"] = "figure"
    quantity: QuantityId
    percent: int = Field(ge=-100, le=100)

    @model_validator(mode="after")
    def _moves(self) -> "MoveFigure":
        if self.percent == 0:
            raise ValueError("a figure change moves the figure")
        return self


class GroupNudge(Model):
    """Writing that moves a nation's group at home by ``change`` points (FWG). Only the
    estimator returns it, or a theme the world lists: a seat never orders one. The issuer's
    own nation's group, or another nation's that the world marks as hearing abroad."""

    kind: Literal["group"] = "group"
    nation: EntityId
    group: Label
    change: int = Field(ge=-GROUP_DAY_CAP, le=GROUP_DAY_CAP)

    @model_validator(mode="after")
    def _moves(self) -> "GroupNudge":
        if self.change == 0:
            raise ValueError("a group nudge moves the group")
        return self


Effect = Annotated[
    MoveForce
    | SetEngagement
    | Allocate
    | Appointment
    | ProposeMeasure
    | MakeStatement
    | Investigate
    | Deal
    | ShiftDisposition
    | Disclosure,
    Field(discriminator="kind"),
]

RulingEffect = Annotated[
    MoveForce
    | SetEngagement
    | Allocate
    | Appointment
    | ProposeMeasure
    | MakeStatement
    | Investigate
    | Deal
    | ShiftDisposition
    | Disclosure
    | MoveFigure,
    Field(discriminator="kind"),
]
"""What the referee's ruling from the truth may return: every effect a seat can order,
and a figure's move. Never a group nudge: that comes from the issuer's view alone."""

EstimatedEffect = Annotated[
    MoveForce
    | SetEngagement
    | Allocate
    | Appointment
    | ProposeMeasure
    | MakeStatement
    | Investigate
    | Deal
    | ShiftDisposition
    | Disclosure
    | MoveFigure
    | GroupNudge,
    Field(discriminator="kind"),
]
"""What a part's ruling holds: the referee's effects and the group nudges."""

ESTIMATED_ONLY: frozenset[EffectKind] = frozenset({EffectKind.FIGURE, EffectKind.GROUP})
"""Kinds only the estimator returns; no office is given them."""

IRREVERSIBLE: frozenset[EffectKind] = frozenset({EffectKind.APPOINTMENT, EffectKind.ALLOCATE})
"""Kinds an aide never orders for an absent seat without a standing order naming
them (spec §4): a dismissal and a transfer. Declarations are measures, checked by title."""


REFUSAL_LOYALTY = -4
"""At or below this loyalty an executor may refuse a lawful command (spec §8.2)."""


class PartRef(Model):
    """One part of one routed order: what a pipeline order carries (wave B)."""

    order_id: OrderId
    part: int = Field(ge=0, le=7)


class PartView(Model):
    """One part of a routed order, as its issuer knows it."""

    route: Route
    effect: Effect | None = None
    """What the seat asked for. None: no code rule covers it; the estimator reads it."""
    domain: Label | None = None
    """Command: the authority it falls under."""
    executor: EntityId | None = None
    """Command: who carries it out. None: the seat acts itself."""
    pipeline: PipelineId | None = None
    """Process: the pipeline it runs."""
    target: EntityId | None = None
    """Influence: the person who decides."""
    reason: str = Field(default="", max_length=600)
    """The estimator's reason, written from the issuer's view. Leak-scanned."""
    fidelity: Fidelity | None = None
    refusal: Label = ""
    """The stated rule an executor refused under. Empty unless refused."""
    executed: date | None = None
    """The day the executor carried it out or refused it."""
    decided: date | None = None
    """Influence: the day the target decided (``influence_decided``)."""
    accepted: bool | None = None
    """Influence: whether the target went along. Set with ``decided``."""
    applied: date | None = None
    """The day the part's effects landed in the world (``effects_applied``)."""

    late_fields: ClassVar[frozenset[str]] = frozenset({"decided", "accepted", "applied"})

    @model_validator(mode="after")
    def _route_fields(self) -> "PartView":
        allowed = {
            Route.COMMAND: {"domain", "executor"},
            Route.PROCESS: {"pipeline"},
            Route.INFLUENCE: {"target"},
        }[self.route]
        required = {Route.COMMAND: "domain", Route.PROCESS: "pipeline", Route.INFLUENCE: "target"}
        if getattr(self, required[self.route]) is None:
            raise ValueError(f"a {self.route.value} part names its {required[self.route]}")
        stray = [f for f in ("domain", "executor", "pipeline", "target") if f not in allowed]
        if any(getattr(self, f) is not None for f in stray):
            raise ValueError(f"a {self.route.value} part names only {', '.join(sorted(allowed))}")
        done = self.fidelity is not None or bool(self.refusal)
        if done and self.route is not Route.COMMAND:
            raise ValueError("only a command is executed")
        if self.fidelity is not None and self.refusal:
            raise ValueError("a part is carried out or refused, not both")
        if done != (self.executed is not None):
            raise ValueError("an executed part, and only one, has its date")
        if (self.decided is None) != (self.accepted is None):
            raise ValueError("an influence part is decided and accepted together")
        if self.decided is not None and self.route is not Route.INFLUENCE:
            raise ValueError("only an influence part is decided")
        return self


class RoutedPart(PartView):
    """The whole part. ``estimated`` never leaves the engine."""

    estimated: tuple[EstimatedEffect, ...] = Field(default=(), max_length=8)
    was_estimated: bool = False
    """The estimator has ruled on this part; it rules once. Its effects may be none."""
    ask: str = Field(default="", max_length=300)
    """The seat's own words for this part, for the estimator to read. Engine-side only."""
    held_answer: bool | None = None
    """Influence: the answer the human holder of the target gave (``request_answered``),
    kept here until the due day, when it decides the part in the card's place. Engine
    side only: the issuer's view never carries it."""

    late_fields: ClassVar[frozenset[str]] = PartView.late_fields | {"ask", "held_answer"}

    def view(self) -> PartView:
        return PartView.model_validate(self.model_dump(include=set(PartView.model_fields)))


class FidelityInputs(Model):
    """What sets an executor's fidelity, read from state when a command is carried
    out (spec §8.2). The router (wave A1) fills it; the seeded roll lives there too."""

    loyalty: int = Field(ge=-5, le=5)
    competence: int = Field(ge=0, le=5)
    workload: int = Field(ge=0)
    """Command parts the executor already carries and has not carried out."""


class Routing(Model):
    """The router's answer for one part: the routed part, or why no route takes it.

    Shared by the router (wave A1) and the estimator (wave A4): a part routed with
    no ``effect`` is the estimator's to rule on. Engine-side, never stored; the
    routed parts land as ``OrderRouted``."""

    part: RoutedPart | None = None
    refusal: str = Field(default="", max_length=300)
    """Words the issuer can read: why nobody can carry this part out."""

    @model_validator(mode="after")
    def _one(self) -> "Routing":
        if (self.part is None) == (not self.refusal):
            raise ValueError("a part is routed or refused, not both or neither")
        return self


class ExpectOn(StrEnum):
    """What an expected move points at. Each is something the seat's view holds."""

    REGARD = "regard"
    """A person's regard for the seat's person. ``target``: the person's entity key."""
    STANCE = "stance"
    """The stance of a leader weighed against the seat. ``target``: the leader's entity key."""
    STAKE = "stake"
    """An undecided contest. ``target``: the contest key."""
    FIGURE = "figure"
    """A reported figure with a value. ``target``: the quantity key."""


class ExpectDirection(StrEnum):
    GAIN = "gain"
    """In the seat's favour."""
    COST = "cost"
    """Against it."""


class ExpectSure(StrEnum):
    """How sure the staff are."""

    FIRM = "firm"
    LIKELY = "likely"
    GUESS = "guess"


EXPECTS_MAX = 4


class Expect(Model):
    """One move the seat's staff expect an option to make. Staff talk, not a forecast:
    no rule reads it, and filing the option is the same with or without it."""

    on: ExpectOn
    target: Label
    direction: ExpectDirection
    size: int = Field(ge=1, le=2)
    """One step or two."""
    sure: ExpectSure


class Risks(Model):
    """How much the staff think an option risks, each from 0 (none) to 3. No rule reads it."""

    escalation: int = Field(ge=0, le=3)
    refusal: int = Field(ge=0, le=3)
    """That the person who must carry it out holds it or refuses it."""
    exposure: int = Field(ge=0, le=3)
    """That it comes out, and is held against the seat."""


class Forecast(Model):
    """What the staff expected a picked suggestion to move and what they thought it
    risked, kept with the order it filed (FCS). Private to the issuer, as the order is.
    No rule reads it: an order files and lands the same with or without it."""

    expects: tuple[Expect, ...] = Field(default=(), max_length=EXPECTS_MAX)
    risks: Risks | None = None

    def empty(self) -> bool:
        return self == Forecast()


class RoutedOrderView(Model):
    """An engine-v2 order as its issuer knows it."""

    order_id: OrderId
    issuer: SeatId
    filed: date
    parts: tuple[PartView, ...] = Field(min_length=1, max_length=8)


class RoutedOrder(Model):
    """A committed order, split into routed parts (spec §8.2)."""

    order_id: OrderId
    issuer: SeatId
    filed: date
    parts: tuple[RoutedPart, ...] = Field(min_length=1, max_length=8)
    forecast: Forecast | None = None
    """The forecast of the suggested action this order was picked from (FCS). None for
    an order written or formed by the seat, and for every order logged before it. A
    pipeline order made from one of its parts carries no copy: read it by this id."""

    late_fields: ClassVar[frozenset[str]] = frozenset({"forecast"})

    def view(self) -> RoutedOrderView:
        return RoutedOrderView(
            order_id=self.order_id,
            issuer=self.issuer,
            filed=self.filed,
            parts=tuple(p.view() for p in self.parts),
        )


class ActObject(StrEnum):
    """The six kinds of thing a political act works on (``political_actions``)."""

    QUESTION = "question"
    POST = "post"
    PERSON = "person"
    HOLDING = "holding"
    AGREEMENT = "agreement"
    GROUP = "group"


class ActVerb(StrEnum):
    """Every verb of the political grammar; ``political_action.MATRIX`` says which kind
    of thing takes which."""

    RAISE = "raise"
    SCHEDULE = "schedule"
    HOLD_BACK = "hold_back"
    AMEND = "amend"
    FORCE_DECISION = "force_decision"
    DECIDE = "decide"
    VOTE = "vote"
    APPOINT = "appoint"
    DISMISS = "dismiss"
    HAND_OVER = "hand_over"
    TAKE_BACK = "take_back"
    ASK = "ask"
    OFFER = "offer"
    PRESS = "press"
    THREATEN = "threaten"
    ALLOCATE = "allocate"
    ORDER = "order"
    PUBLISH = "publish"
    WITHHOLD = "withhold"
    PROPOSE = "propose"
    SIGN = "sign"
    BREAK = "break"
    APPEAL = "appeal"
    CONCEDE = "concede"
    SUPPRESS = "suppress"


MAX_LENT_VERBS = 8


class Handover(Model):
    """``hand_over`` on a post: the part of its holder's authority lent, on one thing, and
    the last day it authorizes (DLG)."""

    object: ActObject
    object_id: str = Field(min_length=1, max_length=80)
    verbs: frozenset[ActVerb] = Field(min_length=1, max_length=MAX_LENT_VERBS)
    until: date
    report: bool = False
    """Whether the person lent it reads the thing as its acts have left it."""


class ActParams(Model):
    """What a political act names besides its object; each verb reads only its own."""

    person: EntityId | None = None
    """``appoint``, ``dismiss``: the person given or taken off the post."""
    choice: bool | None = None
    """``decide``, ``vote``: True to remove the holder the question is about."""
    effect: Effect | None = None
    """``order``: the typed order to the holding; ``propose``: the agreement offered."""
    words: str = Field(default="", max_length=300)
    """``ask``, ``offer``, ``press``, ``threaten``: what is said to the person."""
    cost: int | None = Field(default=None, ge=0, le=100)
    """``ask``, ``offer``, ``press``, ``threaten``: the cost the seat declares it will bear."""
    day: date | None = None
    """``schedule``: the day the question is to be decided."""
    ask: Purse | None = None
    """``allocate`` on a nation's budget by a service's office: its request (BGT)."""
    shares: dict[Label, Share] = Field(default_factory=dict)
    """``allocate`` on a nation's budget by its splitting office: the month's split (BGT)."""
    kind: Label | None = None
    """``order`` on a nation's budget: the piece kind a service raises (RAI)."""
    place: Label | None = None
    """``order`` on a nation's budget: the world key of the place it is raised at (RAI)."""
    service: Label | None = None
    """``order`` on a nation's budget: the service that raises and pays (RAI)."""
    raising: Label | None = None
    """``order`` on a nation's budget: the raising answered or called off (RAI)."""
    loan: Label | None = None
    """``order`` on a post: the loan answered, appealed, ended or taken back (LON)."""
    task: Label | None = None
    """``order`` on a post: the task a loan is asked for (LON); its end day is ``day``."""
    force: Label | None = None
    """``order`` on a post: the class of force a loan is asked for, land, sea or air (LON)."""
    piece_id: FeatureId | None = None
    """``order`` on a post: the piece its lender lends (LON)."""
    fields: tuple[Label, ...] = Field(default=(), max_length=40)
    """``publish`` on a paper: the labels of the lines it releases (PWH)."""
    handover: Handover | None = None
    """``hand_over`` on a post: what is lent to ``person`` (DLG)."""
    delegation: str | None = Field(default=None, max_length=60)
    """``take_back`` on a post: the delegation revoked (DLG)."""
    measure: Label | None = None
    """``order`` on a nation's budget: the program measure a cabinet aim serves (CMR)."""
    late_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "day",
            "ask",
            "shares",
            "kind",
            "place",
            "service",
            "raising",
            "fields",
            "handover",
            "delegation",
            "loan",
            "task",
            "force",
            "piece_id",
            "measure",
        }
    )


class ActRequest(Model):
    """A seat's political act as it files it: what it believes of its own holder, grant
    and round, so a request made on an old view is refused, and a key that makes a retry
    harmless."""

    key: Label = Field(min_length=1)
    verb: ActVerb
    object: ActObject
    object_id: str = Field(min_length=1, max_length=80)
    params: ActParams = ActParams()
    holder: EntityId
    """The person the seat believes it plays."""
    round: date
    """The round the seat believes it files for."""
    grant: Label | None = None
    """The grant the seat acts under; None for its own authority."""


class PoliticalAct(Model):
    """A filed political act: sealed to its seat, resolved at its round in the order of
    ``political_action.order_key``."""

    request: ActRequest
    actor: SeatId
    filed: date

    @property
    def slot(self) -> str:
        """Where the state keeps it: its seat and key. The same key from another seat is
        another act."""
        return act_slot(self.actor, self.request.key)


def act_slot(actor: SeatId, key: str) -> str:
    return f"{actor}/{key}"


__all__ = [
    "DISPOSITION_CAP",
    "ESTIMATED_ONLY",
    "EXPECTS_MAX",
    "FIGURE_CAP",
    "GROUP_DAY_CAP",
    "IRREVERSIBLE",
    "MAX_LENT_VERBS",
    "MAX_PARTIES",
    "PEACE_CLAUSES",
    "REFUSAL_LOYALTY",
    "ActObject",
    "ActParams",
    "ActRequest",
    "ActVerb",
    "AgreementClause",
    "Allocate",
    "Appointment",
    "Clause",
    "ClauseKind",
    "ClauseType",
    "Contingency",
    "ContingencyKind",
    "Deal",
    "Disclosure",
    "Effect",
    "EffectKind",
    "Engagement",
    "EstimatedEffect",
    "Expect",
    "ExpectDirection",
    "ExpectOn",
    "ExpectSure",
    "Fidelity",
    "FidelityInputs",
    "Forecast",
    "GroupNudge",
    "Handover",
    "IntelOrder",
    "Investigate",
    "MakeStatement",
    "MoveFigure",
    "MoveForce",
    "PartRef",
    "PartView",
    "PoliticalAct",
    "Posture",
    "ProposeMeasure",
    "Risks",
    "Route",
    "RoutedOrder",
    "RoutedOrderView",
    "RoutedPart",
    "Routing",
    "RulingEffect",
    "SetEngagement",
    "ShiftDisposition",
    "act_slot",
]
