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
