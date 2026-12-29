// Geometric features for each single-tanker placement (19/11). Input on stdin (from geo_feats.py):
// W H / W*H cells / nspots then (pos brand stocks)* / nstarts then starts / fuel / nDays then daySteps.
// Output: one line per candidate car: car followed by named features key=value.
#include <bits/stdc++.h>
using namespace std;
int W, H; vector<int> cells;
int nb(int p, int d) {
    int r = p / W, c = p % W, q = r & 1;
    static const int DR[6] = {-1, -1, 0, 1, 1, 0};
    int dcs[6] = {-q, 1 - q, 1, 1 - q, -q, -1};
    int rr = r + DR[d], cc = c + dcs[d];
    if (rr < 0 || rr >= H || cc < 0 || cc >= W) return -1;
    int x = rr * W + cc; return cells[x] == 3 ? -1 : x;
}
int stepCost(int x) { return cells[x] == 0 ? 2 : cells[x] == 2 ? 3 : 1; }
int fuelCost(int x) { return cells[x] == 0 ? 1 : 2; }
// dist[0]=steps, dist[1]=fuel along the step-shortest path
void dijkstra(int s, vector<int>& d, vector<int>& f) {
    int N = W * H; d.assign(N, INT_MAX / 4); f.assign(N, INT_MAX / 4);
    priority_queue<pair<long long,int>, vector<pair<long long,int>>, greater<>> pq;
    d[s] = 0; f[s] = 0; pq.push({0, s});
    while (!pq.empty()) {
        auto [k, u] = pq.top(); pq.pop();
        if (k != (long long)d[u] * 1000 + f[u]) continue;
        for (int dd = 0; dd < 6; ++dd) { int v = nb(u, dd); if (v < 0) continue;
            int nd = d[u] + stepCost(v), nf = f[u] + fuelCost(v);
            if (nd < d[v] || (nd == d[v] && nf < f[v])) { d[v] = nd; f[v] = nf; pq.push({(long long)nd * 1000 + nf, v}); } }
    }
}
int main() {
    cin >> W >> H; cells.resize(W * H); for (auto& x : cells) cin >> x;
    int ns; cin >> ns; vector<int> sp(ns), br(ns), st(ns); for (int i = 0; i < ns; ++i) cin >> sp[i] >> br[i] >> st[i];
    int nc; cin >> nc; vector<int> starts(nc); for (auto& x : starts) cin >> x;
    int fuel; cin >> fuel; int nd; cin >> nd; vector<int> steps(nd); for (auto& x : steps) cin >> x;
    double meanSteps = accumulate(steps.begin(), steps.end(), 0.0) / nd;
    vector<vector<int>> D(nc), F(nc);
    for (int i = 0; i < nc; ++i) dijkstra(starts[i], D[i], F[i]);
    map<int, vector<int>> brandShops; for (int i = 0; i < ns; ++i) brandShops[br[i]].push_back(i);
    auto dShop = [&](int car, int s) { return D[car][sp[s]]; };
    const int BIG = 1 << 20;
    // baseline nearest with all cars
    vector<int> bestAll(ns, BIG); for (int s = 0; s < ns; ++s) for (int i = 0; i < nc; ++i) bestAll[s] = min(bestAll[s], dShop(i, s));
    for (int c = 0; c < nc; ++c) {
        vector<int> P; for (int i = 0; i < nc; ++i) if (i != c) P.push_back(i);
        double mp = 0, mxp = 0, nn = BIG; for (int p : P) { int x = min(D[c][starts[p]], BIG); mp += x; mxp = max<double>(mxp, x); nn = min<double>(nn, x); }
        mp /= max<size_t>(1, P.size());
        double shopMean = 0; int reachShop = 0; for (int s = 0; s < ns; ++s) { int x = min(dShop(c, s), BIG); shopMean += x; reachShop += x <= meanSteps / 2; }
        shopMean /= max(1, ns);
        double covLoss = 0, covP = 0; vector<int> load(nc, 0); double maxRad = 0;
        for (int s = 0; s < ns; ++s) { int b = BIG, who = -1; for (int p : P) if (dShop(p, s) < b) { b = dShop(p, s); who = p; }
            covLoss += min(b, BIG) - min(bestAll[s], BIG); covP += min(b, BIG); if (who >= 0) load[who]++; maxRad = max<double>(maxRad, min(b, BIG)); }
        int maxLoad = 0; for (int p : P) maxLoad = max(maxLoad, load[p]);
        double brandLoss = 0; int brandsHalf = 0, brandsHalfAll = 0, brandsFuel = 0;
        for (auto& [b, v] : brandShops) { int bp = BIG, ba = BIG;
            for (int s : v) { ba = min(ba, bestAll[s]); for (int p : P) bp = min(bp, dShop(p, s)); }
            brandLoss += min(bp, BIG) - min(ba, BIG); brandsHalf += bp <= meanSteps / 2; brandsHalfAll += ba <= meanSteps / 2;
            int bf = BIG; for (int s : v) for (int p : P) if (D[p][sp[s]] <= meanSteps / 2) bf = min(bf, F[p][sp[s]]); brandsFuel += bf * 2 <= fuel; }
        // tanker centrality w.r.t. patrol-served shops: mean over shops of d(c, shop) weighted by being in P's half-day reach
        double tkServe = 0; int cnt = 0; for (int s = 0; s < ns; ++s) { int b = BIG; for (int p : P) b = min(b, dShop(p, s)); if (b <= meanSteps / 2) { tkServe += min(dShop(c, s), BIG); cnt++; } }
        tkServe /= max(1, cnt);
        // patrol spread: mean pairwise distance among patrols
        double spread = 0; int pc = 0; for (int a : P) for (int b : P) if (a < b) { spread += min(D[a][starts[b]], BIG); pc++; } spread /= max(1, pc);
        printf("%d tk_mean_patrol=%.2f tk_max_patrol=%.1f tk_nn=%.1f tk_shop_mean=%.2f tk_reach_shops=%d cov_loss=%.1f cov_patrol=%.1f "
               "max_load=%d max_rad=%.1f brand_loss=%.1f brands_half=%d brands_half_all=%d brands_fuel=%d tk_serve=%.2f spread=%.2f "
               "fuel_start=%d\n", c, mp, mxp, nn, shopMean, reachShop, covLoss, covP, maxLoad, maxRad, brandLoss, brandsHalf,
               brandsHalfAll, brandsFuel, tkServe, spread, fuel);
    }
}
