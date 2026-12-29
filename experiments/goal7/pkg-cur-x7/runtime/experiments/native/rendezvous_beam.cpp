// Fixed-tanker time-dependent patrol beam. Movement/refill ordering follows
// simulator.py, including refills while a move is in progress at its source.
#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <unordered_map>
#include <vector>
using namespace std;
struct Move{int duration,fuel,destination;};
struct Edge{vector<Move> moves;int time=0;};
struct Node{uint64_t mask,brands;int time,fuel,last,parent,mode,wait,parts;};
struct Effect{int required,used,end,time;bool reset,valid;};
struct Key{uint64_t mask;int last;bool operator==(const Key& b)const{return mask==b.mask&&last==b.last;}};
struct Hash{size_t operator()(const Key& k)const{return k.mask^(uint64_t(k.last+1)*0x9e3779b97f4a7c15ULL);}};
int main(){
    ios::sync_with_stdio(false);cin.tie(nullptr);
    int n,v,horizon,capacity,start_fuel,width,keep,cells;uint64_t limit,global,day,initial;
    if(!(cin>>n>>v>>horizon>>capacity>>start_fuel>>width>>keep>>limit>>global>>day>>initial>>cells))return 2;
    if(n<0||n>63||v<1||v>128||horizon<1||width<1||keep<1)return 3;
    vector<int> prize(n),brand(n),food(n),positions(v+1);for(auto& x:prize)cin>>x;for(auto& x:brand)cin>>x;for(auto& x:food)cin>>x;for(auto& x:positions)cin>>x;
    vector<vector<unsigned char>> tanker(horizon+1,vector<unsigned char>(cells,0));
    for(int t=0;t<=horizon;++t){int size;cin>>size;while(size--){int p;cin>>p;tanker[t][p]=1;}}
    vector<vector<vector<Edge>>> edges(v+1,vector<vector<Edge>>(v+1));
    for(auto& row:edges)for(auto& pair:row){int modes;cin>>modes;pair.resize(modes);for(auto& e:pair){int size;cin>>size;e.moves.resize(size);for(auto& m:e.moves){cin>>m.duration>>m.fuel>>m.destination;e.time+=m.duration;}}}
    if(!cin)return 4;
    unordered_map<int,int> point;for(int i=0;i<n;++i)point[food[i]]=i;
    auto update=[&](Node& node,int pos){auto it=point.find(pos);if(it!=point.end()){int p=it->second;if(!(node.mask&(1ULL<<p))){node.mask|=1ULL<<p;node.parts+=prize[p];if(prize[p])node.brands|=1ULL<<brand[p];}}};
    auto score=[&](const Node& a){return array<int,4>{__builtin_popcountll(a.brands&~global),__builtin_popcountll(a.brands&~day),a.parts,a.fuel};};
    auto rank=[&](const Node& a){return array<int,5>{__builtin_popcountll(a.brands&~global),__builtin_popcountll(a.brands&~day),a.parts,-a.time,a.fuel};};
    Node first={0,0,0,start_fuel,0,-1,-1,0,0};update(first,positions[0]);
    if(tanker[0][positions[0]])first.fuel=capacity;
    vector<Node> nodes={first};vector<int> frontier={0},best={0};uint64_t work=0;bool cutoff=false;
    // The transfer cache is independent of the label's incoming fuel. Once a
    // refill happens the final fuel is constant; before it, required is a bound.
    unordered_map<uint64_t,Effect> cache;
    auto effect=[&](int source,int target,int mode,int departure){
        uint64_t key=(((uint64_t(departure)*(v+1)+source)*(v+1)+target)*2+mode);
        auto found=cache.find(key);if(found!=cache.end())return found->second;
        auto& e=edges[source][target][mode];int time=departure,pos=positions[source],fuel=capacity,used=0,required=0;bool reset=false,valid=true;
        if(time+e.time>horizon)return Effect{0,0,0,0,false,false};
        for(auto m:e.moves){
            if(tanker[time][pos]){fuel=capacity;reset=true;}
            if(!reset)required=max(required,used+m.fuel);
            if(fuel<m.fuel){valid=false;break;}
            for(int tick=0;tick<m.duration;++tick){
                if(tanker[time][pos]){fuel=capacity;reset=true;}
                ++time;
                if(tick+1==m.duration){pos=m.destination;fuel-=m.fuel;used+=m.fuel;}
                if(tanker[time][pos]){fuel=capacity;reset=true;}
            }
        }
        Effect value{required,used,fuel,time,reset,valid};cache.emplace(key,value);return value;
    };
    for(int depth=0;depth<n+10&&!frontier.empty();++depth){
        vector<Node> pending;
        for(int index:frontier){auto old=nodes[index];
            for(int target=1;target<=v;++target)for(int mode=0;mode<(int)edges[old.last][target].size();++mode){
                if(work++>=limit){cutoff=true;goto finished;}
                if(target==old.last)continue;
                auto transfer=effect(old.last,target,mode,old.time);
                if(!transfer.valid||old.fuel<transfer.required)continue;
                Node next={old.mask,old.brands,transfer.time,transfer.reset?transfer.end:old.fuel-transfer.used,target,index,mode,0,old.parts};
                for(auto m:edges[old.last][target][mode].moves)update(next,m.destination);
                if(next.fuel<0)continue;
                if(next.mask!=old.mask||next.fuel>old.fuel)pending.push_back(next);
                // Waiting at an existing or new rendezvous is a deliberate
                // decision, distinct from merely crossing the tanker route.
                int meet=next.time;
                while(meet<=horizon&&!tanker[meet][positions[target]])++meet;
                if(meet<=horizon&&next.fuel<capacity){next.wait=meet-next.time;next.time=meet;next.fuel=capacity;pending.push_back(next);}
            }
        }
        stable_sort(pending.begin(),pending.end(),[&](const Node& a,const Node& b){auto x=rank(a),y=rank(b);if(x!=y)return x>y;if(a.mask!=b.mask)return a.mask<b.mask;return a.last<b.last;});
        unordered_map<Key,vector<pair<int,int>>,Hash> seen;frontier.clear();
        for(auto next:pending){auto& labels=seen[{next.mask,next.last}];bool dominated=false;for(auto [t,f]:labels)if(t<=next.time&&f>=next.fuel){dominated=true;break;}if(dominated)continue;labels.push_back({next.time,next.fuel});int index=nodes.size();nodes.push_back(next);frontier.push_back(index);best.push_back(index);if((int)frontier.size()>=width)break;}
        stable_sort(best.begin(),best.end(),[&](int a,int b){auto x=score(nodes[a]),y=score(nodes[b]);if(x!=y)return x>y;if(nodes[a].time!=nodes[b].time)return nodes[a].time<nodes[b].time;return a<b;});
        vector<int> diverse;unordered_map<Key,bool,Hash> seen_best;for(int index:best){if(seen_best.emplace(Key{nodes[index].mask,nodes[index].last},true).second)diverse.push_back(index);if((int)diverse.size()>=keep)break;}best=diverse;
    }
finished:
    cout<<best.size()<<' '<<cutoff<<' '<<min(work,limit)<<' '<<nodes.size()<<' '<<cache.size()<<'\n';
    for(int index:best){auto end=nodes[index];vector<array<int,3>> path;while(index){auto x=nodes[index];path.push_back({x.last-1,x.mode,x.wait});index=x.parent;}reverse(path.begin(),path.end());for(int x:score(end))cout<<x<<' ';cout<<end.time<<' '<<path.size();for(auto p:path)cout<<' '<<p[0]<<' '<<p[1]<<' '<<p[2];cout<<'\n';}
}
