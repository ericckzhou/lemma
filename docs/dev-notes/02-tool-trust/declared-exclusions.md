# Declared exclusions and Git metadata

Status: experimental (2026-12-23). Offline tests only; no inference run has measured the effect.

**Observation.** In two consecutive live runs of one bounded question, the model answered with valid citations, then
listed in `coverage_gaps` the search notice about policy exclusions and work the question had not asked for. Any gap
makes a run `incomplete`, so both were discarded. Before them, no recorded `done` run had listed a gap.

**Causes.** The prompt asks for "unchecked aspects" and offers no way to say that the caller left something out. Glob
and Grep also reported `INCOMPLETE` in every Git repository, because `.git` counted as a policy exclusion.

**Change.**
- The caller may declare exclusions. A model note counts as out of scope only when it names a declared number;
  otherwise it is a coverage gap. Undeclared gaps still make the run `incomplete`.
- `.git` is still never read. It is stated in the tool descriptions and counted only when a pattern names it. Other
  denied names and skipped folders still count.

**Limits.** Code checks the number, not whether the note belongs under it. The question prompt is unchanged when nothing
is declared, but the Glob and Grep descriptions gained two words, so compare against the previous measurement
before relying on earlier results.
