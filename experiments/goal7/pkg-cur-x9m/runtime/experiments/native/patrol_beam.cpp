// Deterministic bounded beam for a resource-constrained pickup route.
// Actual pickup masks include incidental food cells along every metric edge.
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <unordered_map>
#include <vector>
using namespace std;
// x7p: popcount without libgcc's table call (generic x86-64 build, no -mpopcnt); same value.
static inline int pc64(uint64_t x) {
    x = x - ((x >> 1) & 0x5555555555555555ULL);
    x = (x & 0x3333333333333333ULL) + ((x >> 2) & 0x3333333333333333ULL);
    x = (x + (x >> 4)) & 0x0f0f0f0f0f0f0f0fULL;
    return int((x * 0x0101010101010101ULL) >> 56);
}
struct Edge { int time,fuel; uint64_t pickups; };
struct Node { uint64_t mask,brands; int time,fuel,last,parent,mode,parts; int projected=-1; };
struct Key { uint64_t mask; int last;
    bool operator==(const Key &b)const{return mask==b.mask && last==b.last;} };
struct Hash { size_t operator()(const Key&k)const{return k.mask ^ (uint64_t(k.last+1)*0x9e3779b97f4a7c15ULL);} };
int main(){
    ios::sync_with_stdio(false); cin.tie(nullptr);
    // x7p: HEXUDON_X7P_PB = 0 (legacy comparator sorts), 1 (default: sort precomputed keys), verify (both, exit 86 on difference)
    int x7p_mode = 1;
    if (const char* e = getenv("HEXUDON_X7P_PB")) x7p_mode = !strcmp(e, "0") ? 0 : !strcmp(e, "verify") ? 2 : 1;
    int n,budget,capacity,width,keep,forecast,quota; uint64_t work_limit,outside_global,outside_day,initial;
    if(!(cin>>n>>budget>>capacity>>width>>keep>>work_limit>>outside_global>>outside_day>>initial>>forecast>>quota))return 2;
    if(n<0||n>63||width<1||keep<1||budget<0||capacity<0||work_limit<1)return 3;
    vector<int> prize(n),brand(n); for(auto&x:prize)cin>>x;for(auto&x:brand)cin>>x;
    vector<vector<vector<Edge>>> edges(n+1, vector<vector<Edge>>(n+1));
    for(auto& row:edges) for(auto& pair:row) {
        int count; cin >> count;
        if(count < 0 || count > 128) return 4;
        pair.resize(count);
        for(auto& e:pair) cin >> e.time >> e.fuel >> e.pickups;
    }
    if(!cin)return 4;
    vector<Node> nodes={{initial,0,0,0,0,-1,-1,0}};
    auto score=[&](const Node &a){return array<int,4>{
        pc64(a.brands & ~outside_global),
        pc64(a.brands & ~outside_day),a.parts,-a.fuel};};
    auto rank=[&](const Node &a){return array<int,5>{
        pc64(a.brands & ~outside_global),
        pc64(a.brands & ~outside_day),a.projected<0?a.parts:a.projected,-a.time,-a.fuel};};
    // Same order as stable_sort with the rank/mask/last comparator (a strict weak order: the stable permutation is unique),
    // but each node's rank is computed once instead of in every comparison.
    struct SK { int r[5]; uint64_t mask; int last; int idx; };
    auto sort_keyed=[&](vector<Node>& v){
        vector<SK> k(v.size());
        for(size_t i=0;i<v.size();++i){auto x=rank(v[i]);for(int j=0;j<5;++j)k[i].r[j]=x[j];k[i].mask=v[i].mask;k[i].last=v[i].last;k[i].idx=(int)i;}
        stable_sort(k.begin(),k.end(),[](const SK&a,const SK&b){
            for(int j=0;j<5;++j)if(a.r[j]!=b.r[j])return a.r[j]>b.r[j];
            if(a.mask!=b.mask)return a.mask<b.mask;
            return a.last<b.last;
        });
        vector<Node> out;out.reserve(v.size());
        for(const SK&e:k)out.push_back(v[e.idx]);
        v.swap(out);
    };
    auto sort_legacy=[&](vector<Node>& v){
        stable_sort(v.begin(),v.end(),[&](const Node&a,const Node&b){
            auto x=rank(a),y=rank(b);if(x!=y)return x>y;
            if(a.mask!=b.mask)return a.mask<b.mask;
            return a.last<b.last;
        });
    };
    auto sort_pending=[&](vector<Node>& v){
        if(x7p_mode==0){sort_legacy(v);return;}
        if(x7p_mode==2){
            vector<Node> ref=v;sort_legacy(ref);sort_keyed(v);
            for(size_t i=0;i<v.size();++i)if(v[i].mask!=ref[i].mask||v[i].brands!=ref[i].brands||v[i].time!=ref[i].time||v[i].fuel!=ref[i].fuel||v[i].last!=ref[i].last||v[i].parent!=ref[i].parent||v[i].mode!=ref[i].mode||v[i].parts!=ref[i].parts||v[i].projected!=ref[i].projected){
                fprintf(stderr,"X7P VERIFY patrol-beam mismatch at %zu\n",i);fflush(stderr);_Exit(86);}
            return;
        }
        sort_keyed(v);
    };
    vector<int> frontier={0},best={0}; uint64_t work=0,forecast_work=0;bool cutoff=false;
    for(int depth=0;depth<n && !frontier.empty();++depth){
        vector<Node> pending;
        for(int index:frontier){Node old=nodes[index];
            for(int target=0;target<n;++target)if(prize[target]>0 && !(old.mask&(1ULL<<target))){
                for(int mode=0;mode<(int)edges[old.last][target+1].size();++mode){
                    if(work++>=work_limit){cutoff=true;goto finished;}
                    Edge edge=edges[old.last][target+1][mode];
                    if(edge.time<0||old.time+edge.time>budget||old.fuel+edge.fuel>capacity)continue;
                    Node next={old.mask|edge.pickups,old.brands,old.time+edge.time,
                               old.fuel+edge.fuel,target+1,index,mode,old.parts};
                    uint64_t added=edge.pickups & ~old.mask;
                    while(added){int p=__builtin_ctzll(added);added&=added-1;
                        next.parts+=prize[p];if(prize[p]>0)next.brands|=1ULL<<brand[p];}
                    pending.push_back(next);
                }
            }
        }
        sort_pending(pending);
        if(forecast){
            if(pending.size()>size_t(width)*4)pending.resize(size_t(width)*4);
            for(auto& next:pending){
                Node future=next;
                for(int step=0;step<forecast;++step){
                    bool found=false;Edge chosen;int target_chosen=-1,gain_chosen=0;long long value=-1;
                    for(int target=0;target<n;++target)if(!(future.mask&(1ULL<<target))&&prize[target]){
                        for(auto e:edges[future.last][target+1]){
                            ++forecast_work;
                            if(e.time<0||future.time+e.time>budget||future.fuel+e.fuel>capacity)continue;
                            uint64_t added=e.pickups&~future.mask;int gain=0;
                            while(added){int p=__builtin_ctzll(added);added&=added-1;gain+=prize[p];}
                            long long density=1000000LL*gain/std::max(1,e.time);
                            if(gain>0&&(!found||density>value)){found=true;value=density;chosen=e;target_chosen=target;gain_chosen=gain;}
                        }
                    }
                    if(!found)break;
                    future.mask|=chosen.pickups;future.time+=chosen.time;future.fuel+=chosen.fuel;
                    future.last=target_chosen+1;future.parts+=gain_chosen;
                }
                next.projected=future.parts;
            }
            sort_pending(pending);
        }
        unordered_map<Key,vector<pair<int,int>>,Hash> seen;
        vector<int> endpoint_count(n+1,0);vector<Node> deferred;
        frontier.clear();
        for(auto next:pending){
            if(quota&&endpoint_count[next.last]>=max(4,width/max(1,min(n,12)))){deferred.push_back(next);continue;}
            auto &labels=seen[{next.mask,next.last}];
            bool dominated=false;for(auto [time,fuel]:labels)
                if(time<=next.time && fuel<=next.fuel){dominated=true;break;}
            if(dominated)continue;
            labels.push_back({next.time,next.fuel});
            ++endpoint_count[next.last];
            int index=(int)nodes.size();nodes.push_back(next);frontier.push_back(index);
            best.push_back(index);
            if((int)frontier.size()>=width)break;
        }
        for(auto next:deferred){
            if((int)frontier.size()>=width)break;
            auto& labels=seen[{next.mask,next.last}];bool dominated=false;
            for(auto [t,f]:labels)if(t<=next.time&&f<=next.fuel){dominated=true;break;}
            if(dominated)continue;labels.push_back({next.time,next.fuel});
            int index=nodes.size();nodes.push_back(next);frontier.push_back(index);best.push_back(index);
        }
        {
            auto legacy=[&](vector<int>& v){stable_sort(v.begin(),v.end(),[&](int a,int b){
                auto x=score(nodes[a]),y=score(nodes[b]);if(x!=y)return x>y;
                if(nodes[a].time!=nodes[b].time)return nodes[a].time<nodes[b].time;
                return a<b;
            });};
            auto keyed=[&](vector<int>& v){
                struct BK { int s[4]; int time; int idx; };
                vector<BK> k(v.size());
                for(size_t i=0;i<v.size();++i){auto x=score(nodes[v[i]]);for(int j=0;j<4;++j)k[i].s[j]=x[j];k[i].time=nodes[v[i]].time;k[i].idx=v[i];}
                stable_sort(k.begin(),k.end(),[](const BK&a,const BK&b){
                    for(int j=0;j<4;++j)if(a.s[j]!=b.s[j])return a.s[j]>b.s[j];
                    if(a.time!=b.time)return a.time<b.time;
                    return a.idx<b.idx;
                });
                for(size_t i=0;i<v.size();++i)v[i]=k[i].idx;
            };
            if(x7p_mode==0)legacy(best);
            else if(x7p_mode==1)keyed(best);
            else{vector<int> ref=best;legacy(ref);keyed(best);
                if(ref!=best){fprintf(stderr,"X7P VERIFY patrol-beam best mismatch\n");fflush(stderr);_Exit(86);}}
        }
        vector<int> diverse;unordered_map<Key,bool,Hash> used;
        for(int index:best){Key key{nodes[index].mask,nodes[index].last};
            if(used.emplace(key,true).second)diverse.push_back(index);
            if((int)diverse.size()>=keep)break;
        }
        best=diverse;
    }
finished:
    cout<<best.size()<<' '<<cutoff<<' '<<min(work,work_limit)<<' '<<nodes.size()<<' '<<forecast_work<<'\n';
    for(int index:best){Node end=nodes[index];vector<array<int,2>> path;
        while(index>0){auto node=nodes[index];path.push_back({node.last-1,node.mode});index=node.parent;}
        reverse(path.begin(),path.end());for(int x:score(end))cout<<x<<' ';
        cout<<end.time<<' '<<path.size();for(auto item:path)cout<<' '<<item[0]<<' '<<item[1];cout<<'\n';
    }
}
