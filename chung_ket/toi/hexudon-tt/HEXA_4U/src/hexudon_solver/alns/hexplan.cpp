// hexplan — offline whole-game planner for HEXUDON practice games.
//
// Design
//  * Road status is fixed within a day, so a patrol's day is an orienteering problem on a spot-to-spot matrix
//    (time, fuel, spots passed on the way).  Each patrol is planned independently with simulated annealing over a
//    two-day horizon (today exact, tomorrow as a look-ahead with weight beta).
//  * Patrols interact through (a) brand coverage / stock, (b) road usage.  Both are handled by planning patrols one
//    after another ("negotiation rounds"): later patrols see the brands and road stays of the others, and road cells
//    whose use would push tomorrow's traffic over a threshold are priced in the path search.
//  * One refueler parks on a hub spot; a patrol passing the hub is refilled.  Fuel safety is enforced leg by leg.
//  * An exact cell-level executor turns each day's routes into actions and produces the real stays/positions/fuel
//    that seed the next day.  The exported plan is verified independently by tools/fullgame.py.
//  * Outer search: many forward runs with random hyper-parameters on all threads, then re-planning of suffixes
//    (days d0..end) of the best plan.
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <functional>
#include <iostream>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <unordered_set>
#include <queue>
#include <random>
#include <string>
#include <thread>
#include <tuple>
#include <vector>

using namespace std;

static const int MAXN = 1024;   // max cells (32x32)
static const int MAXS = 64;     // max spots
static const int BIGT = 30000;

struct Game {
    int H = 0, W = 0, N = 0, S = 0, fuelLimit = 0, busy = 0, jam = 0, D = 0, A = 0, B = 0;
    vector<int> terr, T, start;
    vector<int> spotCell, spotBrand, spotBrandRaw, spotStock, spotAt;
    vector<int> brandRaw;
    int nbr[MAXN][6];
    int fuelc[MAXN];

    bool load(const string& path) {
        ifstream in(path);
        if (!in) return false;
        in >> H >> W >> S >> fuelLimit >> busy >> jam >> D >> A;
        N = H * W;
        terr.resize(N);
        for (int& x : terr) in >> x;
        spotCell.resize(S); spotBrandRaw.resize(S); spotStock.resize(S); spotBrand.resize(S);
        for (int i = 0; i < S; i++) in >> spotCell[i] >> spotBrandRaw[i] >> spotStock[i];
        T.resize(D);
        for (int& x : T) in >> x;
        start.resize(A);
        for (int& x : start) in >> x;
        spotAt.assign(N, -1);
        for (int i = 0; i < S; i++) spotAt[spotCell[i]] = i;
        brandRaw = spotBrandRaw;
        sort(brandRaw.begin(), brandRaw.end());
        brandRaw.erase(unique(brandRaw.begin(), brandRaw.end()), brandRaw.end());
        B = (int)brandRaw.size();
        for (int i = 0; i < S; i++)
            spotBrand[i] = int(lower_bound(brandRaw.begin(), brandRaw.end(), spotBrandRaw[i]) - brandRaw.begin());
        const int even[6][2] = {{-1, 0}, {-1, 1}, {0, 1}, {1, 1}, {1, 0}, {0, -1}};
        const int odd[6][2] = {{-1, -1}, {-1, 0}, {0, 1}, {1, 0}, {1, -1}, {0, -1}};
        for (int p = 0; p < N; p++) {
            int r = p / W, c = p % W;
            for (int k = 0; k < 6; k++) {
                const int* dl = (r % 2 == 0 ? even : odd)[k];
                int rr = r + dl[0], cc = c + dl[1];
                nbr[p][k] = (rr < 0 || rr >= H || cc < 0 || cc >= W) ? -1 : rr * W + cc;
            }
            fuelc[p] = terr[p] == 0 ? 1 : 2;
        }
        return S <= MAXS && N <= MAXN && B <= 64;
    }
};

struct Tree {
    int16_t nxt[MAXN];
    int16_t tm[MAXN];
    int16_t fu[MAXN];
};

// Reverse Dijkstra towards `goal`: leaving cell u costs cost[u].
static void buildTree(const Game& g, int goal, const int* cost, const uint8_t* steps, Tree& t) {
    static thread_local int dist[MAXN];
    static thread_local vector<pair<int, int>> heap;
    for (int i = 0; i < g.N; i++) { dist[i] = INT32_MAX; t.nxt[i] = -1; t.tm[i] = BIGT; t.fu[i] = BIGT; }
    heap.clear();
    dist[goal] = 0; t.tm[goal] = 0; t.fu[goal] = 0;
    heap.push_back({0, goal});
    auto cmp = [](const pair<int, int>& a, const pair<int, int>& b) { return a.first > b.first; };
    while (!heap.empty()) {
        pop_heap(heap.begin(), heap.end(), cmp);
        auto [dv, v] = heap.back();
        heap.pop_back();
        if (dv != dist[v]) continue;
        for (int k = 0; k < 6; k++) {
            int u = g.nbr[v][k];
            if (u < 0 || g.terr[u] == 3) continue;
            int nd = dv + cost[u];
            if (nd < dist[u]) {
                dist[u] = nd;
                t.nxt[u] = (int16_t)v;
                t.tm[u] = (int16_t)min(BIGT, steps[u] + t.tm[v]);
                t.fu[u] = (int16_t)min(BIGT, g.fuelc[u] + t.fu[v]);
                heap.push_back({nd, u});
                push_heap(heap.begin(), heap.end(), cmp);
            }
        }
    }
}

struct Params {
    int cB = 0, cJ = 0;      // congestion prices in quarter-steps
    double g2 = 0.5;         // weight of the day-after-tomorrow window
    int mu = 0;              // price per fuel unit in quarter-steps
    double beta = 0.7;       // weight of tomorrow in the patrol objective
    int iters = 40000;       // SA iterations per patrol plan
    int rounds = 2;          // negotiation rounds per day
    double lam = 0;          // weight of demand-based road prices (demand = road use of the inherited plan)
    double t0 = 1.0;         // SA start temperature when the search starts from an inherited route
    double eps = 0.3;        // early-collection bonus: guides the search towards shorter routes
    int cR = 0;              // price (quarter-steps) for using a road that is congested/jammed today: it cannot recover
    double bTom = 0;         // value of a brand nobody else collects tomorrow, relative to a new brand today
    int8_t ch[5] = {-1, -1, -1, -1, -1};   // adaptive choices (iters, rounds, t0, beta, eps); -1 = drawn at random
};

struct Leg { int target; bool lean; bool wantFuel; bool fast = false; int waitUntil = -1; };   // target -1: stay on the current cell
static atomic<long long> g_cvCalls{0}, g_cvFew{0}, g_cvStates{0}, g_cvInc{0}, g_cvUs{0}, g_cvFleets{0}, g_cvKept{0}, g_cvPick{0}, g_cvGain{0};   // fleet-cover statistics
static const int FASTBIT = 256;                          // route element flag: take the fast tree when the fuel allows it
static int g_knnPct = 0;                                 // % of the spot choices of the inner searches drawn from the nearest-spot lists (HEX_KNN)
static int g_knnK = 8;                                   // length of those lists (HEX_KNNK)
static uint32_t g_restMask = 0;                          // days on which patrols pay g_restP per road cell (HEX_REST=d,d,..)
static int g_restP = 0;                                  // that price in quarter-steps (HEX_RESTP)
static double g_muK = 0;                                 // day-dependent fuel price: mu * (T_d / mean T)^k (HEX_MUK)
static double g_kappa = 0;                               // value of a full tank at the end of a day, x1000 = one brand (HEX_KAPPA)
static double g_kappaShort = 0;                          // value of a full tank at the end of a day before a short day (HEX_KAPPAS)
static int g_muDay[64];                                  // explicit fuel price per day (HEX_MUD=a,b,..), -1 = none
static int g_fastMode = 0;                               // 0 off, 1 fast legs towards the refueler, 2 also chosen by the search
static int g_fastMu = 0;                                 // fuel price of the fast trees
static int g_chase = 1;                                  // refueler chases the patrols (no stops, no detours): 1 always, 2 half of the start options, 0 off; default 1 only when fuel is short (set in main)
static double g_chThr = 0.3;                             // a patrol is served once its tank is below this level
static int g_chPen = 4;                                  // refueler: price of a road cell in quarter-steps
static int g_chJit = 1;                                  // refueler arrives just in time and prefers meeting cells off the road
static double g_chLam = 3.0;                             // refueler: weight of the traffic it causes for the next two days
static int g_chLook = 12;                                // steps to look ahead for a meeting cell off the road
static const int BIGFUEL = 1 << 28;
static atomic<long long> g_fuelWait{0};                  // chase replays: steps a patrol waited for fuel
static int g_ruleB = 1;                                  // server fuel order (HEX_RULEB, default on; 0 = old order): refill first, charge on arrival
static int g_tdp = 0;                                    // chase mode: refueler schedule by DP over meeting candidates (HEX_TDP)
static int g_team = 0;                                   // HEX_TEAM: joint team search after the per-patrol rounds (default set in main)
static int g_rdv = 0;                                    // HEX_RDV: team search decodes shared tanker meetings
static double g_rdvThr = 0.25;                            // HEX_RDVTHR: refuel before a leg below this fraction of a tank
static int g_rdvK = 6;                                   // HEX_RDVK: number of detour spots to try
static int g_rdvTomW = 20;                               // HEX_RDVTW: tomorrow keeps the real tank; running dry costs this wait (-1 = fuel-free tomorrow)
static int g_rdvPri = 1;                                 // HEX_RDVPRI: 1 = patrols with the least fuel claim the tanker first
static atomic<long long> g_rdvDays{0}, g_rdvMeet{0}, g_rdvWait{0}, g_rdvFail{0}, g_rdvForce{0};
struct RdvM { int node; int t; };
static int g_chFill = 0;                                 // chase mode: plan the patrols with fuel for this many fills (HEX_CHFILL, 0 = unlimited)
static atomic<long long> g_tdpRep{0}, g_tdpRepOk{0}, g_tdpRepP{0};
static atomic<long long> g_tdpCalls{0}, g_tdpOk{0}, g_tdpBack{0}, g_tdpMand{0}, g_tdpTwo{0}, g_tdpFills{0}, g_tdpCand{0};
struct Stop { int spot; int leave; };                    // refueler waits on `spot` until step `leave`
struct Win { int spot; int arr; int dep; };              // refueler present on `spot` during [arr, dep)

struct DayRec {
    vector<vector<int>> actions;         // per agent
    vector<int> endPos, endFuel;
    vector<uint16_t> stay;               // per cell
    int servings = 0;
    uint64_t brandMask = 0;
    vector<vector<int>> seqs;            // per agent: the spot sequence this day was planned from (seed for re-planning)
    vector<char> waits;
    // snapshot used to decide which agents must be re-planned when this day is revisited
    int refIdx = -2;
    vector<vector<uint16_t>> usage;      // per agent: road stays
    vector<uint64_t> visit;              // per agent: spots collected
    vector<uint8_t> statusUsed;          // road status of the day when it was planned
    vector<int> startPos, startFuel;
    vector<int> refPos;                  // refueler cell per step
    vector<Win> win0;
    vector<Stop> schedUsed;
    vector<vector<int>> intent;          // chase mode: per agent the actions planned without fuel limits
};

struct PlanResult {
    int refIdx = -1, hub = -1;
    int chase = 0;                       // 1: the refueler chases the patrols instead of following `sched`
    vector<vector<Stop>> sched;          // per day (empty when there is no refueler)
    vector<char> rdv;                    // per day: every patrol ends the day on the refueler's last stop
    vector<DayRec> days;
    int distinct = 0, dailySum = 0, servings = 0;
    int slack = 0;
    tuple<int, int, int> key() const { return make_tuple(distinct, dailySum, servings); }
    tuple<int, int, int, int> key2() const { return make_tuple(distinct, dailySum, servings, slack); }
    void finish() {
        static const int useSlack = getenv("HEX_SLACK") ? atoi(getenv("HEX_SLACK")) : 1;
        uint64_t all = 0;
        dailySum = 0; servings = 0; slack = 0;
        for (auto& d : days) {
            all |= d.brandMask; dailySum += __builtin_popcountll(d.brandMask); servings += d.servings;
            if (useSlack)
                for (int a = 0; a < (int)d.actions.size(); a++)
                    if (a != refIdx && !d.actions[a].empty() && d.actions[a].back() < 0) slack += min(40, -d.actions[a].back());
        }
        distinct = __builtin_popcountll(all);
    }
};

struct Planner {
    const Game& g;
    mt19937 rng;
    Params prm;
    int refIdx = -1;
    bool chaseOn = false;                 // plan of the current run uses a chasing refueler
    bool rdvOn = false, rdvTeam = false, rdvUsed = false;
    int rdvP = -1;
    vector<int> rdvFuel, rdvEndFuel;
    const vector<RdvM>* rdvIn = nullptr;
    mutable vector<RdvM> rdvOut;
    mutable int rdvEndF = 0;
    vector<pair<int, int>> rdvPlan;
    const vector<vector<Stop>>* sched = nullptr;
    const vector<char>* rdvFlags = nullptr;

    // static min-fuel trees to every spot
    vector<Tree> leanTree;

    // per-day context
    int day = 0, T0 = 0, T1 = 0;
    uint8_t status[MAXN], steps[MAXN];
    vector<uint16_t> zeroStay;
    const uint16_t* stayY = nullptr;      // yesterday's stays
    vector<int> refPos;                   // refueler cell at each step of today
    vector<Win> win[2];                   // refueler windows: today (exact) and tomorrow (estimate)
    vector<vector<Tree>> trees;           // [agent][spot]
    vector<vector<Tree>> treesF;          // [agent][spot] fast trees (only with g_fastMode)
    vector<vector<uint16_t>> usage;       // [agent][cell] stays produced today
    vector<uint64_t> visitMask;           // [agent] spots visited today
    vector<int> pos, fuel;
    bool haveDemand = false;              // road demand of the inherited plan for the next two days
    vector<float> dem1, dem2;             // passes per cell on day+1 / day+2
    vector<int> nextStay;                 // inherited stays on day+1

    // per-patrol planning matrices; node S = the patrol's start cell
    struct PCtx {
        int Dm[MAXS + 1][MAXS], Fm[MAXS + 1][MAXS], LF[MAXS + 1][MAXS], LT[MAXS + 1][MAXS];
        uint64_t Mk[MAXS + 1][MAXS];
        uint8_t NK[MAXS + 1][16], NKn[MAXS + 1];         // nearest spots of every node by the travel time of the day
        uint64_t NKm[MAXS + 1];                          // the same lists as bit masks
    };
    PCtx* cx = nullptr;
    vector<PCtx> ctxStore;                // one set of matrices per agent, so a team search can switch between patrols
    vector<int> ctxFuel, ctxPos;
    int (*Dm)[MAXS] = nullptr;
    int (*Fm)[MAXS] = nullptr;
    uint64_t (*Mk)[MAXS] = nullptr;
    int (*LF)[MAXS] = nullptr;            // min fuel from node to spot
    int (*LT)[MAXS] = nullptr;            // time of that min-fuel path today (only filled for stop spots)
    void useCtx(int p) { cx = &ctxStore[p]; Dm = ctxStore[p].Dm; Fm = ctxStore[p].Fm; Mk = ctxStore[p].Mk; LF = ctxStore[p].LF; LT = ctxStore[p].LT; }
    int DmF[MAXS + 1][MAXS], FmF[MAXS + 1][MAXS];
    uint64_t MkF[MAXS + 1][MAXS];
    double w0[MAXS];
    uint64_t needBrands = 0;
    uint64_t needTom = 0;                 // brands nobody else collects tomorrow in the inherited plan
    double bTom = 0;                      // value of such a brand tomorrow, relative to a new brand today
    const vector<uint64_t>* tomVisit = nullptr;   // per agent: spots collected tomorrow in the inherited plan
    int startFuel = 0;
    int pos_cur = 0;                      // start cell of the patrol being planned
    int pinSpot = -1;                     // when >= 0 the patrol must end today on this spot
    int endOvDay = -1, endOvP = -1, endOvSpot = -1;   // one move: patrol endOvP ends day endOvDay on this spot
    vector<int> tomSeq;                   // the patrol's route of tomorrow in the inherited plan
    double gammaTom = 0;                  // > 0: value the end of today by replaying tomSeq from it
    bool neutral = false;                 // forbid road use that would worsen the status of roads the
                                          // inherited plan uses on the next two days
    vector<int> oldTot, next2Stay;        // inherited stays of today / of day+2

    Planner(const Game& game, uint32_t seed) : g(game), rng(seed) {
        zeroStay.assign(g.N, 0);
        trees.assign(g.A, vector<Tree>(g.S));
        if (g_fastMode) treesF.assign(g.A, vector<Tree>(g.S));
        usage.assign(g.A, vector<uint16_t>(g.N, 0));
        visitMask.assign(g.A, 0);
        leanTree.resize(g.S);
        ctxStore.resize(g.A); ctxFuel.assign(g.A, 0); ctxPos.assign(g.A, 0);
        useCtx(0);
        static thread_local int cost[MAXN];
        static thread_local uint8_t one[MAXN];
        for (int c = 0; c < g.N; c++) { cost[c] = g.fuelc[c]; one[c] = 1; }
        for (int s = 0; s < g.S; s++) buildTree(g, g.spotCell[s], cost, one, leanTree[s]);
    }

    double rnd() { return uniform_real_distribution<double>(0, 1)(rng); }
    int rint(int n) { return (int)(rng() % (uint32_t)n); }

    // ---------------------------------------------------------------- route evaluation (matrix level)
    // seq: spot ids in visiting order (a spot may appear again for tomorrow).  waitEnd: at the end of today stay
    // on the current spot (free serving tomorrow morning) instead of starting a leg that cannot finish today.
    mutable int evT = 0;                  // time used today by the last evaluated route (T0 when it ran into tomorrow)
    double kapNow = 0;                    // value of a full tank at the end of today (g_kappa / g_kappaShort)
    double evalRoute(const vector<int>& seq, bool waitEnd, int& used, vector<Leg>* trace, uint64_t* visOut = nullptr) const {
        const int S = g.S;
        const bool lastDay = (T1 <= 0);
        const bool hasRef = refIdx >= 0 && !chaseOn;
        const bool rdv = rdvOn && chaseOn && refIdx >= 0 && g_ruleB && rdvIn;
        int cur = S, t = 0, dayIdx = 0, f = startFuel, fB = -1;
        if (rdv) {
            rdvOut = *rdvIn;
            f = pos_cur == pos[refIdx] ? g.fuelLimit : rdvFuel[rdvP];
        }
        uint64_t vis[2] = {0, 0};
        uint64_t mine = 0, mineTom = 0;
        double score = 0;
        auto fin = [&](double v) {
            evT = dayIdx ? T0 : t;
            if (rdv) rdvEndF = dayIdx ? fB : f;
            if (visOut) { visOut[0] = vis[0]; visOut[1] = vis[1]; }
            if (kapNow > 0 && v > -1e5) v += kapNow * max(0, dayIdx ? fB : f) / g.fuelLimit;   // fuel carried into tomorrow
            return v;
        };
        const double tk = prm.eps / (double)(T0 + max(T1, 1));
        const bool tomMode = gammaTom > 0 && pinSpot < 0 && !lastDay && !tomSeq.empty();
        const double wTom = tomMode ? gammaTom : prm.beta;
        int startSpot = g.spotAt[pos_cur];
        if (startSpot >= 0) vis[0] |= 1ULL << startSpot;   // collected by the morning rule, constant for all routes
        used = 0;
        auto collect = [&](uint64_t m) {
            uint64_t nw = m & ~vis[dayIdx];
            vis[dayIdx] |= m;
            while (nw) {
                int s = __builtin_ctzll(nw);
                nw &= nw - 1;
                if (dayIdx == 0) {
                    score += w0[s] * (1.0 - tk * t);
                    uint64_t bb = 1ULL << g.spotBrand[s];
                    if ((needBrands & bb) && !(mine & bb)) { mine |= bb; score += 1000.0; }
                } else {
                    score += wTom * (1.0 - tk * (T0 + t));
                    if (needTom) {
                        uint64_t bb = 1ULL << g.spotBrand[s];
                        if ((needTom & bb) && !(mineTom & bb)) { mineTom |= bb; score += 1000.0 * bTom; }
                    }
                }
            }
        };
        // refueler present on spot x at time tt of the current day?
        auto openAt = [&](int x, int tt) -> bool {
            for (const Win& w : win[dayIdx]) if (w.spot == x && w.arr <= tt && tt < w.dep) return true;
            return false;
        };
        // fuel that must remain after arriving on x at time tt so that some refueler stop is still reachable
        auto reserve = [&](int x, int tt) -> int {
            int best = BIGT;
            for (const Win& w : win[dayIdx]) if (w.dep > tt + 1) best = min(best, LF[x][w.spot]);
            if (best < BIGT) return best;
            if (dayIdx == 0 && !win[1].empty()) return LF[x][win[1][0].spot];
            if (!win[dayIdx].empty()) return LF[x][win[dayIdx].back().spot];
            return 0;
        };
        // returns false when the horizon ended
        bool finalLeg = false;
        bool curFast = false;
        const bool fastOn = g_fastMode > 0 && hasRef;
        auto leg = [&](int x, int tm, int fu, uint64_t m, bool lean, bool wantFuel) -> bool {
            if (pinSpot >= 0 && !finalLeg && t + tm + Dm[x][pinSpot] > T0) return false;
            if (dayIdx == 0 && t + tm > T0) {
                if (lastDay) return false;
                fB = f;
                if (waitEnd && cur < S) {
                    dayIdx = 1; t = 0;
                    if (rdv && g_rdvTomW < 0) f = BIGFUEL;
                    collect(1ULL << cur);                    // morning serving on the spot we wait on
                    if (tomMode) return true;                // tomorrow continues with the inherited route
                    t += tm;
                } else {
                    if (trace) trace->push_back({x, lean, wantFuel, curFast});  // partial leg, continues tomorrow
                    t = t + tm - T0;
                    dayIdx = 1;
                    if (rdv && g_rdvTomW < 0) f = BIGFUEL;
                }
                if (t > T1) return false;
            } else if (dayIdx == 1 && t + tm > T1) {
                return false;
            } else {
                t += tm;
                if (trace && dayIdx == 0) trace->push_back({x, lean, wantFuel, curFast});
            }
            f -= fu;
            cur = x;
            collect(m);
            return true;
        };
        auto meet = [&](int x) -> int {
            auto& sch = rdvOut;
            auto nodeOf = [&](int m) { return m < S ? m : S + 1 + rdvP; };
            auto earliest = [&](int mn, int ta, int& gap) {
                int best = INT32_MAX;
                for (int i = 0; i < (int)sch.size(); i++) {
                    int d1 = TD(sch[i].node, mn);
                    if (d1 >= BIGT) continue;
                    int tau = max(ta, sch[i].t + d1);
                    if (i + 1 < (int)sch.size()) {
                        int d2 = TD(mn, sch[i + 1].node);
                        if (d2 >= BIGT || tau + d2 > sch[i + 1].t) continue;
                    }
                    if (tau < best) { best = tau; gap = i; }
                }
                return best;
            };
            int candidates[MAXS + 1], nc = 0;
            auto add = [&](int m) {
                for (int i = 0; i < nc; i++) if (candidates[i] == m) return;
                candidates[nc++] = m;
            };
            add(cur);
            if (f >= Fm[cur][x]) add(x);
            for (int i = (int)sch.size() - 1; i >= 0; i--) if (sch[i].t <= t) {
                int h = sch[i].node;
                if (h < S && f >= Fm[cur][h]) add(h);
                break;
            }
            pair<int, int> detour[MAXS];
            int nd = 0, limit = max(0, min(S, g_rdvK));
            for (int h = 0; h < S; h++) {
                if (h == cur || h == x || f < Fm[cur][h] || Dm[cur][h] >= BIGT || Dm[h][x] >= BIGT) continue;
                int cost = Dm[cur][h] + Dm[h][x], j = nd;
                while (j > 0 && cost < detour[j - 1].first) j--;
                if (j >= limit) continue;
                for (int z = min(nd, limit - 1); z > j; z--) detour[z] = detour[z - 1];
                detour[j] = {cost, h};
                nd = min(nd + 1, limit);
            }
            for (int i = 0; i < nd; i++) add(detour[i].second);
            int bestM = -1, bestTau = 0, bestGap = -1;
            tuple<int, int, int> bestKey{INT32_MAX, INT32_MAX, INT32_MAX};
            for (int i = 0; i < nc; i++) {
                int m = candidates[i];
                int ta = t + (m == cur ? 0 : Dm[cur][m]);
                if (ta > T0 - 1) continue;
                int gap = -1, tau = earliest(nodeOf(m), ta, gap);
                if (tau > T0 - 1) continue;
                int onward = m == x ? 0 : Dm[m][x];
                auto key = make_tuple(tau + onward, tau - ta, tau);
                if (key < bestKey) { bestKey = key; bestM = m; bestTau = tau; bestGap = gap; }
            }
            if (bestM < 0) return 0;
            bool stayed = bestM == cur;
            if (!stayed && !leg(bestM, Dm[cur][bestM], Fm[cur][bestM], Mk[cur][bestM], false, true)) return -1;
            if (trace) {
                if (stayed) trace->push_back({cur < S ? cur : -1, false, true, false, bestTau});
                else trace->back().waitUntil = bestTau;
                g_rdvMeet++; g_rdvWait += bestTau - t;
            }
            t = bestTau; f = g.fuelLimit;
            sch.insert(sch.begin() + bestGap + 1, {nodeOf(bestM), bestTau});
            return 1;
        };
        if (hasRef && startSpot >= 0 && openAt(startSpot, 0)) f = g.fuelLimit;
        bool alive = true;
        // one element of a route; returns false when the route ends here
        auto visit = [&](int xe) -> bool {
            const int x = xe & (FASTBIT - 1);
            const bool wantFast = fastOn && g_fastMode >= 2 && (xe & FASTBIT);
            if (x == cur) return true;
            if (rdv && dayIdx == 0 && t + Dm[cur][x] <= T0 &&
                (f < Fm[cur][x] || f < g_rdvThr * g.fuelLimit)) {
                int r = meet(x);
                if (r < 0) return false;
                if (r == 0) {
                    if (trace) g_rdvFail++;
                    if (f < Fm[cur][x]) return true;
                }
                if (r == 1 && cur == x) return true;
            }
            // fast leg affordable (keeping the reserve)?
            auto fastOk = [&]() -> bool {
                int tA = t + DmF[cur][x];
                return f >= FmF[cur][x] + reserve(x, tA) + 2 || (f >= FmF[cur][x] && openAt(x, tA));
            };
            bool fast = wantFast && fastOk();
            if (hasRef && !fast) {
                int tArr = t + Dm[cur][x];
                int need = Fm[cur][x] + reserve(x, tArr) + 2;
                bool direct = f >= need || (f >= Fm[cur][x] && openAt(x, tArr));
                if (!direct) {
                    // go to the refueler stop that can be reached (and is open) earliest
                    int h = -1, hr = INT32_MAX, harr = 0;
                    int hmode = 0;                       // 0 regular, 1 lean, 2 fast
                    for (const Win& w : win[dayIdx]) {
                        bool ln = f < Fm[cur][w.spot];
                        if (ln && f < LF[cur][w.spot]) continue;
                        int md = ln ? 1 : 0;
                        int tm = (cur == w.spot) ? 0 : (ln ? LT[cur][w.spot] : Dm[cur][w.spot]);
                        // the tank is refilled on arrival: burn what is left on the faster path
                        if (fastOn && cur != w.spot && f >= FmF[cur][w.spot] && DmF[cur][w.spot] < tm) { tm = DmF[cur][w.spot]; md = 2; }
                        int ready = max(t + tm, w.arr);
                        if (ready >= w.dep - 1) continue;
                        if (ready < hr) { hr = ready; h = w.spot; hmode = md; harr = w.arr; }
                    }
                    if (h < 0) return false;             // stranded for today
                    int dayBefore = dayIdx;
                    if (cur != h) {
                        int tm = hmode == 1 ? LT[cur][h] : hmode == 2 ? DmF[cur][h] : Dm[cur][h];
                        int fu = hmode == 1 ? LF[cur][h] : hmode == 2 ? FmF[cur][h] : Fm[cur][h];
                        uint64_t m = hmode == 1 ? (1ULL << h) : hmode == 2 ? MkF[cur][h] : Mk[cur][h];
                        curFast = hmode == 2;
                        bool ok = leg(h, tm, fu, m, hmode == 1, true);
                        curFast = false;
                        if (!ok) return false;
                    }
                    if (dayIdx == dayBefore && t < harr) t = harr;
                    f = g.fuelLimit;
                    if (x == cur) return true;
                    fast = wantFast && fastOk();
                    if (!fast && f < Fm[cur][x] + reserve(x, t + Dm[cur][x]) + 2 && !openAt(x, t + Dm[cur][x])) return true;
                }
            } else if (rdv && dayIdx == 1 && g_rdvTomW >= 0 && f < Fm[cur][x]) {
                t += g_rdvTomW;                  // tomorrow's meeting is not planned yet: an estimated wait, then a full tank
                f = g.fuelLimit;
                if (t > T1) return false;
            } else if (!hasRef && f < Fm[cur][x] && !(rdv && dayIdx == 0 && t + Dm[cur][x] > T0)) {
                return true;                     // rdv: a leg into tomorrow may start on a short tank; tomorrow's estimated refill pays it
            }
            curFast = fast;
            bool ok = fast ? leg(x, DmF[cur][x], FmF[cur][x], MkF[cur][x], false, false)
                           : leg(x, Dm[cur][x], Fm[cur][x], Mk[cur][x], false, false);
            curFast = false;
            if (!ok) return false;
            if (hasRef && openAt(x, t)) f = g.fuelLimit;
            return true;
        };
        for (int i = 0; i < (int)seq.size() && alive; i++) {
            used = i + 1;
            if (!visit(seq[i])) { alive = false; break; }
            if (tomMode && dayIdx == 1) break;
        }
        if (tomMode && alive) {
            if (dayIdx == 0) {                                   // today's route is over: wait until the morning
                fB = f;
                dayIdx = 1; t = 0;
                if (cur < S) collect(1ULL << cur);
            }
            for (int x : tomSeq) if (!visit(x)) break;
            return fin(score);
        }
        if (pinSpot >= 0) {
            if (cur != pinSpot) {
                int tm = Dm[cur][pinSpot], fu = Fm[cur][pinSpot];
                if (t + tm > T0) return fin(-1e6);
                if (f < fu) score -= 300.0;
                finalLeg = true;
                leg(pinSpot, tm, fu, Mk[cur][pinSpot], false, false);
            }
            return fin(score + 1e-3 * max(f, 0) / g.fuelLimit);
        }
        if (dayIdx == 0 && !lastDay && cur < S) score += prm.beta;   // ends today on a spot: morning serving
        return fin(score);
    }

