// Step 3 (goal7 pkg-cpp2, 25/11/2026): C++ port of hexudon.coordinated.coverage_beam.
// Same loop order, memoisation, sort order (Python tuple comparison, reverse stable) and tie-breaks as the Python
// reference. Router queries go back to Python through two callbacks (leg = router.feasible, near = nearest time to a
// brand), memoised here per call exactly as the Python closures memoise them.
#include <algorithm>
#include <array>
#include <cstdint>
#include <map>
#include <tuple>
#include <unordered_map>
#include <vector>

typedef int (*LegFn)(int source, int target, int fuel, long long* out3);
typedef int (*NearFn)(int pos, int brand, long long* out1);

namespace {
using Mask = uint64_t;
using Vec = std::vector<long long>;
struct State {
    Mask mask;
    Vec pos, times, fuels;
    std::vector<Vec> goals;
};
using Score = std::array<long long, 4>;
struct Scored {
    Score score;
    State st;
};
bool state_less(const State& a, const State& b) {
    if (a.mask != b.mask) return a.mask < b.mask;
    if (a.pos != b.pos) return a.pos < b.pos;
    if (a.times != b.times) return a.times < b.times;
    if (a.fuels != b.fuels) return a.fuels < b.fuels;
    return a.goals < b.goals;
}
bool scored_less(const Scored& a, const Scored& b) {
    if (a.score != b.score) return a.score < b.score;
    return state_less(a.st, b.st);
}
struct Error {};
}

