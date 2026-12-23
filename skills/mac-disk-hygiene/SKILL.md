---
name: mac-disk-hygiene
description: Audit and safely clean disk space on macOS developer machines using a targeted scanner and preview-bound execution plan. Use when the user asks about low disk space, storage full, clearing caches, Rust target/, SwiftPM .build/, pnpm store, Colima Docker + fstrim, Xcode DerivedData/DeviceSupport, or AI agent scratch/temp artifacts (Antigravity, Codex, Claude). Also use for Chinese requests containing 磁盘不够、空间不足、硬盘爆满、清理磁盘、排查大目录、清理缓存.
---

# macOS 磁盘体检与清理

面向 **AI Agent + Rust + SwiftPM + pnpm + Docker/Colima + Xcode** 开发机的定向磁盘排查与受控清理流程。

核心约束：**先只读体检 → 再生成绑定目标的 dry-run 计划 → 经用户确认后按计划执行，并分开汇报估算体积与真实 `df` 可用空间变化**。

## 脚本位置

脚本位于本 Skill 同级目录的 `scripts/disk_hygiene.py`（仅依赖 Python 3 标准库 + 可选外部 CLI 工具）。调用时**按本 Skill 实际安装目录解析绝对路径**，不要写死 `~/.agents/skills/...`（兼容插件缓存、APM 或项目级安装）。

## 标准三步流程

### 1. 只读定向体检

```bash
python3 <skill-dir>/scripts/disk_hygiene.py scan
```

可选参数：`--json`、`--repos-dir ~/repos`、`--min-mb 200`、`--scratch-days 7`。

### 2. 生成绑定预览计划（默认 dry-run）

```bash
PLAN_FILE=$(mktemp /tmp/mac-disk-plan.XXXXXX.json)

# 默认仅选中 safe 档
python3 <skill-dir>/scripts/disk_hygiene.py clean --plan-out "$PLAN_FILE"

# 若用户逐项明确勾选了 confirm 档 ID，显式传入 --include
python3 <skill-dir>/scripts/disk_hygiene.py clean \
  --include colima-unused-images \
  --include codex-temp \
  --plan-out "$PLAN_FILE"

# 仅执行用户点名的个别项，跳过默认 safe 档
python3 <skill-dir>/scripts/disk_hygiene.py clean \
  --no-safe \
  --include colima-build-cache \
  --plan-out "$PLAN_FILE"
```

预览模式不会删除任何文件，也不会调用外部清理命令；每个文件/目录目标会记录 `(realpath, allowed_root, dev, ino)` 指纹。未知 ID 或 `readonly` ID 会直接报错退出（exit code 2）。

### 3. 用户确认后执行绑定计划

```bash
python3 <skill-dir>/scripts/disk_hygiene.py clean --execute --plan "$PLAN_FILE"
```

执行阶段**不会重新扫描磁盘**，而是严格按计划文件逐项执行，并在删除前复核目标未变成符号链接、未越界出 `allowed_root`、且 `(dev, ino)` 未发生替换。若目标在预览后被替换，会拒绝删除并要求重新预览。

## 三档安全分级

| 分级       | 范围                                                                                                                                                                                                                                                                                       | 规则                                                   |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------ |
| `safe`     | 已核验 `Cargo.toml` 的 Rust `target/`、已核验 `Package.swift` 的 SwiftPM `.build/`、Antigravity 过期 `scratch/`（跳过当前会话）、Xcode `DerivedData` / `iOS DeviceSupport`、`pnpm` 缓存与 `store prune`、Gradle/npm/uv/Playwright/SwiftPM/Homebrew/updater 缓存、Colima Docker build cache | 预览默认选中，确认计划后通过 `--execute --plan` 执行   |
| `confirm`  | Colima 未使用镜像（仅执行 `docker image prune -a -f`，保留容器/网络/数据卷）、`Claude/vm_bundles`（fail-closed `lsof` 检查）、`~/.codex/{artifacts,experiments,visualizations}`（不含 `worktrees` / 会话 / SQLite）、`~/.conan`                                                            | 不支持批量档位，必须逐项通过 `--include <id>` 加入计划 |
| `readonly` | `pnpm store`（多版本目录提示）、iOS 模拟器设备与镜像、Android AVD/SDK、`~/.codex/worktrees` / `archived_sessions` / `thread_history_1.sqlite` / `~/Codex`、企业微信 / 微信 / QQ 容器、Chrome / LarkShell、Downloads、Trash                                                                 | 仅告警展示；脚本硬拒绝将其写入计划或执行清理           |

## 实战防坑要点

- **禁止全盘 `du`**：不要对 `~`、`~/Library` 或 `~/Library/pnpm/store` 直接跑全树 `du`（百万级 inode 极慢）。
- **Docker 上下文隔离 + `fstrim`**：操作 Colima 时会清除 `DOCKER_CONTEXT` 并显式使用 `docker -H unix://~/.colima/default/docker.sock`；prune 完成后自动执行 `colima ssh -- sudo fstrim -av`，否则宿主机稀疏盘不会释放空间。
- **APFS clone 虚高**：`pnpm store` 与 `node_modules` 共享数据块，真实释放空间一律以 `df -h /System/Volumes/Data` 的可用空间差值为准。
- **Fail-closed 活跃进程检查**：清理 `Claude/vm_bundles` 前执行 `lsof +D`；仅在明确返回 `rc=1` 且无输出/错误时允许删除，`lsof` 缺失、超时或异常一律跳过。
- **系统级与 App 专属维护**：iOS 模拟器建议用 `xcrun simctl`（或本机已安装的 Augma 等专用工具）管理；微信 / 企业微信 / QQ 容器应在各自 App 的「存储空间管理」内清理。
- **不要误删未验证目录**：不按裸目录名（如 `.cache`、`artifacts.local`、`build`）自动匹配删除；不碰 `codex/worktrees`、会话记录与 Antigravity `.md` artifacts。
