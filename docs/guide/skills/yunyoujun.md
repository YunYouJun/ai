# 技术栈约定与默认执行准则

`yunyoujun` 记录 YunYouJun 在 JavaScript / TypeScript 项目中的核心技术栈偏好、工具链约定与结果导向的默认执行准则；所在仓库的 `AGENTS.md` / `CLAUDE.md` 与 linter 配置始终优先。

| 调用         | 触发               | 来源                                                                     |
| ------------ | ------------------ | ------------------------------------------------------------------------ |
| `/yunyoujun` | 手动或 AI 自动触发 | [独立 Skill](https://github.com/YunYouJun/ai/tree/main/skills/yunyoujun) |

## 安装

```bash
npx skills add YunYouJun/ai --skill=yunyoujun
```

## 涵盖内容

| 主题         | 要点                                                                                                                                                       |
| ------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 执行与验收   | 围绕任务目标、交付物与客观验收推进；默认持续执行、遇阻换路、独立判断与命令级验证                                                                           |
| 语言与代码   | 代码/注释/提交信息用英文、文档与面向用户文案用简体中文；严格 TypeScript（`import type`、具名导出、避免 `enum`）、Vue 3 `<script setup lang="ts">` + VueUse |
| Git 提交     | Conventional Commits，无关改动拆分提交                                                                                                                     |
| 工具链       | `pnpm`（workspace 与 catalogs）、`@antfu/eslint-config`（无需 Prettier）、Vite、VitePress、UnoCSS、Vitest、GitHub Actions、`gh` CLI                        |
| 常用命令索引 | 涵盖 `ai-coding` 插件与独立 Skills 的快捷入口                                                                                                              |

这是个人约定。用于其他团队时，可以复制后按自己的规范修改。

## 完整指令

::: details SKILL.md

<<< @/../skills/yunyoujun/SKILL.md

:::
