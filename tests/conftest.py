import os
from collections.abc import Iterator, Mapping

import pytest

from revisionist.engine.discord import rest
from tests import pg

# The Postgres harness reads these; everything else under REVISIONIST_ is the caller's.
KEEP_ENV = {"REVISIONIST_TEST_PG_ADMIN_DSN", "REVISIONIST_REQUIRE_PG"}


@pytest.fixture(scope="session")
def pg_cluster() -> Iterator[pg.Cluster]:
    yield from pg.cluster_fixture()


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--ci-part",
        action="append",
        default=[],
        metavar="FILE:K/N",
        help="keep only part K of N of FILE's tests (scripts/ci_shard.py prints these)",
    )


def _part(spec: str) -> tuple[str, int, int]:
    path, sep, frac = spec.rpartition(":")
    k, slash, n = frac.partition("/")
    if not (sep and slash and k.isdigit() and n.isdigit() and 1 <= int(k) <= int(n)):
        raise pytest.UsageError(f"--ci-part wants FILE:K/N with 1 <= K <= N, not {spec!r}")
    return path, int(k), int(n)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """A CI part of a split file keeps every N-th of the file's tests, from the K-th on.

    The file is collected whole in each of its shards, in the same order, so the N parts
    together hold each of its tests exactly once.
    """
    parts = [_part(s) for s in config.getoption("--ci-part")]
    if not parts:
        return
    keep: list[pytest.Item] = []
    dropped: list[pytest.Item] = []
    seen = {path: 0 for path, _, _ in parts}
    for item in items:
        path = item.nodeid.split("::", 1)[0]
        if path not in seen:
            keep.append(item)
            continue
        _, k, n = next(p for p in parts if p[0] == path)
        index = seen[path]
        seen[path] += 1
        (keep if index % n == k - 1 else dropped).append(item)
    if missing := [path for path, count in seen.items() if not count]:
        raise pytest.UsageError(f"--ci-part names files with no collected tests: {missing}")
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = keep


@pytest.fixture
def pg_db(pg_cluster: pg.Cluster) -> Iterator[pg.PgDb]:
    yield from pg.db_fixture(pg_cluster)


@pytest.fixture(autouse=True)
def clean_revisionist_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """A sourced ``revisionist.env`` in the shell would redirect paths and Discord."""
    for name in list(os.environ):
        if name.startswith("REVISIONIST_") and name not in KEEP_ENV:
            monkeypatch.delenv(name)
    monkeypatch.setenv("REVISIONIST_MARK_SECRET", "12" * 32)


@pytest.fixture(autouse=True)
def no_discord_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real HTTP client fails every test that reaches it."""

    def refuse(
        self: rest.UrllibHttp, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        raise AssertionError(f"a test tried to reach Discord: {method} {url}")

    monkeypatch.setattr(rest.UrllibHttp, "request", refuse)
