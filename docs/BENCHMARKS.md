# Benchmark results

These are historical comparisons on one synthetic development repository with
short, fixed-answer questions. They measure how particular harnesses behaved
under controlled conditions. A published run on an independent repository
and a complete cloud-parent delegation comparison are still missing.

## Method

The full runs used 30 predefined questions, three repetitions per question and
90 trials per live arm. Each pilot used six questions once per arm and is
separate from the full matrix. The engine was local Strata 0.1.77 with one
slot, Qwen4-35B-A3B (GSQ RCO IQ3_S), low reasoning effort, and a 262,144-token
context. The harness requested at most 1,024 generation tokens per model
request and used a task budget of up to 55 seconds. The comparison used the
installed Hermes AIAgent with a restricted frozen-text read/search backend
and a controlled one-call delegation broker. Lemma used its own read/search
tools over in-memory MCP. The comparison excludes stdio startup and framing,
native Hermes shell tools and unrestricted delegation. The harness recorded
fingerprints of the installed Hermes source. The available records do not
identify a corresponding public release.

Question order and arm order were controlled, with arm order rotated across
questions and repeats. Runs reused the engine's prompt cache within a launch.
**Input** sums prompt tokens at every request, including cached tokens and
both roles when there is a parent and child. **Output** is generated tokens.
Reductions below are calculated as one minus the ratio of mean input tokens
per trial. They do not represent cloud usage, billed tokens or peak context.
Counts come from recorded response usage or the reconciled engine request.
Raw wall time is measured by the runner. Cold-equivalent latency adds an
estimated prefill cost for cross-trial cache reuse.
[Cache methodology](dev-notes/01-baseline/prompt-cache-order-bias.md).

**Correct** is a match against the fixed short-answer key, including expected
abstentions. Where reported, **valid citations** requires that cited lines
were observed and that answered results have evidence. Expected abstentions
can be correct without a citation. The combined score requires both checks.
Citation validity can coexist with an incorrect or poorly supported answer.
The grader tracks relevant evidence separately and can reject a correct
answer written outside the expected short-answer format.

## Hermes comparison

The first study ran four live arms. The pilot used six trials per arm and all
arms answered all six correctly. Standalone Lemma averaged **2,372.3 input
tokens vs 10,096.5 for standalone Hermes**, a **76.5% reduction** in this pilot.

The full study ran 360 trials. These are the four live arms:

| Arm | Mean input | Mean output | Correct | Raw median wall time |
| --- | ---: | ---: | ---: | ---: |
| Hermes standalone | 14,471 | 446 | 86/90 | 3.30 s |
| Lemma standalone | 2,592 | 268 | 81/90 | 1.93 s |
| Hermes → Hermes child | 19,648 | 662 | 86/90 | 4.98 s |
| Hermes → Lemma child, full report | 9,566 | 515 | 78/90 | 4.26 s |

Standalone Lemma used **82.1% less input** in the full study. Substituting
Lemma for the Hermes child used **51.3% less combined input**, with eight
fewer correct answers. Mean input on the Hermes parent alone went from
6,877 to 7,046 tokens. The combined savings came from replacing the child.
The paired correctness difference for the delegation comparison was about
−9 percentage points (95% question-cluster bootstrap interval, −17 to −2).

## E2 delegation follow-up

E2 used the same slate, one six-question pilot per live arm (24 trials) and
**360 live trials** in the full test. It compared two ways of passing Lemma's
output to a Hermes parent. One supplied the full MCP report. The other
supplied a deterministic handoff with the status, answer and valid evidence.
E2 used a historical build before the final turn at the tool-call cap.
Lemma could run 12 tool calls and Hermes could run 12 turn iterations.
The two caps count different events.

| Live arm | Correct | Trials with valid citations | Correct with valid citations | Mean input / output | Raw median wall time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Lemma standalone | 88/90 | 87/90 | 85/90 | 2,635 / 275 | 1.92 s |
| Hermes → Hermes child | 87/90 | 90/90 | 87/90 | 20,598 / 688 | 5.44 s |
| Hermes → Lemma child, full report | 85/90 | 90/90 | 85/90 | 9,678 / 504 | 3.76 s |
| Hermes → Lemma child, compact handoff | 81/90 | 89/90 | 80/90 | 9,652 / 537 | 3.58 s |

The full-report delegation arm used **53.0% less combined input** than
Hermes-to-Hermes. Mean uncached input was 1,482 vs 4,582 tokens across both
roles. Mean parent input was 6,955 vs 7,079. The paired correctness
difference was about −2 percentage points (95% interval, −7 to +2).
Parent and child each contribute to the final score. The handoff experiment
used a separate child run per arm, so the end-to-end difference cannot
isolate the effect of handoff format.

Deterministic rescoring of stored Lemma reports produced three additional
rows in the internal analysis. Each reused a live arm's 90 reports without
a parent call or fresh inference. The table and the 360 count include only
live trials.

## Citation footer and tool-call cap

The cap-12 study compared a baseline, a build with one final answer request
after the tool cap, and that same build with a line-count footer on
whole-file reads. None of the 270 live trials hit the cap.

| Historical build | Correct with valid citations | Invalid references / all emitted references |
| --- | ---: | ---: |
| Baseline | 84/90 | 1/201 |
| Final answer request | 85/90 | 2/193 |
| Final answer request and Read footer | **88/90** | **0/215** |

The invalid references before the footer came from the same end-of-file
error. The footer result measures that specific change on this slate.
The paired change in correct-with-valid-citations score versus the
final-request arm was about +3 points (95% interval, −2 to +10).

A separate stress run forced more cap hits by limiting tools to four.
Adding the final answer request raised the combined score from **56/90 to
77/90**. Of 26 runs that used the fallback, 14 gave a correct, validly cited
answer. Mean input rose from 1,965 to 2,386 tokens per trial. Raw median
wall time rose from 1.67 to 1.88 seconds. The cold-equivalent estimate is
reported in the [experiment notes](dev-notes/02-tool-trust/tool-limit-and-read-footer.md).

Both mechanisms are in the current build. The tested caps of 4 and 12
differ from the default of 25, and the full shipped settings were outside
these studies. The raw traces, question keys and per-case evidence are
private. The tables give the baselines, denominators and conditions needed
to interpret the published aggregates.
