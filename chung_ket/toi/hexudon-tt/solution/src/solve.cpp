// Team alpha HEXUDON solver entry point.
#include <unistd.h>
#include <queue>
#include <climits>
#include <sys/stat.h>
#include "search.hpp"

using namespace alpha;
using std::string;
using std::vector;

// ---------------- telemetry (ALPHA_STATS=<file>: one JSON line per select/day call; no effect on the search)
static FILE* g_stats = nullptr;
static double g_t0 = 0;
static string jnum(double x) {
    if (!std::isfinite(x)) return "null";
    char b[64];
    std::snprintf(b, sizeof b, "%.10g", x);
    return b;
}
static string jarr(const long* v, int n) {
    string s = "[";
    for (int i = 0; i < n; ++i) { if (i) s += ","; s += std::to_string(v[i]); }
    return s + "]";
}
static string scoreJson(const Score& s) {
    return "[" + std::to_string(s.matchBrands) + "," + std::to_string(s.dailySum) + "," + std::to_string(s.servings) + "]";
}
static string actionFingerprint(const vector<vector<int>>& acts) {
    uint64_t hash = 14695981039346656037ULL;
    auto mix = [&](uint32_t value) {
        for (int shift = 0; shift < 32; shift += 8) {
            hash ^= (value >> shift) & 255U;
            hash *= 1099511628211ULL;
        }
    };
    mix(acts.size());
    for (const auto& row : acts) {
        mix(row.size());
        for (int action : row) mix(action);
    }
    return std::to_string(hash);
}
static void statsWrite(const string& line) {
    if (!g_stats) return;
    std::fputs(line.c_str(), g_stats);
    std::fputc('\n', g_stats);
    std::fflush(g_stats);
}

static void writeAtomic(const string& path, const string& content) {
    string tmp = path + ".tmp." + std::to_string(getpid());
    {
        std::ofstream f(tmp, std::ios::trunc);
        f << content;
        f.flush();
        if (!f) return;
    }
    std::rename(tmp.c_str(), path.c_str());
}

static string actsJson(const vector<vector<int>>& acts) {
    string s = "{\"actions\":[";
    for (size_t i = 0; i < acts.size(); ++i) {
        if (i) s += ",";
        s += "[";
        for (size_t j = 0; j < acts[i].size(); ++j) { if (j) s += ","; s += std::to_string(acts[i][j]); }
        s += "]";
    }
    return s + "]}";
}

static js::Value withAgents(const js::Value& cfgRaw) {
    js::Value v = js::unwrap(cfgRaw);
    if (!v.has("agents") || v["agents"].t != js::Value::Arr) {
        const js::Value& t = v["teams"];
        if (t.t == js::Value::Arr && !t.a.empty() && t.a[0].has("agents")) {
            v.o.emplace_back("agents", t.a[0]["agents"]);
        }
    }
    return v;
}

// plan for a future day expressed in cells/agent indices (survives key renumbering)
struct CellPlan {
    int day = -1;
    vector<vector<std::array<int, 3>>> a;  // per agent: (cell, partner agent idx or -1, var)
    bool empty() const { return day < 0; }
};

// ---------------- day planning ----------------
struct PlanOut {
    vector<vector<int>> acts;
    DayResult res;
    double evalScore = 0;
    long iters = 0;
    int predB1 = -1, predS1 = -1;
    CellPlan next, self;
    bool deficit = false;    // chosen plan or its rollouts miss a brand on some day
    int rollOkS = INT_MAX;   // shortest rollout day the chosen plan's rollouts covered completely
    string tel;              // telemetry fragment (main call only)
    // P19 submission policy: every candidate's actions and planner value (today exact + rollout days if rolled)
    vector<vector<vector<int>>> cActs;
    vector<double> cVal;
    int pick = -1;
};

// M2 step 0 (28/11): refuel-meeting telemetry of the chosen plan, today only (no effect on the search). E must have just
// evaluated s (R = its result; E.pMeetOrd / E.rMatch hold the meeting pairing). A "stop" = consecutive waypoints of one
// refueler on the same key. wrong = steps a patrol waits only because the evaluator serves a stop's patrols one after the
// other (the rules refuel everyone on the cell at once): max(arr, refueler arrival at this waypoint) - max(arr, arrival at
// the stop). detour = d(prev, meet) + d(meet, next) - d(prev, next) on fastest legs, for meetings with a next waypoint.
static string stopTelemetry(const Ctx& C, const Sol& s, const EvalRes& R, const Evaluator& E) {
    const int nP = C.nP, nR = C.nR, end0 = C.dayEnd[0];
    long meet = 0, waitP = 0, wrong = 0, wrongBind = 0, detour = 0, nDet = 0, endMeet = 0, atSpot = 0, groups = 0, stations = 0,
         tail = 0;
    vector<long> wrongP(nP, 0);
    vector<int> lastT(nP, 0);
    for (int i = 0; i < nP; ++i) {  // patrol side: meetings, waits, detours, end time
        const auto& rt = s.pr[i];
        int prev = C.pStartKey[i];
        for (int w = 0; w < (int)rt.size() && rt[w].key >= 0; ++w) {
            int arr = R.pArr[R.pOff[i] + w];
            if (arr < 0 || arr > end0) break;
            int dep = arr;
            int ro = rt[w].ref >= 0 ? E.pMeetOrd[R.pOff[i] + w] : -1;
            if (ro >= 0) {
                int ra = R.rArr[R.rOff[rt[w].ref] + ro];
                if (ra >= 0 && ra <= end0) {
                    dep = std::max(arr, ra);
                    ++meet; waitP += dep - arr;
                    if (C.B->spotAt[C.keyCell[rt[w].key]] >= 0) ++atSpot;
                    bool hasNext = w + 1 < (int)rt.size() && rt[w + 1].key >= 0 && R.pArr[R.pOff[i] + w + 1] >= 0 &&
                                   R.pArr[R.pOff[i] + w + 1] <= end0;
                    if (!hasNext) ++endMeet;
                    else {
                        int nx = rt[w + 1].key;
                        int a = C.L(0, prev, rt[w].key).t, b = C.L(0, rt[w].key, nx).t, d = C.L(0, prev, nx).t;
                        if (a < (1 << 20) && b < (1 << 20) && d < (1 << 20)) { detour += a + b - d; ++nDet; }
                    }
                }
            }
            lastT[i] = std::max(lastT[i], dep);
            prev = rt[w].key;
        }
    }
    for (int r = 0; r < nR; ++r) {  // refueler side: stops and wrongful waits
        const auto& rt = s.rr[r];
        for (int w = 0; w < (int)rt.size() && rt[w].key >= 0;) {
            int w2 = w;
            while (w2 + 1 < (int)rt.size() && rt[w2 + 1].key == rt[w].key) ++w2;
            int aS = R.rArr[R.rOff[r] + w];
            vector<int> pats;
            if (aS >= 0 && aS <= end0)
                for (int k = w; k <= w2; ++k) {
                    int p = rt[k].pat, pw = p >= 0 ? E.rMatch[R.rOff[r] + k] : -1;
                    int ra = R.rArr[R.rOff[r] + k];
                    if (pw < 0 || ra < 0 || ra > end0) continue;
                    int arr = R.pArr[R.pOff[p] + pw];
                    if (arr < 0 || arr > end0) continue;
                    if (std::find(pats.begin(), pats.end(), p) == pats.end()) pats.push_back(p);
                    long x = std::max(arr, ra) - std::max(arr, aS);
                    if (x > 0) { wrong += x; wrongP[p] += x; }
                }
            if (!pats.empty()) { ++groups; if (pats.size() >= 2) ++stations; }
            w = w2 + 1;
        }
    }
    for (int i = 0; i < nP; ++i) {
        int tl = std::max(0, end0 - lastT[i]);
        tail += tl;
        if (tl <= 1) wrongBind += wrongP[i];
    }
    return ",\"stops\":{\"nP\":" + std::to_string(nP) + ",\"nR\":" + std::to_string(nR) + ",\"S\":" + std::to_string(end0) +
           ",\"meet\":" + std::to_string(meet) + ",\"waitP\":" + std::to_string(waitP) + ",\"wrong\":" + std::to_string(wrong) +
           ",\"wrongBind\":" + std::to_string(wrongBind) + ",\"detour\":" + std::to_string(detour) + ",\"nDet\":" + std::to_string(nDet) +
           ",\"endMeet\":" + std::to_string(endMeet) + ",\"atSpot\":" + std::to_string(atSpot) + ",\"groups\":" + std::to_string(groups) +
           ",\"stations\":" + std::to_string(stations) + ",\"tail\":" + std::to_string(tail) + "}";
}

static vector<vector<int>> buildActions(const Ctx& C, const Sol& s, Evaluator& E) {
    vector<vector<Seg>> ps, rs;
    E.eval(s, &ps, &rs);
    int n = C.ag.size();
    vector<vector<int>> acts(n);
    auto emit = [&](vector<int>& a, int startKey, const vector<Seg>& segs) {
        int t = 0;
        for (auto& g : segs) {
            if (g.day != 0) break;
            if (g.depart > t) { a.push_back(-(g.depart - t)); t = g.depart; }
            if (g.from == g.to) continue;
            C.pathDirs(g.var, g.from, g.to, a);
            t += C.L(g.var, g.from, g.to).t;
        }
        if (t < C.S) a.push_back(-(C.S - t));
        (void)startKey;
    };
    for (int i = 0; i < C.nP; ++i) emit(acts[C.pid[i]], C.pStartKey[i], ps[i]);
    for (int r = 0; r < C.nR; ++r) emit(acts[C.rid[r]], C.rStartKey[r], rs[r]);
    return acts;
}

static bool scoreBetter(const DayResult& a, const DayResult& b) {
    if (!b.valid) return a.valid;
    if (!a.valid) return false;
    return b.score < a.score;
}

static CellPlan tomorrowPlan(const Ctx& C, const Sol& s) {
    CellPlan cp;
    if (C.H < 2) return cp;
    cp.day = C.day + 1;
    cp.a.assign(C.ag.size(), {});
    for (int i = 0; i < C.nP; ++i) {
        bool after = false;
        for (auto& w : s.pr[i]) {
            if (w.key < 0) { after = true; continue; }
            if (after) cp.a[C.pid[i]].push_back({C.keyCell[w.key], w.ref >= 0 ? C.rid[w.ref] : -1, w.var});
        }
    }
    for (int r = 0; r < C.nR; ++r) {
        bool after = false;
        for (auto& w : s.rr[r]) {
            if (w.key < 0) { after = true; continue; }
            if (after) cp.a[C.rid[r]].push_back({C.keyCell[w.key], w.pat >= 0 ? C.pid[w.pat] : -1, w.var});
        }
    }
    return cp;
}

static vector<int> planCells(const CellPlan& cp) {
    vector<int> v;
    for (auto& ag : cp.a) for (auto& x : ag) v.push_back(x[0]);
    return v;
}

static bool solFromPlan(const Ctx& C, const CellPlan& cp, Sol& s) {
    if (cp.day != C.day || cp.a.size() != C.ag.size()) return false;
    vector<int> pIdx(C.ag.size(), -1), rIdx(C.ag.size(), -1);
    for (int i = 0; i < C.nP; ++i) pIdx[C.pid[i]] = i;
    for (int r = 0; r < C.nR; ++r) rIdx[C.rid[r]] = r;
    s.pr.assign(C.nP, {});
    s.rr.assign(C.nR, {});
    for (size_t a = 0; a < cp.a.size(); ++a) {
        for (auto& x : cp.a[a]) {
            if (x[0] < 0 || x[0] >= C.B->N) return false;
            int k = C.keyOfCell[x[0]];
            if (k < 0) return false;
            if (pIdx[a] >= 0) {
                int ref = (x[1] >= 0 && x[1] < (int)C.ag.size()) ? rIdx[x[1]] : -1;
                s.pr[pIdx[a]].push_back(WP{k, ref, std::max(0, std::min(C.nv - 1, x[2]))});
            } else if (rIdx[a] >= 0) {
                int pat = (x[1] >= 0 && x[1] < (int)C.ag.size()) ? pIdx[x[1]] : -1;
                s.rr[rIdx[a]].push_back(RW{k, pat, std::max(0, std::min(C.nv - 1, x[2]))});
            }
        }
    }
    if (C.H == 2) {
        for (auto& r : s.pr) r.push_back(WP{BRK, -1, 0});
        for (auto& r : s.rr) r.push_back(RW{BRK, -1, 0});
    }
    return true;
}

static string planToText(const CellPlan& cp) {
    std::ostringstream o;
    o << cp.day << " " << cp.a.size() << "\n";
    for (auto& ag : cp.a) {
        o << ag.size();
        for (auto& x : ag) o << " " << x[0] << " " << x[1] << " " << x[2];
        o << "\n";
    }
    return o.str();
}

static CellPlan planFromText(const string& path) {
    CellPlan cp;
    std::ifstream f(path);
    if (!f) return cp;
    int d, n;
    if (!(f >> d >> n) || n < 0 || n > 64) return cp;
    cp.a.assign(n, {});
    for (int i = 0; i < n; ++i) {
        int m;
        if (!(f >> m) || m < 0 || m > 4096) return CellPlan();
        for (int j = 0; j < m; ++j) {
            std::array<int, 3> x;
            if (!(f >> x[0] >> x[1] >> x[2])) return CellPlan();
            cp.a[i].push_back(x);
        }
    }
    cp.day = d;
    return cp;
}

struct DayProblem {
    const Board* B;
    int day;
    vector<Agent> agents;
    vector<int8_t> road;
    History hist;
    vector<int> own1, own2;  // our road ticks per cell on day-1 / day-2 (empty = unknown)
    int risk = 0;            // a brand deficit was seen on an earlier day (adaptive portfolio)
    int sOk = INT_MAX;       // shortest earlier day on which every brand was collected (adaptive rollouts)
};

// today's waypoint plan (day-0 part) as a CellPlan for day C.day (warm start for the real planning of that day)
static CellPlan todayPlan(const Ctx& C, const Sol& s) {
    CellPlan cp;
    cp.day = C.day;
    cp.a.assign(C.ag.size(), {});
    for (int i = 0; i < C.nP; ++i)
        for (auto& w : s.pr[i]) { if (w.key < 0) break; cp.a[C.pid[i]].push_back({C.keyCell[w.key], w.ref >= 0 ? C.rid[w.ref] : -1, w.var}); }
    for (int r = 0; r < C.nR; ++r)
        for (auto& w : s.rr[r]) { if (w.key < 0) break; cp.a[C.rid[r]].push_back({C.keyCell[w.key], w.pat >= 0 ? C.pid[w.pat] : -1, w.var}); }
    return cp;
}

// parameter portfolio for multi-thread search: thread t searches with variant t % 8 (0 = the given params)
static Params portfolioParams(const Params& P, int t) {
    Params Q = P;
    switch (t % 8) {
        case 1: Q.wJam = std::max(Q.wJam, 1.0); break;
        case 2: Q.wFuelShort = 400; Q.fuelPerStep = 1.0; if (P.portStrand > 0) Q.wStrand = P.portStrand; break;
        case 3: Q.wJam = std::max(Q.wJam, 0.3); break;
        case 4: Q.wTime = 0.1; break;
        case 5: Q.wJam = std::max(Q.wJam, 3.0); break;
        case 6: Q.wJam = std::max(Q.wJam, 1.0); Q.wFuelShort = 400; Q.fuelPerStep = 1.0; if (P.portStrand > 0) Q.wStrand = P.portStrand; break;
        case 7: Q.wFuelShort = 0; break;
        default: break;
    }
    return Q;
}

struct Cand {
    vector<vector<int>> acts;
    DayResult res;
    double evalScore = -1e18;  // under the base params
    CellPlan next, self;
    int predB1 = -1, predS1 = -1;
    double roll = 0;
    int rollMinB = INT_MAX;    // fewest brands on a rollout day
    int rollMinS = INT_MAX;    // shortest rollout day
    int tid = -1;              // thread whose best this is
    CellPlan rollPlan;         // tomorrow's plan found by the rollout (warm start)
};

// Research-only pool capture for fixed-candidate rollout diagnostics.
static void writeProbePlan(std::ostream& out, const CellPlan& plan) {
    out << plan.day << ' ' << plan.a.size() << '\n';
    for (const auto& agent : plan.a) {
        out << agent.size();
        for (const auto& stop : agent) out << ' ' << stop[0] << ' ' << stop[1] << ' ' << stop[2];
        out << '\n';
    }
}
static bool readProbePlan(std::istream& in, CellPlan& plan) {
    size_t agents;
    if (!(in >> plan.day >> agents) || agents > 64) return false;
    plan.a.resize(agents);
    for (auto& agent : plan.a) {
        size_t stops;
        if (!(in >> stops) || stops > 4096) return false;
        agent.resize(stops);
        for (auto& stop : agent) if (!(in >> stop[0] >> stop[1] >> stop[2])) return false;
    }
    return true;
}
static void saveProbePool(const char* path, const vector<Cand>& candidates) {
    std::ostringstream out;
    out.precision(17);
    out << candidates.size() << '\n';
    for (const auto& candidate : candidates) {
        out << candidate.tid << ' ' << candidate.evalScore << ' '
            << candidate.predB1 << ' ' << candidate.predS1 << ' ' << candidate.acts.size() << '\n';
        for (const auto& actions : candidate.acts) {
            out << actions.size();
            for (int action : actions) out << ' ' << action;
            out << '\n';
        }
        writeProbePlan(out, candidate.next);
        writeProbePlan(out, candidate.self);
    }
    writeAtomic(path, out.str());
}
static vector<Cand> loadProbePool(const char* path, const Board& board, const DayInput& day,
                                  const History& history) {
    std::ifstream in(path);
    size_t count;
    if (!(in >> count) || count < 2 || count > 64) throw std::runtime_error("Invalid probe pool");
    vector<Cand> pool(count);
    for (auto& candidate : pool) {
        size_t agents;
        if (!(in >> candidate.tid >> candidate.evalScore >> candidate.predB1 >> candidate.predS1 >> agents)
            || agents > 64) throw std::runtime_error("Invalid probe candidate");
        candidate.acts.resize(agents);
        for (auto& actions : candidate.acts) {
            size_t steps;
            if (!(in >> steps) || steps > 4096) throw std::runtime_error("Invalid probe action count");
            actions.resize(steps);
            for (int& action : actions) if (!(in >> action)) throw std::runtime_error("Missing probe action");
        }
        if (!readProbePlan(in, candidate.next) || !readProbePlan(in, candidate.self))
            throw std::runtime_error("Invalid probe warm plan");
        candidate.res = simulateDay(board, day, candidate.acts, history);
        if (!candidate.res.valid) throw std::runtime_error("Invalid candidate on probe snapshot");
    }
    return pool;
}

// tomorrow's road status if we execute `todayCnt` today (others' share: lower bound from today's status)
static vector<int8_t> predictRoad(const Board& B, const vector<int8_t>& road, const vector<int>& own1, const vector<int>& own2,
                                  const vector<int>& todayCnt) {
    vector<int8_t> out(B.N, 0);
    int Pl = std::max(1, B.players);
    for (int c = 0; c < B.N; ++c) {
        if (B.cell[c] != ROAD) continue;
        int o1 = own1.empty() ? 0 : own1[c], o2 = own2.empty() ? 0 : own2[c];
        int lo = road[c] == 0 ? 0 : (road[c] == 1 ? B.busyThr : B.jamThr);
        double oth = std::max(0.0, (double)lo * Pl - o1 - o2);
        out[c] = (int8_t)B.roadStatusFromTraffic((todayCnt[c] + o1 + oth) / Pl);
    }
    return out;
}

static double exactValue(const Params& P, const DayResult& r, double servW = 1.0) {
    return P.wNewBrand * r.newMatchBrands + P.wBrand * r.dayBrands + servW * P.wServ * r.dayServings;
}

static void dayUpperBound(const Board& B, const DayInput& D, int& ubB, int& ubS);
static string g_selEscTel;  // selection telemetry of the escort candidate

