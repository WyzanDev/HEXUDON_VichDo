// Step 3 (goal7 pkg-cpp2, 25/11/2026): run a stdin/stdout helper's main() in-process.
// native_inproc.py builds one translation unit per helper: the helper source with main() renamed to
// hx_helper_main() and an explicit "return 0;" before its closing brace (what falling off main() means), followed by
// this file. hx_run() feeds the input bytes through std::cin and collects std::cout (fresh formatting state per call).
// Only helpers whose file-scope state is fully re-initialised by main() are built this way (see native_inproc.py).
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <sstream>
#include <string>
int hx_helper_main();

extern "C" __attribute__((visibility("default"))) int hx_run(const char* input, long size, char** output,
                                                              long* output_size) {
    std::ios::sync_with_stdio(false);  // first call switches libstdc++ to its own buffers; a no-op afterwards
    std::istringstream in(std::string(input, size_t(size)));
    std::ostringstream out;
    std::streambuf* old_in = std::cin.rdbuf(in.rdbuf());
    std::streambuf* old_out = std::cout.rdbuf(out.rdbuf());
    std::ostream* old_tie = std::cin.tie();
    for (std::ios* s : {static_cast<std::ios*>(&std::cin), static_cast<std::ios*>(&std::cout)}) {
        s->clear();
        s->flags(std::ios_base::skipws | std::ios_base::dec);
        s->precision(6);
        s->width(0);
        s->fill(' ');
        s->exceptions(std::ios_base::goodbit);
    }
    int code;
    try {
        code = hx_helper_main();
    } catch (...) {
        code = -6;  // a process would have died with SIGABRT
    }
    std::cout.flush();
    std::cin.rdbuf(old_in);
    std::cout.rdbuf(old_out);
    std::cin.tie(old_tie);
    std::cin.clear();
    std::cout.clear();
    const std::string text = out.str();
    *output = static_cast<char*>(std::malloc(text.size() + 1));
    if (*output == nullptr) return -12;
    std::memcpy(*output, text.data(), text.size());
    *output_size = long(text.size());
    return code;
}

extern "C" __attribute__((visibility("default"))) void hx_free(char* p) { std::free(p); }
