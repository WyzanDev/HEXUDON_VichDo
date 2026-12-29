#pragma once
#include "model.hpp"
#include <climits>
#include <functional>
#include <queue>
#include <tuple>
#include <unordered_map>

namespace hx {

constexpr int INF = 1'000'000'000;

struct PathResult {
    bool ok = false;
    int steps = INF;
    int fuel_used = INF;
    std::vector<int> dirs;
};

struct TreeResult {
    std::vector<int> dist;
    std::vector<int> fuel;
    std::vector<int> prev;
    std::vector<int> prev_dir;
};

class HexMap {
public:
    explicit HexMap(const SolverInput& in) : in_(in) {}

    int ncell() const { return in_.height * in_.width; }

    bool passable(int p) const {
        return p >= 0 && p < ncell() && in_.cells[p] != 3;
    }

    int neighbor_in_dir(int pos, int d) const {
        if (d < 0 || d >= 6 || pos < 0 || pos >= ncell()) return -1;
        int r = pos / in_.width;
        int c = pos % in_.width;
        static const int even_ds[6][2] = {{-1,0},{-1,1},{0,1},{1,1},{1,0},{0,-1}};
        static const int odd_ds[6][2]  = {{-1,-1},{-1,0},{0,1},{1,0},{1,-1},{0,-1}};
        const auto& ds = (r % 2 == 0) ? even_ds : odd_ds;
        int rr = r + ds[d][0], cc = c + ds[d][1];
        if (rr < 0 || rr >= in_.height || cc < 0 || cc >= in_.width) return -1;
        int q = rr * in_.width + cc;
        return passable(q) ? q : -1;
    }

    std::vector<std::pair<int,int>> neighbors(int pos) const {
        int r = pos / in_.width;
        int c = pos % in_.width;
        static const int even_ds[6][2] = {{-1,0},{-1,1},{0,1},{1,1},{1,0},{0,-1}};
        static const int odd_ds[6][2]  = {{-1,-1},{-1,0},{0,1},{1,0},{1,-1},{0,-1}};
        const auto& ds = (r % 2 == 0) ? even_ds : odd_ds;
        std::vector<std::pair<int,int>> out;
        out.reserve(6);
        for (int d=0; d<6; ++d) {
            int rr = r + ds[d][0], cc = c + ds[d][1];
            if (rr < 0 || rr >= in_.height || cc < 0 || cc >= in_.width) continue;
            int q = rr * in_.width + cc;
            if (passable(q)) out.push_back({d,q});
        }
        return out;
    }

    int move_step_cost(int from) const {
        int t = in_.cells[from];
        // Organizer/server terrain encoding: 0=plain, 1=road, 2=mountain, 3=pond.
        if (t == 0) return 2;
        if (t == 1) {
            int st = (from < (int)in_.road_state.size()) ? in_.road_state[from] : -1;
            // First API day is 0. If road state is unknown on first day, rules say Smooth.
            if (st < 0 && in_.day == 0) st = 0;
            if (st == 0) return 1;
            if (st == 1) return 2;
            if (st == 2) return 4;
            return 4; // safe/pessimistic unknown traffic
        }
        if (t == 2) return 3;
        if (t == 3) return INF;
        return INF;
    }

    int move_fuel_cost(int from) const {
        int t = in_.cells[from];
        if (t == 0) return 1;
        if (t == 1) return 2;
        if (t == 2) return 2;
        if (t == 3) return INF;
        return INF;
    }

