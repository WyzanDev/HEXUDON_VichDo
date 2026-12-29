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
// Every change has a HEXA3_* switch (below); with all of them at 0 the core follows HEXA2's rules.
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
// HEXA3_STALL: iterations without a thread-best improvement before a jump/kick;
// HEXA3_EPOCHS: search epochs per window; HEXA3_KICK: share of visits removed by a kick.
// HEXA3_SYNC=1: HEXA's periodic pull to the global best instead of stall jumps/kicks;
// HEXA3_RESTART_ALL=1: every thread starts a new epoch from the global best (as HEXA).
static int g_stall = 500, g_epochs = 3, g_sync = 0, g_restartAll = 0; static double g_kick = 0.25;
static double g_initFrac = 0.15, g_initCap = 1.5;   // beam init time = min(frac * remaining, cap)
// Defaults since 2026-11-17 (multi-seed check in PROJECT_STATUS.md): no fuel bonus,
// 2 new spots per repair, 2-opt on 20% of the iterations. Old behaviour:
// HEXA3_FUEL_W=0.1 HEXA3_EXTRA=0 HEXA3_2OPT=0.
static double g_fuelW = 0.0;   // weight of the min-patrol-fuel term inside c3
// HEXA3_TFUEL=w: the state a window leaves behind has a value when the window does not end the game. Each patrol
// is worth w times its share of the next day's serving bound (at the window's last-day weight), minus the share of
// the next day it would stand dry: max(0, steps for the nearest refueler to reach it - steps its fuel lasts) /
// (steps of the day after the window). Without it the window drains tanks it does not pay for: patrols ran dry in
// far corners and stayed idle for days on fuel-poor maps. w = 1 cost servings on maps where refills are easy
// (x10 -9..-16, x03 -2..-7 brands); 0.5 kept the gains without those losses (PROJECT_STATUS.md).
// HEXA3_TFMODE=1 uses min(1, fuel / (HEXA3_TFNEED * steps))^HEXA3_TFEXP instead (no refueler distance).
static double g_tfuel = 0.5, g_tfexp = 1.0, g_tfneed = 0.5;
// In the day-i-alone phase the day after is day i+1, worth dayW[1] / dayW[0] of day i (HEXA3_TFP1 scales it).
static double g_tfp1 = 1.0;
// HEXA3_TFSPF: steps a patrol moves per fuel unit when estimating how long its fuel lasts.
static int g_tfmode = 2; static double g_tfspf = 1.5;
static int g_extra = 2;        // random new spots tried by every repair
static double g_2opt = 0.2;    // probability that an iteration reverses a route segment
// HEXA3_PKICKS=n: polish restarts its 2-opt / or-opt descent n times from a segment exchange (double bridge)
// of the best order found so far. Off: 20 restarts cost ALNS iterations (m2 259/260/254/256 with ORIENT 0.2 and
// OKICKS 20, 265/266 with PKICKS 0 and OKICKS 5).
static int g_pkicks = 0;
// HEXA3_ORIENT=p: share of iterations that add a spot to one patrol's day-0 visits (HEXA3_ODROP: share of
// those that first drop one random day-0 visit and add two), reorder the visits (descent + HEXA3_OKICKS
// restarts) and keep the change only when the visits still fit the day on the distance table. Without it
// m7 never found the 29-spot order of one patrol on day 0 (144 servings at 15 s and 27 s, Vu 145).
static double g_orient = 0.2, g_odrop = 0.5; static int g_okicks = 5;
// HEXA3 changes (HEXA2 behaviour: HEXA3_P1=0 HEXA3_POLISH=0 HEXA3_PKICKS=0 HEXA3_ORIENT=0 HEXA3_PARK=0 HEXA3_TOPUP=0 HEXA3_TOPTIE=0 HEXA3_PARKFIX=0 HEXA3_TFUEL=0 HEXA3_RPARK=0
// HEXA3_RNEAR=0 HEXA3_PCACHE=0 HEXA3_EARLY=0 HEXA3_FINALSEL=0).
// HEXA3_P1=f: plan day i alone for a share f of the time, then extend that plan into the window (the joint
// window search alone loses 5-8% of day-i servings to search difficulty).
static double g_p1 = 0.6;
// HEXA3_POLISH=p: share of iterations that reorder one patrol's day-0 visits by travel time (2-opt / or-opt).
static double g_polish = 0.1;
// HEXA3_PARK=1: a patrol standing on a spot does not start a leg it cannot finish before the day ends, so it
// collects there again at the next day start.
static int g_park = 1;
// HEXA3_LAZY=1: refuelers only serve predicted stalls (no chasing of the lowest-fuel patrol). Off: with it, a
// patrol left with an empty tank and no route was never served (m4 -33 servings, m6 -12 brands).
static int g_lazy = 0;
// HEXA3_TOPUP=1: a patrol with no visit left and a tank that is not full counts as stalling at the end of the
// day, so a refueler with time to spare fills it before the next day starts.
static int g_topup = 1;
// HEXA3_TOPTIE=1: among equal predicted stalls (e.g. several top-ups at the day end), serve the emptiest tank first.
static int g_toptie = 1;
// HEXA3_PARKFIX=1: park only before a leg that fits in a full day; a longer leg used to keep the patrol parked forever.
static int g_parkfix = 1;
// HEXA3_RPARK=1: an idle refueler leaves road cells (nearest off-road cell).
static int g_rpark = 1;
// HEXA3_RNEAR=1: a refueler meets its patrol at the trajectory cell that is cheapest for the refueler (travel
// + 2 if the cell is a road cell + 3 per step the patrol would wait at its stall cell) instead of the first reachable cell.
static int g_rnear = 1;
// HEXA3_PCACHE=1: cache stall predictions while a patrol's refuel count and the day are unchanged (exact).
static int g_pcache = 1;
// HEXA3_EARLY=c: stop a search as soon as its plan reaches the window's upper bound (all brands every day, every
// serving the stocks allow); after a two-phase day-i search the second phase then gets at most c seconds.
static double g_early = 1.0;
// HEXA3_FINALSEL=1: in a window that ends the game the weights (5:1) only guide the search; the submitted plan
// is the best one seen by the match's own rule (c1, then the unweighted sum of daily brands) when it has more
// brands than the plan that is best by the weights.
// m1: the day-8 window took 32 + 26 brands (5x32 + 26 = 186, a tie with 31 + 31) instead of 30 + 30.
static int g_finalSel = 1;
static double g_target = 1e300;   // score upper bound of the window being searched (set by solveWindow)
static void readKnobs() {
    if (const char* e = getenv("HEXA_ACCEPT")) g_accept = atoi(e);
    if (const char* e = getenv("HEXA_T0")) g_t0sa = atof(e);
    if (const char* e = getenv("HEXA_T1")) g_t1sa = atof(e);
    if (const char* e = getenv("HEXA3_STALL")) g_stall = max(1, atoi(e));
    if (const char* e = getenv("HEXA3_EPOCHS")) g_epochs = max(1, atoi(e));
    if (const char* e = getenv("HEXA3_KICK")) g_kick = atof(e);
    if (const char* e = getenv("HEXA3_SYNC")) g_sync = atoi(e);
    if (const char* e = getenv("HEXA3_RESTART_ALL")) g_restartAll = atoi(e);
    if (const char* e = getenv("HEXA3_INIT_FRAC")) g_initFrac = atof(e);
    if (const char* e = getenv("HEXA3_INIT_CAP")) g_initCap = atof(e);
    if (const char* e = getenv("HEXA3_FUEL_W")) g_fuelW = atof(e);
    if (const char* e = getenv("HEXA3_TFUEL")) g_tfuel = atof(e);
    if (const char* e = getenv("HEXA3_TOPTIE")) g_toptie = atoi(e);
    if (const char* e = getenv("HEXA3_PARKFIX")) g_parkfix = atoi(e);
    if (const char* e = getenv("HEXA3_TFEXP")) g_tfexp = atof(e);
    if (const char* e = getenv("HEXA3_TFNEED")) g_tfneed = atof(e);
    if (const char* e = getenv("HEXA3_TFP1")) g_tfp1 = atof(e);
    if (const char* e = getenv("HEXA3_TFMODE")) g_tfmode = atoi(e);
    if (const char* e = getenv("HEXA3_TFSPF")) g_tfspf = atof(e);
    if (const char* e = getenv("HEXA3_EXTRA")) g_extra = max(0, atoi(e));
    if (const char* e = getenv("HEXA3_2OPT")) g_2opt = atof(e);
    if (const char* e = getenv("HEXA3_PKICKS")) g_pkicks = max(0, atoi(e));
    if (const char* e = getenv("HEXA3_ORIENT")) g_orient = atof(e);
    if (const char* e = getenv("HEXA3_ODROP")) g_odrop = atof(e);
    if (const char* e = getenv("HEXA3_OKICKS")) g_okicks = max(0, atoi(e));
    if (const char* e = getenv("HEXA3_PARK")) g_park = atoi(e);
    if (const char* e = getenv("HEXA3_PCACHE")) g_pcache = atoi(e);
    if (const char* e = getenv("HEXA3_LAZY")) g_lazy = atoi(e);
    if (const char* e = getenv("HEXA3_P1")) g_p1 = atof(e);
    if (const char* e = getenv("HEXA3_RPARK")) g_rpark = atoi(e);
    if (const char* e = getenv("HEXA3_POLISH")) g_polish = atof(e);
    if (const char* e = getenv("HEXA3_EARLY")) g_early = atof(e);
    if (const char* e = getenv("HEXA3_TOPUP")) g_topup = atoi(e);
    if (const char* e = getenv("HEXA3_RNEAR")) g_rnear = atoi(e);
    if (const char* e = getenv("HEXA3_FINALSEL")) g_finalSel = atoi(e);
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
    double termW = -1;              // weight of the day after the window (HEXA3_TFUEL); < 0: the last day's weight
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

static inline uint8_t statusOf(const Problem& P, double sum) {
    double tr = sum / max(1, P.players);
    return tr < P.busy ? 0 : (tr < P.jammed ? 1 : 2);
}

// ---------------------------------------------------------------- tables
struct Table { vector<uint16_t> dist; vector<int8_t> nxt; };   // [from*N + to]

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
        }
    };
    vector<thread> th;
    for (int i = 0; i < max(1, nth); i++) th.emplace_back(work);
    for (auto& t : th) t.join();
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

