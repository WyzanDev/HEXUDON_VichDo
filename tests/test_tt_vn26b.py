"""Ensure the new offline adapters preserve the controls and the judge's budget."""
from pathlib import Path
import subprocess
import sys

import pytest


EXPERIMENT = Path(__file__).resolve().parents[1] / "experiments" / "tt_vn26b"


def test_offline_adapters_keep_both_proposals_and_share_the_budget():
    # Keep the frozen package's vendored imports out of the host simulator.
    subprocess.run([sys.executable, "-B", "-c", """
import position, traffic
pair = dict(hexa=object(), alns=object())
returned, info = traffic.originals(*([None] * 10), pair, None, None)
assert returned is pair and info["beam_kept"] == 0 and not info["enabled"]
jobs = []
position.judge_two = lambda *args: jobs.append(args)
for proposals in (pair, dict(pair, beam_alns=object())):
    log = {}
    position.judge(*([None] * 7), proposals, 1.6, log)
    _, original, seconds, saved = jobs[-1][-4:]
    assert original is proposals and log is saved
    assert len(proposals) == log["finalist_count"]
    assert abs(seconds * len(proposals) - 3.2) < 1e-9
    assert seconds == log["continuation_seconds"]
try:
    position.judge(*([None] * 7), dict(hexa=1, beam_hexa=2), 1.6, {})
except ValueError:
    assert len(jobs) == 2
else:
    raise AssertionError("dropped ALNS")
"""], cwd=EXPERIMENT, check=True)


@pytest.mark.parametrize("entry", ["position.py", "traffic.py"])
def test_new_adapters_reject_a_live_context(entry):
    process = subprocess.run([sys.executable, "-B", entry], cwd=EXPERIMENT, input="{}",
                             capture_output=True, text=True, env={})
    assert process.returncode and "Offline only" in process.stderr


def test_more_tc2_does_not_override_a_map_regression():
    from experiments.tt_vn26b.compare import delta

    def match(tc1, tc2, tc3):
        return dict(roles=[0, 1], days=3, cap=[10, 30], score=[tc1, tc2, tc3])

    control = {"x": match(10, 25, 60), "y": match(10, 25, 60)}
    trial = {"x": match(10, 30, 35), "y": match(10, 24, 75)}
    checked = delta(control, trial)
    assert checked["delta"] == [0, 4, -10] and not checked["passes"]
    assert checked["win"] == checked["loss"] == 1 and checked["tc2_down"] == {"y": -1}
    trial["y"] = match(9, 26, 75)
    assert not delta(control, trial)["passes"]
    trial["y"] = match(10, 25, 59)
    assert delta(control, trial)["passes"]


def test_upper_bound_comparison_includes_the_cost_of_the_previous_day():
    from experiments.tt_vn26b.compare import transitions

    row = dict(arm="new", pick="alns", lost=1, actual=dict(target=26, observed=25, upper_bound=25),
               alternatives={"alns": dict(today=26, upper=25, expected=25, carried={"a": "overrun"}),
                             "hexa": dict(today=24, upper=26, expected=26, carried={"a": [26, 32]})})
    stats = transitions([row], "new")
    assert stats["blocked"] == 1 and stats["best_extra"] == stats["better_tc2"] == 0
    row["alternatives"]["hexa"]["today"] = 26
    stats = transitions([row], "new")
    assert stats["best_extra"] == stats["better_tc2"] == 1
    row["alternatives"]["hexa"]["upper"] = None
    stats = transitions([row], "new")
    assert stats["unresolved_pair"] == 1 and "best_extra" not in stats


def test_pair_repair_never_replaces_a_valid_result_or_accepts_drift(tmp_path):
    subprocess.run([sys.executable, "-B", "-c", """
import sys
from pathlib import Path
from assemble import assemble, bench, read, save

root = Path(sys.argv[1])
primary, retry, out = (root / d for d in ('primary', 'retry', 'out'))
names = list(map(str, range(15)))
bench.source_record = lambda batch: {k: 'original' for k in batch}

def make(run, batch, errors):
    run.mkdir(exist_ok=True)
    results = {}
    for name in batch:
        if name not in errors:
            (run / name).mkdir(exist_ok=True)
            results[name] = dict(old=1, new=2, outcome='win')
            save(run / name / 'pair.json', results[name])
    save(run / 'summary.json', dict(results=results, errors=errors))
    save(run / 'manifest.json', dict(names=batch, workers=4, TT_REAL_DAY=7,
         python='same', solver_seed=1, opponent_seed=2, env=dict(TT_STATE=str(run)),
         sources=bench.source_record(batch)))
    save(run / 'duration.json', {})

def reject(reason):
    try:
        assemble(primary, [retry], out)
    except ValueError as exc:
        assert reason in str(exc)
        assert not out.exists()
    else:
        raise AssertionError(reason)

make(primary, names, {'1': "ValueError: (0, 'alns', 'missing continuation')"})
make(retry, ['1', '2'], {})
reject('unexpected retry')
make(retry, ['1'], {})
meta = read(retry / 'manifest.json')
meta['sources']['1'] = 'changed'
save(retry / 'manifest.json', meta)
reject('source mismatch')
make(retry, ['1'], {})
assemble(primary, [retry], out)
assert (out / '1').resolve() == retry / '1'
assert (out / '2').resolve() == primary / '2'
assert len(read(out / 'summary.json')['results']) == len(names)
""", str(tmp_path)], cwd=EXPERIMENT, check=True)
