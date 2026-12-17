# Lemma

*Small tasks. Verified results.*

Lemma is an MCP server that delegates small, read-only repository investigations to a language model running on your own computer. It exposes one tool for now, investigate.

Built for `Qwen4-35B-A3B`, Lemma aims to reduce cloud context consumption by offloading bounded investigations to local inference. Its underlying architecture remains model-agnostic.

## Use
1. Copy [lemma.example.toml](lemma.example.toml) to `~/.lemma/config.toml` and list your `approved_roots`.
2. `uv sync`
3. Point an MCP client at `uv run --directory <this folder> lemma-mcp`.

Tests need no model server: `uv run pytest`

## What it guarantees
- **Read-only.** The model gets Read, Grep and Glob. Nothing can write, run commands or reach the network.
- **Only approved folders.** Lemma opens files relative to an authorized directory handle. It refuses symlinks, Windows reparse points, files with multiple hard links, and names matching built-in secret patterns. The `denied` setting adds patterns.
- **Local by default.** It refuses a model server on another computer unless you set `allow_remote`.
- **Bounded.** Time, tool calls, tokens and questions per task are all capped, and it says which cap it hit. At the tool-call cap, further calls are not run and the model gets one last request, under the same time and token limits, to answer from what it has read; those answers are verified as usual and the outcome stays `limit_tool_calls`.
- **Checked citations.** Lemma verifies that each quote was shown in full and that its file's bytes match the observed version at verification time. It reads each cited file once during verification and copies the quote from the observation.

## What it does not guarantee
`references_valid` means every cited line was shown to the model and is quoted exactly. It does **not** mean that they support the answer, or that nothing was missed. Beware of answers that say something doesn't exist.

### Filesystem requirements

Use absolute approved roots on a fixed, local NTFS volume on Windows. Lemma holds the
approved directory and its descendants open during access, with rename and delete sharing
disabled. It rejects UNC paths, mapped or substituted drives, and reparse points anywhere on
the route. Root access may fail when another process already holds incompatible handles.

On 64-bit x86 and ARM Linux, the backend requires `openat2`, a trusted mount namespace and
genuine procfs, and an ext4, XFS, Btrfs, or tmpfs approved root. Lookups below the approved
root may not cross mount boundaries, including bind mounts. Linux authorizes and verifies
the opened object at access time. A concurrent rename can change its location while
the held descriptor continues to refer to that object.
Keep the configured roots and their parent namespace under operator control. Unsupported
platforms and filesystems are refused.

The path policy checks names and opened objects. Credentials stored in otherwise eligible
source files remain readable. Ordinary file contents can change during a read. Give the
Lemma process only the OS-level read access it needs.

### Investigation deadlines

`limits.max_seconds` starts at the MCP handler and includes time waiting for admission,
opening the workspace, calling the model, running tools, and checking citations. A timeout
returns `limit_time` without partial findings. When a client cancels the MCP request, Lemma
cancels its HTTP request and tells filesystem work to stop at its next checkpoint.

An in-flight OS call can outlast the caller's deadline. Lemma keeps its single admission slot
until the call returns and local resources are closed. A local HTTP disconnect does not
establish when the inference backend releases its engine slot. If retries are configured,
Lemma retries only a connection failure before dispatch and uses the original deadline.

### Reasoning, token budgets and logs

Set `inference.reasoning_effort` to choose the effort sent on the wire. Strata Qwen4 defaults
to `low` and accepts `off`, `low`, `high`, and `xhigh`. The OpenAI-compatible adapter omits
the field unless configured. The legacy `extra_body.reasoning_effort` remains accepted.
If both settings are present they must match. The caller's MCP reasoning setting does not
affect Lemma's effort. The logged value describes the request the adapter sent.

Before each attempt, Lemma estimates the complete prompt using serialized UTF-8 bytes
plus fixed and per-message and per-tool framing allowances. This is a conservative
heuristic for repository text. The provider's template and tokenizer can produce a
different count. Lemma reserves generation within `limits.context_budget` and, when set
by the operator, the smaller verified `inference.context_window`. An optional
`limits.max_total_output_tokens` caps requested generation across attempts and charges the
requested allowance when usage is missing or dispatch may have occurred. Optional
`limits.max_total_input_tokens` requires a verified prompt-token bound and blocks
dispatch with the current estimation-only adapters. Both aggregate caps default to unset.
The numeric report totals cover provider-reported usage. Lemma adds a warning when
attempts lack complete usage.

Grep and Glob qualify zero results by the searched scope. Search output and report warnings
identify policy exclusions, access failures, and budget or tool-local timeout limits.
Citation validity describes the returned quotes. Search coverage has its own warnings.

New JSONL run logs contain metrics such as effort, outcome, elapsed time, counts and
reported token usage. They omit repository and provider content. Keep the log directory
private. Existing JSONL logs may contain content from previous versions.

## Provisional
Every value under `[limits]` is a guess until it has been measured. Lemma also has no opinion yet on splitting work into tasks, when to delegate, or which models to trust; that is left to the caller.
