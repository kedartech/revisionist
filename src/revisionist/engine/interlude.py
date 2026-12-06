"""One authored second season (SND): a continuation file turns an ended season's world
into its successor's, and writes the successor's opening.

A continuation lives at ``worlds/continuations/<source>.yaml`` and is the only place the
successor is defined: the successor's world is the source's, changed only where the file
says (``allowed_changes``). It opens ``gap_days`` after the source's last deciding day.
Nothing happens in the gap: no battle, no tick, no crisis. Every card's aims are reset:
a person keeps only the aims the file binds to him (``new_aim_bindings``), and old
answers that served the old aims are dropped. The opening is written per scope as
each seat is claimed: the ``public`` lines go to every seat, a person's lines to that
person's seat alone. Each
scope's lines are branches on what the season carried; the first that holds is used,
and the last must hold always. The successor names no continuation of its own: one
link only.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, ValidationError, model_validator

from revisionist.core._base import Model
from revisionist.core.events import Event, NarrationWritten
from revisionist.core.fold import replay
from revisionist.core.ids import CampaignId, EventId, SeatId, derived_id
from revisionist.core.realism.card import Aim
from revisionist.core.state import Carry, State
from revisionist.core.visibility import private_to
from revisionist.core.world import AimRuleDecl, CardDecl, FeatureDecl, Key, Slug, WorldFile
from revisionist.core.world_compile import WorldError, compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine import season_carry
from revisionist.engine.store import EventStore, load_state

CONTINUATIONS_DIR = cmp.WORLDS_DIR / "continuations"
PUBLIC_SCOPE = "public"
MAX_GAP_DAYS = 31
"""A short gap: the interlude is a page turned, not a season skipped."""

Change = Literal["start_date", "aims", "past_dated", "crisis"]
"""What a continuation may change in its source's world. ``start_date``: the successor
opens after the gap. ``aims``: every card's aims and aim rules are replaced by the
bindings, and its answers, each of which served an old aim, are dropped unless the
binding keeps them. ``past_dated``: dated
entries before the new start (history, questions, conferences, feature legs) are dropped
or trimmed. ``crisis``: the source's crisis does not recur."""

REQUIRED: frozenset[Change] = frozenset({"start_date", "aims"})


class Branch(Model):
    """One version of a scope's opening, and the carried condition it is true under:
    a declared law passed (``passed``), not passed (``not_passed``), or always."""

    passed: Key | None = None
    not_passed: Key | None = None
    text: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def _one_condition(self) -> Branch:
        if self.passed is not None and self.not_passed is not None:
            raise ValueError("a branch tests one law: passed or not_passed, not both")
        return self

    def law(self) -> Key | None:
        return self.passed if self.passed is not None else self.not_passed

    def holds(self, carry: Carry) -> bool:
        if self.passed is not None:
            return self.passed in carry.laws
        if self.not_passed is not None:
            return self.not_passed not in carry.laws
        return True


class AimBinding(Model):
    """A person's aims in the successor, and what makes each a goal."""

    aims: tuple[Aim, ...] = Field(min_length=1, max_length=3)
    aim_rules: tuple[AimRuleDecl, ...] = ()
    keep_answers: tuple[Key, ...] = ()
    """The source card's answers that still serve the aim of the same number."""


class Continuation(Model):
    """A source world's one authored successor. Every field is checked against the
    source and the successor by :func:`problems`; a stray field is refused."""

    source: Slug
    successor_key: Slug
    proposed: bool = True
    """Dates, aims and prose are recommendations awaiting approval; false once approved."""
    name: str = Field(min_length=1, max_length=120)
    gap_days: int = Field(ge=1, le=MAX_GAP_DAYS)
    allowed_changes: tuple[Change, ...]
    opening_by_scope: dict[Key, tuple[Branch, ...]]
    new_aim_bindings: dict[Key, AimBinding] = Field(default_factory=dict)


