"""Play a whole game locally with HEXA2 (same driver as hexa.offline).

    python -m hexa2.offline --question .local/questions/m28_Q1.json --seconds 15
"""
import sys

from hexa.offline import main

if __name__ == "__main__":
    sys.exit(main(default_engine="hexa2"))