    // ---------------------------------------------------------------- exact executor for one agent
    void addAction(vector<int>& a, int v) const {
        if (v < 0 && !a.empty() && a.back() < 0) a.back() += v;
        else a.push_back(v);
    }
    void execPatrol(int p, const vector<Leg>& legs, vector<int>& actions, int& endPos, int& endFuel) {
        if (g_ruleB) { execPatrolB(p, legs, actions, endPos, endFuel); return; }
        vector<uint16_t>& st = usage[p];
        fill(st.begin(), st.end(), 0);
        actions.clear();
        int t = 0, c = pos[p], f = fuel[p];
        uint64_t vis = 0;
        if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
        const bool hasRef = refIdx >= 0 && !chaseOn;
        auto waitOne = [&]() {
            addAction(actions, -1);
            if (g.terr[c] == 1) st[c]++;
            if (hasRef && refPos[t] == c) f = g.fuelLimit;
            t++;
        };
        bool over = false;
        for (const Leg& lg : legs) {
            if (over) break;
            if (lg.target >= 0) {
                const Tree& tr = lg.lean ? leanTree[lg.target] : lg.fast ? treesF[p][lg.target] : trees[p][lg.target];
                int goal = g.spotCell[lg.target];
                while (c != goal) {
                    int v = tr.nxt[c];
                    if (v < 0) { over = true; break; }
                    int cost = steps[c], fc = g.fuelc[c];
                    if (t + cost > T0) { over = true; break; }
                    if (f < fc) {
                        if (hasRef && refPos[t] == c) { waitOne(); continue; }
                        over = true; break;
                    }
                    f -= fc;
                    if (hasRef)
                        for (int z = t; z < t + cost; z++)
                            if (refPos[z] == c) { f = g.fuelLimit; break; }
                    int dir = 0;
                    for (int k = 0; k < 6; k++) if (g.nbr[c][k] == v) dir = k;
                    addAction(actions, dir);
                    if (g.terr[c] == 1) st[c] += (uint16_t)cost;
                    t += cost;
                    c = v;
                    if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
                }
            }
            if (over) break;
            if (hasRef && lg.wantFuel) {
                // wait for the refueler if it is still on its way to this stop
                int until = -1;
                for (const Win& w : win[0]) if (w.spot == lg.target && w.dep > t) { until = w.arr; break; }
                while (t < T0 && t < until) waitOne();
                if (t < T0 && refPos[t] == c && f < g.fuelc[c]) waitOne();
            }
        }
        while (t < T0) waitOne();
        endPos = c; endFuel = f;
        visitMask[p] = vis;
    }
    // refueler cell at step boundary k (k < T0) when there is a refueler that stops for the patrols
    int refAtB(int k, bool hasRef) const { return (hasRef && k >= 0 && k < T0 && k < (int)refPos.size()) ? refPos[k] : -1; }
    void execPatrolB(int p, const vector<Leg>& legs, vector<int>& actions, int& endPos, int& endFuel) {
        vector<uint16_t>& st = usage[p];
        fill(st.begin(), st.end(), 0);
        actions.clear();
        const int F = g.fuelLimit;
        int t = 0, c = pos[p], f = fuel[p];
        uint64_t vis = 0;
        if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
        const bool hasRef = refIdx >= 0 && !chaseOn;
        if (refAtB(0, hasRef) == c) f = F;
        auto waitOne = [&]() {
            addAction(actions, -1);
            if (g.terr[c] == 1) st[c]++;
            t++;
            if (refAtB(t, hasRef) == c) f = F;
        };
        bool over = false;
        for (const Leg& lg : legs) {
            if (over) break;
            if (lg.target >= 0) {
                const Tree& tr = lg.lean ? leanTree[lg.target] : lg.fast ? treesF[p][lg.target] : trees[p][lg.target];
                int goal = g.spotCell[lg.target];
                while (c != goal) {
                    int v = tr.nxt[c];
                    if (v < 0) { over = true; break; }
                    int cost = steps[c], fc = g.fuelc[c];
                    if (t + cost > T0 || f < fc) { over = true; break; }
                    for (int z = t + 1; z < t + cost; z++) if (refAtB(z, hasRef) == c) { f = F; break; }
                    f -= fc;
                    int dir = 0;
                    for (int k = 0; k < 6; k++) if (g.nbr[c][k] == v) dir = k;
                    addAction(actions, dir);
                    if (g.terr[c] == 1) st[c] += (uint16_t)cost;
                    t += cost;
                    c = v;
                    if (refAtB(t, hasRef) == c) f = F;
                    if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
                }
            }
            if (over) break;
            if (hasRef && lg.wantFuel) {
                int until = -1;
                for (const Win& w : win[0]) if (w.spot == lg.target && w.dep > t) { until = w.arr; break; }
                while (t < T0 && t < until) waitOne();
            }
            while (t < T0 && t < lg.waitUntil) waitOne();
        }
        while (t < T0) waitOne();
        endPos = c; endFuel = f;
        visitMask[p] = vis;
    }
    // Replays an action list of a patrol with another start fuel (same road status, same refueler positions).
    // Returns the fuel at the end of the day, or -1 when the fuel runs out.
    int resimFuel(int c, int f, const vector<int>& actions) const {
        const bool hasRef = refIdx >= 0;
        int t = 0;
        if (g_ruleB) {
            const int F = g.fuelLimit;
            if (refAtB(0, hasRef) == c) f = F;
            for (int a : actions) {
                if (a < 0) {
                    for (int z = 0; z < -a; z++) { t++; if (refAtB(t, hasRef) == c) f = F; }
                } else {
                    int cost = steps[c], fc = g.fuelc[c];
                    if (f < fc) return -1;
                    for (int z = t + 1; z < t + cost; z++) if (refAtB(z, hasRef) == c) { f = F; break; }
                    f -= fc;
                    t += cost;
                    c = g.nbr[c][a];
                    if (refAtB(t, hasRef) == c) f = F;
                }
            }
            return f;
        }
        for (int a : actions) {
            if (a < 0) {
                if (hasRef)
                    for (int z = t; z < t - a && z < T0; z++)
                        if (refPos[z] == c) { f = g.fuelLimit; break; }
                t -= a;
            } else {
                int cost = steps[c], fc = g.fuelc[c];
                if (f < fc) return -1;
                f -= fc;
                if (hasRef)
                    for (int z = t; z < t + cost && z < T0; z++)
                        if (refPos[z] == c) { f = g.fuelLimit; break; }
                t += cost;
                c = g.nbr[c][a];
            }
        }
        return f;
    }
    // Replays the cell path of an inherited day under today's road status and refueler positions.  Succeeds when
    // the whole path still fits in the day and the fuel lasts; then the visits and the end cell are unchanged.
    bool replayPatrol(int p, const vector<int>& in, vector<int>& outAct, int& endFuel) {
        vector<uint16_t>& st = usage[p];
        fill(st.begin(), st.end(), 0);
        outAct.clear();
        const bool hasRef = refIdx >= 0 && !chaseOn;
        int t = 0, c = pos[p], f = fuel[p];
        size_t n = in.size();
        if (n && in[n - 1] < 0) n--;                             // trailing wait is recomputed
        if (g_ruleB) {
            const int F = g.fuelLimit;
            if (refAtB(0, hasRef) == c) f = F;
            for (size_t i = 0; i < n; i++) {
                int a = in[i];
                if (a < 0) {
                    for (int z = 0; z < -a; z++) {
                        if (t >= T0) return false;
                        if (g.terr[c] == 1) st[c]++;
                        t++;
                        if (refAtB(t, hasRef) == c) f = F;
                    }
                    addAction(outAct, a);
                } else {
                    int cost = steps[c], fc = g.fuelc[c];
                    if (t + cost > T0 || f < fc) return false;
                    int v = g.nbr[c][a];
                    if (v < 0) return false;
                    for (int z = t + 1; z < t + cost; z++) if (refAtB(z, hasRef) == c) { f = F; break; }
                    f -= fc;
                    if (g.terr[c] == 1) st[c] += (uint16_t)cost;
                    t += cost;
                    c = v;
                    if (refAtB(t, hasRef) == c) f = F;
                    addAction(outAct, a);
                }
            }
            while (t < T0) {
                addAction(outAct, -1);
                if (g.terr[c] == 1) st[c]++;
                t++;
                if (refAtB(t, hasRef) == c) f = F;
            }
            endFuel = f;
            return true;
        }
        for (size_t i = 0; i < n; i++) {
            int a = in[i];
            if (a < 0) {
                for (int z = 0; z < -a; z++) {
                    if (t >= T0) return false;
                    if (g.terr[c] == 1) st[c]++;
                    if (hasRef && refPos[t] == c) f = g.fuelLimit;
                    t++;
                }
                addAction(outAct, a);
            } else {
                int cost = steps[c], fc = g.fuelc[c];
                if (t + cost > T0 || f < fc) return false;
                int v = g.nbr[c][a];
                if (v < 0) return false;
                f -= fc;
                if (hasRef)
                    for (int z = t; z < t + cost; z++)
                        if (refPos[z] == c) { f = g.fuelLimit; break; }
                if (g.terr[c] == 1) st[c] += (uint16_t)cost;
                t += cost;
                c = v;
                addAction(outAct, a);
            }
        }
        while (t < T0) {
            addAction(outAct, -1);
            if (g.terr[c] == 1) st[c]++;
            if (hasRef && refPos[t] == c) f = g.fuelLimit;
            t++;
        }
        endFuel = f;
        return true;
    }
    // Drives the refueler through today's stops; fills refPos and win[0].
    void execRefueler(const vector<Stop>& stops, vector<int>& actions, int& endPos) {
        static thread_local int cost[MAXN];
        int a = refIdx;
        vector<uint16_t>& st = usage[a];
        fill(st.begin(), st.end(), 0);
        actions.clear();
        refPos.assign(T0, -1);
        win[0].clear();
        int t = 0, c = pos[a];
        for (int c2 = 0; c2 < g.N; c2++) cost[c2] = 4 * steps[c2] + (g.terr[c2] == 1 ? 12 : 0);
        Tree* tr = new Tree();
        for (size_t i = 0; i < stops.size() && t < T0; i++) {
            int goal = g.spotCell[stops[i].spot];
            if (c != goal) buildTree(g, goal, cost, steps, *tr);
            while (c != goal) {
                int v = tr->nxt[c];
                if (v < 0) break;
                int cs = steps[c];
                if (t + cs > T0) break;
                int dir = 0;
                for (int k = 0; k < 6; k++) if (g.nbr[c][k] == v) dir = k;
                addAction(actions, dir);
                if (g.terr[c] == 1) st[c] += (uint16_t)cs;
                for (int z = 0; z < cs; z++) refPos[t + z] = c;
                t += cs;
                c = v;
            }
            if (c != goal) break;
            int dep = (i + 1 == stops.size()) ? T0 : min(T0, max(t, stops[i].leave));
            win[0].push_back({stops[i].spot, t, dep});
            while (t < dep) {
                addAction(actions, -1);
                refPos[t] = c;
                t++;
            }
        }
        delete tr;
        while (t < T0) {
            addAction(actions, -1);
            refPos[t] = c;
            if (g.terr[c] == 1) st[c]++;
            t++;
        }
        endPos = c;
        visitMask[a] = 0;
    }
    // ---------------------------------------------------------------- chase mode
    vector<vector<int>> chCell, chFc;     // per agent: cell at every step / fuel paid at the step a move starts
    // Refueler route of today that intercepts the patrols on their (fuel-free) paths: always serves the patrol
    // that runs dry first, as early as possible once its tank is below g_chThr.  Fills refPos.
    void chaseRefueler(const vector<vector<int>>& acts, const vector<int>& rf, vector<int>& refAct, int& refEnd) {
        static thread_local int arrT[MAXN], par[MAXN], obj[MAXN];
        const int R = refIdx, T = T0, F = g.fuelLimit;
        chCell.resize(g.A); chFc.resize(g.A);
        vector<int> f(g.A, 0);
        for (int a = 0; a < g.A; a++) {
            if (a == R) continue;
            vector<int>& cl = chCell[a];
            vector<int>& fc = chFc[a];
            cl.assign(T, -1); fc.assign(T, 0);
            int c = pos[a], t = 0;
            for (int act : acts[a]) {
                if (t >= T) break;
                if (act < 0) { for (int z = 0; z < -act && t < T; z++) cl[t++] = c; continue; }
                int cs = steps[c];
                if (t + cs > T) break;
                fc[t] = g.fuelc[c];
                for (int z = 0; z < cs; z++) cl[t + z] = c;
                t += cs;
                c = g.nbr[c][act];
            }
            while (t < T) cl[t++] = c;
            f[a] = rf[a];
        }
        vector<uint16_t>& st = usage[R];
        fill(st.begin(), st.end(), 0);
        refAct.clear();
        refPos.assign(T, -1);
        int rc = pos[R], now = 0, tcur = 0;
        static thread_local int pu[MAXN];                       // road stays of the patrols today
        for (int c = 0; c < g.N; c++) pu[c] = 0;
        for (int a = 0; a < g.A; a++)
            if (a != R) for (int c = 0; c < g.N; c++) pu[c] += usage[a][c];
        auto stp = [&](int w) { return w < g.busy ? 1 : w < g.jam ? 2 : 4; };
        auto dijkstra = [&]() {
            for (int c = 0; c < g.N; c++) { obj[c] = INT32_MAX; arrT[c] = INT32_MAX; par[c] = -1; }
            priority_queue<pair<int, int>, vector<pair<int, int>>, greater<pair<int, int>>> pq;
            obj[rc] = 0; arrT[rc] = now;
            pq.push({0, rc});
            while (!pq.empty()) {
                auto [dv, c] = pq.top(); pq.pop();
                if (dv > obj[c]) continue;
                int w = 4 * steps[c];
                if (g.terr[c] == 1) {
                    w += g_chPen;
                    if (g_chLam > 0 && day + 1 < g.D) {
                        // extra steps the patrols of the next two days pay when this pass worsens the road status
                        const int a = steps[c], own = pu[c] + st[c];
                        const double d1 = haveDemand ? dem1[c] : (double)pu[c] / steps[c];
                        double h = 0;
                        if (d1 > 0) { int w1 = stayY[c] + own; h += d1 * (stp(w1 + a) - stp(w1)); }
                        if (day + 2 < g.D) {
                            const double d2 = haveDemand ? dem2[c] : d1;
                            if (d2 > 0) { int b = (haveDemand ? nextStay[c] : pu[c]) + own; h += d2 * (stp(b + a) - stp(b)); }
                        }
                        w += (int)lround(4.0 * g_chLam * h);
                    }
                }
                for (int k = 0; k < 6; k++) {
                    int n = g.nbr[c][k];
                    if (n < 0 || g.terr[n] == 3) continue;
                    if (dv + w < obj[n]) { obj[n] = dv + w; arrT[n] = arrT[c] + steps[c]; par[n] = c; pq.push({obj[n], n}); }
                }
            }
        };
        // drive along the tree towards `target` (as far as the day allows), then wait until step `until` (inclusive)
        auto moveTo = [&](int target, int until) {
            vector<int> path;
            for (int c = target; c != -1 && c != rc; c = par[c]) path.push_back(c);
            // spare time is spent on the last cell of the path that is not a road (waiting on a road congests it)
            int spare = g_chJit ? min(until, T - 1) - arrT[target] : 0;
            int waitAt = -2;                                       // index in path, -1 = the current cell
            if (spare > 0) {
                for (int i = 0; i < (int)path.size() && waitAt == -2; i++) if (g.terr[path[i]] != 1) waitAt = i;
                if (waitAt == -2 && g.terr[rc] != 1) waitAt = -1;
            }
            auto idle = [&](int n) {
                for (int z = 0; z < n && now < T; z++) { addAction(refAct, -1); if (g.terr[rc] == 1) st[rc]++; refPos[now++] = rc; }
            };
            if (waitAt == -1) idle(spare);
            for (int i = (int)path.size() - 1; i >= 0; i--) {
                int cs = steps[rc];
                if (now + cs > T) break;
                int dir = 0;
                for (int k = 0; k < 6; k++) if (g.nbr[rc][k] == path[i]) dir = k;
                addAction(refAct, dir);
                if (g.terr[rc] == 1) st[rc] += (uint16_t)cs;
                for (int z = 0; z < cs; z++) refPos[now + z] = rc;
                now += cs;
                rc = path[i];
                if (i == waitAt) idle(spare);
            }
            while (now <= until && now < T) {
                addAction(refAct, -1);
                if (g.terr[rc] == 1) st[rc]++;
                refPos[now++] = rc;
            }
        };
        // fuel of every patrol up to step t1 (exclusive); a patrol without fuel for its next move waits in place
        auto advance = [&](int t1) {
            for (int a = 0; a < g.A; a++) {
                if (a == R) continue;
                vector<int>& cl = chCell[a];
                vector<int>& fc = chFc[a];
                for (int t = tcur; t < t1; t++) {
                    if (fc[t] > f[a]) {
                        cl.insert(cl.begin() + t, cl[t]); cl.pop_back();
                        fc.insert(fc.begin() + t, 0); fc.pop_back();
                    }
                    f[a] -= fc[t];
                    if (refPos[t] == cl[t]) f[a] = F;
                }
            }
            tcur = t1;
        };
        while (now < T) {
            int best = -1, bestKey = INT32_MAX, bThr = 0, bDead = -1;
            for (int a = 0; a < g.A; a++) {
                if (a == R) continue;
                int ff = f[a], tthr = -1, dead = -1;
                for (int t = tcur; t < T; t++) {
                    if (chFc[a][t] > ff) { dead = t; if (tthr < 0) tthr = t; break; }
                    ff -= chFc[a][t];
                    if (tthr < 0 && ff <= g_chThr * F) tthr = t;
                }
                if (tthr < 0) continue;
                int key = dead >= 0 ? dead : T + ff;
                if (key < bestKey) { bestKey = key; best = a; bThr = tthr; bDead = dead; }
            }
            if (best < 0) break;
            dijkstra();
            const vector<int>& cl = chCell[best];
            int tm = -1;
            const int tEnd = bDead >= 0 ? bDead + 1 : T;
            for (int t = max(now, bThr); t < tEnd; t++)
                if (arrT[cl[t]] <= t) { tm = t; break; }
            if (g_chJit && tm >= 0 && g.terr[cl[tm]] == 1)
                for (int t = tm + 1; t < tEnd && t <= tm + g_chLook; t++)
                    if (g.terr[cl[t]] != 1 && arrT[cl[t]] <= t) { tm = t; break; }
            int target;
            if (tm >= 0) target = cl[tm];
            else if (bDead >= 0) { target = cl[bDead]; tm = max(arrT[target], bDead); }   // it will wait there
            else { target = cl[T - 1]; tm = T; }                                         // only reachable tomorrow
            if (arrT[target] == INT32_MAX) break;
            moveTo(target, tm);
            advance(min(now, T));
        }
        if (now < T) {
            // nobody needs fuel any more today: wait where the emptiest patrol ends its day
            advance(now);
            int best = -1, bf = (int)(0.8 * F);
            for (int a = 0; a < g.A; a++) {
                if (a == R) continue;
                int ff = f[a];
                for (int t = tcur; t < T; t++) ff -= chFc[a][t];
                if (ff < bf) { bf = ff; best = a; }
            }
            if (best >= 0 && chCell[best][T - 1] != rc) { dijkstra(); if (arrT[chCell[best][T - 1]] != INT32_MAX) moveTo(chCell[best][T - 1], T); }
            while (now < T) { addAction(refAct, -1); if (g.terr[rc] == 1) st[rc]++; refPos[now++] = rc; }
        }
        refEnd = rc;
        visitMask[R] = 0;
    }
    // ---------------------------------------------------------------- DP tanker schedule (HEX_TDP)
    // Meeting candidates are the stays of every patrol on a spot, at its start, at its end of day, or a wait of 3+
    // steps.  A meeting at step t refills after the moves started up to t are paid (the replay order of the server
    // model), so it is feasible when paid(t) <= fuel on hand and route cost - paid(t) <= tank.  One credited fill per
    // patrol; the DP over (served patrols, last meeting) keeps the earliest meeting step.  Every patrol whose route
    // needs more than its tank must be served, otherwise the greedy chase is used.  Fills refPos like chaseRefueler.
    uint32_t tdpMand = 0, tdpServ = 0;      // last DP: agents that need a fill / agents of the best servable subset of them
    vector<uint64_t> tkKey;                 // per day: hash of the step costs the cached refueler trees were built for
    vector<vector<Tree>> tkSpot;            // per day: refueler trees rooted at every spot
    int tkCost[MAXN];
    uint64_t tkCurKey = 0;
    int tkExDay = -1;
    uint64_t tkExKey = 0;
    vector<pair<int, unique_ptr<Tree>>> tkExtra;
    vector<const Tree*> tkNode;
    vector<int> tkCell;
    void prepTankNodes() {
        tankPrep();
        tkCell = g.spotCell;
        tkCell.push_back(pos[refIdx]);
        for (int a = 0; a < g.A; a++) tkCell.push_back(pos[a]);
        tkNode.clear();
        for (int cell : tkCell) tkNode.push_back(&tankTree(cell));
    }
    int TD(int u, int v) const { return tkNode[v]->tm[tkCell[u]]; }
    void tankPrep() {
        for (int c = 0; c < g.N; c++) tkCost[c] = 4 * steps[c] + (g.terr[c] == 1 ? g_chPen : 0);
        uint64_t key = 1469598103934665603ULL;
        for (int c = 0; c < g.N; c++) { key ^= steps[c]; key *= 1099511628211ULL; }
        if ((int)tkKey.size() != g.D) { tkKey.assign(g.D, 0); tkSpot.assign(g.D, {}); }
        if (tkKey[day] != key || (int)tkSpot[day].size() != g.S) {
            tkSpot[day].resize(g.S);
            for (int s = 0; s < g.S; s++) buildTree(g, g.spotCell[s], tkCost, steps, tkSpot[day][s]);
            tkKey[day] = key;
        }
        tkCurKey = key;
        if (tkExDay != day || tkExKey != key) {
            tkExtra.clear();
            tkExDay = day; tkExKey = key;
        }
    }
    const Tree& tankTree(int cell) {
        if (g.spotAt[cell] >= 0) return tkSpot[day][g.spotAt[cell]];
        for (auto& e : tkExtra) if (e.first == cell) return *e.second;
        auto tr = make_unique<Tree>();
        buildTree(g, cell, tkCost, steps, *tr);
        tkExtra.emplace_back(cell, move(tr));
        return *tkExtra.back().second;
    }
    // Follow the decoded meetings, optionally ending beside a patrol with little fuel left.
    void tankDrive(const vector<pair<int, int>>& plan, int goal, vector<int>& refAct, int& refEnd) {
        const int R = refIdx, T = T0;
        // ---- execute: follow the refueler trees, spend spare time off the road, meet at the planned step
        vector<uint16_t>& st = usage[R];
        fill(st.begin(), st.end(), 0);
        refAct.clear();
        refPos.assign(T, -1);
        int rc = pos[R], now = 0;
        auto idle = [&](int n) {
            for (int z = 0; z < n && now < T; z++) { addAction(refAct, -1); if (g.terr[rc] == 1) st[rc]++; refPos[now++] = rc; }
        };
        auto goTo = [&](int target, int until) {          // be on `target` during step `until` (or as soon as possible)
            const Tree& tr = tankTree(target);
            if (tr.tm[rc] >= BIGT) return;
            vector<int> path;
            for (int c = rc, gd = 0; c != target && c >= 0 && gd < MAXN; c = tr.nxt[c], gd++) path.push_back(c);
            int spare = until - (now + (int)tr.tm[rc]);
            if (spare > 0) {
                int waitAt = -1;
                for (int i = 0; i < (int)path.size(); i++) if (g.terr[path[i]] != 1) { waitAt = i; break; }
                if (waitAt < 0) waitAt = (int)path.size();               // wait on the meeting cell itself
                for (int i = 0; i < (int)path.size(); i++) {
                    if (i == waitAt) idle(spare);
                    const int c = path[i], nx = tr.nxt[c], cs = steps[c];
                    if (now + cs > T) return;
                    int dir = 0;
                    for (int k = 0; k < 6; k++) if (g.nbr[c][k] == nx) dir = k;
                    addAction(refAct, dir);
                    if (g.terr[c] == 1) st[c] += (uint16_t)cs;
                    for (int z = 0; z < cs; z++) refPos[now + z] = c;
                    now += cs;
                    rc = nx;
                }
                if (waitAt == (int)path.size()) idle(spare);
            } else {
                for (int i = 0; i < (int)path.size(); i++) {
                    const int c = path[i], nx = tr.nxt[c], cs = steps[c];
                    if (now + cs > T) return;
                    int dir = 0;
                    for (int k = 0; k < 6; k++) if (g.nbr[c][k] == nx) dir = k;
                    addAction(refAct, dir);
                    if (g.terr[c] == 1) st[c] += (uint16_t)cs;
                    for (int z = 0; z < cs; z++) refPos[now + z] = c;
                    now += cs;
                    rc = nx;
                }
            }
            if (now < until && rc == target) idle(until - now);
        };
        for (auto& [cell, tc] : plan) goTo(cell, tc);
        if (now < T) {
            if (goal >= 0 && goal != rc && tankTree(goal).tm[rc] <= T - now) goTo(goal, T - 1);
            idle(T - now);
        }
        refEnd = rc;
        visitMask[R] = 0;
    }
    bool dpRefueler(const vector<vector<int>>& acts, const vector<int>& rf, vector<int>& refAct, int& refEnd) {
        tankPrep();
        const int R = refIdx, T = T0, F = g.fuelLimit;
        g_tdpCalls++;
        // timelines of the planned (fuel-free) patrol routes
        struct Cand { int k, cell, lo, hi; };
        int pat[8], np = 0, C[8], have[8];
        static thread_local vector<int> cl[8], cum[8], cumStart[8];
        vector<Cand> K;
        int mand = 0;
        for (int a = 0; a < g.A && np < 8; a++) {
            if (a == R) continue;
            const int k = np++;
            pat[k] = a;
            vector<int>& L = cl[k];
            vector<int>& U = cum[k];
            L.assign(T, -1); U.assign(T, 0);
            int c = pos[a], t = 0;
            for (int act : acts[a]) {
                if (t >= T) break;
                if (act < 0) { for (int z = 0; z < -act && t < T; z++) L[t++] = c; continue; }
                int cs = steps[c];
                if (t + cs > T) break;
                U[t] = g.fuelc[c];
                for (int z = 0; z < cs; z++) L[t + z] = c;
                t += cs;
                c = g.nbr[c][act];
            }
            while (t < T) L[t++] = c;
            static thread_local vector<int> Dn;                // charge of the moves completed by boundary z
            if (g_ruleB) {
                Dn.assign(T + 1, 0);
                for (int z = 0; z < T; z++) if (U[z]) { int e = z + steps[L[z]]; if (e <= T) Dn[e] += U[z]; }
                for (int z = 1; z <= T; z++) Dn[z] += Dn[z - 1];
            }
            for (int z = 1; z < T; z++) U[z] += U[z - 1];
            if (g_ruleB) {
                // cum[k] = charge already made at boundary k; "started" check uses U[k-1]
                static thread_local vector<int> Us;
                Us.assign(T, 0);
                for (int z = 0; z < T; z++) Us[z] = z > 0 ? U[z - 1] : 0;
                for (int z = 0; z < T; z++) { int dn = Dn[z]; U[z] = dn; }
                cumStart[k] = Us;
            }
            C[k] = T > 0 ? (g_ruleB ? Dn[T] : U[T - 1]) : 0;
            have[k] = rf[a];
            if (C[k] > have[k]) { mand |= 1 << k; g_tdpMand++; }
            if (C[k] > have[k] + F) { g_tdpTwo++; g_tdpBack++; tdpMand = 1u << a; tdpServ = 0; return false; }   // needs two fills
            for (int t0 = 0; t0 < T;) {
                int u = t0;
                while (u + 1 < T && L[u + 1] == L[t0]) u++;
                const int cell = L[t0];
                if (g.spotAt[cell] >= 0 || t0 == 0 || u == T - 1 || u - t0 + 1 >= 3) {
                    int lo = t0, hi = u;
                    while (lo <= hi && C[k] - U[lo] > F) lo++;
                    if (g_ruleB) { while (hi >= lo && cumStart[k][hi] > have[k]) hi--; }
                    else while (hi >= lo && U[hi] > have[k]) hi--;
                    if (lo <= hi) K.push_back({k, cell, lo, hi});
                }
                t0 = u + 1;
            }
        }
        g_tdpCand += (long long)K.size();
        const int NK = (int)K.size(), M = 1 << np;
        if (NK > 160) { g_tdpBack++; return false; }
        // DP: earliest meeting step for (mask, last candidate); value = sum of end-fuel gains
        static thread_local vector<int> bt, par;
        static thread_local vector<double> gv;
        bt.assign((size_t)M * NK, INT32_MAX); par.assign((size_t)M * NK, -1); gv.assign((size_t)M * NK, -1e18);
        auto gainAt = [&](const Cand& q, int t) { return (double)(F - (C[q.k] - cum[q.k][t])) - (double)(have[q.k] - C[q.k]); };
        const int r0 = pos[R];
        for (int j = 0; j < NK; j++) {
            const Cand& q = K[j];
            int tau = tankTree(q.cell).tm[r0];
            if (tau >= BIGT) continue;
            int tc = max(tau, q.lo);
            if (tc > q.hi) continue;
            size_t id = (size_t)(1 << q.k) * NK + j;
            bt[id] = tc; gv[id] = gainAt(q, tc);
        }
        for (int m = 1; m < M; m++)
            for (int i = 0; i < NK; i++) {
                size_t id = (size_t)m * NK + i;
                if (bt[id] == INT32_MAX) continue;
                const int ci = K[i].cell, ti = bt[id];
                for (int j = 0; j < NK; j++) {
                    const Cand& q = K[j];
                    if (m >> q.k & 1) continue;
                    if (q.hi < ti) continue;
                    int tm = tankTree(q.cell).tm[ci];
                    if (tm >= BIGT) continue;
                    int tc = max(ti + tm, q.lo);
                    if (tc > q.hi) continue;
                    size_t jd = (size_t)(m | 1 << q.k) * NK + j;
                    double v = gv[id] + gainAt(q, tc);
                    if (tc < bt[jd] || (tc == bt[jd] && v > gv[jd])) { bt[jd] = tc; gv[jd] = v; par[jd] = (int)id; }
                }
            }
        // best final state: all mandatory patrols served, most fuel left, then fewest meetings, then earliest
        long long best = -1;
        double bv = -1e18;
        if (mand == 0) bv = 0;                       // serving nobody is allowed
        for (int m = 1; m < M; m++) {
            if ((m & mand) != mand) continue;
            for (int i = 0; i < NK; i++) {
                size_t id = (size_t)m * NK + i;
                if (bt[id] == INT32_MAX) continue;
                double v = gv[id] - 0.01 * __builtin_popcount(m) - 1e-4 * bt[id];
                if (v > bv) { bv = v; best = (long long)id; }
            }
        }
        tdpMand = 0; tdpServ = 0;
        for (int k = 0; k < np; k++) if (mand >> k & 1) tdpMand |= 1u << pat[k];
        if (best < 0 && mand != 0) {
            // largest servable subset of the patrols that need fuel (most of them, then most fuel left)
            int bc = -1; double bg = -1e18; int bm = 0;
            for (int m = 1; m < M; m++)
                for (int i = 0; i < NK; i++) {
                    size_t id = (size_t)m * NK + i;
                    if (bt[id] == INT32_MAX) continue;
                    int c = __builtin_popcount(m & mand);
                    if (c > bc || (c == bc && gv[id] > bg)) { bc = c; bg = gv[id]; bm = m & mand; }
                }
            for (int k = 0; k < np; k++) if (bm >> k & 1) tdpServ |= 1u << pat[k];
            g_tdpBack++;
            return false;
        }
        vector<pair<int, int>> plan;                 // (cell, meeting step) in order
        for (long long id = best; id >= 0; id = par[id]) plan.push_back({K[id % NK].cell, bt[id]});
        reverse(plan.begin(), plan.end());
        g_tdpOk++; g_tdpFills += (long long)plan.size();
        int goal = -1;
        // nobody needs fuel any more today: go where the emptiest patrol ends its day, if it is reachable
        int bestA = -1, bf = (int)(0.8 * F);
        for (int k = 0; k < np; k++) {
            bool served = false;
            for (auto& pc : plan) for (const Cand& q : K) if (q.k == k && q.cell == pc.first && q.lo <= pc.second && pc.second <= q.hi) served = true;
            int ef = served ? F : have[k] - C[k];
            if (ef < bf) { bf = ef; bestA = k; }
        }
        if (bestA >= 0) goal = cl[bestA][T - 1];
        tankDrive(plan, goal, refAct, refEnd);
        return true;
    }
    // Exact replay of a fuel-free action list with the real tank: without fuel for the next move the patrol waits
    // for the refueler; whatever no longer fits in the day is dropped.
    void realPatrol(int p, const vector<int>& in, int f, vector<int>& outAct, int& endPos, int& endFuel) {
        vector<uint16_t>& st = usage[p];
        fill(st.begin(), st.end(), 0);
        outAct.clear();
        int t = 0, c = pos[p];
        uint64_t vis = 0;
        if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
        if (g_ruleB) {
            const int F = g.fuelLimit;
            if (refAtB(0, true) == c) f = F;
            auto waitB = [&]() {
                addAction(outAct, -1);
                if (g.terr[c] == 1) st[c]++;
                t++;
                if (refAtB(t, true) == c) f = F;
            };
            for (int a : in) {
                if (t >= T0) break;
                if (a < 0) { for (int z = 0; z < -a && t < T0; z++) waitB(); continue; }
                int cost = steps[c], fc = g.fuelc[c];
                while (t < T0 && f < fc) { waitB(); g_fuelWait++; }
                if (t + cost > T0) break;
                for (int z = t + 1; z < t + cost; z++) if (refAtB(z, true) == c) { f = F; break; }
                f -= fc;
                addAction(outAct, a);
                if (g.terr[c] == 1) st[c] += (uint16_t)cost;
                t += cost;
                c = g.nbr[c][a];
                if (refAtB(t, true) == c) f = F;
                if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
            }
            while (t < T0) waitB();
            endPos = c; endFuel = f;
            visitMask[p] = vis;
            return;
        }
        auto waitOne = [&]() {
            addAction(outAct, -1);
            if (g.terr[c] == 1) st[c]++;
            if (refPos[t] == c) f = g.fuelLimit;
            t++;
        };
        for (int a : in) {
            if (t >= T0) break;
            if (a < 0) { for (int z = 0; z < -a && t < T0; z++) waitOne(); continue; }
            int cost = steps[c], fc = g.fuelc[c];
            while (t < T0 && f < fc) { waitOne(); g_fuelWait++; }
            if (t + cost > T0) break;
            f -= fc;
            for (int z = t; z < t + cost; z++)
                if (refPos[z] == c) { f = g.fuelLimit; break; }
            addAction(outAct, a);
            if (g.terr[c] == 1) st[c] += (uint16_t)cost;
            t += cost;
            c = g.nbr[c][a];
            if (g.spotAt[c] >= 0) vis |= 1ULL << g.spotAt[c];
        }
        while (t < T0) waitOne();
        endPos = c; endFuel = f;
        visitMask[p] = vis;
    }
    // Rough windows for tomorrow (used only by the look-ahead part of the route evaluation).
    void estimateTomorrow(const vector<Stop>& stops, int refEndCell) {
        win[1].clear();
        int t = 0, c = refEndCell;
        for (size_t i = 0; i < stops.size(); i++) {
            int goal = g.spotCell[stops[i].spot];
            if (c != goal) {
                int r1 = c / g.W, c1 = c % g.W, r2 = goal / g.W, c2 = goal % g.W;
                t += 2 * (abs(r1 - r2) + abs(c1 - c2)) + 4;     // crude travel-time estimate
            }
            if (t >= T1) break;
            int dep = (i + 1 == stops.size()) ? T1 : min(T1, max(t, stops[i].leave));
            win[1].push_back({stops[i].spot, t, dep});
            t = dep;
            c = goal;
        }
    }

