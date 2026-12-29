// Search tanker schedules on a time-expanded grid with one credited fill per patrol.
#include <array>
#include <cstdint>
#include <iostream>
#include <limits>
#include <vector>

struct Cell {
    int duration, congestion;
    std::array<int, 6> neighbors;
};

struct Contact {
    int cell, patrol, reward;
};

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    int cells, steps, start, patrols, mandatory, count;
    if (!(std::cin >> cells >> steps >> start >> patrols >> mandatory >> count) ||
        cells < 1 || steps < 1 || start < 0 || start >= cells || patrols < 1 || patrols > 6)
        return 2;
    std::vector<Cell> grid(cells);
    for (auto& cell : grid) {
        std::cin >> cell.duration >> cell.congestion;
        for (int& dest : cell.neighbors) std::cin >> dest;
    }
    std::vector<std::vector<Contact>> contacts((steps + 1) * cells);
    for (int i = 0; i < count; ++i) {
        int t;
        Contact c;
        std::cin >> t >> c.cell >> c.patrol >> c.reward;
        if (t < 0 || t > steps || c.cell < 0 || c.cell >= cells || c.patrol < 0 || c.patrol >= patrols)
            return 2;
        contacts[t * cells + c.cell].push_back(c);
    }
    if (!std::cin) return 2;
    int terminal = -1;
    std::cin >> std::ws;
    if (!std::cin.eof() && (!(std::cin >> terminal) || terminal < 0 || terminal >= cells))
        return 2;

    const int masks = 1 << patrols;
    const int size = (steps + 1) * cells * masks;
    const int unreachable = std::numeric_limits<int>::min();
    std::vector<int> score(size, unreachable), previous(size, -1);
    std::vector<int8_t> action(size, -2);
    const auto index = [&](int t, int pos, int mask) { return (t * cells + pos) * masks + mask; };
    score[index(0, start, 0)] = 0;
    int best = -1;
    const auto push = [&](int source, int dest, int gain, int cmd) {
        const int value = score[source] + gain;
        if (value > score[dest]) {
            score[dest] = value;
            previous[dest] = source;
            action[dest] = cmd;
        }
    };

    for (int t = 0; t <= steps; ++t) {
        for (int pos = 0; pos < cells; ++pos) {
            const auto& cell = grid[pos];
            if (cell.duration < 1) continue;
            const auto& events = contacts[t * cells + pos];
            for (int mask = 0; mask < masks; ++mask) {
                const int state = index(t, pos, mask);
                if (score[state] == unreachable) continue;
                for (const auto& event : events) {
                    const int bit = 1 << event.patrol;
                    if (!(mask & bit))
                        push(state, index(t, pos, mask | bit), event.reward, -2);
                }
                if (t == steps) {
                    if ((terminal < 0 || pos == terminal) && (mask & mandatory) == mandatory &&
                        (best < 0 || score[state] > score[best]))
                        best = state;
                    continue;
                }
                push(state, index(t + 1, pos, mask), -cell.congestion, -1);
                if (t + cell.duration > steps) continue;
                for (int cmd = 0; cmd < 6; ++cmd) {
                    const int dest = cell.neighbors[cmd];
                    if (dest >= 0)
                        push(state, index(t + cell.duration, dest, mask),
                             -cell.congestion * cell.duration - 1, cmd);
                }
            }
        }
    }
    if (best < 0) {
        std::cout << "none\n";
        return 0;
    }
    std::vector<int> commands;
    for (int state = best; previous[state] >= 0; state = previous[state])
        if (action[state] >= -1) commands.push_back(action[state]);
    for (auto it = commands.rbegin(); it != commands.rend(); ++it)
        std::cout << *it << ' ';
    std::cout << '\n';
}
