from pathlib import Path

import pytest

from experiments.legacy.compare_solvers import ROOT, validate


BUNDLE = ROOT / 'benchmarks/comparison-v1'


def test_frozen_comparison_manifest_is_valid():
    assert len(validate(BUNDLE)) == 64


def test_source_snapshots_share_identical_physics_and_baseline():
    for name in ['models.py', 'routing.py', 'simulator.py', 'greedy.py']:
        a = ROOT / 'versions/baseline-v1/source/hexudon' / name
        b = ROOT / 'versions/hybrid-v1/source/hexudon' / name
        assert a.read_bytes() == b.read_bytes()


def test_changed_shared_config_is_rejected(monkeypatch):
    original = Path.read_bytes
    target = BUNDLE / 'config.json'
    def changed(path):
        data = original(path)
        return data + b' ' if path == target else data
    monkeypatch.setattr(Path, 'read_bytes', changed)
    with pytest.raises(ValueError, match='Frozen input/source changed'):
        validate(BUNDLE)
