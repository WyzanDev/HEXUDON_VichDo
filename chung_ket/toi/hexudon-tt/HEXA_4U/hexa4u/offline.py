"""Play a whole game locally with HEXA4U (same driver as hexa.offline).

    python -m hexa4u.offline --question .local/questions/m28_Q1.json --seconds 15 --types-seconds 12
"""
import sys

from hexa.offline import main

if __name__ == "__main__":
    sys.exit(main(default_engine="hexa4u"))
