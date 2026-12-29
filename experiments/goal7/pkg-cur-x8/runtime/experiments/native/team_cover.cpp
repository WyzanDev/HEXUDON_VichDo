// Team brand cover on the shortest-time closure of the pickup cells.
//
// For every patrol, enumerate the point sets it can visit within the day (forward Held-Karp labels keyed
// by visited set and last point). Feasible sets are downward closed, so a fleet covers a set of brands iff
// the brands can be split among the patrols with every patrol's share feasible. A depth-first search
// assigns one brand at a time, most constrained brand first, checks each grown share with one hash lookup
// and bounds on the fleet's fuel use. Brands nobody can still take are dropped; the allowed number of
// drops grows until a fleet exists. Fuel compression keeps only the fastest label per (set, last) and
// two orders per set, so a completed search is a resource certificate only when fuel is proportional to
// time. Other networks still produce useful feasible routes, but must not certify infeasibility.
//
// Fuel enters through fleet modes. A mode gives every patrol a start delay and a fuel budget. A hard
// budget must hold the whole route; a soft one only charges a penalty for routes that need more fuel than
// the patrol holds, leaving the meeting to the tanker planner.
//
// Input, command "solve":
//   solve P n T state_limit node_limit max_solutions max_drop levels
//   brand bit index of each point (n values)
//   n rows of n travel times, then n rows of n fuel costs
//   per patrol: n start->point times, n start->point fuel costs
//   M, then per mode: P triples "delay budget hard"
//   delay must lie in [0,T], budget must be nonnegative, and hard must be 0 or 1.
// Output:
//   per patrol: states complete feasible_sets reachable_points resource_exact
//   line: solutions nodes search_complete
//   per solution: line "mode cost dropped", then per patrol "time fuel k p1..pk"
// Per mode, solutions are reported for `levels` consecutive drop budgets, starting at the first one that
// has any: a fleet that gives up one more brand can need fewer tanker meetings.
//
// Input, command "evaluate" (many day-start states on one road network):
//   evaluate P n T state_limit node_limit max_drop fuel_limit
//   brands, time rows and fuel rows as above
//   S, then per distinct start cell: n start->point times, n start->point fuel costs
//   Q, then per query: P pairs "start_index fuel"
// Output per query: "missed_without_refuel missed_with_one_refuel exact", the fewest brands missed when
// every patrol runs on the fuel it holds, and when one patrol (the best choice) gets a full tank. Values
// are capped at max_drop + 1.
#include <algorithm>
#include <cstdint>
#include <iostream>
#include <string>
#include <tuple>
#include <vector>

using Mask = uint64_t;

struct Label {
    int time, fuel;
    int parent;  // previous last point, or -1 for the start
};

struct Way {
    int time, fuel, last;
};

struct Ways {
    Way fast, lean;  // least time, least fuel
};

// Open-addressing table for nonzero 64-bit keys. The enumeration inserts and probes millions of labels, and
// the node-based standard map spent most of the handoff's time there.
template <typename Value>
class FlatMap {
    std::vector<Mask> keys;
    std::vector<Value> values;
    size_t count = 0, mask = 0;

    static size_t mix(Mask x) {
        x ^= x >> 33;
        x *= 0xff51afd7ed558ccdULL;
        x ^= x >> 33;
        x *= 0xc4ceb9fe1a85ec53ULL;
        x ^= x >> 33;
        return size_t(x);
    }

    void grow() {
        std::vector<Mask> old_keys;
        std::vector<Value> old_values;
        old_keys.swap(keys);
        old_values.swap(values);
        const size_t capacity = old_keys.empty() ? 1024 : old_keys.size() * 2;
        keys.assign(capacity, 0);
        values.assign(capacity, Value{});
        mask = capacity - 1;
        count = 0;
        for (size_t i = 0; i < old_keys.size(); ++i)
            if (old_keys[i]) *emplace(old_keys[i], old_values[i]).first = old_values[i];
    }

public:
    size_t size() const { return count; }

    const Value* find(Mask key) const {
        if (keys.empty()) return nullptr;
        for (size_t i = mix(key) & mask;; i = (i + 1) & mask) {
            if (keys[i] == key) return &values[i];
            if (!keys[i]) return nullptr;
        }
    }

