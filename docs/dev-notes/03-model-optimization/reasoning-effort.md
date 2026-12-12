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
