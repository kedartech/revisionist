"""The fourth run's sourced portraits and per-person openings, checked as content.

The shipped sidecar ``worlds/dossiers/autumn-1941.yaml`` and ``web/assets/portraits/SOURCES.md``
are one manifest: every portrait a person names is a file that exists, carries a credit and has a
source row; a person without a cleared portrait keeps initials; an opening is two paragraphs that
belong to that person alone; nothing in the loader or the Begin path reaches for the network.
"""

import ast
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from revisionist.core.ids import EntityId
from revisionist.core.world_compile import object_id
from revisionist.engine import campaign as cmp
from revisionist.engine.store import MemoryStore, load_state
from revisionist.engine.web import dossiers

WORLD = "autumn-1941"
ROOT = dossiers.ROOT
SIDECAR = ROOT / "worlds" / "dossiers" / f"{WORLD}.yaml"
PORTRAITS = ROOT / "web" / "assets" / "portraits"
SOURCES = PORTRAITS / "SOURCES.md"
SHARED = "[proposed] A fixture morning for every seat."

# People whose portrait is still owed: no cleared file has arrived, so the client draws initials.
OWED = frozenset(
    {
        "king",
        "tovey",
        "doenitz",
        "yamamoto",
        "iachino",
        "timoshenko",
        "xue_yue",
        "ryti",
        "mannerheim",
    }
)
FETCHING_MODULES = frozenset(
    {"urllib", "http.client", "requests", "httpx", "aiohttp", "socket", "ftplib", "urllib3"}
)
FETCHING_TOPS = frozenset(m for m in FETCHING_MODULES if "." not in m)


def raw_people() -> dict[str, dict[str, Any]]:
    doc = yaml.safe_load(SIDECAR.read_text(encoding="utf-8"))
    return {str(k): v for k, v in doc["people"].items()}


def source_rows() -> dict[str, str]:
    """``{file name: its row}`` for each portrait row in SOURCES.md."""
    rows: dict[str, str] = {}
    for line in SOURCES.read_text(encoding="utf-8").splitlines():
        found = re.match(r"\|\s*`([a-z0-9-]+\.(?:jpg|png|webp))`\s*\|(.*)", line)
        if found:
            rows[found.group(1)] = found.group(2)
    return rows


def owed_section() -> str:
    text = SOURCES.read_text(encoding="utf-8")
    head = "## Portraits owed"
    return text.split(head, 1)[1] if head in text else ""


def fixture_sidecar(tmp: Path, people: dict[str, Any]) -> Path:
    doc = {
        "world": WORLD,
        "setting": {"crawl": ["Crawl."], "dates": [], "shared_opening": SHARED},
        "people": people,
    }
    (tmp / f"{WORLD}.yaml").write_text(yaml.safe_dump(doc, sort_keys=False))
    return tmp


def paragraphs_of(key: str) -> list[str]:
    return [f"[proposed] {key} first.", f"[proposed] {key} second."]


# --- rule 1: seventeen openings, each person's own --------------------------------------


def test_the_sidecar_covers_seventeen_people_and_loads_clean() -> None:
    people, _ = dossiers.load(WORLD)
    assert len(people) == 17
    assert set(people) == set(raw_people())


def test_each_of_seventeen_seats_is_served_its_own_two_paragraphs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = list(raw_people())
    fixture_sidecar(tmp_path, {key: {"bio": "A.", "opening": paragraphs_of(key)} for key in keys})
    monkeypatch.setattr(dossiers, "SIDECAR_DIR", tmp_path)
    store = MemoryStore()
    cid = cmp.new_campaign(store, cmp.load_world(cmp.world_path(WORLD)))
    state, events = load_state(store, cid), list(store.read(cid))
    for key in keys:
        got = dossiers.opening_for(
            state, events, EntityId(object_id(state.campaign_id, "entity", key))
        )
        assert got == [SHARED, *paragraphs_of(key)], key


def test_a_shipped_opening_belongs_to_one_person_and_is_not_fixture_copy() -> None:
    seen: dict[str, str] = {}
    for key, raw in raw_people().items():
        for text in raw.get("opening") or []:
            assert "[proposed]" not in text, f"{key}: proposed copy shipped as content"
            assert text not in seen, f"{key} repeats a paragraph of {seen.get(text)}"
            seen[text] = key
    shared = (yaml.safe_load(SIDECAR.read_text(encoding="utf-8"))["setting"]).get("shared_opening")
    assert shared is None or "[proposed]" not in shared


def test_a_person_without_an_approved_opening_keeps_the_crawl() -> None:
    people = raw_people()
    state_events = MemoryStore()
    cid = cmp.new_campaign(state_events, cmp.load_world(cmp.world_path(WORLD)))
    state, events = load_state(state_events, cid), list(state_events.read(cid))
    for key, raw in people.items():
        if not raw.get("opening"):
            eid = EntityId(object_id(state.campaign_id, "entity", key))
            assert dossiers.opening_for(state, events, eid) == [], key


# --- rule 2: portraits are sourced, or the person keeps initials --------------------------


def test_every_named_portrait_is_a_file_with_a_credit_and_a_source_row() -> None:
    rows = source_rows()
    for key, raw in raw_people().items():
        portrait = raw.get("portrait")
        if portrait is None:
            assert raw.get("credit") is None, f"{key}: credit with no portrait"
            continue
        assert (PORTRAITS / portrait).is_file(), f"{key}: {portrait} missing"
        assert (raw.get("credit") or "").strip(), f"{key}: {portrait} has no credit"
        assert portrait in rows, f"{key}: {portrait} has no row in SOURCES.md"
        assert re.search(r"[Pp]ublic domain|CC BY", rows[portrait]), f"{key}: no licence"


def test_every_source_row_and_every_portrait_file_agree() -> None:
    rows = source_rows()
    on_disk = {p.name for p in PORTRAITS.iterdir() if p.suffix in {".jpg", ".png", ".webp"}}
    assert set(rows) == on_disk
    for name, row in rows.items():
        assert "commons.wikimedia.org/wiki/File:" in row, name


def test_a_portrait_is_never_shared_between_two_people() -> None:
    named = [raw["portrait"] for raw in raw_people().values() if raw.get("portrait")]
    assert len(named) == len(set(named))


def test_the_nine_owed_portraits_keep_initials_and_are_written_down() -> None:
    people = raw_people()
    owed = {key for key, raw in people.items() if raw.get("portrait") is None}
    assert owed == OWED
    section = owed_section()
    for key in OWED:
        assert f"`{key}`" in section, f"{key} is not listed as owed in SOURCES.md"


# --- rule 3: nothing is fetched at Begin time --------------------------------------------


def imported_modules(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{a.name}" for a in node.names)
    return {
        name for name in found if name.split(".")[0] in FETCHING_TOPS or name in FETCHING_MODULES
    }


@pytest.mark.parametrize("name", ["dossiers.py", "new_game_api.py"])
def test_the_opening_path_imports_nothing_that_reaches_the_network(name: str) -> None:
    path = Path(dossiers.__file__).with_name(name)
    assert imported_modules(path) == set()


def test_no_sidecar_field_is_a_url() -> None:
    text = SIDECAR.read_text(encoding="utf-8")
    assert not re.search(r"https?://|ftp://", text)
    for raw in raw_people().values():
        portrait = raw.get("portrait")
        assert portrait is None or dossiers.PORTRAIT_NAME.fullmatch(portrait)
