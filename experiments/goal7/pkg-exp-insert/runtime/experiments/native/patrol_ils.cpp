// Iterated ruin/repair on a resource-constrained open route.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <random>
#include <vector>

using Mask = uint64_t;
using Order = std::vector<int>;
using Rank = std::array<int, 6>;

struct Edge { int time, fuel; Mask pickups; };
struct Value { int time = 0, fuel = 0, portions = 0; Mask pickups = 0, brands = 0; };
struct Column { Value value; Order order; Rank rank; };

struct Search {
    int n, steps, fuel, keep, iterations;
    bool relocate;
    Mask initial, useful, prior, outside;
    std::vector<Mask> brand;
    std::vector<std::vector<Edge>> edges;
    std::vector<Edge> terminal;
    std::mt19937_64 rng;
    std::vector<Column> columns;

    Value evaluate(const Order& order) const {
        Value result;
        result.pickups = initial;
        int last = n;
        for (int target : order) {
            const Edge e = edges[last][target];
            result.time += e.time;
            result.fuel += e.fuel;
            result.pickups |= e.pickups;
            last = target;
        }
        if (!terminal.empty()) {
            const Edge tail = terminal[last];
            result.time += tail.time;
            result.fuel += tail.fuel;
            result.pickups |= tail.pickups;
        }
        Mask pickups = result.pickups & useful;
        result.portions = __builtin_popcountll(pickups);
        while (pickups) {
            const int point = __builtin_ctzll(pickups);
            pickups &= pickups - 1;
            result.brands |= brand[point];
        }
        return result;
    }

    bool feasible(const Value& value) const {
        return value.time <= steps && value.fuel <= fuel;
    }

    Rank rank(const Value& value, int mode = 0, int noise = 0) const {
        const int global = __builtin_popcountll(value.brands & ~prior);
        const int daily = __builtin_popcountll(value.brands & ~outside);
        const int local = __builtin_popcountll(value.brands);
        if (mode == 1) return {value.portions, global, daily, -value.time + noise, -value.fuel, local};
        if (mode == 2) return {global, daily, value.portions, -value.fuel + noise, -value.time, local};
        return {global, daily, value.portions, -value.time + noise, -value.fuel, local};
    }

    void retain(const Order& route, const Value& value) {
        const auto fitness = rank(value);
        if (int(columns.size()) == keep && fitness <= columns.back().rank) return;
        for (auto& c : columns) {
            if (c.value.pickups != value.pickups || c.order.back() != route.back()) continue;
            if (fitness <= c.rank) return;
            c = {value, route, fitness};
            std::stable_sort(columns.begin(), columns.end(),
                             [](const Column& a, const Column& b) { return a.rank > b.rank; });
            return;
        }
        columns.push_back({value, route, fitness});
        std::stable_sort(columns.begin(), columns.end(),
                         [](const Column& a, const Column& b) { return a.rank > b.rank; });
        if (int(columns.size()) > keep) columns.pop_back();
    }

    void polish(Order& route, int mode) {
        for (int pass = 0; pass < 3; ++pass) {
            Rank best = rank(evaluate(route), mode);
            int left = -1, right = -1;
            for (int i = 0; i + 1 < int(route.size()); ++i) {
                for (int j = i + 1; j < int(route.size()); ++j) {
                    std::reverse(route.begin() + i, route.begin() + j + 1);
                    const Value value = evaluate(route);
                    std::reverse(route.begin() + i, route.begin() + j + 1);
                    const auto fitness = rank(value, mode);
                    if (feasible(value) && fitness > best) {
                        best = fitness;
                        left = i;
                        right = j;
                    }
                }
            }
            if (left != -1) {
                std::reverse(route.begin() + left, route.begin() + right + 1);
                continue;
            }
            if (!relocate) return;
            Order chosen;
            const int size = route.size();
            for (int from = 0; from < size; ++from) {
                for (int length = 1; length <= 2 && from + length <= size; ++length) {
                    for (int to = 0; to <= size; ++to) {
                        if (from <= to && to <= from + length) continue;
                        Order moved = route;
                        if (to < from)
                            std::rotate(moved.begin() + to, moved.begin() + from, moved.begin() + from + length);
                        else
                            std::rotate(moved.begin() + from, moved.begin() + from + length, moved.begin() + to);
                        const Value value = evaluate(moved);
                        const Rank fitness = rank(value, mode);
                        if (feasible(value) && fitness > best) {
                            best = fitness;
                            chosen = std::move(moved);
                        }
                    }
                }
            }
            if (chosen.empty()) return;
            route = std::move(chosen);
        }
    }

