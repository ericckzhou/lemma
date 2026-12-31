# Configuration and operations

## Configuration

Start with [`lemma.example.toml`](../lemma.example.toml). Lemma reads
`~/.lemma/config.toml` by default. Set `LEMMA_CONFIG` to select another file or
pass `--config <path>` to `lemma-mcp`, which takes precedence. Unknown settings
are rejected. The [configuration model](../src/lemma/config.py) defines the
accepted fields and defaults.

| Setting | Purpose |
| --- | --- |
| `approved_roots` | Absolute paths. An investigation must name one of these directories or a descendant. The empty list allows no investigations. Within a run, tools are scoped to the requested root. |
| `denied` | Case-insensitive name patterns added to the built-in deny list. |
| `skipped` | Directory-name patterns skipped by search traversal, such as dependency and build folders. Explicit reads can still reach eligible files there. |
| `inference.adapter`, `inference.base_url`, `inference.model` | Select the adapter, HTTP endpoint and model identifier. Both adapters use `/v1/chat/completions`. They recognize different provider context-overflow messages. |
| `inference.allow_remote` | Defaults to `false`, which restricts the configured host to `localhost` or a loopback IP literal. |
| `inference.context_window` | Optional local context cap. Lemma also checks the advertised capacity for the configured model on loopback Strata. |
| `inference.prompt_token_count_path` | Optional exact Chat Completions counter on the same loopback provider. See the example configuration for its request and response contract. |
| `log_dir` | Local metrics directory. Defaults to `~/.lemma/logs`. |

`inference.reasoning_effort` sets the effort sent to the backend. Strata's
Qwen4 configuration defaults to `low` and accepts `off`, `low`, `high` and
`xhigh`. Other Strata models omit the field. The generic adapter also omits it
unless configured. Legacy `inference.extra_body.reasoning_effort` is accepted
and must agree if both are set. The MCP caller's reasoning setting does not
change the provider request.

## Filesystem and trust boundaries

Lemma authorizes file opens relative to held directory handles. It refuses
escape from the requested root, symlinks, reparse points, and regular files
with multiple hard links at access time. Denial is based on names and opened
objects. Eligible files can contain secrets, and their bytes can change while
being read. Keep roots and their parent directories under operator control
and give the Lemma process only the OS access it needs.

- **Windows.** Use absolute paths on fixed local NTFS. Lemma refuses UNC,
  mapped or substituted drives and reparse points along the path. Open
  workspace handles allow sharing for reads and writes and deny delete
  sharing, which prevents rename and deletion of held objects. Existing
  incompatible handles can cause access to fail.
- **Linux.** Use x86-64 or ARM64 with `openat2`, a trusted mount namespace,
  genuine procfs, and an ext4, XFS, Btrfs or tmpfs approved root. Lookups below
  the approved root cannot cross mount boundaries, including bind mounts.
  Objects are checked at access time. A concurrent rename can move an object
  while a held descriptor still refers to it.

Unsupported platforms and filesystems fail closed. The process itself uses
HTTP for inference and may write local metrics. The model has no general
network, execution or write tool. Lemma disables HTTP environment proxies
and environment-provided `.netrc` authentication for inference. It sends
questions and tool output to the configured endpoint. A loopback address
places no restriction on what that endpoint does with the data afterward.
The MCP caller receives findings and quoted evidence and can relay them.

Repository text is untrusted input. The model is instructed to treat files
as data, and the runtime limits what its tool calls can do. File text can
still influence answers. Apply the same care when a parent agent consumes
findings or quotations.

## Evidence and search coverage

Read and Grep record only fully shown lines as citable evidence. For each
cited file that requires a content check, Lemma reopens it through the
authorized workspace and reads it once during verification. It compares
the file's byte digest with the version observed and copies the quote from
the recorded observation. Invalid references remain in the report with a
reason. Verification is point-in-time, with no repository snapshot.
Repeated Reads can refer to identical numbered lines in earlier tool output
that remains in the prompt. Lemma reopens the authorized file and compares
its full digest before reusing any lines. Earlier messages stay intact for
prefix caching.

`stats.model` is the configured model name; `stats.served_models` lists the
model ids the server named in its replies (empty when it named none), so a
caller can compare what answered with what was configured.

`references_valid` requires a usable entry for every question and valid
references wherever present. An `answered` finding needs evidence and an
`insufficient` finding may have none. Interpret the flag alongside
`outcome`, finding status, and warnings. The caller must judge whether the
quoted lines support the answer.

Assistant text accompanying tool calls can checkpoint structured findings
against evidence already shown. A stopped investigation can retain these
findings with coverage gaps. The outcome remains the stopping reason and
unfinished questions remain listed in `unanswered`. Checkpoint citations
were checked when recorded. They do not establish that the investigation
covered the full question. A final reply that leaves questions unanswered
or declares coverage gaps for them has the `incomplete` outcome.
Lemma accepts identical validated reports once, but a different or invalid
report after a valid one makes the reply ambiguous (`invalid_answer` unless
a limit takes precedence). Conflicting entries in one report leave that
question unanswered with checked evidence retained, and Lemma skips
ambiguous checkpoints.

A caller can pass `out_of_scope`: what the questions deliberately leave out.
Lemma numbers the entries, and the model may attach a note to one of those
numbers. Such a note does not make the run `incomplete`; it is returned in the
finding's `out_of_scope` with the caller's own text, and a report warning names
each exclusion used. An entry that names no declared exclusion becomes a
coverage gap. Code checks the number, not whether the note belongs under it,
so read the notes. Exclusions never excuse invalid citations or missing answers.

