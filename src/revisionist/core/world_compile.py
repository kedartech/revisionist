"""Compile a world bible into the creation events of a campaign (build plan Layer 7).

Pure: the world file arrives already parsed and the campaign ID is given, so the
same world into the same campaign yields the same events. Every problem is found
before anything is emitted. The fold runs last, as a check on what was emitted.

A realism world compiles to the same creation events plus ``ruleset: realism`` on
``campaign_created``, one ``quantity_set`` per quantity and one ``cards_declared``.
A legacy world compiles exactly as before. A realism roster may list people who
have no card yet: ``compile_figure`` adds one person's card to a running campaign.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

from pydantic import JsonValue, TypeAdapter, ValidationError

from revisionist.core import events as ev
from revisionist.core import roster
from revisionist.core.aim_patterns import (
    BUILT_IN,
    KIND_FIELDS,
    AimBlank,
    AimPattern,
    AimPatterns,
    exposure,
    sentence_blanks,
    slots,
    substitute,
)
from revisionist.core.aim_patterns import SECTIONS as BLANK_SECTIONS
from revisionist.core.events import Event, Versions
from revisionist.core.fold import FoldError, replay
from revisionist.core.goals import (
    MAX_DEPTH,
    MAX_PARTS,
    AgreementInForce,
    AimRule,
    AllOf,
    AnyOf,
    Exposure,
    Goal,
    Ordered,
    SupportAt,
    WinCondition,
    depth,
    goal_kind,
    goal_met,
    leaves,
    parts,
    progress,
)
from revisionist.core.ids import (
    AssetId,
    CampaignId,
    ClockId,
    CommitmentId,
    ContestId,
    EntityId,
    EventId,
    FactId,
    FeatureId,
    FeedId,
    GoalId,
    MeterId,
    PipelineId,
    QuantityId,
    RelationshipId,
    ScheduledEventId,
    SeatId,
    derived_id,
)
from revisionist.core.ontology import (
    Asset,
    AssetKind,
    Character,
    CharacterSide,
    Clause,
    Clock,
    ClockKind,
    Commitment,
    Contest,
    ContestKind,
    ContestMove,
    Controller,
    Entity,
    EntityKind,
    Fact,
    Meter,
    MoveKind,
    Persona,
    Relationship,
    ScheduledEvent,
    ScheduleSource,
    Seat,
    SeatKind,
)
from revisionist.core.realism import kinds, opposition
from revisionist.core.realism import territory as tm
from revisionist.core.realism import weather as wx
from revisionist.core.realism.agenda import MandateKind, MandateTemplate, Trigger, TriggerKind
from revisionist.core.realism.answer import ENTITY_FIELDS, Answer, ParamValue
from revisionist.core.realism.arrangement import Arrangement, ArrangementDelta, Proposal
from revisionist.core.realism.cabinet_crisis import Crisis, CrisisRole
from revisionist.core.realism.card import (
    CardPath,
    Conflict,
    Contact,
    Domain,
    Lever,
    ParamKind,
    ParamSpec,
    Reach,
    SeatCard,
    Topic,
    escort_level_problems,
    war_need_problems,
)
from revisionist.core.realism.document import Feed
from revisionist.core.realism.effect import (
    ESTIMATED_ONLY,
    AgreementClause,
    ClauseType,
    EffectKind,
    MoveFigure,
    MoveForce,
    SetEngagement,
    ShiftDisposition,
)
from revisionist.core.realism.force_loan import Terms as LoanTerms
from revisionist.core.realism.geography import AT_ONE_PLACE, FORCES, Feature, FeatureKind, Leg
from revisionist.core.realism.kinds import Domain as PieceDomain
from revisionist.core.realism.kinds import Picture, PieceKind, Resource, Role
from revisionist.core.realism.laws import Does, Law, LawEffect
from revisionist.core.realism.locks import (
    Council,
    Decider,
    LawNotInForce,
    LockRow,
    OrderMatch,
    PostureNotSet,
    Question,
)
from revisionist.core.realism.pipeline import Pipeline, Step
from revisionist.core.realism.program import UNCOUNTED, Measure, Program
from revisionist.core.realism.publication import Review
from revisionist.core.realism.quantity import Quantity
from revisionist.core.realism.question import Question as NationQuestion
from revisionist.core.realism.question import QuestionStatus, QuestionWay
from revisionist.core.realism.remits import Grant, Remit
from revisionist.core.realism.service_budget import (
    MIN_GAP_DAYS,
    Budget,
    Floor,
    Purse,
    Service,
)
from revisionist.core.realism.service_raising import Plan as RaisingPlan
from revisionist.core.realism.trade import TradeLine
from revisionist.core.realism.war import Outlet, War, war_id_for
from revisionist.core.state import Ladder, Removal, RemovalWay, Rule, State
from revisionist.core.visibility import PUBLIC, Scope, Visibility, private_to
from revisionist.core.world import (
    ArrangementDecl,
    BudgetDecl,
    CardDecl,
    Cited,
    ClauseDecl,
    ContestDecl,
    CrisisDecl,
    DevelopmentDecl,
    EntityDecl,
    FeatureDecl,
    FigureDecl,
    GoalDecl,
    GroupsDecl,
    LeverDecl,
    LinkDecl,
    LoanTermsDecl,
    LockOrderDecl,
    LockWhenDecl,
    MandateDecl,
    PactClauseDecl,
    PieceKindDecl,
    ProgramDecl,
    QuestionDecl,
    RaisingPlanDecl,
    RemitDecl,
    RemovalDecl,
    ReviewDecl,
    ScopeDecl,
    ScopeSpec,
    SeaZoneDecl,
    TerritoryDecl,
    TopicDecl,
    WorldFile,
)


class WorldError(ValueError):
    """Every problem in the world file, one per line, sorted."""

    problems: tuple[str, ...]

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(sorted(problems))
        super().__init__("\n".join(self.problems))


def object_id(campaign_id: CampaignId, section: str, key: str) -> str:
    return derived_id(campaign_id, section, key)


def resolve_keys(world: WorldFile, campaign_id: CampaignId) -> dict[str, str]:
    """key -> ID for every keyed object in the world. Raises WorldError on duplicate keys."""
    problems: list[str] = []
    sections = _index(world, problems)
    if problems:
        raise WorldError(problems)
    return {key: object_id(campaign_id, section, key) for key, section in sections.items()}


def compile_world(world: WorldFile, campaign_id: CampaignId, versions: Versions) -> list[Event]:
    """Validate everything first, then emit events. Raises WorldError listing ALL problems."""
    problems: list[str] = []
    sections = _index(world, problems)
    _check(world, sections, problems)
    if problems:
        raise WorldError(problems)

    ids = {key: object_id(campaign_id, section, key) for key, section in sections.items()}
    emitted = _emit(world, ids, sections)
    if Rule.FUEL in world.rules:
        emitted += _stocks(world, ids, _events(emitted, campaign_id, versions))
    if Rule.CONFERENCE in world.rules:
        emitted += _conferences(world, ids, campaign_id)
    if Rule.AGREEMENTS in world.rules:
        emitted += _pacts(world, ids, campaign_id)
    events = _events(emitted, campaign_id, versions)
    try:
        state = replay(events)
    except FoldError as exc:
        raise WorldError([f"fold: {exc}"]) from exc
    met = [f"goal {g.key}: already met at tick 0" for g in world.goals if _met(state, g, ids)]
    if met:
        raise WorldError(met)
    if Rule.PLAYABLE_RULE in world.rules:
        unfit = _by_rule(world, state, ids)
    else:
        unfit = roster.problems(state) if state.contests else []
    if unfit:
        raise WorldError(unfit)
    return [_started(e, state) for e in events]


def _flagged(world: WorldFile) -> set[str]:
    """The people whose cards are playable: the hand flags, or with ``playable_rule`` on
    (PBR) the carded people on the roster, which the rule's check holds to its verdict."""
    if Rule.PLAYABLE_RULE in world.rules:
        carded = {c.person for c in world.cards}
        return {ch.entity for ch in world.roster if ch.entity in carded}
    return {c.person for c in world.cards if c.playable}


def floor(world: WorldFile) -> roster.Floor:
    """The world's floor for the playable rule (PBR), or the default lines."""
    line = world.playable_floor
    return roster.Floor() if line is None else roster.Floor(rank=line.rank, tier=line.tier)


def _by_rule(world: WorldFile, state: State, ids: Mapping[str, str]) -> list[str]:
    """With ``playable_rule`` on (PBR): the roster is the cards the rule admits, less those
    the world holds back. The hand flag is not read."""
    line = floor(world)
    problems: list[str] = []
    listed = {ch.entity for ch in world.roster}
    for c in world.cards:
        card = state.cards[EntityId(ids[c.person])]
        why = roster.admits(state, card, line)
        if c.person in listed and c.held_back:
            problems.append(f"character {c.person}: held back, so it may not be on the roster")
        elif c.person in listed and why:
            problems.append(
                f"character {c.person}: on the roster, but the playable rule does not admit "
                f"it: {'; '.join(why)}"
            )
        elif c.person not in listed and not why and not c.held_back:
            problems.append(
                f"card {c.person}: the playable rule admits it, so it is on the roster or held back"
            )
    return problems


def _events(
    emitted: Sequence[tuple[ev.Payload, Scope]], campaign_id: CampaignId, versions: Versions
) -> list[Event]:
    return [
        Event(
            event_id=EventId(derived_id(campaign_id, "event", str(seq))),
            campaign_id=campaign_id,
            seq=seq,
            tick=0,
            actor=None,
            scope=scope,
            payload=payload,
            versions=versions,
        )
        for seq, (payload, scope) in enumerate(emitted)
    ]


def _stocks(
    world: WorldFile, ids: Mapping[str, str], events: Sequence[Event]
) -> list[tuple[ev.Payload, Scope]]:
    """Each nation's fuel stock on the start date (FUL): the world's figure, or
    ``trade.STOCK_MONTHS`` of its fuel income; none for a nation that starts with none.
    Engine only, as ``economy_set`` always is."""
    from revisionist.core.realism import economy
    from revisionist.core.realism.trade import STOCK_MONTHS

    assert world.start_date is not None  # checked before emitting
    try:
        state = replay(events)
    except FoldError as exc:
        raise WorldError([f"fold: {exc}"]) from exc
    given = {f.polity: f.amount for f in world.fuel_stocks}
    out: list[tuple[ev.Payload, Scope]] = []
    for d in world.entities:
        if d.kind is not EntityKind.POLITY:
            continue
        polity = EntityId(ids[d.key])
        amount = given.get(d.key)
        if amount is None:
            amount = STOCK_MONTHS * economy.income(state, polity, Role.FUEL, world.start_date)
        if amount:
            pools = economy.Pools(fuel=round(amount, 6))
            out.append((ev.EconomySet(polity=polity, pools=pools, on=world.start_date), PUBLIC))
    return out


def _started(event: Event, state: State) -> Event:
    """A goal's objective clock starts at the parts the world already gives it."""
    p = event.payload
    if not isinstance(p, ev.ClockCreated) or p.clock.kind is not ClockKind.OBJECTIVE:
        return event
    goal = next((g for g in state.goals.values() if g.clock_id == p.clock.clock_id), None)
    if goal is None:
        return event
    clock = p.clock.model_copy(update={"segments_filled": progress(state, goal.condition)})
    return event.model_copy(update={"payload": ev.ClockCreated(clock=clock)})


# --- keys and references ------------------------------------------------------


def _keyed(world: WorldFile) -> list[tuple[str, str]]:
    """Every keyed object in file order, as (section, key)."""
    keyed = [("entity", d.key) for d in world.entities]
    keyed += [("entity", d.key) for d in _area_decls(world)]
    keyed += [("asset", d.key) for d in world.assets]
    keyed += [("relationship", d.key) for d in world.relationships]
    keyed += [("meter", d.key) for d in world.meters]
    keyed += [("clock", d.key) for d in world.clocks]
    keyed += [("fact", d.key) for d in world.facts]
    keyed += [("commitment", d.key) for d in world.commitments]
    keyed += [("seat", d.key) for d in world.seats]
    keyed += [("goal", d.key) for d in world.goals]
    keyed += [("contest", d.key) for d in world.contests]
    keyed += [("history", d.key) for d in world.schedule]
    keyed += [("source", d.key) for d in world.sources]
    keyed += [("quantity", d.key) for d in world.quantities]
    keyed += [("feature", d.key) for d in world.features]
    keyed += [("feed", d.key) for d in world.feeds]
    keyed += [("pipeline", d.key) for d in world.pipelines]
    keyed += [("mandate", d.key) for d in world.mandates]
    keyed += [("development", d.key) for d in world.developments]
    keyed += [("topic", d.key) for d in world.topics]
    return keyed


def _index(world: WorldFile, problems: list[str]) -> dict[str, str]:
    """key -> section. A repeated key is a problem; the first declaration is kept."""
    sections: dict[str, str] = {}
    for section, key in _keyed(world):
        if key in sections:
            problems.append(f"{section} {key}: duplicate key")
        else:
            sections[key] = section
    return sections


def _ref(
    problems: list[str], where: str, ref: str | None, expected: str, sections: Mapping[str, str]
) -> None:
    if ref is None:
        return
    actual = sections.get(ref)
    if actual is None:
        problems.append(f"{where}: unknown {expected} {ref}")
    elif actual != expected:
        problems.append(f"{where}: {ref} is a {actual}, not a {expected}")


def _refs(
    problems: list[str],
    where: str,
    refs: Sequence[str],
    expected: str,
    sections: Mapping[str, str],
) -> None:
    for ref in refs:
        _ref(problems, where, ref, expected, sections)


def _check_scope(
    problems: list[str], where: str, spec: ScopeSpec, sections: Mapping[str, str]
) -> None:
    if not isinstance(spec, ScopeDecl):
        return
    if spec.visibility is Visibility.PUBLIC or not spec.known_by:
        problems.append(f"{where}: bad scope")
    _refs(problems, where, spec.known_by, "seat", sections)


# --- validation ---------------------------------------------------------------


