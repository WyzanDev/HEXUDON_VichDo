// HEXA5: the HEXA4U core (hexa4u/core/hexa4u.cpp at commit 3e9628a) under the HEXA5_* switch names. HEXA5 is HEXA4U
// with the FLEET3 h3 type choice by default (hexa/fleet.py, engine "hexa5" in hexa/solver.py) and FIBO3's FBUD on
// (HEXA5_FBUD = 1: fuel for the whole match when the team has no refueler). With a refueler in the team, or with
// HEXA5_FBUD=0, this core plays days exactly as HEXA4U's. HEXA4U (hexa4u/) is frozen and not changed for HEXA5.
// HEXA4U's own header follows, its switches renamed.
//
// HEXA4U: the stable HEXA4 core (hexa4/core/hexa4.cpp at tag hexa4-v1) under the HEXA5_* switch names, with three
// of HEXA4's off-by-default options on by default (2026-11-26, see hexa4u/README.md): HEXA5_OPOLX = 0.05,
// HEXA5_OPOLF = 0 and HEXA5_POSV = 0.5. Each alone was within noise or not adopted in HEXA4; the three together
// beat HEXA4 in clearly more same-seed games than they lost. HEXA5_OPOLX=0 HEXA5_OPOLF=-1 HEXA5_POSV=0 is HEXA4.
// The text below is HEXA4's.
//
// HEXA4: the HEXA3 core (hexa3/core/hexa3.cpp) under the HEXA5_* switch names, with these changes:
//  * agent types are chosen by hexa/fleet.py, which replays the leading fleets through the whole game; this core
//    lists every configuration of the type search's first round on stderr (the shortlist);
//  * the plan carries refuel appointments (Sol::apt, HEXA5_RDV): for each day and refueler, which patrol it serves
//    at each of its first RDV_K services and how they meet (Sim::appoint). The search mutates them as it mutates
//    routes; an empty or impossible appointment falls back to HEXA3's reactive refueler rule;
//  * the plan carries a path mode per patrol and window day (Sol::pm, HEXA5_PATH): the fastest path, the fastest
//    path the tank can finish, or the path with the least fuel (Sim::pathDir, tables in buildFuelPaths);
//  * the plan of day i can be chosen by playing day i+1 out (HEXA5_ROLL, chooseByRollout): candidate plans,
//    among them the same window searched with other weights of day i against day i+1, are each followed by a
//    short search of day i+1 from the state they leave;
//  * the window score can value the brands the match has not taken yet by whether the patrols can still reach
//    them before the game ends (HEXA5_FRONT, Sim::frontier), and a search move sends a patrol towards one;
//  * the plan so far is printed whenever the search improves it (HEXA5_ANYTIME, checkpoint), and a watchdog thread
//    ends the process a little past the time limit (HEXA5_WATCHDOG): the last complete RESULT block is always a
//    plan to submit (hexa/solver.py parses it, and kills the core itself a little later still);
//  * a share of the search iterations re-plan one patrol's window-day-0 visits with a fast model of path legs
//    (HEXA5_OPOL, Alns::opol): a simulated annealing over the visit order, checked by the full simulation.
// The text below is HEXA3's.
//
// HEXA3: rolling-window HEXUDON solver, derived from HEXA2 (hexa2/core/hexa2.cpp).
//
// One call plans the window of days given in the input (HEXA3 sends 2 days for
// the day search and 3 days for agent types) and returns the plan of day i.
// Same model and search as HEXA2 (beam init, parallel ALNS with late acceptance,
// three epochs, full step simulation that mirrors src/hexudon_cli/core/day.py).
// Differences from HEXA2:
//  * two-phase day search: day i alone for 60% of the time, then that plan is
//    extended into the window (the joint window can make day-i search harder);
//
//  * 10% of the iterations reorder one patrol's day-i visits by travel time
//    (asymmetric 2-opt and or-opt);
//  * a patrol standing on a spot does not start a leg it cannot finish before
//    the day ends: it parks and collects there again at the next day start;
//  * a refueler meets the patrol at the cell that is cheapest for the refueler
//    and waits off the road when idle; a patrol with no visit left and a tank
//    that is not full counts as stalling at the end of the day, so it is filled
//    before the next day when the refueler has time to spare (without this a
//    drained patrol could stay stranded for days on fuel-poor maps);
//  * stall predictions are cached while nothing they depend on changed (exact);
//  * a window that does not end the game also scores the state it leaves: a
//    patrol loses the part of the next day it would stand dry before a refueler
//    reaches it, so tanks are no longer drained far from refuelers; among equal
//    stalls the emptiest tank is served first; a patrol parks only before a leg
//    that fits in a full day;
//  * a search (and its beam initialisation) stops early when its plan reaches
//    the window's upper bound.
// Every change has a HEXA5_* switch (below); with all of them at 0 the core follows HEXA2's rules.
//
// Input/output are whitespace text produced/parsed by hexa/solver.py.
#include <bits/stdc++.h>
using namespace std;
typedef long long ll;
using Clock = chrono::steady_clock;

static Clock::time_point g_t0;
static inline double now_s() { return chrono::duration<double>(Clock::now() - g_t0).count(); }
// tuning knobs (environment): HEXA_ACCEPT=0 late acceptance, 1 simulated annealing
static int g_accept = 0; static double g_t0sa = 300, g_t1sa = 3;
// HEXA5_STALL: iterations without a thread-best improvement before a jump/kick;
// HEXA5_EPOCHS: search epochs per window; HEXA5_KICK: share of visits removed by a kick.
// HEXA5_SYNC=1: HEXA's periodic pull to the global best instead of stall jumps/kicks;
// HEXA5_RESTART_ALL=1: every thread starts a new epoch from the global best (as HEXA).
static int g_stall = 500, g_epochs = 3, g_sync = 0, g_restartAll = 0; static double g_kick = 0.25;
static double g_initFrac = 0.15, g_initCap = 1.5;   // beam init time = min(frac * remaining, cap)
// Defaults since 2026-11-17 (multi-seed check in PROJECT_STATUS.md): no fuel bonus,
// 2 new spots per repair, 2-opt on 20% of the iterations. Old behaviour:
// HEXA5_FUEL_W=0.1 HEXA5_EXTRA=0 HEXA5_2OPT=0.
static double g_fuelW = 0.0;   // weight of the min-patrol-fuel term inside c3
// HEXA5_TFUEL=w: the state a window leaves behind has a value when the window does not end the game. Each patrol
// is worth w times its share of the next day's serving bound (at the window's last-day weight), minus the share of
// the next day it would stand dry: max(0, steps for the nearest refueler to reach it - steps its fuel lasts) /
// (steps of the day after the window). Without it the window drains tanks it does not pay for: patrols ran dry in
// far corners and stayed idle for days on fuel-poor maps. w = 1 cost servings on maps where refills are easy
// (x10 -9..-16, x03 -2..-7 brands); 0.5 kept the gains without those losses (PROJECT_STATUS.md).
// HEXA5_TFMODE=1 uses min(1, fuel / (HEXA5_TFNEED * steps))^HEXA5_TFEXP instead (no refueler distance).
static double g_tfuel = 0.5, g_tfexp = 1.0, g_tfneed = 0.5;
// In the day-i-alone phase the day after is day i+1, worth dayW[1] / dayW[0] of day i (HEXA5_TFP1 scales it).
static double g_tfp1 = 1.0;
// HEXA5_TFSPF: steps a patrol moves per fuel unit when estimating how long its fuel lasts.
static int g_tfmode = 2; static double g_tfspf = 1.5;
// HEXA5_FBUD=w (FIBO3 #7, 2026-11-27; on in HEXA5 since 2026-12-01): a patrol that no refueler can reach (no
// refueler in the team) must make its fuel last the match. Its fuel at the window end is compared with an even
// share by steps of its window-start fuel, f0 * remain / (remain + window steps); the window-end state is worth
// w * wl * Dr * min(1, fuel / target), wl = the patrol's share of the last window day's serving bound (as
// TFUEL), Dr = steps after the window / steps of a day: x% short of the target costs x% of the days left.
// Without it the one-day TFUEL value let such patrols drain their tanks early (gen_03 fleet 0000: about 15% of
// the tank per day, dry on the last days of an 8-day match). Inactive when the window ends the game.
// HEXA5 default 1 (owner's choice, 2026-12-01): a one-team A/B on 16 fresh generated maps won 5 / lost 4 / tied
// 23 pairs (the losses all with a refueler, where it does not act), not yet checked with traffic or on BTC boards.
// With a refueler in the team it changes nothing; HEXA5_FBUD=0 gives HEXA4U's days for teams without one.
static double g_fbud = 1.0;
static int g_extra = 2;        // random new spots tried by every repair
static double g_2opt = 0.2;    // probability that an iteration reverses a route segment
// HEXA5_PKICKS=n: polish restarts its 2-opt / or-opt descent n times from a segment exchange (double bridge)
// of the best order found so far. Off: 20 restarts cost ALNS iterations (m2 259/260/254/256 with ORIENT 0.2 and
// OKICKS 20, 265/266 with PKICKS 0 and OKICKS 5).
static int g_pkicks = 0;
// HEXA5_ORIENT=p: share of iterations that add a spot to one patrol's day-0 visits (HEXA5_ODROP: share of
// those that first drop one random day-0 visit and add two), reorder the visits (descent + HEXA5_OKICKS
// restarts) and keep the change only when the visits still fit the day on the distance table. Without it
// m7 never found the 29-spot order of one patrol on day 0 (144 servings at 15 s and 27 s, Vu 145).
static double g_orient = 0.2, g_odrop = 0.5; static int g_okicks = 5;
// HEXA3 changes (HEXA2 behaviour: HEXA5_P1=0 HEXA5_POLISH=0 HEXA5_PKICKS=0 HEXA5_ORIENT=0 HEXA5_PARK=0 HEXA5_TOPUP=0 HEXA5_TOPTIE=0 HEXA5_PARKFIX=0 HEXA5_TFUEL=0 HEXA5_RPARK=0
// HEXA5_RNEAR=0 HEXA5_PCACHE=0 HEXA5_EARLY=0 HEXA5_FINALSEL=0).
// HEXA5_P1=f: plan day i alone for a share f of the time, then extend that plan into the window (the joint
// window search alone loses 5-8% of day-i servings to search difficulty).
static double g_p1 = 0.6;
// HEXA5_POLISH=p: share of iterations that reorder one patrol's day-0 visits by travel time (2-opt / or-opt).
static double g_polish = 0.1;
// HEXA5_PARK=1: a patrol standing on a spot does not start a leg it cannot finish before the day ends, so it
// collects there again at the next day start.
static int g_park = 1;
// HEXA5_LAZY=1: refuelers only serve predicted stalls (no chasing of the lowest-fuel patrol). Off: with it, a
// patrol left with an empty tank and no route was never served (m4 -33 servings, m6 -12 brands).
static int g_lazy = 0;
// HEXA5_TOPUP=1: a patrol with no visit left and a tank that is not full counts as stalling at the end of the
// day, so a refueler with time to spare fills it before the next day starts.
static int g_topup = 1;
// HEXA5_TOPTIE=1: among equal predicted stalls (e.g. several top-ups at the day end), serve the emptiest tank first.
static int g_toptie = 1;
// HEXA5_PARKFIX=1: park only before a leg that fits in a full day; a longer leg used to keep the patrol parked forever.
static int g_parkfix = 1;
// HEXA5_RPARK=1: an idle refueler leaves road cells (nearest off-road cell).
static int g_rpark = 1;
// HEXA5_RNEAR=1: a refueler meets its patrol at the trajectory cell that is cheapest for the refueler (travel
// + 2 if the cell is a road cell + 3 per step the patrol would wait at its stall cell) instead of the first reachable cell.
static int g_rnear = 1;
// HEXA5_REACT=1: reactive refueler rule by urgency. A refueler serves the untargeted patrol whose predicted stall
// (a top-up: the day end) minus the refueler's travel time to the stall cell is the earliest, and meets it at the
// trajectory cell where the tank is not full with the lowest cost: travel + 2 on a road + 3 per step the patrol
// waits dry + HEXA5_REACTF per fuel unit still in the tank. No stall to serve: the emptiest tank, same cost.
// Not adopted (2026-11-24, F=3): fewer brand-days on the fuel-poor maps with 1 and 2 refuelers. It did not cut the
// refills of nearly full tanks (a refueler travelling along a patrol's path refills it on every shared cell). With
// one refueler the shortfall is transport capacity (several patrols far apart run dry at the same time), which no
// choice of target or meeting cell removes.
static int g_react = 0; static double g_reactF = 3.0;
// HEXA5_SEEK=1: fuel leash. A patrol no refueler is serving does not start towards its next spot when the fuel to
// get there plus the fuel from there to the nearest refueler (the cell it is heading to, else where it stands) is
// more than its tank holds (and that trip fits a full tank). It walks towards that refueler instead, following it
// as it moves, and waits there until it is filled, then returns to its route. A walk ends with the day. The stall
// predictions of a walking patrol follow the walk; those of a patrol on its route ignore the leash (a walk that
// starts drops the cached prediction). Motivation: with one refueler, several patrols far apart ran dry at once and
// waited for it for long stretches. Counter: g_seekCnt (log only). Not adopted (2026-11-24): every paired game on
// the fuel-poor maps with 1 and 2 refuelers lost brand-days and servings. It cut the dry time with one refueler in
// the maze, but the walks to the refueler and back collect no more than standing dry did.
static int g_seek = 0;
static std::atomic<long long> g_seekCnt{0};
// HEXA5_STRAND=f (HEXA5f; default 0.25 since 03/12, the owner's choice; 0 = off): a patrol with no visit left in
// its route and less than f of a tank is stranded.
// (1) The reactive rule (replan) serves a stranded patrol as a stall now, not as a top-up at the day end: a patrol
//     left dry with an empty route waited behind every patrol predicted to stall later in the day while its
//     refueler rode along a nearly full one (h_e07_0; the real match 8 on bs_08: 309 dry steps with one refueler,
//     29 for another team with one refueler).
// (2) A refueler skips an appointment (Sol::apt) with a patrol that has at least HEXA5_STRANDFULL of a tank while
//     another patrol no refueler serves is stranded or stalled; the reactive rule then serves the stuck one.
// HEXA5_REACT=1 ignores (1).
// On 6 maps (02/12, before F1 + F2) f = 0.25 cut the dry steps on the two bug maps by 20% (the rule set beforehand
// asked for 30%) and did not harm the other four; three quarters of the dry steps were mid-route waits, not strands.
static double g_strand = 0.25, g_strandFull = 0.85;
// HEXA5_KLAZY=1 ("Lazy", the owner's rule, 04/12; 0 = off): the refuelers follow one rule instead of the planned
// appointments (Sol::apt), the reactive rule, HEXA5f and the day-end top-up. A refueler that is free (day start,
// after its meeting, or when another refueler filled its patrol) looks at the patrols that are not full and that no
// other refueler goes to; m = the lowest fuel among them. For each such patrol: its trajectory of the day
// (Sim::predict, the simulator's own rules: route, cell costs, parking, standing where its tank runs out) and the
// refueler's arrival time at every cell (the day's table when the simulated road statuses are the table's, else a
// Dijkstra on the simulated statuses, whose path the refueler then walks) give its meeting cells: the refueler gets
// there before the patrol leaves it, by the day end; the meeting time is the later of the two arrivals. The
// patrol's intercept is its earliest meeting. If m >= k% of a tank only intercepts within half the map count (the
// refueler's travel time at most half the longest fastest-path time between two cells of the day's table) and the
// refueler goes to the lowest-fuel patrol that has one; with none of them, or if m < k%, to the lowest-fuel patrol
// with any meeting (ties: the earlier meeting). It keeps that patrol until they meet. Every plan is played with each
// k of HEXA5_KLAZYK (default 25,50,75) and keeps its best score (Sim::runLazy). HEXA5_KLAZYCHECK=1 (self-test)
// counts the meetings that happen at the planned time and cell.
static int g_klazy = 0, g_klazyChk = 0; static vector<int> g_klazyK = {25, 50, 75};
static std::atomic<long long> g_lzPlan{0}, g_lzOk{0}, g_lzBad{0}, g_lzOther{0};   // HEXA5_KLAZYCHECK counters
// HEXA5_OPOL=p: share of ALNS iterations that re-plan the window-day-0 visits of one patrol with a fast leg model
// (idea from team ALPHA's planner): a leg is the fastest path the simulator walks from a spot (or the patrol's start
// cell) to a spot, with its time, fuel and the spots it enters. A simulated annealing of HEXA5_OPOLIT moves
// (insert at the cheapest place or anywhere, remove, relocate, replace, swap, 2-opt, or-opt) maximises, in order,
// the day-0 brands of the match and of the day (other patrols' day-0 visits by the same model), this patrol's
// day-0 servings (a spot counts while its stock exceeds the other patrols' visits), then the fewest steps. Legs that
// do not fit the day or the tank (no refuels) are not walked, as the visits after them. A strictly better order
// replaces the day-0 visits (the reached part only; later visits stay) and the full simulation then decides as for
// any other move. Motivation: on boards where every patrol collects on its own (stocks >= patrols) the full
// simulation gives the ALNS ~2000 iterations per second per thread; it stopped improving after 0.6 s and left 1-2
// spots per patrol day that a leg-based search finds.
// Adopted 2026-11-24 at 0.05: same types in one match on the BTC boards, most pairs won on servings and none lost by
// more than one (brands at the maximum everywhere); synthetic fuel-short boards within noise. The routes end their days
// earlier (more spots in fewer steps), not later. HEXA5_SELFTEST checks every leg time against the path table.
static double g_opol = 0.05; static int g_opolIt = 20000;
// Counters (log only): searches run, skipped (the leg model does not reach the current day-0 visits: a refuel, a path
// mode or a partial walk), strictly better orders found, and better orders the full simulation scored higher.
static std::atomic<long long> g_opolCalls{0}, g_opolSkip{0}, g_opolBetter{0}, g_opolWin{0};
static std::atomic<long long> g_opolLegs{0}, g_opolLegBad{0};   // HEXA5_SELFTEST: legs checked, wrong times
static std::atomic<long long> g_opolRefill{0};   // HEXA5_OPOLF: searches whose current visits need a refill
// HEXA5_OPOLX=p: share of ALNS iterations that re-plan the day-0 visits of two patrols together with the same leg
// model and HEXA5_OPOLIT annealing moves: those of one patrol, plus ALPHA's moves between patrols (a visit moved to
// the other patrol, two visits swapped, the day-0 tails exchanged). A spot both patrols enter counts up to the stock
// the other patrols leave. Counters as OPOL's. Not adopted (2026-11-24): on stored day inputs it found the same
// servings as OPOL alone (whatever the share or the number of moves), and same types in one match on the BTC boards
// won about as many pairs as it lost, within noise. HEXA4U default 0.05 (2026-11-26), together with HEXA5_OPOLF
// and HEXA5_POSV (see the top of this file).
static double g_opolx = 0.05;
static std::atomic<long long> g_opolxCalls{0}, g_opolxSkip{0}, g_opolxBetter{0}, g_opolxWin{0};
// HEXA5_OPOLF=w: refuels in the leg model (OPOL). A leg the tank cannot finish is walked after a refill to a full
// tank at its first cell, counted as w steps of waiting (time and objective); -1 = no refuel (legs that do not fit
// the tank end the walk). Only with a refueler in the team. Motivation: on some fuel-poor BTC boards the patrols
// start their days with part of a tank and need a refuel within the day, so the current day-0 visits do not fit the
// no-refuel model and OPOL is skipped on about half of the searches, on many days on every search. The full
// simulation (refueler rules and appointments) still decides. Not adopted: same types on those boards it won more
// pairs than it lost, but not where one refueler serves the patrols several times a day; generated fuel-poor maps
// stayed within noise. HEXA4U default 0 (2026-11-26), together with HEXA5_OPOLX and HEXA5_POSV.
static int g_opolf = 0;
// HEXA5_PCACHE=1: cache stall predictions while a patrol's refuel count and the day are unchanged (exact).
static int g_pcache = 1;
// HEXA5_EARLY=c: stop a search as soon as its plan reaches the window's upper bound (all brands every day, every
// serving the stocks allow); after a two-phase day-i search the second phase then gets at most c seconds.
static double g_early = 1.0;
// HEXA5_FINALSEL=1: in a window that ends the game the weights (5:1) only guide the search; the submitted plan
// is the best one seen by the match's own rule (c1, then the unweighted sum of daily brands) when it has more
// brands than the plan that is best by the weights.
// m1: the day-8 window took 32 + 26 brands (5x32 + 26 = 186, a tie with 31 + 31) instead of 30 + 30.
static int g_finalSel = 1;
// HEXA5_RDV=p: share of ALNS iterations that change one refuel appointment of the plan (Sol::apt) instead of the
// routes. An appointment says which patrol a refueler serves at its e-th service of a day (e < RDV_K) and how they
// meet (HEXA5_RDVMODES: modes 0..m-1, see Sim::appoint); -1, or an appointment that cannot be kept, leaves that
// service to the reactive rule (replan). With no appointment (HEXA5_RDV=0) the core behaves exactly as HEXA3.
// Paired runs with the same types: the gain is on fuel-poor maps; 0.35 and modes 0..2 were not better than 0.2.
static double g_rdv = 0.2; static int g_rdvModes = 4;
static const int RDV_K = 4;
// HEXA5_RORD=f (on trial, 0 = off): a second search level for the refuel order. A search candidate whose patrols
// stand dry (a patrol that cannot pay its next move while visits are left, or one at fuel 0 with none left) and
// that scores at least best - HEXA5_RORDM brand-days of window day 0 (+ 100, a whole serving score) below its
// thread's best gets its refuel appointments searched with its routes fixed before it is accepted or rejected:
// HEXA5_RORDN simulations of moves on the order (set, swap, delete or insert one service; a move that gives the
// first dry patrol the service its refueler would start next), keeping a move that does not score lower. A route
// whose stall a better order removes is then no longer rejected for the order it inherited. The order of a day
// is RDV_K + RORD_X services per refueler (Sol::apt2 holds the ones past RDV_K, which only this search sets); a
// service with no appointment, or one that cannot be kept, still goes to the reactive rule. Each thread spends at
// most a share f of its time here. Counters on stderr per epoch ("rord ...").
// HEXA5_RORDALG=1: the order search is a beam (HEXA5_RORDB plans) over window day 0 and then an ALNS over the
// window, within HEXA5_RORDN1 simulations (Alns::rordBA), instead of HEXA5_RORDN random moves (0, the default).
static const int RORD_X = 8;
static double g_rord = 0.0, g_rordM = 1.0; static int g_rordN = 40;
static int g_rordAlg = 0, g_rordN1 = 600, g_rordB = 4;   // HEXA5_RORDALG
// HEXA5_WAYP=p (on trial, 0 = off): route points that are not udon spots, so a patrol can walk towards a refueler or
// end its day in a good place (addWaypoints): kind 1, the centres of the spot clusters by travel time (k-medoids);
// kind 2, the gateways between neighbouring clusters (the off-road cell most shortest paths between their spots
// cross in their middle half). They are spots with no stock (a visit serves nothing), so only the score of the
// plan they change (fuel, meetings, the state the window leaves) keeps them. A share p of the ALNS iterations puts
// one into a route (around the end of window day 0 half of the time) or takes one out; a route holds at most
// HEXA5_WAYPK of them. Counts on stderr ("wayp ...").
// HEXA5_ENDV (default 1 since 02/12, the owner's choice; 0 = off): the value of the state the window leaves (HEXA5_TFUEL, HEXA5_POSV) with one tour
// per refueler: the patrols that would run dry on the day after the window are served in the order with the least
// dry time in all (every order up to 5 patrols with one refueler, else the most urgent first to the refueler there
// first), a patrol is dry from when its fuel runs out until its refueler gets there (F1; HEXA5_TFUEL charges each
// patrol only the time from its nearest refueler as if that refueler served it alone), and the position value of a
// patrol counts only for the share of that day it is not dry (F2).
static double g_wayp = 0.0; static int g_waypK = 2, g_endv = 1;
// HEXA5_DE=1 (HEXA5de, the defensive way, on trial, 0 = off; 03/12, the owner's design): the refuelers follow planned
// stops (Sol::dsp, dleave) instead of the reactive rule and the appointments: per window day up to DE_K stops, each a
// spot and the step of the day the refueler leaves it (arriving later, it leaves at once); after the last stop it
// stays there. Patrols fill up by meeting them: a patrol does not start towards its next spot when its fuel could not
// then take it on to the nearest stop cell, and walks to that stop cell to fill up instead (the HEXA5_SEEK fuel
// leash, on the stops); with no visit left and less than HEXA5_DETOP of a tank it walks to the nearest stop cell its
// fuel reaches. A (day, refueler) with no stop gets one for the whole day when the plan is run: the spot nearest to
// the patrols' next visits (up to 8 each and where they stand, weighted 1.2 - fuel share; greedy k-medoids for
// several refuelers, each refueler to the nearest chosen spot). A share HEXA5_DEP of the ALNS iterations changes the
// stops. With HEXA5_ENDV the window end is valued by Fde (Sim::endDryDe) instead of F1: a patrol walks to a stop.
static int g_de = 0; static double g_dek = 1.0, g_dep = 0.3, g_detop = 0.5;
static const int DE_K = 4;   // HEXA5_DE: stops per refueler and window day
static std::atomic<long long> g_rordCalls{0}, g_rordBetter{0}, g_rordWin{0}, g_rordSims{0}, g_rordUs{0};
// HEXA5_PATH=p: share of the remaining ALNS iterations that change the path mode of one patrol on one window day
// (Sol::pm) instead of the routes. Modes (HEXA5_PATHMODES=m uses 0..m-1, see Sim::pathDir):
//  0 the fastest path (HEXA3), 1 the fastest path the tank can finish, 2 the path with the least fuel when it
//  still arrives before the day ends (else mode 1). A road cell costs 2 fuel per step and a plain cell 1 fuel per
//  2 steps, so the fastest path can drain a tank that a slightly longer path would not. 0 = HEXA3's paths.
// Off by default: paired runs with the same types (0.15, all three modes) gave no gain beyond the day solver's noise
// (gains on some seeds of the fuel-poor maps, losses on others); modes 0..1 alone were worse than no path modes.
static double g_path = 0.0; static int g_pathModes = 3;
// HEXA5_ROLL=1: the plan of day i is chosen by playing day i+1 out. Candidates with different day-i actions (at
// most HEXA5_ROLLK): the window's best; the best plans of the same window with day i weighted w : 1 for each w of
// HEXA5_ROLLW, searched from the window's best for a share HEXA5_ROLLGEN of the kept time (they trade day-i brands
// for day-i+1 brands and fuel, which the threads of one objective do not); the day-i-alone plan; then the
// threads' best plans by window score. Each is followed by HEXA4's own search of day i+1 alone (one thread, the
// same seeds for every plan) from the state it leaves: positions, fuel, brands taken, and day i+1 traffic as the
// window forecasts it. A candidate replaces the window's best only when it has at least HEXA5_ROLLMARGIN more
// brands over both days (c1, then the sum of daily brands); servings decide among those, day i+1's at weight
// HEXA5_ROLLSERVW. HEXA5_ROLLFRAC: share of the day's time kept for all this when it runs. HEXA5_ROLLRISK=1 runs
// it only when, after the first epoch, the window's best plan misses a brand on one of its days; 2 also when day
// i+1 or i+2 is shorter than day i; 0 on every day. With every brand on both window days the candidates were never
// changed (paired runs), so those days only lost search time (servings on brand-full maps). HEXA5_ROLLMIN: the
// kept time must be at least this many seconds (short replays, e.g. of the type choice, never play out a day).
// On by default since 2026-11-23: paired runs with the same types gained brand-days on fuel-poor maps (most on the
// map where the window's forecast of day i+1 misses brands every day); with every brand in the window nothing runs.
static int g_roll = 1, g_rollK = 6, g_rollRisk = 1;
static double g_rollFrac = 0.25, g_rollGen = 0.4, g_rollMargin = 1, g_rollServW = 0.5, g_rollMin = 1.0;
static vector<int> g_rollW = {5, 2, 1};
// HEXA5_FRONT=w: brands the match has not taken yet, valued by whether the patrols can still take them before the
// game ends (the steps left after the window come with the `final` line). A greedy tour of the team from where the
// plan leaves it: again and again, the patrol that can be soonest at a spot of a brand not taken goes there
// (fastest path; plus the nearest refueler's travel to the patrol, taken at the plan's end, when the leg takes
// more fuel than the patrol has, and the tank is then full; out of reach with no refueler); each brand counts
// sigmoid((left - arrival - HEXA5_FRONTM day) / (HEXA5_FRONTT day)), a day being the window's mean day. (Taking
// each brand on its own, with the least time any patrol needs, valued keeping every brand within reach of
// somebody and lost brands on boards where one patrol cannot do both sides; removed.)
// The expected brands of the match, those taken by then plus that soft count of the others, are taken at the end
// of the window and at the end of day i (with the steps left from there), averaged, and added to the score at w
// day-i brand-days per brand: always less than one brand of the match. Taking a brand earlier never lowers the
// value, and while every brand is surely within reach it is the same for every plan: it pulls the plan only once
// a brand is at risk. (The first version counted the brands not taken alone, which paid a plan for leaving a brand
// of day i to day i+1: day-i brands and brand-days were lost on boards where every brand was taken anyway.)
// HEXA5_FRONTMOVE: share of the search iterations that append a spot of such a brand to a patrol's route in place
// of its unreached visits. Inactive in the last window, without patrols, and once every brand is taken.
// On by default since 2026-11-23: paired runs with the same types took more brands of the match on generated
// boards whose far brands lie beyond the window's reach; where every brand was taken anyway the brand-days stayed
// within noise on the practice-like boards and were a little lower on short games. w = 6: against w = 10 it kept
// those brands (one more on the one-patrol board) and lost fewer brand-days; w = 3 and 4 lost brands gained, w = 8
// lost brand-days.
// Without the search move the brand-days were a little lower.
static double g_front = 6, g_frontM = 0.5, g_frontT = 0.25, g_frontMove = 0.05;
// HEXA5_POSV=w: where the patrols stand when the window ends has a value. Before the search, every spot cell gets
// the most spot cells one patrol can reach from it in the steps of the day after the window (orienteering by
// iterated local search on the fastest-path table; fuel, brands and the other patrols ignored); any other cell
// gets the best spot cell's value scaled by the share of that day it would spend walking there. Each patrol adds
// w times the value of its last cell at the weight of the day after the window, like HEXA5_TFUEL's fuel value.
// With HEXA5_POSVSTOP=0 a window at its serving bound does not stop early while it is on (its end cells can
// still improve); HEXA5_POSVSTOP=1 (default, 2026-11-26) stops there as without POSV: every brand on every
// day of the window and every serving the stocks allow cannot be beaten, and only the day after the window
// could still gain from better end cells. Without it HEXA4U spent the whole budget on boards that every team
// maxes out, where the answer time (criterion 4) decides.
// HEXA5_POSVSTOP=2 stops only when the whole window is at its bound: day i alone at its bound then ends its
// own search but does not cut the window search to HEXA5_EARLY seconds (day i+1 is still searched). Tried
// 2026-11-26, not the default: no more servings on a board where day i alone often reaches its bound, and
// slower answers on boards that every team maxes out.
// HEXA5_POSVT: seconds for the tables (cut short at that time), HEXA5_POSVIT: search iterations per spot cell.
// Tried alone in HEXA4 2026-11-25/26 at w = 0.5 and not adopted there: paired with the same types in one match on
// the BTC boards, wins and losses were even (a clear gain on one board, on short days after long ones, a loss on
// another); on generated fuel-poor maps the brand-days were a little lower. On short days the patrols must share out
// the brands, which a per-patrol table does not see. HEXA4U default 0.5 (2026-11-26), together with HEXA5_OPOLX
// and HEXA5_OPOLF: with them its brand-day loss on the generated maps did not show.
static double g_posv = 0.5, g_posvT = 0.4; static int g_posvIt = 300;
static int g_posvStop = 1;
struct PosTab { vector<float> v; float vmax = 1; };
static map<int, PosTab> g_posvTab;   // by the steps of the day it values; built before the search, then read only
static bool g_frontCheck = false;                      // HEXA5_SELFTEST: check every value against a plain scan
static atomic<long long> g_frontChecks(0), g_frontBad(0);
// HEXA5_ANYTIME (default 1): a full RESULT block (printResult) each time the top-level search improves its plan:
// after the initial plans and after every epoch that improved it, in both phases of the day search; in the type
// search after the first round (its leader with a quick plan) and after every better second-round candidate. The
// final block comes last as before. hexa/solver.py parses the last complete block, so a core cut short by its
// watchdog, a crash or a kill still answers with the best plan it had.
// HEXA5_WATCHDOG=s (default 0.5; 0 = off): a thread ends the process with exit code 3 s seconds past the input's
// time limit. Blocks are flushed whole, so whatever it cuts, the last complete block is a plan to submit.
// HEXA5_TESTHANG=k (tests only): the main thread hangs once k blocks are printed (0: before the first).
static bool g_anytime = true; static double g_watchdog = 0.5; static int g_testHang = -1, g_blocks = 0;
static void testHang() { for (;;) this_thread::sleep_for(chrono::seconds(1)); }
static void readKnobs() {
    if (const char* e = getenv("HEXA_ACCEPT")) g_accept = atoi(e);
    if (const char* e = getenv("HEXA_T0")) g_t0sa = atof(e);
    if (const char* e = getenv("HEXA_T1")) g_t1sa = atof(e);
    if (const char* e = getenv("HEXA5_STALL")) g_stall = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_EPOCHS")) g_epochs = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_KICK")) g_kick = atof(e);
    if (const char* e = getenv("HEXA5_SYNC")) g_sync = atoi(e);
    if (const char* e = getenv("HEXA5_RESTART_ALL")) g_restartAll = atoi(e);
    if (const char* e = getenv("HEXA5_INIT_FRAC")) g_initFrac = atof(e);
    if (const char* e = getenv("HEXA5_INIT_CAP")) g_initCap = atof(e);
    if (const char* e = getenv("HEXA5_FUEL_W")) g_fuelW = atof(e);
    if (const char* e = getenv("HEXA5_TFUEL")) g_tfuel = atof(e);
    if (const char* e = getenv("HEXA5_TOPTIE")) g_toptie = atoi(e);
    if (const char* e = getenv("HEXA5_PARKFIX")) g_parkfix = atoi(e);
    if (const char* e = getenv("HEXA5_TFEXP")) g_tfexp = atof(e);
    if (const char* e = getenv("HEXA5_TFNEED")) g_tfneed = atof(e);
    if (const char* e = getenv("HEXA5_TFP1")) g_tfp1 = atof(e);
    if (const char* e = getenv("HEXA5_TFMODE")) g_tfmode = atoi(e);
    if (const char* e = getenv("HEXA5_TFSPF")) g_tfspf = atof(e);
    if (const char* e = getenv("HEXA5_FBUD")) g_fbud = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_EXTRA")) g_extra = max(0, atoi(e));
    if (const char* e = getenv("HEXA5_2OPT")) g_2opt = atof(e);
    if (const char* e = getenv("HEXA5_PKICKS")) g_pkicks = max(0, atoi(e));
    if (const char* e = getenv("HEXA5_ORIENT")) g_orient = atof(e);
    if (const char* e = getenv("HEXA5_ODROP")) g_odrop = atof(e);
    if (const char* e = getenv("HEXA5_OKICKS")) g_okicks = max(0, atoi(e));
    if (const char* e = getenv("HEXA5_PARK")) g_park = atoi(e);
    if (const char* e = getenv("HEXA5_PCACHE")) g_pcache = atoi(e);
    if (const char* e = getenv("HEXA5_LAZY")) g_lazy = atoi(e);
    if (const char* e = getenv("HEXA5_P1")) g_p1 = atof(e);
    if (const char* e = getenv("HEXA5_RPARK")) g_rpark = atoi(e);
    if (const char* e = getenv("HEXA5_POLISH")) g_polish = atof(e);
    if (const char* e = getenv("HEXA5_EARLY")) g_early = atof(e);
    if (const char* e = getenv("HEXA5_TOPUP")) g_topup = atoi(e);
    if (const char* e = getenv("HEXA5_RNEAR")) g_rnear = atoi(e);
    if (const char* e = getenv("HEXA5_REACT")) g_react = atoi(e);
    if (const char* e = getenv("HEXA5_REACTF")) g_reactF = atof(e);
    if (const char* e = getenv("HEXA5_SEEK")) g_seek = atoi(e);
    if (const char* e = getenv("HEXA5_STRAND")) g_strand = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_STRANDFULL")) g_strandFull = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_KLAZY")) g_klazy = atoi(e);   // HEXA5_KLAZY
    if (const char* e = getenv("HEXA5_KLAZYCHECK")) g_klazyChk = atoi(e);
    if (const char* e = getenv("HEXA5_KLAZYK")) {   // HEXA5_KLAZY: the k values (% of a tank), comma separated
        g_klazyK.clear();
        for (const char* q = e; *q;) { int k = atoi(q); if (k >= 0 && k <= 100) g_klazyK.push_back(k); while (*q && *q != ',') q++; if (*q) q++; }
        if (g_klazyK.empty()) g_klazyK = {25, 50, 75};
    }
    if (const char* e = getenv("HEXA5_RORD")) g_rord = max(0.0, min(0.9, atof(e)));
    if (const char* e = getenv("HEXA5_RORDM")) g_rordM = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_RORDN")) g_rordN = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_RORDALG")) g_rordAlg = atoi(e);
    if (const char* e = getenv("HEXA5_RORDN1")) g_rordN1 = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_RORDB")) g_rordB = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_WAYP")) g_wayp = max(0.0, min(0.5, atof(e)));
    if (const char* e = getenv("HEXA5_WAYPK")) g_waypK = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_ENDV")) g_endv = atoi(e);
    if (const char* e = getenv("HEXA5_DE")) g_de = atoi(e);
    if (const char* e = getenv("HEXA5_DEK")) g_dek = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_DEP")) g_dep = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_DETOP")) g_detop = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_OPOL")) g_opol = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_OPOLIT")) g_opolIt = max(100, atoi(e));
    if (const char* e = getenv("HEXA5_OPOLX")) g_opolx = max(0.0, min(1.0, atof(e)));
    if (const char* e = getenv("HEXA5_OPOLF")) g_opolf = max(-1, atoi(e));
    if (const char* e = getenv("HEXA5_FINALSEL")) g_finalSel = atoi(e);
    if (const char* e = getenv("HEXA5_RDV")) g_rdv = atof(e);
    if (const char* e = getenv("HEXA5_RDVMODES")) g_rdvModes = max(1, min(4, atoi(e)));
    if (const char* e = getenv("HEXA5_PATH")) g_path = atof(e);
    if (const char* e = getenv("HEXA5_PATHMODES")) g_pathModes = max(1, min(3, atoi(e)));
    if (const char* e = getenv("HEXA5_ROLL")) g_roll = atoi(e);
    if (const char* e = getenv("HEXA5_ROLLK")) g_rollK = max(1, atoi(e));
    if (const char* e = getenv("HEXA5_ROLLRISK")) g_rollRisk = atoi(e);
    if (const char* e = getenv("HEXA5_ROLLFRAC")) g_rollFrac = max(0.0, min(0.6, atof(e)));
    if (const char* e = getenv("HEXA5_ROLLMARGIN")) g_rollMargin = atof(e);
    if (const char* e = getenv("HEXA5_ROLLSERVW")) g_rollServW = atof(e);
    if (const char* e = getenv("HEXA5_ROLLGEN")) g_rollGen = max(0.0, min(0.9, atof(e)));
    if (const char* e = getenv("HEXA5_ROLLMIN")) g_rollMin = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_FRONT")) g_front = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_FRONTM")) g_frontM = atof(e);
    if (const char* e = getenv("HEXA5_FRONTT")) g_frontT = max(0.01, atof(e));
    if (const char* e = getenv("HEXA5_FRONTMOVE")) g_frontMove = max(0.0, min(0.5, atof(e)));
    if (const char* e = getenv("HEXA5_POSV")) g_posv = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_POSVT")) g_posvT = max(0.01, atof(e));
    if (const char* e = getenv("HEXA5_POSVIT")) g_posvIt = max(0, atoi(e));
    if (const char* e = getenv("HEXA5_POSVSTOP")) g_posvStop = max(0, min(2, atoi(e)));
    g_frontCheck = getenv("HEXA5_SELFTEST") != nullptr;
    if (const char* e = getenv("HEXA5_ANYTIME")) g_anytime = atoi(e) != 0;
    if (const char* e = getenv("HEXA5_WATCHDOG")) g_watchdog = max(0.0, atof(e));
    if (const char* e = getenv("HEXA5_TESTHANG")) g_testHang = atoi(e);
    if (const char* e = getenv("HEXA5_ROLLW")) {   // comma list, empty: no variant windows
        g_rollW.clear();
        for (const char* q = e; *q;) { int w = atoi(q); if (w > 0) g_rollW.push_back(w); while (*q && *q != ',') q++; if (*q) q++; }
    }
}