class InterludeError(ValueError):
    """The continuation is not sound, or the successor cannot be made. Safe to show."""


def path(source: str) -> Path:
    return CONTINUATIONS_DIR / f"{source}.yaml"


def load(file: Path) -> Continuation:
    """The continuation in ``file``; a stray or missing field is refused."""
    try:
        return Continuation.model_validate(yaml.safe_load(file.read_text(encoding="utf-8")))
    except ValidationError as e:
        raise InterludeError(f"{file.name}: {e}") from e


def successors(directory: Path = CONTINUATIONS_DIR) -> dict[str, str]:
    """Each source in ``directory`` and the successor its file names."""
    if not directory.is_dir():
        return {}
    return {c.source: c.successor_key for c in (load(f) for f in sorted(directory.glob("*.yaml")))}


def last_day(world: WorldFile) -> date | None:
    """The source's last deciding day: its start plus its longest contest countdown."""
    if world.start_date is None or not world.contests:
        return None
    return world.start_date + timedelta(days=max(c.countdown_days for c in world.contests))


def opens(cont: Continuation, source: WorldFile) -> date:
    end = last_day(source)
    if end is None:
        raise InterludeError(f"{source.world} has no deciding day to continue from.")
    return end + timedelta(days=cont.gap_days)


def _card(card: CardDecl, cont: Continuation) -> CardDecl:
    """The card with its aims reset: only what is bound, and no answer to an old aim."""
    binding = cont.new_aim_bindings.get(card.person)
    if binding is None:
        return card.model_copy(update={"aims": (), "aim_rules": (), "answers": ()})
    kept = tuple(a for a in card.answers if a.key in binding.keep_answers)
    return card.model_copy(
        update={"aims": binding.aims, "aim_rules": binding.aim_rules, "answers": kept}
    )


def successor_world(cont: Continuation, source: WorldFile) -> WorldFile:
    """The successor's world: the source's, changed only as ``allowed_changes`` lets."""
    allowed = set(cont.allowed_changes)
    start = opens(cont, source)
    update: dict[str, object] = {
        "world": cont.successor_key,
        "name": cont.name,
        "start_date": start,
        "continuation": None,
        "cards": tuple(_card(c, cont) for c in source.cards),
    }
    if "crisis" in allowed:
        update["crisis"] = None
    if "past_dated" in allowed:
        update["schedule"] = tuple(h for h in source.schedule if h.on_date >= start)
        update["questions"] = tuple(q for q in source.questions if q.due >= start)
        update["conferences"] = tuple(c for c in source.conferences if c.opens >= start)
        update["features"] = tuple(_trimmed(f, start) for f in source.features)
        history = {h.key for h in update["schedule"]}  # type: ignore[attr-defined]
        update["mandates"] = tuple(
            m for m in source.mandates if m.trigger.history is None or m.trigger.history in history
        )
        questions = {q.key for q in update["questions"]}  # type: ignore[attr-defined]
        cards = update["cards"]
        update["cards"] = tuple(_unasked(c, questions) for c in cards)  # type: ignore[attr-defined]
    return source.model_copy(update=update)


def _trimmed(feature: FeatureDecl, start: date) -> FeatureDecl:
    """A feature as it stands on the new start: where its last leg by then put it, and
    its later legs."""
    before = [lg for lg in feature.legs if lg.since <= start]
    if not before:
        return feature
    after = tuple(lg for lg in feature.legs if lg.since > start)
    return feature.model_copy(update={"places": before[-1].places, "as_of": None, "legs": after})


def _unasked(card: CardDecl, questions: set[str]) -> CardDecl:
    """The card's opposition without moves on questions that are past."""
    if card.opposition is None:
        return card
    moves = tuple(m for m in card.opposition.moves if m.question in questions)
    opposition = card.opposition.model_copy(update={"moves": moves}) if moves else None
    return card.model_copy(update={"opposition": opposition})


