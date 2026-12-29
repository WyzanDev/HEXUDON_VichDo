// Single-patrol orienteering routes for every end target (optional second resource: fuel).
// Branch-and-bound with a knapsack bound (cheapest entry per unvisited target, on time and, when a fuel
// budget is given, on fuel); a branch is pruned only when its bound cannot beat (best - slack).
// The best path ending at each target is recorded. slack=0 without a node-limit hit is exact.
// Input: n T start_free slack node_limit [fuel_budget [required_brand_mask]]
//        n*n time matrix (index 0 is the start), then n*n fuel matrix if fuel_budget >= 0 was given,
//        then, if required_brand_mask was given, one line of n brand masks (node 0: the start's own brand).
//        A route counts only when the brands it visits cover required_brand_mask.
// Output: one line per reachable end: end count k v1 .. vk (target indices visited in order).
#include <bits/stdc++.h>
using namespace std;
typedef unsigned long long u64;
int n, T, slack, F = -1, best_ = 0; long long nodes = 0, lim;
u64 R = 0; vector<u64> brand;
vector<vector<int>> t, f;
vector<int> bestEnd; vector<vector<int>> pathEnd; vector<int> cur_path;
struct H { size_t operator()(const pair<u64,int>& k) const { return k.first * 1000003ULL ^ k.second; } };
unordered_map<pair<u64,int>, pair<int,int>, H> memo;  // (time, fuel) of a visited label

static int knap(vector<int>& v, int rem) {
    sort(v.begin(), v.end());
    int k = 0, acc = 0;
    while (k < (int)v.size() && acc + v[k] <= rem) acc += v[k++];
    return k;
}
int boundAt(int cur, u64 mask, int time, int fuel, int cnt) {
    vector<int> mt, mf;
    for (int s = 1; s < n; s++) {
        if (mask >> s & 1 || time + t[cur][s] > T) continue;
        if (F >= 0 && fuel + f[cur][s] > F) continue;
        int a = t[cur][s], b = F >= 0 ? f[cur][s] : 0;
        for (int u = 1; u < n; u++) if (u != s && !(mask >> u & 1)) {
            a = min(a, t[u][s]);
            if (F >= 0) b = min(b, f[u][s]);
        }
        mt.push_back(a);
        if (F >= 0) mf.push_back(b);
    }
    int k = knap(mt, T - time);
    if (F >= 0) k = min(k, knap(mf, F - fuel));
    return cnt + k;
}
void dfs(int cur, u64 mask, int time, int fuel, int cnt, u64 covered) {
    if (++nodes > lim) return;
    if ((covered & R) == R) {
        if (cnt > best_) best_ = cnt;
        if (cnt > bestEnd[cur]) { bestEnd[cur] = cnt; pathEnd[cur] = cur_path; }
    }
    if (boundAt(cur, mask, time, fuel, cnt) <= best_ - slack) return;
    auto key = make_pair(mask, cur);  // brand coverage is a function of mask, so the label stays exact
    auto it = memo.find(key);
    if (it != memo.end() && it->second.first <= time && it->second.second <= fuel) return;
    memo[key] = {time, fuel};
    vector<pair<int,int>> cand;
    for (int s = 1; s < n; s++) {
        if (mask >> s & 1 || time + t[cur][s] > T) continue;
        if (F >= 0 && fuel + f[cur][s] > F) continue;
        cand.push_back({t[cur][s], s});
    }
    sort(cand.begin(), cand.end());
    for (auto [d, s] : cand) {
        cur_path.push_back(s);
        dfs(s, mask | (1ULL << s), time + d, F >= 0 ? fuel + f[cur][s] : 0, cnt + 1, covered | brand[s]);
        cur_path.pop_back();
        if (nodes > lim) return;
    }
}
int main() {
    int start_free;
    string line;
    getline(cin, line);
    {
        istringstream head(line);
        head >> n >> T >> start_free >> slack >> lim;
        if (!(head >> F)) F = -1;
        if (!(head >> R)) R = 0;
    }
    t.assign(n, vector<int>(n));
    for (auto& r : t) for (auto& x : r) cin >> x;
    if (F >= 0) { f.assign(n, vector<int>(n)); for (auto& r : f) for (auto& x : r) cin >> x; }
    brand.assign(n, 0);
    if (R) for (auto& b : brand) cin >> b;
    bestEnd.assign(n, -1); pathEnd.assign(n, {});
    dfs(0, 1ULL, 0, 0, start_free, start_free ? brand[0] : 0);
    for (int e = 0; e < n; e++) {
        if (bestEnd[e] < 0) continue;
        printf("%d %d %zu", e, bestEnd[e], pathEnd[e].size());
        for (int v : pathEnd[e]) printf(" %d", v);
        printf("\n");
    }
    fprintf(stderr, "best %d nodes %lld exact %d\n", best_, nodes, nodes <= lim && slack == 0 ? 1 : 0);
}
