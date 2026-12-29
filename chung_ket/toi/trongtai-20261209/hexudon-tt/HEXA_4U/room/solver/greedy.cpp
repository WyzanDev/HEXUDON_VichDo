/*
 * Giao thức: stdin là state.json; mỗi dòng stdout là một đáp án JSON hoàn chỉnh,
 * flush sau mỗi dòng; thông báo chẩn đoán ghi vào std::cerr.
 * Luật dùng ở đây: chi phí di chuyển tính theo ô nguồn: đồng bằng 2 bước/1 nhiên liệu,
 * núi 3/2, đường 1/2/4 bước theo traffic 0/1/2 và 2 nhiên liệu; ao không đi qua.
 * Chỉ xe tuần tra dùng nhiên liệu. Điểm phục vụ theo tồn kho và brand; mọi agent dùng
 * đúng daySteps[day] bước, phần còn lại chờ. v2 chấm điểm spot theo brand mới,
 * khoảng cách và tồn kho, rồi điều xe tiếp nhiên liệu đến patrol ít nhiên liệu nhất.
 */
#include <algorithm>
#include <cctype>
#include <iostream>
#include <iterator>
#include <map>
#include <queue>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <variant>
#include <vector>

// Kiểu JSON nhỏ dùng cùng parser đệ quy bên dưới.
struct Json {
    using Array = std::vector<Json>;
    using Object = std::map<std::string, Json>;
    std::variant<std::nullptr_t, bool, double, std::string, Array, Object> value = nullptr;

    Json() = default;

    template <class T>
    Json(T input) : value(std::move(input)) {}

    const Json& get(const std::string& key) const {
        static const Json empty;
        const auto* object = std::get_if<Object>(&value);
        if (object == nullptr) {
            return empty;
        }
        const auto it = object->find(key);
        return it == object->end() ? empty : it->second;
    }

    const Json& at(size_t index) const {
        static const Json empty;
        const auto* array_value = std::get_if<Array>(&value);
        return array_value != nullptr && index < array_value->size()
            ? (*array_value)[index]
            : empty;
    }

    size_t size() const {
        if (const auto* array_value = std::get_if<Array>(&value)) {
            return array_value->size();
        }
        if (const auto* object = std::get_if<Object>(&value)) {
            return object->size();
        }
        return 0;
    }

    bool has(const std::string& key) const {
        const auto* object = std::get_if<Object>(&value);
        return object != nullptr && object->count(key) != 0;
    }

    int integer(int fallback = 0) const {
        const auto* number = std::get_if<double>(&value);
        return number != nullptr ? static_cast<int>(*number) : fallback;
    }

    std::string string(const std::string& fallback = "") const {
        const auto* text = std::get_if<std::string>(&value);
        return text != nullptr ? *text : fallback;
    }

    const Array& array() const {
        static const Array empty;
        const auto* array_value = std::get_if<Array>(&value);
        return array_value != nullptr ? *array_value : empty;
    }

    const Object& object() const {
        static const Object empty;
        const auto* object_value = std::get_if<Object>(&value);
        return object_value != nullptr ? *object_value : empty;
    }
};

// Parser JSON đệ quy, không phụ thuộc thư viện ngoài.
class Parser {
public:
    explicit Parser(const std::string& input) : source(input) {}

    Json parse() {
        Json result = parse_value();
        skip_whitespace();
        if (index != source.size()) {
            throw std::runtime_error("trailing input");
        }
        return result;
    }

private:
    const std::string& source;
    size_t index = 0;

    void skip_whitespace() {
        while (index < source.size() &&
               (source[index] == ' ' || source[index] == '\n' ||
                source[index] == '\r' || source[index] == '\t')) {
            ++index;
        }
    }

    char take() {
        if (index >= source.size()) {
            throw std::runtime_error("unexpected end");
        }
        return source[index++];
    }