def problems(
    cont: Continuation, source: WorldFile, chain: dict[str, str] | None = None
) -> list[str]:
    """What is wrong with ``cont`` as the successor of ``source``. ``chain`` maps each
    source with a continuation file to its successor (default: the bundled files)."""
    chain = successors() if chain is None else chain
    out: list[str] = []
    if cont.source != source.world:
        out.append(f"source: the file continues {cont.source!r}, not {source.world!r}")
    if source.continuation != cont.successor_key:
        out.append(
            f"source: {source.world} names {source.continuation!r} as its continuation, "
            f"not {cont.successor_key!r}"
        )
    if cont.source in chain.values():
        out.append(f"source: {cont.source} is itself a second season; it has no continuation")
    if cont.successor_key in chain or cont.successor_key == cont.source:
        out.append(f"successor_key: {cont.successor_key} would link a third season")
    missing = REQUIRED - set(cont.allowed_changes)
    if missing:
        out.append(f"allowed_changes: must allow {', '.join(sorted(missing))}")
    playable = {c.person for c in source.cards if c.playable}
    laws = {law.key for law in source.laws}
    if PUBLIC_SCOPE not in cont.opening_by_scope:
        out.append("opening_by_scope: no public opening")
    for scope, branches in cont.opening_by_scope.items():
        where = f"opening_by_scope.{scope}"
        if scope != PUBLIC_SCOPE and scope not in playable:
            out.append(f"{where}: no playable person {scope!r} in {source.world}")
        if not branches:
            out.append(f"{where}: no lines")
            continue
        if branches[-1].law() is not None:
            out.append(f"{where}: the last branch must hold always")
        for b in branches:
            law = b.law()
            if law is not None and law not in laws:
                out.append(f"{where}: no law {law!r} in {source.world}")
    try:
        start = opens(cont, source)
    except InterludeError as e:
        out.append(f"gap_days: {e}")
        return out
    for person, binding in cont.new_aim_bindings.items():
        where = f"new_aim_bindings.{person}"
        if person not in playable:
            out.append(f"{where}: no playable person {person!r} in {source.world}")
        for rule in binding.aim_rules:
            if rule.aim > len(binding.aims):
                out.append(f"{where}: a rule for aim {rule.aim}, which is not bound")
            if rule.deadline is not None and rule.deadline <= start:
                out.append(f"{where}: aim {rule.aim}'s deadline is not after {start}")
        card = next((c for c in source.cards if c.person == person), None)
        answers = {a.key: a.aim for a in card.answers} if card is not None else {}
        for key in binding.keep_answers:
            if key not in answers:
                out.append(f"{where}: {person} has no answer {key!r}")
            elif answers[key] > len(binding.aims):
                out.append(f"{where}: answer {key} serves aim {answers[key]}, which is not bound")
    if not out:
        try:
            compile_world(
                successor_world(cont, source), CampaignId("interlude-check"), cmp.versions()
            )
        except WorldError as e:
            out.extend(f"successor: {line}" for line in str(e).splitlines())
    return out


def opening(cont: Continuation, carry: Carry) -> dict[str, str]:
    """Each scope's opening: its first branch that holds of what was carried."""
    out: dict[str, str] = {}
    for scope, branches in cont.opening_by_scope.items():
        chosen = next((b for b in branches if b.holds(carry)), None)
        if chosen is not None:
            out[scope] = chosen.text.strip()
    return out


def _persons(world: WorldFile, state: State) -> dict[SeatId, str]:
    """Each seat and the person key it embodies."""
    ids = resolve_keys(world, state.campaign_id)
    by_entity = {ids.get(c.person): c.person for c in world.cards}
    return {
        seat_id: by_entity[seat.embodies]
        for seat_id, seat in state.seats.items()
        if seat.embodies in by_entity
    }


def _world_of(store: EventStore, campaign_id: CampaignId) -> str:
    first = next(iter(store.read(campaign_id)))
    return str(first.payload.world)  # type: ignore[union-attr]


