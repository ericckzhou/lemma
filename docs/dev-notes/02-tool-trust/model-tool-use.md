# Qwen4-35B-A3B with Read, Grep and Glob

Observations from about 40 evaluated single-claim investigations. Small samples.

## Evidence
- **Copying is the main evidence defect.** About 2% of citations had a quote that did not match the file. The usual
  cause was a run of double quotes (`"""`) lost when the line was copied into a JSON string. Location and verdict were
  right. Lemma's quote check caught every case.
- Every cited line had been shown to the model by Read or Grep earlier in the same investigation. Almost all cited
  the exact line; a few were one line off.

## Searching
- The model starts broad (Glob, or Grep on a word from the question), then narrows by path. It makes 1–2 calls per
  turn and recovers from empty results by changing the pattern.
- When the question contains the project's own name, the model often greps for it. The result is large and gets cut.
  Its wording, not the tools, triggers this. Not addressed yet.
- Some results were cut at Lemma's output limit. About half were followed up with a paged read or a narrower search.
  The rest caused no wrong answers in these samples.
- No exact duplicate tool calls were seen.

## Answers
- No wrong verdicts and no false claims of absence in the development set so far.
- When the repository could not settle a claim, the model said so every time. The `insufficient` status, not the
  first word of the answer, is the signal.

## Time
- Inference is about 97% of an investigation's time; tool execution is negligible.
- Lemma's estimate of context size (characters ÷ 3) is within about ±9% of the server's token count.

## Abstention and how a question is worded
- When the repository cannot settle a claim about the current state of an installation (the owner's settings,
  what has happened on their machine, what an outside service holds), the model sometimes answers from the
  mechanism instead. It reads a default as the current value, or "the code would store it here" as "it is stored".
- An evaluation that told the model to begin with "true or false" made this worse. Allowing "unknown" as well
  raised correct abstention on new questions from 4 of 6 to 6 of 6, with no abstentions on answerable questions and
  no loss of evidence quality. Single trial; same repository.
- Adding guidance on implemented behaviour versus actual state also worked, but sometimes produced "unknown" while
  leaving the status as answered, which would mislead a caller who reads the status.
- The binary instruction existed only in the evaluation harness. Lemma's own prompt already offers an
  "insufficient" status, and no real delegation request so far has been phrased as true or false. So production was
  not changed.