    static void append_utf8(std::string& output, unsigned codepoint) {
        if (codepoint <= 0x7f) {
            output += static_cast<char>(codepoint);
        } else if (codepoint <= 0x7ff) {
            output += static_cast<char>(0xc0 | (codepoint >> 6));
            output += static_cast<char>(0x80 | (codepoint & 63));
        } else if (codepoint <= 0xffff) {
            output += static_cast<char>(0xe0 | (codepoint >> 12));
            output += static_cast<char>(0x80 | ((codepoint >> 6) & 63));
            output += static_cast<char>(0x80 | (codepoint & 63));
        } else {
            output += static_cast<char>(0xf0 | (codepoint >> 18));
            output += static_cast<char>(0x80 | ((codepoint >> 12) & 63));
            output += static_cast<char>(0x80 | ((codepoint >> 6) & 63));
            output += static_cast<char>(0x80 | (codepoint & 63));
        }
    }

    unsigned parse_hex4() {
        unsigned number = 0;
        for (int digit = 0; digit < 4; ++digit) {
            const char character = take();
            number <<= 4;
            if (character >= '0' && character <= '9') {
                number += character - '0';
            } else if (character >= 'a' && character <= 'f') {
                number += character - 'a' + 10;
            } else {
                number += character - 'A' + 10;
            }
        }
        return number;
    }

    std::string parse_string() {
        std::string output;
        if (take() != '"') {
            throw std::runtime_error("expected string");
        }
        while (index < source.size()) {
            char character = take();
            if (character == '"') {
                return output;
            }
            if (character != '\\') {
                output += character;
                continue;
            }
            character = take();
            if (character == '"' || character == '\\' || character == '/') {
                output += character;
            } else if (character == 'b') {
                output += '\b';
            } else if (character == 'f') {
                output += '\f';
            } else if (character == 'n') {
                output += '\n';
            } else if (character == 'r') {
                output += '\r';
            } else if (character == 't') {
                output += '\t';
            } else if (character == 'u') {
                unsigned codepoint = parse_hex4();
                if (codepoint >= 0xd800 && codepoint <= 0xdbff &&
                    index + 5 < source.size() && source[index] == '\\' &&
                    source[index + 1] == 'u') {
                    index += 2;
                    const unsigned low = parse_hex4();
                    if (low >= 0xdc00 && low <= 0xdfff) {
                        codepoint = 0x10000 + ((codepoint - 0xd800) << 10) +
                            low - 0xdc00;
                    }
                }
                append_utf8(output, codepoint);
            } else {
                throw std::runtime_error("bad escape");
            }
        }
        throw std::runtime_error("unterminated string");
    }

    Json parse_value() {
        skip_whitespace();
        if (index >= source.size()) {
            throw std::runtime_error("missing value");
        }
        const char character = source[index];
        if (character == '"') {
            return Json(parse_string());
        }
        if (character == '{') {
            ++index;
            Json::Object object;
            skip_whitespace();
            if (index < source.size() && source[index] == '}') {
                ++index;
                return Json(object);
            }
            while (true) {
                skip_whitespace();
                const std::string key = parse_string();
                skip_whitespace();
                if (take() != ':') {
                    throw std::runtime_error("expected colon");
                }
                object[key] = parse_value();
                skip_whitespace();
                const char separator = take();
                if (separator == '}') {
                    break;
                }
                if (separator != ',') {
                    throw std::runtime_error("expected comma");
                }
            }
            return Json(object);
        }
        if (character == '[') {
            ++index;
            Json::Array array_value;
            skip_whitespace();
            if (index < source.size() && source[index] == ']') {
                ++index;
                return Json(array_value);
            }
            while (true) {
                array_value.push_back(parse_value());
                skip_whitespace();
                const char separator = take();
                if (separator == ']') {
                    break;
                }
                if (separator != ',') {
                    throw std::runtime_error("expected comma");
                }
            }
            return Json(array_value);
        }
        if (source.compare(index, 4, "true") == 0) {
            index += 4;
            return Json(true);
        }
        if (source.compare(index, 5, "false") == 0) {
            index += 5;
            return Json(false);
        }
        if (source.compare(index, 4, "null") == 0) {
            index += 4;
            return Json();
        }

        const size_t start = index;
        if (source[index] == '-') {
            ++index;
        }
        while (index < source.size() &&
               std::isdigit(static_cast<unsigned char>(source[index]))) {
            ++index;
        }
        if (index < source.size() && source[index] == '.') {
            ++index;
            while (index < source.size() &&
                   std::isdigit(static_cast<unsigned char>(source[index]))) {
                ++index;
            }
        }
        if (index < source.size() && (source[index] == 'e' || source[index] == 'E')) {
            ++index;
            if (source[index] == '+' || source[index] == '-') {
                ++index;
            }
            while (index < source.size() &&
                   std::isdigit(static_cast<unsigned char>(source[index]))) {
                ++index;
            }
        }
        if (start == index) {
            throw std::runtime_error("bad number");
        }
        return Json(std::stod(source.substr(start, index - start)));
    }
};