    // ---------------------------------------------------------------- one patrol: trees, matrices, SA
    void buildPatrolTrees(int p) {
        static thread_local int cost[MAXN];
        static thread_local int others[MAXN];
        const bool useDem = haveDemand && prm.lam > 0;
        const bool neu = neutral && haveDemand && (int)oldTot.size() == g.N;
        const bool priced = (day + 1 < g.D) && (prm.cB > 0 || prm.cJ > 0 || useDem || neu);
        auto stp = [&](int w) { return w < g.busy ? 1 : w < g.jam ? 2 : 4; };
        if (priced) {
            for (int c = 0; c < g.N; c++) others[c] = 0;
            for (int q = 0; q < g.A; q++) {
                if (q == p) continue;
                const vector<uint16_t>& u = usage[q];
                for (int c = 0; c < g.N; c++) others[c] += u[c];
            }
        }
        int mu = prm.mu;
        if (g_muDay[day] >= 0) mu = g_muDay[day];
        else if (g_muK != 0) {
            double mt = 0;
            for (int e = 0; e < g.D; e++) mt += g.T[e];
            mt /= g.D;
            mu = max(0, min(16, (int)lround(prm.mu * pow(g.T[day] / mt, g_muK))));
        }
        for (int c = 0; c < g.N; c++) {
            int v = 4 * steps[c] + mu * g.fuelc[c];
            if (g.terr[c] == 1 && status[c] > 0 && day + 1 < g.D) v += prm.cR * status[c];
            if (g.terr[c] == 1 && (g_restMask >> day & 1)) v += g_restP;     // rest the roads for the coming short days
            if (priced && g.terr[c] == 1) {
                int a = steps[c];
                int w1 = stayY[c] + others[c];
                if (w1 < g.busy && w1 + a >= g.busy) v += prm.cB;
                if (w1 < g.jam && w1 + a >= g.jam) v += prm.cJ;
                if (day + 2 < g.D) {
                    int w2 = others[c];
                    double extra = 0;
                    if (w2 < g.busy && w2 + a >= g.busy) extra += prm.cB;
                    if (w2 < g.jam && w2 + a >= g.jam) extra += prm.cJ;
                    v += (int)lround(prm.g2 * extra);
                }
                if (useDem) {
                    double h = 0;
                    if (dem1[c] > 0) h += dem1[c] * (stp(w1 + a) - stp(w1));
                    if (dem2[c] > 0) { int b = nextStay[c] + others[c]; h += dem2[c] * (stp(b + a) - stp(b)); }
                    v += (int)lround(4.0 * prm.lam * h);
                }
            }
            if (neu && g.terr[c] == 1) {
                int a = steps[c], oth = others[c];
                if (nextStay[c] > 0 && stp(stayY[c] + oth + a) > stp(stayY[c] + oldTot[c])) v += 100000;
                else if (next2Stay[c] > 0 && stp(oth + a + nextStay[c]) > stp(oldTot[c] + nextStay[c])) v += 100000;
            }
            cost[c] = v;
        }
        for (int s = 0; s < g.S; s++) buildTree(g, g.spotCell[s], cost, steps, trees[p][s]);
        if (g_fastMode && refIdx >= 0) {
            for (int c = 0; c < g.N; c++) cost[c] += (g_fastMu - mu) * g.fuelc[c];
            for (int s = 0; s < g.S; s++) buildTree(g, g.spotCell[s], cost, steps, treesF[p][s]);
        }
    }
    void buildMatrices(int p) {
        const int S = g.S;
        useCtx(p);
        pos_cur = pos[p];
        uint64_t stopSpots = 0;
        for (int k = 0; k < 2; k++) for (const Win& w : win[k]) stopSpots |= 1ULL << w.spot;
        for (int a = 0; a <= S; a++) {
            int ca = a < S ? g.spotCell[a] : pos_cur;
            for (int b = 0; b < S; b++) {
                const Tree& tr = trees[p][b];
                Dm[a][b] = tr.tm[ca];
                Fm[a][b] = tr.fu[ca];
                uint64_t m = 0;
                int c = ca, guard = 0;
                while (c != g.spotCell[b] && tr.nxt[c] >= 0 && guard++ < MAXN) {
                    c = tr.nxt[c];
                    if (g.spotAt[c] >= 0) m |= 1ULL << g.spotAt[c];
                }
                Mk[a][b] = m | (1ULL << b);
                if (g_fastMode && refIdx >= 0) {
                    const Tree& tf = treesF[p][b];
                    DmF[a][b] = tf.tm[ca];
                    FmF[a][b] = tf.fu[ca];
                    uint64_t mf = 0;
                    int cf = ca, gf = 0;
                    while (cf != g.spotCell[b] && tf.nxt[cf] >= 0 && gf++ < MAXN) {
                        cf = tf.nxt[cf];
                        if (g.spotAt[cf] >= 0) mf |= 1ULL << g.spotAt[cf];
                    }
                    MkF[a][b] = mf | (1ULL << b);
                }
                LF[a][b] = leanTree[b].fu[ca];
                LT[a][b] = BIGT;
                if (stopSpots >> b & 1) {
                    int tm = 0, c2 = ca, gd = 0;
                    const Tree& lt = leanTree[b];
                    while (c2 != g.spotCell[b] && lt.nxt[c2] >= 0 && gd++ < MAXN) { tm += steps[c2]; c2 = lt.nxt[c2]; }
                    LT[a][b] = tm;
                }
            }
        }
        if (g_knnPct > 0) {
            for (int a = 0; a <= S; a++) {
                int idx[MAXS], n = 0;
                for (int b = 0; b < S; b++) if (b != a && Dm[a][b] < BIGT) idx[n++] = b;
                const int k = min(n, g_knnK);
                partial_sort(idx, idx + k, idx + n, [&](int u, int v) { return Dm[a][u] < Dm[a][v]; });
                cx->NKn[a] = (uint8_t)k;
                cx->NKm[a] = 0;
                for (int i = 0; i < k; i++) { cx->NK[a][i] = (uint8_t)idx[i]; cx->NKm[a] |= 1ULL << idx[i]; }
            }
        }
        startFuel = fuel[p];
        if (!chaseOn && refIdx >= 0 && pos[refIdx] == pos[p] && (g_ruleB || fuel[p] >= g.fuelc[pos[p]])) startFuel = g.fuelLimit;
        uint64_t otherBrands = 0;
        for (int s = 0; s < S; s++) {
            int cnt = 0;
            for (int q = 0; q < g.A; q++)
                if (q != p && q != refIdx && (visitMask[q] >> s & 1)) cnt++;
            w0[s] = cnt < g.spotStock[s] ? 1.0 : 0.0;
        }
        for (int q = 0; q < g.A; q++) {
            if (q == p || q == refIdx) continue;
            uint64_t m = visitMask[q];
            while (m) { int s = __builtin_ctzll(m); m &= m - 1; otherBrands |= 1ULL << g.spotBrand[s]; }
        }
        uint64_t allB = g.B >= 64 ? ~0ULL : ((1ULL << g.B) - 1);
        needBrands = allB & ~otherBrands;
        needTom = 0;
        if (bTom > 0 && tomVisit && T1 > 0) {
            uint64_t ob = 0;
            for (int q = 0; q < g.A; q++) {
                if (q == p || q == refIdx) continue;
                uint64_t m = (*tomVisit)[q];
                while (m) { int s = __builtin_ctzll(m); m &= m - 1; ob |= 1ULL << g.spotBrand[s]; }
            }
            needTom = allB & ~ob;
        }
        ctxFuel[p] = startFuel;
        ctxPos[p] = pos_cur;
    }
    vector<int> greedySeq() {
        const int S = g.S;
        vector<int> seq;
        int cur = S, t = 0, d = 0;
        uint64_t vis = 0;
        int horizon = T0 + max(0, T1);
        int total = 0;
        while (total < horizon + 20 && (int)seq.size() < 2 * S) {
            int best = -1, bd = INT32_MAX;
            for (int s = 0; s < S; s++) {
                if (vis >> s & 1) continue;
                if (s == cur) continue;
                if (Dm[cur][s] < bd) { bd = Dm[cur][s]; best = s; }
            }
            if (best < 0 || bd >= BIGT) {
                if (d == 0) { d = 1; vis = 0; continue; }
                break;
            }
            t += bd; total += bd;
            if (d == 0 && t > T0) { d = 1; t -= T0; vis = 0; }
            vis |= Mk[cur][best];
            seq.push_back(best);
            cur = best;
        }
        return seq;
    }
    // seeds: other candidate sequences (e.g. the routes of patrols planned earlier today)
    void planPatrol(int p, vector<int>& seq, bool& waitEnd, const vector<vector<int>>& seeds) {
        buildPatrolTrees(p);
        buildMatrices(p);
        const int S = g.S;
        if (pinSpot >= 0 && Dm[S][pinSpot] > T0) pinSpot = -1;      // the old end spot is out of reach today
        int used = 0;
        const bool inherited = !seq.empty();
        {
            vector<int> gs = greedySeq();
            double bs = -1e18;
            vector<int> pick;
            bool pw = true;
            auto consider = [&](const vector<int>& c) {
                if (c.empty()) return;
                for (int w = 0; w < 2; w++) {
                    int u = 0;
                    double sc = evalRoute(c, w != 0, u, nullptr);
                    if (sc > bs) { bs = sc; pick = c; pw = w != 0; }
                }
            };
            consider(gs);
            consider(seq);
            for (const auto& sd : seeds) consider(sd);
            seq = pick;
            waitEnd = pw;
        }
        double cur = evalRoute(seq, waitEnd, used, nullptr);
        vector<int> best = seq, cand;
        bool bestWait = waitEnd;
        double bestScore = cur;
        const double Tstart = inherited ? prm.t0 : 1.0, Tend = 0.03;
        const int iters = prm.iters;
        const bool fm2 = g_fastMode >= 2 && refIdx >= 0;
        static const int fmPct = getenv("HEX_FASTPCT") ? atoi(getenv("HEX_FASTPCT")) : 10;
        for (int it = 0; it < iters; it++) {
            double temp = Tstart * pow(Tend / Tstart, (double)it / iters);
            cand = seq;
            bool cw = waitEnd;
            int n = (int)cand.size();
            int lim = min(n, used + 2);
            int mv = rint(100);
            auto cnt = [&](int s) { int k = 0; for (int v : cand) if ((v & (FASTBIT - 1)) == s) k++; return k; };
            if (fm2 && lim >= 1 && rint(100) < fmPct) {
                cand[rint(lim)] ^= FASTBIT;              // switch one leg between the regular and the fast path
            } else if (mv < 30 || n < 2) {
                // insert a spot, biased towards spots near its predecessor
                int i = rint(lim + 1);
                int prev = i > 0 ? (cand[i - 1] & (FASTBIT - 1)) : S;
                int s;
                if (rint(100) < g_knnPct) {                      // a spot near the predecessor or near the successor
                    const int anchor = (i < n && rint(2)) ? (cand[i] & (FASTBIT - 1)) : prev;
                    if (cx->NKn[anchor] == 0) continue;
                    s = cx->NK[anchor][rint(cx->NKn[anchor])];
                } else {
                    s = rint(S);
                    for (int k = 0; k < 2; k++) { int s2 = rint(S); if (Dm[prev][s2] < Dm[prev][s]) s = s2; }
                }
                if (cnt(s) >= 2) continue;
                cand.insert(cand.begin() + i, s);
            } else if (mv < 45) {
                int i = rint(lim);
                cand.erase(cand.begin() + i);
            } else if (mv < 60) {
                int i = rint(lim), j = rint(lim);
                if (i == j) continue;
                swap(cand[i], cand[j]);
            } else if (mv < 75) {
                int i = rint(lim), j = rint(lim);
                if (i > j) swap(i, j);
                if (i == j) continue;
                reverse(cand.begin() + i, cand.begin() + j + 1);
            } else if (mv < 92) {
                int i = rint(lim), j = rint(lim);
                int v = cand[i];
                if (rint(100) < g_knnPct) {                      // move the visit next to one of its near spots
                    const uint64_t m = cx->NKm[v & (FASTBIT - 1)];
                    int at[MAXS * 2], c = 0;
                    for (int t = 0; t < lim && c < MAXS * 2; t++) if (t != i && (m >> (cand[t] & (FASTBIT - 1)) & 1)) at[c++] = t;
                    if (!c) continue;
                    j = at[rint(c)];
                    if (j > i) j--;
                    j += rint(2);
                } else if (i == j) continue;
                cand.erase(cand.begin() + i);
                cand.insert(cand.begin() + j, v);
            } else if (mv < 96) {
                int i = rint(lim);
                int s = rint(S);
                if (rint(100) < g_knnPct) {
                    const int anchor = i > 0 ? (cand[i - 1] & (FASTBIT - 1)) : S;
                    if (cx->NKn[anchor] == 0) continue;
                    s = cx->NK[anchor][rint(cx->NKn[anchor])];
                }
                if (cnt(s) >= 2) continue;
                cand[i] = s;
            } else {
                cw = !cw;
            }
            int u2 = 0;
            double sc = evalRoute(cand, cw, u2, nullptr);
            double delta = sc - cur;
            if (delta >= 0 || rnd() < exp(delta / temp)) {
                seq.swap(cand);
                waitEnd = cw;
                cur = sc;
                used = u2;
                if (cur > bestScore) { bestScore = cur; best = seq; bestWait = waitEnd; }
            }
        }
        seq = best;
        waitEnd = bestWait;
    }

    // Beam construction of the routes of several patrols of one day, used instead of the patrol-by-patrol search.
    // A state holds one route per patrol; a child appends to one route a spot whose brand nobody collects yet today
    // (among the beamK nearest such spots to the route's end).  States of one depth are ranked by the brands of the
    // team, then the servings, minus beamLam per step of time the routes use; the result is the state with the best
    // team objective (as in planTeam) met anywhere in the beam.  Matrices of every patrol must be built.
    int beamDay = -1;                     // the day whose re-plan uses the beam (one move of the outer search)
    long long beamNodes = 0;
    void planBeam(const vector<int>& order, vector<vector<int>>& seqs, vector<char>& waits, const vector<int>& pins,
                  uint64_t fixed0, uint64_t fixed1) {
        const int S = g.S, n = (int)order.size();
        static const int beamW = getenv("HEX_BEAMW") ? atoi(getenv("HEX_BEAMW")) : 24;
        static const int beamK = getenv("HEX_BEAMK") ? atoi(getenv("HEX_BEAMK")) : 5;
        static const double beamLam = getenv("HEX_BEAMLAM") ? atof(getenv("HEX_BEAMLAM")) : 1.0;
        static const double teamTom = getenv("HEX_TEAMTOM") ? atof(getenv("HEX_TEAMTOM")) : 0.5;
        static const double teamBW = getenv("HEX_TEAMBW") ? atof(getenv("HEX_TEAMBW")) : 1000.0;
        for (int x = 0; x < S; x++) w0[x] = 1.0;
        needBrands = 0;
        needTom = 0;
        auto brandsOf = [&](uint64_t m) {
            uint64_t b = 0;
            while (m) { int x = __builtin_ctzll(m); m &= m - 1; b |= 1ULL << g.spotBrand[x]; }
            return b;
        };
        struct Node { vector<vector<int>> sq; vector<double> sc; vector<uint64_t> v0, v1; vector<int> et; double key = 0, tot = 0; uint64_t h = 0; };
        auto evalK = [&](int k, const vector<int>& sq, double& sc, uint64_t& v0, uint64_t& v1, int& et) {
            const int p = order[k];
            useCtx(p);
            startFuel = ctxFuel[p]; pos_cur = ctxPos[p]; pinSpot = pins[p];
            int used = 0;
            uint64_t v[2];
            sc = evalRoute(sq, true, used, nullptr, v);
            v0 = v[0]; v1 = v[1]; et = evT;
        };
        auto score = [&](Node& z) {
            uint64_t u0 = fixed0, u1 = fixed1;
            double sum = 0, tm = 0;
            for (int k = 0; k < n; k++) { u0 |= z.v0[k]; u1 |= z.v1[k]; sum += z.sc[k]; tm += z.et[k]; }
            const double b0 = __builtin_popcountll(brandsOf(u0)), b1 = __builtin_popcountll(brandsOf(u1));
            z.tot = teamBW * b0 + (T1 > 0 ? teamBW * teamTom * b1 : 0.0) + sum;
            z.key = teamBW * b0 + sum - beamLam * tm;
        };
        Node root;
        root.sq.assign(n, {}); root.sc.assign(n, 0); root.v0.assign(n, 0); root.v1.assign(n, 0); root.et.assign(n, 0);
        for (int k = 0; k < n; k++) evalK(k, root.sq[k], root.sc[k], root.v0[k], root.v1[k], root.et[k]);
        score(root);
        Node best = root;
        vector<Node> beam{root}, kids;
        vector<pair<double, int>> rank;
        unordered_set<uint64_t> seen;
        for (int depth = 0; depth < 3 * S && !beam.empty(); depth++) {
            kids.clear();
            for (const Node& z : beam) {
                uint64_t u0 = fixed0;
                for (int k = 0; k < n; k++) u0 |= z.v0[k];
                const uint64_t have = brandsOf(u0);
                for (int k = 0; k < n; k++) {
                    if (z.sc[k] < -1e5) continue;
                    const int p = order[k];
                    const int last = z.sq[k].empty() ? S : z.sq[k].back();
                    const auto& D = ctxStore[p].Dm;
                    int cand[MAXS], c = 0;
                    for (int x = 0; x < S; x++)
                        if (x != last && !(have >> g.spotBrand[x] & 1) && D[last][x] < BIGT && z.et[k] + D[last][x] <= T0) cand[c++] = x;
                    const int kk = min(c, beamK);
                    partial_sort(cand, cand + kk, cand + c, [&](int a, int b) { return D[last][a] < D[last][b]; });
                    for (int i = 0; i < kk; i++) {
                        Node ch = z;
                        ch.sq[k].push_back(cand[i]);
                        evalK(k, ch.sq[k], ch.sc[k], ch.v0[k], ch.v1[k], ch.et[k]);
                        beamNodes++;
                        if (ch.sc[k] < -1e5 || !(ch.v0[k] >> cand[i] & 1)) continue;   // not collected today
                        score(ch);
                        uint64_t h = 1469598103934665603ULL;
                        for (int k2 = 0; k2 < n; k2++) {
                            vector<int> srt = ch.sq[k2];
                            sort(srt.begin(), srt.end());
                            h = (h ^ (uint64_t)(k2 + 1)) * 1099511628211ULL;
                            for (int x : srt) h = (h ^ (uint64_t)(x + 7)) * 1099511628211ULL;
                            h = (h ^ (uint64_t)(ch.sq[k2].empty() ? S : ch.sq[k2].back())) * 1099511628211ULL;
                        }
                        ch.h = h;
                        if (ch.tot > best.tot) best = ch;
                        kids.push_back(move(ch));
                    }
                }
            }
            rank.clear();
            for (int i = 0; i < (int)kids.size(); i++) rank.push_back({kids[i].key + 1e-6 * rnd(), i});
            sort(rank.begin(), rank.end(), greater<pair<double, int>>());
            seen.clear();
            beam.clear();
            for (const auto& e : rank) {
                if ((int)beam.size() >= beamW) break;
                if (!seen.insert(kids[e.second].h).second) continue;
                beam.push_back(move(kids[e.second]));
            }
        }
        for (int k = 0; k < n; k++) { seqs[order[k]] = best.sq[k]; waits[order[k]] = 1; }
        pinSpot = -1;
    }

