"""Every YAML file the repo ships reads the same under libyaml as under the pure-Python parser.

The engine parses worlds and dossiers with libyaml when PyYAML has it, because the pure
parser is most of the time a game load takes. These tests prove the faster parser yields
the same data, file by file.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from revisionist.engine import campaign
from revisionist.engine.web import dossiers

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = sorted(
    path
    for top in ("worlds", "tests", ".github")
    for pattern in ("*.yaml", "*.yml")
    for path in (ROOT / top).rglob(pattern)
)
FAST: Any = getattr(yaml, "CSafeLoader", None)
needs_libyaml = pytest.mark.skipif(FAST is None, reason="PyYAML is built without libyaml")


def _read(text: str, loader: Any) -> tuple[str, Any]:
    try:
        return "ok", yaml.load(text, Loader=loader)
    except yaml.YAMLError as err:
        return "error", type(err).__name__


def test_the_world_files_are_among_those_compared() -> None:
    assert ROOT / "worlds" / "autumn-1941.yaml" in SHIPPED
    assert ROOT / ".github" / "workflows" / "ci.yml" in SHIPPED


@needs_libyaml
@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: str(p.relative_to(ROOT)))
def test_libyaml_and_the_pure_parser_agree(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    fast, pure = _read(text, FAST), _read(text, yaml.SafeLoader)
    assert fast == pure
    # ``==`` holds across 1, 1.0 and True; the repr also tells the types and key order apart.
    assert repr(fast) == repr(pure)


def test_the_engine_reads_with_libyaml_when_present() -> None:
    expected = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    assert campaign._Loader is expected
    assert dossiers._Loader is expected
