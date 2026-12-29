# Frozen comparison v1

Shared config and seed: `config.json`; source/data integrity: `manifest.json`.

From the project root:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py
.venv/bin/python benchmarks/comparison-v1/reproduce.py --verify-only
```

See `docs/REPRODUCIBLE_COMPARISON.md` for controls and `docs/history/COMPARISON_V1_RESULTS.md` for results. Source snapshots are imported explicitly; root API config and token are not read by this benchmark. Scores/plans are deterministic for the pinned environment; timings are measurements.
