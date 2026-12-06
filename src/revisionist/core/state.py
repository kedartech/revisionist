"""State and View (spec §7, §12).

``State`` is the full truth, a projection of the event log. ``View`` is what
one seat knows. They are different classes on purpose: a narrator, agent,
faction or outlet takes a ``View``, and passing a ``State`` is a type error
before it is a leak.

Layer 2 provides ``apply``, ``replay`` and ``project``; this module only
defines the shapes.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import ClassVar, Literal

from pydantic import Field, model_validator

from revisionist.core._base import Label, Model
from revisionist.core.aim_patterns import AimPatterns, OwnAim
from revisionist.core.goals import Goal
from revisionist.core.ids import (
    AssetId,
    CampaignId,
    ClockId,
    CommitmentId,
    ContestId,
    DocumentId,
    EntityId,
    FactId,
    FeatureId,
    FeedId,
    GoalId,
    IntentId,
    MandateId,
    MeterId,
    OrderId,
    PipelineId,
    QuantityId,
    RelationshipId,
    ScheduledEventId,
    SeatId,
)
from revisionist.core.intent import Intent
from revisionist.core.ontology import (
    Asset,
    Character,
    Clock,
    Commitment,
    Contest,
    Controller,
    Entity,
    Fact,
    Meter,
    Phase,
    Relationship,
    ScheduledEvent,
    Seat,
    SeatKind,
)
from revisionist.core.realism.agenda import Mandate, MandateTemplate, PlayStyle
from revisionist.core.realism.agreement import Agreement, Agreements
from revisionist.core.realism.answer import AnswerLog
from revisionist.core.realism.arrangement import Arrangement
from revisionist.core.realism.battle import Battle
from revisionist.core.realism.cabinet_command import Aim as CabinetAim
from revisionist.core.realism.cabinet_command import Task as CabinetTask
from revisionist.core.realism.cabinet_crisis import Crisis, CrisisChoice, CrisisRun
from revisionist.core.realism.card import CardFace, Desk, Post, SeatCard, Topic
from revisionist.core.realism.conference import Conferences
from revisionist.core.realism.defiance import Act, Defied, Incident, Verdict
from revisionist.core.realism.delegation import Delegation
from revisionist.core.realism.detect import Intelligence, Picture, Report
from revisionist.core.realism.document import Document, DocumentView, Feed
from revisionist.core.realism.economy import Economy, Pools
from revisionist.core.realism.effect import EffectKind, PoliticalAct, RoutedOrder, RoutedOrderView
from revisionist.core.realism.force_loan import Loan
from revisionist.core.realism.force_loan import Terms as LoanTerms
from revisionist.core.realism.geography import Feature
from revisionist.core.realism.groups import Groups
from revisionist.core.realism.holders import Capture, Holding
from revisionist.core.realism.kinds import Kinds
from revisionist.core.realism.laws import Law
from revisionist.core.realism.locks import Asked, HeldOrder, LockRow
from revisionist.core.realism.offers import PricedOffer
from revisionist.core.realism.pipeline import Order, Pipeline
from revisionist.core.realism.program import Program
from revisionist.core.realism.publication import CensorChoice, Publication, Review
from revisionist.core.realism.quantity import Quantity
from revisionist.core.realism.question import Question, QuestionChoice
from revisionist.core.realism.remits import Remit
from revisionist.core.realism.service_raising import Plan as RaisingPlan
from revisionist.core.realism.service_raising import Raising
from revisionist.core.realism.stance import Standing
from revisionist.core.realism.territory import WorldMap
from revisionist.core.realism.war import NewsEvent, Outlet, War, WarEnd
from revisionist.core.settings import Settings

Ruleset = Literal["legacy", "realism"]


class Rule(StrEnum):
    """A rule of the territory game a world switches on by name. A stored game, and a
    world that names none, has none on; every such rule checks its name before it acts."""

    TERRITORIES = "territories"
    HOLDERS = "holders"
    ECONOMY = "economy"
    SUPPLY = "supply"
    FUEL = "fuel"
    BATTLES = "battles"
    REPORTS = "reports"
    GROUPS = "groups"
    AGREEMENTS = "agreements"
    CONFERENCE = "conference"
    CONTESTS = "contests"
    AIMS = "aims"
    AID = "aid"
    WRITING = "writing"
    """Free writing moves groups: leans on a live model's reading."""
    CLAUSE_READER = "clause_reader"
    """Treaty and bill wording read into clauses by a live model."""
    WRITTEN_ORDERS = "written_orders"
    """Written orders checked against their form by a live model."""
    COMMAND = "command"
    """The commander's seat: a card's path, the superior prevailing, and the step on a
    superior's order that may only pass or stall (CMD)."""
    LOCKS = "locks"
    """Orders held until the person or body that can allow them does (DCD onward)."""
    LAWS = "laws"
    """Laws declared by the world, read by locks, votes and shipping (LWC, LAW)."""
    ASK_ANSWERS = "ask_answers"
    """An ask to a decider nobody plays is answered by its card on a due day (AAK)."""
    DECIDERS = "deciders"
    """Locks decided by the kind of question, and by a council (QKD)."""
    OWN_AIM = "own_aim"
    """The player's own aim, filled from the world's patterns and scored (OWC)."""
    OFFERS = "offers"
    """A priced offer to a bloc, with a promise that comes due (PRC)."""
    CLASSES = "classes"
    """Every happening has a class: felt, reported or secret (HCL)."""
    LOSSES = "losses"
    """The size of losses moves the mood at home (LSS)."""
    PLACES = "places"
    """Places with political weight: lost, abandoned or retaken (PLW)."""
    POSTS = "posts"
    """Player, person and post kept apart, and the ladder of posts (PPP, LDR)."""
    OFFICE = "office"
    """The office question as a formal sitting, and blocs turning on the leader (OFQ, TUR)."""
    ELECTIONS = "elections"
    """Elections redraw a chamber (ELE)."""
    DEFIANCE = "defiance"
    """Acting without permission, and refusing an order from above (DFY)."""
    AIDE_NOTE = "aide_note"
    """The aide's note of what waits for the seat (ABN)."""
    PEACE = "peace"
    """Peace: an armistice and its terms end a war (PEA)."""
    POST_VIEW = "post_view"
    """A commander's view limited to his post (PVW)."""
    PLAYABLE_RULE = "playable_rule"
    """Who can be played comes from a rule over the cards (PBR)."""
    KINDS_IN_BATTLE = "kinds_in_battle"
    """A piece's kind and its figures count in a battle and in a sighting (KBA, KRP)."""
    WEATHER = "weather"
    """Weather by region and month changes steps, figures and air in the region (KWX)."""
    RAISING = "raising"
    """A nation raises a new piece of a kind at a site that can build it (RNC)."""
    OFFICE_REMITS = "office_remits"
    """Each office sees its own remit of the nation's books and papers (VSC)."""
    POLITICAL_ACTIONS = "political_actions"
    """One typed grammar of political acts on questions, posts, people and holdings (GRM)."""
    POLITICAL_ROUNDS = "political_rounds"
    """Political choices sealed and resolved at a dated daily round (QDY)."""
    POLITICAL_PROGRAMS = "political_programs"
    """An office's program and its holder's personal aims (PMG)."""
    ARRANGEMENTS = "arrangements"
    """Standing arrangements between offices, changed only by consent (ARG)."""
    DELEGATIONS = "delegations"
    """A bounded, revocable hand-over of part of an office's portfolio (DLG)."""
    GROUP_ACTIONS = "group_actions"
    """Appeals and concessions to domestic groups, and their suppression (GAC)."""
    PUBLICATION = "publication"
    """Papers published or withheld, with the censorship an office may order (PWH)."""
    SERVICE_BUDGETS = "service_budgets"
    """Monthly service budgets and seasonal allotments from the nation's output (BGT)."""
    SERVICE_RAISING = "service_raising"
    """A service raises forces from its own budget and owns their command (RAI)."""
    FORCE_LOANS = "force_loans"
    """A force lent from one service to another for a bounded task (LON)."""
    POLITICAL_OPPOSITION = "political_opposition"
    """A bounded opposition that moves against the government's program (OPM)."""
    CABINET_COMMAND = "cabinet_command"
    """The cabinet's aims guide the commanders nobody plays (CMR)."""
    CABINET_CRISIS = "cabinet_crisis"
    """One crisis the cabinet answers seat by seat at dated rounds (CRS)."""
    WAKE_NARRATIVE = "wake_narrative"
    """A public then a private account of each wake for each played seat (NAR)."""
    SEASON_CARRY = "season_carry"
    """What a season carries into its successor, fixed before the reveal (SNC)."""