// Dijkstra over step costs with a fixed road status: dist[c] = ticks to reach c from src (INT_MAX if unreachable or > maxT);
// prevCell/prevDir (optional) = last move of a shortest path
static void cellTimes(const Board& B, const vector<int8_t>& road, int src, int maxT, vector<int>& dist,
                      vector<int>* prevCell = nullptr, vector<int>* prevDir = nullptr) {
    dist.assign(B.N, INT_MAX);
    if (prevCell) prevCell->assign(B.N, -1);
    if (prevDir) prevDir->assign(B.N, -1);
    std::priority_queue<std::pair<int, int>, vector<std::pair<int, int>>, std::greater<std::pair<int, int>>> pq;
    dist[src] = 0; pq.push({0, src});
    while (!pq.empty()) {
        auto [du, u] = pq.top(); pq.pop();
        if (du != dist[u]) continue;
        int cost = Board::stepCost(B.cell[u], road[u]);
        for (int c = 0; c < 6; ++c) {
            int q = B.nb[u][c];
            if (q < 0) continue;
            int nd = du + cost;
            if (nd <= maxT && nd < dist[q]) {
                dist[q] = nd;
                if (prevCell) (*prevCell)[q] = u;
                if (prevDir) (*prevDir)[q] = c;
                pq.push({nd, q});
            }
        }
    }
}

// fastest ticks from src to every cell for a patrol with `fuel` units (fuel-constrained: road moves are quick but cost 2);
// states (cell, fuel used); dist[c] = INT_MAX if not reachable within maxT; path(c) = commands of a fastest feasible path
struct FuelPaths {
    const Board* B = nullptr;
    int F = 0, src = -1;
    vector<int> dist, bestF;          // per cell: fastest ticks and the fuel used on that path
    vector<int> t, prevS, dir;        // per state c * (F + 1) + f
    void run(const Board& Bd, const vector<int8_t>& road, int s0, int fuel, int maxT) {
        B = &Bd; F = std::max(0, std::min(fuel, 4 * Bd.N)); src = s0;
        int W = F + 1;
        t.assign((size_t)Bd.N * W, INT_MAX); prevS.assign(t.size(), -1); dir.assign(t.size(), -1);
        dist.assign(Bd.N, INT_MAX); bestF.assign(Bd.N, -1);
        std::priority_queue<std::pair<int, int>, vector<std::pair<int, int>>, std::greater<std::pair<int, int>>> pq;
        t[(size_t)s0 * W] = 0; pq.push({0, s0 * W});
        while (!pq.empty()) {
            auto [du, st] = pq.top(); pq.pop();
            if (du != t[st]) continue;
            int u = st / W, f = st % W;
            if (du < dist[u]) { dist[u] = du; bestF[u] = f; }
            int cost = Board::stepCost(Bd.cell[u], road[u]), fc = Board::fuelCost(Bd.cell[u]);
            if (f + fc > F) continue;
            for (int c = 0; c < 6; ++c) {
                int q = Bd.nb[u][c];
                if (q < 0) continue;
                int nd = du + cost, ns = q * W + f + fc;
                if (nd <= maxT && nd < t[ns]) { t[ns] = nd; prevS[ns] = st; dir[ns] = c; pq.push({nd, ns}); }
            }
        }
    }
    vector<int> path(int c) const {
        vector<int> cmds;
        int W = F + 1;
        if (dist[c] == INT_MAX) return cmds;
        for (int st = c * W + bestF[c]; st != src * W; st = prevS[st]) cmds.push_back(dir[st]);
        std::reverse(cmds.begin(), cmds.end());
        return cmds;
    }
};

// P24 escort (user design 24/11): refuelers = patrols. Each refueler is assigned to the nearest patrol (bottleneck, then
// sum of the refueler -> patrol fastest times). A pair already on one cell at dawn moves in lockstep all day (the patrol is
// refilled at every tick, fuel is free). Otherwise the patrol plays the day on its own fuel and the refueler chases it on
// fastest paths: it waits at the first cell of the patrol's route it can reach in time, then copies the patrol's commands.
struct EscortSetup {
    bool ok = false;
    vector<int> pIdx, rIdx;          // agent index of the k-th patrol and of its refueler
    vector<char> paired;             // pair on one cell at dawn
    vector<vector<int>> dR, pcR, pdR;  // refueler fastest times / shortest-path tree (today's road status)
};
static EscortSetup escortSetup(const Board& B, const DayInput& D) {
    EscortSetup es;
    vector<int> Pa, Ra;
    for (int i = 0; i < (int)D.agents.size(); ++i) (D.agents[i].kind == PATROL ? Pa : Ra).push_back(i);
    int k = Pa.size();
    if (k == 0 || (int)Ra.size() != k || k > 6) return es;
    vector<vector<int>> dr(k), pc(k), pd(k);
    for (int r = 0; r < k; ++r) cellTimes(B, D.road, D.agents[Ra[r]].pos, 1 << 29, dr[r], &pc[r], &pd[r]);
    vector<int> perm(k), bestPerm;
    std::iota(perm.begin(), perm.end(), 0);
    long bestKey = LONG_MAX;
    do {
        long mx = 0, sm = 0;
        bool ok = true;
        for (int p = 0; p < k && ok; ++p) {
            int x = dr[perm[p]][D.agents[Pa[p]].pos];
            if (x == INT_MAX) ok = false; else { mx = std::max<long>(mx, x); sm += x; }
        }
        if (ok && mx * 100000000L + sm < bestKey) { bestKey = mx * 100000000L + sm; bestPerm = perm; }
    } while (std::next_permutation(perm.begin(), perm.end()));
    if (bestPerm.empty()) return es;
    es.pIdx = Pa; es.rIdx.resize(k); es.paired.resize(k);
    es.dR.resize(k); es.pcR.resize(k); es.pdR.resize(k);
    for (int p = 0; p < k; ++p) {
        int r = bestPerm[p];
        es.rIdx[p] = Ra[r];
        es.paired[p] = D.agents[Ra[r]].pos == D.agents[Pa[p]].pos;
        es.dR[p] = std::move(dr[r]); es.pcR[p] = std::move(pc[r]); es.pdR[p] = std::move(pd[r]);
    }
    es.ok = true;
    return es;
}
// refueler commands for pair p given its patrol's commands: lockstep if paired, else the chase described above
static vector<int> escortRefRow(const Board& B, const DayInput& D, const EscortSetup& es, int p, const vector<int>& prow) {
    if (es.paired[p]) return prow;
    const vector<int>& dr = es.dR[p];
    auto pathTo = [&](int c) {
        vector<int> cmds;
        for (int x = c; x != D.agents[es.rIdx[p]].pos; x = es.pcR[p][x]) cmds.push_back(es.pdR[p][x]);
        std::reverse(cmds.begin(), cmds.end());
        return cmds;
    };
    // boundaries: the patrol is on cell `pos` at time t when its command j starts (j = row size: end of day)
    int pos = D.agents[es.pIdx[p]].pos, t = 0;
    for (size_t j = 0; j <= prow.size(); ++j) {
        if (dr[pos] <= t) {
            vector<int> cmds = pathTo(pos);
            if (t - dr[pos] > 0) cmds.push_back(-(t - dr[pos]));
            for (size_t q = j; q < prow.size(); ++q) {
                int c = prow[q];
                if (c < 0 && !cmds.empty() && cmds.back() < 0) cmds.back() += c; else cmds.push_back(c);
            }
            return cmds;
        }
        if (j == prow.size()) break;
        int c = prow[j];
        if (c < 0) t -= c;
        else { t += Board::stepCost(B.cell[pos], D.road[pos]); pos = B.nb[pos][c]; }
    }
    // cannot catch it today: head for its end cell as far as the day allows
    vector<int> full = pathTo(pos), cmds;
    int cur = D.agents[es.rIdx[p]].pos, tt = 0;
    for (int c : full) {
        int cost = Board::stepCost(B.cell[cur], D.road[cur]);
        if (tt + cost > D.steps) break;
        cmds.push_back(c); tt += cost; cur = B.nb[cur][c];
    }
    if (D.steps - tt > 0) cmds.push_back(-(D.steps - tt));
    return cmds;
}

// selection: R = n/2 types. Agents are paired by start positions (slowest refueler -> patrol chase, then the sum); in each
// pair the agent whose start is better for a patrol patrols: more brands reachable on day 0 with a full tank, then more
// spots, then the nearer spot
static vector<int> escortTypes(const Board& B, int& Tout) {
    int n = B.startPos.size();
    Tout = -1;
    if (n < 4 || n % 2 || B.daySteps.empty()) return {};
    vector<int8_t> road0(B.N, 0);
    vector<vector<int>> dist(n);
    for (int i = 0; i < n; ++i) cellTimes(B, road0, B.startPos[i], 1 << 29, dist[i]);
    vector<std::array<long, 3>> ben(n);
    for (int i = 0; i < n; ++i) {
        FuelPaths fp;
        fp.run(B, road0, B.startPos[i], B.fuelLimit, B.daySteps[0]);
        vector<char> has(std::max(1, B.nBrands), 0);
        long spots = 0, near = INT_MAX;
        for (auto& sp : B.spots) {
            if (sp.stock <= 0 || fp.dist[sp.pos] == INT_MAX) continue;
            has[sp.brand] = 1; ++spots; near = std::min<long>(near, fp.dist[sp.pos]);
        }
        ben[i] = {(long)std::count(has.begin(), has.end(), 1), spots, -near};
    }
    vector<int> used(n, 0), types(n, 0), bestTypes;
    long bestKey = LONG_MAX;
    std::function<void(long, long)> rec = [&](long mx, long sm) {
        int i = 0;
        while (i < n && used[i]) ++i;
        if (i == n) { if (mx * 1000000 + sm < bestKey) { bestKey = mx * 1000000 + sm; bestTypes = types; } return; }
        used[i] = 1;
        for (int j = i + 1; j < n; ++j) {
            int tt = dist[i][B.startPos[j]];
            if (used[j] || tt == INT_MAX) continue;
            int pat = ben[i] >= ben[j] ? i : j, ref = pat == i ? j : i;
            used[j] = 1; types[pat] = PATROL; types[ref] = REFUEL;
            rec(std::max<long>(mx, tt), sm + tt);
            used[j] = 0;
        }
        used[i] = 0;
    };
    rec(0, 0);
    if (!bestTypes.empty()) Tout = (int)(bestKey / 1000000);
    return bestTypes;
}