    // Returns the slot and whether the key was new. The pointer is valid until the next insertion.
    std::pair<Value*, bool> emplace(Mask key, const Value& value) {
        if ((count + 1) * 10 >= keys.size() * 6) grow();
        for (size_t i = mix(key) & mask;; i = (i + 1) & mask) {
            if (keys[i] == key) return {&values[i], false};
            if (!keys[i]) {
                keys[i] = key;
                values[i] = value;
                ++count;
                return {&values[i], true};
            }
        }
    }

    template <typename Visit>
    void each(Visit visit) const {
        for (size_t i = 0; i < keys.size(); ++i)
            if (keys[i]) visit(keys[i], values[i]);
    }
};

struct Patrol {
    std::vector<int> start_time, start_fuel;
    FlatMap<Label> labels;  // (set << 6) | last
    FlatMap<Ways> sets;
    bool complete = true;
    bool resource_exact = true;
    uint64_t states = 0;
    int reachable = 0;
};

struct Mode {
    int delay, budget, hard;
};

static int n, T;
static std::vector<int> brand_of;
static std::vector<std::vector<int>> times, fuels;

// A deliberately conservative certificate: fastest-time labels preserve all fuel feasibility only if
// every arc (including the start row) uses the same fuel/time ratio. Zero-time arcs must use zero fuel.
static bool proportional_resources(const Patrol& p) {
    int unit_time = 0, unit_fuel = 0;
    auto check = [&](int time, int fuel) {
        if (time == 0) return fuel == 0;
        if (!unit_time) { unit_time = time; unit_fuel = fuel; }
        return int64_t(fuel) * unit_time == int64_t(time) * unit_fuel;
    };
    for (int i = 0; i < n; ++i) {
        if (!check(p.start_time[i], p.start_fuel[i])) return false;
        for (int j = 0; j < n; ++j)
            if (!check(times[i][j], fuels[i][j])) return false;
    }
    return true;
}

static void enumerate(Patrol& p, uint64_t state_limit) {
    p.resource_exact = proportional_resources(p);
    std::vector<Mask> layer, next;
    Mask reach = 0;
    for (int i = 0; i < n; ++i)
        if (p.start_time[i] <= T) {
            reach |= Mask(1) << i;
            const Mask key = ((Mask(1) << i) << 6) | i;
            p.labels.emplace(key, Label{p.start_time[i], p.start_fuel[i], -1});
            layer.push_back(key);
        }
    p.reachable = __builtin_popcountll(reach);
    p.states = layer.size();
    while (!layer.empty() && p.complete) {
        next.clear();
        for (const Mask key : layer) {
            const Mask set = key >> 6;
            const int last = int(key & 63);
            const Label label = *p.labels.find(key);
            Mask choices = reach & ~set;
            while (choices) {
                const int to = __builtin_ctzll(choices);
                choices &= choices - 1;
                const int time = label.time + times[last][to];
                if (time > T) continue;
                const int fuel = label.fuel + fuels[last][to];
                const Mask key2 = ((set | (Mask(1) << to)) << 6) | to;
                auto [slot, fresh] = p.labels.emplace(key2, Label{time, fuel, last});
                if (fresh) {
                    next.push_back(key2);
                    ++p.states;
                } else if (std::pair(time, fuel) < std::pair(slot->time, slot->fuel)) {
                    *slot = {time, fuel, last};
                }
            }
            if (p.states >= state_limit) {
                p.complete = false;
                break;
            }
        }
        layer.swap(next);
    }
    // Ties fall to the smaller last point, so the chosen orders do not depend on table layout.
    p.labels.each([&](Mask key, const Label& label) {
        const Mask set = key >> 6;
        const Way way{label.time, label.fuel, int(key & 63)};
        auto [slot, fresh] = p.sets.emplace(set, Ways{way, way});
        if (fresh) return;
        if (std::tuple(way.time, way.fuel, way.last) < std::tuple(slot->fast.time, slot->fast.fuel, slot->fast.last))
            slot->fast = way;
        if (std::tuple(way.fuel, way.time, way.last) < std::tuple(slot->lean.fuel, slot->lean.time, slot->lean.last))
            slot->lean = way;
    });
}

static std::vector<int> path_of(const Patrol& p, Mask set, int last) {
    std::vector<int> path;
    while (set) {
        path.push_back(last);
        const Label label = *p.labels.find((set << 6) | last);
        set &= ~(Mask(1) << last);
        last = label.parent;
    }
    std::reverse(path.begin(), path.end());
    return path;
}