MODEL_READ_RULES = frozenset({Rule.WRITING, Rule.CLAUSE_READER, Rule.WRITTEN_ORDERS})
"""The rules that lean on a live model's reading: off in every shipped world."""


class Wake(Model):
    """The table's shared wake (spec §4). Public: who has committed, never what."""

    number: int = Field(ge=0)
    deadline: datetime
    committed: frozenset[SeatId] = frozenset()
    closed: bool = False


class NarrativeBlock(Model):
    """One block of a wake's narrative (``wake_narrative``): the public news every seat
    reads, or one seat's private account written from its own projected view.

    ``key`` names what the block was written from (game, wake, seat, prompt version and
    the seat's projection), so a reload or a retried tick finds it and writes nothing new.
    ``sources`` are the refs of the facts the text rests on, each one its reader may see.
    """

    wake: int = Field(ge=0)
    """The tick whose wake the block tells."""
    seat_id: SeatId | None = None
    """The one seat a private block is for; None for the public news."""
    key: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=4000)
    sources: tuple[str, ...] = ()
    version: str = Field(min_length=1, max_length=120)
    channels: tuple[str, ...] = ()
    """The remit channels the seat read when the block was written; none for the news."""
    fallback: bool = False
    """True when the text is the plain account built from the facts, not a writer's."""

    @model_validator(mode="after")
    def _news_reads_no_channels(self) -> "NarrativeBlock":
        if self.seat_id is None and self.channels:
            raise ValueError("the public news is read by every seat and names no channels")
        return self


