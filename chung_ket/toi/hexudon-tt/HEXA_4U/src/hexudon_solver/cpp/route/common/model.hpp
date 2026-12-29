#pragma once
#include <algorithm>
#include <cstdint>
#include <set>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace hx {

struct Spot {
    int brand = 0;
    int pos = 0;
    int stocks = 1;
};

struct SolverInput {
    int height = 0;
    int width = 0;
    int fuel_limit = 0;
    int step_limit = 0;
    int day = 0;
    int beam_width = 250;
    int candidate_k = 7;
    int max_macro_rounds = 40;
    int time_budget_ms = 0;
    int stock_reservation = 0;
    int players = 1;
    int busy_threshold = -1;
    int jammed_threshold = -1;
    std::vector<int> day_steps;
    std::vector<int> cells;
    std::vector<int> road_state; // -1 unknown/non-road, 0 smooth, 1 congested, 2 jammed
    std::vector<int> positions;
    std::vector<int> fuels;
    std::vector<int> types;      // -1 unknown, 0 patrol, 1 refuel
    std::set<int> existing_brands;
    std::vector<Spot> spots;
};

struct AgentPlan {
    int pos = 0;
    int fuel = 0;
    int used_steps = 0;
    int refuels = 0;
    std::vector<int> actions;
    std::set<int> visited_spots;
    std::vector<int> targets;
};

struct TeamState {
    std::vector<AgentPlan> plans;
    std::set<int> day_brands;
    std::set<int> match_brands;
    int servings = 0;
    std::unordered_map<int,int> stock_used;
};

struct SolverDetails {
    int day = 0;
    int step_limit = 0;
    int refuel_agent = -1;
    int hub = -1;
    int planned_servings = 0;
    int search_rounds = 0;
    int time_budget_ms = 0;
    int exact_refuel_events = 0;
    int exact_road_stay_steps = 0;
    std::vector<int> refuel_agents_waiting;
    std::vector<int> patrol_agents;
    std::vector<int> planned_day_brands;
    std::vector<int> planned_match_brands;
    std::unordered_map<int, AgentPlan> final_agents;
};

struct SolverOutput {
    std::string method;
    std::vector<std::vector<int>> actions;
    SolverDetails details;
};

inline std::vector<int> set_to_vector(const std::set<int>& s) {
    return std::vector<int>(s.begin(), s.end());
}

} // namespace hx
