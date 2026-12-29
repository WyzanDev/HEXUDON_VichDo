# Bounded hypothesis experiment

Use this workflow for one selected hypothesis. Follow the parent [autoresearch skill](../SKILL.md) and its [benchmark procedures](benchmark.md).

## Goal objective

Complete a bounded, reproducible evaluation of the selected hypothesis and deliver an evidence-based ACCEPTED, REJECTED, INCONCLUSIVE, or BLOCKED decision. Include the baseline comparison, changes attempted, validity and timing evidence, lessons, and recommendation. Activate a Goal when the user explicitly requests it. A workflow installation or a draft Goal is preparation for later use.

## Experiment contract

Before execution, record these fields in the existing experiment report or handoff.

| Field | Required decision |
| --- | --- |
| Hypothesis | Mechanism, evidence paths, smallest change, and allowed files. |
| Baseline | Runnable source/config fingerprint, fixture snapshots, seeds, roles, traffic policy, and recovery path. Keep best saved offline plans as a separate reference when useful. |
| Measurement | Fixed simulator and scoring, paired screening cases, confirmation cases, compute limits, and solo timing conditions. |
| Acceptance | Minimum useful improvement, treatment of seed/timing variation, per-case regression rules, and required test/replay checks. |
| Budget | Wall-clock endpoint, total candidate/evaluation or compute cap appropriate to the sweep, stagnation limit, and time reserved for confirmation and reporting. |

Save the contract before the first benchmark. If the protocol needs a correction after results are visible, keep the original contract and record the date, reason, and affected comparisons. Label post-hoc analyses exploratory. Use a new paired round with a fixed protocol when the correction changes the comparison or acceptance rule.

Use the approved budget. When none is specified, use a screening round capped at 30 minutes or eight consecutive non-improving experiments, whichever comes first. Count implementation, compilation, screening, confirmation, and reporting in that time. Estimate whether a meaningful check fits before starting. Report insufficient budget and the evidence it can support. A larger round requires an explicitly approved scope or budget before execution.

An experiment is a distinct hypothesis-motivated variant evaluated against the agreed criteria. Count every candidate, seed evaluation, full match, error, and timeout within a script batch as well. A batch label does not remove its underlying resource costs. Define what resets stagnation using the accepted screening measure. Equivalent variants need new evidence to justify another run.

## Execution and comparison

Preserve the baseline and existing user changes using an isolated checkout when available, or a targeted source/config copy with hashes. Reuse existing evaluators after checking their fixture and output formats. Implement the smallest change, validate the affected normal entry point, and record source hashes at run start.

Before screening, verify the baseline on a representative case by matching a compatible saved run and replay, or reproducing the control when that evidence is missing. Check that the evaluator loads the intended fixture and reads the official score tuple and completeness correctly. Resolve material mismatches before interpreting candidate scores.

Use bounded scripts for candidate generation and measurement. Constrain the parameter space and worker count. Give owned subprocesses timeouts within the remaining budget, preserve partial logs, and stop launching work when confirmation/reporting cannot fit. Enforce limits through the runner where possible. Inspect existing runner behavior before relying on it for cancellation. Stop only processes belonging to this experiment.

Record C1, C2, C3, planning plus validation time, completeness, and validity for each paired case. Keep all failures in the report. Use lexicographic comparison per match. Decide cross-map acceptance under the contract and show every regression. For a C3-focused experiment, protect C1 and C2 on each confirmation case unless the user explicitly selected a different tradeoff. An increase in C2 can outrank a decrease in C3 when C1 is tied. Arbitrary weighted totals cannot replace official ranking.

Use fixed-budget comparisons to distinguish a method improvement from extra search effort. Confirm screened winners on the preselected cases and seeds. If all cases informed development, describe confirmation as robustness on known data. Use solo runs for deadline claims and replay the whole state chain for whole-match claims. A state-only result supports a state-only conclusion.

For a sweep, record all attempted candidates and planned pairs, including failed and missing runs. Select candidates and tune parameters using screening results. Reserve confirmation results for the fixed candidate and declared decision rule. A case used to retune becomes development evidence. Present per-map and per-seed paired deltas. Extra seeds on the same maps measure seed sensitivity on those maps. Generalization to new maps requires map-level evidence.

## Stop and report

Stop early when the hypothesis is falsified or additional attempts cannot distinguish causes. At a limit, finish the report from available evidence. Budget or algorithm-family expansion requires the corresponding user request.

| Decision | Evidence |
| --- | --- |
| ACCEPTED | The candidate meets the predeclared improvement, regression, test, replay, and timing requirements. |
| REJECTED | Sufficient evidence rejects the candidate within the tested scope. State whether the mechanism itself was falsified. |
| INCONCLUSIVE | Evidence is insufficient, including incomplete confirmation or an exhausted screening budget. |
| BLOCKED | A necessary input, tool, or execution condition is unavailable. State what would unblock evaluation. |

These are experiment report labels. Update Goal state under the runtime's conditions. A bounded evaluation can be complete with a REJECTED or INCONCLUSIVE report when its objective has been fulfilled. An ongoing technical blockage follows the runtime's blocked-state threshold. Apply any runtime token limit even if the wall-clock allowance remains.

Provide baseline versus best candidate, all attempted changes and costs, per-case benchmark results, failure lessons, remaining uncertainty, and a keep/discard/research recommendation. Preserve the baseline and candidate evidence. Promotion to the active competition configuration follows the user's authorization. A screened winner remains a candidate until it meets the agreed confirmation requirements.

Make each decision-driving number traceable to the run ID or artifact path, command, fixture, seed, and source/config record. Generate summaries from existing structured results when practical. For consequential or borderline decisions, rederive the key deltas and decision from raw paired results and the saved contract before recommending promotion. An independent review is useful when its expected benefit justifies the cost.