class RemovalWay(StrEnum):
    """How a post's holder is removed at the office question's sitting (OFQ)."""

    VOTE = "vote"
    """A body's vote: its blocs' default rows on the chamber's vote."""
    COUNCIL = "council"
    """A council: removed when as many members as it needs choose so."""
    PERSON = "person"
    """One person's choice."""
    TERM = "term"
    """At the end of a term, and only then."""
    NEVER = "never"
    """Not at all: the post faces no question."""


class Removal(Model):
    """How a post's holder is removed (OFQ): the way, and what it names. Public: world
    data."""

    way: RemovalWay
    chamber: str | None = Field(default=None, min_length=1, max_length=40)
    """``vote``: the chamber whose blocs vote."""
    vote: str | None = Field(default=None, min_length=1, max_length=40)
    """``vote``: the vote's key in the blocs' rows."""
    members: tuple[EntityId, ...] = Field(default=(), max_length=24)
    """``council``: who sits on it."""
    needed: int = Field(default=0, ge=0)
    """``council``: how many must choose removal."""
    person: EntityId | None = None
    """``person``: who decides."""
    ends: date | None = None
    """``term``: the day the term ends."""


class Ladder(Model):
    """A post's ladder (LDR), with ``posts`` on: the lesser posts its holder can fall to,
    in order, and the posts whose holders may move him on their own order. Public: world
    data, set once by ``ladders_declared``."""

    post: AssetId
    ladder: tuple[AssetId, ...] = Field(default=(), max_length=8)
    moved_by: tuple[AssetId, ...] = Field(default=(), max_length=8)
    rests_on: tuple[str, ...] = Field(default=(), max_length=2, exclude_if=lambda v: not v)
    """With ``office`` on (OFQ): the one or two groups or bodies of its nation the post
    rests on, by key. TUR reads it."""
    removed_by: Removal | None = Field(default=None, exclude_if=lambda v: v is None)
    """With ``office`` on (OFQ): how its holder is removed. None: he faces no question."""
    without_leave: tuple[Act, ...] = Field(default=(), max_length=2, exclude_if=lambda v: not v)
    """With ``defiance`` on (DFY): the acts its holder may attempt without leave."""


class QuestionCause(StrEnum):
    """Why an office question opened (OFQ)."""

    BASE = "base"
    """The base the post rests on turned on its holder (TUR)."""
    INCIDENT = "incident"
    ORDER = "order"
    """An order would take the holder's last authority (LDR's question move)."""
    TERM = "term"
    """The holder's term ended."""
    ELECTION = "election"
    """An election names the post (ELE)."""


class OfficeQuestion(Model):
    """An office question open on a post (OFQ): its cause, the day it opened and its
    sitting, dated ahead. It sits on ``sits`` or the first day after it in the walk of the
    second wake the seats told can act in. Told to every seat of the holder's nation."""

    question_id: str = Field(min_length=1, max_length=80)
    post: AssetId
    holder: EntityId
    cause: QuestionCause
    move_id: str | None = Field(default=None, max_length=80)
    """``order``: the pending change of post that stands as its cause."""
    opened: date
    tick: int = Field(ge=0)
    """The first wake (tick) the seats told can act in."""
    sits: date