    // Ruin-and-recreate with a beam, starting from the inherited routes of the patrols in `order`: remove a few visits
    // (random ones, a geographic cluster, or a segment of one route), then insert spots of brands that nobody collects
    // today, one per step; a step tries the beamM uncovered spots with the cheapest insertion (time detour) at their
    // two cheapest positions.  States are ranked like planBeam; the result is the best team objective met anywhere,
    // the unruined routes included.  Matrices of every patrol in `order` must be built.
    int ibeamDay = -1;                    // one move: the team plan of this day is repaired by the insertion beam
    int ibeamPDay = -1;                   // one move: the single patrol re-planned on this day is repaired by it
    long long ibNodes = 0;
    void planIBeam(const vector<int>& order, vector<vector<int>>& seqs, vector<char>& waits, const vector<int>& pins,
                   uint64_t fixed0, uint64_t fixed1) {
        const int S = g.S, n = (int)order.size(), MK = FASTBIT - 1;
        static const int W = getenv("HEX_IBW") ? atoi(getenv("HEX_IBW")) : 8;
        static const int M = getenv("HEX_IBM") ? atoi(getenv("HEX_IBM")) : 6;
        static const int Q = getenv("HEX_IBQ") ? atoi(getenv("HEX_IBQ")) : 4;
        static const double lam = getenv("HEX_IBLAM") ? atof(getenv("HEX_IBLAM")) : 1.0;
        static const double teamTom = getenv("HEX_TEAMTOM") ? atof(getenv("HEX_TEAMTOM")) : 0.5;
        static const double teamBW = getenv("HEX_TEAMBW") ? atof(getenv("HEX_TEAMBW")) : 1000.0;
        for (int x = 0; x < S; x++) w0[x] = 1.0;
        needBrands = 0;
        needTom = 0;
        auto brandsOf = [&](uint64_t m) {
            uint64_t b = 0;
            while (m) { int x = __builtin_ctzll(m); m &= m - 1; b |= 1ULL << g.spotBrand[x]; }
            return b;
        };
        struct Node { vector<vector<int>> sq; vector<double> sc; vector<uint64_t> v0, v1; vector<int> et, us; double key = 0, tot = 0; uint64_t h = 0; };
        auto evalK = [&](int k, Node& z) {
            const int pp = order[k];
            useCtx(pp);
            startFuel = ctxFuel[pp]; pos_cur = ctxPos[pp]; pinSpot = pins[pp];
            int used = 0;
            uint64_t v[2];
            z.sc[k] = evalRoute(z.sq[k], true, used, nullptr, v);
            z.v0[k] = v[0]; z.v1[k] = v[1]; z.et[k] = evT; z.us[k] = used;
            ibNodes++;
        };
        auto score = [&](Node& z) {
            uint64_t u0 = fixed0, u1 = fixed1;
            double sum = 0, tm = 0;
            for (int k = 0; k < n; k++) { u0 |= z.v0[k]; u1 |= z.v1[k]; sum += z.sc[k]; tm += z.et[k]; }
            const double b0 = __builtin_popcountll(brandsOf(u0)), b1 = __builtin_popcountll(brandsOf(u1));
            z.tot = teamBW * b0 + (T1 > 0 ? teamBW * teamTom * b1 : 0.0) + sum;
            z.key = teamBW * b0 + sum - lam * tm;
        };
        auto hashOf = [&](const Node& z) {
            uint64_t h = 1469598103934665603ULL;
            for (int k = 0; k < n; k++) {
                h = (h ^ (uint64_t)(k + 1)) * 1099511628211ULL;
                for (int x : z.sq[k]) h = (h ^ (uint64_t)(x + 7)) * 1099511628211ULL;
            }
            return h;
        };
        Node orig;
        orig.sq.resize(n); orig.sc.assign(n, 0); orig.v0.assign(n, 0); orig.v1.assign(n, 0); orig.et.assign(n, 0); orig.us.assign(n, 0);
        for (int k = 0; k < n; k++) {
            orig.sq[k] = seqs[order[k]];
            evalK(k, orig);
        }
        score(orig);
        Node best = orig;
        // ---- ruin
        Node z0 = orig;
        vector<pair<int, int>> el;                       // (route, index) of the visits of today
        for (int k = 0; k < n; k++) for (int i = 0; i < min((int)z0.sq[k].size(), z0.us[k]); i++) el.push_back({k, i});
        if (!el.empty()) {
            const int q = 1 + rint(max(1, Q));
            vector<char> del(el.size(), 0);
            const int how = rint(3);
            if (how == 0) {                              // random visits
                for (int t = 0; t < q; t++) del[rint((int)el.size())] = 1;
            } else if (how == 1) {                       // the visits nearest to a random one
                const auto c = el[rint((int)el.size())];
                const int cs = z0.sq[c.first][c.second] & MK;
                useCtx(order[c.first]);
                vector<pair<int, int>> dd;
                for (int e = 0; e < (int)el.size(); e++) dd.push_back({Dm[cs][z0.sq[el[e].first][el[e].second] & MK], e});
                sort(dd.begin(), dd.end());
                for (int t = 0; t < q && t < (int)dd.size(); t++) del[dd[t].second] = 1;
            } else {                                     // a segment of one route
                const auto c = el[rint((int)el.size())];
                for (int e = 0; e < (int)el.size(); e++)
                    if (el[e].first == c.first && el[e].second >= c.second && el[e].second < c.second + q) del[e] = 1;
            }
            for (int k = 0; k < n; k++) {
                vector<int> nw;
                for (int i = 0; i < (int)z0.sq[k].size(); i++) {
                    bool rm = false;
                    for (int e = 0; e < (int)el.size(); e++) if (del[e] && el[e].first == k && el[e].second == i) { rm = true; break; }
                    if (!rm) nw.push_back(z0.sq[k][i]);
                }
                if (nw.size() != z0.sq[k].size()) { z0.sq[k] = nw; evalK(k, z0); }
            }
            score(z0);
            if (z0.tot > best.tot) best = z0;
        }
        // ---- recreate
        vector<Node> beam{z0}, kids;
        vector<pair<double, int>> rank;
        unordered_set<uint64_t> seen;
        struct Ins { int d, x, k, i; };
        for (int depth = 0; depth < 2 * S && !beam.empty(); depth++) {
            kids.clear();
            for (const Node& z : beam) {
                uint64_t u0 = fixed0;
                for (int k = 0; k < n; k++) u0 |= z.v0[k];
                const uint64_t have = brandsOf(u0);
                vector<Ins> cand;                        // per spot its two cheapest insertions
                for (int x = 0; x < S; x++) {
                    if (have >> g.spotBrand[x] & 1) continue;
                    Ins b1{INT32_MAX, x, -1, -1}, b2{INT32_MAX, x, -1, -1};
                    for (int k = 0; k < n; k++) {
                        if (z.sc[k] < -1e5) continue;
                        const auto& D = ctxStore[order[k]].Dm;
                        const vector<int>& sq = z.sq[k];
                        const int lim = min((int)sq.size(), z.us[k] + 1);
                        for (int i = 0; i <= lim; i++) {
                            const int a = i > 0 ? (sq[i - 1] & MK) : S;
                            const int nx = i < (int)sq.size() ? (sq[i] & MK) : -1;
                            if (a == x || nx == x) continue;
                            if (D[a][x] >= BIGT) continue;
                            int dl = D[a][x];
                            if (nx >= 0) dl += D[x][nx] - D[a][nx];
                            if (dl < b1.d) { b2 = b1; b1 = {dl, x, k, i}; } else if (dl < b2.d) b2 = {dl, x, k, i};
                        }
                    }
                    if (b1.k >= 0) cand.push_back(b1);
                    if (b2.k >= 0) cand.push_back(b2);
                }
                sort(cand.begin(), cand.end(), [](const Ins& a, const Ins& b) { return a.d < b.d; });
                int spotsUsed = 0;
                uint64_t took = 0;
                for (const Ins& c : cand) {
                    if (!(took >> c.x & 1)) { if (spotsUsed >= M) continue; took |= 1ULL << c.x; spotsUsed++; }
                    Node ch = z;
                    ch.sq[c.k].insert(ch.sq[c.k].begin() + c.i, c.x);
                    evalK(c.k, ch);
                    if (ch.sc[c.k] < -1e5 || !(ch.v0[c.k] >> c.x & 1)) continue;   // not collected today
                    score(ch);
                    ch.h = hashOf(ch);
                    if (ch.tot > best.tot) best = ch;
                    kids.push_back(move(ch));
                }
            }
            rank.clear();
            for (int i = 0; i < (int)kids.size(); i++) rank.push_back({kids[i].key + 1e-6 * rnd(), i});
            sort(rank.begin(), rank.end(), greater<pair<double, int>>());
            seen.clear();
            beam.clear();
            for (const auto& e : rank) {
                if ((int)beam.size() >= W) break;
                if (!seen.insert(kids[e.second].h).second) continue;
                beam.push_back(move(kids[e.second]));
            }
        }
        for (int k = 0; k < n; k++) { seqs[order[k]] = best.sq[k]; waits[order[k]] = 1; }
        pinSpot = -1;
    }

    // Zone planning of one day ("cluster first, route second").  Groups of spots that may overlap: sectors around the
    // refueler (or the centre of the spots) seen from it, balls of the k spots nearest to a spot by travel time,
    // clusters of random partitions into as many parts as patrols, and the inherited routes.  For every patrol and
    // group an open route from the patrol's start through the group (cheapest insertion + 2-opt by the patrol's travel
    // times of today) is evaluated with evalRoute, which keeps only what the day allows.  Each patrol keeps its zoneM
    // best distinct routes; then one route per patrol is chosen by a bounded enumeration that maximises the team
    // objective of planTeam (brands today, weighted brands tomorrow, servings).  Matrices of every patrol must be built.
    int zoneDay = -1;                     // one move: the team plan of this day starts from the zone planning
    long long zoneRoutes = 0;
    void planZone(const vector<int>& order, vector<vector<int>>& seqs, vector<char>& waits, const vector<int>& pins,
                  uint64_t fixed0, uint64_t fixed1) {
        const int S = g.S, n = (int)order.size(), MK = FASTBIT - 1;
        static const int zoneM = getenv("HEX_ZM") ? atoi(getenv("HEX_ZM")) : 24;
        static const int zoneR = getenv("HEX_ZR") ? atoi(getenv("HEX_ZR")) : 8;          // random partitions
        static const int zoneMax = getenv("HEX_ZMAX") ? atoi(getenv("HEX_ZMAX")) : 16;   // largest group
        // generators (HEX_ZGEN bits): 1 sectors, 2 balls, 4 random partitions, 8 segments of giant tours,
        // 16 every group also through the refueler's place, 32 every group also ending on its farthest spot
        static const int zgen = getenv("HEX_ZGEN") ? atoi(getenv("HEX_ZGEN")) : 7;
        static const int zoneGT = getenv("HEX_ZGT") ? atoi(getenv("HEX_ZGT")) : 4;       // giant tours
        static const double teamTom = getenv("HEX_TEAMTOM") ? atof(getenv("HEX_TEAMTOM")) : 0.5;
        static const double teamBW = getenv("HEX_TEAMBW") ? atof(getenv("HEX_TEAMBW")) : 1000.0;
        for (int x = 0; x < S; x++) w0[x] = 1.0;
        needBrands = 0;
        needTom = 0;
        auto brandsOf = [&](uint64_t m) {
            uint64_t b = 0;
            while (m) { int x = __builtin_ctzll(m); m &= m - 1; b |= 1ULL << g.spotBrand[x]; }
            return b;
        };
        // ---- groups
        const auto& D0 = ctxStore[order[0]].Dm;
        auto dsym = [&](int a, int b) { return min(BIGT, (D0[a][b] + D0[b][a]) / 2); };
        double X[MAXS], Y[MAXS], cxp = 0, cyp = 0;
        for (int x = 0; x < S; x++) {
            const int r = g.spotCell[x] / g.W, c = g.spotCell[x] % g.W;
            X[x] = c + (r % 2 == 0 ? 0.5 : 0.0); Y[x] = r * 0.866;
            cxp += X[x]; cyp += Y[x];
        }
        cxp /= S; cyp /= S;
        if (refIdx >= 0 && !refPos.empty()) {
            const int r = refPos[0] / g.W, c = refPos[0] % g.W;
            cxp = c + (r % 2 == 0 ? 0.5 : 0.0); cyp = r * 0.866;
        }
        vector<uint64_t> groups;
        auto addG = [&](uint64_t m) { if (m && __builtin_popcountll(m) <= zoneMax) groups.push_back(m); };
        if (zgen & 1) {
            vector<pair<double, int>> ang;
            for (int x = 0; x < S; x++) ang.push_back({atan2(Y[x] - cyp, X[x] - cxp), x});
            sort(ang.begin(), ang.end());
            const int base = max(2, S / max(1, n));
            const int lens[3] = {base - 1, base + 1, base + 3};
            for (int i = 0; i < S; i++)
                for (int L : lens) {
                    uint64_t m = 0;
                    for (int j = 0; j < L && j < S; j++) m |= 1ULL << ang[(i + j) % S].second;
                    addG(m);
                }
        }
        for (int c = 0; c < S && (zgen & 2); c++) {
            int idx[MAXS];
            for (int x = 0; x < S; x++) idx[x] = x;
            sort(idx, idx + S, [&](int a, int b) { return dsym(c, a) < dsym(c, b); });
            for (int k : {4, 7, 10}) {
                uint64_t m = 0;
                for (int j = 0; j < k && j < S; j++) m |= 1ULL << idx[j];
                addG(m);
            }
        }
        for (int rr = 0; rr < ((zgen & 4) ? zoneR : 0); rr++) {
            vector<int> ctr{rint(S)};                       // randomised farthest-point seeding
            while ((int)ctr.size() < n) {
                int bx = -1; double bv = -1;
                for (int x = 0; x < S; x++) {
                    int dm = BIGT;
                    for (int c : ctr) dm = min(dm, dsym(c, x));
                    const double v = dm * (0.5 + rnd());
                    if (v > bv) { bv = v; bx = x; }
                }
                ctr.push_back(bx);
            }
            vector<uint64_t> part(n, 0);
            for (int x = 0; x < S; x++) {
                int b1 = 0, b2 = -1;
                for (int k = 1; k < n; k++) if (dsym(ctr[k], x) < dsym(ctr[b1], x)) b1 = k;
                for (int k = 0; k < n; k++) if (k != b1 && (b2 < 0 || dsym(ctr[k], x) < dsym(ctr[b2], x))) b2 = k;
                part[b1] |= 1ULL << x;
                if (b2 >= 0 && dsym(ctr[b2], x) <= 1.25 * dsym(ctr[b1], x) + 2) part[b2] |= 1ULL << x;   // overlap
            }
            for (uint64_t m : part) addG(m);
        }
        // giant tours (one cycle through every spot: randomised nearest neighbour + 2-opt) cut into overlapping
        // segments; a segment is tried in its own order both ways and also as a group
        vector<vector<int>> segs;
        for (int tt = 0; tt < ((zgen & 8) ? zoneGT : 0); tt++) {
            vector<int> tour{rint(S)};
            uint64_t inT = 1ULL << tour[0];
            while ((int)tour.size() < S) {
                int bx = -1; double bd = 1e18;
                for (int x = 0; x < S; x++) {
                    if (inT >> x & 1) continue;
                    const double v = dsym(tour.back(), x) * (1.0 + 0.3 * rnd());
                    if (v < bd) { bd = v; bx = x; }
                }
                tour.push_back(bx); inT |= 1ULL << bx;
            }
            for (int pass = 0; pass < 6; pass++) {
                bool imp = false;
                for (int i = 1; i + 1 < S; i++)
                    for (int j = i + 1; j < S; j++) {
                        const int a = tour[i - 1], b = tour[i], c = tour[j], e = tour[(j + 1) % S];
                        if (dsym(a, c) + dsym(b, e) < dsym(a, b) + dsym(c, e)) { reverse(tour.begin() + i, tour.begin() + j + 1); imp = true; }
                    }
                if (!imp) break;
            }
            const int base = max(2, S / max(1, n));
            for (int i = 0; i < S; i++)
                for (int L : {base - 1, base + 1, base + 3}) {
                    vector<int> sg;
                    uint64_t m = 0;
                    for (int j = 0; j < L && j < S; j++) { sg.push_back(tour[(i + j) % S]); m |= 1ULL << sg.back(); }
                    addG(m);
                    segs.push_back(sg);
                    reverse(sg.begin(), sg.end());
                    segs.push_back(sg);
                }
        }
        sort(groups.begin(), groups.end());
        groups.erase(unique(groups.begin(), groups.end()), groups.end());
        // the refueler's place of today (where it stays longest) and the spot nearest to the centre
        int hubSp = -1, cenSp = 0;
        if (refIdx >= 0 && !refPos.empty() && (zgen & 16)) {
            unordered_map<int, int> cnt;
            int bc = -1;
            for (int c : refPos) if (++cnt[c] > bc && g.spotAt[c] >= 0) { bc = cnt[c]; hubSp = g.spotAt[c]; }
        }
        {
            double bd = 1e18;
            for (int x = 0; x < S; x++) { const double v = (X[x] - cxp) * (X[x] - cxp) + (Y[x] - cyp) * (Y[x] - cyp); if (v < bd) { bd = v; cenSp = x; } }
        }
        // ---- routes
        struct Cand { vector<int> sq; double sc; uint64_t v0, v1, b0, b1; };
        vector<vector<Cand>> pool(n);
        vector<int> path, best2;
        for (int k = 0; k < n; k++) {
            const int pp = order[k];
            useCtx(pp);
            startFuel = ctxFuel[pp]; pos_cur = ctxPos[pp]; pinSpot = pins[pp];
            const auto& D = ctxStore[pp].Dm;
            vector<Cand> cs;
            auto evalC = [&](const vector<int>& sq) {
                int used = 0;
                uint64_t v[2];
                const double sc = evalRoute(sq, true, used, nullptr, v);
                zoneRoutes++;
                if (sc < -1e5) return;
                vector<int> cut(sq.begin(), sq.begin() + min((int)sq.size(), used));
                cs.push_back({cut, sc, v[0], v[1], brandsOf(v[0]), brandsOf(v[1])});
            };
            if (!seqs[pp].empty()) evalC(seqs[pp]);
            auto pathCost = [&](const vector<int>& q) {
                int t = 0, a = S;
                for (int x : q) { t += D[a][x]; a = x; }
                return t;
            };
            // open route from the start through G (cheapest insertion + 2-opt); endFix >= 0: that spot comes last
            auto build = [&](uint64_t G, int endFix) {
                path.clear();
                uint64_t left = G;
                if (pinSpot >= 0) left &= ~(1ULL << pinSpot);
                if (endFix >= 0) left &= ~(1ULL << endFix);
                bool bad = false;
                while (left) {                              // cheapest insertion
                    int bx = -1, bi = -1, bc = INT32_MAX;
                    for (uint64_t m = left; m; m &= m - 1) {
                        const int x = __builtin_ctzll(m);
                        for (int i = 0; i <= (int)path.size(); i++) {
                            const int a = i > 0 ? path[i - 1] : S;
                            if (D[a][x] >= BIGT) continue;
                            int c = D[a][x];
                            if (i < (int)path.size()) c += D[x][path[i]] - D[a][path[i]];
                            if (c < bc) { bc = c; bx = x; bi = i; }
                        }
                    }
                    if (bx < 0) { bad = true; break; }
                    path.insert(path.begin() + bi, bx);
                    left &= ~(1ULL << bx);
                }
                if (endFix >= 0) path.push_back(endFix);
                if (bad || path.empty()) return false;
                const int top = (int)path.size() - (endFix >= 0 ? 1 : 0);
                int cur = pathCost(path);                   // 2-opt on the open path
                for (int pass = 0; pass < 3; pass++) {
                    bool imp = false;
                    for (int i = 0; i + 1 < top; i++)
                        for (int j = i + 1; j < top; j++) {
                            reverse(path.begin() + i, path.begin() + j + 1);
                            const int c = pathCost(path);
                            if (c < cur) { cur = c; imp = true; }
                            else reverse(path.begin() + i, path.begin() + j + 1);
                        }
                    if (!imp) break;
                }
                return true;
            };
            for (uint64_t G : groups) {
                if (build(G, -1)) evalC(path);
                if (hubSp >= 0 && !(G >> hubSp & 1) && build(G | 1ULL << hubSp, -1)) evalC(path);   // a petal through the refueler
                if (zgen & 32) {                                                                    // park on the far end overnight
                    int e = -1;
                    for (uint64_t m = G; m; m &= m - 1) { const int x = __builtin_ctzll(m); if (x != pinSpot && (e < 0 || dsym(cenSp, x) > dsym(cenSp, e))) e = x; }
                    if (e >= 0 && __builtin_popcountll(G) > 1 && build(G, e)) evalC(path);
                }
            }
            for (const auto& sg : segs) evalC(sg);
            // distinct visit sets, best first by (new brands, score)
            const uint64_t fb = brandsOf(fixed0);
            sort(cs.begin(), cs.end(), [&](const Cand& a, const Cand& b) {
                const double ka = 1000.0 * __builtin_popcountll(a.b0 & ~fb) + a.sc, kb = 1000.0 * __builtin_popcountll(b.b0 & ~fb) + b.sc;
                return ka > kb;
            });
            unordered_set<uint64_t> seenV;
            for (Cand& c : cs) {
                if ((int)pool[k].size() >= zoneM) break;
                if (!seenV.insert(c.v0 * 1000003ULL ^ c.v1).second) continue;
                pool[k].push_back(move(c));
            }
            if (pool[k].empty()) { pinSpot = -1; return; }   // nothing feasible: keep the inherited routes
        }
        // ---- choose one route per patrol
        const uint64_t f0b = brandsOf(fixed0), f1b = brandsOf(fixed1);
        vector<double> maxSc(n + 1, 0);
        vector<uint64_t> uni0(n + 1, 0), uni1(n + 1, 0);
        for (int k = n - 1; k >= 0; k--) {
            double ms = -1e18;
            uint64_t u0 = 0, u1 = 0;
            for (const Cand& c : pool[k]) { ms = max(ms, c.sc); u0 |= c.b0; u1 |= c.b1; }
            maxSc[k] = maxSc[k + 1] + ms;
            uni0[k] = uni0[k + 1] | u0;
            uni1[k] = uni1[k + 1] | u1;
        }
        const double wTom = T1 > 0 ? teamBW * teamTom : 0.0;
        double bestV = -1e18;
        vector<int> pick(n, 0), bestPick(n, 0);
        long long nodes = 0;
        function<void(int, uint64_t, uint64_t, double)> dfs = [&](int k, uint64_t b0, uint64_t b1, double sum) {
            if (++nodes > 3000000) return;
            if (k == n) {
                const double v = teamBW * __builtin_popcountll(b0) + wTom * __builtin_popcountll(b1) + sum;
                if (v > bestV) { bestV = v; bestPick = pick; }
                return;
            }
            const double ub = teamBW * __builtin_popcountll(b0 | uni0[k]) + wTom * __builtin_popcountll(b1 | uni1[k]) + sum + maxSc[k];
            if (ub <= bestV) return;
            for (int i = 0; i < (int)pool[k].size(); i++) {
                pick[k] = i;
                dfs(k + 1, b0 | pool[k][i].b0, b1 | pool[k][i].b1, sum + pool[k][i].sc);
            }
        };
        dfs(0, f0b, f1b, 0.0);
        for (int k = 0; k < n; k++) {
            seqs[order[k]] = pool[k][bestPick[k]].sq;
            waits[order[k]] = 1;
        }
        pinSpot = -1;
    }

