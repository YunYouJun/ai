from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parents[3] / "skills" / "mac-disk-hygiene" / "scripts" / "disk_hygiene.py"
SPEC = importlib.util.spec_from_file_location("disk_hygiene", SCRIPT_PATH)
assert SPEC and SPEC.loader
dh = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = dh
SPEC.loader.exec_module(dh)


def _completed(rc: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


class DiskHygieneTests(unittest.TestCase):
    def _make_cargo_target(self, repos_dir: Path, name: str = "demo-rust") -> Path:
        repo = repos_dir / name
        target = repo / "target"
        (target / "debug").mkdir(parents=True)
        (repo / "Cargo.toml").write_text('[package]\nname = "demo"\n', encoding="utf-8")
        (target / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n", encoding="utf-8")
        return target

    def test_allowlist_and_symlink_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repos = root / "repos"
            repos.mkdir()

            valid_target = self._make_cargo_target(repos, "valid-rust")

            # Bare target without Cargo.toml must be ignored
            fake_target = repos / "not-rust" / "target" / "debug"
            fake_target.mkdir(parents=True)

            # Valid SwiftPM .build
            swift_repo = repos / "valid-swift"
            swift_build = swift_repo / ".build"
            swift_build.mkdir(parents=True)
            (swift_repo / "Package.swift").write_text("// swift-tools-version: 5.9\n", encoding="utf-8")

            # Bare .cache / artifacts.local / apps/*/build must NOT be auto-selected
            (repos / "bare-cache" / ".cache").mkdir(parents=True)
            (repos / "bare-artifacts" / "artifacts.local").mkdir(parents=True)
            (repos / "bare-app" / "apps" / "ios" / "build").mkdir(parents=True)

            # Symlink target must be ignored
            outside = root / "outside-target"
            (outside / "debug").mkdir(parents=True)
            sym_repo = repos / "sym-rust"
            sym_repo.mkdir()
            (sym_repo / "Cargo.toml").write_text('[package]\nname = "sym"\n', encoding="utf-8")
            os.symlink(outside, sym_repo / "target")

            with mock.patch.object(dh, "measure_path", return_value=(300 * 1024 * 1024, "ok")):
                items = dh.scan_repos(repos, 200 * 1024 * 1024)

            ids = sorted(item.id for item in items)
            self.assertEqual(ids, ["rust-target:valid-rust/target", "swift-build:valid-swift/.build"])
            self.assertTrue(valid_target.exists())

    def test_antigravity_scratch_skips_symlink_and_current_conv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            brain = home / ".gemini" / "antigravity" / "brain"
            old_ts = time.time() - (20 * 86400)

            old_conv = brain / "aaaaaaaa-0000-0000-0000-000000000001" / "scratch"
            old_conv.mkdir(parents=True)
            os.utime(old_conv, (old_ts, old_ts))

            cur_conv = brain / "bbbbbbbb-0000-0000-0000-000000000002" / "scratch"
            cur_conv.mkdir(parents=True)
            os.utime(cur_conv, (old_ts, old_ts))

            outside = home / "outside-scratch"
            outside.mkdir()
            os.utime(outside, (old_ts, old_ts))
            sym_conv = brain / "cccccccc-0000-0000-0000-000000000003"
            sym_conv.mkdir(parents=True)
            os.symlink(outside, sym_conv / "scratch")

            with (
                mock.patch.object(Path, "home", return_value=home),
                mock.patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": "bbbbbbbb-0000-0000-0000-000000000002"}),
                mock.patch.object(dh, "measure_path", return_value=(250 * 1024 * 1024, "ok")),
            ):
                items = dh.scan_antigravity_scratch(200 * 1024 * 1024, 7)

            self.assertEqual([item.id for item in items], ["agy-scratch:aaaaaaaa"])

    def test_fail_closed_lsof(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "vm_bundles"
            p.mkdir()

            with mock.patch("subprocess.run", side_effect=FileNotFoundError):
                ok, reason = dh.check_inactive_path(p)
                self.assertFalse(ok)
                self.assertIn("not found", reason)

            with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("lsof", 1)):
                ok, reason = dh.check_inactive_path(p)
                self.assertFalse(ok)
                self.assertIn("timed out", reason)

            with mock.patch("subprocess.run", return_value=_completed(rc=1, stdout="", stderr="warning")):
                ok, reason = dh.check_inactive_path(p)
                self.assertFalse(ok)
                self.assertIn("inconclusive", reason)

            with mock.patch("subprocess.run", return_value=_completed(rc=0, stdout="proc 123\n", stderr="")):
                ok, reason = dh.check_inactive_path(p)
                self.assertFalse(ok)
                self.assertIn("active handles", reason)

            with mock.patch("subprocess.run", return_value=_completed(rc=1, stdout="", stderr="")):
                ok, reason = dh.check_inactive_path(p)
                self.assertTrue(ok)
                self.assertEqual(reason, "inactive")

    def test_docker_context_isolation_and_image_prune(self) -> None:
        sock = Path("/tmp/test-colima/docker.sock")
        with mock.patch.dict(os.environ, {"DOCKER_CONTEXT": "desktop-linux"}):
            env = dh.docker_env(sock)
            self.assertNotIn("DOCKER_CONTEXT", env)
            self.assertEqual(env["DOCKER_HOST"], f"unix://{sock}")

        self.assertEqual(
            dh.docker_cmd(["image", "prune", "-a", "-f"], sock),
            ["docker", "-H", f"unix://{sock}", "image", "prune", "-a", "-f"],
        )

        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan = {
                "schema": dh.PLAN_SCHEMA,
                "created_at": 1,
                "estimated_bytes": 1000,
                "items": [
                    {
                        "id": "colima-unused-images",
                        "tier": "confirm",
                        "label": "Colima unused Docker images",
                        "kind": "colima_images",
                        "size_bytes": 1000,
                        "size_status": "ok",
                        "cmd": [],
                        "fingerprints": [],
                    }
                ],
            }
            plan_path.write_text(json.dumps(plan), encoding="utf-8")

            calls: list[list[str]] = []

            def fake_run(cmd: list[str], *, env: dict[str, str] | None = None, timeout: int = 30) -> subprocess.CompletedProcess[str]:
                calls.append(cmd)
                if cmd[0] == "docker":
                    self.assertIsNotNone(env)
                    assert env is not None
                    self.assertNotIn("DOCKER_CONTEXT", env)
                    self.assertIn("-H", cmd)
                    self.assertIn("image", cmd)
                    self.assertNotIn("system", cmd)
                return _completed(rc=0, stdout="trimmed")

            stdout = io.StringIO()
            with (
                mock.patch.object(dh, "colima_socket", return_value=sock),
                mock.patch.object(dh, "run_cmd", side_effect=fake_run),
                mock.patch.object(
                    dh,
                    "df_stats",
                    side_effect=[
                        {"mount": "/System/Volumes/Data", "avail_bytes": 1024 * 1024, "capacity": "80%"},
                        {"mount": "/System/Volumes/Data", "avail_bytes": 2 * 1024 * 1024, "capacity": "79%"},
                    ],
                ),
                redirect_stdout(stdout),
            ):
                rc = dh.execute_plan_file(plan_path)

            self.assertEqual(rc, 0)
            self.assertEqual(calls[0], ["docker", "-H", f"unix://{sock}", "image", "prune", "-a", "-f"])
            self.assertEqual(calls[1], ["colima", "ssh", "--", "sudo", "fstrim", "-av"])
            out = stdout.getvalue()
            self.assertIn("Estimated (scan):", out)
            self.assertIn("Actual df avail:", out)
            self.assertIn("+1.0 MiB", out)

    def test_dry_run_never_mutates_and_strict_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repos = Path(tmp) / "repos"
            target = self._make_cargo_target(repos)
            plan_path = Path(tmp) / "plan.json"

            safe_item = dh.DiskItem(
                id="rust-target:demo-rust/target",
                tier="safe",
                label="Rust target/",
                size_bytes=512 * 1024,
                path=str(target),
                kind="rm",
                targets=[str(target)],
                allowed_roots=[os.path.realpath(repos)],
            )
            readonly_item = dh.DiskItem(
                id="chat-qq",
                tier="readonly",
                label="QQ",
                size_bytes=1024,
                kind="readonly",
            )

            with (
                mock.patch.object(dh, "collect_items", return_value=[safe_item, readonly_item]),
                mock.patch.object(dh, "run_cmd", side_effect=AssertionError("dry-run must not run commands")),
            ):
                stdout = io.StringIO()
                with redirect_stdout(stdout):
                    rc = dh.main(["clean", "--repos-dir", str(repos), "--plan-out", str(plan_path)])
                self.assertEqual(rc, 0)
                self.assertTrue(target.exists())
                self.assertTrue(plan_path.is_file())

                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    rc_ro = dh.main(["clean", "--include", "chat-qq"])
                self.assertEqual(rc_ro, 2)

                stderr2 = io.StringIO()
                with redirect_stderr(stderr2):
                    rc_unk = dh.main(["clean", "--include", "nonexistent-id"])
                self.assertEqual(rc_unk, 2)

            # --execute without --plan is refused
            stderr3 = io.StringIO()
            with redirect_stderr(stderr3):
                rc_no_plan = dh.main(["clean", "--execute"])
            self.assertEqual(rc_no_plan, 2)

            # Plan containing readonly entry is refused
            bad_plan = Path(tmp) / "bad-plan.json"
            bad_plan.write_text(
                json.dumps(
                    {
                        "schema": dh.PLAN_SCHEMA,
                        "items": [{"id": "chat-qq", "tier": "readonly", "kind": "rm", "fingerprints": []}],
                    }
                ),
                encoding="utf-8",
            )
            stderr4 = io.StringIO()
            with redirect_stderr(stderr4):
                rc_bad = dh.main(["clean", "--execute", "--plan", str(bad_plan)])
            self.assertEqual(rc_bad, 2)

    def test_bound_execution_blocks_replaced_or_symlinked_target_and_new_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repos = Path(tmp) / "repos"
            target = self._make_cargo_target(repos)
            new_after_preview = self._make_cargo_target(repos, "added-later")
            plan_path = Path(tmp) / "plan.json"

            # Remove added-later before preview so we can create it after preview
            import shutil

            shutil.rmtree(new_after_preview.parent)

            item = dh.DiskItem(
                id="rust-target:demo-rust/target",
                tier="safe",
                label="Rust target/",
                size_bytes=512 * 1024,
                path=str(target),
                kind="rm",
                targets=[str(target)],
                allowed_roots=[os.path.realpath(repos)],
            )
            with mock.patch.object(dh, "collect_items", return_value=[item]):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(dh.main(["clean", "--plan-out", str(plan_path)]), 0)

            # Create a new target AFTER preview; execution must ignore it
            added = self._make_cargo_target(repos, "added-later")

            # Replace previewed target with a brand new directory (different inode)
            orig_dir = repos / "demo-rust" / "target-orig"
            target.rename(orig_dir)
            target.mkdir()
            (target / "sentinel.txt").write_text("keep me", encoding="utf-8")

            stdout = io.StringIO()
            with (
                mock.patch.object(
                    dh,
                    "df_stats",
                    return_value={"mount": "/System/Volumes/Data", "avail_bytes": 100, "capacity": "50%"},
                ),
                redirect_stdout(stdout),
            ):
                rc = dh.main(["clean", "--execute", "--plan", str(plan_path)])

            self.assertEqual(rc, 1)
            self.assertIn("replaced since preview", stdout.getvalue())
            self.assertTrue((target / "sentinel.txt").exists())
            self.assertTrue(added.exists())

            # Swapping to symlink is also refused
            shutil.rmtree(target)
            os.symlink(orig_dir, target)
            stdout2 = io.StringIO()
            with (
                mock.patch.object(
                    dh,
                    "df_stats",
                    return_value={"mount": "/System/Volumes/Data", "avail_bytes": 100, "capacity": "50%"},
                ),
                redirect_stdout(stdout2),
            ):
                rc2 = dh.main(["clean", "--execute", "--plan", str(plan_path)])
            self.assertEqual(rc2, 1)
            self.assertIn("symlink", stdout2.getvalue())
            self.assertTrue(orig_dir.exists())

    def test_script_runs_from_arbitrary_cwd_and_missing_tools_degrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_home.mkdir()
            env = os.environ.copy()
            env["HOME"] = str(fake_home)
            env["PATH"] = ""  # Simulate missing optional CLI tools (brew, uv, docker, pnpm, tmutil)
            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "scan", "--json", "--repos-dir", str(fake_home / "repos")],
                cwd=tmp,
                env=env,
                text=True,
                capture_output=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertIn("disk", payload)
            self.assertIn("items", payload)
            self.assertEqual(payload["snapshots"], [])


if __name__ == "__main__":
    unittest.main()