class PostMove(Model):
    """A change of post ordered and waiting to land (LDR): the pending change. ``appoint``
    puts ``person`` in ``post``; a dismissal takes him off it. It lands at the close of the
    wake after ``wake``, the one it was ordered in. ``question``: it would take a seat's
    last authority, so it is not done on order; it stands as the office question's cause
    (OFQ) and never lands by itself. Engine side: sealed to the seat of the person moved."""

    move_id: str = Field(min_length=1, max_length=80)
    person: EntityId
    seat: SeatId | None = None
    """The seat that plays the person moved, when the move was ordered: the one seat that
    reads it."""
    by: EntityId
    """Who ordered it."""
    post: AssetId
    appoint: bool = True
    ordered: date
    wake: int = Field(ge=-1)
    """The wake it was ordered in; -1 before the first wake opens."""
    question: bool = False


class CarriedForce(Model):
    """One force as the season left it (SNC): whose, of what kind, how strong, where."""

    feature_id: FeatureId
    side: EntityId | None = None
    piece: Label | None = None
    tier: int = Field(ge=0, le=5)
    places: tuple[EntityId, ...] = Field(min_length=1)


class Carry(Model):
    """What a season hands its successor, fixed from the state just before the reveal
    (SNC). An allowlist: each nation's forces, office holders, posts, territory holders,
    laws passed, arrangements, signed agreements and pools, and the ties between persons.
    Aims, agenda, cursors, seats and every reveal grant stay behind. ``left`` counts what
    was pending and is not carried, by kind. Engine only: it holds every side's forces."""

    source: CampaignId
    tick: int = Field(ge=0)
    day: date | None = None
    """The world's last day in the source season; None in a game with no world date."""
    forces: tuple[CarriedForce, ...] = ()
    offices: dict[AssetId, EntityId] = Field(default_factory=dict)
    """Each office and the person or body holding it."""
    posts: dict[AssetId, Post] = Field(default_factory=dict)
    ties: dict[RelationshipId, Relationship] = Field(default_factory=dict)
    """Each relationship between two persons."""
    holders: dict[EntityId, Holding] = Field(default_factory=dict)
    laws: tuple[Label, ...] = ()
    """The key of each declared law passed."""
    arrangements: dict[EntityId, Arrangement] = Field(default_factory=dict)
    agreements: dict[Label, Agreement] = Field(default_factory=dict)
    """Each agreement made; an offer still open is not one."""
    pools: dict[EntityId, Pools] = Field(default_factory=dict)
    """Each nation's pools, its service envelopes in them: a balance is carried once."""
    left: dict[Label, int] = Field(default_factory=dict)
    """How many of each kind of pending thing stayed behind: orders, offers, questions,
    loans."""


