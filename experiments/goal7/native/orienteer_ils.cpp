// Single-patrol orienteering heuristic (iterated local search) for days too long for the branch-and-bound.
// Maximises the number of visited targets on an open path from node 0 within time T and, when a fuel
// budget is given, within fuel F (fuel of the fastest path between two targets, no refuel).
// The result is a route that EXISTS in the time(/fuel) relaxation: a lower estimate of the optimum, never a bound.
// Input: n T start_free F iterations seed, n*n time matrix, then n*n fuel matrix if F >= 0.
// Output: count k v1 .. vk
#include <bits/stdc++.h>
using namespace std;
int n, T, F;
vector<vector<int>> t, f;
mt19937_64 rng;
struct Sol { vector<int> p; int time = 0, fuel = 0; };
static void eval(Sol& s) {
    s.time = s.fuel = 0; int c = 0;
    for (int v : s.p) { s.time += t[c][v]; if (F >= 0) s.fuel += f[c][v]; c = v; }
}
static bool ok(const Sol& s) { return s.time <= T && (F < 0 || s.fuel <= F); }
static bool better(const Sol& a, const Sol& b) {  // a strictly better than b
    if (a.p.size() != b.p.size()) return a.p.size() > b.p.size();
    return a.time < b.time;
}
static void shorten(Sol& s) {
    bool improved = true; int m;
    while (improved) {
        improved = false; m = s.p.size();
        for (int i = 0; i < m && !improved; i++) for (int j = 0; j < m && !improved; j++) {
            if (i == j) continue;
            Sol c = s; int v = c.p[i]; c.p.erase(c.p.begin() + i); c.p.insert(c.p.begin() + j, v); eval(c);
            if (c.time < s.time && ok(c)) { s = c; improved = true; }
        }
        for (int i = 0; i < m - 1 && !improved; i++) for (int j = i + 1; j < m && !improved; j++) {
            Sol c = s; reverse(c.p.begin() + i, c.p.begin() + j + 1); eval(c);
            if (c.time < s.time && ok(c)) { s = c; improved = true; }
        }
        for (int len = 2; len <= 3 && !improved; len++) for (int i = 0; i + len <= m && !improved; i++)
            for (int j = 0; j + len <= m && !improved; j++) {
                if (i == j) continue;
                Sol c = s; vector<int> seg(c.p.begin() + i, c.p.begin() + i + len);
                c.p.erase(c.p.begin() + i, c.p.begin() + i + len);
                if (j > (int)c.p.size()) continue;
                c.p.insert(c.p.begin() + j, seg.begin(), seg.end()); eval(c);
                if (c.time < s.time && ok(c)) { s = c; improved = true; }
            }
    }
}
static bool insert_best(Sol& s, double noise) {
    vector<char> in(n, 0); for (int v : s.p) in[v] = 1;
    double best = 1e18; int bu = -1, bj = -1;
    for (int u = 1; u < n; u++) if (!in[u]) for (int j = 0; j <= (int)s.p.size(); j++) {
        Sol c = s; c.p.insert(c.p.begin() + j, u); eval(c);
        if (!ok(c)) continue;
        double key = (c.time - s.time) * (1.0 + noise * (rng() % 1000) / 1000.0);
        if (key < best) { best = key; bu = u; bj = j; }
    }
    if (bu < 0) return false;
    s.p.insert(s.p.begin() + bj, bu); eval(s); return true;
}
static bool exchange(Sol& s) {  // swap a visited target for an unvisited one when the path gets shorter
    vector<char> in(n, 0); for (int v : s.p) in[v] = 1;
    for (int i = 0; i < (int)s.p.size(); i++) for (int u = 1; u < n; u++) if (!in[u]) {
        Sol base = s; base.p.erase(base.p.begin() + i);
        for (int j = 0; j <= (int)base.p.size(); j++) {
            Sol c = base; c.p.insert(c.p.begin() + j, u); eval(c);
            if (c.time < s.time && ok(c)) { s = c; return true; }
        }
    }
    return false;
}
static void climb(Sol& s, double noise) {
    while (true) {
        shorten(s);
        if (insert_best(s, noise)) continue;
        if (exchange(s)) continue;
        break;
    }
}
int main() {
    int start_free, iterations; unsigned long long seed;
    cin >> n >> T >> start_free >> F >> iterations >> seed;
    rng.seed(seed);
    t.assign(n, vector<int>(n)); for (auto& r : t) for (auto& x : r) cin >> x;
    if (F >= 0) { f.assign(n, vector<int>(n)); for (auto& r : f) for (auto& x : r) cin >> x; }
    Sol cur; climb(cur, 0);
    Sol best = cur;
    for (int it = 0; it < iterations && (int)best.p.size() < n - 1; it++) {
        Sol c = cur;
        if (!c.p.empty()) {
            int k = 1 + rng() % 4;
            if (rng() & 1) {
                int i = rng() % c.p.size(); int len = min<int>(k, c.p.size() - i);
                c.p.erase(c.p.begin() + i, c.p.begin() + i + len);
            } else for (int r = 0; r < k && !c.p.empty(); r++) c.p.erase(c.p.begin() + rng() % c.p.size());
            eval(c);
        }
        climb(c, 0.6);
        if (better(c, cur) || (!better(cur, c)) || (c.p.size() + 1 >= cur.p.size() && rng() % 20 == 0)) cur = c;
        if (better(cur, best)) best = cur;
        if (it % 200 == 199) cur = best;
    }
    printf("%d %zu", (int)best.p.size() + start_free, best.p.size());
    for (int v : best.p) printf(" %d", v);
    printf("\n");
}
