// x6 S1: native capture ("trace") day simulation. Same rules, check order and error codes as sim_day.cpp /
// hexudon/simulator.py. Integer only. Besides the final state it emits the per-step trace (positions, fuel,
// servings, distinct brands, collected cells) that simulator.py turns into the capture frames, and the observed
// patrol/tanker co-location meetings (route_master.observed_rendezvous), all in the exact order of the Python code.
#include <cstdint>
#include <vector>

extern "C" int sim_day_trace(int ncells, const int* neighbors, const int* terrain, const int* road_status,
                             const int* stock0, const int* brand_idx, int nbrands, const int* spot_pos, int nspots,
                             int ncars, const int* kinds, const int* pos0, const int* fuel0, int limit, int steps,
                             const int* offsets, const int* commands,
                             int* tpos, int* tfuel, int* tserv, int* ttypes, int* tcn, int* coll,
                             int* traffic_pos, int* traffic_cnt, int* stock_out,
                             int* meet, int meet_cap, int* res, int* error_info) {
    // res: 0 ntraffic, 1 servings, 2 ncollected, 3 nmeetings, 4 meeting overflow flag
    std::vector<int> pos(pos0, pos0 + ncars), fuel(fuel0, fuel0 + ncars);
    std::vector<int> index(ncars, 0), remaining(ncars, 0), dest(ncars, 0), cost_fuel(ncars, 0);
    std::vector<int> stock(stock0, stock0 + ncells);
    std::vector<char> visited((size_t)ncars * (size_t)ncells, 0);
    std::vector<int> traffic(ncells, 0);
    std::vector<char> seen(nbrands > 0 ? nbrands : 1, 0);
    std::vector<int> patrols, tankers;
    for (int i = 0; i < ncars; ++i) (kinds[i] == 0 ? patrols : tankers).push_back(i);
    std::vector<int> cur(patrols.size() * tankers.size(), -1);
    int servings = 0, nt = 0, nc = 0, nm = 0, types = 0, overflow = 0;
    std::vector<int> tanker_cells;
    auto refuel = [&]() {
        if (tankers.empty()) return;
        tanker_cells.clear();
        for (int j : tankers) tanker_cells.push_back(pos[j]);
        for (int i : patrols)
            for (int c : tanker_cells) if (pos[i] == c) { fuel[i] = limit; break; }
    };
    auto frame = [&](int t, int collected) {
        int* rp = tpos + (size_t)t * ncars;
        int* rf = tfuel + (size_t)t * ncars;
        for (int i = 0; i < ncars; ++i) { rp[i] = pos[i]; rf[i] = fuel[i]; }
        tserv[t] = servings; ttypes[t] = types; tcn[t] = collected;
        // observed co-location spans (patrol-major, tanker-minor), as route_master.observed_rendezvous
        size_t k = 0;
        for (int i : patrols)
            for (int j : tankers) {
                int& c = cur[k++];
                if (pos[i] == pos[j]) {
                    if (c >= 0 && meet[5 * c + 2] == pos[i]) meet[5 * c + 4] = t;
                    else if (nm < meet_cap) {
                        int* m = meet + 5 * nm;
                        m[0] = i; m[1] = j; m[2] = pos[i]; m[3] = t; m[4] = t;
                        c = nm++;
                    } else { overflow = 1; c = -1; }
                } else c = -1;
            }
    };
    frame(0, 0);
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
                if (traffic[pos[i]] == 0) traffic_pos[nt++] = pos[i];
                traffic[pos[i]] += 1;
            }
        }
        for (int i = 0; i < ncars; ++i) if (remaining[i]) {
            remaining[i] -= 1;
            if (remaining[i] == 0) { pos[i] = dest[i]; fuel[i] -= cost_fuel[i]; }
        }
        refuel();
        int collected = 0;
        for (int i = 0; i < ncars; ++i) if (kinds[i] == 0) {
            int p = pos[i];
            if (stock[p] >= 0 && !visited[(size_t)i * ncells + p]) {
                visited[(size_t)i * ncells + p] = 1;
                if (stock[p] > 0) {
                    stock[p] -= 1; servings += 1;
                    int b = brand_idx[p];
                    if (b >= 0 && !seen[b]) { seen[b] = 1; types += 1; }
                    coll[nc++] = p; collected += 1;
                }
            }
        }
        frame(step + 1, collected);
    }
    for (int i = 0; i < ncars; ++i) if (index[i] != offsets[i + 1] - offsets[i]) { error_info[0] = 5; return 1; }
    for (int k = 0; k < nt; ++k) traffic_cnt[k] = traffic[traffic_pos[k]];
    for (int k = 0; k < nspots; ++k) stock_out[k] = stock[spot_pos[k]];
    res[0] = nt; res[1] = servings; res[2] = nc; res[3] = nm; res[4] = overflow;
    return 0;
}
