// HEXA2: rolling-window HEXUDON solver, derived from HEXA (hexa/core/hexa.cpp).
//
// One call plans the window of days given in the input (HEXA2 sends 2 days for
// the day search and 3 days for agent types) and returns the plan of day i.
// Differences from HEXA:
//  * the path tables of days i+1.. are rebuilt from the best plan's own traffic
//    only when that does not lower its score (HEXA always rebuilt them, which
//    often threw away a large part of the progress of the first phase);
//  * three search epochs; each thread keeps its own best between epochs instead
//    of every thread restarting from the single global best;
//  * a thread moves to the global best (or kicks its own best with a large
//    destroy) only after it has not improved for a while, instead of being
//    pulled to the global best every ~200 iterations;
//  * round 1 of agent-type selection shares the idle threads out evenly (same
//    thread-time for every configuration). Patrol cars follow spot sequences; refuelling cars are not searched,
// they follow a reactive policy (intercept the patrol that will stall first).
// Search: randomized beam search for start plans, then parallel ALNS with
// late-acceptance. Every candidate is scored by a full step simulation that
// mirrors the server rules (see src/hexudon_cli/core/day.py).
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
// HEXA2_STALL: iterations without a thread-best improvement before a jump/kick;
// HEXA2_EPOCHS: search epochs per window; HEXA2_KICK: share of visits removed by a kick.
// HEXA2_SYNC=1: HEXA's periodic pull to the global best instead of stall jumps/kicks;
// HEXA2_RESTART_ALL=1: every thread starts a new epoch from the global best (as HEXA).
static int g_stall = 500, g_epochs = 3, g_sync = 0, g_restartAll = 0; static double g_kick = 0.25;
static double g_initFrac = 0.15, g_initCap = 1.5;   // beam init time = min(frac * remaining, cap)
// Defaults since 2026-11-17 (multi-seed check in PROJECT_STATUS.md): no fuel bonus,
// 2 new spots per repair, 2-opt on 20% of the iterations. Old behaviour:
// HEXA2_FUEL_W=0.1 HEXA2_EXTRA=0 HEXA2_2OPT=0.
static double g_fuelW = 0.0;   // weight of the min-patrol-fuel term inside c3
static int g_extra = 2;        // random new spots tried by every repair
static double g_2opt = 0.2;    // probability that an iteration reverses a route segment
static void readKnobs() {
    if (const char* e = getenv("HEXA_ACCEPT")) g_accept = atoi(e);
    if (const char* e = getenv("HEXA_T0")) g_t0sa = atof(e);
    if (const char* e = getenv("HEXA_T1")) g_t1sa = atof(e);
    if (const char* e = getenv("HEXA2_STALL")) g_stall = max(1, atoi(e));
    if (const char* e = getenv("HEXA2_EPOCHS")) g_epochs = max(1, atoi(e));
    if (const char* e = getenv("HEXA2_KICK")) g_kick = atof(e);
    if (const char* e = getenv("HEXA2_SYNC")) g_sync = atoi(e);
    if (const char* e = getenv("HEXA2_RESTART_ALL")) g_restartAll = atoi(e);
    if (const char* e = getenv("HEXA2_INIT_FRAC")) g_initFrac = atof(e);
    if (const char* e = getenv("HEXA2_INIT_CAP")) g_initCap = atof(e);
    if (const char* e = getenv("HEXA2_FUEL_W")) g_fuelW = atof(e);
    if (const char* e = getenv("HEXA2_EXTRA")) g_extra = max(0, atoi(e));
    if (const char* e = getenv("HEXA2_2OPT")) g_2opt = atof(e);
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
    double score = -1e300; int c1 = 0, c2 = 0; double c3 = 0;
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
            if (t + mt > dayEnd) {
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

    void replan(int r) {
        if (rTgt[r] >= 0 && tgtBy[rTgt[r]] == r) tgtBy[rTgt[r]] = -1;
        rTgt[r] = -1; rCell[r] = -1;
        ll bestStall = LINF; int bestA = -1;
        for (int a : P.patrols) {
            if (tgtBy[a] >= 0) continue;
            ll stl = predict(a);
            if (stl < bestStall) { bestStall = stl; bestA = a; }
        }
        if (bestA < 0) {
            int mf = INT_MAX;
            for (int a : P.patrols)
                if (tgtBy[a] < 0 && fuel[a] < P.fuelLimit && fuel[a] < mf) { mf = fuel[a]; bestA = a; }
            if (bestA < 0) { rNext[r] = curT + 5; return; }
        }
        const auto& cells = bufC[bestA]; const auto& deps = bufD[bestA];
        const Table& Tb = *T->day[curDay];
        int pick = -1, first = -1;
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
        rDead[r] = deps[pick]; rLast[r] = refCnt[bestA]; rNext[r] = curT;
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

static Sol beamInit(const Problem& P, const Tables& T, Rng& rng, int width, int branch, double noise) {
    int NP = (int)P.patrols.size(), D = P.D, S = P.S, B = P.B, N = P.N;
    Sol out; out.r.assign(NP, {});
    if (NP == 0) return out;
    BState s0;
    s0.pos.resize(NP); s0.tm.assign(NP, 0); s0.r.assign(NP, {});
    s0.vis.assign((size_t)NP * D * S, 0); s0.used.assign((size_t)D * S, 0);
    s0.bd.assign((size_t)D * B, 0); s0.un.assign(P.hist.begin(), P.hist.end());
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

// ---------------------------------------------------------------- ALNS
struct Shared {
    mutex m; Sol best; atomic<double> score{-1e300}; atomic<ll> iters{0};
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
        Sol best = cur; G.offer(best);
        const int L = 300;
        vector<double> lah(L, cur.score);
        ll lastImp = 0;
        for (ll it = 0;; it++) {
            if (now_s() > tEnd) break;
            Sol cand = cur;
            vector<int> removed;
            if (!(g_2opt > 0 && rng.uni() < g_2opt && twoOpt(cand))) destroy(cand, removed);
            repair(cand, removed);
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

static Sol solveWindow(const Problem& P, Tables& T, double tEnd, int nth, uint64_t seed, bool verbose) {
    int NP = (int)P.patrols.size();
    Sol best;
    if (NP == 0) { best.r.clear(); Sim sim(P, &T); sim.run(best); return best; }
    // initial plans
    double tInit = now_s() + min(g_initFrac * (tEnd - now_s()), g_initCap);
    vector<Sol> own(nth);
    {
        vector<thread> th;
        for (int i = 0; i < nth; i++) th.emplace_back([&, i]() {
            Rng rng(seed * 1000003ULL + i * 7919ULL + 17);
            Sim sim(P, &T);
            Sol bi; bool have = false;
            for (int rep = 0; rep < 1000; rep++) {
                int width = 8 + rng.below(56);
                double noise = (i == 0 && rep == 0) ? 0.0 : 0.3 + rng.uni();
                Sol s = beamInit(P, T, rng, width, 2 + rng.below(3), noise);
                sim.run(s);
                if (!have || s.score > bi.score) { bi = s; have = true; }
                if (now_s() > tInit) break;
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
    int bi = 0;
    for (int i = 1; i < nth; i++) if (own[i].score > own[bi].score) bi = i;
    Sol g = own[bi];
    if (verbose) fprintf(stderr, "init %.3f score %.4f\n", now_s(), g.score);
    guardedRefresh(P, T, g, nth, verbose, "init");
    for (int ep = 0; ep < g_epochs; ep++) {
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
        if (verbose) fprintf(stderr, "epoch %d %.3f score %.4f c1 %d c2 %d c3 %.4f iters %lld lastImp +%.2f lastC2 +%.2f nImp %d\n",
                             ep, now_s(), g.score, g.c1, g.c2, g.c3, (ll)G2.iters.load(),
                             max(0.0, G2.lastImp - t0), max(0.0, G2.lastBig - t0), G2.nImp);
        if (ep + 1 < g_epochs) guardedRefresh(P, T, g, nth, verbose, "epoch");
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
    if (nw > 0) {
        P.warm.assign(P.n, {});
        for (int a = 0; a < nw && a < P.n; a++) {
            int len; cin >> len;
            for (int j = 0; j < len; j++) { int ps; cin >> ps; if (ps >= 0 && ps < P.N && P.spotAt[ps] >= 0) P.warm[a].push_back(P.spotAt[ps]); }
        }
    }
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
        Sol s = solveWindow(P, T, tEnd, nth, P.seed, verbose);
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
