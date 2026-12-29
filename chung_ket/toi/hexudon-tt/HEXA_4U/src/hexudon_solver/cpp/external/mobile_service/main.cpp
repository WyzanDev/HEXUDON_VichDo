#include <algorithm>
#include <array>
#include <bitset>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <future>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <optional>
#include <queue>
#include <random>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#if defined(_WIN32) || defined(HX_PORTABLE_OFFLINE)
#include "../_shared/portable_json_c.hpp"
#else
#include <curl/curl.h>
#include <json-c/json.h>
#endif
#include "../_shared/continuation_state.hpp"

using namespace std;

namespace hx {

constexpr int INF = 1e9;
constexpr int MAX_CELLS = 1024; // official map <= 32x32
using Mask = std::bitset<MAX_CELLS>;

enum Terrain : int { PLAIN = 0, ROAD = 1, MOUNTAIN = 2, POND = 3 };
enum AgentKind : int { PATROL = 0, REFUEL = 1 };

struct Spot { int pos = 0, brand = 0, stocks = 1; };
struct Agent { int kind = PATROL, pos = 0, fuel = 0; };

struct Board {
    int w = 0, h = 0, fuelLimit = 0, players = 1;
    int busyThreshold = 1, jamThreshold = 2;
    vector<int> cells, daySteps;
    vector<double> daySeconds;
    vector<Spot> spots;
    vector<int> initialPositions;
    vector<int> brands;
    unordered_map<int,int> spotAt;
    unordered_map<int,int> brandIndex;
};

struct Day {
    int day = 0, steps = 0;
    vector<Agent> agents;
    unordered_map<int,int> traffic;
};

struct History {
    Mask matchMask;
    int dailySum = 0;
    int totalParts = 0;
    int lastSubmittedDay = -1;
};

struct Score {
    int matchTypes = 0, dailySum = 0, parts = 0;
    auto tie() const { return tuple(matchTypes, dailySum, parts); }
    bool operator<(const Score& o) const { return tie() < o.tie(); }
};

static int popc(const Mask& x) { return (int)x.count(); }
static string maskKey(const Mask& m, int n) {
    string s((n + 7) / 8, '\0');
    for (int i=0;i<n;++i) if (m.test(i)) s[i>>3] = char((unsigned char)s[i>>3] | (1u<<(i&7)));
    return s;
}
static uint64_t maskHash64(const Mask& m, int n) {
    uint64_t h=0x9e3779b97f4a7c15ULL;
    for(int i=0;i<n;i+=64){ uint64_t x=0; int lim=min(64,n-i); for(int j=0;j<lim;++j) if(m.test(i+j)) x|=1ULL<<j; x^=x>>30; x*=0xbf58476d1ce4e5b9ULL; x^=x>>27; x*=0x94d049bb133111ebULL; x^=x>>31; h^=x+0x9e3779b97f4a7c15ULL+(h<<6)+(h>>2); }
    return h;
}

// ---------------- JSON helpers ----------------

struct JPtr {
    json_object* p = nullptr;
    JPtr() = default;
    explicit JPtr(json_object* x): p(x) {}
    JPtr(const JPtr&) = delete;
    JPtr& operator=(const JPtr&) = delete;
    JPtr(JPtr&& o) noexcept : p(o.p) { o.p = nullptr; }
    JPtr& operator=(JPtr&& o) noexcept { if (this != &o) { if (p) json_object_put(p); p = o.p; o.p = nullptr; } return *this; }
    ~JPtr() { if (p) json_object_put(p); }
    operator json_object*() const { return p; }
};

static string slurp(const string& path) {
    ifstream f(path, ios::binary);
    if (!f) throw runtime_error("cannot open: " + path);
    ostringstream ss; ss << f.rdbuf(); return ss.str();
}

static JPtr parseJsonText(const string& s) {
    json_tokener* tok = json_tokener_new();
    if (!tok) throw runtime_error("json_tokener_new failed");
    json_object* obj = json_tokener_parse_ex(tok, s.data(), (int)s.size());
    auto err = json_tokener_get_error(tok);
    json_tokener_free(tok);
    if (err != json_tokener_success || !obj) throw runtime_error("invalid JSON");
    return JPtr(obj);
}

static JPtr parseJsonFile(const string& path) { return parseJsonText(slurp(path)); }

static json_object* child(json_object* o, const char* key) {
    if (!o || !json_object_is_type(o, json_type_object)) return nullptr;
    json_object* v = nullptr;
    return json_object_object_get_ex(o, key, &v) ? v : nullptr;
}

static json_object* firstChild(json_object* o, initializer_list<const char*> keys) {
    for (auto k: keys) if (auto* v = child(o,k)) return v;
    return nullptr;
}

static int jint(json_object* o, int def = 0) {
    if (!o) return def;
    if (json_object_is_type(o,json_type_int) || json_object_is_type(o,json_type_double) || json_object_is_type(o,json_type_boolean))
        return json_object_get_int(o);
    if (json_object_is_type(o,json_type_string)) return stoi(json_object_get_string(o));
    return def;
}

static double jdouble(json_object* o, double def = 0) {
    if (!o) return def;
    if (json_object_is_type(o,json_type_double) || json_object_is_type(o,json_type_int)) return json_object_get_double(o);
    if (json_object_is_type(o,json_type_string)) return stod(json_object_get_string(o));
    return def;
}

static string jstr(json_object* o, string def = {}) {
    if (!o) return def;
    if (json_object_is_type(o,json_type_string)) return json_object_get_string(o);
    return def;
}

static json_object* unwrap(json_object* root) {
    if (!root || !json_object_is_type(root,json_type_object)) return root;
    bool direct = child(root,"map") || child(root,"agents") || child(root,"day");
    if (!direct) {
        if (auto* d = child(root,"data"); d && json_object_is_type(d,json_type_object)) return d;
        if (auto* d = child(root,"result"); d && json_object_is_type(d,json_type_object)) return d;
    }
    return root;
}

static vector<int> intArray(json_object* a) {
    vector<int> out;
    if (!a || !json_object_is_type(a,json_type_array)) return out;
    int n = (int)json_object_array_length(a);
    for (int i=0;i<n;i++) out.push_back(jint(json_object_array_get_idx(a,i)));
    return out;
}

static Board parseBoard(json_object* root) {
    json_object* p = unwrap(root);
    Board b;
    json_object* m = child(p,"map");
    if (!m) throw runtime_error("config missing map");
    b.w = jint(child(m,"width")); b.h = jint(child(m,"height"));
    auto* cells = child(m,"cells");
    if (!cells || !json_object_is_type(cells,json_type_array)) throw runtime_error("map.cells missing");
    for (int r=0;r<(int)json_object_array_length(cells);++r) {
        auto* x = json_object_array_get_idx(cells,r);
        if (json_object_is_type(x,json_type_array)) {
            for (int c=0;c<(int)json_object_array_length(x);++c) b.cells.push_back(jint(json_object_array_get_idx(x,c)));
        } else b.cells.push_back(jint(x));
    }
    if ((int)b.cells.size() != b.w*b.h) throw runtime_error("map.cells size mismatch");
    if (auto* a = firstChild(p,{"daySteps","day_steps"})) b.daySteps = intArray(a);
    if (auto* a = firstChild(p,{"daySeconds","day_seconds"}); a && json_object_is_type(a,json_type_array)) {
        for (int i=0;i<(int)json_object_array_length(a);++i) b.daySeconds.push_back(jdouble(json_object_array_get_idx(a,i)));
    }
    b.fuelLimit = jint(firstChild(p,{"fuelLimits","fuelLimit","fuel_limit"}));
    b.players = jint(child(p,"players"),1);
    b.busyThreshold = jint(firstChild(p,{"busyThreshold","busy_threshold"}),1);
    b.jamThreshold = jint(firstChild(p,{"jammedThreshold","jammed_threshold"}),2);
    if (auto* a = child(p,"agents"); a && json_object_is_type(a,json_type_array)) {
        for (int i=0;i<(int)json_object_array_length(a);++i) {
            auto* x = json_object_array_get_idx(a,i);
            if (json_object_is_type(x,json_type_object)) b.initialPositions.push_back(jint(firstChild(x,{"pos","cell"})));
            else b.initialPositions.push_back(jint(x));
        }
    }
    if (auto* a = child(p,"spots"); a && json_object_is_type(a,json_type_array)) {
        for (int i=0;i<(int)json_object_array_length(a);++i) {
            auto* x = json_object_array_get_idx(a,i);
            Spot s{jint(child(x,"pos")), jint(child(x,"brand")), jint(child(x,"stocks"),1)};
            b.spotAt[s.pos] = (int)b.spots.size(); b.spots.push_back(s);
        }
    }
    for (auto& s:b.spots) b.brands.push_back(s.brand);
    sort(b.brands.begin(),b.brands.end()); b.brands.erase(unique(b.brands.begin(),b.brands.end()),b.brands.end());
    if (b.cells.size() > MAX_CELLS || b.spots.size() > MAX_CELLS || b.brands.size() > MAX_CELLS) throw runtime_error("board exceeds 32x32 capacity");
    for (int i=0;i<(int)b.brands.size();++i) b.brandIndex[b.brands[i]]=i;
    return b;
}

static int parseKind(json_object* x) {
    auto* k = firstChild(x,{"kind","type"});
    if (!k) return PATROL;
    if (json_object_is_type(k,json_type_string)) {
        string s = jstr(k); transform(s.begin(),s.end(),s.begin(),[](unsigned char c){return (char)tolower(c);});
        return (s=="refuel" || s=="refueling") ? REFUEL : PATROL;
    }
    return jint(k);
}

static Day parseDay(json_object* root, const Board& b) {
    json_object* p = unwrap(root);
    json_object* info = child(p,"info");
    auto get = [&](initializer_list<const char*> keys)->json_object* {
        if (auto* v=firstChild(p,keys)) return v;
        if (info && json_object_is_type(info,json_type_object)) return firstChild(info,keys);
        return nullptr;
    };
    Day d; d.day=jint(get({"day"}),0);
    d.steps=jint(get({"steps_today","stepsToday","steps"}), b.daySteps.at((size_t)max(0,min(d.day,(int)b.daySteps.size()-1))));
    auto* a=get({"agents"});
    if (!a || !json_object_is_type(a,json_type_array)) throw runtime_error("day missing agents");
    for (int i=0;i<(int)json_object_array_length(a);++i) {
        auto* x=json_object_array_get_idx(a,i); int kind=parseKind(x); int fuel=jint(child(x,"fuel"), kind==PATROL?b.fuelLimit:0);
        d.agents.push_back({kind,jint(firstChild(x,{"pos","cell"})),fuel});
    }
    if (auto* t=get({"traffics"}); t && json_object_is_type(t,json_type_array)) {
        for (int i=0;i<(int)json_object_array_length(t);++i) { auto* x=json_object_array_get_idx(t,i); d.traffic[jint(child(x,"pos"))]=jint(child(x,"status")); }
    }
    if (auto* rc=get({"road_condition","roadCondition"}); rc && json_object_is_type(rc,json_type_object)) {
        auto it=json_object_iter_begin(rc), end=json_object_iter_end(rc);
        for (; !json_object_iter_equal(&it,&end); json_object_iter_next(&it)) {
            const char* key=json_object_iter_peek_name(&it); auto* val=json_object_iter_peek_value(&it);
            if (key && val) d.traffic[stoi(key)] = jint(val);
        }
    }
    return d;
}

static History parseHistoryFile(const string& path, const Board& b) {
    History h;
    if (path.empty()) return h;
    ifstream f(path); if (!f) return h;
    auto root=parseJsonFile(path); json_object* p=unwrap(root.p);
    if (auto* a=firstChild(p,{"match_brands","matchBrands"}); a && json_object_is_type(a,json_type_array)) {
        for (int i=0;i<(int)json_object_array_length(a);++i) {
            int br=jint(json_object_array_get_idx(a,i)); auto it=b.brandIndex.find(br); if (it!=b.brandIndex.end()) h.matchMask.set(it->second);
        }
    }
    h.dailySum=jint(firstChild(p,{"daily_brands_sum","dailyBrandsSum"}),0);
    h.totalParts=jint(firstChild(p,{"total_parts","totalParts"}),0);
    h.lastSubmittedDay=jint(firstChild(p,{"last_submitted_day","lastSubmittedDay"}),-1);
    return h;
}

static void setBrand(const Board& b,Mask& m,int brand) { auto it=b.brandIndex.find(brand); if(it!=b.brandIndex.end()) m.set(it->second); }

// ---------------- Hex graph ----------------

static const int EVEN_D[6][2]={{-1,0},{-1,1},{0,1},{1,1},{1,0},{0,-1}};
static const int ODD_D [6][2]={{-1,-1},{-1,0},{0,1},{1,0},{1,-1},{0,-1}};

static int neigh(const Board& b,int pos,int dir) {
    int r=pos/b.w,c=pos%b.w; auto& D=(r%2==0?EVEN_D:ODD_D); int nr=r+D[dir][0],nc=c+D[dir][1];
    if(nr<0||nr>=b.h||nc<0||nc>=b.w) return -1;
    int q=nr*b.w+nc;
    return b.cells[q]==POND?-1:q;
}
static int stepCost(const Board& b,const Day& d,int pos) {
    int t=b.cells[pos]; if(t==PLAIN) return 2; if(t==MOUNTAIN) return 3; if(t==ROAD){ auto it=d.traffic.find(pos); int s=it==d.traffic.end()?0:it->second; return s==0?1:s==1?2:4; } return INF;
}
static int fuelCost(const Board& b,int pos) { int t=b.cells[pos]; return t==PLAIN?1:(t==ROAD||t==MOUNTAIN?2:INF); }

struct Path { vector<int> dirs,cells; int steps=INF,fuel=INF; bool ok=false; };

struct Tree { vector<int> dist, parent, pdir; };

struct Leg { bool ok=false; vector<int> cmds,cells; int steps=0,fuelAfter=0; };
#include "../_shared/leg_memo.hpp"

class Oracle {
    const Board& b; const Day& d;
    unordered_map<int,Tree> timeTrees, fuelTrees;
    unordered_map<uint64_t,Path> pathMemo;
    unordered_map<uint64_t,vector<pair<int,int>>> rendezvousMemo;
    size_t pathMemoBytes=0;
    static uint64_t pairKey(int s,int t){return (uint64_t(uint32_t(s))<<32)|uint32_t(t);}

