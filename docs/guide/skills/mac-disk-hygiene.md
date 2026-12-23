# macOS 磁盘体检与清理 Skill

`mac-disk-hygiene` 面向 macOS 开发机，提供定向磁盘审计与**预览绑定**的三档安全清理流程，重点覆盖 AI Agent（Antigravity / Codex / Claude）、Rust `target/`、SwiftPM `.build/`、pnpm、Colima Docker（含 `fstrim`）与 Xcode 缓存。

| 调用                | 触发               | 来源                                                                            |
| ------------------- | ------------------ | ------------------------------------------------------------------------------- |
| `/mac-disk-hygiene` | 手动或 AI 自动触发 | [独立 Skill](https://github.com/YunYouJun/ai/tree/main/skills/mac-disk-hygiene) |

## 安装与使用

按你的 Agent 选择**一种**安装方式即可，避免重复安装多份：

```bash
# Claude Code 插件（独立条目）
claude plugin marketplace add YunYouJun/ai
claude plugin install mac-disk-hygiene@yunyoujun

# APM（跨 Agent 全局托管，可配合 workstation chezmoi 锁文件）
apm install --global YunYouJun/ai/skills/mac-disk-hygiene

# skills.sh 独立安装
npx skills add YunYouJun/ai --skill=mac-disk-hygiene
```

使用方式：

```text
磁盘快满了，帮我用 mac-disk-hygiene 先只读排查一下，再给出可清理计划。
```

## 安全设计

- **严格白名单**：Rust `target/` 必须同时满足 `Cargo.toml` 与构建标记，SwiftPM `.build/` 必须存在 `Package.swift`；不按裸目录名（`.cache`、`build`、`artifacts.local`）自动删除，不碰 `codex/worktrees`、会话记录与 Antigravity `.md` artifacts。
- **预览与执行强绑定**：`clean --plan-out` 记录目标 `(realpath, allowed_root, dev, ino)` 指纹；`--execute --plan` 不重新扫描，若目标被替换或变成符号链接会拒绝删除。
- **Fail-closed 与上下文隔离**：`Claude/vm_bundles` 仅在 `lsof +D` 明确返回无活跃句柄（`rc=1` 且无输出/错误）时允许删除；Colima 清理会清除 `DOCKER_CONTEXT` 并显式使用 `docker -H`，镜像清理仅执行 `image prune -a -f` 并自动追加 `fstrim`。
- **真实空间口径**：执行完成后分开汇报扫描估算值与 `df -h /System/Volumes/Data` 的实际可用空间差值。
- **边界说明**：iOS 模拟器建议通过 `xcrun simctl` 或本机已安装的 Augma 等工具管理；微信 / 企业微信 / QQ 容器仅做只读告警，请在 App 内清理。

## 完整指令

::: details SKILL.md

<<< @/../skills/mac-disk-hygiene/SKILL.md

:::