    const TreeResult& shortest_tree(int start) const {
        auto cached = tree_cache_.find(start);
        if (cached != tree_cache_.end()) return cached->second;
        const int n = ncell();
        TreeResult tr;
        tr.dist.assign(n, INF);
        tr.fuel.assign(n, INF);
        tr.prev.assign(n, -1);
        tr.prev_dir.assign(n, -1);
        using Q = std::tuple<int,int,int>; // steps, fuel, pos
        std::priority_queue<Q, std::vector<Q>, std::greater<Q>> pq;
        tr.dist[start] = 0;
        tr.fuel[start] = 0;
        pq.push({0,0,start});
        while (!pq.empty()) {
            auto [steps, fuel, p] = pq.top(); pq.pop();
            if (steps != tr.dist[p] || fuel != tr.fuel[p]) continue;
            int sc = move_step_cost(p), fc = move_fuel_cost(p);
            if (sc >= INF/2 || fc >= INF/2) continue;
            for (auto [d,q] : neighbors(p)) {
                int ns = steps + sc;
                int nf = fuel + fc;
                if (ns < tr.dist[q] || (ns == tr.dist[q] && nf < tr.fuel[q])) {
                    tr.dist[q] = ns;
                    tr.fuel[q] = nf;
                    tr.prev[q] = p;
                    tr.prev_dir[q] = d;
                    pq.push({ns,nf,q});
                }
            }
        }
        auto [it, inserted] = tree_cache_.emplace(start, std::move(tr));
        (void)inserted;
        return it->second;
    }

    const TreeResult& min_fuel_tree(int start) const {
        auto cached = fuel_tree_cache_.find(start);
        if (cached != fuel_tree_cache_.end()) return cached->second;
        const int n = ncell();
        TreeResult tr;
        tr.dist.assign(n, INF);
        tr.fuel.assign(n, INF);
        tr.prev.assign(n, -1);
        tr.prev_dir.assign(n, -1);
        using Q = std::tuple<int,int,int>; // fuel, steps, pos
        std::priority_queue<Q, std::vector<Q>, std::greater<Q>> pq;
        tr.dist[start]=0; tr.fuel[start]=0; pq.push({0,0,start});
        while(!pq.empty()) {
            auto [fuel,steps,p]=pq.top(); pq.pop();
            if (fuel != tr.fuel[p] || steps != tr.dist[p]) continue;
            int sc=move_step_cost(p), fc=move_fuel_cost(p);
            if (sc>=INF/2 || fc>=INF/2) continue;
            for(auto [d,q]:neighbors(p)) {
                int nf=fuel+fc, ns=steps+sc;
                if (nf < tr.fuel[q] || (nf == tr.fuel[q] && ns < tr.dist[q])) {
                    tr.fuel[q]=nf; tr.dist[q]=ns; tr.prev[q]=p; tr.prev_dir[q]=d;
                    pq.push({nf,ns,q});
                }
            }
        }
        auto [it, inserted] = fuel_tree_cache_.emplace(start, std::move(tr));
        (void)inserted;
        return it->second;
    }

    PathResult path_from_tree(int start, int goal, const TreeResult& tr, int fuel_available) const {
        PathResult out;
        if (goal < 0 || goal >= ncell() || tr.dist[goal] >= INF/2 || tr.fuel[goal] > fuel_available) return out;
        out.ok = true;
        out.steps = tr.dist[goal];
        out.fuel_used = tr.fuel[goal];
        if (start == goal) return out;
        std::vector<int> rev;
        int cur = goal;
        while (cur != start) {
            int p = tr.prev[cur];
            int d = tr.prev_dir[cur];
            if (p < 0 || d < 0) { out.ok=false; out.dirs.clear(); return out; }
            rev.push_back(d);
            cur = p;
        }
        out.dirs.assign(rev.rbegin(), rev.rend());
        return out;
    }

    PathResult shortest_path(int start, int goal, int fuel_available) const {
        const auto& tr = shortest_tree(start);
        auto p = path_from_tree(start, goal, tr, fuel_available);
        if (p.ok) return p;
        if (fuel_available < INT_MAX/8 && goal >= 0 && goal < (int)tr.dist.size() && tr.dist[goal] < INF/2)
            return shortest_path_constrained(start, goal, fuel_available);
        return p;
    }

    PathResult best_feasible_path(int start, int goal, int fuel_available, int step_budget = INF) const {
        if (!passable(start) || !passable(goal) || fuel_available < 0 || step_budget < 0)
            return PathResult{};
        const auto& fast = shortest_tree(start);
        auto p = path_from_tree(start, goal, fast, fuel_available);
        if (p.ok && p.steps <= step_budget) return p;
        if (fast.dist[goal] > step_budget || fast.dist[goal] >= INF/2)
            return PathResult{};
        const auto& lean = min_fuel_tree(start);
        auto q = path_from_tree(start, goal, lean, fuel_available);
        if (q.ok && q.steps <= step_budget) return q;
        if (lean.fuel[goal] > fuel_available) return PathResult{};
        // Neither extreme route need satisfy both limits. An intermediate
        // time/fuel tradeoff can still be feasible, so check it exactly.
        return shortest_path_constrained(start, goal, fuel_available, step_budget);
    }

