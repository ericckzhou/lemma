# Prompt-cache order bias in multi-arm latency comparisons

**Status** · Measurement finding, 2026-12-16. Applies to any benchmark that runs several arms against one Strata launch.
Accuracy results are unaffected; latency comparisons need the adjustment below.

## What the cache does

Strata keeps the KV state of earlier conversations (RAM plus an SSD tier) and reuses it when a new prompt begins with the
same tokens. The server sends the engine the full prompt as token ids on every request and matches on that prefix; there is
no session id, and the benchmark clients send none. Reuse therefore supplies state only for tokens the new request already
contains. It cannot carry another trial's tool results, reasoning or answers into a prompt.

Checked on 384 trials of a four-arm benchmark (30 questions × 3 repeats plus a 24-trial pilot): every warm first request
had a byte-identical earlier prompt, and every later request that reused more than its own history allowed matched an
earlier conversation token for token (identical assistant turn and tool result; only tool-call ids, which the template
does not render, differed). The engine's matching code is compiled and was not inspected; a canary experiment (a secret
in one conversation's tool result, a sibling prompt that must not reproduce it) would establish isolation directly.

## Why it biases latency

Arms that send the same first prompt for a question form a group: in that benchmark, three arms share the Lemma prompt and
three share the Hermes parent prompt. Within a question block the first arm of each group runs cold and the others run
warm. Cold prefill was about 0.40 s for a ~620-token Lemma prompt and 1.1 s for a ~3,300-token parent prompt; warm, about
0.05 s. A Williams square balances position and immediate carryover, which balances "first of two" but not "first of three":
one arm per group started cold twice as often as its peers. The cache also kept prompts between repeats and from the pilot
(same launch): 30 first requests in trials that ran first in their block started warm.

## Adjustment

Cold-equivalent latency adds back the prefill a trial avoided through another trial's KV, keeping reuse within its own
conversation (part of how an agent runs). Prefill fits `a + b × tokens` on cold first requests (a ≈ 250 ms,
b ≈ 0.25 ms/token, residual SD 40 ms); against 210 identical prompts measured cold in the same block, the fit's error was
−7 ms on average (27 ms absolute). Intervals come from a question-clustered bootstrap that refits the model.

On that run the adjustment left the handoff comparison (full report vs deterministic handoff to the parent) unchanged
(about 0 s), trimmed the Hermes-child arm's deficit by about 0.1 s, and widened Lemma-alone's lead over the delegating arms
from about 1.8 s to 2.7 s, because the delegating arms usually found the parent prompt already warm.

## Design for future runs

Twelve orders of four arms can balance arm position (3 each), immediate carryover (3 each) and first-of-group for both
three-arm groups. Grouped as four triples, one triple per question across its three repeats, every question is balanced on
its own and the first repeat is balanced alone, which matters when the cache keeps prompts between repeats. Record warmth
(Strata's per-request `reused`) and report latency both raw and cold-equivalent.

## Related observation

Greedy decoding was not reproducible: identical first prompts for the same question led to different trajectories in
nearly every block, and repeats of an arm diverged too. Cache and speculative-decoding state are plausible causes (batched
verification and restored KV change floating-point order); this was not isolated. Treat repeats as correlated by question,
consistent with [run-to-run variability](run-to-run-variability.md).
