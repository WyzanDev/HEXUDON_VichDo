# Solver research handoff

This is a technical summary of the historical local task specifications, not a
copy of private match reports. Keep the legacy archive local and use the shared
benchmark package for repeatable experiments.

| Historical task | Reusable technical direction |
|---|---|
| TASK1 | Full-game C++ ALNS; genome controls routing across days; canonical Python replay verifies each final plan; congestion-aware path calculation; synthetic regression. |
| TASK1b | Follow-up correctness and speed checks before wider experiments. |
| TASK2a | Iterate on solver behavior, distinguish simulation correctness from search quality, compare against the same inputs. |
| TASK2b | Refueler correctness, reduce evaluation and constructor latency, deterministic time/thread/seed controls, static congestion pricing. |
| TASK2c | Per-day simulation without allocation churn; useful tree caching; two-level search with suffix evaluation; thread allocation and restarts; generalize fuel/hub policies. |
| TASK2d | Retain comparative results and verify refinements under controlled budgets. |
| TASK3 | Two-level per-thread search, explicit full-game genome, tight evaluation performance targets; prioritize correctness over optimization. |
| TASK4 | Fuel safety across day boundaries; rollout-based local scoring; forward-sweep refinement; cheap per-day brand-coverage repairs. |

## HEXA family

- HEXA: rolling horizon, random beam initialization, parallel ALNS with late acceptance.
- HEXA2: shorter rolling window, per-thread elite states between epochs, less disruptive
  sharing, revised timing allocation and optional path-table rebuilds.
- HEXA3: two-phase day search, route polishing, top-up scheduling, end-of-window fuel
  value, early stopping at a proved bound, cached stall prediction, orientation moves
  and terminal-window selection consistent with the official objective.
