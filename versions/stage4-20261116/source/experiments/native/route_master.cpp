// Restricted route selection under capped shared-stock rewards.
// Own HEXUDON adaptation of route-pool recombination, not a full VRP solver.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <vector>

using Score = std::array<long long, 5>;
struct Route { int fuel, local = 0; std::vector<int> points, access; };

struct Master {
    int cars, points, brands, previous_outside;
    uint64_t previous = 0, covered = 0, nodes = 0, node_limit;
    uint64_t work = 0, work_limit;
    bool cutoff = false;
    long long parts = 0, fuel = 0;
    std::vector<int> stock, brand, count, brand_count, selected, best_selected;
    std::vector<std::vector<Route>> pools;
    std::vector<std::vector<int>> remaining_visits;
    std::vector<uint64_t> remaining_brands;
    std::vector<long long> remaining_fuel;
    Score best;
    bool access_mode = false;
    std::vector<const Route*> active;

    bool charge(uint64_t units) {
        if (units > work_limit - work) { cutoff = true; return false; }
        work += units;
        return true;
    }

    long long access_cost() const {
        if (!access_mode) return 0;
        long long cost = 0;
        for (const auto* route : active) cost += route->local;
        for (int b = 0; b < brands; ++b) {
            int nearest = 10000;
            for (const auto* route : active) nearest = std::min(nearest, route->access[b]);
            cost += 2LL * nearest;
        }
        return cost;
    }

    Score score() const {
        return {previous_outside + __builtin_popcountll(previous | covered),
                __builtin_popcountll(covered), parts, -access_cost(), fuel};
    }

    void apply(const Route& route) {
        active.push_back(&route);
        fuel += route.fuel;
        for (int p : route.points) {
            if (count[p] < stock[p]) ++parts;
            if (count[p]++ == 0 && stock[p] > 0) {
                if (brand_count[brand[p]]++ == 0) covered |= 1ULL << brand[p];
            }
        }
    }

    void undo(const Route& route) {
        auto found = std::find(active.begin(), active.end(), &route);
        if (found == active.end()) throw std::runtime_error("Missing active route");
        active.erase(found);
        fuel -= route.fuel;
        for (int p : route.points) {
            if (--count[p] < stock[p]) --parts;
            if (count[p] == 0 && stock[p] > 0) {
                if (--brand_count[brand[p]] == 0) covered &= ~(1ULL << brand[p]);
            }
        }
    }

    Score upper(int depth) const {
        uint64_t all = covered | remaining_brands[depth];
        long long portions = 0;
        for (int p = 0; p < points; ++p)
            portions += std::min(stock[p], count[p] + remaining_visits[depth][p]);
        return {previous_outside + __builtin_popcountll(previous | all),
                __builtin_popcountll(all), portions, 0, fuel + remaining_fuel[depth]};
    }

    void improve_start() {
        // Deterministic coordinate ascent supplies a stronger feasible lower
        // bound before branch-and-bound. The same point-work budget applies.
        for (int pass = 0; pass < 3; ++pass) {
            bool changed = false;
            for (int offset = 0; offset < cars; ++offset) {
                int i = (offset + pass) % cars, old = selected[i], chosen = old;
                Score value = score();
                undo(pools[i][old]);
                for (int r = 0; r < int(pools[i].size()); ++r) {
                    if (!charge(2 * (pools[i][r].points.size() + 1))) {
                        apply(pools[i][old]);
                        return;
                    }
                    apply(pools[i][r]);
                    Score proposal = score();
                    if (proposal > value) { value = proposal; chosen = r; }
                    if (proposal > best) {
                        best = proposal; best_selected = selected; best_selected[i] = r;
                    }
                    undo(pools[i][r]);
                }
                selected[i] = chosen;
                apply(pools[i][chosen]);
                changed |= chosen != old;
            }
            if (!changed) break;
        }
    }