    Tree build(int src,bool fuelMode) {
        int n=(int)b.cells.size(); Tree tr; tr.dist.assign(n,INF); tr.parent.assign(n,-1); tr.pdir.assign(n,-1);
        using P=pair<int,int>; priority_queue<P,vector<P>,greater<P>> pq; tr.dist[src]=0; pq.push({0,src});
        while(!pq.empty()) { auto [du,u]=pq.top(); pq.pop(); if(du!=tr.dist[u]) continue; int w=fuelMode?fuelCost(b,u):stepCost(b,d,u); if(w>=INF) continue;
            for(int dir=0;dir<6;++dir){int v=neigh(b,u,dir); if(v<0) continue; int nd=du+w; if(nd<tr.dist[v]){tr.dist[v]=nd;tr.parent[v]=u;tr.pdir[v]=dir;pq.push({nd,v});}}
        } return tr;
    }
    Tree& tree(int src,bool fuelMode){auto& M=fuelMode?fuelTrees:timeTrees; auto it=M.find(src); if(it==M.end()) it=M.emplace(src,build(src,fuelMode)).first; return it->second;}
public:
    LegMemo<Leg> legMemo;
    Oracle(const Board& B,const Day& D):b(B),d(D){}
    int distTime(int s,int t){return tree(s,false).dist[t];}
    int distFuel(int s,int t){return tree(s,true).dist[t];}
    Path getUncached(int s,int t,bool fuelMode=false){
        if(s==t) return Path{{},{s},0,0,true};
        auto& tr=tree(s,fuelMode);
        if(t<0||t>=(int)tr.dist.size()||tr.dist[t]>=INF) return {};
        vector<int> revDirs,revCells{t}; int cur=t; while(cur!=s){int p=tr.parent[cur]; if(p<0) return {}; revDirs.push_back(tr.pdir[cur]); cur=p; revCells.push_back(cur);} reverse(revDirs.begin(),revDirs.end()); reverse(revCells.begin(),revCells.end());
        int st=0,fu=0; for(int i=0;i+1<(int)revCells.size();++i){st+=stepCost(b,d,revCells[i]);fu+=fuelCost(b,revCells[i]);}
        return Path{move(revDirs),move(revCells),st,fu,true};
    }
    Path get(int s,int t,bool fuelMode=false){
        if(!legMemo.enabled)return getUncached(s,t,fuelMode);
        uint64_t key=(pairKey(s,t)<<1)|uint64_t(fuelMode);
        auto it=pathMemo.find(key);if(it!=pathMemo.end())return it->second;
        Path p=getUncached(s,t,fuelMode);
        size_t bytes=sizeof(Path)+64+sizeof(int)*(p.dirs.size()+p.cells.size());
        if(pathMemo.size()<16384 && pathMemoBytes+bytes<=8*1024*1024){pathMemo.emplace(key,p);pathMemoBytes+=bytes;}
        return p;
    }
    void resetScheduleMemo(){legMemo.reset();rendezvousMemo.clear();}
    const vector<pair<int,int>>& rendezvousRanks(int src,int target,const vector<int>&serviceCells){
        uint64_t key=pairKey(src,target);auto it=rendezvousMemo.find(key);
        if(it!=rendezvousMemo.end())return it->second;
        vector<pair<int,int>> ranks;
        for(int m:serviceCells){int a=distTime(src,m),c=distTime(m,target);if(a<INF&&c<INF)ranks.push_back({a+c,m});}
        sort(ranks.begin(),ranks.end());if(ranks.size()>14)ranks.resize(14);
        // At most 1024 cells are legal. Clearing affects speed only, never answers.
        if(rendezvousMemo.size()>=8192)rendezvousMemo.clear();
        return rendezvousMemo.emplace(key,move(ranks)).first->second;
    }
    Path feasibleBase(int s,int t,int fuel,int stepsLeft){
        Path p=get(s,t,false); if(p.ok&&p.steps<=stepsLeft&&p.fuel<=fuel) return p;
        Path q=get(s,t,true); if(q.ok&&q.steps<=stepsLeft&&q.fuel<=fuel) return q;
        return {};
    }
};

// ---------------- Exact movement/refuelling model ----------------

struct Window { int cell=0,start=0,end=0; };
struct TankerPlan { vector<vector<int>> actions; vector<Window> windows; vector<int> finalPos; string label; };

struct Schedule {
    unordered_map<int,vector<pair<int,int>>> at;
    bool active(int cell,int tick) const { auto it=at.find(cell); if(it==at.end()) return false; for(auto [a,b]:it->second) if(a<=tick&&tick<=b) return true; return false; }
    optional<int> serviceTime(int cell,int arrival) const { auto it=at.find(cell); if(it==at.end()) return nullopt; int best=INF; for(auto [a,b]:it->second){int t=max(arrival,a); if(t<=b) best=min(best,t);} if(best>=INF)return nullopt; return best; }
    vector<int> cells() const { vector<int> v; v.reserve(at.size()); for(auto& [c,_]:at)v.push_back(c); return v; }
};

struct Segment { int start,end,origin,target,dir; };
struct SimResult {
    bool valid=false; string error; vector<Agent> agents; Mask dailyMask, matchMask; int parts=0; unordered_map<int,int> trafficCounts; Score score;
};

static pair<vector<vector<Segment>>,string> compilePlan(const Board& b,const Day& d,const vector<vector<int>>& acts){
    if(acts.size()!=d.agents.size()) return {{},"wrong number of agent arrays"};
    vector<vector<Segment>> all; all.reserve(acts.size());
    for(size_t i=0;i<acts.size();++i){int pos=d.agents[i].pos,el=0;vector<Segment> segs;for(int cmd:acts[i]){if(cmd<0){int dur=-cmd;segs.push_back({el,el+dur,pos,pos,-1});el+=dur;}else{if(cmd>5)return {{},"direction outside 0..5"};int nx=neigh(b,pos,cmd);if(nx<0)return {{},"move outside map or into pond"};int dur=stepCost(b,d,pos);segs.push_back({el,el+dur,pos,nx,cmd});el+=dur;pos=nx;}}if(el!=d.steps)return {{},"commands do not consume exactly day.steps"};all.push_back(move(segs));}
    return {move(all),{}};
}

static SimResult simulate(const Board& b,const Day& d,const vector<vector<int>>& acts,const History& hist){
    SimResult out; auto [comp,err]=compilePlan(b,d,acts); if(!err.empty()){out.error=err;return out;} int n=(int)d.agents.size(); vector<int> pos(n),fuel(n),idx(n,0);for(int i=0;i<n;++i){pos[i]=d.agents[i].pos;fuel[i]=d.agents[i].fuel;}
    vector<int> stock; stock.reserve(b.spots.size()); for(auto&s:b.spots)stock.push_back(s.stocks); vector<Mask> visited(n); Mask daily,match=hist.matchMask; int parts=0; unordered_map<int,int> tcnt;
    auto available=[&](int i,int tick){if(idx[i]>=(int)comp[i].size())return true;auto&s=comp[i][idx[i]];return s.start<=tick&&tick<s.end;};
    auto refuel=[&](int tick){unordered_set<int> cells;for(int i=0;i<n;++i)if(d.agents[i].kind==REFUEL&&available(i,tick))cells.insert(pos[i]);for(int i=0;i<n;++i)if(d.agents[i].kind==PATROL&&available(i,tick)&&cells.count(pos[i]))fuel[i]=b.fuelLimit;};
    auto collect=[&](int i){if(d.agents[i].kind!=PATROL)return;auto it=b.spotAt.find(pos[i]);if(it==b.spotAt.end())return;int si=it->second;if(visited[i].test(si))return;visited[i].set(si);if(stock[si]<=0)return;--stock[si];setBrand(b,daily,b.spots[si].brand);setBrand(b,match,b.spots[si].brand);++parts;};
    // A spot serves on arrival.  Merely starting a new day on the spot is not
    // an arrival and must not consume its refreshed stock.
    for(int tick=0;tick<d.steps;++tick){for(int i=0;i<n;++i){if(idx[i]>=(int)comp[i].size())continue;auto&s=comp[i][idx[i]];if(s.start==tick&&s.dir>=0&&d.agents[i].kind==PATROL){int need=fuelCost(b,s.origin);if(fuel[i]<need){out.error="insufficient fuel";return out;}fuel[i]-=need;}}
        refuel(tick);
        for(int p:pos)if(b.cells[p]==ROAD)++tcnt[p];
        int boundary=tick+1;for(int i=0;i<n;++i){if(idx[i]>=(int)comp[i].size())continue;auto&s=comp[i][idx[i]];if(s.end==boundary){pos[i]=s.target;++idx[i];if(s.dir>=0)collect(i);}}}
    // No refuel is granted merely because two agents coincide at the end boundary: the rules require a full step of overlap.
    out.valid=true;out.dailyMask=daily;out.matchMask=match;out.parts=parts;out.trafficCounts=move(tcnt);out.agents.resize(n);for(int i=0;i<n;++i)out.agents[i]={d.agents[i].kind,pos[i],d.agents[i].kind==REFUEL?0:fuel[i]};out.score={popc(match),hist.dailySum+popc(daily),hist.totalParts+parts};return out;
}

// Build exact tanker occupancy windows. A moving tanker remains on its displayed origin
// for the full edge duration, matching the empirical semantics used by the Python simulator.
static vector<Window> occupancyFromActions(const Board& b,const Day& d,const Agent& a,const vector<int>& cmds){
    vector<Window> w;int pos=a.pos,t=0;for(int cmd:cmds){if(cmd<0){if(-cmd>0)w.push_back({pos,t,t-cmd-1});t-=cmd;}else{int dur=stepCost(b,d,pos);if(dur>0)w.push_back({pos,t,t+dur-1});int nx=neigh(b,pos,cmd);t+=dur;pos=nx;}}if(t<d.steps)w.push_back({pos,t,d.steps-1});return w;
}
static Schedule makeSchedule(const Board& b,const Day& d,const vector<vector<int>>& acts){Schedule s;for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==REFUEL){for(auto& w:occupancyFromActions(b,d,d.agents[i],acts[i]))s.at[w.cell].push_back({w.start,w.end});}return s;}

// ---------------- Tanker candidates ----------------

struct SingleTankerCandidate { vector<int> actions; vector<int> serviceSeq; int rescue=0, mission=0; double central=0; string label; };

static vector<int> strategicHubs(const Board& b,Oracle& O,int limit){
    vector<pair<long long,int>> ranked;for(auto&s:b.spots){long long sum=0;int ok=0;for(auto&t:b.spots){int x=O.distTime(s.pos,t.pos);if(x<INF){sum+=x;++ok;}}if(ok)ranked.push_back({sum*1000/ok,s.pos});}
    sort(ranked.begin(),ranked.end());vector<int> out;for(auto [_,p]:ranked){if(find(out.begin(),out.end(),p)==out.end())out.push_back(p);if((int)out.size()>=limit)break;}return out;
}