// onImprove(actions, force, planner value under the base params or NAN)
static PlanOut planDay(const DayProblem& pr, double deadline, int threads, const Params& P, uint64_t seed,
                       std::function<void(const vector<vector<int>>&, bool, double)> onImprove = nullptr,
                       const CellPlan* warm = nullptr,
                       std::function<bool(vector<vector<int>>&, double&)> diskPeek = nullptr) {
    const Board& B = *pr.B;
    int n = pr.agents.size();
    int S = B.daySteps[pr.day];
    DayInput D;
    D.day = pr.day; D.steps = S; D.agents = pr.agents; D.road = pr.road;
    int ubB = INT_MAX, ubS = 0;  // P19 ubFreeze: search threads publish their best as soon as it reaches today's upper bound
    if (P.ubFreeze && onImprove) dayUpperBound(B, D, ubB, ubS);  // (pubGap > 0: since 25/11, for SearchEngine::pubNow)
    PlanOut out;
    out.acts.assign(n, vector<int>{-S});
    out.res = simulateDay(B, D, out.acts, pr.hist);
    if (P.escort) {  // P24: refuelers shadow patrols -> plan the patrols alone (paired ones with free fuel), refuelers follow
        EscortSetup es = escortSetup(B, D);
        if (es.ok) {
            const int k = es.pIdx.size();
            int nPaired = 0;
            Board Bx = B;
            Bx.fuelLimit = 100000;
            DayProblem px = pr;
            px.B = &Bx;
            px.agents.clear();
            for (int p = 0; p < k; ++p) {
                Agent a = pr.agents[es.pIdx[p]];
                if (es.paired[p]) { a.fuel = Bx.fuelLimit; ++nPaired; }
                else for (auto& o : pr.agents) if (o.kind == REFUEL && o.pos == a.pos) a.fuel = B.fuelLimit;  // tick-0 refill
                px.agents.push_back(a);
            }
            Params Px = P;
            Px.escort = 0;
            Px.ownTickMul = std::max(1, P.ownTickMul) * 2;
            Px.fastOnly = 1;       // user rule: with escort always the path with the fewest steps
            Px.lookTerminal = 0;   // tomorrow the refueler is with its patrol: no dusk fuel term
            auto expand = [&](const vector<vector<int>>& ra) {
                vector<vector<int>> fa(n);
                for (int p = 0; p < k; ++p) {
                    vector<int> row = p < (int)ra.size() ? ra[p] : vector<int>{-S};
                    fa[es.rIdx[p]] = escortRefRow(B, D, es, p, row);
                    fa[es.pIdx[p]] = std::move(row);
                }
                return fa;
            };
            auto reduce = [&](const vector<vector<int>>& fa, vector<vector<int>>& ra) -> bool {
                if ((int)fa.size() != n) return false;
                ra.assign(k, {});
                for (int p = 0; p < k; ++p) {
                    ra[p] = fa[es.pIdx[p]];
                    if (ra[p].empty() || fa[es.rIdx[p]] != escortRefRow(B, D, es, p, ra[p])) return false;
                }
                return true;
            };
            std::function<void(const vector<vector<int>>&, bool, double)> onImp2 = nullptr;
            if (onImprove) onImp2 = [&](const vector<vector<int>>& ra, bool f, double v) { onImprove(expand(ra), f, v); };
            std::function<bool(vector<vector<int>>&, double&)> peek2 = nullptr;
            if (diskPeek) peek2 = [&](vector<vector<int>>& ra, double& v) {
                vector<vector<int>> fa;
                return diskPeek(fa, v) && reduce(fa, ra);
            };
            PlanOut po = planDay(px, deadline, threads, Px, seed, onImp2, warm, peek2);
            out.acts = expand(po.acts);
            out.res = simulateDay(B, D, out.acts, pr.hist);
            if (!out.res.valid) std::fprintf(stderr, "WARN escort plan invalid day %d: %s\n", pr.day, out.res.error.c_str());
            int nMet = 0;
            for (int p = 0; p < k; ++p) nMet += out.res.endAgents[es.pIdx[p]].pos == out.res.endAgents[es.rIdx[p]].pos;
            out.evalScore = po.evalScore; out.iters = po.iters; out.predB1 = po.predB1; out.predS1 = po.predS1;
            out.next = po.next; out.self = po.self; out.deficit = po.deficit; out.rollOkS = po.rollOkS;
            out.pick = po.pick; out.cVal = po.cVal;
            for (auto& a : po.cActs) out.cActs.push_back(expand(a));
            out.tel = po.tel;
            if (!out.tel.empty())
                out.tel += ",\"escort\":{\"k\":" + std::to_string(k) + ",\"paired\":" + std::to_string(nPaired) + ",\"metDusk\":" + std::to_string(nMet) + "}";
            return out;
        }
    }
    threads = std::max(1, threads);
    double t0 = nowSec();
    int nDays = B.daySteps.size();
    // adaptive rollouts: only on day 0, after a deficit, or when one of the next two days is shorter than every
    // day we already covered completely
    bool needRoll = P.rollAdaptive == 0 || pr.risk || pr.day == 0 ||
                    (pr.day + 1 < nDays && B.daySteps[pr.day + 1] < pr.sOk) ||
                    (pr.day + 2 < nDays && B.daySteps[pr.day + 2] < pr.sOk);
    bool uneaten = false;  // rollTc1: a brand of the map not yet eaten in the match
    for (int br : B.brandIds) if (!(br < (int)pr.hist.matchBrands.size() && pr.hist.matchBrands[br])) uneaten = true;
    bool roll = P.roll > 0 && needRoll && pr.day + 1 < nDays && (P.rollTc1 == 0 || uneaten) &&
                ((threads >= P.rollMinThreads && (deadline - t0) >= P.rollMinSec) ||
                 (P.rollVirt >= 2 && (deadline - t0) >= P.rollVirtMinSec));
    // virtual threads: with few real threads, rollouts need several candidates -> time-sliced searches
    int V = threads;
    if (roll && threads < P.rollMinThreads) V = std::max(threads, P.rollVirt);
    int perT = (V + threads - 1) / threads;
    bool portOn = P.portfolio == 1 || (P.portfolio == 2 && pr.risk);
    int nPort = (portOn && V >= 2) ? std::min(V, 8) : 1;
    vector<int> extra;
    if (warm && !warm->empty()) extra = planCells(*warm);
    vector<Ctx> Cs(nPort);
    for (int k = 0; k < nPort; ++k) {
        Ctx& C = Cs[k];
        if (k == 0) {
            C.P = P;
            C.P.wRoad = C.P.wRoad * std::max(1, P.ownTickMul) / std::max(1, B.players);  // our share of tomorrow's traffic is 1/players
            C.own1 = pr.own1; C.own2 = pr.own2;
            C.build(B, pr.day, pr.agents, pr.road, pr.hist.matchBrands, extra);
        } else {  // same legs, other objective weights
            C = Cs[0];
            C.P = portfolioParams(P, k);
            C.P.wRoad = C.P.wRoad * std::max(1, P.ownTickMul) / std::max(1, B.players);
            C.computeJam();
        }
    }
    const Ctx& C0 = Cs[0];
    if (C0.nP == 0) return out;
    // m2plus v4: TC1-diversity threads (highest tids) value a new-to-match brand at tc1W / tc1W2 (see Params::tc1Div)
    const int nTc1 = (P.tc1Div > 0 && roll && uneaten && pr.day >= P.tc1From && V >= 2) ? std::min(P.tc1Div, V - 1) : 0;
    vector<Ctx> Ct;
    if (nTc1 > 0) {
        Ct.assign(2, Cs[0]);
        Ct[0].P.wNewBrand = P.tc1W;
        Ct[1].P.wNewBrand = P.tc1W2 >= 0 ? P.tc1W2 : P.tc1W;
    }
    Sol warmSol;
    bool haveWarm = warm && solFromPlan(C0, *warm, warmSol);
    double searchEnd = roll ? t0 + (deadline - t0) * (1.0 - P.rollFrac) : deadline;
    vector<Sol> bests(V);
    vector<long> its(V, 0);
    std::mutex syncMu;
    vector<string> telThreads;
    std::atomic<int> syncCount(0);
    Sol syncBest;
    double syncScore = -1e300;
    auto worker = [&](int tid) {
        int m = tid / threads;  // job index on this real thread
        double myEnd = t0 + (searchEnd - t0) * (m + 1) / perT;
        // the first (1 - portShare) of the threads search with the base objective, the rest cycle the variants
        int nBase = nPort > 1 ? std::max(1, (int)std::lround(V * (1.0 - P.portShare))) : V;
        const Ctx& C = (nTc1 > 0 && tid >= V - nTc1) ? Ct[(V - 1 - tid) % 2]
                       : (tid < nBase || nPort == 1) ? Cs[0] : Cs[1 + (tid - nBase) % (nPort - 1)];
        Searcher se(C, seed * 1000 + tid + 1);
        se.deadline = myEnd;
        // M0: diverse start kinds on threads tid >= msKeep (no warm start there)
        const bool msT = P.msInit > 0 && tid >= std::max(1, P.msKeep);
        if (haveWarm && !msT) se.setStart(warmSol);
        se.curR = se.E.eval(se.cur);
        double telStart = se.curR.ok ? se.curR.score : NAN;
        bool partT = C.P.partInit > 0 && (tid & 1) && !(P.sync && V == threads && tid < nBase && nBase >= 2);
        if (msT) {
            int j = tid - std::max(1, P.msKeep);
            se.initKind(1 + j % 4, j / 4 == 0 ? 0.0 : P.msNoise, t0 + (myEnd - t0) * 0.12);
        } else if (partT) { se.clearDay0(); se.fgNoise = C.P.partNoise; se.fastGreedy(true); se.fgNoise = 0; }
        else if (C.P.greedy == 0 || C.P.greedy == 2) se.fastGreedy();
        if (C.P.greedy == 1 || C.P.greedy == 2) se.greedyInit();
        if (C.P.soft) se.ensureFeasibleBest(t0 + (myEnd - t0) * 0.15);  // M1: publish only feasible plans
        double telInit = se.bestR.ok ? se.bestR.score : NAN, telT0 = nowSec();
        se.tBest = telT0;
        se.telCurve = g_stats && onImprove;
        se.curvePoint(true);
        if (C.P.cyc > 0 && (tid & 1)) se.cycFrac = (tid & 2) ? 1.0 / 8 : 1.0 / 16;
        if (tid == 0 && onImprove) {
            Evaluator E(&C), Eb(&Cs[0]);
            onImprove(buildActions(C, se.best, E), false, Eb.eval(se.best).score);
        }
        if (onImprove && P.pubGap > 0) {
            se.pubGap = P.pubGap; se.lastPub = nowSec();
            se.pub = [&C, &Cs, &onImprove](const Sol& s) {
                Evaluator E(&C), Eb(&Cs[0]);
                onImprove(buildActions(C, s, E), false, Eb.eval(s).score);
            };
            if (ubS > 0) se.pubNow = [&C, &Cs, &onImprove, ubB, ubS](const Sol& s) {  // at the bound: no waiting for pubGap
                Evaluator E(&C);
                EvalRes r = E.eval(s);
                if (r.brands < ubB || r.serv < ubS) return;
                Evaluator Eb(&Cs[0]);
                onImprove(buildActions(C, s, E), false, Eb.eval(s).score);
            };
        } else if (onImprove && ubS > 0) {
            se.pubGap = 0; se.lastPub = nowSec();
            se.pub = [&C, &Cs, &onImprove, ubB, ubS](const Sol& s) {
                Evaluator E(&C);
                EvalRes r = E.eval(s);
                if (r.brands < ubB || r.serv < ubS) return;
                Evaluator Eb(&Cs[0]);
                onImprove(buildActions(C, s, E), false, Eb.eval(s).score);
            };
        }
        bool doSync = P.sync && V == threads && tid < nBase && nBase >= 2;
        if (doSync) {
            // intensification: the base-objective threads anneal independently, then all restart from the
            // best of them (fresh, cooler schedule) for the rest of the time
            double tSync = t0 + (myEnd - t0) * P.syncAt;
            se.anneal(tSync);
            {
                std::lock_guard<std::mutex> lk(syncMu);
                if (se.bestR.ok && se.bestR.score > syncScore) { syncScore = se.bestR.score; syncBest = se.best; }
            }
            ++syncCount;
            double waitEnd = nowSec() + std::max(0.002, 0.03 * (myEnd - t0));
            while (syncCount.load() < nBase && nowSec() < waitEnd) std::this_thread::sleep_for(std::chrono::microseconds(200));
            Sol g;
            { std::lock_guard<std::mutex> lk(syncMu); g = syncBest; }
            if ((int)g.pr.size() == C.nP && (int)g.rr.size() == C.nR) {
                se.setStart(g);
                EvalRes gr = se.E.eval(g);
                if (gr.ok) { se.cur = g; se.curR = gr; se.covDirty = true; }
            }
            se.anneal(myEnd, P.syncT0);
        } else if (C.P.coverRep >= 1 && (tid & 1)) {  // P29: TC2-first repair (init, and on best mid-search)
            se.coverRepair(myEnd);
            if (C.P.coverRep >= 2) {
                se.anneal(t0 + (myEnd - t0) * C.P.coverAt);
                se.cur = se.best; se.curR = se.bestR; se.covDirty = true;
                se.coverRepair(myEnd);
            }
            se.anneal(myEnd);
        } else {
            se.anneal(myEnd);
        }
        if (P.polish > 0) {
            se.polish(myEnd + P.polish);
            if (getenv("ALPHA_DEBUG")) std::fprintf(stderr, "polish tid %d improvements %ld\n", tid, se.polishImp);
        }
        if (g_stats && onImprove) {
            int variant = (nTc1 > 0 && tid >= V - nTc1) ? 100 + (V - 1 - tid) % 2
                          : (tid < nBase || nPort == 1) ? 0 : 1 + (tid - nBase) % (nPort - 1);
            string js = "{\"tid\":" + std::to_string(tid) + ",\"var\":" + std::to_string(variant) +
                        ",\"iters\":" + std::to_string(se.iters) + ",\"acc\":" + std::to_string(se.accepted) +
                        ",\"start\":" + jnum(telStart) + ",\"init\":" + jnum(telInit) + ",\"best\":" + jnum(se.bestR.score) +
                        ",\"t_from\":" + jnum(telT0 - t0) + ",\"t_best\":" + jnum(se.tBest - t0) + ",\"t_end\":" + jnum(myEnd - t0) +
                        ",\"mv_try\":" + jarr(se.mvTry, Searcher::NMV) + ",\"mv_acc\":" + jarr(se.mvAcc, Searcher::NMV) +
                        ",\"mv_best\":" + jarr(se.mvBest, Searcher::NMV) +
                        ",\"rep\":[" + std::to_string(se.nRepair) + "," + std::to_string(se.nRepairWin) + "," + std::to_string(se.nPull) + "],\"lam\":[" +
                        jnum(se.E.lamF) + "," + jnum(se.E.lamS) + "]";
            se.curvePoint(true);
            js += ",\"curve\":[";
            for (size_t q = 0; q < se.curve.size(); ++q)
                js += (q ? ",[" : "[") + jnum(se.curve[q][0] - t0) + "," + jnum(se.curve[q][1]) + "," + jnum(se.curve[q][2]) + "]";
            js += "]}";
            std::lock_guard<std::mutex> lk(syncMu);
            telThreads.push_back(js);
        }
        se.prune(se.best);
        bests[tid] = se.best;
        its[tid] = se.iters;
    };
    {
        auto runT = [&](int t) { for (int j = t; j < V; j += threads) worker(j); };
        vector<std::thread> th;
        for (int t = 1; t < threads; ++t) th.emplace_back(runT, t);
        runT(0);
        for (auto& t : th) t.join();
    }
    // candidates: every thread's best, scored under the base params (corrected to the exact simulator)
    Evaluator E(&C0);
    vector<Cand> cands;
    for (int t = 0; t < V; ++t) {
        out.iters += its[t];
        Cand c;
        c.tid = t;
        c.acts = buildActions(C0, bests[t], E);
        c.res = simulateDay(B, D, c.acts, pr.hist);
        if (!c.res.valid) { std::fprintf(stderr, "WARN invalid plan from thread %d: %s\n", t, c.res.error.c_str()); continue; }
        EvalRes er = E.eval(bests[t]);
        if (getenv("ALPHA_DEBUG")) {
            std::fprintf(stderr, "day %d thread %d jamCost %.1f roadTicks %d score %.1f\n", pr.day, t, E.jamCost, E.roadTicks, er.score);
            if (er.brands != c.res.dayBrands || er.serv != c.res.dayServings)
                std::fprintf(stderr, "MISMATCH day %d eval b%d s%d exact b%d s%d\n", pr.day, er.brands, er.serv, c.res.dayBrands, c.res.dayServings);
        }
        c.evalScore = er.score - C0.P.wNewBrand * (er.newBrands - c.res.newMatchBrands) - C0.P.wBrand * (er.brands - c.res.dayBrands) -
                      C0.P.wServ * (er.serv - c.res.dayServings);
        c.next = tomorrowPlan(C0, bests[t]);
        c.self = todayPlan(C0, bests[t]);
        c.predB1 = er.brands1; c.predS1 = er.serv1;
        bool dup = false;
        for (auto& o : cands) if (o.acts == c.acts) { dup = true; break; }
        if (!dup) cands.push_back(std::move(c));
    }
    if (cands.empty()) return out;
    if (roll && diskPeek && (P.subPolicy >= 2 || P.ubFreeze >= 2)) {  // P19: the plan on disk is a rollout candidate too, so the final pick and
        vector<vector<int>> da; double dv = NAN;   // the disk are compared on today + rollout days
        if (diskPeek(da, dv)) {
            bool dup = false;
            for (auto& o : cands) if (o.acts == da) { dup = true; break; }
            if (!dup) {
                Cand c;
                c.acts = da; c.tid = -1;
                c.res = simulateDay(B, D, da, pr.hist);
                c.evalScore = std::isnan(dv) ? -1e18 : dv;
                if (c.res.valid) cands.push_back(std::move(c));
            }
        }
    }
    if (roll && nDays - 1 - pr.day == 3) {
        if (const char* path = getenv("M2_FIXED_POOL_LOAD"))
            cands = loadProbePool(path, B, D, pr.hist);
        if (const char* path = getenv("M2_FIXED_POOL_SAVE"))
            saveProbePool(path, cands);
    }
    if (roll && onImprove) {  // safety: the best candidate by today's objective is on disk before the rollouts
        int bj = 0;
        for (int j = 1; j < (int)cands.size(); ++j) if (cands[j].evalScore > cands[bj].evalScore) bj = j;
        onImprove(cands[bj].acts, true, cands[bj].evalScore);
    }
    int pick = 0;
    int rolloutDepth = 0;
    string probeTel;
    if (roll && cands.size() >= 2) {
        // rollouts: plan tomorrow (one thread each) from every candidate's end state; pick by today + tomorrow
        Params Pr = P;
        Pr.roll = 0; Pr.portfolio = 0; Pr.cyc = 0; if (!Pr.rrRoll) Pr.rrMv = 0;
        double rollEnd = deadline, rollStart = nowSec();
        auto mulCnt = [&](const vector<int>& rc) {  // escort reduced problem: each planned patrol tick has a shadowing refueler
            if (P.ownTickMul <= 1) return rc;
            vector<int> o(rc);
            for (auto& x : o) x *= P.ownTickMul;
            return o;
        };
        int nc = cands.size();
        // m2plus v3: RD rollout days (src_m2csc: roll 1 -> 1 day, roll >= 2 -> 2 days), each day an equal share of the slice
        const int left = nDays - 1 - pr.day;  // days after today
        const bool probe = P.rollProbe > 0 && P.roll >= 2 && left == 3;
        int RD = std::max(1, std::min(P.roll >= 2 ? std::max(2, P.rollDays) : 1, left));
        double prefixEnd = rollEnd;
        if (probe) {
            RD = 2;
            Pr.polish = 0;
            // Leave time for end-of-search action construction, simulation and the final file write.
            rollEnd -= 0.050;
            prefixEnd = rollStart + std::max(0.0, rollEnd - rollStart) * 2.0 / 3.0;
        }
        // m2plus v7 (rollRep): in the TC1 phase (even the best candidate leaves some brand of the map uneaten after today) every
        // candidate is rolled out KR = rollRep times with other seeds, in waves over the threads (each rollout gets 1/waves of
        // the slice); its rollout value is their mean, its deficit flags the worst (src_m2csc: KR = 1)
        int maxNew = 0;
        for (auto& q : cands) maxNew = std::max(maxNew, q.res.newMatchBrands);
        int eaten = 0;
        for (int br : B.brandIds) if (br < (int)pr.hist.matchBrands.size() && pr.hist.matchBrands[br]) ++eaten;
        const bool tc1Phase = eaten + maxNew < (int)B.brandIds.size();
        const bool shortFinalDay = eaten == (int)B.brandIds.size() &&
                                   pr.sOk < INT_MAX && B.daySteps.back() < pr.sOk;
        const bool allowExtension = P.rollEndGate == 0 || tc1Phase ||
                                    (P.rollEndGate == 2 && shortFinalDay);
        if (!probe && P.roll >= 2 && P.rollEnd > 0 && left <= P.rollEnd && allowExtension)
            RD = std::max(RD, left);
        rolloutDepth = RD;
        const int KR = (!probe && P.rollRep > 1 && tc1Phase) ? P.rollRep : 1;
        const int nj = nc * KR, perR = (nj + threads - 1) / threads;
        struct RollJob {
            double roll = 0;
            int minB = INT_MAX, minS = INT_MAX;
            CellPlan plan;
            int completed = 0;
            Score prefixScore, fullScore;
            DayProblem thirdProblem;
            double thirdValue = 0;
            bool thirdDone = false;
        };
        vector<RollJob> jobs(nj);
        auto nextProblem = [&](const DayProblem& prev, const DayResult& r) {
            DayProblem next;
            next.B = &B; next.day = prev.day + 1; next.agents = r.endAgents; next.hist = r.histAfter;
            next.own1 = mulCnt(r.roadCount); next.own2 = prev.own1;
            next.road = predictRoad(B, prev.road, prev.own1, prev.own2, next.own1);
            return next;
        };
        auto dayValue = [&](const DayResult& r, double g) {
            const double wn = P.wNewBrand * (1.0 - P.rollNewDisc);
            return P.rollTc1 ? g * wn * r.newMatchBrands
                            : g * (wn * r.newMatchBrands + P.wBrand * r.dayBrands + P.rollServW * P.wServ * r.dayServings);
        };
        auto runJobs = [&](int count, auto worker) {
            vector<std::thread> th;
            for (int t = 1; t < std::min(threads, count); ++t) th.emplace_back(worker, t);
            worker(0);
            for (auto& t : th) t.join();
        };
        auto rworker = [&](int tid) {
            for (int q = tid, m = 0; q < nj; q += threads, ++m) {
                const int j = q % nc, rep = q / nc;
                double myEnd = rollStart + (prefixEnd - rollStart) * (m + 1) / perR;
                Cand& c = cands[j];
                RollJob& J = jobs[q];
                DayProblem prev = pr;              // the day before rollout day k (k = 1: today)
                const DayResult* prevRes = &c.res;  // its result (today: the candidate)
                PlanOut po;
                for (int k = 1; k <= RD; ++k) {
                    DayProblem pk = nextProblem(prev, *prevRes);
                    const double now = nowSec();
                    const double dl = k == RD ? myEnd : now + (myEnd - now) / (RD - k + 1);
                    if (probe && dl - now < 0.020) break;
                    PlanOut pok = planDay(pk, dl, 1, Pr, seed * 31 + 1000 * k + j + (uint64_t)rep * 100003, nullptr,
                                          (k == 1 && !c.next.empty()) ? &c.next : nullptr);
                    if (k == 1) J.plan = pok.self;
                    if (!pok.res.valid) break;
                    J.roll += dayValue(pok.res, k == 1 ? 1.0 : P.rollGamma);
                    J.minB = std::min(J.minB, pok.res.dayBrands);
                    J.minS = std::min(J.minS, B.daySteps[pk.day]);
                    prev = std::move(pk);
                    po = std::move(pok);
                    prevRes = &po.res;
                    if (probe) {
                        ++J.completed;
                        J.prefixScore = po.res.score;
                    }
                }
                if (probe && J.completed == 2) J.thirdProblem = nextProblem(prev, po.res);
            }
        };
        runJobs(nj, rworker);
        for (int j = 0; j < nc; ++j) {  // KR = 1: exactly the single rollout's values
            Cand& c = cands[j];
            c.roll = 0;
            int best = j;
            for (int r = 0; r < KR; ++r) {
                const RollJob& J = jobs[(size_t)r * nc + j];
                c.roll += J.roll / KR;
                c.rollMinB = std::min(c.rollMinB, J.minB);
                c.rollMinS = std::min(c.rollMinS, J.minS);
                if (J.roll > jobs[best].roll) best = r * nc + j;
            }
            c.rollPlan = jobs[best].plan;  // warm start for tomorrow: the best of its rollouts
        }
        double bv = -1e300;
        for (int j = 0; j < (int)cands.size(); ++j) {
            double v = cands[j].evalScore + cands[j].roll;  // today's planner objective (exact) + rollout days
            if (getenv("ALPHA_DEBUG"))
                std::fprintf(stderr, "day %d cand %d today %d/%d roll %.1f total %.1f\n", pr.day, j, cands[j].res.dayBrands,
                             cands[j].res.dayServings, cands[j].roll, v);
            if (v > bv) { bv = v; pick = j; }
        }
        if (P.rollLockB > 0) {  // P29: a brand today is certain, tomorrow's rollout is a noisy estimate
            int mb = 0;
            for (auto& q : cands) mb = std::max(mb, q.res.dayBrands);
            int gave = mb - cands[pick].res.dayBrands;
            if (gave > 0) {
                int bj = -1; double bvm = -1e300;
                for (int j = 0; j < (int)cands.size(); ++j)
                    if (cands[j].res.dayBrands == mb && cands[j].evalScore + cands[j].roll > bvm) { bvm = cands[j].evalScore + cands[j].roll; bj = j; }
                if (bj >= 0 && bv - bvm < P.rollLockB * P.wBrand * gave) pick = bj;
            }
        }
        if (probe) {
            const int prefixPick = pick;
            vector<int> shortlist{prefixPick};
            for (int j = 0; j < nc; ++j)
                if (j != prefixPick && jobs[j].completed == 2) shortlist.push_back(j);
            std::stable_sort(shortlist.begin() + 1, shortlist.end(), [&](int a, int b) {
                return cands[a].evalScore + cands[a].roll > cands[b].evalScore + cands[b].roll;
            });
            if (P.rollProbe == 1 && shortlist.size() > 3) shortlist.resize(3);
            const double thirdStart = nowSec();
            const int thirdCount = shortlist.size(), thirdWaves = (thirdCount + threads - 1) / threads;
            if (jobs[prefixPick].completed == 2 && rollEnd - thirdStart >= 0.020 * thirdWaves) {
                runJobs(thirdCount, [&](int tid) {
                    for (int i = tid, wave = 0; i < thirdCount; i += threads, ++wave) {
                        const int j = shortlist[i];
                        const double dl = thirdStart + (rollEnd - thirdStart) * (wave + 1) / thirdWaves;
                        if (dl - nowSec() < 0.020) continue;
                        RollJob& J = jobs[j];
                        auto out3 = planDay(J.thirdProblem, dl, 1, Pr, seed * 31 + 3000 + j);
                        if (!out3.res.valid) continue;
                        J.fullScore = out3.res.score;
                        J.thirdValue = dayValue(out3.res, P.rollGamma);
                        J.thirdDone = true;
                    }
                });
            }
            int thirdPick = -1;
            auto fullValue = [&](int j) { return cands[j].evalScore + cands[j].roll + jobs[j].thirdValue; };
            for (int j = 0; j < nc; ++j)
                if (jobs[j].thirdDone && (thirdPick < 0 || fullValue(j) > fullValue(thirdPick))) thirdPick = j;
            if (P.rollLockB > 0 && thirdPick >= 0) {
                int mb = 0;
                for (int j = 0; j < nc; ++j) if (jobs[j].thirdDone) mb = std::max(mb, cands[j].res.dayBrands);
                const int gave = mb - cands[thirdPick].res.dayBrands;
                int locked = -1;
                if (gave > 0) {
                    for (int j = 0; j < nc; ++j)
                        if (jobs[j].thirdDone && cands[j].res.dayBrands == mb && (locked < 0 || fullValue(j) > fullValue(locked))) locked = j;
                    if (locked >= 0 && fullValue(thirdPick) - fullValue(locked) < P.rollLockB * P.wBrand * gave) thirdPick = locked;
                }
            }
            int rescuedPick = prefixPick;
            if (jobs[prefixPick].thirdDone) {
                const Score& incumbent = jobs[prefixPick].fullScore;
                auto robustGain = [&](const Score& score) {
                    if (score.matchBrands != incumbent.matchBrands) return score.matchBrands > incumbent.matchBrands;
                    if (score.dailySum != incumbent.dailySum) return score.dailySum - incumbent.dailySum >= 2;
                    return score.servings - incumbent.servings >= 20;
                };
                for (int j : shortlist)
                    if (jobs[j].thirdDone && robustGain(jobs[j].fullScore) && jobs[rescuedPick].fullScore < jobs[j].fullScore) rescuedPick = j;
            }
            if (P.rollProbe == 1) pick = rescuedPick;
            if (g_stats && onImprove) {
                probeTel = ",\"rollProbe\":{\"mode\":" + std::to_string(P.rollProbe) +
                    ",\"prefixPick\":" + std::to_string(prefixPick) + ",\"thirdPick\":" + std::to_string(thirdPick) +
                    ",\"rescuedPick\":" + std::to_string(rescuedPick) + ",\"prefixSec\":" + jnum(thirdStart - rollStart) +
                    ",\"thirdSec\":" + jnum(nowSec() - thirdStart) + ",\"candidates\":[";
                for (int j = 0; j < nc; ++j) {
                    const RollJob& J = jobs[j];
                    probeTel += string(j ? "," : "") + "{\"id\":" + std::to_string(j) +
                        ",\"today\":" + scoreJson(cands[j].res.score) +
                        ",\"prefix\":" + (J.completed == 2 ? scoreJson(J.prefixScore) : "null") +
                        ",\"full\":" + (J.thirdDone ? scoreJson(J.fullScore) : "null") +
                        ",\"prefixValue\":" + jnum(cands[j].evalScore + cands[j].roll) +
                        ",\"fullValue\":" + (J.thirdDone ? jnum(fullValue(j)) : "null") + "}";
                }
                probeTel += "]}";
            }
        }
    } else {
        for (int j = 1; j < (int)cands.size(); ++j) {
            bool take = P.selEval ? cands[j].evalScore > cands[pick].evalScore
                                  : (scoreBetter(cands[j].res, cands[pick].res) ||
                                     (cands[j].res.score == cands[pick].res.score && cands[j].evalScore > cands[pick].evalScore));
            if (take) pick = j;
        }
    }
    if (g_stats && onImprove) {
        int tb = 0;
        for (int j = 1; j < (int)cands.size(); ++j) if (cands[j].evalScore > cands[tb].evalScore) tb = j;
        string cs = "[";
        for (int j = 0; j < (int)cands.size(); ++j) {
            const Cand& q = cands[j];
            int fmin = INT_MAX; long fsum = 0, np = 0;
            for (auto& ag : q.res.endAgents) if (ag.kind == PATROL) { fmin = std::min(fmin, ag.fuel); fsum += ag.fuel; ++np; }
            cs += string(j ? "," : "") + "{\"b\":" + std::to_string(q.res.dayBrands) + ",\"s\":" + std::to_string(q.res.dayServings) +
                  ",\"eval\":" + jnum(q.evalScore) + ",\"roll\":" + jnum(q.roll) +
                  ",\"actionHash\":\"" + actionFingerprint(q.acts) + "\"" +
                  ",\"rollMinB\":" + (q.rollMinB == INT_MAX ? string("null") : std::to_string(q.rollMinB)) +
                  ",\"predB1\":" + std::to_string(q.predB1) + ",\"predS1\":" + std::to_string(q.predS1) +
                  ",\"endFuelMin\":" + (np ? std::to_string(fmin) : string("null")) + ",\"endFuelSum\":" + std::to_string(fsum) + "}";
        }
        cs += "]";
        string th = "[";
        for (size_t j = 0; j < telThreads.size(); ++j) th += (j ? "," : "") + telThreads[j];
        th += "]";
        // path variants of the chosen plan's day-0 patrol legs: m[set][used] counts, extra steps over variant 0,
        // and how many of those extra steps are absorbed by a wait right after the leg (free) vs not
        string lv;
        if (cands[pick].tid >= 0) {
            vector<vector<Seg>> ps, rs;
            const Sol& sp = bests[cands[pick].tid];
            EvalRes Rp = E.eval(sp, &ps, &rs);
            string stopTel = stopTelemetry(C0, sp, Rp, E);
            long m[NV][NV] = {}, ex = 0, exFree = 0, exFb = 0;
            for (auto& segs : ps)
                for (size_t q = 0; q < segs.size(); ++q) {
                    const Seg& g = segs[q];
                    if (g.day != 0 || g.from == g.to) continue;
                    m[g.set][g.var]++;
                    int e = C0.L(g.var, g.from, g.to).t - C0.L(0, g.from, g.to).t;
                    if (e <= 0) continue;
                    ex += e;
                    if (g.var != g.set) exFb += e;
                    int arr = g.depart + C0.L(g.var, g.from, g.to).t;
                    int wait = (q + 1 < segs.size() && segs[q + 1].day == 0) ? segs[q + 1].depart - arr : C0.S - arr;
                    exFree += std::min(e, std::max(0, wait));
                }
            lv = ",\"legVar\":[";
            for (int a = 0; a < C0.nv; ++a) for (int b = 0; b < C0.nv; ++b) lv += string(a + b ? "," : "") + std::to_string(m[a][b]);
            lv += "],\"legEx\":" + std::to_string(ex) + ",\"legExFb\":" + std::to_string(exFb) + ",\"legExFree\":" + std::to_string(exFree);
            lv += ",\"fp\":[" + jnum(C0.fpDemand) + "," + jnum(C0.fpDetScale) + "," + jnum(C0.fpLambda) + "]";
            lv += stopTel;
        }
        int nRd[3] = {0, 0, 0};
        for (int c = 0; c < B.N; ++c) if (B.cell[c] == ROAD) nRd[std::min(2, std::max(0, (int)pr.road[c]))]++;
        out.tel = "\"roadSt\":[" + std::to_string(nRd[0]) + "," + std::to_string(nRd[1]) + "," + std::to_string(nRd[2]) + "]," +
                  "\"roll\":" + std::to_string((int)roll) + ",\"needRoll\":" + std::to_string((int)needRoll) +
                  ",\"risk\":" + std::to_string(pr.risk) + ",\"sOk\":" + (pr.sOk == INT_MAX ? string("null") : std::to_string(pr.sOk)) +
                  ",\"portOn\":" + std::to_string((int)portOn) + ",\"nPort\":" + std::to_string(nPort) + ",\"V\":" + std::to_string(V) +
                  ",\"threads\":" + std::to_string(threads) + ",\"warm\":" + std::to_string((int)haveWarm) +
                  ",\"searchEnd\":" + jnum(searchEnd - t0) + ",\"deadline\":" + jnum(deadline - t0) +
                  ",\"rollDepth\":" + std::to_string(rolloutDepth) +
                  ",\"pick\":" + std::to_string(pick) + ",\"todayBest\":" + std::to_string(tb) +
                  ",\"cands\":" + cs + ",\"thr\":" + th + lv + probeTel;
    }
    Cand& c = cands[pick];
    int maxB = B.brandIds.size();
    out.deficit = c.res.dayBrands < maxB || (c.rollMinB != INT_MAX && c.rollMinB < maxB);
    if (c.rollMinB != INT_MAX && c.rollMinB >= maxB) out.rollOkS = c.rollMinS;
    out.res = c.res; out.acts = c.acts; out.evalScore = c.evalScore;
    out.next = (roll && !c.rollPlan.empty()) ? c.rollPlan : c.next;
    out.self = c.self;
    out.predB1 = c.predB1; out.predS1 = c.predS1;
    out.pick = pick;
    for (auto& q : cands) { out.cActs.push_back(q.acts); out.cVal.push_back(q.evalScore + (roll && cands.size() >= 2 ? q.roll : 0.0)); }
    return out;
}