    // Minimum-step route subject to a patrol fuel budget. The ordinary shortest
    // path is lexicographic (steps, fuel) and can reject a slower, fuel-feasible
    // route. This state-space Dijkstra fixes that without making every tree 2-D.
    PathResult shortest_path_constrained(int start, int goal, int fuel_available, int step_budget = INF) const {
        PathResult out;
        if (!passable(start) || !passable(goal) || fuel_available < 0) return out;
        if (start == goal) { out.ok = true; out.steps = 0; out.fuel_used = 0; return out; }
        const int n = ncell();
        const int F = std::max(0, fuel_available);
        const int stride = F + 1;
        std::vector<int> dist((size_t)n * stride, INF);
        std::vector<int> prev_pos((size_t)n * stride, -1);
        std::vector<int> prev_fuel((size_t)n * stride, -1);
        std::vector<int> prev_dir((size_t)n * stride, -1);
        auto idx = [stride](int p, int f){ return (size_t)p * stride + f; };
        using Q = std::tuple<int,int,int>; // steps, pos, fuel-used
        std::priority_queue<Q, std::vector<Q>, std::greater<Q>> pq;
        dist[idx(start,0)] = 0;
        pq.push({0,start,0});
        int best_f = -1, best_s = INF;
        while (!pq.empty()) {
            auto [steps,p,f] = pq.top(); pq.pop();
            if (steps != dist[idx(p,f)]) continue;
            if (steps > step_budget || steps > best_s) continue;
            if (p == goal) { best_s = steps; best_f = f; break; }
            int sc = move_step_cost(p), fc = move_fuel_cost(p);
            if (sc >= INF/2 || fc >= INF/2 || f + fc > F) continue;
            for (auto [d,q] : neighbors(p)) {
                int ns = steps + sc, nf = f + fc;
                if (ns > step_budget) continue;
                auto k = idx(q,nf);
                if (ns < dist[k]) {
                    dist[k] = ns; prev_pos[k] = p; prev_fuel[k] = f; prev_dir[k] = d;
                    pq.push({ns,q,nf});
                }
            }
        }
        if (best_f < 0) return out;
        out.ok = true; out.steps = best_s; out.fuel_used = best_f;
        std::vector<int> rev;
        int p = goal, f = best_f;
        while (p != start || f != 0) {
            auto k = idx(p,f);
            int pp = prev_pos[k], pf = prev_fuel[k], d = prev_dir[k];
            if (pp < 0 || pf < 0 || d < 0) { out.ok=false; out.dirs.clear(); return out; }
            rev.push_back(d); p = pp; f = pf;
        }
        out.dirs.assign(rev.rbegin(), rev.rend());
        return out;
    }

private:
    const SolverInput& in_;
    mutable std::unordered_map<int, TreeResult> tree_cache_;
    mutable std::unordered_map<int, TreeResult> fuel_tree_cache_;
};

inline int choose_refuel_agent(const SolverInput& in, const HexMap& hm) {
    for (int i=0; i<(int)in.types.size(); ++i) if (in.types[i] == 1) return i;
    if (in.positions.empty()) return -1;
    long long best_score = (1LL<<60);
    int best = (int)in.positions.size() - 1;
    for (int i=0; i<(int)in.positions.size(); ++i) {
        auto tr = hm.shortest_tree(in.positions[i]);
        long long sum = 0;
        int cnt = 0;
        for (const auto& sp : in.spots) {
            if (sp.pos >= 0 && sp.pos < (int)tr.dist.size() && tr.dist[sp.pos] < INF/2) {
                sum += tr.dist[sp.pos];
                ++cnt;
            }
        }
        if (!cnt) sum = (1LL<<50);
        if (sum < best_score) { best_score=sum; best=i; }
    }
    return best;
}

} // namespace hx