static vector<int> prefixToward(const Board& b,const Day& d,Oracle& O,int src,int target,int budget,int& finalPos,int& used){
    vector<int> out;finalPos=src;used=0;Path p=O.get(src,target,false);if(!p.ok)return out;int pos=src;
    for(int dir:p.dirs){int dur=stepCost(b,d,pos);if(used+dur>budget)break;out.push_back(dir);used+=dur;pos=neigh(b,pos,dir);if(pos<0)break;}finalPos=pos;return out;
}

static vector<SingleTankerCandidate> buildSingleTanker(const Board& b,const Day& d,const History& h,int ti,Oracle& O,int maxCand=16,int urgencyDiv=3,int tankerDepth=4){
    const Agent& tanker=d.agents[ti];vector<int> urgent;unordered_map<int,int> danger;int threshold=max(4,b.fuelLimit/max(1,urgencyDiv));for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==PATROL){int f=d.agents[i].fuel;if(f<=threshold){urgent.push_back(d.agents[i].pos);danger[d.agents[i].pos]=max(danger[d.agents[i].pos],1+(threshold-f)*100/max(1,threshold));}}
    sort(urgent.begin(),urgent.end(),[&](int x,int y){if(danger[x]!=danger[y])return danger[x]>danger[y];return x<y;});urgent.erase(unique(urgent.begin(),urgent.end()),urgent.end());
    auto hubs=strategicHubs(b,O,6);vector<int> nodes=urgent;for(int x:hubs)if(find(nodes.begin(),nodes.end(),x)==nodes.end())nodes.push_back(x);
    // Rare-match expedition targets: only add missing brands with very few physical spots and
    // whose nearest patrol cannot reach them within the current day. This gives the tanker a
    // simple multi-day staging behavior without any future traffic knowledge.
    vector<int> freq(b.brands.size(),0);for(auto&s:b.spots)++freq[b.brandIndex.at(s.brand)];
    vector<pair<int,int>> missions; // (priority, spot pos)
    for(auto&s:b.spots){int bi=b.brandIndex.at(s.brand);if(h.matchMask.test(bi)||freq[bi]>2)continue;int near=INF;for(auto&a:d.agents)if(a.kind==PATROL)near=min(near,O.distTime(a.pos,s.pos));if(near>d.steps){int pri=(freq[bi]==1?100000:50000)+min(near,10000);missions.push_back({-pri,s.pos});}}
    sort(missions.begin(),missions.end());if(missions.size()>4)missions.resize(4);for(auto [_,p]:missions)if(find(nodes.begin(),nodes.end(),p)==nodes.end())nodes.push_back(p);
    vector<SingleTankerCandidate> out;out.push_back({vector<int>{-d.steps},{},0,0,0.0,"wait"});
    // Add partial-progress schedules for urgent or rare targets that are farther than one day.
    // A tanker has no fuel constraint, so consuming otherwise-idle time to reduce a proven service
    // gap is safe as a candidate; exact portfolio scoring still decides whether to use it.
    for(int target:nodes){Path full=O.get(tanker.pos,target,false);if(!full.ok||full.steps<=d.steps)continue;int fp=tanker.pos,used=0;auto cmds=prefixToward(b,d,O,tanker.pos,target,d.steps,fp,used);if(cmds.empty())continue;if(used<d.steps)cmds.push_back(-(d.steps-used));int rescueScore=danger.count(target)?max(1,danger[target]/2):0;int missionScore=0;for(auto [pr,p]:missions)if(p==target){missionScore=-pr;break;}out.push_back({move(cmds),{target},rescueScore,missionScore,0.0,"stage:"+to_string(target)});}
    // DFS sequences up to tankerDepth complete nodes. Urgent nodes are enumerated first so rescue routes survive truncation.
    vector<int> seq;function<void(int,int,vector<int>)> dfs=[&](int cur,int elapsed,vector<int> cmds){
        if(!seq.empty()){
            int slack=d.steps-elapsed;vector<int> full=cmds;if(slack>0)full.push_back(-slack);int rescue=0,mission=0;for(int u:urgent)if(find(seq.begin(),seq.end(),u)!=seq.end())rescue+=danger[u];for(auto [pr,p]:missions)if(find(seq.begin(),seq.end(),p)!=seq.end())mission+=-pr;
            int final=cur;long long sum=0;for(auto&s:b.spots)sum+=min(O.distTime(final,s.pos),1000000);double cent=b.spots.empty()?0.0:-(double)sum/(double)b.spots.size();
            string lab="move";for(int x:seq)lab+=":"+to_string(x);out.push_back({move(full),seq,rescue,mission,cent,lab});
        }
        if((int)seq.size()>=tankerDepth)return;
        for(int nxt:nodes){if(find(seq.begin(),seq.end(),nxt)!=seq.end())continue;Path p=O.get(cur,nxt,false);if(!p.ok||p.steps<=0||elapsed+p.steps>d.steps)continue;auto old=seq;seq.push_back(nxt);auto nc=cmds;nc.insert(nc.end(),p.dirs.begin(),p.dirs.end());dfs(nxt,elapsed+p.steps,move(nc));seq=move(old);}
    };dfs(tanker.pos,0,{});
    sort(out.begin()+1,out.end(),[](auto&a,auto&c){return tuple(a.rescue,a.mission,a.central,-(int)a.actions.size())>tuple(c.rescue,c.mission,c.central,-(int)c.actions.size());});
    vector<SingleTankerCandidate> uniq;set<vector<int>> seen;for(auto&x:out)if(seen.insert(x.actions).second){uniq.push_back(move(x));if((int)uniq.size()>=maxCand)break;}return uniq;
}

static vector<TankerPlan> buildTankerPlans(const Board& b,const Day& d,const History& h,Oracle& O,int maxPlans=16,const vector<vector<int>>* seedActions=nullptr,int urgencyDiv=3,int tankerDepth=4){
    vector<int> tankers;for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==REFUEL)tankers.push_back(i);
    if(tankers.empty())return {TankerPlan{vector<vector<int>>(d.agents.size()),{}, {},"none"}};
    // Candidate generation used to enumerate 14 schedules for every tanker even
    // when the caller requested only 1-3 combined tanker plans. On low-fuel maps
    // that pre-search dominated runtime before the actual solve deadline even
    // started. Scale the per-tanker pool with maxPlans; keep a small diversity
    // floor so multi-tanker combinations still have meaningful alternatives.
    int perCand=max(3,min(8,maxPlans+2));
    vector<vector<SingleTankerCandidate>> per;for(int ti:tankers)per.push_back(buildSingleTanker(b,d,h,ti,O,perCand,urgencyDiv,tankerDepth));
    struct PSc { vector<vector<int>> acts; int rescue=0,mission=0; double central=0; string label; };
    vector<PSc> cur{{vector<vector<int>>(d.agents.size()),0,0,0.0,""}};
    int branchCap=max(2,min(6,maxPlans+1));
    for(int k=0;k<(int)tankers.size();++k){vector<PSc> nxt;for(auto&base:cur)for(int j=0;j<(int)per[k].size()&&j<branchCap;++j){auto z=base;z.acts[tankers[k]]=per[k][j].actions;z.rescue+=per[k][j].rescue;z.mission+=per[k][j].mission;z.central+=per[k][j].central;z.label+=(z.label.empty()?"":"+")+per[k][j].label;nxt.push_back(move(z));}sort(nxt.begin(),nxt.end(),[](auto&a,auto&c){return tuple(a.rescue,a.mission,a.central)>tuple(c.rescue,c.mission,c.central);});if((int)nxt.size()>maxPlans)nxt.resize(maxPlans);cur=move(nxt);}
    vector<TankerPlan> out;auto makeTP=[&](vector<vector<int>> acts,string label){for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==REFUEL&&acts[i].empty())acts[i]={-d.steps};Schedule s=makeSchedule(b,d,acts);vector<Window>w;for(auto&[cell,ivs]:s.at)for(auto[a0,b0]:ivs)w.push_back({cell,a0,b0});vector<int>fp;for(int ti:tankers){int p=d.agents[ti].pos;for(int c:acts[ti])if(c>=0)p=neigh(b,p,c);fp.push_back(p);}return TankerPlan{move(acts),move(w),move(fp),move(label)};};
    if(seedActions&&seedActions->size()==d.agents.size())out.push_back(makeTP(*seedActions,"seed-tanker"));
    for(auto&x:cur)out.push_back(makeTP(move(x.acts),x.label));
    vector<TankerPlan> uniq;set<vector<vector<int>>>seenA;for(auto&tp:out)if(seenA.insert(tp.actions).second){uniq.push_back(move(tp));if((int)uniq.size()>=maxPlans)break;}return uniq;
}

// ---------------- Patrol route beam ----------------

using Clock = chrono::steady_clock;
using Deadline = optional<Clock::time_point>;
static bool expired(const Deadline& dl){ return dl && Clock::now() >= *dl; }



static optional<int> executePath(const Board& b,const Day& d,const Path& p,int fuel,int start,const Schedule& sch){int t=start,f=fuel;for(int k=0;k+1<(int)p.cells.size();++k){int u=p.cells[k];int need=fuelCost(b,u),dur=stepCost(b,d,u);if(f<need)return nullopt;f-=need;auto st=sch.serviceTime(u,t);if(st&&*st<t+dur)f=b.fuelLimit;t+=dur;}return f;}

static Leg bestLeg(const Board& b,const Day& d,Oracle& O,int src,int target,int fuel,int elapsed,const Schedule& sch,const vector<int>& serviceCells){
    LegQuery query{src,target,fuel,elapsed};
    if(auto cached=O.legMemo.get(query))return *cached;
    int left=d.steps-elapsed;Leg best;auto consider=[&](const Path&p,int fAfter,const vector<int>&cmds,const vector<int>&cells){if(!p.ok)return;int st=0; // caller supplies composite p.steps; use cmds simulation duration below
        int pos=src;for(int c:cmds){if(c<0)st-=c;else{st+=stepCost(b,d,pos);pos=neigh(b,pos,c);}}if(st>left)return;if(!best.ok||tuple(st,-fAfter,(int)cmds.size())<tuple(best.steps,-best.fuelAfter,(int)best.cmds.size()))best={true,cmds,cells,st,fAfter};};
    Path p=O.get(src,target,false);if(p.ok&&p.steps<=left){if(auto f=executePath(b,d,p,fuel,elapsed,sch))consider(p,*f,p.dirs,p.cells);}Path pf=O.get(src,target,true);if(pf.ok&&pf.steps<=left&&(p.dirs!=pf.dirs)){if(auto f=executePath(b,d,pf,fuel,elapsed,sch))consider(pf,*f,pf.dirs,pf.cells);}
    // Rank rendezvous cells by lower-bound travel time to avoid O(all windows) expansions.
    vector<pair<int,int>> meetRank;
    if(O.legMemo.enabled){for(auto x:O.rendezvousRanks(src,target,serviceCells))if(x.first<=left)meetRank.push_back(x);}
    else{meetRank.reserve(serviceCells.size());for(int m:serviceCells){int a=O.distTime(src,m),c=O.distTime(m,target);if(a<INF&&c<INF&&a+c<=left)meetRank.push_back({a+c,m});}sort(meetRank.begin(),meetRank.end());if(meetRank.size()>14)meetRank.resize(14);}
    for(auto [_,m]:meetRank){Path a=O.get(src,m,false);if(!a.ok||a.steps>left)continue;auto f1=executePath(b,d,a,fuel,elapsed,sch);if(!f1)continue;int arrival=elapsed+a.steps;auto stime=sch.serviceTime(m,arrival);if(!stime)continue;int wait=*stime-arrival+1;Path c=O.get(m,target,false);if(!c.ok)continue;int depart=*stime+1; // require one complete overlap step before relying on the refill
        auto f2=executePath(b,d,c,b.fuelLimit,depart,sch);if(!f2)continue;int total=a.steps+wait+c.steps;if(total>left)continue;vector<int> cmds=a.dirs;if(wait)cmds.push_back(-wait);cmds.insert(cmds.end(),c.dirs.begin(),c.dirs.end());vector<int> cells=a.cells;if(!c.cells.empty())cells.insert(cells.end(),c.cells.begin()+1,c.cells.end());Path dummy;dummy.ok=true;consider(dummy,*f2,cmds,cells);
    }
    O.legMemo.put(query,best);
    return best;
}

