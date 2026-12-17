---
name: yunyoujun
description: "YunYouJun's project stack conventions, tooling preferences, and outcome-driven execution defaults for JavaScript/TypeScript projects. Use when working on YunYouJun's projects or setting up new repositories."
metadata:
  author: YunYouJun
  version: 0.3.0
---

YunYouJun's project conventions, tooling stack, and default execution rules. Repository-specific instructions (`AGENTS.md`, `CLAUDE.md`, linter/hook configs) always take precedence.

## Execution & Verification

- Frame work around the **goal, concrete deliverables, and objective acceptance criteria** rather than fixed step lists.
- Keep going when an approach hits an obstacle: pivot within task scope and stop only for explicit user instructions, security/approval boundaries, or real external dependencies.
- If a blocker affects only part of the task, finish the unblocked parts and report exactly what remains and why; never silently substitute a different result.
- Evaluate pushback on the merits: defend evidence-backed reasoning, investigate when unsure, and name and fix the exact mistake if wrong.
- Verify deliverables before finishing using the smallest relevant objective checks (`pnpm lint`, `pnpm typecheck`, `pnpm test`, or runtime/UI verification) and report exact commands and outcomes. On long runs, send brief updates roughly every 60 seconds at natural breaks.

## Stack & Language Conventions

- **Languages**: English for code, comments, and commit messages; Simplified Chinese for docs and user-facing copy unless the repo specifies otherwise.
- **TypeScript**: strict TypeScript; prefer `as const` objects or union types over `enum`; use `import type` for type-only imports; prefer named exports over `export default`.
- **Vue**: Vue 3 Composition API with `<script setup lang="ts">`, compiler macros (`defineProps`, `defineEmits`, `defineModel`), and VueUse where helpful.
- **Git**: Conventional Commits (`<type>(<scope>): <subject>`), respecting repo hooks; split unrelated changes into separate commits.

## Tooling Defaults

- **Package manager**: `pnpm` directly (not `ni`/`nr`); pnpm workspace and catalogs for monorepos.
- **Linting & formatting**: `@antfu/eslint-config` (no Prettier); run `pnpm lint --fix` after edits.
- **Web & docs**: Vite, VitePress, UnoCSS, Vitest.
- **GitHub / CI**: GitHub Actions and `gh` CLI.

## References

| Topic                 | Command                             |
| --------------------- | ----------------------------------- |
| Triage issues         | `/ai-coding:triage-issues`          |
| Fix issues            | `/ai-coding:fix-issue`              |
| PR automation         | `/ai-coding:pr-cycle`               |
| Review staged         | `/ai-coding:review-staged`          |
| Codex plan & review   | `/ai-coding:codex-review`           |
| Copilot review reply  | `/ai-coding:address-copilot-review` |
| Copilot review loop   | `/ai-coding:copilot-review-loop`    |
| Simplify documents    | `/simplify-documents`               |
| TestFlight release    | `/ios-testflight`                   |
| Wrap up a task        | `/wrap-up`                          |
| Clean merged branches | `/git-branch-cleanup`               |