    // ---------------------------------------------------------------- fleet brand cover of one day
    // For every patrol the spot sets it can visit today are enumerated exactly (forward Held-Karp labels keyed by
    // (set, last spot), least time first, on the patrol's travel times of today).  Feasible sets are downward
    // closed, so the fleet covers a set of brands iff the brands can be split among the patrols with every share
    // feasible.  A depth-first search assigns one brand at a time (the one with the fewest options first), checks a
    // grown share with one table lookup and prices it by fuel (a soft budget: the fuel on hand); brands nobody can
    // take are dropped.  The cheapest fleets with the fewest drops are scored like planZone and the best becomes the
    // start of the team search.  Matrices of every patrol must be built.
    template <typename V> struct FMap {
        vector<uint64_t> keys;
        vector<V> vals;
        size_t cnt = 0, msk = 0;
        static size_t mix(uint64_t x) {
            x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33; x *= 0xc4ceb9fe1a85ec53ULL; x ^= x >> 33;
            return (size_t)x;
        }
        void clear() { if (cnt) fill(keys.begin(), keys.end(), 0ULL); cnt = 0; }
        void grow() {
            vector<uint64_t> ok; vector<V> ov;
            ok.swap(keys); ov.swap(vals);
            const size_t cap = ok.empty() ? 4096 : ok.size() * 2;
            keys.assign(cap, 0ULL); vals.assign(cap, V{}); msk = cap - 1; cnt = 0;
            for (size_t i = 0; i < ok.size(); i++) if (ok[i]) emplace(ok[i], ov[i]);
        }
        V* find(uint64_t k) {
            if (keys.empty()) return nullptr;
            for (size_t i = mix(k) & msk;; i = (i + 1) & msk) {
                if (keys[i] == k) return &vals[i];
                if (!keys[i]) return nullptr;
            }
        }
        pair<V*, bool> emplace(uint64_t k, const V& v) {
            if (keys.empty() || (cnt + 1) * 10 >= keys.size() * 6) grow();
            for (size_t i = mix(k) & msk;; i = (i + 1) & msk) {
                if (keys[i] == k) return {&vals[i], false};
                if (!keys[i]) { keys[i] = k; vals[i] = v; cnt++; return {&vals[i], true}; }
            }
        }
    };
    struct CvLab { int t, f, par; };
    struct CvWay { int t, f, last; };
    struct CvWays { CvWay fast, lean; };
    struct CvPatrol { FMap<CvLab> lab; FMap<CvWays> sets; bool complete = true; };
    struct CvFleet { long cost; int dropped; vector<uint64_t> sets; vector<CvWay> ways; };
    int coverDay = -1;                    // one move: the team plan of this day starts from the fleet brand cover
    int coverDay2 = -1;                   // and of this one (the next day, HEX_CVCHAIN)
    // labels: t = arrival time, f = fuel left.  A leg needs its fuel plus evalRoute's reserve to a refueler stop
    // (+2), unless it ends on a refueler stop that is open at the arrival, which refills the tank.
    void cvEnumerate(CvPatrol& P, int pp, int T, size_t limit, int budget) {
        const int S = g.S;
        int (*D)[MAXS] = ctxStore[pp].Dm;
        int (*F)[MAXS] = ctxStore[pp].Fm;
        int (*L)[MAXS] = ctxStore[pp].LF;
        const bool hasRef = refIdx >= 0 && !chaseOn;
        int res[MAXS];
        for (int x = 0; x < S; x++) {
            int best = BIGT;
            if (hasRef) {
                for (const Win& w : win[0]) best = min(best, L[x][w.spot]);
                if (best >= BIGT) best = !win[1].empty() ? L[x][win[1][0].spot] : 0;
            } else best = 0;
            res[x] = best;
        }
        auto openAt = [&](int x, int tt) {
            if (!hasRef) return false;
            for (const Win& w : win[0]) if (w.spot == x && w.arr <= tt && tt < w.dep) return true;
            return false;
        };
        // fuel left after the leg a -> to arriving at tA, or -1 when the leg is not allowed
        auto step = [&](int a, int to, int left, int tA) {
            const int fu = F[a][to];
            if (left < fu) return -1;
            if (openAt(to, tA)) return g.fuelLimit;
            if (hasRef && left < fu + res[to] + 2) return -1;
            return left - fu;
        };
        P.lab.clear(); P.sets.clear(); P.complete = true;
        static thread_local vector<uint64_t> layer, nxt;
        layer.clear();
        uint64_t reach = 0;
        for (int i = 0; i < S; i++) {
            if (D[S][i] > T) continue;
            const int lf = D[S][i] == 0 ? budget : step(S, i, budget, D[S][i]);
            if (lf < 0) continue;
            reach |= 1ULL << i;
            const uint64_t key = ((1ULL << i) << 6) | (uint64_t)i;
            P.lab.emplace(key, CvLab{D[S][i], lf, -1});
            layer.push_back(key);
        }
        // a spot only reachable after a refill is still a candidate
        for (int i = 0; i < S; i++) if (D[S][i] <= T) reach |= 1ULL << i;
        size_t states = layer.size();
        while (!layer.empty() && P.complete) {
            nxt.clear();
            for (const uint64_t key : layer) {
                const uint64_t set = key >> 6;
                const int last = (int)(key & 63);
                const CvLab lb = *P.lab.find(key);
                for (uint64_t ch = reach & ~set; ch; ch &= ch - 1) {
                    const int to = __builtin_ctzll(ch);
                    const int t = lb.t + D[last][to];
                    if (t > T) continue;
                    const int lf = step(last, to, lb.f, t);
                    if (lf < 0) continue;
                    const uint64_t k2 = ((set | 1ULL << to) << 6) | (uint64_t)to;
                    auto pr = P.lab.emplace(k2, CvLab{t, lf, last});
                    if (pr.second) { nxt.push_back(k2); states++; }
                    else if (t < pr.first->t || (t == pr.first->t && lf > pr.first->f)) *pr.first = CvLab{t, lf, last};
                }
                if (states >= limit) { P.complete = false; break; }
            }
            layer.swap(nxt);
        }
        g_cvStates += (long long)states;
        if (!P.complete) g_cvInc++;
        for (size_t i = 0; i < P.lab.keys.size(); i++) {
            const uint64_t key = P.lab.keys[i];
            if (!key) continue;
            const CvLab& lb = P.lab.vals[i];
            const CvWay w{lb.t, lb.f, (int)(key & 63)};
            auto pr = P.sets.emplace(key >> 6, CvWays{w, w});
            if (pr.second) continue;
            CvWays& ws = *pr.first;
            if (make_tuple(w.t, -w.f, w.last) < make_tuple(ws.fast.t, -ws.fast.f, ws.fast.last)) ws.fast = w;
            if (make_tuple(-w.f, w.t, w.last) < make_tuple(-ws.lean.f, ws.lean.t, ws.lean.last)) ws.lean = w;
        }
    }
    void planCover(const vector<int>& order, vector<vector<int>>& seqs, vector<char>& waits, const vector<int>& pins,
                   uint64_t fixed0, uint64_t fixed1) {
        const int S = g.S, n = (int)order.size();
        static const size_t cvStates = getenv("HEX_CVS") ? (size_t)atoll(getenv("HEX_CVS")) : 200000;
        static const long long cvNodes = getenv("HEX_CVN") ? atoll(getenv("HEX_CVN")) : 300000;
        static const size_t cvSol = getenv("HEX_CVK") ? (size_t)atoi(getenv("HEX_CVK")) : 12;
        static const int cvLevels = getenv("HEX_CVL") ? atoi(getenv("HEX_CVL")) : 1;
        static const int cvAll = getenv("HEX_CVALL") ? atoi(getenv("HEX_CVALL")) : 0;
        static const double teamTom = getenv("HEX_TEAMTOM") ? atof(getenv("HEX_TEAMTOM")) : 0.5;
        static const double teamBW = getenv("HEX_TEAMBW") ? atof(getenv("HEX_TEAMBW")) : 1000.0;
        if (S > 57 || n == 0) return;
        for (int p : order) if (pins[p] >= 0) return;
        for (int x = 0; x < S; x++) w0[x] = 1.0;
        needBrands = 0;
        needTom = 0;
        pinSpot = -1;
        auto brandsOf = [&](uint64_t m) {
            uint64_t b = 0;
            while (m) { int x = __builtin_ctzll(m); m &= m - 1; b |= 1ULL << g.spotBrand[x]; }
            return b;
        };
        const uint64_t f0b = brandsOf(fixed0), f1b = brandsOf(fixed1);
        const double wTom = T1 > 0 ? teamBW * teamTom : 0.0;
        // team value of a set of routes (as planZone)
        auto value = [&](const vector<vector<int>>& rs, uint64_t* today) {
            uint64_t b0 = f0b, b1 = f1b;
            double sum = 0;
            for (int k = 0; k < n; k++) {
                const int pp = order[k];
                useCtx(pp);
                startFuel = ctxFuel[pp]; pos_cur = ctxPos[pp];
                int used = 0;
                uint64_t v[2];
                const double sc = evalRoute(rs[k], true, used, nullptr, v);
                if (sc < -1e5) return -1e18;
                b0 |= brandsOf(v[0]); b1 |= brandsOf(v[1]); sum += sc;
            }
            if (today) *today = b0;
            return teamBW * __builtin_popcountll(b0) + wTom * __builtin_popcountll(b1) + sum;
        };
        vector<vector<int>> inh(n), tails(n);
        for (int k = 0; k < n; k++) inh[k] = seqs[order[k]];
        uint64_t incB = 0;
        const double incV = value(inh, &incB);
        for (int k = 0; k < n; k++) {                    // the inherited route of tomorrow: after today's prefix
            const int pp = order[k];
            useCtx(pp);
            startFuel = ctxFuel[pp]; pos_cur = ctxPos[pp];
            int used = 0;
            uint64_t vv[2] = {0, 0};
            evalRoute(inh[k], true, used, nullptr, vv);
            int pre = 0;
            while (pre < (int)inh[k].size() && (vv[0] >> (inh[k][pre] & (FASTBIT - 1)) & 1)) pre++;
            tails[k].assign(inh[k].begin() + pre, inh[k].end());
        }
        uint64_t allB = 0;
        for (int x = 0; x < S; x++) allB |= 1ULL << g.spotBrand[x];
        const uint64_t target = allB & ~f0b;
        const int curMiss = __builtin_popcountll(allB & ~incB);
        if (curMiss == 0 && !cvAll) return;
        g_cvCalls++;
        const auto tCv = chrono::steady_clock::now();
        struct CvTimer { chrono::steady_clock::time_point t; ~CvTimer() { g_cvUs += chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - t).count(); } } cvTimer{tCv};
        // ---- per patrol: feasible sets
        static thread_local vector<CvPatrol> tabs;
        if ((int)tabs.size() < n) tabs.resize(n);
        vector<int> budget(n);
        for (int k = 0; k < n; k++) {
            const int pp = order[k];
            int bud = ctxFuel[pp];
            const int ss = g.spotAt[ctxPos[pp]];
            if (refIdx >= 0 && !chaseOn && ss >= 0)
                for (const Win& w : win[0]) if (w.spot == ss && w.arr <= 0 && 0 < w.dep) bud = g.fuelLimit;
            budget[k] = bud;
            cvEnumerate(tabs[k], pp, T0, cvStates, bud);
        }
        vector<vector<int>> ptsOf(64);
        for (int x = 0; x < S; x++) ptsOf[g.spotBrand[x]].push_back(x);
        // ---- brand assignment search
        struct Opt { long delta; int p; uint64_t set; long cost; CvWay way; };
        vector<uint64_t> share(n, 0);
        vector<long> shareCost(n, 0);
        vector<CvWay> shareWay(n, CvWay{0, 0, -1});
        long long nodes = 0;
        bool complete = true;
        int fewest = 0, dropBudget = 0;
        vector<CvFleet> fleets, reported;
        auto price = [&](int k, const CvWays& w, CvWay& way) -> long {
            (void)k;
            way = w.lean;                                   // every label is feasible: keep the most fuel
            return (long)(g.fuelLimit - way.f);
        };
        auto options = [&](int brand, vector<Opt>& out) {
            out.clear();
            for (int k = 0; k < n; k++)
                for (const int x : ptsOf[brand]) {
                    const uint64_t set = share[k] | 1ULL << x;
                    if (set == share[k]) continue;
                    CvWays* fw = tabs[k].sets.find(set);
                    if (!fw) continue;
                    CvWay way;
                    const long c = price(k, *fw, way);
                    out.push_back({c - shareCost[k], k, set, c, way});
                }
        };
        auto pickBrand = [&](uint64_t unc, vector<Opt>& best, uint64_t& hopeless) -> int {
            vector<Opt> cur;
            int chosen = -1;
            hopeless = 0;
            for (uint64_t rest = unc; rest; rest &= rest - 1) {
                const int b = __builtin_ctzll(rest);
                options(b, cur);
                if (cur.empty()) { hopeless |= 1ULL << b; continue; }
                if (chosen < 0 || cur.size() < best.size()) { chosen = b; best.swap(cur); }
            }
            sort(best.begin(), best.end(), [](const Opt& a, const Opt& b) { return a.delta != b.delta ? a.delta < b.delta : a.p < b.p; });
            return chosen;
        };
        function<void(uint64_t, int)> coverB = [&](uint64_t unc, int dropped) {
            if (dropped >= fewest || !complete) return;
            if (++nodes > cvNodes) { complete = false; return; }
            if (!unc) { fewest = dropped; return; }
            vector<Opt> best;
            uint64_t hopeless;
            const int chosen = pickBrand(unc, best, hopeless);
            if (hopeless) { coverB(unc & ~hopeless, dropped + __builtin_popcountll(hopeless)); return; }
            const uint64_t rest = unc & ~(1ULL << chosen);
            for (const Opt& o : best) {
                const uint64_t os = share[o.p]; const long oc = shareCost[o.p];
                share[o.p] = o.set; shareCost[o.p] = o.cost;
                coverB(rest, dropped);
                share[o.p] = os; shareCost[o.p] = oc;
            }
            coverB(rest, dropped + 1);
        };
        function<void(uint64_t, int, long)> visit = [&](uint64_t unc, int dropped, long cost) {
            if (!complete) return;
            if (++nodes > cvNodes) { complete = false; return; }
            if (fleets.size() == cvSol && cost >= fleets.back().cost) return;
            if (!unc) {
                CvFleet fl{cost, dropped, share, shareWay};
                auto at = lower_bound(fleets.begin(), fleets.end(), fl, [](const CvFleet& a, const CvFleet& b) { return a.cost < b.cost; });
                fleets.insert(at, move(fl));
                if (fleets.size() > cvSol) fleets.pop_back();
                return;
            }
            vector<Opt> best;
            uint64_t hopeless;
            const int chosen = pickBrand(unc, best, hopeless);
            if (hopeless) {
                const int lost = __builtin_popcountll(hopeless);
                if (dropped + lost <= dropBudget) visit(unc & ~hopeless, dropped + lost, cost);
                return;
            }
            const uint64_t rest = unc & ~(1ULL << chosen);
            for (const Opt& o : best) {
                const uint64_t os = share[o.p]; const long oc = shareCost[o.p]; const CvWay ow = shareWay[o.p];
                share[o.p] = o.set; shareCost[o.p] = o.cost; shareWay[o.p] = o.way;
                visit(rest, dropped, cost + o.delta);
                share[o.p] = os; shareCost[o.p] = oc; shareWay[o.p] = ow;
            }
            if (dropped < dropBudget) visit(rest, dropped + 1, cost);
        };
        fewest = curMiss + 1;
        coverB(target, 0);
        if (fewest > curMiss) return;                     // no fleet is as good as today's plan on brands
        if (fewest < curMiss) g_cvFew++;
        for (dropBudget = fewest; dropBudget < fewest + max(1, cvLevels) && dropBudget <= curMiss; dropBudget++) {
            fill(share.begin(), share.end(), 0ULL);
            fill(shareCost.begin(), shareCost.end(), 0L);
            fill(shareWay.begin(), shareWay.end(), CvWay{0, 0, -1});
            fleets.clear();
            nodes = 0; complete = true;
            visit(target, 0, 0);
            reported.insert(reported.end(), fleets.begin(), fleets.end());
        }
        // ---- routes of the fleets, scored as a team
        double bestV = incV;
        uint64_t bestB = 0;
        vector<vector<int>> bestR;
        vector<vector<int>> rs(n);
        for (const CvFleet& fl : reported) {
            for (int k = 0; k < n; k++) {
                rs[k].clear();
                uint64_t set = fl.sets[k];
                int last = fl.ways[k].last;
                while (set && last >= 0) {
                    rs[k].push_back(last);
                    const CvLab* lb = tabs[k].lab.find((set << 6) | (uint64_t)last);
                    set &= ~(1ULL << last);
                    last = lb ? lb->par : -1;
                }
                reverse(rs[k].begin(), rs[k].end());
            }
            static const int cvTail = getenv("HEX_CVTAIL") ? atoi(getenv("HEX_CVTAIL")) : 1;
            for (int variant = 0; variant < (cvTail ? 2 : 1); variant++) {
            if (variant == 1)
                for (int k = 0; k < n; k++) rs[k].insert(rs[k].end(), tails[k].begin(), tails[k].end());
            uint64_t fb = 0;
            const double v = value(rs, &fb);
            static const int cvDbg = getenv("HEX_CVDBG") ? atoi(getenv("HEX_CVDBG")) : 0;
            static atomic<int> dbgLeft{20};
            if (cvDbg && dbgLeft-- > 0) {
                cerr << "CVDBG day=" << day << " T0=" << T0 << " miss inc=" << curMiss << " fleet drop=" << fl.dropped << " got=" << __builtin_popcountll(allB & ~fb) << "\n";
                for (int k = 0; k < n; k++) {
                    const int pp = order[k];
                    useCtx(pp);
                    startFuel = ctxFuel[pp]; pos_cur = ctxPos[pp];
                    int used = 0;
                    uint64_t vv[2];
                    const double sc = evalRoute(rs[k], true, used, nullptr, vv);
                    int tt = 0, ff = 0, a = S;
                    for (int x : rs[k]) { tt += ctxStore[pp].Dm[a][x]; ff += ctxStore[pp].Fm[a][x]; a = x; }
                    uint64_t want = 0;
                    for (int x : rs[k]) want |= 1ULL << x;
                    cerr << "  p" << pp << " n=" << rs[k].size() << " t=" << tt << " way.t=" << fl.ways[k].t << " f=" << ff << " bud=" << budget[k]
                         << " fuel0=" << ctxFuel[pp] << " used=" << used << " evT=" << evT << " sc=" << sc
                         << " missingFromRoute=" << __builtin_popcountll(want & ~vv[0]) << "\n";
                }
            }
            g_cvFleets++;
            if (__builtin_popcountll(allB & ~fb) <= fl.dropped) g_cvKept++;
            if (v > bestV) { bestV = v; bestR = rs; bestB = fb; }
            }
        }
        {
            static const int cvDbg2 = getenv("HEX_CVDBG") ? atoi(getenv("HEX_CVDBG")) : 0;
            static atomic<int> left2{40};
            if (cvDbg2 == 2 && left2-- > 0) {
                int bestFleetB = -1;
                double bestFleetV = -1e18;
                for (const CvFleet& fl : reported) { (void)fl; }
                cerr << "CVSUM day=" << day << " T0=" << T0 << " n=" << n << " incMiss=" << curMiss << " fewest=" << fewest
                     << " fleets=" << reported.size() << " incV=" << incV << " bestV=" << bestV << " bestMiss="
                     << (bestR.empty() ? -1 : __builtin_popcountll(allB & ~bestB)) << " f0b=" << __builtin_popcountll(f0b) << "\n";
                (void)bestFleetB; (void)bestFleetV;
            }
        }
        if (bestR.empty()) return;
        g_cvPick++;
        if (__builtin_popcountll(bestB) > __builtin_popcountll(incB)) g_cvGain++;
        for (int k = 0; k < n; k++) { seqs[order[k]] = bestR[k]; waits[order[k]] = 1; }
    }

    // Exact orienteering of one patrol on a small candidate set (the spots of its route today, then the spots of
    // brands nobody else collects, then the others, nearest first): dp[mask][last] = least time from the start through
    // mask ending on last (travel times of today, no fuel).  The tspK masks with the most needed brands (then spots,
    // then least time) are rebuilt, followed by the old route of tomorrow, and evaluated with evalRoute; the best
    // replaces the route when it is better.  Matrices of the patrol must be built.
    int tspPDay = -1;
    long long tspCalls = 0, tspWins = 0;
    void tspPatrol(vector<int>& seq) {
        const int S = g.S, MK = FASTBIT - 1;
        static const int cap = max(4, min(15, getenv("HEX_TSPC") ? atoi(getenv("HEX_TSPC")) : 12));
        static const int tspK = getenv("HEX_TSPK") ? atoi(getenv("HEX_TSPK")) : 8;
        tspCalls++;
        int used = 0;
        uint64_t vv[2] = {0, 0};
        const double cur = evalRoute(seq, true, used, nullptr, vv);
        used = 0;                                       // the elements of today: the prefix collected today
        while (used < (int)seq.size() && (vv[0] >> (seq[used] & MK) & 1)) used++;
        vector<int> C;
        uint64_t inC = 0;
        for (int i = 0; i < used; i++) {
            const int x = seq[i] & MK;
            if (!(inC >> x & 1) && x != pinSpot) { C.push_back(x); inC |= 1ULL << x; }
        }
        if ((int)C.size() > cap) return;
        vector<pair<int, int>> ext;
        for (int x = 0; x < S; x++) {
            if ((inC >> x & 1) || x == pinSpot) continue;
            int dm = Dm[S][x];
            for (int y : C) dm = min(dm, Dm[y][x]);
            if (dm >= BIGT || dm > T0) continue;
            ext.push_back({dm - ((needBrands >> g.spotBrand[x] & 1) ? 10000 : 0), x});
        }
        sort(ext.begin(), ext.end());
        for (const auto& e : ext) { if ((int)C.size() >= cap) break; C.push_back(e.second); }
        const int m = (int)C.size();
        if (m == 0) return;
        static thread_local vector<int> dp;
        static thread_local vector<int8_t> par;
        dp.assign((size_t)m << m, BIGT);
        par.assign((size_t)m << m, -1);
        for (int j = 0; j < m; j++) if (Dm[S][C[j]] <= T0) dp[((size_t)1 << j) * m + j] = Dm[S][C[j]];
        for (uint32_t mask = 1; mask < (1u << m); mask++)
            for (int j = 0; j < m; j++) {
                const int t = dp[(size_t)mask * m + j];
                if (t > T0) continue;
                for (int k = 0; k < m; k++) {
                    if (mask >> k & 1) continue;
                    const int nt = t + Dm[C[j]][C[k]];
                    const size_t id = (size_t)(mask | 1u << k) * m + k;
                    if (nt <= T0 && nt < dp[id]) { dp[id] = nt; par[id] = (int8_t)j; }
                }
            }
        struct TOpt { double v; uint32_t mask; int last; };
        vector<TOpt> opts;
        for (uint32_t mask = 1; mask < (1u << m); mask++) {
            int bl = -1, bt = BIGT;
            for (int j = 0; j < m; j++) {
                int t = dp[(size_t)mask * m + j];
                if (t > T0) continue;
                if (pinSpot >= 0) t += Dm[C[j]][pinSpot];
                if (t <= T0 && t < bt) { bt = t; bl = j; }
            }
            if (bl < 0) continue;
            uint64_t sp = 0;
            for (int j = 0; j < m; j++) if (mask >> j & 1) sp |= 1ULL << C[j];
            uint64_t br = 0;
            for (uint64_t q = sp; q; q &= q - 1) br |= 1ULL << g.spotBrand[__builtin_ctzll(q)];
            opts.push_back({1e6 * __builtin_popcountll(br & needBrands) + 1e3 * __builtin_popcountll(sp) - bt, mask, bl});
        }
        const int kk = min((int)opts.size(), tspK);
        partial_sort(opts.begin(), opts.begin() + kk, opts.end(), [](const TOpt& a, const TOpt& b) { return a.v > b.v; });
        vector<int> best = seq, cand;
        double bestSc = cur;
        for (int i = 0; i < kk; i++) {
            cand.clear();
            uint32_t mask = opts[i].mask;
            int j = opts[i].last;
            while (j >= 0) {
                cand.push_back(C[j]);
                const int pj = par[(size_t)mask * m + j];
                mask &= ~(1u << j);
                j = pj;
            }
            reverse(cand.begin(), cand.end());
            for (int z = used; z < (int)seq.size(); z++) cand.push_back(seq[z]);   // the old route of tomorrow
            int u2 = 0;
            const double sc = evalRoute(cand, true, u2, nullptr);
            if (sc > bestSc + 1e-9) { bestSc = sc; best = cand; }
        }
        if (best != seq) { tspWins++; seq = best; }
    }

    // Joint improvement of the routes of several patrols of one day (after the patrol-by-patrol planning).
    // Objective: brands collected by the whole team today, then (weighted) the brands of the team tomorrow, then the
    // servings.  fixed0 / fixed1: spots collected today / tomorrow by the patrols that are not part of the search.
    // Besides the moves inside one route, visits are handed over or exchanged between two routes.
    void planTeam(const vector<int>& order, vector<vector<int>>& seqs, vector<char>& waits, const vector<int>& pins,
                  uint64_t fixed0, uint64_t fixed1) {
        const bool rdv = rdvTeam;
        rdvOn = rdv;
        const int S = g.S, n = (int)order.size();
        static const double teamTom = getenv("HEX_TEAMTOM") ? atof(getenv("HEX_TEAMTOM")) : 0.5;
        static const double teamIt = getenv("HEX_TEAMIT") ? atof(getenv("HEX_TEAMIT")) : 1.0;
        static const double teamT0 = getenv("HEX_TEAMT0") ? atof(getenv("HEX_TEAMT0")) : 1.0;
        static const double teamBW = getenv("HEX_TEAMBW") ? atof(getenv("HEX_TEAMBW")) : 1000.0;
        static const int interPct = getenv("HEX_TEAMX") ? atoi(getenv("HEX_TEAMX")) : 35;
        for (int s = 0; s < S; s++) w0[s] = 1.0;                 // every serving counts once; brands are counted on the union
        needBrands = 0;
        needTom = 0;
        const uint64_t allSpots = S >= 64 ? ~0ULL : ((1ULL << S) - 1);
        auto brands = [&](uint64_t m) {
            uint64_t b = 0;
            while (m) { int s = __builtin_ctzll(m); m &= m - 1; b |= 1ULL << g.spotBrand[s]; }
            return __builtin_popcountll(b);
        };
        struct St { double sc; uint64_t v[2]; int used; vector<RdvM> sch; };
        vector<St> st(n), cs;
        vector<RdvM> sch0 = {{S, 0}};
        auto evalK = [&](int k, const vector<int>& sq, bool w, St& o, const vector<RdvM>* in = nullptr) {
            const int p = order[k];
            useCtx(p);
            startFuel = ctxFuel[p]; pos_cur = ctxPos[p]; pinSpot = pins[p];
            if (rdv) { rdvP = p; rdvIn = in; }
            o.used = 0;
            o.sc = evalRoute(sq, w, o.used, nullptr, o.v);
            if (rdv) o.sch = rdvOut;
        };
        auto chain = [&](int k0, vector<St>& x, auto seqOf, auto waitOf) {
            for (int k = k0; k < n; k++)
                evalK(k, seqOf(k), waitOf(k), x[k], k == 0 ? &sch0 : &x[k - 1].sch);
        };
        auto total = [&](const vector<St>& x) {
            uint64_t u0 = fixed0, u1 = fixed1;
            double sum = 0;
            for (const St& e : x) { u0 |= e.v[0]; u1 |= e.v[1]; sum += e.sc; }
            return teamBW * brands(u0) + (T1 > 0 ? teamBW * teamTom * brands(u1) : 0.0) + sum;
        };
        if (rdv) chain(0, st, [&](int k) -> const vector<int>& { return seqs[order[k]]; },
                      [&](int k) { return waits[order[k]] != 0; });
        else for (int k = 0; k < n; k++) evalK(k, seqs[order[k]], waits[order[k]] != 0, st[k]);
        double cur = total(st), bestF = cur;
        vector<vector<int>> bestSeq(n);
        vector<char> bestW(n);
        for (int k = 0; k < n; k++) { bestSeq[k] = seqs[order[k]]; bestW[k] = waits[order[k]]; }
        const int iters = max(1000, (int)(prm.iters * n * teamIt));
        const double Tend = 0.03;
        vector<int> ca, cb;
        for (int it = 0; it < iters; it++) {
            const double temp = teamT0 * pow(Tend / teamT0, (double)it / iters);
            int a = rint(n);
            int b = -1;
            ca = seqs[order[a]];
            bool wa = waits[order[a]] != 0;
            int na = (int)ca.size(), la = min(na, st[a].used + 2);
            if (n >= 2 && rint(100) < interPct) {
                b = rint(n - 1);
                if (b >= a) b++;
                cb = seqs[order[b]];
                const int nb = (int)cb.size(), lb = min(nb, st[b].used + 2);
                const int kind = rint(3);
                if (kind == 0) {                                 // hand one visit over to the other patrol
                    if (la == 0) continue;
                    const int i = rint(la), v = ca[i];
                    ca.erase(ca.begin() + i);
                    int j = rint(lb + 1);
                    if (rint(100) < g_knnPct) {                  // next to a near spot of the receiving route
                        useCtx(order[b]);
                        const uint64_t m = cx->NKm[v];
                        int at[MAXS * 2], c = 0;
                        if (cx->NKm[S] >> v & 1) at[c++] = -1;   // near the start of that patrol
                        for (int t = 0; t < lb && c < MAXS * 2; t++) if (m >> cb[t] & 1) at[c++] = t;
                        if (!c) continue;
                        j = at[rint(c)];
                        j = j < 0 ? 0 : j + rint(2);
                    }
                    cb.insert(cb.begin() + j, v);
                } else if (kind == 1) {                          // exchange two visits
                    if (la == 0 || lb == 0) continue;
                    swap(ca[rint(la)], cb[rint(lb)]);
                } else {                                         // exchange the rest of the two routes
                    const int i = rint(la + 1), j = rint(lb + 1);
                    vector<int> ta(ca.begin() + i, ca.end()), tb(cb.begin() + j, cb.end());
                    ca.resize(i); cb.resize(j);
                    ca.insert(ca.end(), tb.begin(), tb.end());
                    cb.insert(cb.end(), ta.begin(), ta.end());
                }
            } else {
                const int mv = rint(100);
                auto cnt = [&](int s) { int k = 0; for (int v : ca) if (v == s) k++; return k; };
                if (mv < 30 || na < 2) {
                    useCtx(order[a]);
                    int s = rint(S);
                    uint64_t u0 = fixed0;
                    for (const St& e : st) u0 |= e.v[0];
                    uint64_t missed = allSpots & ~u0;
                    if (missed && rint(2)) {                     // a spot nobody collects today
                        int k = rint(__builtin_popcountll(missed));
                        while (k--) missed &= missed - 1;
                        s = __builtin_ctzll(missed);
                    }
                    int bi = -1;
                    if (rint(100) < g_knnPct) {                  // into any route, next to one of the near spots of s
                        int pk[MAXS * 2], pt[MAXS * 2], c = 0;
                        for (int k2 = 0; k2 < n; k2++) {
                            useCtx(order[k2]);
                            const uint64_t m = cx->NKm[s];
                            const vector<int>& sq = seqs[order[k2]];
                            const int l2 = min((int)sq.size(), st[k2].used + 2);
                            if ((cx->NKm[S] >> s & 1) && c < MAXS * 2) { pk[c] = k2; pt[c++] = -1; }
                            for (int t = 0; t < l2 && c < MAXS * 2; t++) if (m >> sq[t] & 1) { pk[c] = k2; pt[c++] = t; }
                        }
                        if (!c) continue;
                        const int z = rint(c);
                        if (pk[z] != a) {
                            a = pk[z];
                            ca = seqs[order[a]];
                            wa = waits[order[a]] != 0;
                            na = (int)ca.size(); la = min(na, st[a].used + 2);
                        }
                        bi = pt[z] < 0 ? 0 : pt[z] + rint(2);
                        useCtx(order[a]);
                    }
                    if (cnt(s) >= 2) continue;
                    if (bi < 0) {
                        bi = rint(la + 1);                       // best of three positions by the detour from the predecessor
                        for (int k = 0; k < 2; k++) {
                            int i2 = rint(la + 1);
                            if (Dm[i2 > 0 ? ca[i2 - 1] : S][s] < Dm[bi > 0 ? ca[bi - 1] : S][s]) bi = i2;
                        }
                    }
                    ca.insert(ca.begin() + bi, s);
                } else if (mv < 45) {
                    ca.erase(ca.begin() + rint(la));
                } else if (mv < 60) {
                    int i = rint(la), j = rint(la);
                    if (i == j) continue;
                    swap(ca[i], ca[j]);
                } else if (mv < 75) {
                    int i = rint(la), j = rint(la);
                    if (i > j) swap(i, j);
                    if (i == j) continue;
                    reverse(ca.begin() + i, ca.begin() + j + 1);
                } else if (mv < 92) {
                    int i = rint(la), j = rint(la);
                    if (i == j) continue;
                    int v = ca[i];
                    ca.erase(ca.begin() + i);
                    ca.insert(ca.begin() + j, v);
                } else if (mv < 96) {
                    int s = rint(S);
                    const int i = rint(la);
                    if (rint(100) < g_knnPct) {
                        useCtx(order[a]);
                        const int anchor = i > 0 ? ca[i - 1] : S;
                        if (cx->NKn[anchor] == 0) continue;
                        s = cx->NK[anchor][rint(cx->NKn[anchor])];
                    }
                    if (cnt(s) >= 2) continue;
                    ca[i] = s;
                } else {
                    wa = !wa;
                }
            }
            cs = st;
            if (rdv) {
                chain(min(a, b >= 0 ? b : a), cs,
                      [&](int k) -> const vector<int>& { return k == a ? ca : k == b ? cb : seqs[order[k]]; },
                      [&](int k) { return k == a ? wa : waits[order[k]] != 0; });
            } else {
                evalK(a, ca, wa, cs[a]);
                if (b >= 0) evalK(b, cb, waits[order[b]] != 0, cs[b]);
            }
            const double nf = total(cs), delta = nf - cur;
            if (delta >= 0 || rnd() < exp(delta / temp)) {
                seqs[order[a]].swap(ca);
                waits[order[a]] = wa;
                if (b >= 0) seqs[order[b]].swap(cb);
                st = cs;
                cur = nf;
                if (cur > bestF) {
                    bestF = cur;
                    for (int k = 0; k < n; k++) { bestSeq[k] = seqs[order[k]]; bestW[k] = waits[order[k]]; }
                }
            }
        }
        for (int k = 0; k < n; k++) { seqs[order[k]] = bestSeq[k]; waits[order[k]] = bestW[k]; }
        pinSpot = -1;
        rdvOn = false;
    }

    // ---------------------------------------------------------------- one day
    void planDay(int d, const vector<DayRec>& prev, DayRec& out, uint32_t forceMask, bool forceAll, uint32_t pinMask = 0) {
        rdvTeam = false; rdvUsed = false;
        day = d;
        T0 = g.T[d];
        kapNow = 0;
        if (d + 1 < g.D && refIdx >= 0) {
            double mt = 0;
            for (int e = 0; e < g.D; e++) mt += g.T[e];
            mt /= g.D;
            kapNow = g.T[d + 1] < 0.85 * mt ? g_kappaShort : g_kappa;
        }
        T1 = d + 1 < g.D ? g.T[d + 1] : 0;
        bTom = prm.bTom;
        tomVisit = (d + 1 < g.D && (int)prev[d + 1].visit.size() == g.A && prev[d + 1].refIdx == refIdx) ? &prev[d + 1].visit : nullptr;
        stayY = d > 0 ? prev[d - 1].stay.data() : zeroStay.data();
        haveDemand = false;
        if (d + 1 < g.D && (int)out.stay.size() == g.N && (int)prev[d + 1].stay.size() == g.N) {
            haveDemand = true;
            dem1.assign(g.N, 0); dem2.assign(g.N, 0); nextStay.assign(g.N, 0);
            oldTot.assign(out.stay.begin(), out.stay.end());
            next2Stay.assign(g.N, 0);
            if (d + 2 < g.D && (int)prev[d + 2].stay.size() == g.N) next2Stay.assign(prev[d + 2].stay.begin(), prev[d + 2].stay.end());
            const bool has2 = d + 2 < g.D && (int)prev[d + 2].stay.size() == g.N;
            for (int c = 0; c < g.N; c++) {
                if (g.terr[c] != 1) continue;
                auto stp = [&](int w) { return w < g.busy ? 1 : w < g.jam ? 2 : 4; };
                int s1 = prev[d + 1].stay[c];
                nextStay[c] = s1;
                dem1[c] = (float)s1 / stp(out.stay[c] + stayY[c]);
                if (has2) dem2[c] = (float)prev[d + 2].stay[c] / stp(s1 + out.stay[c]);
            }
        }
        const uint16_t* stayYY = d > 1 ? prev[d - 2].stay.data() : zeroStay.data();
        for (int c = 0; c < g.N; c++) {
            int st = 0;
            if (g.terr[c] == 1) {
                int v = stayY[c] + stayYY[c];
                st = v < g.busy ? 0 : v < g.jam ? 1 : 2;
            }
            status[c] = (uint8_t)st;
            steps[c] = g.terr[c] == 0 ? 2 : g.terr[c] == 2 ? 3 : (st == 0 ? 1 : st == 1 ? 2 : 4);
        }
        // ---- keep whatever part of the inherited plan of this day is still exactly valid
        const bool chase = chaseOn && refIdx >= 0;
        const int teamOn = g_team;
        bool rdvDay = chase && g_rdv > 0 && g_ruleB && teamOn != 0;
        const bool haveOld = !forceAll && (int)out.usage.size() == g.A && (int)out.statusUsed.size() == g.N &&
                             (int)out.startPos.size() == g.A && (int)out.actions.size() == g.A && out.refIdx == refIdx &&
                             (!chase || (int)out.intent.size() == g.A);
        if ((int)out.actions.size() != g.A) out.actions.assign(g.A, {});
        // chase mode: the patrols are planned without fuel limits; the real tank comes back in the final replay
        vector<int> realFuel;
        vector<vector<int>> oldReal;
        bool anyReplay = false;
        if (chase) {
            realFuel = fuel;
            if (rdvDay) rdvFuel = realFuel;
            for (int a = 0; a < g.A; a++)
                if (a != refIdx) fuel[a] = g_chFill > 0 ? min(BIGFUEL, realFuel[a] + g_chFill * g.fuelLimit - 2) : BIGFUEL;
            // road use of the refueler while the patrols are planned: its inherited route of this day
            if ((int)out.usage.size() == g.A) usage[refIdx] = out.usage[refIdx];
            else fill(usage[refIdx].begin(), usage[refIdx].end(), 0);
            if (haveOld) {
                oldReal = out.actions;
                for (int a = 0; a < g.A; a++) if (a != refIdx) out.actions[a] = out.intent[a];
            }
        }
        vector<int> oldEnd;
        if ((int)out.endPos.size() == g.A && (int)out.usage.size() == g.A && d + 1 < g.D) oldEnd = out.endPos;
        if ((int)out.endPos.size() != g.A) { out.endPos = pos; out.endFuel = fuel; }
        vector<char> keep(g.A, 0);
        bool refSame = true;
        int rdvSpot = -1;
        win[0].clear();
        win[1].clear();
        auto untouched = [&](int a) {
            const vector<uint16_t>& u = out.usage[a];
            for (int c = 0; c < g.N; c++)
                if (u[c] && out.statusUsed[c] != status[c]) return false;
            return true;
        };
        if (refIdx >= 0 && !chase) {
            const vector<Stop>& st = (*sched)[d];
            bool ok = haveOld && out.startPos[refIdx] == pos[refIdx] && (int)out.refPos.size() == T0 &&
                      out.schedUsed.size() == st.size();
            if (ok)
                for (size_t i = 0; i < st.size(); i++)
                    if (st[i].spot != out.schedUsed[i].spot || st[i].leave != out.schedUsed[i].leave) { ok = false; break; }
            if (ok && !untouched(refIdx)) ok = false;
            if (ok) {
                refPos = out.refPos;
                win[0] = out.win0;
                usage[refIdx] = out.usage[refIdx];
                visitMask[refIdx] = 0;
                keep[refIdx] = 1;
            } else {
                execRefueler(st, out.actions[refIdx], out.endPos[refIdx]);
                out.endFuel[refIdx] = fuel[refIdx];
                refSame = haveOld && out.refPos == refPos;
            }
            if (d + 1 < g.D) estimateTomorrow((*sched)[d + 1], out.endPos[refIdx]);
            if (d + 1 < g.D && rdvFlags && (int)rdvFlags->size() == g.D && (*rdvFlags)[d] && !win[0].empty() && !st.empty() &&
                win[0].back().spot == st.back().spot && win[0].back().dep >= T0)
                rdvSpot = st.back().spot;
        }
        vector<int> order;
        uint32_t autoPin = 0;
        for (int a = 0; a < g.A; a++) {
            if (a == refIdx) continue;
            const bool endOk = rdvSpot < 0 || ((int)out.endPos.size() == g.A && out.endPos[a] == g.spotCell[rdvSpot]);
            bool ok = haveOld && refSame && endOk && !(forceMask >> a & 1) && out.startPos[a] == pos[a] && untouched(a);
            if (ok && !chase && out.startFuel[a] != fuel[a]) {
                // same route, different fuel at the start: keep it if the fuel still lasts
                int f = resimFuel(pos[a], fuel[a], out.actions[a]);
                if (f < 0) ok = false; else out.endFuel[a] = f;
            }
            static const bool useReplay = getenv("HEX_REPLAY") ? atoi(getenv("HEX_REPLAY")) != 0 : true;
            bool replayed = false;
            if (!ok && useReplay && haveOld && endOk && !(forceMask >> a & 1) && out.startPos[a] == pos[a] && !out.actions[a].empty()) {
                vector<int> na;
                int ef = 0;
                if (replayPatrol(a, out.actions[a], na, ef)) {
                    out.actions[a].swap(na);
                    out.endFuel[a] = ef;
                    visitMask[a] = out.visit[a];
                    keep[a] = 1;
                    replayed = true;
                    anyReplay = true;
                    replays++;
                }
            }
            static const int pinAll = getenv("HEX_PINALL") ? atoi(getenv("HEX_PINALL")) : 1;
            if (!ok && !replayed && haveOld && !(forceMask >> a & 1) && !oldEnd.empty() && (pinAll || out.startPos[a] == pos[a])) autoPin |= 1u << a;
            if (replayed) continue;
            if (ok) {
                usage[a] = out.usage[a];
                visitMask[a] = out.visit[a];
                keep[a] = 1;
            } else {
                fill(usage[a].begin(), usage[a].end(), 0);
                visitMask[a] = 0;
                order.push_back(a);
            }
        }
        if (rdvDay) {
            const bool sameAll = haveOld && order.empty() && !anyReplay && out.startPos == pos && out.startFuel == realFuel &&
                                 (int)out.refPos.size() == T0 && untouched(refIdx);
            int nPat = 0;
            for (int a = 0; a < g.A; a++) if (a != refIdx) nPat++;
            if (g_rdv == 2 && (int)order.size() < nPat) rdvDay = false;   // experiment: no forced re-plan, old tanker path
            else if (!sameAll) {
                bool added = false;
                for (int a = 0; a < g.A; a++) {
                    if (a == refIdx || find(order.begin(), order.end(), a) != order.end()) continue;
                    keep[a] = 0;
                    fill(usage[a].begin(), usage[a].end(), 0);
                    visitMask[a] = 0;
                    order.push_back(a);
                    added = true;
                }
                if (added) g_rdvForce++;
            }
        }
        replanned += (int)order.size();
        shuffle(order.begin(), order.end(), rng);
        if (rdvDay && g_rdvPri == 1)
            stable_sort(order.begin(), order.end(), [&](int u, int v) {
                auto sf = [&](int a) { return pos[a] == pos[refIdx] ? g.fuelLimit : realFuel[a]; };
                return sf(u) < sf(v);
            });
        vector<vector<int>> seqs(g.A);
        vector<char> waits(g.A, 1);
        if ((int)out.seqs.size() == g.A && (int)out.waits.size() == g.A) { seqs = out.seqs; waits = out.waits; }
        vector<Leg> trace;
        vector<vector<int>> seeds;
        static const int teamRounds = getenv("HEX_TEAMR") ? atoi(getenv("HEX_TEAMR")) : 0;
        const bool team = teamOn && (order.size() >= 2 || (rdvDay && order.size() == 1)) && !g_fastMode && rdvSpot < 0;
        if (rdvDay && team) { prepTankNodes(); rdvEndFuel.assign(g.A, 0); }
        vector<int> pinUsed(g.A, -1);
        const int rounds = order.size() <= 1 ? 1 : (team && teamRounds > 0) ? teamRounds : prm.rounds;
        const bool beamNow = team && (d == beamDay || d == ibeamDay || d == zoneDay || d == coverDay || d == coverDay2);
        uint64_t fixed0 = 0, fixed1 = 0;
        for (int a = 0; a < g.A; a++) {
            if (a == refIdx || !keep[a]) continue;
            fixed0 |= visitMask[a];
            if (tomVisit) fixed1 |= (*tomVisit)[a];
        }
        if (beamNow) {
            static const bool useAutoPinB = getenv("HEX_AUTOPIN") ? atoi(getenv("HEX_AUTOPIN")) != 0 : true;
            for (int p : order) {
                pinSpot = (((pinMask | (useAutoPinB ? autoPin : 0u)) >> p & 1) && !oldEnd.empty()) ? g.spotAt[oldEnd[p]] : -1;
                if (d == endOvDay && p == endOvP && endOvSpot >= 0) pinSpot = endOvSpot;
                gammaTom = 0;
                tomSeq.clear();
                buildPatrolTrees(p);
                buildMatrices(p);
                if (pinSpot >= 0 && Dm[g.S][pinSpot] > T0) pinSpot = -1;
                pinUsed[p] = pinSpot;
                pinSpot = -1;
            }
            if (d == coverDay || d == coverDay2) planCover(order, seqs, waits, pinUsed, fixed0, fixed1);
            else if (d == zoneDay) planZone(order, seqs, waits, pinUsed, fixed0, fixed1);
            else if (d == ibeamDay) planIBeam(order, seqs, waits, pinUsed, fixed0, fixed1);
            else planBeam(order, seqs, waits, pinUsed, fixed0, fixed1);
        }
        for (int round = 0; round < (beamNow ? 0 : rounds); round++) {
            for (int p : order) {
                bool w = waits[p] != 0;
                seeds.clear();
                for (int q = 0; q < g.A; q++) if (q != p && q != refIdx && !seqs[q].empty()) seeds.push_back(seqs[q]);
                static const bool useAutoPin = getenv("HEX_AUTOPIN") ? atoi(getenv("HEX_AUTOPIN")) != 0 : true;
                pinSpot = (((pinMask | (useAutoPin ? autoPin : 0u)) >> p & 1) && !oldEnd.empty()) ? g.spotAt[oldEnd[p]] : -1;
                static const double gTom = getenv("HEX_TOM") ? atof(getenv("HEX_TOM")) : 0.0;
                gammaTom = gTom;
                tomSeq.clear();
                if (gTom > 0 && d + 1 < g.D && (int)prev[d + 1].seqs.size() == g.A) tomSeq = prev[d + 1].seqs[p];
                if (rdvSpot >= 0) pinSpot = rdvSpot;
                else if (d == endOvDay && p == endOvP && endOvSpot >= 0) pinSpot = endOvSpot;
                if (d == ibeamPDay && order.size() == 1 && round == 0) {
                    // insertion-beam repair of the inherited route, then a short annealing from it
                    static const double ibIt = getenv("HEX_IBIT") ? atof(getenv("HEX_IBIT")) : 0.25;
                    const int keepPin = pinSpot;
                    gammaTom = 0;
                    buildPatrolTrees(p);
                    buildMatrices(p);
                    if (pinSpot >= 0 && Dm[g.S][pinSpot] > T0) pinSpot = -1;
                    vector<int> pv(g.A, -1);
                    pv[p] = pinSpot;
                    uint64_t f0 = 0, f1 = 0;
                    for (int a = 0; a < g.A; a++) {
                        if (a == refIdx || a == p) continue;
                        f0 |= visitMask[a];
                        if (tomVisit) f1 |= (*tomVisit)[a];
                    }
                    planIBeam({p}, seqs, waits, pv, f0, f1);
                    w = true;
                    pinSpot = keepPin;
                    gammaTom = gTom;
                    const int it0 = prm.iters;
                    prm.iters = max(500, (int)(it0 * ibIt));
                    planPatrol(p, seqs[p], w, seeds);
                    prm.iters = it0;
                } else if (d == tspPDay && order.size() == 1 && round == 0) {
                    // exact orienteering of the inherited route, then a short annealing from it
                    static const double tsIt = getenv("HEX_TSPIT") ? atof(getenv("HEX_TSPIT")) : 0.25;
                    buildPatrolTrees(p);
                    buildMatrices(p);
                    const int keepPin = pinSpot;
                    if (pinSpot >= 0 && Dm[g.S][pinSpot] > T0) pinSpot = -1;
                    tspPatrol(seqs[p]);
                    pinSpot = keepPin;
                    const int it0 = prm.iters;
                    prm.iters = max(500, (int)(it0 * tsIt));
                    planPatrol(p, seqs[p], w, seeds);
                    prm.iters = it0;
                } else
                planPatrol(p, seqs[p], w, seeds);
                pinUsed[p] = pinSpot;
                waits[p] = w;
                trace.clear();
                int used = 0;
                evalRoute(seqs[p], w, used, &trace);
                pinSpot = -1;
                execPatrol(p, trace, out.actions[p], out.endPos[p], out.endFuel[p]);
            }
        }
        if (team) {
            rdvTeam = rdvDay;
            planTeam(order, seqs, waits, pinUsed, fixed0, fixed1);
            rdvTeam = false;
            vector<RdvM> sc;
            if (rdvDay) sc = {{g.S, 0}};
            for (int p : order) {
                useCtx(p);
                startFuel = ctxFuel[p]; pos_cur = ctxPos[p]; pinSpot = pinUsed[p];
                if (rdvDay) { rdvOn = true; rdvP = p; rdvIn = &sc; }
                trace.clear();
                int used = 0;
                evalRoute(seqs[p], waits[p] != 0, used, &trace);
                if (rdvDay) { sc = rdvOut; rdvEndFuel[p] = rdvEndF; rdvOn = false; }
                pinSpot = -1;
                execPatrol(p, trace, out.actions[p], out.endPos[p], out.endFuel[p]);
            }
            if (rdvDay) {
                rdvPlan.clear();
                for (size_t i = 1; i < sc.size(); i++) rdvPlan.emplace_back(tkCell[sc[i].node], sc[i].t);
                rdvUsed = true;
            }
        }
        if (chase) {
            fuel = realFuel;
            const bool same = haveOld && order.empty() && !anyReplay && out.startPos == pos && out.startFuel == realFuel &&
                              (int)out.refPos.size() == T0 && untouched(refIdx);
            if (same) {
                for (int a = 0; a < g.A; a++) if (a != refIdx) out.actions[a] = oldReal[a];
                refPos = out.refPos;
                usage[refIdx] = out.usage[refIdx];
                visitMask[refIdx] = 0;
            } else {
                out.intent = out.actions;
                bool done = false;
                if (rdvUsed) {
                    int goal = -1;
                    double bf = 0.8 * g.fuelLimit;
                    for (int q : order) if (rdvEndFuel[q] < bf) { bf = rdvEndFuel[q]; goal = out.endPos[q]; }
                    tankDrive(rdvPlan, goal, out.actions[refIdx], out.endPos[refIdx]);
                    done = true; g_rdvDays++;
                }
                if (!done && g_tdp) done = dpRefueler(out.intent, realFuel, out.actions[refIdx], out.endPos[refIdx]);
                if (!done && g_tdp >= 2) {
                    // re-plan the patrols the refueler cannot serve on the fuel they hold, then schedule again
                    uint32_t redo = tdpMand & ~tdpServ;
                    bool any = false;
                    for (int a : order) {
                        if (!(redo >> a & 1)) continue;
                        any = true;
                        g_tdpRepP++;
                        fuel[a] = realFuel[a];
                        bool w = waits[a] != 0;
                        seeds.clear();
                        for (int q = 0; q < g.A; q++) if (q != a && q != refIdx && !seqs[q].empty()) seeds.push_back(seqs[q]);
                        pinSpot = pinUsed[a];
                        gammaTom = 0;
                        tomSeq.clear();
                        planPatrol(a, seqs[a], w, seeds);
                        waits[a] = w;
                        trace.clear();
                        int used = 0;
                        evalRoute(seqs[a], w, used, &trace);
                        pinSpot = -1;
                        execPatrol(a, trace, out.actions[a], out.endPos[a], out.endFuel[a]);
                        out.intent[a] = out.actions[a];
                    }
                    if (any) {
                        g_tdpRep++;
                        done = dpRefueler(out.intent, realFuel, out.actions[refIdx], out.endPos[refIdx]);
                        if (done) g_tdpRepOk++;
                    }
                }
                if (!done) chaseRefueler(out.intent, realFuel, out.actions[refIdx], out.endPos[refIdx]);
                out.endFuel[refIdx] = fuel[refIdx];
                for (int a = 0; a < g.A; a++)
                    if (a != refIdx) realPatrol(a, out.intent[a], realFuel[a], out.actions[a], out.endPos[a], out.endFuel[a]);
            }
        }
        out.stay.assign(g.N, 0);
        for (int a = 0; a < g.A; a++)
            for (int c = 0; c < g.N; c++) out.stay[c] = (uint16_t)(out.stay[c] + usage[a][c]);
        out.servings = 0;
        out.brandMask = 0;
        for (int s = 0; s < g.S; s++) {
            int cnt = 0;
            for (int a = 0; a < g.A; a++) if (a != refIdx && (visitMask[a] >> s & 1)) cnt++;
            int got = min(cnt, g.spotStock[s]);
            if (got > 0) { out.servings += got; out.brandMask |= 1ULL << g.spotBrand[s]; }
        }
        out.seqs = seqs;
        out.waits = waits;
        out.refIdx = refIdx;
        out.usage = usage;
        out.visit = visitMask;
        out.statusUsed.assign(status, status + g.N);
        out.startPos = pos;
        out.startFuel = fuel;
        if (refIdx >= 0) { out.refPos = refPos; out.win0 = win[0]; out.schedUsed = (*sched)[d]; }
        pos = out.endPos;
        fuel = out.endFuel;
    }

    int replanned = 0;   // agent-days planned by the last run()
    long long replays = 0;

    // Re-plan from day d0 on; days before d0 are kept.  On day d0 the agents in forceMask (or all of them) are planned
    // with the full search.  The next heavy-1 days are fully re-planned too; after that only the agents whose
    // inherited day is no longer valid (start state or road status changed) are re-planned, with a short cold search.
    // Days pinFrom..pinFrom+pinLen-1: every patrol that is re-planned must end the day where it ended before.
    void run(PlanResult& res, int d0, uint32_t forceMask = 0, bool forceAll = true, int heavy = 1000, int lightIters = 3000,
             int dEnd = 1000, int pinFrom = 1000, int pinLen = 0, bool neutralD0 = false) {
        refIdx = res.refIdx;
        chaseOn = res.chase != 0 && refIdx >= 0;
        sched = &res.sched;
        rdvFlags = &res.rdv;
        res.days.resize(g.D);
        if (d0 == 0) { pos = g.start; fuel.assign(g.A, g.fuelLimit); }
        else { pos = res.days[d0 - 1].endPos; fuel = res.days[d0 - 1].endFuel; }
        const Params full = prm;
        replanned = 0;
        static const bool fullPin = getenv("HEX_FULLPIN") ? atoi(getenv("HEX_FULLPIN")) != 0 : true;
        auto pm = [&](int d) -> uint32_t { return (d >= pinFrom && d < pinFrom + pinLen) ? ~0u : 0u; };
        for (int d = d0; d < g.D && d < dEnd; d++) {
            prm = full;
            if (d == d0) {
                neutral = neutralD0;
                planDay(d, res.days, res.days[d], forceMask, forceAll, pm(d));
                neutral = false;
            } else if (d < d0 + heavy) {
                planDay(d, res.days, res.days[d], 0, true, pm(d));
            } else {
                if ((int)res.days[d].seqs.size() == g.A && !(fullPin && d == pinFrom)) {
                    prm.iters = lightIters;
                    prm.t0 = getenv("HEX_LT0") ? atof(getenv("HEX_LT0")) : 0.1;
                    prm.rounds = 1;
                }
                planDay(d, res.days, res.days[d], 0, false, pm(d));
            }
        }
        prm = full;
        res.finish();
    }
};

