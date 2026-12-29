// Bounded open orienteering on the shortest-time closure of the pickup cells.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <numeric>
#include <unordered_map>
#include <utility>
#include <vector>

using Mask = uint64_t;
using Score = std::array<int, 3>;

struct Edge {
    int time = 0;
    int fuel = 0;
};

struct Label {
    int time;
    int fuel;
};

struct Column {
    Mask brands = 0;
    int portions = 0;
    int fuel = 0;
    std::vector<int> path;
    bool incumbent = false;
};

struct PatrolSearch {
    const std::vector<std::vector<Edge>>& edges;
    const std::vector<Mask>& brands;
    int steps, fuel_limit;
    uint64_t work_limit, work = 0;
    int upper = 0;
    bool complete = true;
    Mask reachable = 0;
    std::unordered_map<Mask, Label> labels;
    std::unordered_map<Mask, Column> columns;
    std::vector<int> path;

    PatrolSearch(const std::vector<std::vector<Edge>>& edges, const std::vector<Mask>& brands,
                 int steps, int fuel_limit, uint64_t work_limit)
        : edges(edges), brands(brands), steps(steps), fuel_limit(fuel_limit), work_limit(work_limit) {}

    void visit(Mask mask, int last, int time, int fuel, Mask covered) {
        if (work == work_limit) {
            complete = false;
            return;
        }
        ++work;
        const Mask key = (mask << 6) | last;
        auto [entry, inserted] = labels.try_emplace(key, Label{time, fuel});
        if (!inserted) {
            const Label old = entry->second;
            if (std::pair(old.time, old.fuel) <= std::pair(time, fuel)) return;
            entry->second = {time, fuel};
        }
        const int portions = static_cast<int>(path.size());
        upper = std::max(upper, portions);
        if (fuel <= fuel_limit) {
            auto [slot, fresh] = columns.try_emplace(covered);
            Column& saved = slot->second;
            if (fresh || std::pair(portions, -fuel) > std::pair(saved.portions, -saved.fuel))
                saved = {covered, portions, fuel, path, false};
        }
        Mask choices = reachable & ~mask;
        while (choices && complete) {
            const int next = __builtin_ctzll(choices);
            const Mask bit = Mask(1) << next;
            choices &= ~bit;
            const Edge edge = edges[last][next];
            if (edge.time > steps - time) continue;
            path.push_back(next);
            visit(mask | bit, next, time + edge.time, fuel + edge.fuel, covered | brands[next]);
            path.pop_back();
        }
    }

    std::vector<Column> run(const Column& incumbent) {
        for (int i = 0; i < int(brands.size()); ++i)
            if (edges.back()[i].time <= steps) reachable |= Mask(1) << i;
        visit(0, brands.size(), 0, 0, 0);
        if (!complete) upper = __builtin_popcountll(reachable);
        std::vector<Column> pool;
        pool.push_back(incumbent);
        for (auto& [covered, column] : columns) {
            if (column.portions > 0) pool.push_back(std::move(column));
        }
        std::sort(pool.begin(), pool.end(), [](const Column& a, const Column& b) {
            if (a.portions != b.portions) return a.portions > b.portions;
            if (a.incumbent != b.incumbent) return a.incumbent;
            return std::pair(a.fuel, a.brands) < std::pair(b.fuel, b.brands);
        });
        return pool;
    }
};

std::vector<int> cover_table(const std::vector<Column>& pool, int brands) {
    const size_t size = size_t(1) << brands;
    std::vector<int> table(size, -1);
    auto prefer = [&](int a, int b) {
        if (a < 0) return b;
        if (b < 0) return a;
        const auto key = [&](int i) {
            return std::pair(pool[i].portions, __builtin_popcountll(pool[i].brands));
        };
        return key(a) >= key(b) ? a : b;
    };
    for (int i = 0; i < int(pool.size()); ++i)
        table[pool[i].brands] = prefer(table[pool[i].brands], i);
    for (size_t bit = 1; bit < size; bit <<= 1)
        for (size_t block = 0; block < size; block += 2 * bit)
            for (size_t m = block; m < block + bit; ++m)
                table[m] = prefer(table[m], table[m + bit]);
    return table;
}

void remove_dominated(std::vector<Column>& pool, int brands) {
    if (brands > 20 || pool.size() < 256) return;
    auto table = cover_table(pool, brands);
    std::vector<Column> frontier;
    for (int i = 0; i < int(pool.size()); ++i)
        if (table[pool[i].brands] == i) frontier.push_back(std::move(pool[i]));
    pool = std::move(frontier);
}

struct TeamSearch {
    const std::vector<std::vector<Column>>& pools;
    const Mask known;
    uint64_t limit, work = 0;
    Score best;
    std::vector<int> order, remaining_portions, chosen, selected;
    std::vector<Mask> remaining_brands;
    std::vector<std::unordered_map<Mask, int>> memo;
    std::vector<int> last_cover;
    Mask target = 0;

    Score score(Mask covered, int portions) const {
        return {__builtin_popcountll(known | covered), __builtin_popcountll(covered), portions};
    }