struct Rng {
    uint64_t s;
    explicit Rng(uint64_t seed) : s(seed * 0x9E3779B97F4A7C15ULL + 0x1234567ULL) {}
    inline uint64_t next() {
        uint64_t z = (s += 0x9E3779B97F4A7C15ULL);
        z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
        z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
        return z ^ (z >> 31);
    }
    inline int below(int n) { return n <= 1 ? 0 : (int)(next() % (uint64_t)n); }
    inline double uni() { return (next() >> 11) * (1.0 / 9007199254740992.0); }
};

static const int OFF_E[6][2] = {{-1, 0}, {-1, 1}, {0, 1}, {1, 1}, {1, 0}, {0, -1}};
static const int OFF_O[6][2] = {{-1, -1}, {-1, 0}, {0, 1}, {1, 0}, {1, -1}, {0, -1}};
static const ll LINF = (ll)4e18;
static const uint16_t UNREACH = 65535;

struct Spot { int brand, pos, stock; };

struct Problem {
    int H = 0, W = 0, N = 0;
    vector<int> terr;               // 0 plain, 1 road, 2 mountain, 3 pond
    vector<array<int, 6>> nb;       // neighbour cell or -1 (outside / pond)
    vector<Spot> spots; vector<int> spotAt; int S = 0, B = 0; vector<int> brandOrig;
    vector<int> goals, goalOf;      // distinct spot cells; per cell its index in goals or -1 (fuel-aware path tables)
    int fuelLimit = 0, players = 1; double busy = 1, jammed = 2;
    int n = 0; vector<int> type, pos0, fuel0;
    int D = 0; vector<int> steps, dayStart; int WE = 0;
    vector<int> roads, roadIdx; int R = 0;
    vector<uint8_t> status0;        // per road index, window day 0 (exact)
    vector<double> ourPrev;         // our road stays on the day before the window
    vector<vector<double>> others;  // D arrays: [0] = day before window, [k] = window day k-1
    vector<char> hist;              // brands collected before the window
    vector<int> dayW;
    vector<int> patrols, slot;
    int mode = 0, threads = 1; double timeLimit = 1; uint64_t seed = 1;
    vector<vector<int>> warm;       // per agent: spot indices (warm start)
    int endsGame = 0;               // the window's last day is the last day of the game (no value for leftover fuel)
    int nextSteps = 0;              // steps of the day after the window (0: unknown, use the last day's)
    int remain = -1;                // steps of all days after the window (-1: not given)
    double termW = -1;              // weight of the day after the window (HEXA5_TFUEL); < 0: the last day's weight
    int S0 = -1, G0 = -1; vector<uint8_t> wkind;   // HEXA5_WAYP: real spots, real goals; kind per waypoint (1, 2)
    void setTypes(const vector<int>& t) {
        type = t; patrols.clear(); slot.assign(n, -1);
        for (int a = 0; a < n; a++) if (type[a] == 0) { slot[a] = (int)patrols.size(); patrols.push_back(a); }
    }
};

static inline void cellCost(int terr, int st, int& t, int& f) {
    if (terr == 0) { t = 2; f = 1; }
    else if (terr == 2) { t = 3; f = 2; }
    else if (terr == 1) { t = st == 0 ? 1 : (st == 1 ? 2 : 4); f = 2; }
    else { t = 1 << 20; f = 1 << 20; }
}

// the brand-reach value (HEXA5_FRONT) applies to this window
static inline bool frontActive(const Problem& P) {
    return g_front > 0 && P.mode == 0 && !P.endsGame && P.remain >= 0 && !P.patrols.empty();
}

// score upper bound of a window (HEXA5_EARLY): every brand on every day and every serving the stocks allow
static double windowTarget(const Problem& P) {
    int wsum = 0; for (int k = 0; k < P.D; k++) wsum += P.dayW[k];
    return (g_fuelW > 0 || g_tfuel > 0 || g_posv > 0 || frontActive(P)) ? 1e300 : P.B * 1e7 + (double)wsum * P.B * 1e3 + 100.0;
}

static inline uint8_t statusOf(const Problem& P, double sum) {
    double tr = sum / max(1, P.players);
    return tr < P.busy ? 0 : (tr < P.jammed ? 1 : 2);
}

// ---------------------------------------------------------------- tables
struct Table {
    vector<uint16_t> dist; vector<int8_t> nxt;   // fastest paths (then least fuel), [from*N + to]
    // Fuel-aware paths to the spot cells (HEXA5_PATH), [goal * N + from] with goal an index of Problem::goals:
    // fuel of the fastest path (fastF), the path with the least fuel then time (ecoF, ecoT, ecoNxt) and, for each
    // fuel budget b <= cap, the fastest path that uses at most b fuel: bud[(goal * (cap + 1) + b) * N + from] =
    // (time << 3) | (direction + 1), 0 = not stored. Empty when no cell trades time for fuel.
    vector<uint16_t> fastF, ecoF, ecoT; vector<int8_t> ecoNxt;
    int cap = 0; vector<uint16_t> bud;
    vector<uint16_t> goalF;   // HEXA5_FRONT: fuel of the fastest path (then least fuel) [goal * N + from]
    vector<uint16_t> pf;      // HEXA5_SEEK: fuel of the fastest path (then least fuel) [from * N + to]
    vector<uint16_t> csT, csF;   // HEXA5_FRONT: time and fuel of that path from a cell to a spot [cell * S + spot]
    int lzDiam = 0;   // HEXA5_KLAZY: the longest fastest-path time between two cells (twice the radius)
};

// Fuel costs depend on the terrain only, so "the path fits in the tank" is exact under any traffic; times follow
// the statuses the table was built for.
static void buildFuelPaths(const Problem& P, Table& T, const vector<int>& tc, const vector<int>& fc, int nth) {
    int N = P.N, G = (int)P.goals.size();
    if (G == 0) return;
    bool alt = false;
    for (int c = 0, first = -1; c < N && !alt; c++) {
        if (P.terr[c] == 3) continue;
        if (first < 0) first = c;
        else if (tc[c] * fc[first] != tc[first] * fc[c]) alt = true;
    }
    if (!alt) return;   // time and fuel order all paths alike: nothing to choose
    size_t GN = (size_t)G * N;
    T.fastF.assign(GN, UNREACH); T.ecoF.assign(GN, UNREACH); T.ecoT.assign(GN, UNREACH); T.ecoNxt.assign(GN, -1);
    const size_t labels = (size_t)8 << 20;   // budget labels per table (16 MB)
    T.cap = (int)min<size_t>(min<size_t>((size_t)P.fuelLimit, 255), labels / GN > 0 ? labels / GN - 1 : 0);
    if (T.cap > 0) T.bud.assign(GN * (T.cap + 1), 0);
    atomic<int> nextG(0);
    auto work = [&]() {
        vector<int> ord; ord.reserve(N);
        vector<pair<ll, int>> heap; heap.reserve(N * 6);
        for (;;) {
            int gi = nextG.fetch_add(1);
            if (gi >= G) break;
            int gc = P.goals[gi];
            size_t base = (size_t)gi * N;
            uint16_t* fF = &T.fastF[base]; uint16_t* eF = &T.ecoF[base]; uint16_t* eT = &T.ecoT[base];
            int8_t* eN = &T.ecoNxt[base];
            // fuel of the fastest path: along the fastest-path tree, in order of travel time (strictly decreasing)
            ord.clear();
            for (int x = 0; x < N; x++) if (T.dist[(size_t)x * N + gc] != UNREACH) ord.push_back(x);
            sort(ord.begin(), ord.end(), [&](int a, int b) { return T.dist[(size_t)a * N + gc] < T.dist[(size_t)b * N + gc]; });
            fF[gc] = 0;
            for (int x : ord) {
                if (x == gc) continue;
                int d = T.nxt[(size_t)x * N + gc];
                if (d < 0) continue;
                int y = P.nb[x][d];
                if (y >= 0 && fF[y] != UNREACH) fF[x] = (uint16_t)min(65534, fc[x] + fF[y]);
            }
            // least fuel, then least time
            eF[gc] = 0; eT[gc] = 0;
            heap.clear(); heap.push_back({0, gc});
            while (!heap.empty()) {
                pop_heap(heap.begin(), heap.end(), greater<pair<ll, int>>());
                auto [k, y] = heap.back(); heap.pop_back();
                if (k != (ll)eF[y] * 65536 + eT[y]) continue;
                for (int d = 0; d < 6; d++) {
                    int x = P.nb[y][d];
                    if (x < 0) continue;
                    int nf = eF[y] + fc[x], nt = eT[y] + tc[x];
                    if (nf > 65534 || nt > 65534) continue;
                    ll nk = (ll)nf * 65536 + nt;
                    if (nk < (ll)eF[x] * 65536 + eT[x]) {
                        eF[x] = (uint16_t)nf; eT[x] = (uint16_t)nt; eN[x] = (int8_t)((d + 3) % 6);
                        heap.push_back({nk, x}); push_heap(heap.begin(), heap.end(), greater<pair<ll, int>>());
                    }
                }
            }
            // fastest path within a budget b, for ecoF < b < fastF (outside: the cheapest or the fastest path).
            // Every move uses at least one fuel unit, so the rest of the path is in a smaller, finished budget.
            if (T.cap <= 0) continue;
            uint16_t* L = &T.bud[base * (T.cap + 1)];
            for (int b = 1; b <= T.cap; b++) {
                uint16_t* row = L + (size_t)b * N;
                for (int x = 0; x < N; x++) {
                    if (x == gc || eF[x] == UNREACH || b <= eF[x] || b >= fF[x]) continue;
                    int left = b - fc[x], best = INT_MAX, dir = -1;
                    for (int d = 0; d < 6; d++) {
                        int y = P.nb[x][d];
                        if (y < 0 || eF[y] == UNREACH || left < eF[y]) continue;
                        int rest;
                        if (left >= fF[y]) rest = T.dist[(size_t)y * N + gc];
                        else if (left == eF[y]) rest = eT[y];
                        else { uint16_t v = L[(size_t)left * N + y]; if (!v) continue; rest = v >> 3; }
                        if (rest < best) { best = rest; dir = d; }
                    }
                    if (dir >= 0 && tc[x] + best < 8192) row[x] = (uint16_t)(((tc[x] + best) << 3) | (dir + 1));
                }
            }
        }
    };
    vector<thread> th;
    for (int i = 0; i < max(1, min(nth, G)); i++) th.emplace_back(work);
    for (auto& t : th) t.join();
}

// HEXA5_SELFTEST: walk the budget paths of a table. From cell x with fuel b (cheapest < b < fastest fuel), the
// fastest path within b must reach the spot cell with no fuel debt, in exactly its stored time, no faster than the
// fastest path and no slower than the cheapest one. Returns the number of failed walks (of `tried`).
static int checkFuelPaths(const Problem& P, const Table& T, const vector<uint8_t>& st, Rng& rng, int& tried) {
    int N = P.N, G = (int)P.goals.size(), bad = 0;
    if (T.ecoNxt.empty() || T.cap <= 0) return 0;
    vector<int> tc(N, 0), fc(N, 0);
    for (int c = 0; c < N; c++) if (P.terr[c] != 3) cellCost(P.terr[c], P.roadIdx[c] >= 0 ? st[P.roadIdx[c]] : 0, tc[c], fc[c]);
    for (int it = 0; it < 4000; it++) {
        int gi = rng.below(G), x = rng.below(N), gc = P.goals[gi];
        size_t j = (size_t)gi * N + x;
        if (P.terr[x] == 3 || x == gc || T.ecoF[j] == UNREACH) continue;
        int lo = T.ecoF[j] + 1, hi = min<int>(T.fastF[j] - 1, T.cap);
        if (lo > hi) continue;
        int b = lo + rng.below(hi - lo + 1);
        uint16_t L = T.bud[((size_t)gi * (T.cap + 1) + b) * N + x];
        tried++;
        if (!L) { bad++; continue; }
        int want = L >> 3, t = 0, f = b, c = x, guard = 0;
        bool ok = want >= T.dist[(size_t)x * N + gc] && want <= T.ecoT[j];
        while (ok && c != gc && guard++ < 4 * N) {
            size_t k = (size_t)gi * N + c;
            int d;
            if (f >= T.fastF[k]) d = T.nxt[(size_t)c * N + gc];
            else if (f == T.ecoF[k]) d = T.ecoNxt[k];
            else if (f > T.ecoF[k]) { uint16_t v = T.bud[((size_t)gi * (T.cap + 1) + f) * N + c]; d = v ? (v & 7) - 1 : -1; }
            else d = -1;
            if (d < 0 || P.nb[c][d] < 0) { ok = false; break; }
            t += tc[c]; f -= fc[c]; c = P.nb[c][d];
            if (f < 0) ok = false;
        }
        if (!ok || c != gc || t != want) bad++;
    }
    return bad;
}

static shared_ptr<Table> buildTable(const Problem& P, const vector<uint8_t>& st, int nth) {
    auto T = make_shared<Table>();
    int N = P.N;
    T->dist.assign((size_t)N * N, UNREACH);
    T->nxt.assign((size_t)N * N, -1);
    vector<int> tc(N, -1), fc(N, -1);
    for (int c = 0; c < N; c++) {
        if (P.terr[c] == 3) continue;
        int s = P.roadIdx[c] >= 0 ? st[P.roadIdx[c]] : 0;
        cellCost(P.terr[c], s, tc[c], fc[c]);
    }
    if (g_front > 0) T->goalF.assign(P.goals.size() * (size_t)N, UNREACH);
    if (g_seek) T->pf.assign((size_t)N * N, UNREACH);
    if (g_de > 0 && T->pf.empty()) T->pf.assign((size_t)N * N, UNREACH);   // HEXA5_DE: leash and Fde
    atomic<int> nextV(0);
    auto work = [&]() {
        vector<int> key(N);
        vector<pair<int, int>> heap; heap.reserve(N * 6);
        for (;;) {
            int v = nextV.fetch_add(1);
            if (v >= N) break;
            if (P.terr[v] == 3) continue;
            fill(key.begin(), key.end(), INT_MAX);
            key[v] = 0; heap.clear(); heap.push_back({0, v});
            while (!heap.empty()) {
                pop_heap(heap.begin(), heap.end(), greater<pair<int, int>>());
                auto [k, y] = heap.back(); heap.pop_back();
                if (k != key[y]) continue;
                for (int d = 0; d < 6; d++) {
                    int x = P.nb[y][d];
                    if (x < 0) continue;
                    int nk = k + tc[x] * 8192 + fc[x];
                    if (nk < key[x]) {
                        key[x] = nk;
                        T->nxt[(size_t)x * N + v] = (int8_t)((d + 3) % 6);
                        heap.push_back({nk, x}); push_heap(heap.begin(), heap.end(), greater<pair<int, int>>());
                    }
                }
            }
            for (int x = 0; x < N; x++)
                if (key[x] != INT_MAX) T->dist[(size_t)x * N + v] = (uint16_t)min(65534, key[x] / 8192);
            if (!T->pf.empty())
                for (int x = 0; x < N; x++)
                    if (key[x] != INT_MAX) T->pf[(size_t)x * N + v] = (uint16_t)min(65534, key[x] % 8192);
            if (!T->goalF.empty() && P.goalOf[v] >= 0)
                for (int x = 0; x < N; x++)
                    if (key[x] != INT_MAX) T->goalF[(size_t)P.goalOf[v] * N + x] = (uint16_t)min(65534, key[x] % 8192);
        }
    };
    vector<thread> th;
    for (int i = 0; i < max(1, nth); i++) th.emplace_back(work);
    for (auto& t : th) t.join();
    if (!T->goalF.empty()) {
        int S = P.S;
        T->csT.assign((size_t)N * S, UNREACH); T->csF.assign((size_t)N * S, UNREACH);
        for (int c = 0; c < N; c++)
            for (int sp = 0; sp < S; sp++) {
                int ps = P.spots[sp].pos;
                T->csT[(size_t)c * S + sp] = T->dist[(size_t)c * N + ps];
                T->csF[(size_t)c * S + sp] = T->goalF[(size_t)P.goalOf[ps] * N + c];
            }
    }
    if (g_path > 0 && g_pathModes > 1) buildFuelPaths(P, *T, tc, fc, nth);
    if (g_klazy) {   // HEXA5_KLAZY: the radius of the refuelers' rule
        int m = 0;
        for (uint16_t d : T->dist) if (d != UNREACH && d > m) m = d;
        T->lzDiam = m;
    }
    return T;
}

struct Tables {
    vector<shared_ptr<Table>> day;
    vector<vector<uint8_t>> st;   // statuses assumed when the table was built
};

static Tables initTables(const Problem& P, int nth) {
    Tables T; T.day.resize(P.D); T.st.resize(P.D);
    T.st[0] = P.status0;
    for (int k = 1; k < P.D; k++) {
        T.st[k].assign(P.R, 0);
        for (int r = 0; r < P.R; r++) {
            double s1 = P.others[k][r];
            double s2 = k >= 2 ? P.others[k - 1][r] : P.ourPrev[r] + P.others[0][r];
            T.st[k][r] = statusOf(P, s1 + s2);
        }
    }
    for (int k = 0; k < P.D; k++) {
        if (k > 0 && T.st[k] == T.st[k - 1]) T.day[k] = T.day[k - 1];
        else T.day[k] = buildTable(P, T.st[k], nth);
    }
    return T;
}

static Tables refreshTables(const Problem& P, const Tables& old, const vector<vector<uint8_t>>& stDay, int nth) {
    Tables T = old;
    for (int k = 1; k < P.D; k++) {
        if (stDay[k] == old.st[k]) continue;
        T.st[k] = stDay[k];
        if (T.st[k] == T.st[k - 1]) T.day[k] = T.day[k - 1];
        else T.day[k] = buildTable(P, T.st[k], nth);
    }
    return T;
}

// ---------------------------------------------------------------- position value (HEXA5_POSV)
// Orienteering from one spot cell: most spot cells in B steps (the start counted) on a G x G step matrix.
struct OpSearch {
    int G, S, B; const vector<int>& M; mt19937 rng; double deadline;
    OpSearch(int g, const vector<int>& m, int s, int b, uint32_t seed, double dl) : G(g), S(s), B(b), M(m), rng(seed), deadline(dl) {}
    inline int c(int x, int y) const { return M[(size_t)(x < 0 ? S : x) * G + y]; }
    int len(const vector<int>& a) const { if (a.empty()) return 0; int L = c(-1, a[0]); for (size_t i = 1; i < a.size(); i++) L += c(a[i - 1], a[i]); return L; }
    void insert(vector<int>& a, int& L, vector<char>& in, bool noisy) {
        for (;;) {
            int k = (int)a.size(), bu = -1, bp = -1, bd = 0; double bk = 1e18;
            for (int u = 0; u < G; u++) if (!in[u]) for (int p = -1; p < k; p++) {
                int pr = p < 0 ? -1 : a[p];
                int d = p + 1 < k ? c(pr, u) + c(u, a[p + 1]) - c(pr, a[p + 1]) : c(pr, u);
                if (L + d > B) continue;
                double key = d + (noisy ? (rng() % 1000) * 0.006 : 0.0);
                if (key < bk) { bk = key; bu = u; bp = p; bd = d; }
            }
            if (bu < 0) return;
            a.insert(a.begin() + (bp + 1), bu); in[bu] = 1; L += bd;
        }
    }
    bool improve(vector<int>& a, int& L) {   // asymmetric 2-opt, or-opt of 1..3 visits; first improvement
        bool any = false;
        for (bool imp = true; imp; ) {
            imp = false; int k = (int)a.size();
            vector<int> fw(k, 0), bw(k, 0);
            for (int t = 1; t < k; t++) { fw[t] = fw[t - 1] + c(a[t - 1], a[t]); bw[t] = bw[t - 1] + c(a[t], a[t - 1]); }
            for (int i = 0; i < k && !imp; i++) for (int j = i + 1; j < k && !imp; j++) {
                int pv = i == 0 ? -1 : a[i - 1];
                int ov = c(pv, a[i]) + (fw[j] - fw[i]) + (j + 1 < k ? c(a[j], a[j + 1]) : 0);
                int nv = c(pv, a[j]) + (bw[j] - bw[i]) + (j + 1 < k ? c(a[i], a[j + 1]) : 0);
                if (nv < ov) { reverse(a.begin() + i, a.begin() + j + 1); L += nv - ov; imp = any = true; }
            }
            if (imp) continue;
            for (int sl = 1; sl <= 3 && !imp; sl++) for (int i = 0; i + sl <= k && !imp; i++) {
                int j = i + sl - 1, pv = i == 0 ? -1 : a[i - 1];
                int gain = c(pv, a[i]) + (j + 1 < k ? c(a[j], a[j + 1]) - c(pv, a[j + 1]) : 0);
                for (int p = -1; p < k && !imp; p++) {
                    if (p >= i - 1 && p <= j) continue;
                    int pr = p < 0 ? -1 : a[p];
                    int add = p + 1 < k ? c(pr, a[i]) + c(a[j], a[p + 1]) - c(pr, a[p + 1]) : c(pr, a[i]);
                    if (add - gain >= 0) continue;
                    vector<int> b; b.reserve(k);
                    for (int t = -1; t < k; t++) {
                        if (t >= 0 && (t < i || t > j)) b.push_back(a[t]);
                        if (t == p) b.insert(b.end(), a.begin() + i, a.begin() + j + 1);
                    }
                    int nl = len(b); if (nl < L) { a.swap(b); L = nl; imp = any = true; }
                }
            }
        }
        return any;
    }
    bool swapIn(vector<int>& a, int& L, vector<char>& in) {   // a shorter route with one visit replaced
        int k = (int)a.size();
        for (int i = 0; i < k; i++) for (int u = 0; u < G; u++) if (!in[u]) {
            int pv = i == 0 ? -1 : a[i - 1];
            int ov = c(pv, a[i]) + (i + 1 < k ? c(a[i], a[i + 1]) : 0), nv = c(pv, u) + (i + 1 < k ? c(u, a[i + 1]) : 0);
            if (nv < ov) { in[a[i]] = 0; in[u] = 1; a[i] = u; L += nv - ov; return true; }
        }
        return false;
    }
    void ls(vector<int>& a, int& L, vector<char>& in, bool noisy) {
        for (int g = 0; g < 50; g++) {
            insert(a, L, in, noisy);
            bool m = improve(a, L), s2 = swapIn(a, L, in);
            if (!m && !s2) { insert(a, L, in, false); break; }
        }
    }
    int run(int iters) {
        vector<int> a; vector<char> in(G, 0); in[S] = 1; int L = 0;
        ls(a, L, in, false);
        int best = (int)a.size(); vector<int> cur = a; int cl = L; vector<char> cin = in;
        for (int it = 0; it < iters && now_s() < deadline; it++) {
            vector<int> b = cur; vector<char> bin = cin; int k = (int)b.size();
            if (k > 0) {
                int mode = rng() % 3;
                if (mode == 0) { int l = 1 + rng() % min(k, 5), i = rng() % (k - l + 1); for (int t = i; t < i + l; t++) bin[b[t]] = 0; b.erase(b.begin() + i, b.begin() + i + l); }
                else if (mode == 1) { int r = 1 + rng() % min(k, 3); for (int t = 0; t < r && !b.empty(); t++) { int i = rng() % b.size(); bin[b[i]] = 0; b.erase(b.begin() + i); } }
                else { int l = 2 + rng() % 5; if (l <= k) { int i = rng() % (k - l + 1); shuffle(b.begin() + i, b.begin() + i + l, rng); } }
            }
            int bl = len(b);
            while (bl > B && !b.empty()) { bin[b.back()] = 0; b.pop_back(); bl = len(b); }
            ls(b, bl, bin, true);
            best = max(best, (int)b.size());
            int nb = (int)b.size(), nc = (int)cur.size();
            if (nb > nc || (nb == nc && bl <= cl) || rng() % 100 < 3) { cur.swap(b); cl = bl; cin.swap(bin); }
        }
        return 1 + best;
    }
};

