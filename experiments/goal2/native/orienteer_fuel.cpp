// Max distinct targets with time <= T and fuel <= Fb, edges relaxed separately (valid bound).
// Input: n T Fb, time matrix, fuel matrix; node 0 is a virtual start reaching every target at 0.
#include <bits/stdc++.h>
using namespace std; typedef unsigned long long u64;
int n, T, Fb, best_ = 0; long long nodes = 0, lim; vector<vector<int>> t, f;
void dfs(int cur, u64 mask, int tm, int fu, int cnt) {
    if (++nodes > lim) return; if (cnt > best_) best_ = cnt;
    int reach = 0; vector<int> mt, mf;
    for (int s = 1; s < n; s++) if (!(mask>>s&1) && tm + t[cur][s] <= T && fu + f[cur][s] <= Fb) {
        reach++; int a = t[cur][s], b = f[cur][s];
        for (int u = 1; u < n; u++) if (u != s && !(mask>>u&1)) { a = min(a, t[u][s]); b = min(b, f[u][s]); }
        mt.push_back(a); mf.push_back(b); }
    sort(mt.begin(), mt.end()); sort(mf.begin(), mf.end());
    int k1 = 0, acc = 0; while (k1 < (int)mt.size() && acc + mt[k1] <= T - tm) acc += mt[k1++];
    int k2 = 0; acc = 0; while (k2 < (int)mf.size() && acc + mf[k2] <= Fb - fu) acc += mf[k2++];
    if (cnt + min(k1, k2) <= best_) return;
    vector<tuple<int,int>> c;
    for (int s = 1; s < n; s++) if (!(mask>>s&1) && tm + t[cur][s] <= T && fu + f[cur][s] <= Fb) c.push_back({f[cur][s] * 4 + t[cur][s], s});
    sort(c.begin(), c.end());
    for (auto [k, s] : c) { dfs(s, mask | 1ULL << s, tm + t[cur][s], fu + f[cur][s], cnt + 1); if (nodes > lim) return; }
}
int main(int argc, char** argv) { lim = argc > 1 ? atoll(argv[1]) : 30000000; cin >> n >> T >> Fb;
    t.assign(n, vector<int>(n)); f.assign(n, vector<int>(n));
    for (auto& r : t) for (auto& x : r) cin >> x; for (auto& r : f) for (auto& x : r) cin >> x;
    dfs(0, 1ULL, 0, 0, 0); printf("%d %lld %d\n", best_, nodes, nodes > lim ? 0 : 1); }
