// Team alpha HEXUDON day planner: exact leg primitives + simulated-annealing route search.
#pragma once
#include <bits/stdc++.h>
#include "game.hpp"

namespace alpha {
using namespace hx;
using std::vector;

inline double nowSec() {
    static const auto T0 = std::chrono::steady_clock::now();
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - T0).count();
}

struct Rng {
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ULL + 12345) {}
    uint64_t next() { s ^= s << 7; s ^= s >> 9; return s; }
    int nextInt(int n) { return (int)(next() % (uint64_t)n); }
    double nextD() { return (next() >> 11) * (1.0 / 9007199254740992.0); }
};

// Tunable weights (brand = 1000 units).
struct Params {
    double wNewBrand = 1e6;
    double wBrand = 1000;
    double wServ = 5;
    double wTime = 0.02;      // per step of patrol busy time (compactness)
    double wRoad = 0.15;      // per road agent-tick (traffic we create)
    double wFuelShort = 100;  // full fuel shortfall for next day (per patrol)
    double fuelPerStep = 0.6; // assumed fuel burn per step tomorrow
    int wFuelMode = 1;        // 1: a patrol's fuel shortfall costs at most the detour to the nearest refueler it can reach
                              // (fastest steps x fuelDetourRate servings), unless the next day is short. 0 = fixed penalty.
                              // Q2/Q3 19/11 from vu's dawn: alpha kept +32 fuel at dusk, drove 15 fewer free-road moves
                              // and ate 1.7 servings/day less; the fixed penalty ignores that a near refueler makes it cheap.
    double fuelDetourRate = 0.05;  // servings counted per detour step tomorrow. 0.05 > 0.15 in the 18-map validation (TC3 +1.7%,
                                   // 16/1 maps) and +0.59 servings/day paired on 90 real days (21/11); a detour is partly
                                   // productive (the patrol eats on the way, the refueler moves to meet it)
    double fuelCapShort = 0.85;    // mode 1 only when the next day has >= this share of the median day length
    int fuelPrice = 0;        // mode-1 patrols only: price the dusk shortfall by the refuels it costs instead of fuelDetourRate:
                              // lambda = detour steps to the nearest reachable refueler / F (steps per fuel unit), x fpStepServ
                              // servings per step, x fuel needed over the next fpDays (discounted) above what is left; never above
                              // the fixed penalty. 1: fuel burn per step = fuelPerStep; 2: fuelPerStep and detour steps scaled by the
                              // road status predicted for each next day (today's status x day-to-day transition matrix measured
                              // on 56 real replays). 0 = off. Motivation: alpha drives 7-8 steps/day slower than the fastest path to
                              // save fuel while ending the day with more fuel than the best team (report 21/11 items 2-4).
    int fpDays = 3;           // next days counted in the fuel need
    double fpDisc = 0.5;      // weight of each further day
    double fpStepServ = 0.13; // servings per patrol step (real Q days: ~46 servings / ~350 patrol moves)
    int fpVar = 0;            // 1: path variant 1 minimises steps + lambda x fuel (lambda = median patrol->refueler steps / F)
                              // instead of steps + fuel
    double fpTail = 0.0;      // value of an unused patrol step at the end of today, x fpStepServ servings (0 = off)
    double wPos = 0.0;        // positional value for tomorrow
    int lookTerminal = 1;
    double T0 = 5, T1 = 0.3;
    int cyc = 0;              // 1 = odd search threads anneal in restart cycles (first 1/16 or 1/8 of the day, doubling)
    int horizon = 1;          // 2 = plan today + tomorrow
    double gamma = 0.6;       // weight of tomorrow's part
    int warm = 1;             // warm start from yesterday's plan
    int extraMoves = 1;       // or-opt + tail exchange
    int greedy = 0;           // 0 fast constructive, 1 evaluation-based, 2 both
    int selEval = 1;
    int rrMv = 0, rrMin = 2, rrMax = 8, rrCand = 8, rrNoise = 4, rrAdapt = 0, rrRoll = 1;  // LNS/ALNS (alns_patch.py)
    double rrShort = 0;
    double wJam = 0.0;        // score per expected extra step tomorrow caused by our road ticks today (0 = off)
    double wJam2 = 0.6;       // relative weight of the day-after-tomorrow effect
    double jamLegs = 1.3;     // expected legs per spot tomorrow (scales cell importance)
    int jamNN = 5;            // nearest spots per spot used for road-cell importance
    double jamS0 = 0, jamS1 = 0;
    int roll = 2;             // rollout selection: 0 off, 1 = plan tomorrow from each candidate, 2 = tomorrow + day after
    double rollFrac = 0.25;    // share of the day budget used for rollouts
    double rollGamma = 1.0;   // weight of the rollout days
    double rollServW = 0.3;   // weight of rollout-day servings relative to today's (rollouts are noisy)
    int rollMinThreads = 4;   // fewer real threads: rollVirt time-sliced searches give the candidates
    int rollVirt = 4;
    int rollAdaptive = 1;     // 1: rollouts only on day 0, after a brand deficit, or before an unusually short day
    double rollVirtMinSec = 0.8;  // time-sliced rollouts only with at least this budget
    double rollMinSec = 1.0;
    int portfolio = 2;        // threads search with different objective weights
    double portShare = 0.875; // share of the threads that use the variant objectives
    double polish = 0;        // seconds of deterministic local search after annealing (diagnostic)
    double pubGap = 0.1;      // day mode: each search thread writes its best plan (if it beats the one on disk) at most every
                              // 26/11: production default 0.1 with subPolicy=2, subTol=0 (P19 round 6, user chose (1); R3 p19s6_r3_20261125)
                              // pubGap s, so the client can submit early and resubmit improvements (the competition server
                              // keeps the last submission, user 21/11). 0 = only the greedy and pre-rollout plans (= production
                              // 269097d4, which predates pubGap; 23/11 default set back to 0, candidate P19 uses 0.5)
    int subPolicy = 2;        // P19 (TC4 = time of the last submission of the day): 0 = production (write every plan that beats
                              // the one on disk by today's (TC1,TC2,TC3), the forced pre-rollout plan and the final pick);
                              // 1 = write a plan only when it is truly better: today's (TC1,TC2,TC3) strictly higher with the
                              // planner value not lower by more than subTheta servings, or the planner value (today exact +
                              // end-of-day terms, + rollout days when both plans were rollout candidates) higher by >= subTheta
    double subTheta = 2.0;    // servings (x wServ) of planner value that justify a resubmission without a TC1-TC3 gain today
    double subTol = 0;        // P19 (25/11, user: resubmit only when better for TC1-3 + the future): servings (x wServ) a plan with a
                              // higher today's (TC1,TC2,TC3) may lose against the best planner value seen (policy 2) / the disk plan
                              // (policy 1); -1 = subTheta (= before 25/11). 0 = never accept a plan the planner values lower
    int ubFreeze = 2;         // P19 (TC4). 2 = production since 25/11 (SOLVED S21, R3 c1125_r3_20261124_2129): the first plan at the
                              // bound is written at once, later ones only for a gain >= ubTheta2 (see there), no time window.
                              // 1 = 24/11 (S20, with ubGrace 1 s): once the plan on disk reaches today's upper bound (brands = brands with stock that some
                              // patrol can reach within today's steps, servings = sum over spots of min(stock, patrols that can
                              // reach it); fuel ignored, so it is a valid bound), never write again: today's TC1-TC3 cannot rise
                              // and the last submission stays at the time the bound was reached. 0 = before 24/11
    double ubGrace = 1.0;     // ubFreeze: for this many seconds after the day start a plan at the bound may still replace the one
                              // on disk if its planner value (end-of-day terms) is higher by >= ubTheta servings (0 s: the greedy
                              // plan at the bound burnt all fuel on m3 ksk_v2, TC2 -17; 1 s: no loss, R3 c1124u_r3_20261124_1348)
    double ubTheta = 0.5;     // servings (x wServ), see ubGrace
    int diskTel = 0;          // offline match mode: run the production submission policy through AnswerDisk (telemetry tLast)
    double ubTheta2 = 20.0;   // ubFreeze = 2: after the plan on disk reached today's bound, a plan at the bound replaces it (at any
                              // time) only if its value for the days after (planner value incl. end-of-day terms, or today +
                              // rollout days at the final pick) is higher by >= ubTheta2 servings (x wServ). 20 servings = one
                              // patrol's full fuel shortfall (wFuelShort); a rollout brand (wBrand) always passes. Smaller values
                              // let the slow drift of wTime/wRoad/fuel terms trigger late resubmissions (R1 24/11: m35 9 s vs 1 s)
    int escort = 0;           // P24: 1 = when refuelers = patrols, each refueler shadows one patrol (same cell, same commands):
                              // plan the patrols alone with unlimited fuel, refuelers copy their patrol (after meeting on day 0);
                              // selection also tries R = n/2 (pairs by start positions). 0 = production
    int ownTickMul = 1;       // our road ticks per planned patrol tick (2 inside the escort reduced problem: the refueler shadows)
    int fastOnly = 0;         // 1 = every patrol leg takes the fastest feasible path variant (escort: fewest steps, fuel is free)
    double selDtMax = 30.0;   // P17: cap on simulated seconds per day in the legacy selection simulations (1.0 = before 24/11:
                              // the cap made selection use ~2 x days seconds whatever the limit, 30-60 s on ksk_v2 maps).
                              // 30 = use the whole limit (production since 24/11, R3 c1123b_r3_20261123_1730)
    int selTc1 = 2;           // P23: legacy selection phase 2 also takes a refueler pair whose simulated TC1 (match brands) is
                              // higher than the single's (the old rule asked TC2 +2 only; m56 ksk_v2: pairs 36 brands, singles 35).
                              // 1 = take it on one quick sim (R3 round 1: 1/3 seeds fell to 34); 2 = confirm it first with K
                              // paired seeds, mean TC1 >= single + 0.5 (production since 24/11: m56 36/36/36, base 35 x 6)
    int lastFast = 0;         // P9: last day only, each patrol leg takes the fastest path variant whose fuel still leaves the
                              // cheapest fuel of the legs up to the next refuel meeting (fuel left at the last dusk is worthless)
    double wCover = 0.0;      // P24: end-of-day value of tomorrow's brand coverage: x wBrand per brand that no patrol can reach
                              // tomorrow (steps of tomorrow, fuel left or full when standing on a refueler); 0 = off
    double coverNew = 5.0;    // P24: weight multiplier for a brand never eaten in the match (TC1)
    double wStrand = 0.0;     // P27: a patrol short of fuel for tomorrow that reaches no refueler with the fuel it has left at
                              // dusk loses the part of tomorrow until a refueler drives to it: x wBrand x shortfall share x
                              // min(1, refueler steps / tomorrow's steps). 0 = off (the stranding then costs only wFuelShort =
                              // 100 units = 0.1 brand-day, so the search strands a patrol for one more brand today; btq_18 25/11)
    double wStrandNew = 0.0;  // P27b: the stranding above also costs x wNewBrand x shortfall share x min(1, refueler steps /
                              // tomorrow's steps) x (brands never eaten in the match nor today) / patrols. 0 = off
    double portStrand = 0.0;  // P27: wStrand of the fuel-cautious portfolio variants 2 and 6 only (0 = off): the rollouts, which
                              // value the next two days with full brand weights, then always have a non-stranding candidate
    int sync = 0;            // base threads restart from their common best at syncAt of the search time
    double syncAt = 0.5, syncT0 = 2.0;
    // refueler selection: 0 = legacy (each agent as single refueler, switch only if TC2 +2), 1 = by refueler COUNT
    // (central positions), screened once, then replicated with different seeds; epsilon-lexicographic on the means
    double selPairTc3 = 0.15; // legacy selection: also accept a second refueler when TC2 is saturated (single within selSatTol of
                              // TC1 x days), the pair keeps TC2 and its TC3 is higher by this share (0 = off). The legacy
                              // rule compared singles on TC3 but pairs on TC2 only (+2), so a saturated map never got a pair.
    double selSatTol = 2.0;   // TC2 within this of the bound TC1 x days counts as saturated in a quick simulation
    int selMode = 0;          // 0 legacy, 1 v2 (by count, dropped 20/11), 2 = x vs x+1 (29/11, selectTypesX)
    double selXa = 1.0;       // selMode 2: multiplier on a = fuelPerStep x meeting ticks / fuel limit (r* = n a / (1 + a))
    double selXbias = 2.0;    // selMode 2: extra TC2 margin to switch to MORE refuelers (short simulations overrate them, 20/11)
    double selXr1 = 0.45;     // selMode 2: share of the selection time for round 1 (positions of both counts)
    int selXth = 1;           // selMode 2: threads per quick simulation (fewer, longer-searched simulations when > 1)
    double selXz = 2.0;       // selMode 2: paired-difference standard errors a TC2/TC3 gain must exceed
    int selK = 3;             // minimum replicates per kept candidate in round 2 (more if threads allow)
    int selKeep = 3;          // candidates kept after the screening round
    int selRmax = -1;         // largest refueler count tried (-1 = auto: min(n-1, max(2, ceil(n/2))))
    double selEps1 = 0.5;     // replicate-mean TC1 difference treated as a tie
    double selEps2 = 2.0;     // replicate-statistic TC2 difference treated as a tie (then TC3 decides); quick sims resolve TC2 to ~2
    double selEps3 = 0.02;    // relative TC3 difference treated as a tie (then the prior = central positions wins)
    double selScreen = 0.5;   // share of the selection time used by the screening rounds (1a singles, 1b R >= 2)
    int selStat = 1;          // replicate statistic: 0 mean, 1 mean of the better half, 2 best replicate
    double selSplit = 0.5;    // share of the screening time for round 1a (no refueler + every single refueler)
    double selMinDt = 0.35;   // minimum simulated seconds per day in the replicate round (fewer replicates instead)
    int selRule = 1;          // 0 = epsilon-lexicographic among kept (v2e); 1 = the prior (central positions of the default
                              // count) is the incumbent, replaced only by a candidate that beats it beyond the replicate noise
    double selZ = 2.0;        // selRule 1: a difference counts when it exceeds selZ standard errors (floors selEps2 / selEps3)
    double selGate2 = 1.0;    // selRule 1: a TC3 gain counts only if TC2 is higher by >= min(selGate2, TC2 upper bound - incumbent
                              // TC2), the bound being TC1 x days: short simulations overrate TC2 of configurations with more
                              // refuelers (easier to plan), so equal simulated TC2 is not enough to trade for TC3
    int selPos = 1;           // position variants: every single refueler, and k-median / best singles for R >= 2
    int rollTc1 = 0;          // rollout aimed at TC1 (28/11, user): 1 = rollout days add only wNewBrand x new match brands (no
                              // brands / servings of the rollout days: on the 2-day bed they cost ~20 brands for no day-2 brand
                              // gain), and no rollout at all once every brand of the map is eaten in the match. 0 = production
    double rollLockB = 0;     // P29: rollout pick may take a candidate with fewer brands today than the best one only if its total
                              // beats every max-brand candidate by >= rollLockB x wBrand per brand given up (0 = production)
    int coverRep = 0;         // P29: TC2-first repair of a plan: insert spots of brands not covered today, each try also with a
                              // refuel meeting at an earlier waypoint (1 = after init, 2 = also on best at coverAt of the search, 3 = as 2 and each
                              // try also drops visits of brands covered twice: dropDup) on
                              // threads with odd id (0 = production)
    double coverAt = 0.5;
    double hardNew = 0;       // P27 round 4: a brand new to the match is worth wNewBrand x (1 + hardNew x hardness), hardness in [0,1] =
                              // least fastest-path time (hardFuel=1: fuel / fuelLimit) from any patrol's dawn to a spot of the brand / day steps (0 = production)
    int hardFuel = 0;
    double wReach = 0;        // P27 round 5 (multi-day TC1): end-of-horizon penalty wReach x wNewBrand per brand never eaten (match + plan)
                              // that the patrols cannot still collect in the days after the horizon: greedy nearest-spot chain per patrol
                              // within the remaining steps and its fuel (a full tank if a refueler can reach it in half the remaining
                              // steps); active when 1..reachDays days remain after the horizon (0 = production)
    int reachDays = 2;
    int partInit = 0;         // P29 round 8: odd non-sync threads drop today's plan and start from a randomized cheapest-insertion
                              // patrol partition (fastGreedy with cost noise partNoise), forced even if worse (0 = production)
    double partNoise = 0.6;
    int msInit = 0;           // M0 (planner v2, 27/11): threads tid >= msKeep start from structurally different plans instead of
                              // the production init: kind cycles 1 cluster (brand reps to the nearest patrol, min-max balanced),
                              // 2 fuel k-median (brand reps to the patrol with the cheapest fuel path), 3 brand-first greedy +
                              // greedy refuel meetings, 4 station (refueler parks at the most central key, meetings only there);
                              // the second round of kinds adds cost noise msNoise. Warm start is ignored on those threads. 0 = off
    int msKeep = 2;           // M0: threads keeping the production init (warm start + fastGreedy)
    double msNoise = 0.3;
    int soft = 1;             // production since 27/11 20:10 (user). M1 (planner v2, 27/11): soft fuel and step constraints in the search (horizon 1 only). A leg the
                              // patrol cannot afford (fuel) or finish today (steps) no longer kills the rest of its day: it drives
                              // on and the plan pays lamF x fuel missing + lamS x steps over the day; refuelers likewise for steps.
                              // Only feasible plans become best (written / submitted); infeasible ones that score above the best
                              // are repaired (Held-Karp per segment, refuel meeting before the first deficit, drop least valuable
                              // visit). The penalties adapt so about softTarget of the accepted states are infeasible. 0 = off
    double lamF0 = 100;       // M1: initial penalty per missing fuel unit (score units: brand 1000, serving 5)
    double lamS0 = 50;        // M1: initial penalty per step over the day
    double softTarget = 0.25; // M1: share of infeasible accepted states the penalty adaptation aims at
    double softRepairGap = 0.002;  // M1: seconds between two repair attempts of one search thread
    int stopMode = 2;         // M2a (28/11, docs/THIET_KE_M2.md): a refueler "stop" = its consecutive waypoints on the same key. 1 = every
                              // patrol served at the stop refuels at max(its arrival, the refueler's arrival at the stop) and
                              // leaves, without waiting for the stop's other patrols (the rules refuel everyone on the cell at
                              // each tick); the refueler still leaves once all of them arrived (L1). 2 = as 1 plus stop moves. 0 = production (sequential)
    int stopMv = 80;          // M2a: stopMode 2 also tries stop moves (relocate / merge / split / attach) with this chance per mille
    int stopCells = 40;        // M2b: extra key cells usable as meeting points: the N cells (not keys yet, not next to a chosen
                              // one) lying on most fastest paths between two spots (0 = production; M2b uses 40)
    int rescue = 0;           // M2b: 1 = rescue move (rescueMv per mille): a patrol short of fuel (first deficit, or no meeting
                              // today and dawn fuel < fuelLimit / 4) gets a refuel meeting at the least-detour key before the
                              // deficit (its dawn cell when idle), with the refueler nearest to that key
    int rescueMv = 40;
    int leaveRule = 1;        // M2b: 2 = L2 (user): the stop split move takes the latest-arriving patrol of a stop and meets it
                              // on its way (key before its meeting), as a stop right after the others (1 = L1 only)
    int stationMv = 40;        // M2c: station move chance per mille (consolidate 1-3 consecutive stops of a refueler at the key with
                              // the least summed patrol detour + half the refueler's detour, docs/THIET_KE_M2.md 7.1); 0 = off
    int pathVar = 3;          // path variants per leg (27/11, user idea): 3 = production (fastest, balanced = min steps + fuel,
                              // cheapest); 5 = fastest, then the least-steps path with fuel <= minF + k/4 (maxF - minF) for
                              // k = 3, 2, 1, then the cheapest (minF / maxF = fuel of the cheapest / fastest path within one tank).
                              // Reaches the steps/fuel Pareto points the weighted 'balanced' path cannot (non-convex ones);
                              // probe on 345 days: step loss when fuel binds 1.8 -> 0.3 per leg (reports/probe/PARETO_PATHS_20261127.md)
    int meetIns = 0;          // P29: per mille of compound moves 'insert a spot of a brand not covered today into the patrol with the
                              // cheapest insertion, plus a refuel meeting at a waypoint before it' (0 = production)
    int fastIns = 0;          // P12/P15: per mille of compound moves 'switch a patrol's day-0 legs to the fastest variant,
                              // then insert the cheapest of a few sampled spots it does not visit today' (0 = production)
    int coverMove = 0;        // per mille of moves that insert a spot of an uncovered brand        // threads search with different objective weights  // if jamS1 > 0: weight of a future day = 1 at <= jamS0 steps, 0 at >= jamS1 steps          // pick the best thread by planner objective (1) or by today's exact score (0)
    // ---- m2plus (02/12/2026) variants. Every default below reproduces src_m2csc exactly (see CHANGELOG.md) ----
    int rollDays = 2;         // v3: rollout days when roll >= 2 (src_m2csc: 2 = tomorrow + day after), capped by the days left;
                              // 3 lets a 4-day match be rolled out to its end from day 0 (x10 P3-H: H = days left if <= 3)
    int rollEndGate = 0;
    int rollEnd = 0;          // v3b: when at most rollEnd days are left after today, the rollouts cover all of them (x10 P3-H rule
                              // "H = days left if <= 3"); other days keep rollDays. 0 = off
    int rollProbe = 0;        // exactly three future days: 1 = gate a shortlisted extension, 2 = report both picks and execute the prefix
    int rollRep = 0;          // v7: in the TC1 phase (some brand of the map stays uneaten even after the best candidate), rollRep
                              // rollouts per candidate with other seeds, value = their mean (advisor D19: single-seed rollouts). 0/1 = off
    double rollNewDisc = 0;   // v8: a new-to-match brand found by a rollout counts (1 - rollNewDisc) x wNewBrand (0.01: equal brand
                              // totals then prefer the plan that takes more new brands today, which are certain). 0 = off
    int tc1Div = 0;           // v4: number of search threads (highest thread ids) that value a new-to-match brand at tc1W instead of
                              // wNewBrand, on days >= tc1From while some brand of the map is still uneaten and rollouts run; their
                              // bests are ordinary rollout candidates (scored with the base weights), so the rollout decides whether
                              // deferring a new brand for more daily brands pays within the horizon. 0 = off
    double tc1W = 0;          // v4: wNewBrand of the diversity threads
    double tc1W2 = -1;        // v4: every second diversity thread uses this weight instead (-1 = tc1W)
    int tc1From = 1;          // v4: first day the diversity threads run
    int selRep = 0;           // v5: legacy selection phase 1 (n singles + no refueler) fills idle threads with up to selRep replicates
                              // per candidate (seeds 1, 7920, ...; same per-day time, one wave) and compares replicate means. 0 = off
    int selConf = 0;          // v9: a phase-1 switch away from the heuristic incumbent must be confirmed by selConf paired seeds per
                              // side (phase 1 shortened to 45 % / 60 % of the time, the confirmation runs up to the old phase-1 end);
                              // advisor D31/E-1 "switch only on a clear quick-sim margin, confirmed on paired seeds". 0 = off
};

