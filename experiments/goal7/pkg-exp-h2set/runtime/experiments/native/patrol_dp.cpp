// Bounded resource-constrained orienteering on a candidate metric graph.
// Rewards refer to explicit targets. Incidental pickups are scored afterwards
// by the HEXUDON simulator; this is not a global game optimality certificate.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <vector>
using namespace std;
struct Edge { int time, fuel; };
struct Label { int time, fuel, parent, last, mode; };
struct Candidate { array<int,4> score; int mask, label; };
int main() {
    ios::sync_with_stdio(false); cin.tie(nullptr);
    int n, budget, capacity, keep, required_end;
    long long work_limit;
    uint64_t outside_global, outside_day;
    if (!(cin >> n >> budget >> capacity >> keep >> work_limit >> outside_global >> outside_day >> required_end)) return 2;
    if (n < 0 || n > 16 || keep < 1 || budget < 0 || capacity < 0 || work_limit < 1) return 3;
    vector<int> prize(n), brand(n);
    for (int &x : prize) cin >> x;
    for (int &x : brand) { cin >> x; if (x < 0 || x > 62) return 4; }
    vector<vector<array<Edge,2>>> edges(n+1, vector<array<Edge,2>>(n+1));
    for (auto &row : edges) for (auto &pair : row) for (auto &e : pair) cin >> e.time >> e.fuel;
    int count = 1 << n;
    vector<int> rewards(count);
    vector<uint64_t> brands(count);
    for (int mask=1; mask<count; ++mask) {
        int j=__builtin_ctz((unsigned)mask), rest=mask & (mask-1);
        rewards[mask]=rewards[rest]+prize[j];
        brands[mask]=brands[rest] | (uint64_t(1) << brand[j]);
    }
    vector<vector<int>> states(size_t(count)*n);
    vector<Label> labels;
    labels.reserve(100000);
    labels.push_back({0,0,-1,-1,-1});
    vector<Candidate> candidates;
    if (required_end < 0) candidates.push_back({{0,0,0,0},0,0});
    long long work=0;
    bool complete=true;
    auto insert = [&](int mask, int last, int time, int fuel, int parent, int mode) {
        auto &frontier=states[size_t(mask)*n+last];
        for (int index : frontier) {
            const auto &old=labels[index];
            if (old.time <= time && old.fuel <= fuel) return;
        }
        frontier.erase(remove_if(frontier.begin(),frontier.end(),[&](int index) {
            const auto &old=labels[index];
            return time <= old.time && fuel <= old.fuel;
        }),frontier.end());
        frontier.push_back((int)labels.size());
        labels.push_back({time,fuel,parent,last,mode});
    };
    for (int j=0; j<n; ++j) for (int mode=0; mode<2; ++mode) {
        auto edge=edges[0][j+1][mode];
        if (edge.time >= 0 && edge.time <= budget && edge.fuel <= capacity)
            insert(1<<j,j,edge.time,edge.fuel,0,mode);
    }
    for (int mask=1; mask<count; ++mask) {
        int best=-1;
        for (int last=0; last<n; ++last) if (mask & (1<<last)) {
            // Snapshot indices: inserting other states can reallocate labels.
            auto current=states[size_t(mask)*n+last];
            for (int index : current) {
                Label label=labels[index];
                if ((required_end < 0 || last == required_end) &&
                    (best < 0 || array<int,2>{label.fuel,label.time} <
                                array<int,2>{labels[best].fuel,labels[best].time})) best=index;
                if (last == required_end) continue;
                for (int next=0; next<n; ++next) if (!(mask & (1<<next))) {
                    for (int mode=0; mode<2; ++mode) {
                        if (++work > work_limit) { complete=false; goto finished; }
                        const auto edge=edges[last+1][next+1][mode];
                        int time=label.time+edge.time, fuel=label.fuel+edge.fuel;
                        if (edge.time >= 0 && time <= budget && fuel <= capacity)
                            insert(mask|(1<<next),next,time,fuel,index,mode);
                    }
                }
            }
        }
        if (best >= 0) candidates.push_back({{
            __builtin_popcountll(brands[mask] & ~outside_global),
            __builtin_popcountll(brands[mask] & ~outside_day), rewards[mask], -labels[best].fuel},mask,best});
    }
finished:
    sort(candidates.begin(),candidates.end(),[](const Candidate &a,const Candidate &b) {
        if (a.score != b.score) return a.score > b.score;
        return a.mask < b.mask;
    });
    if ((int)candidates.size() > keep) candidates.resize(keep);
    cout << candidates.size() << ' ' << complete << ' ' << min(work,work_limit) << ' ' << labels.size() << '\n';
    for (auto candidate : candidates) {
        vector<array<int,2>> path;
        int index=candidate.label;
        while (index > 0) {
            auto label=labels[index];
            path.push_back({label.last,label.mode}); index=label.parent;
        }
        reverse(path.begin(),path.end());
        for (int s : candidate.score) cout << s << ' ';
        cout << labels[candidate.label].time << ' ' << path.size();
        for (auto item : path) cout << ' ' << item[0] << ' ' << item[1];
        cout << '\n';
    }
}
