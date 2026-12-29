// HX_NAME: Beam refuel v3.8 — horizon + exact pickups
// HX_DESCRIPTION: Beam phối hợp patrol/refuel với pickup mọi spot trên path, đường đi fuel-constrained, rendezvous space-time, giữ fuel cuối ngày, nhiều refuel, lookahead ngày kế và anytime budget.
// HX_RECOMMENDED: true
// HX_PARAMS: beam_width,candidate_k,max_macro_rounds,solver_budget_ms

#include "../common/solver_utils.hpp"
#include "../common/io.hpp"
#include <algorithm>
#include <chrono>
#include <climits>
#include <cmath>
#include <queue>
#include <sstream>
#include <unordered_map>
#include <unordered_set>

namespace hx {
namespace {

using Clock = std::chrono::steady_clock;

inline void append_wait(AgentPlan& p, int steps) {
    if (steps <= 0) return;
    p.actions.push_back(-steps);
    p.used_steps += steps;
}

inline void append_path_raw(AgentPlan& p, const PathResult& path, bool consumes_fuel) {
    p.actions.insert(p.actions.end(), path.dirs.begin(), path.dirs.end());
    p.used_steps += path.steps;
    if (consumes_fuel) p.fuel -= path.fuel_used;
}

inline const Spot* spot_at(const SolverInput& in, int pos) {
    for (const auto& sp : in.spots) if (sp.pos == pos) return &sp;
    return nullptr;
}

// Official rule: a patrol automatically collects on EVERY arrival at a spot,
// not only the macro target. Therefore all intermediate arrivals on a path must
// be reflected in the beam state.
inline void collect_arrival(const SolverInput& in, TeamState& st, int id, int pos) {
    auto& p = st.plans[id];
    if (p.visited_spots.count(pos)) return;
    const Spot* sp = spot_at(in, pos);
    if (!sp) return;
    p.visited_spots.insert(pos); // visit is consumed even if stock is already 0
    int used = 0;
    auto it = st.stock_used.find(pos);
    if (it != st.stock_used.end()) used = it->second;
    if (used >= sp->stocks) return;
    st.stock_used[pos] = used + 1;
    st.servings++;
    st.day_brands.insert(sp->brand);
    st.match_brands.insert(sp->brand);
}

inline bool apply_patrol_path(const SolverInput& in, const HexMap& hm, TeamState& st,
                              int id, const PathResult& path, int target_marker = -1) {
    auto& p = st.plans[id];
    if (!path.ok || path.fuel_used > p.fuel || p.used_steps + path.steps > in.step_limit) return false;
    int cur = p.pos;
    append_path_raw(p, path, true);
    for (int d : path.dirs) {
        int q = hm.neighbor_in_dir(cur, d);
        if (q < 0) return false;
        cur = q;
        collect_arrival(in, st, id, cur);
    }
    p.pos = cur;
    if (target_marker >= 0) p.targets.push_back(target_marker);
    return true;
}

inline void apply_refuel_path(const HexMap& hm, TeamState& st, int id,
                              const PathResult& path, int target_marker = -1) {
    auto& p = st.plans[id];
    int cur = p.pos;
    append_path_raw(p, path, false);
    for (int d : path.dirs) {
        int q = hm.neighbor_in_dir(cur, d);
        if (q < 0) break;
        cur = q;
    }
    p.pos = cur;
    if (target_marker >= 0) p.targets.push_back(target_marker);
}

inline void apply_candidate(const SolverInput& in, const HexMap& hm, TeamState& st,
                            int id, const Candidate& c) {
    apply_patrol_path(in, hm, st, id, c.path, c.spot.pos);
}

// Exact hex geometry distance (odd-r offset -> cube). Used only as a cheap
// support tie-break; actual paths still use terrain-aware Dijkstra.
inline int hex_distance(const SolverInput& in, int a, int b) {
    auto cube = [&](int p) {
        int r = p / in.width, c = p % in.width;
        int x = c - (r - (r & 1)) / 2;
        int z = r;
        int y = -x - z;
        return std::array<int,3>{x,y,z};
    };
    auto A = cube(a), B = cube(b);
    return std::max({std::abs(A[0]-B[0]), std::abs(A[1]-B[1]), std::abs(A[2]-B[2])});
}

struct FutureValue {
    int reachable_brands = 0;
    long long access_margin = 0;
};

FutureValue estimate_next_day(const TeamState& st, const SolverInput& in, const HexMap& hm,
                              const std::vector<int>& patrols) {
    FutureValue v;
    if (in.day_steps.empty() || in.day + 1 < 0 || in.day + 1 >= (int)in.day_steps.size()) return v;
    int next_steps = in.day_steps[in.day + 1];
    std::unordered_map<int,int> best_brand;
    for (int id : patrols) {
        const auto& p = st.plans[id];
        const auto& tr = hm.shortest_tree(p.pos);
        for (const auto& sp : in.spots) {
            if (sp.pos < 0 || sp.pos >= (int)tr.dist.size()) continue;
            int d = tr.dist[sp.pos];
            if (d >= INF/2 || d > next_steps) continue;
            if (tr.fuel[sp.pos] > p.fuel) continue;
            auto it = best_brand.find(sp.brand);
            if (it == best_brand.end() || d < it->second) best_brand[sp.brand] = d;
        }
    }
    v.reachable_brands = (int)best_brand.size();
    for (auto [brand,d] : best_brand) {
        (void)brand;
        v.access_margin += std::max(0, next_steps - d);
    }
    return v;
}

struct JointScore {
    int new_match = 0;
    int day_types = 0;
    int servings = 0;
    int fuel_sum = 0;
    int neg_used_steps = 0;
    long long support = 0;
    int neg_refuel_motion = 0;
};

JointScore joint_score(const TeamState& st, const SolverInput& in, const HexMap& hm,
                       const std::vector<int>& patrols, const std::vector<int>& refuels) {
    (void)hm;
    JointScore s;
    for (int b : st.match_brands) if (!in.existing_brands.count(b)) s.new_match++;
    s.day_types = (int)st.day_brands.size();
    s.servings = st.servings;
    int steps = 0;
    long long service_cost = 0;
    for (int id : patrols) {
        const auto& p = st.plans[id];
        s.fuel_sum += p.fuel;
        steps += p.used_steps;
        if (!refuels.empty()) {
            int near = INF;
            for (int rid : refuels) near = std::min(near, hex_distance(in, st.plans[rid].pos, p.pos));
            int shortage = std::max(1, in.fuel_limit - p.fuel + 1);
            service_cost += 1LL * near * shortage;
        }
    }
    s.neg_used_steps = -steps;
    s.support = -service_cost;
    int rm = 0;
    for (int rid : refuels) rm += st.plans[rid].used_steps;
    s.neg_refuel_motion = -rm;
    return s;
}

bool score_better_joint(const JointScore& a, const JointScore& b) {
    if (a.new_match != b.new_match) return a.new_match > b.new_match;
    if (a.day_types != b.day_types) return a.day_types > b.day_types;
    if (a.servings != b.servings) return a.servings > b.servings;
    // Unlike v3.7, carried fuel is valuable and used time is a cost, not a reward.
    if (a.fuel_sum != b.fuel_sum) return a.fuel_sum > b.fuel_sum;
    if (a.neg_used_steps != b.neg_used_steps) return a.neg_used_steps > b.neg_used_steps;
    if (a.support != b.support) return a.support > b.support;
    return a.neg_refuel_motion > b.neg_refuel_motion;
}

std::string joint_signature(const TeamState& st, const std::vector<int>& patrols,
                            const std::vector<int>& refuels) {
    std::ostringstream o;
    std::vector<int> ids = patrols;
    ids.insert(ids.end(), refuels.begin(), refuels.end());
    std::sort(ids.begin(), ids.end());
    ids.erase(std::unique(ids.begin(), ids.end()), ids.end());
    for (int id : ids) {
        const auto& p = st.plans[id];
        o << id << ':' << p.pos << ':' << p.fuel << ':' << p.used_steps << ':' << p.refuels << ':';
        for (int x : p.visited_spots) o << x << ',';
        o << '|';
    }
    o << 'D'; for (int b : st.day_brands) o << b << ',';
    o << 'M'; for (int b : st.match_brands) o << b << ',';
    o << 'S';
    std::vector<std::pair<int,int>> stock(st.stock_used.begin(), st.stock_used.end());
    std::sort(stock.begin(), stock.end());
    for (auto [p,c] : stock) o << p << ':' << c << ',';
    return o.str();
}

// Build space-time rendezvous candidates. Unlike the legacy solver, the tanker
// need not chase the patrol's old cell: both vehicles can move to a meeting cell.
void generate_rendezvous_states(const SolverInput& in, const HexMap& hm, const TeamState& st,
                                int patrol_id, int refuel_id, std::vector<TeamState>& out,
                                int keep = 3) {
    const auto& patrol = st.plans[patrol_id];
    const auto& ref = st.plans[refuel_id];
    if (patrol.fuel >= in.fuel_limit || patrol.used_steps >= in.step_limit || ref.used_steps >= in.step_limit) return;

    std::unordered_set<int> cells;
    cells.insert(patrol.pos);
    std::queue<std::pair<int,int>> q;
    q.push({patrol.pos,0});
    cells.insert(patrol.pos);
    while (!q.empty()) {
        auto [p,depth] = q.front(); q.pop();
        if (depth >= 2) continue;
        for (auto [d,nx] : hm.neighbors(p)) {
            (void)d;
            if (cells.insert(nx).second) q.push({nx,depth+1});
        }
    }
    // Also include cells on routes toward currently attractive spots.
    auto cands = candidate_spots(in, hm, patrol, st.day_brands, st.match_brands, st.stock_used, 4);
    for (const auto& c : cands) {
        int cur = patrol.pos;
        int count = 0;
        for (int d : c.path.dirs) {
            int nx = hm.neighbor_in_dir(cur,d);
            if (nx < 0) break;
            cur = nx;
            cells.insert(cur);
            if (++count >= 6) break;
        }
    }

    struct Meet { int q=-1; int cost=INF; int meet=INF; PathResult pp, rp; };
    std::vector<Meet> mv;
    for (int meet_cell : cells) {
        int proom = in.step_limit - patrol.used_steps;
        auto pp = hm.best_feasible_path(patrol.pos, meet_cell, patrol.fuel, proom);
        if (!pp.ok) continue;
        auto rp = hm.shortest_path(ref.pos, meet_cell, INT_MAX/4);
        if (!rp.ok) continue;
        int pa = patrol.used_steps + pp.steps;
        int ra = ref.used_steps + rp.steps;
        int meet = std::max(pa,ra);
        if (meet + 1 > in.step_limit) continue;
        const auto& tr = hm.shortest_tree(meet_cell);
        int nearest_spot = INF;
        for (const auto& sp : in.spots) if (sp.pos >= 0 && sp.pos < (int)tr.dist.size()) nearest_spot = std::min(nearest_spot, tr.dist[sp.pos]);
        int cost = meet * 20 + std::min(nearest_spot,1000);
        mv.push_back({meet_cell,cost,meet,std::move(pp),std::move(rp)});
    }
    std::sort(mv.begin(), mv.end(), [](const Meet& a, const Meet& b){
        if (a.cost != b.cost) return a.cost < b.cost;
        return a.q < b.q;
    });
    if ((int)mv.size() > keep) mv.resize(keep);

    for (const auto& m : mv) {
        TeamState ns = st;
        if (!apply_patrol_path(in, hm, ns, patrol_id, m.pp)) continue;
        apply_refuel_path(hm, ns, refuel_id, m.rp, m.q);
        auto& p = ns.plans[patrol_id];
        auto& r = ns.plans[refuel_id];
        if (p.used_steps < m.meet) append_wait(p, m.meet - p.used_steps);
        if (r.used_steps < m.meet) append_wait(r, m.meet - r.used_steps);
        append_wait(p,1);
        append_wait(r,1);
        // This refill is guaranteed: both plans explicitly occupy the same cell for a full step.
        p.fuel = in.fuel_limit;
        p.refuels++;
        out.push_back(std::move(ns));
    }
}

void generate_refuel_repositions(const SolverInput& in, const HexMap& hm, const TeamState& st,
                                 const std::vector<int>& patrols, int refuel_id,
                                 std::vector<TeamState>& out) {
    const auto& ref = st.plans[refuel_id];
    if (ref.used_steps >= in.step_limit || ref.targets.size() >= 7) return;
    struct Move { int target=-1; int priority=0; PathResult path; };
    std::vector<Move> moves;
    std::unordered_set<int> seen;
    std::vector<int> order = patrols;
    std::sort(order.begin(), order.end(), [&](int a, int b){
        if (st.plans[a].fuel != st.plans[b].fuel) return st.plans[a].fuel < st.plans[b].fuel;
        return a < b;
    });
    if ((int)order.size() > 3) order.resize(3);
    for (int pid : order) {
        const auto& pp = st.plans[pid];
        std::vector<int> targets{pp.pos};
        for (auto [d,q] : hm.neighbors(pp.pos)) { (void)d; targets.push_back(q); }
        for (int q : targets) {
            if (!seen.insert(q).second) continue;
            auto path = hm.shortest_path(ref.pos,q,INT_MAX/4);
            if (!path.ok || path.steps <= 0 || ref.used_steps + path.steps > in.step_limit) continue;
            int shortage = std::max(1, in.fuel_limit - pp.fuel + 1);
            moves.push_back({q, shortage*200 - path.steps*3, std::move(path)});
        }
    }
    std::sort(moves.begin(), moves.end(), [](const Move& a,const Move& b){
        if (a.priority != b.priority) return a.priority > b.priority;
        return a.path.steps < b.path.steps;
    });
    if ((int)moves.size() > 2) moves.resize(2);
    for (const auto& mv : moves) {
        TeamState ns = st;
        apply_refuel_path(hm,ns,refuel_id,mv.path,mv.target);
        out.push_back(std::move(ns));
    }
}


struct ExactDayEval {
    bool ok = true;
    int servings = 0;
    int refuel_events = 0;
    int road_stay = 0;
    std::set<int> day_brands;
    std::vector<int> positions;
    std::vector<int> fuels;
};

ExactDayEval evaluate_actions_exact(const SolverInput& in, const HexMap& hm,
                                    const std::vector<std::vector<int>>& actions,
                                    const std::vector<int>& patrols,
                                    const std::vector<int>& refuels) {
    ExactDayEval e;
    const int n=(int)in.positions.size();
    e.positions=in.positions; e.fuels=in.fuels;
    std::vector<int> idx(n,0), rem(n,0), target(n,-1);
    std::vector<std::set<int>> visited(n);
    std::unordered_map<int,int> stock_left;
    for(const auto& sp:in.spots) stock_left[sp.pos]=sp.stocks;
    std::unordered_map<int,int> brand_at;
    for(const auto& sp:in.spots) brand_at[sp.pos]=sp.brand;
    std::vector<char> is_patrol(n,0), is_refuel(n,0);
    for(int x:patrols) if(x>=0&&x<n) is_patrol[x]=1;
    for(int x:refuels) if(x>=0&&x<n) is_refuel[x]=1;

    for(int step=0; step<in.step_limit && e.ok; ++step) {
        for(int i=0;i<n;++i) if(rem[i]<=0) {
            if(idx[i] >= (int)actions[i].size()) { e.ok=false; break; }
            int a=actions[i][idx[i]++];
            if(a<0) { rem[i]=-a; target[i]=-1; if(rem[i]<=0)e.ok=false; }
            else if(a<=5) {
                int sc=hm.move_step_cost(e.positions[i]);
                int fc=hm.move_fuel_cost(e.positions[i]);
                int q=hm.neighbor_in_dir(e.positions[i],a);
                if(q<0 || sc>=INF/2) { e.ok=false; break; }
                if(is_patrol[i]) {
                    if(e.fuels[i] < fc) { e.ok=false; break; }
                    e.fuels[i]-=fc;
                }
                rem[i]=sc; target[i]=q;
            } else { e.ok=false; break; }
        }
        if(!e.ok) break;
        for(int i=0;i<n;++i) if(in.cells[e.positions[i]]==1) e.road_stay++;
        for(int p:patrols) {
            bool together=false;
            for(int r:refuels) if(e.positions[p]==e.positions[r]) { together=true; break; }
            if(together && e.fuels[p] < in.fuel_limit) { e.fuels[p]=in.fuel_limit; e.refuel_events++; }
        }
        std::vector<int> arrivals;
        for(int i=0;i<n;++i) {
            rem[i]--;
            if(rem[i]==0 && target[i]>=0) arrivals.push_back(i);
        }
        for(int i:arrivals) {
            e.positions[i]=target[i]; target[i]=-1;
            if(!is_patrol[i]) continue;
            int p=e.positions[i];
            auto bit=brand_at.find(p);
            if(bit==brand_at.end() || visited[i].count(p)) continue;
            visited[i].insert(p);
            if(stock_left[p]<=0) continue;
            stock_left[p]--;
            e.servings++;
            e.day_brands.insert(bit->second);
        }
    }
    if(e.ok) {
        for(int i=0;i<n;++i) {
            if(rem[i]!=0 || idx[i]!=(int)actions[i].size()) { e.ok=false; break; }
        }
    }
    return e;
}

struct ExactScore {
    int new_match=0, day_types=0, next_reachable=0, servings=0, fuel_sum=0, neg_road=0;
    long long next_access=0;
};

FutureValue estimate_next_day_exact(const ExactDayEval& e, const SolverInput& in, const HexMap& hm,
                                    const std::vector<int>& patrols) {
    FutureValue v;
    if (in.day_steps.empty() || in.day + 1 >= (int)in.day_steps.size()) return v;
    const int next_steps = in.day_steps[in.day + 1];
    std::unordered_map<int,int> best_brand;
    for (int id : patrols) {
        if (id < 0 || id >= (int)e.positions.size()) continue;
        const auto& fast = hm.shortest_tree(e.positions[id]);
        const auto& lean = hm.min_fuel_tree(e.positions[id]);
        for (const auto& sp : in.spots) {
            int d=INF;
            if (sp.pos >= 0 && sp.pos < (int)fast.dist.size() && fast.fuel[sp.pos] <= e.fuels[id])
                d = std::min(d, fast.dist[sp.pos]);
            if (sp.pos >= 0 && sp.pos < (int)lean.dist.size() && lean.fuel[sp.pos] <= e.fuels[id])
                d = std::min(d, lean.dist[sp.pos]);
            if (d > next_steps) continue;
            auto it=best_brand.find(sp.brand);
            if(it==best_brand.end() || d<it->second) best_brand[sp.brand]=d;
        }
    }
    v.reachable_brands=(int)best_brand.size();
    for(auto [b,d]:best_brand){(void)b; v.access_margin += std::max(0,next_steps-d);}
    return v;
}

ExactScore exact_score(const ExactDayEval& e, const SolverInput& in, const HexMap& hm,
                       const std::vector<int>& patrols) {
    ExactScore s;
    for(int b:e.day_brands) if(!in.existing_brands.count(b)) s.new_match++;
    s.day_types=(int)e.day_brands.size(); s.servings=e.servings;
    auto fv=estimate_next_day_exact(e,in,hm,patrols);
    s.next_reachable=fv.reachable_brands; s.next_access=fv.access_margin;
    for(int x:e.fuels)s.fuel_sum+=x;
    s.neg_road=-e.road_stay;
    return s;
}

bool exact_better(const ExactScore&a,const ExactScore&b) {
    if(a.new_match!=b.new_match)return a.new_match>b.new_match;
    if(a.day_types!=b.day_types)return a.day_types>b.day_types;
    // Keep the exact current-day official score first. Multi-day information is
    // used only after today's servings tie; this avoids speculative lookahead
    // sacrificing real score while still preferring better staging/fuel.
    if(a.servings!=b.servings)return a.servings>b.servings;
    // Carried fuel is exact and directly persists to the next day; prefer it
    // before the approximate next-day accessibility heuristic.
    if(a.fuel_sum!=b.fuel_sum)return a.fuel_sum>b.fuel_sum;
    if(a.next_reachable!=b.next_reachable)return a.next_reachable>b.next_reachable;
    if(a.next_access!=b.next_access)return a.next_access>b.next_access;
    return a.neg_road>b.neg_road;
}

} // namespace

SolverOutput solve(const SolverInput& in) {
    HexMap hm(in);
    int primary_refuel = choose_refuel_agent(in, hm);
    auto patrols = patrol_indices(in, primary_refuel);
    auto refuels = refuel_indices(in, primary_refuel);
    if (patrols.empty()) throw std::runtime_error("Không có xe tuần tra để giải");
    if (refuels.empty()) throw std::runtime_error("Không xác định được xe tiếp xăng");
    primary_refuel = refuels.front();

    TeamState initial;
    initial.plans.resize(in.positions.size());
    for (int i=0;i<(int)in.positions.size();++i) {
        initial.plans[i].pos = in.positions[i];
        initial.plans[i].fuel = in.fuels[i];
    }
    initial.match_brands = in.existing_brands;

    std::vector<TeamState> beam{initial};
    TeamState best = initial;
    JointScore best_score = joint_score(best,in,hm,patrols,refuels);
    const int width = std::max(1,in.beam_width);
    const int top_k = std::max(1,in.candidate_k);
    // The old hard cap of 40 directly capped score-bearing macros. Use it as a
    // user floor, but permit deeper anytime search on long days.
    const int natural_round_cap = std::max(in.max_macro_rounds, std::min(120, std::max(60, in.step_limit)));
    const int budget_ms = in.time_budget_ms > 0 ? in.time_budget_ms : 18000;
    // Deterministic work budget: wall-clock contention must not change the
    // selected action plan.  The time budget is converted to a fixed number of
    // macro rounds; the outer process timeout remains the emergency guard.
    const int round_cap = std::max(6, std::min(natural_round_cap, std::max(6,budget_ms/80)));

    int completed_rounds = 0;
    for (int round=0; round<round_cap; ++round) {
        completed_rounds = round + 1;
        progress(std::min(91, 4 + round * 86 / std::max(1,round_cap)),
                 "Beam deterministic: vòng " + std::to_string(round+1) + "/" + std::to_string(round_cap));
        std::vector<TeamState> generated;
        generated.reserve(std::min<long long>(140000, 1LL*width*std::max(8,top_k*4)));
        bool any = false;

        for (const auto& st : beam) {
            bool expanded = false;
            std::vector<int> order = patrols;
            std::sort(order.begin(), order.end(), [&](int a,int b){
                int ra=in.step_limit-st.plans[a].used_steps, rb=in.step_limit-st.plans[b].used_steps;
                if (ra != rb) return ra > rb;
                if (st.plans[a].fuel != st.plans[b].fuel) return st.plans[a].fuel < st.plans[b].fuel;
                return a < b;
            });
            int expand_agents = std::min<int>(4,order.size());
            for (int oi=0;oi<expand_agents;++oi) {
                int id=order[oi];
                const auto& p=st.plans[id];
                if (p.used_steps >= in.step_limit) continue;
                auto cands=candidate_spots(in,hm,p,st.day_brands,st.match_brands,st.stock_used,top_k);
                for (const auto& c : cands) {
                    TeamState ns=st;
                    apply_candidate(in,hm,ns,id,c);
                    generated.push_back(std::move(ns));
                    expanded=any=true;
                }
            }

            // Low-fuel patrols may rendezvous with ANY available refuel vehicle.
            std::vector<int> low=patrols;
            std::sort(low.begin(),low.end(),[&](int a,int b){ return st.plans[a].fuel < st.plans[b].fuel; });
            if ((int)low.size()>3) low.resize(3);
            for (int pid : low) {
                if (st.plans[pid].fuel >= in.fuel_limit) continue;
                std::vector<int> rid_order=refuels;
                std::sort(rid_order.begin(),rid_order.end(),[&](int a,int b){
                    return hex_distance(in,st.plans[a].pos,st.plans[pid].pos) < hex_distance(in,st.plans[b].pos,st.plans[pid].pos);
                });
                if ((int)rid_order.size()>2) rid_order.resize(2);
                for (int rid : rid_order) {
                    std::vector<TeamState> meets;
                    generate_rendezvous_states(in,hm,st,pid,rid,meets,2);
                    for (auto& refilled : meets) {
                        auto after=candidate_spots(in,hm,refilled.plans[pid],refilled.day_brands,
                                                  refilled.match_brands,refilled.stock_used,std::min(top_k,5));
                        if (after.empty()) {
                            generated.push_back(std::move(refilled));
                            expanded=any=true;
                        } else {
                            for (const auto& c : after) {
                                TeamState ns=refilled;
                                apply_candidate(in,hm,ns,pid,c);
                                generated.push_back(std::move(ns));
                                expanded=any=true;
                            }
                        }
                    }
                }
            }

            for (int rid : refuels) {
                size_t before=generated.size();
                generate_refuel_repositions(in,hm,st,patrols,rid,generated);
                if (generated.size()!=before) expanded=any=true;
            }
            if (!expanded) generated.push_back(st);
        }
        if (generated.empty()) break;

        std::unordered_map<std::string,size_t> index;
        std::vector<TeamState> uniq;
        uniq.reserve(generated.size());
        for (auto& st : generated) {
            std::string sig=joint_signature(st,patrols,refuels);
            auto it=index.find(sig);
            if (it==index.end()) {
                index[sig]=uniq.size(); uniq.push_back(std::move(st));
            } else {
                auto a=joint_score(st,in,hm,patrols,refuels);
                auto b=joint_score(uniq[it->second],in,hm,patrols,refuels);
                if (score_better_joint(a,b)) uniq[it->second]=std::move(st);
            }
        }
        std::sort(uniq.begin(),uniq.end(),[&](const TeamState&a,const TeamState&b){
            return score_better_joint(joint_score(a,in,hm,patrols,refuels),joint_score(b,in,hm,patrols,refuels));
        });
        if ((int)uniq.size()>width) uniq.resize(width);
        beam=std::move(uniq);
        if (!beam.empty()) {
            auto sc=joint_score(beam.front(),in,hm,patrols,refuels);
            if (score_better_joint(sc,best_score)) { best=beam.front(); best_score=sc; }
        }
        if (!any) break;
    }

    // Validate the selected best state with an exact step-by-step evaluator.
    // We deliberately do NOT re-rank the frontier here: experiments showed that
    // a final-day fuel tie-break can change subsequent-day trajectories and reduce
    // the true full-match score. Exact evaluation is used as a correctness oracle
    // for details and validity, while the Beam's stable selection remains intact.
    TeamState chosen=best;
    auto chosen_out=finalize_output(in,chosen,patrols,refuels,primary_refuel,"cpp_beam_refuel");
    auto chosen_eval=evaluate_actions_exact(in,hm,chosen_out.actions,patrols,refuels);
    if(!chosen_eval.ok) throw std::runtime_error("Beam tạo plan không hợp lệ trong exact evaluator");
    chosen_out.details.planned_servings=chosen_eval.servings;
    chosen_out.details.search_rounds=completed_rounds;
    chosen_out.details.time_budget_ms=budget_ms;
    chosen_out.details.exact_refuel_events=chosen_eval.refuel_events;
    chosen_out.details.exact_road_stay_steps=chosen_eval.road_stay;
    chosen_out.details.planned_day_brands=set_to_vector(chosen_eval.day_brands);
    std::set<int> exact_match=in.existing_brands;
    exact_match.insert(chosen_eval.day_brands.begin(),chosen_eval.day_brands.end());
    chosen_out.details.planned_match_brands=set_to_vector(exact_match);
    for(int i=0;i<(int)chosen_eval.positions.size();++i) {
        chosen_out.details.final_agents[i].pos=chosen_eval.positions[i];
        chosen_out.details.final_agents[i].fuel=chosen_eval.fuels[i];
    }

    // Deliberately NO end-of-day fuel burn. Fuel and position carry to the next day.
    progress(98, "Hoàn tất Beam v3.8 sau " + std::to_string(completed_rounds) + " vòng; exact-rescore + giữ fuel");
    return chosen_out;
}

} // namespace hx