static const int NV = 5;  // max path variants (Ctx::nv in use: 3 = 0 fastest, 1 balanced, 2 fuel-cheapest; 5 = pathVar 5).
                          // Variants are ordered: a higher index never needs more fuel nor fewer steps (eval falls back upward)

struct Leg { int t = 0, f = 0, road = 0; int spOff = 0, spCnt = 0; int rcOff = 0, rcCnt = 0; int pOff = -1, pCnt = 0; };  // pOff: own cell chain (pathVar 5)

static const int BRK = -1;  // day-break marker key
struct WP { int key; int ref; int var; };  // patrol waypoint: ref=-1 plain visit, else refueler index
struct RW { int key; int pat; int var = 0; };  // refueler waypoint: pat=-1 pure move, else patrol index; var = path variant

struct Sol {
    vector<vector<WP>> pr;  // per patrol
    vector<vector<RW>> rr;  // per refueler
};

// M2b (28/11): candidate stop cells = the n cells (not keys, not adjacent to a key or to a chosen cell) crossed by the most
// fastest paths between two spots (step costs with today's road status; Dijkstra from every spot with parent pointers)
inline vector<int> stopCellPick(const Board& b, const vector<int8_t>& road, const vector<int>& keyOf, int n) {
    const int N = b.N, nS = b.spots.size();
    vector<long> cnt(N, 0);
    vector<int> dist(N), par(N);
    for (int a = 0; a < nS; ++a) {
        std::fill(dist.begin(), dist.end(), INT_MAX);
        std::fill(par.begin(), par.end(), -1);
        int src = b.spots[a].pos;
        dist[src] = 0;
        std::priority_queue<std::pair<int, int>, vector<std::pair<int, int>>, std::greater<>> pq;
        pq.push({0, src});
        while (!pq.empty()) {
            auto [d, p] = pq.top(); pq.pop();
            if (d != dist[p]) continue;
            int w = Board::stepCost(b.cell[p], road[p]);
            for (int q : b.nb[p]) if (q >= 0 && d + w < dist[q]) { dist[q] = d + w; par[q] = p; pq.push({dist[q], q}); }
        }
        for (int z = a + 1; z < nS; ++z) {
            int c = b.spots[z].pos;
            if (dist[c] == INT_MAX) continue;
            for (int x = par[c]; x >= 0 && x != src; x = par[x]) cnt[x]++;
        }
    }
    vector<int> ord;
    for (int c = 0; c < N; ++c) if (cnt[c] > 0 && keyOf[c] < 0) ord.push_back(c);
    std::sort(ord.begin(), ord.end(), [&](int x, int y) { return cnt[x] != cnt[y] ? cnt[x] > cnt[y] : x < y; });
    vector<char> blocked(N, 0);
    for (int c = 0; c < N; ++c) if (keyOf[c] >= 0) { blocked[c] = 1; for (int q : b.nb[c]) if (q >= 0) blocked[q] = 1; }
    vector<int> out;
    for (int c : ord) {
        if ((int)out.size() >= n) break;
        if (blocked[c]) continue;
        out.push_back(c);
        blocked[c] = 1;
        for (int q : b.nb[c]) if (q >= 0) blocked[q] = 1;
    }
    return out;
}

