# Fourth run: the baseline politician's trial

A scripted trial of the game as it stands before the government table: the political
cards of the shipped 1941 world, played for four wakes through the engine's own entry
points, with no model call. It measures; it is not the run's pass mark. The final equal
government and campaign proof at close-out is still required, and a human trial follows it.
A script cannot say whether the game is fun.

## How to run it

```
uv run --frozen pytest tests/test_fourth_baseline_table.py
uv run --frozen python tests/test_fourth_baseline_table.py
```

The first checks the measurement, that two runs give the same tables, and that who plays
and what the six American cards answer on this page match a fresh run; the second prints
the tables below. The wake tables are the baseline as measured on commit `ee26dd3d`; a
later change to the engine may move them without failing the test.

## The fixtures

- World: `worlds/autumn-1941.yaml`, compiled fresh under one fixed campaign id, in memory.
- Actors: the cards on the political path that the playable rule (`roster.admits`) admits,
  in the world's card order. Each is claimed with `session_zero.claim`; play opens with
  `realism_tick.open_play`.
- Wakes: four, run by `runner.play_tick` offline (the template prose writer). Its transport
  factory refuses and counts every call; the count is printed below.
- Absence: in wake n the n-th actor is away (Roosevelt, Churchill, Stalin, Hitler); the
  wake closes at its deadline and the aide plays that seat.
- Actions: each present seat tries its card's forms through `realism_tick.file_order`, in
  card order from one further along each wake, until one files, then commits with
  `wake.commit`. A form is filled one way: the first choice of each list, the lowest
  number, the text "As ordered.", the first person of the inner circle.
- What the seat sees: a refusal is the text the seat is told at submission; a filed order
  is the seat's own order tracker line (`seat_realism`) at the next wake; an away seat's
  aide orders are its catch-up page's `aide_filed` lines (`catchup_api.reply`).
- Ids are drawn in sequence from the campaign, so a run is repeatable. The map's mark key is
  the fixed test value the test suite uses.
- The six American offices (Roosevelt, Wallace, Hull, Stimson, Knox, Rayburn) are each put
  to `roster.admits` and claimed on a fresh copy of the game.

Four wakes, the admitted political actors and the turn order of absence are proposed
defaults of this run's plan ([proposed]); authoring six playable American offices is the
later six-offices item's work.

## What the baseline shows

These are the gaps the trial found. They are baseline evidence, not failures to fix here.

1. One American office of six is a working seat. Wallace, Hull, Stimson, Knox and Rayburn
   command nothing outright, have no form of their own and no aims with conditions; the
   claim answers that no one of that name is on the roster. Roosevelt is the only American
   politician who can be played.
2. A wake moves the world one day (4 to 7 September 1941 over the four wakes). The
   government table is decided at seven world days per wake.
3. Of the 32 orders the present seats filed, 7 were enacted by the next wake and 25 were
   still with an adviser. Over four one-day wakes, most political acts show no
   consequence yet.
4. The only refusals met were repeats: a piece already being raised, and a form already
   sent. The cards' forms are their own levers (bills, findings, statements, orders to
   forces); there is no political verb such as appointing, budgeting, publishing or
   delegating to try. The trial tried two to four of each card's two to twelve forms.
5. Absence works and the wake does not wait: each wake closed at its deadline with one seat
   played by its aide, and the away seat's catch-up page names what the aide filed. In
   every wake the aide played a political seat with a patrol order for forces, a
   commander's act; in three of the four closes it also drew up the same order a second
   time, which the engine dropped as already sent. This is reproduced by the script above;
   no source change is made here.

## The tables

<!-- trial:begin -->
### Who the trial plays

| Seat | Office | Forms on the card | Forms the trial tried |
|---|---|---|---|
| Franklin D. Roosevelt | President of the United States | 10 | 3 |
| Winston Churchill | Prime Minister of the United Kingdom | 12 | 3 |
| Joseph Stalin | Chairman of the Council of People's Commissars | 6 | 3 |
| Adolf Hitler | Fuehrer and Reich Chancellor | 7 | 3 |
| Fumimaro Konoe | Prime Minister of Japan | 5 | 4 |
| Hideki Tojo | War Minister of Japan | 8 | 4 |
| Benito Mussolini | Duce and Prime Minister of Italy | 6 | 4 |
| Chiang Kai-shek | Chairman of the Military Affairs Commission | 5 | 4 |
| Risto Ryti | President of the Republic of Finland | 2 | 2 |