// Small change of the refueler schedule on day d.
static void mutateSchedule(const Game& g, PlanResult& r, int d, const vector<int>& cands, mt19937& rng) {
    if (r.refIdx < 0 || (int)r.sched.size() != g.D || r.sched[d].empty()) return;
    vector<Stop>& st = r.sched[d];
    auto cand = [&]() { return cands[rng() % cands.size()]; };
    auto when = [&]() { return (int)(g.T[d] * (0.1 + 0.8 * ((rng() % 1000) / 1000.0))); };
    int op = rng() % 100;
    if (op < 30) {                                   // move one stop elsewhere
        st[rng() % st.size()].spot = cand();
    } else if (op < 60 && st.size() < 3) {           // leave the last stop early and go to another spot
        st.back().leave = when();
        st.push_back({cand(), g.T[d]});
    } else if (op < 75 && st.size() >= 2) {          // drop a stop
        st.erase(st.begin() + rng() % st.size());
    } else if (op < 88 && st.size() >= 2) {          // re-time a departure
        st[rng() % (st.size() - 1)].leave = when();
    } else {                                         // relocate for good
        int s2 = cand();
        for (int e = d; e < g.D; e++) { r.sched[e].clear(); r.sched[e].push_back({s2, g.T[e]}); }
    }
    for (size_t i = 1; i + 1 < st.size(); i++) st[i].leave = max(st[i].leave, st[i - 1].leave);
    st.back().leave = g.T[d];
}

// (sum of daily brand counts, servings) over days 0..e
static pair<int, int> prefixKey(const PlanResult& r, int e) {
    int b = 0, sv = 0;
    for (int d = 0; d <= e && d < (int)r.days.size(); d++) { b += __builtin_popcountll(r.days[d].brandMask); sv += r.days[d].servings; }
    return {b, sv};
}

// Random refueler schedule for days d0..D-1: starts on `hub` (or keeps the previous day's last stop) and moves to
// another candidate spot with probability pMove per half-day.
// experiment: fixed refueler stops on some days, HEX_SCHED="5:9@29,15@96;6:15@0,9@65" (day:spot@leave,...)
static vector<vector<Stop>> schedOverride(const Game& g) {
    vector<vector<Stop>> ov(g.D);
    const char* q = getenv("HEX_SCHED");
    while (q && *q) {
        int d = atoi(q);
        while (*q && *q != ':') q++;
        if (*q) q++;
        while (*q && *q != ';') {
            int sp = atoi(q);
            while (*q && *q != '@') q++;
            if (*q) q++;
            int lv = atoi(q);
            while (*q && *q != ',' && *q != ';') q++;
            if (*q == ',') q++;
            if (d >= 0 && d < g.D && sp >= 0 && sp < g.S) ov[d].push_back({sp, lv});
        }
        if (*q == ';') q++;
    }
    return ov;
}

static void drawSchedule(const Game& g, PlanResult& r, int d0, const vector<int>& cands, double pMove, mt19937& rng) {
    r.sched.resize(g.D);
    if (r.refIdx < 0) { for (auto& s : r.sched) s.clear(); return; }
    static const vector<vector<Stop>> ov = schedOverride(g);
    struct Apply { const Game& g; PlanResult& r; int d0; ~Apply() { for (int d = d0; d < g.D; d++) if (!ov[d].empty()) r.sched[d] = ov[d]; } } apply{g, r, d0};
    int cur = (d0 == 0 || r.sched[d0 - 1].empty()) ? r.hub : r.sched[d0 - 1].back().spot;
    auto u01 = [&]() { return (rng() % 1000000) / 1e6; };
    for (int d = d0; d < g.D; d++) {
        vector<Stop>& st = r.sched[d];
        st.clear();
        if (d > 0 && u01() < pMove) cur = cands[rng() % cands.size()];      // move first thing in the morning
        st.push_back({cur, g.T[d]});
        if (u01() < pMove) {                                                 // move around mid-day
            int nxt = cands[rng() % cands.size()];
            if (nxt != cur) {
                st.back().leave = (int)(g.T[d] * (0.3 + 0.4 * u01()));
                st.push_back({nxt, g.T[d]});
                cur = nxt;
            }
        }
    }
}

// Rendezvous schedule for days d0..D-1: one stop per day, always a spot the refueler can reach well before the
// day ends (refTree: travel time of the refueler to every spot on roads counted as congested).
static void drawRendezvous(const Game& g, PlanResult& r, int d0, const vector<Tree>& refTree, double pStay, double reach, mt19937& rng) {
    r.sched.resize(g.D);
    if (r.refIdx < 0) return;
    int cell = (d0 == 0 || r.sched[d0 - 1].empty()) ? g.start[r.refIdx] : g.spotCell[r.sched[d0 - 1].back().spot];
    auto u01 = [&]() { return (rng() % 1000000) / 1e6; };
    for (int d = d0; d < g.D; d++) {
        int cur = g.spotAt[cell];
        int pick = -1;
        if (cur >= 0 && u01() < pStay) pick = cur;
        else {
            vector<int> c;
            for (int s2 = 0; s2 < g.S; s2++) if (s2 != cur && refTree[s2].tm[cell] <= reach * g.T[d]) c.push_back(s2);
            if (!c.empty()) pick = c[rng() % c.size()];
            else if (cur >= 0) pick = cur;
            else {                                               // nothing in reach: the nearest spot
                int bt = INT32_MAX;
                for (int s2 = 0; s2 < g.S; s2++) if (refTree[s2].tm[cell] < bt) { bt = refTree[s2].tm[cell]; pick = s2; }
            }
        }
        r.sched[d].clear();
        r.sched[d].push_back({pick, g.T[d]});
        cell = g.spotCell[pick];
    }
}

static int g_defaultMu = 1;   // fuel price in quarter-steps per unit: 2 when a tank lasts about a day, else 1

static Params randomParams(mt19937& rng, bool quick) {
    auto pick = [&](initializer_list<double> xs) {
        vector<double> v(xs);
        return v[rng() % v.size()];
    };
    Params p;
    p.cB = (int)pick({0, 0, 2, 4, 6, 8, 12});
    p.cJ = (int)pick({0, 4, 8, 16, 24, 40});
    p.g2 = pick({0, 0.5, 1});
    { double k = getenv("HEX_PRICE") ? atof(getenv("HEX_PRICE")) : 0.0; p.cB = (int)lround(p.cB * k); p.cJ = (int)lround(p.cJ * k); }   // measured: threshold prices do not help
    p.mu = getenv("HEX_MU") ? atoi(getenv("HEX_MU")) : g_defaultMu;
    if (p.mu < 0) p.mu = (int)pick({0, 0, 1, 2});            // HEX_MU=-1: the old random choice
      // measured: a fixed fuel price beats a random one
    p.beta = getenv("HEX_BETA") ? atof(getenv("HEX_BETA")) : pick({0.05, 0.1, 0.1, 0.15, 0.25});
    static const double itScale = getenv("HEX_ITERS") ? atof(getenv("HEX_ITERS")) : 1.0;
    p.iters = (int)(itScale * (quick ? 8000 : pick({20000, 40000, 80000})));
    p.rounds = quick ? 1 : (int)pick({1, 2, 2, 3});
    p.lam = getenv("HEX_LAM") ? atof(getenv("HEX_LAM")) : 1.5;   // measured best (16 seeds x 3 maps)
    p.bTom = getenv("HEX_BTOM") ? atof(getenv("HEX_BTOM")) : 0.0;
    if (p.lam > 0 && rng() % 2) { p.cB = 0; p.cJ = 0; }
    p.t0 = pick({1.0, 0.5, 0.25, 0.12});
    p.cR = getenv("HEX_CR") ? (int)lround(atof(getenv("HEX_CR")) * pick({0, 1, 2, 4})) : 0;
    if (getenv("HEX_CRFIX")) p.cR = atoi(getenv("HEX_CRFIX"));
    p.eps = getenv("HEX_EPS") ? atof(getenv("HEX_EPS")) : pick({0.15, 0.3, 0.5});
    return p;
}

