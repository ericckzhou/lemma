# Roadmap

Revised 2026-12-10: build a usable environment first, then evaluate the whole.

1. Global configuration cleanup: **done**
2. Preliminary Qwen feasibility evaluation: **done** (pilot, 38 of 38). Benchmark suite frozen; don't expand it for now.
3. Universal engineering capabilities: **done**. Global set is the code-reviewer agent, the verify and frontend-patterns
   skills, and /plan and /refactor-clean. The rest is in ~/.claude/library, adopted per project with adopt.ps1.
4. Project-specific configuration and adoption: **next**. Done so far: baccarat, baccarat-tracker-mobile, learn-languages (uncommitted).
5. Cloud and local environment separation
6. Minimal Lemma MCP: foundation built early in ~/Documents/Projects/lemma (81 tests, mocked model). Not yet run live.
7. Real-world integration and use
8. Evaluation of the integrated system. Prepared: hard_claims.py + hard.py (10 harder PAL claims, not run). Held out: Tailor.
9. Optimization from observed failures
