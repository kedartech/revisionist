"""The CI shard split: every test file in exactly one shard, in a stable order."""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci_shard.py"


def shard() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ci_shard", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tree(root: Path, *names: str) -> Path:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    return root


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, list[str]]:
    code = shard().main(list(args))
    return code, capsys.readouterr().out.split()


@pytest.mark.parametrize("total", [1, 2, 3, 4, 5, 8])
def test_every_repo_test_file_lands_in_exactly_one_shard(total: int) -> None:
    m = shard()
    files = m.test_files(ROOT)
    shards = m.split(files, m.load_timings(m.TIMINGS), total)
    flat = [u for s in shards for u in s]
    assert len(shards) == total
    assert flat == list(dict.fromkeys(flat)), "a unit is in two shards"
    assert sorted(flat) == sorted(m.units(files, m.SPLIT, total))
    assert sorted(set(map(m.unit_file, flat))) == files
    for s in shards:
        assert len(set(map(m.unit_file, s))) == len(s), "a shard holds two parts of one file"
    assert "tests/test_ci_shard.py" in files
    assert all(s for s in shards)


def test_the_split_files_are_repo_test_files() -> None:
    m = shard()
    assert set(m.SPLIT) <= set(m.test_files(ROOT))
    assert all(n >= 2 for n in m.SPLIT.values())


def test_a_split_file_is_cut_into_parts_on_different_shards() -> None:
    m = shard()
    timings = {"tests/test_big.py": 30.0, "tests/test_a.py": 9.0, "tests/test_b.py": 1.0}
    shards = m.split(sorted(timings), timings, 3, {"tests/test_big.py": 3})
    assert shards == [
        ["tests/test_a.py", "tests/test_big.py:1/3"],
        ["tests/test_b.py", "tests/test_big.py:2/3"],
        ["tests/test_big.py:3/3"],
    ]


def test_a_file_is_never_cut_into_more_parts_than_shards() -> None:
    m = shard()
    timings = {"tests/test_big.py": 30.0, "tests/test_a.py": 1.0}
    big = {"tests/test_big.py": 5}
    assert m.split(sorted(timings), timings, 1, big) == [["tests/test_a.py", "tests/test_big.py"]]
    two = m.split(sorted(timings), timings, 2, big)
    assert sorted(u for s in two for u in s) == [
        "tests/test_a.py",
        "tests/test_big.py:1/2",
        "tests/test_big.py:2/2",
    ]


def test_a_split_with_parts_is_stable() -> None:
    m = shard()
    files = [f"tests/test_{i:02}.py" for i in range(20)]
    timings = {f: float(i % 7) for i, f in enumerate(files)}
    parts = {"tests/test_06.py": 3, "tests/test_13.py": 2}
    first = m.split(files, timings, 4, parts)
    assert m.split(list(reversed(files)), dict(reversed(timings.items())), 4, parts) == first
    assert m.split(files, timings, 4, parts) == first
    assert all(s == sorted(s) for s in first)


def test_a_part_is_printed_as_its_option_and_its_file_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tree(tmp_path / "repo", "tests/test_a.py", "tests/test_big.py")
    timings = tmp_path / "timings.json"
    timings.write_text(json.dumps({"tests/test_a.py": 1.0, "tests/test_big.py": 10.0}))
    m = shard()
    monkeypatch.setattr(m, "SPLIT", {"tests/test_big.py": 2})
    common = ["--root", str(root), "--timings", str(timings), "--total", "2"]
    outs = []
    for i in range(2):
        assert m.main([*common, "--index", str(i)]) == 0
        outs.append(capsys.readouterr().out.split())
    assert outs == [
        ["--ci-part=tests/test_big.py:1/2", "tests/test_a.py", "tests/test_big.py"],
        ["--ci-part=tests/test_big.py:2/2", "tests/test_big.py"],
    ]


class _Item:
    def __init__(self, nodeid: str) -> None:
        self.nodeid = nodeid


class _Config:
    def __init__(self, parts: list[str]) -> None:
        self.parts = parts
        self.deselected: list[_Item] = []
        self.hook = self

    def getoption(self, name: str) -> list[str]:
        assert name == "--ci-part"
        return self.parts

    def pytest_deselected(self, items: list[_Item]) -> None:
        self.deselected += items


def _keep(parts: list[str], ids: list[str]) -> list[str]:
    from tests import conftest

    items = [_Item(i) for i in ids]
    conftest.pytest_collection_modifyitems(_Config(parts), items)  # type: ignore[arg-type]
    return [i.nodeid for i in items]


def test_the_parts_of_a_file_hold_each_of_its_tests_once() -> None:
    big = [f"tests/test_big.py::test_x[{i}]" for i in range(7)]
    other = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]
    ids = [other[0], *big, other[1]]
    kept = [_keep([f"tests/test_big.py:{k}/3"], ids) for k in (1, 2, 3)]
    assert all(other[0] in k and other[1] in k for k in kept)
    flat = [i for k in kept for i in k if i not in other]
    assert sorted(flat) == sorted(big) and len(flat) == len(big)
    assert [len(k) - len(other) for k in kept] == [3, 2, 2]
    assert _keep([], ids) == ids


@pytest.mark.parametrize("spec", ["tests/test_big.py", "tests/test_big.py:0/3", "x:4/3", ":1/x"])
def test_a_malformed_part_is_refused(spec: str) -> None:
    with pytest.raises(pytest.UsageError):
        _keep([spec], ["tests/test_big.py::test_x"])