def _check_developments(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    if world.developments and world.start_date is None:
        problems.append("developments: a deck needs a start_date")
    for d in world.developments:
        where = f"development {d.key}"
        if world.start_date is not None and d.window.start < world.start_date:
            problems.append(f"{where}: its window opens before the start date")
        if d.condition is not None:
            if depth(d.condition) > MAX_DEPTH or len(leaves(d.condition)) > MAX_PARTS:
                problems.append(f"{where}: condition too large")
            for leaf in leaves(d.condition):
                for name, section in _CONDITION_REFS.items():
                    _ref(problems, where, getattr(leaf, name, None), section, sections)
        _refs(problems, where, [k for k in (d.subject, d.obj) if k is not None], "entity", sections)
        for e in d.effects:
            if isinstance(e, FigureDecl):
                _ref(problems, where, e.quantity, "quantity", sections)
            else:
                _refs(problems, where, [e.of, e.toward], "entity", sections)


def _check(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    _check_entities(world, sections, problems)
    _check_assets(world, sections, problems)
    _check_relationships(world, sections, problems)
    _check_meters(world, sections, problems)
    _check_clocks(world, sections, problems)
    _check_facts(world, sections, problems)
    _check_commitments(world, sections, problems)
    _check_seats(world, sections, problems)
    _check_goals(world, sections, problems)
    _check_roster(world, sections, problems)
    _check_v3(world, sections, problems)
    _check_realism(world, sections, problems)


ROSTER_MIN, ROSTER_MAX = 8, 12
PLACES_MIN = 6
CONTESTS_MAX = 3


def check_history(world: WorldFile) -> list[str]:
    """What a drafted historical world must also be (spec §5), beyond compiling.

    Humans arrive at the character step and goals at the goal step, so a draft
    has neither; the roster offers 8-12 people to choose from, or the bound the
    world's ``roster_limit`` sets. Factions need holdings they can act with, so their
    people must be linked to them.
    """
    problems: list[str] = []
    if not world.start.strip():
        problems.append("world: no start (place and date)")
    least, most = world.roster_limit or (ROSTER_MIN, ROSTER_MAX)
    if not least <= len(world.roster) <= most:
        problems.append(f"roster: {len(world.roster)} characters, not {least}-{most}")
    for s in world.seats:
        if s.controller is Controller.HUMAN:
            problems.append(f"seat {s.key}: a draft has no human seats")
    if world.goals:
        problems.append("goals: a draft has none; players choose them")
    # Every territory and sea zone is a location entity too.
    places = len([d for d in world.entities if d.kind is EntityKind.LOCATION])
    places += len(world.territories) + len(world.sea_zones)
    if places < PLACES_MIN:
        problems.append(f"places: {places} locations, at least {PLACES_MIN}")
    for a in world.assets:
        if a.kind is AssetKind.FORCE and a.location is None:
            problems.append(f"asset {a.key}: a force needs a location")
    parent = {d.key: d.parent for d in world.entities}
    controllers = {a.controller for a in world.assets}
    for d in world.entities:
        if d.kind is EntityKind.PERSON and d.parent is None and d.key in controllers:
            problems.append(f"entity {d.key}: holds assets but has no parent faction")
    for s in world.seats:
        if s.kind is SeatKind.FACTION and s.controller is Controller.AI:
            held = s.embodies in controllers or any(
                parent.get(c) == s.embodies for c in controllers
            )
            if not held:
                problems.append(
                    f"seat {s.key}: {s.embodies} holds no assets; "
                    f"set its people's parent to {s.embodies}"
                )
    if world.start_date is not None and not 1 <= len(world.contests) <= CONTESTS_MAX:
        problems.append(f"contests: {len(world.contests)}, not 1-{CONTESTS_MAX}")
    return problems


def _check_v3(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Contests, history's clock and roster sides (spec §5.3-5.5)."""
    contests = {d.key: d for d in world.contests}
    for k in world.contests:
        where = f"contest {k.key}"
        for side in k.sides:
            _ref(problems, where, side, "entity", sections)
        if len(set(k.sides)) != len(k.sides):
            problems.append(f"{where}: a side is named twice")
        if k.kind is ContestKind.RIVALRY and len(k.sides) < 2:
            problems.append(f"{where}: a rivalry has at least two sides")
        if k.kind is ContestKind.TRIAL and len(k.sides) != 1:
            problems.append(f"{where}: a trial has one power under trial")
        if k.kind is ContestKind.TRIAL and k.track < 0:
            problems.append(f"{where}: a trial's track runs 0..100")
        if k.moves and world.ruleset == "legacy":
            problems.append(f"{where}: only a realism world's contests have moves")
    if world.schedule and world.start_date is None:
        problems.append("schedule: history's clock needs a start_date")
    for h in world.schedule:
        where = f"history {h.key}"
        if world.start_date is not None and h.on_date < world.start_date:
            problems.append(f"{where}: dated before the start date")
        if depth(h.condition) > MAX_DEPTH or len(leaves(h.condition)) > MAX_PARTS:
            problems.append(f"{where}: condition too large")
        for leaf in leaves(h.condition):
            for name, section in _CONDITION_REFS.items():
                _ref(problems, where, getattr(leaf, name, None), section, sections)
        _ref(problems, where, h.subject, "entity", sections)
        _ref(problems, where, h.obj, "entity", sections)
    _check_developments(world, sections, problems)
    for c in world.roster:
        where = f"character {c.entity}"
        seen: set[str] = set()
        for s in c.sides:
            _ref(problems, where, s.contest, "contest", sections)
            if s.contest in seen:
                problems.append(f"{where}: two sides in contest {s.contest}")
            seen.add(s.contest)
            decl = contests.get(s.contest)
            if decl is not None and s.side not in decl.sides:
                problems.append(f"{where}: {s.side} is not a side of {s.contest}")


def _check_realism(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Cards, feeds, pipelines, quantities and their citations (realism direction)."""
    if world.ruleset == "legacy":
        for name in (
            "cards",
            "feeds",
            "pipelines",
            "quantities",
            "features",
            "sources",
            "mandates",
            "outlets",
            "topics",
            "remits",
            "programs",
            "wars",
            "rules",
            "map",
            "terrain",
            "regions",
            "territories",
            "sea_zones",
            "adjacency",
            "resources",
            "piece_kinds",
            "fuel_stocks",
            "trade_lines",
            "intelligence",
            "groups",
            "happenings",
            "places",
            "elections",
            "pacts",
            "conferences",
            "locks",
            "laws",
            "aim_patterns",
            "production",
        ):
            if getattr(world, name):
                problems.append(f"{name}: only a realism world has {name}")
        return
    if world.start_date is None:
        problems.append("world: a realism world needs a start_date")
    _check_board(world, sections, problems)
    _check_kinds(world, problems)
    _check_intelligence(world, sections, problems)
    _check_groups(world, problems)
    _check_happenings(world, problems)
    _check_places(world, problems)
    _check_elections(world, problems)
    _check_prices(world, sections, problems)
    _check_contest_moves(world, sections, problems)
    _check_aim_rules(world, sections, problems)
    _check_aim_patterns(world, sections, problems)
    _check_command(world, problems)
    _check_posts(world, sections, problems)
    _check_office(world, sections, problems)
    _check_remits(world, sections, problems)
    _check_programs(world, sections, problems)
    _check_questions(world, sections, problems)
    _check_opposition(world, problems)
    _check_arrangements(world, sections, problems)
    _check_budgets(world, problems)
    _check_raisings(world, problems)
    _check_loans(world, problems)
    _check_reviews(world, sections, problems)
    _check_crisis(world, problems)
    if world.continuation is not None and Rule.SEASON_CARRY not in world.rules:
        problems.append("rules: a continuation needs season_carry")
    _check_defiance(world, problems)
    _check_government(world, problems)
    _check_laws(world, problems)
    _check_locks(world, sections, problems)
    for seat in world.seats:
        if seat.controller is Controller.HUMAN:
            problems.append(f"seat {seat.key}: a realism world names no human seat")
    people = {d.key for d in world.entities if d.kind is EntityKind.PERSON}

    def person(where: str, key: str | None) -> None:
        _ref(problems, where, key, "entity", sections)
        if key is not None and key in sections and key not in people:
            problems.append(f"{where}: {key} is not a person")

    for q in world.quantities:
        where = f"quantity {q.key}"
        _ref(problems, where, q.owner, "entity", sections)
        _check_cited(problems, where, q, sections)
    for f in world.feeds:
        where = f"feed {f.key}"
        person(where, f.author)
        _refs(problems, where, f.reports, "quantity", sections)
        _refs(problems, where, f.sights, "feature", sections)
        _check_cited(problems, where, f, sections)
    _check_features(world, sections, problems)
    for pl in world.pipelines:
        where = f"pipeline {pl.key}"
        for step in pl.steps:
            person(where, step.person)
        _check_cited(problems, where, pl, sections)
    carded: set[str] = set()
    flagged = _flagged(world)
    # With the playable rule on, the rule's own check says what a roster card lacks.
    by_rule = Rule.PLAYABLE_RULE in world.rules
    for c in world.cards:
        where = f"card {c.person}"
        person(where, c.person)
        if c.person in carded:
            problems.append(f"{where}: a second card for one person")
        carded.add(c.person)
        _refs(problems, where, c.principals, "entity", sections)
        for k in c.inner_circle:
            person(where, k.person)
        _refs(problems, where, c.reach.chain, "entity", sections)
        _refs(problems, where, c.allies, "entity", sections)
        _refs(problems, where, [x.against for x in c.opposes], "entity", sections)
        domains = [dm.name for dm in c.authority]
        if len(set(domains)) != len(domains):
            problems.append(f"{where}: an authority domain is named twice")
        alone = all(k.person == c.person for k in c.inner_circle)
        if c.playable and not by_rule and c.authority and alone:
            problems.append(f"{where}: has authority but no inner circle to sign its reports")
        for dm in c.authority:
            person(f"{where}: domain {dm.name}", dm.executor)
            if dm.executor == c.person:
                problems.append(f"{where}: domain {dm.name}: the person is their own executor")
            if ESTIMATED_ONLY.intersection(dm.effects):
                problems.append(
                    f"{where}: domain {dm.name}: figure is not something an office orders"
                )
            _refs(problems, f"{where}: domain {dm.name}", dm.forces, "feature", sections)
        _refs(problems, where, c.feeds, "feed", sections)
        _refs(problems, where, c.pipelines, "pipeline", sections)
        _refs(problems, where, [*c.wants, *c.holds_to], "topic", sections)
        person(where, c.successor)
        levers = [lv.name for lv in c.levers]
        if len(set(levers)) != len(levers):
            problems.append(f"{where}: a lever is named twice")
        for lv in c.levers:
            if lv.pipeline not in c.pipelines:
                problems.append(f"{where}: lever {lv.name} names a pipeline not on the card")
            if lv.resolver not in _registered():
                problems.append(
                    f"{where}: lever {lv.name}: the rule name has no rule yet: {lv.resolver}"
                )
            if lv.resolver == "movement":
                _check_movement(world, f"{where}: lever {lv.name}", lv, problems)
            _check_war_needs(world, f"{where}: lever {lv.name}", lv, problems)
            problems += [
                f"{where}: lever {lv.name}: {p}"
                for p in escort_level_problems(lv.params, lv.escort_level)
            ]
    _check_answers(world, sections, problems)
    _check_topics(world, problems)
    _check_wars(world, sections, problems)
    _check_trade(world, sections, problems)
    _check_production(world, problems)
    _check_pacts(world, sections, problems)
    _check_conferences(world, sections, problems)
    listed = {ch.entity for ch in world.roster}
    # A listed person with no card yet is built when picked (compile_figure). With the
    # playable rule on, the roster is held to the rule's verdict after the fold.
    if Rule.PLAYABLE_RULE not in world.rules:
        for key in sorted((listed & carded) - flagged):
            problems.append(f"character {key}: a realism roster lists only playable cards")
        for key in sorted(flagged - listed):
            problems.append(f"card {key}: playable, so it must be on the roster")
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    orgs = {d.key for d in world.entities if d.kind is EntityKind.ORG}
    for o in world.outlets:
        where = f"outlet {o.key}"
        _ref(problems, where, o.key, "entity", sections)
        _ref(problems, where, o.polity, "entity", sections)
        if o.key in sections and o.key not in orgs:
            problems.append(f"{where}: {o.key} is not an org")
        if o.polity in sections and o.polity not in polities:
            problems.append(f"{where}: {o.polity} is not a polity")
    for m in world.mandates:
        where = f"mandate {m.key}"
        try:
            Trigger.model_validate(m.trigger.model_dump())
        except ValidationError as exc:
            problems.append(f"{where}: {exc.errors()[0]['msg']}")
        _ref(problems, where, m.trigger.history, "history", sections)
        _ref(problems, where, m.trigger.quantity, "quantity", sections)
        for key in m.to:
            person(where, key)
        _ref(problems, where, m.issuer, "entity", sections)
        if (m.kind is MandateKind.ORDER) != (m.issuer is not None):
            problems.append(f"{where}: an order, and only an order, has an issuer")
        if depth(m.condition) > MAX_DEPTH or len(leaves(m.condition)) > MAX_PARTS:
            problems.append(f"{where}: condition too large")
        for leaf in leaves(m.condition):
            for name, section in _CONDITION_REFS.items():
                _ref(problems, where, getattr(leaf, name, None), section, sections)


def _check_wars(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each war between two distinct polities, under way by the start date, once per pair."""
    names = {d.key: d.name for d in world.entities if d.kind is EntityKind.POLITY}
    at_war: set[frozenset[str]] = set()
    for w in world.wars:
        where = f"war {w.a}-{w.b}"
        _refs(problems, where, [w.a, w.b], "entity", sections)
        for side in (w.a, w.b):
            if sections.get(side) == "entity" and side not in names:
                problems.append(f"{where}: {side} is not a polity")
        _check_cited(problems, where, w, sections)
        if world.start_date is not None and w.since > world.start_date:
            problems.append(f"{where}: begins after the start date")
        if w.a == w.b:
            problems.append(f"{where}: a power cannot be at war with itself")
        elif frozenset((w.a, w.b)) in at_war:
            a, b = names.get(w.a, w.a), names.get(w.b, w.b)
            problems.append(f"{where}: {a} and {b} are already at war")
        at_war.add(frozenset((w.a, w.b)))
    if len(set(world.rules)) != len(world.rules):
        problems.append("rules: a rule is named twice")


# --- pacts (PCT) ----------------------------------------------------------------------


def _check_pacts(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Pacts only with the agreements rule on; each pact once, between two or more
    distinct polities, cited; each clause binding a party, naming what the world has,
    whole for its type, and dated on or after the start."""
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    areas = {d.key for d in _area_decls(world)}
    regions = {r.key for r in world.regions}
    forms = {lv.name for c in world.cards for lv in c.levers}
    if world.pacts and Rule.AGREEMENTS not in world.rules:
        problems.append("pacts: needs the agreements rule")
    seen: set[str] = set()
    for p in world.pacts:
        where = f"pact {p.key}"
        if p.key in seen:
            problems.append(f"{where}: duplicate key")
        seen.add(p.key)
        _check_cited(problems, where, p, sections)
        if len(p.parties) < 2:
            problems.append(f"{where}: names at least two nations")
        if len(set(p.parties)) != len(p.parties):
            problems.append(f"{where}: names a nation twice")
        for party in p.parties:
            _ref(problems, where, party, "entity", sections)
            if party in sections and party not in polities:
                problems.append(f"{where}: {party} is not a polity")
        for n, c in enumerate(p.clauses, start=1):
            at = f"{where}: clause {n}"
            if c.binds not in p.parties:
                problems.append(f"{at} binds {c.binds}, which is not a party")
            _ref(problems, at, c.force, "feature", sections)
            _ref(problems, at, c.nation, "entity", sections)
            if c.nation is not None and c.nation in sections and c.nation not in polities:
                problems.append(f"{at}: {c.nation} is not a polity")
            if c.area is not None and c.area not in areas:
                problems.append(f"{at}: {c.area} is not a territory or sea zone")
            if c.region is not None and c.region not in regions:
                problems.append(f"{at}: unknown region {c.region}")
            if c.form is not None and c.form not in forms:
                problems.append(f"{at}: no card has the form {c.form}")
            if c.on is not None and world.start_date is not None and c.on < world.start_date:
                problems.append(f"{at}: dated before the start")
            if c.type is ClauseType.VOTE:
                held = {x.key: x for x in world.conferences}.get(c.text)
                if held is None:
                    problems.append(f"{at}: names no conference the world schedules")
                elif c.on is not None and c.on < held.voting_day:
                    problems.append(f"{at}: falls due before its conference's voting day")
            try:
                _pact_clause(c, {})
            except ValidationError as exc:
                problems.append(
                    f"{at}: {str(exc.errors()[0]['msg']).removeprefix('Value error, ')}"
                )


# --- conferences (CNF) -----------------------------------------------------------------


def _check_conferences(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Conferences only with the conference rule on, which needs agreements; each once,
    cited, inviting two or more distinct polities with the caller among them, its clauses
    binding a nation invited and holding no vote clause, opening on or after the start and
    voting at least ``CONF_DAYS`` days after it opens."""
    from revisionist.core.realism.conference import CONF_DAYS

    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    if Rule.CONFERENCE in world.rules and Rule.AGREEMENTS not in world.rules:
        problems.append("rules: conference needs agreements")
    if world.conferences and Rule.CONFERENCE not in world.rules:
        problems.append("conferences: needs the conference rule")
    seen: set[str] = set()
    for x in world.conferences:
        where = f"conference {x.key}"
        if x.key in seen:
            problems.append(f"{where}: duplicate key")
        seen.add(x.key)
        _check_cited(problems, where, x, sections)
        if len(x.invited) < 2:
            problems.append(f"{where}: invites at least two nations")
        if len(set(x.invited)) != len(x.invited):
            problems.append(f"{where}: invites a nation twice")
        if x.caller not in x.invited:
            problems.append(f"{where}: the caller {x.caller} is not invited")
        for nation in x.invited:
            _ref(problems, where, nation, "entity", sections)
            if nation in sections and nation not in polities:
                problems.append(f"{where}: {nation} is not a polity")
        if world.start_date is not None and x.opens < world.start_date:
            problems.append(f"{where}: opens before the start")
        if (x.voting_day - x.opens).days < CONF_DAYS:
            problems.append(f"{where}: votes less than {CONF_DAYS} days after it opens")
        for n, c in enumerate(x.clauses, start=1):
            at = f"{where}: clause {n}"
            if c.binds not in x.invited:
                problems.append(f"{at} binds {c.binds}, which is not invited")
            if c.type is ClauseType.VOTE:
                problems.append(f"{at}: a conference's text holds no vote clause")
            _ref(problems, at, c.nation, "entity", sections)
            _ref(problems, at, c.force, "feature", sections)
            try:
                _pact_clause(c, {})
            except ValidationError as exc:
                problems.append(
                    f"{at}: {str(exc.errors()[0]['msg']).removeprefix('Value error, ')}"
                )


def _conferences(
    world: WorldFile, ids: Mapping[str, str], campaign_id: CampaignId
) -> list[tuple[ev.Payload, Scope]]:
    """Each scheduled conference, in file order, sealed to a seat nobody holds until the
    day walk opens it on its day."""
    from revisionist.core.realism import conference

    topics = {t.key: _topic(t) for t in world.topics}
    held = SeatId(derived_id(campaign_id, "engine-only", "conference"))
    scope = Scope(visibility=Visibility.RESTRICTED, known_by=frozenset({held}))
    out: list[tuple[ev.Payload, Scope]] = []
    for x in world.conferences:
        clauses = tuple(_pact_clause(c, ids) for c in x.clauses)
        said = conference.text_words(" ".join([x.wording, *(c.text for c in clauses)]))
        touched = tuple(sorted(k for k, t in topics.items() if t.touched(None, (), said)))
        text = conference.ConferenceText(
            wording=x.wording, clauses=clauses, topics=touched, unanimous=x.unanimous
        )
        made = conference.scheduled(
            x.key,
            EntityId(ids[x.caller]),
            tuple(EntityId(ids[k]) for k in x.invited),
            text,
            x.opens,
            x.voting_day,
            x.public,
        )
        out.append((ev.ConferenceCalled(conference=made), scope))
    return out


def _pact_clause(c: PactClauseDecl, ids: Mapping[str, str]) -> AgreementClause:
    """A pact's clause with its keys resolved; a key ``ids`` lacks is kept as written, for
    the check before anything is emitted."""

    def ref(key: str) -> str:
        return ids.get(key, key)

    return AgreementClause(
        type=c.type,
        binds=EntityId(ref(c.binds)),
        on=c.on,
        force=None if c.force is None else FeatureId(ref(c.force)),
        area=None if c.area is None else EntityId(ref(c.area)),
        region=c.region,
        present=c.present,
        nation=None if c.nation is None else EntityId(ref(c.nation)),
        days=c.days,
        form=c.form,
        share=c.share,
        text=c.text,
    )


def _pacts(
    world: WorldFile, ids: Mapping[str, str], campaign_id: CampaignId
) -> list[tuple[ev.Payload, Scope]]:
    """Each pact an agreement in force from the start date, in file order, through
    ``agreement_made`` with no offer. A public pact is public from the start; a secret one
    is sealed to its parties' nations, as ``_nation_scope`` seals at run time. Seats are
    mostly made after compile, so the scope names, for each party, the seats the world
    declares for its people and the seat the engine gives each of its people when seated;
    a party with no person keeps the nation's own derived name."""
    from revisionist.core.realism import agreement

    assert world.start_date is not None  # checked before emitting
    parents = {d.key: d.parent for d in world.entities}
    kinds = {d.key: d.kind for d in world.entities}

    def polity(key: str | None) -> str | None:
        seen: set[str] = set()
        while key is not None and key not in seen:
            if kinds.get(key) is EntityKind.POLITY:
                return key
            seen.add(key)
            key = parents.get(key)
        return None

    out: list[tuple[ev.Payload, Scope]] = []
    for p in world.pacts:
        parties = tuple(EntityId(ids[k]) for k in p.parties)
        name = p.name.rstrip(".")
        wording = f"{name}. {p.wording}" if p.wording else f"{name}."
        made = agreement.pact(
            campaign_id,
            p.key,
            parties,
            wording,
            tuple(_pact_clause(c, ids) for c in p.clauses),
            world.start_date,
            p.public,
        )
        scope = PUBLIC
        if not p.public:
            held: set[SeatId] = set()
            for k in p.parties:
                seats = {SeatId(ids[s.key]) for s in world.seats if polity(s.embodies) == k}
                seats |= {
                    SeatId(derived_id(campaign_id, "seat", ids[d.key]))
                    for d in world.entities
                    if d.kind is EntityKind.PERSON and polity(d.key) == k
                }
                held |= seats or {SeatId(derived_id(campaign_id, "nation-seats", ids[k]))}
            scope = Scope(visibility=Visibility.RESTRICTED, known_by=frozenset(held))
        out.append((ev.AgreementMade(agreement=made), scope))
    return out


def _fits(spec: ParamSpec, value: ParamValue, sections: Mapping[str, str]) -> bool:
    match spec.kind:
        case ParamKind.INT:
            lo, hi = spec.lo, spec.hi
            return (
                isinstance(value, int) and lo is not None and hi is not None and lo <= value <= hi
            )
        case ParamKind.ENUM:
            return value in spec.choices
        case ParamKind.ENTITY:
            return isinstance(value, str) and sections.get(value) == "entity"
        case ParamKind.TEXT:
            return isinstance(value, str) and bool(value.strip())
    return False


def _check_trade(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Fuel stocks and trade lines (FUL): only with ``fuel`` on, between polities, each
    line carrying a resource whose role a nation keeps a pool of."""
    from revisionist.core.realism.trade import PAID_ROLES

    if Rule.FUEL not in world.rules:
        if world.fuel_stocks or world.trade_lines:
            problems.append("rules: fuel stocks and trade lines need fuel")
        return
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    roles = {r.key: r.role for r in world.resources}
    if not any(r is Role.FUEL for r in roles.values()):
        problems.append("rules: fuel needs a resource with the fuel role")
    stocked: set[str] = set()
    for f in world.fuel_stocks:
        where = f"fuel stock {f.polity}"
        _check_cited(problems, where, f, sections)
        if f.polity not in polities:
            problems.append(f"{where}: {f.polity} is not a polity")
        if f.polity in stocked:
            problems.append(f"{where}: named twice")
        stocked.add(f.polity)
    keys: set[str] = set()
    for line in world.trade_lines:
        where = f"trade line {line.key}"
        _check_cited(problems, where, line, sections)
        if line.key in keys:
            problems.append(f"{where}: duplicate key")
        keys.add(line.key)
        for side in (line.exporter, line.importer):
            if side not in polities:
                problems.append(f"{where}: {side} is not a polity")
        if line.exporter == line.importer:
            problems.append(f"{where}: a line runs between two nations")
        if roles.get(line.resource) not in PAID_ROLES:
            problems.append(f"{where}: {line.resource} is not output, manpower or fuel")


def _check_production(world: WorldFile, problems: list[str]) -> None:
    """The aid findings and the production priority (PRL): only with a map; each form a
    lever of the ``production`` rule name; each figure a quantity; each recipient a polity;
    the priority's choice one its form offers."""
    decl = world.production
    if decl is None:
        return
    if world.map is None:
        problems.append("production: the production keys need a map")
    levers = [lv for c in world.cards for lv in c.levers if lv.resolver == "production"]
    names = {lv.name for lv in levers}
    quantities = {q.key for q in world.quantities}
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    forms: set[str] = set()
    for f in decl.findings:
        where = f"production finding {f.form}"
        if f.form not in names:
            problems.append(f"{where}: no production lever has that name")
        if f.form in forms:
            problems.append(f"{where}: named twice")
        forms.add(f.form)
        for figure in (f.draws_on, *f.shares.values(), *f.eligible.values()):
            if figure not in quantities:
                problems.append(f"{where}: {figure} is not a quantity")
        for nation in (*f.shares, *f.eligible):
            if nation not in polities:
                problems.append(f"{where}: {nation} is not a polity")
    p = decl.priority
    if p is not None:
        where = f"production priority {p.form}"
        if p.form not in names:
            problems.append(f"{where}: no production lever has that name")
        elif not any(
            p.grows_lift_on in s.choices for lv in levers if lv.name == p.form for s in lv.params
        ):
            problems.append(f"{where}: the form offers no choice {p.grows_lift_on}")


def _check_answers(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Every answer names things that exist, sets off on a form someone has, and acts
    by the person's own form or inside their authority."""
    forms: dict[str, list[LeverDecl]] = {}
    for c in world.cards:
        for lv in c.levers:
            forms.setdefault(lv.name, []).append(lv)
    for c in world.cards:
        own = {lv.name: lv for lv in c.levers}
        for a in c.answers:
            where = f"card {c.person}: answer {a.key}"
            if a.aim > len(c.aims):
                problems.append(f"{where}: the card has no aim {a.aim}")
            when, act = a.when, a.act
            _ref(problems, where, when.by, "entity", sections)
            _ref(problems, where, when.party, "entity", sections)
            _ref(problems, where, a.until, "history", sections)
            used = [p for lv in forms.get(when.lever or "", []) for p in lv.params]
            used += [p for p in own[act.lever].params] if act.lever in own else []
            named = set(when.params) | set(act.params)
            if any(sp.kind is ParamKind.ENTITY and sp.name in named for sp in used):
                problems.append(f"{where}: names a person or place by a form's parameter")
            if when.lever is not None:
                found = forms.get(when.lever, [])
                if not found:
                    problems.append(f"{where}: no card has a form {when.lever}")
                for name, values in when.params.items():
                    specs = [p for lv in found for p in lv.params if p.name == name]
                    if found and not specs:
                        problems.append(f"{where}: no form {when.lever} takes {name}")
                    for v in values:
                        if specs and not any(_fits(sp, v, sections) for sp in specs):
                            problems.append(f"{where}: {name} {v} fits no form {when.lever}")
            if act.lever is not None:
                lever = own.get(act.lever)
                if lever is None:
                    problems.append(f"{where}: {c.person} has no form {act.lever}")
                    continue
                if set(act.params) != {p.name for p in lever.params}:
                    problems.append(f"{where}: {act.lever} takes exactly its own parameters")
                for sp in lever.params:
                    given = act.params.get(sp.name)
                    if given is not None and not _fits(sp, given, sections):
                        problems.append(f"{where}: {sp.name} {given} does not fit {act.lever}")
            elif act.effect is not None:
                kind = EffectKind(act.effect.kind)
                domains = [dm for dm in c.authority if kind in dm.effects]
                if not domains:
                    problems.append(f"{where}: {kind.value} is outside {c.person}'s authority")
                for name in ENTITY_FIELDS:
                    ref = getattr(act.effect, name, None)
                    if isinstance(ref, str):
                        _ref(problems, where, ref, "entity", sections)
                force = getattr(act.effect, "force", None)
                if force is not None:
                    _ref(problems, where, force, "feature", sections)
                    if domains and not any(force in dm.forces for dm in domains):
                        problems.append(f"{where}: {force} is not under {c.person}")


def _check_topics(world: WorldFile, problems: list[str]) -> None:
    """A topic names only levers some card has and effect kinds the engine knows."""
    levers = {lv.name for c in world.cards for lv in c.levers}
    kinds = {k.value for k in EffectKind}
    for t in world.topics:
        problems += [f"topic {t.key}: unknown lever {x}" for x in t.levers if x not in levers]
        problems += [f"topic {t.key}: unknown effect kind {x}" for x in t.effects if x not in kinds]


def _topic(t: TopicDecl) -> Topic:
    return Topic(
        key=t.key,
        name=t.name,
        levers=t.levers,
        effects=tuple(EffectKind(x) for x in t.effects),
        words=t.words,
    )


def _placed(world: WorldFile) -> set[str]:
    return {d.key for d in world.entities if d.kind is EntityKind.LOCATION and d.at is not None}


def _check_features(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Places with a position, the right number of them, and sides that can hold forces."""
    for d in world.entities:
        if d.at is not None and d.kind is not EntityKind.LOCATION:
            problems.append(f"entity {d.key}: only a place has a position")
        if d.theatre is not None and d.kind is not EntityKind.LOCATION:
            problems.append(f"entity {d.key}: only a place has a theatre")
    placed = _placed(world)
    bodies = {
        d.key
        for d in world.entities
        if d.kind in (EntityKind.POLITY, EntityKind.ORG, EntityKind.FACTION)
    }
    start = world.start_date
    areas = set(_area_kinds(world)) if Rule.TERRITORIES in world.rules else set()
    for f in world.features:
        where = f"feature {f.key}"
        _ref(problems, where, f.side, "entity", sections)
        if f.side is not None and f.side in sections and f.side not in bodies:
            problems.append(f"{where}: {f.side} is not a polity or body")
        if f.kind in FORCES and f.side is None:
            problems.append(f"{where}: a force belongs to a side")
        domain = _check_piece(world, where, f, problems)
        legs = [(f.as_of or start, f.places), *((leg.since, leg.places) for leg in f.legs)]
        for n, (_, places) in enumerate(legs):
            at = where if n == 0 else f"{where} leg {n}"
            _refs(problems, at, places, "entity", sections)
            for p in places:
                if p in sections and p not in placed and not (n and p in areas):
                    problems.append(f"{at}: {p} is not a place with a position")
            if f.kind in AT_ONE_PLACE and len(places) != 1:
                problems.append(f"{at}: a force is at one place")
            if f.kind not in AT_ONE_PLACE and len(places) < 2:
                problems.append(f"{at}: a {f.kind.value} joins two places or more")
            if domain is not None:
                _check_stands(world, at, domain, places, problems)
        days = [on for on, _ in legs]
        if any(a is not None and b is not None and b <= a for a, b in pairwise(days)):
            problems.append(f"{where}: legs run forward in time")
        _check_takes(world, where, f, problems)
        _check_cited(problems, where, f, sections)


def _check_takes(world: WorldFile, where: str, f: FeatureDecl, problems: list[str]) -> None:
    """A leg's ``takes`` need ``holders`` on, belong to a piece and name territories (HSA
    rule 3)."""
    land = {t.key for t in world.territories}
    for n, leg in enumerate(f.legs, start=1):
        if leg.takes and Rule.HOLDERS not in world.rules:
            problems.append(f"{where} leg {n}: takes needs the holders rule")
        if leg.takes and f.kind is not FeatureKind.PIECE:
            problems.append(f"{where} leg {n}: only a piece's leg takes territories")
        for k in leg.takes:
            if k not in land:
                problems.append(f"{where} leg {n}: takes {k}, which is not a territory")


def _check_piece(
    world: WorldFile, where: str, f: FeatureDecl, problems: list[str]
) -> PieceDomain | None:
    """A piece names one of the world's kinds; a world with kinds has no army, fleet or air feature.
    Returns the piece's domain, or None when it has none to check."""
    declared = {k.key: k for k in world.piece_kinds}
    if f.kind is not FeatureKind.PIECE:
        if f.piece is not None:
            problems.append(f"{where}: only a piece names a piece kind")
        if world.piece_kinds and f.kind in FORCES:
            problems.append(f"{where}: this world's forces are pieces of its own kinds")
        return None
    if f.side is None:
        problems.append(f"{where}: a piece belongs to a side")
    if not world.piece_kinds:
        problems.append(f"{where}: a piece needs the world's piece_kinds")
        return None
    if f.piece is None:
        problems.append(f"{where}: a piece names its kind")
        return None
    kind = declared.get(f.piece)
    if kind is None:
        problems.append(f"{where}: unknown piece kind {f.piece}")
        return None
    return kind.domain


def _area_kinds(world: WorldFile) -> dict[str, tm.TerrainKind]:
    """Each area's kind: land for a territory, sea for a sea zone."""
    return {
        **{t.key: tm.TerrainKind.LAND for t in world.territories},
        **{z.key: tm.TerrainKind.SEA for z in world.sea_zones},
    }


def _check_stands(
    world: WorldFile, where: str, domain: PieceDomain, places: Sequence[str], problems: list[str]
) -> None:
    """A piece stands only in an area its domain can stand in: the area a place lies
    within, or the area itself."""
    areas = _area_kinds(world)
    for p in places:
        area = _stand_area(world, p, domain)
        if area is not None and area in areas and not kinds.stands_on(domain, areas[area]):
            problems.append(f"{where}: a {domain.value} piece cannot stand in {area}")
        elif area is None and Rule.TERRITORIES in world.rules:
            problems.append(f"{where}: {p} lies in no area, and a piece stands in one")


def _stand_area(world: WorldFile, place: str, domain: PieceDomain) -> str | None:
    """The area a piece of ``domain`` stands in at ``place``: the area itself, a sea piece
    at a port the zone the port opens on, else the area the place lies within."""
    if place in _area_kinds(world):
        return place
    decl = next((d for d in world.entities if d.key == place), None)
    if decl is None:
        return None
    if domain is PieceDomain.SEA and decl.port_on is not None:
        return decl.port_on
    return decl.within


def _check_kinds(world: WorldFile, problems: list[str]) -> None:
    """Piece kinds that can step on every terrain of their domain, resources named once,
    and yields of resources the world names (realism only)."""
    resources: set[str] = set()
    for r in world.resources:
        if r.key in resources:
            problems.append(f"resource {r.key}: duplicate key")
        resources.add(r.key)
    for t in world.territories:
        for key in t.yields:
            if key not in resources:
                problems.append(f"territory {t.key}: yields unknown resource {key}")
    if not world.piece_kinds:
        return
    if world.map is None:
        problems.append("piece_kinds: a world with piece kinds needs a map")
        return
    terrain = {t.key: t.kind for t in world.terrain}
    names: set[str] = set()
    for k in world.piece_kinds:
        if k.key in names:
            problems.append(f"piece kind {k.key}: duplicate key")
        names.add(k.key)
    for k in world.piece_kinds:
        where = f"piece kind {k.key}"
        allowed = kinds.steps_on(k.domain)
        for key in terrain:
            if terrain[key] in allowed and key not in k.days_per_step:
                problems.append(f"{where}: no days_per_step for {key}")
        for key in k.days_per_step:
            if key not in terrain:
                problems.append(f"{where}: unknown terrain {key}")
            elif terrain[key] not in allowed:
                problems.append(
                    f"{where}: {key} is {terrain[key].value} terrain, "
                    f"where a {k.domain.value} piece cannot step"
                )
        if k.domain is PieceDomain.AIR and k.range_steps is None:
            problems.append(f"{where}: an air kind needs range_steps")
        if k.domain is not PieceDomain.AIR and k.range_steps is not None:
            problems.append(f"{where}: only an air kind has range_steps")
        for lifted in k.carries:
            if lifted not in names:
                problems.append(f"{where}: carries unknown kind {lifted}")
        _check_figures(world, k, names, problems)


PICTURES = frozenset(p.value for p in Picture)


def _check_figures(
    world: WorldFile, k: PieceKindDecl, names: set[str], problems: list[str]
) -> None:
    """A kind's own figures name what the world has: terrain, kinds or domains on the
    other side, and a picture from the fixed list."""
    where = f"piece kind {k.key}"
    terrain = {t.key for t in world.terrain}
    domains = {d.domain.value for d in world.piece_kinds}
    for key in k.on_terrain:
        if key not in terrain:
            problems.append(f"{where}: on_terrain {key} is no terrain")
    for a in k.against:
        if a.facing not in names and a.facing not in domains:
            problems.append(f"{where}: against {a.facing}, which is no kind or domain of the world")
    if k.picture is not None and k.picture not in PICTURES:
        problems.append(f"{where}: picture {k.picture} is not one of the pictures")
    if k.strike_steps is not None and k.domain is PieceDomain.LAND:
        problems.append(f"{where}: a land kind has no strike_steps")
    if not k.may_attack and not k.holds_ground:
        problems.append(f"{where}: a kind that may not attack holds ground")


def _check_movement(world: WorldFile, where: str, lever: LeverDecl, problems: list[str]) -> None:
    """A movement lever offers forces by key and places with a position by key."""
    params = {p.name: p for p in lever.params}
    forces = {f.key for f in world.features if f.kind in AT_ONE_PLACE}
    places = _placed(world) | ({d.key for d in _area_decls(world)} if world.map else set())
    for name, allowed, what in (("force", forces, "force"), ("to", places, "place")):
        spec = params.get(name)
        if spec is None or spec.kind is not ParamKind.ENUM:
            problems.append(f"{where}: needs an enum parameter {name}")
            continue
        for choice in spec.choices:
            if choice not in allowed:
                problems.append(f"{where}: {choice} is not a {what}")


def _check_war_needs(world: WorldFile, where: str, lever: LeverDecl, problems: list[str]) -> None:
    """A choice that needs a war is one the form offers, and names a nation of the world to
    be at war with (WRL)."""
    problems += [f"{where}: {p}" for p in war_need_problems(lever.params, lever.needs_war)]
    polities = {e.key for e in world.entities if e.kind is EntityKind.POLITY}
    for name, marks in lever.needs_war.items():
        for choice, need in marks.items():
            if need.nation not in polities:
                problems.append(
                    f"{where}: needs_war {name} {choice}: {need.nation} is not a nation"
                )


def _check_cited(problems: list[str], where: str, decl: Cited, sections: Mapping[str, str]) -> None:
    _ref(problems, where, decl.source, "source", sections)


# --- the board (MDL) ------------------------------------------------------------------


def _check_intelligence(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each nation's sources (DET): a polity once, a person per source, a source once, and
    agents in areas of the board."""
    if Rule.REPORTS in world.rules and Rule.TERRITORIES not in world.rules:
        problems.append("rules: reports needs territories")
    if world.intelligence and Rule.REPORTS not in world.rules:
        problems.append("intelligence: needs the reports rule")
    kinds = {d.key: d.kind for d in world.entities}
    areas = {d.key for d in _area_decls(world)}
    seen: set[str] = set()
    for intel in world.intelligence:
        where = f"intelligence {intel.nation}"
        if kinds.get(intel.nation) is not EntityKind.POLITY:
            problems.append(f"{where}: {intel.nation} is not a polity")
        if intel.nation in seen:
            problems.append(f"{where}: declared twice")
        seen.add(intel.nation)
        named = [s.source for s in intel.sources]
        if len(set(named)) != len(named):
            problems.append(f"{where}: one person per source")
        for s in intel.sources:
            if kinds.get(s.person) is not EntityKind.PERSON:
                problems.append(f"{where}: {s.person} is not a person")
        for agent in intel.agents:
            if agent.area not in areas:
                problems.append(f"{where}: agent in {agent.area}, not an area of the board")


_MOVE_FIELDS: dict[MoveKind, tuple[frozenset[str], ...]] = {
    MoveKind.BATTLE: (frozenset({"region"}),),
    MoveKind.HOLDER: (frozenset({"territory"}),),
    MoveKind.FLAG: (frozenset({"quantity"}),),
    MoveKind.LINE: (
        frozenset({"quantity", "line"}),
        frozenset({"nation", "line"}),
        frozenset({"nation", "group", "line"}),
    ),
    MoveKind.AGREEMENT_MADE: (frozenset({"between"}),),
    MoveKind.AGREEMENT_BROKEN: (frozenset({"between"}),),
}
"""The fields each kind of contest move names, for a line one of three sets (CON)."""


def _check_contest_moves(
    world: WorldFile, sections: Mapping[str, str], problems: list[str]
) -> None:
    """Each contest move (CON): toward one of its contest's sides, naming the fields its
    kind names and no other, each a region, territory, quantity, polity or that polity's
    group the world declares; an agreement move names two or more distinct polities, and
    only a line falls. With the rule off they are checked and left out of the game."""
    regions = {r.key for r in world.regions}
    territories = {t.key for t in world.territories}
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    groups_of = {d.nation: {g.key for g in d.groups} for d in world.groups}
    for k in world.contests:
        for i, m in enumerate(k.moves):
            where = f"contest {k.key} move {i}"
            if m.toward not in k.sides:
                problems.append(f"{where}: {m.toward} is not a side of {k.key}")
            given = frozenset(
                name
                for name in ("region", "territory", "quantity", "nation", "group", "line")
                if getattr(m, name) is not None
            ) | ({"between"} if m.between else set())
            if given not in _MOVE_FIELDS[m.kind]:
                problems.append(f"{where}: a {m.kind.value} move names {sorted(given)}")
                continue
            if m.falling and m.kind is not MoveKind.LINE:
                problems.append(f"{where}: only a line move falls")
            if m.region is not None and m.region not in regions:
                problems.append(f"{where}: unknown region {m.region}")
            if m.territory is not None and m.territory not in territories:
                problems.append(f"{where}: unknown territory {m.territory}")
            _ref(problems, where, m.quantity, "quantity", sections)
            for nation in (m.nation, *m.between):
                if nation is not None and nation not in polities:
                    problems.append(f"{where}: {nation} is not a polity")
            if m.between and (len(set(m.between)) != len(m.between) or len(m.between) < 2):
                problems.append(f"{where}: an agreement move names two or more nations, once each")
            if m.group is not None and m.group not in groups_of.get(m.nation or "", set()):
                problems.append(f"{where}: {m.nation} has no group {m.group}")


def _check_groups(world: WorldFile, problems: list[str]) -> None:
    """Each nation's groups (GRP): a polity once, and a chamber's seats within each vote's
    members voting; each theme once, moving only the nation's own groups (FWG). With the
    rule off they are checked and left out of the game."""
    kinds = {d.key: d.kind for d in world.entities}
    seen: set[str] = set()
    for decl in world.groups:
        where = f"groups {decl.nation}"
        if kinds.get(decl.nation) is not EntityKind.POLITY:
            problems.append(f"{where}: {decl.nation} is not a polity")
        if decl.nation in seen:
            problems.append(f"{where}: declared twice")
        seen.add(decl.nation)
        keys = [g.key for g in decl.groups]
        if len(set(keys)) != len(keys):
            problems.append(f"{where}: a group key is given twice")
        for g in decl.groups:
            votes = [*g.vote_default.values(), *(v for m in g.votes.values() for v in m.values())]
            if g.seats is not None and any(v.voting > g.seats for v in votes):
                problems.append(f"{where} {g.key}: more members voting than seats")
        themes = [t.key for t in decl.themes]
        if len(set(themes)) != len(themes):
            problems.append(f"{where}: a theme key is given twice")
        for t in decl.themes:
            problems += [
                f"{where} theme {t.key}: {k} is not a group of {decl.nation}"
                for k in t.moves
                if k not in keys
            ]
        _check_group_acts(world, decl, keys, problems)


def _check_group_acts(
    world: WorldFile, decl: GroupsDecl, keys: list[str], problems: list[str]
) -> None:
    """Each act on a nation's groups (GAC): each verb on a group once, moving only the
    nation's own groups, taken only by offices of that nation."""
    offices = {a.key: a.controller for a in world.assets if a.kind is AssetKind.OFFICE}
    pairs = [(a.group, a.verb) for a in decl.acts]
    if len(set(pairs)) != len(pairs):
        problems.append(f"groups {decl.nation}: a verb on a group is declared twice")
    for a in decl.acts:
        where = f"groups {decl.nation} {a.verb.value} {a.group}"
        problems += [
            f"{where}: {k} is not a group of {decl.nation}" for k in a.moves if k not in keys
        ]
        for post in a.posts:
            if post not in offices:
                problems.append(f"{where}: {post} is not an office")
            elif _polity_key(world, offices[post]) != decl.nation:
                problems.append(f"{where}: {post} is not its office")


def _check_happenings(world: WorldFile, problems: list[str]) -> None:
    """Each kind of happening classed once (HCL). With the rule off they are checked and
    left out of the game."""
    seen: set[str] = set()
    for c in world.happenings:
        if c.kind in seen:
            problems.append(f"happenings: {c.kind} is classed twice")
        seen.add(c.kind)


def _check_places(world: WorldFile, problems: list[str]) -> None:
    """Each place with political weight (PLW): a territory weighed once for a polity, moving
    only that polity's own groups; a group's ``moved_by`` names no place kind, whose
    amounts the places give. ``places`` needs groups and holders. With the rule off they
    are checked and left out of the game."""
    from revisionist.core.realism.groups import Happening

    if Rule.PLACES in world.rules:
        problems += [
            f"rules: places needs {r.value}"
            for r in (Rule.GROUPS, Rule.HOLDERS)
            if r not in world.rules
        ]
    kinds = {d.key: d.kind for d in world.entities}
    land = {t.key for t in world.territories}
    groups_of = {d.nation: {g.key for g in d.groups} for d in world.groups}
    seen: set[tuple[str, str]] = set()
    for place in world.places:
        where = f"places {place.territory}"
        if place.territory not in land:
            problems.append(f"{where}: not a territory")
        if kinds.get(place.nation) is not EntityKind.POLITY:
            problems.append(f"{where}: {place.nation} is not a polity")
        if (place.territory, place.nation) in seen:
            problems.append(f"{where}: weighted twice for {place.nation}")
        seen.add((place.territory, place.nation))
        problems += [
            f"{where}: {k} is not a group of {place.nation}"
            for k in place.moves
            if k not in groups_of.get(place.nation, ())
        ]
    placed = {Happening.PLACE_LOST, Happening.PLACE_ABANDONED, Happening.PLACE_RETAKEN}
    for decl in world.groups:
        for g in decl.groups:
            problems += [
                f"groups {decl.nation} {g.key}: {k} is moved by places, not moved_by"
                for k in g.moved_by
                if k in placed
            ]


def _check_elections(world: WorldFile, problems: list[str]) -> None:
    """Each election (ELE): a polity's chambers that have blocs with seats, a day after the
    start, and a post that is an office (resting on nothing, its holder is never removed);
    the chambers are read with the rule on, as a world with it off may list no groups.
    ``elections`` needs groups. With the rule off they are checked and left out of the
    game."""
    if Rule.ELECTIONS in world.rules and Rule.GROUPS not in world.rules:
        problems.append("rules: elections needs groups")
    kinds = {d.key: d.kind for d in world.entities}
    offices = {a.key: a for a in world.assets if a.kind is AssetKind.OFFICE}
    chambers = {d.nation: {g.chamber for g in d.groups if g.seats} for d in world.groups}
    for e in world.elections:
        where = f"elections {e.nation} {e.day.isoformat()}"
        if kinds.get(e.nation) is not EntityKind.POLITY:
            problems.append(f"{where}: {e.nation} is not a polity")
        problems += [
            f"{where}: {e.nation} has no chamber {c}"
            for c in e.chambers
            if Rule.ELECTIONS in world.rules and c not in chambers.get(e.nation, ())
        ]
        if world.start_date is not None and e.day <= world.start_date:
            problems.append(f"{where}: the day is not after the start date")
        if e.post is None:
            continue
        post = offices.get(e.post)
        if post is None:
            problems.append(f"{where}: {e.post} is not an office")
        if Rule.ELECTIONS in world.rules and Rule.OFFICE not in world.rules:
            problems.append(f"{where}: a post needs the office rule")


def _check_prices(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each bloc's prices (PRC): a key once per bloc; a condition of bounded size that
    names what the world declares, a group by its nation's own key, and holds at least one
    check an act changes. With the rule off they are checked and left out of the game."""
    from revisionist.core.realism.offers import acted_on

    groups_of = {d.nation: {g.key for g in d.groups} for d in world.groups}
    for decl in world.groups:
        for g in decl.groups:
            keys = [p.key for p in g.prices]
            if len(set(keys)) != len(keys):
                problems.append(f"groups {decl.nation} {g.key}: a price key is given twice")
            for price in g.prices:
                at = f"groups {decl.nation} {g.key} price {price.key}"
                if depth(price.condition) > MAX_DEPTH or len(leaves(price.condition)) > MAX_PARTS:
                    problems.append(f"{at}: condition too large")
                if not acted_on(price):
                    problems.append(f"{at}: its condition holds nothing an act changes")
                for leaf in leaves(price.condition):
                    for name, section in _CONDITION_REFS.items():
                        _ref(problems, at, getattr(leaf, name, None), section, sections)
                    _refs(problems, at, getattr(leaf, "between", ()), "entity", sections)
                    if isinstance(leaf, SupportAt) and leaf.group not in groups_of.get(
                        leaf.nation, ()
                    ):
                        problems.append(f"{at}: {leaf.nation} has no group {leaf.group}")


def _groups(world: WorldFile, ids: Mapping[str, str]) -> ev.GroupsDeclared:
    from revisionist.core.realism import groups

    def bound(g: groups.Group) -> groups.Group:
        if not g.prices:
            return g
        if Rule.OFFERS not in world.rules:
            return g.model_copy(update={"prices": ()})
        prices = tuple(
            p.model_copy(update={"condition": _bind(p.condition, ids)}) for p in g.prices
        )
        return g.model_copy(update={"prices": prices})

    return ev.GroupsDeclared(
        nations=tuple(
            groups.NationGroups(
                nation=EntityId(ids[d.nation]),
                groups=tuple(bound(g) for g in d.groups),
                themes=d.themes,
                acts=tuple(
                    a.model_copy(update={"posts": tuple(ids[k] for k in a.posts)}) for a in d.acts
                )
                if Rule.GROUP_ACTIONS in world.rules
                else (),
            )
            for d in world.groups
        ),
        classes=world.happenings if Rule.CLASSES in world.rules else (),
        places=tuple(
            groups.Place(
                territory=EntityId(ids[p.territory]), nation=EntityId(ids[p.nation]), moves=p.moves
            )
            for p in world.places
        )
        if Rule.PLACES in world.rules
        else (),
        elections=tuple(
            groups.Election(
                nation=EntityId(ids[e.nation]),
                chambers=e.chambers,
                day=e.day,
                post=AssetId(ids[e.post]) if e.post is not None else None,
            )
            for e in world.elections
        )
        if Rule.ELECTIONS in world.rules
        else (),
    )


def _intelligence(world: WorldFile, ids: Mapping[str, str]) -> ev.IntelligenceDeclared:
    from revisionist.core.realism import detect

    return ev.IntelligenceDeclared(
        nations=tuple(
            detect.Intelligence(
                nation=EntityId(ids[d.nation]),
                sources=tuple(
                    detect.Informant(
                        source=s.source,
                        person=EntityId(ids[s.person]),
                        channel=s.channel,
                        rank=n + 1,
                        skew=s.skew,
                    )
                    for n, s in enumerate(d.sources)
                ),
                codebreaking=d.codebreaking,
                agents=tuple(
                    detect.Agent(area=EntityId(ids[a.area]), until=a.until) for a in d.agents
                ),
            )
            for d in world.intelligence
        )
    )


def _area_decls(world: WorldFile) -> list[TerritoryDecl | SeaZoneDecl]:
    """Every territory, then every sea zone."""
    return [*world.territories, *world.sea_zones]


def _registered() -> frozenset[str]:
    """The rule names for forms that have a function on the order path. A name is added
    for forms (``RESOLVER_KEYS``) before the item that registers its function merges; a
    world naming it before then is refused, so no order reaches a name with no rule."""
    from revisionist.core.realism.resolvers import ON_ORDER

    return frozenset(ON_ORDER)


def _check_board(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """The map, its regions, terrain, areas and adjacency (realism only)."""
    areas = {d.key for d in _area_decls(world)}
    if Rule.TERRITORIES in world.rules and world.map is None:
        problems.append("rules: territories needs a map")
    if Rule.HOLDERS in world.rules and Rule.TERRITORIES not in world.rules:
        problems.append("rules: holders needs territories")
    if Rule.ECONOMY in world.rules and Rule.HOLDERS not in world.rules:
        problems.append("rules: economy needs holders")
    if Rule.FUEL in world.rules and Rule.ECONOMY not in world.rules:
        problems.append("rules: fuel needs economy")
    if Rule.BATTLES in world.rules and Rule.TERRITORIES in world.rules:
        fights = {
            k.key for k in world.piece_kinds if k.domain in (PieceDomain.LAND, PieceDomain.SEA)
        }
        problems.extend(
            f"feature {d.key}: a piece that fights starts at strength 1 or more"
            for d in world.features
            if d.kind is FeatureKind.PIECE and d.piece in fights and d.tier < 1
        )
    if world.map is None:
        if areas or world.adjacency or world.regions or world.terrain:
            problems.append("map: the world has areas but no map")
        for e in world.entities:
            if e.port_on is not None or e.base is not None:
                problems.append(f"entity {e.key}: a port or a base needs a map")
            if e.capital is not None:
                problems.append(f"entity {e.key}: a capital needs a map")
        return
    _check_map_file(world, problems)
    _check_sites(world, problems)
    regions = _check_regions(world, problems)
    terrain: dict[str, tm.TerrainKind] = {}
    for td in world.terrain:
        if td.key in terrain:
            problems.append(f"terrain {td.key}: duplicate key")
        else:
            terrain[td.key] = td.kind
    for decl in _area_decls(world):
        land = isinstance(decl, TerritoryDecl)
        where = f"territory {decl.key}" if land else f"sea zone {decl.key}"
        want = tm.TerrainKind.LAND if land else tm.TerrainKind.SEA
        if decl.region not in regions:
            problems.append(f"{where}: unknown region {decl.region}")
        kind = terrain.get(decl.terrain)
        if kind is None:
            problems.append(f"{where}: unknown terrain {decl.terrain}")
        elif kind is not want:
            problems.append(f"{where}: {decl.terrain} is {kind} terrain, not {want}")
    kinds = {d.key: d.kind for d in world.entities}
    within = {d.key: d.within for d in world.entities}
    for t in world.territories:
        where = f"territory {t.key}"
        if t.holder is not None:
            if t.holder not in kinds:
                problems.append(f"{where}: unknown entity {t.holder}")
            elif kinds[t.holder] is not EntityKind.POLITY:
                problems.append(f"{where}: holder {t.holder} is not a polity")
        _check_cited(problems, where, t, sections)
        for site in t.sites:
            if site not in kinds:
                problems.append(f"{where}: unknown entity {site}")
            elif kinds[site] is not EntityKind.LOCATION:
                problems.append(f"{where}: site {site} is not a place")
            elif within[site] is not None and within[site] != t.key:
                problems.append(f"{where}: site {site} is within {within[site]}")
    for e in world.entities:
        if e.within is None:
            continue
        where = f"entity {e.key}"
        if e.kind is not EntityKind.LOCATION:
            problems.append(f"{where}: only a place lies within an area")
        elif e.within in areas:
            continue
        elif e.within in sections:
            problems.append(f"{where}: within {e.within}, which is not an area")
        else:
            problems.append(f"{where}: within unknown area {e.within}")
    _check_adjacency(world, areas, sections, problems)
    if Rule.WEATHER in world.rules:
        _check_weather(world, problems)
    box = world.map.box
    if world.map.coords == "flat" and box is not None:
        west, south, east, north = box
        for d in world.entities:
            if d.at is not None and not (west <= d.at[1] <= east and south <= d.at[0] <= north):
                problems.append(
                    f"entity {d.key}: at [{d.at[0]:g}, {d.at[1]:g}] is outside the map's box"
                )


def _check_sites(world: WorldFile, problems: list[str]) -> None:
    """Ports open on a sea zone their territory borders, bases serve polities from a place
    in an area, and a lift pool is a quantity of a polity (ADJ); a capital is a place in a
    territory, or the territory, of a polity (THL)."""
    areas = _area_kinds(world)
    kinds_of = {d.key: d.kind for d in world.entities}
    quantities = {q.key for q in world.quantities}
    links = {
        frozenset((e.a, e.b) if isinstance(e, LinkDecl) else (e[0], e[1])) for e in world.adjacency
    }
    for e in world.entities:
        where = f"entity {e.key}"
        if e.port_on is not None:
            if e.kind is not EntityKind.LOCATION:
                problems.append(f"{where}: only a place is a port")
            elif areas.get(e.port_on) is not tm.TerrainKind.SEA:
                problems.append(f"{where}: port_on {e.port_on} is not a sea zone")
            elif e.within is None or areas.get(e.within) is not tm.TerrainKind.LAND:
                problems.append(f"{where}: a port lies within a territory")
            elif frozenset((e.within, e.port_on)) not in links:
                problems.append(f"{where}: {e.within} does not border {e.port_on}")
        if e.base is not None:
            if e.kind is not EntityKind.LOCATION or e.within is None:
                problems.append(f"{where}: a base is a place within an area")
            for side in e.base.sides:
                if kinds_of.get(side) is not EntityKind.POLITY:
                    problems.append(f"{where}: base side {side} is not a polity")
            if len(set(e.base.domains)) != len(e.base.domains):
                problems.append(f"{where}: a base names a domain twice")
        if e.lift_pool is not None:
            if e.kind is not EntityKind.POLITY:
                problems.append(f"{where}: only a polity has a lift pool")
            elif e.lift_pool not in quantities:
                problems.append(f"{where}: lift_pool {e.lift_pool} is not a quantity")
        if e.capital is not None:
            site = next((d for d in world.entities if d.key == e.capital), None)
            if e.kind is not EntityKind.POLITY:
                problems.append(f"{where}: only a polity has a capital")
            elif areas.get(e.capital) is tm.TerrainKind.LAND:
                pass
            elif site is None or site.kind is not EntityKind.LOCATION:
                problems.append(f"{where}: capital {e.capital} is not a place")
            elif site.within is None or areas.get(site.within) is not tm.TerrainKind.LAND:
                problems.append(f"{where}: capital {e.capital} lies within no territory")


def _check_map_file(world: WorldFile, problems: list[str]) -> None:
    """The map file the world names: found, the same bytes, the same areas."""
    ref = world.map
    assert ref is not None
    if ref.coords == "flat" and ref.box is None:
        problems.append("map: a flat map needs a box")
    if ref.box is not None and not (ref.box[0] < ref.box[2] and ref.box[1] < ref.box[3]):
        problems.append("map: box has west >= east or south >= north")
    data = world.map_data
    if data is None:
        problems.append(f"map: the map file {ref.file} is not found")
        return
    sha = tm.file_hash(data)
    if sha != ref.sha256:
        problems.append(f"map: the world names {ref.sha256}, but {ref.file} hashes to {sha}")
    found = tm.file_keys(data)
    if found is None:
        problems.append(f"map: {ref.file} is not a map file")
        return
    in_file, districts = found
    in_world = {d.key for d in _area_decls(world)}
    for key in sorted(in_file - in_world):
        problems.append(f"map: area {key} is in the map file but not in the world")
    for key in sorted(in_world - in_file):
        problems.append(f"map: area {key} is in the world but not in the map file")
    for d in world.territories:
        for district in d.districts:
            if district not in districts:
                problems.append(f"territory {d.key}: district {district} is not in the map file")


def _check_weather(world: WorldFile, problems: list[str]) -> None:
    """The weather (KWX): every area's region reaches a row, a row names every month and
    a kind of weather the world names, and a kind of weather names only kinds or domains
    of piece and terrain the world has. With the rule off the weather is not read, so it
    is not checked either."""
    decl = world.weather
    if decl is None:
        return
    parent = {r.key: r.parent for r in world.regions}
    terrain = {t.key for t in world.terrain}
    pieces = {k.key for k in world.piece_kinds} | {k.domain.value for k in world.piece_kinds}
    named: set[str] = set()
    for k in decl.kinds:
        where = f"weather {k.key}"
        if k.key in named:
            problems.append(f"{where}: duplicate key")
        named.add(k.key)
        for names in (
            *(s.pieces for s in k.slows),
            *(f.pieces for f in k.figures),
            *(c.pieces for c in k.closes),
        ):
            problems.extend(
                f"{where}: {p}, which is no kind or domain of the world"
                for p in names
                if p not in pieces
            )
        for keys in (*(s.terrain for s in k.slows), *(c.terrain for c in k.closes)):
            problems.extend(f"{where}: unknown terrain {t}" for t in keys if t not in terrain)
    for region, row in decl.regions.items():
        if region not in parent:
            problems.append(f"weather: unknown region {region}")
        problems.extend(
            f"weather: region {region} leaves out {m}" for m in wx.MONTHS if m not in row
        )
        problems.extend(
            f"weather: region {region} names {key} in {m}, which is no kind of weather"
            for m, key in row.items()
            if key not in named
        )
    for region in sorted({d.region for d in _area_decls(world)} & set(parent)):
        at: str | None = region
        seen: set[str] = set()
        while at is not None and at not in decl.regions and at not in seen:
            seen.add(at)
            at = parent.get(at)
        if at is None or at not in decl.regions:
            problems.append(f"weather: no row for region {region} or a region it lies in")


def _weather(world: WorldFile) -> wx.Weather | None:
    """The weather as the board holds it, with ``weather`` on; None with it off."""
    decl = world.weather
    if decl is None or Rule.WEATHER not in world.rules:
        return None
    return wx.Weather(
        kinds={
            k.key: wx.WeatherKind(
                key=k.key,
                name=k.name,
                slows=k.slows,
                figures=k.figures,
                grounds_air=k.grounds_air,
                closes=k.closes,
            )
            for k in decl.kinds
        },
        regions={r: tuple(row[m] for m in wx.MONTHS) for r, row in decl.regions.items()},
    )


def _check_regions(world: WorldFile, problems: list[str]) -> set[str]:
    """The region tree: known parents and no cycle. Returns the region keys."""
    parent: dict[str, str | None] = {}
    for r in world.regions:
        if r.key in parent:
            problems.append(f"region {r.key}: duplicate key")
        else:
            parent[r.key] = r.parent
    for key, up in parent.items():
        if up is not None and up not in parent:
            problems.append(f"region {key}: unknown region {up}")
    for key in parent:
        seen, at = set(), parent[key]
        while at is not None and at in parent and at not in seen:
            if at == key:
                problems.append(f"region {key}: its parents lead back to it")
                break
            seen.add(at)
            at = parent[at]
    return set(parent)


def _check_adjacency(
    world: WorldFile, areas: set[str], sections: Mapping[str, str], problems: list[str]
) -> None:
    seen: set[frozenset[str]] = set()
    for entry in world.adjacency:
        a, b = (entry.a, entry.b) if isinstance(entry, LinkDecl) else entry
        where = f"adjacency {a}-{b}"
        bad = False
        for key in (a, b):
            if key in areas:
                continue
            bad = True
            if key in sections:
                problems.append(f"{where}: {key} is not an area")
            else:
                problems.append(f"{where}: unknown area {key}")
        if a == b:
            problems.append(f"{where}: links an area to itself")
        elif not bad and frozenset((a, b)) in seen:
            problems.append(f"{where}: listed twice")
        seen.add(frozenset((a, b)))


def _check_roster(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    people = {d.key for d in world.entities if d.kind is EntityKind.PERSON}
    held_by = {d.key: d.controller for d in world.assets}
    seen: set[str] = set()
    for c in world.roster:
        where = f"character {c.entity}"
        _ref(problems, where, c.entity, "entity", sections)
        if c.entity in sections and c.entity not in people:
            problems.append(f"{where}: not a person")
        if c.entity in seen:
            problems.append(f"{where}: listed twice")
        seen.add(c.entity)
        for m in c.means:
            _ref(problems, where, m, "asset", sections)
            if m in held_by and held_by[m] != c.entity:
                problems.append(f"{where}: does not control {m}")


def _check_entities(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    for d in world.entities:
        where = f"entity {d.key}"
        _ref(problems, where, d.parent, "entity", sections)
        _ref(problems, where, d.location, "entity", sections)
        if d.within is not None and world.map is None:
            problems.append(f"{where}: within {d.within}, but the world has no map")


def _check_assets(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    for d in world.assets:
        where = f"asset {d.key}"
        _ref(problems, where, d.controller, "entity", sections)
        _ref(problems, where, d.location, "entity", sections)
        _check_scope(problems, where, d.scope, sections)


def _check_relationships(
    world: WorldFile, sections: Mapping[str, str], problems: list[str]
) -> None:
    for d in world.relationships:
        where = f"relationship {d.key}"
        _ref(problems, where, d.a, "entity", sections)
        _ref(problems, where, d.b, "entity", sections)
        _check_scope(problems, where, d.scope, sections)


def _check_meters(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    for d in world.meters:
        where = f"meter {d.key}"
        _ref(problems, where, d.owner, "entity", sections)
        _check_scope(problems, where, d.scope, sections)
        if d.lo >= d.hi or not d.lo <= d.value <= d.hi:
            problems.append(f"{where}: out of range")


def _check_clocks(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    for d in world.clocks:
        where = f"clock {d.key}"
        _ref(problems, where, d.owner, "seat", sections)
        _ref(problems, where, d.target, "entity", sections)
        _check_scope(problems, where, d.scope, sections)
        if d.segments_filled > d.segments_total:
            problems.append(f"{where}: overfilled")


def _check_facts(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    canaries: set[str] = set()
    for d in world.facts:
        where = f"fact {d.key}"
        _ref(problems, where, d.subject, "entity", sections)
        _check_scope(problems, where, d.scope, sections)
        if d.canary is not None:
            if d.canary in canaries:
                problems.append(f"{where}: duplicate canary")
            canaries.add(d.canary)


def _check_commitments(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    for d in world.commitments:
        where = f"commitment {d.key}"
        _refs(problems, where, d.parties, "entity", sections)
        for clause in d.clauses:
            _check_clause(problems, where, clause, sections)
        _check_scope(problems, where, d.scope, sections)


def _check_clause(
    problems: list[str], where: str, clause: ClauseDecl, sections: Mapping[str, str]
) -> None:
    _ref(problems, where, clause.party, "entity", sections)
    _ref(problems, where, clause.beneficiary, "entity", sections)
    _ref(problems, where, clause.asset, "asset", sections)


def _check_seats(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    entity_kinds = {d.key: d.kind for d in world.entities}
    human = [d.key for d in world.seats if d.controller is Controller.HUMAN]
    if len(human) > world.settings.max_human_seats:
        problems.append(f"seat {human[-1]}: too many human seats")
    for d in world.seats:
        where = f"seat {d.key}"
        _ref(problems, where, d.embodies, "entity", sections)
        _refs(problems, where, d.objectives, "clock", sections)
        if d.agent is not None:
            _ref(problems, where, d.agent.entity, "entity", sections)
            if entity_kinds.get(d.agent.entity, EntityKind.PERSON) is not EntityKind.PERSON:
                problems.append(f"{where}: agent must be a person")


_CONDITION_REFS = {
    "holder": "entity",
    "office": "asset",
    "asset": "asset",
    "entity": "entity",
    "meter": "meter",
    "commitment": "commitment",
    "relationship": "relationship",
    "person": "entity",
    "quantity": "quantity",
    "area": "entity",
    "nation": "entity",
    "contest": "contest",
    "side": "entity",
    "a": "entity",
    "b": "entity",
}
"""Which section each reference field of a win condition names. An agreement's
``between`` names entities too."""


def _check_posts(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``posts`` on (PPP): a card's post is an office asset its person controls, and
    no two cards name one post. With it off, a card's post is not read, nor an office's
    ladder or movers (LDR), so one world serves both."""
    if Rule.POSTS not in world.rules:
        return
    held = {d.key: d for d in world.assets}
    named: set[str] = set()
    for c in world.cards:
        if c.post is None:
            continue
        where = f"card {c.person}"
        _ref(problems, f"{where}: post", c.post, "asset", sections)
        office = held.get(c.post)
        if office is None:
            continue
        if office.kind is not AssetKind.OFFICE:
            problems.append(f"{where}: post {c.post} is not an office")
        elif office.controller != c.person:
            problems.append(f"{where}: does not hold {c.post}")
        if c.post in named:
            problems.append(f"{where}: post {c.post} is another card's post")
        named.add(c.post)
    for a in world.assets:  # LDR: a ladder and its movers are offices, on an office
        if not (a.ladder or a.moved_by):
            continue
        where = f"asset {a.key}"
        if a.kind is not AssetKind.OFFICE:
            problems.append(f"{where}: only an office has a ladder or moved_by")
        for field, keys in (("ladder", a.ladder), ("moved_by", a.moved_by)):
            for k in keys:
                _ref(problems, f"{where}: {field}", k, "asset", sections)
                other = held.get(k)
                if other is not None and other.kind is not AssetKind.OFFICE:
                    problems.append(f"{where}: {field} {k} is not an office")
        if a.key in a.ladder or len(set(a.ladder)) < len(a.ladder):
            problems.append(f"{where}: ladder repeats a post")
        if a.key in a.moved_by:
            problems.append(f"{where}: a post may not move itself")
    below = {a.key: a.ladder for a in world.assets if a.ladder}
    for start in below:  # a ladder that leads back to its post loops
        seen, todo = set(), list(below[start])
        while todo:
            k = todo.pop()
            if k == start:
                problems.append(f"asset {start}: ladder loops back to it")
                break
            if k not in seen:
                seen.add(k)
                todo.extend(below.get(k, ()))


def _check_defiance(world: WorldFile, problems: list[str]) -> None:
    """With ``defiance`` on (DFY): it needs ``posts`` and ``locks``, and only an office
    names acts without leave. With it off, no asset's list is read."""
    if Rule.DEFIANCE not in world.rules:
        return
    for rule in (Rule.POSTS, Rule.LOCKS):
        if rule not in world.rules:
            problems.append(f"rules: defiance needs the {rule.value} rule")
    for a in world.assets:
        if a.without_leave and a.kind is not AssetKind.OFFICE:
            problems.append(f"asset {a.key}: only an office names acts without leave")


GOVERNMENT_NEEDS: Mapping[Rule, tuple[Rule, ...]] = {
    Rule.OFFICE_REMITS: (Rule.POSTS,),
    Rule.POLITICAL_ACTIONS: (),
    Rule.POLITICAL_ROUNDS: (Rule.POLITICAL_ACTIONS,),
    Rule.POLITICAL_PROGRAMS: (Rule.POLITICAL_ACTIONS,),
    Rule.ARRANGEMENTS: (Rule.POLITICAL_ROUNDS,),
    Rule.DELEGATIONS: (Rule.ARRANGEMENTS,),
    Rule.GROUP_ACTIONS: (Rule.POLITICAL_ROUNDS, Rule.GROUPS),
    Rule.PUBLICATION: (Rule.ARRANGEMENTS,),
    Rule.SERVICE_BUDGETS: (Rule.POLITICAL_ROUNDS, Rule.ECONOMY),
    Rule.SERVICE_RAISING: (Rule.SERVICE_BUDGETS, Rule.RAISING, Rule.COMMAND, Rule.POSTS),
    Rule.FORCE_LOANS: (Rule.SERVICE_RAISING, Rule.ARRANGEMENTS),
    Rule.POLITICAL_OPPOSITION: (Rule.POLITICAL_PROGRAMS, Rule.POLITICAL_ROUNDS, Rule.GROUP_ACTIONS),
    Rule.CABINET_COMMAND: (Rule.POLITICAL_PROGRAMS, Rule.POLITICAL_ROUNDS, Rule.SERVICE_RAISING),
    Rule.CABINET_CRISIS: (Rule.POLITICAL_PROGRAMS, Rule.POLITICAL_ROUNDS, Rule.ARRANGEMENTS),
    Rule.WAKE_NARRATIVE: (Rule.OFFICE_REMITS,),
    Rule.SEASON_CARRY: (Rule.OFFICE_REMITS,),
}
"""The government table's switches and the rules each rests on, one step down; each of
those is checked in turn, so a switch needs the whole chain under it."""

ANSWERED = frozenset({Rule.POLITICAL_OPPOSITION, Rule.CABINET_COMMAND})
"""The switches that also need the answers written on the world's cards."""


def _check_government(world: WorldFile, problems: list[str]) -> None:
    """A government switch is refused at compilation without every rule it rests on, so a
    game never starts on a combination that would fail when a later rule first reads it."""
    for rule, needs in GOVERNMENT_NEEDS.items():
        if rule not in world.rules:
            continue
        problems.extend(
            f"rules: {rule.value} needs {n.value}" for n in needs if n not in world.rules
        )
        if rule in ANSWERED and not any(c.answers for c in world.cards):
            problems.append(f"rules: {rule.value} needs a card with answers")


def _check_remits(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``office_remits`` on (VSC): a remit is an office's, once, and a grant lends
    a person only what the remit holds. With it off a remit is refused."""
    if not world.remits:
        return
    if Rule.OFFICE_REMITS not in world.rules:
        problems.append("rules: remits need office_remits")
    offices = {a.key for a in world.assets if a.kind is AssetKind.OFFICE}
    seen: set[str] = set()
    for r in world.remits:
        where = f"remit {r.post}"
        if r.post in seen:
            problems.append(f"{where}: named twice")
        seen.add(r.post)
        _ref(problems, where, r.post, "asset", sections)
        if r.post in sections and r.post not in offices:
            problems.append(f"{where}: {r.post} is not an office")
        try:
            _remit(r, {k: k for k in sections})
        except ValueError as e:
            problems.append(f"{where}: {e}")
        for g in r.grants:
            _ref(problems, f"{where}: grant {g.key} to", g.to, "entity", sections)


def _check_programs(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``political_programs`` on (PMG): a program is a polity's, named once, each
    measure once, its condition reading outcomes the world declares and never who acted.
    With it off a program is refused."""
    if not world.programs:
        return
    if Rule.POLITICAL_PROGRAMS not in world.rules:
        problems.append("rules: programs need political_programs")
    polities = {e.key for e in world.entities if e.kind is EntityKind.POLITY}
    groups_of = {d.nation: {g.key for g in d.groups} for d in world.groups}
    seen: set[str] = set()
    for p in world.programs:
        where = f"program {p.key}"
        if p.key in seen:
            problems.append(f"{where}: named twice")
        seen.add(p.key)
        _ref(problems, where, p.nation, "entity", sections)
        if p.nation in sections and p.nation not in polities:
            problems.append(f"{where}: {p.nation} is not a polity")
        measures = [m.key for m in p.measures]
        if len(set(measures)) != len(measures):
            problems.append(f"{where}: a measure is named twice")
        for m in p.measures:
            at = f"{where} measure {m.key}"
            _check_condition(m.outcome_condition, at, sections, groups_of, problems)
            if any(isinstance(leaf, UNCOUNTED) for leaf in leaves(m.outcome_condition)):
                problems.append(f"{at}: a measure reads outcomes, not who acted")


def _check_questions(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``political_rounds`` on (QDY): a question is a polity's, named once, managed
    and decided by its own people, one person deciding alone, held back no earlier than
    it is due, and, raised at the start, due no sooner than its notice. With it off a
    question is refused."""
    if not world.questions:
        return
    if Rule.POLITICAL_ROUNDS not in world.rules:
        problems.append("rules: questions need political_rounds")
    seen: set[str] = set()
    for q in world.questions:
        where = f"question {q.key}"
        if q.key in seen:
            problems.append(f"{where}: named twice")
        seen.add(q.key)
        _ref(problems, where, q.nation, "entity", sections)
        if q.nation in sections and _polity_key(world, q.nation) != q.nation:
            problems.append(f"{where}: {q.nation} is not a polity")
        _refs(problems, where, [*q.managers, *q.deciders], "entity", sections)
        for person in dict.fromkeys([*q.managers, *q.deciders]):
            if person in sections and _polity_key(world, person) != q.nation:
                problems.append(f"{where}: {person} is not of its nation")
        if q.way is QuestionWay.PERSON and len(set(q.deciders)) != 1:
            problems.append(f"{where}: one person decides it alone")
        if q.hold_until < q.due:
            problems.append(f"{where}: held back to before it is due")
        start = world.start_date
        if q.raised and start is None:
            problems.append(f"{where}: raised at the start, so the world needs a start_date")
        if q.raised and start is not None and q.due < start + timedelta(days=q.notice_days):
            problems.append(f"{where}: due before its notice runs")


def _check_opposition(world: WorldFile, problems: list[str]) -> None:
    """With ``political_opposition`` on (OPM): at most ``opposition.MOST`` opponents, each
    a person nobody need play, each move on a question of the opponent's own nation that
    the opponent manages, so the grammar can let it be taken. With it off an opposition is
    checked and left out of the game. With no opponent the switch moves nobody."""
    held = [c for c in world.cards if c.opposition is not None]
    if len(held) > opposition.MOST:
        problems.append(f"opposition: at most {opposition.MOST} opponents")
    questions = {q.key: q for q in world.questions}
    for c in held:
        assert c.opposition is not None
        for m in c.opposition.moves:
            where = f"card {c.person}: opposition {m.verb.value} {m.question}"
            q = questions.get(m.question)
            if q is None:
                problems.append(f"{where}: no such question")
            elif c.person not in q.managers:
                problems.append(f"{where}: {c.person} does not manage it")


def _check_budgets(world: WorldFile, problems: list[str]) -> None:
    """With ``service_budgets`` on (BGT): a budget is a polity's, once, naming only its own
    offices; its split falls due a wake after the requests; its first split gives out at
    most the whole; each service and each rank's floor is named once. With it off a
    budget is refused."""
    if not world.budgets:
        return
    if Rule.SERVICE_BUDGETS not in world.rules:
        problems.append("rules: budgets need the service_budgets rule")
    offices = {a.key: a.controller for a in world.assets if a.kind is AssetKind.OFFICE}
    nations: set[str] = set()
    for b in world.budgets:
        where = f"budget {b.nation}"
        if b.nation in nations:
            problems.append(f"{where}: named twice")
        nations.add(b.nation)
        if _polity_key(world, b.nation) != b.nation:
            problems.append(f"{where}: {b.nation} is not a polity")
        if b.split_day - b.request_day < MIN_GAP_DAYS:
            problems.append(
                f"{where}: the split falls due {MIN_GAP_DAYS} days or more after the requests"
            )
        if round(sum(s.share for s in b.services), 6) > 1:
            problems.append(f"{where}: the first split gives out more than the whole")
        keys = [s.key for s in b.services]
        if len(set(keys)) != len(keys):
            problems.append(f"{where}: a service is named twice")
        named = [b.splitter]
        for s in b.services:
            ranks = [f.rank for f in s.floors]
            if len(set(ranks)) != len(ranks):
                problems.append(f"{where}: {s.key} names a rank's floor twice")
            named.extend([s.office, *s.members])
        for post in dict.fromkeys(named):
            if post not in offices:
                problems.append(f"{where}: {post} is not an office")
            elif _polity_key(world, offices[post]) != b.nation:
                problems.append(f"{where}: {post} is not its office")


def _check_raisings(world: WorldFile, problems: list[str]) -> None:
    """With ``service_raising`` on (RAI): a raising plan is a budgeted nation's, once,
    its small line under its largest; a kind's services are services of a budget. With
    it off neither is accepted."""
    eligible = [k for k in world.piece_kinds if k.eligible_services]
    if not world.raisings and not eligible:
        return
    if Rule.SERVICE_RAISING not in world.rules:
        problems.append("rules: raising plans and services that raise need service_raising")
    budgeted = {b.nation for b in world.budgets}
    services = {s.key for b in world.budgets for s in b.services}
    nations: set[str] = set()
    for r in world.raisings:
        where = f"raising plan {r.nation}"
        if r.nation in nations:
            problems.append(f"{where}: named twice")
        nations.add(r.nation)
        if r.nation not in budgeted:
            problems.append(f"{where}: {r.nation} has no budget")
        low, big = r.small, r.largest
        if low.output > big.output or low.manpower > big.manpower or low.lead_days > big.lead_days:
            problems.append(f"{where}: its small line passes its largest")
    for k in eligible:
        for key in k.eligible_services:
            if key not in services:
                problems.append(f"piece kind {k.key}: {key} is no budget's service")
        if k.cost is None or k.raised_at is None:
            problems.append(
                f"piece kind {k.key}: a service raises only a kind with a cost and base"
            )


def _check_loans(world: WorldFile, problems: list[str]) -> None:
    """With ``force_loans`` on (LON): loan terms are a budgeted nation's, once. With it off
    none are accepted."""
    if not world.loans:
        return
    if Rule.FORCE_LOANS not in world.rules:
        problems.append("rules: loan terms need force_loans")
    budgeted = {b.nation for b in world.budgets}
    nations: set[str] = set()
    for t in world.loans:
        where = f"loan terms {t.nation}"
        if t.nation in nations:
            problems.append(f"{where}: named twice")
        nations.add(t.nation)
        if t.nation not in budgeted:
            problems.append(f"{where}: {t.nation} has no budget")


def _loan_terms(t: LoanTermsDecl, ids: Mapping[str, str]) -> LoanTerms:
    return LoanTerms(
        nation=EntityId(ids[t.nation]),
        reply_days=t.reply_days,
        longest_days=t.longest_days,
        standing_cost=t.standing_cost,
        lender_default=t.lender_default,
        superior_default=t.superior_default,
    )


def _check_reviews(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``publication`` on (PWH): a review is a polity's, once. With it off a review
    is refused."""
    if not world.reviews:
        return
    if Rule.PUBLICATION not in world.rules:
        problems.append("rules: reviews of publications need the publication rule")
    nations: set[str] = set()
    for r in world.reviews:
        where = f"review {r.nation}"
        if r.nation in nations:
            problems.append(f"{where}: named twice")
        nations.add(r.nation)
        _ref(problems, where, r.nation, "entity", sections)
        if r.nation in sections and _polity_key(world, r.nation) != r.nation:
            problems.append(f"{where}: {r.nation} is not a polity")


def _review(r: ReviewDecl, ids: Mapping[str, str]) -> Review:
    return Review(nation=EntityId(ids[r.nation]), review_days=r.review_days, silent=r.silent)


def _check_crisis(world: WorldFile, problems: list[str]) -> None:
    """With ``cabinet_crisis`` on (CRS): one crisis, started by a crisis mandate, its roles
    on posts, its table naming only its own roles, choices and outcomes, and its
    outcomes enacting only its nation's measures. With it off no crisis is accepted."""
    c = world.crisis
    if c is None:
        return
    where = f"crisis {c.key}"
    if Rule.CABINET_CRISIS not in world.rules:
        problems.append("rules: a crisis needs cabinet_crisis")
    mandate = next((m for m in world.mandates if m.key == c.mandate), None)
    if mandate is None or mandate.kind is not MandateKind.CRISIS:
        problems.append(f"{where}: {c.mandate} is no crisis mandate")
    posts = {d.key for d in world.assets}
    for role in c.roles:
        if role.post not in posts:
            problems.append(f"{where}: role {role.key} names no post {role.post}")
    measures = {(p.key, m.key) for p in world.programs if p.nation == c.nation for m in p.measures}
    for outcome in c.outcomes:
        for ref in outcome.enact:
            if (ref.program, ref.measure) not in measures:
                problems.append(f"{where}: {ref.measure} is no measure of {c.nation}")
    try:
        _crisis(c, defaultdict(lambda: "x"))  # the ids only fill the shape
    except ValidationError as exc:
        problems.append(f"{where}: {_first_error(exc)}")


def _crisis(c: CrisisDecl, ids: Mapping[str, str]) -> Crisis:
    return Crisis(
        key=c.key,
        name=c.name,
        nation=EntityId(ids[c.nation]),
        mandate=c.mandate,
        rounds=c.rounds,
        notice_days=c.notice_days,
        roles=tuple(
            CrisisRole(key=r.key, post=AssetId(ids[r.post]), choices=r.choices, default=r.default)
            for r in c.roles
        ),
        outcomes=c.outcomes,
        table=c.table,
        fallback=c.fallback,
    )


def _raising_plan(r: RaisingPlanDecl, ids: Mapping[str, str]) -> RaisingPlan:
    return RaisingPlan(
        nation=EntityId(ids[r.nation]),
        small=r.small,
        largest=r.largest,
        reply_days=r.reply_days,
        default=r.default,
    )


def _budget(b: BudgetDecl, ids: Mapping[str, str]) -> Budget:
    return Budget(
        nation=EntityId(ids[b.nation]),
        splitter=AssetId(ids[b.splitter]),
        request_day=b.request_day,
        split_day=b.split_day,
        services=tuple(
            Service(
                key=s.key,
                office=AssetId(ids[s.office]),
                members=frozenset(AssetId(ids[m]) for m in s.members),
                share=s.share,
                floors=tuple(
                    Floor(rank=f.rank, floor=Purse(output=f.output, manpower=f.manpower))
                    for f in s.floors
                ),
            )
            for s in b.services
        ),
    )


def _check_arrangements(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``arrangements`` on (ARG): an arrangement is a polity's, once, naming only its
    own offices, one office consenting alone; each change gives or takes, never both to
    one office, and is named once among the changes and questions. With it off an
    arrangement is refused."""
    if not world.arrangements:
        return
    if Rule.ARRANGEMENTS not in world.rules:
        problems.append("rules: arrangements need the arrangements rule")
    offices = {a.key: a.controller for a in world.assets if a.kind is AssetKind.OFFICE}
    nations: set[str] = set()
    keys = {q.key for q in world.questions}
    for a in world.arrangements:
        where = f"arrangement {a.nation}"
        if a.nation in nations:
            problems.append(f"{where}: named twice")
        nations.add(a.nation)
        _ref(problems, where, a.nation, "entity", sections)
        if a.nation in sections and _polity_key(world, a.nation) != a.nation:
            problems.append(f"{where}: {a.nation} is not a polity")
        if a.way is QuestionWay.PERSON and len(set(a.consent)) != 1:
            problems.append(f"{where}: one office consents alone")
        named = [*a.consent, *a.delegation, *a.censor, *a.portfolio]
        for c in a.changes:
            if c.key in keys:
                problems.append(f"{where}: change {c.key} named twice")
            keys.add(c.key)
            if not c.give and not c.take:
                problems.append(f"{where}: change {c.key} gives or takes nothing")
            if set(c.give) & set(c.take):
                problems.append(f"{where}: change {c.key} gives and takes one office")
            named.extend([*c.give, *c.take])
        _refs(problems, where, named, "asset", sections)
        for post in dict.fromkeys(named):
            if post not in sections:
                continue
            if post not in offices:
                problems.append(f"{where}: {post} is not an office")
            elif _polity_key(world, offices[post]) != a.nation:
                problems.append(f"{where}: {post} is not its office")


def _arrangement(a: ArrangementDecl, ids: Mapping[str, str]) -> Arrangement:
    def posts(keys: tuple[str, ...]) -> frozenset[AssetId]:
        return frozenset(AssetId(ids[k]) for k in keys)

    return Arrangement(
        nation=EntityId(ids[a.nation]),
        way=a.way,
        consent=posts(a.consent),
        delegation=posts(a.delegation),
        censor=posts(a.censor),
        portfolio=posts(a.portfolio),
        proposals=tuple(
            Proposal(
                key=c.key,
                title=c.title,
                text=c.text,
                delta=ArrangementDelta(
                    permission=c.permission, give=posts(c.give), take=posts(c.take)
                ),
                notice_days=c.notice_days,
                hold_days=c.hold_days,
                default=c.default,
            )
            for c in a.changes
        ),
    )


def _question(q: QuestionDecl, ids: Mapping[str, str], start: date | None) -> NationQuestion:
    return NationQuestion(
        key=q.key,
        nation=EntityId(ids[q.nation]),
        title=q.title,
        text=q.text,
        managers=frozenset(EntityId(ids[k]) for k in q.managers),
        deciders=frozenset(EntityId(ids[k]) for k in q.deciders),
        way=q.way,
        notice_days=q.notice_days,
        due=q.due,
        hold_until=q.hold_until,
        default=q.default,
        status=QuestionStatus.OPEN if q.raised else QuestionStatus.PENDING,
        raised_on=start if q.raised else None,
    )


def _program(p: ProgramDecl, ids: Mapping[str, str]) -> Program:
    return Program(
        key=p.key,
        nation=EntityId(ids[p.nation]),
        public_summary=p.public_summary,
        measures=tuple(
            Measure(key=m.key, outcome_condition=_bind(m.outcome_condition, ids))
            for m in p.measures
        ),
    )


def _remit(r: RemitDecl, ids: Mapping[str, str]) -> Remit:
    return Remit(
        post=AssetId(ids[r.post]),
        channels=frozenset(r.channels),
        acts=r.acts,
        grants=tuple(
            Grant(
                key=g.key,
                to=EntityId(ids[g.to]),
                acts=g.acts,
                channels=frozenset(g.channels),
                until=g.until,
            )
            for g in r.grants
        ),
    )


def _check_office(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """With ``office`` on (OFQ): it needs ``posts``; what an office rests on is a group
    or a body, and how its holder is removed names what its way needs. With it off, neither
    is read."""
    if Rule.OFFICE not in world.rules:
        return
    if Rule.POSTS not in world.rules:
        problems.append("rules: office needs the posts rule")
    group_keys = {g.key for n in world.groups for g in n.groups}
    chambers = {g.chamber for n in world.groups for g in n.groups if g.chamber is not None}
    for a in world.assets:
        if not (a.rests_on or a.removed_by):
            continue
        where = f"asset {a.key}"
        if a.kind is not AssetKind.OFFICE:
            problems.append(f"{where}: only an office rests on a base or has removed_by")
        for k in a.rests_on:
            if k not in group_keys:
                _ref(problems, f"{where}: rests_on", k, "entity", sections)
        r = a.removed_by
        if r is None:
            continue
        if r.by == "vote":
            if Rule.GROUPS not in world.rules:
                problems.append(f"{where}: removed by a vote needs the groups rule")
            if r.chamber is None or r.chamber not in chambers:
                problems.append(f"{where}: removed by a vote names no chamber a bloc sits in")
        elif r.by == "council":
            for m in r.members:
                _ref(problems, f"{where}: removed_by member", m, "entity", sections)
            if len(set(r.members)) != len(r.members):
                problems.append(f"{where}: a council names a member twice")
            if not 1 <= r.needed <= len(r.members):
                problems.append(f"{where}: a council needs 1 to {len(r.members)} of its members")
        elif r.by == "person":
            if r.person is None:
                problems.append(f"{where}: removed by a person names no person")
            _ref(problems, f"{where}: removed_by person", r.person, "entity", sections)
        elif r.by == "term" and r.ends is None:
            problems.append(f"{where}: removed at a term's end names no day")


def _removal(r: RemovalDecl, ids: Mapping[str, str]) -> Removal:
    """How an office's holder is removed, keys bound to ids (OFQ)."""
    return Removal(
        way=RemovalWay(r.by),
        chamber=r.chamber,
        vote=(r.vote or r.chamber) if r.by == "vote" else None,
        members=tuple(EntityId(ids[k]) for k in r.members) if r.by == "council" else (),
        needed=r.needed if r.by == "council" else 0,
        person=EntityId(ids[r.person]) if r.by == "person" and r.person else None,
        ends=r.ends if r.by == "term" else None,
    )


def _ladders(world: WorldFile, ids: Mapping[str, str]) -> ev.LaddersDeclared | None:
    """Each office's ladder and movers, keys bound to ids, in the world's order (LDR);
    with ``office`` on, what it rests on and how its holder is removed (OFQ)."""
    office = Rule.OFFICE in world.rules
    defiance = Rule.DEFIANCE in world.rules

    found = tuple(
        Ladder(
            post=AssetId(ids[a.key]),
            ladder=tuple(AssetId(ids[k]) for k in a.ladder),
            moved_by=tuple(AssetId(ids[k]) for k in a.moved_by),
            rests_on=tuple(ids.get(k, k) for k in a.rests_on) if office else (),
            removed_by=_removal(a.removed_by, ids) if office and a.removed_by else None,
            without_leave=a.without_leave if defiance else (),
        )
        for a in world.assets
        if a.ladder
        or a.moved_by
        or (office and (a.rests_on or a.removed_by))
        or (defiance and a.without_leave)
    )
    return ev.LaddersDeclared(ladders=found) if found else None


def _check_command(world: WorldFile, problems: list[str]) -> None:
    """With ``command`` on (CMD): a playable military card has a domain naming a force,
    and no force is named by two military cards. With it off, a card's path is not read.
    The playable rule (PBR) reads the aims' conditions, so it needs ``aims`` on."""
    if Rule.PLAYABLE_RULE in world.rules and Rule.AIMS not in world.rules:
        problems.append("rules: playable_rule needs aims")
    if Rule.COMMAND not in world.rules:
        return
    by_rule = Rule.PLAYABLE_RULE in world.rules
    named: dict[str, list[str]] = {}
    for c in world.cards:
        if c.path is not CardPath.MILITARY:
            continue
        forces = {k for dm in c.authority for k in dm.forces}
        if c.playable and not by_rule and not forces:
            problems.append(
                f"card {c.person}: a playable military card needs a domain naming a force"
            )
        for k in sorted(forces):
            named.setdefault(k, []).append(c.person)
    for k, people in sorted(named.items()):
        if len(people) > 1:
            problems.append(f"feature {k}: named by two military cards ({', '.join(people)})")


def _check_locks(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each lock (DCD): its key once; a form that some card carries, with parameter values
    the form takes, or an effect kind with a zone (an area or place) or a force that
    exists; a condition naming a law clause some declared law carries, or a posture whose
    zone and form exist; a decider that is a person, or a nation's chambers that exist
    with the person at the head of its government (ASK), or a council whose members each
    have a card and whose count is no more than its members (QKD),
    and never the person whose own card carries the form; a kind of question from the
    closed list (QKD). With the rule off they are checked and left out of the game."""
    levers = {(c.person, lv.name): lv for c in world.cards for lv in c.levers}
    chambers = {
        (d.nation, g.chamber) for d in world.groups for g in d.groups if g.chamber is not None
    }
    kinds = {d.key: d.kind for d in world.entities}
    areas = {d.key for d in _area_decls(world)}
    seen: set[str] = set()
    for row in world.locks:
        where = f"lock {row.key}"
        if row.key in seen:
            problems.append(f"{where}: duplicate key")
        seen.add(row.key)
        d = row.decider
        o = None if _no_order(row.order) else row.order
        if o is None and (row.question != Question.PEACE.value or row.when is not None):
            problems.append(f"{where}: only a row of the kind peace names no order")
            continue
        try:
            match = (
                None
                if o is None
                else OrderMatch(
                    form=o.form,
                    params=o.params,
                    effect=o.effect,
                    zone=None if o.zone is None else EntityId(o.zone),
                    force=None if o.force is None else FeatureId(o.force),
                )
            )
            council = d.council
            Decider(
                person=None if d.person is None else EntityId(d.person),
                nation=None if d.nation is None else EntityId(d.nation),
                chambers=d.chambers,
                head=None if d.head is None else EntityId(d.head),
                council=None
                if council is None
                else Council(
                    members=tuple(EntityId(m) for m in council.members),
                    needed=council.needed,
                    head=EntityId(council.head),
                ),
            )
        except ValidationError as exc:
            problems.append(f"{where}: {_first_error(exc)}")
            continue
        if row.question is not None and row.question not in {q.value for q in Question}:
            problems.append(f"{where}: unknown question {row.question}")
        if d.council is not None:
            carded = {c.person for c in world.cards}
            for sitter in (*d.council.members, d.council.head):
                if kinds.get(sitter) is not EntityKind.PERSON:
                    problems.append(f"{where}: unknown person {sitter}")
                elif sitter in d.council.members and sitter not in carded:
                    problems.append(f"{where}: council member {sitter} has no card")
        if match is not None and o is not None and match.form is not None:
            _check_lock_form(where, levers, match.form, o.params, sections, problems)
            carriers = {person for person, name in levers if name == match.form}
            if d.person is not None and d.person in carriers:
                problems.append(
                    f"{where}: {d.person} carries the form and would decide an order of their own"
                )
        zone, force = (o.zone, o.force) if o is not None else (None, None)
        if zone is not None and zone not in areas and kinds.get(zone) is not EntityKind.LOCATION:
            problems.append(f"{where}: unknown area or place {zone}")
        _ref(problems, where, force, "feature", sections)
        for who in (d.person, d.head):
            if who is not None and kinds.get(who) is not EntityKind.PERSON:
                problems.append(f"{where}: unknown person {who}")
        if d.nation is not None:
            if d.head is None:
                problems.append(f"{where}: a body names the head of its government")
            if kinds.get(d.nation) is not EntityKind.POLITY:
                problems.append(f"{where}: unknown nation {d.nation}")
            for ch in d.chambers:
                if (d.nation, ch) not in chambers:
                    problems.append(f"{where}: {d.nation} has no chamber {ch}")
        if row.when is not None:
            _check_lock_when(world, where, row.when, levers, areas, kinds, sections, problems)


def _no_order(o: LockOrderDecl) -> bool:
    """Whether a lock row names no order: no form, no effect and nothing else (PEA)."""
    return o == LockOrderDecl()


def _first_error(exc: ValidationError) -> str:
    msg = str(exc.errors()[0].get("msg", "invalid"))
    return msg.removeprefix("Value error, ")


def _check_lock_form(
    where: str,
    levers: Mapping[tuple[str, str], LeverDecl],
    form: str,
    params: Mapping[str, ParamValue],
    sections: Mapping[str, str],
    problems: list[str],
) -> None:
    """The form is a lever some card carries, and every value named fits its parameter
    on each card carrying it."""
    found = [lv for (_, name), lv in levers.items() if name == form]
    if not found:
        problems.append(f"{where}: no card carries the form {form}")
        return
    for lv in found:
        specs = {p.name: p for p in lv.params}
        for name, value in params.items():
            spec = specs.get(name)
            if spec is None:
                problems.append(f"{where}: the form {form} has no parameter {name}")
            elif not _fits(spec, value, sections):
                problems.append(f"{where}: {value!r} does not fit {form}'s {name}")


def _check_lock_when(
    world: WorldFile,
    where: str,
    when: LockWhenDecl,
    levers: Mapping[tuple[str, str], LeverDecl],
    areas: set[str],
    kinds: Mapping[str, EntityKind],
    sections: Mapping[str, str],
    problems: list[str],
) -> None:
    try:
        if when.check == "law_not_in_force":
            LawNotInForce(clause=when.clause or "")
        else:
            PostureNotSet(
                zone=None if when.zone is None else EntityId(when.zone),
                rule=when.rule,
                form=when.form,
                where=when.where,
                posture=when.posture,
            )
    except ValidationError as exc:
        problems.append(f"{where}: {_first_error(exc)}")
        return
    if when.check == "law_not_in_force":
        if when.clause not in _law_clauses(world):
            problems.append(
                f"{where}: no law the world declares carries the clause {when.clause!r}"
            )
        return
    if (
        when.zone is not None
        and when.zone not in areas
        and kinds.get(when.zone) is not EntityKind.LOCATION
    ):
        problems.append(f"{where}: unknown area or place {when.zone}")
    if when.form is not None:
        _check_lock_form(
            where, levers, when.form, {**when.where, **when.posture}, sections, problems
        )


def _check_laws(world: WorldFile, problems: list[str]) -> None:
    """Each law (LWC): its key once; a nation that is a polity the world declares; a passed
    quantity the world declares; a ``does`` the rules know, with an amount where it takes
    one. With the rule off they are checked and left out of the game."""
    polities = {d.key for d in world.entities if d.kind is EntityKind.POLITY}
    quantities = {q.key for q in world.quantities}
    seen: set[str] = set()
    for law in world.laws:
        where = f"law {law.key}"
        if law.key in seen:
            problems.append(f"{where}: duplicate key")
        seen.add(law.key)
        if law.nation not in polities:
            problems.append(f"{where}: unknown nation {law.nation}")
        if law.passed not in quantities:
            problems.append(f"{where}: unknown quantity {law.passed}")
        if law.does is None:
            continue
        if law.does.kind not in set(Does):
            problems.append(f"{where}: does {law.does.kind!r} is not an effect the rules know")
            continue
        try:
            LawEffect(kind=Does(law.does.kind), amount=law.does.amount)
        except ValidationError as exc:
            problems.append(f"{where}: {_first_error(exc)}")


def _laws(world: WorldFile, ids: Mapping[str, str]) -> ev.LawsDeclared:
    """The world's laws in its own order, keys bound to ids (LWC)."""
    return ev.LawsDeclared(
        laws=tuple(
            Law(
                key=law.key,
                title=law.title,
                nation=EntityId(ids[law.nation]),
                clauses=law.clauses,
                passed=QuantityId(ids[law.passed]),
                does=None
                if law.does is None
                else LawEffect(kind=Does(law.does.kind), amount=law.does.amount),
                daily_life=law.daily_life,
            )
            for law in world.laws
        )
    )


def _law_clauses(world: WorldFile) -> set[str]:
    """The clause subjects of every law a lock's condition may name: with ``laws`` on, the
    laws the world declares; with it off, those whose passed flag the world declares among
    the laws ``votes.in_force`` can find in force (rules lane, read only)."""
    if Rule.LAWS in world.rules:
        return {c.subject for law in world.laws for c in law.clauses}
    from revisionist.core.realism.resolvers.votes import HISTORICAL

    flags = {q.key for q in world.quantities}
    return {
        c.subject
        for bill, measure in HISTORICAL.items()
        if f"{bill}_passed" in flags
        for c in measure.clauses
    }


def _locks(world: WorldFile, ids: Mapping[str, str]) -> ev.LocksDeclared:
    """The world's locks in its own order, keys bound to ids (DCD)."""

    def entity(key: str | None) -> EntityId | None:
        return None if key is None else EntityId(ids[key])

    deciders = Rule.DECIDERS in world.rules
    rows: list[LockRow] = []
    for r in world.locks:
        d, w = r.decider, r.when
        o = None if _no_order(r.order) else r.order
        if o is None and not deciders:
            continue  # a row of the kind peace decides nothing with deciders off
        council: Council | None = None
        person = entity(d.person)
        if d.council is not None and deciders:
            council = Council(
                members=tuple(EntityId(ids[m]) for m in d.council.members),
                needed=d.council.needed,
                head=EntityId(ids[d.council.head]),
            )
        elif d.council is not None:
            person = entity(d.council.head)  # with deciders off the head decides alone
        when: LawNotInForce | PostureNotSet | None = None
        if w is not None and w.check == "law_not_in_force":
            when = LawNotInForce(clause=w.clause or "")
        elif w is not None:
            when = PostureNotSet(
                zone=entity(w.zone), rule=w.rule, form=w.form, where=w.where, posture=w.posture
            )
        rows.append(
            LockRow(
                key=r.key,
                order=None
                if o is None
                else OrderMatch(
                    form=o.form,
                    params=o.params,
                    effect=o.effect,
                    zone=entity(o.zone),
                    force=None if o.force is None else FeatureId(ids[o.force]),
                ),
                when=when,
                decider=Decider(
                    person=person,
                    nation=entity(d.nation),
                    chambers=d.chambers,
                    head=entity(d.head),
                    council=council,
                ),
                question=Question(r.question) if deciders and r.question else None,
            )
        )
    return ev.LocksDeclared(rows=tuple(rows))


def _check_aim_rules(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each card's aim rules (AIM): for an aim the card has, once each, at most one
    replaceable, opening on or before the deadline; a condition of bounded size that
    names what the world declares, a group by its nation's own key. With the rule off
    they are checked and left out of the game."""
    groups_of = {d.nation: {g.key for g in d.groups} for d in world.groups}
    for c in world.cards:
        where = f"card {c.person}"
        aims = [r.aim for r in c.aim_rules]
        if len(set(aims)) != len(aims):
            problems.append(f"{where}: an aim has two rules")
        if sum(r.replaceable for r in c.aim_rules) > 1:
            problems.append(f"{where}: at most one aim is replaceable")
        for r in c.aim_rules:
            at = f"{where} aim {r.aim}"
            if r.aim > len(c.aims):
                problems.append(f"{at}: the card has no aim {r.aim}")
            if r.opens is not None and r.deadline is not None and r.opens > r.deadline:
                problems.append(f"{at}: opens after its deadline")
            _check_condition(r.condition, at, sections, groups_of, problems)


def _check_condition(
    c: WinCondition,
    at: str,
    sections: Mapping[str, str],
    groups_of: Mapping[str, set[str]],
    problems: list[str],
) -> None:
    """A condition of bounded size that names what the world declares, a group by its
    nation's own key."""
    if depth(c) > MAX_DEPTH or len(leaves(c)) > MAX_PARTS:
        problems.append(f"{at}: condition too large")
    for leaf in leaves(c):
        for name, section in _CONDITION_REFS.items():
            _ref(problems, at, getattr(leaf, name, None), section, sections)
        _refs(problems, at, getattr(leaf, "between", ()), "entity", sections)
        if isinstance(leaf, SupportAt) and leaf.group not in groups_of.get(leaf.nation, ()):
            problems.append(f"{at}: {leaf.nation} has no group {leaf.group}")


def _polity_key(world: WorldFile, key: str) -> str | None:
    """The key itself if it is a polity, else its nearest polity up the parents."""
    decls = {d.key: d for d in world.entities}
    seen: set[str] = set()
    at: str | None = key
    while at is not None and at in decls and at not in seen:
        if decls[at].kind is EntityKind.POLITY:
            return at
        seen.add(at)
        at = decls[at].parent
    return None


def _sees(world: WorldFile, person: str, condition: WinCondition) -> tuple[Exposure, ...]:
    """Whether the seat holding ``person`` may see the fact each leaf of ``condition``
    reads (AIM rule 5), by the rule state uses too (``aim_patterns.exposure``)."""
    quantities = {d.key: d for d in world.quantities}
    contests = {d.key: d for d in world.contests}

    def quantity(key: str) -> tuple[bool, str | None] | None:
        q = quantities.get(key)
        if q is None:
            return None
        return q.public, None if q.owner is None else _polity_key(world, q.owner)

    def contest_public(key: str) -> bool:
        k = contests.get(key)
        return k is not None and k.scope == "public"

    own = _polity_key(world, person)
    return tuple(exposure(x, person, own, quantity, contest_public) for x in leaves(condition))


def _aim_rules(world: WorldFile, c: CardDecl, ids: Mapping[str, str]) -> tuple[AimRule | None, ...]:
    """A card's aim rules by the aims' index, keys bound to IDs, None where an aim has
    no rule; empty with the ``aims`` rule off, so such a card is compiled as before."""
    if Rule.AIMS not in world.rules or not c.aim_rules:
        return ()
    by_aim = {r.aim: r for r in c.aim_rules}
    last = max(by_aim)
    out: list[AimRule | None] = []
    for i in range(1, last + 1):
        r = by_aim.get(i)
        if r is None:
            out.append(None)
            continue
        out.append(
            AimRule(
                condition=_bind(r.condition, ids),
                rule=r.rule,
                opens=r.opens,
                deadline=r.deadline,
                sees=_sees(world, c.person, r.condition),
                replaceable=r.replaceable,
            )
        )
    return tuple(out)


def _check_aim_patterns(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    """Each aim pattern (OWC): its key once; every blank the condition or the sentence
    names declared, and every declared blank in both; a blank standing in one kind of
    field, a kind only where it may stand, a closed list of what that field names; the
    condition, filled, one the rules check, naming what the world declares. With the rule
    off they are checked and left out of the game."""
    group_keys = {g.key for d in world.groups for g in d.groups}
    seen: set[str] = set()
    for p in world.aim_patterns:
        where = f"aim pattern {p.key}"
        if p.key in seen:
            problems.append(f"{where}: duplicate key")
        seen.add(p.key)
        used = slots(p.condition)
        said = sentence_blanks(p.sentence)
        declared = {b.name for b in p.blanks}
        if len(declared) < len(p.blanks):
            problems.append(f"{where}: a blank is named twice")
        for name in sorted(set(used) - declared - set(BUILT_IN)):
            problems.append(f"{where}: blank ${name} is not declared")
        for name in sorted(said - declared - set(BUILT_IN)):
            problems.append(f"{where}: the sentence names {{{name}}}, which is no blank")
        samples: dict[str, JsonValue] = dict.fromkeys(BUILT_IN, "x")
        for b in p.blanks:
            at = f"{where}: blank {b.name}"
            fields = used.get(b.name, set())
            if not fields:
                problems.append(f"{where}: blank {b.name} is not in the condition")
            if b.name not in said:
                problems.append(f"{where}: blank {b.name} is not in the sentence")
            kinds = {BLANK_SECTIONS.get(f) for f in fields}
            if None in kinds:
                problems.append(f"{at} stands where no blank may")
            elif len(kinds) > 1:
                problems.append(f"{at} stands for two kinds of thing")
            section = next(iter(kinds)) if len(kinds) == 1 else None
            samples[b.name] = 0 if section == "number" else "x"
            if b.kind is not None:
                for f in sorted(fields - KIND_FIELDS[b.kind]):
                    problems.append(f"{at}: a {b.kind.value} cannot stand for {f}")
                continue
            for v in b.values:
                if section == "number":
                    if not isinstance(v, int):
                        problems.append(f"{at}: {v} is not a number")
                elif isinstance(v, int):
                    problems.append(f"{at}: {v} is not a key")
                elif section == "group":
                    if v not in group_keys:
                        problems.append(f"{at}: no nation has a group {v}")
                elif section is not None:
                    _ref(problems, where, v, section, sections)
            samples[b.name] = b.values[0]
        _check_pattern_keys(p.condition, where, sections, problems)
        try:
            TypeAdapter(WinCondition).validate_python(substitute(p.condition, samples))
        except ValidationError as exc:
            problems.append(f"{where}: not a condition the rules check: {_first_error(exc)}")


def _check_pattern_keys(
    node: JsonValue, where: str, sections: Mapping[str, str], problems: list[str]
) -> None:
    """Every world key a pattern's condition names outside its blanks, declared."""
    if isinstance(node, list):
        for x in node:
            _check_pattern_keys(x, where, sections, problems)
        return
    if not isinstance(node, dict):
        return
    for field, value in node.items():
        section = _CONDITION_REFS.get(field, "entity" if field == "between" else None)
        items = value if isinstance(value, list) else [value]
        for x in items:
            if section is not None and isinstance(x, str) and not x.startswith("$"):
                _ref(problems, where, x, section, sections)
            elif isinstance(x, dict | list):
                _check_pattern_keys(x, where, sections, problems)


def _bind_pattern(node: JsonValue, ids: Mapping[str, str], field: str | None = None) -> JsonValue:
    """A pattern's condition with every world key outside its blanks replaced by its id."""
    if isinstance(node, dict):
        return {k: _bind_pattern(v, ids, k) for k, v in node.items()}
    if isinstance(node, list):
        return [_bind_pattern(v, ids, field) for v in node]
    refs = field in _CONDITION_REFS or field == "between"
    if isinstance(node, str) and refs and not node.startswith("$"):
        return ids[node]
    return node


def _aim_patterns(world: WorldFile, ids: Mapping[str, str]) -> ev.AimPatternsDeclared:
    """The world's aim patterns in its own order, keys bound to ids, with each card's kind
    of post by person (OWC)."""
    out: list[AimPattern] = []
    for p in world.aim_patterns:
        used = slots(p.condition)
        blanks: list[AimBlank] = []
        for b in p.blanks:
            sections = {BLANK_SECTIONS.get(f) for f in used.get(b.name, set())}
            bound = not sections & {"group", "number", None}
            values = tuple(ids[v] if bound and isinstance(v, str) else v for v in b.values)
            blanks.append(AimBlank(name=b.name, values=values, kind=b.kind))
        bound_condition = _bind_pattern(p.condition, ids)
        assert isinstance(bound_condition, dict)
        out.append(
            AimPattern(
                key=p.key,
                posts=p.posts,
                sentence=p.sentence,
                condition=bound_condition,
                blanks=tuple(blanks),
                government=p.government,
                deadline=p.deadline,
            )
        )
    posts = {EntityId(ids[c.person]): c.post_kind for c in world.cards if c.post_kind}
    return ev.AimPatternsDeclared(patterns=AimPatterns(patterns=tuple(out), posts=posts))


def _check_goals(world: WorldFile, sections: Mapping[str, str], problems: list[str]) -> None:
    seats = {d.key: d for d in world.seats}
    offices = {d.key for d in world.assets if d.kind is AssetKind.OFFICE}
    canaries = {d.canary for d in world.facts if d.canary is not None}
    owners: set[str] = set()
    for g in world.goals:
        where = f"goal {g.key}"
        _ref(problems, where, g.seat, "seat", sections)
        seat = seats.get(g.seat)
        if seat is not None and seat.kind is not SeatKind.PLAYER:
            problems.append(f"{where}: only a player seat has a goal")
        if g.seat in owners:
            problems.append(f"{where}: seat {g.seat} already has a goal")
        owners.add(g.seat)
        if depth(g.condition) > MAX_DEPTH or len(leaves(g.condition)) > MAX_PARTS:
            problems.append(f"{where}: condition too large")
        for leaf in leaves(g.condition):
            for name, section in _CONDITION_REFS.items():
                ref = getattr(leaf, name, None)
                _ref(problems, where, ref, section, sections)
                if name == "office" and ref in sections and ref not in offices:
                    problems.append(f"{where}: {ref} is not an office")
        if g.canary is not None:
            if g.canary in canaries:
                problems.append(f"{where}: duplicate canary")
            canaries.add(g.canary)


def _development(d: DevelopmentDecl, ids: Mapping[str, str]) -> ScheduledEvent:
    effects: list[MoveFigure | ShiftDisposition] = [
        MoveFigure(quantity=QuantityId(ids[e.quantity]), percent=e.percent)
        if isinstance(e, FigureDecl)
        else ShiftDisposition(
            of=EntityId(ids[e.of]), toward=EntityId(ids[e.toward]), change=e.change
        )
        for e in d.effects
    ]
    return ScheduledEvent(
        scheduled_id=ScheduledEventId(ids[d.key]),
        fire_at_tick=0,
        name=d.name,
        scope=PUBLIC,
        source=ScheduleSource.DEVELOPMENT,
        on_date=d.window.start,
        condition=None if d.condition is None else _bind(d.condition, ids),
        headline=d.headline,
        subject=EntityId(ids[d.subject]),
        obj=_maybe(ids, d.obj, EntityId),
        category=d.category,
        window_end=d.window.end,
        chance=d.chance,
        effects=tuple(effects),
        asks=d.asks,
    )


def _bind(c: WinCondition, ids: Mapping[str, str]) -> WinCondition:
    """The same condition with every key replaced by its ID."""
    if isinstance(c, AllOf | AnyOf):
        return c.model_copy(update={"conditions": tuple(_bind(x, ids) for x in c.conditions)})
    update: dict[str, Any] = {
        name: ids[getattr(c, name)] for name in _CONDITION_REFS if hasattr(c, name)
    }
    if isinstance(c, AgreementInForce):
        update["between"] = tuple(EntityId(ids[k]) for k in c.between)
    return c.model_copy(update=update)


def _goal_clock(goal_id: str) -> ClockId:
    return ClockId(derived_id(goal_id, "clock"))


def _met(state: State, g: GoalDecl, ids: Mapping[str, str]) -> bool:
    return goal_met(state, _bind(g.condition, ids))


# --- emission -----------------------------------------------------------------


def _maybe[T](ids: Mapping[str, str], key: str | None, to: Callable[[str], T]) -> T | None:
    return None if key is None else to(ids[key])


def _contest_rules(world: WorldFile, ids: Mapping[str, str], k: ContestDecl) -> dict[str, Any]:
    """A contest's moves and deciding day (CON), with the ``contests`` rule on and a start
    date; nothing otherwise, so a game with the rule off is compiled as before."""
    from revisionist.core.realism.contests import STEPS

    if Rule.CONTESTS not in world.rules or world.start_date is None:
        return {}
    moves = tuple(
        ContestMove(
            kind=m.kind,
            toward=EntityId(ids[m.toward]),
            step=m.step if m.step is not None else STEPS[m.kind],
            region=m.region,
            area=_maybe(ids, m.territory, EntityId),
            quantity=_maybe(ids, m.quantity, QuantityId),
            nation=_maybe(ids, m.nation, EntityId),
            group=m.group,
            line=m.line,
            falling=m.falling,
            between=tuple(EntityId(ids[n]) for n in m.between),
        )
        for m in k.moves
    )
    return {"moves": moves, "decides": world.start_date + timedelta(days=k.countdown_days)}


def _scope(spec: ScopeSpec, ids: Mapping[str, str]) -> Scope:
    if isinstance(spec, ScopeDecl):
        known = frozenset(SeatId(ids[key]) for key in spec.known_by)
        return Scope(visibility=spec.visibility, known_by=known)
    return PUBLIC


def _emit(
    world: WorldFile, ids: Mapping[str, str], sections: Mapping[str, str]
) -> list[tuple[ev.Payload, Scope]]:
    out: list[tuple[ev.Payload, Scope]] = [
        (
            ev.CampaignCreated(
                name=world.name,
                world=world.world,
                ruleset=world.ruleset,
                rules=frozenset(world.rules),
                continuation=world.continuation,
            ),
            PUBLIC,
        ),
        (ev.SettingsSet(settings=world.settings), PUBLIC),
    ]
    out += [(ev.EntityCreated(entity=e), PUBLIC) for e in _areas(world, ids)]
    out += [(ev.EntityCreated(entity=_entity(e, ids)), PUBLIC) for e in world.entities]
    for a in world.assets:
        scope = _scope(a.scope, ids)
        asset = Asset(
            asset_id=AssetId(ids[a.key]),
            kind=a.kind,
            name=a.name,
            tier=a.tier,
            controller=EntityId(ids[a.controller]),
            location=_maybe(ids, a.location, EntityId),
            loyalty=a.loyalty,
            scope=scope,
        )
        out.append((ev.AssetCreated(asset=asset), scope))
    for r in world.relationships:
        scope = _scope(r.scope, ids)
        relationship = Relationship(
            relationship_id=RelationshipId(ids[r.key]),
            a=EntityId(ids[r.a]),
            b=EntityId(ids[r.b]),
            disposition=r.disposition,
            price_tags=frozenset(r.price_tags),
            leverage_tags=frozenset(r.leverage_tags),
            scope=scope,
        )
        out.append((ev.RelationshipSet(relationship=relationship), scope))
    for m in world.meters:
        scope = _scope(m.scope, ids)
        meter = Meter(
            meter_id=MeterId(ids[m.key]),
            owner=EntityId(ids[m.owner]),
            name=m.name,
            value=m.value,
            lo=m.lo,
            hi=m.hi,
            max_delta_per_tick=m.max_delta_per_tick,
            scope=scope,
        )
        out.append((ev.MeterCreated(meter=meter), scope))
    for c in world.clocks:
        scope = _scope(c.scope, ids)
        clock = Clock(
            clock_id=ClockId(ids[c.key]),
            kind=c.kind,
            name=c.name,
            owner=_maybe(ids, c.owner, SeatId),
            target=_maybe(ids, c.target, EntityId),
            segments_total=c.segments_total,
            segments_filled=c.segments_filled,
            exposure=c.exposure,
            holds_slot=c.holds_slot,
            scope=scope,
        )
        out.append((ev.ClockCreated(clock=clock), scope))
    for g in world.goals:
        owner = SeatId(ids[g.seat])
        clock = Clock(
            clock_id=_goal_clock(ids[g.key]),
            kind=ClockKind.OBJECTIVE,
            name="Goal",
            owner=owner,
            segments_total=parts(g.condition),
            scope=private_to(owner),
        )
        out.append((ev.ClockCreated(clock=clock), clock.scope))
    for f in world.facts:
        scope = _scope(f.scope, ids)
        fact = Fact(
            fact_id=FactId(ids[f.key]),
            subject=EntityId(ids[f.subject]),
            predicate=f.predicate,
            obj=_fact_obj(f.obj, ids, sections),
            truth=f.truth,
            exposure=f.exposure,
            scope=scope,
            canary=f.canary,
        )
        out.append((ev.FactAsserted(fact=fact), scope))
    for cm in world.commitments:
        scope = _scope(cm.scope, ids)
        commitment = Commitment(
            commitment_id=CommitmentId(ids[cm.key]),
            parties=frozenset(EntityId(ids[p]) for p in cm.parties),
            clauses=tuple(_clause(c, ids) for c in cm.clauses),
            status=cm.status,
            scope=scope,
        )
        out.append((ev.CommitmentCreated(commitment=commitment), scope))
    if world.start_date is not None:
        out.append((ev.DateAdvanced(to=world.start_date), PUBLIC))
    if world.ruleset == "realism":
        out += _emit_realism(world, ids)
    for k in world.contests:
        scope = _scope(k.scope, ids)
        contest = Contest(
            contest_id=ContestId(ids[k.key]),
            kind=k.kind,
            name=k.name,
            prize=k.prize,
            sides=tuple(EntityId(ids[s]) for s in k.sides),
            track=k.track,
            momentum=k.momentum,
            countdown_days=k.countdown_days,
            scope=scope,
            **_contest_rules(world, ids, k),
        )
        out.append((ev.ContestCreated(contest=contest), scope))
    for h in world.schedule:
        scope = _scope(h.scope, ids)
        scheduled = ScheduledEvent(
            scheduled_id=ScheduledEventId(ids[h.key]),
            fire_at_tick=0,
            name=h.name,
            scope=scope,
            source=ScheduleSource.HISTORY,
            on_date=h.on_date,
            condition=_bind(h.condition, ids),
            weight=h.weight,
            headline=h.headline,
            subject=_maybe(ids, h.subject, EntityId),
            obj=_maybe(ids, h.obj, EntityId),
        )
        out.append((ev.ScheduledEventCreated(scheduled=scheduled), scope))
    for s in world.seats:
        seat = Seat(
            seat_id=SeatId(ids[s.key]),
            kind=s.kind,
            name=s.name,
            embodies=EntityId(ids[s.embodies]),
            controller=s.controller,
            slots=s.slots if s.slots is not None else world.settings.starting_slots,
            objectives=frozenset(ClockId(ids[k]) for k in s.objectives)
            | {_goal_clock(ids[g.key]) for g in world.goals if g.seat == s.key},
            standing_orders=s.standing_orders,
        )
        out.append((ev.SeatCreated(seat=seat), PUBLIC))
    for s in world.seats:
        if s.agent is None:
            continue
        persona = Persona(
            name=s.agent.name,
            role=s.agent.role,
            voice=s.agent.voice,
            backstory=s.agent.backstory,
            relationship=s.agent.relationship,
        )
        assigned = ev.AgentAssigned(
            seat_id=SeatId(ids[s.key]),
            agent=EntityId(ids[s.agent.entity]),
            persona=persona,
        )
        out.append((assigned, PUBLIC))
    for g in world.goals:
        condition = _bind(g.condition, ids)
        owner = SeatId(ids[g.seat])
        goal = Goal(
            goal_id=GoalId(ids[g.key]),
            seat_id=owner,
            text=g.text,
            condition=condition,
            kind=goal_kind(condition),
            clock_id=_goal_clock(ids[g.key]),
            scope=private_to(owner),
            canary=g.canary,
        )
        out.append((ev.GoalSet(goal=goal), goal.scope))
    for ch in world.roster:
        character = Character(
            entity_id=EntityId(ids[ch.entity]),
            pitch=ch.pitch,
            reach=ch.reach,
            composite=ch.composite,
            means=frozenset(AssetId(ids[m]) for m in ch.means),
            sides=tuple(
                CharacterSide(contest_id=ContestId(ids[s.contest]), side=EntityId(ids[s.side]))
                for s in ch.sides
            ),
            aliases=ch.aliases,
        )
        out.append((ev.CharacterListed(character=character), PUBLIC))
    for d in world.developments:
        out.append((ev.ScheduledEventCreated(scheduled=_development(d, ids)), PUBLIC))
    if world.start:
        out.append((ev.SessionZeroOpened(start=world.start, notes=world.notes), PUBLIC))
    return out


def _emit_realism(world: WorldFile, ids: Mapping[str, str]) -> list[tuple[ev.Payload, Scope]]:
    """Quantities first, so the cards' feeds can name them. All engine only but the
    quantities declared public: cards carry the AI policy fields."""
    assert world.start_date is not None  # checked before emitting
    out: list[tuple[ev.Payload, Scope]] = []
    for q in world.quantities:
        quantity = Quantity(
            quantity_id=QuantityId(ids[q.key]),
            owner=_maybe(ids, q.owner, EntityId),
            name=q.name,
            value=q.value,
            unit=q.unit,
            as_of=q.as_of or world.start_date,
            scope=PUBLIC if q.public else None,
        )
        out.append((ev.QuantitySet(quantity=quantity), PUBLIC))
    if world.piece_kinds or world.resources:
        declared_kinds = ev.KindsDeclared(
            pieces=tuple(_piece_kind(k) for k in world.piece_kinds),
            resources=tuple(
                Resource(key=r.key, name=r.name, unit=r.unit, role=r.role) for r in world.resources
            ),
        )
        out.append((declared_kinds, PUBLIC))
    for d in world.features:
        feature = Feature(
            feature_id=FeatureId(ids[d.key]),
            kind=d.kind,
            name=d.name,
            side=_maybe(ids, d.side, EntityId),
            tier=d.tier,
            places=tuple(EntityId(ids[k]) for k in _standing(world, d)),
            as_of=d.as_of or world.start_date,
            legs=tuple(
                Leg(
                    since=leg.since,
                    places=tuple(EntityId(ids[k]) for k in leg.places),
                    takes=tuple(EntityId(ids[k]) for k in leg.takes),
                    concealed=leg.concealed,
                )
                for leg in d.legs
            ),
            in_service=d.in_service,
            piece=d.piece,
        )
        out.append((ev.FeatureSet(feature=feature), PUBLIC))
    feeds = tuple(
        Feed(
            feed_id=FeedId(ids[f.key]),
            name=f.name,
            author=EntityId(ids[f.author]),
            kind=f.kind,
            channel=f.channel,
            classification=f.classification,
            every_days=f.every_days,
            latency_days=f.latency_days,
            reports=tuple(QuantityId(ids[k]) for k in f.reports),
            sights=tuple(FeatureId(ids[k]) for k in f.sights),
            bias=f.bias,
        )
        for f in world.feeds
    )
    pipelines = tuple(
        Pipeline(
            pipeline_id=PipelineId(ids[pl.key]),
            name=pl.name,
            steps=tuple(
                Step(
                    person=EntityId(ids[st.person]),
                    kind=st.kind,
                    days=st.days,
                    allowed=frozenset(st.allowed),
                )
                for st in pl.steps
            ),
        )
        for pl in world.pipelines
    )
    posts = Rule.POSTS in world.rules
    opposed = Rule.POLITICAL_OPPOSITION in world.rules
    flagged = _flagged(world)
    cards = tuple(
        _card(
            c,
            ids,
            _aim_rules(world, c, ids),
            posts=posts,
            playable=c.person in flagged,
            opposition=opposed,
        )
        for c in world.cards
    )
    templates = tuple(_template(m, ids) for m in world.mandates)
    outlets = tuple(
        Outlet(
            outlet_id=EntityId(ids[o.key]),
            polity=EntityId(ids[o.polity]),
            name=o.name,
            voice=o.voice,
        )
        for o in world.outlets
    )
    declared = ev.CardsDeclared(
        cards=cards,
        feeds=feeds,
        pipelines=pipelines,
        templates=templates,
        outlets=outlets,
        topics=tuple(_topic(t) for t in world.topics),
        remits=tuple(_remit(r, ids) for r in world.remits),
        programs=tuple(_program(p, ids) for p in world.programs),
        questions=tuple(_question(q, ids, world.start_date) for q in world.questions),
        arrangements=tuple(_arrangement(a, ids) for a in world.arrangements),
        budgets=tuple(_budget(b, ids) for b in world.budgets),
        raisings=tuple(_raising_plan(r, ids) for r in world.raisings),
        loans=tuple(_loan_terms(t, ids) for t in world.loans),
        reviews=tuple(_review(r, ids) for r in world.reviews),
        crises=() if world.crisis is None else (_crisis(world.crisis, ids),),
    )
    out.append((declared, PUBLIC))
    for w in world.wars:
        a, b = EntityId(ids[w.a]), EntityId(ids[w.b])
        war = War(
            war_id=war_id_for(a, b), a=a, b=b, since=w.since, declared_by=a, declared=w.declared
        )
        out.append((ev.WarDeclared(war=war), PUBLIC))
    if world.map is not None:
        out.append((ev.MapDeclared(map=_board(world, ids)), PUBLIC))
    for line in world.trade_lines:
        declared_line = TradeLine(
            key=line.key,
            exporter=EntityId(ids[line.exporter]),
            importer=EntityId(ids[line.importer]),
            resource=line.resource,
            amount=line.amount,
            cut=line.cut,
            source=line.source,
        )
        # Engine only, as every compiled declaration: ``catchup`` never feeds a trade_set,
        # and a seat reads the lines its nation is a party to from its view.
        out.append((ev.TradeSet(line=declared_line, on=world.start_date), PUBLIC))
    if Rule.REPORTS in world.rules and world.intelligence:
        # Engine only: who reports what to whom. Sealed to a seat nobody holds (DET).
        out.append((_intelligence(world, ids), _engine_only(ids, "intelligence")))
    if Rule.GROUPS in world.rules and world.groups:
        # Engine only: true support. A seat reads its own nation's groups from its view.
        out.append((_groups(world, ids), _engine_only(ids, "groups")))
    if Rule.POSTS in world.rules and (ladders := _ladders(world, ids)) is not None:
        # Public: who may move a post, and where its holder falls, are rules of the world.
        out.append((ladders, PUBLIC))
    if Rule.LAWS in world.rules and world.laws:
        # Public: the laws a world declares are rules of the world.
        out.append((_laws(world, ids), PUBLIC))
    if Rule.OWN_AIM in world.rules and world.aim_patterns:
        # Public: the patterns a player may fill are rules of the world.
        out.append((_aim_patterns(world, ids), PUBLIC))
    if Rule.LOCKS in world.rules and world.locks:
        # Public: which orders need whose decision is a rule of the world.
        out.append((_locks(world, ids), PUBLIC))
    return out


def _engine_only(ids: Mapping[str, str], what: str) -> Scope:
    """A scope no seat holds: an engine-only declaration."""
    held = SeatId(derived_id(min(ids.values()), "engine-only", what))
    return Scope(visibility=Visibility.RESTRICTED, known_by=frozenset({held}))


def _standing(world: WorldFile, d: FeatureDecl) -> tuple[str, ...]:
    """Where a feature is set at creation: with ``territories`` on, a piece stands in the
    area its place lies in (checked at compile); otherwise at its places as written."""
    kind = next((k for k in world.piece_kinds if k.key == d.piece), None)
    if Rule.TERRITORIES not in world.rules or kind is None:
        return d.places
    return tuple(_stand_area(world, p, kind.domain) or p for p in d.places)


def _piece_kind(k: PieceKindDecl) -> PieceKind:
    return PieceKind(
        key=k.key,
        name=k.name,
        domain=k.domain,
        days_per_step=dict(k.days_per_step),
        max_strength=k.max_strength,
        fuel_per_step=k.fuel_per_step,
        range_steps=k.range_steps,
        detect=k.detect,
        conceal=k.conceal,
        carries=k.carries,
        attack=k.attack,
        defence=k.defence,
        on_terrain=dict(k.on_terrain),
        against=k.against,
        strike_steps=k.strike_steps,
        covers=k.covers,
        may_attack=k.may_attack,
        holds_ground=k.holds_ground,
        picture=Picture(k.picture) if k.picture is not None else None,
        cost=k.cost,
        lead_days=k.lead_days,
        raised_at=k.raised_at,
        eligible_services=k.eligible_services,
    )


def _areas(world: WorldFile, ids: Mapping[str, str]) -> list[Entity]:
    """One location entity per territory and sea zone, keyed by the area's key."""
    return [
        Entity(entity_id=EntityId(ids[d.key]), kind=EntityKind.LOCATION, name=d.name)
        for d in _area_decls(world)
    ]


def _board(world: WorldFile, ids: Mapping[str, str]) -> tm.WorldMap:
    """The board as ``map_declared`` holds it: no shapes, only what the rules read."""
    ref = world.map
    assert ref is not None
    links = []
    for entry in world.adjacency:
        a, b, crossing = (
            (entry.a, entry.b, entry.crossing)
            if isinstance(entry, LinkDecl)
            else (entry[0], entry[1], None)
        )
        links.append(tm.Link(a=EntityId(ids[a]), b=EntityId(ids[b]), crossing=crossing))
    return tm.WorldMap(
        file=ref.file,
        sha256=ref.sha256,
        coords=ref.coords,
        box=ref.box,
        terrain=tuple(tm.Terrain(key=t.key, kind=t.kind, defence=t.defence) for t in world.terrain),
        regions=tuple(tm.Region(key=r.key, name=r.name, parent=r.parent) for r in world.regions),
        territories=tuple(
            tm.Territory(
                area=EntityId(ids[d.key]),
                key=d.key,
                name=d.name,
                region=d.region,
                terrain=d.terrain,
                holder=_maybe(ids, d.holder, EntityId),
                yields=dict(d.yields),
                sites=tuple(EntityId(ids[k]) for k in d.sites),
                districts=d.districts,
            )
            for d in world.territories
        ),
        sea_zones=tuple(
            tm.SeaZone(
                area=EntityId(ids[d.key]),
                key=d.key,
                name=d.name,
                region=d.region,
                terrain=d.terrain,
            )
            for d in world.sea_zones
        ),
        adjacency=tuple(links),
        ports=tuple(
            tm.Port(
                place=EntityId(ids[e.key]),
                land=EntityId(ids[e.within]),
                sea=EntityId(ids[e.port_on]),
            )
            for e in world.entities
            if e.port_on is not None and e.within is not None
        ),
        bases=tuple(_site_base(world, e, ids) for e in world.entities if e.base is not None),
        lift_pools={
            EntityId(ids[e.key]): QuantityId(ids[e.lift_pool])
            for e in world.entities
            if e.lift_pool is not None
        },
        capitals={
            EntityId(ids[e.key]): EntityId(ids[e.capital])
            for e in world.entities
            if e.capital is not None
        },
        production=_production(world, ids),
        weather=_weather(world),
    )


def _production(world: WorldFile, ids: Mapping[str, str]) -> tm.Production:
    """The aid findings and the production priority as the board holds them (PRL); empty,
    never None, for a world that declares none, so a new game reads no name of its own."""
    decl = world.production
    if decl is None:
        return tm.Production()
    priority = decl.priority
    return tm.Production(
        findings=tuple(
            tm.AidFinding(
                form=f.form,
                draws_on=QuantityId(ids[f.draws_on]),
                shares={EntityId(ids[k]): QuantityId(ids[v]) for k, v in f.shares.items()},
                eligible={EntityId(ids[k]): QuantityId(ids[v]) for k, v in f.eligible.items()},
            )
            for f in decl.findings
        ),
        priority=None
        if priority is None
        else tm.LiftPriority(form=priority.form, choice=priority.grows_lift_on),
    )


def _site_base(world: WorldFile, e: EntityDecl, ids: Mapping[str, str]) -> tm.Base:
    """A base as the board holds it: the area its land pieces stand in, and the sea zone its
    ships stand in (its port's, or the zone it lies in)."""
    assert e.base is not None
    areas = _area_kinds(world)
    here = e.key if e.key in areas else e.within
    land = here if here is not None and areas.get(here) is tm.TerrainKind.LAND else None
    sea = e.port_on if e.port_on is not None else (here if land is None else None)
    return tm.Base(
        place=EntityId(ids[e.key]),
        land=None if land is None else EntityId(ids[land]),
        sea=None if sea is None else EntityId(ids[sea]),
        sides=tuple(EntityId(ids[k]) for k in e.base.sides),
        domains=e.base.domains,
    )


def _entity(e: EntityDecl, ids: Mapping[str, str]) -> Entity:
    return Entity(
        entity_id=EntityId(ids[e.key]),
        kind=e.kind,
        name=e.name,
        parent=_maybe(ids, e.parent, EntityId),
        location=_maybe(ids, e.location, EntityId),
        tags=frozenset(e.tags),
        at=e.at,
        theatre=e.theatre,
        within=_maybe(ids, e.within, EntityId),
    )


def compile_figure(
    state: State,
    figure: EntityId,
    part: WorldFile,
    known: Mapping[str, EntityId],
    versions: Versions,
) -> list[Event]:
    """One person's card for a running realism campaign: the people, quantities,
    feeds and pipelines it brings, then a ``cards_declared`` holding the one card.

    ``known`` gives the keys ``part`` may use for what the log already holds; part
    may refer to them but not declare them again, nor declare a name already in
    the world. Its own keys are salted with the figure, so two cards built apart
    never share an ID, and its event IDs derive from the figure, so a second card
    for one person fails at the store. Raises WorldError listing every problem.
    """
    by_id = {e: k for k, e in known.items()}
    me = by_id.get(figure)
    stubs = tuple(
        EntityDecl(key=k, kind=state.entities[e].kind, name=state.entities[e].name)
        for k, e in known.items()
    )
    # Checked as a world of its own, the stubs standing in for the log. The card is
    # checked as unplayable: its roster entry is already in the log, not in part.
    whole = part.model_copy(
        update={
            "entities": stubs + part.entities,
            "cards": tuple(c.model_copy(update={"playable": False}) for c in part.cards),
            "roster": (),
            "ruleset": "realism",
            "start_date": state.in_world_date,
        }
    )
    problems: list[str] = []
    sections = _index(whole, problems)
    _check(whole, sections, problems)
    if me is None:
        problems.append(f"figure {figure}: not among the known keys")
    elif [c.person for c in part.cards] != [me]:
        problems.append(f"cards: exactly one card, for {me}")
    orderable = (
        {e for d in part.cards[0].authority for e in d.effects} if len(part.cards) == 1 else None
    )
    for m in part.mandates:
        if me is not None and m.to != (me,):
            problems.append(f"mandate {m.key}: aimed at {', '.join(m.to)}, not only at {me}")
        if me is None or orderable is None:
            continue
        for leaf in leaves(m.condition):
            if not isinstance(leaf, Ordered):
                continue
            if leaf.person != me:
                problems.append(f"mandate {m.key}: ordered by {leaf.person}, not by {me}")
            if leaf.effect not in orderable:
                problems.append(f"mandate {m.key}: {me} cannot order {leaf.effect}")
        if m.trigger.on is TriggerKind.ACT and m.trigger.effect not in orderable:
            problems.append(
                f"mandate {m.key}: {me} cannot order {m.trigger.effect}, so it never fires"
            )
    names = {x.name.casefold(): by_id.get(e, "") for e, x in state.entities.items()}
    for d in part.entities:
        if d.name.casefold() in names:
            problems.append(
                f"entity {d.key}: {d.name} is already in the world"
                + (f" as {names[d.name.casefold()]}" if names[d.name.casefold()] else "")
            )
    if problems:
        raise WorldError(problems)

    ids = {
        key: known[key]
        if key in known
        else object_id(state.campaign_id, section, f"{figure}.{key}")
        for key, section in sections.items()
    }
    emitted: list[tuple[ev.Payload, Scope]] = [
        (ev.EntityCreated(entity=_entity(e, ids)), PUBLIC) for e in part.entities
    ]
    # Template keys are global in the state; the figure's tail keeps two cards' keys apart.
    mandates = tuple(
        m.model_copy(update={"key": f"{m.key}.{str(figure)[-12:]}"}) for m in part.mandates
    )
    emitted += [
        (ev.QuantitySet(quantity=x.quantity.model_copy(update={"estimable": True})), scope)
        if isinstance(x, ev.QuantitySet)
        else (x, scope)
        for x, scope in _emit_realism(
            whole.model_copy(update={"cards": part.cards, "mandates": mandates}), ids
        )
    ]
    events = [
        Event(
            event_id=EventId(derived_id(state.campaign_id, "figure", figure, n)),
            campaign_id=state.campaign_id,
            seq=state.last_seq + 1 + n,
            tick=state.tick,
            actor=None,
            scope=scope,
            payload=payload,
            versions=versions,
        )
        for n, (payload, scope) in enumerate(emitted)
    ]
    try:
        replay(events, initial=state)
    except FoldError as exc:
        raise WorldError([f"fold: {exc}"]) from exc
    return events


def _card(
    c: CardDecl,
    ids: Mapping[str, str],
    aim_rules: tuple[AimRule | None, ...] = (),
    *,
    posts: bool = False,
    playable: bool | None = None,
    opposition: bool = False,
) -> SeatCard:
    """The card, naming its post only with ``posts`` on (PPP); playable as ``playable``
    says, or by its hand flag."""
    return SeatCard(
        person=EntityId(ids[c.person]),
        office=c.office,
        playable=c.playable if playable is None else playable,
        path=c.path,
        post=_maybe(ids, c.post, AssetId) if posts else None,
        powers=c.powers,
        inner_circle=tuple(
            Contact(person=EntityId(ids[k.person]), channel=k.channel) for k in c.inner_circle
        ),
        principals=tuple(EntityId(ids[k]) for k in c.principals),
        levers=tuple(
            Lever(
                name=lv.name,
                pipeline=PipelineId(ids[lv.pipeline]),
                resolver=lv.resolver,
                params=lv.params,
                label=lv.label,
                summary=lv.summary,
                needs_war=lv.needs_war,
                escort_levels={
                    c: v for marks in lv.escort_level.values() for c, v in marks.items()
                },
            )
            for lv in c.levers
        ),
        feeds=tuple(FeedId(ids[k]) for k in c.feeds),
        pipelines=tuple(PipelineId(ids[k]) for k in c.pipelines),
        constraints=c.constraints,
        personal=c.personal,
        successor=_maybe(ids, c.successor, EntityId),
        horizon_days=c.horizon_days,
        voice=c.voice,
        loyalty=c.loyalty,
        competence=c.competence,
        doctrine=c.doctrine,
        interests=c.interests,
        wants=c.wants,
        holds_to=c.holds_to,
        authority=tuple(
            Domain(
                name=dm.name,
                effects=frozenset(dm.effects),
                executor=_maybe(ids, dm.executor, EntityId),
                forces=tuple(FeatureId(ids[k]) for k in dm.forces),
                summary=dm.summary,
            )
            for dm in c.authority
        ),
        reach=Reach(
            rank=c.reach.rank,
            chain=tuple(EntityId(ids[k]) for k in c.reach.chain),
            heads=c.reach.heads,
        ),
        aims=c.aims,
        allies=tuple(EntityId(ids[k]) for k in c.allies),
        opposes=tuple(
            Conflict(against=EntityId(ids[x.against]), over=x.over, irreducible=x.irreducible)
            for x in c.opposes
        ),
        answers=tuple(_answer(a, ids) for a in c.answers),
        opposition=c.opposition if opposition else None,
        addressed_as=c.addressed_as,
        aim_rules=aim_rules,
    )


def _answer(a: Answer, ids: Mapping[str, str]) -> Answer:
    """The answer with every key in it replaced by its id."""
    when = a.when.model_copy(
        update={
            "by": _maybe(ids, a.when.by, EntityId),
            "party": _maybe(ids, a.when.party, EntityId),
        }
    )
    effect = a.act.effect
    if effect is not None:
        named = {f: ids[getattr(effect, f)] for f in ENTITY_FIELDS if getattr(effect, f, None)}
        if isinstance(effect, MoveForce | SetEngagement) and effect.force is not None:
            named["force"] = ids[effect.force]
        effect = effect.model_copy(update=named)
    return a.model_copy(
        update={
            "when": when,
            "act": a.act.model_copy(update={"effect": effect}),
            "until": _maybe(ids, a.until, ScheduledEventId),
        }
    )


def card_policy(world: WorldFile, campaign_id: CampaignId) -> list[ev.CardAmended]:
    """Each card's allies, conflicts, answers, voice and form of address as the world file
    has them now, as the amendment that would bring a game's copy of the card up to it.
    Raises WorldError."""
    ids = resolve_keys(world, campaign_id)
    out: list[ev.CardAmended] = []
    for c in world.cards:
        card = _card(c, ids)
        out.append(
            ev.CardAmended(
                person=card.person,
                allies=card.allies,
                opposes=card.opposes,
                answers=card.answers,
                voice=card.voice,
                addressed_as=card.addressed_as,
            )
        )
    return out


def _template(m: MandateDecl, ids: Mapping[str, str]) -> MandateTemplate:
    t = m.trigger
    return MandateTemplate(
        key=m.key,
        kind=m.kind,
        trigger=Trigger(
            on=t.on,
            history=_maybe(ids, t.history, ScheduledEventId),
            quantity=_maybe(ids, t.quantity, QuantityId),
            op=t.op,
            value=t.value,
            effect=t.effect,
        ),
        to=tuple(EntityId(ids[k]) for k in m.to),
        issuer=_maybe(ids, m.issuer, EntityId),
        text=m.text,
        condition=_bind(m.condition, ids),
        days=m.days,
    )


def _fact_obj(
    obj: str, ids: Mapping[str, str], sections: Mapping[str, str]
) -> EntityId | AssetId | ClockId | str:
    match sections.get(obj):
        case "entity":
            return EntityId(ids[obj])
        case "asset":
            return AssetId(ids[obj])
        case "clock":
            return ClockId(ids[obj])
        case _:
            return obj


def _clause(decl: ClauseDecl, ids: Mapping[str, str]) -> Clause:
    return Clause(
        kind=decl.kind,
        party=EntityId(ids[decl.party]),
        beneficiary=EntityId(ids[decl.beneficiary]),
        asset=_maybe(ids, decl.asset, AssetId),
        verb=decl.verb,
        amount=decl.amount,
        until_tick=decl.until_tick,
    )