struct Fleet {
    long cost;
    int mode, dropped;
    std::vector<Mask> sets;
    std::vector<Way> ways;
};

struct Option {
    long delta;
    int patrol;
    Mask set;
    long cost;
    Way way;
};

struct Search {
    std::vector<const Patrol*> patrols;
    const std::vector<std::vector<int>>& points_of;  // brand -> points
    uint64_t node_limit;
    size_t max_solutions;
    uint64_t nodes = 0, total_nodes = 0;
    bool complete = true, all_complete = true;
    int budget = 0, mode_index = 0;
    const std::vector<Mode>* mode = nullptr;
    std::vector<Mask> share;
    std::vector<long> share_cost;
    std::vector<Way> share_way;
    std::vector<Fleet> fleets;  // sorted by cost, at most max_solutions per drop budget
    std::vector<Fleet> reported;

    int fewest = 0;  // coverage-only search: fewest drops found so far

    Search(std::vector<const Patrol*> patrols, const std::vector<std::vector<int>>& points_of,
           uint64_t node_limit, size_t max_solutions)
        : patrols(std::move(patrols)), points_of(points_of), node_limit(node_limit),
          max_solutions(max_solutions) {}

    // Cost of a share under the current mode, or -1 when the patrol cannot run it.
    long price(int p, const Ways& ways, Way& way) const {
        const Mode& m = (*mode)[p];
        const int limit = T - m.delay;
        if (ways.fast.time > limit) return -1;
        if (!m.hard) {
            way = ways.lean.time <= limit ? ways.lean : ways.fast;
            return (way.fuel > m.budget ? 10000L + 20L * (way.fuel - m.budget) : 0L) + way.fuel;
        }
        if (ways.lean.time <= limit && ways.lean.fuel <= m.budget) way = ways.lean;
        else if (ways.fast.fuel <= m.budget) way = ways.fast;
        else return -1;
        return way.fuel;
    }

    void options(int brand, std::vector<Option>& out) const {
        out.clear();
        for (size_t p = 0; p < patrols.size(); ++p)
            for (const int point : points_of[brand]) {
                const Mask set = share[p] | (Mask(1) << point);
                const Ways* found = patrols[p]->sets.find(set);
                if (found == nullptr) continue;
                Way way;
                const long cost = price(int(p), *found, way);
                if (cost < 0) continue;
                out.push_back({cost - share_cost[p], int(p), set, cost, way});
            }
    }

    void record(long cost, int dropped) {
        Fleet fleet{cost, mode_index, dropped, share, share_way};
        const auto place = std::lower_bound(fleets.begin(), fleets.end(), fleet, [](const Fleet& a, const Fleet& b) {
            return a.cost < b.cost;
        });
        fleets.insert(place, std::move(fleet));
        if (fleets.size() > max_solutions) fleets.pop_back();
    }

    void visit(Mask uncovered, int dropped, long cost) {
        if (!complete) return;
        if (++nodes > node_limit) {
            complete = false;
            return;
        }
        if (fleets.size() == max_solutions && cost >= fleets.back().cost) return;
        if (!uncovered) {
            record(cost, dropped);
            return;
        }
        // Most constrained brand first; brands without any option can only be dropped.
        std::vector<Option> best, current;
        int chosen = -1;
        Mask hopeless = 0;
        for (Mask rest = uncovered; rest; rest &= rest - 1) {
            const int brand = __builtin_ctzll(rest);
            options(brand, current);
            if (current.empty()) {
                hopeless |= Mask(1) << brand;
                continue;
            }
            if (chosen < 0 || current.size() < best.size()) {
                chosen = brand;
                best.swap(current);
            }
        }
        if (hopeless) {
            const int lost = __builtin_popcountll(hopeless);
            if (dropped + lost <= budget) visit(uncovered & ~hopeless, dropped + lost, cost);
            return;
        }
        std::sort(best.begin(), best.end(), [](const Option& a, const Option& b) {
            return a.delta != b.delta ? a.delta < b.delta : a.patrol < b.patrol;
        });
        const Mask rest = uncovered & ~(Mask(1) << chosen);
        for (const Option& option : best) {
            const int p = option.patrol;
            const Mask old_set = share[p];
            const long old_cost = share_cost[p];
            const Way old_way = share_way[p];
            share[p] = option.set;
            share_cost[p] = option.cost;
            share_way[p] = option.way;
            visit(rest, dropped, cost + option.delta);
            share[p] = old_set;
            share_cost[p] = old_cost;
            share_way[p] = old_way;
        }
        if (dropped < budget) visit(rest, dropped + 1, cost);
    }

