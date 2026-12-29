# Independent optimization diagnosis

Use this workflow to assess weaknesses and decide whether research-driven optimization is appropriate. Follow the parent [research skill](../SKILL.md) and the project's model routing.

## Invocation

Ask the main agent (Codex or Claude Code) to diagnose HEXUDON optimization weaknesses using this reference, with emphasis on C2 and C3 while protecting C1. The deliverable is a research report and a draft Goal for user selection. Algorithm changes, large benchmarks, and Goal activation require the corresponding subsequent request. Small read-only probes can be used when existing evidence cannot distinguish important causes, with their cost stated first.

## Evidence and diagnosis

Read the current source and config, relevant benchmark manifests, existing research including negative results, and accessible past Goal outcomes. Search targeted material before expanding the investigation. Report missing history and uncertainty.

Identify the reproducible automatic solver and its deadline separately from the best saved offline plans. For each result, establish source/config, fixture snapshot, seed, vehicle roles, traffic assumptions, and how the plan was produced. Check whether the normal entry point can reproduce the claimed quality within its operational budget.

Assess C1, C2, and C3 in official lexicographic order. Separate algorithm limits, implementation defects, evaluation/surrogate weaknesses, and benchmark problems. Inspect search cutoffs, branch activation, candidate diversity, tanker feasibility, cross-day handoff, repeated experiments, and development-set reuse where relevant.

For each suspected bottleneck, provide a compact row with evidence, suspected cause, a distinguishing test, and confidence. A plateau establishes the outcome of the searches performed. Claims about a local optimum or near-optimality need supporting neighborhood analysis or a bound with stated assumptions and scope. Distinguish a state-specific certificate from a whole-match claim.

## Methods and hypotheses

Search primary papers or author artifacts when they address a remaining causal question. Reuse verified prior research when its assumptions still hold. For each relevant method, explain the mathematical mechanism, the measured bottleneck it addresses, its mapping to HEXUDON, prerequisites, limitations, computational cost, implementation effort, and risks. State the extent of source access. A diagnosis may support a targeted implementation fix or retaining the current method.

Anchor any paper result that affects hypothesis selection to its section, table, figure, or artifact. Distinguish the authors' measured result, their interpretation, and the proposed transfer to HEXUDON.

Rank at most three hypotheses. For each, state the expected mechanism, smallest change, baseline, falsifying benchmark, higher-priority score risks, estimated experiment cost, and stop conditions. Include a simple control when it can isolate the mechanism. Avoid treating a longer search budget as evidence of a better algorithm without an appropriate comparison.

## Report and handoff

Return the bottleneck evidence table, relevant verified methods, ranked hypotheses, benchmark and keep/reject criteria, and one draft Goal for the first hypothesis. Label observations, causal inferences, and untested hypotheses explicitly. End with the choices available to the user.

The handoff records the hypothesis and evidence paths, minimal change and allowed files, reproducible baseline, falsifying test, acceptance criteria, budget, and stop conditions. Use the [bounded experiment workflow](../../procon-hexudon-autoresearch/references/hypothesis-goal.md) to draft an objective that completes a defensible evaluation, including an inconclusive result when evidence is insufficient. Estimate the cost of screening and confirmation before proposing the budget.
