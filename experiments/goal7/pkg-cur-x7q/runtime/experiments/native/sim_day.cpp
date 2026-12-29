// Native frame-free HEXUDON day simulation (R16s, 19/11/2026). Same rules and check order as
// hexudon/simulator.py:_simulate_day_reference; errors are returned as codes and rebuilt in Python.
#include <cstdint>
#include <vector>
extern "C" int sim_day(int ncells, const int* neighbors, const int* terrain, const int* road_status,
                       int ncars, const int* kinds, int* pos, int* fuel, int limit, int steps,
                       const int* offsets, const int* commands, int* stock, int* traffic_order, int* traffic,
                       int* ntraffic, int* error_info, int* servings_out) {
    // terrain: 0 plain, 1 road, 2 mountain, 3 pond; road_status: 0/1/2 or -1 invalid.
    std::vector<int> index(ncars, 0), remaining(ncars, 0), dest(ncars, 0), cost_fuel(ncars, 0);
    std::vector<std::vector<char>> visited(ncars, std::vector<char>(ncells, 0));
    int servings = 0, nt = 0;
    std::vector<int> tanker_cells;
    auto refuel = [&]() {
        tanker_cells.clear();
        for (int i = 0; i < ncars; ++i) if (kinds[i] == 1) tanker_cells.push_back(pos[i]);
        if (tanker_cells.empty()) return;
        for (int i = 0; i < ncars; ++i) if (kinds[i] == 0)
            for (int c : tanker_cells) if (pos[i] == c) { fuel[i] = limit; break; }
    };
    for (int step = 0; step < steps; ++step) {
        refuel();
        for (int i = 0; i < ncars; ++i) {
            if (remaining[i] == 0 && index[i] < offsets[i + 1] - offsets[i]) {
                int command = commands[offsets[i] + index[i]];
                index[i] += 1;
                int duration, d, f;
                if (command < 0) { duration = -command; d = pos[i]; f = 0; }
                else {
                    d = neighbors[6 * pos[i] + command];
                    if (d < 0) { error_info[0] = 1; error_info[1] = i; error_info[2] = step; error_info[3] = command;
                                 error_info[4] = pos[i]; return 1; }
                    int t = terrain[pos[i]];
                    if (t == 0) { duration = 2; f = 1; }
                    else if (t == 2) { duration = 3; f = 2; }
                    else if (t == 1) {
                        int s = road_status[pos[i]];
                        if (s < 0 || s > 2) { error_info[0] = 4; error_info[1] = pos[i]; return 1; }
                        duration = s == 0 ? 1 : s == 1 ? 2 : 4; f = 2;
                    } else { error_info[0] = 4; error_info[1] = pos[i]; return 1; }
                    if (kinds[i] == 1) f = 0;
                }
                if (step + duration > steps) { error_info[0] = 2; error_info[1] = i; error_info[2] = step; return 1; }
                if (fuel[i] < f) { error_info[0] = 3; error_info[1] = i; error_info[2] = step; return 1; }
                remaining[i] = duration; dest[i] = d; cost_fuel[i] = f;
            }
            if (terrain[pos[i]] == 1) {
                if (traffic[pos[i]] == 0) traffic_order[nt++] = pos[i];
                traffic[pos[i]] += 1;
            }
        }
        for (int i = 0; i < ncars; ++i) if (remaining[i]) {
            remaining[i] -= 1;
            if (remaining[i] == 0) { pos[i] = dest[i]; fuel[i] -= cost_fuel[i]; }
        }
        refuel();
        for (int i = 0; i < ncars; ++i) if (kinds[i] == 0) {
            int p = pos[i];
            if (stock[p] >= 0 && !visited[i][p]) {
                visited[i][p] = 1;
                if (stock[p] > 0) { stock[p] -= 1; servings += 1; }
            }
        }
    }
    for (int i = 0; i < ncars; ++i) if (index[i] != offsets[i + 1] - offsets[i]) { error_info[0] = 5; *ntraffic = nt; return 1; }
    *ntraffic = nt; *servings_out = servings;
    return 0;
}
