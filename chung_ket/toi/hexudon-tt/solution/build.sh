#!/bin/bash
# Rebuild the solver on the machine that runs it (or anywhere: the binary is static).
set -e
cd "$(dirname "$0")"
g++ -O2 -std=c++17 -pthread -static -o bin/m2_solve src/solve.cpp
./bin/m2_solve 2>&1 | head -2 || true
sha256sum bin/m2_solve