- HEXA4: HEXA3's day solver; agent types chosen by playing the leading fleets through
  the whole game with that same day solver (short budget per day, fleets in parallel,
  shared traffic seed), a shortlist spread over refueler counts, and each fleet rated by
  its best replay. A 3-day type window can tie every fleet on brands and then favour
  one refueler too many.
  The plan also carries refuel appointments (which patrol each refueler serves at
  each of its first services of a day, and how they meet, including a patrol detour
  to meet halfway); the search mutates them, and an empty or impossible appointment
  falls back to the reactive HEXA3 rule. Paired with the same types, the gain is on
  fuel-poor maps; elsewhere the difference stays within day-solver noise.
  Per-patrol path modes (fastest, fastest that the tank can finish, least fuel when
  still in time) were tried behind a switch and left off: paired runs gained on some
  seeds of the fuel-poor maps and lost on others, and the tank-fitting mode alone was
  worse than none. A stalled patrol now keeps the time it stalled until it is filled,
  which makes the cached and uncached stall predictions agree again.
  When the window misses a brand, the plan of day i is chosen by playing day i+1 out:
  candidates (the window's best, the same window searched with day i weighted 5:1, 2:1
  and 1:1, the day-alone plan, the threads' bests) are each followed by a one-thread
  search of day i+1 from the state they leave, and a candidate replaces the window's
  best only with more brand-days over both days. Paired with the same types it gained
  on fuel-poor maps, with some losses; days whose window has every brand never changed
  a pick, so they no longer run it.
  Playing day i+2 out as well (alone, after each candidate's day-i+1 search, half of
  the play-out time each) was tried and removed: most switches it caused came from
  day i+2 alone, the paired runs stayed within noise overall, and it lost on the map
  where the one-day play-out gains most. Day i+2 rests on a hurried day-i+1 plan and
  guessed traffic, while the next call's own two-day window already sees it.
  Brands the match has not taken and the window cannot reach are valued by a greedy
  tour of the team from the state the plan leaves (refuel delay when a leg needs more
  fuel than the patrol has), each brand counted by a sigmoid of its slack against the
  steps left in the game; the score adds the expected brands of the match (taken plus
  that count) at the end of day i and of the window. On generated boards with brands
  beyond the window it took many more brands of the match at a cost in brand-days;
  elsewhere brand-days stayed within noise or a little lower. Two first versions
  lost: each brand on its own (kept every brand within someone's reach and missed
  brands), and counting only brands not taken (paid a plan for leaving a brand to the
  next window day). The weight went from 10 to 6 after paired runs: the same brands of
  the match (more on the one-patrol board) for fewer brand-days lost, though the second
  set of seeds showed a much smaller gain; 3 gave up most of the brands gained, and the
  search move towards such a brand stayed (without it brand-days were a little lower).
  Both neighbours of 6 lost to it (4 missed brands of the match, 8 lost brand-days),
  and against no frontier 6 kept most of the brands 10 gained for far fewer
  brand-days lost.
  Anytime plans and a watchdog (an ALPHA idea): the core prints a full RESULT
  block whenever its top-level search improves (initial plans, every
  improving epoch, both phases; the type search after its first round and every
  better second-round candidate) and ends itself 0.5 s past its time limit. The
  bridge kills any core 1.5 s past the limit (it used to wait 30 s) and answers
  with the last complete block, so a hung, late or crashed core still leaves a
  plan; with none the host submits a day of waiting. Paired on/off runs stayed
  within noise and no day of either arm was cut.
  Day-0 visit orders from a fast leg model (an ALPHA idea, read from its code): a
  share of the search iterations takes one patrol and re-plans its day-0 visits by
  simulated annealing over legs. A leg is the fastest path the simulator walks
  between spots, with its time, its fuel and the spots it passes. The moves follow
  ALPHA's: insert at the cheapest place, remove, relocate, replace by a spot of the
  same brand, swap, 2-opt and or-opt. A leg that does not fit the day or the tank
  ends the walk, and the full simulation keeps or drops the result like any move.
  With the full simulation alone, the search ran few iterations per second and
  settled early on long days. Paired with the same types on the BTC boards, it won
  most pairs on servings and lost none by more than one (brands were at the maximum
  everywhere). With its own type choice the gain was smaller and noisier. On
  generated fuel-poor maps it stayed within noise, since a patrol that needs a refuel
  during the day skips it. Its routes end their days earlier, not later: the gain is
  more spots in the same steps, not the use of the last steps of the day as was
  first suspected.
  ALPHA has no separate end-of-day step either: its legs stop at the first one
  that does not fit, and its routes are packed by the annealing itself and by
  moves between patrols. Those moves in the leg model (two patrols at once: a
  visit moved across, two visits swapped, the day-0 tails exchanged) were tried
  and not adopted; paired with the same types on the BTC boards, wins and losses
  were about even. More leg-search iterations did not change the stored last days
  either. On some BTC boards the patrols start their days with part of a tank and
  must be refuelled during the day, so the leg search was skipped on about half of
  its turns there. A leg model that refills the tank when a leg does not fit is on
  trial, not adopted: paired with the same types it won more pairs than it lost on
  those boards, but not where one refueler must serve the patrols several times a
  day, and it stayed within noise on generated fuel-poor maps.
  A value for where the patrols stand when the window ends was tried and not adopted: each spot
  is worth the most spots one patrol can reach from it in the day after the window (a fast
  orienteering search that ignores fuel, brands and the other patrols), and each patrol adds a
  share of that value, like the leftover-fuel value. Paired with the same types on the BTC boards,
  wins and losses were even, with a clear gain on one board on short days that follow long ones; on
  generated fuel-poor maps the brand-days were a little lower. On short days the patrols must share
  out the brands, which a value computed for each patrol alone does not see.
- HEXA4U (`hexa4u/`, called HEXA4.1 while it was tried): a copy of the stable HEXA4 (tag `hexa4-v1`) for combinations of the options
  HEXA4 keeps off, since each had been tried alone. A 2^(6-2) fractional factorial over path modes,
  REACT, SEEK, OPOLX, OPOLF and POSV (16 combinations with all-off = HEXA4, fixed types, BTC practice
  copies and generated maps) found the effects close to additive, with no clear interaction between
  two options: SEEK hurt brand-days in every combination; OPOLF, POSV and OPOLX each added servings;
  path modes and REACT changed little. The combination OPOLX + OPOLF + POSV, predicted best and not
  among the 16, then beat HEXA4 in clearly more same-seed pairs than it lost on every map (also maps
  not used to screen), with match brands never lower and more brand-days on generated maps; OPOLF
  alone, and the same combination with path modes, did worse. HEXA4U runs those three by default.
  A three-team tournament (HEXA4U, NOVA2 Daily, ALPHA, own type choice, seven maps of different
  kinds, run twice) put HEXA4U and NOVA2 level and both clearly ahead of ALPHA; two runs of the same
  seed changed the order on many maps (other types chosen, multi-threaded search). It also showed
  that with POSV on a window never stopped at its upper bound, so on a board every team maxes out
  HEXA4U used its whole budget and lost on answer time. `HEXA4U_POSVSTOP=1` (default) stops there as
  without POSV: same score, answers in under a second instead of over 12 s a day on such a board;
  on ordinary boards the bound is rarely reached and no loss of servings could be measured. Stopping
  only when the whole window is at its bound (`HEXA4U_POSVSTOP=2`) gained nothing and was slower.
- HEXA5 (`hexa5/`, 2026-12-01): HEXA4U's core under `HEXA5_*` names, with the FLEET3 arm h3 as its
  type choice (`hexa/fleet.py`; HEXA4U keeps the first method). h3 plays the 0-refueler fleet and every
  single-refueler fleet through the whole game, grows 2 (and 3) refuelers from the best, replays the
  leaders with new seeds, and prefers fewer refuelers within 2%. On BTC boards and generated maps
  where the first method picked too many refuelers, h3 picked the right count far more often. On 23
  held-out BTC boards (two-team matches, contest times) the two methods could not be told apart:
  7-18-13 for h3, mean differences within noise; there the first method rarely picked too many, and
  h3's one systematic cost was a 0-refueler fleet on a fuel-rich board (about 1-3 servings). The
  pre-registered rule (h3 wins at least as many matches as it loses) was not met; the owner chose
  h3 for its robustness against the costly over-refueler error.
  HEXA5 also turns on FIBO3's FBUD (`HEXA5_FBUD=1`, owner's choice, 2026-12-01): with no refueler in
  the team, the fuel a patrol leaves at the window end is valued against an even share of the rest of
  the match, the early stop also needs fuel at its bound, and a patrol with nothing left to serve today
  waits. A one-team A/B on 16 fresh generated maps went 5-4-23 (4-0-10 where a fleet had no refueler);
  no traffic check, BTC check or ablation of its four parts yet, and not yet measured together with h3.

## Research directions from the HEXA3 review

1. Value the terminal state by *reachable future brands*, not only tank level.
2. Evaluate coordinated replacement of multiple stops as one move; one-stop repair
   or reorder-only polishing cannot escape every local optimum.
3. Quantify seed noise before modifying elite sharing or restart policy; test paired seeds.
4. Diagnose missing brands via independent replay before adding a safety margin.
5. Plan fuel rendezvous using avoidable waiting time and remaining travel, not simply
   whichever patrol is predicted to stall earliest.
6. Evaluate final candidates under shared alternative traffic scenarios when uncertainty
   is material; compare lexicographic scoring and do not infer live performance from one run.

Keep unhelpful ablation outcomes as well as successful ones. Historical private
experiment records and match details stay local. A synthetic rendezvous fixture
is available in `benchmarks/datasets/` for independent replay-verified tests.
