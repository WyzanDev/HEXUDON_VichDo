// Fast relaxed fleet simulator (19/11) to rank single-tanker placements. No fitted parameters.
// Patrols: greedy next shop by (new brand today, then servings) per step-time, only if after the shop they can still
// reach the tanker's current cell with their fuel (reach invariant); otherwise they drive to the tanker and refuel.
// Tanker: drives toward the patrol with the least fuel margin, waits when co-located. Roads treated as free.
// Input (stdin): same as geo_feats + number of rollouts R and seed. Output: per candidate car mean types-days, servings.
#include <bits/stdc++.h>
using namespace std;
int W, H, N; vector<int> cells;
int nb(int p, int d) { int r = p / W, c = p % W, q = r & 1; static const int DR[6] = {-1,-1,0,1,1,0};
    int dc[6] = {-q, 1-q, 1, 1-q, -q, -1}; int rr = r + DR[d], cc = c + dc[d];
    if (rr < 0 || rr >= H || cc < 0 || cc >= W) return -1; int x = rr*W+cc; return cells[x] == 3 ? -1 : x; }
int tcost(int p) { return cells[p] == 0 ? 2 : cells[p] == 2 ? 3 : 1; }   // time to leave p
int fcost(int p) { return cells[p] == 0 ? 1 : 2; }                       // fuel to leave p
vector<vector<int>> DT, DF, NX; // all-pairs time, fuel along fastest path, next hop (computed lazily per source)
vector<char> done_;
void sssp(int s) { if (done_[s]) return; done_[s] = 1; auto& d = DT[s]; auto& f = DF[s]; auto& nx = NX[s];
    d.assign(N, INT_MAX/4); f.assign(N, INT_MAX/4); nx.assign(N, -1);
    // reverse search: distance FROM every cell TO s, so NX gives next hop toward s
    priority_queue<pair<long long,int>, vector<pair<long long,int>>, greater<>> pq; d[s] = 0; f[s] = 0; pq.push({0, s});
    while (!pq.empty()) { auto [k, u] = pq.top(); pq.pop(); if (k != (long long)d[u]*4096 + f[u]) continue;
        for (int dd = 0; dd < 6; ++dd) { int v = nb(u, dd); if (v < 0) continue; // moving v -> u costs leaving v
            int nd = d[u] + tcost(v), nf = f[u] + fcost(v);
            if (nd < d[v] || (nd == d[v] && nf < f[v])) { d[v] = nd; f[v] = nf; nx[v] = u; pq.push({(long long)nd*4096 + nf, v}); } } } }
int T(int a, int b) { sssp(b); return DT[b][a]; }
int F(int a, int b) { sssp(b); return DF[b][a]; }
int hop(int a, int b) { sssp(b); return NX[b][a]; }
int main() {
    cin >> W >> H; N = W*H; cells.resize(N); for (auto& x : cells) cin >> x;
    int ns; cin >> ns; vector<int> sp(ns), br(ns), st(ns); for (int i = 0; i < ns; ++i) cin >> sp[i] >> br[i] >> st[i];
    int nc; cin >> nc; vector<int> starts(nc); for (auto& x : starts) cin >> x;
    int fuel; cin >> fuel; int nd; cin >> nd; vector<int> steps(nd); for (auto& x : steps) cin >> x;
    int R = 8; unsigned seed = 1; cin >> R >> seed;
    DT.resize(N); DF.resize(N); NX.resize(N); done_.assign(N, 0);
    map<int,int> spotAt; for (int i = 0; i < ns; ++i) spotAt[sp[i]] = i;
    for (int c = 0; c < nc; ++c) {
        double sumT = 0, sumS = 0;
        for (int r = 0; r < R; ++r) {
            mt19937 rng(seed * 7919 + r * 104729 + c);
            vector<int> pos(starts), fu(nc, fuel); fu[c] = 0;
            vector<int> stock(st); long long types = 0, serv = 0;
            for (int day = 0; day < nd; ++day) {
                set<int> brandsToday; vector<set<int>> vis(nc);
                vector<int> busy(nc, 0), target(nc, -1), stage(nc, 0); // stage: remaining time on current hop
                for (int t = 0; t < steps[day]; ++t) {
                    // refuel on co-location
                    for (int p = 0; p < nc; ++p) if (p != c && pos[p] == pos[c]) fu[p] = fuel;
                    // choose targets for idle patrols
                    for (int p = 0; p < nc; ++p) { if (p == c || busy[p]) continue;
                        int left = steps[day] - t; double best = -1; int bt = -1;
                        for (int s = 0; s < ns; ++s) { if (vis[p].count(s) || stock[s] <= 0) continue;
                            int tt = T(pos[p], sp[s]); if (tt <= 0 || tt > left) continue;
                            int need = F(pos[p], sp[s]) + F(sp[s], pos[c]); if (need > fu[p]) continue;
                            double val = (brandsToday.count(br[s]) ? 1.0 : 6.0) / (tt + 1) * (1 + 0.05 * (rng() % 100) / 100.0);
                            if (val > best) { best = val; bt = sp[s]; } }
                        if (bt < 0) bt = (pos[p] == pos[c] || fu[p] == fuel) ? -1 : pos[c];
                        target[p] = bt; }
                    // tanker: toward patrol with smallest margin (fuel - fuel needed to reach tanker)
                    { int who = -1; int bm = INT_MAX; for (int p = 0; p < nc; ++p) if (p != c) {
                            int m = fu[p] - F(pos[p], pos[c]); if (target[p] == pos[c]) m -= 1000; if (m < bm) { bm = m; who = p; } }
                      if (!busy[c] && who >= 0 && pos[who] != pos[c] && (bm < fuel / 3)) target[c] = pos[who]; else if (!busy[c]) target[c] = -1; }
                    // advance cars one step
                    for (int a = 0; a < nc; ++a) {
                        if (busy[a]) { if (--stage[a] == 0) { pos[a] = busy[a] - 1; busy[a] = 0; } continue; }
                        if (target[a] < 0 || target[a] == pos[a]) continue;
                        int nx = hop(pos[a], target[a]); if (nx < 0) continue;
                        int tc = tcost(pos[a]), fc = fcost(pos[a]);
                        if (a != c) { if (fu[a] < fc) continue; fu[a] -= fc; }
                        if (t + tc > steps[day]) continue;
                        busy[a] = nx + 1; stage[a] = tc; if (--stage[a] == 0) { pos[a] = nx; busy[a] = 0; } }
                    for (int p = 0; p < nc; ++p) if (p != c && !busy[p]) { auto it = spotAt.find(pos[p]);
                        if (it != spotAt.end() && !vis[p].count(it->second)) { vis[p].insert(it->second);
                            if (stock[it->second] > 0) { stock[it->second]--; serv++; brandsToday.insert(br[it->second]); } } }
                }
                for (int p = 0; p < nc; ++p) if (p != c && pos[p] == pos[c]) fu[p] = fuel;
                types += brandsToday.size();
            }
            sumT += types; sumS += serv;
        }
        printf("%d sim_types=%.2f sim_serv=%.2f\n", c, sumT / R, sumS / R);
    }
}
