#!/usr/bin/env python3

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sync_upstream_version as sync


class VersionSelectionTest(unittest.TestCase):
    def test_next_workspace_version_is_strictly_newer(self) -> None:
        cases = (
            ("0.179.0", "0.179.0", "0.179.1"),
            ("0.179.1", "0.179.0", "0.179.2"),
            ("0.179.1", "0.180.0", "0.180.0"),
            ("0.180.0", "0.179.1", "0.180.1"),
        )
        for current, upstream, expected in cases:
            with self.subTest(current=current, upstream=upstream):
                self.assertEqual(
                    sync.next_workspace_version(current, upstream), expected
                )

    def test_rejects_invalid_upstream_version(self) -> None:
        with self.assertRaises(ValueError):
            sync.next_workspace_version("0.179.0", "0.179")

    def test_resolve_sync_target_never_downgrades(self) -> None:
        cases = (
            ("0.179.0", "0.179.0", "0.179.0"),
            ("0.179.1", "0.179.0", "0.179.1"),
            ("0.179.1", "0.180.0", "0.180.0"),
        )
        for current, upstream, expected in cases:
            with self.subTest(current=current, upstream=upstream):
                self.assertEqual(
                    sync.resolve_sync_target(current, upstream), expected
                )


class UpstreamStateTest(unittest.TestCase):
    def test_records_state_without_rewriting_other_sections(self) -> None:
        original = (
            "[workspace.package]\n"
            'version = "0.179.0"\n\n'
            "[workspace.metadata.cargo-shear]\n"
            'ignored = ["openssl-sys"]\n\n'
            "[profile.dev]\n"
            'debug = "line-tables-only"\n'
        )

        updated = sync.set_upstream_sync_state(
            original,
            "rust-v0.179.0",
            "DEF35DCF1E9D26E96D542CBE87D9DB15D088CB6B",
        )

        self.assertIn("[workspace.metadata.cargo-shear]\n", updated)
        self.assertIn("[profile.dev]\n", updated)
        self.assertEqual(
            sync.upstream_sync_state(updated),
            (
                "rust-v0.179.0",
                "def35dcf1e9d26e96d542cbe87d9db15d088cb6b",
            ),
        )

    def test_replaces_existing_state(self) -> None:
        original = (
            "[workspace.metadata.konex]\n"
            'synced_upstream_tag = "rust-v0.178.0"\n'
            'synced_upstream_commit = "1111111111111111111111111111111111111111"\n\n'
            "[profile.release]\n"
            "lto = \"thin\"\n"
        )

        updated = sync.set_upstream_sync_state(
            original,
            "rust-v0.179.0",
            "2222222222222222222222222222222222222222",
        )

        self.assertEqual(updated.count("[workspace.metadata.konex]"), 1)
        self.assertEqual(
            sync.upstream_sync_state(updated),
            (
                "rust-v0.179.0",
                "2222222222222222222222222222222222222222",
            ),
        )
        self.assertTrue(updated.endswith('[profile.release]\nlto = "thin"\n'))


class UpdateCommandTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.cargo_toml = root / "Cargo.toml"
        self.cargo_lock = root / "Cargo.lock"
        self.cargo_toml.write_text(
            "[workspace.package]\n"
            'version = "0.179.0"\n\n'
            "[workspace.metadata.konex]\n"
            'synced_upstream_tag = "rust-v0.179.0"\n'
            'synced_upstream_commit = "1111111111111111111111111111111111111111"\n',
            encoding="utf-8",
        )
        self.cargo_lock.write_text(
            "[[package]]\n"
            'name = "codex-cli"\n'
            'version = "0.179.0"\n\n'
            "[[package]]\n"
            'name = "external"\n'
            'version = "0.179.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_versions(
        self,
        version: str,
        upstream_tag: str = "rust-v0.179.0",
        upstream_commit: str = "1111111111111111111111111111111111111111",
    ) -> None:
        self.cargo_toml.write_text(
            "[workspace.package]\n"
            f'version = "{version}"\n\n'
            "[workspace.metadata.konex]\n"
            f'synced_upstream_tag = "{upstream_tag}"\n'
            f'synced_upstream_commit = "{upstream_commit}"\n',
            encoding="utf-8",
        )
        self.cargo_lock.write_text(
            "[[package]]\n"
            'name = "codex-cli"\n'
            f'version = "{version}"\n\n'
            "[[package]]\n"
            'name = "external"\n'
            'version = "0.100.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
            encoding="utf-8",
        )

    def run_sync(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(sync, "CARGO_TOML", self.cargo_toml),
            mock.patch.object(sync, "CARGO_LOCK", self.cargo_lock),
            mock.patch.object(sys, "argv", ["sync_upstream_version.py", *args]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = sync.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_updates_version_and_upstream_state(self) -> None:
        code, stdout, stderr = self.run_sync(
            "--version",
            "0.179.1",
            "--upstream-tag",
            "rust-v0.179.1",
            "--upstream-commit",
            "2222222222222222222222222222222222222222",
        )

        self.assertEqual(code, 0, stderr)
        self.assertIn("Updated workspace version 0.179.0 -> 0.179.1", stdout)
        self.assertIn(
            "Recorded upstream sync rust-v0.179.1@"
            "2222222222222222222222222222222222222222",
            stdout,
        )
        self.assertEqual(
            sync.upstream_sync_state(self.cargo_toml.read_text(encoding="utf-8")),
            (
                "rust-v0.179.1",
                "2222222222222222222222222222222222222222",
            ),
        )
        lock = self.cargo_lock.read_text(encoding="utf-8")
        self.assertIn('name = "codex-cli"\nversion = "0.179.1"', lock)
        self.assertIn('name = "external"\nversion = "0.179.0"', lock)

    def test_updates_lock_when_workspace_version_already_matches(self) -> None:
        self.cargo_toml.write_text(
            "[workspace.package]\n"
            'version = "0.180.0"\n\n'
            "[workspace.metadata.konex]\n"
            'synced_upstream_tag = "rust-v0.180.0"\n'
            'synced_upstream_commit = "2222222222222222222222222222222222222222"\n',
            encoding="utf-8",
        )
        self.cargo_lock.write_text(
            "[[package]]\n"
            'name = "codex-cli"\n'
            'version = "0.179.1"\n\n'
            "[[package]]\n"
            'name = "core_test_support"\n'
            'version = "0.0.0"\n\n'
            "[[package]]\n"
            'name = "external"\n'
            'version = "0.179.1"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
            encoding="utf-8",
        )

        code, stdout, stderr = self.run_sync("--version", "0.180.0")

        self.assertEqual(code, 0, stderr)
        self.assertIn("Updated 2 Cargo.lock entries to 0.180.0", stdout)
        lock = self.cargo_lock.read_text(encoding="utf-8")
        self.assertIn('name = "codex-cli"\nversion = "0.180.0"', lock)
        self.assertIn('name = "core_test_support"\nversion = "0.180.0"', lock)
        self.assertIn('name = "external"\nversion = "0.179.1"', lock)
        check_code, _, check_stderr = self.run_sync(
            "--version",
            "0.180.0",
            "--upstream-tag",
            "rust-v0.180.0",
            "--upstream-commit",
            "2222222222222222222222222222222222222222",
            "--check",
        )
        self.assertEqual(check_code, 0, check_stderr)

    def test_check_detects_workspace_and_state_mismatch(self) -> None:
        code, _, stderr = self.run_sync(
            "--version",
            "0.179.1",
            "--upstream-tag",
            "rust-v0.179.1",
            "--upstream-commit",
            "2222222222222222222222222222222222222222",
            "--check",
        )

        self.assertEqual(code, 1)
        self.assertIn("workspace version 0.179.0 is not 0.179.1", stderr)
        self.assertIn(
            "Cargo.lock has 1 workspace package version(s) that are not 0.179.1",
            stderr,
        )
        self.assertIn(
            "recorded upstream sync rust-v0.179.0@"
            "1111111111111111111111111111111111111111",
            stderr,
        )

    def test_check_detects_lock_only_mismatch(self) -> None:
        self.cargo_toml.write_text(
            "[workspace.package]\n"
            'version = "0.179.1"\n\n'
            "[workspace.metadata.konex]\n"
            'synced_upstream_tag = "rust-v0.179.1"\n'
            'synced_upstream_commit = "2222222222222222222222222222222222222222"\n',
            encoding="utf-8",
        )

        code, _, stderr = self.run_sync(
            "--version",
            "0.179.1",
            "--upstream-tag",
            "rust-v0.179.1",
            "--upstream-commit",
            "2222222222222222222222222222222222222222",
            "--check",
        )

        self.assertEqual(code, 1)
        self.assertIn(
            "Cargo.lock has 1 workspace package version(s) that are not 0.179.1",
            stderr,
        )

    def test_next_version_command_handles_collision(self) -> None:
        code, stdout, stderr = self.run_sync("--next-version", "0.179.0")

        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout.strip(), "0.179.1")

    def test_prints_recorded_upstream_identity(self) -> None:
        _, tag, _ = self.run_sync("--print-synced-upstream-tag")
        _, commit, _ = self.run_sync("--print-synced-upstream-commit")

        self.assertEqual(tag.strip(), "rust-v0.179.0")
        self.assertEqual(
            commit.strip(), "1111111111111111111111111111111111111111"
        )

    def test_default_update_never_downgrades(self) -> None:
        self.write_versions("0.179.1")

        with mock.patch.object(
            sync, "latest_release_version", return_value="0.179.0"
        ):
            code, stdout, stderr = self.run_sync()

        self.assertEqual(code, 0, stderr)
        self.assertIn(
            "Workspace version 0.179.1 already satisfies upstream 0.179.0",
            stdout,
        )
        self.assertEqual(
            sync.workspace_version(self.cargo_toml.read_text(encoding="utf-8")),
            "0.179.1",
        )
        self.assertIn(
            'name = "codex-cli"\nversion = "0.179.1"',
            self.cargo_lock.read_text(encoding="utf-8"),
        )

    def test_default_update_advances_when_upstream_is_newer(self) -> None:
        self.write_versions("0.179.0")

        with mock.patch.object(
            sync, "latest_release_version", return_value="0.180.0"
        ):
            code, stdout, stderr = self.run_sync()

        self.assertEqual(code, 0, stderr)
        self.assertIn("Updated workspace version 0.179.0 -> 0.180.0", stdout)
        self.assertEqual(
            sync.workspace_version(self.cargo_toml.read_text(encoding="utf-8")),
            "0.180.0",
        )
        lock = self.cargo_lock.read_text(encoding="utf-8")
        self.assertIn('name = "codex-cli"\nversion = "0.180.0"', lock)
        self.assertIn('name = "external"\nversion = "0.100.0"', lock)
        self.assertEqual(
            sync.upstream_sync_state(self.cargo_toml.read_text(encoding="utf-8")),
            (
                "rust-v0.179.0",
                "1111111111111111111111111111111111111111",
            ),
        )

    def test_default_check_accepts_workspace_ahead_of_upstream(self) -> None:
        self.write_versions("0.179.1")

        with mock.patch.object(
            sync, "latest_release_version", return_value="0.179.0"
        ):
            code, stdout, stderr = self.run_sync("--check")

        self.assertEqual(code, 0, stderr)
        self.assertIn(
            "Workspace version 0.179.1 satisfies upstream 0.179.0",
            stdout,
        )

    def test_default_check_fails_when_workspace_is_behind_upstream(self) -> None:
        self.write_versions("0.179.0")

        with mock.patch.object(
            sync, "latest_release_version", return_value="0.180.0"
        ):
            code, _, stderr = self.run_sync("--check")

        self.assertEqual(code, 1)
        self.assertIn(
            "workspace version 0.179.0 is behind upstream 0.180.0",
            stderr,
        )

    def test_default_update_records_metadata_without_changing_version(self) -> None:
        self.write_versions("0.179.1")

        with mock.patch.object(
            sync, "latest_release_version", return_value="0.179.1"
        ):
            code, stdout, stderr = self.run_sync(
                "--upstream-tag",
                "rust-v0.179.1",
                "--upstream-commit",
                "2222222222222222222222222222222222222222",
            )

        self.assertEqual(code, 0, stderr)
        self.assertIn(
            "Recorded upstream sync rust-v0.179.1@"
            "2222222222222222222222222222222222222222",
            stdout,
        )
        self.assertEqual(
            sync.workspace_version(self.cargo_toml.read_text(encoding="utf-8")),
            "0.179.1",
        )
        self.assertEqual(
            sync.upstream_sync_state(self.cargo_toml.read_text(encoding="utf-8")),
            (
                "rust-v0.179.1",
                "2222222222222222222222222222222222222222",
            ),
        )

    def test_explicit_version_cannot_downgrade_workspace(self) -> None:
        self.write_versions("0.179.1")

        with self.assertRaises(SystemExit) as raised:
            self.run_sync("--version", "0.179.0")

        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(
            sync.workspace_version(self.cargo_toml.read_text(encoding="utf-8")),
            "0.179.1",
        )

    def test_normalize_to_temporarily_lowers_without_changing_metadata(self) -> None:
        self.write_versions(
            "0.179.1",
            upstream_tag="rust-v0.179.1",
            upstream_commit="2222222222222222222222222222222222222222",
        )

        code, stdout, stderr = self.run_sync("--normalize-to", "0.179.0")

        self.assertEqual(code, 0, stderr)
        self.assertIn(
            "Normalized workspace version 0.179.1 -> 0.179.0",
            stdout,
        )
        manifest = self.cargo_toml.read_text(encoding="utf-8")
        self.assertEqual(sync.workspace_version(manifest), "0.179.0")
        self.assertEqual(
            sync.upstream_sync_state(manifest),
            (
                "rust-v0.179.1",
                "2222222222222222222222222222222222222222",
            ),
        )
        lock = self.cargo_lock.read_text(encoding="utf-8")
        self.assertIn('name = "codex-cli"\nversion = "0.179.0"', lock)
        self.assertIn('name = "external"\nversion = "0.100.0"', lock)

    def test_normalize_to_is_separate_from_normal_modes(self) -> None:
        self.write_versions("0.179.1")
        conflicting_args = (
            ("--version", "0.179.0"),
            ("--check",),
            ("--next-version", "0.179.0"),
            (
                "--upstream-tag",
                "rust-v0.179.0",
                "--upstream-commit",
                "1111111111111111111111111111111111111111",
            ),
        )

        for extra_args in conflicting_args:
            with self.subTest(extra_args=extra_args):
                with self.assertRaises(SystemExit) as raised:
                    self.run_sync("--normalize-to", "0.179.0", *extra_args)
                self.assertNotEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
