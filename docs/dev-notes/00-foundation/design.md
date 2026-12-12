# Design

## Principles
- **Small and read-only.** The model has Read, Grep and Glob, and nothing that writes, runs commands or uses the
  network. The caller gets one MCP tool, `investigate`.
- **Trust before capability.** A new tool or mechanism is added only when evaluation shows a gap that the existing
  tools cannot close.
- **One change at a time.** Each experiment changes one mechanism and is compared with the previous measurement under
  the same limits.
- **Checked, not trusted.** Lemma validates every citation itself and reports what it could not verify. A valid
  citation shows that the lines exist. It does not show that they support the answer.
- **Files are data.** Repository content is never treated as instructions.

## Evaluation approach
- Questions are claims about a repository that a model must judge true or false, or report that the repository cannot
  settle. Each claim has the evidence ranges a correct answer must cite.
- Ground truth and grading live outside every folder Lemma may read.
- Lemma is measured as it ships, through the same loop and settings as production. Only the approved folders and the
  trace recording differ.
- A held-out repository is reserved for final validation, so that tuning on the development set does not overstate
  results.

## Lessons from other coding agents
Reviewed Pi, Qwen Code and OpenCode's explore agent. Ideas taken as candidates, not adopted:
- Reading large files in pages, with the offset to continue from.
- Notices when a tool result is cut.
- A dedicated final-answer turn when the budget runs out.

Lemma already does the first two. None of these agents gives model-specific guidance for Qwen4-35B-A3B, so their
conventions do not replace measurement.