class _World(Model):
    """Fields common to truth and view."""

    campaign_id: CampaignId
    tick: int = 0
    settings: Settings = Settings()
    entities: dict[EntityId, Entity] = Field(default_factory=dict)
    assets: dict[AssetId, Asset] = Field(default_factory=dict)
    relationships: dict[RelationshipId, Relationship] = Field(default_factory=dict)
    meters: dict[MeterId, Meter] = Field(default_factory=dict)
    clocks: dict[ClockId, Clock] = Field(default_factory=dict)
    facts: dict[FactId, Fact] = Field(default_factory=dict)
    scheduled: dict[ScheduledEventId, ScheduledEvent] = Field(default_factory=dict)
    commitments: dict[CommitmentId, Commitment] = Field(default_factory=dict)
    goals: dict[GoalId, Goal] = Field(default_factory=dict)
    """Secret goals (Layer 10). A view holds only its own seat's."""
    phase: Phase = Phase.PLAY
    """A campaign from a hand-written world is in play from tick 0."""
    roster: dict[EntityId, Character] = Field(default_factory=dict)
    """The characters Session Zero offers. Public."""
    contests: dict[ContestId, Contest] = Field(default_factory=dict)
    """The pressures that keep the world moving (spec §5.3)."""
    divergence: int = Field(default=0, ge=0)
    """How far the world has drifted from the record (spec §5.4). Public."""
    in_world_date: date | None = None
    """Today in the world. None for a campaign with no start date."""
    ruleset: Ruleset = "legacy"
    """Set once, by ``campaign_created``. Public: the client hides odds under realism."""
    wake: Wake | None = None
    """Engine v2: the current or last shared wake. None before the first opens."""
    mandates: dict[MandateId, Mandate] = Field(default_factory=dict)
    """Engine v2: issued goals. A view holds only its own seat's."""
    wars: dict[Label, War] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Who is at war with whom, by ``war_id_for``. Public."""
    ended_wars: tuple[WarEnd, ...] = Field(default=(), exclude_if=lambda v: not v)
    """The wars ended by terms, in the order they ended (PEA). Public."""
    map: WorldMap | None = None
    """The board, set once by ``map_declared``: the same in every view. None for a world
    with no map, where every territory rule is off."""
    kinds: Kinds | None = None
    """The world's piece kinds and resources, set once by ``kinds_declared``: public rules
    of the world, the same in every view. None for a world that names neither."""
    locks: tuple[LockRow, ...] = ()
    """With ``locks`` on, the world's rows saying which order, under which condition,
    needs which decision, from whom, set once by ``locks_declared`` (DCD): public rules of
    the world, the same in every view. Read through ``locks.lock_for``."""
    laws: tuple[Law, ...] = ()
    """With ``laws`` on, the laws the world declares, set once by ``laws_declared`` (LWC):
    public rules of the world, the same in every view. Read through ``laws.in_force``."""
    aim_patterns: AimPatterns | None = None
    """With ``own_aim`` on, the world's aim patterns and each card's kind of post, set once
    by ``aim_patterns_declared`` (OWC): public rules of the world, the same in every view."""
    own_aims: dict[EntityId, OwnAim] = Field(default_factory=dict)
    """Each person's own aim, set by ``own_aim_set`` (OWC), kept by whoever holds him. A
    view holds only the aim of the person a player holds through it."""
    holders: dict[EntityId, Holding] = Field(default_factory=dict)
    """With ``holders`` on, each territory that has changed hands: its holder now, by
    ``area_held``. A territory not here has the holder the board gives. Public (THL)."""
    economy: Economy = Field(default_factory=Economy)
    """With ``economy`` on, each nation's pools (``economy_set``) and each territory whose
    yields were moved (``yield_changed``) (YLD); with ``fuel`` on, each nation's fuel
    stock in its pools and each trade line (``trade_set``) (FUL). True figures: a view
    holds its own nation's part only, and the lines it is a party to."""
    groups: Groups = Field(default_factory=Groups)
    """With ``groups`` on, each nation's groups at home as the world declares them
    (``groups_declared``), their support (``group_moved``) and the writing in waiting
    (``group_proposed``) (GRP); with ``losses`` on, the battle losses held
    (``losses_held``) (LSS). True support: a view holds its own nation's groups only, and
    never the writing in waiting or the losses held."""
    offers: tuple[PricedOffer, ...] = ()
    """With ``offers`` on, every offer of a price to a bloc and where it stands
    (``offer_made``, ``offer_settled``) (PRC). A view holds those to its own nation's
    blocs only."""
    agreements: Agreements = Field(default_factory=Agreements)
    """With ``agreements`` on, the offers (``agreement_offered``) and the agreements in
    force (``agreement_made``), with each clause's status (``clause_judged``) (AGR). A view
    holds those its nation is a party to, and every published agreement."""
    conferences: Conferences = Field(default_factory=Conferences)
    """With ``conference`` on, each conference called or scheduled
    (``conference_called``), its sealed votes (``vote_sealed``) and its tally
    (``conference_tallied``) (CNF). A view holds the opened conferences its nation is
    invited to and every opened public one, and its own votes only."""

    late_fields: ClassVar[frozenset[str]] = frozenset(
        {
            "groups",
            "offers",
            "agreements",
            "conferences",
            "goals",
            "phase",
            "roster",
            "contests",
            "divergence",
            "in_world_date",
            "ruleset",
            "wake",
            "mandates",
            "wars",
            "ended_wars",
            "map",
            "kinds",
            "locks",
            "laws",
            "aim_patterns",
            "own_aims",
            "holders",
            "economy",
        }
    )


class SeatFace(Model):
    """What any seat may know about another: who it is, never how it is run.

    spec §17: whether a seat is human or AI, its agent, its persona, its
    status (blinded, fallen) and its deputy are never shown to other seats.
    """

    seat_id: SeatId
    kind: SeatKind
    name: str
    embodies: EntityId


