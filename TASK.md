# PROCON HEXUDON task workflow

Start ordinary development chats with **GPT-6.2 Sol Medium** (`gpt-6.2-sol`, `medium`). The main agent owns decisions, integration, verification, and the final result. The Codex model picker sets the active chat's model and effort. The saved default applies to newly started sessions.

## Model routing

| Work | Model and effort | Scope |
| --- | --- | --- |
| Simple work and bounded code | GPT-6.1 Terra Low (`gpt-6.1-terra`, `low`) | Specified edits, bounded code, fixtures, log extraction, and mechanical checks. Give clear inputs and acceptance criteria. |
| Ordinary work | GPT-6.2 Sol Medium (`gpt-6.2-sol`, `medium`) | Default for coordination, routine analysis, integration, and verification. |
| Deep reasoning | GPT-6.2 Sol High (`gpt-6.2-sol`, `high`) | Algorithm design, ambiguous results, cross-day state, correctness, and time-budget risks. |
| Testing | Automatic commands | Use scripts to run, score, and compare through normal entry points. |
| Independent advisor | GPT-6.2 Astra High (`gpt-6.2-astra`, `high`) | Diagnose bottlenecks after three small experiments stall on the same problem, or when explicitly requested. |

Delegate bounded work when the expected benefit justifies the coordination and review cost. Specify model and effort, and pass only the evidence paths and acceptance checks required for the job. Give parallel write tasks exclusive file ownership. Keep small shell checks in the main chat when a separate agent would cost more.

Solver defaults, vehicle roles, search limits, deadlines, and cross-day feasibility need Sol judgment. Terra can implement a bounded change once the design and verification are clear. Escalate to Sol High when the design or diagnosis grows beyond that scope.

For optimization, define a measurable screening target before the first experiment. Count three consecutive small, hypothesis-driven rounds with weak or stalled results against that target on the same problem. Then send one focused request to Astra with the hypotheses, verdicts, evidence paths, and remaining question. Ask for a ranked diagnosis and the smallest test that distinguishes the likely causes. The advisor reads and reasons. The main agent tests the advice and records the decision. Reset the count after a meaningful improvement or a change of bottleneck.

## Session and context management

- Keep related research, decisions, implementation, and review in the same chat. Start a new chat when the objective is sufficiently independent. Choose by shared context and outcome.
- Change model or effort at meaningful work boundaries. Check that necessary context fits the destination model. A model change can reduce cache reuse. The active chat's explicit selection can override saved defaults.
- Compact at approximately 20% context used. The saved Codex setting is 95,000 tokens, based on a 500,000-token model window with 95% effective capacity. Recheck this threshold when the effective model window changes. Before compaction, record the current hypothesis, last decision, evidence paths, remaining checks, and next command in the existing run report.
- Search for relevant files and symbols before reading. Read targeted sections and inspect failures beyond truncated output when needed. Save long logs to files and return the command, result, diagnostic excerpts, and artifact path. Keep enough evidence to reproduce and review failures.
- Verify programmatic tool calling in the current session. When available and useful, batch independent reads in Code Mode and filter intermediate data before returning evidence to chat. Use direct calls for simpler operations. Optimize total quota per verified result, including retries, and preserve the correctness, quality, and performance checks.

## Research, implementation, and measurement

- Scale research, planning, implementation, testing, and review to the task. Combine stages for small changes. Use an explicit hypothesis and acceptance criteria for complex work, then carry them into implementation.
- Search existing research and recorded negative results before repeating work. Recheck conclusions when source, config, fixture, assumptions, or external documentation have changed. Save reusable decisions with their evidence and validity conditions in the relevant existing document.
- Run each paired benchmark as one command that executes both arms, validates replay, computes official scores, and compares them. Keep solver output, diagnostic rows, fixture and source fingerprints, and replay files in the run directory. Chat reads the score table, errors and evidence paths, then opens only evidence that answers the current diagnostic question.
- For the Maquy x01–x10 PvP fixtures, run `.venv/bin/python tools/benchmark_pvp.py --baseline <bin> --candidate <bin> --maps x06 x09 --seeds 20261108 --out <new-run-dir>`. Omit `--maps` to run all ten. `--baseline-park` and `--candidate-park` allow a paired Park-share experiment. The serial replay applies recorded opponent traffic and reports the historical opponent tuple alongside the paired baseline. Choose the historical teams with `--opponents`. Compare official on-site ranks using actual live results.
- Set an experiment budget and stop when further runs cannot distinguish hypotheses. Diagnose stalled loops before choosing another attempt. Apply the HEXUDON replay, score, and deadline checks below.
- Evaluate changes on necessary real tasks. For a representative task, record a short row in the existing task report or final handoff with model/effort, five-hour and weekly usage before/after when available, elapsed time, retries/escalations, acceptance results, and follow-up fixes. Include delegated work. Usage deltas require the same reset window and visibility into concurrent usage. Mark unavailable or confounded measurements explicitly.
- Compare quota per correctly accepted task within similar difficulty groups. Use uncached input, reasoning/output tokens, and elapsed time as supporting diagnostics. Change one workflow factor at a time during evaluation, and retain or revert it based on quality and total completion cost. Collect measurements from ordinary work. Add an automation or tracking artifact only when repeated use justifies its maintenance.