// ---------------------------------------------------------------- solution
struct Sol {
    vector<vector<int>> r;            // per patrol slot: spot indices
    vector<int> reach;                // elements reached
    vector<vector<uint8_t>> gain;     // 1 serving, 2 new daily brand
    vector<vector<int8_t>> eday;      // window day of the visit (-1 unreached)
    vector<uint8_t> bd;               // D*B brands collected per day
    double score = -1e300; int c1 = 0, c2 = 0; double c3 = 0; bool atBound = false;
    vector<int> bDay, sDay; int minFuel = 0; double avgFuel = 0;
};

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
    vector<uint8_t> stCur; vector<vector<uint8_t>> stDay;
    vector<vector<double>> our;
    vector<int> stock, vis;
    vector<int> sDay;
    vector<vector<int>> act; bool rec = false;
    vector<vector<int>> bufC; vector<vector<ll>> bufD;
    Sol* sol = nullptr;
    int curDay = 0, curStep = 0; ll curT = 0;
    vector<int> ub;   // per day serving upper bound

    Sim(const Problem& P_, const Tables* T_) : P(P_), T(T_) {
        n = P.n; N = P.N; D = P.D; S = P.S; B = P.B; R = P.R; NP = (int)P.patrols.size();
        pos.assign(n, 0); fuel = rem = tgt = pend = ridx = refCnt = pos;
        rTgt = rCell = rLast = tgtBy = pos; rDead.assign(n, 0); rNext.assign(n, 0);
        pStall.assign(n, 0); pRef.assign(n, -1); pDay.assign(n, -1);
        for (int a = 0; a < n; a++) if (P.type[a] == 1) refuelers.push_back(a);
        stCur.assign(R, 0); stDay.assign(D, vector<uint8_t>(R, 0));
        our.assign(D, vector<double>(R, 0));
        stock.assign(S, 0); vis.assign(max(1, NP) * S, 0);
        sDay.assign(D, 0);
        bufC.assign(n, {}); bufD.assign(n, {});
        int u = 0; for (auto& sp : P.spots) u += min(sp.stock, NP);
        ub.assign(D, max(1, u));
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
                if (pos[a] == pos[r] && fuel[a] < P.fuelLimit) { fuel[a] = P.fuelLimit; refCnt[a]++; }
    }

    // Forward-simulate one patrol alone (no refuels). Fills its trajectory
    // (cell, departure time) and returns the time it first stalls on fuel.
    ll predict(int a) {
        auto& cells = bufC[a]; auto& deps = bufD[a];
        cells.clear(); deps.clear();
        int p = P.slot[a];
        const auto& rt = sol->r[p];
        int len = (int)rt.size();
        int ps = pos[a], f = fuel[a], ri = ridx[a];
        ll t = curT; int k = curDay;
        if (rem[a] > 0) {
            if (tgt[a] >= 0) {
                ll dep = t + rem[a];
                cells.push_back(ps); deps.push_back(dep);
                t = dep; ps = tgt[a]; f -= pend[a];
            } else t += rem[a];
        }
        for (int guard = 0; guard < 100000; guard++) {
            if (t >= P.WE) { cells.push_back(ps); deps.push_back(LINF); return LINF; }
            while (k + 1 < D && t >= P.dayStart[k + 1]) k++;
            while (ri < len && P.spots[rt[ri]].pos == ps) ri++;
            if (ri >= len) { cells.push_back(ps); deps.push_back(LINF); return LINF; }
            int g = P.spots[rt[ri]].pos;
            int d = T->day[k]->nxt[(size_t)ps * N + g];
            if (d < 0) { ri++; continue; }
            int rI = P.roadIdx[ps];
            int st = rI < 0 ? 0 : (k == curDay ? stCur[rI] : T->st[k][rI]);
            int mt, mf; cellCost(P.terr[ps], st, mt, mf);
            ll dayEnd = P.dayStart[k] + P.steps[k];
            ll legd = g_park && P.spotAt[ps] >= 0 ? (ll)T->day[k]->dist[(size_t)ps * N + g] : 0;
            bool park = legd > 0 && t + legd > dayEnd && (!g_parkfix || legd <= P.steps[k + 1 < D ? k + 1 : k]);
            if (t + mt > dayEnd || park) {
                if (k + 1 >= D) { cells.push_back(ps); deps.push_back(LINF); return LINF; }
                t = P.dayStart[k + 1];
                continue;
            }
            if (f < mf) { cells.push_back(ps); deps.push_back(LINF); return t; }
            ll dep = t + mt;
            cells.push_back(ps); deps.push_back(dep);
            t = dep; f -= mf; ps = P.nb[ps][d];
        }
        cells.push_back(ps); deps.push_back(LINF);
        return LINF;
    }

    // no patrol to serve: wait, off the road when HEXA3_RPARK=1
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

    void replan(int r) {
        if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) tgtBy[rTgt[r]] = -1;
        rTgt[r] = -1; rCell[r] = -1;
        ll bestStall = LINF; int bestA = -1; bool bestTop = false;
        for (int a : P.patrols) {
            if (tgtBy[a] >= 0) continue;
            ll stl;
            if (g_pcache && pRef[a] == refCnt[a] && pDay[a] == curDay) stl = pStall[a];
            else { stl = predict(a); pStall[a] = stl; pRef[a] = refCnt[a]; pDay[a] = curDay; }
            bool top = false;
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
    }

    void decidePatrol(int a) {
        int p = P.slot[a];
        const auto& rt = sol->r[p];
        int k = curDay;
        while (ridx[a] < (int)rt.size()) {
            int g = P.spots[rt[ridx[a]]].pos;
            if (g == pos[a]) { markReached(a); continue; }
            int d = T->day[k]->nxt[(size_t)pos[a] * N + g];
            if (d < 0) { ridx[a]++; continue; }
            int mt, mf; costHere(pos[a], mt, mf);
            if (P.steps[k] - curStep < mt || fuel[a] < mf) { doWait(a); return; }
            int legd = g_park && P.spotAt[pos[a]] >= 0 ? (int)T->day[k]->dist[(size_t)pos[a] * N + g] : 0;
            if (legd > 0 && P.steps[k] - curStep < legd && (!g_parkfix || legd <= P.steps[k + 1 < D ? k + 1 : k])) {
                doWait(a); return;
            }
            doMove(a, d, mt, mf);
            return;
        }
        doWait(a);
    }

    void decideRef(int a) {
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

    void run(Sol& s, bool recAct = false) {
        sol = &s; rec = recAct;
        s.reach.assign(NP, 0);
        s.gain.resize(NP); s.eday.resize(NP);
        for (int p = 0; p < NP; p++) { s.gain[p].assign(s.r[p].size(), 0); s.eday[p].assign(s.r[p].size(), -1); }
        s.bd.assign((size_t)D * B, 0);
        for (int a = 0; a < n; a++) {
            pos[a] = P.pos0[a]; fuel[a] = P.fuel0[a]; rem[a] = 0; tgt[a] = -1; pend[a] = 0;
            ridx[a] = 0; refCnt[a] = 0; rTgt[a] = -1; rCell[a] = -1; rLast[a] = 0; rDead[a] = 0; rNext[a] = 0; tgtBy[a] = -1;
            pRef[a] = -1; pDay[a] = -1;
        }
        for (int k = 0; k < D; k++) fill(our[k].begin(), our[k].end(), 0.0);
        fill(vis.begin(), vis.end(), 0);
        fill(sDay.begin(), sDay.end(), 0);
        if (rec) act.assign(n, {});
        for (int k = 0; k < D; k++) {
            curDay = k;
            if (k == 0) stCur = P.status0;
            else {
                for (int r = 0; r < R; r++) {
                    double s1 = our[k - 1][r] + P.others[k][r];
                    double s2 = k >= 2 ? our[k - 2][r] + P.others[k - 1][r] : P.ourPrev[r] + P.others[0][r];
                    stCur[r] = statusOf(P, s1 + s2);
                }
            }
            stDay[k] = stCur;
            for (int sp = 0; sp < S; sp++) stock[sp] = P.spots[sp].stock;
            for (int a : P.patrols) {
                int sp = P.spotAt[pos[a]];
                if (sp >= 0) collect(P.slot[a], sp, k);
            }
            for (int step = 0; step < P.steps[k]; step++) {
                curStep = step; curT = P.dayStart[k] + step;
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
                refill();
            }
        }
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
            s.atBound = c1 == B && c2 == c2max && servW >= ubW - 1e-9;
        }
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
        s.c3 = (1.0 - g_fuelW) * servW / max(1.0, ubW) + g_fuelW * (double)s.minFuel / max(1, P.fuelLimit);
        s.score = c1 * 1e7 + c2 * 1e3 + s.c3 * 100.0;
        // trim unreachable tail (score-neutral)
        for (int p = 0; p < NP; p++) {
            size_t keep = min(s.r[p].size(), (size_t)s.reach[p] + 1);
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
    atomic<bool> hit{false};   // a candidate of this search reached the window bound (HEXA3_EARLY)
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
    // best plan by matchScore (HEXA3_FINALSEL, windows that end the game)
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
    }
    inline int d0(int a, int b) { return T->day[0]->dist[(size_t)a * N + b]; }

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
        Sol t;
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

    // Reorder the day-0 visits of one patrol (2-opt / or-opt on day-0 travel times, HEXA3_PKICKS restarts; the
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
            if (g_early > 0 && (it & 15) == 0 && (G.score.load() >= g_target - 1e-6 || G.hit.load())) break;
            Sol cand = cur;
            vector<int> removed;
            double u0 = rng.uni();
            bool done = false;
            if (g_polish > 0 && u0 < g_polish) done = polish(cand);
            else if (g_2opt > 0 && u0 < g_polish + g_2opt) done = twoOpt(cand);
            else if (g_orient > 0 && u0 < g_polish + g_2opt + g_orient) done = orient(cand);
            if (!done) destroy(cand, removed);
            repair(cand, removed);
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

static Sol solveWindow(const Problem& P, Tables& T, double tEnd, int nth, uint64_t seed, bool verbose,
                       const Sol* pre0 = nullptr) {
    int NP = (int)P.patrols.size();
    Sol best;
    if (NP == 0) { best.r.clear(); Sim sim(P, &T); sim.run(best); return best; }
    {
        int wsum = 0; for (int k = 0; k < P.D; k++) wsum += P.dayW[k];
        g_target = (g_fuelW > 0 || g_tfuel > 0) ? 1e300 : P.B * 1e7 + (double)wsum * P.B * 1e3 + 100.0;
    }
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
        atomic<bool> atBound(false);   // some thread's plan reached the window's upper bound (HEXA3_EARLY)
        vector<thread> th;
        for (int i = 0; i < nth; i++) th.emplace_back([&, i]() {
            Rng rng(seed * 1000003ULL + i * 7919ULL + 17);
            Sim sim(P, &T);
            Sol bi; bool have = false;
            for (int rep = 0; rep < 1000; rep++) {
                int width = 8 + rng.below(56);
                double noise = (i == 0 && rep == 0) ? 0.0 : 0.3 + rng.uni();
                Sol s = beamInit(P, T, rng, width, 2 + rng.below(3), noise, pre0 ? &pre : nullptr);
                sim.run(s);
                if (!have || s.score > bi.score) { bi = s; have = true; }
                if (g_early > 0 && (s.score >= g_target - 1e-6 || s.atBound)) atBound = true;
                if (now_s() > tInit || atBound.load()) break;
            }
            if (i == 0 && !P.warm.empty()) {
                Sol w; w.r.assign(NP, {});
                for (int p = 0; p < NP; p++) w.r[p] = P.warm[P.patrols[p]];
                sim.run(w);
                if (w.score > bi.score) bi = w;
            }
            own[i] = bi;
        });
        for (auto& t : th) t.join();
    }
    if (getenv("HEXA3_SELFTEST")) {   // cached vs uncached stall predictions must score the same
        int bad = 0, save = g_pcache;
        for (int i = 0; i < nth; i++) {
            Sol a1 = own[i], a2 = own[i];
            g_pcache = 0; { Sim s1(P, &T); s1.run(a1); }
            g_pcache = 1; { Sim s2(P, &T); s2.run(a2); }
            if (fabs(a1.score - a2.score) > 1e-9) bad++;
        }
        g_pcache = save;
        fprintf(stderr, "selftest pcache mismatches %d/%d\n", bad, nth);
    }
    int bi = 0;
    for (int i = 1; i < nth; i++) if (own[i].score > own[bi].score) bi = i;
    Sol g = own[bi];
    if (verbose) fprintf(stderr, "init %.3f score %.4f\n", now_s(), g.score);
    guardedRefresh(P, T, g, nth, verbose, "init");
    bool fsel = g_finalSel && P.endsGame && P.mode == 0;
    Sol mBest; double mSc = -1e300;
    if (fsel) for (int i = 0; i < nth; i++) { double v = matchScore(own[i]); if (v > mSc) { mSc = v; mBest = own[i]; } }
    for (int ep = 0; ep < g_epochs; ep++) {
        if (g_early > 0 && (g.score >= g_target - 1e-6 || g.atBound)) { if (verbose) fprintf(stderr, "early stop at the upper bound\n"); break; }
        double end = ep == g_epochs - 1 ? tEnd : now_s() + (tEnd - now_s()) / (g_epochs - ep);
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
        if (verbose) fprintf(stderr, "epoch %d %.3f score %.4f c1 %d c2 %d c3 %.4f iters %lld lastImp +%.2f lastC2 +%.2f nImp %d\n",
                             ep, now_s(), g.score, g.c1, g.c2, g.c3, (ll)G2.iters.load(),
                             max(0.0, G2.lastImp - t0), max(0.0, G2.lastBig - t0), G2.nImp);
        if (ep + 1 < g_epochs) guardedRefresh(P, T, g, nth, verbose, "epoch");
    }
    if (fsel && mSc > -1e299) {
        Sim sim(P, &T); sim.run(mBest);
        double a = matchScore(mBest), b = matchScore(g);
        // switch only for more brands (c1, then the sum of daily brands); servings of the last day are a forecast
        bool take = floor(a / 1000.0) > floor(b / 1000.0);
        if (verbose) fprintf(stderr, "finalsel weighted-best %.1f match-best %.1f%s\n", b, a, take ? " taken" : "");
        if (take) return mBest;
    }
    return g;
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
    auto readTail = [&]() { string tag; if (cin >> tag && tag == "final") { cin >> P.endsGame; if (!(cin >> P.nextSteps)) P.nextSteps = 0; } };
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
    Sim sim(P, &T); sim.run(s, true);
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
}