// value of every cell as a patrol's start for a day of `steps` steps on table Tb (see HEXA5_POSV)
static PosTab buildPosTab(const Problem& P, const Table& Tb, int steps, int nth, double deadline) {
    int G = (int)P.goals.size(), N = P.N;
    if (P.G0 > 0 && P.G0 < G) G = P.G0;   // HEXA5_WAYP: the real spot cells only (waypoints come after them)
    vector<int> M((size_t)G * G);
    for (int g = 0; g < G; g++) for (int h = 0; h < G; h++) {
        int d = Tb.dist[(size_t)P.goals[g] * N + P.goals[h]];
        M[(size_t)g * G + h] = d == UNREACH ? (1 << 20) : d;
    }
    vector<int> vg(G, 1);
    atomic<int> idx(0);
    vector<thread> th;
    for (int t = 0; t < max(1, min(nth, G)); t++) th.emplace_back([&, t]() {
        for (int g; (g = idx.fetch_add(1)) < G; ) {
            OpSearch op(G, M, g, steps, (uint32_t)(P.seed * 7919 + g * 104729 + steps), deadline);
            vg[g] = op.run(g_posvIt);
        }
    });
    for (auto& x : th) x.join();
    PosTab pt; pt.v.assign(N, 0.0f); pt.vmax = 1;
    for (int g = 0; g < G; g++) pt.vmax = max(pt.vmax, (float)vg[g]);
    for (int c = 0; c < N; c++) {
        if (P.terr[c] == 3) continue;
        float best = 0;
        for (int g = 0; g < G; g++) {
            int d = Tb.dist[(size_t)c * N + P.goals[g]];
            if (d == UNREACH || d >= steps) continue;
            best = max(best, vg[g] * (1.0f - (float)d / steps));
        }
        pt.v[c] = best;
    }
    return pt;
}

// ---------------------------------------------------------------- solution
struct Sol {
    vector<vector<int>> r;            // per patrol slot: spot indices
    vector<int> reach;                // elements reached
    vector<vector<uint8_t>> gain;     // 1 serving, 2 new daily brand
    vector<vector<int8_t>> eday;      // window day of the visit (-1 unreached)
    vector<uint8_t> bd;               // D*B brands collected per day
    double score = -1e300; int c1 = 0, c2 = 0; double c3 = 0; bool atBound = false;
    double front = 0;   // HEXA5_FRONT soft count of reachable brands the match has not taken
    int lk = -1;        // HEXA5_KLAZY: the k (% of a tank) the plan was scored with
    vector<int> bDay, sDay; int minFuel = 0; double avgFuel = 0;
    // refuel appointments (HEXA5_RDV), [(day * n + refueler) * RDV_K + e]: patrol slot served at the refueler's
    // e-th service of the day (-1: reactive rule) and the meeting mode; empty = all reactive
    vector<int8_t> apt; vector<uint8_t> amode;
    vector<uint8_t> aUsed;            // [day * n + refueler]: services started that day (set by Sim::run)
    vector<uint8_t> pm;               // path modes (HEXA5_PATH), [day * NP + patrol slot]; empty / missing = 0
    // HEXA5_RORD: services RDV_K.. of the day, [(day * n + refueler) * RORD_X + e - RDV_K], as apt; empty = reactive.
    // dry: dry patrol steps of the window (set by Sim::run when HEXA5_RORD is on); the first one: window day,
    // patrol slot and each refueler's services started by then (-1 / empty: none)
    vector<int8_t> apt2; vector<uint8_t> amode2;
    int dry = 0, dryK = -1, dryP = -1; vector<uint8_t> dryCnt;   // HEXA5_RORD
    // HEXA5_DE: refueler stops, [(day * n + refueler) * DE_K + e]: spot index (-1: none) and the step of the day it
    // leaves that spot; a day without any stop for a refueler gets the default when the plan is run (Sim::deDefault)
    vector<int16_t> dsp, dleave;
};

// The appointments and path modes of `from` (a plan of D0 <= D days, e.g. the day-0 plan) for a plan of D days:
// the days `from` covers take its genes; on the other days appointments are reactive and path modes are kept.
static void inheritGenes(Sol& s, const Sol& from, int n, int NP, int D) {
    if (!from.apt.empty()) {
        size_t G = (size_t)D * n * RDV_K;
        s.apt.assign(G, -1); s.amode.assign(G, 0);
        for (size_t i = 0; i < min(G, from.apt.size()); i++) { s.apt[i] = from.apt[i]; s.amode[i] = from.amode[i]; }
    }
    if (!from.apt2.empty()) {   // HEXA5_RORD
        size_t G2 = (size_t)D * n * RORD_X;
        s.apt2.assign(G2, -1); s.amode2.assign(G2, 0);
        for (size_t i = 0; i < min(G2, from.apt2.size()); i++) { s.apt2[i] = from.apt2[i]; s.amode2[i] = from.amode2[i]; }
    }
    if (!from.dsp.empty()) {   // HEXA5_DE: the days `from` covers; the other days get the default stops when run
        size_t G = (size_t)D * n * DE_K;
        s.dsp.assign(G, -1); s.dleave.assign(G, 0);
        for (size_t i = 0; i < min(G, from.dsp.size()); i++) { s.dsp[i] = from.dsp[i]; s.dleave[i] = from.dleave[i]; }
    }
    if (!from.pm.empty()) {
        size_t G = (size_t)D * NP;
        if (s.pm.size() != G) s.pm.resize(G, 0);
        for (size_t i = 0; i < min(G, from.pm.size()); i++) s.pm[i] = from.pm[i];
    }
}

// Ranking used only when choosing agent types: a 3-day window cannot see the
// long-term value of an extra patrol, and the min-fuel part of c3 would favour
// more refuelers. Order: c1, c2, fuel-sustainable, more patrols, c3.
static inline double typeKey(const Sol& s, int NP, int fuelLimit) {
    bool sustainable = s.avgFuel >= 0.35 * fuelLimit;
    return s.c1 * 1e7 + s.c2 * 1e3 + (sustainable ? 500.0 : 0.0) + NP * 20.0 + s.c3 * 10.0;
}

// ---------------------------------------------------------------- simulator
struct Sim {
    const Problem& P; const Tables* T;
    int n, N, D, S, B, R, NP;
    vector<int> pos, fuel, rem, tgt, pend, ridx, refCnt;
    vector<int> rTgt, rCell, rLast; vector<ll> rDead, rNext; vector<int> tgtBy;
    vector<int> refuelers;
    vector<ll> pStall; vector<int> pRef, pDay;   // cached stall predictions (valid while refCnt/day unchanged)
    // per patrol: time it stalled where it stands (tank below the cost of leaving its cell, a visit left, the move
    // fits the day), -1 = not stalled; until it is filled or the day ends predict() returns this time, as a cached
    // prediction made before the stall does (a fresh prediction used to say "now", or the next day near its end)
    vector<ll> dryT;
    vector<uint8_t> stCur; vector<vector<uint8_t>> stDay;
    vector<vector<double>> our;
    vector<int> stock, vis;
    vector<int> sDay;
    vector<vector<int>> act; bool rec = false;
    vector<int> pos1, fuel1;   // positions and fuel at the end of window day 0 (recorded runs, HEXA5_FRONT)
    bool front = false;        // HEXA5_FRONT applies
    vector<char> frTaken, frLeft; vector<double> frDelay, frAt; vector<int> frCell, frFuel;
    vector<double> frBest; vector<int> frBestSp; vector<char> frBestRef;
    static const int FRC = 1024;                      // frontier cache entries (direct mapped, by state hash)
    vector<uint64_t> frKey; vector<double> frVal;
    vector<vector<int>> bufC; vector<vector<ll>> bufD; vector<vector<int>> bufF;   // predicted cell, departure, fuel
    vector<int> aCnt;    // per refueler: services started today (index into today's appointments)
    vector<int> pMeet;   // per patrol: meeting cell it walks to for an appointment of mode 3, -1 = none
    vector<int> pSeek;   // per patrol: HEXA5_SEEK walk, the refueler cell it walks to, -1 = on its route
    vector<int> dIdx;    // HEXA5_DE: per refueler, its stop of the day (index into Sol::dsp)
    bool deOn = false;   // HEXA5_DE applies (the team has a refueler)
    // HEXA5_KLAZY: on (the team has a refueler), inside runLazy, this run's k, time of the current refill call;
    // per refueler: the path it walks (Dijkstra), its step, whether it walks it, the planned meeting time and cell
    // (self-test), a failed plan (day, candidate patrols); a Dijkstra's arrival times and entry directions
    bool klazy = false, lzInner = false; int lazyK = 50; ll lzFillT = 0;
    vector<vector<int8_t>> lzPath; vector<int> lzIdx; vector<char> lzUse; vector<ll> lzExp; vector<int> lzExpC;
    vector<uint64_t> lzSig; vector<char> lzFail; vector<int> lzFailDay;
    vector<ll> lzArr; vector<int8_t> lzPar; vector<pair<ll, int>> lzHeap; vector<char> stSame;
    Sol* sol = nullptr;
    int curDay = 0, curStep = 0; ll curT = 0;
    vector<int> ub;   // per day serving upper bound
    // HEXA5_RORD: dry patrol steps of this run; day-0 services kept as appointments / left to the reactive rule
    int dryN = 0, rordApt = 0, rordReact = 0;
    void noteDry(int a) {   // HEXA5_RORD: patrol a stands dry this step
        if (dryN++ > 0) return;
        sol->dryK = curDay; sol->dryP = P.slot[a];
        sol->dryCnt.assign(n, 0);
        for (int r : refuelers) sol->dryCnt[r] = (uint8_t)min(255, aCnt[r]);
    }
    // HEXA5_DE (Fde): the state the window leaves when the refuelers stay at their stops. A patrol whose fuel does not
    // last the day after the window (L = fuel x HEXA5_TFSPF < S steps) walks to the nearest stop cell (a refueler's
    // cell or the stop it heads to) that its fuel reaches, d steps away, or runs dry at the end of that day, whichever
    // costs less: endFr = min(HEXA5_DEK x d, S - L) / S. A patrol that reaches no stop cell is served by tours of the
    // refuelers from their stop cells as in F1 (only those patrols).
    void endDryDe() {
        endFr.assign(n, 0.0);
        const Table& Tl = *T->day[D - 1];
        const double S1 = max(1, P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
        vector<int> stuck; vector<double> L(n, 0.0);
        for (int a : P.patrols) {
            L[a] = fuel[a] * g_tfspf;
            if (L[a] >= S1) continue;
            double best = 1e18;
            for (int r : refuelers) {
                int x = rCell[r] >= 0 ? rCell[r] : pos[r];
                size_t ix = (size_t)pos[a] * N + x;
                if (Tl.dist[ix] == UNREACH || Tl.pf.empty() || Tl.pf[ix] == UNREACH || Tl.pf[ix] > fuel[a]) continue;
                best = min(best, (double)Tl.dist[ix]);
            }
            if (best < 1e17) endFr[a] = min(g_dek * best, S1 - L[a]) / S1;
            else stuck.push_back(a);
        }
        if (stuck.empty()) return;
        auto dd = [&](int x, int y) { int d = Tl.dist[(size_t)x * N + y]; return d == UNREACH ? 1e9 : (double)d; };
        vector<int> rs(refuelers.size());
        for (size_t i = 0; i < refuelers.size(); i++) { int r = refuelers[i]; rs[i] = rCell[r] >= 0 ? rCell[r] : pos[r]; }
        if (refuelers.size() == 1 && stuck.size() <= 5) {
            sort(stuck.begin(), stuck.end());
            double bestTot = 1e18; vector<int> bestOrd = stuck;
            do {
                double t = 0, tot = 0; int x = rs[0];
                for (int a : stuck) { t += dd(x, pos[a]); x = pos[a]; tot += min(S1, max(0.0, t - L[a])); }
                if (tot < bestTot - 1e-9) { bestTot = tot; bestOrd = stuck; }
            } while (next_permutation(stuck.begin(), stuck.end()));
            double t = 0; int x = rs[0];
            for (int a : bestOrd) { t += dd(x, pos[a]); x = pos[a]; endFr[a] = min(S1 - L[a], max(0.0, t - L[a])) / S1; }
            return;
        }
        sort(stuck.begin(), stuck.end(), [&](int a, int b) { return L[a] < L[b] || (L[a] == L[b] && a < b); });
        vector<double> rt(refuelers.size(), 0.0);
        for (int a : stuck) {
            size_t bi = 0; double ba = 1e18;
            for (size_t i = 0; i < refuelers.size(); i++) {
                double arr = rt[i] + dd(rs[i], pos[a]);
                if (arr < ba) { ba = arr; bi = i; }
            }
            if (ba >= 1e9) { endFr[a] = (S1 - L[a]) / S1; continue; }   // no refueler reaches it
            rt[bi] = ba; rs[bi] = pos[a];
            endFr[a] = min(S1 - L[a], max(0.0, ba - L[a])) / S1;
        }
    }

    // HEXA5_DE: one stop for the whole day k for each refueler without any stop that day (see the knob comment)
    void deDefault(int k) {
        size_t G = (size_t)D * n * DE_K;
        if (sol->dsp.size() != G) { sol->dsp.resize(G, -1); sol->dleave.resize(G, 0); }
        vector<int> none;
        for (int r : refuelers) {
            size_t b = ((size_t)k * n + r) * DE_K; bool any = false;
            for (int e = 0; e < DE_K; e++) any = any || sol->dsp[b + e] >= 0;
            if (!any) none.push_back(r);
        }
        if (none.empty() || S == 0) return;
        const Table& Tb = *T->day[k];
        vector<int> vc; vector<double> vw;
        for (int a : P.patrols) {
            const auto& rt = sol->r[P.slot[a]];
            double w = 1.2 - (double)fuel[a] / max(1, P.fuelLimit);
            vc.push_back(pos[a]); vw.push_back(w);
            for (int j = ridx[a]; j < (int)rt.size() && j < ridx[a] + 8; j++) { vc.push_back(P.spots[rt[j]].pos); vw.push_back(w); }
        }
        vector<double> cur(vc.size(), 1e6); vector<int> chosen;
        auto dv = [&](int c, size_t i) { int d = Tb.dist[(size_t)vc[i] * N + c]; return d == UNREACH ? 1e6 : (double)d; };
        for (size_t m = 0; m < none.size(); m++) {
            int best = -1; double bv = 1e300;
            for (int sp = 0; sp < S; sp++) {
                int c = P.spots[sp].pos; double v = 0;
                for (size_t i = 0; i < vc.size(); i++) v += vw[i] * min(cur[i], dv(c, i));
                if (v < bv - 1e-9) { bv = v; best = sp; }
            }
            if (best < 0) break;
            chosen.push_back(best);
            for (size_t i = 0; i < vc.size(); i++) cur[i] = min(cur[i], dv(P.spots[best].pos, i));
        }
        vector<char> used(chosen.size(), 0);
        for (int r : none) {
            int bi = -1, bd = INT_MAX;
            for (int i = 0; i < (int)chosen.size(); i++) {
                if (used[i]) continue;
                int d = Tb.dist[(size_t)pos[r] * N + P.spots[chosen[i]].pos];
                if (d < bd) { bd = d; bi = i; }
            }
            if (bi < 0) continue;
            used[bi] = 1;
            size_t b = ((size_t)k * n + r) * DE_K;
            sol->dsp[b] = (int16_t)chosen[bi]; sol->dleave[b] = (int16_t)P.steps[k];
        }
    }

    // HEXA5_DE: refueler r follows its stops of the day; rCell is the stop cell it heads to or stands on
    void decideDepot(int r) {
        size_t b = ((size_t)curDay * n + r) * DE_K;
        int c = -1;
        while (dIdx[r] < DE_K) {
            size_t ix = b + dIdx[r];
            int sp = ix < sol->dsp.size() ? sol->dsp[ix] : -1;
            if (sp < 0 || sp >= S) { dIdx[r]++; continue; }
            c = P.spots[sp].pos;
            if (pos[r] == c && curT >= P.dayStart[curDay] + sol->dleave[ix]) { dIdx[r]++; c = -1; continue; }
            break;
        }
        if (c < 0) c = rCell[r] >= 0 ? rCell[r] : pos[r];   // after the last stop it stays there
        rCell[r] = c;
        if (c == pos[r]) { doWait(r); return; }
        int d = T->day[curDay]->nxt[(size_t)pos[r] * N + c];
        if (d < 0) { doWait(r); return; }
        int mt, mf; costHere(pos[r], mt, mf);
        if (P.steps[curDay] - curStep < mt) { doWait(r); return; }
        doMove(r, d, mt, mf);
    }

    // HEXA5_ENDV (F1): endFr[a] = share of the day after the window patrol a stands dry. Its fuel lasts L = fuel x
    // HEXA5_TFSPF steps (as HEXA5_TFUEL); the patrols it does not last the day are served by one tour per refueler
    // from where the window leaves them: one refueler and up to 5 such patrols, the order with the least dry time in
    // all; else the most urgent first, each to the refueler that gets there first. Dry: max(0, arrival - L), capped.
    vector<double> endFr;
    void endDry() {
        if (g_de > 0) { endDryDe(); return; }   // HEXA5_DE: Fde
        endFr.assign(n, 0.0);
        const Table& Tl = *T->day[D - 1];
        const double S1 = max(1, P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
        vector<int> need; vector<double> L(n, 0.0);
        for (int a : P.patrols) { L[a] = fuel[a] * g_tfspf; if (L[a] < S1) need.push_back(a); }
        if (need.empty() || refuelers.empty()) return;
        auto dd = [&](int x, int y) { int d = Tl.dist[(size_t)x * N + y]; return d == UNREACH ? 1e9 : (double)d; };
        if (refuelers.size() == 1 && need.size() <= 5) {
            sort(need.begin(), need.end());
            double bestTot = 1e18; vector<int> bestOrd = need;
            do {
                double t = 0, tot = 0; int x = pos[refuelers[0]];
                for (int a : need) { t += dd(x, pos[a]); x = pos[a]; tot += min(S1, max(0.0, t - L[a])); }
                if (tot < bestTot - 1e-9) { bestTot = tot; bestOrd = need; }
            } while (next_permutation(need.begin(), need.end()));
            double t = 0; int x = pos[refuelers[0]];
            for (int a : bestOrd) { t += dd(x, pos[a]); x = pos[a]; endFr[a] = min(S1, max(0.0, t - L[a])) / S1; }
            return;
        }
        sort(need.begin(), need.end(), [&](int a, int b) { return L[a] < L[b] || (L[a] == L[b] && a < b); });
        vector<double> rt(refuelers.size(), 0.0); vector<int> rx(refuelers.size());
        for (size_t i = 0; i < refuelers.size(); i++) rx[i] = pos[refuelers[i]];
        for (int a : need) {
            size_t bi = 0; double ba = 1e18;
            for (size_t i = 0; i < refuelers.size(); i++) {
                double arr = rt[i] + dd(rx[i], pos[a]);
                if (arr < ba) { ba = arr; bi = i; }
            }
            if (ba >= 1e9) { endFr[a] = 1.0; continue; }   // no refueler reaches it: dry all day
            rt[bi] = ba; rx[bi] = pos[a];
            endFr[a] = min(S1, max(0.0, ba - L[a])) / S1;
        }
    }

    Sim(const Problem& P_, const Tables* T_) : P(P_), T(T_) {
        n = P.n; N = P.N; D = P.D; S = P.S; B = P.B; R = P.R; NP = (int)P.patrols.size();
        pos.assign(n, 0); fuel = rem = tgt = pend = ridx = refCnt = pos;
        rTgt = rCell = rLast = tgtBy = pos; rDead.assign(n, 0); rNext.assign(n, 0);
        pStall.assign(n, 0); pRef.assign(n, -1); pDay.assign(n, -1); dryT.assign(n, -1);
        for (int a = 0; a < n; a++) if (P.type[a] == 1) refuelers.push_back(a);
        stCur.assign(R, 0); stDay.assign(D, vector<uint8_t>(R, 0));
        our.assign(D, vector<double>(R, 0));
        stock.assign(S, 0); vis.assign(max(1, NP) * S, 0);
        sDay.assign(D, 0);
        bufC.assign(n, {}); bufD.assign(n, {}); bufF.assign(n, {});
        aCnt.assign(n, 0); pMeet.assign(n, -1); pSeek.assign(n, -1);
        dIdx.assign(n, 0); deOn = g_de > 0 && !refuelers.empty();   // HEXA5_DE
        klazy = g_klazy > 0 && !refuelers.empty();   // HEXA5_KLAZY
        if (klazy) {
            lzPath.assign(n, {}); lzIdx.assign(n, 0); lzUse.assign(n, 0); lzExp.assign(n, -1); lzExpC.assign(n, -1);
            lzSig.assign(n, 0); lzFail.assign(n, 0); lzFailDay.assign(n, -1);
            lzArr.assign(N, LINF); lzPar.assign(N, -1); stSame.assign(D, 0);
        }
        int u = 0; for (auto& sp : P.spots) u += min(sp.stock, NP);
        ub.assign(D, max(1, u));
        front = frontActive(P);
        if (front) {
            frTaken.assign(B, 0); frLeft.assign(B, 0); frDelay.assign(n, 0);
            frAt.assign(n, 0); frCell.assign(n, 0); frFuel.assign(n, 0);
            frBest.assign(n, 0); frBestSp.assign(n, -1); frBestRef.assign(n, 0);
            frKey.assign(FRC, 0); frVal.assign(FRC, 0);
        }
    }

    // HEXA5_FRONT: soft count of the brands not in `taken` that the patrols can take within `left` steps from
    // positions `ps` and fuel `fs`, with the paths and times of table `Tb` (see the knob comment). `plain`: the
    // same with the full tables, for the self-test.
    double frontier(const vector<char>& taken, const vector<int>& ps, const vector<int>& fs, const Table& Tb,
                    double left, bool plain = false) {
        // many plans leave the same state: look it up first (64-bit hash of everything the value reads)
        uint64_t h = 1469598103934665603ULL;
        auto mix = [&](uint64_t x) { h ^= x + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2); h *= 1099511628211ULL; };
        size_t slot = 0;
        if (!plain) {
            mix((uint64_t)(uintptr_t)&Tb); mix((uint64_t)(int64_t)left);
            for (int a : P.patrols) { mix((uint64_t)ps[a]); mix((uint64_t)fs[a]); }
            for (int r : refuelers) mix((uint64_t)ps[r]);
            for (int b = 0; b < B; b += 64) {
                uint64_t w = 0;
                for (int j = b; j < min(B, b + 64); j++) if (taken[j]) w |= 1ULL << (j - b);
                mix(w);
            }
            h |= 1;   // 0 marks an empty slot
            slot = (size_t)(h >> 7) & (FRC - 1);
            if (frKey[slot] == h) {
                if (g_frontCheck) {
                    g_frontChecks++;
                    if (fabs(frontier(taken, ps, fs, Tb, left, true) - frVal[slot]) > 1e-9) g_frontBad++;
                }
                return frVal[slot];
            }
        }
        const double INF = 1e18;
        double day = (double)P.WE / max(1, D), m = g_frontM * day, tau = max(1.0, g_frontT * day);
        for (int a : P.patrols) {
            frDelay[a] = INF;
            for (int r : refuelers) {
                int d = Tb.dist[(size_t)ps[r] * N + ps[a]];
                if (d != UNREACH) frDelay[a] = min(frDelay[a], (double)d);
            }
        }
        auto sig = [&](double arrival) { return 1.0 / (1.0 + exp(-(left - arrival - m) / tau)); };
        auto leg = [&](int c, int sp, int& t, int& f) {
            if (plain) { int q = P.spots[sp].pos; t = Tb.dist[(size_t)c * N + q]; f = Tb.goalF[(size_t)P.goalOf[q] * N + c]; }
            else { t = Tb.csT[(size_t)c * S + sp]; f = Tb.csF[(size_t)c * S + sp]; }
        };
        double v = 0;
        {
            // greedy team tour: the soonest (patrol, spot of a brand not taken) leg first, so arrivals never
            // decrease; ties go to the first patrol, then the first spot. Each patrol keeps its soonest leg until it
            // moves or that leg's brand is taken.
            int open = 0;
            for (int b = 0; b < B; b++) { frLeft[b] = !taken[b]; open += frLeft[b]; }
            auto legOf = [&](int a) {
                double best = INF; int bs = -1; bool bref = false;
                for (int sp = 0; sp < S; sp++) {
                    if (P.spots[sp].stock <= 0 || !frLeft[P.spots[sp].brand]) continue;
                    int t, f; leg(frCell[a], sp, t, f);
                    if (t == UNREACH) continue;
                    double tt = frAt[a] + t;
                    bool ref = f > frFuel[a];
                    if (ref) { if (frDelay[a] >= INF) continue; tt += frDelay[a]; }
                    if (tt < best) { best = tt; bs = sp; bref = ref; }
                }
                frBest[a] = best; frBestSp[a] = bs; frBestRef[a] = bref;
            };
            for (int a : P.patrols) { frAt[a] = 0; frCell[a] = ps[a]; frFuel[a] = fs[a]; legOf(a); }
            while (open > 0) {
                int ba = -1;
                for (int a : P.patrols) if (frBestSp[a] >= 0 && (ba < 0 || frBest[a] < frBest[ba])) ba = a;
                if (ba < 0 || frBest[ba] > left + 8 * tau) break;   // the rest would count ~0
                int bs = frBestSp[ba], b = P.spots[bs].brand, t, f;
                leg(frCell[ba], bs, t, f);
                v += sig(frBest[ba]);
                frLeft[b] = 0; open--;
                frFuel[ba] = (frBestRef[ba] ? P.fuelLimit : frFuel[ba]) - f;
                frAt[ba] = frBest[ba]; frCell[ba] = P.spots[bs].pos;
                for (int a : P.patrols)
                    if (a == ba || (frBestSp[a] >= 0 && P.spots[frBestSp[a]].brand == b)) legOf(a);
            }
        }
        if (!plain) {
            frKey[slot] = h; frVal[slot] = v;
            if (g_frontCheck) {
                g_frontChecks++;
                if (fabs(frontier(taken, ps, fs, Tb, left, true) - v) > 1e-9) g_frontBad++;
            }
        }
        return v;
    }

    inline void costHere(int c, int& t, int& f) {
        int ri = P.roadIdx[c];
        cellCost(P.terr[c], ri >= 0 ? stCur[ri] : 0, t, f);
    }
    inline void doWait(int a) {
        rem[a] = 1; tgt[a] = -1; pend[a] = 0;
        if (rec && curDay == 0) act[a].push_back(-1);
    }
    inline void doMove(int a, int d, int mt, int mf) {
        rem[a] = mt; tgt[a] = P.nb[pos[a]][d]; pend[a] = P.type[a] == 0 ? mf : 0;
        if (rec && curDay == 0) act[a].push_back(d);
    }
    inline int collect(int p, int sp, int k) {
        int& v = vis[p * S + sp];
        if (v == k + 1) return 0;
        v = k + 1;
        if (stock[sp] <= 0) return 0;
        stock[sp]--; sDay[k]++;
        int b = P.spots[sp].brand;
        uint8_t& f = sol->bd[k * B + b];
        int g = 1;
        if (!f) { f = 1; g |= 2; }
        return g;
    }
    inline void markReached(int a) {
        int p = P.slot[a];
        auto& rt = sol->r[p];
        while (ridx[a] < (int)rt.size() && P.spots[rt[ridx[a]]].pos == pos[a]) {
            if (sol->eday[p][ridx[a]] < 0) sol->eday[p][ridx[a]] = (int8_t)curDay;
            ridx[a]++;
        }
        sol->reach[p] = ridx[a];
    }
    void refill() {
        for (int r : refuelers)
            for (int a : P.patrols)
                if (pos[a] == pos[r] && fuel[a] < P.fuelLimit) {
                    if (g_klazyChk && klazy) lazyCheck(a);   // HEXA5_KLAZY self-test
                    fuel[a] = P.fuelLimit; refCnt[a]++; dryT[a] = -1;
                    if (pMeet[a] >= 0) releaseMeet(a);   // filled: back to its route
                    if (pSeek[a] >= 0) { pSeek[a] = -1; pRef[a] = -1; }
                }
    }

    // appointment e of refueler r on day k, -1 when the plan has none (a plan made for fewer days has none after)
    inline int aptAt(const Sol& s, int k, int r, int e) const {
        size_t ix = ((size_t)k * n + r) * RDV_K + e;
        return ix < s.apt.size() ? s.apt[ix] : -1;
    }

    // Direction of the next move of patrol a from cell ps towards the spot cell g on window day k, with fuel f at
    // time t, by the patrol's path mode for day k (Sol::pm, HEXA5_PATH); leg = travel time of the chosen path.
    // The same rule drives the simulated moves (decidePatrol) and the stall predictions (predict).
    inline int pathDir(int a, int ps, int g, int k, int f, ll t, int& leg) const {
        const Table& Tb = *T->day[k];
        size_t ix = (size_t)ps * N + g;
        int d = Tb.nxt[ix]; leg = Tb.dist[ix];
        if (d < 0 || Tb.ecoNxt.empty()) return d;
        size_t gene = (size_t)k * NP + P.slot[a];
        int m = gene < sol->pm.size() ? sol->pm[gene] : 0;
        if (m == 0) return d;
        int gi = P.goalOf[g];
        size_t j = (size_t)gi * N + ps;
        int ff = Tb.fastF[j], ef = Tb.ecoF[j];
        if (ef >= ff || ef > f) return d;   // the fastest path is the cheapest, or no path fits: fastest
        if (m == 2 && t + Tb.ecoT[j] <= P.dayStart[k] + P.steps[k]) { leg = Tb.ecoT[j]; return Tb.ecoNxt[j]; }
        if (ff <= f) return d;              // the fastest path fits the tank
        if (f > ef && f <= Tb.cap) {
            uint16_t L = Tb.bud[((size_t)gi * (Tb.cap + 1) + f) * N + ps];
            if (L) { leg = L >> 3; return (L & 7) - 1; }
        }
        leg = Tb.ecoT[j]; return Tb.ecoNxt[j];   // the cheapest path fits
    }

    // end a mode-3 meeting: the patrol returns to its route, its refueler replans
    void releaseMeet(int a) {
        pMeet[a] = -1;
        pRef[a] = -1;   // the patrol left its route: a cached stall prediction no longer holds
        int r = tgtBy[a];
        if (r >= 0 && rTgt[r] == a) { rTgt[r] = -1; rCell[r] = -1; rNext[r] = curT; }
        tgtBy[a] = -1;
    }

    // Forward-simulate one patrol alone (no refuels). Fills its trajectory
    // (cell, departure time) and returns the time it first stalls on fuel.
    ll predict(int a) {
        auto& cells = bufC[a]; auto& deps = bufD[a]; auto& fl = bufF[a];
        cells.clear(); deps.clear(); fl.clear();
        if (dryT[a] >= 0) { fl.push_back(fuel[a]); cells.push_back(pos[a]); deps.push_back(LINF); return dryT[a]; }
        if (pSeek[a] >= 0) {   // HEXA5_SEEK walk: to the refueler cell, then it waits there for fuel
            const Table& Tb = *T->day[curDay];
            int ps = pos[a], f = fuel[a], c = pSeek[a];
            ll t = curT, dayEnd = P.dayStart[curDay] + P.steps[curDay];
            if (rem[a] > 0) {
                if (tgt[a] >= 0) {
                    ll dep = t + rem[a];
                    fl.push_back(f); cells.push_back(ps); deps.push_back(dep);
                    t = dep; ps = tgt[a]; f -= pend[a];
                } else t += rem[a];
            }
            for (int guard = 0; guard < N && ps != c; guard++) {
                int mt, mf; costHere(ps, mt, mf);
                if (t + mt > dayEnd) { fl.push_back(f); cells.push_back(ps); deps.push_back(LINF); return dayEnd; }
                int d = Tb.nxt[(size_t)ps * N + c];
                if (d < 0 || f < mf) break;
                ll dep = t + mt;
                fl.push_back(f); cells.push_back(ps); deps.push_back(dep);
                t = dep; f -= mf; ps = P.nb[ps][d];
            }
            fl.push_back(f); cells.push_back(ps); deps.push_back(LINF);
            return t;
        }
        int p = P.slot[a];
        const auto& rt = sol->r[p];
        int len = (int)rt.size();
        int ps = pos[a], f = fuel[a], ri = ridx[a];
        ll t = curT; int k = curDay;
        if (rem[a] > 0) {
            if (tgt[a] >= 0) {
                ll dep = t + rem[a];
                fl.push_back(f); cells.push_back(ps); deps.push_back(dep);
                t = dep; ps = tgt[a]; f -= pend[a];
            } else t += rem[a];
        }
        for (int guard = 0; guard < 100000; guard++) {
            if (t >= P.WE) { fl.push_back(f); cells.push_back(ps); deps.push_back(LINF); return LINF; }
            while (k + 1 < D && t >= P.dayStart[k + 1]) k++;
            while (ri < len && P.spots[rt[ri]].pos == ps) ri++;
            if (ri >= len) { fl.push_back(f); cells.push_back(ps); deps.push_back(LINF); return LINF; }
            int g = P.spots[rt[ri]].pos;
            int leg, d = pathDir(a, ps, g, k, f, t, leg);
            if (d < 0) { ri++; continue; }
            int rI = P.roadIdx[ps];
            int st = rI < 0 ? 0 : (k == curDay ? stCur[rI] : T->st[k][rI]);
            int mt, mf; cellCost(P.terr[ps], st, mt, mf);
            ll dayEnd = P.dayStart[k] + P.steps[k];
            ll legd = g_park && P.spotAt[ps] >= 0 ? (ll)leg : 0;
            bool park = legd > 0 && t + legd > dayEnd && (!g_parkfix || legd <= P.steps[k + 1 < D ? k + 1 : k]);
            if (t + mt > dayEnd || park) {
                if (k + 1 >= D) { fl.push_back(f); cells.push_back(ps); deps.push_back(LINF); return LINF; }
                t = P.dayStart[k + 1];
                continue;
            }
            if (f < mf) { fl.push_back(f); cells.push_back(ps); deps.push_back(LINF); return t; }
            ll dep = t + mt;
            fl.push_back(f); cells.push_back(ps); deps.push_back(dep);
            t = dep; f -= mf; ps = P.nb[ps][d];
        }
        fl.push_back(f); cells.push_back(ps); deps.push_back(LINF);
        return LINF;
    }

    // HEXA5_STRAND: patrol a has no visit left in its route and less than g_strand of a tank
    inline bool stranded(int a) const {
        return g_strand > 0 && pSeek[a] < 0 && pMeet[a] < 0 && ridx[a] >= (int)sol->r[P.slot[a]].size()
            && fuel[a] < g_strand * P.fuelLimit;
    }
    // HEXA5_STRAND: another patrol than a, served by no refueler, is stranded or stalled
    bool otherStuck(int a) const {
        for (int q : P.patrols)
            if (q != a && tgtBy[q] < 0 && (dryT[q] >= 0 || stranded(q))) return true;
        return false;
    }

    // no patrol to serve: wait, off the road when HEXA5_RPARK=1
    void idle(int r) {
        rNext[r] = curT + 5;
        if (!g_rpark || P.roadIdx[pos[r]] < 0) return;
        const Table& Tb = *T->day[curDay];
        int best = -1, bd = INT_MAX;
        for (int c = 0; c < N; c++) {
            if (P.terr[c] == 1 || P.terr[c] == 3) continue;
            int dd = Tb.dist[(size_t)pos[r] * N + c];
            if (dd < bd) { bd = dd; best = c; }
        }
        rCell[r] = best;
    }

    // Mode 3: the patrol walks from where it is (or will be) towards refueler r, and they meet at the cell of that
    // path with the earliest meeting time max(patrol arrival, refueler arrival) that the patrol's fuel and today's
    // steps allow (the patrol may also just wait where it is). The patrol leaves its route until it is filled.
    bool meetHalfway(int r, int a) {
        if (fuel[a] >= P.fuelLimit) return false;
        const Table& Tb = *T->day[curDay];
        bool moving = rem[a] > 0 && tgt[a] >= 0;
        int c = moving ? tgt[a] : pos[a], f = fuel[a] - (moving ? pend[a] : 0);
        int tp = max(0, rem[a]), left = (int)(P.dayStart[curDay] + P.steps[curDay] - curT);
        int bestC = -1, bestTp = 0; ll bestM = LINF;
        for (int guard = 0; guard < N && tp < left; guard++) {
            int dr = Tb.dist[(size_t)pos[r] * N + c];
            if (dr != UNREACH) {
                ll m = max(tp, dr);
                if (m < left && (m < bestM || (m == bestM && tp < bestTp))) { bestM = m; bestC = c; bestTp = tp; }
            }
            if (c == pos[r]) break;
            int d = Tb.nxt[(size_t)c * N + pos[r]];
            if (d < 0) break;
            int mt, mf; costHere(c, mt, mf);
            if (f < mf) break;
            f -= mf; tp += mt; c = P.nb[c][d];
        }
        if (bestC < 0) return false;
        pMeet[a] = bestC; pRef[a] = -1;
        rTgt[r] = a; tgtBy[a] = r; rCell[r] = bestC;
        rDead[r] = curT + bestM + 2; rLast[r] = refCnt[a]; rNext[r] = curT;
        return true;
    }

    // Appointment of refueler r with patrol a (Sol::apt). Modes 0-2 meet on the patrol's predicted trajectory, at
    // a cell where the tank is not full that the refueler reaches before the patrol leaves it: 0 the cell cheapest
    // for the refueler (the reactive rule's cost), 1 the earliest meeting, 2 the emptiest tank (most fuel per
    // meeting). Mode 3: meetHalfway, or mode 0 when that finds no cell. False: no meeting fits.
    bool appoint(int r, int a, int mode) {
        if (mode == 3 && meetHalfway(r, a)) return true;
        ll stl = predict(a); pStall[a] = stl; pRef[a] = refCnt[a]; pDay[a] = curDay;
        const auto& cells = bufC[a]; const auto& deps = bufD[a]; const auto& fl = bufF[a];
        const Table& Tb = *T->day[curDay];
        int pick = -1; ll best = LINF, best2 = LINF;
        for (int i = 0; i < (int)cells.size(); i++) {
            if (fl[i] >= P.fuelLimit) continue;
            int c = cells[i];
            int dd = Tb.dist[(size_t)pos[r] * N + c];
            if (dd == UNREACH) continue;
            ll arr = curT + dd;
            if (arr >= deps[i]) continue;
            ll pa = i ? deps[i - 1] : curT, meet = max(arr, pa), m1, m2;
            if (mode == 1) { m1 = meet; m2 = dd; }
            else if (mode == 2) { m1 = fl[i]; m2 = meet; }
            else {
                ll wait = deps[i] == LINF && i > 0 && deps[i - 1] != LINF ? max(0LL, arr - deps[i - 1]) : 0;
                m1 = dd + (P.roadIdx[c] >= 0 ? 2 : 0) + 3 * wait; m2 = meet;
            }
            if (m1 < best || (m1 == best && m2 < best2)) { best = m1; best2 = m2; pick = i; }
        }
        if (pick < 0) return false;
        rTgt[r] = a; tgtBy[a] = r; rCell[r] = cells[pick];
        rDead[r] = deps[pick]; rLast[r] = refCnt[a]; rNext[r] = curT;
        return true;
    }

    void replan(int r) {
        if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) {
            int a = rTgt[r];
            tgtBy[a] = -1;
            if (pMeet[a] >= 0) { pMeet[a] = -1; pRef[a] = -1; }   // missed meeting: back to the route
        }
        rTgt[r] = -1; rCell[r] = -1;
        if (aCnt[r] < RDV_K) {
            size_t ix = ((size_t)curDay * n + r) * RDV_K + aCnt[r];
            int p = aptAt(*sol, curDay, r, aCnt[r]);
            if (g_strand > 0 && p >= 0 && p < NP && fuel[P.patrols[p]] >= g_strandFull * P.fuelLimit
                && otherStuck(P.patrols[p])) p = -1;   // HEXA5_STRAND (2): skip the appointment
            if (p >= 0 && p < NP && tgtBy[P.patrols[p]] < 0 && appoint(r, P.patrols[p], sol->amode[ix])) {
                aCnt[r]++;
                if (curDay == 0) rordApt++;   // HEXA5_RORD counter
                return;
            }
        }
        if (aCnt[r] >= RDV_K && aCnt[r] < RDV_K + RORD_X) {   // HEXA5_RORD: the order past RDV_K services
            size_t ix = ((size_t)curDay * n + r) * RORD_X + (aCnt[r] - RDV_K);
            int p = ix < sol->apt2.size() ? sol->apt2[ix] : -1;
            if (p >= 0 && p < NP && tgtBy[P.patrols[p]] < 0 && appoint(r, P.patrols[p], sol->amode2[ix])) {
                aCnt[r]++;
                if (curDay == 0) rordApt++;
                return;
            }
        }
        if (g_react) { react(r); return; }
        ll bestStall = LINF; int bestA = -1; bool bestTop = false;
        for (int a : P.patrols) {
            if (tgtBy[a] >= 0) continue;
            ll stl;
            if (g_pcache && pRef[a] == refCnt[a] && pDay[a] == curDay) stl = pStall[a];
            else { stl = predict(a); pStall[a] = stl; pRef[a] = refCnt[a]; pDay[a] = curDay; }
            bool top = false;
            if (stl == LINF && stranded(a)) stl = curT;   // HEXA5_STRAND (1): a stall now
            if (g_topup && stl == LINF && fuel[a] < P.fuelLimit && ridx[a] >= (int)sol->r[P.slot[a]].size()) {
                stl = P.dayStart[curDay] + P.steps[curDay];   // top up before the day ends
                top = true;
            }
            if (stl < bestStall || (g_toptie && stl == bestStall && stl != LINF && fuel[a] < fuel[bestA])) {
                bestStall = stl; bestA = a; bestTop = top;
            }
        }
        if (bestA < 0 && g_lazy) { idle(r); return; }
        if (bestA < 0) {
            int mf = INT_MAX;
            for (int a : P.patrols)
                if (tgtBy[a] < 0 && fuel[a] < P.fuelLimit && fuel[a] < mf) { mf = fuel[a]; bestA = a; }
            if (bestA < 0) { idle(r); return; }
        }
        if (g_pcache && !(pRef[bestA] == refCnt[bestA] && pDay[bestA] == curDay)) {
            pStall[bestA] = predict(bestA); pRef[bestA] = refCnt[bestA]; pDay[bestA] = curDay;
        }
        const auto& cells = bufC[bestA]; const auto& deps = bufD[bestA];
        const Table& Tb = *T->day[curDay];
        int pick = -1, first = -1;
        if (g_rnear) {
            ll bestC = LINF;
            int last = (int)cells.size() - 1;
            for (int i = 0; i <= last; i++) {
                int c = cells[i];
                int dd = Tb.dist[(size_t)pos[r] * N + c];
                if (dd == UNREACH) continue;
                ll arr = curT + dd;
                if (arr >= deps[i]) continue;
                ll wait = 0;
                if (deps[i] == LINF && i > 0 && deps[i - 1] != LINF) wait = max(0LL, arr - deps[i - 1]);
                ll cost = dd + (P.roadIdx[c] >= 0 ? 2 : 0) + 3 * wait;
                if (cost < bestC) { bestC = cost; pick = i; }
            }
        } else
        for (int i = 0; i < (int)cells.size(); i++) {
            int c = cells[i];
            int dd = Tb.dist[(size_t)pos[r] * N + c];
            if (dd == UNREACH) continue;
            ll arr = curT + dd;
            if (arr < deps[i]) {
                if (first < 0) first = i;
                if (P.roadIdx[c] < 0) { pick = i; break; }
            }
        }
        if (pick < 0) pick = first;
        if (pick < 0) { rNext[r] = curT + 5; return; }
        rTgt[r] = bestA; tgtBy[bestA] = r; rCell[r] = cells[pick];
        rDead[r] = bestTop ? min(deps[pick], max(bestStall, curT + 1)) : deps[pick]; rLast[r] = refCnt[bestA]; rNext[r] = curT;
        aCnt[r]++;
        if (curDay == 0) rordReact++;   // HEXA5_RORD counter
    }