    void fill(Order& route, int mode, bool diversify) {
        for (;;) {
            const Value base = evaluate(route);
            Mask explicit_visits = 0;
            for (int p : route) explicit_visits |= Mask(1) << p;
            int selected = -1, slot = -1;
            auto best = rank(base, mode);
            for (int p = 0; p < n; ++p) {
                if (explicit_visits & (Mask(1) << p)) continue;
                const int noise = diversify ? int(rng() % 7) : 0;
                for (int at = 0; at <= int(route.size()); ++at) {
                    const int from = at ? route[at - 1] : n;
                    const Edge first = edges[from][p];
                    const Edge second = at == int(route.size())
                        ? (terminal.empty() ? Edge{0, 0, 0} : terminal[p]) : edges[p][route[at]];
                    const Edge old = at == int(route.size())
                        ? (terminal.empty() ? Edge{0, 0, 0} : terminal[from]) : edges[from][route[at]];
                    if (base.time + first.time + second.time - old.time > steps ||
                        base.fuel + first.fuel + second.fuel - old.fuel > fuel) continue;
                    route.insert(route.begin() + at, p);
                    const Value value = evaluate(route);
                    route.erase(route.begin() + at);
                    const Rank fitness = rank(value, mode, noise);
                    if (fitness > best) {
                        best = fitness;
                        selected = p;
                        slot = at;
                    }
                }
            }
            if (selected == -1) return;
            route.insert(route.begin() + slot, selected);
        }
    }

    void run(Order seed) {
        while (!feasible(evaluate(seed)) && !seed.empty()) seed.pop_back();
        Order current = seed, best = seed;
        for (int turn = 0; turn < iterations; ++turn) {
            Order candidate = turn % 11 == 10 ? seed : current;
            if (turn % 29 == 28) candidate.clear();
            const int mode = turn % 7 == 5 ? 1 : (turn % 7 == 6 ? 2 : 0);
            if (turn && !candidate.empty()) {
                const int remove = std::min(int(candidate.size()), 1 + int(rng() % (1 + candidate.size() / 3)));
                for (int i = 0; i < remove; ++i)
                    candidate.erase(candidate.begin() + (rng() % candidate.size()));
            }
            polish(candidate, mode);
            fill(candidate, mode, turn > 0);
            polish(candidate, mode);
            fill(candidate, mode, false);
            const Value value = evaluate(candidate);
            if (!candidate.empty() && feasible(value)) retain(candidate, value);
            if (rank(value) > rank(evaluate(best))) best = candidate;
            if (rank(value, mode) >= rank(evaluate(current), mode) || turn % 5 == 0)
                current = candidate;
            if (turn % 17 == 16) current = best;
        }
    }
};

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    Search search;
    uint64_t seed;
    int size;
    if (!(std::cin >> search.n >> search.steps >> search.fuel >> search.iterations >> search.keep >> search.relocate
          >> search.initial >> search.useful >> search.prior >> search.outside >> seed >> size)
        || search.n < 1 || search.n > 63 || size < 0 || size > search.n) return 2;
    search.rng.seed(seed);
    search.brand.resize(search.n);
    for (Mask& value : search.brand) std::cin >> value;
    search.edges.assign(search.n + 1, std::vector<Edge>(search.n));
    for (auto& row : search.edges)
        for (Edge& e : row) std::cin >> e.time >> e.fuel >> e.pickups;
    Order route(size);
    for (int& p : route) std::cin >> p;
    if (!std::cin) return 2;
    // Optional costs from each point (then the start) to a fixed endpoint.
    std::cin >> std::ws;
    if (!std::cin.eof()) {
        search.terminal.resize(search.n + 1);
        for (Edge& e : search.terminal)
            if (!(std::cin >> e.time >> e.fuel >> e.pickups)) return 2;
    }
    search.run(route);
    for (const auto& c : search.columns) {
        std::cout << c.order.size();
        for (int p : c.order) std::cout << ' ' << p;
        std::cout << '\n';
    }
}
