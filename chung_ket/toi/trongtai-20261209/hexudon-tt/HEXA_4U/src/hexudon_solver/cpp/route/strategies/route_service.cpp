// HX_NAME: Route Service ALNS
// HX_DESCRIPTION: Route-centric orienteering: patrol tối đa hóa số điểm, fuel được repair tự động qua hub tĩnh; open-end giữ đủ xăng quay về hub ngày sau.
// HX_RECOMMENDED: true
// HX_PARAMS: candidate_k,max_macro_rounds,solver_budget_ms,stock_reservation
#include "../common/solver_utils.hpp"
#include "../common/io.hpp"
#include <algorithm>
#include <chrono>
#include <climits>
#include <map>
#include <numeric>
#include <random>
#include <tuple>

namespace hx {

struct Leg {
    bool ok=false;
    int steps=INF;
    int fuel=INF;
    std::vector<int> dirs;
};

struct SegPlan { int lo=0, hi=0; bool from_hub=false, return_hub=false, immediate=false; };
struct ScheduleResult {
    bool ok=false;
    int used=INF;
    int end_fuel=-1;
    int end_pos=-1;
    int refuels=0;
    std::vector<SegPlan> plan;
    std::vector<int> actions;
};

class RouteOracle {
public:
    RouteOracle(const SolverInput& in, const HexMap& hm):in_(in),hm_(hm){}
    const Leg& leg(int a,int z) {
        long long k=((long long)a<<32) ^ (unsigned)z;
        auto it=legs_.find(k); if(it!=legs_.end()) return it->second;
        Leg L;
        // Route Service shares the same fuel-feasible oracle as the other
        // strategies; a fastest-only tree may hide a slightly slower route
        // whose fuel usage fits one full tank.
        auto p=hm_.best_feasible_path(a,z,in_.fuel_limit);
        if(p.ok){L.ok=true;L.steps=p.steps;L.fuel=p.fuel_used;L.dirs=std::move(p.dirs);} 
        return legs_.emplace(k,std::move(L)).first->second;
    }
    int minfuel(int a,int z) {
        long long k=((long long)a<<32) ^ (unsigned)z;
        auto it=minf_.find(k); if(it!=minf_.end()) return it->second;
        const auto& tr=hm_.min_fuel_tree(a);
        int f=(z>=0 && z<(int)tr.fuel.size())?tr.fuel[z]:INF;
        minf_[k]=f; return f;
    }
private:
    const SolverInput& in_; const HexMap& hm_;
    std::unordered_map<long long,Leg> legs_;
    std::unordered_map<long long,int> minf_;
};

struct SegmentCost { bool ok=false; int steps=0,fuel=0,end=-1; };

static SegmentCost seg_cost(RouteOracle& O, int origin, const std::vector<int>& r, int lo,int hi,int hub,bool ret) {
    SegmentCost s; s.ok=true;s.end=origin;
    for(int k=lo;k<hi;++k){ auto& L=O.leg(s.end,r[k]); if(!L.ok){s.ok=false;return s;} s.steps+=L.steps;s.fuel+=L.fuel;s.end=r[k]; }
    if(ret){ auto& L=O.leg(s.end,hub); if(!L.ok){s.ok=false;return s;} s.steps+=L.steps;s.fuel+=L.fuel;s.end=hub; }
    return s;
}

static ScheduleResult schedule_route(const SolverInput& in, RouteOracle& O, int start,int fuel,const std::vector<int>& r,int hub,bool build=false,bool safe_end=true) {
    int n=(int)r.size();
    struct DP { bool ok=false; int t=INF; std::vector<SegPlan> path; };
    std::vector<DP> dp(n+1);
    // immediate service before targets
    auto h0=seg_cost(O,start,r,0,0,hub,true);
    if(h0.ok && h0.fuel<=fuel && h0.steps+1<=in.step_limit){dp[0].ok=true;dp[0].t=h0.steps+1;dp[0].path={{0,0,false,true,true}};}
    // first chunk -> hub
    for(int j=1;j<=n;++j){
        auto s=seg_cost(O,start,r,0,j,hub,true); if(!s.ok) break; if(s.fuel>fuel) break;
        int nt=s.steps+1; if(nt<=in.step_limit && (!dp[j].ok || nt<dp[j].t)){dp[j].ok=true;dp[j].t=nt;dp[j].path={{0,j,false,true,false}};}
    }
    for(int i=0;i<=n;++i) if(dp[i].ok){
        for(int j=i+1;j<=n;++j){
            auto s=seg_cost(O,hub,r,i,j,hub,true); if(!s.ok) break; if(s.fuel>in.fuel_limit) break;
            int nt=dp[i].t+s.steps+1; if(nt>in.step_limit) continue;
            if(!dp[j].ok || nt<dp[j].t){dp[j].ok=true;dp[j].t=nt;dp[j].path=dp[i].path;dp[j].path.push_back({i,j,true,true,false});}
        }
    }
    struct Final { int t=INF, negfuel=0,end=-1; std::vector<SegPlan> path; };
    std::vector<Final> finals;
    auto direct=seg_cost(O,start,r,0,n,hub,false);
    if(direct.ok && direct.fuel<=fuel && direct.steps<=in.step_limit){
        int ef=fuel-direct.fuel; int reserve=(safe_end && direct.end!=hub)?O.minfuel(direct.end,hub):0;
        if(!safe_end || direct.end==hub || ef>=reserve) finals.push_back({direct.steps,-ef,direct.end,{{0,n,false,false,false}}});
    }
    for(int k=0;k<=n;++k) if(dp[k].ok){
        auto tail=seg_cost(O,hub,r,k,n,hub,false); if(!tail.ok || tail.fuel>in.fuel_limit) continue;
        int nt=dp[k].t+tail.steps; if(nt>in.step_limit) continue;
        int ef=in.fuel_limit-tail.fuel; int reserve=(safe_end && tail.end!=hub)?O.minfuel(tail.end,hub):0;
        if(!safe_end || tail.end==hub || ef>=reserve){ auto p=dp[k].path;p.push_back({k,n,true,false,false});finals.push_back({nt,-ef,tail.end,std::move(p)}); }
    }
    ScheduleResult out; if(finals.empty()) return out;
    std::sort(finals.begin(),finals.end(),[](const Final&a,const Final&b){return std::tie(a.t,a.negfuel)<std::tie(b.t,b.negfuel);});
    auto best=finals.front(); out.ok=true;out.used=best.t;out.end_fuel=-best.negfuel;out.end_pos=best.end;out.plan=best.path;
    for(auto&s:out.plan) if(s.return_hub) out.refuels++;
    if(!build) return out;
    int cur=start;
    for(auto s:out.plan){
        if(s.immediate){ auto& L=O.leg(cur,hub); out.actions.insert(out.actions.end(),L.dirs.begin(),L.dirs.end());cur=hub;out.actions.push_back(-1);continue; }
        if(s.from_hub) cur=hub;
        for(int k=s.lo;k<s.hi;++k){auto&L=O.leg(cur,r[k]);out.actions.insert(out.actions.end(),L.dirs.begin(),L.dirs.end());cur=r[k];}
        if(s.return_hub){auto&L=O.leg(cur,hub);out.actions.insert(out.actions.end(),L.dirs.begin(),L.dirs.end());cur=hub;out.actions.push_back(-1);}
    }
    return out;
}

static int open_cost(RouteOracle& O,int start,const std::vector<int>&r){
    int c=0,p=start;for(int z:r){auto&L=O.leg(p,z);if(!L.ok)return INF;c+=L.steps;p=z;}return c;
}

static std::vector<int> build_open(const SolverInput& in, RouteOracle& O, int start, int restarts, int rcl, std::mt19937& rng,
                                   const std::unordered_map<int,int>* remaining_stock=nullptr) {
    std::vector<int> BEST;int BC=INF;
    restarts=std::max(1,restarts);
    for(int rr=0;rr<restarts;++rr){
        std::vector<int> r;int c=0;
        while(true){
            struct C{int ex,z,k;};std::vector<C> cand;std::unordered_set<int>S(r.begin(),r.end());
            for(auto&sp:in.spots){int z=sp.pos;if(z==start||S.count(z))continue;
                if(remaining_stock){auto it=remaining_stock->find(z);if(it!=remaining_stock->end()&&it->second<=0)continue;}
                for(int k=0;k<=(int)r.size();++k){int prev=(k==0?start:r[k-1]);auto&a=O.leg(prev,z);if(!a.ok)continue;int ex=a.steps;
                    if(k<(int)r.size()){auto&b=O.leg(z,r[k]);auto&old=O.leg(prev,r[k]);if(!b.ok||!old.ok)continue;ex+=b.steps-old.steps;}
                    if(c+ex<=in.step_limit)cand.push_back({ex,z,k});}}
            if(cand.empty())break;std::sort(cand.begin(),cand.end(),[](auto&a,auto&b){return a.ex<b.ex;});
            int m=std::max(1,std::min((int)cand.size(),rcl));std::uniform_int_distribution<int>pick(0,m-1);auto x=cand[pick(rng)];r.insert(r.begin()+x.k,x.z);c+=x.ex;
        }
        // local 2-opt descent
        for(int it=0;it<14;++it){int bestc=c;std::vector<int> br;
            for(int a=0;a+1<(int)r.size();++a)for(int e=a+2;e<=(int)r.size();++e){auto nr=r;std::reverse(nr.begin()+a,nr.begin()+e);int nc=open_cost(O,start,nr);if(nc<bestc){bestc=nc;br=std::move(nr);}}
            if(br.empty())break;r=std::move(br);c=bestc;}
        // deterministic fill
        while(true){bool found=false;int be=INF,bz=-1,bk=-1;std::unordered_set<int>S(r.begin(),r.end());
            for(auto&sp:in.spots){int z=sp.pos;if(z==start||S.count(z))continue;if(remaining_stock){auto it=remaining_stock->find(z);if(it!=remaining_stock->end()&&it->second<=0)continue;}for(int k=0;k<=(int)r.size();++k){int prev=(k==0?start:r[k-1]);auto&a=O.leg(prev,z);if(!a.ok)continue;int ex=a.steps;
                if(k<(int)r.size()){auto&bb=O.leg(z,r[k]);auto&old=O.leg(prev,r[k]);if(!bb.ok||!old.ok)continue;ex+=bb.steps-old.steps;}
                if(c+ex<=in.step_limit&&ex<be){found=true;be=ex;bz=z;bk=k;}}}
            if(!found)break;r.insert(r.begin()+bk,bz);c+=be;}
        if(r.size()>BEST.size() || (r.size()==BEST.size()&&c<BC)){BEST=r;BC=c;}
    }
    return BEST;
}

static std::vector<int> repair_route(const SolverInput& in, RouteOracle& O,int start,int fuel,std::vector<int> r,int hub){
    for(int guard=0;guard<=(int)in.spots.size()+2;++guard){auto ev=schedule_route(in,O,start,fuel,r,hub,false,true);if(ev.ok)break;
        bool got=false;int bestt=INF;std::vector<int> best;
        for(int k=0;k<(int)r.size();++k){auto nr=r;nr.erase(nr.begin()+k);auto ne=schedule_route(in,O,start,fuel,nr,hub,false,true);if(ne.ok&&ne.used<bestt){got=true;bestt=ne.used;best=std::move(nr);}}
        if(got){r=std::move(best);break;}
        if(r.empty())break;int c0=open_cost(O,start,r),bs=-1,bk=0;for(int k=0;k<(int)r.size();++k){auto nr=r;nr.erase(nr.begin()+k);int save=c0-open_cost(O,start,nr);if(save>bs){bs=save;bk=k;}}r.erase(r.begin()+bk);
    }
    auto ev=schedule_route(in,O,start,fuel,r,hub,false,true);if(!ev.ok)return {};
    // schedule-aware 2opt
    for(int it=0;it<16;++it){bool changed=false;int bt=ev.used;std::vector<int> br;ScheduleResult bev;
        for(int a=0;a+1<(int)r.size();++a)for(int e=a+2;e<=(int)r.size();++e){auto nr=r;std::reverse(nr.begin()+a,nr.begin()+e);auto ne=schedule_route(in,O,start,fuel,nr,hub,false,true);if(ne.ok&&ne.used<bt){bt=ne.used;br=std::move(nr);bev=ne;}}
        if(br.empty())break;r=std::move(br);ev=bev;changed=true;(void)changed;}
    // insertion under repaired schedule
    for(int guard=0;guard<=(int)in.spots.size();++guard){bool found=false;int be=INF,bt=INF,bz=-1,bk=-1;std::unordered_set<int>S(r.begin(),r.end());
        for(auto&sp:in.spots){int z=sp.pos;if(z==start||S.count(z))continue;for(int k=0;k<=(int)r.size();++k){auto nr=r;nr.insert(nr.begin()+k,z);auto ne=schedule_route(in,O,start,fuel,nr,hub,false,true);if(!ne.ok)continue;int ex=ne.used-ev.used;if(ex<be||(ex==be&&ne.used<bt)){found=true;be=ex;bt=ne.used;bz=z;bk=k;}}}
        if(!found)break;r.insert(r.begin()+bk,bz);ev=schedule_route(in,O,start,fuel,r,hub,false,true);}
    return r;
}

static std::set<int> route_brands(const SolverInput& in,const std::map<int,std::vector<int>>& routes){
    std::unordered_map<int,int> bpos;for(auto&s:in.spots)bpos[s.pos]=s.brand;std::set<int> out;for(auto&kv:routes)for(int z:kv.second)out.insert(bpos[z]);return out;
}

static void coverage_fix(const SolverInput& in,RouteOracle&O,const std::vector<int>&patrols,const std::vector<int>&starts,const std::vector<int>&fuels,int hub,
                         std::map<int,std::vector<int>>&routes){
    std::set<int> allb;std::unordered_map<int,int>bpos;for(auto&s:in.spots){allb.insert(s.brand);bpos[s.pos]=s.brand;}
    auto counts=[&](){std::unordered_map<int,int> c;for(auto&kv:routes)for(int q:kv.second)c[bpos[q]]++;return c;};
    auto cov=[&](){return route_brands(in,routes);};
    for(int cover_round=0;cover_round<=(int)allb.size();++cover_round){
        auto C=cov();int mb=-1;for(int b:allb)if(!C.count(b)){mb=b;break;}if(mb<0)break;
        auto cnt=counts();
        bool have=false;int best_loss=INF,best_used=INF,best_id=-1;std::vector<int> best_route;
        for(int id:patrols){
            const auto base=routes[id];
            for(auto&sp:in.spots){int z=sp.pos;if(sp.brand!=mb||z==starts[id]||std::find(base.begin(),base.end(),z)!=base.end())continue;
                for(int ins=0;ins<=(int)base.size();++ins){
                    std::vector<int> nr=base;nr.insert(nr.begin()+ins,z);int removed=0;
                    // Aggressive local repair: protect the newly required brand and brands that occur only once globally.
                    for(int repair_guard=0;repair_guard<=6;++repair_guard){
                        auto ev=schedule_route(in,O,starts[id],fuels[id],nr,hub,false,true);
                        if(ev.ok){int loss=(int)base.size()-(int)nr.size();if(!have||std::tie(loss,ev.used)<std::tie(best_loss,best_used)){have=true;best_loss=loss;best_used=ev.used;best_id=id;best_route=nr;}break;}
                        if(removed>=6||nr.size()<=1)break;
                        int c0=open_cost(O,starts[id],nr),choose=-1,best_score=INT_MIN;
                        for(int k=0;k<(int)nr.size();++k){if(nr[k]==z)continue;int ob=bpos[nr[k]];bool keepbrand=(cnt[ob]<=1);auto tmp=nr;tmp.erase(tmp.begin()+k);int save=c0-open_cost(O,starts[id],tmp);int score=save-(keepbrand?100000:0);if(score>best_score){best_score=score;choose=k;}}
                        if(choose<0)break;nr.erase(nr.begin()+choose);removed++;
                    }
                }
            }
        }
        if(!have)break;routes[best_id]=best_route;
    }
}

SolverOutput solve(const SolverInput& in){
    HexMap hm(in);RouteOracle O(in,hm);int ref=choose_refuel_agent(in,hm);auto patrols=patrol_indices(in,ref);auto refs=refuel_indices(in,ref);
    if(ref<0||patrols.empty())throw std::runtime_error("Route Service cần ít nhất một patrol và một refuel");
    int hub=in.positions[ref];
    // Static-hub policy requires all refuel cars to wait; the chosen refuel is the service hub.
    // Deterministic work budget.  Wall clock remains an outer process safety
    // concern; it no longer decides how many search iterations are executed.
    // This makes identical day states reproducible even when CPU scheduling differs.
    int total_ms=in.time_budget_ms>0?in.time_budget_ms:5000;int use_ms=std::max(300,std::min(total_ms,12000));
    int budget_restarts=std::max(6,std::min(64,use_ms/30));
    int restarts=std::max(1,std::min({64,in.max_macro_rounds,budget_restarts}));
    int rcl=std::max(1,std::min(12,in.candidate_k));
    std::map<int,std::vector<int>> routes;std::mt19937 rng(0xC0FFEEu + (unsigned)in.day*977u);
    // Team-orienteering deconfliction: a later patrol sees only stock not
    // already reserved by fixed start visits or earlier routes.  Capacity > 1
    // still permits multiple patrols; this is a small assignment layer, not a
    // second routing algorithm.
    std::unordered_map<int,int> remaining_stock;
    for(const auto& sp:in.spots)remaining_stock[sp.pos]=std::max(0,sp.stocks);
    std::unordered_map<int,int> spot_index;
    for(int i=0;i<(int)in.spots.size();++i)spot_index[in.spots[i].pos]=i;
    if(in.stock_reservation)for(int id:patrols){auto it=spot_index.find(in.positions[id]);if(it!=spot_index.end())remaining_stock[in.positions[id]]=std::max(0,remaining_stock[in.positions[id]]-1);}
    int idx=0;
    for(int id:patrols){
        progress(5+(idx*65/std::max(1,(int)patrols.size())),"Route Service đang đóng gói tour patrol");
        auto r=build_open(in,O,in.positions[id],restarts,rcl,rng,in.stock_reservation?&remaining_stock:nullptr);
        r=repair_route(in,O,in.positions[id],in.fuels[id],std::move(r),hub);
        if(in.stock_reservation)for(int z:r)remaining_stock[z]=std::max(0,remaining_stock[z]-1);
        routes[id]=std::move(r);idx++;
    }
    coverage_fix(in,O,patrols,in.positions,in.fuels,hub,routes);
    TeamState st;st.plans.resize(in.positions.size());st.match_brands=in.existing_brands;
    std::unordered_map<int,int>bpos;for(auto&s:in.spots)bpos[s.pos]=s.brand;
    for(int i=0;i<(int)in.positions.size();++i){st.plans[i].pos=in.positions[i];st.plans[i].fuel=in.fuels[i];}
    for(int id:patrols){auto ev=schedule_route(in,O,in.positions[id],in.fuels[id],routes[id],hub,true,true);if(!ev.ok)continue;auto&ap=st.plans[id];ap.actions=ev.actions;ap.used_steps=ev.used;ap.pos=ev.end_pos;ap.fuel=ev.end_fuel;ap.refuels=ev.refuels;ap.targets=routes[id];for(int z:routes[id]){ap.visited_spots.insert(z);st.day_brands.insert(bpos[z]);st.match_brands.insert(bpos[z]);}st.servings+=(int)routes[id].size();}
    for(int id:refs){auto&ap=st.plans[id];ap.actions={-in.step_limit};ap.used_steps=in.step_limit;ap.pos=in.positions[id];ap.fuel=in.fuels[id];}
    progress(99,"Route Service hoàn tất");
    auto out=finalize_output(in,st,patrols,refs,ref,"cpp_route_service");out.details.hub=hub;out.details.search_rounds=restarts;out.details.time_budget_ms=use_ms;return out;
}

} // namespace hx
