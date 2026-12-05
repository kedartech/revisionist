"""Acts on a nation's own groups (GAC), read with ``group_actions`` on.

An office may appeal to one of its own nation's groups, concede to it or suppress it, as
one of the grammar's acts on a group (``political_action``): filed as a sealed intent and
resolved at its round in the grammar's fixed order. The act names the group by
``object_id``. The world's table (``groups.GroupAct``) says, for each verb on each group,
which offices may take it and the points it moves each of the nation's groups by: the
group acted on, and the others it costs. Nothing else is read or kept: support moves only
through ``groups.shift``, each move a ``group_moved`` scoped as every other one is (with
``office_remits`` on, to the seats whose remit opens the nation's groups), and no group's
votes, stances or prices are shown.

A seat takes at most one act on a group a round: of its own acts on that group for that
round, the one with the least key. Another nation's group, an office the table does not
name, a verb the table does not declare, and the rule off are all refused alike.
"""

from datetime import date

from revisionist.core import events as ev
from revisionist.core.ids import AssetId, EntityId, SeatId
from revisionist.core.realism import groups, posts
from revisionist.core.realism.effect import ActObject, ActRequest, ActVerb
from revisionist.core.realism.war import polity_of
from revisionist.core.state import Rule, State

CAUSE: dict[ActVerb, groups.Cause] = {
    ActVerb.APPEAL: groups.Cause.APPEALED,
    ActVerb.CONCEDE: groups.Cause.CONCEDED,
    ActVerb.SUPPRESS: groups.Cause.SUPPRESSED,
}
"""Why support moved, by the verb that moved it."""


def on(state: State) -> bool:
    """Whether acts on groups are taken in this game: ``group_actions`` and ``groups`` on."""
    return Rule.GROUP_ACTIONS in state.rules and groups.on(state)


def object_id(nation: EntityId, group: str) -> str:
    """How an act names a nation's group."""
    return f"{nation}/{group}"


def declared(state: State, nation: EntityId, group: str, verb: ActVerb) -> groups.GroupAct | None:
    """What ``verb`` on the nation's ``group`` does, by the world's table, or None."""
    return next(
        (a for a in state.groups.acts.get(nation, ()) if a.group == group and a.verb is verb),
        None,
    )


def _first(state: State, seat: SeatId, request: ActRequest) -> bool:
    """Whether the request is the seat's one act on its group for its round: the least
    key of those filed. An act not yet filed passes, so the reply to a filing never
    depends on what the seat filed before it."""
    keys = {
        a.request.key
        for a in state.political_acts.values()
        if a.actor == seat
        and a.request.object is ActObject.GROUP
        and a.request.object_id == request.object_id
        and a.request.round == request.round
    }
    return request.key not in keys or request.key == min(keys)


def act(
    state: State, seat: SeatId, holder: EntityId | None, request: ActRequest, day: date
) -> list[ev.Payload] | None:
    """The moves of an appeal, a concession or a suppression the seat's person may take
    today, in the table's order; None when it may not. The act's own group's move comes
    with the moves it costs the others."""
    if not on(state) or holder is None or "/" not in request.object_id:
        return None
    nation, key = request.object_id.split("/", 1)
    if polity_of(state, holder) != nation:
        return None
    table = declared(state, EntityId(nation), key, request.verb)
    if table is None or not any(posts.holder(state, AssetId(p)) == holder for p in table.posts):
        return None
    if not _first(state, seat, request):
        return None
    cause = CAUSE[request.verb]
    return [
        groups.shift(state, EntityId(nation), group, change, cause, day)
        for group, change in table.moves.items()
    ]


__all__ = ["CAUSE", "act", "declared", "object_id", "on"]