static void writePlan(const string& path, const Game& g, const PlanResult& r) {
    ofstream o(path);
    o << "{\"types\":[";
    for (int a = 0; a < g.A; a++) o << (a ? "," : "") << (a == r.refIdx ? 1 : 0);
    o << "],\"score\":{\"distinct\":" << r.distinct << ",\"daily_sum\":" << r.dailySum << ",\"servings\":" << r.servings
      << "},\"per_day\":[";
    for (int d = 0; d < g.D; d++) {
        o << (d ? "," : "") << "{\"brands\":[";
        bool first = true;
        for (int b = 0; b < g.B; b++)
            if (r.days[d].brandMask >> b & 1) { o << (first ? "" : ",") << g.brandRaw[b]; first = false; }
        o << "],\"servings\":" << r.days[d].servings << "}";
    }
    o << "],\"plan\":[";
    for (int d = 0; d < g.D; d++) {
        o << (d ? "," : "") << "[";
        for (int a = 0; a < g.A; a++) {
            o << (a ? "," : "") << "[";
            const vector<int>& ac = r.days[d].actions[a];
            for (size_t k = 0; k < ac.size(); k++) o << (k ? "," : "") << ac[k];
            o << "]";
        }
        o << "]";
    }
    o << "]}\n";
}

int main(int argc, char** argv) {
    string input, output;
    double seconds = 10;
    int threads = 1;
    uint32_t seed = 1;
    bool verbose = false;
    int forcedRef = -2;
    // --per-day S: play as in a live match with S seconds per decision.  The vehicle types are final after S
    // seconds, day d is final after (d + 2) * S seconds, and the run lasts (D + 1) * S seconds; a final day is
    // never changed again, the search goes on for the days that are still open.
    double perDay = 0;
    for (int i = 1; i < argc; i++) {
        string x = argv[i];
        if (x == "--input" && i + 1 < argc) input = argv[++i];
        else if (x == "--out" && i + 1 < argc) output = argv[++i];
        else if (x == "--time" && i + 1 < argc) seconds = atof(argv[++i]);
        else if (x == "--threads" && i + 1 < argc) threads = atoi(argv[++i]);
        else if (x == "--seed" && i + 1 < argc) seed = (uint32_t)atoi(argv[++i]);
        else if (x == "--refueler" && i + 1 < argc) { string v = argv[++i]; if (v != "auto") forcedRef = atoi(v.c_str()); }
        else if (x == "--verbose") verbose = true;
        else if (x == "--per-day" && i + 1 < argc) perDay = atof(argv[++i]);
    }
    Game g;
    if (input.empty() || output.empty() || !g.load(input)) {
        cerr << "usage: hexplan --input game.txt --out plan.json [--time s] [--threads n] [--seed s] [--verbose]\n";
        return 2;
    }
    threads = max(1, threads);
    if (perDay > 0) seconds = perDay * (g.D + 1);
    {
        double meanT = 0;
        for (int t : g.T) meanT += t;
        meanT /= max(1, g.D);
        g_defaultMu = g.fuelLimit < 1.5 * meanT ? 2 : 1;
        g_fastMode = getenv("HEX_FAST") ? atoi(getenv("HEX_FAST")) : 0;
        g_fastMu = getenv("HEX_FASTMU") ? atoi(getenv("HEX_FASTMU")) : 0;
        // measured at 300 s: chasing gains 5-14 servings where a tank lasts under two days and loses up to 6 where it lasts longer
        // short days with a tight tank (practice set of 2026-11-14): chase + DP tanker schedule + team search.  Measured
        // under the server fuel order at 15 s/day: +11.8 daily brands over a fixed stop (PROJECT_STATUS.md).
        const bool shortTight = g.fuelLimit < 2.0 * meanT && meanT < 1.7 * (g.H + g.W);
        g_chase = getenv("HEX_CHASE") ? atoi(getenv("HEX_CHASE")) : (g.fuelLimit < 2.0 * meanT ? 1 : 0);
        g_chThr = getenv("HEX_CHTHR") ? atof(getenv("HEX_CHTHR")) : 0.3;
        g_chPen = getenv("HEX_CHPEN") ? atoi(getenv("HEX_CHPEN")) : 4;
        g_chJit = getenv("HEX_CHJIT") ? atoi(getenv("HEX_CHJIT")) : 1;
        g_chLam = getenv("HEX_CHLAM") ? atof(getenv("HEX_CHLAM")) : 3.0;
        g_knnPct = getenv("HEX_KNN") ? atoi(getenv("HEX_KNN")) : 0;
        if (getenv("HEX_REST")) for (const char* q = getenv("HEX_REST"); *q;) {
            const int v = atoi(q);
            if (v >= 0 && v < 32) g_restMask |= 1u << v;
            while (*q && *q != ',') q++;
            if (*q == ',') q++;
        }
        g_restP = getenv("HEX_RESTP") ? atoi(getenv("HEX_RESTP")) : 8;
        g_muK = getenv("HEX_MUK") ? atof(getenv("HEX_MUK")) : 0.0;
        g_kappa = getenv("HEX_KAPPA") ? atof(getenv("HEX_KAPPA")) : 0.0;
        g_kappaShort = getenv("HEX_KAPPAS") ? atof(getenv("HEX_KAPPAS")) : g_kappa;
        for (int e = 0; e < 64; e++) g_muDay[e] = -1;
        if (getenv("HEX_MUD")) {
            int e = 0;
            for (const char* q = getenv("HEX_MUD"); *q && e < 64; e++) {
                g_muDay[e] = atoi(q);
                while (*q && *q != ',') q++;
                if (*q == ',') q++;
            }
        }
        g_knnK = max(1, min(16, getenv("HEX_KNNK") ? atoi(getenv("HEX_KNNK")) : 8));
        g_chLook = getenv("HEX_CHLOOK") ? atoi(getenv("HEX_CHLOOK")) : 12;
        g_tdp = getenv("HEX_TDP") ? atoi(getenv("HEX_TDP")) : (shortTight ? 2 : 0);
        g_team = getenv("HEX_TEAM") ? atoi(getenv("HEX_TEAM")) : (shortTight ? 1 : 0);
        g_rdv = getenv("HEX_RDV") ? atoi(getenv("HEX_RDV")) : 0;
        g_rdvThr = getenv("HEX_RDVTHR") ? atof(getenv("HEX_RDVTHR")) : 0.25;
        g_rdvK = getenv("HEX_RDVK") ? atoi(getenv("HEX_RDVK")) : 6;
        g_rdvTomW = getenv("HEX_RDVTW") ? atoi(getenv("HEX_RDVTW")) : 20;
        g_rdvPri = getenv("HEX_RDVPRI") ? atoi(getenv("HEX_RDVPRI")) : 1;
        g_ruleB = getenv("HEX_RULEB") ? atoi(getenv("HEX_RULEB")) : 1;
        g_chFill = getenv("HEX_CHFILL") ? atoi(getenv("HEX_CHFILL")) : 0;
    }

    // hub candidates: spots with the smallest total fuel distance to all other spots
    vector<int> hubCands;
    {
        static int cost[MAXN];
        static uint8_t st[MAXN];
        for (int c = 0; c < g.N; c++) { cost[c] = g.fuelc[c]; st[c] = 1; }
        vector<pair<long long, int>> rank;
        Tree* t = new Tree();
        for (int s = 0; s < g.S; s++) {
            buildTree(g, g.spotCell[s], cost, st, *t);
            long long sum = 0;
            for (int q = 0; q < g.S; q++) sum += t->fu[g.spotCell[q]];
            rank.push_back({sum, s});
        }
        delete t;
        sort(rank.begin(), rank.end());
        for (int i = 0; i < (int)rank.size() && i < 8; i++) hubCands.push_back(rank[i].second);
    }
    if (getenv("HEX_HUB")) {                                 // experiment: fixed list of hub spots, e.g. HEX_HUB=9,17
        hubCands.clear();
        for (const char* q = getenv("HEX_HUB"); *q;) {
            int v = atoi(q);
            if (v >= 0 && v < g.S) hubCands.push_back(v);
            while (*q && *q != ',') q++;
            if (*q == ',') q++;
        }
        if (hubCands.empty()) hubCands.push_back(0);
    }
    if (verbose) { cerr << "hub candidates:"; for (int h : hubCands) cerr << " " << h; cerr << endl; }

    // spots the refueler may move to: the central ones (more often) plus every spot
    vector<int> moveCands = hubCands;
    for (int rep = 0; rep < 2; rep++) for (int h : hubCands) moveCands.push_back(h);
    for (int s2 = 0; s2 < g.S; s2++) moveCands.push_back(s2);
    auto pickMove = [](mt19937& r) { static const double v[] = {0, 0, 0.15, 0.3, 0.6}; static const double fx = getenv("HEX_PMOVE") ? atof(getenv("HEX_PMOVE")) : 0.0;   /* measured: random refueler moves hurt */ return fx >= 0 ? fx : v[r() % 5]; };

    vector<Tree> refTree(g.S);
    {
        static int cost[MAXN];
        static uint8_t st[MAXN];
        for (int c = 0; c < g.N; c++) { st[c] = g.terr[c] == 2 ? 3 : 2; cost[c] = 4 * st[c] + (g.terr[c] == 1 ? 12 : 0); }
        for (int s2 = 0; s2 < g.S; s2++) buildTree(g, g.spotCell[s2], cost, st, refTree[s2]);
    }
    mutex mu;
    PlanResult best;
    bool haveBest = false;
    struct Opt { int ref, hub; tuple<int, int, int> key; int runs; };
    vector<Opt> table;
    atomic<long long> runsDone{0}, improvements{0};
    auto t0 = chrono::steady_clock::now();
    auto elapsed = [&]() { return chrono::duration<double>(chrono::steady_clock::now() - t0).count(); };

    atomic<long long> ties{0}, agentDays{0};
    // per move kind: 0 schedule, 1 whole day, 2 one patrol-day, 3 fresh full run, 4 suffix, 5 exploration and the rest
    atomic<long long> mvTry[12], mvWin[12], mvTie[12], mvUs[12];
    for (int i = 0; i < 12; i++) { mvTry[i] = 0; mvWin[i] = 0; mvTie[i] = 0; mvUs[i] = 0; }
    // move mix in percent: fresh full run, suffix, schedule, whole day; the rest is one patrol-day.  Measured per
    // thread-second the patrol-day move wins about 15 times as often as any other kind, and the old mix 4,6,18,20
    // gave it 5% of the time; 0,1,3,4 gains 32 servings over 8 maps at 300 s x 7 threads (5 seeds).
    int mixF = 0, mixS = 1, mixC = 3, mixD = 4;
    const int beamPct = getenv("HEX_BEAM") ? atoi(getenv("HEX_BEAM")) : 0;   // % of the patrol-day moves done as beam day moves
    const int ibeamPct = getenv("HEX_IBEAM") ? atoi(getenv("HEX_IBEAM")) : 0;    // % done as insertion-beam day moves
    const int ibeamPPct = getenv("HEX_IBEAMP") ? atoi(getenv("HEX_IBEAMP")) : 0;  // % of patrol-day moves repaired by the insertion beam
    const int zonePct = getenv("HEX_ZONE") ? atoi(getenv("HEX_ZONE")) : 0;        // % done as zone-planning day moves
    const int tspPPct = getenv("HEX_TSPP") ? atoi(getenv("HEX_TSPP")) : 0;
    const int coverPct = getenv("HEX_COVER") ? atoi(getenv("HEX_COVER")) : 0;     // % done as fleet-cover day moves
    const int coverT = getenv("HEX_CVT") ? atoi(getenv("HEX_CVT")) : 105;         // only days of at most this many steps        // % of patrol-day moves starting with exact orienteering
    // Adaptive choice (HEX_ADAPT bit 1: move kinds, bit 2: parameters).  Every arm keeps a reward and the thread time
    // it used, both decayed with its own time (half-life HEX_ATAU thread-seconds); a move gets rwDaily for a better
    // brand count, rwServ for more servings only, rwTie for an equal plan.  The time share of an arm is proportional to
    // its reward rate, with a floor; it is picked with probability share / mean cost, so it gets that share of time.
    const int adaptBits = getenv("HEX_ADAPT") ? atoi(getenv("HEX_ADAPT")) : 0;
    const bool adOps = adaptBits & 1, adPrm = adaptBits & 2;
    const double adTau = getenv("HEX_ATAU") ? atof(getenv("HEX_ATAU")) : 4.0;
    const double adPTau = getenv("HEX_APTAU") ? atof(getenv("HEX_APTAU")) : 20.0;
    const double adFloor = getenv("HEX_AFLOOR") ? atof(getenv("HEX_AFLOOR")) : 0.03;
    double rwDaily = 30, rwServ = 10, rwTie = 1;
    if (getenv("HEX_ARW")) sscanf(getenv("HEX_ARW"), "%lf,%lf,%lf", &rwDaily, &rwServ, &rwTie);
    struct Arm { double r = 0, c = 0, n = 0; long long picks = 0; double tot = 0, totT = 0; };
    struct Bandit {
        vector<Arm> a;
        vector<char> on;
        double tau = 4, floor = 0.03;
        void init(const vector<double>& share, double priorT, double r0, double c0) {
            a.assign(share.size(), Arm());
            on.assign(share.size(), 1);
            double sm = 0;
            for (double x : share) sm += x;
            for (size_t i = 0; i < share.size(); i++) {
                const double sh = share[i] / sm;
                a[i].c = priorT * max(0.02, sh);
                a[i].n = a[i].c / c0;
                a[i].r = a[i].c * r0 * sh * share.size();
            }
        }
        int pick(mt19937& rng, uint32_t mask = ~0u) const {
            const int n = (int)a.size();
            double rate[16], w[16], sr = 0;
            int m = 0;
            for (int i = 0; i < n; i++) if (on[i] && (mask >> i & 1)) { rate[i] = a[i].r / max(1e-9, a[i].c); sr += rate[i]; m++; }
            if (m == 0) return -1;
            double sw = 0;
            for (int i = 0; i < n; i++) {
                w[i] = 0;
                if (!on[i] || !(mask >> i & 1)) continue;
                const double share = floor + (1.0 - floor * m) * (sr > 0 ? rate[i] / sr : 1.0 / m);
                const double cost = a[i].c / max(1e-9, a[i].n);
                w[i] = share / max(1e-6, cost);
                sw += w[i];
            }
            double u = uniform_real_distribution<double>(0, sw)(rng);
            for (int i = 0; i < n; i++) { if (w[i] <= 0) continue; u -= w[i]; if (u <= 0) return i; }
            for (int i = n - 1; i >= 0; i--) if (w[i] > 0) return i;
            return -1;
        }
        void update(int i, double rew, double cost) {
            if (i < 0) return;
            Arm& x = a[i];
            const double l = pow(0.5, cost / tau);
            x.r = x.r * l + rew; x.c = x.c * l + cost; x.n = x.n * l + 1;
            x.picks++; x.tot += rew; x.totT += cost;
        }
    };
    mutex amu;
    // operator arms: suffix, schedule, whole day, patrol-day, beam day, insertion-beam day, patrol-day + insertion beam
    Bandit opB;
    {
        opB.init({1.0, 3.0, 4.0, 92.0, 4.0, 4.0, 4.0, 4.0, 8.0}, 2.0, 20.0, 0.02);
        opB.tau = adTau; opB.floor = adFloor;
        const int aops = getenv("HEX_AOPS") ? atoi(getenv("HEX_AOPS")) : 15;
        for (int i = 0; i < 9; i++) opB.on[i] = (aops >> i & 1) ? 1 : 0;
    }
    // parameter slots: iters, rounds, t0, beta, eps, light iterations, pin
    static const double prmVals[7][5] = {{20000, 40000, 80000}, {1, 2, 3}, {1.0, 0.5, 0.25, 0.12}, {0.05, 0.1, 0.15, 0.25},
                                         {0.15, 0.3, 0.5}, {1500, 3000, 6000}, {0, 1, 2, 3, 4}};
    static const int prmN[7] = {3, 3, 4, 4, 3, 3, 5};
    vector<Bandit> prmB(7);
    for (int k = 0; k < 7; k++) {
        vector<double> sh(prmN[k], 1.0);
        if (k == 6) sh = {30, 17.5, 17.5, 17.5, 17.5};
        prmB[k].init(sh, 2.0, 20.0, 0.02);
        prmB[k].tau = adPTau; prmB[k].floor = 0.05;
    }
    if (getenv("HEX_MIX")) sscanf(getenv("HEX_MIX"), "%d,%d,%d,%d", &mixF, &mixS, &mixC, &mixD);
    // Islands: groups of threads that improve their own incumbent (cur[i]); `best` is the record over all of them.
    const int K = max(1, min(getenv("HEX_ISLANDS") ? atoi(getenv("HEX_ISLANDS")) : 1, 8));
    const double temp0 = getenv("HEX_T") ? atof(getenv("HEX_T")) : 0.0;
    vector<PlanResult> cur(K);
    vector<char> curInit(K, 0);
    vector<PlanResult> bestByRef(g.A + 1);
    vector<char> haveRef(g.A + 1, 0);
    bool merged = false;
    // Restarts (HEX_RESTART = seconds without a better key): the search goes back to the plan it had when the
    // exploration ended and takes another path; `best` keeps the record over all attempts.  The last part of the
    // run (HEX_RPOLISH, fraction of the time) always continues from the record.
    const double rsStall = getenv("HEX_RESTART") ? atof(getenv("HEX_RESTART")) : 0.0;
    const double rsPolish = seconds * (getenv("HEX_RPOLISH") ? atof(getenv("HEX_RPOLISH")) : 0.1);
    const double rsMin = getenv("HEX_RMIN") ? atof(getenv("HEX_RMIN")) : 40.0;
    PlanResult startPlan;
    bool haveStart = false, polished = false;
    double lastGain = 0;
    int epoch = 0, restarts = 0;
    const bool gainLog = verbose && getenv("HEX_GAINLOG") && atoi(getenv("HEX_GAINLOG")) != 0;
    // Race (HEX_RACE = number of candidates): the exploration ranks the refueler choices with quick runs only, so
    // the best few each get a slice of the real search (HEX_RSLICE seconds) before one of them is kept.
    const int raceN = getenv("HEX_RACE") ? atoi(getenv("HEX_RACE")) : 0;
    const double raceSlice = getenv("HEX_RSLICE") ? atof(getenv("HEX_RSLICE")) : 25.0;
    int raceStage = -1;
    double raceT0 = 0;
    vector<PlanResult> racePlans, raceRes;
    atomic<long long> downhill{0}, xovers{0}, xwins{0}, deeps{0}, deepWins{0}, screens{0};
    // live play: number of days that are final at time `now`
    auto frozenDays = [&](double now) { return perDay > 0 ? max(0, min(g.D, (int)(now / perDay) - 1)) : 0; };
    // u: uniform random number in [0,1); temp: acceptance temperature (0 = never accept a worse plan)
    // ep: restart epoch the plan was derived in (-1: not derived from the incumbent)
    auto publish = [&](const PlanResult& r, bool derived, int isl, double u, double temp, bool xo = false, int ep = -1, const char* tag = nullptr, int firstDay = 0) {
        lock_guard<mutex> lk(mu);
        if (perDay > 0 && haveBest && curInit[isl] && firstDay < frozenDays(elapsed())) return;   // touches a day that is already final
        bool found = false;
        for (Opt& o : table)
            if (o.ref == r.refIdx && o.hub == r.hub) { o.key = max(o.key, r.key()); o.runs++; found = true; }
        if (!found) table.push_back({r.refIdx, r.hub, r.key(), 1});
        int ri = r.refIdx < 0 ? g.A : r.refIdx;
        if (!haveRef[ri] || r.key() > bestByRef[ri].key()) { bestByRef[ri] = r; haveRef[ri] = 1; }
        if (!haveBest || r.key2() > best.key2()) { best = r; haveBest = true; improvements++; }
        if (!curInit[isl]) return;
        if (ep >= 0 && ep != epoch) return;                      // derived from an incumbent that was dropped by a restart
        PlanResult& c = cur[isl];
        if (r.key2() > c.key2()) {
            if (r.key() > c.key()) {
                lastGain = elapsed();
                if (gainLog && tag) cerr << "gain at=" << lastGain << " +" << (r.servings - c.servings) << " to=" << r.servings << " " << tag << "\n";
            }
            c = r;
            if (xo) xwins++;
        }
        else if (derived && r.key2() == c.key2()) { c = r; ties++; }
        else if (derived && temp > 0 && r.distinct == c.distinct && r.dailySum == c.dailySum &&
                 u < exp((r.servings - c.servings) / temp)) { c = r; downhill++; }
    };
    // acceptance during the day-by-day sweep: compare only days 0..e
    auto publishStage = [&](const PlanResult& r, int e) {
        lock_guard<mutex> lk(mu);
        auto a = prefixKey(r, e), b = prefixKey(best, e);
        if (a > b) { best = r; improvements++; }
        else if (a == b) { best = r; ties++; }
    };
    const double sweepFrac = getenv("HEX_SWEEP") ? atof(getenv("HEX_SWEEP")) : 0.0;
    bool repaired = false;
    int sweepStage = -1;                                 // last window start whose days were made consistent
    const int sweepW = getenv("HEX_W") ? atoi(getenv("HEX_W")) : 3;
    // HEX_FREEZE=k: the sweep phase optimises only days 0..k-1 (as a k-day game); these days then stay fixed
    // until HEX_UNFREEZE (fraction of the run time)
    const int frz = min(g.D - 1, max(0, getenv("HEX_FREEZE") ? atoi(getenv("HEX_FREEZE")) : 0));
    const double unfreezeAt = seconds * (getenv("HEX_UNFREEZE") ? atof(getenv("HEX_UNFREEZE")) : 0.8);

    const double exploreUntil = perDay > 0 ? perDay : min(0.2 * seconds, getenv("HEX_EXPLORE") ? atof(getenv("HEX_EXPLORE")) : 45.0);
    // HEX_NEAR: in live play, percentage of the moves that work on one of the next two open days
    // (5 maps, 5 s per day x 7 threads, 4 seeds: 80 gains 4.2 brand-days over 0, 50 gains 2.8, 30 gains 0)
    const int nearPct = getenv("HEX_NEAR") ? atoi(getenv("HEX_NEAR")) : 80;
    auto worker = [&](int id) {
        Planner pl(g, seed * 7919u + 104729u * (uint32_t)(id + 1));
        mt19937 rng(seed * 31u + 977u * (uint32_t)(id + 1));
        int counter = id;
        const int isl = id % K;
        const double mergeAt = exploreUntil + 0.7 * (seconds - exploreUntil);
        while (elapsed() < seconds) {
            double now = elapsed();
            PlanResult r;
            int d0 = 0, heavy = 1000, lightIters = 3000;
            uint32_t forceMask = 0;
            bool forceAll = true, tie = false;
            int pinFrom = 1000, pinLen = 0;
            bool neutralD0 = false;
            int mvKind = -1, myEpoch = -1;
            int opArm = -1, prmArm[7] = {-1, -1, -1, -1, -1, -1, -1};
            bool endMove = false, isExplore = false;
            tuple<int, int, int> snapKey{-1, -1, -1};
            const double sweepEnd = exploreUntil + sweepFrac * (seconds - exploreUntil);
            if (haveBest && now >= exploreUntil && now < sweepEnd) {
                // day-by-day sweep: all threads work on the same day; exact evaluation of that day and the next
                int stage = frz > 0 ? (int)(rng() % frz) : min(g.D - 1, (int)((now - exploreUntil) / (sweepEnd - exploreUntil) * g.D));
                const int wEnd = frz > 0 ? frz : stage + sweepW;
                if (frz == 0) {
                    // the window moved on: its new last day was planned for an older prefix and its recorded result
                    // is not real; re-validate the window once before candidates are compared with it
                    lock_guard<mutex> lk(mu);
                    if (stage > sweepStage) {
                        pl.prm = randomParams(rng, false);
                        pl.run(best, stage, 0, false, 1, 6000, wEnd);
                        sweepStage = stage;
                    }
                }
                { lock_guard<mutex> lk(mu); r = best; }
                pl.prm = randomParams(rng, false);
                // HEX_WIN=1: the window stage..wEnd-1 is searched as a small game of its own (any of its days may
                // be re-planned); 0: only the first day of the window is re-planned
                static const int winMode = getenv("HEX_WIN") ? atoi(getenv("HEX_WIN")) : 0;
                static const int winSched = getenv("HEX_WINSCHED") ? atoi(getenv("HEX_WINSCHED")) : 10;
                static const int winDay = getenv("HEX_WINDAY") ? atoi(getenv("HEX_WINDAY")) : 30;
                if (winMode && frz == 0 && rng() % 2) stage += rng() % max(1, min(g.D, wEnd) - stage);
                int mode = rng() % 100;
                if (mode < winSched && r.refIdx >= 0 && !r.chase) {
                    if (winMode && rng() % 100 < 75) mutateSchedule(g, r, stage, moveCands, rng);
                    else drawSchedule(g, r, stage, moveCands, pickMove(rng), rng);
                } else if (mode < winSched + winDay) {
                    // whole day
                } else {
                    int p = rng() % g.A;
                    while (p == r.refIdx) p = rng() % g.A;
                    forceMask = 1u << p;
                    forceAll = false;
                }
                pl.run(r, stage, forceMask, forceAll, 1, 6000, wEnd);
                runsDone++;
                agentDays += pl.replanned;
                publishStage(r, min(wEnd - 1, g.D - 1));
                continue;
            }
            if (haveBest && now >= sweepEnd && sweepFrac > 0) {
                lock_guard<mutex> lk(mu);
                if (!repaired) {                                 // make every day consistent with its predecessors
                    pl.prm = randomParams(rng, false);
                    pl.run(best, 0, 0, false, 1, 6000);
                    repaired = true;
                }
            }
            if (now < exploreUntil || !haveBest) {
                isExplore = true;
                // exploration: every (refueler, hub) option, quick settings first
                int nref = g.A + 1;
                int ri = counter % nref;
                r.refIdx = forcedRef != -2 ? forcedRef : (ri == g.A ? -1 : ri);
                r.hub = r.refIdx >= 0 ? hubCands[(counter / nref + rng()) % hubCands.size()] : -1;
                r.chase = r.refIdx >= 0 && (g_chase == 1 || (g_chase == 2 && (counter / nref) % 2 == 0)) ? 1 : 0;
                counter++;
                pl.prm = randomParams(rng, now < 0.3 * exploreUntil);
                static const int rdvPct = getenv("HEX_RDV") ? atoi(getenv("HEX_RDV")) : 0;
                const bool useRdv = r.refIdx >= 0 && (int)(rng() % 100) < rdvPct;
                static const double rdvMove[] = {0.0, 0.3, 0.6, 1.0};
                static const double rdvReach[] = {0.3, 0.5, 0.7};
                if (useRdv) drawRendezvous(g, r, 0, refTree, 1.0 - rdvMove[rng() % 4], rdvReach[rng() % 3], rng);
                else drawSchedule(g, r, 0, moveCands, pickMove(rng), rng);
                r.rdv.assign(g.D, useRdv ? 1 : 0);
            } else {
                PlanResult snap, other;
                bool haveOther = false;
                vector<Opt> tb;
                {
                    lock_guard<mutex> lk(mu);
                    if (!merged && now >= mergeAt) {             // final phase: every island continues from the record
                        for (int i = 0; i < K; i++) { cur[i] = best; curInit[i] = 1; }
                        merged = true;
                    }
                    if (!curInit[isl]) {
                        // island i starts from the i-th best refueler choice when that is not much worse than the best
                        vector<int> ord;
                        for (int i = 0; i <= g.A; i++) if (haveRef[i]) ord.push_back(i);
                        sort(ord.begin(), ord.end(), [&](int a, int b) { return bestByRef[a].key() > bestByRef[b].key(); });
                        const PlanResult& cand = bestByRef[ord[isl % ord.size()]];
                        bool close = cand.distinct == best.distinct && cand.dailySum == best.dailySum &&
                                     cand.servings * 100 >= best.servings * 96;
                        cur[isl] = close ? cand : best;
                        curInit[isl] = 1;
                    }
                    if (raceN > 1 && K == 1) {
                        if (raceStage < 0) {                         // first step after the exploration: line the candidates up
                            vector<int> ord;
                            for (int i = 0; i <= g.A; i++) if (haveRef[i]) ord.push_back(i);
                            sort(ord.begin(), ord.end(), [&](int a, int b) { return bestByRef[a].key() > bestByRef[b].key(); });
                            for (int i : ord) {
                                const PlanResult& c = bestByRef[i];
                                if ((int)racePlans.size() < raceN && c.distinct == best.distinct && c.dailySum == best.dailySum &&
                                    c.servings * 100 >= best.servings * 96) racePlans.push_back(c);
                            }
                            if (racePlans.empty()) racePlans.push_back(best);
                            raceStage = 0;
                            raceT0 = now;
                            cur[0] = racePlans[0];
                            epoch++;
                        } else if (raceStage < (int)racePlans.size() && (int)((now - raceT0) / raceSlice) > raceStage) {
                            if (verbose) cerr << "race ref=" << cur[0].refIdx << " hub=" << cur[0].hub << " from=" << racePlans[raceStage].servings
                                              << " reached=" << cur[0].servings << " at=" << now << "\n";
                            raceRes.push_back(cur[0]);
                            raceStage++;
                            if (raceStage < (int)racePlans.size()) cur[0] = racePlans[raceStage];
                            else {
                                int w = 0;
                                for (int i = 1; i < (int)raceRes.size(); i++) if (raceRes[i].key2() > raceRes[w].key2()) w = i;
                                cur[0] = raceRes[w];
                                if (verbose) cerr << "race winner ref=" << cur[0].refIdx << " servings=" << cur[0].servings << "\n";
                            }
                            epoch++;
                        }
                    }
                    if (rsStall > 0 && K == 1) {
                        if (!haveStart) { startPlan = cur[0]; haveStart = true; lastGain = now; }
                        else if (!polished && now >= seconds - rsPolish) {
                            polished = true;
                            if (cur[0].key() < best.key()) { cur[0] = best; epoch++; }
                        } else if (!polished && now - lastGain > rsStall && seconds - rsPolish - now > rsMin) {
                            if (verbose) cerr << "restart at=" << now << " attempt=" << cur[0].servings << " record=" << best.servings << "\n";
                            cur[0] = startPlan;
                            epoch++; restarts++;
                            lastGain = now;
                        }
                    }
                    snap = cur[isl];
                    snapKey = snap.key();
                    myEpoch = epoch;
                    tb = table;
                    static const int xPct = getenv("HEX_XOVER") ? atoi(getenv("HEX_XOVER")) : 15;
                    if (K > 1 && !merged && (int)(rng() % 100) < xPct) {
                        int j = (isl + 1 + rng() % (K - 1)) % K;
                        if (curInit[j] && cur[j].refIdx == snap.refIdx && (int)cur[j].days.size() == g.D &&
                            (int)snap.days.size() == g.D) { other = cur[j]; haveOther = true; }
                    }
                }
                pl.prm = randomParams(rng, false);
                static const int li[] = {1500, 3000, 6000};
                lightIters = (int)(li[rng() % 3] * (getenv("HEX_LIGHT") ? atof(getenv("HEX_LIGHT")) : 1.0));
                if (adPrm) {
                    static const double itScale = getenv("HEX_ITERS") ? atof(getenv("HEX_ITERS")) : 1.0;
                    lock_guard<mutex> lk(amu);
                    for (int k = 0; k < 6; k++) prmArm[k] = prmB[k].pick(rng);
                    pl.prm.iters = (int)(itScale * prmVals[0][prmArm[0]]);
                    pl.prm.rounds = (int)prmVals[1][prmArm[1]];
                    pl.prm.t0 = prmVals[2][prmArm[2]];
                    if (!getenv("HEX_BETA")) pl.prm.beta = prmVals[3][prmArm[3]];
                    if (!getenv("HEX_EPS")) pl.prm.eps = prmVals[4][prmArm[4]];
                    lightIters = (int)(prmVals[5][prmArm[5]] * (getenv("HEX_LIGHT") ? atof(getenv("HEX_LIGHT")) : 1.0));
                }
                static const int deepPct = getenv("HEX_DEEP") ? atoi(getenv("HEX_DEEP")) : 0;
                static const int deepLen = getenv("HEX_DEEPLEN") ? atoi(getenv("HEX_DEEPLEN")) : 24;
                if (!haveOther && g.D > 1 && (int)(rng() % 100) < deepPct) {
                    // deep move: gain servings on the days up to d0, then repair the later days privately
                    r = snap;
                    int dd0 = rng() % (g.D - 1);
                    uint32_t fm = 0; bool fa = true;
                    if (rng() % 2) { int p = rng() % g.A; while (p == r.refIdx) p = rng() % g.A; fm = 1u << p; fa = false; }
                    pl.run(r, dd0, fm, fa, 1, lightIters);
                    runsDone++;
                    if (prefixKey(r, dd0) > prefixKey(snap, dd0) && r.key() < snap.key()) {
                        deeps++;
                        for (int it = 0; it < deepLen && elapsed() < seconds && r.key() < snap.key(); it++) {
                            PlanResult c = r;
                            int dd = dd0 + 1 + rng() % (g.D - dd0 - 1);
                            if (it < 4) dd = min(g.D - 1, dd0 + 1 + it / 2);
                            int p = rng() % g.A; while (p == c.refIdx) p = rng() % g.A;
                            pl.prm = randomParams(rng, false);
                            int pf = 1000, pn = 0, z = rng() % 3;
                            if (z == 0) { pf = dd; pn = 100; } else if (z == 1) { pf = dd + 1; pn = 100; }
                            bool all = rng() % 4 == 0;
                            pl.run(c, dd, all ? 0 : 1u << p, all, 1, lightIters, 1000, pf, pn);
                            runsDone++;
                            if (c.key2() >= r.key2()) r = c;
                        }
                        if (r.key() >= snap.key()) deepWins++;
                    }
                    publish(r, true, isl, 0.5, 0);
                    continue;
                }
                int mode = rng() % 100;
                int lo = (frz > 0 && sweepFrac > 0 && now < unfreezeAt) ? frz : 0;
                int span = g.D - lo;                             // the move works on a day in lo..lo+span-1
                if (perDay > 0) {
                    lo = min(g.D - 1, max(lo, frozenDays(now)));
                    span = g.D - lo;
                    if ((int)(rng() % 100) < nearPct) span = min(span, 2);
                }
                // thresholds of the move kinds; a chasing refueler has no schedule
                int thF = mixF, thS = thF + mixS, thC = thS + (snap.chase ? 0 : mixC), thD = thC + mixD;
                if (lo > 0 && mode < thF) mode = thF;
                bool useBeam = false, useIBeam = false, useIBeamP = false, useZone = false, useTspP = false, useCover = false;
                if (adOps && !haveOther) {
                    {
                        lock_guard<mutex> lk(amu);
                        opArm = opB.pick(rng, snap.chase ? ~2u : ~0u);
                    }
                    thF = 0; thS = 1; thC = 2; thD = 3;
                    mode = opArm == 0 ? 0 : opArm == 1 ? 1 : opArm == 2 ? 2 : 3;
                    useBeam = opArm == 4;
                    useIBeam = opArm == 5;
                    useIBeamP = opArm == 6;
                    useZone = opArm == 7;
                    useTspP = opArm == 8;
                } else if (mode >= thD) {
                    const int z = rng() % 100;
                    useBeam = z < beamPct;
                    useIBeam = !useBeam && z < beamPct + ibeamPct;
                    useZone = !useBeam && !useIBeam && z < beamPct + ibeamPct + zonePct;
                    useCover = !useBeam && !useIBeam && !useZone && z < beamPct + ibeamPct + zonePct + coverPct;
                    useIBeamP = ibeamPPct > 0 && !useBeam && !useIBeam && !useZone && (int)(rng() % 100) < ibeamPPct;
                    useTspP = tspPPct > 0 && !useBeam && !useIBeam && !useZone && !useIBeamP && (int)(rng() % 100) < tspPPct;
                }
                if (haveOther) {
                    // crossover: our days 0..k-1, a bridge day k that ends where the other plan ends, then its days
                    r = snap;
                    int k = 1 + rng() % (g.D - 1);
                    for (int d = k; d < g.D; d++) { r.days[d] = other.days[d]; r.sched[d] = other.sched[d]; }
                    d0 = k; heavy = 1; pinFrom = k; pinLen = 1;
                    xovers++;
                    mode = -1;
                } else if (mode < thF) {
                    mvKind = 3;
                    // full run on one of the best few options
                    sort(tb.begin(), tb.end(), [](const Opt& a, const Opt& b) { return a.key > b.key; });
                    int k = rng() % min<size_t>(3, tb.size());
                    r.refIdx = tb[k].ref; r.hub = tb[k].hub;
                    r.chase = r.refIdx >= 0 ? snap.chase : 0;
                    drawSchedule(g, r, 0, moveCands, pickMove(rng), rng);
                    r.rdv = snap.rdv;
                    r.rdv.resize(g.D, 0);
                } else if (mode < thS) {
                    mvKind = 4;
                    r = snap;                                    // re-plan a whole suffix, routes inherited
                    d0 = lo + rng() % span;
                    if (rng() % 100 < 30) drawSchedule(g, r, d0, moveCands, pickMove(rng), rng);
                } else if (mode < thC) {
                    r = snap;                                    // new refueler schedule from day d0 on
                    d0 = lo + rng() % span;
                    static const int screenK = getenv("HEX_SCREEN") ? atoi(getenv("HEX_SCREEN")) : 0;
                    static const int rdvFlip = getenv("HEX_RDVFLIP") ? atoi(getenv("HEX_RDVFLIP")) : 0;
                    if ((int)r.rdv.size() != g.D) r.rdv.assign(g.D, 0);
                    if (r.refIdx >= 0 && (int)(rng() % 100) < rdvFlip) { r.rdv[d0] ^= 1; snap.rdv = r.rdv; }
                    // excursion: the refueler leaves its place for a spot near what the team misses, serves the patrols
                    // there (overnight and back the next morning, or out and back within the day) and returns
                    static const int excPct = getenv("HEX_EXC") ? atoi(getenv("HEX_EXC")) : 0;
                    bool excDone = false;
                    if (r.refIdx >= 0 && !r.chase && (int)r.days.size() == g.D && (int)r.sched.size() == g.D && !r.sched[d0].empty() &&
                        (int)(rng() % 100) < excPct) {
                        const int home = r.sched[d0].front().spot;
                        const bool two = d0 + 1 < g.D && !r.sched[d0 + 1].empty() && rng() % 100 < 60;
                        const int back = two ? (d0 + 2 < g.D && !r.sched[d0 + 2].empty() ? r.sched[d0 + 2].front().spot : home)
                                             : r.sched[d0].back().spot;
                        vector<int> miss;
                        for (int e = d0; e <= min(g.D - 1, d0 + 1); e++)
                            for (int s2 = 0; s2 < g.S; s2++) if (!(r.days[e].brandMask >> g.spotBrand[s2] & 1)) miss.push_back(s2);
                        int tgt = -1;
                        for (int tries = 0; tries < 8 && tgt < 0; tries++) {
                            int s2 = rng() % g.S;
                            if (!miss.empty() && rng() % 100 < 75) {
                                const int m = miss[rng() % miss.size()];
                                s2 = m;
                                if (rng() % 2) {                 // one of the three spots nearest to the missed one
                                    int near[3] = {-1, -1, -1};
                                    for (int x = 0; x < g.S; x++) {
                                        if (x == m) continue;
                                        int y = x;
                                        for (int k = 0; k < 3 && y >= 0; k++)
                                            if (near[k] < 0 ||refTree[m].tm[g.spotCell[y]] < refTree[m].tm[g.spotCell[near[k]]]) swap(y, near[k]);
                                    }
                                    const int k = rng() % 3;
                                    if (near[k] >= 0) s2 = near[k];
                                }
                            }
                            if (s2 == home) continue;
                            const int go = refTree[s2].tm[g.spotCell[home]], ret = refTree[back].tm[g.spotCell[s2]];
                            if (two ? (go > 0.7 * g.T[d0] || ret > 0.6 * g.T[d0 + 1]) : (go + ret > 0.8 * g.T[d0])) continue;
                            tgt = s2;
                        }
                        if (tgt >= 0) {
                            const int go = refTree[tgt].tm[g.spotCell[home]], ret = refTree[back].tm[g.spotCell[tgt]];
                            if (two) {
                                const int room = g.T[d0] - go;
                                r.sched[d0].resize(1);
                                r.sched[d0][0].leave = max(0, room - (int)(rng() % (room / 2 + 1)));
                                r.sched[d0].push_back({tgt, g.T[d0]});
                                const int room1 = g.T[d0 + 1] - ret;
                                r.sched[d0 + 1].clear();
                                r.sched[d0 + 1].push_back({tgt, (int)min(rng() % (room1 + 1), rng() % (room1 + 1))});
                                if (back != tgt) r.sched[d0 + 1].push_back({back, g.T[d0 + 1]});
                                else r.sched[d0 + 1].back().leave = g.T[d0 + 1];
                            } else {
                                const int slack = g.T[d0] - go - ret;
                                const int a = rng() % (slack / 2 + 1), dwell = rng() % (slack - a + 1);
                                r.sched[d0].resize(1);
                                r.sched[d0][0].leave = a;
                                r.sched[d0].push_back({tgt, a + go + dwell});
                                if (back != tgt) r.sched[d0].push_back({back, g.T[d0]});
                                else r.sched[d0].back().leave = g.T[d0];
                            }
                            excDone = true;
                        }
                    }
                    if (excDone) {
                    } else if (r.refIdx >= 0 && r.rdv[d0] && rng() % 100 < 70) {
                        int cell = (d0 == 0 || r.sched[d0 - 1].empty()) ? g.start[r.refIdx] : g.spotCell[r.sched[d0 - 1].back().spot];
                        vector<int> c;
                        for (int s2 = 0; s2 < g.S; s2++) {
                            if (refTree[s2].tm[cell] > 0.7 * g.T[d0]) continue;
                            if (d0 + 1 < g.D && !r.sched[d0 + 1].empty() && refTree[r.sched[d0 + 1].back().spot].tm[g.spotCell[s2]] > 0.8 * g.T[d0 + 1]) continue;
                            c.push_back(s2);
                        }
                        if (!c.empty()) { r.sched[d0].clear(); r.sched[d0].push_back({c[rng() % c.size()], g.T[d0]}); }
                    } else if (screenK > 0 && r.refIdx >= 0 && (int)r.days.size() == g.D && rng() % 100 < 70) {
                        // screened relocation: try several places for the refueler with a short re-plan of this
                        // day and the next one, keep the most promising schedule for the real move
                        const Params save = pl.prm;
                        int bestVal = -1;
                        vector<vector<Stop>> bestSched = r.sched;
                        const int e1 = min(g.D, d0 + 2);
                        for (int k = 0; k < screenK && elapsed() < seconds; k++) {
                            PlanResult c = snap;
                            int h = moveCands[rng() % moveCands.size()];
                            int kind = rng() % 3;
                            if (kind == 0) {                         // today only, then back to the old plan
                                c.sched[d0].clear(); c.sched[d0].push_back({h, g.T[d0]});
                            } else if (kind == 1) {                  // from today on
                                for (int e = d0; e < g.D; e++) { c.sched[e].clear(); c.sched[e].push_back({h, g.T[e]}); }
                            } else {                                 // move there around mid-day and stay
                                if (c.sched[d0].empty()) continue;
                                c.sched[d0].resize(1);
                                c.sched[d0][0].leave = (int)(g.T[d0] * (0.25 + 0.5 * ((rng() % 1000) / 1000.0)));
                                c.sched[d0].push_back({h, g.T[d0]});
                                for (int e = d0 + 1; e < g.D; e++) { c.sched[e].clear(); c.sched[e].push_back({h, g.T[e]}); }
                            }
                            pl.prm.iters = 4000; pl.prm.rounds = 1; pl.prm.t0 = 0.25;
                            pl.run(c, d0, 0, true, 1, 2000, e1);
                            runsDone++;
                            int val = 0;
                            for (int e = d0; e < e1; e++) val += 1000 * __builtin_popcountll(c.days[e].brandMask) + c.days[e].servings;
                            if (val > bestVal) { bestVal = val; bestSched = c.sched; }
                        }
                        pl.prm = save;
                        r.sched = bestSched;
                        screens++;
                    } else if (rng() % 100 < 75) mutateSchedule(g, r, d0, moveCands, rng);
                    else drawSchedule(g, r, d0, moveCands, pickMove(rng), rng);
                    heavy = excDone ? 2 : 1 + rng() % 2;
                    tie = true;
                    mvKind = 0;
                } else if (mode < thD) {
                    r = snap;                                    // re-plan one whole day
                    d0 = lo + rng() % span;
                    heavy = 1;
                    tie = true;
                    mvKind = 1;
                } else if (useBeam) {
                    r = snap;                                    // re-plan one whole day: beam construction + team search
                    d0 = lo + rng() % span;
                    heavy = 1;
                    tie = true;
                    mvKind = 6;
                    pl.beamDay = d0;
                } else if (useCover) {
                    r = snap;                                    // re-plan one whole day: fleet brand cover + team search
                    d0 = lo + rng() % span;
                    for (int k = 0; k < 8 && g.T[d0] > coverT; k++) d0 = lo + rng() % span;
                    static const int cvHeavy = getenv("HEX_CVHEAVY") ? atoi(getenv("HEX_CVHEAVY")) : 1;
                    static const int cvChain = getenv("HEX_CVCHAIN") ? atoi(getenv("HEX_CVCHAIN")) : 0;
                    heavy = cvHeavy;
                    tie = true;
                    mvKind = 11;
                    if (g.T[d0] <= coverT) pl.coverDay = d0;
                    if (cvChain && d0 + 1 < g.D && g.T[d0 + 1] <= coverT) { pl.coverDay2 = d0 + 1; heavy = max(heavy, 2); }
                } else if (useZone) {
                    r = snap;                                    // re-plan one whole day: zone planning + team search
                    d0 = lo + rng() % span;
                    heavy = 1;
                    tie = true;
                    mvKind = 9;
                    pl.zoneDay = d0;
                } else if (useIBeam) {
                    r = snap;                                    // re-plan one whole day: ruin + insertion beam + team search
                    d0 = lo + rng() % span;
                    heavy = 1;
                    tie = true;
                    mvKind = 7;
                    pl.ibeamDay = d0;
                } else {
                    r = snap;                                    // re-plan one patrol on one day
                    d0 = lo + rng() % span;
                    int p = rng() % g.A;
                    while (p == r.refIdx) p = rng() % g.A;
                    forceMask = 1u << p;
                    static const int pairPct = getenv("HEX_PAIR") ? atoi(getenv("HEX_PAIR")) : 0;
                    if (g.A - (r.refIdx >= 0 ? 1 : 0) >= 2 && (int)(rng() % 100) < pairPct) {     // two patrols of the day together
                        int q = rng() % g.A;
                        while (q == r.refIdx || q == p) q = rng() % g.A;
                        forceMask |= 1u << q;
                    }
                    forceAll = false;
                    heavy = 1;
                    tie = true;
                    mvKind = 2;
                    if (useIBeamP && (forceMask & (forceMask - 1)) == 0) { mvKind = 8; pl.ibeamPDay = d0; }
                    if (useTspP && (forceMask & (forceMask - 1)) == 0) { mvKind = 10; pl.tspPDay = d0; }
                    // end-target move: the patrol ends today on a chosen spot (one that tomorrow misses, an early
                    // stop of its own route of tomorrow, or any spot); tomorrow is re-planned with the old day ends
                    static const int endPct = getenv("HEX_ENDMV") ? atoi(getenv("HEX_ENDMV")) : 0;
                    static const int endHeavy = getenv("HEX_ENDHEAVY") ? atoi(getenv("HEX_ENDHEAVY")) : 1;
                    if (d0 + 1 < g.D && (int)r.days.size() == g.D && (forceMask & (forceMask - 1)) == 0 && (int)(rng() % 100) < endPct) {
                        const auto& tmr = r.days[d0 + 1];
                        int tgt = -1, z = rng() % 100;
                        if (z < 40) {
                            vector<int> c;
                            for (int s2 = 0; s2 < g.S; s2++) if (!(tmr.brandMask >> g.spotBrand[s2] & 1)) c.push_back(s2);
                            if (!c.empty()) tgt = c[rng() % c.size()];
                        }
                        if (tgt < 0 && z < 75 && (int)tmr.seqs.size() == g.A && !tmr.seqs[p].empty())
                            tgt = tmr.seqs[p][rng() % min<size_t>(tmr.seqs[p].size(), 3)];
                        if (tgt < 0) tgt = rng() % g.S;
                        pl.endOvDay = d0; pl.endOvP = p; pl.endOvSpot = tgt;
                        heavy = endHeavy;
                        pinFrom = d0 + 1;
                        pinLen = (rng() % 2) ? 1 : 100;
                        endMove = true;
                    }
                }
                if (mode >= thC && tie && !haveOther && !endMove) {
                    static const int pinPct = getenv("HEX_PIN") ? atoi(getenv("HEX_PIN")) : 70;
                    int z = rng() % 100;
                    if (adPrm) {
                        { lock_guard<mutex> lk(amu); prmArm[6] = prmB[6].pick(rng); }
                        const int pm = prmArm[6];
                        if (pm > 0) { pinFrom = pm <= 2 ? d0 : d0 + 1; pinLen = (pm % 2) ? 1 : 100; }
                    } else if (z < pinPct) {
                        pinFrom = (z * 2 < pinPct) ? d0 : d0 + 1;
                        pinLen = (rng() % 2) ? 1 : 100;
                    }
                    static const int neuPct = getenv("HEX_NEUTRAL") ? atoi(getenv("HEX_NEUTRAL")) : 40;
                    if (!forceAll && (int)(rng() % 100) < neuPct) { neutralD0 = true; pinFrom = d0; pinLen = 100; }
                }
            }
            const auto tRun = chrono::steady_clock::now();
            pl.run(r, d0, forceMask, forceAll, heavy, lightIters, 1000, pinFrom, pinLen, neutralD0);
            pl.endOvDay = -1;
            pl.beamDay = -1;
            pl.ibeamDay = -1;
            pl.ibeamPDay = -1;
            pl.zoneDay = -1;
            pl.tspPDay = -1;
            pl.coverDay = -1;
            pl.coverDay2 = -1;
            const long long usRun = chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - tRun).count();
            mvUs[mvKind >= 0 ? mvKind : 5] += usRun;
            if ((opArm >= 0 || prmArm[0] >= 0 || prmArm[6] >= 0) && get<0>(snapKey) >= 0) {
                const auto k = r.key();
                double rew = 0;
                if (k > snapKey) rew = (get<0>(k) > get<0>(snapKey) || get<1>(k) > get<1>(snapKey)) ? rwDaily : rwServ;
                else if (k == snapKey) rew = rwTie;
                lock_guard<mutex> lk(amu);
                opB.update(opArm, rew, usRun * 1e-6);
                for (int q = 0; q < 7; q++) if (prmArm[q] >= 0) prmB[q].update(prmArm[q], rew, usRun * 1e-6);
            }
            if (mvKind >= 0 && get<0>(snapKey) >= 0) { mvTry[mvKind]++; if (r.key() > snapKey) mvWin[mvKind]++; else if (r.key() == snapKey) mvTie[mvKind]++; }
            runsDone++;
            agentDays += pl.replanned;
            if (perDay > 0 && isExplore && haveBest && elapsed() > perDay) continue;   // the vehicle types are final
            double prog = (now - exploreUntil) / max(1.0, mergeAt - exploreUntil);
            double temp = now < exploreUntil ? 0 : now >= mergeAt ? 0.3 * temp0 * max(0.0, (seconds - now) / max(1.0, seconds - mergeAt))
                                                                 : temp0 * (1.0 - 0.6 * min(1.0, prog));
            char tag[96];
            snprintf(tag, sizeof tag, "kind=%d d0=%d pin=%d len=%d neutral=%d", mvKind, d0, pinFrom >= 1000 ? -1 : pinFrom - d0, pinLen, neutralD0 ? 1 : 0);
            publish(r, tie, isl, (rng() % 1000000) / 1e6, temp, pinLen == 1 && pinFrom == d0 && heavy == 1 && !tie, myEpoch, tag, d0);
        }
    };
    vector<thread> pool;
    for (int i = 0; i < threads; i++) pool.emplace_back(worker, i);
    double lastReport = 0, lastSave = 0;
    tuple<int, int, int> savedKey{-1, -1, -1};
    while (elapsed() < seconds) {
        this_thread::sleep_for(chrono::milliseconds(200));
        if (elapsed() - lastSave >= 10) {                        // checkpoint: a crash still leaves a valid plan
            lastSave = elapsed();
            PlanResult cp;
            bool ok = false;
            { lock_guard<mutex> lk(mu); if (haveBest && best.key() > savedKey) { cp = best; ok = true; } }
            if (ok) { writePlan(output + ".tmp", g, cp); remove(output.c_str()); rename((output + ".tmp").c_str(), output.c_str()); savedKey = cp.key(); }
        }
        if (verbose && elapsed() - lastReport >= 5) {
            lastReport = elapsed();
            lock_guard<mutex> lk(mu);
            if (haveBest)
                cerr << "elapsed=" << lastReport << " best=" << best.distinct << "," << best.dailySum << ","
                     << best.servings << " runs=" << runsDone.load() << " improvements=" << improvements.load()
                     << " ties=" << ties.load() << " deep=" << deepWins.load() << "/" << deeps.load() << " agentDays=" << agentDays.load() << " ref=" << best.refIdx
                     << " hub=" << best.hub << "\n";
        }
    }
    for (thread& th : pool) th.join();
    if (!haveBest) return 3;
    {
        Planner fin(g, seed + 12345u);
        mt19937 r2(seed + 99u);
        fin.prm = randomParams(r2, false);
        fin.run(best, 0, 0, false, 1, 6000);                     // no-op when the plan is already consistent
    }
    if (verbose) {
        sort(table.begin(), table.end(), [](const Opt& a, const Opt& b) { return a.key > b.key; });
        for (size_t i = 0; i < table.size() && i < 8; i++)
            cerr << "option ref=" << table[i].ref << " hub=" << table[i].hub << " best=" << get<0>(table[i].key) << ","
                 << get<1>(table[i].key) << "," << get<2>(table[i].key) << " runs=" << table[i].runs << "\n";
        cerr << "moves schedule=" << mvWin[0].load() << "/" << mvTry[0].load() << " day=" << mvWin[1].load() << "/" << mvTry[1].load()
             << " patrol=" << mvWin[2].load() << "/" << mvTry[2].load() << " screens=" << screens.load() << " restarts=" << restarts << "\n";
        static const char* kn[12] = {"schedule", "day", "patrol", "full", "suffix", "other", "beam", "ibeam", "ibeamP", "zone", "tspP", "cover"};
        if (g_tdpCalls || g_fuelWait) cerr << "tdp calls=" << g_tdpCalls.load() << " ok=" << g_tdpOk.load() << " back=" << g_tdpBack.load() << " mand=" << g_tdpMand.load() << " two=" << g_tdpTwo.load() << " fills=" << g_tdpFills.load() << " cand/call=" << g_tdpCand.load() / max(1LL, g_tdpCalls.load()) << " fuelwait=" << g_fuelWait.load() << " repair=" << g_tdpRep.load() << " repOk=" << g_tdpRepOk.load() << " repPatrols=" << g_tdpRepP.load() << "\n";
        if (g_rdv) cerr << "rdv days=" << g_rdvDays.load() << " meets=" << g_rdvMeet.load() << " wait=" << g_rdvWait.load() << " fail=" << g_rdvFail.load() << " forced=" << g_rdvForce.load() << "\n";
        if (g_cvCalls) cerr << "cover calls=" << g_cvCalls.load() << " fewer=" << g_cvFew.load() << " states/call=" << g_cvStates.load() / g_cvCalls.load() << " incomplete=" << g_cvInc.load() << " ms/call=" << g_cvUs.load() / 1000.0 / g_cvCalls.load() << " fleets=" << g_cvFleets.load() << " kept=" << g_cvKept.load() << " picked=" << g_cvPick.load() << " gain=" << g_cvGain.load() << "\n";
        cerr << "kinds (wins/ties/tries/thread-seconds):";
        for (int i = 0; i < 12; i++)
            cerr << " " << kn[i] << "=" << mvWin[i].load() << "/" << mvTie[i].load() << "/" << mvTry[i].load() << "/" << mvUs[i].load() / 1000000;
        cerr << "\n";
        if (adOps || adPrm) {
            static const char* on[9] = {"suffix", "schedule", "day", "patrol", "beam", "ibeam", "ibeamP", "zone", "tspP"};
            cerr << "adapt ops (picks/reward/thread-s/rate-now):";
            for (int i = 0; i < 9; i++)
                if (opB.on[i]) cerr << " " << on[i] << "=" << opB.a[i].picks << "/" << (long long)opB.a[i].tot << "/"
                                   << (int)opB.a[i].totT << "/" << (int)(opB.a[i].r / max(1e-9, opB.a[i].c));
            cerr << "\n";
            static const char* pn[7] = {"iters", "rounds", "t0", "beta", "eps", "light", "pin"};
            for (int k = 0; k < 7; k++) {
                cerr << "adapt " << pn[k] << ":";
                for (int v = 0; v < prmN[k]; v++)
                    cerr << " " << prmVals[k][v] << "=" << prmB[k].a[v].picks << "/" << (int)(prmB[k].a[v].tot / max(1e-9, prmB[k].a[v].totT));
                cerr << "\n";
            }
        }
        cerr << "final=" << best.distinct << "," << best.dailySum << "," << best.servings << " runs=" << runsDone.load() << " chase=" << best.chase << "\n";
    }
    writePlan(output, g, best);
    return 0;
}