// ---------------- argument parsing ----------------
struct Args {
    string mode, config, input, output, state;
    double time = 5;
    int threads = 1;
    double dayTime = 1.0;
    string types;
    int seed = 1, nref = -1;
    string teamsSpec;
    bool verbose = false;
    string params;
};

static Args parseArgs(int argc, char** argv) {
    Args a;
    if (argc > 1) a.mode = argv[1];
    for (int i = 2; i < argc; ++i) {
        string k = argv[i];
        auto nxt = [&]() { return i + 1 < argc ? string(argv[++i]) : string(); };
        if (k == "--config") a.config = nxt();
        else if (k == "--input") a.input = nxt();
        else if (k == "--output") a.output = nxt();
        else if (k == "--state") a.state = nxt();
        else if (k == "--time") a.time = atof(nxt().c_str());
        else if (k == "--threads") a.threads = atoi(nxt().c_str());
        else if (k == "--daytime") a.dayTime = atof(nxt().c_str());
        else if (k == "--types") a.types = nxt();
        else if (k == "--seed") a.seed = atoi(nxt().c_str());
        else if (k == "--nref") a.nref = atoi(nxt().c_str());
        else if (k == "--teams") a.teamsSpec = nxt();
        else if (k == "-v") a.verbose = true;
        else if (k == "--params") a.params = nxt();
    }
    return a;
}

static Params parseParams(const string& s) {
    Params P;
    std::stringstream ss(s);
    string tok;
    while (std::getline(ss, tok, ',')) {
        auto eq = tok.find('=');
        if (eq == string::npos) continue;
        string k = tok.substr(0, eq);
        double v = atof(tok.substr(eq + 1).c_str());
        if (k == "wServ") P.wServ = v;
        else if (k == "wTime") P.wTime = v;
        else if (k == "wRoad") P.wRoad = v;
        else if (k == "wFuelShort") P.wFuelShort = v;
        else if (k == "fuelPerStep") P.fuelPerStep = v;
        else if (k == "wFuelMode") P.wFuelMode = (int)v;
        else if (k == "fuelDetourRate") P.fuelDetourRate = v;
        else if (k == "fuelCapShort") P.fuelCapShort = v;
        else if (k == "fuelPrice") P.fuelPrice = (int)v;
        else if (k == "fpDays") P.fpDays = (int)v;
        else if (k == "fpDisc") P.fpDisc = v;
        else if (k == "fpStepServ") P.fpStepServ = v;
        else if (k == "fpVar") P.fpVar = (int)v;
        else if (k == "fpTail") P.fpTail = v;
        else if (k == "wPos") P.wPos = v;
        else if (k == "T0") P.T0 = v;
        else if (k == "horizon") P.horizon = (int)v;
        else if (k == "gamma") P.gamma = v;
        else if (k == "warm") P.warm = (int)v;
        else if (k == "greedy") P.greedy = (int)v;
        else if (k == "extraMoves") P.extraMoves = (int)v;
        else if (k == "T1") P.T1 = v;
        else if (k == "cyc") P.cyc = (int)v;
        else if (k == "lookTerminal") P.lookTerminal = (int)v;
        else if (k == "selEval") P.selEval = (int)v;
        else if (k == "wJam") P.wJam = v;
        else if (k == "rrMv") P.rrMv = (int)v;
        else if (k == "rrMin") P.rrMin = (int)v;
        else if (k == "rrMax") P.rrMax = (int)v;
        else if (k == "rrCand") P.rrCand = (int)v;
        else if (k == "rrNoise") P.rrNoise = (int)v;
        else if (k == "rrAdapt") P.rrAdapt = (int)v;
        else if (k == "rrRoll") P.rrRoll = (int)v;
        else if (k == "rrShort") P.rrShort = v;
        else if (k == "wJam2") P.wJam2 = v;
        else if (k == "jamLegs") P.jamLegs = v;
        else if (k == "jamNN") P.jamNN = (int)v;
        else if (k == "jamS0") P.jamS0 = v;
        else if (k == "jamS1") P.jamS1 = v;
        else if (k == "roll") P.roll = (int)v;
        else if (k == "rollFrac") P.rollFrac = v;
        else if (k == "rollGamma") P.rollGamma = v;
        else if (k == "rollServW") P.rollServW = v;
        else if (k == "rollMinThreads") P.rollMinThreads = (int)v;
        else if (k == "rollMinSec") P.rollMinSec = v;
        else if (k == "portfolio") P.portfolio = (int)v;
        else if (k == "rollVirt") P.rollVirt = (int)v;
        else if (k == "rollAdaptive") P.rollAdaptive = (int)v;
        else if (k == "rollVirtMinSec") P.rollVirtMinSec = v;
        else if (k == "coverMove") P.coverMove = (int)v;
        else if (k == "fastIns") P.fastIns = (int)v;
        else if (k == "meetIns") P.meetIns = (int)v;
        else if (k == "coverRep") P.coverRep = (int)v;
        else if (k == "rollLockB") P.rollLockB = v;
        else if (k == "rollTc1") P.rollTc1 = (int)v;
        else if (k == "stopMode") P.stopMode = (int)v;
        else if (k == "stopMv") P.stopMv = (int)v;
        else if (k == "stopCells") P.stopCells = (int)v;
        else if (k == "rescue") P.rescue = (int)v;
        else if (k == "rescueMv") P.rescueMv = (int)v;
        else if (k == "leaveRule") P.leaveRule = (int)v;
        else if (k == "stationMv") P.stationMv = (int)v;
        else if (k == "coverAt") P.coverAt = v;
        else if (k == "partInit") P.partInit = (int)v;
        else if (k == "hardNew") P.hardNew = v;
        else if (k == "wReach") P.wReach = v;
        else if (k == "reachDays") P.reachDays = (int)v;
        else if (k == "hardFuel") P.hardFuel = (int)v;
        else if (k == "partNoise") P.partNoise = v;
        else if (k == "msInit") P.msInit = (int)v;
        else if (k == "msKeep") P.msKeep = (int)v;
        else if (k == "msNoise") P.msNoise = v;
        else if (k == "soft") P.soft = (int)v;
        else if (k == "lamF0") P.lamF0 = v;
        else if (k == "lamS0") P.lamS0 = v;
        else if (k == "softTarget") P.softTarget = v;
        else if (k == "pathVar") P.pathVar = (int)v;
        else if (k == "softRepairGap") P.softRepairGap = v;
        else if (k == "selMode") P.selMode = (int)v;
        else if (k == "selXa") P.selXa = v;
        else if (k == "selXbias") P.selXbias = v;
        else if (k == "selXr1") P.selXr1 = v;
        else if (k == "selXz") P.selXz = v;
        else if (k == "selXth") P.selXth = (int)v;
        else if (k == "selK") P.selK = (int)v;
        else if (k == "selKeep") P.selKeep = (int)v;
        else if (k == "selRmax") P.selRmax = (int)v;
        else if (k == "selEps1") P.selEps1 = v;
        else if (k == "selEps2") P.selEps2 = v;
        else if (k == "selScreen") P.selScreen = v;
        else if (k == "selStat") P.selStat = (int)v;
        else if (k == "selPos") P.selPos = (int)v;
        else if (k == "selMinDt") P.selMinDt = v;
        else if (k == "selSplit") P.selSplit = v;
        else if (k == "selEps3") P.selEps3 = v;
        else if (k == "selRule") P.selRule = (int)v;
        else if (k == "selPairTc3") P.selPairTc3 = v;
        else if (k == "selSatTol") P.selSatTol = v;
        else if (k == "selZ") P.selZ = v;
        else if (k == "selGate2") P.selGate2 = v;
        else if (k == "portShare") P.portShare = v;
        else if (k == "sync") P.sync = (int)v;
        else if (k == "polish") P.polish = v;
        else if (k == "pubGap") P.pubGap = v;
        else if (k == "subPolicy") P.subPolicy = (int)v;
        else if (k == "subTheta") P.subTheta = v;
        else if (k == "subTol") P.subTol = v;
        else if (k == "ubFreeze") P.ubFreeze = (int)v;
        else if (k == "ubGrace") P.ubGrace = v;
        else if (k == "ubTheta") P.ubTheta = v;
        else if (k == "diskTel") P.diskTel = (int)v;
        else if (k == "ubTheta2") P.ubTheta2 = v;
        else if (k == "escort") P.escort = (int)v;
        else if (k == "ownTickMul") P.ownTickMul = (int)v;
        else if (k == "fastOnly") P.fastOnly = (int)v;
        else if (k == "selDtMax") P.selDtMax = v;
        else if (k == "selTc1") P.selTc1 = (int)v;
        else if (k == "lastFast") P.lastFast = (int)v;
        else if (k == "wCover") P.wCover = v;
        else if (k == "wStrand") P.wStrand = v;
        else if (k == "wStrandNew") P.wStrandNew = v;
        else if (k == "portStrand") P.portStrand = v;
        else if (k == "coverNew") P.coverNew = v;
        else if (k == "syncAt") P.syncAt = v;
        else if (k == "syncT0") P.syncT0 = v;
        else if (k == "rollDays") P.rollDays = (int)v;     // m2plus
        else if (k == "rollEndGate") P.rollEndGate = (int)v;
        else if (k == "rollEnd") P.rollEnd = (int)v;
        else if (k == "rollProbe") P.rollProbe = (int)v;
        else if (k == "rollRep") P.rollRep = (int)v;
        else if (k == "rollNewDisc") P.rollNewDisc = v;
        else if (k == "tc1Div") P.tc1Div = (int)v;
        else if (k == "tc1W") P.tc1W = v;
        else if (k == "tc1W2") P.tc1W2 = v;
        else if (k == "tc1From") P.tc1From = (int)v;
        else if (k == "selRep") P.selRep = (int)v;
        else if (k == "selConf") P.selConf = (int)v;
        else std::fprintf(stderr, "WARN unknown param %s\n", k.c_str());
    }
    return P;
}

static double budgetEnd(double t) {
    double margin = std::max(0.15, std::min(0.05 * t, 0.7));
    return std::max(0.05, t - margin);
}

// ---------------- type selection ----------------
static vector<int> heuristicTypes(const Board& B, int nRef) {
    int n = B.startPos.size();
    vector<int> types(n, 0);
    if (nRef <= 0 || n < 2) return types;
    // choose refuelers: most central starts (min sum of BFS steps to spots)
    vector<std::pair<long, int>> cand;
    for (int i = 0; i < n; ++i) {
        vector<int> d(B.N, INT_MAX);
        std::deque<int> q; d[B.startPos[i]] = 0; q.push_back(B.startPos[i]);
        while (!q.empty()) { int p = q.front(); q.pop_front(); for (int k = 0; k < 6; ++k) { int r = B.nb[p][k]; if (r >= 0 && d[r] == INT_MAX) { d[r] = d[p] + 1; q.push_back(r); } } }
        long sum = 0; for (auto& s : B.spots) sum += (d[s.pos] == INT_MAX ? 1000 : d[s.pos]);
        cand.push_back({sum, i});
    }
    std::sort(cand.begin(), cand.end());
    for (int k = 0; k < nRef && k < n - 1; ++k) types[cand[k].second] = 1;
    return types;
}

static int defaultRefCount(const Board& B) {
    int n = B.startPos.size();
    if (n <= 3) return 1;
    (void)n;
    return 1;  // measured: 1 refueler beats 2-3 even with 8 agents on practice maps
}

// ---------------- offline match (single team, players as in config) ----------------
static string g_cfgText;  // raw config JSON (match mode), for ALPHA_DUMP
// ---------------- answer on disk (what the client submits) ----------------
// The client submits every new answer and the server keeps the last one; TC4 = time of that last submission.
// policy 0 = production: write a plan that beats the disk by today's (TC1,TC2,TC3), any forced plan, and the final pick.
// policy 1 (P19): write only when truly better (see Params::subPolicy). Used by day mode (with a file) and by offline
// matches (no file), so full-match runs execute exactly the plan that would be on the server.
// P19: upper bound of today's (brands, servings): a patrol can collect at spot k only if it can reach k within today's
// steps (Dijkstra on step costs with today's road status; fuel ignored, so the bound stays valid); each patrol collects
// once per spot and day, a spot serves at most its stock.
static void dayUpperBound(const Board& B, const DayInput& D, int& ubB, int& ubS) {
    const int nS = (int)B.spots.size();
    vector<int> reach(nS, 0), dist;
    for (auto& ag : D.agents) {
        if (ag.kind != PATROL) continue;
        cellTimes(B, D.road, ag.pos, D.steps, dist);
        for (int k = 0; k < nS; ++k) if (dist[B.spots[k].pos] <= D.steps) ++reach[k];
    }
    vector<char> has(std::max(1, B.nBrands), 0);
    ubS = 0;
    for (int k = 0; k < nS; ++k) {
        if (B.spots[k].stock <= 0 || reach[k] == 0) continue;
        ubS += std::min(B.spots[k].stock, reach[k]);
        has[B.spots[k].brand] = 1;
    }
    ubB = (int)std::count(has.begin(), has.end(), 1);
}