    void search(int depth) {
        if (nodes >= node_limit) { cutoff = true; return; }
        ++nodes;
        if (depth == cars) {
            Score value = score();
            if (value > best) { best = value; best_selected = selected; }
            return;
        }
        if (!charge(points + 1)) return;
        Score bound = upper(depth);
        if (bound <= best) return;
        if (bound[0] == best[0] && bound[1] == best[1] && cars - depth >= 2) {
            // Capped pickups have diminishing returns. Let every remaining
            // patrol take its largest marginal gain against the CURRENT counts;
            // competition between future patrols can only reduce that sum.
            long long marginal_upper = parts;
            for (int i = depth; i < cars; ++i) {
                int maximum = 0;
                for (const auto& route : pools[i]) {
                    if (!charge(route.points.size() + 1)) return;
                    int gain = 0;
                    for (int p : route.points) if (count[p] < stock[p]) ++gain;
                    maximum = std::max(maximum, gain);
                }
                marginal_upper += maximum;
            }
            bound[2] = std::min(bound[2], marginal_upper);
            if (bound <= best) return;
        }
        std::vector<std::pair<Score,int>> options;
        for (int r = 0; r < int(pools[depth].size()); ++r) {
            if (!charge(2 * (pools[depth][r].points.size() + 1))) return;
            apply(pools[depth][r]);
            options.push_back({score(), r});
            undo(pools[depth][r]);
            if (depth + 1 == cars && options.back().first > best) {
                selected[depth] = r;
                best = options.back().first;
                best_selected = selected;
            }
        }
        if (depth + 1 == cars) return;
        std::stable_sort(options.begin(), options.end(), [](const auto& a, const auto& b) {
            return a.first > b.first || (a.first == b.first && a.second < b.second);
        });
        for (const auto& option : options) {
            selected[depth] = option.second;
            const Route& route = pools[depth][option.second];
            apply(route);
            search(depth + 1);
            undo(route);
            if (cutoff) break;
        }
    }

    void run() {
        count.assign(points, 0); brand_count.assign(brands, 0);
        selected.assign(cars, 0); best_selected = selected;
        for (int i = 0; i < cars; ++i) apply(pools[i][0]);
        best = score();
        improve_start();
        for (int i = cars - 1; i >= 0; --i) undo(pools[i][selected[i]]);
        if (cutoff) return;
        remaining_visits.assign(cars + 1, std::vector<int>(points, 0));
        remaining_brands.assign(cars + 1, 0);
        remaining_fuel.assign(cars + 1, 0);
        for (int i = cars - 1; i >= 0; --i) {
            std::vector<int> reachable(points, 0);
            int maximum_fuel = 0;
            for (const auto& route : pools[i]) {
                maximum_fuel = std::max(maximum_fuel, route.fuel);
                for (int p : route.points) if (stock[p] > 0) reachable[p] = 1;
            }
            remaining_brands[i] = remaining_brands[i+1];
            remaining_fuel[i] = remaining_fuel[i+1] + maximum_fuel;
            for (int p = 0; p < points; ++p) {
                remaining_visits[i][p] = remaining_visits[i+1][p] + reachable[p];
                if (reachable[p]) remaining_brands[i] |= 1ULL << brand[p];
            }
        }
        search(0);
    }
};

int main() {
    try {
        Master master;
        if (!(std::cin >> master.cars >> master.points >> master.brands
                      >> master.previous_outside >> master.node_limit >> master.work_limit >> master.access_mode)) return 2;
        if (master.cars < 1 || master.cars > 16 || master.points < 0 ||
            master.brands < 0 || master.brands > 63 || master.node_limit < 1 || master.work_limit < 1) return 2;
        master.stock.resize(master.points); master.brand.resize(master.points);
        for (int& stock : master.stock) { std::cin >> stock; if (stock < 0) return 2; }
        for (int& brand : master.brand) { std::cin >> brand; if (brand < 0 || brand >= master.brands) return 2; }
        for (int b = 0; b < master.brands; ++b) {
            int yes; std::cin >> yes;
            if (yes) master.previous |= 1ULL << b;
        }
        master.pools.resize(master.cars);
        for (auto& pool : master.pools) {
            int size; std::cin >> size; if (size < 1) return 2;
            pool.resize(size);
            for (auto& route : pool) {
                int length; std::cin >> route.fuel >> length;
                if (master.access_mode) {
                    std::cin >> route.local;
                    route.access.resize(master.brands);
                    for (int& cost : route.access) { std::cin >> cost; if (cost < 0) return 2; }
                    if (route.local < 0) return 2;
                }
                if (route.fuel < 0 || length < 0 || length > master.points) return 2;
                std::vector<bool> seen(master.points, false);
                route.points.resize(length);
                for (int& p : route.points) {
                    std::cin >> p;
                    if (p < 0 || p >= master.points || seen[p]) return 2;
                    seen[p] = true;
                }
            }
        }
        if (!std::cin) return 2;
        master.run();
        for (int i = 0; i < 5; ++i)
            if (i != 3 || master.access_mode) std::cout << master.best[i] << ' ';
        std::cout << '\n';
        for (int r : master.best_selected) std::cout << r << ' ';
        std::cout << '\n' << master.nodes << ' ' << (!master.cutoff) << ' ' << master.work << '\n';
        return 0;
    } catch (...) { return 2; }
}
