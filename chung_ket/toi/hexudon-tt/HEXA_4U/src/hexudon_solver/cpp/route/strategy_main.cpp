#include "common/io.hpp"
#include <exception>
#include <iostream>
#include <string>

namespace hx {
SolverOutput solve(const SolverInput& in);
}

int main(int argc, char** argv) {
    try {
        std::string input_path;
        for (int i = 1; i < argc; ++i) {
            std::string a = argv[i];
            if (a == "--input" && i + 1 < argc) input_path = argv[++i];
        }
        if (input_path.empty()) throw std::runtime_error("Thiếu --input");
        auto in = hx::read_input(input_path);
        hx::progress(1, "Đã nạp dữ liệu solver C++");
        auto out = hx::solve(in);
        hx::progress(100, "Hoàn tất");
        std::cout << hx::output_json(out) << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "ERROR " << e.what() << std::endl;
        return 2;
    }
}