class State(_World):
    """The full truth. Only the referee and the resolver ever hold one."""

    seats: dict[SeatId, Seat] = Field(default_factory=dict)
    last_seq: int = -1
    pending: dict[IntentId, Intent] = Field(default_factory=dict)
    """Filed, not yet frozen into a tick."""
    frozen: tuple[IntentId, ...] = ()
    """Intents in the tick being resolved."""
    cards: dict[EntityId, SeatCard] = Field(default_factory=dict)
    """Realism: one card per person, policy fields included."""
    feeds: dict[FeedId, Feed] = Field(default_factory=dict)
    pipelines: dict[PipelineId, Pipeline] = Field(default_factory=dict)
    documents: dict[DocumentId, Document] = Field(default_factory=dict)
    """Both halves of every document issued, arrived or not."""
    orders: dict[OrderId, Order] = Field(default_factory=dict)
    quantities: dict[QuantityId, Quantity] = Field(default_factory=dict)
    features: dict[FeatureId, Feature] = Field(default_factory=dict)
    """Engine only: seats learn of features from documents that sight them."""
    routed: dict[OrderId, RoutedOrder] = Field(default_factory=dict)
    """Engine v2 orders, with the estimator's effects."""
    held: dict[OrderId, HeldOrder] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``locks`` on, every order a lock holds and that has not ended, form or written
    (``order_held``, until ``held_order_ended``). Each seat sees its own (LCK)."""
    asked: dict[OrderId, Asked] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Each held order its seat has asked for, by its id, until it ends (ASK). The asker
    and the seat asked see it."""
    defied: dict[OrderId, Defied] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``defiance`` on, each order sent anyway, by the id it landed as (DFY). Its
    issuer sees it."""
    incidents: dict[Label, Incident] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``defiance`` on, every incident by its id, one per order, answered or not
    (DFY). The commander's seat and the superior's see it."""
    posts: dict[AssetId, Post] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``posts`` on, every post that has changed hands, by its office asset
    (``post_changed``): who holds it and its part of the card (PPP). Engine only; a post
    that never moved is read from its holder's card."""
    ladders: dict[AssetId, Ladder] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``posts`` on, each post's ladder and who may move its holder, by its office
    asset (``ladders_declared``, LDR). World data, the same in every view."""
    post_moves: dict[str, PostMove] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``posts`` on, each change of post ordered and not yet settled, by its id
    (``post_move_ordered``, until ``post_move_settled``), LDR. Engine only: the seat of
    the person moved reads it from its paper and its feed."""
    office_questions: dict[str, OfficeQuestion] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``office`` on, each office question open, by its id (``office_question_opened``,
    until ``office_question_decided``), OFQ. Engine only: the seats told read it from their
    paper and their feed."""
    office_choices: dict[str, dict[SeatId, bool]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """Each open question's sealed choices, by question and seat: True to remove
    (``office_choice_filed``, OFQ). Engine only: no seat learns another's."""
    office_rests: dict[AssetId, date] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Each post whose holder was kept at a sitting, and the day before which no question
    on it opens again (OFQ)."""
    office_base_fell: dict[AssetId, date] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Each post resting on a base, and the day its base last fell under its line (OFQ;
    the turn below writes and reads it)."""
    incident_choices: dict[Label, Verdict] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Each open incident's sealed answer by its superior's seat (``incident_choice_filed``,
    DFY), until the due day lands it. Engine only: nobody else learns that it was given."""
    political_acts: dict[str, PoliticalAct] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``political_actions`` on, each filed political act by its seat and key
    (``political_act_filed``, GRM). Engine only: sealed to the seat that filed it."""
    raising_plans: dict[EntityId, RaisingPlan] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``service_raising`` on, each nation's raising plan (``cards_declared``, RAI)."""
    service_raisings: dict[str, Raising] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``service_raising`` on, each raising by a service by its id (``raising_set``,
    RAI). Engine only: told to the seats of its chain."""
    loan_terms: dict[EntityId, LoanTerms] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``force_loans`` on, each nation's loan terms (``cards_declared``, LON)."""
    force_loans: dict[str, Loan] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``force_loans`` on, each force loan by its id (``loan_set``, LON). Engine only:
    told to its offices."""
    publication_reviews: dict[EntityId, Review] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``publication`` on, each nation's review of publications (``cards_declared``,
    PWH)."""
    publications: dict[str, Publication] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``publication`` on, each publication by its id (``publication_set``, PWH).
    Engine only: told to the seats it names."""
    censor_choices: dict[str, CensorChoice] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``publication`` on, each censor's sealed choice by publication and seat
    (``censor_choice_cast``, PWH). Engine only: sealed to the censor's seat."""
    delegations: dict[str, Delegation] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``delegations`` on, each grant by its id (``delegation_set``, DLG). Engine only:
    told to the seats of its maker and of the person lent it."""
    narratives: dict[str, NarrativeBlock] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``wake_narrative`` on, each written block by its key (``wake_narrative_written``).
    The news is public; a seat's own account is told to that seat alone."""
    cabinet_aims: dict[str, CabinetAim] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``cabinet_command`` on, each force's cabinet aim by its id (``cabinet_aim_set``,
    CMR). Engine only."""
    cabinet_tasks: dict[str, CabinetTask] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``cabinet_command`` on, each aim's latest task by the aim's id
    (``cabinet_task_set``, CMR). Engine only."""
    crises: dict[str, Crisis] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``cabinet_crisis`` on, the world's crisis by its key (``cards_declared``, CRS)."""
    crisis_runs: dict[str, CrisisRun] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``cabinet_crisis`` on, each started crisis as it stands by its key
    (``crisis_set``, CRS). Engine only."""
    crisis_choices: dict[str, CrisisChoice] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``cabinet_crisis`` on, each role's sealed choice by its round's slot
    (``crisis_choice_filed``, CRS). Sealed to the seat that chose."""
    carry: Carry | None = Field(default=None, exclude_if=lambda v: v is None)
    """With ``season_carry`` on, what the season hands its successor, fixed before the
    reveal (``season_carried``, SNC). None until the season ends. Engine only."""
    continuation: Label | None = Field(default=None, exclude_if=lambda v: v is None)
    """With ``season_carry`` on, the world the next season is compiled from, set once by
    ``campaign_created``; None: no successor. Engine only."""
    continued_from: CampaignId | None = Field(default=None, exclude_if=lambda v: v is None)
    """The season this one continues (``season_continued``); None in a first season, the
    only kind that may have a successor. Engine only."""
    political_round: date | None = Field(default=None, exclude_if=lambda v: v is None)
    """With ``political_rounds`` on, the last round closed (``political_round_closed``,
    QDY): no act is filed for it or any round before it. None until the first day walked."""
    questions: dict[str, Question] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``political_rounds`` on, each nation's questions by key (``cards_declared``,
    QDY), moved by ``question_set``."""
    question_choices: dict[str, QuestionChoice] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """Each member's sealed choice on a question, by ``question.choice_slot``
    (``question_choice_cast``); read only when the question is decided."""
    arrangements: dict[EntityId, Arrangement] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``arrangements`` on, each nation's arrangement by the nation (``cards_declared``,
    ARG), moved by ``arrangement_set``."""
    remits: dict[AssetId, Remit] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``office_remits`` on, each office's remit by its post (``cards_declared``,
    VSC), declared with the cards. The view reads only the seat's own remit."""
    programs: dict[str, Program] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``political_programs`` on, each program by its key (``cards_declared``, PMG),
    its measures moved by ``measure_enacted``. Engine only: no person's aim is in it."""
    chosen: dict[OrderId, dict[SeatId, bool]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """With ``deciders`` on, each open matter's kept choices, by seat: whether that seat
    accepts (``matter_chosen``), until the due day counts them (QKD). Engine only: a
    choice is sealed to the seat that made it."""
    styles: dict[SeatId, PlayStyle] = Field(default_factory=dict)
    """Each seat's play style. Private to the seat; absent means free."""
    standing: dict[SeatId, frozenset[EffectKind]] = Field(default_factory=dict)
    """Irreversible kinds each seat lets its aide order while it is absent."""
    templates: dict[str, MandateTemplate] = Field(default_factory=dict)
    """Engine v2: mandate templates by key. Engine only; never in a view."""
    news: dict[Label, NewsEvent] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Public events, as structured facts. Engine only: seats read them in the press."""
    outlets: dict[EntityId, Outlet] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Each polity's newspaper. Engine only."""
    stances: dict[SeatId, dict[EntityId, tuple[Standing, ...]]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """Each unplayed person's stance toward each seat, every change kept, oldest
    first. Engine only: a seat is shown what its staff last had evidence for."""
    opponents: dict[SeatId, tuple[EntityId, ...]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """The people actively opposing each seat. Engine only."""
    answers: dict[EntityId, dict[str, AnswerLog]] = Field(
        default_factory=dict, exclude_if=lambda v: not v
    )
    """The last time each unplayed person took up each answer. Engine only."""
    topics: dict[Label, Topic] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """What people want and hold to, by key. Engine only."""
    handovers: dict[EntityId, Controller] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """Leaders changing hands when the open wake closes: ``HUMAN`` for a joiner, ``AI``
    for a leaver. Engine only, never in a view or the wake: how a seat is run is never
    shown."""
    rules: frozenset[Rule] = frozenset()
    """The territory rules switched on, set once by ``campaign_created``. Engine only
    here; a seat's view gains them when a rule it shows needs them."""
    captures: dict[EntityId, Capture] = Field(default_factory=dict)
    """With ``holders`` on, each territory's capture count and capital mark, by
    ``capture_counted``. Engine only: it says where pieces stand (THL)."""
    battles: dict[EntityId, Battle] = Field(default_factory=dict)
    """With ``battles`` on, each battle open, by its area (``battle_opened``, until
    ``battle_ended``). Engine only: it holds both sides' true strengths (BTL)."""
    fought: frozenset[EntityId] = frozenset()
    """With ``battles`` on, every area a battle has opened in, both areas of a meeting,
    kept after it ends (``battle_opened``). Engine only: a scripted leg takes none of them
    (HSA)."""
    intelligence: dict[EntityId, Intelligence] = Field(default_factory=dict)
    """With ``reports`` on, each nation's sources as the world declares them, by nation
    (``intelligence_declared``). Engine only (DET)."""
    reports: dict[EntityId, Picture] = Field(default_factory=dict)
    """With ``reports`` on, each nation's reports on enemy pieces, delivered and pending,
    by nation (``report_made``). Engine only: a report links to the true piece (DET)."""
    aide_orders: frozenset[OrderId] = frozenset()
    """With ``reports`` on, every order an aide filed for an absent seat
    (``wake_committed``), so the rules where an effect lands can hold the aide to its
    limits (IOR). Engine only: how a seat is run is never shown."""
    aim_shut: frozenset[EntityId] = frozenset()
    """With own aims on, each person a player held when a wake closed: his own aim may no
    longer be set (OWC). Engine only."""
    replaced: dict[EntityId, EntityId] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """With ``posts`` on, each replacement person and the person he took the place of
    (RPL). Engine only: how a seat is run is never shown."""
    late_fields: ClassVar[frozenset[str]] = _World.late_fields | {
        "aim_shut",
        "replaced",
        "posts",
        "held",
        "asked",
        "chosen",
        "rules",
        "intelligence",
        "reports",
        "aide_orders",
        "captures",
        "battles",
        "fought",
        "routed",
        "styles",
        "standing",
        "templates",
        "news",
        "outlets",
        "stances",
        "opponents",
        "answers",
        "topics",
        "handovers",
        "cards",
        "feeds",
        "pipelines",
        "documents",
        "orders",
        "quantities",
        "features",
    }


class View(_World):
    """One seat's knowledge. The only input to anything that writes prose."""

    viewer: SeatId
    me: Seat
    """The viewer's own seat, in full."""
    seats: dict[SeatId, SeatFace] = Field(default_factory=dict)
    """Every seat, the viewer's included, as others see it."""
    own_pending: tuple[Intent, ...] = ()
    """The viewer's own filed intents; others' intents are never in a view."""
    cards: dict[EntityId, CardFace] = Field(default_factory=dict)
    """Realism: every card's public face."""
    desk: Desk | None = None
    """Realism: the card of the person the viewer embodies, without its AI policy."""
    documents: dict[DocumentId, DocumentView] = Field(default_factory=dict)
    """Pages in scope that have arrived by today. Never a ``DocumentTruth``."""
    narratives: tuple[NarrativeBlock, ...] = Field(default=(), exclude_if=lambda v: not v)
    """With ``wake_narrative`` on, the news of every wake and the viewer's own accounts, in
    wake order, the news first."""
    orders: dict[OrderId, Order] = Field(default_factory=dict)
    """The viewer's own orders only."""
    quantities: dict[QuantityId, Quantity] = Field(default_factory=dict)
    """Only quantities whose scope admits the viewer."""
    routed: dict[OrderId, RoutedOrderView] = Field(default_factory=dict)
    """The viewer's own engine-v2 orders, without the estimator's effects."""
    held: dict[OrderId, HeldOrder] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """The viewer's own held orders only (LCK)."""
    asked: dict[OrderId, Asked] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """The asks the viewer made, and those put before the viewer's seat (ASK)."""
    incidents: dict[Label, Incident] = Field(default_factory=dict, exclude_if=lambda v: not v)
    """The incidents on the viewer's person, and those put before him to answer (DFY)."""
    style: PlayStyle | None = None
    """The viewer's own play style. None: free."""
    reports: dict[Label, Report] = Field(default_factory=dict)
    """The reports on enemy pieces that have reached the viewer's nation, by the nation's
    opaque key: the only enemy-piece data a view holds (DET)."""

    late_fields: ClassVar[frozenset[str]] = _World.late_fields | {
        "held",
        "asked",
        "routed",
        "style",
        "reports",
        "cards",
        "desk",
        "documents",
        "orders",
        "quantities",
    }


def seat_of_person(state: State, person: EntityId) -> Seat | None:
    """The seat that acts as ``person``: a player's seat before an AI seat; None if none."""
    held = sorted(
        (s for s in state.seats.values() if s.embodies == person),
        key=lambda s: (s.kind is not SeatKind.PLAYER, s.seat_id),
    )
    return held[0] if held else None


def controller_after(state: State, person: EntityId) -> Controller:
    """Who runs ``person`` once the open wake closes: the change waiting for the close,
    else whoever runs the person's seat now. AI for a person with no seat."""
    if person in state.handovers:
        return state.handovers[person]
    seat = seat_of_person(state, person)
    return Controller.AI if seat is None else seat.controller