extern "C" int coverage_beam(int n_brands, int n_points, const int* points, const int* point_brand,
                             int n_patrols, const int* patrol_agent, int n_agents,
                             const long long* start_pos, const long long* start_fuel, long long steps,
                             unsigned long long init_mask, int width, int branches,
                             LegFn leg_cb, NearFn near_cb, long long* out, int out_cap) {
    try {
        const Mask full = n_brands >= 64 ? ~Mask(0) : ((Mask(1) << n_brands) - 1);
        struct Leg { bool ok; long long time, fuel; Mask mask; };
        std::map<std::tuple<long long, long long, long long>, Leg> legs;
        auto leg = [&](long long s, long long t, long long f) -> const Leg& {
            auto key = std::make_tuple(s, t, f);
            auto it = legs.find(key);
            if (it != legs.end()) return it->second;
            long long buf[3] = {0, 0, 0};
            const int rc = leg_cb(int(s), int(t), int(f), buf);
            if (rc < 0) throw Error();
            Leg value{rc == 1, buf[0], buf[1], Mask(buf[2])};
            return legs.emplace(key, value).first->second;
        };
        std::unordered_map<long long, std::pair<bool, long long>> near;
        auto nearest = [&](long long pos, int brand) -> std::pair<bool, long long> {
            const long long key = pos * 128 + brand;
            auto it = near.find(key);
            if (it != near.end()) return it->second;
            long long buf[1] = {0};
            const int rc = near_cb(int(pos), brand, buf);
            if (rc < 0) throw Error();
            auto value = std::make_pair(rc == 1, buf[0]);
            near.emplace(key, value);
            return value;
        };
        auto bound = [&](Mask mask, const Vec& positions, const Vec& times, Score& score) -> bool {
            long long worst = 0, total = 0;
            for (int b = 0; b < n_brands; ++b) {
                if (mask & (Mask(1) << b)) continue;
                bool have = false;
                long long earliest = 0;
                for (int j = 0; j < n_patrols; ++j) {
                    auto d = nearest(positions[j], b);
                    if (!d.first) continue;
                    const long long v = times[j] + d.second;
                    if (!have || v < earliest) earliest = v;
                    have = true;
                }
                if (!have) earliest = steps + 1;
                if (earliest > steps) return false;
                worst = std::max(worst, earliest);
                total += earliest;
            }
            long long st = 0;
            for (long long t : times) st += t;
            score = {(long long)__builtin_popcountll(mask), -worst, -total, -st};
            return true;
        };
        State initial;
        initial.mask = init_mask;
        initial.pos.assign(start_pos, start_pos + n_patrols);
        initial.times.assign(n_patrols, 0);
        initial.fuels.assign(start_fuel, start_fuel + n_patrols);
        initial.goals.assign(n_agents, Vec());
        std::vector<State> beam{initial}, terminal;
        for (int round = 0; round < n_brands; ++round) {
            std::map<std::tuple<Mask, Vec, Vec, Vec>, size_t> child_index;
            std::vector<Scored> children;
            for (const State& s : beam) {
                if (s.mask == full) {
                    terminal.push_back(s);
                    continue;
                }
                std::vector<Scored> expansions;
                for (int j = 0; j < n_patrols; ++j) {
                    const int i = patrol_agent[j];
                    for (int k = 0; k < n_points; ++k) {
                        if (s.mask & (Mask(1) << point_brand[k])) continue;
                        const long long pos = points[k];
                        const Leg& route = leg(s.pos[j], pos, s.fuels[j]);
                        if (!route.ok || s.times[j] + route.time > steps) continue;
                        Scored e;
                        e.st.pos = s.pos;
                        e.st.times = s.times;
                        e.st.fuels = s.fuels;
                        e.st.pos[j] = pos;
                        e.st.times[j] = s.times[j] + route.time;
                        e.st.fuels[j] = s.fuels[j] - route.fuel;
                        e.st.mask = s.mask | route.mask;
                        if (!bound(e.st.mask, e.st.pos, e.st.times, e.score)) continue;
                        e.st.goals = s.goals;
                        e.st.goals[i].push_back(pos);
                        expansions.push_back(std::move(e));
                    }
                }
                std::stable_sort(expansions.begin(), expansions.end(),
                                 [](const Scored& a, const Scored& b) { return scored_less(b, a); });
                const size_t take = std::min(expansions.size(), size_t(std::max(branches, 0)));
                for (size_t x = 0; x < take; ++x) {
                    auto key = std::make_tuple(expansions[x].st.mask, expansions[x].st.pos, expansions[x].st.times,
                                               expansions[x].st.fuels);
                    if (child_index.find(key) == child_index.end()) {
                        child_index.emplace(std::move(key), children.size());
                        children.push_back(std::move(expansions[x]));
                    }
                }
            }
            if (!terminal.empty() || children.empty()) break;
            std::stable_sort(children.begin(), children.end(),
                             [](const Scored& a, const Scored& b) { return scored_less(b, a); });
            beam.clear();
            const size_t take = std::min(children.size(), size_t(std::max(width, 0)));
            for (size_t x = 0; x < take; ++x) beam.push_back(std::move(children[x].st));
        }
        std::vector<State> candidates = terminal;
        candidates.insert(candidates.end(), beam.begin(), beam.end());
        auto sum = [](const Vec& v) { long long s = 0; for (long long x : v) s += x; return s; };
        std::stable_sort(candidates.begin(), candidates.end(), [&](const State& a, const State& b) {
            const long long ca = __builtin_popcountll(a.mask), cb = __builtin_popcountll(b.mask);
            if (ca != cb) return ca > cb;
            const long long sa = -sum(a.times), sb = -sum(b.times);
            if (sa != sb) return sa > sb;
            return b.goals < a.goals;
        });
        std::vector<const std::vector<Vec>*> unique;
        for (const State& s : candidates) {
            bool seen = false;
            for (auto* u : unique) if (*u == s.goals) { seen = true; break; }
            if (!seen) unique.push_back(&s.goals);
            if (unique.size() == 8) break;
        }
        int w = 0;
        auto put = [&](long long v) { if (w >= out_cap) throw Error(); out[w++] = v; };
        put((long long)unique.size());
        for (auto* g : unique)
            for (const Vec& row : *g) {
                put((long long)row.size());
                for (long long v : row) put(v);
            }
        return w;
    } catch (...) {
        return -1;
    }
}
