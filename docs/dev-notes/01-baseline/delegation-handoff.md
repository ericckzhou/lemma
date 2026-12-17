# Passing an investigation to a parent model

**Status** · Measurement finding, 2026-12-17. One run on one synthetic repository, 90 trials per arm: directions, not
estimates. Lemma as measured: hardening phase 1 plus the Grep missing-path fix, before the tool-call-limit final turn.

## Question

When a parent agent delegates a question to Lemma, what should it receive: the full investigate report, or
`lemma.handoff`'s projection of it (status, answer verbatim, only the citations Lemma verified)? And what does
delegation through a parent cost compared with the caller using Lemma directly?

## Arms

Lemma alone; a parent agent (Hermes, same local model) delegating to a child of its own kind; the same parent delegating
to Lemma and receiving the full report; the same, receiving the handoff. Offline rows apply the handoff to each stored
Lemma report with no parent model, which also grades exactly what each parent was given.

## Findings

- **The handoff lost nothing in transfer.** Every correct child answer passed through the handoff parent intact (80 of
  80; it also rescued one). The full-report parent kept 83 of 85 and rescued 2; both of its losses overrode a correct
  "not found". This matches the offline replay of the earlier run, where most of the full-report arm's losses came from
  the parent re-encoding the report.
- **Arm accuracy differences were child variance.** The handoff arm scored lower overall (81 vs 85 correct), but every
  one of its misses was already wrong in the Lemma report it received. The same Lemma code scored 85 and 80 in the two
  arms (difference −0.06, 95% interval −0.12 to 0.00, clustered by question), mostly on multi-fact architecture
  questions. Greedy decoding did not reproduce across arms (see
  [prompt-cache-order-bias.md](prompt-cache-order-bias.md)), so compare handoff designs by transfer, not by end-to-end
  accuracy from separate child runs.
- **Smaller parent context, same latency.** The handoff showed the parent about 540 fewer bytes per question; latency
  was unchanged (difference ≈ 0 s, raw and cold-equivalent).
- **Direct use was fastest.** Lemma alone was about 2.7 s faster per question than either delegation route
  (cold-equivalent; 1.8 s raw, where the warm parent prompt hid part of the cost), with no lower accuracy. Delegating to
  Lemma rather than to a child of the parent's own kind saved about 1.9 s and about 11K input tokens per question.
- Citation validity was scored apart from correctness. Lemma alone gave 3 correct answers that cited a line it had not
  been shown; the handoff reports such results as invalid citations, never as answered.

## Consequences

- Recommend `lemma.handoff` for callers that relay an investigate result to another model.
- Evaluate a handoff by grading the child's report and the parent's answer in the same trial (kept, lost, rescued).
  Different arms running their own children will differ by run-to-run variance alone.
- The handoff arm's misses were investigation misses (abstentions, partial multi-fact answers, one tool-limit hit with
  nothing to report). The last is what the tool-call-limit final turn targets.
