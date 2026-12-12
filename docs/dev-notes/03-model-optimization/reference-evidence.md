# Reference-based evidence (experimental)

Status: **range-based references were rejected.** They failed held-out validation and made the caller's response
larger (below). Their code is kept on branch `e3-reference-evidence` for reproducibility. The successor,
single-line references, is implemented on branch `e3c-line-references` and is being evaluated.

## Problem
The model cited the right lines but sometimes mis-copied them (see
[model-tool-use](../02-tool-trust/model-tool-use.md)). Copying quotes also costs output tokens in the final turn.

## Mechanism
- The model cites `{"file", "start", "end"}` with no quote.
- Lemma records each line its tools delivered **in full**, with a hash of the file at that moment.
  - Lines omitted because a result was cut, and lines too long to show, are not recorded.
  - Grep records only the matching lines it returned.
- A citation is valid only if:
  - every line in its range was shown to the model,
  - the file has not changed since then,
  - the path passes the same checks as Read,
  - the range is within the size cap.
- The quote is reconstructed from what the model was shown. Lemma never reads new lines to make a citation valid, and
  never repairs one.
- No new MCP tools, internal tools or file access. Older citations that use `line` are still accepted.

## What it changes
- Copy errors become impossible.
- References to lines the model never saw, and stale references, become detectable.
- Lost: the quote's cross-check of content against line number. A wrong line inside a region the model saw gives a
  real but irrelevant quote, so whether evidence supports the answer is still checked by hand in evaluation.

## First evaluation (development set, one trial, high effort)
- Verdicts: all correct. The copy failure seen before disappeared.
- Median latency −27%, output −28%, final-turn output −39%.
- Score fell, because the range cap (10 lines, chosen without data) rejected valid citations of whole functions of
  11–23 lines. On the same answers, a cap of 20 lines or more would have accepted them.
- References that included lines the model had never been shown were rejected correctly, at every cap.

## Why a range cap exists
- **Quality.** Without a cap, a single reference to a whole file is "observed" after one full Read, and Lemma's
  check would say nothing about which lines support the answer. A cap keeps a reference specific enough for a reviewer
  to check.
- **Cost to the caller.** Lemma returns the quote text to the caller. Large ranges would move the repository into the
  caller's context, which is what delegation is meant to avoid.
- **It is a limit, not a measure of quality.** Within the cap, irrelevant padding is still possible and is checked by
  hand in evaluation.

## Negative result: a 10-line cap
The first version capped each reference at 10 lines, a number chosen without data. The model's reasoning and verdicts
were right, but the cap rejected its citations of whole functions and branches (11–23 lines). This lowered the
measured score for reasons unrelated to the model. Lesson: a harness constraint can make correct model behaviour look
like a failure. Constraints that decide validity should come from measured behaviour, and an evaluation should report
*why* evidence was rejected, not only whether it was.

## Current candidate: 25 lines
25 lines covers every range the model produced in the first evaluation (the longest was 23). It is an experimental candidate,
not an established optimum, and it was chosen after seeing development results, so it needs held-out validation.
A per-answer evidence budget (total lines or characters across all references) may suit the caller-cost concern
better than a per-reference cap. It is not implemented; consider it only if measurement shows a need.

## Second evaluation: 25-line cap (development set, one trial, high effort)
Only the cap and its instruction changed.
- All claims succeeded, with every verdict and abstention right, in a fresh run, not a regrading of earlier answers.
- Every reference over 15 lines was a whole relevant function, class or handler. None was padding.
- References to lines the model had not been shown were still rejected, and none was accepted.
- Against quoted evidence, median latency was −45%, output −36% and final-turn output −37%. The difference in latency
  from the first evaluation is run-to-run variation, since only the cap changed.
- References were somewhat wider than under the 10-line cap: mean 9 vs 7.5 lines. There were fewer references, so total quoted lines
  rose only about 8%. One reference used the full 25 lines. Whether stating the cap encourages wider ranges is untested.

## Held-out validation: failed
Question-level held-out validation, on new questions about the same repository, not a different repository. Production
and the 25-line candidate ran once each, with acceptance criteria fixed beforehand.
- The candidate succeeded on two thirds of the questions; production succeeded on all of them.
  - One citation was over the 25-line cap. That is the same failure as before, at a higher cap.
  - One range crossed a line that had been shown cut, because it was too long to display. It was rejected correctly,
    since a cut line is not evidence. Production had cited the lines around it one at a time.
  - One question the repository cannot settle got a definite answer, where production abstained. With one trial,
    this cannot be attributed to the evidence format.
- Unseen, cut and stale lines were never accepted.

## The trade-off: local output against the caller's context
Lemma exists to save the caller's context. Measured on the MCP response as the caller receives it:
- Ranges cut the model's final-turn output by about a third.
- They returned about 4.5 times as many quoted lines.
- That made the whole response about 45% larger (character counts, and a tokenizer proxy).
- Production's single-line citations already gave full evidence coverage, so the wider ranges added context without
  improving measured support.

Lessons:
- Measure what the caller receives, not only what the local model generates.
- Per-line citations are the right granularity for this model. The copy defect is better fixed by removing the quote
  than by changing what is cited.

## What range references got right, and what they got wrong
Kept:
- Removing the quote from the model's output eliminates copy errors by construction.
- Lemma can record what the model was actually shown, and refuse lines that were never shown, shown cut, or changed
  since. These checks held in every run.
- The model adopted a new evidence format without schema failures.

Rejected:
- Ranges need a size cap, and every cap tried rejected some legitimate evidence.
- Ranges cross lines that were cut or never shown.
- Ranges multiply the text returned to the caller.

## Lesson
Optimize the complete delegation pipeline: local inference, evidence quality, caller-side context consumption and
verification costs. Local token savings alone do not establish an improvement.

## Single-line references (adopted)
The model cites a file and a line, as production does, and no longer writes the quote. Lemma fills in the line's text
from what it showed the model. The response format is unchanged. The observation, truncation, staleness and path
checks are kept. Ranges, the cap and range handling are removed, so the evidence check is smaller than production's.

Evaluation, one trial each, criteria fixed beforehand:
- **Regression screen** (development questions that had failed before): every earlier copy and range failure
  recovered; abstentions held. Every accepted line was independently confirmed in the recorded tool output. The
  response was 4% larger than production's on the same questions.
- **New questions** (same repository): same verdicts as production on every question, and the same evidence
  sufficiency. No rejected or irrelevant references. A response about 5% larger, inside the 10% budget. No
  increase in citations beyond the warning level. Production mis-copied one quote; single-line references cannot.
- **Both production and single-line references failed both abstention questions.** These questions asked about the
  current state of the owner's installation, which the repository cannot show, and both arms described the mechanism
  as though it settled the state. Because abstention was an acceptance requirement, the candidate is not accepted as
  specified, even though the failure is shared with production and is not caused by the evidence format.

Takeaways:
- Removing the quote while keeping single-line granularity gives production's correctness and response size without
  copy errors. Local output savings were modest and varied between runs.
- Abstention on "current state" questions is a weakness of the model under the present question wording, and is
  more pressing than evidence representation. It needs its own experiment.

## Decision: adopted
Single-line references are adopted as an explicit engineering decision, **not** because they passed their
acceptance criteria. They failed one of those criteria (abstention), exactly as production did. The reasons:
- quotes are retrieved deterministically from what the model was shown;
- the evidence check is simpler than before;
- quote-copy errors are eliminated;
- no regression was observed on the new questions measured.

No statistical equivalence is claimed, since the samples are single trials. The range-based variants stay on their
branch, rejected.