struct RouteState {int pos=0,elapsed=0,fuel=0;Mask visitMask,brandMask;int stockWeight=0;vector<int>cmds;array<long long,8> cachedRank{};};
struct Route {vector<int>actions;Mask visitMask,brandMask;int endPos=0,endFuel=0,elapsed=0;array<long long,8> cachedRank{};};
static optional<Route> routeFromActions(const Board& b,const Day& d,int ai,const Schedule& sch,const vector<int>& actions);

struct RouteRank {array<long long,8> k{};const auto& tie()const{return k;}bool operator<(const RouteRank&o)const{return k<o.k;}};

static RouteRank routeRank(const Board& b,const History& h,const RouteState&s,const vector<int>&brandFreq,optional<int>requiredBrand={},bool rareFirst=false){
    long long rare=0;for(int i=0;i<(int)b.brands.size();++i)if(s.brandMask.test(i))rare+=10000/max(1,brandFreq[i]);if(requiredBrand){auto it=b.brandIndex.find(*requiredBrand);if(it!=b.brandIndex.end()&&s.brandMask.test(it->second))rare+=100000000LL;}
    int v=popc(s.visitMask),nm=popc(s.brandMask&~h.matchMask),br=popc(s.brandMask),eff=v*10000/max(1,s.elapsed);RouteRank r;if(rareFirst)r.k={nm,rare,br,v,s.stockWeight,eff,s.fuel,-s.elapsed};else r.k={nm,br,rare,v,s.stockWeight,eff,s.fuel,-s.elapsed};return r;
}

static void addVisitedOnCells(const Board& b,const vector<int>&cells,Mask&vm,Mask&bm,int&sw){for(size_t k=1;k<cells.size();++k){auto it=b.spotAt.find(cells[k]);if(it==b.spotAt.end())continue;int si=it->second;if(vm.test(si))continue;vm.set(si);setBrand(b,bm,b.spots[si].brand);sw+=b.spots[si].stocks;}}

static vector<Route> genRoutes(const Board& b,const Day& d,const History& h,int ai,Oracle&O,const Schedule&sch,int beam=96,int keep=56,optional<int>requiredBrand={},Deadline dl={},bool rareFirst=false){
    vector<int> freq(b.brands.size(),0);for(auto&s:b.spots)++freq[b.brandIndex.at(s.brand)];vector<int> service=sch.cells();const Agent&a=d.agents[ai];RouteState init;init.pos=a.pos;init.fuel=a.fuel;
    vector<RouteState> front{init},archive{init};
    // Stock refreshes between days, but a patrol only collects on arrival.  If
    // it starts on a spot, offer the smallest legal re-entry cycle as a normal
    // route seed.  This replaces the old phantom start-of-day collection with
    // an explicit, exact-simulated local-search move that works on every map.
    auto startSpot=b.spotAt.find(a.pos);
    if(startSpot!=b.spotAt.end())for(int dir=0;dir<6;++dir){
        int mid=neigh(b,a.pos,dir);if(mid<0)continue;
        Leg out=bestLeg(b,d,O,a.pos,mid,a.fuel,0,sch,service);if(!out.ok||out.steps<=0)continue;
        Leg back=bestLeg(b,d,O,mid,a.pos,out.fuelAfter,out.steps,sch,service);if(!back.ok||back.steps<=0||out.steps+back.steps>d.steps)continue;
        RouteState z=init;z.elapsed=out.steps+back.steps;z.fuel=back.fuelAfter;
        z.cmds=out.cmds;z.cmds.insert(z.cmds.end(),back.cmds.begin(),back.cmds.end());
        addVisitedOnCells(b,out.cells,z.visitMask,z.brandMask,z.stockWeight);
        addVisitedOnCells(b,back.cells,z.visitMask,z.brandMask,z.stockWeight);
        if(z.visitMask.any()){archive.push_back(z);front.push_back(move(z));}
    }
    int maxDepth=min(24,(int)b.spots.size());
    bool stop=false;
    for(int dep=0;dep<maxDepth && !stop;++dep){
        if(expired(dl))break;
        vector<RouteState> exp;
        for(auto&s:front){
            if(expired(dl)){stop=true;break;}
            vector<RouteState> opts;opts.reserve(b.spots.size());
            for(int si=0;si<(int)b.spots.size();++si){
                if((si&7)==0 && expired(dl)){stop=true;break;}
                if(s.visitMask.test(si))continue;
                auto&sp=b.spots[si];Leg leg=bestLeg(b,d,O,s.pos,sp.pos,s.fuel,s.elapsed,sch,service);if(!leg.ok||leg.steps<=0)continue;RouteState z=s;z.pos=sp.pos;z.elapsed+=leg.steps;z.fuel=leg.fuelAfter;z.cmds.insert(z.cmds.end(),leg.cmds.begin(),leg.cmds.end());addVisitedOnCells(b,leg.cells,z.visitMask,z.brandMask,z.stockWeight);if(z.visitMask==s.visitMask)continue;opts.push_back(move(z));
            }
            for(auto&x:opts)x.cachedRank=routeRank(b,h,x,freq,requiredBrand,rareFirst).k;sort(opts.begin(),opts.end(),[&](auto&x,auto&y){return y.cachedRank<x.cachedRank;});int branch=min(10,(int)opts.size());for(int i=0;i<branch;++i)exp.push_back(move(opts[i]));
        }
        if(exp.empty())break;
        sort(exp.begin(),exp.end(),[&](auto&x,auto&y){if(x.cachedRank!=y.cachedRank)return y.cachedRank<x.cachedRank;return x.cmds<y.cmds;});
        vector<RouteState> uniq;unordered_set<uint64_t> seen;for(auto&x:exp){uint64_t sig=(uint64_t)x.pos*0x9e3779b97f4a7c15ULL ^ maskHash64(x.visitMask,(int)b.spots.size()) ^ ((uint64_t)(x.elapsed/2)<<32) ^ (uint64_t)(x.fuel/2);if(seen.insert(sig).second){uniq.push_back(move(x));if((int)uniq.size()>=beam)break;}}front=move(uniq);archive.insert(archive.end(),front.begin(),front.end());
    }
    for(auto&x:archive)x.cachedRank=routeRank(b,h,x,freq,requiredBrand,rareFirst).k;sort(archive.begin(),archive.end(),[&](auto&x,auto&y){return y.cachedRank<x.cachedRank;});vector<Route> out;set<vector<int>> seenA;for(auto&s:archive){vector<int>commands=s.cmds;int rem=d.steps-s.elapsed;if(rem>0)commands.push_back(-rem);if(!seenA.insert(commands).second)continue;auto exact=routeFromActions(b,d,ai,sch,commands);if(!exact)continue;exact->elapsed=s.elapsed;out.push_back(move(*exact));if((int)out.size()>=keep)break;}return out;
}

static optional<Route> routeFromActions(const Board& b,const Day& d,int ai,const Schedule& sch,const vector<int>& actions){
    if(ai<0||ai>=(int)d.agents.size()||d.agents[ai].kind!=PATROL)return nullopt;
    int pos=d.agents[ai].pos,fuel=d.agents[ai].fuel,t=0;Mask vm,bm;
    auto visit=[&](){auto it=b.spotAt.find(pos);if(it!=b.spotAt.end()){int si=it->second;vm.set(si);setBrand(b,bm,b.spots[si].brand);}};
    for(int cmd:actions){
        if(cmd<0){int dur=-cmd;if(dur<=0||t+dur>d.steps)return nullopt;for(int z=t;z<t+dur;++z)if(sch.active(pos,z))fuel=b.fuelLimit;t+=dur;}
        else{if(cmd>5||t>=d.steps)return nullopt;int nx=neigh(b,pos,cmd);if(nx<0)return nullopt;int need=fuelCost(b,pos),dur=stepCost(b,d,pos);if(need>=INF||dur>=INF||fuel<need||t+dur>d.steps)return nullopt;fuel-=need;auto st=sch.serviceTime(pos,t);if(st&&*st<t+dur)fuel=b.fuelLimit;t+=dur;pos=nx;visit();}
    }
    if(t!=d.steps)return nullopt;
    return Route{actions,vm,bm,pos,fuel,d.steps};
}

static vector<Route> routePool(const Board& b,const Day& d,const History& h,int ai,Oracle&O,const Schedule&sch,int beam,int keep,Deadline dl={},const vector<int>* seedActions=nullptr,bool rareFirst=false){
    auto base=genRoutes(b,d,h,ai,O,sch,beam,keep,{},dl,rareFirst);set<vector<int>>seen;for(auto&r:base)seen.insert(r.actions);
    // Lightweight column pricing: only brands underrepresented in the base pool get a targeted beam.
    // This keeps complementary routes without multiplying the route search by every brand.
    int perTarget=max(2,keep/max(1,(int)b.brands.size())/2);
    for(int bi=0;bi<(int)b.brands.size() && !expired(dl);++bi){
        int br=b.brands[bi];auto x=genRoutes(b,d,h,ai,O,sch,max(24,beam/4),perTarget,br,dl,rareFirst);for(auto&r:x)if(seen.insert(r.actions).second)base.push_back(move(r));
    }
    optional<Route> seed;if(seedActions)seed=routeFromActions(b,d,ai,sch,*seedActions);if(seed&&seen.insert(seed->actions).second)base.push_back(*seed);
    vector<int>freq(b.brands.size(),0);for(auto&s:b.spots)++freq[b.brandIndex.at(s.brand)];for(auto&x:base){RouteState a{x.endPos,x.elapsed,x.endFuel,x.visitMask,x.brandMask,0,{}};x.cachedRank=routeRank(b,h,a,freq,{},rareFirst).k;}sort(base.begin(),base.end(),[&](auto&x,auto&y){return y.cachedRank<x.cachedRank;});if((int)base.size()>keep*2){bool keepSeed=seed.has_value();Route sr;if(keepSeed)sr=*seed;base.resize(keep*2);if(keepSeed&&none_of(base.begin(),base.end(),[&](const Route&r){return r.actions==sr.actions;}))base.back()=move(sr);}return base;
}

struct Joint {vector<int> choice;vector<uint8_t>cnt;Mask brandMask;int servings=0,fuelSum=0;vector<int>endPos,endFuel;tuple<int,int,int,int,int> cachedRank{};};

static int servingsOf(const Board&b,const vector<uint8_t>&c){int s=0;for(int i=0;i<(int)b.spots.size();++i)s+=min((int)c[i],b.spots[i].stocks);return s;}

static tuple<int,int,int,int,int> jointRank(const Board&b,const History&h,const Joint&j,bool finalDay){int newMatch=popc(j.brandMask&~h.matchMask),daily=popc(j.brandMask);int mobility=0;for(int f:j.endFuel)mobility+=min(f,b.fuelLimit);if(finalDay)return {newMatch,daily,j.servings,mobility,j.fuelSum};return {newMatch,daily,mobility,j.servings,j.fuelSum};}

static vector<Joint> combine(const Board&b,const History&h,const vector<vector<Route>>&pools,int width,bool finalDay){vector<Joint>beam(1);beam[0].cnt.assign(b.spots.size(),0);for(int ai=0;ai<(int)pools.size();++ai){vector<Joint>nxt;for(auto&st:beam)for(int ri=0;ri<(int)pools[ai].size();++ri){auto& r=pools[ai][ri];Joint z=st;z.choice.push_back(ri);z.brandMask|=r.brandMask;for(int si=0;si<(int)b.spots.size();++si)if(r.visitMask.test(si)&&z.cnt[si]<255)++z.cnt[si];z.servings=servingsOf(b,z.cnt);z.fuelSum+=r.endFuel;z.endPos.push_back(r.endPos);z.endFuel.push_back(r.endFuel);nxt.push_back(move(z));}
        for(auto&x:nxt)x.cachedRank=jointRank(b,h,x,finalDay);sort(nxt.begin(),nxt.end(),[&](auto&x,auto&y){auto rx=x.cachedRank,ry=y.cachedRank;if(rx!=ry)return ry<rx;return x.choice<y.choice;});
        vector<Joint>uniq;set<pair<string,vector<int>>>seen;for(auto&x:nxt){vector<int>sig=x.endPos;sort(sig.begin(),sig.end());auto key=make_pair(maskKey(x.brandMask,(int)b.brands.size()),sig);if(seen.insert(key).second|| (int)uniq.size()<width/2){uniq.push_back(move(x));if((int)uniq.size()>=width)break;}}beam=move(uniq);}return beam;}


