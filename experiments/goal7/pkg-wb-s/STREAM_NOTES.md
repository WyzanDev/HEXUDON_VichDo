# pkg-wb-s: streaming early plan

pvp_solver.py prints an early line (same shape as the final line, plus "stream": "main") right after the main plan, before
second_candidate / R5 / tie rollouts. Skipped when HEXUDON_FIXED_WORK=1. The final line is still last. online_pvp_client
`_on_line` keeps the latest valid line, so it is fine with two lines.

## Replay harness incompatibility (not applied)
experiments/goal7/maquy_replay.py (line ~80) and bench_arms.py day_stages use `json.loads(done.stdout)` on the whole
stdout, so two lines fail ("Extra data: line 2"). bench_arms smoke run (wall-clock, HEXUDON_WORK_BUDGET=1) ends status=error.
Minimal fix proposal: in maquy_replay.py use the last non-empty line:
    data = json.loads([l for l in done.stdout.splitlines() if l.strip()][-1])
and the same in bench_arms.day_stages. Alternative: run replay with HEXUDON_FIXED_WORK=1 (single line).
