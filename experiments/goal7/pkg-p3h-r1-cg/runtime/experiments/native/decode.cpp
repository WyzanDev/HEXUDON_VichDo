// Native port of hexudon/hybrid.py Decoder.decode (R16s, 19/11/2026) for the default switches
// (opportunistic 0, reach 0, station_weight 0, station_slack < 0, CachedRouter). A_CG: optional per-cell toll vector in ctx_new
// (NULL or all zero = no tolls, byte-identical to the untolled decoder); tolls only bias the time-first Dijkstra price.
// Routes use the same Dijkstra as experiments/native/metric_paths.cpp (price, duration, fuel order).
#include <algorithm>
#include <cstdint>
#include <functional>
#include <queue>
#include <set>
#include <tuple>
#include <unordered_map>
#include <vector>
using namespace std;
#include <cstdlib>
#include <cstring>
// R1: HEXUDON_R1=0 restores the old extra step per refuel meeting; default is the server rule (refuel on arrival).
static int meet_extra() { static const int v = (getenv("HEXUDON_R1") && !strcmp(getenv("HEXUDON_R1"), "0")) ? 1 : 0; return v; }

// E3 ECO2: HEXUDON_ECO_SLACK=S (default off) prefers the economy leg when it saves fuel and is at most S steps slower.
static int eco_slack() { static const int v = getenv("HEXUDON_ECO_SLACK") ? atoi(getenv("HEXUDON_ECO_SLACK")) : -1; return v; }

struct Route { vector<int> dirs, cells; int time = 0, fuel = 0; };
struct Tree { vector<int> times, fuels, prev, dirs; };

static void metric_tree(int size, int source, const int* neighbors, const int* duration, const int* fuel, const int* toll,
                        int* times, int* fuels, int* previous, int* directions) {
    using Cost = tuple<int64_t, int, int>;
    using Item = tuple<int64_t, int, int, int>;
    priority_queue<Item, vector<Item>, greater<Item>> queue;
    vector<int64_t> prices(size, INT64_MAX);
    fill_n(times, size, -1); fill_n(fuels, size, -1); fill_n(previous, size, -1); fill_n(directions, size, -1);
    prices[source] = 0; times[source] = fuels[source] = 0;
    queue.emplace(0, 0, 0, source);
    while (!queue.empty()) {
        const auto [price, time, used, pos] = queue.top();
        queue.pop();
        if (Cost{price, time, used} != Cost{prices[pos], times[pos], fuels[pos]}) continue;
        const int dt = duration[pos];
        const auto next_price = price + dt * (int64_t{12} + 0) + (toll ? toll[pos] : 0);
        const int next_time = time + dt;
        const int next_fuel = used + fuel[pos];
        for (int dir = 0; dir < 6; ++dir) {
            const int dest = neighbors[6 * pos + dir];
            if (dest < 0 || Cost{prices[dest], times[dest], fuels[dest]} <= Cost{next_price, next_time, next_fuel}) continue;
            prices[dest] = next_price; times[dest] = next_time; fuels[dest] = next_fuel;
            previous[dest] = pos; directions[dest] = dir;
            queue.emplace(next_price, next_time, next_fuel, dest);
        }
    }
}