// Đọc toàn bộ state.json từ stdin.
std::string read_all_stdin() {
    return std::string(std::istreambuf_iterator<char>(std::cin),
                       std::istreambuf_iterator<char>());
}

// Escape chuỗi để ghi đúng định dạng JSON.
std::string quote(const std::string& text) {
    std::string output = "\"";
    for (unsigned char character : text) {
        if (character == '"' || character == '\\') {
            output += '\\';
            output += static_cast<char>(character);
        } else if (character < 32) {
            const char* hex = "0123456789abcdef";
            output += "\\u00";
            output += hex[character >> 4];
            output += hex[character & 15];
        } else {
            output += static_cast<char>(character);
        }
    }
    return output + "\"";
}

struct Spot {
    int pos;
    int brand;
    int stock;
};

struct Agent {
    int kind;
    int pos;
    int fuel;
};

struct Edge {
    int to;
    int dir;
    int steps;
    int fuel;
};

struct PathInfo {
    int steps;
    int fuel;
    std::vector<int> dirs;
};

// Lưu bản đồ và tra chi phí đi từ một ô nguồn.
struct Board {
    int width = 0;
    int height = 0;
    std::vector<int> terrain;
    std::vector<int> traffic;

    int move_steps(int pos) const {
        const int cell = terrain[pos];
        if (cell == 0) {
            return 2;
        }
        if (cell == 2) {
            return 3;
        }
        if (cell == 1) {
            if (traffic[pos] == 0) {
                return 1;
            }
            if (traffic[pos] == 1) {
                return 2;
            }
            if (traffic[pos] == 2) {
                return 4;
            }
        }
        return -1;
    }

    int fuel_cost(int pos) const {
        return terrain[pos] == 0 ? 1 : 2;
    }

    int neighbor(int pos, int direction) const {
        static const int row_delta[6][2] = {
            {-1, 0}, {-1, 1}, {0, 1}, {1, 1}, {1, 0}, {0, -1}
        };
        static const int odd_column_delta[6] = {-1, 0, 1, 0, -1, -1};
        const int row = pos / width;
        const int column = pos % width;
        const int next_row = row + row_delta[direction][0];
        const int next_column = column +
            (row % 2 ? odd_column_delta[direction] : row_delta[direction][1]);
        if (next_row < 0 || next_row >= height ||
            next_column < 0 || next_column >= width) {
            return -1;
        }
        return next_row * width + next_column;
    }
};

// Tạo các cạnh hợp lệ, với chi phí dựa trên terrain và traffic ở ô xuất phát.
std::vector<std::vector<Edge>> build_graph(const Board& board) {
    const int count = board.width * board.height;
    std::vector<std::vector<Edge>> graph(count);
    for (int pos = 0; pos < count; ++pos) {
        if (board.terrain[pos] == 3 || board.move_steps(pos) < 0) {
            continue;
        }
        for (int direction = 0; direction < 6; ++direction) {
            const int next = board.neighbor(pos, direction);
            if (next >= 0 && board.terrain[next] != 3) {
                graph[pos].push_back({next, direction, board.move_steps(pos),
                                      board.fuel_cost(pos)});
            }
        }
    }
    return graph;
}

