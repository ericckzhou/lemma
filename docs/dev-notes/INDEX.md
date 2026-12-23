# Development notes

Why Lemma is built the way it is, and what measurement has shown so far. Every result here comes from small samples,
mostly single-trial, on a development set. Treat the results as directions, not guarantees.

## 00 Foundation
- [design.md](00-foundation/design.md): principles, trust model, and what was learned from other coding agents.

## 01 Baseline
- [run-to-run-variability.md](01-baseline/run-to-run-variability.md): how much production Lemma varies between runs
  of identical code, and the repetition policy that follows.
- [prompt-cache-order-bias.md](01-baseline/prompt-cache-order-bias.md): Strata's prefix KV reuse leaks no content
  between trials but biases multi-arm latency by run order; the cold-equivalent adjustment and a balanced order design.
- [delegation-handoff.md](01-baseline/delegation-handoff.md): passing an investigate result to a parent model: the
  handoff lost no correct answer in transfer, arm accuracy gaps were child variance, direct use was fastest.

## 02 Tool trust
- [model-tool-use.md](02-tool-trust/model-tool-use.md): how Qwen4-35B-A3B uses Read, Grep and Glob, and its evidence
  defects.
- [toolset-evidence.md](02-tool-trust/toolset-evidence.md): what the tool traces show, the latency model, why
  no new tool is justified, and the Grep overflow summary experiment (rejected for the current scope) with its
  lessons.
- [tool-limit-and-read-footer.md](02-tool-trust/tool-limit-and-read-footer.md): the final turn at the tool-call cap
  (no regression at 12; at cap 4 correct-with-valid-citations +0.23) and the whole-file Read line count (removed the
  end-of-file off-by-one citation); both merged.
- [declared-exclusions.md](02-tool-trust/declared-exclusions.md): caller-declared `out_of_scope` and the fixed `.git`
  exclusion, so truthful scope notes stop reading as incomplete work (experimental; no live measurement yet).

## 03 Model optimization
- [reasoning-effort.md](03-model-optimization/reasoning-effort.md): high vs low reasoning effort. E2a kept high on a
  single trial; E7 (repeated realistic trials) passed all 12 frozen adoption criteria, so production moved to low on
  2026-12-14; high remains an explicit option.
- [reference-evidence.md](03-model-optimization/reference-evidence.md): the model cites line ranges, and Lemma fills
  in the quotes from what its tools showed. Range references were rejected: they failed held-out validation and
  enlarged the caller's response. Single-line references matched production on new
  questions without copy errors, and are adopted as an engineering decision.
