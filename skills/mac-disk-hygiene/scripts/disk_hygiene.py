#!/usr/bin/env python3
"""Targeted macOS disk hygiene scanner and preview-bound tiered cleaner.

Designed for AI-agent + Rust + pnpm + Docker/Colima + Xcode developer machines.
Uses only the Python standard library and optional external CLI tools.
Never runs blind full-tree `du` over `~`, `~/Library`, or `~/Library/pnpm/store`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

PLAN_SCHEMA = "mac-disk-hygiene.plan.v1"
DATA_VOLUME = "/System/Volumes/Data"
PRUNE_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    ".next",
    ".nuxt",
    ".turbo",
    ".output",
}
SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGTPE]?i?B|B)?\s*$", re.IGNORECASE)
UNIT_SCALE = {
    "b": 1,
    "kb": 1000,
    "mb": 1000**2,
    "gb": 1000**3,
    "tb": 1000**4,
    "pb": 1000**5,
    "eb": 1000**6,
    "kib": 1024,
    "mib": 1024**2,
    "gib": 1024**3,
    "tib": 1024**4,
    "pib": 1024**5,
    "eib": 1024**6,
}
ALLOWED_EXECUTE_KINDS = {"rm", "cmd", "colima_build", "colima_images", "claude_vm"}


@dataclass
class TargetFingerprint:
    path: str
    realpath: str
    allowed_root: str
    dev: int
    ino: int
    is_dir: bool


@dataclass
class DiskItem:
    id: str
    tier: str  # "safe" | "confirm" | "readonly"
    label: str
    size_bytes: int | None
    path: str = ""
    note: str = ""
    kind: str = "rm"  # "rm" | "cmd" | "colima_build" | "colima_images" | "claude_vm" | "readonly"
    targets: list[str] = field(default_factory=list)
    allowed_roots: list[str] = field(default_factory=list)
    cmd: list[str] = field(default_factory=list)
    size_status: str = "ok"  # "ok" | "tool" | "timeout" | "missing" | "error"


def human_bytes(value: int | None, status: str = "ok") -> str:
    if status == "timeout":
        return "(slow)"
    if status == "tool":
        return "(tool)"
    if value is None:
        return "-"
    size = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TiB"


def parse_size_str(raw: str) -> int | None:
    if not raw:
        return None
    token = raw.split("(")[0].strip()
    match = SIZE_RE.match(token)
    if not match:
        return None
    num = float(match.group(1))
    unit = (match.group(2) or "b").lower()
    scale = UNIT_SCALE.get(unit)
    if scale is None:
        return None
    return int(num * scale)


def run_cmd(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            cmd,
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def df_stats(mount: str = DATA_VOLUME) -> dict[str, object]:
    proc = run_cmd(["df", "-k", mount], timeout=10)
    if not proc or proc.returncode != 0:
        return {"mount": mount, "error": "df failed"}
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        return {"mount": mount, "error": "unexpected df output"}
    parts = lines[1].split()
    total_kb = int(parts[1])
    used_kb = int(parts[2])
    avail_kb = int(parts[3])
    capacity = parts[4]
    return {
        "mount": mount,
        "total_bytes": total_kb * 1024,
        "used_bytes": used_kb * 1024,
        "avail_bytes": avail_kb * 1024,
        "capacity": capacity,
    }


def list_apfs_snapshots() -> list[str]:
    proc = run_cmd(["tmutil", "listlocalsnapshots", "/"], timeout=10)
    if not proc or proc.returncode != 0:
        return []
    return [line.strip() for line in proc.stdout.splitlines() if "com.apple." in line]


def measure_path(path: Path, *, timeout: int = 12) -> tuple[int | None, str]:
    if not path.exists() or path.is_symlink():
        return None, "missing"
    if path.is_file():
        try:
            return path.lstat().st_size, "ok"
        except OSError:
            return None, "error"
    proc = run_cmd(["du", "-sk", str(path)], timeout=timeout)
    if proc is None:
        return None, "timeout"
    if proc.returncode != 0 and not proc.stdout.strip():
        return None, "error"
    first = proc.stdout.splitlines()[0].split() if proc.stdout.strip() else []
    if not first or not first[0].isdigit():
        return None, "error"
    return int(first[0]) * 1024, "ok"


def get_dir_latest_mtime(path: Path) -> float:
    latest = 0.0
    try:
        latest = max(latest, path.lstat().st_mtime)
        with os.scandir(path) as it:
            for i, entry in enumerate(it):
                if i >= 200:
                    break
                try:
                    latest = max(latest, entry.stat(follow_symlinks=False).st_mtime)
                except OSError:
                    continue
    except OSError:
        pass
    return latest


def is_contained_in(child_real: str, root_real: str) -> bool:
    try:
        return os.path.commonpath([root_real, child_real]) == root_real and child_real != root_real
    except ValueError:
        return False


def check_inactive_path(path: Path, *, timeout: int = 15) -> tuple[bool, str]:
    """Fail-closed check: only returns True when lsof explicitly confirms no open handles."""
    if not path.exists():
        return False, f"path missing: {path}"
    try:
        proc = subprocess.run(
            ["lsof", "+D", str(path)],
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return False, "lsof not found (fail-closed)"
    except subprocess.TimeoutExpired:
        return False, "lsof timed out (fail-closed)"
    except OSError as exc:
        return False, f"lsof failed: {exc} (fail-closed)"

    if proc.returncode == 0:
        sample = proc.stdout.strip().splitlines()[:3]
        detail = "; ".join(sample) if sample else "open handles detected"
        return False, f"active handles: {detail}"
    if proc.returncode == 1 and not proc.stdout.strip() and not proc.stderr.strip():
        return True, "inactive"
    stderr_line = proc.stderr.strip().splitlines()[0] if proc.stderr.strip() else ""
    return False, f"inconclusive lsof result (rc={proc.returncode}): {stderr_line or 'unexpected output'} (fail-closed)"


def colima_socket() -> Path:
    return Path.home() / ".colima" / "default" / "docker.sock"


def docker_env(sock: Path | None = None) -> dict[str, str]:
    socket_path = sock or colima_socket()
    env = os.environ.copy()
    env.pop("DOCKER_CONTEXT", None)
    env["DOCKER_HOST"] = f"unix://{socket_path}"
    return env


def docker_cmd(args: list[str], sock: Path | None = None) -> list[str]:
    socket_path = sock or colima_socket()
    return ["docker", "-H", f"unix://{socket_path}", *args]


def scan_repos(repos_dir: Path, min_bytes: int) -> list[DiskItem]:
    items: list[DiskItem] = []
    if not repos_dir.is_dir() or repos_dir.is_symlink():
        return items

    repos_real = os.path.realpath(repos_dir)
    root_depth = len(repos_dir.parts)

    for current, dirnames, _filenames in os.walk(repos_dir, topdown=True, followlinks=False):
        cur_path = Path(current)
        depth = len(cur_path.parts) - root_depth

        keep: list[str] = []
        for name in dirnames:
            if name in PRUNE_DIRS:
                continue
            child = cur_path / name
            if child.is_symlink():
                continue

            if name == "target":
                has_cargo = (cur_path / "Cargo.toml").is_file()
                has_marker = any((child / m).exists() for m in ("CACHEDIR.TAG", "debug", "release"))
                if has_cargo and has_marker:
                    child_real = os.path.realpath(child)
                    if is_contained_in(child_real, repos_real):
                        size, status = measure_path(child, timeout=15)
                        if status == "ok" and size is not None and size >= min_bytes:
                            rel_child = str(child.relative_to(repos_dir))
                            items.append(
                                DiskItem(
                                    id=f"rust-target:{rel_child}",
                                    tier="safe",
                                    label="Rust target/",
                                    size_bytes=size,
                                    path=str(child),
                                    note="Cargo.toml + target marker verified",
                                    kind="rm",
                                    targets=[str(child)],
                                    allowed_roots=[repos_real],
                                    size_status=status,
                                )
                            )
                continue

            if name == ".build":
                has_swift_pkg = (cur_path / "Package.swift").is_file()
                if has_swift_pkg:
                    child_real = os.path.realpath(child)
                    if is_contained_in(child_real, repos_real):
                        size, status = measure_path(child, timeout=10)
                        if status == "ok" and size is not None and size >= min_bytes:
                            rel_child = str(child.relative_to(repos_dir))
                            items.append(
                                DiskItem(
                                    id=f"swift-build:{rel_child}",
                                    tier="safe",
                                    label="SwiftPM .build/",
                                    size_bytes=size,
                                    path=str(child),
                                    note="Package.swift + .build verified",
                                    kind="rm",
                                    targets=[str(child)],
                                    allowed_roots=[repos_real],
                                    size_status=status,
                                )
                            )
                continue

            if depth < 5:
                keep.append(name)

        dirnames[:] = keep

    return items


def scan_antigravity_scratch(min_bytes: int, scratch_days: int) -> list[DiskItem]:
    items: list[DiskItem] = []
    brain_dir = Path.home() / ".gemini" / "antigravity" / "brain"
    if not brain_dir.is_dir() or brain_dir.is_symlink():
        return items

    brain_real = os.path.realpath(brain_dir)
    current_id = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    cutoff = time.time() - (scratch_days * 86400)

    try:
        entries = list(brain_dir.iterdir())
    except OSError:
        return items

    for conv_dir in entries:
        if not conv_dir.is_dir() or conv_dir.is_symlink():
            continue
        if current_id and conv_dir.name == current_id:
            continue
        scratch = conv_dir / "scratch"
        if not scratch.is_dir() or scratch.is_symlink():
            continue
        scratch_real = os.path.realpath(scratch)
        if not is_contained_in(scratch_real, brain_real):
            continue
        mtime = get_dir_latest_mtime(scratch)
        if mtime > cutoff:
            continue
        size, status = measure_path(scratch, timeout=10)
        if status == "ok" and size is not None and size >= min_bytes:
            age_days = int((time.time() - mtime) / 86400)
            short_id = conv_dir.name[:8]
            items.append(
                DiskItem(
                    id=f"agy-scratch:{short_id}",
                    tier="safe",
                    label="Antigravity scratch/",
                    size_bytes=size,
                    path=str(scratch),
                    note=f"Old scratch ({age_days}d old); artifacts/logs untouched",
                    kind="rm",
                    targets=[str(scratch)],
                    allowed_roots=[brain_real],
                    size_status=status,
                )
            )
    return items


def scan_caches(min_bytes: int) -> list[DiskItem]:
    home = Path.home()
    items: list[DiskItem] = []

    def add_rm(
        item_id: str,
        label: str,
        paths: list[Path],
        allowed_root: Path,
        note: str,
        tier: str = "safe",
    ) -> None:
        root_real = os.path.realpath(allowed_root)
        existing = [
            p
            for p in paths
            if p.exists() and not p.is_symlink() and is_contained_in(os.path.realpath(p), root_real)
        ]
        if not existing:
            return
        total = 0
        any_ok = False
        any_timeout = False
        for p in existing:
            size, status = measure_path(p, timeout=12)
            if status == "ok" and size is not None:
                total += size
                any_ok = True
            elif status == "timeout":
                any_timeout = True
        if any_ok and total >= min_bytes:
            items.append(
                DiskItem(
                    id=item_id,
                    tier=tier,
                    label=label,
                    size_bytes=total,
                    path=", ".join(str(p) for p in existing),
                    note=note,
                    kind="rm",
                    targets=[str(p) for p in existing],
                    allowed_roots=[root_real for _ in existing],
                    size_status="ok",
                )
            )
        elif any_timeout:
            items.append(
                DiskItem(
                    id=item_id,
                    tier=tier,
                    label=label,
                    size_bytes=None,
                    path=", ".join(str(p) for p in existing),
                    note=note,
                    kind="rm",
                    targets=[str(p) for p in existing],
                    allowed_roots=[root_real for _ in existing],
                    size_status="timeout",
                )
            )

    def add_cmd(item_id: str, label: str, paths: list[Path], cmd: list[str], note: str) -> None:
        existing = [p for p in paths if p.exists() and not p.is_symlink()]
        if not existing:
            return
        total = 0
        any_ok = False
        for p in existing:
            size, status = measure_path(p, timeout=10)
            if status == "ok" and size is not None:
                total += size
                any_ok = True
        if not any_ok or total < min_bytes:
            return
        items.append(
            DiskItem(
                id=item_id,
                tier="safe",
                label=label,
                size_bytes=total,
                path=", ".join(str(p) for p in existing),
                note=note,
                kind="cmd",
                cmd=cmd,
                targets=[],
                allowed_roots=[],
                size_status="ok",
            )
        )

    add_rm(
        "xcode-derived-data",
        "Xcode DerivedData",
        [home / "Library/Developer/Xcode/DerivedData"],
        home / "Library/Developer/Xcode",
        "Rebuilt automatically by Xcode",
    )
    add_rm(
        "xcode-device-support",
        "Xcode iOS DeviceSupport",
        [home / "Library/Developer/Xcode/iOS DeviceSupport"],
        home / "Library/Developer/Xcode",
        "Re-fetched when connecting iOS device",
    )
    add_rm(
        "pnpm-cache",
        "pnpm metadata cache",
        [home / "Library/Caches/pnpm"],
        home / "Library/Caches",
        "Safe to clear; store untouched",
    )
    add_rm(
        "gradle-caches",
        "Gradle caches/daemons/dists",
        [home / ".gradle/caches", home / ".gradle/daemon", home / ".gradle/wrapper/dists"],
        home / ".gradle",
        "Re-downloaded on next Gradle build",
    )
    add_cmd(
        "npm-cache",
        "npm cache",
        [home / ".npm/_cacache", home / ".npm/_npx"],
        ["npm", "cache", "clean", "--force"],
        "Tool-native npm cache clean",
    )
    add_cmd(
        "uv-cache",
        "uv Python cache",
        [home / ".cache/uv"],
        ["uv", "cache", "clean"],
        "Tool-native uv cache clean",
    )
    add_rm(
        "playwright-cache",
        "Playwright browsers cache",
        [home / "Library/Caches/ms-playwright"],
        home / "Library/Caches",
        "Reinstalled via playwright install",
    )
    add_rm(
        "codex-runtimes-cache",
        "Codex runtimes cache",
        [home / ".cache/codex-runtimes"],
        home / ".cache",
        "Cached runtime binaries",
    )
    add_rm(
        "swiftpm-cache",
        "SwiftPM cache",
        [home / "Library/Caches/org.swift.swiftpm"],
        home / "Library/Caches",
        "Re-fetched on next Swift build",
    )

    caches_dir = home / "Library/Caches"
    if caches_dir.is_dir() and not caches_dir.is_symlink():
        try:
            updater_dirs = [
                p
                for p in caches_dir.iterdir()
                if p.is_dir()
                and not p.is_symlink()
                and (p.name.endswith("-updater") or p.name.endswith(".ShipIt"))
            ]
        except OSError:
            updater_dirs = []
        add_rm(
            "app-updater-caches",
            "App updater / ShipIt caches",
            updater_dirs,
            caches_dir,
            "Stale downloaded app updates",
        )

    brew_proc = run_cmd(["brew", "--cache"], timeout=5)
    if brew_proc and brew_proc.returncode == 0:
        brew_cache_raw = brew_proc.stdout.strip()
        if brew_cache_raw:
            brew_cache = Path(brew_cache_raw)
            if brew_cache.exists():
                add_cmd(
                    "brew-cache",
                    "Homebrew cache",
                    [brew_cache],
                    ["brew", "cleanup", "--prune=all", "-s"],
                    "Tool-native brew cleanup",
                )

    pnpm_store = run_cmd(["pnpm", "store", "path"], timeout=5)
    if pnpm_store and pnpm_store.returncode == 0:
        store_path = pnpm_store.stdout.strip()
        items.append(
            DiskItem(
                id="pnpm-store-prune",
                tier="safe",
                label="pnpm store prune",
                size_bytes=None,
                path=store_path,
                note="Prunes unreferenced packages (skips slow du)",
                kind="cmd",
                cmd=["pnpm", "store", "prune"],
                size_status="tool",
            )
        )

    return items


def scan_colima() -> list[DiskItem]:
    items: list[DiskItem] = []
    sock = colima_socket()
    disk_path = Path.home() / ".colima" / "_lima" / "_disks" / "colima"
    host_size, host_status = measure_path(disk_path, timeout=5)

    if not sock.exists():
        if disk_path.exists():
            items.append(
                DiskItem(
                    id="colima-disk",
                    tier="readonly",
                    label="Colima VM disk (stopped)",
                    size_bytes=host_size,
                    path=str(disk_path),
                    note="Start colima to inspect/prune Docker cache",
                    kind="readonly",
                    size_status=host_status,
                )
            )
        return items

    proc = run_cmd(
        docker_cmd(["system", "df", "--format", "{{json .}}"], sock),
        env=docker_env(sock),
        timeout=15,
    )
    if not proc or proc.returncode != 0:
        return items

    build_reclaim: int | None = None
    images_reclaim: int | None = None
    images_total: int | None = None
    images_count = ""

    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = row.get("Type", "")
        if kind == "Build Cache":
            build_reclaim = parse_size_str(str(row.get("Reclaimable", "")))
        elif kind == "Images":
            images_total = parse_size_str(str(row.get("Size", "")))
            images_reclaim = parse_size_str(str(row.get("Reclaimable", "")))
            images_count = str(row.get("TotalCount", ""))

    host_note = f"Host disk: {human_bytes(host_size, host_status)}" if host_size else ""
    if build_reclaim and build_reclaim > 0:
        items.append(
            DiskItem(
                id="colima-build-cache",
                tier="safe",
                label="Colima Docker build cache",
                size_bytes=build_reclaim,
                path=str(sock),
                note=f"Runs builder prune + fstrim. {host_note}".strip(),
                kind="colima_build",
                size_status="ok",
            )
        )

    if (images_total and images_total > 0) or (images_reclaim and images_reclaim > 0):
        display_size = images_reclaim if images_reclaim and images_reclaim > 0 else images_total
        items.append(
            DiskItem(
                id="colima-unused-images",
                tier="confirm",
                label="Colima unused Docker images",
                size_bytes=display_size,
                path=str(disk_path),
                note=(
                    f"{images_count} images total ({human_bytes(images_total)}). "
                    f"Runs image prune -a (keeps containers/networks/volumes) + fstrim. {host_note}"
                ).strip(),
                kind="colima_images",
                size_status="ok",
            )
        )

    return items


def scan_confirm_items(min_bytes: int) -> list[DiskItem]:
    home = Path.home()
    items: list[DiskItem] = []

    # ~/.codex temporary artifacts only (excludes worktrees, sessions, archived_sessions, sqlite)
    codex_root = home / ".codex"
    if codex_root.is_dir() and not codex_root.is_symlink():
        codex_root_real = os.path.realpath(codex_root)
        codex_temps = [
            codex_root / "artifacts",
            codex_root / "experiments",
            codex_root / "visualizations",
        ]
        existing_codex = [
            p
            for p in codex_temps
            if p.exists() and not p.is_symlink() and is_contained_in(os.path.realpath(p), codex_root_real)
        ]
        if existing_codex:
            total = 0
            any_ok = False
            for p in existing_codex:
                size, status = measure_path(p, timeout=10)
                if status == "ok" and size is not None:
                    total += size
                    any_ok = True
            if any_ok and total >= min_bytes:
                items.append(
                    DiskItem(
                        id="codex-temp",
                        tier="confirm",
                        label="Codex temp artifacts",
                        size_bytes=total,
                        path=", ".join(p.name for p in existing_codex),
                        note="artifacts/experiments/visualizations (keeps worktrees, sessions & sqlite)",
                        kind="rm",
                        targets=[str(p) for p in existing_codex],
                        allowed_roots=[codex_root_real for _ in existing_codex],
                        size_status="ok",
                    )
                )

    # Claude vm_bundles (fail-closed lsof check)
    claude_root = home / "Library/Application Support/Claude"
    claude_vm = claude_root / "vm_bundles"
    if claude_vm.exists() and not claude_vm.is_symlink():
        claude_root_real = os.path.realpath(claude_root)
        if is_contained_in(os.path.realpath(claude_vm), claude_root_real):
            size, status = measure_path(claude_vm, timeout=10)
            if status != "ok" or (size is not None and size >= min_bytes):
                inactive, reason = check_inactive_path(claude_vm)
                note = "Re-downloaded when used" if inactive else f"Protected: {reason}"
                items.append(
                    DiskItem(
                        id="claude-vm-bundles",
                        tier="confirm",
                        label="Claude VM bundles",
                        size_bytes=size,
                        path=str(claude_vm),
                        note=note,
                        kind="claude_vm",
                        targets=[str(claude_vm)],
                        allowed_roots=[claude_root_real],
                        size_status=status,
                    )
                )

    conan_dir = home / ".conan"
    if conan_dir.exists() and not conan_dir.is_symlink():
        home_real = os.path.realpath(home)
        if is_contained_in(os.path.realpath(conan_dir), home_real):
            size, status = measure_path(conan_dir, timeout=10)
            if status != "ok" or (size is not None and size >= min_bytes):
                items.append(
                    DiskItem(
                        id="conan-cache",
                        tier="confirm",
                        label="Conan C/C++ cache",
                        size_bytes=size,
                        path=str(conan_dir),
                        note="Rebuilt/re-fetched on native builds",
                        kind="rm",
                        targets=[str(conan_dir)],
                        allowed_roots=[home_real],
                        size_status=status,
                    )
                )

    return items


def scan_readonly_alerts() -> list[DiskItem]:
    home = Path.home()
    items: list[DiskItem] = []

    store_root = home / "Library/pnpm/store"
    if store_root.is_dir():
        try:
            versions = sorted(p.name for p in store_root.iterdir() if p.is_dir())
        except OSError:
            versions = []
        active_proc = run_cmd(["pnpm", "store", "path"], timeout=5)
        active = active_proc.stdout.strip() if active_proc and active_proc.returncode == 0 else "unknown"
        note = f"Versions: {', '.join(versions) or 'none'} | active: {active} (APFS clones; measure via df)"
        items.append(
            DiskItem(
                id="pnpm-store",
                tier="readonly",
                label="pnpm store (APFS clones)",
                size_bytes=None,
                path=str(store_root),
                note=note,
                kind="readonly",
                size_status="tool",
            )
        )

    sim_devices = home / "Library/Developer/CoreSimulator/Devices"
    if sim_devices.exists():
        size, status = measure_path(sim_devices, timeout=12)
        rt_note = "Use xcrun simctl or Augma to manage simulators"
        rt_proc = run_cmd(["xcrun", "simctl", "runtime", "list"], timeout=10)
        if rt_proc and rt_proc.returncode == 0:
            for line in rt_proc.stdout.splitlines():
                if line.startswith("Total Disk Images:"):
                    rt_note = f"Runtimes: {line.split(':', 1)[1].strip()} — use xcrun simctl or Augma"
                    break
        items.append(
            DiskItem(
                id="core-simulator-devices",
                tier="readonly",
                label="iOS Simulator Devices",
                size_bytes=size,
                path=str(sim_devices),
                note=rt_note,
                kind="readonly",
                size_status=status,
            )
        )

    for item_id, label, path, note, timeout in (
        (
            "codex-worktrees",
            "Codex worktrees",
            home / ".codex/worktrees",
            "May contain uncommitted edits; review manually",
            8,
        ),
        (
            "codex-archived",
            "Codex archived sessions",
            home / ".codex/archived_sessions",
            "Historical session archives (manual review)",
            8,
        ),
        (
            "codex-sqlite",
            "Codex thread_history sqlite",
            home / ".codex/thread_history_1.sqlite",
            "Conversation history DB (manual review)",
            5,
        ),
        (
            "codex-home-dir",
            "~/Codex workspace archive",
            home / "Codex",
            "Dated Codex directories (manual review)",
            8,
        ),
        (
            "android-avd",
            "Android AVD images",
            home / ".android/avd",
            "Manage via Android Studio / avdmanager",
            8,
        ),
        (
            "android-sdk",
            "Android SDK",
            home / "Library/Android/sdk",
            "Manage via Android Studio / sdkmanager",
            8,
        ),
        (
            "chat-wework",
            "WeCom (企业微信)",
            home / "Library/Containers/com.tencent.WeWorkMac",
            "Clean inside app Storage Management",
            8,
        ),
        (
            "chat-wechat",
            "WeChat (微信)",
            home / "Library/Containers/com.tencent.xinWeChat",
            "Clean inside app Storage Management",
            8,
        ),
        (
            "chat-qq",
            "QQ",
            home / "Library/Containers/com.tencent.qq",
            "Clean inside app Storage Management",
            8,
        ),
        (
            "app-chrome",
            "Google Chrome data",
            home / "Library/Application Support/Google/Chrome",
            "Browser profiles/caches",
            8,
        ),
        (
            "app-larkshell",
            "LarkShell data",
            home / "Library/Application Support/LarkShell",
            "Clean inside Lark/Feishu settings",
            8,
        ),
        (
            "user-downloads",
            "Downloads",
            home / "Downloads",
            "Review manually",
            5,
        ),
        (
            "user-trash",
            "Trash",
            home / ".Trash",
            "Empty Trash manually if desired",
            5,
        ),
    ):
        if not path.exists():
            continue
        size, status = measure_path(path, timeout=timeout)
        if status == "ok" and size is not None and size == 0:
            continue
        items.append(
            DiskItem(
                id=item_id,
                tier="readonly",
                label=label,
                size_bytes=size,
                path=str(path),
                note=note,
                kind="readonly",
                size_status=status,
            )
        )

    return items


def collect_items(repos_dir: Path, min_mb: int, scratch_days: int) -> list[DiskItem]:
    min_bytes = min_mb * 1024 * 1024
    items: list[DiskItem] = []
    items.extend(scan_antigravity_scratch(min_bytes, scratch_days))
    items.extend(scan_repos(repos_dir, min_bytes))
    items.extend(scan_caches(min_bytes))
    items.extend(scan_colima())
    items.extend(scan_confirm_items(min_bytes))
    items.extend(scan_readonly_alerts())
    return items


def print_scan(disk: dict[str, object], snapshots: list[str], items: list[DiskItem]) -> None:
    print(f"=== Disk: {disk.get('mount')} ===")
    if "error" in disk:
        print(f"  Error: {disk['error']}")
    else:
        print(
            f"  Total: {human_bytes(int(disk['total_bytes']))}  "
            f"Used: {human_bytes(int(disk['used_bytes']))} ({disk['capacity']})  "
            f"Avail: {human_bytes(int(disk['avail_bytes']))}"
        )
    print(f"  APFS local snapshots: {len(snapshots)}")
    for snap in snapshots:
        print(f"    - {snap}")

    for tier, heading in (
        ("safe", "SAFE (default preview selection)"),
        ("confirm", "CONFIRM (requires explicit --include <id>)"),
        ("readonly", "READONLY (report-only; never deleted)"),
    ):
        tier_items = [i for i in items if i.tier == tier]
        tier_items.sort(key=lambda x: x.size_bytes if x.size_bytes is not None else -1, reverse=True)
        total = sum(i.size_bytes for i in tier_items if i.size_bytes is not None)
        print(f"\n=== {heading} | {len(tier_items)} item(s) | est. {human_bytes(total)} ===")
        if not tier_items:
            print("  (none)")
            continue
        id_w = max(len(i.id) for i in tier_items)
        for item in tier_items:
            sz = human_bytes(item.size_bytes, item.size_status)
            print(f"  {item.id:<{id_w}}  {sz:>10}  {item.label} — {item.note}")


def fingerprint_targets(item: DiskItem) -> list[TargetFingerprint]:
    fingerprints: list[TargetFingerprint] = []
    if item.kind not in ("rm", "claude_vm"):
        return fingerprints
    if len(item.targets) != len(item.allowed_roots):
        raise ValueError(f"Item '{item.id}' has mismatched targets and allowed_roots")

    for target, allowed_root in zip(item.targets, item.allowed_roots):
        p = Path(target)
        if not p.exists() or p.is_symlink():
            raise ValueError(f"Refusing to fingerprint missing or symlink target: {target}")
        root_real = os.path.realpath(allowed_root)
        real = os.path.realpath(p)
        if not is_contained_in(real, root_real):
            raise ValueError(f"Target escapes allowed root ({allowed_root}): {target}")
        st = p.lstat()
        fingerprints.append(
            TargetFingerprint(
                path=target,
                realpath=real,
                allowed_root=root_real,
                dev=st.st_dev,
                ino=st.st_ino,
                is_dir=p.is_dir(),
            )
        )
    return fingerprints


def revalidate_and_remove(fp: dict[str, object]) -> tuple[bool, str]:
    target = str(fp.get("path", ""))
    expected_real = str(fp.get("realpath", ""))
    allowed_root = str(fp.get("allowed_root", ""))
    expected_dev = fp.get("dev")
    expected_ino = fp.get("ino")
    expected_is_dir = bool(fp.get("is_dir"))

    if not target or not expected_real or not allowed_root:
        return False, f"invalid fingerprint entry: {fp}"

    p = Path(target)
    if p.is_symlink():
        return False, f"refused (swapped to symlink since preview): {target}"
    if not p.exists():
        return False, f"skipped (missing since preview): {target}"

    real = os.path.realpath(p)
    root_real = os.path.realpath(allowed_root)
    if real != expected_real:
        return False, f"refused (realpath changed since preview): {target}"
    if not is_contained_in(real, root_real):
        return False, f"refused (escapes allowed root {allowed_root}): {target}"

    try:
        st = p.lstat()
    except OSError as exc:
        return False, f"refused (stat failed: {exc}): {target}"

    if st.st_dev != expected_dev or st.st_ino != expected_ino:
        return False, f"refused (target replaced since preview; re-run preview): {target}"
    if p.is_dir() != expected_is_dir:
        return False, f"refused (file type changed since preview): {target}"

    try:
        if expected_is_dir:
            shutil.rmtree(p)
        else:
            p.unlink()
        return True, f"removed: {target}"
    except OSError as exc:
        return False, f"failed ({exc}): {target}"


def build_plan(items: list[DiskItem]) -> dict[str, object]:
    plan_items: list[dict[str, object]] = []
    for item in items:
        if item.tier == "readonly" or item.kind not in ALLOWED_EXECUTE_KINDS:
            raise ValueError(f"Refusing to include non-cleanable item '{item.id}' in plan.")
        fps = [asdict(fp) for fp in fingerprint_targets(item)]
        plan_items.append(
            {
                "id": item.id,
                "tier": item.tier,
                "label": item.label,
                "kind": item.kind,
                "size_bytes": item.size_bytes,
                "size_status": item.size_status,
                "cmd": item.cmd,
                "fingerprints": fps,
            }
        )
    estimated_bytes = sum(i.size_bytes for i in items if i.size_bytes is not None)
    return {
        "schema": PLAN_SCHEMA,
        "created_at": int(time.time()),
        "estimated_bytes": estimated_bytes,
        "items": plan_items,
    }


def describe_plan_item(entry: dict[str, object]) -> str:
    kind = str(entry.get("kind", ""))
    fps = entry.get("fingerprints") or []
    paths = [str(fp.get("path", "")) for fp in fps] if isinstance(fps, list) else []
    if kind in ("rm", "claude_vm"):
        suffix = " (fail-closed lsof check)" if kind == "claude_vm" else ""
        return f"rm -rf {', '.join(paths)}{suffix}"
    if kind == "cmd":
        cmd = entry.get("cmd") or []
        return " ".join(str(c) for c in cmd)
    if kind == "colima_build":
        sock = colima_socket()
        return f"docker -H unix://{sock} builder prune -a -f && colima ssh -- sudo fstrim -av"
    if kind == "colima_images":
        sock = colima_socket()
        return f"docker -H unix://{sock} image prune -a -f && colima ssh -- sudo fstrim -av"
    return "(unsupported)"


def cmd_scan(args: argparse.Namespace) -> int:
    disk = df_stats()
    snapshots = list_apfs_snapshots()
    items = collect_items(Path(args.repos_dir).expanduser(), args.min_mb, args.scratch_days)
    if args.json:
        print(
            json.dumps(
                {
                    "disk": disk,
                    "snapshots": snapshots,
                    "items": [asdict(i) for i in items],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    else:
        print_scan(disk, snapshots, items)
    return 0


def execute_plan_file(plan_path: Path) -> int:
    if not plan_path.is_file():
        print(f"ERROR: plan file not found: {plan_path}", file=sys.stderr)
        return 2
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: failed to read plan file: {exc}", file=sys.stderr)
        return 2

    if not isinstance(plan, dict) or plan.get("schema") != PLAN_SCHEMA:
        print(f"ERROR: invalid plan schema (expected {PLAN_SCHEMA}).", file=sys.stderr)
        return 2

    raw_items = plan.get("items")
    if not isinstance(raw_items, list):
        print("ERROR: plan 'items' must be a list.", file=sys.stderr)
        return 2

    for entry in raw_items:
        if not isinstance(entry, dict):
            print("ERROR: invalid item entry in plan.", file=sys.stderr)
            return 2
        tier = str(entry.get("tier", ""))
        kind = str(entry.get("kind", ""))
        item_id = str(entry.get("id", "<unknown>"))
        if tier == "readonly":
            print(f"ERROR: refusing to execute readonly item '{item_id}' from plan.", file=sys.stderr)
            return 2
        if kind not in ALLOWED_EXECUTE_KINDS:
            print(f"ERROR: unsupported action kind '{kind}' for item '{item_id}'.", file=sys.stderr)
            return 2

    estimated_bytes = int(plan.get("estimated_bytes") or 0)
    print(f"=== Clean [EXECUTE] | {len(raw_items)} bound item(s) | est. {human_bytes(estimated_bytes)} ===")
    if not raw_items:
        print("Nothing to execute.")
        return 0

    before = df_stats()
    need_fstrim = False
    failures = 0

    for entry in raw_items:
        item_id = str(entry["id"])
        label = str(entry.get("label", item_id))
        kind = str(entry["kind"])
        fps = entry.get("fingerprints") or []
        print(f"-> {item_id} ({label})")

        if kind == "rm":
            for fp in fps:
                ok, msg = revalidate_and_remove(fp)
                print(f"   {msg}")
                if not ok:
                    failures += 1
        elif kind == "claude_vm":
            for fp in fps:
                target_path = Path(str(fp.get("path", "")))
                inactive, reason = check_inactive_path(target_path)
                if not inactive:
                    print(f"   SKIPPED (fail-closed): {reason}")
                    failures += 1
                    continue
                ok, msg = revalidate_and_remove(fp)
                print(f"   {msg}")
                if not ok:
                    failures += 1
        elif kind == "cmd":
            cmd = [str(c) for c in (entry.get("cmd") or [])]
            if not cmd:
                print("   ERROR: empty command in plan")
                failures += 1
                continue
            proc = run_cmd(cmd, timeout=300)
            if not proc or proc.returncode != 0:
                print(f"   WARN: command failed: {' '.join(cmd)}")
                if proc and proc.stderr.strip():
                    print(f"   {proc.stderr.strip().splitlines()[-1]}")
                failures += 1
            else:
                print("   OK")
        elif kind == "colima_build":
            sock = colima_socket()
            proc = run_cmd(
                docker_cmd(["builder", "prune", "-a", "-f"], sock),
                env=docker_env(sock),
                timeout=300,
            )
            if proc and proc.returncode == 0:
                print("   OK (builder cache pruned)")
                need_fstrim = True
            else:
                print("   WARN: docker builder prune failed")
                failures += 1
        elif kind == "colima_images":
            sock = colima_socket()
            proc = run_cmd(
                docker_cmd(["image", "prune", "-a", "-f"], sock),
                env=docker_env(sock),
                timeout=300,
            )
            if proc and proc.returncode == 0:
                print("   OK (unused images pruned; containers/networks/volumes preserved)")
                need_fstrim = True
            else:
                print("   WARN: docker image prune failed")
                failures += 1

    if need_fstrim:
        print("-> colima ssh -- sudo fstrim -av")
        proc = run_cmd(["colima", "ssh", "--", "sudo", "fstrim", "-av"], timeout=120)
        if proc and proc.returncode == 0:
            print("   " + (proc.stdout.strip().replace("\n", " | ") or "OK"))
        else:
            print("   WARN: fstrim failed or colima unresponsive")
            failures += 1

    after = df_stats()
    print("\n=== Result ===")
    print(f"  Estimated (scan): {human_bytes(estimated_bytes)}")
    if "error" not in before and "error" not in after:
        before_avail = int(before["avail_bytes"])
        after_avail = int(after["avail_bytes"])
        delta = after_avail - before_avail
        delta_str = f"+{human_bytes(delta)}" if delta >= 0 else f"-{human_bytes(abs(delta))}"
        print(f"  Actual df avail:  {human_bytes(before_avail)} -> {human_bytes(after_avail)} ({delta_str}, {after['capacity']} used)")
    else:
        print("  Actual df avail:  unavailable")
    if failures:
        print(f"  Completed with {failures} warning(s)/failure(s).")
    return 0 if failures == 0 else 1


def cmd_clean(args: argparse.Namespace) -> int:
    if args.execute:
        if not args.plan:
            print(
                "ERROR: --execute requires --plan <path> generated by a dry-run preview.",
                file=sys.stderr,
            )
            return 2
        if args.include or args.exclude or args.no_safe or args.plan_out:
            print(
                "ERROR: --execute runs strictly from --plan; do not combine with --include/--exclude/--no-safe/--plan-out.",
                file=sys.stderr,
            )
            return 2
        return execute_plan_file(Path(args.plan).expanduser())

    if args.plan:
        print("ERROR: --plan is only valid together with --execute.", file=sys.stderr)
        return 2

    items = collect_items(Path(args.repos_dir).expanduser(), args.min_mb, args.scratch_days)
    by_id = {i.id: i for i in items}
    excludes = set(args.exclude or [])
    includes = list(args.include or [])

    # Reject unknown or readonly IDs loudly.
    for req_id in includes:
        item = by_id.get(req_id)
        if not item:
            print(f"ERROR: unknown or absent item id '{req_id}'.", file=sys.stderr)
            return 2
        if item.tier == "readonly":
            print(f"ERROR: refusing to clean readonly item '{req_id}' ({item.label}).", file=sys.stderr)
            return 2

    selected: list[DiskItem] = []
    if not args.no_safe:
        for item in items:
            if item.tier == "safe" and item.id not in excludes:
                selected.append(item)

    selected_ids = {i.id for i in selected}
    for req_id in includes:
        if req_id in excludes or req_id in selected_ids:
            continue
        selected.append(by_id[req_id])
        selected_ids.add(req_id)

    try:
        plan = build_plan(selected)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    est_bytes = int(plan["estimated_bytes"])
    plan_items = list(plan["items"])
    print(f"=== Clean [DRY-RUN] | {len(plan_items)} item(s) | est. {human_bytes(est_bytes)} ===")
    if not plan_items:
        print("Nothing selected.")
    else:
        for entry in plan_items:
            sz = human_bytes(entry.get("size_bytes"), str(entry.get("size_status", "ok")))
            print(f"  [{entry['tier']}] {entry['id']} ({sz}): {describe_plan_item(entry)}")

    if args.plan_out:
        out_path = Path(args.plan_out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"\nBound plan saved to: {out_path}")
        print(f"Review it, then run: clean --execute --plan {out_path}")
    else:
        print("\nDry-run only: no files were modified. Pass --plan-out <file> to create a bound execution plan.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Targeted macOS disk hygiene scanner & preview-bound cleaner.")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_p = sub.add_parser("scan", help="Fast targeted disk audit.")
    scan_p.add_argument("--json", action="store_true", help="Output JSON.")
    scan_p.add_argument("--repos-dir", default="~/repos", help="Root repos directory.")
    scan_p.add_argument("--min-mb", type=int, default=200, help="Minimum size in MiB to report.")
    scan_p.add_argument("--scratch-days", type=int, default=7, help="Age threshold for Antigravity scratch/.")
    scan_p.set_defaults(func=cmd_scan)

    clean_p = sub.add_parser("clean", help="Preview-bound tiered cleanup (dry-run by default).")
    clean_p.add_argument("--include", action="append", help="Explicitly include an item ID (required for confirm items).")
    clean_p.add_argument("--exclude", action="append", help="Exclude an item ID.")
    clean_p.add_argument("--no-safe", action="store_true", help="Do not auto-select safe-tier items during preview.")
    clean_p.add_argument("--plan-out", help="Write a fingerprinted preview plan JSON file.")
    clean_p.add_argument("--plan", help="Execute strictly from a previously generated preview plan JSON file.")
    clean_p.add_argument("--execute", action="store_true", help="Execute bound actions from --plan (never rescans).")
    clean_p.add_argument("--repos-dir", default="~/repos", help="Root repos directory.")
    clean_p.add_argument("--min-mb", type=int, default=200, help="Minimum size in MiB to match.")
    clean_p.add_argument("--scratch-days", type=int, default=7, help="Age threshold for Antigravity scratch/.")
    clean_p.set_defaults(func=cmd_clean)

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
