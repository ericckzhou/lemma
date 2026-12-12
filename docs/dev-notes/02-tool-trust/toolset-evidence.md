# Should the investigator get more tools? Trace evidence, and the Grep overflow experiment

Status: tool-usage findings current. E5 was **rejected for the current scope**: it failed its predefined acceptance
criteria on this workload, and its implementation was not merged. Small single-trial samples on a development set:
read the numbers as directions.

## What the traces show
62 investigation sessions (499 tool calls, 333 model requests) on the production line-reference code, measured
from the traces with no extra inference. No session timed out or hit the 25-call limit.

| tool | share of calls | share of cumulative input (attributed) |
|---|---|---|
| Glob | 16% | 9% |
| Grep | 41% | 51% |
| Read | 43% | 36% |

A result's attributed input is its size multiplied by the number of later requests in the session, since it stays in
the context.

- **Redundancy is rare.** There were no exact duplicate calls. Few files were read twice, and well under 1% of shown
  lines were shown more than once.
- **Broad Grep is the largest waste.**
  - About one Grep in five overflowed the output budget and was cut partway through its match list. Nearly all of
    these had no path or glob scope.
  - Their patterns were words from the question, not symbols.
  - A median of 28% of the lines in a cut result came from files that were later cited.
  - Cut results were about a third of all cumulative input.
- **Whole-file reads are common but small** (median about 90 lines). Most followed a Grep that had already given
  line numbers.
- **Symbol lookups are uncommon.** Only about 4% of Grep patterns were definition-shaped.
- **Calls are already batched**, at about 1.8 calls per model turn.

## What drives latency
A linear fit over the 333 requests (R² 0.94) gives:
- about 6.5 ms per output token;
- about 0.5 s per 1K *new* input tokens;
- about 1.2 s fixed per request.

Time splits into decoding 42%, prefill of new input 24% and per-request overhead 33%. With the server's
conversation cache, input already in the context costs little time. New tokens and extra requests are what cost
time: one extra request costs about the same as 2,400 new input tokens.

So **cumulative input is not latency**. A change that shrinks tool output but adds a turn can be slower. Results
report cumulative and newly processed input separately.

## Candidate tools, deferred or rejected for the current scope
These were judged against the tested workload: small and medium single-language repositories, and questions about
behaviour. They are deferred or rejected for that scope, not shown to be useless in general.

| candidate | finding | verdict |
|---|---|---|
| Outline (symbols of a file) | An oracle outline would cut Python whole-read characters by about half, about 10% of cumulative input. Each use adds a request to read the span afterwards, so latency likely gets worse. Python is easy (stdlib `ast`); other languages need parsing. | deferred; the only one with a measurable case |
| Definition | Definition-shaped searches are rare, and Grep for `def X` or `class X` covers them. | rejected |
| FindReferences | References in these questions are word searches; output would look like Grep's. | rejected |
| ReadMany | Calls are already batched. Few consecutive read-only turns could be merged. | rejected |
| Tree | Broad Globs are rare, and Glob is 9% of input. | rejected |
| Git diff / log | No question needed history. History is also a new data surface (removed secrets live on in it). | rejected for now |

Each added tool description also costs every request about 75–135 tokens.

The internal tools stay Read, Grep and Glob.

## E5: Grep overflow summary (rejected for the current scope)
Before E5, a Grep result over the output budget was cut partway through its match list. With E5, Grep instead
returns:
- the total number of matches and files;
- each file with its match count, most first, within 2,000 characters;
- a note that no lines were shown, and that a path, glob or narrower pattern helps.

Results that fit are unchanged.

Unchanged:
- tool names, schemas and descriptions, and the system prompt;
- the approved-root, secret-file and skipped-folder checks, and the regex engine and its timeouts;
- the 250-match stop: counts after it carry a `+` and keep the "incomplete" note;
- Read and Glob.

A summary shows no source line. So nothing in it enters the record of lines shown in full, and nothing in it can
be cited. Tests check:
- exact counts;
- `+` marking after an early stop;
- blocked files left out of the counts;
- the size bound;
- that a summary records nothing as seen and cannot be cited;
- that results which fit are unchanged;
- the timeout.

### Evaluation design
- **Arms:** production vs E5, otherwise identical (model, reasoning effort, 300 s, 25 calls, evaluation wording).
- **Development diagnostics:** the six slowest Grep-heavy questions from the traces above. These diagnose the
  mechanism; they are not the basis for acceptance.
