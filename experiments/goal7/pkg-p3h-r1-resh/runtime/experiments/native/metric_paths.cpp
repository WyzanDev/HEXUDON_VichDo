// Deterministic shortest paths ordered by price, duration, then fuel.
#include <algorithm>
#include <cstdint>
#include <functional>
#include <queue>
#include <tuple>
#include <vector>

extern "C" void metric_tree(int size, int source, const int* neighbors, const int* duration,
                            const int* fuel, const int* toll, int* times, int* fuels,
                            int* previous, int* directions) {
    using Cost = std::tuple<int64_t, int, int>;
    using Item = std::tuple<int64_t, int, int, int>;
    std::priority_queue<Item, std::vector<Item>, std::greater<Item>> queue;
    std::vector<int64_t> prices(size, INT64_MAX);
    std::fill_n(times, size, -1);
    std::fill_n(fuels, size, -1);
    std::fill_n(previous, size, -1);
    std::fill_n(directions, size, -1);
    prices[source] = 0;
    times[source] = fuels[source] = 0;
    queue.emplace(0, 0, 0, source);
    while (!queue.empty()) {
        const auto [price, time, used, pos] = queue.top();
        queue.pop();
        if (Cost{price, time, used} != Cost{prices[pos], times[pos], fuels[pos]}) continue;
        const int dt = duration[pos];
        const auto next_price = price + dt * (int64_t{12} + toll[pos]);
        const int next_time = time + dt;
        const int next_fuel = used + fuel[pos];
        for (int dir = 0; dir < 6; ++dir) {
            const int dest = neighbors[6 * pos + dir];
            if (dest < 0 || Cost{prices[dest], times[dest], fuels[dest]} <=
                            Cost{next_price, next_time, next_fuel}) continue;
            prices[dest] = next_price;
            times[dest] = next_time;
            fuels[dest] = next_fuel;
            previous[dest] = pos;
            directions[dest] = dir;
            queue.emplace(next_price, next_time, next_fuel, dest);
        }
    }
}
