#pragma once

// Exact memoization of a deterministic travel/refuel query. The owner must
// reset the table whenever the fixed tanker schedule changes. Keys use full
// equality: a hash collision can never substitute another query's answer.
struct LegQuery {
    int source, target, fuel, elapsed;
    bool operator==(const LegQuery&) const = default;
};

struct LegQueryHash {
    size_t operator()(const LegQuery& q) const noexcept {
        uint64_t h = 0x9e3779b97f4a7c15ULL;
        for (int value : {q.source, q.target, q.fuel, q.elapsed}) {
            uint64_t x = static_cast<uint32_t>(value) + 0x9e3779b97f4a7c15ULL;
            x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
            x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
            h ^= (x ^ (x >> 31)) + (h << 6) + (h >> 2);
        }
        return static_cast<size_t>(h);
    }
};

template<class Value>
class LegMemo {
    std::unordered_map<LegQuery, Value, LegQueryHash> entries;
    size_t usedBytes = 0;
public:
    bool enabled = true;
    size_t hits = 0, misses = 0;
    static constexpr size_t capacity = 32768;

    const Value* get(const LegQuery& key) {
        if (!enabled) return nullptr;
        auto it = entries.find(key);
        if (it == entries.end()) { ++misses; return nullptr; }
        ++hits;
        return &it->second;
    }
    void put(const LegQuery& key, const Value& value) {
        size_t bytes = sizeof(Value) + sizeof(LegQuery) + 64
            + sizeof(int) * (value.cmds.size() + value.cells.size());
        if (enabled && entries.size() < capacity && usedBytes + bytes <= 8*1024*1024) {
            if (entries.emplace(key, value).second) usedBytes += bytes;
        }
    }
    void reset() { entries.clear(); usedBytes = 0; }
};