struct Ctx {
    int n; vector<int> nb, dur, fu, toll; bool tolled = false;
    vector<int> spot_stock, spot_brand, spots_sorted;
    unordered_map<int, Tree> trees[3];  // 0 time-first (tolled when tolled), 1 economy, 2 time-first without toll
    unordered_map<int64_t, Route*> routes[3];
    unordered_map<int64_t, vector<int>> nearby;
    vector<Route*> owned;
    ~Ctx() { for (auto r : owned) delete r; }
    const Tree& tree(int s, int eco) {
        auto it = trees[eco].find(s);
        if (it != trees[eco].end()) return it->second;
        Tree t; t.times.resize(n); t.fuels.resize(n); t.prev.resize(n); t.dirs.resize(n);
        if (eco == 1) metric_tree(n, s, nb.data(), fu.data(), dur.data(), nullptr, t.times.data(), t.fuels.data(), t.prev.data(), t.dirs.data());
        else metric_tree(n, s, nb.data(), dur.data(), fu.data(), (eco == 0 && tolled) ? toll.data() : nullptr, t.times.data(), t.fuels.data(), t.prev.data(), t.dirs.data());
        return trees[eco].emplace(s, move(t)).first->second;
    }
    Route* route(int s, int t, int eco) {
        int64_t key = int64_t(s) * n + t;
        auto it = routes[eco].find(key);
        if (it != routes[eco].end()) return it->second;
        const Tree& tr = tree(s, eco);
        Route* r = nullptr;
        if (tr.times[t] >= 0) {
            r = new Route(); owned.push_back(r);
            int pos = t; r->cells.push_back(t);
            while (pos != s) { r->dirs.push_back(tr.dirs[pos]); pos = tr.prev[pos]; r->cells.push_back(pos); }
            reverse(r->dirs.begin(), r->dirs.end()); reverse(r->cells.begin(), r->cells.end());
            if (eco == 1) { r->time = tr.fuels[t]; r->fuel = tr.times[t]; } else { r->time = tr.times[t]; r->fuel = tr.fuels[t]; }
        }
        routes[eco][key] = r;
        return r;
    }
    Route* feasible(int s, int t, int time, int fuel) {
        Route* f = route(s, t, 0);
        if (eco_slack() >= 0) {
            Route* e0 = route(s, t, 1);
            if (f && e0 && e0->fuel < f->fuel && e0->time <= f->time + eco_slack() && e0->time <= time && e0->fuel <= fuel) return e0;
        }
        if (f && f->time <= time && f->fuel <= fuel) return f;
        if (tolled) { Route* u = route(s, t, 2); if (u && u->time <= time && u->fuel <= fuel) return u; }
        Route* e = route(s, t, 1);
        if (e && e->time <= time && e->fuel <= fuel) return e;
        return nullptr;
    }
};

extern "C" void* ctx_new(int n, const int* nb, const int* dur, const int* fu, const int* spot_stock, const int* spot_brand, const int* toll) {
    Ctx* c = new Ctx(); c->n = n;
    if (toll) { for (int p = 0; p < n; ++p) if (toll[p] != 0) c->tolled = true; if (c->tolled) c->toll.assign(toll, toll + n); }
    c->nb.assign(nb, nb + 6 * n); c->dur.assign(dur, dur + n); c->fu.assign(fu, fu + n);
    c->spot_stock.assign(spot_stock, spot_stock + n); c->spot_brand.assign(spot_brand, spot_brand + n);
    for (int p = 0; p < n; ++p) if (spot_stock[p] >= 0) c->spots_sorted.push_back(p);
    return c;
}
extern "C" void ctx_free(void* c) { delete static_cast<Ctx*>(c); }

struct Sched { int pos, fuel, time = 0; vector<int> actions; vector<char> visited; vector<int> visited_order; };

