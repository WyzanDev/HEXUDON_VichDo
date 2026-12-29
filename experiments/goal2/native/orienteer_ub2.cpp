// Exact single-vehicle orienteering (max distinct targets within T) with a knapsack bound:
// every unvisited target costs at least its cheapest incoming edge from a still-usable node.
// Input: n T start_free, then n*n matrix (index 0 = start). Output: best nodes exact(1/0)
#include <bits/stdc++.h>
using namespace std;
typedef unsigned long long u64;
int n, T, best_ = 0; long long nodes = 0, limitNodes;
vector<vector<int>> t;
struct H { size_t operator()(const pair<u64,int>& k) const { return k.first * 1000003ULL ^ k.second; } };
unordered_map<pair<u64,int>, int, H> memo;
int boundAt(int cur, u64 mask, int time, int cnt) {
    int rem = T - time; static int buf[64]; int m = 0;
    for (int s = 1; s < n; s++) {
        if (mask >> s & 1) continue;
        if (t[cur][s] > rem) continue;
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
    if (++nodes > limitNodes) return;
    if (cnt > best_) best_ = cnt;
    if (boundAt(cur, mask, time, cnt) <= best_) return;
    auto key = make_pair(mask, cur);
    auto it = memo.find(key);
    if (it != memo.end() && it->second <= time) return;
    memo[key] = time;
    vector<pair<int,int>> cand;
    for (int s = 1; s < n; s++) if (!(mask >> s & 1) && time + t[cur][s] <= T) cand.push_back({t[cur][s], s});
    sort(cand.begin(), cand.end());
    for (auto [d, s] : cand) { dfs(s, mask | (1ULL << s), time + d, cnt + 1); if (nodes > limitNodes) return; }
}
int main(int argc, char** argv) {
    limitNodes = argc > 1 ? atoll(argv[1]) : 50000000LL;
    int start_free; cin >> n >> T >> start_free;
    t.assign(n, vector<int>(n));
    for (auto& r : t) for (auto& x : r) cin >> x;
    // Greedy warm start: nearest neighbour gives an initial incumbent.
    { int cur = 0, time = 0, cnt = start_free; u64 mask = 1;
      while (true) { int bs = -1;
        for (int s = 1; s < n; s++) if (!(mask >> s & 1) && time + t[cur][s] <= T && (bs < 0 || t[cur][s] < t[cur][bs])) bs = s;
        if (bs < 0) break; time += t[cur][bs]; mask |= 1ULL << bs; cur = bs; cnt++; }
      best_ = cnt; }
    dfs(0, 1ULL, 0, start_free);
    printf("%d %lld %d\n", best_, nodes, nodes > limitNodes ? 0 : 1);
}
