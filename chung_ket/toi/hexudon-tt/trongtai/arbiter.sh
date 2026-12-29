#!/bin/bash
# Trọng tài HEXA4U + ALNS cho client (solver.txt trỏ vào file này)
exec python3 "$(dirname "$(readlink -f "$0")")/arbiter.py" "$@"
