"""Freeze implementation and a complete search config before offline experiments."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]


def freeze(label, overrides, *, config=None, reference=None):
    target = ROOT / 'artifacts/research-next' / ('implementation-' + label)
    target.mkdir(parents=True, exist_ok=False)
    for folder, pattern in [('hexudon', '*.py'), ('experiments/native', '*.cpp')]:
        for source in sorted((ROOT / folder).glob(pattern)):
            dest = target / 'source' / folder / source.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
    for name in ['requirements-lock.txt', 'requirements.txt', 'pyproject.toml']:
        shutil.copyfile(ROOT / name, target / name)
    shutil.copyfile(ROOT / 'experiments/legacy/evaluate_next.py', target / 'evaluate.py')
    shutil.copyfile(reference or ROOT / 'refer/benchmark-by-id-20261110.json', target / 'reference.json')
    search = json.loads((config or ROOT / 'configs/portfolio-next-native.json').read_text())['planner']['search']
    search.update(overrides)
    (target / 'search.json').write_text(json.dumps(search, indent=2) + '\n')
    manifest = {str(p.relative_to(target)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(target.rglob('*')) if p.is_file()}
    (target / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('label')
    parser.add_argument('--overrides', default='{}', help='JSON search overrides')
    parser.add_argument('--config', type=Path)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    print(freeze(args.label, json.loads(args.overrides), config=args.config, reference=args.reference))
