// Resource-constrained subsequence selection on a prescribed point order.
// Pickup masks include incidental visits; width/work caps make it heuristic.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <unordered_map>
#include <vector>
using namespace std;
struct Edge {int time, fuel; uint64_t mask;};
struct Node {uint64_t mask, brands; int time, fuel, last, parent, mode, parts;};
int main() {
    ios::sync_with_stdio(false); cin.tie(nullptr);
    int n, steps, fuel, width, keep; uint64_t work_limit, outside_global, outside_day, initial;
    if (!(cin>>n>>steps>>fuel>>width>>keep>>work_limit>>outside_global>>outside_day>>initial)) return 2;
    if(n<0||n>63||steps<0||fuel<0||width<1||keep<1||work_limit<1) return 3;
    vector<int> prize(n), brand(n), order(n);
    for(auto& x:prize)cin>>x;for(auto& x:brand)cin>>x;for(auto& x:order)cin>>x;
    auto sorted=order;sort(sorted.begin(),sorted.end());for(int i=0;i<n;++i)if(sorted[i]!=i)return 4;
    vector<vector<vector<Edge>>> edges(n+1,vector<vector<Edge>>(n+1));
    for(auto& row:edges)for(auto& pair:row){int size;cin>>size;if(size<0||size>128)return 5;pair.resize(size);for(auto& e:pair)cin>>e.time>>e.fuel>>e.mask;}
    if(!cin)return 6;
    vector<Node> nodes={{initial,0,0,0,0,-1,-1,0}};
    vector<vector<int>> labels(n+1);labels[0]={0};vector<int> best={0};
    auto score=[&](const Node& x){return array<int,4>{__builtin_popcountll(x.brands&~outside_global),__builtin_popcountll(x.brands&~outside_day),x.parts,-x.fuel};};
    auto better=[&](const Node& x,const Node& y){auto a=score(x),b=score(y);if(a!=b)return a>b;if(x.time!=y.time)return x.time<y.time;if(x.mask!=y.mask)return x.mask<y.mask;return x.last<y.last;};
    uint64_t work=0;bool cutoff=false;
    for(int slot=0;slot<n;++slot){
        int target=order[slot];vector<Node> pending;
        for(int previous=0;previous<=slot;++previous){
            int endpoint=previous?order[previous-1]+1:0;
            for(int index:labels[endpoint]){
                auto old=nodes[index];
                for(int mode=0;mode<(int)edges[endpoint][target+1].size();++mode){
                    if(work++>=work_limit){cutoff=true;goto finished;}
                    auto e=edges[endpoint][target+1][mode];
                    if(e.time<0||old.time+e.time>steps||old.fuel+e.fuel>fuel)continue;
                    Node next={old.mask|e.mask,old.brands,old.time+e.time,old.fuel+e.fuel,target+1,index,mode,old.parts};
                    uint64_t added=e.mask&~old.mask;
                    while(added){int p=__builtin_ctzll(added);added&=added-1;next.parts+=prize[p];if(prize[p])next.brands|=1ULL<<brand[p];}
                    pending.push_back(next);
                }
            }
        }
        stable_sort(pending.begin(),pending.end(),better);
        unordered_map<uint64_t,vector<pair<int,int>>> seen;
        for(auto next:pending){
            auto& resources=seen[next.mask];bool dominated=false;
            for(auto [t,f]:resources)if(t<=next.time&&f<=next.fuel){dominated=true;break;}
            if(dominated)continue;
            resources.push_back({next.time,next.fuel});int index=nodes.size();nodes.push_back(next);
            labels[target+1].push_back(index);best.push_back(index);
            if((int)labels[target+1].size()>=width)break;
        }
    }
finished:
    stable_sort(best.begin(),best.end(),[&](int a,int b){return better(nodes[a],nodes[b]);});
    vector<int> output;vector<pair<uint64_t,int>> seen;
    for(int index:best){auto key=make_pair(nodes[index].mask,nodes[index].last);if(find(seen.begin(),seen.end(),key)!=seen.end())continue;seen.push_back(key);output.push_back(index);if((int)output.size()>=keep)break;}
    cout<<output.size()<<' '<<cutoff<<' '<<min(work,work_limit)<<' '<<nodes.size()<<'\n';
    for(int index:output){auto end=nodes[index];vector<array<int,2>> path;while(index){auto x=nodes[index];path.push_back({x.last-1,x.mode});index=x.parent;}reverse(path.begin(),path.end());for(int x:score(end))cout<<x<<' ';cout<<end.time<<' '<<path.size();for(auto p:path)cout<<' '<<p[0]<<' '<<p[1];cout<<'\n';}
}
