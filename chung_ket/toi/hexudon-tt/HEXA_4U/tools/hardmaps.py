#!/usr/bin/env python3
"""Create deterministic harder variants of a question JSON (no network I/O)."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import random
import sys


def positive_scale(value: str) -> float:
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise argparse.ArgumentTypeError("steps scale must be positive and finite")
    return result


def nonnegative(value: str) -> int:
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--in", dest="input_path", type=Path, required=True)
    parser.add_argument("--out", dest="output_path", type=Path, required=True)
    parser.add_argument("--steps-scale", type=positive_scale)
    parser.add_argument("--fuel", type=nonnegative)
    parser.add_argument("--brands", type=nonnegative)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    try:
        question = json.loads(args.input_path.read_text(encoding="utf-8"))
        if not isinstance(question, dict):
            raise ValueError("question must be an object")
        if args.steps_scale is not None:
            steps = question["daySteps"]
            if not isinstance(steps, list) or any(type(step) is not int or step < 0 for step in steps):
                raise ValueError("invalid daySteps")
            question["daySteps"] = [max(10, round(step * args.steps_scale)) for step in steps]
        if args.fuel is not None:
            question["fuelLimits"] = args.fuel
        if args.brands is not None:
            spots = question["spots"]
            if not isinstance(spots, list) or any(not isinstance(spot, dict) for spot in spots):
                raise ValueError("invalid spots")
            count = args.brands
            if count > len(spots) or (spots and count == 0):
                raise ValueError("brands must be between 1 and the number of spots")
            # A balanced cyclic assignment guarantees every brand has a spot;
            # shuffling indices makes the spatial distribution seed-dependent.
            indices = list(range(len(spots)))
            random.Random(args.seed).shuffle(indices)
            for offset, index in enumerate(indices):
                spots[index]["brand"] = offset % count
        rendered = json.dumps(question, ensure_ascii=False, indent=2) + "\n"
        args.output_path.write_text(rendered, encoding="utf-8")
        return 0
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        print("hardmaps: invalid question/options or file I/O failure", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
