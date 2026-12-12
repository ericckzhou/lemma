# Roadmap

Lemma establishes trust in a small local model before it adds capability. `investigate` stays the only MCP tool. The
model keeps Read, Grep and Glob, and no new internal tool is added until a measured gap justifies it. Each step changes
one mechanism and is measured against the step before.

| Phase | Status |
|---|---|
| 0. Foundation: read-only MCP server, approved roots, limits, checked citations | done |
| 1. Baseline: measure Lemma as it ships, on single repository claims | done |
| 2. Tool trust: record how the model uses Read, Grep and Glob, and where it fails | ongoing |
| 3. Model optimization: reasoning effort, evidence format | ongoing ([notes](dev-notes/03-model-optimization/)) |
| 4. Harder and broader questions, repeated trials | planned |
| 5. Held-out validation on repositories never used in development | planned |
| 6. Delegation: when a caller should hand work to Lemma, measured end to end | planned |

Not planned until a measured failure calls for it: repository maps, symbol lookup, dependency graphs, embeddings,
multiple agents, automatic summarization.

Development history: [dev-notes/INDEX.md](dev-notes/INDEX.md).
