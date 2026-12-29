#pragma once
#include "hex_map.hpp"
#include <sstream>

namespace hx {

struct Candidate {
    Spot spot;
    PathResult path;
    int new_match = 0;
    int new_day = 0;
};

inline std::vector<int> patrol_indices(const SolverInput& in, int refuel_idx) {
    bool any_known_patrol = false;
    for (int t : in.types) if (t == 0) any_known_patrol = true;
    std::vector<int> out;
    for (int i=0;i<(int)in.positions.size();++i) {
        if (in.types.size() > (size_t)i && in.types[i] == 1) continue;
        if (any_known_patrol) {
            if (in.types[i] == 0) out.push_back(i);
        } else if (i != refuel_idx) out.push_back(i);
    }
    return out;
}

inline std::vector<int> refuel_indices(const SolverInput& in, int refuel_idx) {
    std::vector<int> out;
    for (int i=0;i<(int)in.types.size();++i) if (in.types[i] == 1) out.push_back(i);
    if (out.empty() && refuel_idx >= 0) out.push_back(refuel_idx);
    if (std::find(out.begin(), out.end(), refuel_idx) == out.end() && refuel_idx >= 0) out.push_back(refuel_idx);
    std::sort(out.begin(), out.end());
    out.erase(std::unique(out.begin(), out.end()), out.end());
    return out;
}

inline bool candidate_better(const Candidate& a, const Candidate& b) {
    if (a.new_match != b.new_match) return a.new_match > b.new_match;
    if (a.new_day != b.new_day) return a.new_day > b.new_day;
    if (a.path.steps != b.path.steps) return a.path.steps < b.path.steps;
    if (a.path.fuel_used != b.path.fuel_used) return a.path.fuel_used < b.path.fuel_used;
    if (a.spot.stocks != b.spot.stocks) return a.spot.stocks > b.spot.stocks;
    return a.spot.pos < b.spot.pos;
}

inline std::vector<Candidate> candidate_spots(
    const SolverInput& in,
    const HexMap& hm,
    const AgentPlan& ap,
    const std::set<int>& day_brands,
    const std::set<int>& match_brands,
    const std::unordered_map<int,int>& stock_used,
    int top_k
) {
    std::vector<Candidate> out;
    out.reserve(in.spots.size());
    const int remaining_steps = in.step_limit - ap.used_steps;
    for (const auto& sp : in.spots) {
        if (ap.visited_spots.count(sp.pos)) continue;
        auto it = stock_used.find(sp.pos);
        int used = (it == stock_used.end()) ? 0 : it->second;
        if (used >= sp.stocks) continue;
        // Reuse the two cached general oracles: fastest and least-fuel.  This
        // exposes slower fuel-feasible routes without a 2-D search per spot.
        auto path = hm.best_feasible_path(ap.pos, sp.pos, ap.fuel, remaining_steps);
        if (!path.ok) continue;
        Candidate c;
        c.spot = sp; c.path = std::move(path);
        c.new_match = match_brands.count(sp.brand) ? 0 : 1;
        c.new_day = day_brands.count(sp.brand) ? 0 : 1;
        out.push_back(std::move(c));
    }
    std::sort(out.begin(), out.end(), candidate_better);
    // keep some brand diversity: at most two spots per brand in shortlist
    std::unordered_map<int,int> per_brand;
    std::vector<Candidate> kept;
    for (auto& c : out) {
        if (per_brand[c.spot.brand] >= 2) continue;
        kept.push_back(std::move(c));
        per_brand[kept.back().spot.brand]++;
        if ((int)kept.size() >= top_k) break;
    }
    return kept;
}

struct Score {
    int new_match = 0;
    int day_types = 0;
    int servings = 0;
    int fuel_sum = 0;
    int neg_steps = 0;
    int neg_refuels = 0;
};

inline Score score_state(const TeamState& st, const SolverInput& in, const std::vector<int>& patrols) {
    Score s;
    for (int b : st.match_brands) if (!in.existing_brands.count(b)) s.new_match++;
    s.day_types = (int)st.day_brands.size();
    s.servings = st.servings;
    int steps=0, refuels=0;
    for (int id : patrols) {
        s.fuel_sum += st.plans[id].fuel;
        steps += st.plans[id].used_steps;
        refuels += st.plans[id].refuels;
    }
    s.neg_steps = -steps;
    s.neg_refuels = -refuels;
    return s;
}

inline bool score_better(const Score& a, const Score& b) {
    if (a.new_match != b.new_match) return a.new_match > b.new_match;
    if (a.day_types != b.day_types) return a.day_types > b.day_types;
    if (a.servings != b.servings) return a.servings > b.servings;
    if (a.fuel_sum != b.fuel_sum) return a.fuel_sum > b.fuel_sum;
    if (a.neg_steps != b.neg_steps) return a.neg_steps > b.neg_steps;
    return a.neg_refuels > b.neg_refuels;
}

inline std::string state_signature(const TeamState& st, const std::vector<int>& patrols) {
    std::ostringstream o;
    for (int id : patrols) {
        const auto& p=st.plans[id];
        o << id << ':' << p.pos << ':' << p.fuel << ':' << p.used_steps << ':';
        for (int x : p.visited_spots) o << x << ',';
        o << '|';
    }
    o << "D"; for (int b:st.day_brands)o<<b<<',';
    o << "M"; for (int b:st.match_brands)o<<b<<',';
    o << "S";
    std::vector<std::pair<int,int>> stock(st.stock_used.begin(), st.stock_used.end());
    std::sort(stock.begin(), stock.end());
    for(auto [p,c]:stock)o<<p<<':'<<c<<',';
    return o.str();
}

inline SolverOutput finalize_output(
    const SolverInput& in,
    const TeamState& best,
    const std::vector<int>& patrols,
    const std::vector<int>& refuels,
    int refuel_idx,
    const std::string& method
) {
    SolverOutput out;
    out.method = method;
    int n=(int)in.positions.size();
    out.actions.assign(n, {});
    for (int i=0;i<n;++i) {
        bool is_refuel = std::find(refuels.begin(), refuels.end(), i) != refuels.end();
        bool is_patrol = std::find(patrols.begin(), patrols.end(), i) != patrols.end();
        if (is_refuel || is_patrol) {
            const auto& p=best.plans[i];
            out.actions[i]=p.actions;
            int remain=in.step_limit-p.used_steps;
            if(remain>0) out.actions[i].push_back(-remain);
            if(out.actions[i].empty()) out.actions[i] = {-in.step_limit};
        } else {
            out.actions[i] = {-in.step_limit};
        }
    }
    out.details.day=in.day;
    out.details.step_limit=in.step_limit;
    out.details.refuel_agent=refuel_idx;
    out.details.hub=(refuel_idx>=0 && refuel_idx<n)?in.positions[refuel_idx]:-1;
    out.details.planned_servings=best.servings;
    out.details.refuel_agents_waiting=refuels;
    out.details.patrol_agents=patrols;
    out.details.planned_day_brands=set_to_vector(best.day_brands);
    out.details.planned_match_brands=set_to_vector(best.match_brands);
    for(int i=0;i<n;++i) out.details.final_agents[i]=best.plans[i];
    return out;
}

} // namespace hx
