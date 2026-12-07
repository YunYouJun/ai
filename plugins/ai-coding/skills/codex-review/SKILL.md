---
name: codex-review
description: Review an implementation plan before coding or review Git changes with Codex. Also use for a requested Plan → Implement → Codex Review loop.
argument-hint: "[plan [file] | code [--uncommitted | --base <branch> | --commit <sha>]] [--fix] [--model <model>]"
allowed-tools: Bash(bash *codex-review.sh *), Bash(mktemp *), Bash(git*), Bash(pnpm*), Read, Grep, Glob, Edit, Write
---

Resolve `scripts/codex-review.sh` relative to this skill's installed directory. Use its `--help` for supported arguments and defaults. Keep the current repository as the working directory.

1. **Choose the target.** For a plan in the conversation, pass the text to the helper with `plan -`. For a plan file, use `plan <file>`. For code, check the requested Git scope and use `code` with the requested selector. The default is the working tree, including staged, unstaged, and untracked files. Report an empty scope before spending a review run. Use `custom <prompt>` when review needs additional focus outside the native selector.
2. **Run the review.** Set `CODEX_REVIEW_OUT` to a file in a private temporary directory for this review. Set `CODEX_REVIEW_MODEL` only when the user explicitly overrides the model. Pass arguments separately. Read the output after the helper succeeds.
3. **Assess each finding.** Verify the review against the source and user intent. Classify valid correctness, safety, concurrency, or contract defects as `MUST_FIX`. Use `SHOULD_FIX` for actionable tests or maintainability gaps, `NIT` for optional polish, and `SKIP` with a reason for invalid, out-of-scope, or overengineered suggestions.
4. **Apply authorized fixes.** With `--fix` or an explicit request to fix findings, address valid `MUST_FIX` and `SHOULD_FIX` items yourself. Run available fast checks before the first code review and rerun affected checks after edits. For a plan, incorporate findings before implementation. For code, run at most two reviews in total and stop early when a review finds no `MUST_FIX`.
5. **Report the outcome.** Give the actual model when reported, target and rounds, findings with severity and location, fixes or skip reasons, check outcomes, and remaining blockers. For a plan, report whether it is ready for implementation or needs revision.