struct Plan {vector<vector<int>>actions;SimResult sim;string tankerLabel;int futurePotential=0,stranded=0;int tankerCentral=0;int serviceDeficit=0;};
static int tankerCentrality(const Board&b,Oracle&O,const vector<int>&tf){if(tf.empty())return 0;long long sum=0;for(auto&s:b.spots){int best=INF;for(int t:tf)best=min(best,O.distTime(t,s.pos));sum+=min(best,1000000);}return (int)-min(sum,1000000000LL);}
static int futurePotential(const Board&,const SimResult&,Oracle&,const vector<int>&);
static int strandedCount(const SimResult&,Oracle&,const vector<int>&);

// Targeted exact-ish coverage repair.  Starting from a complete joint plan, replace one
// patrol route at a time.  The replacement must preserve brands that only that patrol
// currently covers and additionally cover one missing brand.  A Pareto label search over
// (required-brand subset, current cell) uses the same time-dependent refuel schedule as
// the main beam.  This catches tight non-greedy permutations that a reward beam can prune.
struct RepairLabel {
    uint64_t reqMask=0;
    int pos=0, elapsed=0, fuel=0;
    Mask visitMask, brandMask;
    vector<int> cmds;
};

static vector<Route> repairRoutesForRequired(
    const Board& b,const Day& d,int ai,Oracle& O,const Schedule& sch,
    const vector<int>& requiredBrandIdx,Deadline dl,int maxComplete=24)
{
    vector<Route> complete;
    if(requiredBrandIdx.empty() || requiredBrandIdx.size()>20) return complete;
    const Agent&a=d.agents[ai];
    unordered_map<int,int> localBit; for(int j=0;j<(int)requiredBrandIdx.size();++j)localBit[requiredBrandIdx[j]]=j;
    uint64_t full=(requiredBrandIdx.size()==64?~0ULL:((1ULL<<requiredBrandIdx.size())-1));
    vector<vector<int>> targetSpots(requiredBrandIdx.size());
    for(int si=0;si<(int)b.spots.size();++si){int bi=b.brandIndex.at(b.spots[si].brand);auto it=localBit.find(bi);if(it!=localBit.end())targetSpots[it->second].push_back(si);}
    for(auto&v:targetSpots)if(v.empty())return complete;

    RepairLabel init;init.pos=a.pos;init.fuel=a.fuel;
    auto touch=[&](RepairLabel&z,int pos){auto it=b.spotAt.find(pos);if(it==b.spotAt.end())return;int si=it->second;z.visitMask.set(si);int bi=b.brandIndex.at(b.spots[si].brand);z.brandMask.set(bi);auto q=localBit.find(bi);if(q!=localBit.end())z.reqMask|=1ULL<<q->second;};
    touch(init,a.pos);

    struct QNode {int covered,elapsed,negFuel,serial;RepairLabel z;};
    struct QCmp {bool operator()(QNode const&a,QNode const&c)const{return tuple(a.covered,-a.elapsed,-a.negFuel)<tuple(c.covered,-c.elapsed,-c.negFuel);}};
    priority_queue<QNode,vector<QNode>,QCmp> pq;int serial=0;pq.push({__builtin_popcountll(init.reqMask),0,-init.fuel,serial++,init});
    // For each (subset,pos), keep a tiny Pareto frontier in (elapsed,fuel).
    struct PF {int elapsed,fuel,extra;};
    unordered_map<uint64_t,vector<PF>> pareto;
    auto accept=[&](RepairLabel const&z){uint64_t key=(z.reqMask*11995408973635179863ULL)^uint64_t(z.pos);int extra=popc(z.brandMask);auto&v=pareto[key];for(auto&e:v)if(e.elapsed<=z.elapsed&&e.fuel>=z.fuel&&e.extra>=extra)return false;v.erase(remove_if(v.begin(),v.end(),[&](PF const&e){return z.elapsed<=e.elapsed&&z.fuel>=e.fuel&&extra>=e.extra;}),v.end());v.push_back({z.elapsed,z.fuel,extra});if(v.size()>4){sort(v.begin(),v.end(),[](auto&x,auto&y){return tuple(x.elapsed,-x.fuel,-x.extra)<tuple(y.elapsed,-y.fuel,-y.extra);});v.resize(4);}return true;};
    accept(init);vector<int> service=sch.cells();int pops=0;
    while(!pq.empty()&&!expired(dl)&&pops<60000){auto cur=move(const_cast<QNode&>(pq.top()).z);pq.pop();++pops;
        if(cur.reqMask==full){vector<int>cmd=cur.cmds;int rem=d.steps-cur.elapsed;if(rem>0)cmd.push_back(-rem);complete.push_back({move(cmd),cur.visitMask,cur.brandMask,cur.pos,cur.fuel,cur.elapsed});if((int)complete.size()>=maxComplete)break;continue;}
        // Expand only brands still required.  Visiting intermediate spots updates reqMask automatically.
        vector<pair<int,int>> choices; // optimistic distance, spot index
        for(int j=0;j<(int)requiredBrandIdx.size();++j)if(!(cur.reqMask>>j&1))for(int si:targetSpots[j]){int lb=O.distTime(cur.pos,b.spots[si].pos);if(lb<INF&&cur.elapsed+lb<=d.steps)choices.push_back({lb,si});}
        sort(choices.begin(),choices.end());if(choices.size()>40)choices.resize(40);
        for(auto[_,si]:choices){if(cur.visitMask.test(si))continue;auto&sp=b.spots[si];Leg leg=bestLeg(b,d,O,cur.pos,sp.pos,cur.fuel,cur.elapsed,sch,service);if(!leg.ok||leg.steps<=0)continue;RepairLabel z=cur;z.pos=sp.pos;z.elapsed+=leg.steps;z.fuel=leg.fuelAfter;z.cmds.insert(z.cmds.end(),leg.cmds.begin(),leg.cmds.end());int dummyStock=0;addVisitedOnCells(b,leg.cells,z.visitMask,z.brandMask,dummyStock); // stock weight irrelevant here
            // addVisitedOnCells cannot update local required bits, so scan newly accumulated brand mask.
            for(int j=0;j<(int)requiredBrandIdx.size();++j)if(z.brandMask.test(requiredBrandIdx[j]))z.reqMask|=1ULL<<j;
            if(!accept(z))continue;pq.push({__builtin_popcountll(z.reqMask),z.elapsed,-z.fuel,serial++,move(z)});
        }
    }
    // Deduplicate and favor fast routes with more incidental coverage/fuel.
    set<vector<int>>seen;vector<Route>out;sort(complete.begin(),complete.end(),[](auto&x,auto&y){return tuple(x.elapsed,-popc(x.brandMask),-x.endFuel)<tuple(y.elapsed,-popc(y.brandMask),-y.endFuel);});for(auto&r:complete)if(seen.insert(r.actions).second){out.push_back(move(r));if((int)out.size()>=maxComplete)break;}return out;
}

static Plan repairCoverage(const Board&b,const Day&d,const History&h,Plan best,Deadline dl){
    if(expired(dl))return best;Oracle O(b,d);auto scoreOf=[&](const Plan&p){return tuple(popc(p.sim.matchMask),h.dailySum+popc(p.sim.dailyMask),h.totalParts+p.sim.parts);};
    for(int round=0;round<4&&!expired(dl);++round){bool changed=false;Schedule sch=makeSchedule(b,d,best.actions);vector<optional<Route>> cur(d.agents.size());for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==PATROL)cur[i]=routeFromActions(b,d,i,sch,best.actions[i]);
        Mask all;for(int i=0;i<(int)b.brands.size();++i)all.set(i);Mask missing=all&~best.sim.dailyMask;if(missing.none())break;
        vector<int>targets;for(int bi=0;bi<(int)b.brands.size();++bi)if(missing.test(bi))targets.push_back(bi);
        // Brands absent from the match get first priority, then rare spot brands.
        vector<int>freq(b.brands.size());for(auto&s:b.spots)++freq[b.brandIndex.at(s.brand)];sort(targets.begin(),targets.end(),[&](int x,int y){bool mx=!best.sim.matchMask.test(x),my=!best.sim.matchMask.test(y);if(mx!=my)return mx>my;if(freq[x]!=freq[y])return freq[x]<freq[y];return x<y;});
        for(int target:targets){if(expired(dl)||changed)break;for(int ai=0;ai<(int)d.agents.size()&&!changed;++ai){if(d.agents[ai].kind!=PATROL||!cur[ai])continue;Mask other;for(int j=0;j<(int)d.agents.size();++j)if(j!=ai&&d.agents[j].kind==PATROL&&cur[j])other|=cur[j]->brandMask;Mask uniquePreserve=best.sim.dailyMask&~other;vector<Mask> requirements;Mask strict=cur[ai]->brandMask;strict.set(target);requirements.push_back(strict);uniquePreserve.set(target);if(uniquePreserve!=strict)requirements.push_back(uniquePreserve);for(const Mask&preserve:requirements){vector<int>req;for(int bi=0;bi<(int)b.brands.size();++bi)if(preserve.test(bi))req.push_back(bi);if(req.size()>16)continue;auto routes=repairRoutesForRequired(b,d,ai,O,sch,req,dl,18);for(auto&r:routes){if(expired(dl))break;auto acts=best.actions;acts[ai]=r.actions;auto sim=simulate(b,d,acts,h);if(!sim.valid)continue;vector<int>tf;for(auto&a:sim.agents)if(a.kind==REFUEL)tf.push_back(a.pos);Plan cand{move(acts),move(sim),best.tankerLabel+"+repair",0,0};cand.futurePotential=futurePotential(b,cand.sim,O,tf);cand.stranded=strandedCount(cand.sim,O,tf);if(scoreOf(best)<scoreOf(cand)){best=move(cand);changed=true;break;}}if(changed)break;}
        }}if(!changed)break;
    }return best;
}



// Safe serving densifier: spend only trailing wait time on closed excursions that
// return each patrol to the exact same terminal cell and never reduce terminal fuel.
// This imports the high-density insertion idea from the route-service solver without
// sacrificing the next-day state produced by the mobile-refuel/coverage solver.
struct PrefixState {
    bool ok=false; int pos=0,fuel=0,elapsed=0; Mask visitMask,brandMask;
};

static PrefixState patrolPrefixState(const Board&b,const Day&d,int ai,const Schedule&sch,const vector<int>&actions){
    PrefixState z; if(ai<0||ai>=(int)d.agents.size()||d.agents[ai].kind!=PATROL)return z;
    z.pos=d.agents[ai].pos; z.fuel=d.agents[ai].fuel; z.elapsed=0;
    auto visit=[&](){auto it=b.spotAt.find(z.pos);if(it!=b.spotAt.end()){z.visitMask.set(it->second);setBrand(b,z.brandMask,b.spots[it->second].brand);}};
    for(int cmd:actions){
        if(cmd<0){int dur=-cmd;if(dur<=0||z.elapsed+dur>d.steps)return z;for(int t=z.elapsed;t<z.elapsed+dur;++t)if(sch.active(z.pos,t))z.fuel=b.fuelLimit;z.elapsed+=dur;}
        else{if(cmd>5||z.elapsed>=d.steps)return z;int nx=neigh(b,z.pos,cmd);if(nx<0)return z;int need=fuelCost(b,z.pos),dur=stepCost(b,d,z.pos);if(need>=INF||dur>=INF||z.fuel<need||z.elapsed+dur>d.steps)return z;z.fuel-=need;auto st=sch.serviceTime(z.pos,z.elapsed);if(st&&*st<z.elapsed+dur)z.fuel=b.fuelLimit;z.elapsed+=dur;z.pos=nx;visit();}
    }
    z.ok=true; return z;
}


static optional<Route> denseRouteFromSequence(const Board&b,const Day&d,int ai,Oracle&O,const Schedule&sch,const vector<int>&seq,int terminal,int minFuel){
    const Agent&a=d.agents[ai];int pos=a.pos,fuel=a.fuel,t=0;vector<int>cmds;vector<int>service=sch.cells();
    for(int si:seq){if(si<0||si>=(int)b.spots.size())return nullopt;int z=b.spots[si].pos;if(z==pos)continue;Leg l=bestLeg(b,d,O,pos,z,fuel,t,sch,service);if(!l.ok)return nullopt;cmds.insert(cmds.end(),l.cmds.begin(),l.cmds.end());t+=l.steps;fuel=l.fuelAfter;pos=z;}
    if(pos!=terminal){Leg l=bestLeg(b,d,O,pos,terminal,fuel,t,sch,service);if(!l.ok)return nullopt;cmds.insert(cmds.end(),l.cmds.begin(),l.cmds.end());t+=l.steps;fuel=l.fuelAfter;pos=terminal;}
    if(t>d.steps)return nullopt;if(t<d.steps)cmds.push_back(-(d.steps-t));auto r=routeFromActions(b,d,ai,sch,cmds);if(!r||r->endPos!=terminal||r->endFuel<minFuel)return nullopt;return r;
}