struct Ctx {
    const Board* B = nullptr;
    int S = 0, day = 0, nDays = 0;
    vector<int8_t> road;
    vector<Agent> ag;
    vector<int> pid, rid;  // agent indices of patrols / refuelers
    int nP = 0, nR = 0;
    int nS = 0, K = 0;
    vector<int> keyCell, keyOfCell;
    vector<int> pStartKey, rStartKey;
    vector<int> pStartFuel;
    vector<char> matchBrands;  // brand -> already collected in match
    vector<Leg> leg;           // [v][a][b]
    vector<int> legSpots;
    vector<int> legRc, legRt;     // road cells (compressed index) on a leg and our ticks there
    // road congestion model: our ticks today on road cell r -> penalty jamPen[r*JX + min(x,JX-1)]
    static const int JX = 24;
    vector<int> roadIdx, roadCells;
    vector<double> jamPen;
    vector<int> own1, own2;       // our own road ticks per cell yesterday / the day before (empty = unknown)
    bool jamOn = false;
    vector<vector<int>> par[NV];  // [srcKey][cell] prev cell (tree variants only: all for nv 3; 0 and 4 for nv 5)
    int nv = 3;                   // path variants in use (Params::pathVar)
    vector<int> legPath;          // pathVar 5: cell chains dst -> src of the budget variants
    int nextSteps = 0;            // steps of the day after the planning horizon (0 if none)
    bool fuelCap = false;
    double fpDemand = 0, fpDetScale = 1, fpLambda = 1;  // fuelPrice / fpVar (see Params)         // wFuelMode 1 active for this day (next day not short)
    int H = 1;                    // horizon days (1 or 2)
    int dayEnd[2] = {0, 0};       // global time at end of horizon day h
    int S1 = 0;                   // steps of tomorrow (0 if last day)
    Params P;
    // positional potential for tomorrow (per key): computed optionally
    vector<double> keyPot;
    // P24 brand coverage tomorrow: coverF[k * nCovB + bi] = least fuel to reach a spot of brand brandIds[bi] from key k within
    // tomorrow's steps (INT_MAX if none); covBrand[bi] = brand id
    int nCovB = 0;
    vector<int> coverF, covBrand;
    bool lastDay = false;          // P9: no next day
    vector<double> hardB;          // P27 hardNew: per-brand hardness (empty when off)
    int reachRem = 0;              // P27 wReach: steps of the days after the horizon (0 = term off)
    vector<int> reachSp;           // P27 wReach: spots of brands not yet eaten in the match