### The six American offices

| Card | Office | Admitted by the rule | Why not | What the claim answers |
|---|---|---|---|---|
| Franklin D. Roosevelt | President of the United States | yes | - | claimed |
| Henry A. Wallace | Vice President of the United States | no | it commands nothing outright; it has no form of its own; it has 0 of three aims with conditions | No one called 'Henry A. Wallace' is on the roster. |
| Cordell Hull | Secretary of State | no | it commands nothing outright; it has no form of its own; it has 0 of three aims with conditions | No one called 'Cordell Hull' is on the roster. |
| Henry L. Stimson | Secretary of War | no | it commands nothing outright; it has no form of its own; it has 0 of three aims with conditions | No one called 'Henry L. Stimson' is on the roster. |
| Frank Knox | Secretary of the Navy | no | it commands nothing outright; it has no form of its own; it has 0 of three aims with conditions | No one called 'Frank Knox' is on the roster. |
| Sam Rayburn | Speaker of the House of Representatives | no | it commands nothing outright; it has no form of its own; it has 0 of three aims with conditions | No one called 'Sam Rayburn' is on the roster. |

### Each seat in each wake

| Wake | Day | Seat | Present | Forms tried | Filed | Refused | What the seat was told | Seen at the next wake | Aide orders | Aide orders dropped |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 1941-09-04 | Franklin D. Roosevelt | away | - | 0 | 0 | - | Put the naval operations forces on patrol | 1 | You already sent that order and it is still on its way: Put the naval operations forces on patrol |
| 0 | 1941-09-04 | Winston Churchill | yes | `convoy_orders` | 1 | 0 | - | moving, with Sir Dudley Pound | 0 | - |
| 0 | 1941-09-04 | Joseph Stalin | yes | `raise_piece` | 1 | 0 | - | moving, with Boris Shaposhnikov | 0 | - |
| 0 | 1941-09-04 | Adolf Hitler | yes | `uboat_directive` | 1 | 0 | - | moving, with Erich Raeder | 0 | - |
| 0 | 1941-09-04 | Fumimaro Konoe | yes | `requisition_shipping` | 1 | 0 | - | moving, with Hajime Sugiyama | 0 | - |
| 0 | 1941-09-04 | Hideki Tojo | yes | `requisition_shipping` | 1 | 0 | - | moving, with Hajime Sugiyama | 0 | - |
| 0 | 1941-09-04 | Benito Mussolini | yes | `libya_convoys` | 1 | 0 | - | moving, with Ugo Cavallero | 0 | - |
| 0 | 1941-09-04 | Chiang Kai-shek | yes | `raise_piece` | 1 | 0 | - | moving, with He Yingqin | 0 | - |
| 0 | 1941-09-04 | Risto Ryti | yes | `finnish_army_order` | 1 | 0 | - | enacted | 0 | - |
| 1 | 1941-09-05 | Franklin D. Roosevelt | yes | `lend_lease_finding` | 1 | 0 | - | moving, with Harry L. Hopkins | 0 | - |
| 1 | 1941-09-05 | Winston Churchill | away | - | 0 | 0 | - | Put the naval operations forces on patrol | 1 | You already sent that order and it is still on its way: Put the naval operations forces on patrol |
| 1 | 1941-09-05 | Joseph Stalin | yes | `state_defence_order` | 1 | 0 | - | moving, with Boris Shaposhnikov | 0 | - |
| 1 | 1941-09-05 | Adolf Hitler | yes | `raise_piece` | 1 | 0 | - | moving, with Erich Raeder | 0 | - |
| 1 | 1941-09-05 | Fumimaro Konoe | yes | `raise_piece` | 1 | 0 | - | moving, with Hajime Sugiyama | 0 | - |
| 1 | 1941-09-05 | Hideki Tojo | yes | `raise_piece`, `mobilisation_plan` | 1 | 1 | A piece is already being raised there | moving, with Hajime Sugiyama | 0 | - |
| 1 | 1941-09-05 | Benito Mussolini | yes | `raise_piece` | 1 | 0 | - | moving, with Ugo Cavallero | 0 | - |
| 1 | 1941-09-05 | Chiang Kai-shek | yes | `arsenal_output` | 1 | 0 | - | moving, with He Yingqin | 0 | - |
| 1 | 1941-09-05 | Risto Ryti | yes | `finnish_agent` | 1 | 0 | - | enacted | 0 | - |
| 2 | 1941-09-06 | Franklin D. Roosevelt | yes | `naval_order` | 1 | 0 | - | moving, with Harold R. Stark | 0 | - |
| 2 | 1941-09-06 | Winston Churchill | yes | `production_priority` | 1 | 0 | - | moving, with Sir Dudley Pound | 0 | - |
| 2 | 1941-09-06 | Joseph Stalin | away | - | 0 | 0 | - | Put the military operations forces on patrol | 1 | - |
| 2 | 1941-09-06 | Adolf Hitler | yes | `production_priority` | 1 | 0 | - | moving, with Erich Raeder | 0 | - |
| 2 | 1941-09-06 | Fumimaro Konoe | yes | `mobilisation_plan` | 1 | 0 | - | moving, with Hajime Sugiyama | 0 | - |
| 2 | 1941-09-06 | Hideki Tojo | yes | `mobilisation_plan`, `cabinet_statement` | 1 | 1 | You already sent that and it is with Hajime Sugiyama. | enacted | 0 | - |
| 2 | 1941-09-06 | Benito Mussolini | yes | `production_priority` | 1 | 0 | - | moving, with Ugo Cavallero | 0 | - |
| 2 | 1941-09-06 | Chiang Kai-shek | yes | `appeal_abroad` | 1 | 0 | - | moving, with T. V. Soong | 0 | - |
| 2 | 1941-09-06 | Risto Ryti | yes | `finnish_army_order` | 1 | 0 | - | enacted | 0 | - |
| 3 | 1941-09-07 | Franklin D. Roosevelt | yes | `move_fleet` | 1 | 0 | - | moving, with Harold R. Stark | 0 | - |
| 3 | 1941-09-07 | Winston Churchill | yes | `move_fleet` | 1 | 0 | - | moving, with Sir Dudley Pound | 0 | - |
| 3 | 1941-09-07 | Joseph Stalin | yes | `move_army` | 1 | 0 | - | moving, with Boris Shaposhnikov | 0 | - |
| 3 | 1941-09-07 | Adolf Hitler | away | - | 0 | 0 | - | Put the uboat war forces on patrol | 1 | You already sent that order and it is still on its way: Put the uboat war forces on patrol |
| 3 | 1941-09-07 | Fumimaro Konoe | yes | `cabinet_statement` | 1 | 0 | - | enacted | 0 | - |
| 3 | 1941-09-07 | Hideki Tojo | yes | `cabinet_statement` | 1 | 0 | - | enacted | 0 | - |
| 3 | 1941-09-07 | Benito Mussolini | yes | `move_fleet` | 1 | 0 | - | moving, with Ugo Cavallero | 0 | - |
| 3 | 1941-09-07 | Chiang Kai-shek | yes | `move_army` | 1 | 0 | - | moving, with He Yingqin | 0 | - |
| 3 | 1941-09-07 | Risto Ryti | yes | `finnish_agent` | 1 | 0 | - | enacted | 0 | - |

### Counts per wake

| Wake | Seats | Present | Forms tried | Filed | Refused | Away | Aide orders | Aide orders dropped | Closed by |
|---|---|---|---|---|---|---|---|---|---|
| 0 | 9 | 8 | 8 | 8 | 0 | 1 | 1 | 1 | deadline |
| 1 | 9 | 8 | 9 | 8 | 1 | 1 | 1 | 1 | deadline |
| 2 | 9 | 8 | 9 | 8 | 1 | 1 | 1 | 0 | deadline |
| 3 | 9 | 8 | 8 | 8 | 0 | 1 | 1 | 1 | deadline |

Model calls: 0.
<!-- trial:end -->
