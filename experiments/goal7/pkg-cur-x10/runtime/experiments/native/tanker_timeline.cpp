// Search tanker schedules on a time-expanded grid with one credited fill per patrol.
// x7q: HEXUDON_X7Q_TT = 1 (default: per-(t,cell) reachability flag, tables from a reusable arena, filled lazily per touched
// cell), 0 (legacy dense tables), verify (both, compare output and return code, exit 86 on a difference).
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <iterator>
#include <new>
#include <limits>
#include <sstream>
#include <string>
#include <vector>

struct Cell {
    int duration, congestion;
    std::array<int, 6> neighbors;
};

struct Contact {
    int cell, patrol, reward;
};

// Arena tables are plain uninitialised allocations: blocks are initialised on first touch, so untouched pages stay unmapped.
static int *arena_score = nullptr, *arena_previous = nullptr;
static int8_t* arena_action = nullptr;
static size_t arena_capacity = 0;
static void arena_release() {
    std::free(arena_score);
    std::free(arena_previous);
    std::free(arena_action);
    arena_score = arena_previous = nullptr;
    arena_action = nullptr;
    arena_capacity = 0;
}
static std::vector<uint8_t> arena_seen;
static std::vector<uint64_t> arena_bits;  // reached masks per (t, cell) block

static int real_main(bool legacy) {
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
    // Contacts of one (t, cell) in input order: flat arrays with per-block offsets (x7q) instead of one vector per block.
    std::vector<Contact> flat(count);
    std::vector<int> block_of(count), first((size_t(steps + 1) * cells) + 1, 0);
    for (int i = 0; i < count; ++i) {
        int t;
        Contact c;
        std::cin >> t >> c.cell >> c.patrol >> c.reward;
        if (t < 0 || t > steps || c.cell < 0 || c.cell >= cells || c.patrol < 0 || c.patrol >= patrols)
            return 2;
        flat[i] = c;
        block_of[i] = t * cells + c.cell;
        ++first[block_of[i] + 1];
    }
    for (size_t b = 0; b + 1 < first.size(); ++b) first[b + 1] += first[b];
    std::vector<Contact> sorted(count);
    {
        std::vector<int> fill(first.begin(), first.end() - 1);
        for (int i = 0; i < count; ++i) sorted[fill[block_of[i]]++] = flat[i];
    }
    if (!std::cin) return 2;
    int terminal = -1;
    std::cin >> std::ws;
    if (!std::cin.eof() && (!(std::cin >> terminal) || terminal < 0 || terminal >= cells))
        return 2;

    const int masks = 1 << patrols;
    const int size = (steps + 1) * cells * masks;
    const int unreachable = std::numeric_limits<int>::min();
    std::vector<int> own_score, own_previous;
    std::vector<int8_t> own_action;
    int *score, *previous;
    int8_t* action;
    if (legacy) {
        own_score.assign(size, unreachable);
        own_previous.assign(size, -1);
        own_action.assign(size, -2);
        score = own_score.data();
        previous = own_previous.data();
        action = own_action.data();
    } else {
        if (arena_capacity < size_t(size)) {
            arena_release();
            arena_score = static_cast<int*>(std::malloc(size_t(size) * sizeof(int)));
            arena_previous = static_cast<int*>(std::malloc(size_t(size) * sizeof(int)));
            arena_action = static_cast<int8_t*>(std::malloc(size_t(size)));
            if (!arena_score || !arena_previous || !arena_action) {
                arena_release();
                throw std::bad_alloc();
            }
            arena_capacity = size;
        }
        arena_seen.assign(size_t(steps + 1) * cells, 0);
        arena_bits.assign(size_t(steps + 1) * cells, 0);
        score = arena_score;
        previous = arena_previous;
        action = arena_action;
    }
    // Fast path: the masks of a (t, cell) block are initialised on first touch; untouched blocks are never read.
    const auto touch = [&](int block) {
        if (arena_seen[block]) return;
        arena_seen[block] = 1;
        const int base = block * masks;
        for (int m = 0; m < masks; ++m) {
            score[base + m] = unreachable;
            previous[base + m] = -1;
            action[base + m] = -2;
        }
    };
    const auto index = [&](int t, int pos, int mask) { return (t * cells + pos) * masks + mask; };
    if (!legacy) touch(start);
    score[index(0, start, 0)] = 0;
    if (!legacy) arena_bits[start] |= 1;
    int best = -1;
    const auto push = [&](int source, int dest, int gain, int cmd) {
        if (!legacy) touch(dest / masks);
        const int value = score[source] + gain;
        if (value > score[dest]) {
            score[dest] = value;
            previous[dest] = source;
            action[dest] = cmd;
            if (!legacy) arena_bits[dest / masks] |= uint64_t(1) << (dest % masks);
        }
    };

    for (int t = 0; t <= steps; ++t) {
        for (int pos = 0; pos < cells; ++pos) {
            const auto& cell = grid[pos];
            if (cell.duration < 1) continue;
            if (!legacy && !arena_seen[t * cells + pos]) continue;
            const Contact* events_begin = sorted.data() + first[t * cells + pos];
            const Contact* events_end = sorted.data() + first[t * cells + pos + 1];
            const int block = t * cells + pos;
            for (int mask = 0; mask < masks; ++mask) {
                if (!legacy) {  // jump to the next reached mask of this block (the set can grow while it is scanned)
                    const uint64_t rest = arena_bits[block] >> mask;
                    if (!rest) break;
                    mask += __builtin_ctzll(rest);
                }
                const int state = index(t, pos, mask);
                if (score[state] == unreachable) continue;
                for (const Contact* ep = events_begin; ep != events_end; ++ep) {
                    const Contact& event = *ep;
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
    } else {
        std::vector<int> commands;
        for (int state = best; previous[state] >= 0; state = previous[state])
            if (action[state] >= -1) commands.push_back(action[state]);
        for (auto it = commands.rbegin(); it != commands.rend(); ++it)
            std::cout << *it << ' ';
        std::cout << '\n';
    }
    if (!legacy && arena_capacity > (size_t(1) << 25)) arena_release();  // do not keep a very large arena alive in-process
    return 0;
}

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    int mode = 1;
    if (const char* e = std::getenv("HEXUDON_X7Q_TT")) mode = !std::strcmp(e, "0") ? 0 : !std::strcmp(e, "verify") ? 2 : 1;
    if (mode != 2) return real_main(mode == 0);
    const std::string input((std::istreambuf_iterator<char>(std::cin)), std::istreambuf_iterator<char>());
    std::string text[2];
    int code[2];
    for (int legacy = 0; legacy < 2; ++legacy) {
        std::istringstream in(input);
        std::ostringstream out;
        std::streambuf* old_in = std::cin.rdbuf(in.rdbuf());
        std::streambuf* old_out = std::cout.rdbuf(out.rdbuf());
        code[legacy] = real_main(legacy == 1);
        std::cout.flush();
        std::cin.rdbuf(old_in);
        std::cout.rdbuf(old_out);
        text[legacy] = out.str();
    }
    if (code[0] != code[1] || text[0] != text[1]) {
        std::fprintf(stderr, "X7Q VERIFY tanker-timeline mismatch\n");
        std::fflush(stderr);
        std::_Exit(86);
    }
    std::cout << text[0];
    return code[0];
}
