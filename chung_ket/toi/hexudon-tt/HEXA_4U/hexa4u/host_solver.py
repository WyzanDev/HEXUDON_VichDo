"""HEXA4U as an external solver for the IUHEXUDON host client (see hexa/host_solver.py).

State and logs: .local/hexa4u/host/ (not committed).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hexa.host_solver import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(default_engine="hexa4u"))