def test_a_part_of_a_file_with_no_tests_is_refused() -> None:
    with pytest.raises(pytest.UsageError, match="no collected tests"):
        _keep(["tests/test_gone.py:1/2"], ["tests/test_a.py::test_one"])


def test_the_recorded_times_cover_most_of_the_repo_test_files() -> None:
    m = shard()
    files = m.test_files(ROOT)
    timed = [f for f in files if f in m.load_timings(m.TIMINGS)]
    assert len(timed) * 4 >= len(files) * 3, f"{len(timed)} of {len(files)} test files have a time"


def test_the_files_are_the_ones_pytest_collects(tmp_path: Path) -> None:
    root = tree(
        tmp_path,
        "tests/test_a.py",
        "tests/b_test.py",
        "tests/sub/test_c.py",
        "tests/conftest.py",
        "tests/handwritten.py",
        "tests/recordings/test_data.json",
        "src/test_not_here.py",
    )
    assert shard().test_files(root) == ["tests/b_test.py", "tests/sub/test_c.py", "tests/test_a.py"]


def test_the_split_is_stable_and_each_shard_is_sorted() -> None:
    m = shard()
    files = [f"tests/test_{i:02}.py" for i in range(20)]
    timings = {f: float(i % 7) for i, f in enumerate(files)}
    first = m.split(files, timings, 4)
    assert m.split(list(reversed(files)), dict(reversed(timings.items())), 4) == first
    assert all(s == sorted(s) for s in first)


def test_the_split_balances_by_recorded_time() -> None:
    m = shard()
    timings = {"tests/test_big.py": 10.0, "tests/test_a.py": 4.0, "tests/test_b.py": 3.0}
    timings |= {"tests/test_c.py": 3.0}
    assert m.split(sorted(timings), timings, 2) == [
        ["tests/test_big.py"],
        ["tests/test_a.py", "tests/test_b.py", "tests/test_c.py"],
    ]


def test_a_new_file_is_picked_up_with_no_timing_or_edit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tree(tmp_path / "repo", "tests/test_a.py", "tests/test_b.py", "tests/test_c.py")
    timings = tmp_path / "timings.json"
    timings.write_text(json.dumps({"tests/test_a.py": 5.0, "tests/test_b.py": 1.0}))
    common = ["--root", str(root), "--timings", str(timings), "--total", "2"]
    before = [run(capsys, *common, "--index", str(i))[1] for i in range(2)]
    tree(root, "tests/test_new.py")
    after = [run(capsys, *common, "--index", str(i))[1] for i in range(2)]
    assert sorted(f for s in before for f in s) == [
        "tests/test_a.py",
        "tests/test_b.py",
        "tests/test_c.py",
    ]
    assert sum(s.count("tests/test_new.py") for s in after) == 1
    assert sorted(f for s in after for f in s) == sorted(
        [*before[0], *before[1], "tests/test_new.py"]
    )


def test_an_empty_shard_is_refused_rather_than_running_everything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tree(tmp_path, "tests/test_only.py")
    args = ["--root", str(root), "--timings", str(tmp_path / "none.json"), "--total", "2"]
    assert run(capsys, *args, "--index", "0") == (0, ["tests/test_only.py"])
    assert run(capsys, *args, "--index", "1") == (2, [])


def test_record_sums_each_files_setup_call_and_teardown(tmp_path: Path) -> None:
    log = tmp_path / "durations.txt"
    log.write_text(
        "============ slowest durations ============\n"
        "2.50s setup    tests/test_pg.py::test_one\n"
        "1.25s call     tests/test_pg.py::test_one\n"
        "0.25s teardown tests/test_pg.py::test_two[a-b]\n"
        "0.10s call     tests/sub/test_x.py::TestK::test_y\n"
        "1 passed in 4.10s\n"
    )
    out = tmp_path / "timings.json"
    assert shard().main(["--record", str(log), "--timings", str(out)]) == 0
    assert json.loads(out.read_text()) == {"tests/sub/test_x.py": 0.1, "tests/test_pg.py": 4.0}


WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SHARD_COUNT = 8
# Timed on rook 2026-12-05 (four shards at once), the suite records about 7850 s, so an even
# eight-way split is about 980 s per shard. CI ran about 1.6x to 1.8x slower than rook, so
# 1000 s is about 27 to 30 of the job's 40 minutes.
HEAVIEST_RECORDED_SECONDS = 1000


def workflow_shards() -> list[int]:
    text = WORKFLOW.read_text()
    job = text.split("\n  pytest:\n", 1)[1].split("\n  browser:", 1)[0]
    match = re.search(r"^\s+shard:\s*\[([^\]]*)\]", job, re.MULTILINE)
    assert match is not None, "the pytest job has no shard list"
    return [int(n) for n in match.group(1).split(",")]


def test_the_workflow_shard_list_is_the_eight_way_split() -> None:
    assert workflow_shards() == list(range(1, SHARD_COUNT + 1))


def test_the_heaviest_shard_stays_well_under_the_job_limit() -> None:
    m = shard()
    timings = m.load_timings(m.TIMINGS)
    shards = m.split(m.test_files(ROOT), timings, len(workflow_shards()))

    def seconds(unit: str) -> float:
        parts = int(unit.rsplit("/", 1)[1]) if unit != m.unit_file(unit) else 1
        return float(timings.get(m.unit_file(unit), 0.0)) / parts

    heaviest = max(sum(map(seconds, s)) for s in shards)
    assert heaviest <= HEAVIEST_RECORDED_SECONDS, f"heaviest shard records {heaviest:.0f}s"
