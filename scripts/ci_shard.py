"""Print the test files of one CI shard, one per line.

Every test file pytest would collect under ``tests/`` lands in exactly one shard.
Files are spread by their recorded run time (``scripts/ci_timings.json``, seconds per
file) so the shards finish at about the same time. A file with no recorded time counts
as the median recorded file, so a new test file joins a shard with no edit here or in
the workflow.

    python3 scripts/ci_shard.py --total 6 --index 0

A file named in ``SPLIT`` is too heavy for one shard, so it is cut into parts that land
in different shards. A part is printed as the file plus a ``--ci-part=FILE:K/N`` option;
``tests/conftest.py`` reads that option and keeps the file's K-th of every N tests, so
each test of the file runs in exactly one shard.

To refresh the timings from a full run's
``pytest --durations=0 --durations-min=0`` output:

    python3 scripts/ci_shard.py --record durations.txt

Standard library only: CI runs it before the project's environment exists.
"""

import argparse
import json
import re
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMINGS = Path(__file__).resolve().parent / "ci_timings.json"
PATTERNS = ("test_*.py", "*_test.py")
DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)s\s+(?:setup|call|teardown)\s+([^\s:]+\.py)::")
# The option tests/conftest.py reads to keep one part of a split file.
PART_OPTION = "--ci-part"
# Files too heavy for one shard, and how many parts each is cut into.
SPLIT: dict[str, int] = {"tests/test_written_order_parity.py": 3}


def test_files(root: Path) -> list[str]:
    """The files pytest's default ``python_files`` patterns match under ``root/tests``."""
    found = {p for pattern in PATTERNS for p in (root / "tests").rglob(pattern) if p.is_file()}
    return sorted(p.relative_to(root).as_posix() for p in found)


def load_timings(path: Path) -> dict[str, float]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text())
    return {str(k): float(v) for k, v in data.items()}


def units(files: Sequence[str], split_files: Mapping[str, int], total: int) -> list[str]:
    """Each file once, except a file in ``split_files``: one ``FILE:K/N`` per part.

    A file is cut into at most ``total`` parts, since no shard takes two parts of one file.
    """
    out: list[str] = []
    for f in files:
        n = min(split_files.get(f, 1), total)
        out += [f] if n <= 1 else [f"{f}:{k}/{n}" for k in range(1, n + 1)]
    return out


def unit_file(unit: str) -> str:
    return unit.split(":", 1)[0]


def split(
    files: Sequence[str],
    timings: Mapping[str, float],
    total: int,
    split_files: Mapping[str, int] | None = None,
) -> list[list[str]]:
    """Longest first onto the lightest shard; ties go to the lower index and the earlier path.

    A part of a split file weighs its share of the file and never joins a shard that
    already holds a part of the same file. Each shard's units come back sorted, so the
    same inputs always give the same shards.
    """
    if total < 1:
        raise ValueError("total must be at least 1")
    known = [timings[f] for f in files if f in timings]
    fallback = statistics.median(known) if known else 1.0
    all_units = units(files, SPLIT if split_files is None else split_files, total)
    per_file = {unit_file(u): 0 for u in all_units}
    for u in all_units:
        per_file[unit_file(u)] += 1
    weight = {u: timings.get(unit_file(u), fallback) / per_file[unit_file(u)] for u in all_units}
    loads = [0.0] * total
    shards: list[list[str]] = [[] for _ in range(total)]
    for u in sorted(all_units, key=lambda u: (-weight[u], u)):
        free = [i for i in range(total) if unit_file(u) not in map(unit_file, shards[i])]
        i = min(free, key=lambda i: (loads[i], i))
        shards[i].append(u)
        loads[i] += weight[u]
    return [sorted(s) for s in shards]


def pytest_args(shard: Sequence[str]) -> list[str]:
    """The pytest arguments for one shard: each file once, each part as its option."""
    opts = [f"{PART_OPTION}={u}" for u in shard if u != unit_file(u)]
    return [*opts, *(unit_file(u) for u in shard)]


def parse_durations(text: str) -> dict[str, float]:
    """Seconds per test file, summed over every setup, call and teardown line."""
    per_file: dict[str, float] = {}
    for line in text.splitlines():
        m = DURATION.match(line)
        if m:
            per_file[m.group(2)] = per_file.get(m.group(2), 0.0) + float(m.group(1))
    return {f: round(s, 2) for f, s in sorted(per_file.items())}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the test files of one CI shard.")
    parser.add_argument("--total", type=int, help="number of shards")
    parser.add_argument("--index", type=int, help="this shard, counted from 0")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    parser.add_argument("--timings", type=Path, default=TIMINGS, help=argparse.SUPPRESS)
    parser.add_argument("--record", type=Path, metavar="LOG", help="rewrite the timings file")
    args = parser.parse_args(argv)

    if args.record is not None:
        timings = parse_durations(args.record.read_text())
        if not timings:
            print(f"no duration lines in {args.record}", file=sys.stderr)
            return 2
        args.timings.write_text(json.dumps(timings, indent=1, sort_keys=True) + "\n")
        print(f"{len(timings)} files written to {args.timings}")
        return 0

    if args.total is None or args.index is None:
        parser.error("--total and --index are required")
    if not 0 <= args.index < args.total:
        parser.error("--index must be at least 0 and below --total")
    files = test_files(args.root)
    shard = split(files, load_timings(args.timings), args.total)[args.index]
    if not shard:
        # An empty argument list would make pytest run the whole suite.
        print(f"shard {args.index} of {args.total} is empty", file=sys.stderr)
        return 2
    print("\n".join(pytest_args(shard)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
