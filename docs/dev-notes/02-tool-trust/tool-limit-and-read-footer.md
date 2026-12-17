# Tool-call-limit final turn and the whole-file Read footer

**Status** · Measurement finding, 2026-12-17. Both mechanisms are merged: the final turn (L2) in 653509e, the footer
(L6) after this note. One synthetic development repository, 30 questions × 3 repeats, 90 paired trials per arm: read
the numbers as directions, not estimates.

## Mechanisms

- **L2, final turn at the tool-call cap.** When the model asks for more tool calls than the cap allows, the extra
  calls are not run (each gets a "not run" reply), and the model gets one more request, with the same tools and the
  same time and token limits, telling it to answer from what it has read. Its findings are verified like any others;
  the outcome stays `limit_tool_calls` with a warning. Before L2, a run that hit the cap returned no findings.
- **L6, whole-file Read footer.** A Read that shows a whole file now ends with `(The file has N lines.)`. Partial
  reads already ended with `(Lines a to b of N requested.)`. The target defect: the model citing the line after a
  file's last line, which Lemma then reports as an invalid citation.

## Method

- Lemma alone, called over an in-memory MCP transport, local Qwen4-35B-A3B on Strata 0.1.77 at low reasoning effort,
  262K context. Each arm imports its own Lemma tree, one worker process per trial.
- **Tested configurations vs shipped defaults.** The limits were harness settings, not Lemma's defaults:

  | Limit | Tested | Shipped default |
  | --- | --- | --- |
  | `max_tool_calls` | 12 (e45), 4 (e4s) | 25 |
  | `max_output_tokens` per request | 1,024 | 16,000 |
  | `max_seconds` | at most 55 per trial | 300 |
  | `context_budget` | 262,144 | 100,000 |
  | reasoning effort | low | low |

  The shipped configuration itself was not run in these series. L2 and L6 are always on in the shipped build.
- Arms differ by exactly one mechanism: base (hardening phase 1 + Grep missing-path fix), base + L2, base + L2 + L6.
- Two series, each with its pilot and its full run on separate fresh Strata launches (no requests, empty cache):
  - **e45**, cap 12: base vs L2 (E4, no-regression check) and L2 vs L2 + L6 (E5). 270/270 trials valid.
  - **e4s**, cap 4: base vs L2, a cap low enough to force the final-turn path. 180/180 trials valid.
- Run order counterbalanced per question so that each arm is first in a shared-prompt group equally often (see
  [prompt-cache-order-bias.md](../01-baseline/prompt-cache-order-bias.md)).
- Scoring: answer correctness and citation validity are separate columns; "correct with valid citations" needs both.
  Paired by (repeat, question); 95% intervals from 2,000 bootstrap resamples of question clusters.
- Latency is reported raw and cold-equivalent: Strata reuses KV across trials by exact prefix, so raw wall time
  depends on run order. Cold-equivalent adds back the estimated prefill of tokens served from another trial's cache.

## Results

### E4 at cap 12 (no regression)

No run hit the cap in any arm (0/270), so the final turn never ran; this series shows only that L2 costs nothing
when unused. Correct 85 → 87 of 90 (+0.02, 95% interval 0.00 to 0.06); correct with valid citations 84 → 85
(+0.01, −0.02 to 0.04); cold-equivalent latency 0.00 s (−0.70 to 0.68); input −151 tokens (−368 to 48).

### E4 stress at cap 4

| | Base | L2 | Paired difference (95% interval) |
| --- | ---: | ---: | --- |
| Cap hits | 32 | 26 | |
| Correct | 58 | 77 | +0.21 (0.10 to 0.33) |
| Correct with valid citations | 56 | 77 | +0.23 (0.11 to 0.36) |
| Invalid citations | 2 | 0 | |
| Model requests per trial | 2.58 | 2.98 | +0.40 (0.22 to 0.58) |
| Input tokens per trial | 1965 | 2386 | +421 (230 to 606) |
| Uncached input tokens per trial | 372 | 401 | +29 (−52 to 109) |
| Latency, cold-equivalent | 1.95 s | 2.15 s | +0.21 s (0.02 to 0.41) |

- Of the 26 final turns: 14 gave a correct, validly cited answer; 10 answered "insufficient"; 1 gave a wrong value
  on a multi-fact question; 1 had the right fact in a verbose answer that the grader's format rejects. None
  produced an invalid citation. Base runs that hit the cap returned nothing.
- Gains were largest in the security and adversarial categories (+0.47 and +0.40 correct) and zero for absence
  questions, where an abstention is already the right answer.
- Cost: the extra request reuses the run's own cached prefix, so almost all of the added input is cached. The added
  latency is about one short request.

### E5 footer at cap 12

- Invalid citations: base 1, L2 2, L2 + L6 0. Every one was the same end-of-file off-by-one; with the footer that
  case was cited validly in all three repeats. An earlier run of the same slate showed the defect in 4 of 5 answers.
- Correct with valid citations 85 → 88 (+0.03, −0.02 to 0.10); citations valid +0.02 (0.00 to 0.07); cold-equivalent
  latency −0.02 s (−0.61 to 0.57).
- Input +130 tokens per trial (−52 to 344), about +5%, uncached +26 (−28 to 81). The footer itself is about 6 tokens
  per whole-file Read; the rest is trajectory variance, and the interval includes zero.

## Limitations

- **Grader.** Answers are short, `;`-separated values matched against a key. Verbose but right answers fail. An
  abstention on an answerable question is counted both as incorrect and as one "unsupported value" (the answer text
  "insufficient"), so L2, which turns empty cap hits into explicit abstentions, shows more unsupported values (13 vs
  0) although only 3 of its answers contained a real wrong value (base 0). A valid citation proves the line was
  shown, not that it supports the answer.
- **External validity.** One small synthetic repository with short known answers, one model, one engine version,
  one launch per series, single runs per (repeat, question). Greedy decoding did not reproduce across trials, so arm
  differences include run-to-run variance. The cap of 4 is a stress setting; the shipped default is 25, and at 12 no
  run on this slate reached the cap, so how often L2 fires in real use is unmeasured. The E5 effect rests on 3
  citations of one kind.
- **Measurement noise.** During e45 the CPU was shared with a build: raw wall time was about twice e4s and the
  prefill fit was poor (residual 464 ms vs 66 ms in e4s). e45 latency differences are ≈ 0 but wide.

## Consequences

- Keep L2: at the cap it turns empty results into verified answers or explicit abstentions, at about one cached
  request. Watch for wrong values in final-turn answers (1 in 26 here).
- Ship L6: it removes the one recurring citation defect seen on this slate at no measured cost.
- Not yet measured: L2 on harder development questions at caps 12 and 25 (deferred), and how often the shipped cap
  of 25 is reached in real use.
- Before the final independent validation, the grader must score an abstention on an answerable question as
  incorrect only, not also as an unsupported value. Historical results stay as recorded.