struct AnswerDisk {
    const Board& B;
    DayInput D;
    History h;
    int policy;
    double theta;
    double tol;               // Params::subTol (x wServ): loss of planner value allowed for a TC1-3 gain today
    string path;
    double t0;
    std::mutex mu;
    DayResult best;
    vector<vector<int>> acts;
    double val = NAN;         // planner value of the plan on disk (base params), NAN if unknown
    double bestSeen = NAN;    // policy 2: best planner value offered so far (a TC1-3 gain may cost at most theta below it)
    vector<int> roadCount;    // road ticks of the plan on disk
    double tLast = 0;         // time of the last write, from t0
    int nWrites = 0;
    string timeline;          // (time from t0, brands, servings) of every write
    int ubB = 0, ubS = 0;     // today's upper bound (dayUpperBound)
    int freeze = 0;           // Params::ubFreeze
    double grace = 0, ubTh = 0, ubTh2 = 0;
    double tHit = -1;         // time of the first write that reached the bound (-1 = never)
    int nPost = 0;            // writes after the first one at the bound
    double gainPost = 0;      // sum of the value gains of those writes
    string postTel;           // [time, gain] of each of those writes
    bool atUB(const DayResult& r) const { return ubS > 0 && r.dayBrands >= ubB && r.dayServings >= ubS; }
    // ubFreeze: true when the plan on disk is final (at the bound); within the grace a better-valued plan at the bound
    // may still replace it
    bool frozen(const vector<vector<int>>& a, const DayResult& r, double v) {
        if (!freeze || nWrites == 0 || !atUB(best)) return false;
        if (freeze >= 2) {  // no time window: only a clear gain for the days after justifies a resubmission
            if (atUB(r) && a != acts && !std::isnan(v) && !std::isnan(val) && v >= val + ubTh2) put(a, r, v);
            return true;
        }
        if (nowSec() - t0 < grace && atUB(r) && a != acts && !std::isnan(v) && !std::isnan(val) && v >= val + ubTh) put(a, r, v);
        return true;
    }
    AnswerDisk(const Board& b, const DayInput& d, const History& hh, const Params& P, const string& p, double tz)
        : B(b), D(d), h(hh), policy(P.subPolicy), theta(P.subTheta * P.wServ), tol((P.subTol >= 0 ? P.subTol : P.subTheta) * P.wServ), path(p), t0(tz) {
        dayUpperBound(B, D, ubB, ubS);
        freeze = P.ubFreeze; grace = P.ubGrace; ubTh = P.ubTheta * P.wServ; ubTh2 = P.ubTheta2 * P.wServ;
        acts.assign(D.agents.size(), vector<int>{-D.steps});
        best = simulateDay(B, D, acts, h);
        roadCount = best.roadCount;
        if (!path.empty()) writeAtomic(path, actsJson(acts));  // immediate fallback: everyone waits
    }
    void put(const vector<vector<int>>& a, const DayResult& r, double v) {
        if (tHit >= 0) {
            ++nPost;
            double g = (!std::isnan(v) && !std::isnan(val)) ? v - val : NAN;
            if (!std::isnan(g)) gainPost += g;
            postTel += (postTel.empty() ? "[" : ",[") + jnum(nowSec() - t0) + "," + jnum(g) + "]";
        }
        best = r; acts = a; val = v; roadCount = r.roadCount;
        if (!path.empty()) writeAtomic(path, actsJson(a));
        tLast = nowSec() - t0; ++nWrites;
        if (tHit < 0 && atUB(r)) tHit = tLast;
        timeline += (timeline.empty() ? "[[" : ",[") + jnum(tLast) + "," + std::to_string(r.dayBrands) + "," + std::to_string(r.dayServings) + "]";
    }
    // truly better (policy 1): higher today's key without losing more than theta of planner value, or planner value +theta
    bool worth(const DayResult& r, double v, double vDisk, double vRef) const {
        bool known = !std::isnan(v) && !std::isnan(vDisk);
        if (scoreBetter(r, best)) return !known || v >= std::max(vDisk, std::isnan(vRef) ? vDisk : vRef) - tol;
        return known && v >= vDisk + theta;
    }
    void offer(const vector<vector<int>>& a, bool force, double v) {
        DayResult r = simulateDay(B, D, a, h);
        std::lock_guard<std::mutex> lk(mu);
        if (!r.valid) return;
        if (frozen(a, r, v)) return;
        if (policy == 0) { if (force || scoreBetter(r, best)) put(a, r, v); return; }
        if (a == acts) return;
        double ref = policy >= 2 ? bestSeen : NAN;
        if (!std::isnan(v) && (std::isnan(bestSeen) || v > bestSeen)) bestSeen = v;
        if (!best.valid || worth(r, v, val, ref)) put(a, r, v);
    }
    bool peek(vector<vector<int>>& a, double& v) {
        std::lock_guard<std::mutex> lk(mu);
        if (!best.valid) return false;
        a = acts; v = val;
        return true;
    }
    void final(const PlanOut& po, int selEval) {
        DayResult r = simulateDay(B, D, po.acts, h);
        std::lock_guard<std::mutex> lk(mu);
        if (!r.valid) return;
        if (freeze >= 2 && nWrites > 0 && atUB(best)) {  // the final pick vs the disk plan on today + rollout days if both rolled
            if (!atUB(r) || po.acts == acts) return;
            int j = -1;
            for (size_t q = 0; q < po.cActs.size(); ++q) if (po.cActs[q] == acts) { j = (int)q; break; }
            if (j >= 0 && po.pick >= 0) { if (po.cVal[po.pick] >= po.cVal[j] + ubTh2) put(po.acts, r, val + (po.cVal[po.pick] - po.cVal[j])); }
            else if (!std::isnan(val) && po.evalScore >= val + ubTh2) put(po.acts, r, po.evalScore);
            return;
        }
        if (frozen(po.acts, r, po.evalScore)) return;
        if (policy == 0) { if (selEval || !scoreBetter(best, r)) put(po.acts, r, po.evalScore); return; }
        if (po.acts == acts) return;
        if (!best.valid) { put(po.acts, r, po.evalScore); return; }
        // compare on the same footing: both rollout candidates -> today + rollout days; else today's planner value
        int j = -1;
        for (size_t q = 0; q < po.cActs.size(); ++q) if (po.cActs[q] == acts) { j = (int)q; break; }
        if (j >= 0 && po.pick >= 0) { if (worth(r, po.cVal[po.pick], po.cVal[j], NAN)) put(po.acts, r, po.evalScore); }
        else if (worth(r, po.evalScore, val, policy >= 2 ? bestSeen : NAN)) put(po.acts, r, po.evalScore);
    }
};

struct MatchOut { Score score; vector<int> dayBrands, dayServ; bool allValid = true; };

// P27 telemetry: patrols at dusk that are short of fuel for the next day (fuel < min(F, next steps x fuelPerStep)), not on a
// refueler's cell, and reach no refueler with the fuel they have (fuel cost by departure terrain). 0 on the last day.
static int countStranded(const Board& B, const vector<Agent>& end, int nextSteps, double fuelPerStep) {
    if (nextSteps <= 0) return 0;
    vector<int> refPos;
    for (auto& a : end) if (a.kind != PATROL) refPos.push_back(a.pos);
    if (refPos.empty()) return 0;
    const double need = std::min<double>(B.fuelLimit, nextSteps * fuelPerStep);
    vector<char> isRef(B.N, 0);
    for (int p : refPos) isRef[p] = 1;
    vector<int> dist(B.N);
    int cnt = 0;
    for (auto& a : end) {
        if (a.kind != PATROL || isRef[a.pos] || a.fuel >= need) continue;
        std::fill(dist.begin(), dist.end(), INT_MAX);
        typedef std::pair<int, int> QE;
        std::priority_queue<QE, vector<QE>, std::greater<QE>> pq;
        dist[a.pos] = 0; pq.push({0, a.pos});
        bool reach = false;
        while (!pq.empty() && !reach) {
            auto [d, p] = pq.top(); pq.pop();
            if (d != dist[p]) continue;
            if (isRef[p]) { reach = true; break; }
            int w = Board::fuelCost(B.cell[p]);
            if (d + w > a.fuel) continue;
            for (int q : B.nb[p]) if (q >= 0 && d + w < dist[q]) { dist[q] = d + w; pq.push({dist[q], q}); }
        }
        if (!reach) ++cnt;
    }
    return cnt;
}

static MatchOut runMatch(const Board& B, const vector<int>& types, double dayTime, int threads, const Params& P,
                         int seed, bool verbose) {
    MatchOut mo;
    int n = types.size();
    vector<Agent> ag(n);
    for (int i = 0; i < n; ++i) ag[i] = {types[i], B.startPos[i], types[i] == PATROL ? B.fuelLimit : 0};
    History h; h.matchBrands.assign(B.nBrands, 0);
    vector<int> cnt1(B.N, 0), cnt2(B.N, 0);
    CellPlan warm;
    int riskFlag = 0, sOk = INT_MAX;
    int nd = B.daySteps.size();
    if (getenv("ALPHA_DAYS")) nd = std::min(nd, atoi(getenv("ALPHA_DAYS")));
    for (int d = 0; d < nd; ++d) {
        DayProblem pr;
        pr.B = &B; pr.day = d; pr.agents = ag; pr.hist = h;
        pr.own1 = cnt1; pr.own2 = cnt2;
        pr.risk = riskFlag; pr.sOk = sOk;
        pr.road.assign(B.N, 0);
        for (int c = 0; c < B.N; ++c) if (B.cell[c] == ROAD)
            pr.road[c] = B.roadStatusFromTraffic((double)(cnt1[c] + cnt2[c]) / B.players);
        double t0 = nowSec();
        if (getenv("ALPHA_DUMP") && !g_cfgText.empty()) {
            // write this day's arena input (players as in the config, no others) for offline day experiments
            std::ostringstream o;
            o << "{\"config\":" << g_cfgText << ",\"day\":{\"day\":" << d << ",\"agents\":[";
            for (int i = 0; i < n; ++i) o << (i ? "," : "") << "{\"kind\":" << ag[i].kind << ",\"pos\":" << ag[i].pos << ",\"fuel\":" << ag[i].fuel << "}";
            o << "],\"traffics\":[";
            bool first = true;
            for (int c = 0; c < B.N; ++c) if (B.cell[c] == ROAD) { o << (first ? "" : ",") << "{\"pos\":" << c << ",\"status\":" << (int)pr.road[c] << "}"; first = false; }
            o << "]},\"history\":{\"match_brands\":[";
            first = true;
            for (int b = 0; b < (int)h.matchBrands.size(); ++b) if (h.matchBrands[b]) { o << (first ? "" : ",") << b; first = false; }
            o << "],\"daily_sum\":" << h.dailySum << ",\"servings\":" << h.servings << "},\"others\":[]}";
            writeAtomic(string(getenv("ALPHA_DUMP")) + "/day" + std::to_string(d) + ".json", o.str());
            std::ostringstream rd;
            rd << "day " << d - 1 << " " << B.N << "\n";
            for (int c = 0; c < B.N; ++c) rd << c << " " << cnt1[c] << " " << cnt2[c] << "\n";
            writeAtomic(string(getenv("ALPHA_DUMP")) + "/road" + std::to_string(d) + ".txt", rd.str());
        }
        DayInput D; D.day = d; D.steps = B.daySteps[d]; D.agents = ag; D.road = pr.road;
        std::unique_ptr<AnswerDisk> disk;
        std::function<void(const vector<vector<int>>&, bool, double)> telHook = nullptr;
        if (P.subPolicy >= 1 || P.ubFreeze || P.diskTel) {  // P19: the executed plan is the last one the submission policy would have written
            disk.reset(new AnswerDisk(B, D, h, P, string(), t0));
            AnswerDisk* dp = disk.get();
            telHook = [dp](const vector<vector<int>>& a, bool f, double v) { dp->offer(a, f, v); };
        } else if (g_stats && verbose) telHook = [](const vector<vector<int>>&, bool, double) {};  // telemetry only (no-op)
        std::function<bool(vector<vector<int>>&, double&)> peek = nullptr;
        if (disk) { AnswerDisk* dp = disk.get(); peek = [dp](vector<vector<int>>& a, double& v) { return dp->peek(a, v); }; }
        PlanOut po = planDay(pr, t0 + dayTime, threads, P, seed * 7919 + d, telHook, P.warm ? &warm : nullptr, peek);
        if (disk) { disk->final(po, P.selEval); po.acts = disk->acts; }
        warm = po.next;
        if (po.deficit) riskFlag = 1;
        if (d >= 1 && po.res.valid && po.res.dayBrands >= (int)B.brandIds.size()) sOk = std::min(sOk, B.daySteps[d]);
        double el = nowSec() - t0;
        if (!po.res.valid) { mo.allValid = false; if (verbose) std::fprintf(stderr, "day %d INVALID\n", d); }
        DayResult r = simulateDay(B, D, po.acts, h);
        if (!r.valid) { mo.allValid = false; vector<vector<int>> w(n, vector<int>{-D.steps}); r = simulateDay(B, D, w, h); }
        if (g_stats && verbose) {
            int fmin = INT_MAX; long fsum = 0;
            for (auto& x : r.endAgents) if (x.kind == PATROL) { fmin = std::min(fmin, x.fuel); fsum += x.fuel; }
            statsWrite("{\"mode\":\"match_day\",\"day\":" + std::to_string(d) + ",\"S\":" + std::to_string(D.steps) +
                       ",\"dayTime\":" + jnum(dayTime) + ",\"brands\":" + std::to_string(r.dayBrands) + ",\"serv\":" +
                       std::to_string(r.dayServings) + ",\"newBrands\":" + std::to_string(r.newMatchBrands) +
                       ",\"valid\":" + std::to_string((int)r.valid) + ",\"iters\":" + std::to_string(po.iters) +
                       ",\"predB1\":" + std::to_string(po.predB1) + ",\"predS1\":" + std::to_string(po.predS1) +
                       ",\"deficit\":" + std::to_string((int)po.deficit) + ",\"endFuelMin\":" + (fmin == INT_MAX ? string("null") : std::to_string(fmin)) +
                       ",\"endFuelSum\":" + std::to_string(fsum) +
                       ",\"strand\":" + std::to_string(countStranded(B, r.endAgents, d + 1 < (int)B.daySteps.size() ? B.daySteps[d + 1] : 0, P.fuelPerStep)) +
                       (disk ? ",\"tLast\":" + jnum(disk->tLast) + ",\"nWrites\":" + std::to_string(disk->nWrites) +
                               ",\"ubB\":" + std::to_string(disk->ubB) + ",\"ubS\":" + std::to_string(disk->ubS) +
                               ",\"ubHit\":" + std::to_string((int)disk->atUB(disk->best)) + ",\"tHit\":" + jnum(disk->tHit) +
                               ",\"nPost\":" + std::to_string(disk->nPost) + ",\"gainPost\":" + jnum(disk->gainPost) +
                               ",\"post\":" + ("[" + disk->postTel + "]") : string("")) +
                       (po.tel.empty() ? string("") : "," + po.tel) + "}");
        }
        cnt2 = cnt1; cnt1 = r.roadCount;
        h = r.histAfter; ag = r.endAgents;
        mo.dayBrands.push_back(r.dayBrands); mo.dayServ.push_back(r.dayServings);
        if (verbose) {
            std::fprintf(stderr, "day %d steps %d: brands %d serv %d | match %d/%d sum %d serv %d | iters %ld %.2fs | fuel",
                         d, D.steps, r.dayBrands, r.dayServings, r.score.matchBrands, (int)B.brandIds.size(),
                         r.score.dailySum, r.score.servings, po.iters, el);
            for (auto& a : ag) if (a.kind == PATROL) std::fprintf(stderr, " %d", a.fuel);
            std::fprintf(stderr, " | pred1 %d/%d", po.predB1, po.predS1);
            { int nb = 0, nj = 0, rt = 0; for (int c = 0; c < B.N; ++c) { nb += pr.road[c] == 1; nj += pr.road[c] == 2; rt += r.roadCount[c]; }
              std::fprintf(stderr, " | road busy %d jam %d ticks %d", nb, nj, rt); }
            std::fprintf(stderr, " | waits");
            for (auto& ac : po.acts) { int w = 0; for (int x : ac) if (x < 0) w -= x; std::fprintf(stderr, " %d", w); }
            std::fprintf(stderr, "\n");
        }
        mo.score = r.score;
    }
    return mo;
}


// ---------------- offline multi-team league (shared road traffic) ----------------
struct TeamSpec { string kind = "alpha"; Params P; int nref = -1; double dt = -1; string name; };

static vector<TeamSpec> parseTeams(const string& s) {
    vector<TeamSpec> out;
    std::stringstream ss(s);
    string tok;
    while (std::getline(ss, tok, ';')) {
        if (tok.empty()) continue;
        TeamSpec t;
        t.name = tok;
        auto c = tok.find(':');
        t.kind = tok.substr(0, c);
        string rest = (c == string::npos) ? "" : tok.substr(c + 1);
        t.P = parseParams(rest);
        std::stringstream rs(rest);
        string kv;
        while (std::getline(rs, kv, ',')) {
            auto eq = kv.find('=');
            if (eq == string::npos) continue;
            if (kv.substr(0, eq) == "nref") t.nref = atoi(kv.substr(eq + 1).c_str());
            if (kv.substr(0, eq) == "dt") t.dt = atof(kv.substr(eq + 1).c_str());
        }
        out.push_back(t);
    }
    return out;
}

// jammer: park every agent on the busiest road cells (by last-day total counts) reachable today
static vector<vector<int>> jamPlan(const Board& B, const vector<Agent>& ag, const vector<int8_t>& road, int S,
                                   const vector<int>& lastCnt, Rng& rng) {
    int n = ag.size();
    vector<vector<int>> acts(n);
    vector<int> roads;
    for (int c = 0; c < B.N; ++c) if (B.cell[c] == ROAD) roads.push_back(c);
    std::sort(roads.begin(), roads.end(), [&](int x, int y) { return lastCnt[x] != lastCnt[y] ? lastCnt[x] > lastCnt[y] : x < y; });
    vector<char> taken(B.N, 0);
    for (int i = 0; i < n; ++i) {
        // dijkstra by time
        vector<int> dist(B.N, INT_MAX), par(B.N, -1);
        std::priority_queue<std::pair<int, int>, vector<std::pair<int, int>>, std::greater<>> pq;
        dist[ag[i].pos] = 0; pq.push({0, ag[i].pos});
        while (!pq.empty()) {
            auto [d, p] = pq.top(); pq.pop();
            if (d != dist[p]) continue;
            int st = Board::stepCost(B.cell[p], road[p]);
            for (int k = 0; k < 6; ++k) { int q = B.nb[p][k]; if (q >= 0 && d + st < dist[q]) { dist[q] = d + st; par[q] = p; pq.push({dist[q], q}); } }
        }
        int target = -1;
        int lim = std::min<int>(roads.size(), 40);
        for (int t = 0; t < lim; ++t) {
            int c = roads[(lastCnt[roads[0]] == 0) ? rng.nextInt(roads.size()) : t];
            if (taken[c] || dist[c] > S / 2) continue;
            int fuelNeed = 0;
            for (int x = c; x != ag[i].pos; x = par[x]) fuelNeed += Board::fuelCost(B.cell[par[x]]);
            if (ag[i].kind == PATROL && fuelNeed > ag[i].fuel) continue;
            target = c; break;
        }
        if (target < 0) { acts[i] = {-S}; continue; }
        taken[target] = 1;
        vector<int> cells;
        for (int x = target; x != ag[i].pos; x = par[x]) cells.push_back(x);
        cells.push_back(ag[i].pos);
        std::reverse(cells.begin(), cells.end());
        int t = 0;
        for (size_t k = 0; k + 1 < cells.size(); ++k) {
            for (int d = 0; d < 6; ++d) if (B.nb[cells[k]][d] == cells[k + 1]) { acts[i].push_back(d); break; }
            t += Board::stepCost(B.cell[cells[k]], road[cells[k]]);
        }
        if (t < S) acts[i].push_back(-(S - t));
    }
    return acts;
}

