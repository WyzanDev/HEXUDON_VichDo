"""Run the previous offline two-day arbiter with forecast only and both originals."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tt_vn26'))
import candidate


def originals(game, day, positions, fuels, kinds, statuses, history, prev1, oprev, onow, cands,
              replay, deadline):
    return cands, dict(enabled=False, beam_depth=0, beam_replays=0, beam_kept=0)


def run(search=originals, beam_seconds=0.0):
    tt = candidate.tt
    if not (tt.env_flag('TT_SEQ') and tt.env_flag('TT_FINAL_ONLY') and os.getenv('TT_STATE')
            and os.getenv('TT_REAL_DAY')):
        sys.exit('Offline only. Run through the paired benchmark.')
    candidate.search = search
    candidate.BEAM_TIME = beam_seconds
    ctx = tt.Ctx(json.load(sys.stdin))
    return candidate.plan(ctx, tt.data_of(ctx.payload['responses']['day']))


if __name__ == '__main__':
    sys.exit(run())
