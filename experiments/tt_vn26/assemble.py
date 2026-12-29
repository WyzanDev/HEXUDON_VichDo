"""Combine disjoint complete matches. Never edit either raw run or retry an arm alone."""
import argparse
from collections import Counter
from pathlib import Path
from os.path import relpath

from bench import ROOT, read, require, save, sha, source_record


def assemble(base, repair, out):
    name = 'M13-G1'
    a, b = [read(p / 'manifest.json') for p in (base, repair)]
    first, retry = [read(p / 'summary.json') for p in (base, repair)]
    require(set(first['errors']) == {name} and 'err_alns' in first['errors'][name], 'unexpected original errors')
    require(not retry['errors'] and list(retry['results']) == [name] == b['names'], 'retry results')
    require(set(first['results']) == set(a['names']) - {name} and len(a['names']) == 15, 'original results')
    for key in ('python', 'TT_REAL_DAY', 'opponent_seed', 'solver_seed', 'workers'):
        require(a[key] == b[key], key)
    require({**a['env'], 'TT_STATE': b['env']['TT_STATE']} == b['env'], 'environment mismatch')
    wrapper = Path(__file__).with_name('compatible.py').resolve()
    require(source_record(a['names']) == a['sources'], 'original source hashes')
    extra = {str(wrapper.relative_to(ROOT)): sha(wrapper)}
    require({**source_record(b['names']), **extra} == b['sources'], 'retry source hashes')
    results = dict(sorted({**first['results'], **retry['results']}.items()))
    out.mkdir(parents=True, exist_ok=False)
    inputs = {}
    for match, result in results.items():
        src = (repair if match == name else base) / match
        require(read(src / 'pair.json') == result, ('pair mismatch', match))
        (out / match).symlink_to(relpath(src, out), target_is_directory=True)
    for p in (base, repair):
        inputs[relpath(p, out)] = {file: sha(p/file) for file in ('summary.json', 'manifest.json', 'duration.json')}
    manifest = {k: v for k, v in a.items() if k not in ('cmd', 'start', 'env')}
    manifest.update(inputs=inputs, compatibility_fix='M13-G1 solver payload only, omit spots[].name',
                    sources={**a['sources'], **extra})
    save(out/'manifest.json', manifest)
    save(out/'summary.json', dict(results=results, errors={},
                                  outcomes=dict(Counter(r['outcome'] for r in results.values()))))
    print('Assembled', len(results), 'pairs. Run compatible.py --verify on', out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('base', 'repair', 'out'):
        parser.add_argument('--' + key, required=True, type=Path)
    assemble(**vars(parser.parse_args()))