static int modeLeague(const Args& a) {
    js::Value cfg = withAgents(js::parseFile(a.config));
    Board B = Board::fromJson(cfg);
    vector<TeamSpec> teams = parseTeams(a.teamsSpec);
    int T = teams.size();
    B.players = T;
    int n = B.startPos.size();
    struct TS { vector<int> types; vector<Agent> ag; History h; CellPlan warm; bool allValid = true; double maxT = 0; vector<int> o1, o2; int risk = 0; int sOk = INT_MAX; };
    vector<TS> st(T);
    for (int k = 0; k < T; ++k) {
        auto& t = st[k];
        if (teams[k].kind == "jam") { t.types.assign(n, 1); t.types[0] = 0; }
        else t.types = heuristicTypes(B, teams[k].nref >= 0 ? teams[k].nref : defaultRefCount(B));
        t.ag.resize(n);
        for (int i = 0; i < n; ++i) t.ag[i] = {t.types[i], B.startPos[i], t.types[i] == PATROL ? B.fuelLimit : 0};
        t.h.matchBrands.assign(B.nBrands, 0);
    }
    vector<int> cnt1(B.N, 0), cnt2(B.N, 0);
    Rng rng(a.seed);
    for (int d = 0; d < (int)B.daySteps.size(); ++d) {
        int S = B.daySteps[d];
        vector<int8_t> road(B.N, 0);
        int nBusy = 0, nJam = 0;
        for (int c = 0; c < B.N; ++c) if (B.cell[c] == ROAD) {
            road[c] = B.roadStatusFromTraffic((double)(cnt1[c] + cnt2[c]) / B.players);
            nBusy += road[c] == 1; nJam += road[c] == 2;
        }
        vector<int> newCnt(B.N, 0);
        for (int k = 0; k < T; ++k) {
            auto& t = st[k];
            DayInput D; D.day = d; D.steps = S; D.agents = t.ag; D.road = road;
            vector<vector<int>> acts;
            double t0 = nowSec();
            if (teams[k].kind == "alpha") {
                DayProblem pr; pr.B = &B; pr.day = d; pr.agents = t.ag; pr.road = road; pr.hist = t.h;
                pr.own1 = t.o1; pr.own2 = t.o2; pr.risk = t.risk; pr.sOk = t.sOk;
                double dt = teams[k].dt > 0 ? teams[k].dt : a.dayTime;
                PlanOut po = planDay(pr, nowSec() + dt, a.threads, teams[k].P, a.seed * 131 + d * 17 + k, nullptr,
                                     teams[k].P.warm ? &t.warm : nullptr);
                t.warm = po.next;
                if (po.deficit) t.risk = 1;
                if (d >= 1 && po.res.valid && po.res.dayBrands >= (int)B.brandIds.size()) t.sOk = std::min(t.sOk, S);
                acts = po.acts;
            } else if (teams[k].kind == "jam") {
                acts = jamPlan(B, t.ag, road, S, cnt1, rng);
            } else {
                acts.assign(n, vector<int>{-S});
            }
            t.maxT = std::max(t.maxT, nowSec() - t0);
            DayResult r = simulateDay(B, D, acts, t.h);
            if (!r.valid) { t.allValid = false; r = simulateDay(B, D, vector<vector<int>>(n, vector<int>{-S}), t.h); }
            for (int c = 0; c < B.N; ++c) newCnt[c] += r.roadCount[c];
            t.o2 = t.o1; t.o1 = r.roadCount;
            t.h = r.histAfter; t.ag = r.endAgents;
        }
        cnt2 = cnt1; cnt1 = newCnt;
        if (a.verbose) {
            std::fprintf(stderr, "day %d S=%d busy %d jam %d |", d, S, nBusy, nJam);
            for (int k = 0; k < T; ++k) {
                int mb = 0; for (char c : st[k].h.matchBrands) mb += c;
                std::fprintf(stderr, " %d/%d/%d", mb, st[k].h.dailySum, st[k].h.servings);
            }
            std::fprintf(stderr, "\n");
        }
    }
    vector<int> order(T);
    std::iota(order.begin(), order.end(), 0);
    auto sc = [&](int k) { Score s; for (char c : st[k].h.matchBrands) s.matchBrands += c; s.dailySum = st[k].h.dailySum; s.servings = st[k].h.servings; return s; };
    std::stable_sort(order.begin(), order.end(), [&](int x, int y) { return sc(y) < sc(x); });
    for (int rk = 0; rk < T; ++rk) {
        int k = order[rk];
        Score s = sc(k);
        std::printf("LEAGUE rank %d team %d %s brands %d daily %d serv %d valid %d\n", rk + 1, k, teams[k].name.c_str(),
                    s.matchBrands, s.dailySum, s.servings, (int)st[k].allValid);
    }
    return 0;
}

// ---------------- modes ----------------
static string typesJson(const vector<int>& t) {
    string s = "{\"types\":[";
    for (size_t i = 0; i < t.size(); ++i) { if (i) s += ","; s += std::to_string(t[i]); }
    return s + "]}";
}

// ---- refueler selection v2 (P.selMode == 1) ----
// Candidates = (refueler COUNT R = 0..Rmax) x (position generator: 0 central = most central starts, 1 k-median =
// starts that together minimise the spot distance, i.e. spread over spot clusters). Round 1 screens every candidate
// with one quick simulated match. Round 2 re-simulates the kept ones (best variant of the two best counts, plus the
// other variant of the best count or the third count) with several seeds at one common per-day budget, and picks by
// epsilon-lexicographic comparison (TC1, then TC2, then TC3) of a per-candidate statistic. Default statistic: mean
// of the better half of the replicates. Quick simulations of a hard configuration (few refuelers) are noisy and
// skewed down by occasional bad days that the full-time solver repairs (y07 20/11: R1 TC2 304..317 at 0.7 s/day,
// R2 307..313; at 4 s/day R1 320 > R2 316), so the better half estimates what the real search reaches.
static vector<int> heuristicTypesKMed(const Board& B, int nRef) {
    int n = B.startPos.size();
    vector<int> types(n, 0);
    if (nRef <= 0 || n < 2) return types;
    vector<vector<int>> dist(n);
    for (int i = 0; i < n; ++i) {
        vector<int> d(B.N, INT_MAX);
        std::deque<int> q; d[B.startPos[i]] = 0; q.push_back(B.startPos[i]);
        while (!q.empty()) { int p = q.front(); q.pop_front(); for (int k = 0; k < 6; ++k) { int r = B.nb[p][k]; if (r >= 0 && d[r] == INT_MAX) { d[r] = d[p] + 1; q.push_back(r); } } }
        for (auto& s : B.spots) dist[i].push_back(d[s.pos] == INT_MAX ? 1000 : d[s.pos]);
    }
    vector<int> cur(B.spots.size(), 1 << 20);
    for (int k = 0; k < nRef && k < n - 1; ++k) {
        long bestSum = LONG_MAX; int bi = -1;
        for (int i = 0; i < n; ++i) {
            if (types[i]) continue;
            long sum = 0;
            for (size_t s = 0; s < cur.size(); ++s) sum += std::min(cur[s], dist[i][s]);
            if (sum < bestSum) { bestSum = sum; bi = i; }
        }
        if (bi < 0) break;
        types[bi] = 1;
        for (size_t s = 0; s < cur.size(); ++s) cur[s] = std::min(cur[s], dist[bi][s]);
    }
    return types;
}

// added to the seeds of the selection's quick simulations. 0 in production (select mode); match mode (experiments) sets
// it from --seed, so runs with different seeds sample the selection's randomness instead of all sharing seed 1.
static int g_selSalt = 0;

static vector<int> selectTypesV2(const Board& B, const Params& P, int threads, double tEnd,
                                 std::function<void(const vector<int>&)> emit) {
    int n = B.startPos.size();
    int r0 = defaultRefCount(B);
    vector<int> best = heuristicTypes(B, r0);
    emit(best);
    if (n < 2 || getenv("ALPHA_NOSIM")) return best;
    threads = std::max(1, threads);
    int D = B.daySteps.size();
    int rMax = P.selRmax >= 0 ? std::min(P.selRmax, n - 1) : std::min(n - 1, std::max(2, (n + 1) / 2));
    // var: 0 central, 1 k-median, 2 best singles combined, 10+i agent i as the single refueler
    struct Cand { int R, var; vector<int> types; };
    vector<Cand> cands;
    auto addCand = [&](int r, int var, const vector<int>& t) {
        for (auto& c : cands) if (c.types == t) return;
        cands.push_back({r, var, t});
    };
    addCand(0, 0, vector<int>(n, 0));
    if (P.selPos) {
        for (int i = 0; i < n; ++i) { vector<int> t(n, 0); t[i] = 1; addCand(1, 10 + i, t); }
    } else addCand(1, 0, heuristicTypes(B, 1));
    struct Job { int c, seed; };
    auto runJobs = [&](const vector<Job>& jobs, double until, double& dtOut) -> vector<Score> {
        vector<Score> res(jobs.size());
        int waves = (jobs.size() + threads - 1) / threads;
        double dt = (until - nowSec()) / std::max(1, waves * D) * 0.8;
        dtOut = dt;
        if (dt < 0.015) return {};
        dt = std::min(dt, 1.0);
        dtOut = dt;
        std::atomic<int> next(0);
        auto work = [&]() {
            for (int j; (j = next++) < (int)jobs.size();) {
                Params Ps = P;
                Ps.roll = 0; Ps.portfolio = 0; if (!Ps.rrRoll) Ps.rrMv = 0; Ps.subPolicy = 0; Ps.ubFreeze = 0; Ps.diskTel = 0;  // quick simulations: plain single-thread search (no submission policy)
                res[j] = runMatch(B, cands[jobs[j].c].types, dt, 1, Ps, jobs[j].seed + g_selSalt, false).score;
            }
        };
        vector<std::thread> th;
        for (int t = 1; t < std::min<int>(threads, jobs.size()); ++t) th.emplace_back(work);
        work();
        for (auto& t : th) t.join();
        return res;
    };
    auto scs = [](const Score& s) { return std::to_string(s.matchBrands) + "," + std::to_string(s.dailySum) + "," + std::to_string(s.servings); };
    // round 1a: screen no refueler and every single refueler position once; round 1b: R >= 2 with central,
    // k-median and best-singles-combined positions (the singles ranking comes from round 1a)
    double now0 = nowSec(), dt1 = 0, dt1b = 0, dt2 = 0;
    double scr = std::min(0.9, std::max(0.05, P.selScreen));
    vector<Job> j1;
    for (int c = 0; c < (int)cands.size(); ++c) j1.push_back({c, 1});
    vector<Score> s1 = runJobs(j1, now0 + (tEnd - now0) * scr * std::min(0.95, std::max(0.05, P.selSplit)), dt1);
    if (s1.empty()) return best;
    size_t n1a = cands.size();
    vector<int> singles;
    for (int c = 0; c < (int)n1a; ++c) if (cands[c].R == 1) singles.push_back(c);
    std::stable_sort(singles.begin(), singles.end(), [&](int a, int b) { return s1[b] < s1[a]; });
    for (int r = 2; r <= rMax; ++r) {
        addCand(r, 0, heuristicTypes(B, r));
        if (P.selPos) {
            addCand(r, 1, heuristicTypesKMed(B, r));
            if ((int)singles.size() >= r) {
                vector<int> t(n, 0);
                for (int k = 0; k < r; ++k) t = [&] { vector<int> u = t; for (int q = 0; q < n; ++q) if (cands[singles[k]].types[q]) u[q] = 1; return u; }();
                addCand(r, 2, t);
            }
        }
    }
    if (cands.size() > n1a) {
        vector<Job> j1b;
        for (int c = (int)n1a; c < (int)cands.size(); ++c) j1b.push_back({c, 1});
        vector<Score> s1b = runJobs(j1b, now0 + (tEnd - now0) * scr, dt1b);
        if (s1b.empty()) cands.resize(n1a);
        else s1.insert(s1.end(), s1b.begin(), s1b.end());
    }
    // kept: best variant of the best count, best variant of the 2nd count, then the other variant of the best count
    // if any, else the best variant of the 3rd count (up to selKeep)
    vector<int> bestOfR(rMax + 1, -1);
    for (int c = 0; c < (int)cands.size(); ++c) {
        int& b = bestOfR[cands[c].R];
        if (b < 0 || s1[b] < s1[c]) b = c;
    }
    vector<int> rOrd;
    for (int r = 0; r <= rMax; ++r) if (bestOfR[r] >= 0) rOrd.push_back(r);
    std::stable_sort(rOrd.begin(), rOrd.end(), [&](int a, int b) { return s1[bestOfR[b]] < s1[bestOfR[a]]; });
    // prior = the central heuristic positions of a count: the default when candidates are tied within noise
    auto isPrior = [&](int c) { return cands[c].types == heuristicTypes(B, cands[c].R); };
    int pri = -1;
    for (int c = 0; c < (int)cands.size(); ++c) if (cands[c].R == r0 && isPrior(c)) pri = c;
    vector<int> kept;
    int keepN = std::max(1, P.selKeep);
    if (P.selRule == 1 && pri >= 0) {
        // the incumbent (prior of the default count) is always replicated, then the best variant of each count
        kept.push_back(pri);
        for (int r : rOrd)
            if ((int)kept.size() < std::max(2, keepN) && std::find(kept.begin(), kept.end(), bestOfR[r]) == kept.end())
                kept.push_back(bestOfR[r]);
    } else {
    kept.push_back(bestOfR[rOrd[0]]);
    if (rOrd.size() > 1 && (int)kept.size() < keepN) kept.push_back(bestOfR[rOrd[1]]);
    {   // third slot: the prior variant of the best count if not kept yet, else its second-best variant
        int sb = -1;
        for (int c = 0; c < (int)cands.size(); ++c)
            if (cands[c].R == rOrd[0] && c != kept[0] && isPrior(c)) sb = c;
        if (sb < 0)
            for (int c = 0; c < (int)cands.size(); ++c)
                if (cands[c].R == rOrd[0] && c != kept[0] && (sb < 0 || s1[sb] < s1[c])) sb = c;
        if (sb >= 0 && (int)kept.size() < keepN) kept.push_back(sb);
    }
    for (size_t k = 2; k < rOrd.size() && (int)kept.size() < keepN; ++k) kept.push_back(bestOfR[rOrd[k]]);
    }
    best = cands[kept[0]].types;
    emit(best);
    // round 2: replicate the kept candidates with other seeds, filling whole waves of threads
    int nk = kept.size();
    int reps = 0;
    vector<std::array<double, 3>> stat(nk), mean(nk);
    vector<double> sd2(nk, 0), sd3(nk, 0), se2(nk, 0), se3(nk, 0);
    vector<Score> s2;
    if (nk > 1) {
        // longer simulations beat more replicates (short ones are biased against hard configurations): keep the
        // per-day budget >= selMinDt by dropping replicates (down to 2), then the last kept candidate (down to 2)
        int k = std::max(1, P.selK);
        int wavesMax = std::max(1, (int)((tEnd - nowSec()) * 0.8 / (std::max(0.01, P.selMinDt) * D)));
        auto wv = [&](int a, int b) { return (a * b + threads - 1) / threads; };
        while (wv(nk, k) > wavesMax && k > 2) --k;
        while (wv(nk, k) > wavesMax && nk > 2) { --nk; kept.pop_back(); }
        int waves = wv(nk, k);
        reps = std::max(k, waves * threads / nk);
        vector<Job> j2;
        for (int r = 0; r < reps; ++r)
            for (int i = 0; i < nk; ++i) j2.push_back({kept[i], 101 + r});
        s2 = runJobs(j2, tEnd, dt2);
        if (s2.empty()) reps = 0;
    }
    stat.resize(nk); mean.resize(nk); sd2.resize(nk); sd3.resize(nk); se2.resize(nk); se3.resize(nk);
    for (int i = 0; i < nk; ++i) {
        vector<std::array<double, 3>> v;
        if (reps > 0) { for (int r = 0; r < reps; ++r) { const Score& s = s2[(size_t)r * nk + i]; v.push_back({(double)s.matchBrands, (double)s.dailySum, (double)s.servings}); } }
        else { const Score& s = s1[kept[i]]; v.push_back({(double)s.matchBrands, (double)s.dailySum, (double)s.servings}); }
        int top = P.selStat == 1 ? std::max<int>(1, (v.size() + 1) / 2) : P.selStat == 2 ? 1 : (int)v.size();
        for (int m = 0; m < 3; ++m) {
            vector<double> x;
            for (auto& a : v) x.push_back(a[m]);
            std::sort(x.rbegin(), x.rend());
            double sAll = 0, sTop = 0;
            for (size_t q = 0; q < x.size(); ++q) { sAll += x[q]; if ((int)q < top) sTop += x[q]; }
            mean[i][m] = sAll / x.size(); stat[i][m] = sTop / top;
        }
        for (auto& a : v) { sd2[i] += (a[1] - mean[i][1]) * (a[1] - mean[i][1]); sd3[i] += (a[2] - mean[i][2]) * (a[2] - mean[i][2]); }
        sd2[i] = std::sqrt(sd2[i] / v.size()); sd3[i] = std::sqrt(sd3[i] / v.size());
        if (v.size() > 1) {  // standard error of the mean from the sample variance
            se2[i] = std::sqrt(sd2[i] * sd2[i] * v.size() / (v.size() - 1) / v.size());
            se3[i] = std::sqrt(sd3[i] * sd3[i] * v.size() / (v.size() - 1) / v.size());
        }
    }
    int bi = 0;
    if (P.selRule == 1 && pri >= 0) {
        // kept[0] is the prior. A candidate replaces the incumbent only if it is better beyond the replicate noise:
        // TC1 higher; or TC2 higher by > max(selEps2, z*SE); or TC2 higher by >= the gate (selGate2, or 0 at the bound) and TC3 higher by
        // > max(selEps3 * TC3, z*SE). Among the candidates that beat the incumbent the best statistic is taken, repeated
        // until none beats it (each step raises the statistic lexicographically, so it ends).
        auto beats = [&](int c, int p) {
            if (stat[c][0] < stat[p][0] - P.selEps1) return false;
            if (stat[c][0] > stat[p][0] + P.selEps1) return true;
            double d2 = stat[c][1] - stat[p][1], s2 = std::max(P.selEps2, P.selZ * std::hypot(se2[c], se2[p]));
            if (d2 > s2) return true;
            double d3 = stat[c][2] - stat[p][2];
            double s3 = std::max(P.selEps3 * std::max(1.0, stat[p][2]), P.selZ * std::hypot(se3[c], se3[p]));
            double gate = std::min(P.selGate2, stat[p][0] * D - stat[p][1]);
            return d2 >= gate - 1e-9 && d3 > s3;
        };
        for (int it = 0; it < nk; ++it) {
            int nb = -1;
            for (int i = 0; i < nk; ++i)
                if (i != bi && beats(i, bi) && (nb < 0 || stat[nb] < stat[i])) nb = i;
            if (nb < 0) break;
            bi = nb;
        }
    } else {
    // epsilon-lexicographic on the statistic: within eps of the best TC1, then of the best TC2, then max TC3
    vector<int> cand(nk);
    std::iota(cand.begin(), cand.end(), 0);
    auto filt = [&](int m, double eps) {
        double bm = -1e18;
        for (int i : cand) bm = std::max(bm, stat[i][m]);
        vector<int> keep;
        for (int i : cand) if (stat[i][m] >= bm - eps) keep.push_back(i);
        cand = keep;
    };
    filt(0, P.selEps1);
    filt(1, P.selEps2);
    // TC3 within selEps3 (relative) of the best is a tie: prefer the prior (central positions) of the default count,
    // then any prior, then the higher TC3 (as the legacy rule kept its incumbent unless clearly beaten)
    double b3 = -1e18;
    for (int i : cand) b3 = std::max(b3, stat[i][2]);
    vector<int> tie;
    for (int i : cand) if (stat[i][2] >= b3 * (1.0 - std::max(0.0, P.selEps3))) tie.push_back(i);
    auto rank = [&](int i) { bool pr = isPrior(kept[i]); return pr ? (cands[kept[i]].R == r0 ? 0 : 1) : 2; };
    bi = tie[0];
    for (int i : tie)
        if (rank(i) < rank(bi) || (rank(i) == rank(bi) && stat[i][2] > stat[bi][2])) bi = i;
    }
    best = cands[kept[bi]].types;
    emit(best);
    if (g_stats) {
        string scr = "[", mn = "[", ch = "[";
        for (int c = 0; c < (int)cands.size(); ++c)
            scr += string(c ? "," : "") + "[" + std::to_string(cands[c].R) + "," + std::to_string(cands[c].var) + "," + scs(s1[c]) + "]";
        for (int i = 0; i < nk; ++i)
            mn += string(i ? "," : "") + "[" + std::to_string(cands[kept[i]].R) + "," + std::to_string(cands[kept[i]].var) + "," +
                  jnum(stat[i][0]) + "," + jnum(stat[i][1]) + "," + jnum(stat[i][2]) + "," + jnum(sd2[i]) + "," + jnum(sd3[i]) + "," +
                  jnum(mean[i][1]) + "," + jnum(mean[i][2]) + "]";
        for (size_t i = 0; i < best.size(); ++i) ch += (i ? "," : "") + std::to_string(best[i]);
        statsWrite("{\"mode\":\"select\",\"v\":2,\"n\":" + std::to_string(n) + ",\"r0\":" + std::to_string(r0) + ",\"stat\":" + std::to_string(P.selStat) +
                   ",\"screen\":" + scr + "],\"dt1\":" + jnum(dt1) + ",\"dt1b\":" + jnum(dt1b) + ",\"reps\":" + std::to_string(reps) + ",\"dt2\":" + jnum(dt2) +
                   ",\"mean\":" + mn + "],\"chosenR\":" + std::to_string(cands[kept[bi]].R) + ",\"chosenVar\":" + std::to_string(cands[kept[bi]].var) +
                   ",\"chosen\":" + ch + "],\"rule\":" + std::to_string(P.selRule) + ",\"priorVar\":" + std::to_string(pri >= 0 ? cands[pri].var : -1) + ",\"t\":" + jnum(nowSec() - g_t0) + "}");
    }
    return best;
}

