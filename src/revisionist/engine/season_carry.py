"""The season carry (SNC): what a season hands its successor.

With ``season_carry`` on, ``season.end_season`` logs ``season_carried`` from the state as
it stands just before the reveal, so nothing the reveal grants is carried. ``prepare`` is
the allowlist: each nation's forces, office holders, posts, territory holders, laws
passed, arrangements, signed agreements and pools, and the ties between persons. Aims,
agenda, round and question cursors, seats, scores and reveal grants are not carried; what
was still pending is counted in ``Carry.left`` and goes no further.

``create`` makes the one successor season of an ended season whose world names its
``continuation``: a separate campaign compiled from that world, with an id derived from
the source and the continuation, then ``season_continued`` with the carry renamed to the
successor's ids. Its aims, agenda and knowledge are the new world's own; nothing the
source revealed goes with it. A successor has no successor of its own.
"""

from typing import Any

from revisionist.core import events as ev
from revisionist.core.events import Event
from revisionist.core.fold import replay
from revisionist.core.ids import CampaignId, EventId, derived_id
from revisionist.core.ontology import AssetKind, EntityKind, Phase
from revisionist.core.realism import kinds
from revisionist.core.realism.force_loan import Status as LoanStatus
from revisionist.core.realism.question import QuestionStatus
from revisionist.core.state import CarriedForce, Carry, Rule, State
from revisionist.core.visibility import PUBLIC
from revisionist.core.world import WorldFile
from revisionist.core.world_compile import compile_world, resolve_keys
from revisionist.engine import campaign as cmp
from revisionist.engine.store import EventStore, Sealer, load_state

LOAN_ENDED = frozenset({LoanStatus.REFUSED, LoanStatus.DONE})


def on(state: State) -> bool:
    return Rule.SEASON_CARRY in state.rules


def _forces(state: State) -> tuple[CarriedForce, ...]:
    """Each force still in play, where it stands and at its strength: not where it was
    bound for, and none lost or merged back into its parent."""
    return tuple(
        CarriedForce(
            feature_id=f.feature_id,
            side=f.side,
            piece=None if (kind := kinds.of(state, f)) is None else kind.key,
            tier=f.tier,
            places=f.places,
        )
        for f in sorted(state.features.values(), key=lambda f: f.feature_id)
        if kinds.is_force(state, f) and f.lost_on is None and f.rejoined_on is None
    )


def _persons(state: State) -> frozenset[str]:
    return frozenset(k for k, e in state.entities.items() if e.kind is EntityKind.PERSON)


def _laws(state: State) -> tuple[str, ...]:
    passed = []
    for law in state.laws:
        q = state.quantities.get(law.passed)
        if q is not None and q.value == 1:
            passed.append(law.key)
    return tuple(sorted(passed))


def _left(state: State) -> dict[str, int]:
    """How many of each pending thing the successor does not inherit."""
    counts = {
        "intents": len(state.pending),
        "held orders": len(state.held),
        "offers": len(state.agreements.offers),
        "questions": sum(
            1 for q in state.questions.values() if q.status is not QuestionStatus.DECIDED
        ),
        "loans": sum(1 for x in state.force_loans.values() if x.status not in LOAN_ENDED),
    }
    return {k: n for k, n in counts.items() if n}


def prepare(state: State) -> Carry:
    """The carry of ``state``, a season that has not yet been revealed."""
    persons = _persons(state)
    return Carry(
        source=state.campaign_id,
        tick=state.tick,
        day=state.in_world_date,
        forces=_forces(state),
        offices={
            k: a.controller for k, a in sorted(state.assets.items()) if a.kind is AssetKind.OFFICE
        },
        posts=dict(sorted(state.posts.items())),
        ties={
            k: r
            for k, r in sorted(state.relationships.items())
            if r.a in persons and r.b in persons
        },
        holders=dict(sorted(state.holders.items())),
        laws=_laws(state),
        arrangements=dict(sorted(state.arrangements.items())),
        agreements=dict(sorted(state.agreements.made.items())),
        pools=dict(sorted(state.economy.pools.items())),
        left=_left(state),
    )


class CarryError(ValueError):
    """No successor season can be made. The message is safe to show the host."""


def successor_id(source_id: CampaignId, continuation: str) -> CampaignId:
    return CampaignId(derived_id(source_id, "continuation", continuation))


def _renames(world: WorldFile, source_id: CampaignId, to: CampaignId) -> dict[str, str]:
    """Each id the source gave a key the successor's world declares -> the successor's."""
    old, new = resolve_keys(world, source_id), resolve_keys(world, to)
    renames = {old[k]: new[k] for k in new}
    for p in world.pacts:
        renames[derived_id(source_id, "pact", p.key)] = derived_id(to, "pact", p.key)
    return renames


def _renamed(value: Any, renames: dict[str, str]) -> Any:
    if isinstance(value, str):
        return renames.get(value, value)
    if isinstance(value, dict):
        return {_renamed(k, renames): _renamed(v, renames) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, renames) for v in value]
    return value


def _carried(carry: Carry, renames: dict[str, str]) -> Carry:
    """The carry under the successor's ids. A force the new world does not declare (one
    split off in play) stays behind and is counted in ``left``."""
    kept = tuple(f for f in carry.forces if f.feature_id in renames)
    left = dict(carry.left)
    if len(kept) < len(carry.forces):
        left["forces"] = len(carry.forces) - len(kept)
    body = carry.model_copy(update={"forces": kept, "left": left}).model_dump(mode="json")
    source = body.pop("source")
    return Carry.model_validate({**_renamed(body, renames), "source": source})


def create(
    store: EventStore, source_id: CampaignId, continuation: str, world: WorldFile | None = None
) -> CampaignId:
    """The successor of the ended season ``source_id``, compiled from the world its own
    names as its ``continuation`` (``worlds/<continuation>.yaml`` unless ``world`` is
    given). Asked again, it returns the same campaign and writes nothing. The caller has
    checked that the source's host asks."""
    source = load_state(store, source_id)
    if not on(source):
        raise CarryError("This game's world does not carry its season into another.")
    if source.continued_from is not None:
        raise CarryError("This game is already a second season; it has no successor.")
    if source.phase is not Phase.SEASON_OVER or source.carry is None:
        raise CarryError("The season has not ended yet.")
    if source.continuation is None:
        raise CarryError("This game's world names no next season.")
    if continuation != source.continuation:
        raise CarryError(f"The next season is {source.continuation!r}, not {continuation!r}.")
    to = successor_id(source_id, continuation)
    if to in store.campaign_ids():
        return to
    if world is None:
        world = cmp.load_world(cmp.world_path(continuation))
    if world.world != continuation:
        raise CarryError(f"The world file is {world.world!r}, not {continuation!r}.")
    events = compile_world(world, to, cmp.versions())
    carry = _carried(source.carry, _renames(world, source_id, to))
    state = replay(events)
    events.append(
        Event(
            event_id=EventId(derived_id(to, "season-continued")),
            campaign_id=to,
            seq=state.last_seq + 1,
            tick=state.tick,
            scope=PUBLIC,
            payload=ev.SeasonContinued(carry=carry),
            versions=cmp.versions(),
        )
    )
    replay(events)
    sealer: Sealer | None = getattr(store, "sealer", None)
    if sealer is not None:
        sealer.begin(to)
    store.append_all(events)
    return to


__all__ = ["CarryError", "create", "on", "prepare", "successor_id"]