int main() {
    g_t0 = Clock::now();
    readKnobs();
    ios::sync_with_stdio(false); cin.tie(nullptr);
    Problem P = readProblem();
    int nth = max(1, P.threads);
    double tEnd = max(0.2, P.timeLimit - 0.25);
    bool verbose = true;
    if (P.mode == 0) {
        Tables T = initTables(P, nth);
        Sol s;
        if (g_p1 > 0 && P.D > 1) {
            Problem P1 = P; P1.endsGame = 0; P1.nextSteps = P.steps[1]; P1.termW = g_tfp1 * P.dayW[1] / max(1, P.dayW[0]); P1.D = 1; P1.steps.resize(1); P1.dayW = {1}; P1.dayStart = {0}; P1.WE = P.steps[0];
            P1.others.resize(1);
            Tables T1; T1.day = {T.day[0]}; T1.st = {T.st[0]};
            double t1 = now_s() + g_p1 * (tEnd - now_s());
            Sol s1 = solveWindow(P1, T1, t1, nth, P.seed, verbose);
            double end2 = tEnd;
            if (g_early > 0 && (s1.score >= g_target - 1e-6 || s1.atBound)) end2 = min(tEnd, now_s() + g_early);
            s = solveWindow(P, T, end2, nth, P.seed + 7, verbose, &s1);
        } else s = solveWindow(P, T, tEnd, nth, P.seed, verbose);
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
        for (int i = 0; i < min(C, 8); i++) {
            fprintf(stderr, "r1 #%d score %.4f types", i, sc1[order[i]]);
            for (int x : configs[order[i]]) fprintf(stderr, " %d", x);
            fprintf(stderr, "\n");
        }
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
        if (key > bestScore) { bestScore = key; bestC = order[i]; bestSol = s; bestT = T; }
    }
    Problem Q = P; Q.setTypes(configs[bestC]);
    printResult(Q, bestT, bestSol);
    return 0;
}
