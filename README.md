# Lemma

*Small tasks. Verified results.*

Lemma is a Model Context Protocol (MCP) server that delegates focused,
read-only repository investigations to a local model. Lemma returns findings
with source citations, so your coding agent can keep intermediate searches
and file reads out of its own context.

**Lemma verifies the cited lines. You verify the conclusion.** It checks that
the model saw each cited line in full and that the file's bytes match at
verification. The model can still get the answer wrong or miss relevant code.

## Quick start

1. With [uv](https://docs.astral.sh/uv/) and Python 3.13 or newer, run `uv sync` from a Lemma checkout.
2. Copy [`lemma.example.toml`](lemma.example.toml) to `~/.lemma/config.toml`.
   Add the absolute paths you want to allow under `approved_roots`, and set
   `inference.base_url` and `inference.model` to match your running inference server.
3. Add a stdio server to your MCP client with command `uv` and arguments
   `["run", "--directory", "<absolute path to Lemma>", "lemma-mcp"]`.

The example uses Strata with Qwen4-35B-A3B. For another OpenAI-compatible
backend, configure the `openai` adapter. The model must support tool calls.

For a loopback Strata server, Lemma reads the selected model's advertised
capacity from `/v1/models` when available and uses it as the context window. The
optional `inference.context_window` and `limits.context_budget`, when set, are caps
that are always respected; with neither set and nothing advertised, the window is
100,000 tokens.

An operator-provided loopback counter can opt in through
`inference.prompt_token_count_path = "/v1/chat/completions/count_tokens"`.
It must accept the exact generation request body before the output limit is
added and return `{"input_tokens": 123}` using the same chat template and
tokenizer as generation. Lemma uses a conservative estimate when the counter
is unavailable. Strata's `/v1/messages/count_tokens` counts Anthropic Messages
requests, so Lemma's Chat Completions adapter cannot use it.

## Ask a question

Example arguments to Lemma's one MCP tool, `investigate`:

```json
{
  "root": "/work/sample-repository",
  "questions": ["What batch size does the import command use by default?"]
}
```

Optional: `"out_of_scope": ["Callers outside the import module."]` declares what
the question leaves out. Anything else left unchecked makes the outcome `incomplete`.

Excerpt from an illustrative response:

```json
{
  "outcome": "done",
  "references_valid": true,
  "findings": [
    {
      "question": 1,
      "status": "answered",
      "answer": "The import command uses a batch size of 50 by default.",
      "evidence": [
        {
          "file": "cli.py",
          "line": 12,
          "quote": "    parser.add_argument(\"--batch-size\", type=int, default=50)",
          "valid": true,
          "problem": null
        }
      ]
    }
  ]
}
```

## How it works and where it stops

- **Read-only tools.** The model gets Read, Grep and Glob within the selected
  repository. It has no tool for editing files, running commands or making
  network requests.
- **Budgets and coverage.** Lemma limits questions, tool calls and time, and
  applies token budgets before inference. Check the outcome and warnings for
  incomplete searches. An OS call can outlast the deadline, and engine
  cleanup can outlast the HTTP connection.
- **Data exposure.** Lemma sends questions and tool output to the configured
  inference endpoint and returns cited text to the MCP caller. Read-only
  access can still disclose secrets in eligible files. Loopback is the
  default endpoint policy. Privacy also depends on the client and on what
  the inference server stores or forwards.
- **Platform support.** Use Windows on a fixed local NTFS volume or Linux
  (x86-64 or ARM64) with `openat2` and a supported filesystem.
  See [filesystem and trust requirements](docs/OPERATIONS.md#filesystem-and-trust-boundaries).

## Benchmarks

In a historical comparison on one synthetic repository, replacing a Hermes
child agent with Lemma reduced combined parent and child input tokens by 51%.
The Lemma-child arm answered 78 of 90 correctly, compared with 86 of 90 for
the Hermes-child arm.
[Methodology, repeat evaluation and citation results](docs/BENCHMARKS.md).

[Configuration and operational limits](docs/OPERATIONS.md) ·
[Development notes](docs/dev-notes/INDEX.md)

## License

Lemma is licensed under [Apache-2.0](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md)
for licenses of separately installed dependencies.