    TeamSearch(const std::vector<std::vector<Column>>& pools, Mask known, Mask incumbent_brands,
               int incumbent, uint64_t limit, bool rescue)
        : pools(pools), known(known), limit(limit), best(score(incumbent_brands, incumbent)), order(pools.size()),
          remaining_portions(pools.size() + 1), chosen(pools.size()), selected(pools.size(), -1),
          remaining_brands(pools.size() + 1), memo(pools.size()) {
        std::iota(order.begin(), order.end(), 0);
        std::stable_sort(order.begin(), order.end(), [&](int i, int j) {
            return pools[i].size() < pools[j].size();
        });
        for (int depth = int(order.size()) - 1; depth >= 0; --depth) {
            const auto& pool = pools[order[depth]];
            remaining_portions[depth] = remaining_portions[depth + 1] + pool.front().portions;
            remaining_brands[depth] = remaining_brands[depth + 1];
            for (const auto& column : pool) remaining_brands[depth] |= column.brands;
        }
        target = remaining_brands.front();
        const int brands = target ? 64 - __builtin_clzll(target) : 0;
        if (rescue && brands <= 20) last_cover = cover_table(pools[order.back()], brands);
    }

    void visit(int depth, Mask covered, int portions, bool full_only) {
        if (full_only && (covered | remaining_brands[depth]) != target) return;
        if (score(covered | remaining_brands[depth], portions + remaining_portions[depth]) <= best) return;
        if (depth == int(pools.size())) {
            best = score(covered, portions);
            selected = chosen;
            return;
        }
        auto [slot, fresh] = memo[depth].try_emplace(covered, portions);
        if (!fresh && slot->second >= portions) return;
        slot->second = portions;
        const int patrol = order[depth];
        if (full_only && depth + 1 == int(pools.size())) {
            const int match = last_cover[target & ~covered];
            if (match >= 0 && work < limit) {
                ++work;
                chosen[patrol] = match;
                visit(depth + 1, target, portions + pools[patrol][match].portions, true);
            }
            return;
        }
        for (int i = 0; i < int(pools[patrol].size()) && work < limit; ++i) {
            const Column& column = pools[patrol][i];
            const int total = portions + column.portions;
            if (score(covered | remaining_brands[depth], total + remaining_portions[depth + 1]) <= best)
                break;
            ++work;
            chosen[patrol] = i;
            visit(depth + 1, covered | column.brands, total, full_only);
        }
    }

    void run() {
        if (!last_cover.empty()) {
            const uint64_t full_limit = limit;
            limit = (limit + 1) / 2;
            visit(0, 0, 0, true);
            const bool complete = work < limit;
            limit = full_limit;
            if (complete && best[1] == score(target, 0)[1]) return;
            for (auto& layer : memo) layer.clear();
        }
        visit(0, 0, 0, false);
    }
};

int main() {
    // Do not synchronize large benchmark matrices with stdio.
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    int patrols, points, steps, portions;
    Mask known, incumbent_brands;
    uint64_t work_limit;
    if (!(std::cin >> patrols >> points >> steps >> known >> incumbent_brands >> portions >> work_limit)
        || patrols < 1 || patrols > 16 || points < 1 || points > 57 || steps < 1 || !work_limit)
        return 2;
    std::vector<Mask> brands(points);
    for (Mask& brand : brands) std::cin >> brand;
    const Mask all_brands = std::accumulate(brands.begin(), brands.end(), Mask(0),
                                            [](Mask a, Mask b) { return a | b; });
    const int brand_count = all_brands ? 64 - __builtin_clzll(all_brands) : 0;
    const bool rescue = incumbent_brands != all_brands;
    std::vector<std::vector<Edge>> edges(points + 1, std::vector<Edge>(points));
    for (int i = 0; i < points; ++i)
        for (Edge& edge : edges[i]) std::cin >> edge.time >> edge.fuel;
    std::vector<std::vector<Column>> pools;
    for (int i = 0; i < patrols; ++i) {
        int fuel_limit;
        Column incumbent;
        incumbent.incumbent = true;
        std::cin >> fuel_limit >> incumbent.brands >> incumbent.portions;
        for (Edge& edge : edges.back()) std::cin >> edge.time >> edge.fuel;
        if (!std::cin) return 2;
        PatrolSearch search(edges, brands, steps, fuel_limit, work_limit);
        pools.push_back(search.run(incumbent));
        if (rescue) remove_dominated(pools.back(), brand_count);
        std::cout << search.work << ' ' << search.complete << ' ' << search.upper
                  << ' ' << pools.back().size() << '\n';
    }
    TeamSearch team(pools, known, incumbent_brands, portions, work_limit, rescue);
    team.run();
    for (int value : team.best) std::cout << value << ' ';
    std::cout << team.work << '\n';
    for (int i = 0; i < patrols; ++i) {
        const int selected = team.selected[i];
        if (selected < 0 || pools[i][selected].incumbent) {
            std::cout << "-1\n";
            continue;
        }
        const auto& path = pools[i][selected].path;
        std::cout << path.size();
        for (int p : path) std::cout << ' ' << p;
        std::cout << '\n';
    }
}