    // Fewest drops under the current mode by branch and bound; `fewest` holds the answer.
    void cover(Mask uncovered, int dropped) {
        if (dropped >= fewest || !complete) return;
        if (++nodes > node_limit) {
            complete = false;
            return;
        }
        if (!uncovered) {
            fewest = dropped;
            return;
        }
        std::vector<Option> best, current;
        int chosen = -1;
        Mask hopeless = 0;
        for (Mask rest = uncovered; rest; rest &= rest - 1) {
            const int brand = __builtin_ctzll(rest);
            options(brand, current);
            if (current.empty()) {
                hopeless |= Mask(1) << brand;
                continue;
            }
            if (chosen < 0 || current.size() < best.size()) {
                chosen = brand;
                best.swap(current);
            }
        }
        if (hopeless) {
            cover(uncovered & ~hopeless, dropped + __builtin_popcountll(hopeless));
            return;
        }
        std::sort(best.begin(), best.end(), [](const Option& a, const Option& b) {
            return a.delta != b.delta ? a.delta < b.delta : a.patrol < b.patrol;
        });
        const Mask rest = uncovered & ~(Mask(1) << chosen);
        for (const Option& option : best) {
            const int p = option.patrol;
            const Mask old_set = share[p];
            const long old_cost = share_cost[p];
            share[p] = option.set;
            share_cost[p] = option.cost;
            cover(rest, dropped);
            share[p] = old_set;
            share_cost[p] = old_cost;
        }
        cover(rest, dropped + 1);
    }

    int fewest_missed(Mask target, int cap, const std::vector<Mode>& current) {
        mode = &current;
        share.assign(patrols.size(), 0);
        share_cost.assign(patrols.size(), 0);
        share_way.assign(patrols.size(), Way{0, 0, -1});
        nodes = 0;
        complete = true;
        fewest = cap + 1;
        cover(target, 0);
        all_complete = all_complete && complete;
        return fewest;
    }

    // Returns the fewest brands missed under this mode, or -1 when none was found.
    int run(Mask target, int max_drop, int levels, int index, const std::vector<Mode>& current) {
        mode = &current;
        mode_index = index;
        share.assign(patrols.size(), 0);
        share_cost.assign(patrols.size(), 0);
        share_way.assign(patrols.size(), Way{0, 0, -1});
        // Branch and bound gives the fewest drops directly; fleets are then listed from that budget on.
        const int first = fewest_missed(target, max_drop, current);
        total_nodes += nodes;
        if (first > max_drop) return -1;
        for (budget = first; budget <= max_drop && levels > 0; ++budget, --levels) {
            share.assign(patrols.size(), 0);
            share_cost.assign(patrols.size(), 0);
            fleets.clear();
            nodes = 0;
            complete = true;
            visit(target, 0, 0);
            total_nodes += nodes;
            all_complete = all_complete && complete;
            reported.insert(reported.end(), fleets.begin(), fleets.end());
        }
        return first;
    }
};

static bool read_network(Mask& target, std::vector<std::vector<int>>& points_of) {
    brand_of.resize(n);
    points_of.assign(64, {});
    for (int i = 0; i < n; ++i) {
        std::cin >> brand_of[i];
        if (!std::cin || brand_of[i] < 0 || brand_of[i] > 63) return false;
        target |= Mask(1) << brand_of[i];
        points_of[brand_of[i]].push_back(i);
    }
    times.assign(n, std::vector<int>(n));
    fuels.assign(n, std::vector<int>(n));
    for (auto& row : times)
        for (int& value : row) std::cin >> value;
    for (auto& row : fuels)
        for (int& value : row) std::cin >> value;
    return bool(std::cin);
}

static void read_start(Patrol& p) {
    p.start_time.resize(n);
    p.start_fuel.resize(n);
    for (int& value : p.start_time) std::cin >> value;
    for (int& value : p.start_fuel) std::cin >> value;
}