    const Leg& L(int v, int a, int b) const { return leg[((size_t)v * K + a) * K + b]; }

    void build(const Board& b, int dayIdx, const vector<Agent>& agents, const vector<int8_t>& roadStatus,
               const vector<char>& mb, const vector<int>& extraKeys = {}) {
        B = &b; day = dayIdx; nDays = (int)b.daySteps.size();
        S = b.daySteps[std::min(dayIdx, nDays - 1)];
        S1 = (dayIdx + 1 < nDays) ? b.daySteps[dayIdx + 1] : 0;
        H = (P.horizon >= 2 && S1 > 0) ? 2 : 1;
        dayEnd[0] = S; dayEnd[1] = S + (H == 2 ? S1 : 0);
        nextSteps = (dayIdx + H < nDays) ? b.daySteps[dayIdx + H] : 0;
        {
            vector<int> ds(b.daySteps.begin(), b.daySteps.end());
            std::sort(ds.begin(), ds.end());
            double med = ds.empty() ? 0.0 : (ds.size() % 2 ? ds[ds.size() / 2] : 0.5 * (ds[ds.size() / 2 - 1] + ds[ds.size() / 2]));
            fuelCap = P.wFuelMode == 1 && nextSteps > 0 && nextSteps >= P.fuelCapShort * med;
        }
        road = roadStatus; ag = agents;
        pid.clear(); rid.clear();
        for (int i = 0; i < (int)ag.size(); ++i) (ag[i].kind == PATROL ? pid : rid).push_back(i);
        nP = pid.size(); nR = rid.size();
        nS = b.spots.size();
        keyCell.clear(); keyOfCell.assign(b.N, -1);
        auto addKey = [&](int c) { if (keyOfCell[c] < 0) { keyOfCell[c] = keyCell.size(); keyCell.push_back(c); } return keyOfCell[c]; };
        for (int s = 0; s < nS; ++s) addKey(b.spots[s].pos);
        pStartKey.clear(); rStartKey.clear(); pStartFuel.clear();
        for (int i : pid) { pStartKey.push_back(addKey(ag[i].pos)); pStartFuel.push_back(ag[i].fuel); }
        for (int i : rid) rStartKey.push_back(addKey(ag[i].pos));
        for (int c : extraKeys) addKey(c);
        if (P.stopCells > 0) for (int c : stopCellPick(b, roadStatus, keyOfCell, P.stopCells)) addKey(c);
        K = keyCell.size();
        matchBrands = mb; matchBrands.resize(std::max<int>(b.nBrands, mb.size()), 0);
        // patrol start fuel: refuel at t=0 if co-located with refueler
        for (int p = 0; p < nP; ++p)
            for (int r = 0; r < nR; ++r) if (rStartKey[r] == pStartKey[p]) pStartFuel[p] = b.fuelLimit;
        roadIdx.assign(b.N, -1); roadCells.clear();
        for (int c = 0; c < b.N; ++c) if (b.cell[c] == ROAD) { roadIdx[c] = roadCells.size(); roadCells.push_back(c); }
        computeFuelPrice();
        nv = P.pathVar >= 5 ? 5 : 3;
        computeLegs();
        reachRem = 0; reachSp.clear();
        if (P.wReach > 0) {
            int left = nDays - (dayIdx + H);
            if (left >= 1 && left <= P.reachDays) {
                for (int d = dayIdx + H; d < nDays; ++d) reachRem += b.daySteps[d];
                for (int k = 0; k < nS; ++k) { int br = b.spots[k].brand; if (!(br < (int)matchBrands.size() && matchBrands[br])) reachSp.push_back(k); }
            }
        }
        hardB.clear();
        if (P.hardNew > 0) {
            hardB.assign(std::max(1, b.nBrands), 1.0);
            for (int k = 0; k < nS; ++k) {
                int br = b.spots[k].brand;
                for (int i = 0; i < nP; ++i) {
                    const Leg& l = L(0, pStartKey[i], k);
                    double h = P.hardFuel ? (double)l.f / std::max(1, b.fuelLimit) : (double)l.t / std::max(1, S);
                    hardB[br] = std::min(hardB[br], std::max(0.0, std::min(1.0, h)));
                }
            }
        }
        computePotential();
        computeJam();
        computeCover();
        lastDay = (dayIdx >= nDays - 1);
    }

    void computeCover() {
        nCovB = 0; coverF.clear(); covBrand.clear();
        if (P.wCover <= 0 || nextSteps <= 0) return;
        const Board& b = *B;
        covBrand = b.brandIds;
        nCovB = covBrand.size();
        vector<int> bidx(std::max(1, b.nBrands), -1);
        for (int q = 0; q < nCovB; ++q) if (covBrand[q] >= 0 && covBrand[q] < (int)bidx.size()) bidx[covBrand[q]] = q;
        coverF.assign((size_t)K * nCovB, INT_MAX);
        for (int k = 0; k < K; ++k)
            for (int sp = 0; sp < nS; ++sp) {
                int br = b.spots[sp].brand;
                int q = (br >= 0 && br < (int)bidx.size()) ? bidx[br] : -1;
                if (q < 0) continue;
                int& f = coverF[(size_t)k * nCovB + q];
                for (int v = 0; v < nv; ++v) {
                    const Leg& l = L(v, k, sp);
                    if (l.t <= nextSteps) f = std::min(f, l.f);
                }
            }
    }

    // fuelPrice: fuel needed over the next fpDays (discounted) and, for mode 2, the ratio of tomorrow's mean step cost to
    // today's (scales detour steps). Road status of each next day: today's status advanced by the day-to-day transition
    // matrix measured on 56 real replays (smooth stays smooth 93%, busy -> 39/44/17%, jam -> 23/15/62%).
    void computeFuelPrice() {
        const Board& b = *B;
        fpDemand = 0; fpDetScale = 1;
        if (P.fuelPrice <= 0) return;
        static const double TM[3][3] = {{0.926, 0.057, 0.017}, {0.393, 0.436, 0.172}, {0.231, 0.151, 0.618}};
        double fixF = 0, fixS = 0, nRoad = 0;
        vector<std::array<double, 3>> dist;
        for (int c = 0; c < b.N; ++c) {
            if (b.cell[c] == PLAIN || b.cell[c] == MOUNTAIN) { fixF += Board::fuelCost(b.cell[c]); fixS += Board::stepCost(b.cell[c], 0); }
            else if (b.cell[c] == ROAD) { std::array<double, 3> d{0, 0, 0}; d[std::min(2, std::max(0, (int)road[c]))] = 1; dist.push_back(d); nRoad += 1; }
        }
        auto roadSteps = [&]() { double t = 0; for (auto& d : dist) for (int k = 0; k < 3; ++k) t += d[k] * Board::stepCost(ROAD, k); return t; };
        double todaySteps = fixS + roadSteps();
        int adv = 0;
        double w = 1;
        for (int k = 1; k <= P.fpDays; ++k) {
            int dd = day + H - 1 + k;
            if (dd >= nDays) break;
            double fps = P.fuelPerStep;
            if (P.fuelPrice == 2) {
                while (adv < dd - day) {
                    for (auto& d : dist) {
                        std::array<double, 3> e{0, 0, 0};
                        for (int a = 0; a < 3; ++a) for (int c2 = 0; c2 < 3; ++c2) e[c2] += d[a] * TM[a][c2];
                        d = e;
                    }
                    ++adv;
                }
                double st = fixS + roadSteps();
                // fuelPerStep scaled by the predicted traffic: fuel per step of the board with the predicted road status
                // over the same with every road smooth (jammed roads -> slower moves -> less fuel per step)
                fps = P.fuelPerStep * (fixS + nRoad) / std::max(1.0, st);
                if (k == 1) fpDetScale = st / std::max(1.0, todaySteps);
            }
            fpDemand += w * fps * b.daySteps[dd];
            w *= P.fpDisc;
        }
    }

