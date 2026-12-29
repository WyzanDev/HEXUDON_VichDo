#pragma once
#include <cstddef>

namespace hx {

// Future coverage depends on brand identity, and future movement duration on
// road-stay history, even when agent positions and fuel are identical.
template<class Simulation>
bool sameContinuationState(const Simulation& a, const Simulation& b) {
    if (a.agents.size() != b.agents.size() || a.trafficCounts != b.trafficCounts
            || a.matchMask != b.matchMask)
        return false;
    for (std::size_t i = 0; i < a.agents.size(); ++i)
        if (a.agents[i].kind != b.agents[i].kind || a.agents[i].pos != b.agents[i].pos
                || a.agents[i].fuel != b.agents[i].fuel)
            return false;
    return true;
}

} // namespace hx