// Tìm đường ít bước nhất; khi bằng bước thì ưu tiên tiêu thụ ít nhiên liệu hơn.
std::vector<PathInfo> shortest_paths(const std::vector<std::vector<Edge>>& graph,
                                     int start) {
    const int count = static_cast<int>(graph.size());
    const int infinity = 1e9;
    std::vector<int> distances(count, infinity);
    std::vector<int> fuel_needed(count, infinity);
    std::vector<int> previous(count, -1);
    std::vector<int> previous_direction(count, -1);
    using QueueItem = std::tuple<int, int, int>;
    std::priority_queue<QueueItem, std::vector<QueueItem>, std::greater<QueueItem>> queue;

    distances[start] = 0;
    fuel_needed[start] = 0;
    queue.push({0, 0, start});
    while (!queue.empty()) {
        const auto [steps, fuel, pos] = queue.top();
        queue.pop();
        if (steps != distances[pos] || fuel != fuel_needed[pos]) {
            continue;
        }
        for (const Edge& edge : graph[pos]) {
            const int next_steps = steps + edge.steps;
            const int next_fuel = fuel + edge.fuel;
            if (next_steps < distances[edge.to] ||
                (next_steps == distances[edge.to] && next_fuel < fuel_needed[edge.to])) {
                distances[edge.to] = next_steps;
                fuel_needed[edge.to] = next_fuel;
                previous[edge.to] = pos;
                previous_direction[edge.to] = edge.dir;
                queue.push({next_steps, next_fuel, edge.to});
            }
        }
    }

    std::vector<PathInfo> result(count);
    for (int target = 0; target < count; ++target) {
        result[target].steps = distances[target];
        result[target].fuel = fuel_needed[target];
        for (int pos = target; pos != start && pos >= 0; pos = previous[pos]) {
            if (previous[pos] < 0) {
                result[target].dirs.clear();
                break;
            }
            result[target].dirs.push_back(previous_direction[pos]);
        }
        std::reverse(result[target].dirs.begin(), result[target].dirs.end());
    }
    return result;
}

// Chọn spot theo giá trị brand và số bước cần đi.
int choose_spot(const std::vector<Spot>& spots, const std::vector<int>& stock,
                const std::vector<char>& visited, const std::vector<int>& match_brands,
                const std::vector<int>& today_brands,
                const std::vector<PathInfo>& paths, int remaining, int fuel) {
    int chosen = -1;
    double best_score = -1.0;
    for (int index = 0; index < static_cast<int>(spots.size()); ++index) {
        const Spot& spot = spots[index];
        if (stock[index] <= 0 || visited[index] || spot.pos < 0 ||
            spot.pos >= static_cast<int>(paths.size())) {
            continue;
        }
        const PathInfo& path = paths[spot.pos];
        if (path.steps <= 0 || path.steps > remaining || path.fuel > fuel) {
            continue;
        }
        const bool today = std::find(today_brands.begin(), today_brands.end(), spot.brand)
            != today_brands.end();
        const bool matched = std::find(match_brands.begin(), match_brands.end(), spot.brand)
            != match_brands.end();
        const int value = !matched && !today ? 1000 : (matched && !today ? 100 : 10);
        const double score = value / (path.steps + 2.0);
        if (chosen < 0 || score > best_score ||
            (score == best_score && (path.steps < paths[spots[chosen].pos].steps ||
             (path.steps == paths[spots[chosen].pos].steps && spot.pos < spots[chosen].pos)))) {
            chosen = index;
            best_score = score;
        }
    }
    return chosen;
}

// In một đáp án chỉ định tất cả agent chờ khi chưa có dữ liệu ngày hợp lệ.
void print_types(const std::string& game, int count) {
    std::cout << "{\"game_id\":" << quote(game) << ",\"types\":[";
    for (int index = 0; index < count; ++index) {
        std::cout << (index ? "," : "") << '0';
    }
    std::cout << "]}\n" << std::flush;
}