static vector<int> insertedCopy(const vector<int>&seq,int index,int value){
    if(index<0||index>(int)seq.size())return seq;
    vector<int> out;out.reserve(seq.size()+1);
    out.insert(out.end(),seq.begin(),seq.begin()+index);out.push_back(value);
    out.insert(out.end(),seq.begin()+index,seq.end());return out;
}

static vector<Route> generateDenseSameTerminal(const Board&b,const Day&d,int ai,Oracle&O,const Schedule&sch,int terminal,int minFuel,Deadline dl,int restarts=10,int rcl=10){
    vector<Route>out;set<vector<int>>seen;mt19937 rng(0x51A7E123u+(unsigned)d.day*1009u+(unsigned)ai*65537u);
    auto staticDelta=[&](const vector<int>&seq,int si,int k){int z=b.spots[si].pos;int prev=(k==0?d.agents[ai].pos:b.spots[seq[k-1]].pos);int nxt=(k==(int)seq.size()?terminal:b.spots[seq[k]].pos);int a=O.distTime(prev,z),c=O.distTime(z,nxt),old=O.distTime(prev,nxt);if(a>=INF||c>=INF||old>=INF)return INF;return a+c-old;};
    for(int rr=0;rr<restarts&&!expired(dl);++rr){vector<int>seq;optional<Route>cur=denseRouteFromSequence(b,d,ai,O,sch,seq,terminal,minFuel);if(!cur)continue;
        while(!expired(dl)){
            struct C{int delta,si,k;};vector<C>cand;vector<char>used(b.spots.size());for(int x:seq)used[x]=1;
            for(int si=0;si<(int)b.spots.size();++si)if(!used[si])for(int k=0;k<=(int)seq.size();++k){int de=staticDelta(seq,si,k);if(de<INF)cand.push_back({de,si,k});}
            if(cand.empty())break;sort(cand.begin(),cand.end(),[](const C&a,const C&c){return tuple(a.delta,a.si,a.k)<tuple(c.delta,c.si,c.k);});
            int inspect=min((int)cand.size(),max(24,rcl*4));struct F{C c;Route r;};vector<F>feas;feas.reserve(inspect);
            for(int q=0;q<inspect&&!expired(dl);++q){auto x=cand[q];auto ns=insertedCopy(seq,x.k,x.si);auto nr=denseRouteFromSequence(b,d,ai,O,sch,ns,terminal,minFuel);if(nr)feas.push_back({x,move(*nr)});}
            if(feas.empty())break;sort(feas.begin(),feas.end(),[](const F&a,const F&c){auto ka=tuple(a.c.delta,-popc(a.r.visitMask),-popc(a.r.brandMask),a.r.elapsed,-a.r.endFuel);auto kc=tuple(c.c.delta,-popc(c.r.visitMask),-popc(c.r.brandMask),c.r.elapsed,-c.r.endFuel);return ka<kc;});
            int m=min((int)feas.size(),max(1,min(rcl,4)));uniform_int_distribution<int>pick(0,m-1);auto chosen=move(feas[pick(rng)]);seq=insertedCopy(seq,chosen.c.k,chosen.c.si);cur=move(chosen.r);
        }
        // 2-opt descent under exact mobile-refuel timing and terminal-state constraint.
        if(cur)for(int it=0;it<10&&!expired(dl);++it){bool ch=false;Route best=*cur;vector<int>bestSeq=seq;for(int l=0;l+1<(int)seq.size()&&!expired(dl);++l)for(int r=l+2;r<=(int)seq.size()&&!expired(dl);++r){auto ns=seq;reverse(ns.begin()+l,ns.begin()+r);auto nr=denseRouteFromSequence(b,d,ai,O,sch,ns,terminal,minFuel);if(!nr)continue;auto kb=tuple(popc(best.visitMask),popc(best.brandMask),-best.elapsed,best.endFuel),kn=tuple(popc(nr->visitMask),popc(nr->brandMask),-nr->elapsed,nr->endFuel);if(kb<kn){best=move(*nr);bestSeq=move(ns);ch=true;}}if(!ch)break;seq=move(bestSeq);cur=move(best);}
        if(cur&&seen.insert(cur->actions).second)out.push_back(move(*cur));
    }
    sort(out.begin(),out.end(),[](const Route&a,const Route&c){return tuple(popc(a.visitMask),popc(a.brandMask),-a.elapsed,a.endFuel)>tuple(popc(c.visitMask),popc(c.brandMask),-c.elapsed,c.endFuel);});return out;
}

static Plan densifySameTerminal(const Board&b,const Day&d,const History&h,Plan best,Deadline dl){
    if(expired(dl))return best;Oracle O(b,d);auto lex=[&](const Plan&p){return tuple(popc(p.sim.matchMask),h.dailySum+popc(p.sim.dailyMask),h.totalParts+p.sim.parts);};
    for(int round=0;round<2&&!expired(dl);++round){bool changed=false;Schedule sch=makeSchedule(b,d,best.actions);for(int ai=0;ai<(int)d.agents.size()&&!expired(dl);++ai){if(d.agents[ai].kind!=PATROL)continue;int terminal=best.sim.agents[ai].pos,minFuel=best.sim.agents[ai].fuel;auto routes=generateDenseSameTerminal(b,d,ai,O,sch,terminal,minFuel,dl,8,8);Plan local=best;bool have=false;for(auto&r:routes){if(expired(dl))break;auto acts=best.actions;acts[ai]=r.actions;auto sim=simulate(b,d,acts,h);if(!sim.valid||sim.agents[ai].pos!=terminal||sim.agents[ai].fuel<minFuel)continue;bool same=true;for(int j=0;j<(int)sim.agents.size();++j)if(j!=ai&&(sim.agents[j].pos!=best.sim.agents[j].pos||sim.agents[j].fuel!=best.sim.agents[j].fuel)){same=false;break;}if(!same)continue;Plan q{move(acts),move(sim),best.tankerLabel+"+grasp",best.futurePotential,best.stranded};if(lex(best)<lex(q)&&(!have||lex(local)<lex(q))){local=move(q);have=true;}}if(have){best=move(local);changed=true;sch=makeSchedule(b,d,best.actions);}}
        if(!changed)break;
    }
    vector<int>tf;for(auto&a:best.sim.agents)if(a.kind==REFUEL)tf.push_back(a.pos);best.futurePotential=futurePotential(b,best.sim,O,tf);best.stranded=strandedCount(best.sim,O,tf);return best;
}

static Plan densifyTrailingSlack(const Board&b,const Day&d,const History&h,Plan best,Deadline dl,int maxRounds=24){
    if(expired(dl))return best;
    Oracle O(b,d);
    auto lex=[&](const Plan&p){return tuple(popc(p.sim.matchMask),h.dailySum+popc(p.sim.dailyMask),h.totalParts+p.sim.parts);};
    int rounds=0;
    while(rounds++<maxRounds && !expired(dl)){
        bool changed=false;
        Schedule sch=makeSchedule(b,d,best.actions); vector<int> service=sch.cells();
        Plan roundBest=best; bool haveRound=false;
        for(int ai=0;ai<(int)d.agents.size()&&!expired(dl);++ai){
            if(d.agents[ai].kind!=PATROL)continue;
            auto acts0=best.actions[ai]; if(acts0.empty()||acts0.back()>=0)continue;
            int slack=-acts0.back(); if(slack<=0)continue; acts0.pop_back();
            PrefixState ps=patrolPrefixState(b,d,ai,sch,acts0); if(!ps.ok||ps.elapsed+slack!=d.steps)continue;
            int terminal=best.sim.agents[ai].pos, minFuel=best.sim.agents[ai].fuel;
            if(ps.pos!=terminal)continue; // trailing wait must be at the current terminal cell
            // Rank unvisited targets by direct round-trip lower bound. Exact simulation is the final authority.
            vector<pair<int,int>> cand;
            for(int si=0;si<(int)b.spots.size();++si){
                if(ps.visitMask.test(si))continue; int z=b.spots[si].pos;
                int a=O.distTime(ps.pos,z),c=O.distTime(z,terminal); if(a>=INF||c>=INF||a+c>slack)continue;
                cand.push_back({a+c,si});
            }
            sort(cand.begin(),cand.end()); if(cand.size()>48)cand.resize(48);
            for(auto [_,si]:cand){
                if(expired(dl))break; int z=b.spots[si].pos;
                Leg l1=bestLeg(b,d,O,ps.pos,z,ps.fuel,ps.elapsed,sch,service); if(!l1.ok)continue;
                Leg l2=bestLeg(b,d,O,z,terminal,l1.fuelAfter,ps.elapsed+l1.steps,sch,service); if(!l2.ok)continue;
                int used=l1.steps+l2.steps; if(used>slack)continue;
                vector<int> na=acts0; na.insert(na.end(),l1.cmds.begin(),l1.cmds.end());na.insert(na.end(),l2.cmds.begin(),l2.cmds.end());int rem=slack-used;if(rem>0)na.push_back(-rem);
                auto all=best.actions; all[ai]=move(na); auto sim=simulate(b,d,all,h); if(!sim.valid)continue;
                if(sim.agents[ai].pos!=terminal||sim.agents[ai].fuel<minFuel)continue;
                // Strictly preserve every other terminal state; this makes the modification
                // a local serving improvement rather than a hidden future-state trade.
                bool same=true;for(int j=0;j<(int)sim.agents.size();++j)if(j!=ai){if(sim.agents[j].pos!=best.sim.agents[j].pos||sim.agents[j].fuel!=best.sim.agents[j].fuel){same=false;break;}}if(!same)continue;
                Plan q{move(all),move(sim),best.tankerLabel+"+dense",best.futurePotential,best.stranded};
                if(lex(best)<lex(q) && (!haveRound||lex(roundBest)<lex(q))){roundBest=move(q);haveRound=true;}
            }
        }
        if(haveRound){best=move(roundBest);changed=true;}
        if(!changed)break;
    }
    // Recompute safety metadata; terminal states should be identical-or-better, but keep this exact.
    vector<int>tf;for(auto&a:best.sim.agents)if(a.kind==REFUEL)tf.push_back(a.pos);best.futurePotential=futurePotential(b,best.sim,O,tf);best.stranded=strandedCount(best.sim,O,tf);
    return best;
}

static int futurePotential(const Board&b,const SimResult&r,Oracle&O,const vector<int>&tankerFinal){
    Mask mask;for(auto&a:r.agents)if(a.kind==PATROL){for(auto&s:b.spots){int df=O.distFuel(a.pos,s.pos);if(df<=a.fuel)setBrand(b,mask,s.brand);}for(int tp:tankerFinal){if(a.pos==tp){for(int i=0;i<(int)b.brands.size();++i)mask.set(i);break;}}}return popc(mask);
}

static int strandedCount(const SimResult&r,Oracle&O,const vector<int>&tankerFinal){int c=0;if(tankerFinal.empty())return 0;for(auto&a:r.agents)if(a.kind==PATROL){int best=INF;for(int t:tankerFinal)best=min(best,O.distFuel(a.pos,t));if(best>a.fuel)++c;}return c;}

static int serviceDeficit(const SimResult&r,Oracle&O,const vector<int>&tankerFinal){
    if(tankerFinal.empty())return 0;long long sum=0;for(auto&a:r.agents)if(a.kind==PATROL){int best=INF;for(int t:tankerFinal)best=min(best,O.distFuel(a.pos,t));if(best>=INF/2){sum+=100000;continue;}sum+=max(0,best-a.fuel);}return (int)min<long long>(sum,100000000);
}

struct SolverConfig {int tankerPlans=14,routeBeam=88,routesKeep=44,jointBeam=512,evalTop=96;double seconds=0;int urgencyDiv=3,tankerDepth=4;bool rareFirst=false,useSeed=true,legCache=true;string lane="rescue-brand";};

