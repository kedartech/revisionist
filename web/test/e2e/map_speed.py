"""The map speed bench: how long the territory map freezes on each gesture.

    python web/test/e2e/map_speed.py BASE_URL OUT_DIR [--slowdown 1,4] [--reps 3]

Run against `web/test/e2e/serve_canned.py` on a throwaway database (no model calls); it files no
order. Signs up, starts a fresh Autumn 1941 game as Franklin D. Roosevelt, and on the map's
Military layer times five gestures, each `--reps` times at each processor slowdown: tapping a
piece (select), Escape back off it (deselect), opening a stack (fan), picking a piece up and
carrying it over the map (lift, then carry; the carry is cancelled with Escape) and the end of a
pan. For each it records the longest task (the browser reports tasks of 50 ms or more; 0 means
none), the longest gap between frames, and the top functions of a CPU profile, and writes them
to OUT_DIR/results.json. Needs Playwright with Chromium (the Playwright image) and the smoke
script beside it, whose sign-up and new-game steps it reuses.
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import CDPSession, Page, sync_playwright

SETTLE_MS = 1200  # how long after a gesture its tasks and frames are counted
OWN_FANNED = "western_atlantic"  # the stack opened first, whose piece is tapped and carried
OWN_CLOSED = "central_pacific"  # the stack opened and closed for the fan timing
PIECE = "Atlantic Fleet carriers"
TOP = 8

WATCH = """() => {
  if (window.__ms) { window.__ms.tasks = []; window.__ms.frames = []; return; }
  window.__ms = { tasks: [], frames: [] };
  new PerformanceObserver((l) => {
    for (const e of l.getEntries()) window.__ms.tasks.push([e.startTime, e.duration]);
  }).observe({ type: 'longtask' });
  const tick = (t) => { window.__ms.frames.push(t); requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
}"""
SINCE = """(t0) => {
  const tasks = window.__ms.tasks.filter(([s]) => s >= t0).map(([, d]) => d);
  const f = window.__ms.frames.filter((t) => t >= t0);
  const gaps = f.slice(1).map((t, i) => t - f[i]);
  return { tasks, gaps };
}"""


def setup(page: Page, base: str) -> None:
    """A fresh account and a fresh 1941 game as Roosevelt, through the opening to the map."""
    import realism_smoke as rs

    report: dict[str, object] = {}
    page.goto(base + "/")
    page.get_by_role("link", name="Create an account").click()
    page.get_by_role("heading", name="Create an account").wait_for()
    page.get_by_label("Handle").fill(f"mapspeed{int(time.time()) % 100000}")
    page.get_by_label("Password").fill("a long enough passphrase")
    page.get_by_role("button", name="Create account").click()
    page.get_by_role("heading", name="Your recovery codes").wait_for()
    page.get_by_label("I've kept these somewhere safe").check()
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("heading", name="Join a game").wait_for()
    page.get_by_role("link", name="Start a new game").click()
    rs.keep_one_path_nation(page, report)
    page.get_by_role("button", name="Start Autumn 1941", exact=True).click()
    page.get_by_role("heading", name="Choose who you will play").wait_for(timeout=30_000)
    rs.opening_steps(page, report, "Franklin D. Roosevelt")
    page.unroute("**/api/new/opening")
    page.get_by_role("button", name="Begin the game").wait_for(timeout=60_000)
    rs.begin_with_crawl(page, report)
    page.locator("main.rl-mapfirst").wait_for(timeout=60_000)
    rs.through_intro(page, report)
    page.locator("svg.rl-tm-svg").wait_for(timeout=30_000)


def centre(page: Page, selector: str) -> tuple[float, float]:
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"nothing drawn for {selector}")
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def mark(name: str) -> str:
    return f'.rl-tm-mark[data-grab="{name}"], [data-grab="{name}"] .rl-tm-mark'


def calm(page: Page) -> None:
    """Nothing picked, no sheet open, the seat's first stack fanned."""
    for _ in range(3):
        if not page.locator(".rl-tm-mark[aria-pressed=true], .rl-over").count():
            break
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    if page.locator(f'.rl-tm-fanclose[data-stack="{OWN_CLOSED}"]').count():
        page.locator(f'.rl-tm-fanclose[data-stack="{OWN_CLOSED}"]').click()
    if page.locator(f'.rl-tm-stack[data-stack="{OWN_FANNED}"]').count():
        page.locator(f'.rl-tm-stack[data-stack="{OWN_FANNED}"]').click()
    page.locator(mark(PIECE)).first.wait_for(timeout=10_000)
    page.wait_for_timeout(SETTLE_MS)


def timed(page: Page, cdp: CDPSession, act: Any) -> dict[str, Any]:
    """Run gesture `act`; its tasks, frame gaps and CPU profile until the page settles."""
    page.evaluate(WATCH)
    cdp.send("Profiler.start")
    t0 = page.evaluate("performance.now()")
    act()
    page.wait_for_timeout(SETTLE_MS)
    prof = cdp.send("Profiler.stop")["profile"]
    seen = page.evaluate(SINCE, t0)
    return {
        "longest_task_ms": round(max(seen["tasks"], default=0.0), 1),
        "max_frame_gap_ms": round(max(seen["gaps"], default=0.0), 1),
        "top": top_functions(prof),
    }


def top_functions(prof: dict[str, Any]) -> list[list[Any]]:
    """The profile's functions by self time, idle and the profiler's own left out."""
    nodes = {n["id"]: n for n in prof["nodes"]}
    self_ms: dict[str, float] = {}
    for sid, dt in zip(prof.get("samples", []), prof.get("timeDeltas", []), strict=False):
        f = nodes[sid]["callFrame"]
        name = f["functionName"] or "(anonymous)"
        if name in ("(idle)", "(program)", "(root)"):
            continue
        where = f"{f['url'].rsplit('/', 1)[-1]}:{f['lineNumber'] + 1}" if f["url"] else ""
        key = f"{name} {where}".strip()
        self_ms[key] = self_ms.get(key, 0.0) + dt / 1000
    return [[k, round(v, 1)] for k, v in sorted(self_ms.items(), key=lambda kv: -kv[1])[:TOP]]


def select(page: Page, cdp: CDPSession) -> dict[str, Any]:
    calm(page)
    x, y = centre(page, mark(PIECE))
    r = timed(page, cdp, lambda: page.mouse.click(x, y))
    if not page.locator(".rl-tm-mark[aria-pressed=true]").count():
        raise RuntimeError("the tap did not pick the piece")
    return r


def deselect(page: Page, cdp: CDPSession) -> dict[str, Any]:
    if not page.locator(".rl-tm-mark[aria-pressed=true]").count():
        select(page, cdp)
        page.wait_for_timeout(SETTLE_MS)
    return timed(page, cdp, lambda: page.keyboard.press("Escape"))


def fan(page: Page, cdp: CDPSession) -> dict[str, Any]:
    calm(page)
    stack = f'.rl-tm-stack[data-stack="{OWN_CLOSED}"]'
    x, y = centre(page, stack)
    r = timed(page, cdp, lambda: page.mouse.click(x, y))
    if not page.locator(f'.rl-tm-fanclose[data-stack="{OWN_CLOSED}"]').count():
        raise RuntimeError("the tap did not open the stack")
    return r


def carry(page: Page, cdp: CDPSession) -> dict[str, Any]:
    """Pick the piece up (its own timing), then carry it 40 moves and cancel with Escape."""
    calm(page)
    x, y = centre(page, mark(PIECE))
    page.mouse.move(x, y)

    def lift() -> None:
        page.mouse.down()
        for i in range(1, 6):
            page.mouse.move(x + i * 4, y + i * 3)

    up = timed(page, cdp, lift)
    lifted = page.locator(".rl-tm-lifted").count() > 0

    def moves() -> None:
        for i in range(40):
            page.mouse.move(x + 20 + i * 6, y + 15 + i * 2)
            page.wait_for_timeout(16)

    moving = timed(page, cdp, moves)
    page.keyboard.press("Escape")
    page.mouse.up()
    page.wait_for_timeout(300)
    return {"lift": {**up, "lifted": lifted}, "carry": moving}


def pan(page: Page, cdp: CDPSession) -> dict[str, Any]:
    """Drag open sea, then time the release: the view settles at its new centre."""
    calm(page)
    box = page.locator("svg.rl-tm-svg").bounding_box()
    if not box:
        raise RuntimeError("no map drawn")
    x, y = box["x"] + box["width"] * 0.35, box["y"] + box["height"] * 0.62
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, 16):
        page.mouse.move(x + i * 10, y - i * 3)
        page.wait_for_timeout(16)
    return timed(page, cdp, page.mouse.up)