// In một kế hoạch hành động, mỗi agent là một mảng trong JSON.
void print_plan(const std::string& game, int day,
                const std::vector<std::vector<int>>& actions) {
    std::cout << "{\"game_id\":" << quote(game) << ",\"day\":" << day
              << ",\"actions\":[";
    for (size_t agent = 0; agent < actions.size(); ++agent) {
        if (agent != 0) {
            std::cout << ',';
        }
        std::cout << '[';
        for (size_t step = 0; step < actions[agent].size(); ++step) {
            std::cout << (step ? "," : "") << actions[agent][step];
        }
        std::cout << ']';
    }
    std::cout << "]}\n" << std::flush;
}

// Lập lộ trình cho một xe tuần tra và cập nhật tồn kho dùng chung.
void plan_patrol_car(int agent_index, const Agent& agent, int steps_today,
                     const std::vector<std::vector<Edge>>& graph,
                     const std::vector<Spot>& spots, std::vector<int>& stock,
                     const std::vector<int>& match_brands, std::vector<int>& today_brands,
                     std::vector<std::vector<int>>& plan, int& end_pos, int& end_fuel,
                     int& servings) {
    int remaining = steps_today;
    int fuel = agent.fuel;
    int pos = agent.pos;
    std::vector<char> visited(spots.size(), false);
    // Từ ngày thứ 2 xe thường bắt đầu ngay trên một spot (nơi kết thúc hôm trước).
    // Đánh dấu spot đó đã ghé, nếu không spot gần nhất (khoảng cách 0) sẽ luôn bị chọn
    // với đường đi rỗng và xe đứng chờ cả ngày.
    for (int index = 0; index < static_cast<int>(spots.size()); ++index) {
        if (spots[index].pos == pos) {
            visited[index] = true;
            // Replay tính cả spot xe đang đứng lúc đầu ngày, nên ghi nhận brand đó luôn.
            if (stock[index] > 0) {
                --stock[index];
                ++servings;
                if (std::find(today_brands.begin(), today_brands.end(),
                              spots[index].brand) == today_brands.end()) {
                    today_brands.push_back(spots[index].brand);
                }
            }
        }
    }
    while (remaining > 0) {
        const std::vector<PathInfo> paths = shortest_paths(graph, pos);
        const int chosen = choose_spot(spots, stock, visited, match_brands, today_brands, paths,
                                       remaining, fuel);
        if (chosen < 0) {
            break;
        }
        const int target = spots[chosen].pos;
        const std::vector<int>& path = paths[target].dirs;
        if (path.empty()) {
            visited[chosen] = true;  // spot trùng vị trí hiện tại: bỏ qua, chọn spot khác
            continue;
        }

        int current = pos;
        for (int direction : path) {
            const Edge* selected_edge = nullptr;
            for (const Edge& edge : graph[current]) {
                if (edge.dir == direction) {
                    selected_edge = &edge;
                    break;
                }
            }
            if (selected_edge == nullptr) {
                throw std::runtime_error("path edge missing");
            }
            plan[agent_index].push_back(direction);
            remaining -= selected_edge->steps;
            fuel -= selected_edge->fuel;
            current = selected_edge->to;

            // Tính mọi spot đi qua trên đường, không chỉ spot đích.
            for (int index = 0; index < static_cast<int>(spots.size()); ++index) {
                if (spots[index].pos == current && !visited[index]) {
                    visited[index] = true;
                    if (stock[index] > 0) {
                        --stock[index];
                        ++servings;
                        if (std::find(today_brands.begin(), today_brands.end(),
                                      spots[index].brand) == today_brands.end()) {
                            today_brands.push_back(spots[index].brand);
                        }
                    }
                }
            }
        }
        pos = target;
    }
    if (remaining > 0) {
        plan[agent_index].push_back(-remaining);
    }
    end_pos = pos;
    end_fuel = fuel;
}

