#!/usr/bin/env python3

import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest


INSTALL_SCRIPT = Path(__file__).with_name("install.sh")
REPO_ROOT = INSTALL_SCRIPT.resolve().parents[2]
VERSION = "0.179.1"
OLDER_VERSION = "0.179.0"
NEWER_VERSION = "0.179.2"
SUPPORTED_TARGETS = (
    "aarch64-apple-darwin",
    "aarch64-unknown-linux-gnu",
    "x86_64-pc-windows-msvc",
    "x86_64-unknown-linux-gnu",
)


class InstallShTest(unittest.TestCase):
    def test_metadata_failure_reports_konex_repo(self) -> None:
        result, requests = run_installer(VERSION, metadata_failure=True)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(
            requests,
            [
                "https://api.github.com/repos/gujunxiang/codex/releases/tags/"
                f"v{VERSION}"
            ],
        )
        self.assertIn(
            f"Could not fetch GitHub release metadata for Konex {VERSION}",
            result.stderr,
        )
        self.assertNotIn("Could not find Konex release assets", result.stderr)

    def test_exact_release_installs_konex_package(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )

            result, requests = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/tags/"
                    f"v{VERSION}",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )
            self.assertIn(f"Resolved version: {VERSION}", result.stdout)

    def test_actual_package_builder_layout_is_installable(self) -> None:
        target = host_target()
        if target not in SUPPORTED_TARGETS:
            self.skipTest(f"Unsupported host target: {target}")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            binaries = root / "binaries"
            binaries.mkdir()
            write_executable(
                binaries / "konex",
                "#!/bin/sh\n"
                '[ "$1" = "--version" ] || exit 0\n'
                f"echo konex-cli {VERSION}\n",
            )
            for name in ("host", "exec", "bwrap", "rg"):
                write_executable(binaries / name, "#!/bin/sh\nexit 0\n")

            archive_path = root / (
                f"konex-package-{target}.tar.gz"
            )
            package_dir = root / "package"
            build_args = [
                sys.executable,
                str(REPO_ROOT / "scripts/build_codex_package.py"),
                "--target",
                target,
                "--package-version",
                VERSION,
                "--package-dir",
                str(package_dir),
                "--archive-output",
                str(archive_path),
                "--force",
                "--strip",
                "none",
                "--entrypoint-bin",
                str(binaries / "konex"),
                "--code-mode-host-bin",
                str(binaries / "host"),
                "--exec-server-bin",
                str(binaries / "exec"),
                "--rg-bin",
                str(binaries / "rg"),
            ]
            if "linux" in target:
                build_args.extend(["--bwrap-bin", str(binaries / "bwrap")])
            subprocess.run(
                build_args,
                check=True,
                capture_output=True,
                env={**os.environ, "CODEX_REPO_ROOT": str(REPO_ROOT)},
                text=True,
            )
            archive_digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
            checksum_path = root / ("konex-package_" + "SHA256SUMS")
            checksum_path.write_text(
                f"{archive_digest}  {archive_path.name}\n",
                encoding="utf-8",
            )
            checksum_digest = hashlib.sha256(
                checksum_path.read_bytes()
            ).hexdigest()
            metadata = json.dumps(
                {
                    "assets": [
                        {
                            "name": archive_path.name,
                            "digest": f"sha256:{archive_digest}",
                        },
                        {
                            "name": checksum_path.name,
                            "digest": f"sha256:{checksum_digest}",
                        },
                    ],
                    "tag_name": f"v{VERSION}",
                }
            )

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive_path,
                checksum_path=checksum_path,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            current = root / "codex-home/packages/konex/standalone/current"
            resolved_current = current.resolve()
            self.assertTrue(
                resolved_current.is_relative_to(
                    root / "codex-home/packages/konex/standalone/releases"
                )
            )
            self.assertTrue((resolved_current / "bin/konex").is_file())

    def test_latest_release_uses_stable_v_tag_and_konex_assets(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)

            result, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/latest",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )

    def test_prerelease_and_upstream_tag_prefix_are_rejected(self) -> None:
        for release in (
            "LATEST",
            "V0.179.1",
            "rust-v0.179.1",
            "0.179.1-alpha.1",
            "0.179.1-beta",
            "01.2.3",
            "1.02.3",
            "1.2.03",
            "18446744073709551616.0.0",
            "0.179.1 ",
            "0.179.1\n",
        ):
            with self.subTest(release=release):
                result, requests = run_installer(release)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(requests, [])
                self.assertIn("Expected latest or x.y.z", result.stderr)

    def test_default_paths_install_only_konex(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
                use_default_paths=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            home = root / "home"
            current = (
                home / ".codex/packages/konex/standalone/current"
            )
            visible = home / ".local/bin"

            self.assertEqual(
                os.readlink(visible / "konex"),
                str(current / "bin/konex"),
            )
            self.assertEqual(
                os.readlink(visible / "konex-code-mode-host"),
                str(current / "bin/konex-code-mode-host"),
            )
            self.assertFalse((visible / "codex").exists())
            self.assertFalse((visible / "codex-code-mode-host").exists())
            release = (
                home
                / ".codex/packages/konex/standalone/releases"
                / f"{VERSION}-aarch64-apple-darwin"
            )
            self.assertTrue((release / "bin/konex").is_file())
            self.assertFalse((release / "codex").exists())
            self.assertFalse((release / "bin/codex").exists())

    def test_shell_lookup_after_adding_and_updating_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            for name in ("literal$HOME", r'quote" back\tslash and !tick`'):
                with self.subTest(name=name):
                    install_dir = root / name
                    result, _ = run_installer_in(
                        root,
                        VERSION,
                        install_dir=install_dir,
                        metadata_json=metadata,
                        archive_path=archive,
                        checksum_path=checksum,
                        force_macos=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)

                    env = {
                        "HOME": str(root / "home"),
                        "PATH": "/usr/bin:/bin",
                    }
                    lookup = subprocess.check_output(
                        [
                            "/bin/sh",
                            "-c",
                            '. "$HOME/.profile" && command -v konex',
                        ],
                        env=env,
                        text=True,
                    )
                    self.assertEqual(
                        lookup.rstrip("\n"), str(install_dir / "konex")
                    )

    def test_konex_home_takes_precedence_and_upstream_install_is_untouched(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            upstream_home = root / "upstream-home"
            upstream_release = (
                upstream_home / "packages/standalone/current/bin/codex"
            )
            upstream_release.parent.mkdir(parents=True)
            upstream_release.write_text("#!/bin/sh\necho upstream\n")
            before = upstream_release.read_bytes()
            konex_home = root / "konex-home"

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home=konex_home,
                state_home_var="KONEX_HOME",
                force_macos=True,
                extra_env={"CODEX_HOME": str(upstream_home)},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(
                (
                    konex_home
                    / "packages/konex/standalone/releases"
                    / f"{VERSION}-aarch64-apple-darwin"
                    / "bin/konex"
                ).is_file()
            )
            self.assertEqual(upstream_release.read_bytes(), before)
            self.assertFalse(
                (
                    upstream_home
                    / "packages/standalone/releases"
                    / f"{VERSION}-aarch64-apple-darwin"
                ).exists()
            )

    def test_legacy_daemon_updater_pid_is_ignored_and_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_home = root / "codex-home"
            legacy_daemon = state_home / "app-server-daemon"
            legacy_daemon.mkdir(parents=True)
            process_start = subprocess.check_output(
                ["ps", "-p", str(os.getpid()), "-o", "lstart="],
                text=True,
            ).strip()
            record = json.dumps(
                {"pid": os.getpid(), "processStartTime": process_start}
            )
            legacy_files = {}
            for name in ("app-server-updater.pid", "daemon-updater.pid"):
                path = legacy_daemon / name
                path.write_text(record, encoding="utf-8")
                legacy_files[path] = (
                    path.read_bytes(),
                    path.stat().st_mode,
                    path.stat().st_mtime_ns,
                )

            archive, checksum, metadata = create_package_release(root)
            result, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home=state_home,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(requests), 3)
            self.assertTrue(
                (
                    state_home
                    / "packages/konex/standalone/releases"
                    / f"{VERSION}-aarch64-apple-darwin"
                    / "bin/konex"
                ).is_file()
            )
            self.assertEqual(
                {path.name for path in legacy_daemon.iterdir()},
                {"app-server-updater.pid", "daemon-updater.pid"},
            )
            for path, (contents, mode, modified) in legacy_files.items():
                self.assertEqual(path.read_bytes(), contents)
                self.assertEqual(path.stat().st_mode, mode)
                self.assertEqual(path.stat().st_mtime_ns, modified)

    def test_konex_daemon_updater_pid_guards_latest_update(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            state_home = root / "codex-home"
            updater_dir = state_home / "konex/app-server-daemon"
            updater_dir.mkdir(parents=True)
            (updater_dir / "daemon-updater.pid").write_text(
                json.dumps({"pid": os.getpid(), "processStartTime": ""}),
                encoding="utf-8",
            )
            archive, checksum, metadata = create_package_release(root)

            result, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home=state_home,
                daemon_only=True,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(requests), 1)
            self.assertIn(
                "Cannot verify whether an older updater launched this installer",
                result.stderr,
            )
            release_root = state_home / "packages/konex/app-server-daemon"
            self.assertFalse((release_root / "current").exists())
            self.assertFalse(
                (release_root / "releases").exists()
            )
            self.assertFalse((state_home / "app-server-daemon").exists())

    def test_relative_konex_and_codex_paths_are_resolved_absolutely(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            work = root / "nested/work"
            work.mkdir(parents=True)

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home_var="CODEX_HOME",
                state_home=Path("../../legacy-codex"),
                install_dir=Path("../../codex-bin"),
                cwd=work,
                force_macos=True,
                extra_env={
                    "KONEX_HOME": "../../relative-konex",
                    "KONEX_INSTALL_DIR": "../../relative-bin",
                },
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            konex_home = root / "relative-konex"
            current = konex_home / "packages/konex/standalone/current"
            self.assertEqual(
                current.resolve().name, f"{VERSION}-aarch64-apple-darwin"
            )
            self.assertEqual(
                os.readlink(root / "relative-bin/konex"),
                str(current / "bin/konex"),
            )
            self.assertFalse((root / "legacy-codex").exists())
            self.assertFalse((root / "codex-bin").exists())

    def test_relative_codex_home_fallback_is_resolved_absolutely(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            work = root / "nested/work"
            work.mkdir(parents=True)

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home_var="CODEX_HOME",
                state_home=Path("../../relative-codex"),
                cwd=work,
                force_macos=True,
                extra_env={"KONEX_HOME": ""},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            expected = root / "relative-codex/packages/konex/standalone/current"
            self.assertEqual(
                os.readlink(root / "install-bin/konex"),
                str(expected / "bin/konex"),
            )

    def test_absolute_paths_survive_deleted_working_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            work = root / "deleted-work"
            work.mkdir()
            state_home = root / "codex-home"

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                state_home=state_home,
                cwd=work,
                delete_cwd=True,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(work.exists())
            expected = state_home / "packages/konex/standalone/current"
            self.assertEqual(
                os.readlink(root / "install-bin/konex"),
                str(expected / "bin/konex"),
            )

    def test_relative_default_home_is_resolved_absolutely(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            work = root / "nested/work"
            work.mkdir(parents=True)

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                cwd=work,
                force_macos=True,
                use_default_paths=True,
                extra_env={"HOME": "../../relative-home"},
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            home = root / "relative-home"
            current = home / ".codex/packages/konex/standalone/current"
            self.assertEqual(
                os.readlink(home / ".local/bin/konex"),
                str(current / "bin/konex"),
            )

    def test_konex_update_controls_take_precedence_over_codex_aliases(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            options = dict(
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )

            installed, installed_requests = run_installer_in(
                root,
                "latest",
                extra_env={
                    "KONEX_INSTALL_DAEMON_ONLY": "1",
                    "CODEX_INSTALL_DAEMON_ONLY": "0",
                    "KONEX_INSTALL_IF_LATEST": "0",
                    "CODEX_INSTALL_IF_LATEST": "1",
                    "KONEX_UPDATE_FROM_RELEASE": "missing-release",
                    "CODEX_UPDATE_FROM_RELEASE": "missing-release",
                },
                **options,
            )

            self.assertEqual(installed.returncode, 0, installed.stderr)
            self.assertEqual(len(installed_requests), 3)
            daemon_root = root / "codex-home/packages/konex/app-server-daemon"
            current = daemon_root / "current"
            original = current.resolve()
            self.assertEqual(original.name, f"{VERSION}-aarch64-apple-darwin")
            self.assertFalse(
                (root / "codex-home/packages/konex/standalone").exists()
            )

            (root / "requests.log").unlink()
            rejected, rejected_requests = run_installer_in(
                root,
                "latest",
                extra_env={
                    "KONEX_INSTALL_DAEMON_ONLY": "1",
                    "CODEX_INSTALL_DAEMON_ONLY": "0",
                    "KONEX_INSTALL_IF_LATEST": "0",
                    "CODEX_INSTALL_IF_LATEST": "0",
                    "KONEX_INSTALL_IF_CURRENT": "1",
                    "CODEX_INSTALL_IF_CURRENT": "0",
                    "KONEX_UPDATE_FROM_RELEASE": "a-different-release",
                    "CODEX_UPDATE_FROM_RELEASE": original.name,
                },
                **options,
            )

            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Daemon selection changed", rejected.stderr)
            self.assertEqual(len(rejected_requests), 1)
            self.assertEqual(current.resolve(), original)

    def test_latest_never_replaces_same_or_older_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            newer_root = root / "newer"
            newer_root.mkdir()
            archive, checksum, metadata = create_package_release(
                newer_root, release_version=NEWER_VERSION
            )
            initial, _ = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            current = root / "codex-home/packages/konex/standalone/current"
            self.assertEqual(
                current.resolve().name, f"{NEWER_VERSION}-aarch64-apple-darwin"
            )

            same_root = root / "same"
            same_root.mkdir()
            archive, checksum, metadata = create_package_release(
                same_root, release_version=NEWER_VERSION
            )
            (root / "requests.log").unlink()
            same, same_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(same.returncode, 0, same.stderr)
            self.assertEqual(
                same_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertIn("already up to date", same.stdout)

            older_root = root / "older"
            older_root.mkdir()
            archive, checksum, metadata = create_package_release(
                older_root, release_version=OLDER_VERSION
            )
            (root / "requests.log").unlink()
            older, older_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(older.returncode, 0, older.stderr)
            self.assertEqual(
                older_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertIn("Refusing to downgrade", older.stderr)
            self.assertEqual(
                current.resolve().name, f"{NEWER_VERSION}-aarch64-apple-darwin"
            )

    def test_latest_same_version_repairs_visible_command_and_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )
            options = dict(
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            initial, _ = run_installer_in(root, "latest", **options)
            self.assertEqual(initial.returncode, 0, initial.stderr)

            visible = root / "install-bin/konex"
            current = root / "codex-home/packages/konex/standalone/current"
            visible.unlink()
            profile = root / "home/.profile"
            if profile.exists():
                profile.unlink()

            (root / "requests.log").unlink()
            repaired, requests = run_installer_in(root, "latest", **options)
            self.assertEqual(repaired.returncode, 0, repaired.stderr)
            self.assertIn("already up to date", repaired.stdout)
            self.assertEqual(
                requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertEqual(
                visible.resolve(), (current.resolve() / "bin/konex").resolve()
            )
            self.assertIn("export PATH=", profile.read_text(encoding="utf-8"))
            self.assertIn(str(root / "install-bin"), profile.read_text(encoding="utf-8"))

    def test_u64_version_components_compare_without_precision_loss(self) -> None:
        maximum = "18446744073709551615.0.0"
        lower = "18446744073709551614.0.0"
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=maximum
            )
            initial, _ = run_installer_in(
                root,
                maximum,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            lower_root = root / "lower"
            lower_root.mkdir()
            archive, checksum, metadata = create_package_release(
                lower_root, release_version=lower
            )
            (root / "requests.log").unlink()
            downgrade, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(downgrade.returncode, 0, downgrade.stderr)
            self.assertIn("Refusing to downgrade", downgrade.stderr)
            self.assertEqual(
                requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            current = root / "codex-home/packages/konex/standalone/current"
            self.assertEqual(
                current.resolve().name, f"{maximum}-aarch64-apple-darwin"
            )

    def test_latest_skips_installed_versions_with_noncanonical_or_overflowing_components(
        self,
    ) -> None:
        for installed_version in ("01.2.3", "18446744073709551616.0.0"):
            with self.subTest(installed_version=installed_version):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    archive, checksum, metadata = create_package_release(root)
                    initial, _ = run_installer_in(
                        root,
                        VERSION,
                        metadata_json=metadata,
                        archive_path=archive,
                        checksum_path=checksum,
                        force_macos=True,
                    )
                    self.assertEqual(initial.returncode, 0, initial.stderr)

                    current = (
                        root
                        / "codex-home/packages/konex/standalone/current"
                    )
                    installed = current.resolve() / "bin/konex"
                    write_executable(
                        installed,
                        "#!/bin/sh\n"
                        f"printf 'konex-cli {installed_version}\\n'\n",
                    )
                    (root / "requests.log").unlink()

                    skipped, requests = run_installer_in(
                        root,
                        "latest",
                        metadata_json=metadata,
                        archive_path=archive,
                        checksum_path=checksum,
                        force_macos=True,
                    )
                    self.assertEqual(skipped.returncode, 0, skipped.stderr)
                    self.assertIn(
                        f"Installed Konex version '{installed_version}' is not a stable release; skipping latest update.",
                        skipped.stderr,
                    )
                    self.assertEqual(
                        requests,
                        [
                            "https://api.github.com/repos/gujunxiang/codex/releases/latest"
                        ],
                    )
                    self.assertEqual(
                        current.resolve().name,
                        f"{VERSION}-aarch64-apple-darwin",
                    )

    def test_explicit_release_allows_verified_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            newer_root = root / "newer"
            newer_root.mkdir()
            archive, checksum, metadata = create_package_release(
                newer_root, release_version=NEWER_VERSION
            )
            initial, _ = run_installer_in(
                root,
                NEWER_VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            older_root = root / "older"
            older_root.mkdir()
            archive, checksum, metadata = create_package_release(
                older_root, release_version=OLDER_VERSION
            )
            (root / "requests.log").unlink()
            rollback, requests = run_installer_in(
                root,
                OLDER_VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )

            self.assertEqual(rollback.returncode, 0, rollback.stderr)
            self.assertEqual(
                requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/tags/"
                    f"v{OLDER_VERSION}",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{OLDER_VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{OLDER_VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )
            current = root / "codex-home/packages/konex/standalone/current"
            self.assertEqual(
                current.resolve().name, f"{OLDER_VERSION}-aarch64-apple-darwin"
            )
            self.assertFalse(
                (
                    root
                    / "codex-home/packages/konex/standalone/auto-update-version"
                ).exists()
            )

            (current.resolve() / "bin/konex").unlink()
            (root / "requests.log").unlink()
            repaired, repair_requests = run_installer_in(
                root,
                OLDER_VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(repaired.returncode, 0, repaired.stderr)
            self.assertEqual(len(repair_requests), 3)
            self.assertTrue((current.resolve() / "bin/konex").is_file())

    def test_latest_restores_pinned_same_version_and_checks_selection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )
            pinned, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(pinned.returncode, 0, pinned.stderr)
            standalone = root / "codex-home/packages/konex/standalone"
            marker = standalone / "auto-update-version"
            self.assertFalse(marker.exists())

            (root / "requests.log").unlink()
            raced, raced_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
                update_guard_from_release="a-different-release",
                manual_update=True,
            )
            self.assertNotEqual(raced.returncode, 0)
            self.assertIn("Daemon selection changed", raced.stderr)
            self.assertEqual(
                raced_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertFalse(marker.exists())

            (root / "requests.log").unlink()
            restored, restored_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(
                restored_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertEqual(
                marker.read_text(), f"{VERSION}-aarch64-apple-darwin"
            )
            self.assertEqual(
                (standalone / "current").resolve().name,
                f"{VERSION}-aarch64-apple-darwin",
            )

            (root / "requests.log").unlink()
            repeated, repeated_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertEqual(
                repeated_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertIn("already up to date", repeated.stdout)

    def test_latest_aliases_publish_auto_update_marker(self) -> None:
        for requested in ("", "vlatest"):
            with self.subTest(requested=requested), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                archive, checksum, metadata = create_package_release(
                    root, release_version=VERSION
                )
                installed, _ = run_installer_in(
                    root,
                    requested,
                    installer_args=("--release", requested),
                    metadata_json=metadata,
                    archive_path=archive,
                    checksum_path=checksum,
                    force_macos=True,
                )

                self.assertEqual(installed.returncode, 0, installed.stderr)
                marker = (
                    root
                    / "codex-home/packages/konex/standalone/auto-update-version"
                )
                self.assertEqual(
                    marker.read_text(encoding="utf-8"),
                    f"{VERSION}-aarch64-apple-darwin",
                )

    def test_latest_replaces_local_package_with_same_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )
            initial, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            standalone = root / "codex-home/packages/konex/standalone"
            official = standalone / "releases" / f"{VERSION}-aarch64-apple-darwin"
            local = standalone / "releases/local-build"
            official.rename(local)
            current = standalone / "current"
            current.unlink()
            current.symlink_to(local)

            (root / "requests.log").unlink()
            restored, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(
                requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/latest",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )
            self.assertEqual(current.resolve(), official.resolve())
            self.assertEqual(
                (standalone / "auto-update-version").read_text(),
                official.name,
            )

    def test_manual_restore_selects_latest_from_newer_or_nonstable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            newer_root = root / "newer"
            newer_root.mkdir()
            newer_archive, newer_checksum, newer_metadata = create_package_release(
                newer_root, release_version=NEWER_VERSION
            )
            initial, _ = run_installer_in(
                root,
                NEWER_VERSION,
                metadata_json=newer_metadata,
                archive_path=newer_archive,
                checksum_path=newer_checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            latest_root = root / "latest"
            latest_root.mkdir()
            latest_archive, latest_checksum, latest_metadata = create_package_release(
                latest_root, release_version=VERSION
            )
            standalone = root / "codex-home/packages/konex/standalone"
            current = standalone / "current"
            previous = current.resolve().name
            (root / "requests.log").unlink()
            restored, restored_requests = run_installer_in(
                root,
                "latest",
                metadata_json=latest_metadata,
                archive_path=latest_archive,
                checksum_path=latest_checksum,
                force_macos=True,
                update_guard_from_release=previous,
                manual_update=True,
            )
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(
                restored_requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/latest",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )
            self.assertEqual(
                current.resolve().name, f"{VERSION}-aarch64-apple-darwin"
            )
            self.assertEqual(
                (standalone / "auto-update-version").read_text(),
                f"{VERSION}-aarch64-apple-darwin",
            )

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )
            initial, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            standalone = root / "codex-home/packages/konex/standalone"
            official = standalone / "releases" / f"{VERSION}-aarch64-apple-darwin"
            nonstable_name = f"{VERSION}-beta-aarch64-apple-darwin"
            nonstable = standalone / "releases" / nonstable_name
            official.rename(nonstable)
            binary = nonstable / "bin/konex"
            binary.write_text("#!/bin/sh\nprintf 'konex-cli 0.179.1-beta\\n'\n")
            binary.chmod(0o755)
            current = standalone / "current"
            current.unlink()
            current.symlink_to(nonstable)

            (root / "requests.log").unlink()
            restored, restored_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
                update_guard_from_release=nonstable_name,
                manual_update=True,
            )
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertEqual(len(restored_requests), 3)
            self.assertEqual(current.resolve(), official.resolve())
            self.assertEqual(
                (standalone / "auto-update-version").read_text(), official.name
            )

    def test_self_update_ignores_inherited_update_controls(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            older_root = root / "older"
            older_root.mkdir()
            older_archive, older_checksum, older_metadata = create_package_release(
                older_root, release_version=OLDER_VERSION
            )
            initial, _ = run_installer_in(
                root,
                OLDER_VERSION,
                metadata_json=older_metadata,
                archive_path=older_archive,
                checksum_path=older_checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)

            latest_root = root / "latest"
            latest_root.mkdir()
            latest_archive, latest_checksum, latest_metadata = create_package_release(
                latest_root, release_version=VERSION
            )
            (root / "requests.log").unlink()
            updated, requests = run_installer_in(
                root,
                "latest",
                metadata_json=latest_metadata,
                archive_path=latest_archive,
                checksum_path=latest_checksum,
                force_macos=True,
                extra_env={
                    "KONEX_SELF_UPDATE": "1",
                    "KONEX_RELEASE": OLDER_VERSION,
                    "CODEX_RELEASE": OLDER_VERSION,
                    "KONEX_NON_INTERACTIVE": "0",
                    "CODEX_NON_INTERACTIVE": "0",
                    "KONEX_INSTALL_DAEMON_ONLY": "1",
                    "CODEX_INSTALL_DAEMON_ONLY": "1",
                    "KONEX_INSTALL_IF_LATEST": "1",
                    "CODEX_INSTALL_IF_LATEST": "1",
                    "KONEX_INSTALL_IF_CURRENT": "1",
                    "CODEX_INSTALL_IF_CURRENT": "1",
                    "KONEX_UPDATE_FROM_RELEASE": "0.0.1",
                    "CODEX_UPDATE_FROM_RELEASE": "0.0.1",
                },
            )

            self.assertEqual(updated.returncode, 0, updated.stderr)
            self.assertEqual(
                requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/latest",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package_SHA256SUMS",
                    "https://github.com/gujunxiang/codex/releases/download/"
                    f"v{VERSION}/konex-package-aarch64-apple-darwin.tar.gz",
                ],
            )
            standalone = root / "codex-home/packages/konex/standalone"
            self.assertEqual(
                (standalone / "current").resolve().name,
                f"{VERSION}-aarch64-apple-darwin",
            )
            self.assertFalse(
                (root / "codex-home/packages/konex/app-server-daemon").exists()
            )
            self.assertEqual(
                os.readlink(root / "install-bin/konex"),
                str(standalone / "current/bin/konex"),
            )

            (root / "requests.log").unlink()
            rollback, rollback_requests = run_installer_in(
                root,
                "latest",
                metadata_json=older_metadata,
                archive_path=older_archive,
                checksum_path=older_checksum,
                force_macos=True,
                installer_args=("--release", OLDER_VERSION),
                extra_env={"KONEX_SELF_UPDATE": "1"},
            )

            self.assertEqual(rollback.returncode, 0, rollback.stderr)
            self.assertEqual(
                rollback_requests,
                [
                    "https://api.github.com/repos/gujunxiang/codex/releases/tags/"
                    f"v{OLDER_VERSION}",
                ],
            )
            self.assertEqual(
                (standalone / "current").resolve().name,
                f"{OLDER_VERSION}-aarch64-apple-darwin",
            )

    def test_daemon_install_uses_isolated_root_and_checks_package_ownership(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            options = dict(
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            cli, _ = run_installer_in(root, VERSION, **options)
            self.assertEqual(cli.returncode, 0, cli.stderr)
            visible = root / "install-bin/konex"
            original = visible.resolve()

            daemon, _ = run_installer_in(
                root, "latest", daemon_only=True, **options
            )
            self.assertEqual(daemon.returncode, 0, daemon.stderr)
            daemon_root = (
                root / "codex-home/packages/konex/app-server-daemon"
            )
            release = daemon_root / "releases" / (
                f"{VERSION}-aarch64-apple-darwin"
            )
            self.assertEqual((daemon_root / "current").resolve(), release)
            self.assertEqual(
                (daemon_root / "auto-update-version").read_text(),
                release.name,
            )
            self.assertEqual(visible.resolve(), original)
            self.assertFalse(
                (
                    root
                    / "codex-home/packages/standalone"
                ).exists()
            )

            binary = release / "bin/konex"
            binary.write_text(
                "#!/bin/sh\n"
                '[ "$1" = "--version" ] || exit 2\n'
                f"echo konex-cli {VERSION}\n"
            )
            binary.chmod(0o755)
            incompatible, _ = run_installer_in(root, VERSION, daemon_only=True, **options)
            self.assertNotEqual(incompatible.returncode, 0)
            self.assertIn(
                "does not support daemon-owned packages", incompatible.stderr
            )
            self.assertEqual((daemon_root / "current").resolve(), release)

    def test_updater_guard_rejects_changed_selection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(
                root, release_version=VERSION
            )
            initial, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )
            self.assertEqual(initial.returncode, 0, initial.stderr)
            current = root / "codex-home/packages/konex/standalone/current"
            original = current.resolve()

            newer_root = root / "newer"
            newer_root.mkdir()
            archive, checksum, metadata = create_package_release(
                newer_root, release_version=NEWER_VERSION
            )
            (root / "requests.log").unlink()
            guarded, requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
                update_guard_from_release=original.name,
            )
            self.assertEqual(guarded.returncode, 0, guarded.stderr)
            self.assertEqual(
                requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertEqual(current.resolve(), original)

            (root / "requests.log").unlink()
            raced, raced_requests = run_installer_in(
                root,
                "latest",
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
                update_guard_from_release="a-different-release",
                manual_update=True,
            )
            self.assertNotEqual(raced.returncode, 0)
            self.assertIn("Daemon selection changed", raced.stderr)
            self.assertEqual(
                raced_requests,
                ["https://api.github.com/repos/gujunxiang/codex/releases/latest"],
            )
            self.assertEqual(current.resolve(), original)

    def test_wrong_tag_binary_version_and_layout_are_rejected(self) -> None:
        cases = (
            (
                "wrong_tag",
                dict(release_version=NEWER_VERSION),
                {},
                "Release tag did not match",
            ),
            (
                "wrong_binary_version",
                dict(binary_version=NEWER_VERSION),
                {},
                f"did not report expected version {VERSION}",
            ),
            (
                "wrong_metadata_version",
                dict(manifest_version=NEWER_VERSION),
                {},
                "did not report expected version",
            ),
            (
                "wrong_entrypoint",
                dict(entrypoint="bin/codex"),
                {},
                "did not report expected version",
            ),
        )
        for name, package_options, run_options, expected_error in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                archive, checksum, metadata = create_package_release(
                    root, **package_options
                )
                result, _ = run_installer_in(
                    root,
                    VERSION,
                    metadata_json=metadata,
                    archive_path=archive,
                    checksum_path=checksum,
                    force_macos=True,
                    **run_options,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected_error, result.stderr)

    def test_archive_and_manifest_digests_are_enforced(self) -> None:
        cases = (
            (
                "wrong_manifest_digest",
                dict(wrong_manifest_digest=True),
                {},
                "archive checksum did not match",
            ),
            (
                "corrupt_manifest",
                {},
                dict(corrupt_checksum=True),
                "checksum did not match",
            ),
            (
                "corrupt_archive",
                {},
                dict(corrupt_archive=True),
                "archive checksum did not match",
            ),
        )
        for name, package_options, after_update, expected_error in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                archive, checksum, metadata = create_package_release(
                    root, **package_options
                )
                if after_update.get("corrupt_archive"):
                    archive.write_bytes(archive.read_bytes() + b"corrupt")
                if after_update.get("corrupt_checksum"):
                    checksum.write_bytes(checksum.read_bytes() + b"corrupt")
                result, _ = run_installer_in(
                    root,
                    VERSION,
                    metadata_json=metadata,
                    archive_path=archive,
                    checksum_path=checksum,
                    force_macos=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected_error, result.stderr)
                self.assertFalse(
                    (
                        root
                        / "codex-home/packages/konex/standalone/current"
                    ).exists()
                )

    def test_unsupported_platforms_fail_before_network(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            result, requests = run_installer_in(
                root,
                VERSION,
                force_platform=("Darwin", "x86_64"),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Intel macOS is not supported", result.stderr)
            self.assertEqual(requests, [])

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            result, requests = run_installer_in(
                root,
                VERSION,
                force_platform=("Linux", "x86_64"),
                ldd_output="musl libc (test)\n",
                ldd_exit_status=1,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("musl-based systems are not supported", result.stderr)
            self.assertEqual(requests, [])

    def test_linux_glibc_version_requirements(self) -> None:
        unsupported_cases = (
            (
                "x86_64",
                "x86_64-unknown-linux-gnu",
                "ldd (Ubuntu GLIBC 2.31-0ubuntu9.18) 2.31\n",
                "glibc 2.35 or newer",
            ),
            (
                "aarch64",
                "aarch64-unknown-linux-gnu",
                "ldd (Ubuntu GLIBC 2.38-1ubuntu6) 2.38\n",
                "glibc 2.39 or newer",
            ),
        )
        for machine, target, ldd_output, expected_requirement in unsupported_cases:
            with self.subTest(machine=machine, case="unsupported"):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    result, requests = run_installer_in(
                        root,
                        VERSION,
                        force_platform=("Linux", machine),
                        ldd_output=ldd_output,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("does not support Linux", result.stderr)
                    self.assertIn(expected_requirement, result.stderr)
                    self.assertIn(f"required for {target}", result.stderr)
                    self.assertEqual(requests, [])

        supported_cases = (
            (
                "x86_64",
                "x86_64-unknown-linux-gnu",
                "ldd (Ubuntu GLIBC 2.35-0ubuntu3.8) 2.35\n",
                0,
                False,
            ),
            (
                "aarch64",
                "aarch64-unknown-linux-gnu",
                "ldd (GNU libc) 2.39\n",
                0,
                False,
            ),
            (
                "x86_64",
                "x86_64-unknown-linux-gnu",
                "ldd: unrecognized version output\n",
                1,
                True,
            ),
        )
        for machine, target, ldd_output, ldd_exit_status, warns in supported_cases:
            with self.subTest(machine=machine, output=ldd_output.strip()):
                with tempfile.TemporaryDirectory() as temp_dir:
                    root = Path(temp_dir)
                    archive, checksum, metadata = create_package_release(
                        root, target=target
                    )
                    result, requests = run_installer_in(
                        root,
                        VERSION,
                        metadata_json=metadata,
                        archive_path=archive,
                        checksum_path=checksum,
                        force_platform=("Linux", machine),
                        ldd_output=ldd_output,
                        ldd_exit_status=ldd_exit_status,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(len(requests), 3)
                    if warns:
                        self.assertIn(
                            "Could not determine the Linux glibc version",
                            result.stderr,
                        )

    def test_macos_release_inspection_preserves_lsof_matches(self) -> None:
        function = (
            INSTALL_SCRIPT.read_text(encoding="utf-8")
            .split("record_standalone_releases_in_use() {", 1)[1]
            .split("\n}\n", 1)[0]
        )
        function = "record_standalone_releases_in_use() {" + function + "\n}\n"
        function = function.replace("/usr/sbin/lsof ", "mock_lsof ")
        matches = "p123\nn/releases/active/bin/konex\n"
        device = os.stat(tempfile.gettempdir()).st_dev
        warning = (
            "lsof: WARNING: can't stat() hfs file system {mount}\n"
            "      Output information may be incomplete.\n"
            '      assuming "dev={device}" from mount table\n'
        )
        unrelated = warning.format(
            mount="/Volumes/unrelated", device=f"{device + 1:x}"
        )
        for status, output, error, expected in (
            (0, matches, "", 0),
            (1, "", "", 0),
            (1, matches, unrelated, 0),
            (
                1,
                matches,
                warning.format(mount=tempfile.gettempdir(), device=f"{device + 1:x}"),
                1,
            ),
            (1, matches, unrelated + "inspection failed\n", 1),
        ):
            with self.subTest(status=status, error=error):
                with tempfile.TemporaryDirectory() as temp_dir:
                    script = (
                        "set -eu\n"
                        "os=macos\n"
                        f"releases={shlex.quote(temp_dir)}\n"
                        f"tmp_dir={shlex.quote(temp_dir)}\n"
                        'ps() { printf "%s konex\\n" "$(id -u)"; }\n'
                        "mock_lsof() {\n"
                        f"  printf '%s' {shlex.quote(output)}\n"
                        f"  printf '%s' {shlex.quote(error)} >&2\n"
                        f"  return {status}\n"
                        "}\n"
                        + function
                        + "record_standalone_releases_in_use\n"
                    )
                    result = subprocess.run(
                        ["sh"],
                        input=script,
                        text=True,
                        capture_output=True,
                    )
                    self.assertEqual(
                        (result.returncode, result.stdout, result.stderr),
                        (expected, "", ""),
                    )

    def test_upstream_package_managers_are_never_invoked(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            archive, checksum, metadata = create_package_release(root)
            (root / "bin").mkdir()
            manager_log = root / "manager.log"
            for command in ("codex", "npm", "pnpm", "bun", "vp", "brew"):
                write_executable(
                    root / "bin" / command,
                    "#!/bin/sh\n"
                    f"printf '%s\\n' {shlex.quote(command)} >>"
                    f" {shlex.quote(str(manager_log))}\n"
                    "exit 99\n",
                )

            result, _ = run_installer_in(
                root,
                VERSION,
                metadata_json=metadata,
                archive_path=archive,
                checksum_path=checksum,
                force_macos=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(manager_log.exists())

    def test_pruning_retains_previous_running_and_unowned_releases(self) -> None:
        system = os.uname()
        if system.sysname not in ("Linux", "Darwin"):
            self.skipTest("pruning test supports Linux and macOS")
        if system.sysname == "Linux":
            for process in Path("/proc").glob("[0-9]*"):
                try:
                    (process / "exe").readlink()
                except OSError:
                    try:
                        name = (process / "comm").read_text().strip()
                        status = (process / "status").read_text()
                    except OSError:
                        continue
                    if name.startswith("konex") or name in ("rg", "bwrap"):
                        if not any(
                            line.startswith("State:") and "Z" in line
                            for line in status.splitlines()
                        ):
                            self.skipTest(
                                f"Cannot inspect live {name} process {process.name}"
                            )

        target = host_target()
        if target not in SUPPORTED_TARGETS:
            self.skipTest(f"Unsupported host target: {target}")

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            versions = (OLDER_VERSION, VERSION, NEWER_VERSION)
            install_options = {}
            for version in versions:
                release_root = root / version
                release_root.mkdir()
                archive, checksum, metadata = create_package_release(
                    release_root,
                    release_version=version,
                    target=target,
                )
                install_options[version] = dict(
                    metadata_json=metadata,
                    archive_path=archive,
                    checksum_path=checksum,
                )

            first, _ = run_installer_in(
                root, versions[0], **install_options[versions[0]]
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            second, _ = run_installer_in(
                root, versions[1], **install_options[versions[1]]
            )
            self.assertEqual(second.returncode, 0, second.stderr)

            standalone = root / "codex-home/packages/konex/standalone"
            releases = standalone / "releases"
            oldest = releases / f"{versions[0]}-{target}"
            helper = oldest / "bin/konex-code-mode-host"
            shutil.copy("/bin/sh", helper)
            helper.chmod(0o755)
            if system.sysname == "Darwin":
                subprocess.run(
                    ["/usr/bin/codesign", "--force", "--sign", "-", str(helper)],
                    check=True,
                    capture_output=True,
                )

            unowned = releases / f"0.178.0-{target}"
            unowned.mkdir()
            (unowned / "codex-package.json").write_text("{}")
            external = root / "external"
            external.mkdir()
            (external / "user-file").write_text("untouched")
            (releases / f"0.177.0-{target}").symlink_to(external)

            with subprocess.Popen(
                ["sh", "-c", "read _"],
                executable=str(helper),
                stdin=subprocess.PIPE,
            ) as running:
                try:
                    latest, _ = run_installer_in(
                        root, "latest", **install_options[versions[2]]
                    )
                    self.assertEqual(latest.returncode, 0, latest.stderr)
                    self.assertTrue(oldest.is_dir(), latest.stderr)
                finally:
                    running.terminate()
                    running.wait()

            repeated, _ = run_installer_in(
                root, versions[2], **install_options[versions[2]]
            )
            self.assertEqual(repeated.returncode, 0, repeated.stderr)
            self.assertFalse(oldest.exists(), repeated.stderr)
            self.assertTrue((releases / f"{versions[1]}-{target}").is_dir())
            self.assertTrue(unowned.is_dir())
            self.assertEqual((external / "user-file").read_text(), "untouched")

    def test_installer_contains_no_upstream_update_endpoints(self) -> None:
        for script in (
            INSTALL_SCRIPT,
            INSTALL_SCRIPT.with_name("install.ps1"),
        ):
            with self.subTest(script=script.name):
                contents = script.read_text(encoding="utf-8")
                for forbidden in (
                    "releases.openai.com",
                    "github.com/openai/codex",
                    "chatgpt.com/codex",
                    "@openai/codex",
                    "brew upgrade --cask codex",
                    "rust-v",
                    "codex-package-",
                ):
                    self.assertNotIn(forbidden, contents)

    def test_windows_installer_uses_konex_contract(self) -> None:
        contents = INSTALL_SCRIPT.with_name("install.ps1").read_text(
            encoding="utf-8"
        )
        for expected in (
            "konex-package-$Target.zip",
            "Programs\\Konex\\bin",
            "packages\\konex",
            "bin\\konex.exe",
            "bin\\konex-code-mode-host.exe",
            "bin\\konex-exec-server.exe",
            "KONEX_HOME",
            "KONEX_INSTALL_DIR",
            "Compare-SemVer",
            "Test-StableReleaseVersion",
            "[System.UInt64]::TryParse",
            "Refusing to downgrade",
            "KONEX_SELF_UPDATE",
            "$ReleaseExplicit",
            "Update-VisibleKonexCommand",
            "konex\\app-server-daemon\\daemon-updater.pid",
            "KONEX_INSTALL_IF_LATEST",
            "KONEX_INSTALL_IF_CURRENT",
            "KONEX_UPDATE_FROM_RELEASE",
            "GetUnresolvedProviderPathFromPSPath",
            "$resolvedRelease.RequestedLatest",
        ):
            self.assertIn(expected, contents)
        self.assertNotIn('if ($Release -ceq "latest")', contents)
        self.assertNotIn('if ($Release -cne "latest")', contents)
        self.assertNotIn("app-server-updater.pid", contents)
        self.assertNotIn("[long]$candidateParts", contents)
        self.assertNotIn("$guardRejected -or $daemonOnly -or $noOp", contents)
        self.assertGreater(
            contents.index("if ($noOp) { return }"),
            contents.index('[Environment]::SetEnvironmentVariable("Path"'),
        )
        self.assertNotIn("Programs\\OpenAI\\Codex", contents)


def run_installer(
    release: str,
    *,
    metadata_failure: bool = False,
    metadata_json: str | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    with tempfile.TemporaryDirectory() as temp_dir:
        return run_installer_in(
            Path(temp_dir),
            release,
            metadata_failure=metadata_failure,
            metadata_json=metadata_json,
        )


def run_installer_in(
    root: Path,
    release: str,
    *,
    installer_args: tuple[str, ...] = (),
    installer_path: Path = INSTALL_SCRIPT,
    install_dir: Path | None = None,
    state_home: Path | None = None,
    state_home_var: str = "CODEX_HOME",
    metadata_failure: bool = False,
    metadata_json: str | None = None,
    archive_path: Path | None = None,
    checksum_path: Path | None = None,
    force_macos: bool = False,
    force_platform: tuple[str, str] | None = None,
    ldd_output: str | None = None,
    ldd_exit_status: int = 0,
    use_default_paths: bool = False,
    update_guard_from_release: str | None = None,
    manual_update: bool = False,
    daemon_only: bool = False,
    cwd: Path | None = None,
    delete_cwd: bool = False,
    extra_env: dict[str, str] | None = None,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    request_log = root / "requests.log"
    fake_curl = bin_dir / "curl"
    fake_curl.write_text(
        textwrap.dedent(
            """\
            #!/bin/sh
            url=""
            output=""
            previous=""
            for arg in "$@"; do
              case "$arg" in
                https://*) url="$arg" ;;
              esac
              if [ "$previous" = "-o" ]; then
                output="$arg"
              fi
              previous="$arg"
            done
            printf '%s\n' "$url" >>"$KONEX_TEST_REQUEST_LOG"

            case "$url" in
              https://api.github.com/repos/gujunxiang/codex/releases/latest|https://api.github.com/repos/gujunxiang/codex/releases/tags/v*)
                if [ "$KONEX_TEST_METADATA_FAILURE" = "1" ]; then
                  echo "curl: (22) The requested URL returned error: 403" >&2
                  exit 22
                fi
                printf '%s\n' "$KONEX_TEST_METADATA_JSON"
                ;;
              https://github.com/gujunxiang/codex/releases/download/v*/konex-package_SHA256SUMS)
                if [ -n "$KONEX_TEST_CHECKSUM_PATH" ]; then
                  cp "$KONEX_TEST_CHECKSUM_PATH" "$output"
                else
                  exit 22
                fi
                ;;
              https://github.com/gujunxiang/codex/releases/download/v*/konex-package-*.tar.gz)
                if [ -n "$KONEX_TEST_ARCHIVE_PATH" ]; then
                  cp "$KONEX_TEST_ARCHIVE_PATH" "$output"
                else
                  exit 22
                fi
                ;;
              *)
                exit 22
                ;;
            esac
            """
        ),
        encoding="utf-8",
    )
    fake_curl.chmod(0o755)

    platform = force_platform or (("Darwin", "arm64") if force_macos else None)
    if platform is not None:
        fake_uname = bin_dir / "uname"
        fake_uname.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            f"  -s) printf '%s\\n' {shlex.quote(platform[0])} ;;\n"
            f"  -m) printf '%s\\n' {shlex.quote(platform[1])} ;;\n"
            "esac\n",
            encoding="utf-8",
        )
        fake_uname.chmod(0o755)

    if ldd_output is not None:
        fake_ldd = bin_dir / "ldd"
        fake_ldd.write_text(
            "#!/bin/sh\n"
            f"printf '%s' {shlex.quote(ldd_output)}\n"
            f"exit {ldd_exit_status}\n",
            encoding="utf-8",
        )
        fake_ldd.chmod(0o755)

    home = root / "home"
    home.mkdir(exist_ok=True)
    env = os.environ.copy()
    for key in (
        "KONEX_HOME",
        "CODEX_HOME",
        "KONEX_INSTALL_DIR",
        "CODEX_INSTALL_DIR",
        "KONEX_RELEASE",
        "CODEX_RELEASE",
        "KONEX_NON_INTERACTIVE",
        "CODEX_NON_INTERACTIVE",
        "KONEX_SELF_UPDATE",
        "CODEX_SELF_UPDATE",
        "KONEX_INSTALL_DAEMON_ONLY",
        "CODEX_INSTALL_DAEMON_ONLY",
        "KONEX_INSTALL_IF_LATEST",
        "CODEX_INSTALL_IF_LATEST",
        "KONEX_INSTALL_IF_CURRENT",
        "CODEX_INSTALL_IF_CURRENT",
        "KONEX_UPDATE_FROM_RELEASE",
        "CODEX_UPDATE_FROM_RELEASE",
    ):
        env.pop(key, None)

    if not use_default_paths:
        env[state_home_var] = str(state_home or root / "codex-home")
        env["CODEX_INSTALL_DIR"] = str(install_dir or root / "install-bin")

    env.update(
        {
            "KONEX_NON_INTERACTIVE": "1",
            "CODEX_NON_INTERACTIVE": "1",
            "CODEX_RELEASE": release,
            "CODEX_INSTALL_DAEMON_ONLY": "1" if daemon_only else "0",
            "KONEX_TEST_ARCHIVE_PATH": str(archive_path or ""),
            "KONEX_TEST_CHECKSUM_PATH": str(checksum_path or ""),
            "KONEX_TEST_METADATA_FAILURE": "1" if metadata_failure else "0",
            "KONEX_TEST_METADATA_JSON": metadata_json or release_metadata(),
            "KONEX_TEST_REQUEST_LOG": str(request_log),
            "HOME": str(home),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "SHELL": "/bin/sh",
        }
    )
    env["CODEX_INSTALL_IF_CURRENT"] = "1" if manual_update else "0"
    if update_guard_from_release is None:
        env.pop("CODEX_INSTALL_IF_LATEST", None)
        env.pop("CODEX_UPDATE_FROM_RELEASE", None)
    else:
        env["CODEX_INSTALL_IF_LATEST"] = "0" if manual_update else "1"
        env["CODEX_UPDATE_FROM_RELEASE"] = update_guard_from_release
    if extra_env:
        env.update(extra_env)

    if delete_cwd:
        if cwd is None:
            raise ValueError("delete_cwd requires cwd")
        command = [
            "/bin/sh",
            "-c",
            'cd "$1" && rmdir "$1" && shift && exec /bin/sh "$@"',
            "installer-wrapper",
            str(cwd),
            str(installer_path),
            *installer_args,
        ]
        run_cwd = None
    else:
        command = ["/bin/sh", str(installer_path), *installer_args]
        run_cwd = cwd
    result = subprocess.run(
        command,
        capture_output=True,
        check=False,
        cwd=run_cwd,
        env=env,
        text=True,
    )
    requests = (
        request_log.read_text(encoding="utf-8").splitlines()
        if request_log.exists()
        else []
    )
    return result, requests


def create_package_release(
    root: Path,
    *,
    release_version: str = VERSION,
    binary_version: str | None = None,
    manifest_version: str | None = None,
    target: str = "aarch64-apple-darwin",
    entrypoint: str = "bin/konex",
    wrong_manifest_digest: bool = False,
) -> tuple[Path, Path, str]:
    binary_version = binary_version or release_version
    manifest_version = manifest_version or release_version
    package_dir = root / (
        f"package-{release_version}-{binary_version}-{manifest_version}-{target}"
    )
    if package_dir.exists():
        shutil.rmtree(package_dir)
    (package_dir / "bin").mkdir(parents=True)
    (package_dir / "codex-resources").mkdir()
    (package_dir / "codex-path").mkdir()
    metadata = {
        "layoutVersion": 1,
        "version": manifest_version,
        "target": target,
        "variant": "codex",
        "entrypoint": entrypoint,
        "execServer": "bin/konex-exec-server",
        "resourcesDir": "codex-resources",
        "pathDir": "codex-path",
    }
    (package_dir / "codex-package.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )
    suffix = ".exe" if "windows" in target else ""
    write_executable(
        package_dir / "bin" / f"konex{suffix}",
        f"#!/bin/sh\nprintf 'konex-cli {binary_version}\\n'\n",
    )
    write_executable(
        package_dir / "bin" / f"konex-code-mode-host{suffix}",
        "#!/bin/sh\nexit 0\n",
    )
    write_executable(
        package_dir / "bin" / f"konex-exec-server{suffix}",
        "#!/bin/sh\nexit 0\n",
    )
    write_executable(
        package_dir / "codex-path" / f"rg{suffix}",
        "#!/bin/sh\nexit 0\n",
    )
    if "linux" in target:
        write_executable(
            package_dir / "codex-resources/bwrap",
            "#!/bin/sh\nexit 0\n",
        )

    asset = f"konex-package-{target}.tar.gz"
    archive_path = root / asset
    with tarfile.open(archive_path, "w:gz") as archive:
        for path in package_dir.iterdir():
            archive.add(path, arcname=path.name)

    archive_digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    manifest_archive_digest = "0" * 64 if wrong_manifest_digest else archive_digest
    checksum_path = root / "konex-package_SHA256SUMS"
    checksum_path.write_text(
        f"{manifest_archive_digest}  {asset}\n", encoding="utf-8"
    )
    checksum_digest = hashlib.sha256(checksum_path.read_bytes()).hexdigest()
    metadata_json = json.dumps(
        {
            "assets": [
                {"name": asset, "digest": f"sha256:{archive_digest}"},
                {
                    "name": "konex-package_SHA256SUMS",
                    "digest": f"sha256:{checksum_digest}",
                },
            ],
            "tag_name": f"v{release_version}",
        },
        indent=2,
    )
    return archive_path, checksum_path, metadata_json


def release_metadata() -> str:
    assets = [
        {
            "name": f"konex-package-{target}.tar.gz",
            "digest": f"sha256:{'a' * 64}",
        }
        for target in SUPPORTED_TARGETS
    ]
    assets.append(
        {
            "name": "konex-package_SHA256SUMS",
            "digest": f"sha256:{'b' * 64}",
        }
    )
    return json.dumps({"assets": assets, "tag_name": f"v{VERSION}"})


def host_target() -> str:
    system = os.uname()
    machine = system.machine.lower()
    is_arm = machine in ("arm64", "aarch64")
    if system.sysname == "Darwin":
        return "aarch64-apple-darwin" if is_arm else "x86_64-apple-darwin"
    if system.sysname == "Linux":
        return (
            "aarch64-unknown-linux-gnu"
            if is_arm
            else "x86_64-unknown-linux-gnu"
        )
    return "unsupported"


def write_executable(path: Path, contents: str) -> None:
    path.write_text(contents, encoding="utf-8")
    path.chmod(0o755)


if __name__ == "__main__":
    unittest.main()