GESTURES = {"select": select, "deselect": deselect, "fan": fan, "pan": pan}


def summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    longest = [r["longest_task_ms"] for r in runs]
    gaps = [r["max_frame_gap_ms"] for r in runs]
    return {
        "median_longest_task_ms": statistics.median(longest),
        "median_max_frame_gap_ms": statistics.median(gaps),
        "longest_task_ms": longest,
        "max_frame_gap_ms": gaps,
        "top": runs[len(runs) // 2]["top"],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n", 1)[0])
    ap.add_argument("base")
    ap.add_argument("out", type=Path)
    ap.add_argument("--slowdown", default="1,4")
    ap.add_argument("--reps", type=int, default=3)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    # the smoke script reads its own arguments when imported: it is only borrowed for set-up
    sys.argv = [sys.argv[0], args.base, "new", str(args.out)]
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    results: dict[str, Any] = {"base": args.base, "reps": args.reps, "runs": {}}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        setup(page, args.base.rstrip("/"))
        cdp = page.context.new_cdp_session(page)
        cdp.send("Profiler.enable")
        results["map_nodes"] = page.evaluate("document.querySelectorAll('svg.rl-tm-svg *').length")
        for rate in [int(s) for s in args.slowdown.split(",")]:
            cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
            got: dict[str, list[dict[str, Any]]] = {}
            for _ in range(args.reps):
                for name, gesture in GESTURES.items():
                    got.setdefault(name, []).append(gesture(page, cdp))
                c = carry(page, cdp)
                got.setdefault("lift", []).append(c["lift"])
                got.setdefault("carry", []).append(c["carry"])
            results["runs"][f"{rate}x"] = {k: summary(v) for k, v in got.items()}
            results["runs"][f"{rate}x"]["lift"]["lifted"] = all(r["lifted"] for r in got["lift"])
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
        browser.close()
    (args.out / "results.json").write_text(json.dumps(results, indent=2))
    for rate, rows in results["runs"].items():
        for name, row in rows.items():
            print(
                f"{rate} {name}: longest task {row['median_longest_task_ms']} ms,"
                f" longest frame gap {row['median_max_frame_gap_ms']} ms"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
