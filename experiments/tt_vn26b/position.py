"""Independent offline entry point for full-horizon staging and a three-way judge."""
import sys

import fullbeam
from traffic import candidate, run

BEAM_SECONDS = 0.75
judge_two = candidate.judge


def judge(ctx, game, board, day, kinds, day_data, history, finalists, seconds, info):
    # Each engine used to get two parallel continuation jobs of this length.
    # A third one must share that allocation, even though each uses one thread.
    if not {'hexa', 'alns'} <= finalists.keys() or len(finalists) not in (2, 3):
        raise ValueError('Expected the two untouched engine proposals and at most one edit')
    per_job = seconds * 2 / len(finalists)
    info['continuation_seconds'] = per_job
    info['finalist_count'] = len(finalists)
    judge_two(ctx, game, board, day, kinds, day_data, history, finalists, per_job, info)


if __name__ == '__main__':
    candidate.judge = judge
    sys.exit(run(fullbeam.search, BEAM_SECONDS))
