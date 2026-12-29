"""Reference only complete paired runs. Accept a retry exclusively for a missing continuation."""
import argparse
from collections import Counter
from os.path import relpath
from pathlib import Path

from run_traffic import bench
from bench import read, require, save, sha


def assemble(base, repairs, out):
    primary = read(base / 'manifest.json')
    summary = read(base / 'summary.json')
    names = set(primary['names'])
    errors = summary['errors']
    require(len(names) == len(primary['names']) == 15, 'need all 15 fixtures')
    require(errors and set(errors) < names and set(summary['results']) == names - set(errors),
            'unexpected primary coverage')
    for name, message in errors.items():
        require(message.strip().splitlines()[-1].endswith("'missing continuation')"), (name, message))
    results = dict(summary['results'])
    origins = {name: base for name in results}
    recorded = bench.source_record(primary['names'])
    require(recorded.items() <= primary['sources'].items(), 'primary source drift')
    extras = primary['sources'].keys() - recorded.keys()
    require(all(sha(bench.ROOT / path) == primary['sources'][path] for path in extras),
            'primary adapter drift')
    for repair in repairs:
        other = read(repair / 'manifest.json')
        data = read(repair / 'summary.json')
        batch = set(other['names'])
        require(not data['errors'] and set(data['results']) == batch and batch and
                batch <= set(errors) and not batch.intersection(results), ('unexpected retry', repair))
        for key in ('python', 'TT_REAL_DAY', 'opponent_seed', 'solver_seed', 'workers'):
            require(primary[key] == other[key], (repair, key))
        require(dict(primary['env'], TT_STATE=other['env']['TT_STATE']) == other['env'], 'env changed')
        expected = bench.source_record(other['names'])
        expected.update({key: primary['sources'][key] for key in extras})
        require(expected == other['sources'] and expected.items() <= primary['sources'].items(),
                (repair, 'source mismatch'))
        results.update(data['results'])
        origins.update({name: repair for name in batch})
    require(set(results) == names, 'unresolved failures')
    inputs = {relpath(p, out): {file: sha(p/file) for file in ('summary.json', 'manifest.json', 'duration.json')}
              for p in (base, *repairs)}
    for name, pair in results.items():
        require(read(origins[name] / name / 'pair.json') == pair, ('pair mismatch', name))
    out.mkdir(parents=True, exist_ok=False)
    for name, path in origins.items():
        (out / name).symlink_to(relpath(path / name, out), target_is_directory=True)
    metadata = {k: v for k, v in primary.items() if k not in ('cmd', 'start')}
    metadata.update(inputs=inputs, origins={k: relpath(v, out) for k, v in origins.items()})
    save(out/'manifest.json', metadata)
    save(out/'summary.json', dict(results=dict(sorted(results.items())), errors={},
                                  outcomes=dict(Counter(r['outcome'] for r in results.values()))))
    print('Assembled', len(results), 'pairs. Run run_beam.py --verify on', out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--repairs', nargs='+', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    assemble(**vars(parser.parse_args()))
