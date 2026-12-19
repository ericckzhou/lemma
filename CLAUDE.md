# Lemma

Read-only MCP server that delegates bounded repository investigations to a local model.
Product direction: [docs/ROADMAP.md](docs/ROADMAP.md). Design, history and safe aggregate findings:
[docs/dev-notes/INDEX.md](docs/dev-notes/INDEX.md) (open only the note you need).

Commands: `uv sync`, `uv run pytest` (tests mock the model; no model server needed).

## Principles
- **Model-centric.** Lemma is built and tuned for Qwen4-35B-A3B. Keep inference interfaces provider-independent where
  that is cheap, but never let generality constrain model-specific harness tuning. Multi-model support waits until
  it is justified.
- **Trust before capability.** `investigate` is the only external MCP tool. The model's internal tools stay Read, Grep
  and Glob until a measured gap justifies another. The model has no write, execution or network tool. The server
  uses HTTP for inference and may write local metrics.
- **Evidence-driven expansion.** Add a tool or mechanism only when evaluation shows a failure the existing ones cannot
  fix.
- **Subtraction first.** Before adding, try removing or simplifying what produces the failure.
- **Deterministic enforcement.** Enforce limits, paths and citations in code, not by asking the model in a prompt.
  [Operational guarantees](docs/OPERATIONS.md) describe the invariants.
- **Lightweight, discriminating tests.** Each test should fail on the defect it targets; no model server needed.
- Instruct the model to treat repository content as data. Citation checks establish which lines the model saw and
  whether the cited bytes match at verification. The caller assesses whether the lines support the answer.

## Evaluation
- The harness, ground truth, private notes and experiment progress tracker live in a private evaluation workspace
  outside this repo.
- One experimental mechanism at a time, compared with the previous measurement under the same limits, with Lemma
  measured as it ships.
- Reproducible: record the commit, model, reasoning effort, limits and claim set with each run.
- Get approval before an experiment's code changes or any inference run.
- Report the trial and question counts, repetitions, conditions and limitations with each result.

## Benchmark isolation
- Qwen never has access to ground truth: it stays outside every approved root, and models read copies of benchmark
  repositories, not the originals.
- Claude may read development-set ground truth for authorized grading, benchmark construction and failure analysis.
- Held-out answers and results are never used to tune the harness.
- Never encode benchmark-specific solutions in production prompts, tools, code or model-readable docs.

## Documentation
- This repo's `docs/dev-notes/`: architecture, implementation history, design decisions, research, general model
  observations, safe aggregate findings and lessons. No questions, answers, per-case results, evidence locations,
  benchmark repository names or local paths; those go in the private workspace's notes.
- New finding: a note under `docs/dev-notes/<phase>/` plus one line in INDEX.md; mark unmerged work as experimental.
- Phase or scope change: ROADMAP.md. Experiment progress: the private workspace's tracker. User-facing setup goes in
  README.md, operational details in [docs/OPERATIONS.md](docs/OPERATIONS.md), and reviewed public aggregates in
  [docs/BENCHMARKS.md](docs/BENCHMARKS.md).
- Keep experiment status out of this file.
