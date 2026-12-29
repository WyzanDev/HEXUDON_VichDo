# Shared HEXA / NOVA benchmarks

Both branches start from the same solver and use this offline benchmark package.
No connection to the competition server is needed. Do not commit local match
data, credentials, leaderboard exports, submissions or raw replays.

## Run the shared synthetic suite

From the repository root, with Python and a C++ compiler available:

```sh
python benchmarks/generate_datasets.py
python -m hexa.offline --engine hexa --question benchmarks/datasets/rdv-regression.json benchmarks/datasets/open-grid.json benchmarks/datasets/road-grid.json benchmarks/datasets/low-fuel.json benchmarks/datasets/clustered.json benchmarks/datasets/variable-days.json --seconds 15 --types-seconds 15 --threads 24 --seed 1 --out .local/bench/shared-hexa.json
```

Repeat with `--engine hexa2`, `--engine hexa3` and `--engine hexa4` and a different `--out`
(HEXA4 spends `--types-seconds` on its whole-game type choice).
Use the same commit, hardware, time budgets, threads and seeds (e.g. 1–4) for
paired comparisons. Rank **distinct brands, sum of daily brands, servings**,
then wall time; retain failures and timeouts. The offline runner uses the shared
replay simulator. Generate new synthetic holdouts for final comparisons.

The older full-game ALNS benchmark is also offline and does not require a
leaderboard export:

```sh
python tools/alns_bench.py --questions benchmarks/datasets/rdv-regression.json --time 60 --threads 24 --seed 1 --out .local/bench/shared-hexplan
python -m tools.fullgame score --question benchmarks/datasets/rdv-regression.json --plan benchmarks/baselines/synthetic/rdv-regression.plan.json
```

`--time` is per game for Hexplan, while HEXA `--seconds` is per day and has a
separate agent-selection time. Compare actual wall-clock budgets, not just the
same nominal flag value.

## Contents

- `datasets/`: six independent synthetic boards, including the original
  12×12 rendezvous regression fixture reconstructed from its synthetic replay definition.
- `generate_datasets.py`: deterministic generator (no private map inputs).
- `baselines/synthetic/`: an independently rerun Hexplan smoke-test plan on the
  synthetic rendezvous board (`--time 1 --threads 1 --seed 1`). It is a regression
  example, not a competitive benchmark claim.

### Local history

Historical offline experiment exports, original practice boards, hashes, and
match-derived material remain local until their distribution is explicitly
authorized. Do not compare a synthetic score to a historical practice-map score.
Historical runs may differ in time, hardware, simulator revision, random seed or
configuration, so they are not a substitute for paired, replay-verified tests.
