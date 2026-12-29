#!/bin/bash
# Biên dịch lại lõi C++ của HEXA4U (cần g++). Chỉ cần khi ./kiemtra hoặc ./may2 báo thiếu lõi.
set -e
cd "$(dirname "$(readlink -f "$0")")/HEXA_4U"
mkdir -p hexa4u/bin
g++ -O2 -std=c++17 -pthread -o hexa4u/bin/hexa4u hexa4u/core/hexa4u.cpp
echo "OK: $(pwd)/hexa4u/bin/hexa4u"