static Plan solveDay(const Board&b,const Day&d,const History&h,const SolverConfig&cfg,const vector<vector<int>>* seedActions=nullptr){
    Oracle O(b,d);O.legMemo.enabled=cfg.legCache;auto tplans=buildTankerPlans(b,d,h,O,cfg.tankerPlans,cfg.useSeed?seedActions:nullptr,cfg.urgencyDiv,cfg.tankerDepth);vector<int>patrols;for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==PATROL)patrols.push_back(i);if(patrols.empty())throw runtime_error("no patrol agent");
    auto started=Clock::now();Deadline deadline;if(cfg.seconds>0)deadline=started+chrono::duration_cast<Clock::duration>(chrono::duration<double>(max(0.05,cfg.seconds*0.95)));Plan best;bool have=false;
    // Force rescue-oriented schedules to be evaluated before central schedules.
    for(int pi=0;pi<(int)tplans.size();++pi){if(expired(deadline))break;auto&tp=tplans[pi];O.resetScheduleMemo();Schedule sch=makeSchedule(b,d,tp.actions);vector<vector<Route>>pools;for(int ai:patrols){const vector<int>* seed=(cfg.useSeed&&seedActions&&ai<(int)seedActions->size()?&(*seedActions)[ai]:nullptr);pools.push_back(routePool(b,d,h,ai,O,sch,cfg.routeBeam,cfg.routesKeep,deadline,seed,cfg.rareFirst));}auto joints=combine(b,h,pools,cfg.jointBeam,d.day+1>=(int)b.daySteps.size());int lim=min(cfg.evalTop,(int)joints.size());for(int ji=0;ji<lim;++ji){auto&j=joints[ji];vector<vector<int>>acts(d.agents.size(),vector<int>{-d.steps});for(int k=0;k<(int)patrols.size();++k)acts[patrols[k]]=pools[k][j.choice[k]].actions;for(int i=0;i<(int)d.agents.size();++i)if(d.agents[i].kind==REFUEL)acts[i]=tp.actions[i];auto sim=simulate(b,d,acts,h);if(!sim.valid)continue;int fut=futurePotential(b,sim,O,tp.finalPos),str=strandedCount(sim,O,tp.finalPos),def=serviceDeficit(sim,O,tp.finalPos);auto rank=[&](const Plan&p){int curDaily=popc(p.sim.dailyMask),newMatch=popc(p.sim.matchMask&~h.matchMask);if(d.day+1>=(int)b.daySteps.size())return tuple(newMatch,curDaily,0,p.sim.parts,-p.stranded,-p.serviceDeficit); // final: parts first
                int minNext=INT_MAX;for(int k=1;k<=2;++k)if(d.day+k<(int)b.daySteps.size())minNext=min(minNext,b.daySteps[d.day+k]);
                if(minNext<100)return tuple(newMatch,curDaily,p.futurePotential,-p.stranded,-p.serviceDeficit,p.sim.parts);
                return tuple(newMatch,curDaily,p.futurePotential,-p.stranded,-p.serviceDeficit,p.sim.parts);};
            Plan cand{move(acts),move(sim),cfg.lane+":"+tp.label,fut,str};cand.tankerCentral=tankerCentrality(b,O,tp.finalPos);cand.serviceDeficit=def;if(!have||rank(best)<rank(cand)){best=move(cand);have=true;}}
    }
    if(!have){vector<vector<int>>acts(d.agents.size(),vector<int>{-d.steps});auto s=simulate(b,d,acts,h);if(!s.valid)throw runtime_error("even wait plan invalid");best={move(acts),move(s),"wait-fallback",0,0};}
    return best;
}

static vector<vector<int>> parseActions(json_object* root);

static Plan exactPlanFromActions(const Board&b,const Day&d,const History&h,Oracle&O,vector<vector<int>> acts,string label){
    auto sim=simulate(b,d,acts,h);if(!sim.valid)throw runtime_error("incumbent plan invalid: "+sim.error);
    vector<int> tf;for(auto&a:sim.agents)if(a.kind==REFUEL)tf.push_back(a.pos);
    int fut=futurePotential(b,sim,O,tf),str=strandedCount(sim,O,tf);
    return {move(acts),move(sim),move(label),fut,str};
}

static bool currentLexBetter(const History&h,const Plan&a,const Plan&b){
    auto rank=[&](const Plan&p){return tuple(popc(p.sim.matchMask),h.dailySum+popc(p.sim.dailyMask),h.totalParts+p.sim.parts);};
    return rank(b)<rank(a);
}

static Plan conservativeIncumbentGuard(const Board&b,const Day&d,const History&h,Plan challenger,const string&path){
    if(path.empty())return challenger;
    auto j=parseJsonFile(path);auto acts=parseActions(j.p);Oracle O(b,d);
    Plan incumbent=exactPlanFromActions(b,d,h,O,move(acts),"incumbent");
    if(!currentLexBetter(h,challenger,incumbent))return incumbent;
    bool finalDay=d.day+1>=(int)b.daySteps.size();
    bool completesMatch=popc(challenger.sim.matchMask)>popc(incumbent.sim.matchMask)
        && popc(challenger.sim.matchMask)>=(int)b.brands.size();
    bool sameState=sameContinuationState(challenger.sim,incumbent.sim);
    return (finalDay||completesMatch||sameState)?move(challenger):move(incumbent);
}

// ---------------- HTTP ----------------

#if defined(_WIN32) || defined(HX_PORTABLE_OFFLINE)
struct HttpResponse{long status=0;string body;};
static HttpResponse http(const string&,const string&,const string&,const string& body={}){throw runtime_error("plan-only build: HTTP disabled");}
static string urlEncode(const string&){throw runtime_error("plan-only build: HTTP disabled");}
#else
static size_t curlWrite(void* data,size_t size,size_t nmemb,void* user){size_t n=size*nmemb;static_cast<string*>(user)->append(static_cast<char*>(data),n);return n;}
struct HttpResponse{long status=0;string body;};
static HttpResponse http(const string&method,const string&url,const string&token,const string&body={}){
    CURL*c=curl_easy_init();if(!c)throw runtime_error("curl init failed");string out;curl_easy_setopt(c,CURLOPT_URL,url.c_str());curl_easy_setopt(c,CURLOPT_WRITEFUNCTION,curlWrite);curl_easy_setopt(c,CURLOPT_WRITEDATA,&out);curl_easy_setopt(c,CURLOPT_TIMEOUT,15L);curl_easy_setopt(c,CURLOPT_NOSIGNAL,1L);curl_easy_setopt(c,CURLOPT_PROXY,"");
    struct curl_slist*headers=nullptr;headers=curl_slist_append(headers,("Authorization: Bearer "+token).c_str());headers=curl_slist_append(headers,"Accept: application/json");headers=curl_slist_append(headers,"Content-Type: application/json");curl_easy_setopt(c,CURLOPT_HTTPHEADER,headers);
    if(method=="POST"){curl_easy_setopt(c,CURLOPT_POST,1L);curl_easy_setopt(c,CURLOPT_POSTFIELDS,body.c_str());}
    CURLcode rc=curl_easy_perform(c);long status=0;curl_easy_getinfo(c,CURLINFO_RESPONSE_CODE,&status);curl_slist_free_all(headers);curl_easy_cleanup(c);if(rc!=CURLE_OK)throw runtime_error(string("curl: ")+curl_easy_strerror(rc));return {status,move(out)};
}
static string urlEncode(const string&s){CURL*c=curl_easy_init();char*q=curl_easy_escape(c,s.c_str(),(int)s.size());string r=q?q:"";if(q)curl_free(q);curl_easy_cleanup(c);return r;}
#endif

static vector<vector<int>> parseActions(json_object* root){
    json_object* a=root;if(json_object_is_type(root,json_type_object)){a=child(root,"actions");if(!a)a=child(unwrap(root),"actions");}
    if(!a||!json_object_is_type(a,json_type_array))throw runtime_error("actions JSON must be an array or object with actions");
    vector<vector<int>> out;for(int i=0;i<(int)json_object_array_length(a);++i){auto*x=json_object_array_get_idx(a,i);if(!json_object_is_type(x,json_type_array))throw runtime_error("each agent action must be an array");out.push_back(intArray(x));}return out;
}

static string jsonActions(const vector<vector<int>>&a){json_object*root=json_object_new_array();for(auto&v:a){json_object*x=json_object_new_array();for(int z:v)json_object_array_add(x,json_object_new_int(z));json_object_array_add(root,x);}string s=json_object_to_json_string_ext(root,JSON_C_TO_STRING_PLAIN);json_object_put(root);return s;}
static string planJson(const Board&b,const Day&d,const History&h,const Plan&p){json_object*root=json_object_new_object();json_object_object_add(root,"day",json_object_new_int(d.day));string acts=jsonActions(p.actions);json_object*aa=json_tokener_parse(acts.c_str());if(!aa)aa=json_object_new_array();json_object_object_add(root,"actions",aa);json_object_object_add(root,"tanker_label",json_object_new_string(p.tankerLabel.c_str()));json_object_object_add(root,"daily_types",json_object_new_int(popc(p.sim.dailyMask)));json_object_object_add(root,"match_types",json_object_new_int(popc(p.sim.matchMask)));json_object_object_add(root,"daily_types_sum",json_object_new_int(h.dailySum+popc(p.sim.dailyMask)));json_object_object_add(root,"parts_today",json_object_new_int(p.sim.parts));json_object_object_add(root,"total_parts",json_object_new_int(h.totalParts+p.sim.parts));json_object_object_add(root,"future_brand_potential",json_object_new_int(p.futurePotential));json_object_object_add(root,"stranded_patrols",json_object_new_int(p.stranded));
    json_object*miss=json_object_new_array();for(int i=0;i<(int)b.brands.size();++i)if(!p.sim.dailyMask.test(i))json_object_array_add(miss,json_object_new_int(b.brands[i]));json_object_object_add(root,"missing_brands",miss);string s=json_object_to_json_string_ext(root,JSON_C_TO_STRING_PRETTY);json_object_put(root);return s;}

static void saveHistory(const string&path,const Board&b,const History&h,const Plan&p,int day){json_object*r=json_object_new_object();json_object_object_add(r,"last_submitted_day",json_object_new_int(day));json_object*a=json_object_new_array();const Mask& m=p.sim.matchMask;for(int i=0;i<(int)b.brands.size();++i)if(m.test(i))json_object_array_add(a,json_object_new_int(b.brands[i]));json_object_object_add(r,"match_brands",a);json_object_object_add(r,"daily_brands_sum",json_object_new_int(h.dailySum+popc(p.sim.dailyMask)));json_object_object_add(r,"total_parts",json_object_new_int(h.totalParts+p.sim.parts));ofstream f(path);f<<json_object_to_json_string_ext(r,JSON_C_TO_STRING_PRETTY)<<"\n";json_object_put(r);}

static vector<int> chooseTypes(const Board&b,int tankerCount=-1){int n=(int)b.initialPositions.size();if(n<2)throw runtime_error("need at least 2 agents");if(tankerCount<0)tankerCount=(n>=6?2:1);tankerCount=max(1,min(tankerCount,n-1)); // central initial positions as tankers using smooth day 0
    Day d;d.day=0;d.steps=b.daySteps.empty()?100:b.daySteps[0];for(int p:b.initialPositions)d.agents.push_back({PATROL,p,b.fuelLimit});Oracle O(b,d);vector<pair<long long,int>>rank;for(int i=0;i<n;++i){long long sum=0;for(auto&s:b.spots)sum+=min(O.distTime(b.initialPositions[i],s.pos),1000000);rank.push_back({sum,i});}sort(rank.begin(),rank.end());vector<int>types(n,PATROL);for(int k=0;k<tankerCount;++k)types[rank[k].second]=REFUEL;return types;}

static void usage(){cerr<<"HEXUDON C++ plan-only solver\n\n"
<<"Offline:\n  hexudon_cpp plan --config config.json --day day.json [--history history.json] [--seconds 20] [--deterministic] [--incumbent plan.json] [--portfolio] [--out plan.json]\n"
<<"  hexudon_cpp validate --config config.json --day day.json --actions plan.json [--history history.json]\n"
<<"  hexudon_cpp types --config config.json [--tankers 1]\n";}

static string argVal(int argc,char**argv,const string&name,string def={}){for(int i=2;i+1<argc;++i)if(argv[i]==name)return argv[i+1];return def;}
static bool hasArg(int argc,char**argv,const string&name){for(int i=2;i<argc;++i)if(argv[i]==name)return true;return false;}

} // namespace hx