static int evaluate(int count) {
    int max_drop, fuel_limit, starts, queries;
    uint64_t state_limit, node_limit;
    if (!(std::cin >> state_limit >> node_limit >> max_drop >> fuel_limit)) return 2;
    Mask target = 0;
    std::vector<std::vector<int>> points_of;
    if (!read_network(target, points_of) || !(std::cin >> starts) || starts < 1) return 2;
    std::vector<Patrol> tables(starts);
    for (Patrol& p : tables) {
        read_start(p);
        if (!std::cin) return 2;
        enumerate(p, state_limit);
    }
    if (!(std::cin >> queries)) return 2;
    for (int q = 0; q < queries; ++q) {
        std::vector<const Patrol*> fleet(count);
        std::vector<Mode> mode(count);
        bool exact = true;
        for (int i = 0; i < count; ++i) {
            int start, fuel;
            if (!(std::cin >> start >> fuel) || start < 0 || start >= starts) return 2;
            fleet[i] = &tables[start];
            exact = exact && tables[start].complete && tables[start].resource_exact;
            mode[i] = {0, fuel, 1};
        }
        Search search(fleet, points_of, node_limit, 1);
        const int plain = search.fewest_missed(target, max_drop, mode);
        int helped = plain;
        for (int i = 0; i < count && helped > 0; ++i) {
            if (mode[i].budget >= fuel_limit) continue;
            const int held = mode[i].budget;
            mode[i].budget = fuel_limit;
            helped = std::min(helped, search.fewest_missed(target, helped - 1, mode));
            mode[i].budget = held;
        }
        std::cout << plain << ' ' << helped << ' ' << (exact && search.all_complete) << '\n';
    }
    return 0;
}

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    std::string command;
    int count, max_drop, levels, modes;
    uint64_t state_limit, node_limit;
    size_t max_solutions;
    if (!(std::cin >> command >> count >> n >> T) || count < 1 || count > 16 || n < 1 || n > 57 || T < 1)
        return 2;
    if (command == "evaluate") return evaluate(count);
    if (command != "solve" || !(std::cin >> state_limit >> node_limit >> max_solutions >> max_drop >> levels)
        || !max_solutions)
        return 2;
    Mask target = 0;
    std::vector<std::vector<int>> points_of;
    if (!read_network(target, points_of)) return 2;
    std::vector<Patrol> patrols(count);
    for (Patrol& p : patrols) read_start(p);
    if (!(std::cin >> modes) || modes < 1) return 2;
    std::vector<std::vector<Mode>> all_modes(modes, std::vector<Mode>(count));
    for (auto& mode : all_modes)
        for (Mode& m : mode) {
            if (!(std::cin >> m.delay >> m.budget >> m.hard) || m.delay < 0 || m.delay > T
                || m.budget < 0 || (m.hard != 0 && m.hard != 1)) return 2;
        }
    if (!std::cin) return 2;
    std::vector<const Patrol*> fleet;
    for (Patrol& p : patrols) {
        enumerate(p, state_limit);
        fleet.push_back(&p);
        std::cout << p.states << ' ' << p.complete << ' ' << p.sets.size() << ' ' << p.reachable
                  << ' ' << p.resource_exact << '\n';
    }
    Search search(fleet, points_of, node_limit, max_solutions);
    // A mode is only searched down to the best coverage seen so far plus the requested levels.
    int best = max_drop;
    for (int i = 0; i < modes; ++i) {
        const int first = search.run(target, std::min(max_drop, best + levels - 1), levels, i, all_modes[i]);
        if (first >= 0) best = std::min(best, first);
    }
    std::cout << search.reported.size() << ' ' << search.total_nodes << ' ' << search.all_complete << '\n';
    for (const Fleet& fleet_found : search.reported) {
        std::cout << fleet_found.mode << ' ' << fleet_found.cost << ' ' << fleet_found.dropped << '\n';
        for (size_t i = 0; i < patrols.size(); ++i) {
            if (!fleet_found.sets[i]) {
                std::cout << "0 0 0\n";
                continue;
            }
            const Way way = fleet_found.ways[i];
            const auto path = path_of(patrols[i], fleet_found.sets[i], way.last);
            std::cout << way.time << ' ' << way.fuel << ' ' << path.size();
            for (int point : path) std::cout << ' ' << point;
            std::cout << '\n';
        }
    }
}