// ---------------- selMode 2 (29/11): estimate the refueler count x from the map, then x vs x+1 by simulation ----------------
// Fuel balance: a patrol burns fuelPerStep per tick, so it needs fuelPerStep * S / F refills per day of S ticks; a refueler
// meets about S / tau patrols per day, tau = ticks between two meetings ~ distance between neighbouring patrol work areas
// (greedy k-median of the spots into n-1 areas, nearest other median, times the mean ticks per cell). Balance
// R * S / tau = (n - R) * fuelPerStep * S / F gives r* = n a / (1 + a), a = fuelPerStep * tau / F (independent of S).
// x = floor(r*); x >= 1 when one tank cannot last the match (fuelPerStep * sum of day steps > F).
struct SelXEst { double rstar = 0, a = 0, tauCells = 0, tickPerCell = 2; int x = 0, need = 0; };
static SelXEst selXEstimate(const Board& B, const Params& P) {
    SelXEst e;
    int n = B.startPos.size(), ns = B.spots.size();
    auto bfs = [&](int src) {
        vector<int> d(B.N, INT_MAX);
        std::deque<int> q; d[src] = 0; q.push_back(src);
        while (!q.empty()) { int p = q.front(); q.pop_front(); for (int k = 0; k < 6; ++k) { int r = B.nb[p][k]; if (r >= 0 && d[r] == INT_MAX) { d[r] = d[p] + 1; q.push_back(r); } } }
        return d;
    };
    long tick = 0, cnt = 0;
    for (int p = 0; p < B.N; ++p) if (B.cell[p] != POND) { tick += Board::stepCost(B.cell[p], 0); ++cnt; }
    e.tickPerCell = cnt ? (double)tick / cnt : 2.0;
    long sumSteps = 0;
    for (int s : B.daySteps) sumSteps += s;
    e.need = P.fuelPerStep * sumSteps > B.fuelLimit ? 1 : 0;
    int k = std::max(1, std::min(n - 1, ns));
    if (ns >= 2) {
        vector<vector<int>> dist(ns);
        for (int i = 0; i < ns; ++i) {
            vector<int> d = bfs(B.spots[i].pos);
            for (int j = 0; j < ns; ++j) dist[i].push_back(d[B.spots[j].pos] == INT_MAX ? 1000 : d[B.spots[j].pos]);
        }
        vector<int> med, cur(ns, 1 << 20);
        for (int m = 0; m < k; ++m) {
            long bs = LONG_MAX; int bi = -1;
            for (int i = 0; i < ns; ++i) {
                if (std::find(med.begin(), med.end(), i) != med.end()) continue;
                long s = 0;
                for (int j = 0; j < ns; ++j) s += std::min(cur[j], dist[i][j]);
                if (s < bs) { bs = s; bi = i; }
            }
            if (bi < 0) break;
            med.push_back(bi);
            for (int j = 0; j < ns; ++j) cur[j] = std::min(cur[j], dist[bi][j]);
        }
        double tsum = 0; int tn = 0;
        if (med.size() >= 2) {
            for (int i : med) {
                int nn = INT_MAX;
                for (int j : med) if (j != i && dist[i][j] < 1000) nn = std::min(nn, dist[i][j]);
                if (nn < INT_MAX) { tsum += nn; ++tn; }
            }
        } else {  // one patrol: the refueler follows it around its area
            for (int j = 0; j < ns; ++j) if (dist[med[0]][j] < 1000) { tsum += dist[med[0]][j]; ++tn; }
        }
        e.tauCells = tn ? tsum / tn : 0;
    }
    e.a = P.selXa * P.fuelPerStep * e.tauCells * e.tickPerCell / std::max(1, B.fuelLimit);
    e.rstar = n * e.a / (1.0 + e.a);
    e.x = std::max(e.need, (int)std::floor(e.rstar + 1e-9));
    e.x = std::max(0, std::min(e.x, n - 2));
    return e;
}

static vector<int> selectTypesX(const Board& B, const Params& P, int threads, double tEnd,
                                std::function<void(const vector<int>&)> emit) {
    int n = B.startPos.size();
    int D = B.daySteps.size();
    SelXEst e = selXEstimate(B, P);
    int cx[2] = {e.x, e.x + 1};
    // default count: 1 (measured best on practice maps) when it is one of the two, else the one nearer r*
    int def = (cx[0] <= 1 && 1 <= cx[1]) ? (cx[0] == 1 ? 0 : 1) : (e.rstar - cx[0] < 0.5 ? 0 : 1);
    auto central = [&](int c) { return c == 0 ? vector<int>(n, 0) : heuristicTypes(B, c); };
    vector<int> best = central(cx[def]);
    emit(best);
    if (getenv("ALPHA_DEBUG"))
        std::fprintf(stderr, "selX estimate: r*=%.2f a=%.3f tau=%.1f cells x %.2f ticks, need=%d, counts %d/%d default %d\n",
                     e.rstar, e.a, e.tauCells, e.tickPerCell, e.need, cx[0], cx[1], cx[def]);
    threads = std::max(1, threads);
    if (n < 2 || getenv("ALPHA_NOSIM")) return best;
    // candidates: central and k-median positions of each count (var 0 / 1)
    struct Cand { int ci, var; vector<int> types; };
    vector<Cand> cands;
    for (int ci = 0; ci < 2; ++ci) {
        vector<vector<int>> ts = {central(cx[ci])};
        if (cx[ci] > 0) ts.push_back(heuristicTypesKMed(B, cx[ci]));
        for (int v = 0; v < (int)ts.size(); ++v) {
            bool dup = false;
            for (auto& c : cands) dup |= c.types == ts[v];
            if (!dup) cands.push_back({ci, v, ts[v]});
        }
    }
    struct Job { int c, seed; };
    int simTh = std::max(1, std::min(threads, P.selXth));  // threads per quick simulation
    int workers = std::max(1, threads / simTh);
    auto runJobs = [&](const vector<Job>& jobs, double until, double& dtOut) -> vector<Score> {
        int waves = (jobs.size() + workers - 1) / workers;
        double dt = (until - nowSec()) / std::max(1, waves * D) * 0.8;
        dtOut = dt;
        if (dt < 0.015) return {};
        dt = std::min(dt, P.selDtMax);
        dtOut = dt;
        vector<Score> res(jobs.size());
        std::atomic<int> next(0);
        auto work = [&]() {
            for (int j; (j = next++) < (int)jobs.size();) {
                Params Ps = P;
                Ps.roll = 0; Ps.portfolio = 0; if (!Ps.rrRoll) Ps.rrMv = 0; Ps.subPolicy = 0; Ps.ubFreeze = 0; Ps.diskTel = 0;
                res[j] = runMatch(B, cands[jobs[j].c].types, dt, simTh, Ps, jobs[j].seed + g_selSalt, false).score;
            }
        };
        vector<std::thread> th;
        for (int t = 1; t < std::min<int>(workers, jobs.size()); ++t) th.emplace_back(work);
        work();
        for (auto& t : th) t.join();
        return res;
    };
    using M3 = std::array<double, 3>;
    auto meanOf = [](const vector<Score>& v) {
        M3 m = {0, 0, 0};
        for (auto& s : v) { m[0] += s.matchBrands; m[1] += s.dailySum; m[2] += s.servings; }
        for (auto& x : m) x /= std::max<size_t>(1, v.size());
        return m;
    };
    // round 1: every candidate with the same seeds (paired), one wave
    double now0 = nowSec(), dt1 = 0, dt2 = 0;
    int nc = cands.size();
    int s1n = std::max(2, workers / std::max(1, nc));
    vector<Job> j1;
    for (int s = 0; s < s1n; ++s) for (int c = 0; c < nc; ++c) j1.push_back({c, 1 + s});
    vector<Score> r1 = runJobs(j1, now0 + (tEnd - now0) * std::min(0.9, std::max(0.1, P.selXr1)), dt1);
    if (r1.empty()) return best;
    vector<M3> m1(nc);
    for (int c = 0; c < nc; ++c) {
        vector<Score> v;
        for (int s = 0; s < s1n; ++s) v.push_back(r1[(size_t)s * nc + c]);
        m1[c] = meanOf(v);
    }
    // position per count: central (prior) unless k-median is better beyond noise (TC1 +0.5, TC2 +2, or TC3 +3 %)
    auto clearlyM = [](const M3& x, const M3& y) {
        if (x[0] > y[0] + 0.5) return true;
        if (x[0] < y[0] - 0.5) return false;
        if (x[1] > y[1] + 2) return true;
        if (x[1] < y[1] - 2) return false;
        return x[2] > y[2] * 1.03 + 1;
    };
    int fin[2] = {-1, -1};
    for (int c = 0; c < nc; ++c) {
        int& f = fin[cands[c].ci];
        if (f < 0) f = c;
        else if (cands[c].var != 0 && clearlyM(m1[c], m1[f])) f = c;  // cands of a count come central first
    }
    if (fin[0] < 0 || fin[1] < 0) { best = cands[fin[0] >= 0 ? fin[0] : fin[1]].types; emit(best); return best; }
    best = cands[fin[def]].types;
    emit(best);
    // round 2: the two finalists with K new paired seeds each (one wave of threads)
    int K = std::max(2, workers / 2);
    vector<Job> j2;
    for (int s = 0; s < K; ++s) for (int i = 0; i < 2; ++i) j2.push_back({fin[i], 101 + s});
    vector<Score> r2 = runJobs(j2, tEnd, dt2);
    vector<Score> va[2];
    if (!r2.empty()) for (int s = 0; s < K; ++s) for (int i = 0; i < 2; ++i) va[i].push_back(r2[(size_t)s * 2 + i]);
    else for (int i = 0; i < 2; ++i) for (int s = 0; s < s1n; ++s) va[i].push_back(r1[(size_t)s * nc + fin[i]]);
    M3 mf[2] = {meanOf(va[0]), meanOf(va[1])};
    // paired differences other - default
    int o = 1 - def;
    size_t m = std::min(va[0].size(), va[1].size());
    double se[3] = {0, 0, 0};
    int wins[3] = {0, 0, 0};  // paired seeds where the other count is strictly better on that criterion
    for (int q = 0; q < 3; ++q) {
        vector<double> d;
        for (size_t s = 0; s < m; ++s) {
            const Score& x = va[o][s]; const Score& y = va[def][s];
            d.push_back(q == 0 ? x.matchBrands - y.matchBrands : q == 1 ? x.dailySum - y.dailySum : x.servings - y.servings);
        }
        for (double v : d) wins[q] += v > 0;
        double mu = 0; for (double v : d) mu += v; mu /= std::max<size_t>(1, d.size());
        double ss = 0; for (double v : d) ss += (v - mu) * (v - mu);
        se[q] = d.size() > 1 ? std::sqrt(ss / (d.size() - 1) / d.size()) : 0;
    }
    // switch from the default count only on evidence: TC1 mean +0.5; or TC1 tied and TC2 beyond max(2 [+ bias when
    // the other count has more refuelers], z SE); or TC2 saturated / tied within 1 and TC3 beyond max(15 % more R / 5 %
    // fewer R, z SE)
    bool more = cx[o] > cx[def];
    double d1 = mf[o][0] - mf[def][0], d2 = mf[o][1] - mf[def][1], d3 = mf[o][2] - mf[def][2];
    int why = 0;
    if (d1 >= 0.5) why = 1;
    else if (d1 > -0.5) {
        // beyond z SE, or won on >= 75 % of the paired seeds (a few collapsed simulations inflate the SE)
        int wq = (int)std::ceil(0.75 * m);
        if (d2 > 2.0 + (more ? P.selXbias : 0.0) && (d2 > P.selXz * se[1] || wins[1] >= wq)) why = 2;
        else {
            bool sat = mf[def][1] >= mf[def][0] * D - P.selSatTol;
            if ((sat || std::fabs(d2) <= 1.0) && d2 >= -0.5 &&
                d3 > (more ? 0.15 : 0.05) * std::max(1.0, mf[def][2]) && (d3 > P.selXz * se[2] || wins[2] >= wq)) why = 3;
        }
    }
    int pick = why ? o : def;
    best = cands[fin[pick]].types;
    emit(best);
    if (getenv("ALPHA_DEBUG"))
        std::fprintf(stderr, "selX: r*=%.2f a=%.3f tau=%.1f cells x %.2f ticks, need=%d, counts %d/%d default %d -> %d (why %d) dt1 %.3f dt2 %.3f\n",
                     e.rstar, e.a, e.tauCells, e.tickPerCell, e.need, cx[0], cx[1], cx[def], cx[pick], why, dt1, dt2);
    if (g_stats) {
        auto m3s = [](const M3& x) { return "[" + jnum(x[0]) + "," + jnum(x[1]) + "," + jnum(x[2]) + "]"; };
        string cs = "[", ch = "[";
        for (int c = 0; c < nc; ++c)
        {
            string ts;
            for (int t : cands[c].types) ts += std::to_string(t);
            cs += string(c ? "," : "") + "[" + std::to_string(cx[cands[c].ci]) + "," + std::to_string(cands[c].var) + "," + m3s(m1[c]) + ",\"" + ts + "\"]";
        }
        for (size_t i = 0; i < best.size(); ++i) ch += (i ? "," : "") + std::to_string(best[i]);
        statsWrite("{\"mode\":\"select\",\"v\":3,\"n\":" + std::to_string(n) + ",\"rstar\":" + jnum(e.rstar) + ",\"a\":" + jnum(e.a) +
                   ",\"tau\":" + jnum(e.tauCells) + ",\"tpc\":" + jnum(e.tickPerCell) + ",\"need\":" + std::to_string(e.need) +
                   ",\"counts\":[" + std::to_string(cx[0]) + "," + std::to_string(cx[1]) + "],\"def\":" + std::to_string(cx[def]) +
                   ",\"r1\":" + cs + "],\"s1\":" + std::to_string(s1n) + ",\"dt1\":" + jnum(dt1) + ",\"K\":" + std::to_string(m) +
                   ",\"dt2\":" + jnum(dt2) + ",\"fin\":[" + m3s(mf[0]) + "," + m3s(mf[1]) + "],\"se\":[" + jnum(se[0]) + "," + jnum(se[1]) +
                   "," + jnum(se[2]) + "],\"wins\":[" + std::to_string(wins[0]) + "," + std::to_string(wins[1]) + "," + std::to_string(wins[2]) +
                   "],\"th\":" + std::to_string(simTh) + ",\"why\":" + std::to_string(why) + ",\"chosenR\":" + std::to_string(cx[pick]) +
                   ",\"chosen\":" + ch + "],\"t\":" + jnum(nowSec() - g_t0) + "}");
    }
    return best;
}