    static int extraSteps(int st) { return st == 0 ? 0 : (st == 1 ? 1 : 3); }
    // per road cell: expected traversals tomorrow (importance) x extra steps our ticks cause tomorrow / day after
    void computeJam() {
        const Board& b = *B;
        jamOn = P.wJam > 0 && S1 > 0 && !roadCells.empty();
        if (!jamOn) { jamPen.clear(); return; }
        int R = roadCells.size();
        // importance: fastest paths (all roads smooth) between each spot and its nearest spots
        vector<double> imp(R, 0.0);
        {
            vector<int8_t> smooth(b.N, 0);
            int pairs = 0;
            vector<int> dist(b.N), par(b.N);
            for (int a = 0; a < nS; ++a) {
                std::fill(dist.begin(), dist.end(), INT_MAX);
                int src = b.spots[a].pos;
                dist[src] = 0; par[src] = -1;
                typedef std::pair<int, int> QE;
                std::priority_queue<QE, vector<QE>, std::greater<QE>> pq;
                pq.push({0, src});
                while (!pq.empty()) {
                    auto [d, p] = pq.top(); pq.pop();
                    if (d != dist[p]) continue;
                    int w = Board::stepCost(b.cell[p], 0) * 8 + Board::fuelCost(b.cell[p]);
                    for (int dd = 0; dd < 6; ++dd) {
                        int q = b.nb[p][dd];
                        if (q >= 0 && d + w < dist[q]) { dist[q] = d + w; par[q] = p; pq.push({dist[q], q}); }
                    }
                }
                vector<std::pair<int, int>> nn;
                for (int c = 0; c < nS; ++c) if (c != a && dist[b.spots[c].pos] < INT_MAX) nn.push_back({dist[b.spots[c].pos], c});
                std::sort(nn.begin(), nn.end());
                for (int k = 0; k < (int)nn.size() && k < P.jamNN; ++k) {
                    ++pairs;
                    for (int c = b.spots[nn[k].second].pos; c != src; c = par[c]) {
                        int p = par[c];
                        if (roadIdx[p] >= 0) imp[roadIdx[p]] += 1.0;
                    }
                }
            }
            double scale = pairs > 0 ? (double)nS * P.jamLegs / pairs : 0;
            for (auto& x : imp) x *= scale;
            if (getenv("ALPHA_DEBUG")) {
                double sm = 0, mx = 0; int nz = 0;
                for (double x : imp) { sm += x; mx = std::max(mx, x); nz += x > 0; }
                std::fprintf(stderr, "jam imp: sum %.1f max %.2f nonzero %d/%d pairs %d\n", sm, mx, nz, (int)imp.size(), pairs);
            }
        }
        int Pl = std::max(1, b.players);
        auto dayW = [&](int dd) -> double {
            if (dd >= nDays) return 0.0;
            if (P.jamS1 <= 0) return 1.0;
            double S2 = b.daySteps[dd];
            if (S2 <= P.jamS0) return 1.0;
            if (S2 >= P.jamS1) return 0.0;
            return (P.jamS1 - S2) / (P.jamS1 - P.jamS0);
        };
        double w1 = dayW(day + 1), w2 = P.wJam2 * dayW(day + 2);
        if (w1 + w2 <= 0) { jamOn = false; jamPen.clear(); return; }
        jamPen.assign((size_t)R * JX, 0.0);
        for (int r = 0; r < R; ++r) {
            int c = roadCells[r];
            int o1 = own1.empty() ? 0 : own1[c], o2 = own2.empty() ? 0 : own2[c];
            int lo = road[c] == 0 ? 0 : (road[c] == 1 ? b.busyThr : b.jamThr);
            double oth = std::max(0.0, (double)lo * Pl - o1 - o2);  // others' ticks over two days (lower bound)
            double base1 = o1 + oth, base2 = oth;
            int s10 = b.roadStatusFromTraffic(base1 / Pl), s20 = b.roadStatusFromTraffic(base2 / Pl);
            for (int x = 0; x < JX; ++x) {
                int s1 = b.roadStatusFromTraffic((base1 + x) / Pl), s2 = b.roadStatusFromTraffic((base2 + x) / Pl);
                double e = w1 * (extraSteps(s1) - extraSteps(s10)) + w2 * (extraSteps(s2) - extraSteps(s20));
                jamPen[(size_t)r * JX + x] = P.wJam * imp[r] * e;
            }
        }
    }

    // greedy single-patrol orienteering estimate of spots collectable tomorrow from each key
    void computePotential() {
        keyPot.assign(K, 0.0);
        if (nextSteps <= 0) return;
        vector<char> vis(nS);
        for (int k = 0; k < K; ++k) {
            double bestCnt = 0;
            for (int rep = 0; rep < 2; ++rep) {
                std::fill(vis.begin(), vis.end(), 0);
                int cur = k, t = 0, cnt = 0;
                if (k < nS) { vis[k] = 1; cnt++; }
                while (true) {
                    int bn = -1; double bv = 1e18;
                    for (int s = 0; s < nS; ++s) {
                        if (vis[s]) continue;
                        int tt = L(0, cur, s).t;
                        if (t + tt > nextSteps) continue;
                        double v = tt;
                        if (rep == 1) {  // look one step ahead: prefer spots near other spots
                            int nn = 1 << 20;
                            for (int s2 = 0; s2 < nS; ++s2) if (!vis[s2] && s2 != s) nn = std::min(nn, L(0, s, s2).t);
                            v = tt + 0.5 * std::min(nn, 60);
                        }
                        if (v < bv) { bv = v; bn = s; }
                    }
                    if (bn < 0) break;
                    t += L(0, cur, bn).t; cur = bn; vis[bn] = 1; cnt++;
                }
                bestCnt = std::max<double>(bestCnt, cnt);
            }
            keyPot[k] = bestCnt;
        }
    }

    int stepC(int c) const { return Board::stepCost(B->cell[c], road[c]); }
    int fuelC(int c) const { return Board::fuelCost(B->cell[c]); }

    void computeLegs() {
        const Board& b = *B;
        int N = b.N;
        leg.assign((size_t)nv * K * K, Leg());
        legSpots.clear(); legRc.clear(); legRt.clear(); legPath.clear();
        vector<int64_t> dist(N);
        vector<int> tt(N), ff(N), rd(N);
        for (int v = 0; v < nv; ++v) {
            if (nv == 5 && v >= 1 && v <= 3) continue;  // budget variants: layered DP below
            if (v == 1 && P.fpVar) {  // lambda = median over patrols of the fastest steps to the nearest refueler / F
                vector<double> ds;
                for (int pk : pStartKey) {
                    int m = 1 << 20;
                    for (int rk : rStartKey) m = std::min(m, leg[((size_t)0 * K + pk) * K + rk].t);
                    if (m < (1 << 20)) ds.push_back(m);
                }
                if (ds.empty()) fpLambda = 4.0;
                else { std::nth_element(ds.begin(), ds.begin() + ds.size() / 2, ds.end()); fpLambda = ds[ds.size() / 2] / std::max(1, b.fuelLimit); }
                fpLambda = std::min(4.0, std::max(1.0 / 64, fpLambda));
            }
            const int64_t lamQ = (int64_t)std::llround(fpLambda * 64);
            par[v].assign(K, vector<int>());
            for (int a = 0; a < K; ++a) {
                vector<int>& pr = par[v][a];
                pr.assign(N, -1);
                std::fill(dist.begin(), dist.end(), INT64_MAX);
                int src = keyCell[a];
                dist[src] = 0; tt[src] = 0; ff[src] = 0; rd[src] = 0;
                typedef std::pair<int64_t, int> QE;
                std::priority_queue<QE, vector<QE>, std::greater<QE>> pq;
                pq.push({0, src});
                while (!pq.empty()) {
                    auto [d, p] = pq.top(); pq.pop();
                    if (d != dist[p]) continue;
                    int st = stepC(p), fu = fuelC(p);
                    int64_t w;
                    if (v == 0) w = (int64_t)st * 65536 + fu;
                    else if (v == 1) w = P.fpVar ? ((int64_t)st * 64 + lamQ * fu) * 65536 + st : (int64_t)(st + fu) * 65536 + st;
                    else w = (int64_t)fu * 65536 + st;  // fuel-cheapest (variant 2, or 4 when nv = 5)
                    for (int dd = 0; dd < 6; ++dd) {
                        int q = b.nb[p][dd];
                        if (q < 0) continue;
                        if (d + w < dist[q]) {
                            dist[q] = d + w; pr[q] = p;
                            tt[q] = tt[p] + st; ff[q] = ff[p] + fu; rd[q] = rd[p] + (b.cell[p] == ROAD ? st : 0);
                            pq.push({dist[q], q});
                        }
                    }
                }
                for (int bk = 0; bk < K; ++bk) {
                    int dst = keyCell[bk];
                    Leg& l = leg[((size_t)v * K + a) * K + bk];
                    if (dist[dst] == INT64_MAX) { l.t = 1 << 20; l.f = 1 << 20; continue; }
                    l.t = tt[dst]; l.f = ff[dst]; l.road = rd[dst];
                    l.spOff = legSpots.size();
                    for (int c = dst; c != src; c = pr[c]) if (b.spotAt[c] >= 0) legSpots.push_back(b.spotAt[c]);
                    l.spCnt = legSpots.size() - l.spOff;
                    l.rcOff = legRc.size();
                    for (int c = dst; c != src; c = pr[c]) {
                        int p = pr[c];
                        if (b.cell[p] == ROAD) { legRc.push_back(roadIdx[p]); legRt.push_back(stepC(p)); }
                    }
                    l.rcCnt = legRc.size() - l.rcOff;
                }
            }
        }
        if (nv == 5) computeBudgetLegs();
    }

