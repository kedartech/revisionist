# Fourth run acceptance: equal government and campaign tables

Result: **the bar is not met.** Neither table meets the agreed pass mark. The government table
fails it on two rules (decisions per wake and the ratio of seat totals); the campaign table
fails it on one (decisions per wake). Josh's ruling (9 Dec): publish the result as a failure and
close the check with the bar unmet; the bar is not lowered for either table.

The games and counts below come from `tests/test_fourth_table_parity.py`, which plays both
games and holds each table's result to what this page records. Run it with
`REVISIONIST_PAR_LEDGER=<dir>` set and `python -m tests.test_fourth_table_parity campaign
government` to write the machine-readable ledger of every decision as JSON.

## The bar (Josh, 30 Nov)

Two scripted games of eight wakes, four seats each, a wake covering at least seven world days.

| Rule | Floor |
|---|---|
| Live items per seat at each wake opening | at least 1 |
| Counted decisions per seat per wake | at least 2 |
| Board outcomes seen per seat per wake after the opening wake | at least 1 |
| Largest seat total over the smallest | at most 1.5 (a zero total fails) |

A **decision** is one consequential choice: one seat's choices on one object, due on one day, in
one family of verbs. It counts only when the board shows a change the filing itself caused by
its due day. A receipt, an enacted order whose resolver changes nothing, a news item or a paper
counts nothing. Menu options, retries and re-filings on one decision count once. The units are
in `tests/fourth_table_cases.py` and each has small cases of its own; three mutants (count menu
options, count an inert success, union the four seats' views) each fail those cases by assertion.

## How the games are played

- World `autumn-1941-cabinet`, offline, no model: the absent-player fallback and the resolvers
  run with a transport that fails the game on any call. Both games made **0 model calls**.
- Every seat files every form its card holds each wake, filled the baseline table's one way, and
  files every cabinet act its own view offers, through `realism_tick.file_order` and the cabinet
  act route. Every seat commits; the tick runs until seven world days have passed.
- King's first-wake fleet move is filed to the first destination the served map lights for his
  first piece (the piece by its world key, the area by the map's key), as the client files it.
- An outcome is taken from the production resolver's own changes for that order, as the tick
  applies them: a change that moves a piece, proposes a group, sets a relationship or changes a
  figure's value counts; a paper, a news item or a figure set to the value it already had does not.

**Seats.** Government: President Roosevelt, Hull (State), Stimson (War), Rayburn (Speaker).
Campaign: King, Tovey, Doenitz, Yamamoto, the first four commanders the playable rule admits in
world order (a default taken; recorded in the run report).

## Results

Wake opening days (both games start 4 Sep 1941, end 20 Nov 1941). A wake ran from 8 to 13 world
days: the engine's day steps do not land on the seventh day, so each wake ends on the first step
at or past it.

### Government table: fails

| Seat | Forms held | Live items a wake | Filed | Counted per wake (wakes 1-8) | Total |
|---|---|---|---|---|---|
| Roosevelt | 10 | 10 | 66 (14 refused) | 5 5 5 6 5 4 4 4 | 38 |
| Hull | 1 | 1 | 8 | 1 1 1 1 1 1 1 1 | 8 |
| Stimson | 1 | 1 | 8 | 1 1 1 1 1 1 1 1 | 8 |
| Rayburn | 1, plus cabinet acts | 2, then 1 | 10 | 1 1 1 1 1 1 1 1 | 8 |

- Decisions per wake: Hull, Stimson and Rayburn count 1 every wake against a floor of 2 (24 failures).
- Ratio: 38 / 8 = **4.75** against at most 1.5.
- Live items and outcomes seen: met for every seat and wake.
- 29 decisions changed nothing on the board and count nothing: 28 of Roosevelt's enacted orders
  (his one bill, his one lend-lease finding, all eight naval orders and fleet detachments, three of
  eight cables, seven of eight codebreaker fundings) and Rayburn's one agenda decision (two acts on
  one item).

Why: each of the three American offices holds one order form and almost no cabinet item, so it
can make one decision a wake; the President holds ten. More offices' decisions would need a new
item (the cabinet act families left out of this run on 7 Dec), and that is not this check's to make.

### Campaign table: fails

| Seat | Forms held | Live items a wake | Filed | Counted per wake (wakes 1-8) | Total |
|---|---|---|---|---|---|
| King | 3 | 3 | 24 | 1 1 1 1 1 1 1 1 | 8 |
| Tovey | 2 | 2 | 16 | 1 1 1 1 1 1 1 1 | 8 |
| Doenitz | 2 | 2 | 16 | 2 1 1 1 1 1 1 1 | 9 |
| Yamamoto | 2 | 2 | 16 | 1 1 1 1 1 1 1 1 | 8 |

- Decisions per wake: 31 of 32 seat-wakes count 1 against a floor of 2.
- Ratio: 9 / 8 = **1.125**, within 1.5.
- Live items and outcomes seen: met for every seat and wake.
- 39 enacted filings changed nothing on the board: every fleet detachment but one of Doenitz's,
  and every one of King's naval orders. Only the fleet moves change the board, once a wake.

An earlier count (stock tables, session 1) passed the campaign table at 24 / 16 = 1.5. It counted
enacted filings, not board changes; under the agreed decision rule the detachments and naval
orders count nothing, and the campaign table fails the decisions floor too.

## What this does not show

- Whether either table is fun or understood: scripted metrics do not establish that, and no
  person played these games.
- No real model was called; the fallback and resolvers alone decided every unanswered choice.
- The extra government quartet (Wallace, Knox and the offices not seated here) was not played.

## Covered by tests

The stored game: `test_a_stored_autumn_1941_game_wakes_once_with_no_card_amended` in
`tests/test_fourth_table_parity.py` reads back the shipped autumn-1941 world compiled before this
run's switches, wakes it once, finds no card amendment, and reaches the state hash recorded before
the run, both from the store and from a fresh fold of the whole log.

These lines are covered by tests other items wrote. All passed together in this check (479 tests,
none failed):

- Fog twins: `tests/test_fog_sweep.py`, two games with nothing hidden read the same across a wake,
  and the sweep goes red on a planted leak.
- Absence: `tests/test_fourth_rounds.py`, a silent decider or member is decided for alike whether
  the seat is played or not; `tests/test_fourth_remits.py`, a peer seat's face and claim read the
  same whether it is played; `tests/test_fourth_narrative.py`, an unplayed seat has no account.
- Two-season carry: `tests/test_fourth_carry.py`, the carry holds forces, offices and pools and no
  reveal, a successor takes the posts as the season left them, and a season is continued once.
- Old switches off: `tests/test_fourth_switches.py`, every name is off by default, the old world
  compiles to the same bytes, and a game with every name on plays as with them off;
  `tests/test_fourth_remits.py`, `tests/test_fourth_rounds.py` and
  `tests/test_fourth_group_actions.py` each check their switch off.
- Same-nation hidden facts: `tests/test_fourth_remits.py`, two seats of one nation do not share a
  closed view, a sealed act reaches no other seat, and a refusal reads the same whatever a peer has
  filed; `tests/test_fourth_narrative.py`, a seat reads its own account and no colleague's.
- World default and arrival order for pending cabinet requests: `tests/test_fourth_rounds.py`,
  every silent member takes the world default; `tests/test_fourth_group_actions.py`, a seat takes
  one act on a group a round whatever the filing order. The budget, raising, loan, delegation,
  publication and crisis requests were left out of this run (Josh, 7 Dec), so their default and
  order checks do not apply here.

## Not yet done in this check

These lines of the contract are open and are not claimed here:

- Two-table screenshots at 390, 768 and 1440 pixels across the opening, a live wake, the end and
  the sequel, and the browser test `web/test/e2e/fourth_tables.py`. Neither exists.
- A no-war check. No test found by name covers a game played with no war.