// Chạy parser, phát kế hoạch chờ trước rồi phát kế hoạch tham lam cuối cùng.
int main(int argc, char** argv) {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    try {
        int forced_refuelers = -1;
        for (int index = 1; index + 1 < argc; ++index) {
            if (std::string(argv[index]) == "--refuelers") {
                forced_refuelers = std::stoi(argv[index + 1]);
                if (forced_refuelers != 0 && forced_refuelers != 1) {
                    throw std::runtime_error("--refuelers must be 0 or 1");
                }
            }
        }
        const Json root = Parser(read_all_stdin()).parse();
        const std::string game = root.get("game_id").string();
        const Json& config = root.get("responses").get("config").get("data");
        const Json& day_data = root.get("responses").get("day").get("data");
        int agent_count = static_cast<int>(config.get("agents").size());
        if (!day_data.has("day") || day_data.get("day").integer(-1) < 0) {
            print_types(game, agent_count);
            int refueler = -1;
            const int requested = forced_refuelers < 0 ? (agent_count >= 4 ? 1 : 0)
                                                       : forced_refuelers;
            if (requested == 1 && agent_count >= 2) {
                const Json& map = config.get("map");
                Board board;
                board.height = map.get("height").integer();
                board.width = map.get("width").integer();
                const int cell_count = board.height * board.width;
                board.terrain.assign(cell_count, 3);
                for (int row = 0; row < board.height; ++row) {
                    for (int column = 0; column < board.width; ++column) {
                        board.terrain[row * board.width + column] =
                            map.get("cells").at(row).at(column).integer(3);
                    }
                }
                board.traffic.assign(cell_count, 0);
                const std::vector<std::vector<Edge>> graph = build_graph(board);
                std::vector<int> starts;
                for (const Json& item : config.get("agents").array()) {
                    starts.push_back(item.get("pos").integer(item.integer(-1)));
                }
                long long best_sum = -1;
                for (int candidate = 0; candidate < agent_count; ++candidate) {
                    if (starts[candidate] < 0 || starts[candidate] >= cell_count) {
                        continue;
                    }
                    const std::vector<PathInfo> paths = shortest_paths(graph, starts[candidate]);
                    long long sum = 0;
                    for (int other = 0; other < agent_count; ++other) {
                        if (other == candidate) {
                            continue;
                        }
                        const int steps = starts[other] >= 0 && starts[other] < cell_count
                            ? paths[starts[other]].steps : 1000000000;
                        sum += steps;
                    }
                    if (refueler < 0 || sum < best_sum) {
                        refueler = candidate;
                        best_sum = sum;
                    }
                }
                if (refueler >= 0) {
                    std::cout << "{\"game_id\":" << quote(game) << ",\"types\":[";
                    for (int index = 0; index < agent_count; ++index) {
                        std::cout << (index ? "," : "") << (index == refueler ? 1 : 0);
                    }
                    std::cout << "]}\n" << std::flush;
                }
            }
            return 0;
        }

        const int day_index = day_data.get("day").integer();
        const int steps_today = config.get("daySteps").at(day_index).integer();
        std::vector<Agent> agents;
        for (const Json& item : day_data.get("agents").array()) {
            agents.push_back({item.get("kind").integer(item.get("type").integer()),
                              item.get("pos").integer(), item.get("fuel").integer()});
        }
        agent_count = static_cast<int>(agents.size());

        // Phát phương án chờ an toàn ngay để caller có đáp án hợp lệ.
        std::vector<std::vector<int>> safe_plan(agent_count);
        if (steps_today > 0) {
            for (std::vector<int>& actions : safe_plan) {
                actions.push_back(-steps_today);
            }
        }
        print_plan(game, day_index, safe_plan);

        const Json& map = config.get("map");
        Board board;
        board.height = map.get("height").integer();
        board.width = map.get("width").integer();
        const int cell_count = board.height * board.width;
        board.terrain.assign(cell_count, 3);
        for (int row = 0; row < board.height; ++row) {
            for (int column = 0; column < board.width; ++column) {
                board.terrain[row * board.width + column] =
                    map.get("cells").at(row).at(column).integer(3);
            }
        }
        // Đường không có traffic trong /day thì coi như không đi được (replay sẽ từ chối).
        board.traffic.assign(cell_count, -1);
        for (const Json& item : day_data.get("traffics").array()) {
            const int pos = item.get("pos").integer(-1);
            if (pos >= 0 && pos < cell_count) {
                board.traffic[pos] = item.get("status").integer(-1);
            }
        }
        const std::vector<std::vector<Edge>> graph = build_graph(board);

        std::vector<Spot> spots;
        std::vector<int> stock;
        for (const Json& item : config.get("spots").array()) {
            spots.push_back({item.get("pos").integer(), item.get("brand").integer(),
                             item.get("stocks").integer()});
            stock.push_back(item.get("stocks").integer());
        }

        std::vector<int> match_brands;
        const Json& teams = root.get("responses").get("state").get("data").get("teams");
        int matching_teams = 0;
        for (const auto& team_entry : teams.object()) {
            const Json& team_agents = team_entry.second.get("agents");
            if (team_agents.size() != agents.size()) {
                continue;
            }
            bool matches = true;
            for (size_t index = 0; index < agents.size(); ++index) {
                const Json& member = team_agents.at(index);
                if (member.get("cell").integer(-1) != agents[index].pos ||
                    member.get("fuel").integer(-1) != agents[index].fuel) {
                    matches = false;
                    break;
                }
            }
            if (matches) {
                ++matching_teams;
                match_brands.clear();
                for (const Json& brand : team_entry.second.get("distinct_types").array()) {
                    match_brands.push_back(brand.integer());
                }
            }
        }
        if (matching_teams != 1) {
            match_brands.clear();
        }

        std::vector<std::vector<int>> plan(agent_count);
        std::vector<int> today_brands;
        std::vector<int> patrol_indices;
        std::vector<int> patrol_end_pos(agent_count, -1);
        std::vector<int> patrol_end_fuel(agent_count, 0);
        int servings = 0;
        for (int index = 0; index < agent_count; ++index) {
            const Agent& agent = agents[index];
            if (agent.kind != 0) {
                continue;
            }
            patrol_indices.push_back(index);
            plan_patrol_car(index, agent, steps_today, graph, spots, stock,
                            match_brands, today_brands, plan, patrol_end_pos[index],
                            patrol_end_fuel[index], servings);
        }

        std::vector<char> assigned(agent_count, false);
        int refuels_routed = 0;
        for (int index = 0; index < agent_count; ++index) {
            if (agents[index].kind != 1) {
                continue;
            }
            int selected = -1;
            for (int patrol : patrol_indices) {
                if (!assigned[patrol] && (selected < 0 ||
                    patrol_end_fuel[patrol] < patrol_end_fuel[selected])) {
                    selected = patrol;
                }
            }
            int remaining = steps_today;
            if (selected >= 0) {
                assigned[selected] = true;
                const std::vector<PathInfo> paths = shortest_paths(graph, agents[index].pos);
                const int target = patrol_end_pos[selected];
                if (target >= 0 && target < static_cast<int>(paths.size()) &&
                    paths[target].steps < 1000000000) {
                    int current = agents[index].pos;
                    for (int direction : paths[target].dirs) {
                        const Edge* edge = nullptr;
                        for (const Edge& candidate : graph[current]) {
                            if (candidate.dir == direction) {
                                edge = &candidate;
                                break;
                            }
                        }
                        if (edge == nullptr || edge->steps > remaining) {
                            break;
                        }
                        plan[index].push_back(direction);
                        remaining -= edge->steps;
                        current = edge->to;
                    }
                    ++refuels_routed;
                }
            }
            if (remaining > 0) {
                plan[index].push_back(-remaining);
            }
        }
        print_plan(game, day_index, plan);
        std::cerr << "greedy v2: day " << day_index << " · " << agent_count
                  << " agents · " << servings << " spots served · "
                  << refuels_routed << " refuel\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "greedy sample error: " << error.what() << "\n";
        return 1;
    }
}