- **Fresh requests:** eight new open requests in the style Claude Code delegates ("how does…, cite file and line
  numbers"), sent verbatim. Each has 2–3 required facts and required evidence, frozen before any run. Facts are
  graded blind to the arm; evidence coverage is automatic.
- **Acceptance (fresh requests):** E5 must match or beat production on facts and evidence. It must also:
  - accept no unseen or cut line;
  - cut cumulative input by at least 20%;
  - stay within +10% on median latency and on total requests;
  - add no timeouts or limit hits;
  - stay within +10% on response size.

  A one-case difference in correctness is inconclusive.

### Results (not accepted)
28 single-trial sessions in total. Every session finished, with no timeout or call-limit hit. The integrity audit
found no accepted citation that was not a whole line the tools had shown.

**Fresh requests (8 per arm), the acceptance set:**
- Facts were 19 of 22 with E5 against 20 of 22 in production, and 6 of 8 answers were complete in each arm.
- Evidence was complete in 8 of 8 against 7 of 8.
- Both differences rest on a single request, so neither is conclusive.
- Cumulative input rose 13%, against a required 20% cut.
- Median latency rose 14% and total requests 7%.
- Response size rose about 9%.

E5 failed the efficiency and latency criteria and was not merged.

**Why it failed.** Two effects need to be kept apart.
- **The direct ceiling was too low.** The direct saving is the overflowing Grep text that a summary removes,
  assuming the model otherwise behaves the same.
  - On realistic requests, those results carried only about 11% of production's cumulative input, so even a perfect
    summary could not save 20%.
  - On the Grep-heavy diagnostics the same ceiling was 26–40%.
  - The large share seen in the trace study came from claim-checking question sets, which search broad words. The
    delegated requests overflowed less often.
- **Indirect changes were unmeasurable here.** A summary also changes what the model does next: which files it reads,
  whether it searches again, how many turns it takes. Such changes can add to the direct saving or cancel it.
  - In the fresh requests that produced a summary, cumulative input came out about even with production.
  - In half the fresh requests no Grep overflowed in either arm, so both arms ran the same code. Even so, single runs
    differed by up to 1.5× in cumulative input and 1.3× in newly processed input.
  - One trial per request cannot separate a 10–20% effect, direct or indirect, from that variation.

**On the Grep-heavy diagnostics** (6 per arm; not the acceptance set):
- Every E5 session produced at least one summary.
- Cumulative input fell 28%, new input 27%, Grep output 59% and peak context 28%.
- Requests rose 4%, median latency was unchanged, and every answer was correct in both arms.

**What the model did after a summary:**
- After 11 summaries, the next step was a Read of the top-listed files 9 times, and a narrower Grep twice.
- Across all sessions that produced a summary, requests rose from 82 to 85.
- New input fell by 29K tokens. By the latency fit above, those tokens are worth more time than three extra requests.

Summaries did not regularly force an extra turn, but the sample is too small to put a bound on it.

**Conclusion.** E5 failed its predefined acceptance criteria for this workload, so Lemma's Grep stays as it is.
This does not show that E5 is harmful in general, or that summary-based search cannot work.
- On broad, Grep-heavy investigations, a counts-only summary cut the overflow cost without weakening evidence
  integrity.
- On the realistic delegated requests tested, the overflow cost was too small to measure with single trials.

## Lessons
1. **A tool optimization is only as good as the workload it is measured on.** The trace study suggested a large
   saving; realistic requests offered far less.
2. **Claim-checking produces more broad Grep searches than realistic delegated requests do.** About one Grep in five
   overflowed in the claim-checking sessions, against about one in thirteen in production on the fresh requests
   (eight requests: a direction, not a rate).
3. **Less tool output does not by itself mean a faster or smaller investigation.** Extra turns, longer reasoning and
   a different exploration path can absorb the saving. Measure the whole session, and report cumulative and newly
   processed input separately.
4. **Single trials vary a lot, even when both arms run the same code.** Read one-trial differences as noise unless
   they exceed that floor, and repeat the cases that decide a result.
5. **Check acceptance thresholds against the mechanism's realistic ceiling before the experiment starts.** Estimate
   the direct saving on the acceptance workload first. If it cannot reach the threshold, revise the experiment or
   don't run it.
6. **The evidence does not justify more internal tools for the tested workload.** The internal tools stay Read, Grep
   and Glob.
