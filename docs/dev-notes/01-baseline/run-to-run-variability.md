# Run-to-run variability of production Lemma

Production Lemma, unchanged, ran eight realistic delegated requests about one development repository three times
each (24 sessions), in an interleaved order on one inference-server launch. Twelve earlier trials of the same code,
from another day and another server launch, were analysed beside them. Correctness was graded blind against required
facts; regrading the earlier answers reproduced their original grades in every case. The repetition policy for later
experiments was frozen before any of these sessions ran.

## Findings
- **Citation integrity held.** No citation was rejected and none was unaccounted for in 36 trials.
- **Correctness noise is concentrated.** Five requests passed in every trial. Two were mixed: different runs omitted
  different required facts. One failed the same way in every trial: a stable omission, which repetition does not fix.
  Per replicate of the whole workload, 5 to 7 of 8 requests succeeded.
- **One malformed final answer in 36.** The model's final JSON was invalid after a long session, and Lemma rejected
  it as designed. The answer text was correct as far as it went.
- **Single trials of one request are not decisive.** Identical code differed by up to 2.4x in cumulative input and
  2x in output tokens on the same request.
- **Workload totals are stable within one server launch** (3-12% across three replicates) **but not across
  launches.** Median latency differed 1.7x between launches, a batch effect. Whole-session throughput was lower on
  the slower launch (53 vs 76 output tokens per second) while request counts were similar. The traces time each
  request as a whole, prefill and decoding together, so they do not show whether the engine's decoding speed
  itself changed.

## Consequences
- A candidate is compared only with production trials run at the same time, interleaved with it. Earlier
  measurements are never used as the control for latency.
- Requests that are mixed in the baseline, or that regress in a first pass, get extra trials, with a fixed cap.
  Results are reported as k of n, and a difference counts only when it falls outside the baseline's observed range.
- The earlier rejection of the Grep overflow summary is consistent with this: its measured regressions lay inside
  the variation between launches.
