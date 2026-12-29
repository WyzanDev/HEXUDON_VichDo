// Step 3 (goal7 pkg-cpp2, 25/11/2026): C++ port of hexudon.coordinated.coverage_seed (with insertion_cost and
// route_length). Same loop order, the same floating-point expressions in the same order (IEEE double, no fast-math),
// Python tuple ordering for sort / max, and rng.uniform drawn through a callback at exactly the reference's draws.
// Routes come from Python (router.route(a, b).time or None) through a callback, memoised per call.
#include <algorithm>
#include <cstdint>
#include <limits>
#include <unordered_map>
#include <vector>

typedef int (*RouteFn)(int source, int target, long long* time);
typedef int (*UniformFn)(double* value);

namespace {
struct Error {};
struct Insertion {
    double penalty;
    long long delta;
    int i, index, pos;
    bool operator<(const Insertion& o) const {
        if (penalty != o.penalty) return penalty < o.penalty;
        if (delta != o.delta) return delta < o.delta;
        if (i != o.i) return i < o.i;
        if (index != o.index) return index < o.index;
        return pos < o.pos;
    }
};
}

extern "C" int coverage_seed(int n_brands, const int* brand_values, const int* brand_known, const int* group_offsets,
                             const int* group_pos, int n_patrols, const int* patrol_agent, const int* patrol_pos,
                             int n_agents, long long steps, int mode, RouteFn route_cb, UniformFn uniform_cb,
                             int* out, int out_cap) {
    try {
        std::unordered_map<long long, std::pair<bool, long long>> memo;
        auto route = [&](int a, int b) -> std::pair<bool, long long> {
            const long long key = (long long)a * 1000003LL + b;
            auto it = memo.find(key);
            if (it != memo.end()) return it->second;
            long long t = 0;
            const int rc = route_cb(a, b, &t);
            if (rc < 0) throw Error();
            auto v = std::make_pair(rc == 1, t);
            memo.emplace(key, v);
            return v;
        };
        std::vector<std::vector<int>> rows(n_agents);
        std::vector<int> start(n_agents, -1);
        for (int j = 0; j < n_patrols; ++j) start[patrol_agent[j]] = patrol_pos[j];
        std::vector<char> remaining(n_brands, 1);
        int left = n_brands;
        const double inf = std::numeric_limits<double>::infinity();
        while (left > 0) {
            std::vector<double> lengths(n_agents, 0.0);
            std::vector<char> finite(n_agents, 1);
            std::vector<long long> ilength(n_agents, 0);
            for (int j = 0; j < n_patrols; ++j) {
                const int i = patrol_agent[j];
                int prev = start[i];
                bool ok = true;
                long long total = 0;
                for (int p : rows[i]) {  // every leg is queried (as the reference list comprehension does)
                    auto r = route(prev, p);
                    if (!r.first) ok = false;
                    else total += r.second;
                    prev = p;
                }
                finite[i] = ok;
                ilength[i] = total;
                lengths[i] = ok ? double(total) : inf;
            }
            struct Choice {
                bool known;
                double r1, r2, r3;
                long long neg_brand;
                int brand;
                Insertion best;
            };
            std::vector<Choice> choices;
            for (int b = 0; b < n_brands; ++b) {
                if (!remaining[b]) continue;
                std::vector<Insertion> insertions;
                for (int g = group_offsets[b]; g < group_offsets[b + 1]; ++g) {
                    const int pos = group_pos[g];
                    for (int j = 0; j < n_patrols; ++j) {
                        const int i = patrol_agent[j];
                        const std::vector<int>& row = rows[i];
                        for (int index = 0; index <= int(row.size()); ++index) {
                            const int before = index ? row[index - 1] : start[i];
                            auto first = route(before, pos);
                            if (!first.first) continue;
                            long long delta = first.second;
                            if (index < int(row.size())) {
                                const int after = row[index];
                                auto second = route(pos, after);
                                auto old = route(before, after);
                                if (!second.first || !old.first) continue;
                                delta += second.second - old.second;
                            }
                            // lengths[i] + delta <= steps (an inf length never passes)
                            if (!finite[i] || ilength[i] + delta > steps) continue;
                            const double load = double(ilength[i]) / double(std::max(1LL, steps));
                            double penalty = double(delta) * (1 + .3 * load);
                            if (mode >= 3) {
                                double u = 0;
                                if (uniform_cb(&u) < 0) throw Error();
                                penalty *= u;
                            }
                            insertions.push_back({penalty, delta, i, index, pos});
                        }
                    }
                }
                if (insertions.empty()) continue;
                std::sort(insertions.begin(), insertions.end());
                const Insertion best = insertions[0];
                const double regret = insertions.size() > 1 ? insertions[1].penalty - best.penalty : double(steps);
                const double rarity = 1.0 / double(group_offsets[b + 1] - group_offsets[b]);
                Choice c;
                c.known = !brand_known[b];
                c.neg_brand = -(long long)brand_values[b];
                c.brand = brand_values[b];
                c.best = best;
                if (mode % 3 == 0) { c.r1 = rarity; c.r2 = regret; c.r3 = -best.penalty; }
                else if (mode % 3 == 1) { c.r1 = regret; c.r2 = rarity; c.r3 = -best.penalty; }
                else { c.r1 = -best.penalty; c.r2 = rarity; c.r3 = regret; }
                choices.push_back(c);
            }
            if (choices.empty()) break;
            auto less = [](const Choice& a, const Choice& b) {
                if (a.known != b.known) return a.known < b.known;
                if (a.r1 != b.r1) return a.r1 < b.r1;
                if (a.r2 != b.r2) return a.r2 < b.r2;
                if (a.r3 != b.r3) return a.r3 < b.r3;
                if (a.neg_brand != b.neg_brand) return a.neg_brand < b.neg_brand;
                if (a.brand != b.brand) return a.brand < b.brand;
                return a.best < b.best;
            };
            size_t top = 0;  // max(): the first maximal element
            for (size_t x = 1; x < choices.size(); ++x)
                if (less(choices[top], choices[x])) top = x;
            const Choice& chosen = choices[top];
            rows[chosen.best.i].insert(rows[chosen.best.i].begin() + chosen.best.index, chosen.best.pos);
            for (int b = 0; b < n_brands; ++b)
                if (brand_values[b] == chosen.brand && remaining[b]) { remaining[b] = 0; --left; break; }
        }
        int w = 0;
        auto put = [&](int v) { if (w >= out_cap) throw Error(); out[w++] = v; };
        for (const auto& row : rows) {
            put(int(row.size()));
            for (int p : row) put(p);
        }
        return w;
    } catch (...) {
        return -1;
    }
}