## Claude Code model routing

This section maps Codex roles and effort levels to Claude Code models.

| Codex route | Claude Code model and effort | Agent tool arguments |
| --- | --- | --- |
| GPT-6.2 Sol Medium / High: main chat, analysis and design, implementation, review | Opus 5.5 at the same effort (`claude-opus-5-5`: `medium`, `high`) | `model: "opus"`, `effort` as in the Codex row |
| GPT-6.1 Terra Low: mechanical work and bounded code | Sonnet 5.5 Low (`claude-sonnet-5-5`, `low`) | `model: "sonnet"`, `effort: "low"` |
| GPT-6.2 Astra High: independent advisor | Opus 5.5 Extra High (`claude-opus-5-5`, `xhigh`) | `model: "opus"`, `effort: "xhigh"` |

- The main Claude Code chat runs on Opus 5.5, normally at Medium. Use High for the Sol High cases above. The main agent owns decisions, integration, verification, and the final result, as the Codex main agent does.
- Delegate a bounded task with the Agent tool. Pass `model` and `effort` from this table, and write the brief in the task handoff format below. The Sol-only decisions listed above stay with Opus 5.5 (main agent or an Opus subagent).
- Terra work goes to Sonnet 5.5 Low under the same conditions as the Codex Terra row: clear file scope, expected output, and verification. Sonnet returns unclear requirements, failures that need diagnosis, and behavior changes to the main agent.
- **Opus 5.5 Extra High advisor** (user decision 24/11/2026, replaces Fable 5.2). Use the same three-round stagnation threshold and read-only brief as the Codex advisor. Call it directly for an explicit user request. Keep advisor runs bounded (about 30–45 minutes) and keep other work running meanwhile.
- If the requested model or effort is unavailable (for example a usage limit), continue with the nearest supported route appropriate to the risk and report the model actually used.

## Project map

| Area | Where to look |
| --- | --- |
| CLI and configuration | `python -m hexudon`, `hexudon/app/cli.py`, and `Settings.load` in `hexudon/app/api.py`. Config-relative paths such as `token_file` and `output_dir` resolve from the JSON file's directory. |
| Solver entry points | The root Python CLI config selects Stage 3 Exact (`portfolio`, seed `20261108`), with planner settings matching `configs/portfolio-stage3-exact-unguarded.json`. The package used at the 10/12/2026 national final (HEXA4U + ALNS + arbiter), the champion IUH.Brainiac's `hexthi`, final maps and logs are archived read-only in [chung_ket/](chung_ket/README.md); older PvP packages in `deliverables/` were deleted on 18/12/2026. The m2 btq replay has a separate runner and baseline. Use the [solver overview](docs/SOLUTION_TOT_NHAT_HIEN_TAI.md) to select the matching evidence. |
| Solver and game rules | `hexudon/solvers/planning.py` dispatches solvers and derives day seeds. `hexudon/solvers/research_v3.py` orchestrates the portfolio. `hexudon/core/models.py`, `simulator.py`, and `routing.py` define the board, simulation, and routing. Native C++ helpers live under `hexudon/native/src/`. |
| Match execution and evidence | `hexudon/app/runner.py`, `hexudon/core/deadline.py`, and `hexudon/core/records.py` handle match execution, time budgets, and saved evidence. `tests/` holds pytest coverage. `benchmarks/` holds fixtures and comparison bundles, `versions/` holds frozen sources, and `runs/` and `artifacts/` hold results (both were cleared on 18/12/2026; new work uses `<name>-<yyyymmdd>/` subfolders in `experiments/`, `artifacts/` and `reports/`). |

