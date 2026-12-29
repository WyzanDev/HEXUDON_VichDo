#pragma once
#include "model.hpp"
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>

namespace hx {

inline SolverInput read_input(const std::string& path) {
    std::ifstream f(path);
    if (!f) throw std::runtime_error("Không mở được file input solver: " + path);
    std::string magic;
    f >> magic;
    if (magic != "HEXUDON_SOLVER_INPUT_V1") throw std::runtime_error("Sai định dạng solver input");
    SolverInput in;
    int n_agents=0, n_spots=0, n_existing=0;
    f >> in.height >> in.width >> in.fuel_limit >> in.step_limit >> in.day
      >> n_agents >> n_spots >> n_existing >> in.beam_width >> in.candidate_k >> in.max_macro_rounds;
    if (!f || in.height<=0 || in.width<=0 || n_agents<=0) throw std::runtime_error("Header solver input không hợp lệ");
    int ncell = in.height * in.width;
    in.cells.resize(ncell);
    in.road_state.resize(ncell);
    in.positions.resize(n_agents);
    in.fuels.resize(n_agents);
    in.types.resize(n_agents);
    for (int& x : in.cells) f >> x;
    for (int& x : in.road_state) f >> x;
    for (int& x : in.positions) f >> x;
    for (int& x : in.fuels) f >> x;
    for (int& x : in.types) f >> x;
    for (int i=0,x=0; i<n_existing; ++i) { f >> x; in.existing_brands.insert(x); }
    in.spots.resize(n_spots);
    for (int i=0; i<n_spots; ++i) f >> in.spots[i].brand >> in.spots[i].pos >> in.spots[i].stocks;
    if (!f) throw std::runtime_error("Solver input bị thiếu dữ liệu");

    // Optional V1-compatible metadata trailer. Older input files simply end here.
    std::string tag;
    if (f >> tag) {
        if (tag == "META_V2" || tag == "META_V3") {
            int n_days = 0;
            f >> in.time_budget_ms >> in.players >> in.busy_threshold >> in.jammed_threshold >> n_days;
            if (n_days < 0 || n_days > 64) throw std::runtime_error("META_V2 day count không hợp lệ");
            in.day_steps.resize(n_days);
            for (int& x : in.day_steps) f >> x;
            if (tag == "META_V3") f >> in.stock_reservation;
            if (!f) throw std::runtime_error(tag + " bị thiếu dữ liệu");
        }
    }
    return in;
}

inline std::string json_vec(const std::vector<int>& v) {
    std::ostringstream o; o << '[';
    for (size_t i=0;i<v.size();++i){ if(i)o<<','; o<<v[i]; }
    o << ']'; return o.str();
}

inline std::string json_actions(const std::vector<std::vector<int>>& vv) {
    std::ostringstream o; o << '[';
    for (size_t i=0;i<vv.size();++i){ if(i)o<<','; o<<json_vec(vv[i]); }
    o << ']'; return o.str();
}

inline std::string output_json(const SolverOutput& out) {
    std::ostringstream o;
    const auto& d = out.details;
    o << "{\"ok\":true,\"method\":\"" << out.method << "\",\"actions\":" << json_actions(out.actions) << ",\"details\":{";
    o << "\"day\":" << d.day << ",\"step_limit\":" << d.step_limit << ",\"refuel_agent\":" << d.refuel_agent
      << ",\"hub\":" << d.hub << ",\"planned_servings\":" << d.planned_servings
      << ",\"search_rounds\":" << d.search_rounds << ",\"time_budget_ms\":" << d.time_budget_ms
      << ",\"exact_refuel_events\":" << d.exact_refuel_events << ",\"exact_road_stay_steps\":" << d.exact_road_stay_steps;
    o << ",\"refuel_agents_waiting\":" << json_vec(d.refuel_agents_waiting)
      << ",\"patrol_agents\":" << json_vec(d.patrol_agents)
      << ",\"planned_day_brands\":" << json_vec(d.planned_day_brands)
      << ",\"planned_match_brands\":" << json_vec(d.planned_match_brands);
    o << ",\"agents\":{";
    bool first=true;
    for (const auto& kv : d.final_agents) {
        if (!first) o << ','; first=false;
        int id=kv.first; const auto& a=kv.second;
        o << '\"' << id << "\":{";
        o << "\"end\":" << a.pos << ",\"end_fuel\":" << a.fuel << ",\"used_steps_before_final_wait\":" << a.used_steps
          << ",\"targets\":" << json_vec(a.targets) << ",\"refuels\":" << a.refuels << ",\"actions\":" << json_vec(out.actions[id]) << '}';
    }
    o << "}}}";
    return o.str();
}

inline void progress(int pct, const std::string& message) {
    std::cerr << "PROGRESS " << pct << ' ' << message << '\n' << std::flush;
}

} // namespace hx
