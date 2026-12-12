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
- **Only approved folders.** Paths that lead elsewhere are refused, including through links. So are files that usually hold secrets.
- **Local by default.** It refuses a model server on another computer unless you set `allow_remote`.
- **Bounded.** Time, tool calls, tokens and questions per task are all capped, and it says which cap it hit.
- **Checked citations.** The model cites lines by number; each must be a line Lemma's tools showed it in full, in a file unchanged since. Lemma copies the line's text itself, so a quote can't be mistyped.

## What it does not guarantee
`references_valid` means every cited line was shown to the model and is quoted exactly. It does **not** mean that they support the answer, or that nothing was missed. Beware of answers that say something doesn't exist.

## Provisional
Every value under `[limits]` is a guess until it has been measured. Lemma also has no opinion yet on splitting work into tasks, when to delegate, or which models to trust; that is left to the caller.