int main(int argc,char**argv){using namespace hx;try{if(argc<2){usage();return 2;}string cmd=argv[1];
    if(cmd=="select-types"||cmd=="live")throw runtime_error("packaged Mobile solver is plan-only; API access belongs to the Python control panel");
    if(cmd=="plan"){
        string cf=argVal(argc,argv,"--config"),df=argVal(argc,argv,"--day"),hf=argVal(argc,argv,"--history"),of=argVal(argc,argv,"--out");if(cf.empty()||df.empty())throw runtime_error("plan needs --config and --day");auto jc=parseJsonFile(cf),jd=parseJsonFile(df);Board b=parseBoard(jc.p);Day d=parseDay(jd.p,b);History h=parseHistoryFile(hf,b);SolverConfig sc;sc.legCache=!hasArg(argc,argv,"--no-leg-cache");bool deterministic=hasArg(argc,argv,"--deterministic");string ss=argVal(argc,argv,"--seconds");if(!ss.empty())sc.seconds=stod(ss);if(deterministic)sc.seconds=0;string rb=argVal(argc,argv,"--route-beam");if(!rb.empty())sc.routeBeam=stoi(rb);string tp=argVal(argc,argv,"--tanker-plans");if(!tp.empty())sc.tankerPlans=stoi(tp);string incPath=argVal(argc,argv,"--incumbent");optional<vector<vector<int>>> seed;if(!incPath.empty()){auto ji=parseJsonFile(incPath);seed=parseActions(ji.p);}Plan p;if(hasArg(argc,argv,"--portfolio")){
            vector<SolverConfig> lanes;SolverConfig a=sc;a.urgencyDiv=3;a.tankerDepth=4;a.rareFirst=false;a.lane="rescue-brand";lanes.push_back(a);SolverConfig c=sc;c.urgencyDiv=8;c.tankerDepth=4;c.rareFirst=false;c.lane="focused-brand";lanes.push_back(c);SolverConfig e=sc;e.urgencyDiv=8;e.tankerDepth=4;e.rareFirst=true;e.lane="focused-rare";lanes.push_back(e);SolverConfig g=sc;g.urgencyDiv=8;g.tankerDepth=3;g.rareFirst=true;g.useSeed=false;g.lane="legacy-intercept";lanes.push_back(g);
            vector<future<Plan>> fs;for(auto lc:lanes)fs.push_back(async(launch::async,[&,lc](){return solveDay(b,d,h,lc,seed?&*seed:nullptr);}));vector<Plan> ps;for(auto&f:fs)ps.push_back(f.get());auto rankP=[&](const Plan&z){return tuple(popc(z.sim.matchMask),h.dailySum+popc(z.sim.dailyMask),-z.stranded,-z.serviceDeficit,z.futurePotential,h.totalParts+z.sim.parts);};p=move(ps[0]);for(size_t i=1;i<ps.size();++i)if(rankP(p)<rankP(ps[i]))p=move(ps[i]);
        }else p=solveDay(b,d,h,sc,seed?&*seed:nullptr);{string rs=argVal(argc,argv,"--repair-seconds",hasArg(argc,argv,"--portfolio")?"0.35":"0");double rsec=stod(rs);if(rsec>0){Deadline rdl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(rsec));p=repairCoverage(b,d,h,move(p),rdl);}}{double gs=stod(argVal(argc,argv,"--grasp-seconds",hasArg(argc,argv,"--portfolio")?"0.45":"0"));if(gs>0){Deadline gdl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(gs));p=densifySameTerminal(b,d,h,move(p),gdl);}}{double ds=stod(argVal(argc,argv,"--dense-seconds",hasArg(argc,argv,"--portfolio")?"0.20":"0"));if(ds>0){Deadline ddl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(ds));p=densifyTrailingSlack(b,d,h,move(p),ddl);}}p=conservativeIncumbentGuard(b,d,h,move(p),incPath);string out=planJson(b,d,h,p);if(of.empty())cout<<out<<"\n";else{ofstream f(of);f<<out<<"\n";}return 0;
    }
    if(cmd=="validate"){
        string cf=argVal(argc,argv,"--config"),df=argVal(argc,argv,"--day"),af=argVal(argc,argv,"--actions"),hf=argVal(argc,argv,"--history");if(cf.empty()||df.empty()||af.empty())throw runtime_error("validate needs --config --day --actions");auto jc=parseJsonFile(cf),jd=parseJsonFile(df),ja=parseJsonFile(af);Board b=parseBoard(jc.p);Day d=parseDay(jd.p,b);History h=parseHistoryFile(hf,b);auto acts=parseActions(ja.p);auto r=simulate(b,d,acts,h);json_object*o=json_object_new_object();json_object_object_add(o,"valid",json_object_new_boolean(r.valid));if(!r.valid)json_object_object_add(o,"error",json_object_new_string(r.error.c_str()));else{json_object_object_add(o,"daily_types",json_object_new_int(popc(r.dailyMask)));json_object_object_add(o,"match_types",json_object_new_int(popc(r.matchMask)));json_object_object_add(o,"daily_types_sum",json_object_new_int(h.dailySum+popc(r.dailyMask)));json_object_object_add(o,"parts_today",json_object_new_int(r.parts));json_object_object_add(o,"total_parts",json_object_new_int(h.totalParts+r.parts));}cout<<json_object_to_json_string_ext(o,JSON_C_TO_STRING_PRETTY)<<"\n";json_object_put(o);return r.valid?0:1;
    }
    if(cmd=="select-types"){
        string gid=argVal(argc,argv,"--game-id"),tok=argVal(argc,argv,"--token");if(gid.empty()||tok.empty())throw runtime_error("select-types needs --game-id and --token");string base=argVal(argc,argv,"--base-url","https://hexudon.hairbui76.id.vn/api");if(!base.empty()&&base.back()=='/')base.pop_back();string q="?game_id="+urlEncode(gid);auto rc=http("GET",base+"/game/config"+q,tok);if(rc.status<200||rc.status>=300)throw runtime_error("GET config HTTP "+to_string(rc.status)+": "+rc.body);auto jc=parseJsonText(rc.body);Board b=parseBoard(jc.p);int k=-1;string ks=argVal(argc,argv,"--tankers");if(!ks.empty())k=stoi(ks);auto t=chooseTypes(b,k);json_object*a=json_object_new_array();for(int x:t)json_object_array_add(a,json_object_new_int(x));cout<<json_object_to_json_string_ext(a,JSON_C_TO_STRING_PLAIN)<<"\n";if(hasArg(argc,argv,"--submit")){json_object*body=json_object_new_object();json_object_object_add(body,"game_id",json_object_new_string(gid.c_str()));json_object_get(a);json_object_object_add(body,"types",a);string bs=json_object_to_json_string_ext(body,JSON_C_TO_STRING_PLAIN);auto rs=http("POST",base+"/game/agent-types",tok,bs);json_object_put(body);if(rs.status<200||rs.status>=300)throw runtime_error("POST agent-types HTTP "+to_string(rs.status)+": "+rs.body);cerr<<"agent-types OK HTTP "<<rs.status<<"\n";}json_object_put(a);return 0;
    }
    if(cmd=="types"){
        string cf=argVal(argc,argv,"--config");if(cf.empty())throw runtime_error("types needs --config");auto jc=parseJsonFile(cf);Board b=parseBoard(jc.p);int k=-1;string ks=argVal(argc,argv,"--tankers");if(!ks.empty())k=stoi(ks);auto t=chooseTypes(b,k);json_object*a=json_object_new_array();for(int x:t)json_object_array_add(a,json_object_new_int(x));cout<<json_object_to_json_string_ext(a,JSON_C_TO_STRING_PLAIN)<<"\n";json_object_put(a);return 0;
    }
    if(cmd=="live"){
        string gid=argVal(argc,argv,"--game-id"),tok=argVal(argc,argv,"--token"),histPath=argVal(argc,argv,"--history","hexudon_cpp_history.json");if(gid.empty()||tok.empty())throw runtime_error("live needs --game-id and --token");string base=argVal(argc,argv,"--base-url","https://hexudon.hairbui76.id.vn/api");if(!base.empty()&&base.back()=='/')base.pop_back();string q="?game_id="+urlEncode(gid);auto rc=http("GET",base+"/game/config"+q,tok);if(rc.status<200||rc.status>=300)throw runtime_error("GET config HTTP "+to_string(rc.status)+": "+rc.body);auto jc=parseJsonText(rc.body);Board b=parseBoard(jc.p);auto rd=http("GET",base+"/game/day"+q,tok);if(rd.status<200||rd.status>=300)throw runtime_error("GET day HTTP "+to_string(rd.status)+": "+rd.body);auto jd=parseJsonText(rd.body);Day d=parseDay(jd.p,b);if(d.day>0&&!ifstream(histPath)&&!hasArg(argc,argv,"--allow-missing-history"))throw runtime_error("history file missing after day 0; pass --history or --allow-missing-history");History h=parseHistoryFile(histPath,b);SolverConfig sc;string ss=argVal(argc,argv,"--seconds");if(!ss.empty())sc.seconds=stod(ss);else if(d.day<(int)b.daySeconds.size()&&b.daySeconds[d.day]>0)sc.seconds=max(1.0,b.daySeconds[d.day]-5.0);string incPath=argVal(argc,argv,"--incumbent");optional<vector<vector<int>>> seed;if(!incPath.empty()){auto ji=parseJsonFile(incPath);seed=parseActions(ji.p);}Plan p;if(hasArg(argc,argv,"--portfolio")){
            vector<SolverConfig> lanes;SolverConfig a=sc;a.urgencyDiv=3;a.tankerDepth=4;a.rareFirst=false;a.lane="rescue-brand";lanes.push_back(a);SolverConfig c=sc;c.urgencyDiv=8;c.tankerDepth=4;c.rareFirst=false;c.lane="focused-brand";lanes.push_back(c);SolverConfig e=sc;e.urgencyDiv=8;e.tankerDepth=4;e.rareFirst=true;e.lane="focused-rare";lanes.push_back(e);SolverConfig g=sc;g.urgencyDiv=8;g.tankerDepth=3;g.rareFirst=true;g.useSeed=false;g.lane="legacy-intercept";lanes.push_back(g);
            vector<future<Plan>> fs;for(auto lc:lanes)fs.push_back(async(launch::async,[&,lc](){return solveDay(b,d,h,lc,seed?&*seed:nullptr);}));vector<Plan> ps;for(auto&f:fs)ps.push_back(f.get());auto rankP=[&](const Plan&z){return tuple(popc(z.sim.matchMask),h.dailySum+popc(z.sim.dailyMask),-z.stranded,-z.serviceDeficit,z.futurePotential,h.totalParts+z.sim.parts);};p=move(ps[0]);for(size_t i=1;i<ps.size();++i)if(rankP(p)<rankP(ps[i]))p=move(ps[i]);
        }else p=solveDay(b,d,h,sc,seed?&*seed:nullptr);{string rs=argVal(argc,argv,"--repair-seconds",hasArg(argc,argv,"--portfolio")?"0.35":"0");double rsec=stod(rs);if(rsec>0){Deadline rdl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(rsec));p=repairCoverage(b,d,h,move(p),rdl);}}{double gs=stod(argVal(argc,argv,"--grasp-seconds",hasArg(argc,argv,"--portfolio")?"0.45":"0"));if(gs>0){Deadline gdl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(gs));p=densifySameTerminal(b,d,h,move(p),gdl);}}{double ds=stod(argVal(argc,argv,"--dense-seconds",hasArg(argc,argv,"--portfolio")?"0.20":"0"));if(ds>0){Deadline ddl=Clock::now()+chrono::duration_cast<Clock::duration>(chrono::duration<double>(ds));p=densifyTrailingSlack(b,d,h,move(p),ddl);}}p=conservativeIncumbentGuard(b,d,h,move(p),incPath);cout<<planJson(b,d,h,p)<<"\n";if(hasArg(argc,argv,"--submit")){
            json_object*body=json_object_new_object();json_object_object_add(body,"game_id",json_object_new_string(gid.c_str()));json_object_object_add(body,"day",json_object_new_int(d.day));json_object*aa=json_tokener_parse(jsonActions(p.actions).c_str());json_object_object_add(body,"actions",aa);string bs=json_object_to_json_string_ext(body,JSON_C_TO_STRING_PLAIN);string ep=hasArg(argc,argv,"--practice")?"/game/practice/actions":"/game/actions";auto rs=http("POST",base+ep,tok,bs);json_object_put(body);if(rs.status<200||rs.status>=300)throw runtime_error("POST actions HTTP "+to_string(rs.status)+": "+rs.body);cerr<<"submit OK HTTP "<<rs.status<<"\n";saveHistory(histPath,b,h,p,d.day);
        }return 0;
    }
    usage();return 2;
}catch(const exception&e){cerr<<"error: "<<e.what()<<"\n";return 1;}}
