// Single-patrol orienteering routes for every end target.
// Branch-and-bound with the knapsack bound of orienteer_ub2; a branch is pruned only when its bound
// cannot beat (global best - slack), and the best path ending at each target is recorded. slack=0
// gives the exact global optimum; per-end routes are near-optimal columns, not certified optima.
// Input: n T start_free slack node_limit, then n*n time matrix (index 0 is the start).
// Output: one line per reachable end: end count k v1 .. vk (target indices visited in order).
#include <bits/stdc++.h>
using namespace std;
typedef unsigned long long u64;
int n, T, slack, best_ = 0; long long nodes = 0, lim;
vector<vector<int>> t;
vector<int> bestEnd; vector<vector<int>> pathEnd; vector<int> cur_path;
struct H { size_t operator()(const pair<u64,int>& k) const { return k.first * 1000003ULL ^ k.second; } };
unordered_map<pair<u64,int>, int, H> memo;
int boundAt(int cur, u64 mask, int time, int cnt) {
    int rem = T - time; static int buf[64]; int m = 0;
    for (int s = 1; s < n; s++) {
        if (mask >> s & 1 || t[cur][s] > rem) continue;
        int mi = t[cur][s];
        for (int u = 1; u < n; u++) if (u != s && !(mask >> u & 1) && t[u][s] < mi) mi = t[u][s];
        buf[m++] = mi;
    }
    sort(buf, buf + m);
    int k = 0, acc = 0;
    while (k < m && acc + buf[k] <= rem) acc += buf[k++];
    return cnt + k;
}
void dfs(int cur, u64 mask, int time, int cnt) {
    if (++nodes > lim) return;
    if (cnt > best_) best_ = cnt;
    if (cnt > bestEnd[cur]) { bestEnd[cur] = cnt; pathEnd[cur] = cur_path; }
    if (boundAt(cur, mask, time, cnt) <= best_ - slack) return;
    auto key = make_pair(mask, cur);
    auto it = memo.find(key);
    if (it != memo.end() && it->second <= time) return;
    memo[key] = time;
    vector<pair<int,int>> cand;
    for (int s = 1; s < n; s++) if (!(mask >> s & 1) && time + t[cur][s] <= T) cand.push_back({t[cur][s], s});
    sort(cand.begin(), cand.end());
    for (auto [d, s] : cand) {
        cur_path.push_back(s);
        dfs(s, mask | (1ULL << s), time + d, cnt + 1);
        cur_path.pop_back();
        if (nodes > lim) return;
    }
}
int main() {
    int start_free; cin >> n >> T >> start_free >> slack >> lim;
    t.assign(n, vector<int>(n));
    for (auto& r : t) for (auto& x : r) cin >> x;
    bestEnd.assign(n, -1); pathEnd.assign(n, {});
    dfs(0, 1ULL, 0, start_free);
    for (int e = 0; e < n; e++) {
        if (bestEnd[e] < 0) continue;
        printf("%d %d %zu", e, bestEnd[e], pathEnd[e].size());
        for (int v : pathEnd[e]) printf(" %d", v);
        printf("\n");
    }
    fprintf(stderr, "best %d nodes %lld exact %d\n", best_, nodes, nodes <= lim && slack == 0 ? 1 : 0);
}