    // pathVar 5: variants 1..3 = least steps with fuel <= minF + (4 - v)/4 (maxF - minF), where minF / maxF are the fuel of the
    // cheapest / fastest path within one tank. Layered DP over fuel (every move costs >= 1 fuel, so (fuel, cell) is acyclic):
    // T[f][c] = least steps reaching c with exactly f fuel, capped at the largest fastest-leg fuel from the source (<= tank).
    // A pair with no path within a tank copies the cheapest variant (4).
    void computeBudgetLegs() {
        const Board& b = *B;
        const int N = b.N, FL = std::max(1, b.fuelLimit);
        vector<int> T, PR, chain;
        for (int a = 0; a < K; ++a) {
            int fcap = 0;
            for (int bk = 0; bk < K; ++bk) { int f0 = L(0, a, bk).f; if (f0 < (1 << 20)) fcap = std::max(fcap, f0); }
            fcap = std::min(fcap, FL);
            const size_t W = (size_t)(fcap + 1) * N;
            T.assign(W, INT_MAX); PR.assign(W, -1);
            const int src = keyCell[a];
            T[src] = 0;
            for (int f = 0; f <= fcap; ++f) {
                const size_t ro = (size_t)f * N;
                for (int p = 0; p < N; ++p) {
                    const int tp = T[ro + p];
                    if (tp == INT_MAX) continue;
                    const int f2 = f + fuelC(p);
                    if (f2 > fcap) continue;
                    const int t2 = tp + stepC(p);
                    const size_t r2 = (size_t)f2 * N;
                    for (int dd = 0; dd < 6; ++dd) {
                        int q = b.nb[p][dd];
                        if (q >= 0 && t2 < T[r2 + q]) { T[r2 + q] = t2; PR[r2 + q] = p; }
                    }
                }
            }
            for (int bk = 0; bk < K; ++bk) {
                const int dst = keyCell[bk];
                int minF = -1, maxF = -1, best = INT_MAX;
                for (int f = 0; f <= fcap; ++f) { int t = T[(size_t)f * N + dst]; if (t < best) { best = t; if (minF < 0) minF = f; maxF = f; } }
                for (int v = 1; v <= 3; ++v) {
                    Leg& l = leg[((size_t)v * K + a) * K + bk];
                    if (minF < 0) { l = L(4, a, bk); continue; }
                    const int fb = minF + (maxF - minF) * (4 - v) / 4;
                    int bf = -1, bt = INT_MAX;
                    for (int f = minF; f <= fb; ++f) { int t = T[(size_t)f * N + dst]; if (t < bt) { bt = t; bf = f; } }
                    chain.clear();
                    for (int c = dst, f = bf;;) {
                        chain.push_back(c);
                        if (c == src && f == 0) break;
                        int p = PR[(size_t)f * N + c];
                        f -= fuelC(p); c = p;
                    }
                    l = Leg();
                    l.t = bt; l.f = bf;
                    for (size_t i = 1; i < chain.size(); ++i) if (b.cell[chain[i]] == ROAD) l.road += stepC(chain[i]);
                    l.spOff = legSpots.size();
                    for (size_t i = 0; i + 1 < chain.size(); ++i) if (b.spotAt[chain[i]] >= 0) legSpots.push_back(b.spotAt[chain[i]]);
                    l.spCnt = legSpots.size() - l.spOff;
                    l.rcOff = legRc.size();
                    for (size_t i = 1; i < chain.size(); ++i) {
                        int p = chain[i];
                        if (b.cell[p] == ROAD) { legRc.push_back(roadIdx[p]); legRt.push_back(stepC(p)); }
                    }
                    l.rcCnt = legRc.size() - l.rcOff;
                    l.pOff = legPath.size(); l.pCnt = chain.size();
                    legPath.insert(legPath.end(), chain.begin(), chain.end());
                }
            }
        }
    }

    // direction list for path from key a to key b with variant v
    void pathDirs(int v, int a, int bk, vector<int>& out) const {
        vector<int> cells;
        int src = keyCell[a];
        const Leg& l = L(v, a, bk);
        if (l.pOff >= 0) cells.assign(legPath.begin() + l.pOff, legPath.begin() + l.pOff + l.pCnt);  // dst .. src
        else {
            const int tv = (nv == 5 && v >= 1 && v <= 3) ? 4 : v;  // a budget variant copied from the cheapest
            for (int c = keyCell[bk]; c != src; c = par[tv][a][c]) cells.push_back(c);
            cells.push_back(src);
        }
        std::reverse(cells.begin(), cells.end());
        for (size_t i = 0; i + 1 < cells.size(); ++i) {
            int p = cells[i], q = cells[i + 1], dir = -1;
            for (int d = 0; d < 6; ++d) if (B->nb[p][d] == q) dir = d;
            out.push_back(dir);
        }
    }
};

// timeline segment for action generation
struct Seg { int from, to, var, depart, day, set = 0; };  // set: variant stored in the plan (var may fall back to a cheaper one)

struct EvalRes {
    double score = -1e18;
    bool ok = false;
    int newBrands = 0, brands = 0, serv = 0;     // today
    int brands1 = 0, serv1 = 0;                  // tomorrow (horizon part)
    double fuelDef = 0, stepOver = 0;            // M1 soft mode: fuel missing, steps over the day (0 when hard / feasible)
    bool feas = true;                            // M1: no soft violation
    vector<int> negAt, overAt;                   // M1: per patrol, first waypoint index with a fuel deficit / step overrun (-1)
    vector<int> pArr;          // arrival time per patrol waypoint (flattened via offsets), -1 not executed
    vector<int> pOff;
    vector<int> rArr, rOff;
};

struct Evaluator {
    const Ctx* C;
    vector<int> seenStamp; int stamp = 1;
    vector<int> cnt;  // [day*nS + sp]
    vector<int> brandSeen;
    vector<int> pIdx, pT, pF, pK, pAlive, pPendArr, pPendFuel, pPendVar, pDay;
    vector<int> rIdx, rT, rK, rAlive, rPendArr, rDay;
    vector<int> pMeetOrd, rMatch, patArrAt, refArrAt, refStopArr;  // refStopArr: refueler arrival at the stop of a waypoint (stopMode)
    vector<int> lfNeed;  // P9: cheapest fuel needed after each patrol waypoint up to the next refuel meeting
    double busyTime = 0; int roadTicks = 0; long tailSteps = 0;
    vector<char> today;
    vector<int> jx, jst, jtouch; int jstamp = 0;
    double jamCost = 0;
    inline void addJam(const Leg& l) {
        const Ctx& c = *C;
        for (int q = 0; q < l.rcCnt; ++q) {
            int r = c.legRc[l.rcOff + q];
            if (jst[r] != jstamp) { jst[r] = jstamp; jx[r] = 0; jtouch.push_back(r); }
            jx[r] += c.legRt[l.rcOff + q];
        }
    }
    double lamF = 100, lamS = 50;  // M1 soft penalties (per thread, adapted by the searcher)
    explicit Evaluator(const Ctx* c) : C(c) { lamF = c->P.lamF0; lamS = c->P.lamS0; }

    static constexpr int UNK = -1, NEVER = INT_MAX / 2;