## Skill routing and handoff

- For an independent weakness assessment, use the [diagnosis workflow](.agents/skills/procon-hexudon-research/references/diagnosis.md). It produces a report and a draft Goal for user selection. For a selected hypothesis, use the [bounded experiment workflow](.agents/skills/procon-hexudon-autoresearch/references/hypothesis-goal.md). Read the relevant reference when that workflow is requested.
- Use [HEXUDON research](.agents/skills/procon-hexudon-research/SKILL.md) to diagnose a measured gap, evaluate methods, or design an algorithm. Use [HEXUDON autoresearch](.agents/skills/procon-hexudon-autoresearch/SKILL.md) for offline replay, benchmarking, and tuning. Carry the hypothesis, baseline, smallest useful test, and criteria for keeping the change from research into autoresearch.
- In autoresearch, compare paired runs under the same fixture, snapshot, seed, vehicle roles, traffic assumptions, and measurement conditions. Report the official score tuple, both coverage gaps per fixture and snapshot, and the days that miss coverage. Record the assumptions of any bound used to establish infeasibility. Use the corresponding fixture and traffic model for each Practice or Mock snapshot. Record the solver config and source version used for each result.
- Choose the fixtures, replay checks, and experiment budget up front. For competition work, take the live deadline from the operational schedule and record which timing claims the planned checks will support. Keep live submissions and other competition operations within the existing user authorization.

## Verification

- **Docs and mechanical config edits.** Check the exact diff and referenced paths. Parse edited JSON and, for a HEXUDON solver config, load it via `hexudon.app.api.Settings.load` to check its application-level settings. Use a new candidate config or CLI override for experiments. Update `config.json` for competition use when the user requests that change.
- **Code changes.** Run the relevant tests and the full suite with `.venv/bin/python -m pytest -q`. For replay or simulator changes, verify a saved server replay locally. The documented baseline check is `.venv/bin/python -m hexudon --config configs/baseline.json verify-replay` when that run is present. For native changes, use `prepare` with the affected config and run the relevant native tests.
- **Solver, search, and performance changes.** Run paired offline comparisons with the same fixture, seed, role assignment, traffic assumptions, and measurement conditions. Record source and config versions. Compare each map lexicographically by distinct udon types across the match, sum of distinct types per day, then total servings. Check the full replay and cross-day state for whole-match claims. For deadline claims, measure planning plus validation against each day's budget using solo runs. See [benchmark procedures](.agents/skills/procon-hexudon-autoresearch/references/benchmark.md) and [reproducibility](docs/REPRODUCIBILITY.md).
- **Competition operations.** Use offline fixtures for development. Live submissions, resets, and vehicle selection require the corresponding user request. Keep token contents out of prompts, logs, and artifacts. Preserve frozen benchmark inputs and historical outputs.

Before reporting completion, review the actual diff against the request and report the checks that ran, their results, and any verification gap that affects the conclusion.

## Task handoff

Use this format when giving a subagent a bounded task.

```text
Goal:
Model and reasoning effort:
Inputs and allowed files:
Required behavior or exact edit:
Acceptance checks:
Return changed files or findings, check results, and any blocker:
```

Examples of routing decisions

- **Apply a specified label to an offline config.** Terra Low edits only the specified JSON key. Validate the config locally and review the diff.
- **Choose a new Exact route limit.** Sol High defines the hypothesis and benchmark. Terra Low can prepare candidate configs once values are specified. Run the paired offline checks, then use Sol High to review score, replay, and timing evidence.

Codex references [Subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents) and [project instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md).

## Project layout after the 16/11/2026 cleanup

`hexudon/` is split into subpackages: `core/`, `app/`, `solvers/`, `patrol/`, `tanker/`, `cover/`, `native/` (C++ sources in `hexudon/native/src/`, binaries in `build/native/`). Old flat names such as `hexudon.team_cover` still import as aliases. Old experiment scripts live in `experiments/legacy/`; rejected configs live in `configs/archive/`; superseded docs live in `docs/history/`. The pre-move source is frozen in `versions/stage4-20261116/`. See the README "Cấu trúc dự án" section.
