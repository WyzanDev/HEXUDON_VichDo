"""Play a BTC practice game with HEXA5 (same driver and safety checks as hexa.play).

Journal: .local/hexa5/runs/<game>/ (not committed).

    python -m hexa5.play --game <question id> [--reset] [--seconds 15] [--threads 24]
"""
import sys

from hexa.play import main

if __name__ == "__main__":
    sys.exit(main(default_engine="hexa5"))
