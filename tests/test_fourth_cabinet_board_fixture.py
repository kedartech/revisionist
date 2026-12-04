"""The cabinet board's web fixture is the served response of a real compiled test world.

Eight seats of one game: the four cabinet offices, two offices added by world data alone, a seat
of Norra that holds no office and a seat of another nation. The test fails when the engine's
response drifts from the committed file; rewrite it with
``python -m tests.test_fourth_cabinet_board_fixture``.
"""

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from revisionist.core.ids import EntityId
from tests.test_fourth_cabinet_snapshot import agenda, books, lend, served
from tests.test_fourth_grammar import Table, appoints, grammar
from tests.test_fourth_remits import (
    CHANCELLOR,
    GENERAL,
    OBSERVERS,
    World,
    _citizen,
    cabinet,
    remitted,
)
from tests.test_fourth_rounds import bill, questions, rounds
from tests.test_office_question import BY_PERSON, office_on
from tests.test_posts import key_id, world

FIXTURE = Path(__file__).parents[1] / "web" / "test" / "fixtures" / "fourth-cabinet.json"
HOUSE, BENCH = key_id("pia"), key_id("rolf")
SEATS: tuple[EntityId, ...] = (*OBSERVERS, HOUSE, BENCH)


def two_offices(w: World) -> None:
    """Two more offices of Norra, each named and remitted by the world data alone."""
    _citizen(w, "pia", "Pia Holm", "test_house")
    _citizen(w, "rolf", "Rolf Lind", "test_bench")
    w["remits"] = [
        *w["remits"],
        {"post": "test_house", "channels": ["groups"]},
        {"post": "test_bench", "channels": []},
    ]


def build(tmp: Path) -> dict[str, Any]:
    decl = world(
        tmp,
        office_on(BY_PERSON),
        grammar,
        appoints,
        remitted(CHANCELLOR, GENERAL),
        cabinet,
        books,
        rounds,
        questions(bill()),
        agenda,
        lend("groups"),
        two_offices,
    )
    g = Table(decl, claimed=SEATS)
    return {g.state.entities[p].name: served(g, p) for p in SEATS}


def text(found: dict[str, Any]) -> str:
    return json.dumps(found, indent=1, sort_keys=True) + "\n"


def test_the_web_fixture_is_the_engine_s_response(tmp_path: Path) -> None:
    assert FIXTURE.read_text() == text(build(tmp_path))


if __name__ == "__main__":
    os.environ["REVISIONIST_MARK_SECRET"] = "12" * 32  # the one tests/conftest.py sets
    with tempfile.TemporaryDirectory() as tmp:
        FIXTURE.write_text(text(build(Path(tmp))))
    sys.stdout.write(f"wrote {FIXTURE}\n")