    EvalRes eval(const Sol& s, vector<vector<Seg>>* psegs = nullptr, vector<vector<Seg>>* rsegs = nullptr) {
        EvalRes R;
        evalInto(s, R, psegs, rsegs);
        return R;
    }
    void evalInto(const Sol& s, EvalRes& R, vector<vector<Seg>>* psegs = nullptr, vector<vector<Seg>>* rsegs = nullptr) {
        const Ctx& c = *C;
        const Board& b = *c.B;
        const int nP = c.nP, nR = c.nR, nS = c.nS;
        R.ok = false; R.score = -1e18;
        R.pOff.assign(nP + 1, 0);
        for (int i = 0; i < nP; ++i) R.pOff[i + 1] = R.pOff[i] + s.pr[i].size();
        R.rOff.assign(nR + 1, 0);
        for (int r = 0; r < nR; ++r) R.rOff[r + 1] = R.rOff[r] + s.rr[r].size();
        R.pArr.assign(R.pOff[nP], -1);
        R.rArr.assign(R.rOff[nR], -1);
        pMeetOrd.assign(R.pOff[nP], -1);
        rMatch.assign(R.rOff[nR], -1);
        for (int r = 0; r < nR; ++r) {
            const auto& rr = s.rr[r];
            for (int i = 0; i < nP; ++i) {
                int ri = 0;
                for (int w = 0; w < (int)s.pr[i].size(); ++w) {
                    if (s.pr[i][w].ref != r || s.pr[i][w].key < 0) continue;
                    while (ri < (int)rr.size() && rr[ri].pat != i) ++ri;
                    if (ri >= (int)rr.size()) break;
                    pMeetOrd[R.pOff[i] + w] = ri;
                    rMatch[R.rOff[r] + ri] = w;
                    ++ri;
                }
            }
        }
        patArrAt.assign(R.pOff[nP], UNK);
        refArrAt.assign(R.rOff[nR], UNK);
        const bool stopM = c.P.stopMode > 0;
        if (stopM) refStopArr.assign(R.rOff[nR], UNK);
        if ((int)seenStamp.size() < 2 * nP * nS) seenStamp.assign(2 * nP * nS, 0);
        ++stamp;
        cnt.assign(2 * nS, 0);
        pIdx.assign(nP, 0); pT.assign(nP, 0); pF.assign(nP, 0); pK.assign(nP, 0); pAlive.assign(nP, 1);
        pPendArr.assign(nP, -1); pPendFuel.assign(nP, 0); pPendVar.assign(nP, 0); pDay.assign(nP, 0);
        rIdx.assign(nR, 0); rT.assign(nR, 0); rK.assign(nR, 0); rAlive.assign(nR, 1); rPendArr.assign(nR, -1); rDay.assign(nR, 0);
        busyTime = 0; roadTicks = 0; tailSteps = 0;
        const bool soft = c.P.soft && c.H == 1;  // M1
        R.fuelDef = 0; R.stepOver = 0; R.feas = true;
        if (soft) { R.negAt.assign(nP, -1); R.overAt.assign(nP, -1); }
        const bool jam = c.jamOn;
        if (jam) {
            if (jst.size() != c.roadCells.size()) { jst.assign(c.roadCells.size(), 0); jx.assign(c.roadCells.size(), 0); }
            ++jstamp; jtouch.clear();
        }
        if (psegs) psegs->assign(nP, {});
        if (rsegs) rsegs->assign(nR, {});
        auto visit = [&](int i, int sp, int d) {
            int& st = seenStamp[(d * nP + i) * nS + sp];
            if (st == stamp) return;
            st = stamp; cnt[d * nS + sp]++;
        };
        for (int i = 0; i < nP; ++i) {
            pK[i] = c.pStartKey[i]; pF[i] = c.pStartFuel[i];
            int sp = b.spotAt[c.keyCell[pK[i]]];
            if (sp >= 0) visit(i, sp, 0);
        }
        for (int r = 0; r < nR; ++r) rK[r] = c.rStartKey[r];
        const bool lf = c.P.lastFast && c.lastDay && c.H == 1;
        if (lf) {
            lfNeed.assign(R.pOff[nP], 0);
            for (int i = 0; i < nP; ++i) {
                const auto& route = s.pr[i];
                int len = route.size();
                for (int w = len - 2; w >= 0; --w) {
                    int need = 0;
                    if (route[w].ref < 0 && route[w].key >= 0 && route[w + 1].key >= 0) {
                        int mf = INT_MAX;
                        for (int v = 0; v < c.nv; ++v) mf = std::min(mf, c.L(v, route[w].key, route[w + 1].key).f);
                        need = mf + lfNeed[R.pOff[i] + w + 1];
                    }
                    lfNeed[R.pOff[i] + w] = need;
                }
            }
        }
        bool progress = true;
        while (progress) {
            progress = false;
            for (int i = 0; i < nP; ++i) {
                const auto& route = s.pr[i];
                while (pIdx[i] < (int)route.size()) {
                    int w = pIdx[i];
                    const WP& wp = route[w];
                    int flat = R.pOff[i] + w;
                    if (wp.key < 0) {  // day break
                        if (pDay[i] == 0 && c.H == 2) {
                            tailSteps += std::max(0, c.dayEnd[0] - pT[i]);
                            pDay[i] = 1; pT[i] = std::max(pT[i], c.dayEnd[0]); pAlive[i] = 1;
                            int sp = b.spotAt[c.keyCell[pK[i]]];
                            if (sp >= 0) visit(i, sp, 1);
                        }
                        pIdx[i]++; progress = true; continue;
                    }
                    int lim = c.dayEnd[pDay[i]];
                    if (pAlive[i] && pPendArr[i] < 0) {
                        int chosen = -1;
                        if (lf) {  // last day: fastest variant that keeps the fuel for the rest of the route (to the next refuel)
                            int need = lfNeed[flat];
                            for (int vv = 0; vv < c.nv && chosen < 0; ++vv) {
                                const Leg& l = c.L(vv, pK[i], wp.key);
                                if (l.f + need <= pF[i] && pT[i] + l.t <= lim) chosen = vv;
                            }
                        }
                        if (chosen < 0)
                        for (int vv = c.P.fastOnly ? 0 : wp.var; vv < c.nv; ++vv) {
                            const Leg& l = c.L(vv, pK[i], wp.key);
                            if (l.f <= pF[i] && pT[i] + l.t <= lim) { chosen = vv; break; }
                        }
                        if (chosen < 0 && soft) {  // M1: drive on, pick the variant with the cheapest violation
                            double bv = 1e300;
                            for (int vv = 0; vv < c.nv; ++vv) {
                                const Leg& l = c.L(vv, pK[i], wp.key);
                                if (l.t >= (1 << 20)) continue;
                                double v = lamF * (std::max(0, -(pF[i] - l.f)) - std::max(0, -pF[i])) +
                                           lamS * std::max(0, pT[i] + l.t - std::max(lim, pT[i])) + 1e-3 * l.t;
                                if (v < bv) { bv = v; chosen = vv; }
                            }
                            if (chosen >= 0) {
                                const Leg& l = c.L(chosen, pK[i], wp.key);
                                int dneg = std::max(0, -(pF[i] - l.f)) - std::max(0, -pF[i]);
                                int ov = std::max(0, pT[i] + l.t - std::max(lim, pT[i]));
                                if (dneg > 0) { R.fuelDef += dneg; if (R.negAt[i] < 0) R.negAt[i] = w; }
                                if (ov > 0) { R.stepOver += ov; if (R.overAt[i] < 0) R.overAt[i] = w; }
                            }
                        }
                        if (chosen < 0) pAlive[i] = 0;
                        else {
                            const Leg& l = c.L(chosen, pK[i], wp.key);
                            pPendArr[i] = pT[i] + l.t; pPendFuel[i] = pF[i] - l.f; pPendVar[i] = chosen;
                        }
                    }
                    int ro = (wp.ref >= 0) ? pMeetOrd[flat] : -1;
                    if (!pAlive[i]) {  // skip waypoint
                        if (ro >= 0 && patArrAt[flat] == UNK) patArrAt[flat] = NEVER;
                        pIdx[i]++; progress = true; continue;
                    }
                    int arr = pPendArr[i], depart = arr;
                    bool refuel = false;
                    if (ro >= 0) {
                        if (patArrAt[flat] == UNK) progress = true;
                        patArrAt[flat] = arr;
                        int ra = (stopM ? refStopArr : refArrAt)[R.rOff[wp.ref] + ro];
                        if (ra == UNK) break;
                        if (ra != NEVER && ra <= lim) { depart = std::max(arr, ra); refuel = true; }
                    }
                    const Leg& l = c.L(pPendVar[i], pK[i], wp.key);
                    if (psegs) (*psegs)[i].push_back({pK[i], wp.key, pPendVar[i], pT[i], pDay[i], wp.var});
                    busyTime += l.t; roadTicks += l.road;
                    if (jam && pDay[i] == 0) addJam(l);
                    for (int q = 0; q < l.spCnt; ++q) visit(i, c.legSpots[l.spOff + q], pDay[i]);
                    pK[i] = wp.key; pF[i] = refuel ? b.fuelLimit : pPendFuel[i];
                    if (depart > lim && !(soft && arr > lim)) depart = lim;  // M1: an overrunning patrol keeps its late time
                    pT[i] = depart; R.pArr[flat] = arr;
                    pPendArr[i] = -1; pIdx[i]++;
                    progress = true;
                }
            }
            for (int r = 0; r < nR; ++r) {
                const auto& route = s.rr[r];
                while (rIdx[r] < (int)route.size()) {
                    int w = rIdx[r];
                    const RW& rw = route[w];
                    int flat = R.rOff[r] + w;
                    if (rw.key < 0) {
                        if (rDay[r] == 0 && c.H == 2) { rDay[r] = 1; rT[r] = std::max(rT[r], c.dayEnd[0]); rAlive[r] = 1; }
                        rIdx[r]++; progress = true; continue;
                    }
                    int lim = c.dayEnd[rDay[r]];
                    if (rAlive[r] && rPendArr[r] < 0) {
                        const Leg& l = c.L(rw.var, rK[r], rw.key);
                        if (rT[r] + l.t > lim && !(soft && l.t < (1 << 20))) rAlive[r] = 0;
                        else {
                            if (rT[r] + l.t > lim) R.stepOver += rT[r] + l.t - std::max(lim, rT[r]);  // M1
                            rPendArr[r] = rT[r] + l.t;
                        }
                    }
                    int pw = (rw.pat >= 0) ? rMatch[flat] : -1;
                    if (!rAlive[r]) {
                        if (pw >= 0 && refArrAt[flat] == UNK) refArrAt[flat] = NEVER;
                        if (stopM && refStopArr[flat] == UNK) refStopArr[flat] = NEVER;
                        rIdx[r]++; progress = true; continue;
                    }
                    int arr = rPendArr[r], depart = arr;
                    if (pw >= 0) {
                        if (refArrAt[flat] == UNK) progress = true;
                        refArrAt[flat] = arr;
                        if (stopM && refStopArr[flat] == UNK)  // first waypoint of a stop: the whole stop knows the arrival
                            for (int k = w; k < (int)route.size() && route[k].key == rw.key; ++k)
                                if (refStopArr[R.rOff[r] + k] == UNK) { refStopArr[R.rOff[r] + k] = arr; progress = true; }
                        int pa = patArrAt[R.pOff[rw.pat] + pw];
                        if (pa == UNK) break;
                        if (pa != NEVER && (pa <= lim || soft)) depart = std::max(arr, pa);
                    }
                    const Leg& l = c.L(rw.var, rK[r], rw.key);
                    if (rsegs) (*rsegs)[r].push_back({rK[r], rw.key, rw.var, rT[r], rDay[r]});
                    roadTicks += l.road;
                    if (jam && rDay[r] == 0) addJam(l);
                    if (depart > lim && !soft) depart = lim;
                    else if (soft && depart > lim) R.stepOver += depart - std::max(lim, arr);  // M1: waiting past the day
                    rK[r] = rw.key; rT[r] = depart; R.rArr[flat] = arr;
                    rPendArr[r] = -1; rIdx[r]++;
                    progress = true;
                }
            }
        }
        for (int i = 0; i < nP; ++i) if (pIdx[i] < (int)s.pr[i].size()) { R.ok = false; R.score = -1e18; return; }
        for (int r = 0; r < nR; ++r) if (rIdx[r] < (int)s.rr[r].size()) { R.ok = false; R.score = -1e18; return; }
        R.ok = true;
        const Params& P = c.P;
        brandSeen.assign(std::max(1, b.nBrands), 0);
        double sc = 0;
        for (int d = 0; d < c.H; ++d) {
            int serv = 0, brands = 0, nb = 0; double nbw = 0;
            for (int sp = 0; sp < nS; ++sp) if (cnt[d * nS + sp] > 0) serv += std::min(cnt[d * nS + sp], b.spots[sp].stock);
            today.assign(b.nBrands, 0);
            for (int sp = 0; sp < nS; ++sp) if (cnt[d * nS + sp] > 0) today[b.spots[sp].brand] = 1;
            for (int br = 0; br < b.nBrands; ++br) if (today[br]) {
                ++brands;
                if (!c.matchBrands[br] && !brandSeen[br]) { ++nb; nbw += c.hardB.empty() ? 1.0 : 1.0 + P.hardNew * c.hardB[br]; }
            }
            for (int br = 0; br < b.nBrands; ++br) if (today[br]) brandSeen[br] = 1;
            double g = (d == 0) ? 1.0 : P.gamma;
            sc += g * (P.wNewBrand * (c.hardB.empty() ? (double)nb : nbw) + P.wBrand * brands + P.wServ * serv);
            if (d == 0) { R.brands = brands; R.newBrands = nb; R.serv = serv; }
            else { R.brands1 = brands; R.serv1 = serv; }
        }
        if (P.fpTail > 0) {  // unused patrol time at the end of today (patrols still on day 0 here)
            for (int i = 0; i < nP; ++i) if (pDay[i] == 0) tailSteps += std::max(0, c.dayEnd[0] - pT[i]);
            sc += P.wServ * P.fpStepServ * P.fpTail * tailSteps;
        }
        sc -= P.wTime * busyTime + P.wRoad * roadTicks;
        if (soft) {  // M1
            R.feas = R.fuelDef <= 0 && R.stepOver <= 0;
            sc -= lamF * R.fuelDef + lamS * R.stepOver;
        }
        jamCost = 0;
        if (jam) {
            for (int r : jtouch) jamCost += c.jamPen[(size_t)r * Ctx::JX + std::min(jx[r], Ctx::JX - 1)];
            sc -= jamCost;
        }
        if (c.nextSteps > 0 && P.lookTerminal) {
            double need = std::min<double>(b.fuelLimit, c.nextSteps * P.fuelPerStep);
            for (int i = 0; i < nP; ++i) {
                int f = pF[i];
                for (int r = 0; r < nR; ++r) if (rK[r] == pK[i]) f = b.fuelLimit;
                double sh = std::max(0.0, need - f) / std::max(1.0, need);
                double pen = P.wFuelShort * sh;
                if (c.fuelCap && pen > 0) {  // shortfall = a detour tomorrow when a refueler is reachable with the fuel left
                    int det = INT_MAX;
                    for (int r = 0; r < nR; ++r)
                        if (c.L(c.nv - 1, pK[i], rK[r]).f <= pF[i]) det = std::min(det, c.L(0, pK[i], rK[r]).t);
                    if (det < INT_MAX) {
                        if (P.fuelPrice > 0)  // refuels the shortfall costs: lambda = detour / F steps per fuel unit
                            pen = std::min(pen, P.wServ * P.fpStepServ * det * c.fpDetScale / std::max(1, b.fuelLimit) *
                                                    std::max(0.0, c.fpDemand - f));
                        else pen = std::min(pen, P.wServ * P.fuelDetourRate * det);
                    }
                }
                if (P.wStrand > 0 && sh > 0 && nR > 0) {  // P27: no refueler reachable with the fuel left -> one must drive here
                    bool reach = false;
                    int tm = 1 << 20;
                    for (int r = 0; r < nR && !reach; ++r) {
                        if (rK[r] == pK[i] || c.L(c.nv - 1, pK[i], rK[r]).f <= pF[i]) reach = true;
                        else tm = std::min(tm, c.L(0, rK[r], pK[i]).t);
                    }
                    if (!reach) pen += P.wStrand * P.wBrand * sh * std::min(1.0, (double)tm / std::max(1, c.nextSteps));
                }
                if (P.wStrandNew > 0 && sh > 0 && nR > 0) {  // P27b: the same stranding, priced in never-eaten brands
                    bool reach = false;
                    int tm = 1 << 20;
                    for (int r = 0; r < nR && !reach; ++r) {
                        if (rK[r] == pK[i] || c.L(c.nv - 1, pK[i], rK[r]).f <= pF[i]) reach = true;
                        else tm = std::min(tm, c.L(0, rK[r], pK[i]).t);
                    }
                    if (!reach) {
                        int U = 0;  // brands never eaten in the match nor in this plan
                        for (int br : b.brandIds)
                            if (!(br < (int)c.matchBrands.size() && c.matchBrands[br]) && !(br < (int)brandSeen.size() && brandSeen[br])) ++U;
                        pen += P.wStrandNew * P.wNewBrand * sh * std::min(1.0, (double)tm / std::max(1, c.nextSteps)) *
                               ((double)U / std::max(1, nP));
                    }
                }
                sc -= pen;
            }
            if (P.wPos > 0 && !c.keyPot.empty())
                for (int i = 0; i < nP; ++i) sc += P.wPos * P.wServ * c.keyPot[pK[i]];
            if (c.nCovB > 0) {  // P24: brands no patrol can reach tomorrow from where it ends today
                double unc = 0;
                for (int q = 0; q < c.nCovB; ++q) {
                    bool cov = false;
                    for (int i = 0; i < nP && !cov; ++i) {
                        int f = pF[i];
                        for (int r = 0; r < nR; ++r) if (rK[r] == pK[i]) f = b.fuelLimit;
                        cov = c.coverF[(size_t)pK[i] * c.nCovB + q] <= f;
                    }
                    if (!cov) {
                        int br = c.covBrand[q];
                        bool never = br >= 0 && br < (int)c.matchBrands.size() && !c.matchBrands[br] &&
                                     !(br < (int)brandSeen.size() && brandSeen[br]);
                        unc += never ? P.coverNew : 1.0;
                    }
                }
                sc -= P.wCover * P.wBrand * unc;
            }
            if (c.reachRem > 0 && !c.reachSp.empty()) {  // P27 wReach: never-eaten brands the patrols can no longer collect
                thread_local vector<int> cand; thread_local vector<char> got, want;
                cand.clear();
                for (int sp : c.reachSp) { int br = b.spots[sp].brand; if (!(br < (int)brandSeen.size() && brandSeen[br])) cand.push_back(sp); }
                if (!cand.empty()) {
                    got.assign(std::max(1, b.nBrands), 0); want.assign(std::max(1, b.nBrands), 0);
                    for (int sp : cand) want[b.spots[sp].brand] = 1;
                    for (int i = 0; i < nP; ++i) {
                        int at = pK[i], T = c.reachRem, F = pF[i];
                        bool met = false;
                        for (int r = 0; r < nR; ++r) if (rK[r] == pK[i]) met = true;
                        if (met) F = b.fuelLimit;
                        else if (2 * F < b.fuelLimit) {
                            int tr = 1 << 20;
                            for (int r = 0; r < nR; ++r) tr = std::min(tr, c.L(0, rK[r], pK[i]).t);
                            if (2 * tr <= T) { F = b.fuelLimit; T -= tr; }
                        }
                        for (int guard = 0; guard < 64; ++guard) {
                            int bj = -1, bt = INT_MAX;
                            for (int sp : cand) {
                                if (got[b.spots[sp].brand]) continue;
                                const Leg& l = c.L(0, at, sp);
                                if (l.t <= T && l.f <= F && l.t < bt) { bt = l.t; bj = sp; }
                            }
                            if (bj < 0) break;
                            const Leg& l = c.L(0, at, bj);
                            T -= l.t; F -= l.f; at = bj; got[b.spots[bj].brand] = 1;
                        }
                    }
                    int unc = 0;
                    for (int br = 0; br < b.nBrands; ++br) if (want[br] && !got[br]) ++unc;
                    sc -= P.wReach * P.wNewBrand * unc;
                }
            }
        }
        R.score = sc;
    }
};

}  // namespace alpha
