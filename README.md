# Lemma

*Small tasks. Verified results.*

Lemma is an MCP server that delegates small, read-only repository investigations to a local language model, to save
cloud context. It exposes one tool, `investigate`. It is built for `Qwen4-35B-A3B`; the architecture is model-agnostic.

## Use
1. Copy [lemma.example.toml](lemma.example.toml) to `~/.lemma/config.toml` and list your `approved_roots`.
2. `uv sync`
3. Point an MCP client at `uv run --directory <this folder> lemma-mcp`.

Tests need no model server: `uv run pytest`

## Guarantees
- **Read-only.** The model gets Read, Grep and Glob. Nothing writes, runs commands or reaches the network.
- **Approved folders only.** Files open relative to an authorized directory handle. Symlinks, Windows reparse points,
  multiply hard-linked files and names matching built-in secret patterns are refused; `denied` adds patterns.
- **Local by default.** A model server on another computer is refused unless `allow_remote` is set.
- **Bounded.** Time, tool calls, tokens and questions per task are capped, and the report names the cap hit. At the
  tool-call cap, further calls are not run; the model gets one final request, under the same time and token limits,
  to answer from what it has read. That answer is verified as usual and the outcome stays `limit_tool_calls`.
- **Checked citations.** Each quote must have been shown in full, and its file's bytes must match the observed
  version at verification time. Each cited file is read once and quotes are copied from the observation.

## Not guaranteed
`references_valid` means every cited line was shown to the model and is quoted exactly, **not** that the lines support
the answer or that nothing was missed. Be wary of answers that say something doesn't exist.

The path policy checks names and opened objects, not contents: credentials in otherwise eligible files stay readable,
and file contents can change during a read. Give the Lemma process only the OS read access it needs.

## Filesystem requirements
- **Windows:** absolute roots on a fixed, local NTFS volume. The root and its descendants are held open with rename and
  delete sharing disabled. UNC paths, mapped or substituted drives and reparse points anywhere on the route are
  rejected. Access may fail if another process holds incompatible handles.
- **Linux (x86-64, ARM64):** requires `openat2`, a trusted mount namespace, genuine procfs, and an ext4, XFS, Btrfs or
  tmpfs root. Lookups may not cross mount boundaries, including bind mounts. The opened object is authorized and
  verified at access time; a concurrent rename can move it while the held descriptor still refers to it.
- Keep roots and their parent namespace under operator control. Other platforms and filesystems are refused.

## Deadlines
`limits.max_seconds` runs from the MCP handler and covers admission, opening the workspace, model calls, tools and
citation checks. A timeout returns `limit_time` without partial findings. Client cancellation cancels the HTTP request
and stops filesystem work at its next checkpoint.

An in-flight OS call can outlast the deadline; Lemma keeps its single admission slot until the call returns and
resources close. A local HTTP disconnect does not show when the backend frees its engine slot. Configured retries
cover only connection failures before dispatch, within the original deadline.

## Reasoning, tokens and logs
- **Effort:** `inference.reasoning_effort` sets the effort sent. Strata Qwen4 defaults to `low` and accepts `off`,
  `low`, `high` and `xhigh`; the OpenAI-compatible adapter omits it unless configured. Legacy
  `extra_body.reasoning_effort` is still accepted and must match if both are set. The caller's MCP reasoning setting
  has no effect. Logs record the value actually sent.
- **Token budgets:** before each attempt Lemma conservatively estimates the prompt from serialized UTF-8 bytes plus
  framing allowances; the provider's tokenizer may differ. Generation is reserved within `limits.context_budget` and,
  if set, the smaller verified `inference.context_window`. Optional caps, unset by default:
  `limits.max_total_output_tokens` caps requested generation across attempts, charging the full request when usage is
  missing or dispatch may have occurred; `limits.max_total_input_tokens` needs a verified prompt-token bound, so it
  blocks dispatch with the current estimation-only adapters. Report totals cover provider-reported usage, with a
  warning when usage is incomplete.
- **Search:** Grep and Glob qualify zero results by the searched scope. Output and warnings flag policy exclusions,
  access failures, and budget or timeout limits. Search coverage is reported separately from citation validity.
- **Logs:** JSONL run logs hold metrics (effort, outcome, elapsed time, counts, token usage) but no repository or
  provider content. Logs from earlier versions may contain content; keep the log directory private.

## Provisional
Every `[limits]` value is a guess until measured. Lemma has no opinion yet on splitting work into tasks, when to
delegate, or which models to trust; that is left to the caller.