static vector<int> selectTypes(const Board& B, const Params& P, int threads, double tEnd,
                               std::function<void(const vector<int>&)> emit) {
    if (P.selMode == 1) return selectTypesV2(B, P, threads, tEnd, emit);
    if (P.selMode == 2) return selectTypesX(B, P, threads, tEnd, emit);
    int n = B.startPos.size();
    vector<int> best(n, 0);
    if (n >= 2) best = heuristicTypes(B, defaultRefCount(B));
    emit(best);
    if (n < 2 || getenv("ALPHA_NOSIM")) return best;
    threads = std::max(1, threads);
    int D = B.daySteps.size();
    auto evalCands = [&](const vector<vector<int>>& cands, double until, const vector<int>* seeds = nullptr) -> vector<MatchOut> {
        vector<MatchOut> res(cands.size());
        double avail = until - nowSec();
        int waves = (cands.size() + threads - 1) / threads;
        double dt = avail / std::max(1, waves * D) * 0.8;
        if (dt < 0.015) return {};
        dt = std::min(dt, P.selDtMax);
        std::atomic<int> nextJob(0);
        auto work = [&]() {
            while (true) {
                int j = nextJob++;
                if (j >= (int)cands.size()) break;
                Params Ps = P;
                Ps.roll = 0; Ps.portfolio = 0; if (!Ps.rrRoll) Ps.rrMv = 0; Ps.subPolicy = 0; Ps.ubFreeze = 0; Ps.diskTel = 0;  // quick simulations: plain single-thread search (no submission policy)
                res[j] = runMatch(B, cands[j], dt, 1, Ps, (seeds ? (*seeds)[j] : 1) + g_selSalt, false);
            }
        };
        vector<std::thread> th;
        for (int t = 1; t < std::min<int>(threads, cands.size()); ++t) th.emplace_back(work);
        work();
        for (auto& t : th) t.join();
        return res;
    };
    auto better = [](const MatchOut& x, const MatchOut& y) { return y.score < x.score; };
    string telPairs = "[";  // telemetry: [second refueler index, TC1, TC2, TC3] of each pair candidate
    int satPick = -1;  // telemetry: pair taken by the saturated-TC2 rule
    // phase 1: each agent as the single refueler
    vector<vector<int>> c1;
    for (int i = 0; i < n; ++i) { vector<int> t(n, 0); t[i] = 1; c1.push_back(t); }
    c1.push_back(vector<int>(n, 0));  // no refueler at all (short matches / big tanks)
    double now0 = nowSec();
    double phase1End = (n >= 4) ? now0 + (tEnd - now0) * 0.65 : tEnd;
    // m2plus v9 (selConf): phase 1 ends earlier and a switch away from the heuristic incumbent must survive a paired-seed
    // re-run (selConf seeds each, the time up to the old phase-1 end); otherwise the incumbent stays
    double confEnd = phase1End;
    if (P.selConf > 0) phase1End = now0 + (tEnd - now0) * ((n >= 4) ? 0.45 : 0.6);
    // m2plus v5 (selRep): phase 1 has n + 1 candidates; with more threads than that, the idle threads run replicates
    // (other seeds, same per-day time: still one wave) and candidates are compared on replicate means
    const int nc1 = c1.size();
    const int K1 = (P.selRep > 0 && nc1 <= threads) ? std::max(1, std::min(P.selRep, threads / nc1)) : 1;
    vector<MatchOut> r1;
    vector<std::array<double, 3>> m1(nc1, {0, 0, 0});
    if (K1 <= 1) {
        r1 = evalCands(c1, phase1End);
        if (r1.empty()) return best;
        for (int i = 0; i < nc1; ++i) m1[i] = {(double)r1[i].score.matchBrands, (double)r1[i].score.dailySum, (double)r1[i].score.servings};
    } else {
        vector<vector<int>> cx; vector<int> sx;
        for (int k = 0; k < K1; ++k) for (int i = 0; i < nc1; ++i) { cx.push_back(c1[i]); sx.push_back(1 + 7919 * k); }
        vector<MatchOut> rx = evalCands(cx, phase1End, &sx);
        if (rx.empty()) return best;
        r1.assign(rx.begin(), rx.begin() + nc1);
        for (int k = 0; k < K1; ++k) for (int i = 0; i < nc1; ++i) {
            const Score& s = rx[(size_t)k * nc1 + i].score;
            m1[i][0] += s.matchBrands / (double)K1; m1[i][1] += s.dailySum / (double)K1; m1[i][2] += s.servings / (double)K1;
        }
        for (int i = 0; i < nc1; ++i) {  // downstream (pairs, telemetry) sees the rounded replicate means
            r1[i].score.matchBrands = (int)std::lround(m1[i][0]);
            r1[i].score.dailySum = (int)std::lround(m1[i][1]);
            r1[i].score.servings = (int)std::lround(m1[i][2]);
        }
    }
    // incumbent = heuristic choice; a candidate must beat it clearly (simulation is noisy)
    int bi = 0;
    for (int i = 0; i < (int)c1.size(); ++i) if (c1[i] == best) bi = i;
    auto clearlyM = [&](int x, int y) {  // K1 = 1: exactly src_m2csc's rule on one quick simulation
        const auto &a = m1[x], &b = m1[y];
        if (std::fabs(a[0] - b[0]) >= (K1 > 1 ? 0.5 : 1e-9)) return a[0] > b[0];
        if (std::fabs(a[1] - b[1]) > 1e-9) return a[1] > b[1] + 1;
        return a[2] > b[2] * 1.03 + 2;
    };
    const int inc = bi;
    for (int i = 0; i < (int)c1.size(); ++i) if (i != bi && clearlyM(i, bi)) bi = i;
    string telConf;
    if (P.selConf > 0 && bi != inc) {  // v9: confirm the switch with paired seeds
        const int Kc = std::max(2, std::min(P.selConf, threads / 2));
        vector<vector<int>> c3; vector<int> sd;
        for (int k = 0; k < Kc; ++k) { c3.push_back(c1[inc]); sd.push_back(3001 + k); }
        for (int k = 0; k < Kc; ++k) { c3.push_back(c1[bi]); sd.push_back(3001 + k); }
        vector<MatchOut> r3 = evalCands(c3, confEnd, &sd);
        if (r3.size() == c3.size()) {
            std::array<double, 3> mi{0, 0, 0}, mc{0, 0, 0};
            for (int k = 0; k < Kc; ++k) {
                const Score &a = r3[k].score, &b = r3[Kc + k].score;
                mi[0] += a.matchBrands / (double)Kc; mi[1] += a.dailySum / (double)Kc; mi[2] += a.servings / (double)Kc;
                mc[0] += b.matchBrands / (double)Kc; mc[1] += b.dailySum / (double)Kc; mc[2] += b.servings / (double)Kc;
            }
            bool keep = std::fabs(mc[0] - mi[0]) >= 0.5 ? mc[0] > mi[0]
                        : std::fabs(mc[1] - mi[1]) >= 1.0 ? mc[1] > mi[1]
                        : mc[2] > mi[2] * 1.03 + 2;
            telConf = ",\"conf\":[" + std::to_string(inc) + "," + std::to_string(bi) + "," + jnum(mi[1]) + "," + jnum(mi[2]) + "," +
                      jnum(mc[1]) + "," + jnum(mc[2]) + "," + std::to_string((int)keep) + "]";
            if (!keep) bi = inc;
        } else telConf = ",\"conf\":\"no time\"";
    }
    MatchOut bestRes = r1[bi];
    best = c1[bi];
    emit(best);
    if (n >= 4) {
        // phase 2: add a second refueler (best single + the next-best singles)
        vector<int> ord(n);
        std::iota(ord.begin(), ord.end(), 0);
        if (bi == n) ord.clear();
        std::sort(ord.begin(), ord.end(), [&](int x, int y) { return better(r1[x], r1[y]); });
        vector<vector<int>> c2;
        for (int k = 1; k < (int)ord.size() && (int)c2.size() < std::max(1, threads); ++k) { vector<int> t = best; t[ord[k]] = 1; c2.push_back(t); }
        // P24 escort: R = n/2 (pairs by start positions); every refueler shadows its patrol in the simulations
        int je = -1, escT = -1;
        if (P.escort && n % 2 == 0) {
            vector<int> et = escortTypes(B, escT);
            if (!et.empty() && std::find(c2.begin(), c2.end(), et) == c2.end()) { je = c2.size(); c2.push_back(et); }
        }
        double phase2End = (P.selTc1 >= 2) ? now0 + (tEnd - now0) * 0.80 : tEnd;  // P23: the rest confirms a TC1 switch
        vector<MatchOut> r2 = evalCands(c2, phase2End);
        for (size_t j = 0; j < r2.size(); ++j) {
            int k2 = -1;
            for (int q = 0; q < n; ++q) if (c2[j][q] && !c1[bi < n ? bi : 0][q] && q != bi) k2 = q;
            telPairs += string(telPairs.size() > 1 ? "," : "") + "[" + std::to_string(k2) + "," + std::to_string(r2[j].score.matchBrands) + "," +
                        std::to_string(r2[j].score.dailySum) + "," + std::to_string(r2[j].score.servings) + "]";
        }
        // re-run the incumbent at the same per-day budget would be fairer; accept a pair only if clearly better
        MatchOut single = bestRes;
        bool took = false;
        int maxTc1Single = 0;  // P23: a pair's TC1 gain must beat every single (one noisy single sim is not evidence)
        for (auto& x : r1) maxTc1Single = std::max(maxTc1Single, x.score.matchBrands);
        if (je >= (int)r2.size()) je = -1;
        for (size_t j = 0; j < r2.size(); ++j)
            if ((int)j == je) continue;  // the escort candidate always goes through the paired-seed confirmation
            else if ((r2[j].score.matchBrands >= bestRes.score.matchBrands && r2[j].score.dailySum > bestRes.score.dailySum + 2) ||
                (P.selTc1 == 1 && r2[j].score.matchBrands > maxTc1Single && r2[j].score.matchBrands > bestRes.score.matchBrands)) {
                bestRes = r2[j]; best = c2[j]; took = true;
            }
        // P23 selTc1 = 2: a pair whose quick simulation beats every single on TC1 is re-run against the incumbent single with
        // K paired seeds (common random numbers); switch only if its mean TC1 is higher by >= 0.5
        int jb = -1;
        if (!took && P.selTc1 >= 2)
            for (size_t j = 0; j < r2.size(); ++j)
                if ((int)j != je && r2[j].score.matchBrands > maxTc1Single && (jb < 0 || better(r2[j], r2[jb]))) jb = (int)j;
        // escort: its quick simulation must beat the incumbent (TC1, or equal TC1 and TC2 by > 2), then paired seeds decide
        bool escPend = je >= 0 && (r2[je].score.matchBrands > bestRes.score.matchBrands ||
                                   (r2[je].score.matchBrands == bestRes.score.matchBrands && r2[je].score.dailySum > bestRes.score.dailySum + 2));
        string telEsc;
        if (jb >= 0 || escPend) {
            int K = std::max(2, threads / 2);
            vector<vector<int>> c3; vector<int> sd;
            vector<int> grp;  // 0 = incumbent, 1 = TC1 pair, 2 = escort
            for (int k = 0; k < K; ++k) { c3.push_back(best); sd.push_back(1001 + k); grp.push_back(0); }
            if (jb >= 0) for (int k = 0; k < K; ++k) { c3.push_back(c2[jb]); sd.push_back(1001 + k); grp.push_back(1); }
            if (escPend) for (int k = 0; k < K; ++k) { c3.push_back(c2[je]); sd.push_back(1001 + k); grp.push_back(2); }
            vector<MatchOut> r3 = evalCands(c3, tEnd, &sd);
            if (r3.size() == c3.size()) {
                double mB[3] = {0, 0, 0}, mD[3] = {0, 0, 0};
                for (size_t q = 0; q < r3.size(); ++q) { mB[grp[q]] += r3[q].score.matchBrands; mD[grp[q]] += r3[q].score.dailySum; }
                for (int g = 0; g < 3; ++g) { mB[g] /= K; mD[g] /= K; }
                if (getenv("ALPHA_DEBUG"))
                    std::fprintf(stderr, "confirm (K=%d): incumbent %.2f/%.1f pair %.2f/%.1f escort %.2f/%.1f\n", K, mB[0], mD[0], mB[1], mD[1], mB[2], mD[2]);
                int w = 0;  // P23 rule: a pair switches on mean TC1 >= +0.5
                if (jb >= 0 && mB[1] >= mB[0] + 0.5) { bestRes = r2[jb]; best = c2[jb]; took = true; satPick = 100 + jb; w = 1; }
                bool escTook = false;
                if (escPend && (mB[2] >= mB[w] + 0.5 || (mB[2] >= mB[w] && mD[2] >= mD[w] + 2))) {
                    bestRes = r2[je]; best = c2[je]; took = true; satPick = 200 + je; escTook = true;
                }
                if (escPend) telEsc = ",\"escConf\":[" + jnum(mB[w]) + "," + jnum(mD[w]) + "," + jnum(mB[2]) + "," + jnum(mD[2]) + "," +
                                      std::to_string((int)escTook) + "]";
            }
        }
        if (je >= 0) telEsc = ",\"escort\":{\"j\":" + std::to_string(je) + ",\"T\":" + std::to_string(escT) + ",\"quick\":[" +
                              std::to_string(r2[je].score.matchBrands) + "," + std::to_string(r2[je].score.dailySum) + "," +
                              std::to_string(r2[je].score.servings) + "],\"pend\":" + std::to_string((int)escPend) + "}" + telEsc;
        g_selEscTel = telEsc;
        // saturated TC2: TC3 decides between one and two refuelers (as it already does between singles)
        if (!took && P.selPairTc3 > 0 && single.score.dailySum >= single.score.matchBrands * D - P.selSatTol) {
            int pick = -1;
            for (size_t j = 0; j < r2.size(); ++j)
                if ((int)j != je && r2[j].score.matchBrands >= single.score.matchBrands && r2[j].score.dailySum >= single.score.dailySum &&
                    r2[j].score.servings > single.score.servings * (1.0 + P.selPairTc3) &&
                    (pick < 0 || r2[j].score.servings > r2[pick].score.servings))
                    pick = (int)j;
            if (pick >= 0) { bestRes = r2[pick]; best = c2[pick]; satPick = pick; }
        }
        emit(best);
    }
    if (getenv("ALPHA_DEBUG")) {
        for (int i = 0; i <= n; ++i) std::fprintf(stderr, "ref %d: %d/%d/%d\n", i, r1[i].score.matchBrands, r1[i].score.dailySum, r1[i].score.servings);
    }
    if (g_stats) {
        auto sc = [](const MatchOut& m) { return "[" + std::to_string(m.score.matchBrands) + "," + std::to_string(m.score.dailySum) + "," +
                                                  std::to_string(m.score.servings) + "]"; };
        string c1s = "[", ch = "[";
        for (size_t i = 0; i < r1.size(); ++i) c1s += (i ? "," : "") + sc(r1[i]);
        for (size_t i = 0; i < best.size(); ++i) ch += (i ? "," : "") + std::to_string(best[i]);
        statsWrite("{\"mode\":\"select\",\"n\":" + std::to_string(n) + ",\"single\":" + c1s + "],\"pairs\":" + telPairs +
                   "],\"chosen\":" + ch + "],\"incumbent\":" + std::to_string(bi) + ",\"satPick\":" + std::to_string(satPick) +
                   g_selEscTel + telConf + ",\"t\":" + jnum(nowSec() - g_t0) + "}");
    }
    return best;
}

static int modeSelect(const Args& a) {
    double tEnd = budgetEnd(a.time);
    js::Value cfg = withAgents(js::parseFile(a.config));
    Board B = Board::fromJson(cfg);
    Params P = parseParams(a.params);
    selectTypes(B, P, a.threads, tEnd, [&](const vector<int>& t) { writeAtomic(a.output, typesJson(t)); });
    return 0;
}

// our own road ticks of the last two days, kept in the state dir: "day N" then "cell ticksDay ticksDayMinus1" lines
static void readOwnRoad(const string& path, int day, int N, vector<int>& own1, vector<int>& own2) {
    own1.clear(); own2.clear();
    std::ifstream f(path);
    if (!f) return;
    string tag; int d, m;
    if (!(f >> tag >> d >> m) || tag != "day" || m < 0 || m > N) return;
    vector<int> a(N, 0), b(N, 0);
    for (int i = 0; i < m; ++i) {
        int c, x, y;
        if (!(f >> c >> x >> y) || c < 0 || c >= N) return;
        a[c] = x; b[c] = y;
    }
    if (d == day - 1) { own1 = a; own2 = b; }
    else if (d == day - 2) { own1.assign(N, 0); own2 = a; }
}

static void writeOwnRoad(const string& path, int day, const vector<int>& today, const vector<int>& own1) {
    std::ostringstream o;
    int m = 0;
    for (size_t c = 0; c < today.size(); ++c) if (today[c] || (c < own1.size() && own1[c])) ++m;
    o << "day " << day << " " << m << "\n";
    for (size_t c = 0; c < today.size(); ++c) {
        int y = c < own1.size() ? own1[c] : 0;
        if (today[c] || y) o << c << " " << today[c] << " " << y << "\n";
    }
    writeAtomic(path, o.str());
}

static int modeDay(const Args& a) {
    double tEnd = budgetEnd(a.time);
    js::Value in = js::parseFile(a.input);
    js::Value cfg = withAgents(in["config"]);
    Board B = Board::fromJson(cfg);
    const js::Value& dv = in["day"];
    int day = (int)dv["day"].i();
    if (day < 0) day = 0;
    if (day >= (int)B.daySteps.size()) day = B.daySteps.size() - 1;
    int S = B.daySteps[day];
    vector<Agent> ag;
    for (auto& x : dv["agents"].a) ag.push_back({(int)x["kind"].i(), (int)x["pos"].i(), (int)x["fuel"].i()});
    DayProblem pr;
    pr.B = &B; pr.day = day; pr.agents = ag;
    pr.road.assign(B.N, 0);
    for (auto& t : dv["traffics"].a) {
        int p = (int)t["pos"].i();
        if (p >= 0 && p < B.N) pr.road[p] = (int8_t)t["status"].i();
    }
    pr.hist.matchBrands.assign(std::max(1, B.nBrands), 0);
    const js::Value& hv = in["history"];
    for (auto& x : hv["match_brands"].a) { int br = (int)x.i(); if (br >= 0 && br < B.nBrands) pr.hist.matchBrands[br] = 1; }
    pr.hist.dailySum = (int)hv["daily_sum"].i();
    pr.hist.servings = (int)hv["servings"].i();
    Params P = parseParams(a.params);
    DayInput D; D.day = day; D.steps = S; D.agents = ag; D.road = pr.road;
    // the answer on disk (immediate fallback: everyone waits); times are from process start (g_t0)
    AnswerDisk disk(B, D, pr.hist, P, a.output, g_t0);
    auto onImp = [&](const vector<vector<int>>& acts, bool force, double v) { disk.offer(acts, force, v); };
    CellPlan warm;
    string planPath = a.state.empty() ? string() : a.state + "/alpha_plan.txt";
    string roadPath = a.state.empty() ? string() : a.state + "/alpha_road.txt";
    if (!planPath.empty() && P.warm) warm = planFromText(planPath);
    if (!roadPath.empty()) readOwnRoad(roadPath, day, B.N, pr.own1, pr.own2);
    string riskPath = a.state.empty() ? string() : a.state + "/alpha_risk.txt";
    if (!riskPath.empty()) {
        std::ifstream f(riskPath);
        int x = 0, y = INT_MAX;
        if (f >> x) { pr.risk = x ? 1 : 0; if (f >> y && y > 0) pr.sOk = y; }
    }
    uint64_t aseed = getenv("ARENA_SEED") ? (uint64_t)atoll(getenv("ARENA_SEED")) : 0;
    auto peek = [&](vector<vector<int>>& da, double& dv) { return disk.peek(da, dv); };
    PlanOut po = planDay(pr, tEnd, std::max(1, a.threads), P, (uint64_t)day * 31 + 7 + aseed * 1009, onImp, &warm, peek);
    disk.final(po, P.selEval);
    // telemetry and the risk flag describe the plan left on disk (= the plan the client submits last)
    DayResult r = simulateDay(B, D, disk.acts, pr.hist);
    if (!planPath.empty()) writeAtomic(planPath, planToText(po.next));
    if (!roadPath.empty()) writeOwnRoad(roadPath, day, disk.roadCount, pr.own1);
    if (!riskPath.empty()) {
        int risk = (po.deficit || pr.risk) ? 1 : 0;
        int sOk = pr.sOk;
        if (day >= 1 && r.valid && r.dayBrands >= (int)B.brandIds.size()) sOk = std::min(sOk, S);
        writeAtomic(riskPath, std::to_string(risk) + " " + std::to_string(sOk) + "\n");
    }
    if (g_stats) {
        int fmin = INT_MAX; long fsum = 0;
        for (auto& ag : r.endAgents) if (ag.kind == PATROL) { fmin = std::min(fmin, ag.fuel); fsum += ag.fuel; }
        statsWrite("{\"mode\":\"day\",\"day\":" + std::to_string(day) + ",\"S\":" + std::to_string(S) +
                   ",\"budget\":" + jnum(a.time) + ",\"tEnd\":" + jnum(tEnd - g_t0) + ",\"tDone\":" + jnum(nowSec() - g_t0) +
                   ",\"brands\":" + std::to_string(r.dayBrands) + ",\"serv\":" + std::to_string(r.dayServings) +
                   ",\"newBrands\":" + std::to_string(r.newMatchBrands) + ",\"valid\":" + std::to_string((int)r.valid) +
                   ",\"iters\":" + std::to_string(po.iters) + ",\"predB1\":" + std::to_string(po.predB1) +
                   ",\"predS1\":" + std::to_string(po.predS1) + ",\"deficit\":" + std::to_string((int)po.deficit) +
                   ",\"endFuelMin\":" + (fmin == INT_MAX ? string("null") : std::to_string(fmin)) + ",\"endFuelSum\":" + std::to_string(fsum) +
                   ",\"strand\":" + std::to_string(countStranded(B, r.endAgents, day + 1 < (int)B.daySteps.size() ? B.daySteps[day + 1] : 0, P.fuelPerStep)) +
                   ",\"matchBrandsIn\":" + std::to_string((int)std::count(pr.hist.matchBrands.begin(), pr.hist.matchBrands.end(), 1)) +
                   ",\"tLast\":" + jnum(disk.tLast) + ",\"nWrites\":" + std::to_string(disk.nWrites) + ",\"subPolicy\":" + std::to_string(P.subPolicy) +
                   ",\"ubB\":" + std::to_string(disk.ubB) + ",\"ubS\":" + std::to_string(disk.ubS) + ",\"ubHit\":" + std::to_string((int)disk.atUB(disk.best)) +
                   ",\"tHit\":" + jnum(disk.tHit) + ",\"ubFreeze\":" + std::to_string(P.ubFreeze) +
                   ",\"nPost\":" + std::to_string(disk.nPost) + ",\"gainPost\":" + jnum(disk.gainPost) +
                   ",\"timeline\":" + (disk.timeline.empty() ? string("[]") : disk.timeline + "]") + (po.tel.empty() ? string("") : "," + po.tel) + "}");
    }
    if (getenv("ALPHA_REPORT")) std::fprintf(stderr, "DAYRESULT day %d brands %d serv %d valid %d t %.2f\n", day, r.dayBrands, r.dayServings, (int)r.valid, nowSec());
    return 0;
}

static int modeMatch(const Args& a) {
    { std::ifstream f(a.config); std::stringstream ss; ss << f.rdbuf(); g_cfgText = ss.str(); }
    js::Value cfg = withAgents(js::parseFile(a.config));
    Board B = Board::fromJson(cfg);
    if (getenv("ALPHA_INF_FUEL")) B.fuelLimit = 100000;
    vector<int> types;
    if (a.types.rfind("sim", 0) == 0) {
        double st = a.types.size() > 3 ? atof(a.types.c_str() + 3) : 10.0;
        if (!getenv("ALPHA_SEL_FIXED_SEED")) g_selSalt = (a.seed - 1) * 7919;
        types = selectTypes(B, parseParams(a.params), a.threads, nowSec() + st, [](const vector<int>&) {});
        std::fprintf(stderr, "types:");
        for (int x : types) std::fprintf(stderr, " %d", x);
        std::fprintf(stderr, "\n");
    } else if (!a.types.empty()) {
        for (char c : a.types) if (c == '0' || c == '1') types.push_back(c - '0');
    } else types = heuristicTypes(B, a.nref >= 0 ? a.nref : defaultRefCount(B));
    Params P = parseParams(a.params);
    MatchOut mo = runMatch(B, types, a.dayTime, a.threads, P, a.seed, true);
    std::printf("RESULT brands %d dailySum %d servings %d valid %d\n", mo.score.matchBrands, mo.score.dailySum,
                mo.score.servings, (int)mo.allValid);
    return 0;
}

int main(int argc, char** argv) {
    g_t0 = nowSec();
    if (const char* sp = getenv("ALPHA_STATS")) g_stats = std::fopen(sp, "a");
    Args a = parseArgs(argc, argv);
    {   // optional parameter overrides next to the executable (offline variant teams); --params wins
        string exe = argv[0];
        auto sl = exe.rfind('/');
        string dir = sl == string::npos ? string(".") : exe.substr(0, sl);
        std::ifstream f(dir + "/alpha_params.txt");
        string line;
        if (f && std::getline(f, line) && !line.empty()) a.params = line + (a.params.empty() ? "" : "," + a.params);
    }
    if (a.mode == "select" || a.mode == "day") {
        // hard watchdog: the output file always holds a valid answer, so exiting is safe
        double hard = std::max(0.1, a.time - 0.05);
        std::thread([hard]() {
            while (nowSec() < hard) std::this_thread::sleep_for(std::chrono::milliseconds(5));
            std::fflush(stdout);
            _exit(0);
        }).detach();
    }
    try {
        if (a.mode == "select") return modeSelect(a);
        if (a.mode == "day") return modeDay(a);
        if (a.mode == "match") return modeMatch(a);
        if (a.mode == "league") return modeLeague(a);
        std::fprintf(stderr, "usage: solve select|day|match ...\n");
        return 2;
    } catch (std::exception& e) {
        std::fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }
}