    // HEXA5_REACT: the reactive rule by urgency (see the knob comment)
    void react(int r) {
        const Table& Tb = *T->day[curDay];
        ll dayEnd = P.dayStart[curDay] + P.steps[curDay];
        ll bestDue = LINF, bestStall = LINF; int bestA = -1; bool bestTop = false;
        for (int a : P.patrols) {
            if (tgtBy[a] >= 0) continue;
            ll stl;
            if (g_pcache && pRef[a] == refCnt[a] && pDay[a] == curDay) stl = pStall[a];
            else { stl = predict(a); pStall[a] = stl; pRef[a] = refCnt[a]; pDay[a] = curDay; }
            bool top = false;
            if (g_topup && stl == LINF && fuel[a] < P.fuelLimit && ridx[a] >= (int)sol->r[P.slot[a]].size()) {
                stl = dayEnd; top = true;
            }
            if (stl == LINF) continue;
            int dd = Tb.dist[(size_t)pos[r] * N + bufC[a].back()];   // the stall (or final) cell
            if (dd == UNREACH) continue;
            ll due = stl - dd;
            if (due < bestDue || (due == bestDue && fuel[a] < fuel[bestA])) {
                bestDue = due; bestStall = stl; bestA = a; bestTop = top;
            }
        }
        if (bestA < 0 && g_lazy) { idle(r); return; }
        if (bestA < 0) {
            int mf = INT_MAX;
            for (int a : P.patrols)
                if (tgtBy[a] < 0 && fuel[a] < P.fuelLimit && fuel[a] < mf) { mf = fuel[a]; bestA = a; }
            if (bestA < 0) { idle(r); return; }
        }
        const auto& cells = bufC[bestA]; const auto& deps = bufD[bestA]; const auto& fl = bufF[bestA];
        int pick = -1; double bestC = 1e300;
        for (int i = 0; i < (int)cells.size(); i++) {
            if (fl[i] >= P.fuelLimit) continue;
            int c = cells[i];
            int dd = Tb.dist[(size_t)pos[r] * N + c];
            if (dd == UNREACH) continue;
            ll arr = curT + dd;
            if (arr >= deps[i]) continue;
            ll wait = deps[i] == LINF && i > 0 && deps[i - 1] != LINF ? max(0LL, arr - deps[i - 1]) : 0;
            double cost = dd + (P.roadIdx[c] >= 0 ? 2 : 0) + 3.0 * wait + g_reactF * fl[i];
            if (cost < bestC) { bestC = cost; pick = i; }
        }
        if (pick < 0) { rNext[r] = curT + 5; return; }
        rTgt[r] = bestA; tgtBy[bestA] = r; rCell[r] = cells[pick];
        rDead[r] = bestTop ? min(deps[pick], max(bestStall, curT + 1)) : deps[pick]; rLast[r] = refCnt[bestA]; rNext[r] = curT;
        aCnt[r]++;
        if (curDay == 0) rordReact++;   // HEXA5_RORD counter
    }

    // HEXA5_SEEK: the refueler cell nearest to cell c in fuel (a refueler's next cell, else its own), fuel in f
    int nearRef(int c, int& f) const {
        const Table& Tb = *T->day[curDay];
        int best = -1; f = INT_MAX;
        for (int r : refuelers) {
            int x = rCell[r] >= 0 ? rCell[r] : pos[r];
            int v = Tb.pf[(size_t)c * N + x];
            if (v != UNREACH && v < f) { f = v; best = x; }
        }
        return best;
    }
    // HEXA5_SEEK: one decision of a walking patrol (it follows the nearest refueler cell as the refuelers move)
    void seekStep(int a) {
        int fr, c = nearRef(pos[a], fr);
        if (c >= 0 && c != pSeek[a]) { pSeek[a] = c; pRef[a] = -1; dryT[a] = -1; }
        c = pSeek[a];
        if (pos[a] == c) { if (dryT[a] < 0) dryT[a] = curT; doWait(a); return; }
        int mt, mf; costHere(pos[a], mt, mf);
        if (P.steps[curDay] - curStep < mt) { doWait(a); return; }   // the move does not fit today
        int d = T->day[curDay]->nxt[(size_t)pos[a] * N + c];
        if (d >= 0 && fuel[a] >= mf) { doMove(a, d, mt, mf); return; }
        if (dryT[a] < 0) dryT[a] = curT;   // stuck until it is filled
        doWait(a);
    }

    void decidePatrol(int a) {
        if (pMeet[a] >= 0) {   // walking to a mode-3 meeting
            int c = pMeet[a];
            if (pos[a] == c) { doWait(a); return; }
            int d = T->day[curDay]->nxt[(size_t)pos[a] * N + c];
            int mt, mf; costHere(pos[a], mt, mf);
            if (d >= 0 && P.steps[curDay] - curStep >= mt && fuel[a] >= mf) { doMove(a, d, mt, mf); return; }
            releaseMeet(a);
        }
        if (pSeek[a] >= 0) { seekStep(a); return; }
        int p = P.slot[a];
        const auto& rt = sol->r[p];
        int k = curDay;
        if (g_fbud > 0 && P.mode == 0 && refuelers.empty()) {
            // HEXA5_FBUD, no refueler: walk on only towards a visit that can still serve today; otherwise wait
            // for the next day (the next call plans it again: walking a later day's visits today burns fuel twice)
            bool serve = false;
            for (int j = ridx[a]; j < (int)rt.size() && !serve; j++)
                serve = vis[p * S + rt[j]] != k + 1 && stock[rt[j]] > 0;
            if (!serve) { doWait(a); return; }
        }
        while (ridx[a] < (int)rt.size()) {
            int g = P.spots[rt[ridx[a]]].pos;
            if (g == pos[a]) { markReached(a); continue; }
            int leg, d = pathDir(a, pos[a], g, k, fuel[a], curT, leg);
            if (d < 0) { ridx[a]++; continue; }
            int mt, mf; costHere(pos[a], mt, mf);
            int legd = g_park && P.spotAt[pos[a]] >= 0 ? leg : 0;
            bool fits = P.steps[k] - curStep >= mt;
            bool park = legd > 0 && P.steps[k] - curStep < legd && (!g_parkfix || legd <= P.steps[k + 1 < D ? k + 1 : k]);
            if (!fits || park || fuel[a] < mf) {
                if (g_rord > 0 && fits && !park && fuel[a] < mf) noteDry(a);   // HEXA5_RORD
                if (fits && !park && fuel[a] < mf && dryT[a] < 0) dryT[a] = curT;
                doWait(a); return;
            }
            if (deOn && fuel[a] < P.fuelLimit) {   // HEXA5_DE: the fuel leash on the refuelers' stop cells
                int fr, x = nearRef(g, fr);
                int need = x >= 0 ? T->day[k]->pf[(size_t)pos[a] * N + g] + fr : INT_MAX;
                if (need <= P.fuelLimit && fuel[a] < need) {
                    int fa; pSeek[a] = nearRef(pos[a], fa);
                    if (pSeek[a] >= 0) {
                        pRef[a] = -1;
                        if (rec && curDay == 0) g_seekCnt++;
                        seekStep(a); return;
                    }
                }
            }
            if (g_seek && tgtBy[a] < 0 && fuel[a] < P.fuelLimit && !refuelers.empty()) {
                int fr, x = nearRef(g, fr);
                int need = x >= 0 ? T->day[k]->pf[(size_t)pos[a] * N + g] + fr : INT_MAX;
                if (need <= P.fuelLimit && fuel[a] < need) {
                    int fa; pSeek[a] = nearRef(pos[a], fa);
                    if (pSeek[a] >= 0) {
                        pRef[a] = -1;
                        if (rec && curDay == 0) g_seekCnt++;   // the played day of a recorded run
                        seekStep(a); return;
                    }
                }
            }
            doMove(a, d, mt, mf);
            return;
        }
        if (deOn && fuel[a] < g_detop * P.fuelLimit) {   // HEXA5_DE: no visit left: fill up at the nearest stop cell
            int fa, c = nearRef(pos[a], fa);
            if (c >= 0 && c != pos[a] && fa <= fuel[a]) {
                pSeek[a] = c; pRef[a] = -1;
                if (rec && curDay == 0) g_seekCnt++;
                seekStep(a); return;
            }
        }
        if (g_rord > 0 && fuel[a] == 0 && !refuelers.empty()) noteDry(a);   // HEXA5_RORD: no visit left, empty
        doWait(a);
    }

    void decideRef(int a) {
        if (klazy) { decideLazy(a); return; }   // HEXA5_KLAZY
        if (deOn) { decideDepot(a); return; }   // HEXA5_DE: planned stops
        bool need = curT >= rNext[a] &&
                    (rTgt[a] < 0 || refCnt[rTgt[a]] != rLast[a] || curT >= rDead[a]);
        if (need) replan(a);
        int c = rCell[a];
        if (c < 0 || c == pos[a]) { doWait(a); return; }
        int d = T->day[curDay]->nxt[(size_t)pos[a] * N + c];
        if (d < 0) { rCell[a] = -1; doWait(a); return; }
        int mt, mf; costHere(pos[a], mt, mf);
        if (P.steps[curDay] - curStep < mt) { doWait(a); return; }
        doMove(a, d, mt, mf);
    }

    // HEXA5_KLAZY: the plan is played with each k of HEXA5_KLAZYK and keeps the best score (the first k on ties);
    // the simulator's state afterwards is that of the chosen k's run
    void runLazy(Sol& s, bool recAct) {
        lzInner = true;
        Sol base = s, best; int bk = -1;
        const int K = (int)g_klazyK.size();
        for (int i = 0; i < K; i++) {
            Sol t = base; lazyK = g_klazyK[i]; run(t);
            if (bk < 0 || t.score > best.score) { best = move(t); bk = i; }
        }
        if (bk == K - 1 && !recAct) s = move(best);
        else { s = move(base); lazyK = g_klazyK[bk]; run(s, recAct); }
        s.lk = g_klazyK[bk];
        lzInner = false;
    }