def create(
    store: EventStore,
    source_id: CampaignId,
    cont: Continuation | None = None,
    source: WorldFile | None = None,
    chain: dict[str, str] | None = None,
) -> CampaignId:
    """The successor of the ended season ``source_id``, from its world's continuation
    file (``cont`` and the ``source`` world when given). Asked again, it returns the
    same campaign and writes nothing. The opening is written to each seat as it is
    claimed (:func:`write_openings`): a successor starts with no seats."""
    name = _world_of(store, source_id)
    if cont is None:
        file = path(name)
        if not file.is_file():
            raise InterludeError(f"{name} has no continuation file.")
        cont = load(file)
    if source is None:
        source = cmp.load_world(cmp.world_path(name))
    found = problems(cont, source, chain)
    if found:
        raise InterludeError("; ".join(found))
    try:
        return season_carry.create(
            store, source_id, cont.successor_key, world=successor_world(cont, source)
        )
    except season_carry.CarryError as e:
        raise InterludeError(str(e)) from e


def _successor_of(store: EventStore, to: CampaignId) -> tuple[Continuation, WorldFile, Carry]:
    state = load_state(store, to)
    if state.continued_from is None:
        raise InterludeError("This game is not a second season.")
    source_state = load_state(store, state.continued_from)
    if source_state.carry is None:
        raise InterludeError("The season before holds no carry.")
    name = _world_of(store, state.continued_from)
    cont = load(path(name))
    source = cmp.load_world(cmp.world_path(name))
    return cont, successor_world(cont, source), source_state.carry


def openings(
    store: EventStore,
    to: CampaignId,
    cont: Continuation | None = None,
    world: WorldFile | None = None,
) -> dict[SeatId, str]:
    """Each claimed seat of the second season ``to`` and its opening: the public lines,
    then its own person's, chosen by what the season before carried. Only the carry
    decides; nothing the season before revealed reaches it."""
    state = load_state(store, to)
    if cont is None or world is None:
        cont, world, carry = _successor_of(store, to)
    else:
        if state.continued_from is None:
            raise InterludeError("This game is not a second season.")
        before = load_state(store, state.continued_from).carry
        if before is None:
            raise InterludeError("The season before holds no carry.")
        carry = before
    texts = opening(cont, carry)
    out: dict[SeatId, str] = {}
    for seat_id, person in sorted(_persons(world, state).items()):
        parts = [texts.get(PUBLIC_SCOPE, ""), texts.get(person, "")]
        text = "\n\n".join(p for p in parts if p)
        if text:
            out[seat_id] = text
    return out


def write_openings(
    store: EventStore,
    to: CampaignId,
    cont: Continuation | None = None,
    world: WorldFile | None = None,
) -> int:
    """Write the opening to each claimed seat of ``to`` that has not had it, private to
    that seat. Returns how many were written; asked again, it writes none."""
    texts = openings(store, to, cont, world)
    events = list(store.read(to))
    have = {e.event_id for e in events}
    state = load_state(store, to)
    seq = state.last_seq
    new: list[Event] = []
    for seat_id, text in texts.items():
        event_id = EventId(derived_id(to, "interlude-opening", seat_id))
        if event_id in have:
            continue
        seq += 1
        new.append(
            Event(
                event_id=event_id,
                campaign_id=to,
                seq=seq,
                tick=state.tick,
                scope=private_to(seat_id),
                payload=NarrationWritten(seat_id=seat_id, text=text),
                versions=cmp.versions(),
            )
        )
    if new:
        replay(events + new)
        store.append_all(new)
    return len(new)


__all__ = [
    "CONTINUATIONS_DIR",
    "AimBinding",
    "Branch",
    "Continuation",
    "InterludeError",
    "create",
    "load",
    "opening",
    "openings",
    "opens",
    "problems",
    "successor_world",
    "successors",
    "write_openings",
]
