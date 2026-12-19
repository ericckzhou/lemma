# Roadmap

Goal: the smallest trustworthy harness that gets the most practical capability out of Qwen4-35B-A3B for bounded
repository investigations. Lemma tunes the harness around the model and never changes the model's weights.

Lemma establishes trust in a small local model before it adds capability. `investigate` stays the only MCP tool. The
model keeps Read, Grep and Glob, and no new internal tool is added until a measured gap justifies it. Each step changes
one mechanism and is measured against the step before, under the same limits.

| Phase | Status |
|---|---|
| 0. Foundation: read-only MCP server, approved roots, limits, checked citations | done |
| 1. Baseline: measure Lemma as it ships, on single claims and repeated realistic requests ([notes](dev-notes/01-baseline/)) | done |
| 2. Tool trust: record how the model uses Read, Grep and Glob, and where it fails | done for the tested workload |
| 3. Model optimization: reasoning effort, evidence format; freeze the strongest validated configuration | done: evidence format settled (E3); reasoning effort — low adopted after E7 passed 12/12 frozen criteria (2026-12-14) ([notes](dev-notes/03-model-optimization/)) |
| 4. External harness comparisons on the same model | planned |
| 5. End-to-end delegation: Claude Code alone vs Claude Code delegating to Lemma | planned |
| 6. Final independent validation on an untouched repository with frozen questions | planned |

**Feature freeze (2026-12-17).** Lemma is frozen pending practical validation through Axiom: no new features, no
refactors and no new experiment series until that validation reports. The shipped build includes the tool-call-limit
final turn and the whole-file Read line count ([notes](dev-notes/02-tool-trust/tool-limit-and-read-footer.md)), with
the default limits unchanged (`max_tool_calls = 25`). Deferred: the harder development questions at tool-call caps 12
and 25, and phase 6.

## 1. Reliability baseline
Repeat production Lemma on realistic delegated requests to measure run-to-run variation in correctness, evidence
sufficiency, latency, context use and tool behavior. The result sets a repetition policy for later experiments, so
that a code effect can be told from noise. Failures are kept along with successes.

## 3. Model optimization
Evaluate low reasoning effort again, this time on current production with realistic requests, against production
trials run at the same time and under the repetition policy from phase 1. Adopt it only if the evidence supports it.
Try further optimizations only for a measured problem. The phase ends by freezing the strongest validated
configuration.

Result (E7, 2026-12-13/14): low reasoning effort was evaluated against paired production trials under the phase-1
repetition policy. The independent audit reproduced all 12 frozen thresholds. Stage-1 facts were 20/22 for low and 21/22 for the
paired high control (historical floor 18/22); combined scores were 36/40 and 39/40. The difficult-request score was
83% versus a 64% floor. Output ratio was 0.76 and median-latency ratio 0.80 (lower in 7/8 same-launch pairs).
**Accepted with deviations:** the saved response-token guard passed on missing data (tokenizer-only reconstruction
passed), and unrelated traffic affected a Stage-2 window, not the Stage-1 efficiency comparisons. Production moved
to low on 2026-12-14 with owner approval; high remains an explicit configuration option. See the evaluation
workspace for the frozen report and post-freeze checks.

## 4. External harness comparisons
Compare frozen Lemma with Claude Code, Pi, Qwen Code, OpenCode Explore and, where relevant, the experimental loop that
inspired Lemma. All harnesses use the same weights, quantization, inference backend, reasoning effort, repository
snapshots and comparable budgets wherever possible. Native and restricted read-only configurations are reported
separately: turning off a harness's shell does not make it equivalent to Lemma's security boundary.

Measured: correctness, semantic evidence sufficiency, appropriate abstention, citation integrity, input and output
tokens, inference requests and tool calls, latency, caller-side response size, and security and permission
boundaries. Start with small representative comparisons and repeat selectively.

Before this phase, review recent research on harness adapters, which fine-tune model weights for an existing harness,
for methodology only. Lemma does the reverse: it optimizes the harness for a fixed model. No fine-tuning, and no
borrowed mechanism without experimental justification.

## 5. End-to-end delegation
Compare Claude Code investigating directly with Claude Code delegating bounded investigations to Lemma. Measured:
Claude-side context consumption, verification and fallback costs, local inference cost, end-to-end latency, final
answer correctness, evidence quality, and how reliably delegation decisions are made. Local token savings alone do not
count as success.

## 6. Final independent validation
An untouched repository and frozen questions, reserved now and never used for tuning, test whether Lemma generalizes
beyond the development data and whether it has measurable advantages over existing harnesses within its intended
scope. No claim of superiority, novelty or general reliability is made before this evidence exists.

Prerequisites, recorded 2026-12-17: the repository first reserved for this phase was exposed to proactive Lemma runs
and no longer qualifies, so a new untouched repository and question set are needed; and the grader must score an
abstention on an answerable question as incorrect only, not also as an unsupported value (historical results are
not rescored).

Not planned until a measured failure calls for it: repository maps, symbol lookup, dependency graphs, embeddings,
multiple agents, automatic summarization, fine-tuning or any other change to the model.

## Maintenance backlog

### Bound inference response bodies · Medium

**Status:** Implemented. See the [HTTP response limit](OPERATIONS.md#deadlines-admission-and-budgets).

- **Evidence.** The HTTP adapter previously read the full body before parsing
  it. The requested generation budget and deadline left the number of bytes
  retained by the client unbounded.
- **Replacement.** [The HTTP adapter](../src/lemma/inference.py) limits body
  bytes during the read, rejects compressed bodies, and checks JSON depth,
  container entries and total values before constructing the decoded object graph.
- **Proposed remediation.** Enforce a response-byte ceiling while reading,
  across successful and error responses. Account for content encoding and
  keep response cleanup, timeout classification and post-dispatch accounting.
- **Acceptance.** Scripted transport tests cover the exact ceiling, oversized
  bodies with and without a length header, encoded responses, and cancellation
  during a read. Over-limit responses close promptly, produce a sanitized
  inference error, and do not retry after dispatch. Normal replies and
  provider context-overflow detection still work.

### Enforce the full tool-result character budget · Low

**Status:** Implemented. See [tool output limits](OPERATIONS.md#deadlines-admission-and-budgets).

- **Evidence.** [Read's previous renderer](../src/lemma/workspace.py) counted
  source lines before adding a footer and, when clipped, an incomplete-result
  notice. Those additions could take the assembled result over
  `limits.max_tool_chars`.
- **Proposed remediation.** Reserve space for separators, footers and coverage
  notices before retaining complete lines. Apply the same final character
  bound to tool error replies, and record citable lines from the final result.
- **Acceptance.** Offline tests verify that every Read, Grep and Glob reply,
  including errors, fits the configured character budget. Cover exact fits,
  Unicode, whole-file and partial reads, and clipping to zero source lines.
  Omission notices and search warnings remain accurate. Only fully displayed
  lines are citable.

Development history: [dev-notes/INDEX.md](dev-notes/INDEX.md).