extern "C" int decode(void* vctx, int ncars, const int* kinds, const int* pos0, const int* fuel0, int steps, int limit,
                      double threshold, int refuel_points, const char* have, int nbrand,
                      const int* goal_off, const int* goals, int fill,
                      int* out_actions, int* out_action_off, int action_cap,
                      int* out_meet, int* out_nmeet, int meet_cap,
                      int* out_real, int* out_real_off, int real_cap,
                      int* out_state, int* out_visit, int* out_visit_off, int visit_cap, int* out_stock) {
    Ctx& C = *static_cast<Ctx*>(vctx);
    const int n = C.n;
    vector<Sched> S(ncars);
    vector<int> patrols, tankers;
    for (int i = 0; i < ncars; ++i) {
        S[i].pos = pos0[i]; S[i].fuel = fuel0[i]; S[i].visited.assign(n, 0);
        (kinds[i] == 0 ? patrols : tankers).push_back(i);
    }
    vector<char> is_patrol(ncars, 0); for (int i : patrols) is_patrol[i] = 1;
    vector<int> stock(C.spot_stock);
    vector<char> today(nbrand, 0);
    vector<int> meet; vector<vector<int>> realized(ncars);
    auto reserve_cell = [&](int i, int p) {
        Sched& car = S[i];
        if (stock[p] >= 0 && !car.visited[p]) {
            car.visited[p] = 1; car.visited_order.push_back(p);
            if (stock[p] > 0) { stock[p] -= 1; today[C.spot_brand[p]] = 1; }
        }
    };
    if (steps) for (int i : patrols) reserve_cell(i, S[i].pos);
    auto wait_until = [&](int i, int t) {
        Sched& s = S[i];
        if (t > s.time) { int w = t - s.time; if (!s.actions.empty() && s.actions.back() < 0) s.actions.back() -= w; else s.actions.push_back(-w); s.time = t; }
    };
    auto movecar = [&](int i, Route* r) {
        Sched& s = S[i];
        s.actions.insert(s.actions.end(), r->dirs.begin(), r->dirs.end());
        s.time += r->time; s.pos = r->cells.back();
        if (is_patrol[i]) { s.fuel -= r->fuel; for (size_t k = 1; k < r->cells.size(); ++k) reserve_cell(i, r->cells[k]); }
    };
    auto refuel = [&](int i, int target) -> bool {
        bool found = false;
        tuple<int, int, int, int, int> best_rank; int bj = 0, bpos = 0, bfinish = 0; Route *bapp = nullptr, *bserv = nullptr;
        for (int j : tankers) {
            Sched& car = S[i]; Sched& tk = S[j];
            Route* direct = C.route(car.pos, target, 0);
            set<int> points = {car.pos, tk.pos, target};
            if (direct && direct->cells.size() > 2) points.insert(direct->cells[direct->cells.size() / 2]);
            if (refuel_points) {
                if (direct) { int stride = max<int>(1, int(direct->cells.size()) / refuel_points);
                              for (size_t k = 0; k < direct->cells.size(); k += stride) points.insert(direct->cells[k]); }
                int64_t nk = (int64_t(car.pos) * n + tk.pos) * 64 + refuel_points;
                auto it = C.nearby.find(nk);
                if (it == C.nearby.end()) {
                    vector<pair<int64_t, int>> keyed;
                    for (int p : C.spots_sorted) {
                        Route* a = C.route(car.pos, p, 0); Route* b2 = C.route(tk.pos, p, 0);
                        int64_t v = int64_t(a ? a->time : 1000000000) + int64_t(b2 ? b2->time : 1000000000);
                        keyed.emplace_back(v, p);
                    }
                    stable_sort(keyed.begin(), keyed.end());
                    vector<int> top;
                    for (int k = 0; k < (int)keyed.size() && k < refuel_points; ++k) top.push_back(keyed[k].second);
                    it = C.nearby.emplace(nk, top).first;
                }
                for (int p : it->second) points.insert(p);
            }
            for (int p : points) {
                Route* approach = C.feasible(car.pos, p, steps - car.time, car.fuel);
                Route* service = C.route(tk.pos, p, 0);
                Route* onward = C.feasible(p, target, steps, limit);
                if (!(approach && service && onward)) continue;
                int finish = max(car.time + approach->time, tk.time + service->time) + meet_extra();
                if (finish + onward->time <= steps) {
                    auto rank = make_tuple(finish + onward->time, finish - car.time - approach->time, service->time, j, p);
                    if (!found || rank < best_rank) { found = true; best_rank = rank; bj = j; bpos = p; bfinish = finish; bapp = approach; bserv = service; }
                }
            }
        }
        if (!found) return false;
        movecar(i, bapp); movecar(bj, bserv);
        wait_until(i, bfinish); wait_until(bj, bfinish);
        S[i].fuel = limit;
        meet.push_back(i); meet.push_back(bj); meet.push_back(bpos); meet.push_back(bfinish);
        return true;
    };
    auto visit = [&](int i, int target) -> bool {
        if (S[i].visited[target] || !(stock[target] > 0)) return false;
        Route* r = C.feasible(S[i].pos, target, steps - S[i].time, S[i].fuel);
        bool low = S[i].fuel < limit * threshold;
        if ((r == nullptr || low) && refuel(i, target)) {
            if (S[i].visited[target]) { realized[i].push_back(target); return true; }
            r = C.feasible(S[i].pos, target, steps - S[i].time, S[i].fuel);
        }
        if (r == nullptr) return false;
        movecar(i, r); realized[i].push_back(target); return true;
    };
    // stock.get(target, 0) for non-spot cells: stock[] is -1 there, so !(stock > 0) rejects them as in Python.
    vector<int> cursor(ncars, 0);
    while (true) {
        int pick = -1;
        for (int i : patrols) if (cursor[i] < goal_off[i + 1] - goal_off[i]) {
            if (pick < 0 || S[i].time < S[pick].time) pick = i;  // patrols ascend, so ties keep the lower index
        }
        if (pick < 0) break;
        int target = goals[goal_off[pick] + cursor[pick]]; cursor[pick] += 1;
        if (target < 0 || target >= n) {  // a goal that is not a board cell: Python stock.get(...) <= 0 -> False
            continue;
        }
        visit(pick, target);
    }
    if (fill) {
        set<pair<int, int>> blocked;
        struct Entry { bool valid = false; int pos, time, fuel; vector<pair<int, Route*>> rows; };
        vector<Entry> reach(ncars);
        int nsp = (int)C.spots_sorted.size();
        int rounds = max(1, nsp * max(1, (int)patrols.size()));
        for (int round = 0; round < rounds; ++round) {
            bool have_cand = false; tuple<int, int, int, int, int, int> best; int bi = 0, bp = 0;
            for (int i : patrols) {
                Sched& car = S[i];
                Entry& e = reach[i];
                if (!e.valid || e.pos != car.pos || e.time != car.time || e.fuel != car.fuel) {
                    e.valid = true; e.pos = car.pos; e.time = car.time; e.fuel = car.fuel; e.rows.clear();
                    for (int p : C.spots_sorted) {
                        Route* r = C.feasible(car.pos, p, steps - car.time, car.fuel);
                        if (r == nullptr) {
                            r = C.route(car.pos, p, 0);
                            if (tankers.empty() || r == nullptr || car.time + r->time + 1 > steps) continue;
                        }
                        e.rows.emplace_back(p, r);
                    }
                }
                for (auto& [p, r] : e.rows) {
                    if (car.visited[p] || stock[p] <= 0 || blocked.count({i, p})) continue;
                    int b = C.spot_brand[p];
                    auto rank = make_tuple(int(!(have[b] || today[b])), int(!today[b]), -(car.time + r->time), -r->time, -i, -p);
                    if (!have_cand || rank > best) { have_cand = true; best = rank; bi = i; bp = p; }
                }
            }
            if (!have_cand) break;
            if (!visit(bi, bp)) blocked.insert({bi, bp});
        }
    }
    // open endpoints
    for (int i = 0; i < ncars; ++i) { out_state[3 * i] = S[i].pos; out_state[3 * i + 1] = S[i].time; out_state[3 * i + 2] = S[i].fuel; }
    int vk = 0;
    for (int i = 0; i < ncars; ++i) {
        out_visit_off[i] = vk;
        for (int p : S[i].visited_order) { if (vk >= visit_cap) return 2; out_visit[vk++] = p; }
    }
    out_visit_off[ncars] = vk;
    for (int j : tankers) {
        bool f = false; tuple<int, int, int> best; Route* br = nullptr;
        for (int i : patrols) {
            Route* r = C.route(S[j].pos, S[i].pos, 0);
            if (r && max(S[j].time + r->time, S[i].time) + meet_extra() <= steps) {
                auto key = make_tuple(S[i].fuel, r->time, i);
                if (!f || key < best) { f = true; best = key; br = r; }
            }
        }
        if (f) movecar(j, br);
    }
    for (int i = 0; i < ncars; ++i) wait_until(i, steps);
    int ak = 0;
    for (int i = 0; i < ncars; ++i) {
        out_action_off[i] = ak;
        for (int a : S[i].actions) { if (ak >= action_cap) return 2; out_actions[ak++] = a; }
    }
    out_action_off[ncars] = ak;
    if ((int)meet.size() > meet_cap) return 2;
    for (size_t k = 0; k < meet.size(); ++k) out_meet[k] = meet[k];
    *out_nmeet = (int)meet.size() / 4;
    int rk = 0;
    for (int i = 0; i < ncars; ++i) {
        out_real_off[i] = rk;
        for (int p : realized[i]) { if (rk >= real_cap) return 2; out_real[rk++] = p; }
    }
    out_real_off[ncars] = rk;
    for (int p = 0; p < n; ++p) out_stock[p] = stock[p];
    return 0;
}