Grep and Glob report zero results within their searched scope. Tool output
and report warnings flag omissions such as policy exclusions, access
failures, files Grep cannot read as text, shortened or omitted results, and
search caps or timeouts. Git metadata (`.git`) is always left out and is
flagged only when a pattern names it. Coverage warnings can accompany valid citations.
Even a search with no warnings is limited by its chosen path, pattern,
and filters.

## Deadlines, admission and budgets

`limits.max_seconds` starts in the MCP handler and includes admission,
workspace opening, inference, tool work, and verification. An expired
investigation returns `limit_time` and any checked checkpoints. Client
cancellation cancels the HTTP work and signals filesystem work to stop at
its next checkpoint. The process admits one investigation at a time and
holds the slot while in-flight OS work and cleanup finish. HTTP disconnect
alone cannot establish when the inference engine releases its own slot.
`limits.inference_retries` applies only to connection failures classified as
pre-dispatch, within the original deadline.

The HTTP adapter buffers at most 16 MiB of response body on successful and
error responses. It stops consuming the body at the first chunk that would
exceed the ceiling. It requests identity encoding and rejects other encodings.
The default generation allowance of 16,000 tokens fits with roughly 1 KiB of
wire representation per token. Even allocating 128 bytes per token across
the default 100,000-token context uses about 12.2 MiB. That leaves room for
the response envelope and unusually verbose reasoning or tool-call fields.
These are sizing allowances, not guarantees about provider serialization.
Larger configured generations or provider-specific fields can hit the same
ceiling. Rejected bodies are closed and reported as post-dispatch inference
errors, with the full requested output allowance charged if usage is unknown.
For HTTP 400 and 413 responses, Lemma looks for adapter-specific context
overflow messages in the first 500 decoded characters of the bounded body.

Before decoding successful JSON responses into Python objects, Lemma scans
the response text for structure. It accepts at most 32 nested arrays or
objects, 4,096 entries in any one container, and 32,768 values across the
response. The total counts the root and each array item or object member,
including repeated members. Text in reasoning, content and tool arguments
remains subject to the body-byte ceiling. Provider extensions with large
structured metadata can hit these limits. The scanner counts structure and
the standard decoder validates JSON syntax. The byte and structural limits
bound the data accepted for decoding. Text conversion, decoder allocations
and scheduling still affect memory use and execution time.

`limits.max_questions` and `limits.max_tool_calls` bound the request and the
tools it can run. If the model asks for calls beyond the cap, Lemma skips
those calls and can make one final request for an answer from the material
already shown. The original deadline and token budgets still apply. A
result returned from that final turn is checked as usual and marked
`limit_tool_calls`.

- **Context and per-turn generation.** Lemma uses the smallest of the
  optional `limits.context_budget`, the optional configured context cap, and
  any advertised provider capacity; when none of them is known it uses
  100,000 tokens. An unset budget no longer caps an advertised larger window. It limits generation by the available
  context and by the applicable output limits. When a counter can measure
  the same Chat Completions request, Lemma uses that result. Otherwise it
  estimates from serialized UTF-8 bytes plus framing headroom. Strata's
  Anthropic token counter measures a different request format.
  After a reply that reports both prompt and completion tokens, the next
  estimate starts from those provider counts for the conversation so far
  and byte-estimates only the messages added since (`prompt_source`
  `calibrated` in the metrics). The byte estimate alone overcounts typical
  text several times; it remains the fallback when usage is not reported,
  and a calibrated estimate is never larger than it.
- **Final report reserve.** Before appending a tool turn, Lemma checks that
  the new prompt still leaves room for up to 4,096 report tokens, bounded
  by the applicable output limits. If the tool turn would consume that
  reserve, Lemma keeps the previous prompt prefix and requests a report
  from the evidence already shown. The closing prompt must pass the same
  admission checks. A report from this path remains `limit_context`.
- **Aggregate generation.** Optional `limits.max_total_output_tokens`
  constrains what Lemma requests across attempts. After a possible
  dispatch, usage that is missing is charged at the full allowance for that
  request. This accounting depends on the provider honoring requested
  limits and reporting usage correctly.
- **Aggregate input.** Optional `limits.max_total_input_tokens` requires a
  verified prompt-token bound. When the exact counter is unavailable,
  Lemma refuses inference under this aggregate limit.
- **Tool output.** `limits.max_tool_chars` caps the complete text of each
  model-visible tool reply, including footers, scope and truncation notices,
  and errors. The limit counts characters, independent of UTF-8 byte length.
  Grep and Glob retain coverage warnings in the report even if no matches
  fit in the tool reply. The character cap is separate from file-size,
  line-length and Grep limits in [`workspace.py`](../src/lemma/workspace.py).

The values in the example config are starting points. The
[benchmark settings](BENCHMARKS.md) document the conditions actually tested.

## Usage and logs

Report token totals sum provider-reported usage. Missing usage can leave
totals incomplete. The budget estimates are tracked separately from these
totals. Run logs are local JSONL with an allowlist of metrics such as
timing, counts, context capacity, prompt estimates, rejected tool-turn budgets,
read overlap counts, token usage, outcome and effort category. Lemma's run logger
omits prompts, paths, tool outputs, findings and provider response bodies.
Each investigation report also records the loaded Lemma checkout SHA when
available, whether that checkout had local changes at startup (unknown, not
clean, when Git cannot tell; changed file names are never recorded), the
effective context window after discovery and, for the latest prompt withheld by
a local context check, its raw estimate, the count the check compared and the
largest prompt that check would have admitted. The same fields are available in
the local metrics. Axiom retains the report in the attempt directory. Use
`lemma-mcp --version` to check the package version, checkout SHA and change
state through the configured executable without starting the server.
See [Runtime worktree](RUNTIME.md) to isolate the worker from development branch switches.

Earlier versions may have left content in existing logs. Keep the log
directory private and review client and inference-server logging separately.
