# Development notes

Why Lemma is built the way it is, and what measurement has shown so far. Every result here comes from small,
single-trial samples on a development set. Treat the results as directions, not guarantees.

## 00 Foundation
- [design.md](00-foundation/design.md): principles, trust model, and what was learned from other coding agents.

## 02 Tool trust
- [model-tool-use.md](02-tool-trust/model-tool-use.md): how Qwen4-35B-A3B uses Read, Grep and Glob, and its evidence
  defects.

## 03 Model optimization
- [reasoning-effort.md](03-model-optimization/reasoning-effort.md): high vs low reasoning effort. Production stays at
  high.
- [reference-evidence.md](03-model-optimization/reference-evidence.md): the model cites line ranges, and Lemma fills
  in the quotes from what its tools showed. Range references were rejected: they failed held-out validation and
  enlarged the caller's response. Single-line references matched production on new
  questions without copy errors, and are adopted as an engineering decision.
