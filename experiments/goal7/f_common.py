"""Shared loaders for the goal7 read-only analysis of variant F versus W95.

Reads saved artifacts under artifacts/goal6-balance only; writes nothing.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
G6 = ROOT / 'artifacts/goal6-balance'
OLD = ['old-Q01', 'old-Q03', 'old-Q04', 'old-Q06', 'old-Q07', 'old-Q08', 'old-Q09', 'old-Q10']
NEW = ['new-Q01', 'new-Q02', 'new-Q03', 'new-Q04', 'new-Q05']
LABELS = OLD + NEW


def baseline_path(label):
    if label in ('old-Q03', 'old-Q07'):
        return G6 / 'phase3' / f'A-{label[4:]}-seed1.json'
    return G6 / 'confirmation' / f'{label}-A.json'


def f_path(label):
    first = G6 / 'independent-F' / f'{label}.json'
    return first if first.exists() else G6 / 'independent-F-expanded' / f'{label}.json'


def h_path(label):
    return G6 / 'independent-H' / f'{label}.json'


def load(path):
    return json.loads(Path(path).read_text())


def patrol_fuel(agents):
    return [a['fuel'] for a in agents if a['kind'] == 0]


def positions(agents):
    return [a['pos'] for a in agents]
