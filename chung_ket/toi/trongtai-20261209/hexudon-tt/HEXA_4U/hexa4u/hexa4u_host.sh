#!/bin/sh
# HEXA4U solver for the IUHEXUDON host client: pass this file as the solver path.
exec python3 "$(dirname "$0")/host_solver.py" "$@"
