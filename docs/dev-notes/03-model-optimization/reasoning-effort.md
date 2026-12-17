# Reasoning effort

Experiment: the same development set at `reasoning_effort` high (production) and low. One trial each.

| median per investigation | high | low |
|---|---|---|
| latency | 35 s | 21 s (−40%) |
| output tokens | ~2,000 | ~1,040 (−48%) |
| tool calls | 12.5 | 9 (−28%) |

- Both effort levels gave the same verdicts and the same score. Low settled one absence claim with fewer searches.
  It was still right, but the search was thinner.
- Reasoning was about 46% of output at high and 33% at low. It falls mostly in the intermediate turns. Final answer
  turns are nearly all visible text, and the quotes in them are about 30% of that.

Decision: production stays at high. Low effort needs repeated runs and harder questions before it can be the default,
because a thinner search is the risk that a single trial cannot rule out.

Update (E7, 2026-12-13/14): the open risk — a single trial cannot rule out a thinner search — was answered with
repeated production trials on realistic delegated requests. Low passed all 12 frozen adoption criteria
(grades/e7_report.txt, evaluation repository): stage-1 facts 20/22 vs 18-19 for the production replicates, 83% vs the
64% floor on the difficult request, no correctness, evidence, malformed-answer or limit regressions, output ratio 0.76,
median-latency ratio 0.80 (lower in 7/8 same-launch pairs). Production moved to low on 2026-12-14 with owner approval;
high remains an explicit configuration option. The one request where low ran slower (R3) kept its facts at both efforts
(stage-2 reps 3/3). Write-up: evaluation repository, dev-notes/03-model-optimization/e7-reasoning-effort.md.

Audit follow-up: **accepted with deviations**. Independent recomputation confirmed all 12 thresholds and verified
20/22 low versus 21/22 paired high in Stage 1, and 36/40 versus 39/40 across both stages. The saved response-token
check had passed without measurements; tokenizer-only reconstruction independently passed the threshold. Unaccounted
traffic in a Stage-2 window violated exclusive use, so that interval is not clean performance evidence. The Stage-1
efficiency gates were unaffected. Low remains the default for this workload; this is not held-out validation.