    // HEXA5_KLAZY: a new day, every refueler is free (a meeting does not outlast its day)
    void lazyDay(int r) {
        if (g_klazyChk && lzExp[r] >= 0 && g_lzBad++ < 5)
            fprintf(stderr, "klazy meeting missed: refueler %d planned %lld (day end)\n", r, (long long)lzExp[r]);
        if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) tgtBy[rTgt[r]] = -1;
        rTgt[r] = -1; rCell[r] = -1; lzUse[r] = 0; lzExp[r] = -1; lzFail[r] = 0; rNext[r] = P.dayStart[curDay];
    }

    // HEXA5_KLAZY self-test: patrol a is filled now (time lzFillT); was it planned, by its refueler, then and there?
    void lazyCheck(int a) {
        int q = tgtBy[a];
        if (q < 0 || lzExp[q] < 0) return;
        if (pos[q] != pos[a]) { g_lzOther++; lzExp[q] = -1; return; }   // another refueler filled it first
        if (lzFillT == lzExp[q] && pos[a] == lzExpC[q]) g_lzOk++;
        else if (g_lzBad++ < 5)
            fprintf(stderr, "klazy meeting off: day %d refueler %d patrol %d at %lld cell %d, planned %lld cell %d\n",
                    curDay, q, a, (long long)lzFillT, pos[a], (long long)lzExp[q], lzExpC[q]);
        lzExp[q] = -1;
    }

    // HEXA5_KLAZY: arrival times of refueler r at every cell today on the simulated statuses (it cannot start a
    // move that ends after the day), with the direction each cell is entered from
    void lazyDijkstra(int r, ll dayEnd) {
        fill(lzArr.begin(), lzArr.end(), LINF); fill(lzPar.begin(), lzPar.end(), (int8_t)-1);
        lzHeap.clear(); lzArr[pos[r]] = curT; lzHeap.push_back({curT, pos[r]});
        while (!lzHeap.empty()) {
            pop_heap(lzHeap.begin(), lzHeap.end(), greater<pair<ll, int>>());
            auto [t, c] = lzHeap.back(); lzHeap.pop_back();
            if (t != lzArr[c]) continue;
            int mt, mf; costHere(c, mt, mf);
            ll nt = t + mt;
            if (nt > dayEnd) continue;
            for (int d = 0; d < 6; d++) {
                int x = P.nb[c][d];
                if (x < 0 || P.terr[x] == 3 || nt >= lzArr[x]) continue;
                lzArr[x] = nt; lzPar[x] = (int8_t)d;
                lzHeap.push_back({nt, x}); push_heap(lzHeap.begin(), lzHeap.end(), greater<pair<ll, int>>());
            }
        }
    }

    // HEXA5_KLAZY: the patrols a free refueler may serve (not full, no refueler going to them), as a bit set
    uint64_t lazyCands() const {
        uint64_t sig = 0;
        for (int a : P.patrols) if (tgtBy[a] < 0 && fuel[a] < P.fuelLimit) sig |= 1ULL << (P.slot[a] & 63);
        return sig;
    }

    // HEXA5_KLAZY: the owner's rule (see the knob) for free refueler r
    void lazyPlan(int r) {
        if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) tgtBy[rTgt[r]] = -1;
        rTgt[r] = -1; rCell[r] = -1; lzUse[r] = 0; lzExp[r] = -1; lzFail[r] = 0;
        const ll dayEnd = P.dayStart[curDay] + P.steps[curDay];
        int mf = INT_MAX;
        for (int a : P.patrols) if (tgtBy[a] < 0 && fuel[a] < P.fuelLimit) mf = min(mf, fuel[a]);
        if (mf == INT_MAX) { lzFail[r] = 1; lzFailDay[r] = curDay; lzSig[r] = 0; return; }
        const Table& Tb = *T->day[curDay];
        const bool tab = stSame[curDay];
        if (!tab) lazyDijkstra(r, dayEnd);
        const ll Rad = Tb.lzDiam / 2;
        const bool near = (ll)mf * 100 >= (ll)lazyK * P.fuelLimit;
        int bA = -1, bC = -1, bF = INT_MAX; ll bM = LINF, bDep = 0;   // lowest fuel with an intercept in the radius
        int aA = -1, aC = -1, aF = INT_MAX; ll aM = LINF, aDep = 0;   // lowest fuel with any intercept
        for (int a : P.patrols) {
            if (tgtBy[a] >= 0 || fuel[a] >= P.fuelLimit) continue;
            predict(a);
            const auto& cells = bufC[a]; const auto& deps = bufD[a];
            ll m1 = LINF, m2 = LINF, d1 = 0, d2 = 0; int c1 = -1, c2 = -1;
            for (int i = 0; i < (int)cells.size(); i++) {
                ll pa = i ? deps[i - 1] : curT;   // the patrol stands on cells[i] from pa until deps[i]
                if (pa > dayEnd) break;
                int c = cells[i];
                ll arr;
                if (tab) { int dd = Tb.dist[(size_t)pos[r] * N + c]; arr = dd == UNREACH ? LINF : curT + dd; }
                else arr = lzArr[c];
                if (arr == LINF || arr > dayEnd || arr >= deps[i]) continue;
                ll m = max(arr, pa);
                if (m < m2) { m2 = m; c2 = c; d2 = deps[i]; }
                if (near && arr - curT <= Rad && m < m1) { m1 = m; c1 = c; d1 = deps[i]; }
            }
            if (c1 >= 0 && (fuel[a] < bF || (fuel[a] == bF && m1 < bM))) { bA = a; bC = c1; bF = fuel[a]; bM = m1; bDep = d1; }
            if (c2 >= 0 && (fuel[a] < aF || (fuel[a] == aF && m2 < aM))) { aA = a; aC = c2; aF = fuel[a]; aM = m2; aDep = d2; }
        }
        if (bA < 0) { bA = aA; bC = aC; bM = aM; bDep = aDep; }
        if (bA < 0) { lzFail[r] = 1; lzFailDay[r] = curDay; lzSig[r] = lazyCands(); return; }
        rTgt[r] = bA; tgtBy[bA] = r; rCell[r] = bC; rDead[r] = bDep; rLast[r] = refCnt[bA]; rNext[r] = curT;
        if (!tab) {   // the Dijkstra path to the meeting cell
            auto& path = lzPath[r]; path.clear();
            for (int c = bC; c != pos[r];) {
                int d = lzPar[c];
                path.push_back((int8_t)d);
                c = P.nb[c][(d + 3) % 6];
            }
            reverse(path.begin(), path.end());
            lzIdx[r] = 0; lzUse[r] = 1;
        }
        lzExp[r] = bM; lzExpC[r] = bC;
        if (g_klazyChk) g_lzPlan++;
    }

    // HEXA5_KLAZY: a refueler's step under the rule
    void decideLazy(int r) {
        bool need = rTgt[r] < 0 || refCnt[rTgt[r]] != rLast[r] || curT >= rDead[r];
        if (need) {
            if (g_klazyChk && lzExp[r] >= 0 && g_lzBad++ < 5)
                fprintf(stderr, "klazy meeting missed: day %d refueler %d planned %lld now %lld\n", curDay, r,
                        (long long)lzExp[r], (long long)curT);
            lzExp[r] = -1;
            bool same = rTgt[r] < 0 && lzFail[r] && lzFailDay[r] == curDay && NP <= 64 && lazyCands() == lzSig[r];
            if (same) { doWait(r); return; }   // nothing changed since no patrol could be met today
            lazyPlan(r);
        }
        int c = rCell[r];
        if (c < 0 || c == pos[r]) { doWait(r); return; }
        int d = lzUse[r] ? (lzIdx[r] < (int)lzPath[r].size() ? lzPath[r][lzIdx[r]] : -1)
                         : T->day[curDay]->nxt[(size_t)pos[r] * N + c];
        if (d < 0) { rCell[r] = -1; doWait(r); return; }
        int mt, mf; costHere(pos[r], mt, mf);
        if (P.steps[curDay] - curStep < mt) { doWait(r); return; }
        doMove(r, d, mt, mf);
        if (lzUse[r]) lzIdx[r]++;
    }
    void run(Sol& s, bool recAct = false) {
        if (klazy && !lzInner) { runLazy(s, recAct); return; }   // HEXA5_KLAZY: the best k
        sol = &s; rec = recAct;
        dryN = 0; rordApt = 0; rordReact = 0; s.dryK = -1; s.dryP = -1; s.dryCnt.clear();   // HEXA5_RORD
        s.reach.assign(NP, 0);
        s.gain.resize(NP); s.eday.resize(NP);
        for (int p = 0; p < NP; p++) { s.gain[p].assign(s.r[p].size(), 0); s.eday[p].assign(s.r[p].size(), -1); }
        s.bd.assign((size_t)D * B, 0);
        for (int a = 0; a < n; a++) {
            pos[a] = P.pos0[a]; fuel[a] = P.fuel0[a]; rem[a] = 0; tgt[a] = -1; pend[a] = 0;
            ridx[a] = 0; refCnt[a] = 0; rTgt[a] = -1; rCell[a] = -1; rLast[a] = 0; rDead[a] = 0; rNext[a] = 0; tgtBy[a] = -1;
            pRef[a] = -1; pDay[a] = -1; aCnt[a] = 0; pMeet[a] = -1; dryT[a] = -1; pSeek[a] = -1;
        }
        s.aUsed.assign((size_t)D * n, 0);
        for (int k = 0; k < D; k++) fill(our[k].begin(), our[k].end(), 0.0);
        fill(vis.begin(), vis.end(), 0);
        fill(sDay.begin(), sDay.end(), 0);
        if (rec) act.assign(n, {});
        for (int k = 0; k < D; k++) {
            curDay = k; curT = P.dayStart[k];
            fill(dryT.begin(), dryT.end(), -1);
            for (int r : refuelers) {
                aCnt[r] = 0;
                if (klazy) { lazyDay(r); continue; }   // HEXA5_KLAZY: free at the day start
                // a first appointment of the day replaces whatever the refueler was doing
                if (aptAt(s, k, r, 0) < 0) continue;
                if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) {
                    int a = rTgt[r];
                    tgtBy[a] = -1;
                    if (pMeet[a] >= 0) { pMeet[a] = -1; pRef[a] = -1; }
                }
                rTgt[r] = -1; rCell[r] = -1; rNext[r] = P.dayStart[k];
            }
            if (deOn) {   // HEXA5_DE: the day's stops (the default for a refueler without any); the first stop cell
                deDefault(k);
                for (int r : refuelers) {
                    dIdx[r] = 0; rCell[r] = -1;
                    size_t b = ((size_t)k * n + r) * DE_K;
                    for (int e = 0; e < DE_K; e++) if (s.dsp[b + e] >= 0) { rCell[r] = P.spots[s.dsp[b + e]].pos; break; }
                }
            }
            if (k == 0) stCur = P.status0;
            else {
                for (int r = 0; r < R; r++) {
                    double s1 = our[k - 1][r] + P.others[k][r];
                    double s2 = k >= 2 ? our[k - 2][r] + P.others[k - 1][r] : P.ourPrev[r] + P.others[0][r];
                    stCur[r] = statusOf(P, s1 + s2);
                }
            }
            stDay[k] = stCur;
            if (klazy) stSame[k] = stCur == T->st[k];   // HEXA5_KLAZY: the day's table times are exact
            for (int sp = 0; sp < S; sp++) stock[sp] = P.spots[sp].stock;
            for (int a : P.patrols) {
                int sp = P.spotAt[pos[a]];
                if (sp >= 0) collect(P.slot[a], sp, k);
            }
            for (int step = 0; step < P.steps[k]; step++) {
                curStep = step; curT = P.dayStart[k] + step;
                lzFillT = curT;   // HEXA5_KLAZY self-test: the time of this refill
                refill();
                for (int a = 0; a < n; a++)
                    if (rem[a] == 0) { if (P.type[a] == 0) decidePatrol(a); else decideRef(a); }
                for (int a = 0; a < n; a++) rem[a]--;
                for (int a = 0; a < n; a++) {
                    if (rem[a] != 0 || tgt[a] < 0) continue;
                    fuel[a] -= pend[a]; pend[a] = 0; pos[a] = tgt[a]; tgt[a] = -1;
                    if (P.type[a] != 0) continue;
                    int p = P.slot[a];
                    int sp = P.spotAt[pos[a]];
                    int g = sp >= 0 ? collect(p, sp, k) : 0;
                    auto& rt = s.r[p];
                    if (ridx[a] < (int)rt.size() && P.spots[rt[ridx[a]]].pos == pos[a]) {
                        s.gain[p][ridx[a]] = (uint8_t)g;
                        markReached(a);
                    }
                }
                // Road traffic as the BTC server counts it (matched against replay
                // road_condition): positions after each step, except the first step.
                if (step >= 1)
                    for (int a = 0; a < n; a++) { int ri = P.roadIdx[pos[a]]; if (ri >= 0) our[k][ri] += 1.0; }
                lzFillT = curT + 1;   // HEXA5_KLAZY self-test: after this step's moves
                refill();
            }
            for (int a : P.patrols) if (pMeet[a] >= 0) releaseMeet(a);   // a meeting does not outlast its day
            for (int a : P.patrols) if (pSeek[a] >= 0) { pSeek[a] = -1; pRef[a] = -1; }   // nor a walk
            for (int r : refuelers) s.aUsed[(size_t)k * n + r] = (uint8_t)min(255, aCnt[r]);
            if ((rec || front) && k == 0) { pos1 = pos; fuel1 = fuel; }   // every move fits its day: all agents stand on a cell
        }
        s.dry = dryN;   // HEXA5_RORD
        // objective
        vector<char> uni(P.hist.begin(), P.hist.end());
        s.bDay.assign(D, 0); s.sDay = sDay;
        int c2 = 0; double servW = 0, ubW = 0;
        for (int k = 0; k < D; k++) {
            int cnt = 0;
            for (int b = 0; b < B; b++) if (s.bd[k * B + b]) { cnt++; uni[b] = 1; }
            s.bDay[k] = cnt;
            c2 += P.dayW[k] * cnt;
            servW += P.dayW[k] * sDay[k]; ubW += P.dayW[k] * ub[k];
        }
        int c1 = 0; for (int b = 0; b < B; b++) c1 += uni[b] ? 1 : 0;
        int mf = P.fuelLimit; double sf = 0;
        for (int a : P.patrols) { mf = min(mf, fuel[a]); sf += fuel[a]; }
        s.minFuel = NP ? mf : 0;
        s.avgFuel = NP ? sf / NP : 0;
        s.c1 = c1; s.c2 = c2;
        {
            int c2max = 0; for (int k = 0; k < D; k++) c2max += P.dayW[k] * B;
            s.atBound = c1 == B && c2 == c2max && servW >= ubW - 1e-9
                        && (g_posvStop || !(g_posv > 0 && !P.endsGame && P.mode == 0));
        }
        // HEXA5_ENDV: the state the window leaves valued with the refuelers' tours (F1) and fuel-aware positions (F2)
        const bool endv = g_endv > 0 && NP > 0 && !P.endsGame && P.mode == 0 && !refuelers.empty();
        if (endv) endDry();
        if (endv && g_tfuel > 0) {   // HEXA5_ENDV (F1): a patrol is worth the share of that day it is not dry
            double fv = 0; for (int a : P.patrols) fv += 1.0 - endFr[a];
            double wl = (P.termW >= 0 ? P.termW : (double)P.dayW[D - 1]) * (double)ub[D - 1] / NP;
            servW += g_tfuel * wl * fv; ubW += g_tfuel * wl * NP;
        } else
        if (g_tfuel > 0 && NP > 0 && !P.endsGame && P.mode == 0) {
            // leftover patrol fuel at the window end, valued as part of a further day's servings:
            // a patrol with enough fuel for one day of moving is worth its share of the last day's bound.
            double need = max(1.0, min((double)P.fuelLimit, g_tfneed * P.steps[D - 1]));
            double fv = 0;
            if (g_tfmode == 2) {
                // a patrol is short of fuel only for the steps it would stand dry before the nearest refueler
                // reaches it: max(0, refueler distance - steps its fuel lasts), as a share of a day
                const Table& Tl = *T->day[D - 1];
                double S1 = max(1, P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
                for (int a : P.patrols) {
                    double d = 1e18;
                    for (int r : refuelers) { int dd = Tl.dist[(size_t)pos[r] * N + pos[a]]; if (dd != UNREACH) d = min(d, (double)dd); }
                    double lasts = fuel[a] * g_tfspf;
                    fv += 1.0 - min(1.0, max(0.0, min(d, S1) - lasts) / S1);
                }
            } else
                for (int a : P.patrols) fv += pow(min(1.0, fuel[a] / need), g_tfexp);
            double wl = (P.termW >= 0 ? P.termW : (double)P.dayW[D - 1]) * (double)ub[D - 1] / NP;
            servW += g_tfuel * wl * fv; ubW += g_tfuel * wl * NP;
        }
        if (g_fbud > 0 && NP > 0 && !P.endsGame && P.mode == 0 && P.remain > 0) {
            // fuel that must last the match: patrols no refueler can reach (HEXA5_FBUD)
            const Table& Tb = *T->day[D - 1];
            double S1 = max(1, P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
            double Dr = (double)P.remain / S1;
            double wl = (P.termW >= 0 ? P.termW : (double)P.dayW[D - 1]) * (double)ub[D - 1] / NP;
            double fv = 0; int k = 0;
            for (int a : P.patrols) {
                bool reach = false;
                for (int r : refuelers) if (Tb.dist[(size_t)pos[r] * N + pos[a]] != UNREACH) { reach = true; break; }
                if (reach) continue;
                double target = (double)P.fuel0[a] * P.remain / (double)(P.remain + P.WE);
                fv += target <= 0 ? 1.0 : min(1.0, fuel[a] / target);
                k++;
            }
            if (k) { servW += g_fbud * wl * Dr * fv; ubW += g_fbud * wl * Dr * k; }
            // a plan that leaves a patrol short of its share is not at the bound: no early stop on servings alone
            if (k && fv < k - 1e-9) s.atBound = false;
        }
        if (endv && g_posv > 0) {   // HEXA5_ENDV (F2): a patrol's position counts for the share of that day it works
            auto it = g_posvTab.find(P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
            if (it != g_posvTab.end()) {
                double pv = 0; for (int a : P.patrols) pv += it->second.v[pos[a]] * (1.0 - endFr[a]);
                double wl = P.termW >= 0 ? P.termW : (double)P.dayW[D - 1];
                servW += g_posv * wl * pv; ubW += g_posv * wl * NP * it->second.vmax;
            }
        } else
        if (g_posv > 0 && NP > 0 && !P.endsGame && P.mode == 0) {
            // where the patrols stand for the day after the window (HEXA5_POSV)
            auto it = g_posvTab.find(P.nextSteps > 0 ? P.nextSteps : P.steps[D - 1]);
            if (it != g_posvTab.end()) {
                double pv = 0; for (int a : P.patrols) pv += it->second.v[pos[a]];
                double wl = P.termW >= 0 ? P.termW : (double)P.dayW[D - 1];
                servW += g_posv * wl * pv; ubW += g_posv * wl * NP * it->second.vmax;
            }
        }
        s.c3 = (1.0 - g_fuelW) * servW / max(1.0, ubW) + g_fuelW * (double)s.minFuel / max(1, P.fuelLimit);
        s.score = c1 * 1e7 + c2 * 1e3 + s.c3 * 100.0;
        s.front = 0;
        if (front) {
            // expected brands of the match: those taken by then plus the soft count of the others
            double e = c1 + (c1 < B ? frontier(uni, pos, fuel, *T->day[D - 1], P.remain) : 0.0);
            if (D > 1) {   // only day i is submitted: the state it leaves counts too
                int c10 = 0;
                for (int b = 0; b < B; b++) { frTaken[b] = P.hist[b] || s.bd[b]; c10 += frTaken[b]; }
                double e0 = c10 + (c10 < B ? frontier(frTaken, pos1, fuel1, *T->day[0], P.remain + P.WE - P.steps[0]) : 0.0);
                e = 0.5 * (e + e0);
            }
            s.front = e;
            s.score += g_front * 1e3 * P.dayW[0] * e;
        }
        // trim unreachable tail (score-neutral)
        for (int p = 0; p < NP; p++) {
            size_t keep = min(s.r[p].size(), (size_t)s.reach[p] + 1);
            // HEXA5_RORD: keep the visits a stall cut off for a while, a better refuel order may reach them
            if (g_rord > 0) keep = min(s.r[p].size(), (size_t)s.reach[p] + 1 + RORD_X);
            s.r[p].resize(keep); s.gain[p].resize(keep); s.eday[p].resize(keep);
        }
    }
};

// ---------------------------------------------------------------- beam search
struct BState {
    vector<int> pos, tm; vector<vector<int>> r;
    vector<uint8_t> vis, used, bd, un;
    double val = 0, key = 0;
};

struct Prefix { vector<vector<int>> r; vector<int> pos; vector<uint8_t> bd; };   // day-0 plan to extend

static Sol beamInit(const Problem& P, const Tables& T, Rng& rng, int width, int branch, double noise,
                    const Prefix* pre = nullptr) {
    int NP = (int)P.patrols.size(), D = P.D, S = P.S, B = P.B, N = P.N;
    Sol out; out.r.assign(NP, {});
    if (NP == 0) return out;
    BState s0;
    s0.pos.resize(NP); s0.tm.assign(NP, 0); s0.r.assign(NP, {});
    s0.vis.assign((size_t)NP * D * S, 0); s0.used.assign((size_t)D * S, 0);
    s0.bd.assign((size_t)D * B, 0); s0.un.assign(P.hist.begin(), P.hist.end());
    if (pre) {
        // continue a day-0 plan: every patrol starts day 1 where the prefix leaves it
        for (int b = 0; b < B; b++) if (pre->bd[b]) { s0.bd[b] = 1; s0.un[b] = 1; }
        for (int p = 0; p < NP; p++) {
            s0.r[p] = pre->r[p]; s0.pos[p] = pre->pos[p]; s0.tm[p] = P.dayStart[1];
            int sp = P.spotAt[s0.pos[p]];
            if (sp >= 0) {
                s0.vis[(size_t)(p * D + 1) * S + sp] = 1;
                if (s0.used[S + sp] < P.spots[sp].stock) { s0.used[S + sp]++; s0.bd[B + P.spots[sp].brand] = 1; s0.un[P.spots[sp].brand] = 1; }
            }
        }
    } else
    for (int p = 0; p < NP; p++) {
        int a = P.patrols[p]; s0.pos[p] = P.pos0[a];
        int sp = P.spotAt[s0.pos[p]];
        if (sp >= 0) {
            s0.vis[(size_t)(p * D) * S + sp] = 1;
            if (s0.used[sp] < P.spots[sp].stock) { s0.used[sp]++; s0.bd[P.spots[sp].brand] = 1; s0.un[P.spots[sp].brand] = 1; }
        }
    }
    auto dayOf = [&](int t) { int k = 0; while (k + 1 < D && t >= P.dayStart[k + 1]) k++; return k; };
    vector<BState> beam{s0};
    struct Cand { double pri; int sp, arr, dd; double g; };
    vector<Cand> cands;
    for (int round = 0; round < 200000; round++) {
        vector<BState> nxt; bool active = false;
        for (auto& st : beam) {
            int p = -1;
            for (int q = 0; q < NP; q++) if (st.tm[q] < P.WE && (p < 0 || st.tm[q] < st.tm[p])) p = q;
            if (p < 0) { nxt.push_back(st); continue; }
            active = true;
            int t = st.tm[p], k = dayOf(t), c = st.pos[p];
            cands.clear();
            for (int sp = 0; sp < S; sp++) {
                if (g_wayp > 0 && sp >= P.S0 && P.S0 >= 0) continue;   // HEXA5_WAYP: waypoints serve nothing
                int sc = P.spots[sp].pos;
                if (sc == c) continue;
                int tt = T.day[k]->dist[(size_t)c * N + sc];
                int arr, dd;
                if (tt != UNREACH && t + tt <= P.dayStart[k] + P.steps[k]) { arr = t + tt; dd = k; }
                else if (k + 1 < D) {
                    int t2 = T.day[k + 1]->dist[(size_t)c * N + sc];
                    if (t2 == UNREACH || t2 > P.steps[k + 1]) continue;
                    arr = P.dayStart[k + 1] + t2; dd = k + 1;
                } else continue;
                if (st.vis[(size_t)(p * D + dd) * S + sp]) continue;
                int b = P.spots[sp].brand;
                double g = 0;
                if (!st.bd[dd * B + b]) g += P.dayW[dd] * 1000.0 + (st.un[b] ? 0 : 1e6);
                if (st.used[dd * S + sp] < P.spots[sp].stock) g += P.dayW[dd];
                if (g <= 0) continue;
                double pri = g / (double)(arr - t + 1) * (1.0 + noise * rng.uni());
                cands.push_back({pri, sp, arr, dd, g});
            }
            if (cands.empty()) { BState ch = st; ch.tm[p] = P.WE; nxt.push_back(move(ch)); continue; }
            int kk = min((int)cands.size(), branch);
            partial_sort(cands.begin(), cands.begin() + kk, cands.end(), [](const Cand& x, const Cand& y) { return x.pri > y.pri; });
            for (int i = 0; i < kk; i++) {
                const Cand& cd = cands[i];
                BState ch = st;
                ch.pos[p] = P.spots[cd.sp].pos; ch.tm[p] = cd.arr; ch.r[p].push_back(cd.sp);
                ch.vis[(size_t)(p * D + cd.dd) * S + cd.sp] = 1;
                int b = P.spots[cd.sp].brand;
                if (ch.used[cd.dd * S + cd.sp] < P.spots[cd.sp].stock) ch.used[cd.dd * S + cd.sp]++;
                ch.bd[cd.dd * B + b] = 1; ch.un[b] = 1;
                ch.val += cd.g;
                nxt.push_back(move(ch));
            }
        }
        if (!active) break;
        for (auto& ch : nxt) {
            double el = 0; for (int q = 0; q < NP; q++) el += min(ch.tm[q], P.WE);
            ch.key = ch.val / (el + 20.0) * (1.0 + 0.02 * rng.uni());
        }
        if ((int)nxt.size() > width) {
            nth_element(nxt.begin(), nxt.begin() + width, nxt.end(), [](const BState& x, const BState& y) { return x.key > y.key; });
            nxt.resize(width);
        }
        beam.swap(nxt);
    }
    const BState* best = &beam[0];
    for (auto& b : beam) if (b.val > best->val) best = &b;
    out.r = best->r;
    return out;
}

// Score of an evaluated plan by the match's own rule over the window (no day weights).
static double matchScore(const Sol& s) {
    double sb = 0, ss = 0;
    for (int x : s.bDay) sb += x;
    for (int x : s.sDay) ss += x;
    return s.c1 * 1e7 + sb * 1e3 + min(ss, 9999.0) * 0.1;
}

// ---------------------------------------------------------------- ALNS
struct Shared {
    mutex m; Sol best; atomic<double> score{-1e300}; atomic<ll> iters{0};
    atomic<bool> hit{false};   // a candidate of this search reached the window bound (HEXA5_EARLY)
    double lastImp = 0, lastBig = 0; int nImp = 0;   // time of the last improvement / last c1-c2 improvement
    void offer(const Sol& s) {
        if (s.score <= score.load()) return;
        lock_guard<mutex> g(m);
        if (s.score > best.score) {
            if (floor(s.score / 1000.0) > floor(best.score / 1000.0)) lastBig = now_s();
            best = s; score.store(s.score); lastImp = now_s(); nImp++;
        }
    }
    Sol get() { lock_guard<mutex> g(m); return best; }
    // best plan by matchScore (HEXA5_FINALSEL, windows that end the game)
    mutex ma; Sol bestM; atomic<double> mScore{-1e300};
    void offerM(const Sol& s) {
        double v = matchScore(s);
        if (v <= mScore.load()) return;
        lock_guard<mutex> g(ma);
        if (v > mScore.load()) { bestM = s; mScore.store(v); }
    }
};

struct Alns {
    const Problem& P; const Tables* T; Sim sim; Rng rng;
    int NP, S, D, B, N;
    Alns(const Problem& P_, const Tables* T_, uint64_t seed) : P(P_), T(T_), sim(P_, T_), rng(seed) {
        NP = (int)P.patrols.size(); S = P.S; D = P.D; B = P.B; N = P.N;
        if (g_de > 0 && !sim.refuelers.empty()) {   // HEXA5_DE: the 8 spots nearest to each spot (day 0)
            deNear.assign(S, {});
            for (int a = 0; a < S; a++) {
                vector<pair<int, int>> v;
                for (int b = 0; b < S; b++) if (b != a) v.push_back({d0(P.spots[a].pos, P.spots[b].pos), b});
                int m = min((int)v.size(), 8);
                partial_sort(v.begin(), v.begin() + m, v.end());
                for (int i = 0; i < m; i++) deNear[a].push_back(v[i].second);
            }
        }
    }
    inline int d0(int a, int b) { return T->day[0]->dist[(size_t)a * N + b]; }
    vector<vector<int>> deNear;   // HEXA5_DE

    void eval(Sol& s) { sim.run(s); }

    void removeMarked(Sol& s, vector<vector<char>>& mark, vector<int>& removed) {
        for (int p = 0; p < NP; p++) {
            vector<int> nr; int newReach = s.reach[p];
            for (int j = 0; j < (int)s.r[p].size(); j++) {
                if (mark[p][j]) { removed.push_back(s.r[p][j]); if (j < s.reach[p]) newReach--; }
                else nr.push_back(s.r[p][j]);
            }
            s.r[p].swap(nr); s.reach[p] = max(0, newReach);
        }
    }

    void destroy(Sol& s, vector<int>& removed, int qForce = 0) {
        vector<pair<int, int>> el;
        for (int p = 0; p < NP; p++) for (int j = 0; j < (int)s.r[p].size(); j++) el.push_back({p, j});
        if (el.empty()) return;
        int q = qForce > 0 ? min(qForce, (int)el.size()) : 1 + rng.below(min(10, max(1, (int)el.size() / 4)));
        vector<vector<char>> mark(NP);
        for (int p = 0; p < NP; p++) mark[p].assign(s.r[p].size(), 0);
        double u = rng.uni();
        if (qForce > 0 && u >= 0.70) u = rng.uni() * 0.70;   // a kick uses the random / useless / spatial operators
        if (u < 0.25) {                                   // random
            for (int i = 0; i < q; i++) { auto e = el[rng.below(el.size())]; mark[e.first][e.second] = 1; }
        } else if (u < 0.42) {                            // useless + random
            int cnt = 0;
            for (auto e : el) if (s.gain[e.first][e.second] == 0 && rng.uni() < 0.7) { mark[e.first][e.second] = 1; cnt++; }
            for (; cnt < q; cnt++) { auto e = el[rng.below(el.size())]; mark[e.first][e.second] = 1; }
        } else if (u < 0.70) {                            // spatially related
            auto e0 = el[rng.below(el.size())];
            int c0 = P.spots[s.r[e0.first][e0.second]].pos;
            vector<pair<int, int>> ds;
            for (int i = 0; i < (int)el.size(); i++) {
                int c = P.spots[s.r[el[i].first][el[i].second]].pos;
                ds.push_back({d0(c0, c) + d0(c, c0) + rng.below(4), i});
            }
            int kk = min(q, (int)ds.size());
            partial_sort(ds.begin(), ds.begin() + kk, ds.end());
            for (int i = 0; i < kk; i++) { auto e = el[ds[i].second]; mark[e.first][e.second] = 1; }
        } else if (u < 0.85) {                            // segment of one route
            int p = el[rng.below(el.size())].first;
            int len = (int)s.r[p].size();
            int st = rng.below(len);
            for (int j = st; j < min(len, st + q); j++) mark[p][j] = 1;
        } else {                                          // one patrol, one day
            auto e0 = el[rng.below(el.size())];
            int p = e0.first; int k = s.eday[p][e0.second];
            for (int j = 0; j < (int)s.r[p].size(); j++) if (s.eday[p][j] == k) mark[p][j] = 1;
        }
        removeMarked(s, mark, removed);
    }

    void repair(Sol& s, vector<int>& cand) {
        eval(s);
        // add some spots whose brand is missing on a window day
        int extra = 1 + rng.below(3);
        for (int e = 0; e < extra; e++) {
            double u = rng.uni();
            int k = (u < 0.6 || D == 1) ? 0 : (u < 0.85 || D == 2 ? min(1, D - 1) : 2);
            for (int tries = 0; tries < 12; tries++) {
                int sp = rng.below(S);
                if (!s.bd[k * B + P.spots[sp].brand]) { cand.push_back(sp); break; }
            }
        }
        // new visits: spots that are not being reinserted (a route can grow)
        for (int e = 0; e < g_extra; e++) cand.push_back(rng.below(S));
        for (int i = (int)cand.size() - 1; i > 0; i--) swap(cand[i], cand[rng.below(i + 1)]);
        struct Pos { int det, p, j; };
        vector<Pos> ps;
        Sol t; t.apt = s.apt; t.amode = s.amode; t.pm = s.pm;
        t.dsp = s.dsp; t.dleave = s.dleave;   // HEXA5_DE
        for (int sp : cand) {
            int sc = P.spots[sp].pos;
            ps.clear();
            for (int p = 0; p < NP; p++) {
                int a = P.patrols[p];
                int len = (int)s.r[p].size();
                int lim = min(len, s.reach[p] + 1);
                for (int j = 0; j <= lim; j++) {
                    int prev = j == 0 ? P.pos0[a] : P.spots[s.r[p][j - 1]].pos;
                    int nxt = j < len ? P.spots[s.r[p][j]].pos : -1;
                    if (prev == sc || nxt == sc) continue;
                    int k = j == 0 ? 0 : (s.eday[p][j - 1] >= 0 ? s.eday[p][j - 1] : D - 1);
                    const Table& Tk = *T->day[k];
                    auto dk = [&](int x, int y) { return (int)Tk.dist[(size_t)x * N + y]; };
                    int det = dk(prev, sc) + (nxt >= 0 ? dk(sc, nxt) - dk(prev, nxt) : 0);
                    ps.push_back({det + rng.below(3), p, j});
                }
            }
            if (ps.empty()) continue;
            int K = min((int)ps.size(), 4 + rng.below(4));
            partial_sort(ps.begin(), ps.begin() + K, ps.end(), [](const Pos& x, const Pos& y) { return x.det < y.det; });
            double bs = s.score; int bi = -1;
            for (int i = 0; i < K; i++) {
                t.r = s.r;
                t.r[ps[i].p].insert(t.r[ps[i].p].begin() + ps[i].j, sp);
                eval(t);
                if (t.score > bs) { bs = t.score; bi = i; }
            }
            if (bi >= 0) {
                s.r[ps[bi].p].insert(s.r[ps[bi].p].begin() + ps[bi].j, sp);
                eval(s);
            }
        }
    }

    // 2-opt: reverse a segment of one patrol's visit order.
    bool twoOpt(Sol& s) {
        vector<int> ps;
        for (int p = 0; p < NP; p++) if ((int)s.r[p].size() >= 3) ps.push_back(p);
        if (ps.empty()) return false;
        int p = ps[rng.below(ps.size())];
        int len = (int)s.r[p].size();
        int hi = max(2, min(len, s.reach[p] + 1));          // stay inside (or just past) the reached part
        int i = rng.below(max(1, hi - 1));
        int L = 2 + rng.below(max(1, min(14, hi - i - 1)));
        int j = min(len - 1, i + L - 1);
        if (j <= i) return false;
        reverse(s.r[p].begin() + i, s.r[p].begin() + j + 1);
        return true;
    }

    // Shortest order of a[1..mv] on table Tb (a[0] = fixed start; a[M] = fixed end when M > mv): 2-opt / or-opt
    // descent, then `kicks` restarts from a segment exchange (double bridge) of the best order. sp[] moves with
    // a[]. Returns the travel time of the whole sequence a[0..M].
    int tspOrder(const Table& Tb, vector<int>& a, vector<int>& sp, int mv, int kicks) {
        int M = (int)a.size() - 1;
        bool hasEnd = M > mv;
        auto c = [&](int x, int y) { int v = Tb.dist[(size_t)x * N + y]; return v == UNREACH ? 100000 : v; };
        vector<int> fw(M + 1, 0), bw(M + 1, 0);
        auto sums = [&](const vector<int>& v) {
            for (int t = 0; t < M; t++) { fw[t + 1] = fw[t] + c(v[t], v[t + 1]); bw[t + 1] = bw[t] + c(v[t + 1], v[t]); }
        };
        auto descend = [&](vector<int>& a, vector<int>& sp) {
            sums(a);
            for (int round = 0; round < 200; round++) {
                int bi = -1, bj = -1, bk = -1, bt = 0, bestD = 0;
                for (int i = 1; i < mv; i++)
                    for (int j = i + 1; j <= mv; j++) {
                        int oldc = c(a[i - 1], a[i]) + (fw[j] - fw[i]) + (j + 1 <= M ? c(a[j], a[j + 1]) : 0);
                        int newc = c(a[i - 1], a[j]) + (bw[j] - bw[i]) + (j + 1 <= M ? c(a[i], a[j + 1]) : 0);
                        if (newc - oldc < bestD) { bestD = newc - oldc; bi = i; bj = j; bt = 0; }
                    }
                for (int L = 1; L <= 3; L++)
                    for (int i = 1; i + L - 1 <= mv; i++) {
                        int j = i + L;
                        int prev = a[i - 1];
                        bool hasNext = j <= M;
                        int rem = c(prev, a[i]) + (hasNext ? c(a[j - 1], a[j]) - c(prev, a[j]) : 0);
                        int kMax = hasEnd ? M - 1 : M;
                        for (int k = 0; k <= kMax; k++) {
                            if (k >= i - 1 && k <= j - 1) continue;
                            bool hasRight = k + 1 <= M;
                            int add = c(a[k], a[i]) + (hasRight ? c(a[j - 1], a[k + 1]) - c(a[k], a[k + 1]) : 0);
                            if (add - rem < bestD) { bestD = add - rem; bi = i; bj = j; bk = k; bt = 1; }
                        }
                    }
                if (bi < 0) break;
                if (bt == 0) {
                    reverse(a.begin() + bi, a.begin() + bj + 1); reverse(sp.begin() + bi, sp.begin() + bj + 1);
                } else {
                    vector<int> na, ns;
                    for (int t = 0; t <= M; t++) {
                        if (t >= bi && t < bj) continue;
                        na.push_back(a[t]); ns.push_back(sp[t]);
                        if (t == bk) for (int u = bi; u < bj; u++) { na.push_back(a[u]); ns.push_back(sp[u]); }
                    }
                    a.swap(na); sp.swap(ns);
                }
                sums(a);
            }
            return fw[M];
        };
        int best = descend(a, sp);
        if (kicks <= 0 || mv < 6) return best;
        vector<int> ba = a, bs = sp, na, ns;
        for (int kk = 0; kk < kicks; kk++) {
            // cut points 1 <= i < j < k <= mv: order S1 S3 S2 S4 with S1=[1,i) S2=[i,j) S3=[j,k) S4=[k,mv]
            int i = 1 + (int)rng.below(mv - 2), j = i + 1 + (int)rng.below(max(1, mv - i - 1));
            if (j > mv - 1) j = mv - 1;
            if (j <= i) continue;
            int k = j + 1 + (int)rng.below(max(1, mv - j));
            if (k > mv) k = mv;
            na.assign(1, ba[0]); ns.assign(1, bs[0]);
            for (int t = 1; t < i; t++) { na.push_back(ba[t]); ns.push_back(bs[t]); }
            for (int t = j; t < k; t++) { na.push_back(ba[t]); ns.push_back(bs[t]); }
            for (int t = i; t < j; t++) { na.push_back(ba[t]); ns.push_back(bs[t]); }
            for (int t = k; t <= M; t++) { na.push_back(ba[t]); ns.push_back(bs[t]); }
            int v = descend(na, ns);
            if (v < best) { best = v; ba = na; bs = ns; }
        }
        a = ba; sp = bs;
        return best;
    }

    // Day-0 part of patrol p: a[0] = start cell, a[1..m] = day-0 visits, a[m+1] = first visit of day 1 (if any).
    int dayZero(const Sol& s, int p, vector<int>& a, vector<int>& sp) {
        const auto& rt = s.r[p];
        int m = 0;
        while (m < (int)rt.size() && m < (int)s.eday[p].size() && s.eday[p][m] == 0) m++;
        int M = m + (m < (int)rt.size() ? 1 : 0);
        sp.assign(M + 1, -1); a.assign(M + 1, 0);
        a[0] = P.pos0[P.patrols[p]];
        for (int i = 1; i <= M; i++) { sp[i] = rt[i - 1]; a[i] = P.spots[sp[i]].pos; }
        return m;
    }

    // Reorder the day-0 visits of one patrol (2-opt / or-opt on day-0 travel times, HEXA5_PKICKS restarts; the
    // first visit of day 1, if any, stays the fixed end). Returns false when nothing shorter was found.
    bool polish(Sol& s) {
        vector<int> ps;
        for (int p = 0; p < NP; p++) if (s.reach[p] >= 3) ps.push_back(p);
        if (ps.empty()) return false;
        int p = ps[rng.below(ps.size())];
        vector<int> a, sp;
        int m = dayZero(s, p, a, sp);
        if (m < 3) return false;
        const Table& Tb = *T->day[0];
        int M = (int)a.size() - 1;
        int base = 0;
        for (int t = 0; t < M; t++) { int v = Tb.dist[(size_t)a[t] * N + a[t + 1]]; base += v == UNREACH ? 100000 : v; }
        int cur = tspOrder(Tb, a, sp, m, g_pkicks);
        if (cur >= base) return false;
        for (int i = 1; i <= m; i++) s.r[p][i - 1] = sp[i];
        return true;
    }

    // Add one spot the patrol does not target on day 0 to its day-0 visits (cheapest detour, randomised among the
    // 3 best), reorder (tspOrder) and keep it when the day-0 visits still fit the day on the distance table.
    bool orient(Sol& s) {
        if (NP == 0) return false;
        int p = (int)rng.below(NP);
        vector<int> a, sp;
        const int m0 = dayZero(s, p, a, sp);     // day-0 visits of the current route
        int m = m0, M = (int)a.size() - 1;       // a[1..m] = day-0 visits, a[M] = fixed end when M > m
        const Table& Tb = *T->day[0];
        auto c = [&](int x, int y) { int v = Tb.dist[(size_t)x * N + y]; return v == UNREACH ? 100000 : v; };
        vector<char> in(S, 0);
        for (int i = 1; i <= M; i++) in[sp[i]] = 1;
        int add = 1;
        if (g_odrop > 0 && m >= 2 && rng.uni() < g_odrop) {
            int j = 1 + (int)rng.below(m);
            a.erase(a.begin() + j); sp.erase(sp.begin() + j); m--; M--; add = 2;   // the dropped spot stays marked
        }
        struct Cn { int det, sp, j; };
        vector<Cn> cs;
        for (int t = 0; t < add; t++) {
            cs.clear();
            for (int u = 0; u < S; u++) {
                if (in[u]) continue;
                int cu = P.spots[u].pos;
                if (cu == a[0]) continue;
                int best = INT_MAX, bj = -1;
                for (int j = 1; j <= m + 1; j++) {       // insert before a[j] (j = m + 1: after the last day-0 visit)
                    int pv = a[j - 1];
                    int det = c(pv, cu) + (j <= M ? c(cu, a[j]) - c(pv, a[j]) : 0);
                    if (det < best) { best = det; bj = j; }
                }
                if (bj >= 0 && best < 100000) cs.push_back({best + (int)rng.below(3), u, bj});
            }
            if (cs.empty()) { if (t == 0) return false; break; }
            int K = min((int)cs.size(), 3);
            partial_sort(cs.begin(), cs.begin() + K, cs.end(), [](const Cn& x, const Cn& y) { return x.det < y.det; });
            const Cn& ch = cs[rng.below(K)];
            a.insert(a.begin() + ch.j, P.spots[ch.sp].pos); sp.insert(sp.begin() + ch.j, ch.sp);
            in[ch.sp] = 1; m++; M++;
        }
        tspOrder(Tb, a, sp, m, g_okicks);
        int tt = 0;
        for (int t = 0; t < m; t++) tt += c(a[t], a[t + 1]);
        if (tt > P.steps[0]) return false;
        vector<int> nr(sp.begin() + 1, sp.begin() + 1 + m);
        for (int j = m0; j < (int)s.r[p].size(); j++) nr.push_back(s.r[p][j]);
        s.r[p].swap(nr);
        return true;
    }

    // ---- HEXA5_OPOL: leg model of window day 0 for one patrol (see the knob comment)
    const Table* legTb = nullptr;
    int LN = 0;                                // nodes: distinct spot cells, then the other patrol start cells
    vector<int> nodeOf, spotNode, startNode;   // per cell: node or -1; per spot: node of its cell; per slot: start node
    vector<int> canonSp, lCol;                 // per spot: the spot collected on its cell; collectable target spots
    vector<uint16_t> lT, lF;                   // [node * S + spot]: time and fuel of the leg, UNREACH = no leg
    vector<int> lOff, lPass;                   // spots entered on that leg (target last): lPass[lOff[i] .. lOff[i + 1])
    vector<vector<int>> lNear;                 // per node: the collectable spots with the shortest legs
    vector<int> lStamp, bStamp, lAvail; int stampN = 0;
    vector<char> lBrO, lBrNew;                 // brand collected on day 0 by another patrol; brand new to the match

    void buildLegs() {
        const Table& Tb = *T->day[0];
        legTb = &Tb;
        nodeOf.assign(N, -1); spotNode.assign(S, -1); startNode.assign(NP, -1); canonSp.assign(S, -1); lCol.clear();
        vector<int> cells;
        for (int u = 0; u < S; u++) {
            int c = P.spots[u].pos;
            canonSp[u] = P.spotAt[c];
            if (nodeOf[c] < 0) { nodeOf[c] = (int)cells.size(); cells.push_back(c); }
            spotNode[u] = nodeOf[c];
            if (canonSp[u] == u && P.spots[u].stock > 0) lCol.push_back(u);
        }
        for (int p = 0; p < NP; p++) {
            int c = P.pos0[P.patrols[p]];
            if (nodeOf[c] < 0) { nodeOf[c] = (int)cells.size(); cells.push_back(c); }
            startNode[p] = nodeOf[c];
        }
        LN = (int)cells.size();
        size_t LS = (size_t)LN * S;
        lT.assign(LS, UNREACH); lF.assign(LS, UNREACH); lOff.assign(LS + 1, 0); lPass.clear();
        for (int i = 0; i < LN; i++)
            for (int u = 0; u < S; u++) {
                size_t ix = (size_t)i * S + u;
                lOff[ix] = (int)lPass.size();
                if (canonSp[u] != u) continue;
                int c = cells[i], g = P.spots[u].pos, t = 0, f = 0;
                bool ok = true;
                for (int guard = 0; c != g; guard++) {   // the walk of Sim::decidePatrol (fastest path, path mode 0)
                    int d = Tb.nxt[(size_t)c * N + g];
                    if (d < 0 || guard > N || P.nb[c][d] < 0) { ok = false; break; }
                    int mt, mf; cellCost(P.terr[c], P.roadIdx[c] >= 0 ? P.status0[P.roadIdx[c]] : 0, mt, mf);
                    t += mt; f += mf; c = P.nb[c][d];
                    if (P.spotAt[c] >= 0) lPass.push_back(P.spotAt[c]);
                }
                if (!ok) { lPass.resize(lOff[ix]); continue; }
                lT[ix] = (uint16_t)min(65534, t); lF[ix] = (uint16_t)min(65534, f);
                if (g_frontCheck) {   // the walk takes the time the simulator's tables give (Sim::pathDir, park rule)
                    g_opolLegs++;
                    if (lT[ix] != Tb.dist[(size_t)cells[i] * N + g] || (lOff[ix] < (int)lPass.size() && lPass.back() != u))
                        g_opolLegBad++;
                }
            }
        lOff[LS] = (int)lPass.size();
        lNear.assign(LN, {});
        vector<pair<int, int>> ds;
        for (int i = 0; i < LN; i++) {
            ds.clear();
            for (int u : lCol) { int v = lT[(size_t)i * S + u]; if (v != UNREACH && v > 0) ds.push_back({v, u}); }
            int K = min((int)ds.size(), 10);
            partial_sort(ds.begin(), ds.begin() + K, ds.end());
            for (int k = 0; k < K; k++) lNear[i].push_back(ds[k].second);
        }
        lStamp.assign(S, 0); bStamp.assign(B, 0); lAvail.assign(S, 0); stampN = 0;
        lBrO.assign(B, 0); lBrNew.assign(B, 0);
    }

    // Patrol p walks the legs to the spots of `seq` from its start cell with fuel f0 on window day 0, until a leg does
    // not fit the day or the tank (HEXA5_OPOLF: after a refill). v = 1e9 brands new to the match + 1e6 brands new to
    // the day + 1e3 servings - steps (waits included); reach = visits walked.
    struct LegVal { double v = 0; int reach = 0, refills = 0; };
    LegVal legWalk(int p, const vector<int>& seq, int f0) {
        int a = P.patrols[p], node = startNode[p], t = 0, f = f0, serv = 0, nb = 0, nm = 0, reach = 0, nr = 0;
        const bool refill = g_opolf >= 0 && !sim.refuelers.empty();
        int st = ++stampN;
        int c0 = P.spotAt[P.pos0[a]];
        if (c0 >= 0) { lStamp[c0] = st; if (lAvail[c0] > 0) bStamp[P.spots[c0].brand] = st; }   // collected at day start
        for (int i = 0; i < (int)seq.size(); i++) {
            int u = seq[i];
            size_t ix = (size_t)node * S + u;
            int lt = lT[ix], lf = lF[ix], w = 0;
            if (lt == UNREACH) break;
            if (lf > f) {
                if (!refill || lf > P.fuelLimit) break;
                w = g_opolf;
            }
            if (t + w + lt > P.steps[0]) break;
            if (lf > f) { f = P.fuelLimit; nr++; }
            t += w + lt; f -= lf;
            for (int k = lOff[ix]; k < lOff[ix + 1]; k++) {
                int q = lPass[k];
                if (lStamp[q] == st) continue;
                lStamp[q] = st;
                if (lAvail[q] <= 0) continue;
                serv++;
                int b = P.spots[q].brand;
                if (bStamp[b] != st) { bStamp[b] = st; if (!lBrO[b]) { nb++; if (lBrNew[b]) nm++; } }
            }
            node = spotNode[u]; reach = i + 1;
        }
        LegVal r; r.v = 1e9 * nm + 1e6 * nb + 1e3 * serv - t; r.reach = reach; r.refills = nr;
        return r;
    }

    // What the patrols other than p1 and p2 collect on window day 0 (their day-0 visits, the spots their legs enter):
    // lAvail = stock left, lBrO = brands they take, lBrNew = brands new to the match that no other part of the plan
    // takes (other patrols on day 0, any patrol on a later window day).
    void legOthers(const Sol& s, int p1, int p2) {
        for (int u = 0; u < S; u++) lAvail[u] = P.spots[u].stock;
        fill(lBrO.begin(), lBrO.end(), 0);
        for (int q = 0; q < NP; q++) {
            if (q == p1 || q == p2) continue;
            int st = ++stampN, node = startNode[q];
            auto take = [&](int u) {
                if (lStamp[u] == st) return;
                lStamp[u] = st;
                if (lAvail[u] > 0) { lAvail[u]--; lBrO[P.spots[u].brand] = 1; }
            };
            int c0 = P.spotAt[P.pos0[P.patrols[q]]];
            if (c0 >= 0) take(c0);
            int mq = dayZeroCount(s, q);
            for (int j = 0; j < mq; j++) {
                int u = canonSp[s.r[q][j]];
                size_t ix = (size_t)node * S + u;
                if (lT[ix] == UNREACH) continue;
                for (int k = lOff[ix]; k < lOff[ix + 1]; k++) take(lPass[k]);
                node = spotNode[u];
            }
        }
        for (int b = 0; b < B; b++) {
            bool later = false;
            for (int k = 1; k < D && !later; k++) later = s.bd[(size_t)k * B + b];
            lBrNew[b] = !P.hist[b] && !lBrO[b] && !later;
        }
    }
    int legFuel0(int p) const {
        int ap = P.patrols[p], f0 = P.fuel0[ap];
        for (int r : sim.refuelers) if (P.pos0[r] == P.pos0[ap]) f0 = P.fuelLimit;   // filled before the first move
        return f0;
    }
    static bool inSeq(const vector<int>& q, int u) { for (int x : q) if (x == u) return true; return false; }
    // cheapest place (leg time) for spot u among positions 0..hi of a sequence that starts at node sn
    int legBestPos(const vector<int>& q, int u, int hi, int sn) const {
        int bj = hi, bd = INT_MAX, un = spotNode[u];
        for (int j = 0; j <= hi; j++) {
            int prev = j == 0 ? sn : spotNode[q[j - 1]];
            int c1 = lT[(size_t)prev * S + u];
            if (c1 == UNREACH) continue;
            int det = c1;
            if (j < (int)q.size()) {
                int c2 = lT[(size_t)un * S + q[j]], c3 = lT[(size_t)prev * S + q[j]];
                if (c2 == UNREACH) continue;
                det += c2 - (c3 == UNREACH ? 0 : c3);
            }
            if (det < bd) { bd = det; bj = j; }
        }
        return bj;
    }
    // a spot to add: near a visit of the walked part (or the start), else any collectable spot
    int legPickNew(const vector<int>& q, int reach, int sn) {
        for (int tries = 0; tries < 8; tries++) {
            int u;
            if (rng.uni() < 0.6) {
                int h = min((int)q.size(), reach + 1);
                int i = (int)rng.below(h + 1);
                const auto& nl = lNear[i == h ? sn : spotNode[q[i]]];
                if (nl.empty()) continue;
                u = nl[rng.below(nl.size())];
            } else u = lCol[rng.below(lCol.size())];
            if (lAvail[u] > 0 && !inSeq(q, u)) return u;
        }
        return -1;
    }
    // One random change of a single sequence (start node sn, `reach` visits walked); false = nothing changed.
    bool legMutate(vector<int>& nx, int reach, int sn) {
        int L = (int)nx.size(), hi = min(L, reach + 1);   // the walked visits and the first one not walked
        double u = rng.uni();
        bool ok = false;
        if (u < 0.30 || L == 0) {                            // insert
            int v = legPickNew(nx, reach, sn);
            if (v >= 0) {
                int j = rng.uni() < 0.75 ? legBestPos(nx, v, hi, sn) : (int)rng.below(hi + 1);
                nx.insert(nx.begin() + j, v); ok = true;
            }
        } else if (u < 0.45) {                               // remove
            nx.erase(nx.begin() + rng.below(hi)); ok = true;
        } else if (u < 0.60) {                               // relocate
            int i = (int)rng.below(hi), v = nx[i];
            nx.erase(nx.begin() + i);
            int h2 = min((int)nx.size(), hi);
            int j = rng.uni() < 0.75 ? legBestPos(nx, v, h2, sn) : (int)rng.below(h2 + 1);
            if (j != i) { nx.insert(nx.begin() + j, v); ok = true; }
        } else if (u < 0.70) {                               // replace (half of the time by a spot of the same brand)
            int i = (int)rng.below(hi), v = -1;
            if (rng.uni() < 0.5) {
                int b = P.spots[nx[i]].brand;
                for (int tries = 0; tries < 8 && v < 0; tries++) {
                    int w = lCol[rng.below(lCol.size())];
                    if (P.spots[w].brand == b && lAvail[w] > 0 && !inSeq(nx, w)) v = w;
                }
            } else v = legPickNew(nx, reach, sn);
            if (v >= 0) { nx[i] = v; ok = true; }
        } else if (u < 0.80) {                               // swap
            int i = (int)rng.below(hi), j = (int)rng.below(hi);
            if (i != j) { swap(nx[i], nx[j]); ok = true; }
        } else if (u < 0.90) {                               // 2-opt
            int i = (int)rng.below(hi), j = (int)rng.below(hi);
            if (i > j) swap(i, j);
            if (j > i) { reverse(nx.begin() + i, nx.begin() + j + 1); ok = true; }
        } else {                                             // or-opt: 1-3 visits elsewhere, reversed half of the time
            int len = 1 + (int)rng.below(3);
            if (hi > len) {
                int i = (int)rng.below(hi - len + 1);
                vector<int> seg(nx.begin() + i, nx.begin() + i + len);
                if (rng.uni() < 0.5) reverse(seg.begin(), seg.end());
                nx.erase(nx.begin() + i, nx.begin() + i + len);
                int h2 = min((int)nx.size(), hi);
                int j = (int)rng.below(h2 + 1);
                nx.insert(nx.begin() + j, seg.begin(), seg.end()); ok = j != i || len > 1;
            }
        }
        return ok;
    }

    // Re-plan the day-0 visits of one patrol with the leg model (simulated annealing from the current order).
    bool opol(Sol& s) {
        if (NP == 0 || S == 0 || s.bd.size() != (size_t)D * B) return false;
        if (legTb != T->day[0].get()) buildLegs();
        if (lCol.empty()) return false;
        int p = (int)rng.below(NP);
        if ((size_t)p < s.pm.size() && s.pm[p]) return false;   // a path mode on day 0: other paths than the legs
        const int m = dayZeroCount(s, p);
        legOthers(s, p, -1);
        const int f0 = legFuel0(p);
        vector<int> cur(m);
        for (int i = 0; i < m; i++) cur[i] = canonSp[s.r[p][i]];
        const LegVal e0 = legWalk(p, cur, f0);
        if (e0.reach < m) { g_opolSkip++; return false; }   // the simulation walks other legs than the model
        g_opolCalls++;
        if (e0.refills > 0) g_opolRefill++;
        LegVal ec = e0, eb = e0;
        vector<int> best = cur, nx;
        const int its = g_opolIt;
        const double T0 = 1500, T1 = 10, cool = pow(T1 / T0, 1.0 / max(1, its));
        double temp = T0;
        for (int it = 0; it < its; it++, temp *= cool) {
            nx = cur;
            if (!legMutate(nx, ec.reach, startNode[p])) continue;
            LegVal e = legWalk(p, nx, f0);
            double d = e.v - ec.v;
            if (d >= 0 || rng.uni() < exp(d / temp)) {
                if ((int)nx.size() > e.reach + 4) nx.resize(e.reach + 4);   // visits after a leg that does not fit: inert
                cur.swap(nx); ec = e;
                if (ec.v > eb.v + 1e-9) { best = cur; eb = ec; }
            }
        }
        if (eb.v <= e0.v + 1e-9) return false;
        g_opolBetter++;
        vector<int> nr(best.begin(), best.begin() + eb.reach);   // the walked visits, then the later ones as they were
        for (int j = m; j < (int)s.r[p].size(); j++) nr.push_back(s.r[p][j]);
        s.r[p].swap(nr);
        return true;
    }

    // Patrols p and q walk their sequences A and Bq on window day 0 (as legWalk); a spot both enter counts up to the
    // stock the other patrols leave. v as legWalk, with the steps of both; ra, rb = visits walked.
    struct LegVal2 { double v = 0; int ra = 0, rb = 0; };
    vector<int> cStamp, cCnt, cTouch;
    LegVal2 legWalk2(int p, const vector<int>& A, int fa, int q, const vector<int>& Bq, int fb) {
        if ((int)cStamp.size() != S) { cStamp.assign(S, 0); cCnt.assign(S, 0); }
        int st = ++stampN, tsum = 0;
        cTouch.clear();
        auto add = [&](int u) {
            if (cStamp[u] != st) { cStamp[u] = st; cCnt[u] = 0; cTouch.push_back(u); }
            cCnt[u]++;
        };
        auto walk = [&](int pp, const vector<int>& seq, int f) {
            int ps = ++stampN, node = startNode[pp], t = 0, reach = 0;
            int c0 = P.spotAt[P.pos0[P.patrols[pp]]];
            if (c0 >= 0) { lStamp[c0] = ps; add(c0); }   // collected at day start
            for (int i = 0; i < (int)seq.size(); i++) {
                int u = seq[i];
                size_t ix = (size_t)node * S + u;
                int lt = lT[ix];
                if (lt == UNREACH || t + lt > P.steps[0] || (int)lF[ix] > f) break;
                t += lt; f -= lF[ix];
                for (int k = lOff[ix]; k < lOff[ix + 1]; k++) {
                    int x = lPass[k];
                    if (lStamp[x] == ps) continue;
                    lStamp[x] = ps; add(x);
                }
                node = spotNode[u]; reach = i + 1;
            }
            tsum += t;
            return reach;
        };
        LegVal2 r;
        r.ra = walk(p, A, fa); r.rb = walk(q, Bq, fb);
        int serv = 0, nb = 0, nm = 0, bst = ++stampN;
        for (int u : cTouch) {
            int got = min(cCnt[u], max(0, lAvail[u]));
            if (got <= 0) continue;
            serv += got;
            int b = P.spots[u].brand;
            if (bStamp[b] != bst) { bStamp[b] = bst; if (!lBrO[b]) { nb++; if (lBrNew[b]) nm++; } }
        }
        r.v = 1e9 * nm + 1e6 * nb + 1e3 * serv - tsum;
        return r;
    }

    // HEXA5_OPOLX: re-plan the day-0 visits of two patrols together with the leg model: the moves of one sequence
    // (legMutate), a visit moved to the other patrol, two visits swapped between them, or their day-0 tails exchanged
    // (ALPHA's moves between patrols).
    bool opolx(Sol& s) {
        if (NP < 2 || S == 0 || s.bd.size() != (size_t)D * B) return false;
        if (legTb != T->day[0].get()) buildLegs();
        if (lCol.empty()) return false;
        int p = (int)rng.below(NP), q = (int)rng.below(NP - 1);
        if (q >= p) q++;
        if (((size_t)p < s.pm.size() && s.pm[p]) || ((size_t)q < s.pm.size() && s.pm[q])) return false;
        const int mp = dayZeroCount(s, p), mq = dayZeroCount(s, q);
        legOthers(s, p, q);
        const int fa = legFuel0(p), fb = legFuel0(q), sa = startNode[p], sb = startNode[q];
        vector<int> A(mp), Bq(mq);
        for (int i = 0; i < mp; i++) A[i] = canonSp[s.r[p][i]];
        for (int i = 0; i < mq; i++) Bq[i] = canonSp[s.r[q][i]];
        const LegVal2 e0 = legWalk2(p, A, fa, q, Bq, fb);
        if (e0.ra < mp || e0.rb < mq) { g_opolxSkip++; return false; }
        g_opolxCalls++;
        LegVal2 ec = e0, eb = e0;
        vector<int> bA = A, bB = Bq, nA, nB;
        const int its = g_opolIt;
        const double T0 = 1500, T1 = 10, cool = pow(T1 / T0, 1.0 / max(1, its));
        double temp = T0;
        for (int it = 0; it < its; it++, temp *= cool) {
            nA = A; nB = Bq;
            bool first = rng.uni() < 0.5;
            vector<int>& X = first ? nA : nB;
            vector<int>& Y = first ? nB : nA;
            int rx = first ? ec.ra : ec.rb, ry = first ? ec.rb : ec.ra, sx = first ? sa : sb, sy = first ? sb : sa;
            int hx = min((int)X.size(), rx + 1), hy = min((int)Y.size(), ry + 1);
            double u = rng.uni();
            bool ok = false;
            if (u < 0.5) ok = legMutate(X, rx, sx);
            else if (u < 0.7) {                                  // move a visit to the other patrol
                if (hx > 0) {
                    int i = (int)rng.below(hx), v = X[i];
                    X.erase(X.begin() + i); ok = true;
                    if (!inSeq(Y, v)) {
                        int j = rng.uni() < 0.75 ? legBestPos(Y, v, hy, sy) : (int)rng.below(hy + 1);
                        Y.insert(Y.begin() + j, v);
                    }
                }
            } else if (u < 0.85) {                               // swap two visits between the patrols
                if (hx > 0 && hy > 0) {
                    int i = (int)rng.below(hx), j = (int)rng.below(hy);
                    if (X[i] != Y[j] && !inSeq(Y, X[i]) && !inSeq(X, Y[j])) { swap(X[i], Y[j]); ok = true; }
                }
            } else {                                             // exchange the tails
                int c1 = (int)rng.below(hx + 1), c2 = (int)rng.below(hy + 1);
                if (c1 < (int)X.size() || c2 < (int)Y.size()) {
                    vector<int> t1(X.begin() + c1, X.end()), t2(Y.begin() + c2, Y.end());
                    X.resize(c1); Y.resize(c2);
                    X.insert(X.end(), t2.begin(), t2.end()); Y.insert(Y.end(), t1.begin(), t1.end());
                    ok = true;
                }
            }
            if (!ok) continue;
            LegVal2 e = legWalk2(p, nA, fa, q, nB, fb);
            double d = e.v - ec.v;
            if (d >= 0 || rng.uni() < exp(d / temp)) {
                if ((int)nA.size() > e.ra + 4) nA.resize(e.ra + 4);
                if ((int)nB.size() > e.rb + 4) nB.resize(e.rb + 4);
                A.swap(nA); Bq.swap(nB); ec = e;
                if (ec.v > eb.v + 1e-9) { bA = A; bB = Bq; eb = ec; }
            }
        }
        if (eb.v <= e0.v + 1e-9) return false;
        g_opolxBetter++;
        vector<int> na(bA.begin(), bA.begin() + eb.ra), nb(bB.begin(), bB.begin() + eb.rb);
        for (int j = mp; j < (int)s.r[p].size(); j++) na.push_back(s.r[p][j]);
        for (int j = mq; j < (int)s.r[q].size(); j++) nb.push_back(s.r[q][j]);
        s.r[p].swap(na); s.r[q].swap(nb);
        return true;
    }

    // number of window-day-0 visits at the head of patrol p's route
    int dayZeroCount(const Sol& s, int p) const {
        const auto& rt = s.r[p];
        int m = 0;
        while (m < (int)rt.size() && m < (int)s.eday[p].size() && s.eday[p][m] == 0) m++;
        return m;
    }

    // HEXA5_DE: change the stops of one refueler on one window day (day 0 half of the time): another spot for a stop
    // (one of the 8 nearest to it, or a spot some patrol visits that day), its leave step shifted by 1-10, a new stop
    // after it that takes the second half of its time, the stop deleted (not the day's last), or two stops swapped
    bool deMove(Sol& s) {
        const auto& RF = sim.refuelers;
        if (RF.empty() || S == 0 || NP == 0) return false;
        if (s.dsp.size() != (size_t)D * P.n * DE_K) return false;
        int k = rng.uni() < 0.5 ? 0 : (int)rng.below(D);
        int r = RF[rng.below(RF.size())];
        size_t b = ((size_t)k * P.n + r) * DE_K;
        vector<int> sp, lv;
        for (int e = 0; e < DE_K; e++) if (s.dsp[b + e] >= 0) { sp.push_back(s.dsp[b + e]); lv.push_back(s.dleave[b + e]); }
        auto visited = [&]() -> int {
            for (int t = 0; t < 8; t++) {
                int p = (int)rng.below(NP);
                if (s.r[p].empty()) continue;
                int j = (int)rng.below(s.r[p].size());
                if (j < (int)s.eday[p].size() && s.eday[p][j] == k) return s.r[p][j];
            }
            return (int)rng.below(S);
        };
        auto other = [&](int x) {
            return rng.uni() < 0.5 && !deNear[x].empty() ? deNear[x][rng.below(deNear[x].size())] : visited();
        };
        int steps = P.steps[k], m = (int)sp.size();
        if (m == 0) { sp.push_back(visited()); lv.push_back(steps); }
        else {
            int e = (int)rng.below(m);
            double u = rng.uni();
            if (u < 0.35) sp[e] = other(sp[e]);
            else if (u < 0.6) {
                int dl = 1 + (int)rng.below(10);
                lv[e] = max(0, min(steps, lv[e] + (rng.uni() < 0.5 ? -dl : dl)));
            } else if (u < 0.8) {
                if (m >= DE_K) return false;
                int lo = e > 0 ? lv[e - 1] : 0, hi = lv[e];
                int mid = lo + (hi - lo) / 2;
                lv[e] = mid;
                sp.insert(sp.begin() + e + 1, other(sp[e])); lv.insert(lv.begin() + e + 1, hi);
            } else if (u < 0.9) {
                if (m < 2) return false;
                sp.erase(sp.begin() + e); lv.erase(lv.begin() + e);
            } else {
                if (m < 2) return false;
                int f = (int)rng.below(m - 1); if (f >= e) f++;
                swap(sp[e], sp[f]);
            }
        }
        for (int e = 0; e < DE_K; e++) {
            bool h = e < (int)sp.size();
            s.dsp[b + e] = (int16_t)(h ? sp[e] : -1); s.dleave[b + e] = (int16_t)(h ? lv[e] : 0);
        }
        return true;
    }

    // Change one refuel appointment (HEXA5_RDV): a refueler's e-th service of a day (e at most one past the services
    // it started in the current plan) goes to a random patrol with a random meeting mode, or back to the reactive
    // rule. Day 0 (the day that is submitted) is picked half of the time.
    bool rdvMove(Sol& s) {
        if (g_de > 0) return false;   // HEXA5_DE: no appointments (the refuelers follow their stops)
        if (g_klazy > 0) return false;   // HEXA5_KLAZY: no appointments (the refuelers follow the rule)
        const auto& R = sim.refuelers;
        if (R.empty() || NP == 0) return false;
        size_t G = (size_t)D * P.n * RDV_K;
        if (s.apt.size() != G) { s.apt.resize(G, -1); s.amode.resize(G, 0); }
        int k = rng.uni() < 0.5 ? 0 : (int)rng.below(D);
        int r = R[rng.below(R.size())];
        int used = s.aUsed.size() == (size_t)D * P.n ? s.aUsed[(size_t)k * P.n + r] : 0;
        int e = (int)rng.below(min(RDV_K, used + 1));
        size_t ix = ((size_t)k * P.n + r) * RDV_K + e;
        if (s.apt[ix] >= 0 && rng.uni() < 0.2) s.apt[ix] = -1;
        else { s.apt[ix] = (int8_t)rng.below(NP); s.amode[ix] = (uint8_t)rng.below(g_rdvModes); }
        return true;
    }

    // HEXA5_RORD: appointment e of refueler r on window day k, through apt (e < RDV_K) or apt2
    inline int8_t& ordP(Sol& s, int k, int r, int e) {
        return e < RDV_K ? s.apt[((size_t)k * P.n + r) * RDV_K + e] : s.apt2[((size_t)k * P.n + r) * RORD_X + e - RDV_K];
    }
    inline uint8_t& ordM(Sol& s, int k, int r, int e) {
        return e < RDV_K ? s.amode[((size_t)k * P.n + r) * RDV_K + e]
                         : s.amode2[((size_t)k * P.n + r) * RORD_X + e - RDV_K];
    }
    // HEXA5_RORD: one move on the refuel order of a plan (routes untouched). Positions up to one past the services
    // the refueler started in the plan's last run. Half of the moves give the first dry patrol the service its
    // refueler starts next (or the one before) when the plan has one; the others set, swap, delete or insert one
    // service on window day 0 half of the time.
    bool ordMove(Sol& s) {
        const auto& R = sim.refuelers;
        if (R.empty() || NP == 0) return false;
        const int KT = RDV_K + RORD_X;
        auto usedOf = [&](int k, int r) {
            return s.aUsed.size() == (size_t)D * P.n ? (int)s.aUsed[(size_t)k * P.n + r] : 0;
        };
        if (s.dryP >= 0 && s.dryK >= 0 && s.dryK < D && (int)s.dryCnt.size() == P.n && rng.uni() < 0.5) {
            int r = R[rng.below(R.size())];
            int e = min(KT - 1, (int)s.dryCnt[r] - (rng.uni() < 0.3 && s.dryCnt[r] > 0 ? 1 : 0));
            int8_t& p = ordP(s, s.dryK, r, e);
            uint8_t& m = ordM(s, s.dryK, r, e);
            int nm = (int)rng.below(g_rdvModes);
            if (p == s.dryP && m == nm) return false;
            p = (int8_t)s.dryP; m = (uint8_t)nm;
            return true;
        }
        int k = rng.uni() < 0.5 ? 0 : (int)rng.below(D);
        int r = R[rng.below(R.size())];
        int L = min(KT, usedOf(k, r) + 1);
        double u = rng.uni();
        if (u < 0.5 || L < 2) {   // set one service
            int e = (int)rng.below(L);
            int8_t& p = ordP(s, k, r, e);
            if (p >= 0 && rng.uni() < 0.15) p = -1;
            else { p = (int8_t)rng.below(NP); ordM(s, k, r, e) = (uint8_t)rng.below(g_rdvModes); }
            return true;
        }
        int e1 = (int)rng.below(L), e2 = (int)rng.below(L - 1);
        if (e2 >= e1) e2++;
        if (u < 0.7) {   // swap two services
            swap(ordP(s, k, r, e1), ordP(s, k, r, e2)); swap(ordM(s, k, r, e1), ordM(s, k, r, e2));
            return true;
        }
        if (u < 0.85) {   // delete service e1, the later ones move up
            for (int e = e1; e + 1 < KT; e++) { ordP(s, k, r, e) = ordP(s, k, r, e + 1); ordM(s, k, r, e) = ordM(s, k, r, e + 1); }
            ordP(s, k, r, KT - 1) = -1; ordM(s, k, r, KT - 1) = 0;
            return true;
        }
        for (int e = KT - 1; e > e1; e--) { ordP(s, k, r, e) = ordP(s, k, r, e - 1); ordM(s, k, r, e) = ordM(s, k, r, e - 1); }
        ordP(s, k, r, e1) = (int8_t)rng.below(NP); ordM(s, k, r, e1) = (uint8_t)rng.below(g_rdvModes);   // insert
        return true;
    }
    // HEXA5_RORD: search the refuel order of the evaluated plan s with its routes fixed (g_rordN simulations); s
    // becomes the best order found (never a lower score). True when the score went up.
    bool rord(Sol& s, int N = -1) {
        if (sim.refuelers.empty() || NP == 0) return false;
        if (g_rordAlg == 1 && N < 0) return rordBA(s, g_rordN1);
        if (N < 0) N = g_rordN;
        size_t G = (size_t)D * P.n * RDV_K, G2 = (size_t)D * P.n * RORD_X;
        if (s.apt.size() != G) { s.apt.resize(G, -1); s.amode.resize(G, 0); }
        if (s.apt2.size() != G2) { s.apt2.resize(G2, -1); s.amode2.resize(G2, 0); }
        const double s0 = s.score;
        for (int t = 0; t < N; t++) {
            Sol c = s;
            if (!ordMove(c)) continue;
            eval(c);
            g_rordSims++;
            if (c.score >= s.score) s = move(c);
        }
        return s.score > s0 + 1e-9;
    }

    // HEXA5_RORDALG=1: the refuel order search as a beam, then an ALNS, within N simulations. An option at one
    // service is 0 (the reactive rule) or 1 + patrol * modes + mode.
    inline int optOf(Sol& s, int k, int r, int e) {
        int p = ordP(s, k, r, e);
        return p < 0 ? 0 : 1 + p * g_rdvModes + ordM(s, k, r, e);
    }
    inline void setOpt(Sol& s, int k, int r, int e, int o) {
        if (o == 0) { ordP(s, k, r, e) = -1; ordM(s, k, r, e) = 0; return; }
        ordP(s, k, r, e) = (int8_t)((o - 1) / g_rdvModes); ordM(s, k, r, e) = (uint8_t)((o - 1) % g_rdvModes);
    }
    inline int usedAt(const Sol& s, int k, int r) const {
        return s.aUsed.size() == (size_t)D * P.n ? (int)s.aUsed[(size_t)k * P.n + r] : 0;
    }
    // Beam (HEXA5_RORDB plans) over window day 0, each refueler in turn: its order is built service by service from
    // the reactive rule, every option tried at the next service a plan reaches (the later ones reactive), the best
    // plans kept. Then an ALNS on every window day: remove 1-3 services (a run of them, scattered ones, or the ones
    // around the first dry patrol), put them back (greedy: the best option at each in turn; or random options),
    // late acceptance, operator weights by success. s becomes the best plan seen (never a lower score).
    bool rordBA(Sol& s, int N) {
        const auto& R = sim.refuelers;
        size_t G = (size_t)D * P.n * RDV_K, G2 = (size_t)D * P.n * RORD_X;
        if (s.apt.size() != G) { s.apt.resize(G, -1); s.amode.resize(G, 0); }
        if (s.apt2.size() != G2) { s.apt2.resize(G2, -1); s.amode2.resize(G2, 0); }
        const int KT = RDV_K + RORD_X, NO = 1 + NP * g_rdvModes, W = max(1, g_rordB);
        const double s0 = s.score;
        int sims = 0;
        auto ev = [&](Sol& x) { eval(x); sims++; g_rordSims++; };
        Sol best = s;
        // beam: at most 70% of the simulations
        const int beamCap = (int)(0.7 * N);
        for (int r : R) {
            if (sims >= beamCap) break;
            Sol z = best;
            for (int e = 0; e < KT; e++) setOpt(z, 0, r, e, 0);
            ev(z);
            if (z.score > best.score) best = z;
            vector<Sol> beam{z};
            for (int e = 0; e < KT && sims < beamCap; e++) {
                vector<Sol> nxt; bool grew = false;
                for (auto& b : beam) {
                    if (e > usedAt(b, 0, r)) { nxt.push_back(b); continue; }   // the refueler never gets there
                    grew = true;
                    nxt.push_back(b);   // option 0: reactive, as built
                    for (int o = 1; o < NO && sims < beamCap; o++) {
                        Sol c = b; setOpt(c, 0, r, e, o); ev(c);
                        nxt.push_back(move(c));
                    }
                }
                if (!grew) break;
                sort(nxt.begin(), nxt.end(), [](const Sol& x, const Sol& y) { return x.score > y.score; });
                beam.clear();
                for (auto& c : nxt) {
                    if ((int)beam.size() >= W) break;
                    if (!beam.empty() && fabs(beam.back().score - c.score) < 1e-9) continue;   // same outcome
                    beam.push_back(move(c));
                }
                if (beam[0].score > best.score) best = beam[0];
            }
        }
        // ALNS
        Sol cur = best;
        const int LA = 30;
        vector<double> lah(LA, cur.score);
        double wd[3] = {1, 1, 1}, wr[2] = {1, 1};
        auto roulette = [&](const double* w, int m) {
            double t = 0; for (int i = 0; i < m; i++) t += w[i];
            double u = rng.uni() * t;
            for (int i = 0; i < m; i++) { if (u < w[i]) return i; u -= w[i]; }
            return m - 1;
        };
        for (int it = 0; sims < N; it++) {
            int k = rng.uni() < 0.5 ? 0 : (int)rng.below(D);
            int r = R[rng.below(R.size())];
            int L = min(KT, usedAt(cur, k, r) + 1);
            int od = roulette(wd, 3), orr = roulette(wr, 2);
            vector<int> pos;
            int q = 1 + (int)rng.below(3);
            if (od == 2 && cur.dryK >= 0 && cur.dryK < D && (int)cur.dryCnt.size() == P.n) {
                k = cur.dryK;
                int e0 = max(0, (int)cur.dryCnt[r] - 1);
                for (int e = e0; e < min(KT, e0 + 2); e++) pos.push_back(e);
            } else if (od == 1) {
                for (int j = 0; j < q; j++) {
                    int e = (int)rng.below(L);
                    if (find(pos.begin(), pos.end(), e) == pos.end()) pos.push_back(e);
                }
                sort(pos.begin(), pos.end());
            } else {
                int e0 = (int)rng.below(L);
                for (int e = e0; e < min(KT, e0 + q); e++) pos.push_back(e);
            }
            Sol c = cur;
            for (int e : pos) setOpt(c, k, r, e, 0);
            bool fresh = false;   // c evaluated since its order changed
            if (orr == 0) {   // greedy: the best option at each removed service in turn
                for (int e : pos) {
                    if (sims >= N) break;
                    Sol top; bool have = false;
                    for (int o = 0; o < NO && sims < N; o++) {
                        Sol x = c; setOpt(x, k, r, e, o); ev(x);
                        if (!have || x.score > top.score) { top = move(x); have = true; }
                    }
                    if (have) { c = move(top); fresh = true; }
                }
            } else {
                for (int e : pos) setOpt(c, k, r, e, (int)rng.below(NO));
                ev(c); fresh = true;
            }
            if (!fresh) break;   // the budget ran out before c was evaluated
            double rew = 0;
            int v = it % LA;
            if (c.score > best.score + 1e-9) { best = c; rew = 3; }
            if (c.score >= cur.score || c.score >= lah[v]) { if (rew == 0) rew = c.score > cur.score + 1e-9 ? 2 : 1; cur = move(c); }
            lah[v] = cur.score;
            wd[od] = 0.8 * wd[od] + 0.2 * rew + 0.05;
            wr[orr] = 0.8 * wr[orr] + 0.2 * rew + 0.05;
        }
        if (best.score > s.score) s = move(best);
        return s.score > s0 + 1e-9;
    }

    // HEXA5_WAYP: put a waypoint into one patrol's route (after its window-day-0 visits half of the time, else at a
    // random place in or just past the reached part), or take one out (always when it has HEXA5_WAYPK of them)
    bool wayMove(Sol& s) {
        int W = P.S - P.S0;
        if (P.S0 < 0 || W <= 0 || NP == 0) return false;
        int p = (int)rng.below(NP);
        auto& rt = s.r[p];
        vector<int> have;
        for (int j = 0; j < (int)rt.size(); j++) if (rt[j] >= P.S0) have.push_back(j);
        if ((int)have.size() >= g_waypK || (!have.empty() && rng.uni() < 0.25)) {
            rt.erase(rt.begin() + have[rng.below(have.size())]);
            return true;
        }
        int lim = min((int)rt.size(), s.reach[p] + 1);
        int j = rng.uni() < 0.5 ? dayZeroCount(s, p) : (int)rng.below(lim + 1);
        j = max(0, min(j, (int)rt.size()));
        rt.insert(rt.begin() + j, P.S0 + (int)rng.below(W));
        return true;
    }

    // HEXA5_FRONT: send one patrol towards a spot of a brand the match has not taken (its unreached visits go).
    bool frontMove(Sol& s) {
        if (NP == 0 || S == 0) return false;
        int first = (int)rng.below(S);
        for (int i = 0; i < S; i++) {
            int sp = (first + i) % S;
            int b = P.spots[sp].brand;
            if (P.spots[sp].stock <= 0 || P.hist[b]) continue;
            bool got = false;
            for (int k = 0; k < D && !got; k++) got = s.bd.size() == (size_t)D * B && s.bd[(size_t)k * B + b];
            if (got) continue;
            int p = (int)rng.below(NP), reached = min((int)s.r[p].size(), s.reach[p]);
            if (reached < (int)s.r[p].size() && s.r[p][reached] == sp) continue;
            s.r[p].resize(reached);
            s.r[p].push_back(sp);
            return true;
        }
        return false;
    }

    // Change the path mode (HEXA5_PATH) of one patrol on one window day (day 0 half of the time) to another mode.
    bool pathMove(Sol& s) {
        if (NP == 0 || g_pathModes < 2) return false;
        int k = rng.uni() < 0.5 ? 0 : (int)rng.below(D);
        if (T->day[k]->ecoNxt.empty()) return false;
        size_t G = (size_t)D * NP;
        if (s.pm.size() != G) s.pm.resize(G, 0);
        uint8_t& m = s.pm[(size_t)k * NP + rng.below(NP)];
        m = (uint8_t)((m + 1 + rng.below(g_pathModes - 1)) % g_pathModes);
        return true;
    }

    // Large destroy + repair of a solution (escape from a local optimum).
    void kick(Sol& s) {
        int tot = 0;
        for (int p = 0; p < NP; p++) tot += (int)s.r[p].size();
        vector<int> removed;
        destroy(s, removed, max(3, (int)(g_kick * tot)));
        repair(s, removed);
    }

    Sol loop(Shared& G, Sol cur, double tEnd) {
        double tStart = now_s();
        const double target = windowTarget(P);
        // HEXA5_RORD: score margin below the thread's best, and the time this thread spent on refuel orders
        const double rordMargin = g_rordM * 1e3 * (P.dayW.empty() ? 1 : P.dayW[0]) + 100.0; double rordT = 0;
        eval(cur);
        if (cur.atBound) G.hit = true;
        bool fsel = g_finalSel && P.endsGame && P.mode == 0;
        if (fsel) G.offerM(cur);
        Sol best = cur; G.offer(best);
        const int L = 300;
        vector<double> lah(L, cur.score);
        ll lastImp = 0;
        for (ll it = 0;; it++) {
            if (now_s() > tEnd) break;
            if (g_early > 0 && (it & 15) == 0 && (G.score.load() >= target - 1e-6 || G.hit.load())) break;
            Sol cand = cur;
            vector<int> removed;
            if (sim.front && cand.c1 < B && g_frontMove > 0 && rng.uni() < g_frontMove && frontMove(cand)) eval(cand);
            else if (g_de > 0 && !sim.refuelers.empty() && rng.uni() < g_dep && deMove(cand)) eval(cand);   // HEXA5_DE
            else if (g_rdv > 0 && rng.uni() < g_rdv && rdvMove(cand)) eval(cand);   // appointments only
            else if (g_wayp > 0 && rng.uni() < g_wayp && wayMove(cand)) eval(cand);   // HEXA5_WAYP
            else if (g_path > 0 && rng.uni() < g_path && pathMove(cand)) eval(cand);   // path modes only
            else {
                double u0 = rng.uni();
                bool done = false, viaOpol = false, viaOpolx = false;
                const double uo = g_polish + g_2opt + g_orient;
                if (g_polish > 0 && u0 < g_polish) done = polish(cand);
                else if (g_2opt > 0 && u0 < g_polish + g_2opt) done = twoOpt(cand);
                else if (g_orient > 0 && u0 < uo) done = orient(cand);
                else if (g_opol > 0 && u0 < uo + g_opol) done = viaOpol = opol(cand);
                else if (g_opolx > 0 && u0 < uo + g_opol + g_opolx) done = viaOpolx = opolx(cand);
                if (!done) destroy(cand, removed);
                repair(cand, removed);
                if (viaOpol && cand.score > cur.score + 1e-9) g_opolWin++;
                if (viaOpolx && cand.score > cur.score + 1e-9) g_opolxWin++;
            }
            // HEXA5_RORD: a dry candidate near the thread's best gets its refuel order searched (routes fixed)
            if (g_rord > 0 && cand.dry > 0 && cand.score >= best.score - rordMargin
                && rordT < g_rord * (now_s() - tStart)) {
                double t0 = now_s(), before = cand.score;
                g_rordCalls++;
                if (rord(cand)) {
                    g_rordBetter++;
                    if (cand.score > best.score + 1e-9 && before <= best.score + 1e-9) g_rordWin++;
                }
                double dt = now_s() - t0;
                rordT += dt; g_rordUs += (long long)(dt * 1e6);
            }
            if (cand.atBound) G.hit = true;
            if (fsel) G.offerM(cand);
            int v = (int)(it % L);
            bool acc;
            if (g_accept == 1) {
                double frac = min(1.0, max(0.0, (now_s() - tStart) / max(1e-6, tEnd - tStart)));
                double temp = g_t0sa * pow(g_t1sa / g_t0sa, frac);
                acc = cand.score >= cur.score || rng.uni() < exp((cand.score - cur.score) / temp);
            } else acc = cand.score >= cur.score || cand.score >= lah[v];
            if (acc) cur = move(cand);
            lah[v] = cur.score;
            if (cur.score > best.score) { best = cur; G.offer(best); lastImp = it; }
            if (g_sync) {
                if ((it & 31) == 31 && G.score.load() > cur.score + 1e-9 && rng.uni() < 0.15) cur = G.get();
            } else if (it - lastImp >= g_stall) {
                // stalled: half the time continue from the global best, otherwise kick our own best
                lastImp = it;
                if (G.score.load() > best.score + 1e-9 && rng.uni() < 0.5) cur = G.get();
                else { cur = best; kick(cur); }
                fill(lah.begin(), lah.end(), cur.score);
            }
            G.iters.fetch_add(1, memory_order_relaxed);
        }
        G.offer(best);
        return best;
    }
};

// ---------------------------------------------------------------- driver
// Rebuild the path tables of days >= 1 from the traffic of `best`, but keep the
// rebuilt tables only if `best` does not score lower with them. Repeats while
// the rebuild helps (the traffic changes with the paths).
static void guardedRefresh(const Problem& P, Tables& T, Sol& best, int nth, bool verbose, const char* tag) {
    { Sim sim(P, &T); sim.run(best); }
    for (int rep = 0; rep < 3; rep++) {
        Sim sim(P, &T); Sol b = best; sim.run(b);
        Tables T2 = refreshTables(P, T, sim.stDay, nth);
        Sol b2 = best; Sim sim2(P, &T2); sim2.run(b2);
        bool take = b2.score > best.score + 1e-9;
        if (verbose) fprintf(stderr, "refresh %s %.3f now %.4f rebuilt %.4f %s\n", tag, now_s(), best.score, b2.score,
                             take ? "taken" : "kept");
        if (!take) break;
        T = move(T2); best = b2;
    }
}

// The day-i+1 searches of HEXA5_ROLL: the window search decides after its first epoch whether they run (on risk),
// keeps their time free and hands over its leading plans.
struct RollCtl {
    double reserve = 0;        // seconds kept for the day-i+1 searches when they run
    bool decided = false, fire = false;
    vector<Sol> pool;          // the threads' best plans and the global best (filled when they run)
};

// Risk that today's plan decides tomorrow's brands: the window's plan misses a brand on one of its days
// (HEXA5_ROLLRISK=2: or a coming day is shorter than today; 0: always).
static bool rollRisk(const Problem& P, const Sol& g) {
    if (g_rollRisk <= 0) return true;
    for (int k = 0; k < (int)g.bDay.size(); k++) if (g.bDay[k] < P.B) return true;
    if (g_rollRisk < 2) return false;
    if (P.D > 1 && P.steps[1] < P.steps[0]) return true;
    return P.nextSteps > 0 && P.nextSteps < P.steps[0];
}

static void printResult(const Problem& P, const Tables& T, Sol& s);

// HEXA5_ANYTIME: the plan so far as a full RESULT block
static void checkpoint(const Problem& P, const Tables& T, const Sol& s) {
    if (!g_anytime) return;
    Sol c = s; printResult(P, T, c);
}

// `verbose`: the top-level search of this call (its plans may be printed as checkpoints)
static Sol solveWindow(const Problem& P, Tables& T, double tEnd, int nth, uint64_t seed, bool verbose,
                       const Sol* pre0 = nullptr, RollCtl* rc = nullptr, const Sol* start = nullptr) {
    int NP = (int)P.patrols.size();
    Sol best;
    if (NP == 0) { best.r.clear(); Sim sim(P, &T); sim.run(best); return best; }
    const double target = windowTarget(P);
    Prefix pre; Sol preSol;
    if (pre0) {
        preSol = *pre0;
        for (int p = 0; p < NP; p++) preSol.r[p].resize(min(preSol.r[p].size(), (size_t)max(0, pre0->reach[p])));
        Sim sim(P, &T); sim.run(preSol);
        pre.r = preSol.r; pre.pos.resize(NP); pre.bd.assign(P.B, 0);
        for (int p = 0; p < NP; p++) pre.pos[p] = sim.pos[P.patrols[p]];
        for (int b = 0; b < P.B; b++) pre.bd[b] = preSol.bd[b];
        if (verbose) fprintf(stderr, "prefix score %.4f day0 servings %d\n", preSol.score, preSol.sDay[0]);
    }
    // initial plans
    double tInit = now_s() + min(g_initFrac * (tEnd - now_s()), g_initCap);
    vector<Sol> own(nth);
    {
        atomic<bool> atBound(false);   // some thread's plan reached the window's upper bound (HEXA5_EARLY)
        vector<thread> th;
        for (int i = 0; i < nth; i++) th.emplace_back([&, i]() {
            Rng rng(seed * 1000003ULL + i * 7919ULL + 17);
            Sim sim(P, &T);
            Sol bi; bool have = false;
            for (int rep = 0; rep < 1000; rep++) {
                int width = 8 + rng.below(56);
                double noise = (i == 0 && rep == 0) ? 0.0 : 0.3 + rng.uni();
                Sol s = beamInit(P, T, rng, width, 2 + rng.below(3), noise, pre0 ? &pre : nullptr);
                // every patrol on one path mode, the modes in turn over the repetitions (rep 0: fastest)
                if (g_path > 0 && g_pathModes > 1 && rep % g_pathModes) s.pm.assign((size_t)P.D * NP, (uint8_t)(rep % g_pathModes));
                if (pre0) inheritGenes(s, *pre0, P.n, NP, P.D);   // the genes of the day-0 plan for day 0
                sim.run(s);
                if (!have || s.score > bi.score) { bi = s; have = true; }
                if (g_early > 0 && (s.score >= target - 1e-6 || s.atBound)) atBound = true;
                if (now_s() > tInit || atBound.load()) break;
            }
            if (i == 0 && !P.warm.empty()) {
                Sol w; w.r.assign(NP, {});
                for (int p = 0; p < NP; p++) w.r[p] = P.warm[P.patrols[p]];
                if (pre0) inheritGenes(w, *pre0, P.n, NP, P.D);
                sim.run(w);
                if (w.score > bi.score) bi = w;
            }
            if (start) { Sol w = *start; sim.run(w); if (w.score > bi.score) bi = w; }   // every thread may start there
            own[i] = bi;
        });
        for (auto& t : th) t.join();
    }
    if (verbose && getenv("HEXA5_SELFTEST")) {   // cached vs uncached stall predictions must score the same
        int bad = 0, save = g_pcache;
        Rng rg(P.seed * 31 + 5);
        for (int i = 0; i < 3 * nth; i++) {
            Sol a1 = own[i % nth];
            if (i >= nth && i < 2 * nth) {   // with random refuel appointments of every mode
                size_t G = (size_t)P.D * P.n * RDV_K;
                a1.apt.assign(G, -1); a1.amode.assign(G, 0);
                for (size_t j = 0; j < G; j++)
                    if (NP > 0 && rg.uni() < 0.5) { a1.apt[j] = (int8_t)rg.below(NP); a1.amode[j] = (uint8_t)rg.below(4); }
                if (g_rord > 0) {   // HEXA5_RORD: the order past RDV_K services too
                    size_t G2 = (size_t)P.D * P.n * RORD_X;
                    a1.apt2.assign(G2, -1); a1.amode2.assign(G2, 0);
                    for (size_t j = 0; j < G2; j++)
                        if (NP > 0 && rg.uni() < 0.5) { a1.apt2[j] = (int8_t)rg.below(NP); a1.amode2[j] = (uint8_t)rg.below(4); }
                }
            }
            if (i >= nth) {   // with random path modes (HEXA5_PATH), alone and with the appointments
                a1.pm.assign((size_t)P.D * NP, 0);
                for (auto& m : a1.pm) m = (uint8_t)rg.below(3);
            }
            Sol a2 = a1;
            g_pcache = 0; { Sim s1(P, &T); s1.run(a1); }
            g_pcache = 1; { Sim s2(P, &T); s2.run(a2); }
            if (fabs(a1.score - a2.score) > 1e-9) bad++;
        }
        g_pcache = save;
        fprintf(stderr, "selftest pcache mismatches %d/%d\n", bad, 3 * nth);
        if (frontActive(P))
            fprintf(stderr, "selftest frontier mismatches %lld/%lld\n", g_frontBad.load(), g_frontChecks.load());
    }
    int bi = 0;
    for (int i = 1; i < nth; i++) if (own[i].score > own[bi].score) bi = i;
    Sol g = own[bi];
    if (verbose) fprintf(stderr, "init %.3f score %.4f\n", now_s(), g.score);
    guardedRefresh(P, T, g, nth, verbose, "init");
    double shown = -1e300;   // HEXA5_ANYTIME: score of the last plan this search printed
    if (verbose) { checkpoint(P, T, g); shown = g.score; }
    bool fsel = g_finalSel && P.endsGame && P.mode == 0;
    Sol mBest; double mSc = -1e300;
    if (fsel) for (int i = 0; i < nth; i++) { double v = matchScore(own[i]); if (v > mSc) { mSc = v; mBest = own[i]; } }
    double tStop = tEnd;   // end of the search: earlier when the day-i+1 searches run (HEXA5_ROLL)
    auto decideRoll = [&]() {
        if (!rc || rc->decided) return;
        rc->decided = true; rc->fire = rollRisk(P, g);
        if (rc->fire) tStop = max(now_s(), tEnd - rc->reserve);
        if (verbose) {
            string t; for (int x : g.bDay) t += (t.empty() ? "" : "/") + to_string(x);
            fprintf(stderr, "rollout %s %.3f reserve %.2f window brands %s of %d\n", rc->fire ? "on" : "off", now_s(),
                    rc->reserve, t.c_str(), P.B);
        }
    };
    for (int ep = 0; ep < g_epochs; ep++) {
        if (ep == min(1, g_epochs - 1)) decideRoll();
        if (g_early > 0 && (g.score >= target - 1e-6 || g.atBound)) { if (verbose) fprintf(stderr, "early stop at the upper bound\n"); break; }
        double end = ep == g_epochs - 1 ? tStop : now_s() + (tStop - now_s()) / (g_epochs - ep);
        vector<Sol> starts(nth);
        // epoch 0: every thread from its own beam plan; later: a third from the global best,
        // the others continue from their own best (kept diverse)
        for (int i = 0; i < nth; i++) starts[i] = (ep > 0 && (g_restartAll || i % 3 == 0)) ? g : own[i];
        Shared G2;
        { Sim sim(P, &T); sim.run(g); G2.offer(g); }
        double t0 = now_s();
        vector<thread> th;
        for (int i = 0; i < nth; i++) th.emplace_back([&, i]() {
            Alns al(P, &T, seed * 7777ULL + ep * 131ULL + i);
            own[i] = al.loop(G2, starts[i], end);
        });
        for (auto& t : th) t.join();
        g = G2.get();
        { Sim sim(P, &T); sim.run(g); }
        if (fsel && G2.mScore.load() > mSc) { lock_guard<mutex> lk(G2.ma); mBest = G2.bestM; mSc = G2.mScore.load(); }
        if (verbose) {
            int pm[3] = {0, 0, 0};
            for (size_t j = 0; j < g.pm.size() && j < (size_t)P.D * NP; j++) pm[min(2, (int)g.pm[j])]++;
            fprintf(stderr, "epoch %d %.3f score %.4f c1 %d c2 %d c3 %.4f iters %lld lastImp +%.2f lastC2 +%.2f nImp %d"
                            " pathmodes %d/%d/%d\n",
                    ep, now_s(), g.score, g.c1, g.c2, g.c3, (ll)G2.iters.load(),
                    max(0.0, G2.lastImp - t0), max(0.0, G2.lastBig - t0), G2.nImp, pm[0], pm[1], pm[2]);
            if (g_opol > 0)
                fprintf(stderr, "opol searches %lld skipped %lld better %lld wins %lld%s\n", g_opolCalls.load(),
                        g_opolSkip.load(), g_opolBetter.load(), g_opolWin.load(),
                        g_opolf >= 0 ? (" refill " + to_string(g_opolRefill.load())).c_str() : "");
            if (g_opolx > 0)
                fprintf(stderr, "opolx searches %lld skipped %lld better %lld wins %lld\n", g_opolxCalls.load(),
                        g_opolxSkip.load(), g_opolxBetter.load(), g_opolxWin.load());
            if (g_opol > 0 && g_frontCheck)
                fprintf(stderr, "selftest opol legs bad %lld/%lld\n", g_opolLegBad.load(), g_opolLegs.load());
            if (g_rord > 0)   // HEXA5_RORD (totals of the call so far; seconds summed over threads)
                fprintf(stderr, "rord searches %lld better %lld wins %lld sims %lld thread-seconds %.2f dry %d\n",
                        g_rordCalls.load(), g_rordBetter.load(), g_rordWin.load(), g_rordSims.load(),
                        g_rordUs.load() / 1e6, g.dry);
            if (g_klazy > 0)   // HEXA5_KLAZY: k of the best plan; self-test totals of the call so far
                fprintf(stderr, "klazy k %d meetings %lld at the planned time and cell %lld off %lld filled by another %lld\n",
                        g.lk, g_lzPlan.load(), g_lzOk.load(), g_lzBad.load(), g_lzOther.load());
        }
        if (verbose && g.score > shown + 1e-9) { checkpoint(P, T, g); shown = g.score; }
        if (ep + 1 < g_epochs) guardedRefresh(P, T, g, nth, verbose, "epoch");
    }
    decideRoll();
    Sol out = g;
    if (fsel && mSc > -1e299) {
        Sim sim(P, &T); sim.run(mBest);
        double a = matchScore(mBest), b = matchScore(g);
        // switch only for more brands (c1, then the sum of daily brands); servings of the last day are a forecast
        bool take = floor(a / 1000.0) > floor(b / 1000.0);
        if (verbose) fprintf(stderr, "finalsel weighted-best %.1f match-best %.1f%s\n", b, a, take ? " taken" : "");
        if (take) out = mBest;
    }
    if (rc && rc->fire) {
        rc->pool.assign(own.begin(), own.end());
        rc->pool.push_back(g);
        if (fsel && mSc > -1e299) rc->pool.push_back(mBest);
    }
    return out;
}

// ---------------------------------------------------------------- day-i+1 rollouts (HEXA5_ROLL)
// Day i+1 alone as the next call will see it once `s` (sim: its recorded run on the window) has been played on day
// i: positions and fuel at the end of day i, the brands taken, day i+1 traffic as the window forecasts it from our
// day-i road stays, the next call's day-alone weights, and the plan's own day-1 visits as a warm start.
static Problem rollProblem(const Problem& P, const Sim& sim, const Sol& s) {
    Problem Q = P;
    Q.D = 1; Q.steps = {P.steps[1]}; Q.dayStart = {0}; Q.WE = P.steps[1]; Q.dayW = {1};
    Q.pos0 = sim.pos1; Q.fuel0 = sim.fuel1;
    Q.status0 = sim.stDay[1]; Q.ourPrev = sim.our[0];
    Q.others.assign(1, P.others[1]);   // the others' traffic of day i, the day before Q's window
    for (int b = 0; b < P.B; b++) if (s.bd[b]) Q.hist[b] = 1;
    Q.endsGame = P.endsGame;           // day i+1 ends the game: the next call plans it alone with the match rule
    Q.nextSteps = P.endsGame ? 0 : P.nextSteps;
    Q.termW = g_tfp1 * P.dayW[1] / max(1, P.dayW[0]);
    Q.threads = 1;
    Q.warm.assign(P.n, {});
    for (int a : P.patrols) {
        int p = P.slot[a];
        for (size_t j = 0; j < s.r[p].size() && j < s.eday[p].size(); j++)
            if (s.eday[p][j] == 1) Q.warm[a].push_back(s.r[p][j]);
    }
    return Q;
}

struct RollCand {
    Sol s; vector<vector<int>> act; Problem Q; Tables T;
    int b0 = 0, s0 = 0;                          // window day 0 (exact)
    double val = -1e300; int c1 = 0, b1 = -1, s1 = -1;   // best day-i+1 search over the repetitions
    mutex m;
};

// brands first: c1 (the match's distinct brands after day i+1), then the brand-days of days i and i+1
static inline double rollKey(const RollCand& c) { return c.c1 * 1e4 + c.b0 + c.b1; }

// Returns the plan to submit: `base` (the window's choice) unless a plan of `pool` / `dayAlone` with other day-0
// actions gets at least HEXA5_ROLLMARGIN more brands over days i and i+1 once day i+1 is searched from its state.
// The window's own rule for the plan it returns (solveWindow): its score, or FINALSEL's brands in a window that
// ends the game.
static bool betterWindowPlan(const Problem& P, const Sol& a, const Sol& b) {
    if (g_finalSel && P.endsGame && P.mode == 0) {
        double x = floor(matchScore(a) / 1000.0), y = floor(matchScore(b) / 1000.0);
        if (x != y) return x > y;
    }
    return a.score > b.score + 1e-9;
}

static Sol chooseByRollout(const Problem& P, const Tables& T, const Sol& base0, const Sol* dayAlone,
                           const vector<Sol>& pool, double tEnd, int nth, uint64_t seed, bool verbose) {
    double t0 = now_s();
    // variant windows (HEXA5_ROLLW): the window with day i weighted w : 1, every thread starting from the window's
    // best; a variant at the window's own weights keeps improving the window's best
    int V = (int)g_rollW.size();
    vector<Sol> alts;
    double genEnd = now_s() + g_rollGen * max(0.0, tEnd - now_s());
    if (V > 0 && genEnd > now_s() + 0.05) {
        alts.resize(V);
        int tpv = max(1, nth / V);
        vector<thread> th;
        for (int v = 0; v < V; v++) th.emplace_back([&, v]() {
            Problem Pv = P; Pv.dayW[0] = g_rollW[v]; Pv.threads = tpv;
            Tables Tv = T;
            alts[v] = solveWindow(Pv, Tv, genEnd, tpv, seed * 31ULL + 7 + (uint64_t)v * 131ULL, false, nullptr, nullptr, &base0);
        });
        for (auto& t : th) t.join();
        for (auto& x : alts) { Sim sim(P, &T); sim.run(x); }
    }
    double tGen = now_s();
    Sol base = base0;
    { Sim sim(P, &T); sim.run(base); }
    for (auto& x : alts) if (betterWindowPlan(P, x, base)) base = x;
    vector<Sol> rest(pool.begin(), pool.end());
    for (auto& x : rest) { Sim sim(P, &T); sim.run(x); }
    stable_sort(rest.begin(), rest.end(), [](const Sol& a, const Sol& b) { return a.score > b.score; });
    vector<const Sol*> order;
    order.push_back(&base);
    for (auto& x : alts) order.push_back(&x);
    if (dayAlone) order.push_back(dayAlone);
    for (auto& x : rest) order.push_back(&x);
    int K = max(1, min(g_rollK, nth));
    vector<unique_ptr<RollCand>> C;
    for (const Sol* src : order) {
        if ((int)C.size() >= K) break;
        auto c = make_unique<RollCand>();
        c->s = *src;
        Sim sim(P, &T); sim.run(c->s, true);
        bool dup = false;
        for (auto& o : C) if (o->act == sim.act) { dup = true; break; }
        if (dup) continue;
        c->act = sim.act;
        c->b0 = c->s.bDay[0]; c->s0 = c->s.sDay[0];
        c->Q = rollProblem(P, sim, c->s);
        C.push_back(move(c));
    }
    // day i+1 tables: one per distinct traffic forecast
    vector<pair<vector<uint8_t>, shared_ptr<Table>>> built;
    for (auto& c : C) {
        shared_ptr<Table> tb;
        for (auto& b : built) if (b.first == c->Q.status0) { tb = b.second; break; }
        if (!tb) { tb = buildTable(c->Q, c->Q.status0, nth); built.push_back({c->Q.status0, tb}); }
        c->T.day = {tb}; c->T.st = {c->Q.status0};
    }
    int nc = (int)C.size(), reps = max(1, nth / nc), jobs = nc * reps;
    double tRun = now_s();
    {
        vector<thread> th;
        for (int j = 0; j < jobs; j++) th.emplace_back([&, j]() {
            RollCand& c = *C[j % nc];
            int r = j / nc;
            Tables Tj = c.T;
            Sol x = solveWindow(c.Q, Tj, tEnd, 1, seed * 7919ULL + 101 + (uint64_t)r * 1009ULL, false);
            Sim sim(c.Q, &Tj); sim.run(x);
            double v = (x.c1 * 1e4 + c.b0 + x.bDay[0]) * 1e4 + c.s0 + g_rollServW * x.sDay[0];
            lock_guard<mutex> lk(c.m);
            if (v > c.val) { c.val = v; c.c1 = x.c1; c.b1 = x.bDay[0]; c.s1 = x.sDay[0]; }
        });
        for (auto& t : th) t.join();
    }
    int pick = 0;
    double baseKey = rollKey(*C[0]);
    for (int j = 1; j < nc; j++)
        if (rollKey(*C[j]) >= baseKey + g_rollMargin - 1e-9 && (pick == 0 || C[j]->val > C[pick]->val)) pick = j;
    if (verbose) {
        fprintf(stderr, "rollout variants %d plans %d reps %d tables %d variant search %.3f setup %.3f day1 search %.3f\n",
                (int)alts.size(), nc, reps, (int)built.size(), tGen - t0, tRun - tGen, now_s() - tRun);
        for (int j = 0; j < nc; j++)
            fprintf(stderr, "rollout plan %d day0 %d/%d day1 %d/%d c1 %d score %.4f%s\n", j, C[j]->b0, C[j]->s0,
                    C[j]->b1, C[j]->s1, C[j]->c1, C[j]->s.score, j == pick ? " picked" : "");
        fprintf(stderr, "rollout pick %d%s\n", pick, pick ? " (changed)" : "");
    }
    if (getenv("HEXA5_ROLLDUMP")) {   // the state the picked plan leaves (tests compare it with the shared replay)
        const Problem& Q = C[pick]->Q;
        string a, b, c;
        for (int x : Q.pos0) a += " " + to_string(x);
        for (int x : Q.fuel0) b += " " + to_string(x);
        for (int r = 0; r < P.R; r++) if (Q.ourPrev[r] > 0) c += " " + to_string(P.roads[r]) + ":" + to_string((int)Q.ourPrev[r]);
        fprintf(stderr, "rolldump pos%s\nrolldump fuel%s\nrolldump stays%s\n", a.c_str(), b.c_str(), c.c_str());
    }
    return C[pick]->s;
}

// HEXA5_WAYP: append the waypoints to P's spots (after the real ones, no stock, brand 0 never collected) and goals.
// Free-flow travel times (roads at status 0), so every call of a game finds the same cells. A waypoint is a plain or
// mountain cell (off the road: a refueler waits there out of traffic) that is no spot.
static void addWaypoints(Problem& P) {
    const int N = P.N, G0 = (int)P.goals.size();
    P.S0 = P.S; P.G0 = G0;
    if (G0 < 2 || P.B < 1) return;
    const int INF = INT_MAX / 4;
    vector<vector<int>> dist(G0, vector<int>(N, INF)), par(G0, vector<int>(N, -1));
    for (int g = 0; g < G0; g++) {   // travel time from spot cell g to every cell, and its shortest-path tree
        auto& d = dist[g]; auto& pr = par[g];
        priority_queue<pair<int, int>, vector<pair<int, int>>, greater<pair<int, int>>> pq;
        d[P.goals[g]] = 0; pq.push({0, P.goals[g]});
        while (!pq.empty()) {
            auto [dc, c] = pq.top(); pq.pop();
            if (dc != d[c]) continue;
            int t, f; cellCost(P.terr[c], 0, t, f);
            if (t >= (1 << 20)) continue;
            for (int x : P.nb[c]) {
                if (x < 0 || P.terr[x] == 3 || dc + t >= d[x]) continue;
                d[x] = dc + t; pr[x] = c; pq.push({d[x], x});
            }
        }
    }
    auto okCell = [&](int c) {
        if ((P.terr[c] != 0 && P.terr[c] != 2) || P.spotAt[c] >= 0) return false;
        for (int g = 0; g < G0; g++) if (dist[g][c] >= INF) return false;
        return true;
    };
    vector<int> cand;
    for (int c = 0; c < N; c++) if (okCell(c)) cand.push_back(c);
    if (cand.empty()) return;
    // kind 1: k-medoids of the spot cells by travel time (spot to centre), K = clamp(G0 / 5, 3, 8)
    int K = min((int)cand.size(), max(3, min(8, G0 / 5)));
    vector<int> med, near(G0, INF);
    for (int k = 0; k < K; k++) {   // greedy start: each next centre lowers the total time to the nearest centre most
        long long bt = LLONG_MAX; int bc = -1;
        for (int c : cand) {
            if (find(med.begin(), med.end(), c) != med.end()) continue;
            long long t = 0; for (int g = 0; g < G0; g++) t += min(near[g], dist[g][c]);
            if (t < bt) { bt = t; bc = c; }
        }
        if (bc < 0) break;
        med.push_back(bc);
        for (int g = 0; g < G0; g++) near[g] = min(near[g], dist[g][bc]);
    }
    vector<int> asg(G0, 0);
    for (int it = 0; it < 20; it++) {   // assign, then move each centre to its cluster's best cell
        for (int g = 0; g < G0; g++)
            for (int k = 0; k < (int)med.size(); k++) if (dist[g][med[k]] < dist[g][med[asg[g]]]) asg[g] = k;
        bool moved = false;
        for (int k = 0; k < (int)med.size(); k++) {
            long long bt = LLONG_MAX; int bc = med[k];
            for (int c : cand) {
                if (c != med[k] && find(med.begin(), med.end(), c) != med.end()) continue;
                long long t = 0; for (int g = 0; g < G0; g++) if (asg[g] == k) t += dist[g][c];
                if (t < bt) { bt = t; bc = c; }
            }
            if (bc != med[k]) { med[k] = bc; moved = true; }
        }
        if (!moved) break;
    }
    vector<int> csize(med.size(), 0);
    for (int g = 0; g < G0; g++) csize[asg[g]]++;
    vector<pair<int, int>> pts;   // (cell, kind)
    for (int k = 0; k < (int)med.size(); k++) if (csize[k] > 0) pts.push_back({med[k], 1});
    // kind 2: for each centre and its nearest other centre, the cell most shortest paths between the spots of the
    // two clusters cross in their middle half, not a waypoint yet and crossed by 2 paths or more (at most 6, nearest
    // pairs first)
    auto cdist = [&](int k, int j) {   // time from cluster k's spots to centre j
        int m = INF; for (int g = 0; g < G0; g++) if (asg[g] == k) m = min(m, dist[g][med[j]]);
        return m;
    };
    vector<tuple<int, int, int>> pairs;   // (time, k, j)
    for (int k = 0; k < (int)med.size(); k++) {
        if (!csize[k]) continue;
        int bj = -1, bt = INF;
        for (int j = 0; j < (int)med.size(); j++) if (j != k && csize[j] && cdist(k, j) < bt) { bt = cdist(k, j); bj = j; }
        if (bj >= 0) pairs.push_back({bt, min(k, bj), max(k, bj)});
    }
    sort(pairs.begin(), pairs.end());
    vector<int> cnt(N, 0);
    int gates = 0;
    set<pair<int, int>> seenPair;   // a pair of clusters once (both centres may name each other)
    for (auto& [t0, k, j] : pairs) {
        if (gates >= 6) break;
        if (!seenPair.insert({k, j}).second) continue;
        fill(cnt.begin(), cnt.end(), 0);
        for (int g = 0; g < G0; g++) {
            if (asg[g] != k) continue;
            for (int h = 0; h < G0; h++) {
                if (asg[h] != j) continue;
                int tot = dist[g][P.goals[h]];
                if (tot <= 0 || tot >= INF) continue;
                for (int x = P.goals[h]; x >= 0 && x != P.goals[g]; x = par[g][x])
                    if (4 * dist[g][x] >= tot && 4 * dist[g][x] <= 3 * tot && okCell(x)) cnt[x]++;
            }
        }
        for (auto& q : pts) cnt[q.first] = 0;   // a centre or gateway already: the next best cell
        int bc = -1;
        for (int c = 0; c < N; c++) if (cnt[c] >= 2 && (bc < 0 || cnt[c] > cnt[bc])) bc = c;
        if (bc >= 0) { pts.push_back({bc, 2}); gates++; }
    }
    for (auto& [c, kind] : pts) {
        P.spotAt[c] = (int)P.spots.size();
        P.spots.push_back({0, c, 0});
        P.goalOf[c] = (int)P.goals.size(); P.goals.push_back(c);
        P.wkind.push_back((uint8_t)kind);
    }
    P.S = (int)P.spots.size();
}

static Problem readProblem() {
    Problem P; string magic; cin >> magic;
    if (magic != "HEXA1") { fprintf(stderr, "bad input\n"); exit(2); }
    cin >> P.mode >> P.threads >> P.timeLimit >> P.seed;
    cin >> P.H >> P.W; P.N = P.H * P.W;
    P.terr.resize(P.N); for (auto& x : P.terr) cin >> x;
    P.nb.assign(P.N, {});
    for (int c = 0; c < P.N; c++) {
        int r = c / P.W, col = c % P.W;
        for (int d = 0; d < 6; d++) {
            const int* o = (r % 2 == 0) ? OFF_E[d] : OFF_O[d];
            int rr = r + o[0], cc = col + o[1];
            int v = (rr < 0 || rr >= P.H || cc < 0 || cc >= P.W) ? -1 : rr * P.W + cc;
            if (v >= 0 && P.terr[v] == 3) v = -1;
            P.nb[c][d] = v;
        }
    }
    cin >> P.S; P.spots.resize(P.S); P.spotAt.assign(P.N, -1);
    map<int, int> bmap;
    for (int i = 0; i < P.S; i++) {
        int b, ps, st; cin >> b >> ps >> st;
        if (!bmap.count(b)) { bmap[b] = (int)P.brandOrig.size(); P.brandOrig.push_back(b); }
        P.spots[i] = {bmap[b], ps, st}; P.spotAt[ps] = i;
    }
    P.B = (int)P.brandOrig.size();
    P.goalOf.assign(P.N, -1);
    for (int i = 0; i < P.S; i++) {
        int c = P.spots[i].pos;
        if (P.goalOf[c] < 0) { P.goalOf[c] = (int)P.goals.size(); P.goals.push_back(c); }
    }
    cin >> P.fuelLimit >> P.players >> P.busy >> P.jammed;
    cin >> P.n; P.type.resize(P.n); P.pos0.resize(P.n); P.fuel0.resize(P.n);
    for (auto& x : P.type) cin >> x;
    for (auto& x : P.pos0) cin >> x;
    for (auto& x : P.fuel0) cin >> x;
    cin >> P.D; P.steps.resize(P.D); for (auto& x : P.steps) cin >> x;
    P.dayW.resize(P.D); for (auto& x : P.dayW) cin >> x;
    P.dayStart.assign(P.D, 0);
    for (int k = 1; k < P.D; k++) P.dayStart[k] = P.dayStart[k - 1] + P.steps[k - 1];
    P.WE = P.dayStart[P.D - 1] + P.steps[P.D - 1];
    P.roadIdx.assign(P.N, -1);
    for (int c = 0; c < P.N; c++) if (P.terr[c] == 1) { P.roadIdx[c] = (int)P.roads.size(); P.roads.push_back(c); }
    P.R = (int)P.roads.size();
    vector<int> st0(P.N); for (auto& x : st0) cin >> x;
    vector<double> prev(P.N); for (auto& x : prev) cin >> x;
    P.status0.resize(P.R); P.ourPrev.resize(P.R);
    for (int r = 0; r < P.R; r++) { P.status0[r] = (uint8_t)st0[P.roads[r]]; P.ourPrev[r] = prev[P.roads[r]]; }
    P.others.assign(P.D, vector<double>(P.R, 0));
    for (int k = 0; k < P.D; k++) {
        vector<double> o(P.N); for (auto& x : o) cin >> x;
        for (int r = 0; r < P.R; r++) P.others[k][r] = o[P.roads[r]];
    }
    int nh; cin >> nh; P.hist.assign(P.B, 0);
    for (int i = 0; i < nh; i++) { int b; cin >> b; if (bmap.count(b)) P.hist[bmap[b]] = 1; }
    int nw; cin >> nw;
    auto readTail = [&]() { string tag; if (cin >> tag && tag == "final") { cin >> P.endsGame; if (!(cin >> P.nextSteps)) P.nextSteps = 0; else if (!(cin >> P.remain)) P.remain = -1; } };
    if (nw > 0) {
        P.warm.assign(P.n, {});
        for (int a = 0; a < nw && a < P.n; a++) {
            int len; cin >> len;
            for (int j = 0; j < len; j++) { int ps; cin >> ps; if (ps >= 0 && ps < P.N && P.spotAt[ps] >= 0) P.warm[a].push_back(P.spotAt[ps]); }
        }
    }
    readTail();
    P.setTypes(P.type);
    return P;
}

static vector<int> compress(const vector<int>& v) {
    vector<int> out;
    for (int x : v) {
        if (x < 0 && !out.empty() && out.back() < 0) out.back() += x;
        else out.push_back(x);
    }
    return out;
}

static void printResult(const Problem& P, const Tables& T, Sol& s) {
    Sim sim(P, &T); g_seekCnt = 0; sim.run(s, true);
    if (g_seek) fprintf(stderr, "seek walks started on the played day %lld%c", g_seekCnt.exchange(0), 10);
    if (g_rord > 0)   // HEXA5_RORD: the plan's day-0 services by appointment / by the reactive rule, window dry steps
        fprintf(stderr, "rord plan day0 appointments %d reactive %d window dry %d\n", sim.rordApt, sim.rordReact, s.dry);
    if (g_wayp > 0 && P.S0 >= 0) {   // HEXA5_WAYP: waypoints the plan reaches on day 0, by kind; "last": its day-0 end
        int c[3] = {0, 0, 0}, last[3] = {0, 0, 0}, later = 0;
        for (int p = 0; p < (int)P.patrols.size(); p++)
            for (int j = 0; j < (int)s.r[p].size() && j < (int)s.eday[p].size(); j++) {
                if (s.r[p][j] < P.S0 || s.eday[p][j] < 0) continue;
                if (s.eday[p][j] > 0) { later++; continue; }
                int k = P.wkind[s.r[p][j] - P.S0] == 1 ? 1 : 2;
                c[k]++;
                bool end = j + 1 >= (int)s.r[p].size() || j + 1 >= (int)s.eday[p].size() || s.eday[p][j + 1] != 0;
                if (end) last[k]++;
            }
        fprintf(stderr, "wayp plan day0 centres %d (last %d) gateways %d (last %d) later days %d\n", c[1], last[1], c[2],
                last[2], later);
    }
    if (g_de > 0 && !s.dsp.empty()) {   // HEXA5_DE: day-0 stops (cell@leave step) per refueler, walks to a stop
        string t;
        for (int r = 0; r < P.n; r++) {
            if (P.type[r] != 1) continue;
            t += " r" + to_string(r) + ":";
            for (int e = 0; e < DE_K; e++) {
                size_t ix = (size_t)r * DE_K + e;
                if (ix < s.dsp.size() && s.dsp[ix] >= 0) t += " " + to_string(P.spots[s.dsp[ix]].pos) + "@" + to_string(s.dleave[ix]);
            }
        }
        fprintf(stderr, "de day0 stops%s walks %lld\n", t.c_str(), g_seekCnt.exchange(0));
    }
    printf("RESULT\n");
    printf("score %.6f c1 %d c2 %d c3 %.6f minfuel %d\n", s.score, s.c1, s.c2, s.c3, s.minFuel);
    printf("types"); for (int a = 0; a < P.n; a++) printf(" %d", P.type[a]); printf("\n");
    for (int k = 0; k < P.D; k++) printf("day %d brands %d servings %d\n", k, s.bDay[k], s.sDay[k]);
    printf("actions\n");
    for (int a = 0; a < P.n; a++) {
        auto v = compress(sim.act[a]);
        for (size_t i = 0; i < v.size(); i++) printf(i ? " %d" : "%d", v[i]);
        printf("\n");
    }
    // route tail for warm start: spot cell and visit day per element
    printf("routes\n");
    for (int a = 0; a < P.n; a++) {
        int p = P.slot[a];
        if (p < 0) { printf("0\n"); continue; }
        printf("%d", (int)s.r[p].size());
        for (size_t j = 0; j < s.r[p].size(); j++) printf(" %d:%d", P.spots[s.r[p][j]].pos, (int)s.eday[p][j]);
        printf("\n");
    }
    printf("END\n");
    fflush(stdout);
    if (g_testHang >= 0 && ++g_blocks >= g_testHang) testHang();
}

int main() {
    g_t0 = Clock::now();
    readKnobs();
    ios::sync_with_stdio(false); cin.tie(nullptr);
    Problem P = readProblem();
    if (g_wayp > 0) {   // HEXA5_WAYP
        addWaypoints(P);
        string a, b;
        for (int i = 0; P.S0 >= 0 && i < P.S - P.S0; i++)
            (P.wkind[i] == 1 ? a : b) += " " + to_string(P.spots[P.S0 + i].pos);
        fprintf(stderr, "wayp points %d centres [%s ] gateways [%s ]\n", P.S - max(0, P.S0), a.c_str(), b.c_str());
    }
    if (g_watchdog > 0) {   // HEXA5_WATCHDOG: the blocks printed so far stay; a partial one is not taken
        double hard = P.timeLimit + g_watchdog;
        thread([hard]() {
            while (now_s() < hard) this_thread::sleep_for(chrono::milliseconds(5));
            fprintf(stderr, "watchdog %.3f: past the time limit, exit with the last complete RESULT block\n", now_s());
            fflush(stderr);
            std::_Exit(3);
        }).detach();
    }
    if (g_testHang == 0) testHang();
    int nth = max(1, P.threads);
    double tEnd = max(0.2, P.timeLimit - 0.25);
    bool verbose = true;
    if (P.mode == 0) {
        Tables T = initTables(P, nth);
        if (verbose) fprintf(stderr, "tables %.3f fuel paths %s cap %d\n", now_s(),
                             T.day[0]->ecoNxt.empty() ? "off" : "on", T.day[0]->cap);
        if (verbose && frontActive(P)) {
            int left = 0; for (int b = 0; b < P.B; b++) left += P.hist[b] ? 0 : 1;
            fprintf(stderr, "frontier on weight %.1f steps left %d brands not taken %d\n", g_front, P.remain, left);
        }
        if (g_posv > 0 && !P.patrols.empty() && !P.goals.empty()) {
            // position value tables: the day after the window, and day i+1 for the day-i-alone phase
            double t0 = now_s(), dl = t0 + min(g_posvT, 0.05 * max(0.0, tEnd - t0));
            vector<pair<int, int>> want;   // (steps, table day)
            if (!P.endsGame) want.push_back({P.nextSteps > 0 ? P.nextSteps : P.steps[P.D - 1], P.D - 1});
            if (g_p1 > 0 && P.D > 1) want.push_back({P.steps[1], 1});
            for (auto [st, k] : want) {
                if (st <= 0 || g_posvTab.count(st)) continue;
                g_posvTab[st] = buildPosTab(P, *T.day[k], st, nth, dl);
            }
            if (verbose) {
                fprintf(stderr, "posv %.3f weight %.2f tables", now_s() - t0, g_posv);
                for (auto& [st, pt] : g_posvTab) {
                    float mn = 1e9; for (int g : P.goals) mn = min(mn, pt.v[g]);
                    fprintf(stderr, " [steps %d spot values %.0f..%.0f]", st, mn, pt.vmax);
                }
                fprintf(stderr, "\n");
            }
        }
        if (getenv("HEXA5_SELFTEST")) {
            Rng rg(P.seed * 17 + 3); int bad = 0, tried = 0;
            for (int k = 0; k < P.D; k++) bad += checkFuelPaths(P, *T.day[k], T.st[k], rg, tried);
            fprintf(stderr, "selftest fuel paths bad %d/%d\n", bad, tried);
        }
        Sol s, s1; bool haveS1 = false;
        RollCtl rc; RollCtl* rcp = nullptr;
        if (g_roll && P.D > 1 && !P.patrols.empty() && g_rollFrac > 0) {
            rc.reserve = g_rollFrac * (tEnd - now_s());
            if (rc.reserve >= g_rollMin) rcp = &rc;
        }
        if (g_p1 > 0 && P.D > 1) {
            Problem P1 = P; P1.endsGame = 0; P1.nextSteps = P.steps[1]; P1.termW = g_tfp1 * P.dayW[1] / max(1, P.dayW[0]); P1.D = 1; P1.steps.resize(1); P1.dayW = {1}; P1.dayStart = {0}; P1.WE = P.steps[0]; P1.remain = P.remain >= 0 ? P.remain + P.WE - P1.WE : -1;
            P1.others.resize(1);
            Tables T1; T1.day = {T.day[0]}; T1.st = {T.st[0]};
            double t1 = now_s() + g_p1 * (tEnd - now_s());
            s1 = solveWindow(P1, T1, t1, nth, P.seed, verbose); haveS1 = true;
            double end2 = tEnd;
            // day i alone reached its upper bound: the call ends early and day i+1 is not played out
            // (HEXA5_POSVSTOP=2 with POSV on: only the window at its bound ends the call)
            bool p1Stops = !(g_posvStop == 2 && g_posv > 0 && P.mode == 0);
            // HEXA5_FBUD: with no refueler the window still has fuel to save after day i alone is at its bound
            if (g_fbud > 0 && P.mode == 0 && !P.endsGame && P.remain > 0 && !P.patrols.empty()
                && count(P.type.begin(), P.type.end(), 1) == 0) p1Stops = false;
            if (p1Stops && g_early > 0 && (s1.score >= windowTarget(P1) - 1e-6 || s1.atBound)) { end2 = min(tEnd, now_s() + g_early); rcp = nullptr; }
            s = solveWindow(P, T, end2, nth, P.seed + 7, verbose, &s1, rcp);
        } else s = solveWindow(P, T, tEnd, nth, P.seed, verbose, nullptr, rcp);
        if (rcp && rc.fire) s = chooseByRollout(P, T, s, haveS1 ? &s1 : nullptr, rc.pool, tEnd, nth, P.seed, verbose);
        if (g_rord > 0 && getenv("HEXA5_RORDCHECK")) {
            // HEXA5_RORDCHECK=N (checks only, after the time limit): both refuel order searches on the submitted
            // plan with N simulations each, the random moves as 8 restarts of N/8, the beam + ALNS as one run; how
            // much each would still find with the routes fixed (the submitted plan is unchanged)
            int N = max(8, atoi(getenv("HEXA5_RORDCHECK")));
            Sol b = s; { Sim sm(P, &T); sm.run(b); }
            Sol top = b, ba = b;
            for (int rep = 0; rep < 8; rep++) {
                Alns al(P, &T, P.seed * 991ULL + rep); Sol c = b; al.rord(c, N / 8);
                if (c.score > top.score) top = c;
            }
            { Alns al(P, &T, P.seed * 997ULL); al.rordBA(ba, N); }
            fprintf(stderr, "rordcheck sims %d plan %.4f c2 %d dry %d day0 servings %d | random %.4f c2 %d dry %d "
                            "day0 servings %d | beam+alns %.4f c2 %d dry %d day0 servings %d\n", N, b.score, b.c2,
                    b.dry, b.sDay[0], top.score, top.c2, top.dry, top.sDay[0], ba.score, ba.c2, ba.dry, ba.sDay[0]);
        }
        printResult(P, T, s);
        return 0;
    }
    // ---- agent type selection: every subset with at most n/2 refuelers
    vector<vector<int>> configs;
    int exactK = P.mode >= 10 ? P.mode - 10 : -1;   // mode 10+k: exactly k refuelers
    for (int mask = 0; mask < (1 << P.n); mask++) {
        if (__builtin_popcount(mask) > P.n / 2) continue;
        if (exactK >= 0 && __builtin_popcount(mask) != exactK) continue;
        vector<int> t(P.n); for (int a = 0; a < P.n; a++) t[a] = (mask >> a) & 1;
        configs.push_back(t);
    }
    Tables T0 = initTables(P, nth);
    int C = (int)configs.size();
    vector<double> sc1(C, -1e300);
    double r1End = now_s() + 0.45 * (tEnd - now_s());
    if (C >= nth) {
        atomic<int> idx(0);
        int perThread = (C + nth - 1) / nth;
        double slice = (r1End - now_s()) / max(1, perThread);
        vector<thread> th;
        for (int i = 0; i < nth; i++) th.emplace_back([&, i]() {
            for (;;) {
                int c = idx.fetch_add(1);
                if (c >= C) break;
                Problem Q = P; Q.setTypes(configs[c]);
                double end = min(r1End, now_s() + slice);
                Rng rng(P.seed * 31 + c);
                Sim sim(Q, &T0);
                Sol s = beamInit(Q, T0, rng, 24, 3, 0.0);
                sim.run(s);
                if (Q.patrols.empty()) { sc1[c] = -1e300; continue; }
                Alns al(Q, &T0, P.seed * 977 + c);
                Shared G; al.loop(G, s, end);
                Sol b = G.get(); Sim sim2(Q, &T0); sim2.run(b);
                sc1[c] = typeKey(b, (int)Q.patrols.size(), Q.fuelLimit);
            }
        });
        for (auto& t : th) t.join();
    } else {
        // Fewer configurations than threads. Every configuration keeps one thread for the
        // whole round; the H = nth - C spare threads are cut into equal time segments that
        // are dealt out round-robin, so every configuration gets the same thread-time
        // (for 5 agents: 16 configurations, 8 spare threads, 2 segments each, so every
        // configuration gets 1 extra thread for half of the round).
        vector<Problem> Qs(C, P);
        for (int c = 0; c < C; c++) Qs[c].setTypes(configs[c]);
        vector<Shared> Gs(C);
        int H = nth - C, gg = std::gcd(C, H), m = C / gg;
        double r1Start = now_s(), seg = (r1End - r1Start) / m;
        if (verbose) fprintf(stderr, "r1 %d configs on %d threads: each 1 thread + %d spare segment(s) of %.2fs\n",
                             C, nth, H / gg, seg);
        vector<thread> th;
        for (int i = 0; i < C; i++) th.emplace_back([&, i]() {
            const Problem& Q = Qs[i];
            if (Q.patrols.empty()) return;
            Rng rng(P.seed * 31 + i);
            Sim sim(Q, &T0);
            Sol s = beamInit(Q, T0, rng, 24, 3, 0.0);
            sim.run(s);
            Alns al(Q, &T0, P.seed * 977 + i);
            al.loop(Gs[i], s, r1End);
        });
        for (int j = 0; j < H; j++) th.emplace_back([&, j]() {
            for (int k = 0; k < m; k++) {
                int c = (j * m + k) % C;
                double end = k == m - 1 ? r1End : r1Start + (k + 1) * seg;
                const Problem& Q = Qs[c];
                if (Q.patrols.empty()) continue;
                Rng rng(P.seed * 31 + c + 1000ULL * (j + 1) + 7ULL * k);
                Sol st;
                if (Gs[c].score.load() > -1e299) st = Gs[c].get();   // help the configuration's current best
                else { Sim sim(Q, &T0); st = beamInit(Q, T0, rng, 24, 3, 0.3 + rng.uni()); sim.run(st); }
                Alns al(Q, &T0, P.seed * 977 + c + 100003ULL * (j + 1) + 31ULL * k);
                al.loop(Gs[c], st, end);
            }
        });
        for (auto& t : th) t.join();
        for (int c = 0; c < C; c++) {
            if (Qs[c].patrols.empty()) continue;
            Sol b = Gs[c].get(); Sim sim2(Qs[c], &T0); sim2.run(b);
            sc1[c] = typeKey(b, (int)Qs[c].patrols.size(), Qs[c].fuelLimit);
        }
    }
    vector<int> order(C); iota(order.begin(), order.end(), 0);
    sort(order.begin(), order.end(), [&](int x, int y) { return sc1[x] > sc1[y]; });
    int K = min(C, 4);
    if (verbose) {
        for (int i = 0; i < C; i++) {   // every configuration: hexa/fleet.py builds its shortlist from these lines
            fprintf(stderr, "r1 #%d score %.4f types", i, sc1[order[i]]);
            for (int x : configs[order[i]]) fprintf(stderr, " %d", x);
            fprintf(stderr, "\n");
        }
    }
    if (g_anytime) {   // the first round's leader with a quick plan, until round 2 has one
        Problem Q = P; Q.setTypes(configs[order[0]]);
        if (!Q.patrols.empty()) { Rng rng(P.seed * 31 + order[0]); Sol s = beamInit(Q, T0, rng, 24, 3, 0.0); printResult(Q, T0, s); }
    }
    double r2Start = now_s();
    double slot = (tEnd - r2Start) / K;
    int bestC = order[0]; Sol bestSol; Tables bestT; double bestScore = -1e300;
    for (int i = 0; i < K; i++) {
        Problem Q = P; Q.setTypes(configs[order[i]]);
        Tables T = T0;
        Sol s = solveWindow(Q, T, r2Start + slot * (i + 1), nth, P.seed + 100 + i, false);
        double key = typeKey(s, (int)Q.patrols.size(), Q.fuelLimit);
        if (verbose) fprintf(stderr, "r2 cand %d key %.4f c2 %d avgfuel %.1f patrols %d\n", i, key, s.c2, s.avgFuel, (int)Q.patrols.size());
        if (key > bestScore) { bestScore = key; bestC = order[i]; bestSol = s; bestT = T; checkpoint(Q, T, s); }
    }
    Problem Q = P; Q.setTypes(configs[bestC]);
    printResult(Q, bestT, bestSol);
    return 0;
}
