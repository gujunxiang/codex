#!/usr/bin/env python3

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "package.yml"
SYNC_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "sync-upstream.yml"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_upstream_version.py"


class PackageWorkflowContractTest(unittest.TestCase):
    def test_release_stages_and_publishes_installer_assets(self) -> None:
        workflow = PACKAGE_WORKFLOW.read_text(encoding="utf-8")

        self.assertIn(
            "install -m 0755 scripts/install/install.sh dist/install.sh", workflow
        )
        self.assertIn(
            "install -m 0644 scripts/install/install.ps1 dist/install.ps1", workflow
        )
        self.assertIn("bash -n dist/install.sh", workflow)
        self.assertIn("name: Verify published release assets", workflow)
        self.assertIn("install.sh", workflow)
        self.assertIn("install.ps1", workflow)
        verify_assets = workflow[workflow.index("name: Verify published release assets") :]
        for binary in (
            "konex-aarch64-apple-darwin",
            "konex-aarch64-unknown-linux-gnu",
            "konex-x86_64-pc-windows-msvc.exe",
            "konex-x86_64-unknown-linux-gnu",
        ):
            self.assertIn(binary, verify_assets)

    def test_published_releases_cannot_be_replaced(self) -> None:
        workflow = PACKAGE_WORKFLOW.read_text(encoding="utf-8")

        self.assertIn(
            "Release ${TAG} is already published and immutable", workflow
        )

    def test_draft_retry_accepts_only_verified_same_sha_draft(self) -> None:
        workflow = PACKAGE_WORKFLOW.read_text(encoding="utf-8")
        gate_error = "must be strictly greater than existing stable tags"

        self.assertIn(
            '--paginate --slurp "repos/${GITHUB_REPOSITORY}/releases"',
            workflow,
        )
        self.assertIn("Multiple GitHub releases found for tag ${TAG}", workflow)
        self.assertIn('release.get("tag_name") == tag', workflow)
        self.assertIn('release.get("target_commitish")', workflow)
        self.assertIn(
            "Release ${TAG} is already published and immutable", workflow
        )
        self.assertIn(
            "Tag ${TAG} already points to ${ref_commit_sha}", workflow
        )
        self.assertIn(
            "Existing draft ${TAG} target_commitish", workflow
        )
        self.assertIn(
            'if [[ -z "$release_target_commitish" || "$release_target_commitish" != "$GITHUB_SHA" ]]',
            workflow,
        )
        self.assertIn(
            'if [[ -n "$ref_commit_sha" && "$ref_commit_sha" != "$GITHUB_SHA" ]]',
            workflow,
        )
        self.assertIn("allow_current_draft_tag=false", workflow)
        self.assertIn("allow_current_draft_tag=true", workflow)
        self.assertIn(
            "Retrying existing draft ${TAG} at ${GITHUB_SHA}", workflow
        )
        self.assertIn(gate_error, workflow)

        gate = workflow.index(gate_error)
        self.assertLess(workflow.index("ref_state="), gate)
        self.assertLess(
            workflow.index("releases_json="),
            workflow.index("allow_current_draft_tag=true"),
        )
        self.assertLess(workflow.index("allow_current_draft_tag=true"), gate)
        self.assertLess(gate, workflow.index('gh api --method DELETE'))
        self.assertLess(gate, workflow.index('gh release create "$TAG"'))
        self.assertLess(
            workflow.index("Release ${TAG} is already published and immutable"),
            workflow.index('gh api --method DELETE'),
        )

    def test_release_lookup_handles_lazy_tag_draft_and_pagination(self) -> None:
        workflow = PACKAGE_WORKFLOW.read_text(encoding="utf-8")
        sha = "0123456789abcdef0123456789abcdef01234567"

        ref_marker = '            python3 - "$ref_state" <<\'PY\'\n'
        ref_start = workflow.index(ref_marker) + len(ref_marker)
        ref_end = workflow.index("\n          PY\n", ref_start)
        ref_program = textwrap.dedent(workflow[ref_start:ref_end] + "\n")

        missing_ref = subprocess.run(
            [
                sys.executable,
                "-c",
                ref_program,
                json.dumps({"data": {"repository": {"ref": None}}}),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(missing_ref.stdout, "\n")

        existing_ref = subprocess.run(
            [
                sys.executable,
                "-c",
                ref_program,
                json.dumps(
                    {
                        "data": {
                            "repository": {
                                "ref": {"target": {"target": {"oid": sha}}}
                            }
                        }
                    }
                ),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(existing_ref.stdout.strip(), sha)

        release_marker = (
            '            python3 - "$releases_json" "$TAG" <<\'PY\'\n'
        )
        release_start = workflow.index(release_marker) + len(release_marker)
        release_end = workflow.index("\n          PY\n", release_start)
        release_program = textwrap.dedent(
            workflow[release_start:release_end] + "\n"
        )

        def lookup(tag: str, payload: object) -> list[str]:
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    release_program,
                    json.dumps(payload),
                    tag,
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            return result.stdout.splitlines()

        lazy_tag_draft = lookup(
            "v0.179.1",
            [
                [
                    {
                        "id": 100,
                        "tag_name": "v0.179.0",
                        "draft": False,
                        "target_commitish": "older",
                    }
                ],
                [
                    {
                        "id": 201,
                        "tag_name": "v0.179.1",
                        "draft": True,
                        "target_commitish": sha,
                    }
                ],
            ],
        )
        self.assertEqual(
            lazy_tag_draft,
            ["true", "1", "201", "true", sha],
        )

        published = lookup(
            "v0.179.1",
            [
                [
                    {
                        "id": 202,
                        "tag_name": "v0.179.1",
                        "draft": False,
                        "target_commitish": sha,
                    }
                ]
            ],
        )
        self.assertEqual(published, ["true", "1", "202", "false", sha])

        missing = lookup("v0.179.1", [[]])
        self.assertEqual(missing, ["false", "0", "", "false", ""])

    def test_stable_version_gate_executes_strictly_increasing_check(self) -> None:
        workflow = PACKAGE_WORKFLOW.read_text(encoding="utf-8")
        marker = "              python3 -c '\n"
        start = workflow.index(marker) + len(marker)
        end = workflow.index(
            "\n          ' \"$VERSION\" \"$allow_current_draft_tag\"", start
        )
        program = textwrap.dedent(workflow[start:end] + "\n")

        def run_gate(
            version: str,
            tags: tuple[str, ...],
            allow_current_tag: bool = False,
        ) -> subprocess.CompletedProcess[str]:
            refs = "".join(f"abc\trefs/tags/{tag}\n" for tag in tags)
            return subprocess.run(
                [
                    sys.executable,
                    "-c",
                    program,
                    version,
                    "true" if allow_current_tag else "false",
                ],
                input=refs,
                capture_output=True,
                text=True,
                check=False,
            )

        accepted = run_gate(
            "0.179.1",
            ("v0.170.0", "v0.179.0", "v0.180.0-alpha.1", "invalid"),
        )
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(accepted.stdout.strip(), "0.179.0")

        draft_retry = run_gate(
            "0.179.1",
            ("v0.170.0", "v0.179.1"),
            allow_current_tag=True,
        )
        self.assertEqual(draft_retry.returncode, 0, draft_retry.stderr)
        self.assertEqual(draft_retry.stdout.strip(), "0.170.0")

        for current, tags, allow_current_tag in (
            ("0.179.1", ("v0.179.1",), False),
            ("0.179.1", ("v0.180.0",), False),
            ("0.179.1", ("v0.179.1", "v0.180.0"), True),
            ("0.179.1", ("v00.179.1",), True),
        ):
            with self.subTest(
                current=current,
                tags=tags,
                allow_current_tag=allow_current_tag,
            ):
                rejected = run_gate(current, tags, allow_current_tag)
                self.assertNotEqual(rejected.returncode, 0)

        empty = run_gate("0.179.1", ())
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertEqual(empty.stdout, "")


class SyncWorkflowContractTest(unittest.TestCase):
    def test_uses_recorded_upstream_identity_and_strictly_newer_version(self) -> None:
        workflow = SYNC_WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("--print-synced-upstream-tag", workflow)
        self.assertIn("--print-synced-upstream-commit", workflow)
        self.assertIn('--next-version "$target"', workflow)
        self.assertIn("--upstream-tag", workflow)
        self.assertIn("--upstream-commit", workflow)

    def test_handles_missing_incomplete_and_unavailable_previous_tags(self) -> None:
        workflow = SYNC_WORKFLOW.read_text(encoding="utf-8")

        self.assertIn("No previously imported upstream tag recorded", workflow)
        self.assertIn("Incomplete upstream sync metadata", workflow)
        self.assertIn("does not match fetched commit", workflow)
        self.assertIn("Could not fetch previously imported upstream tag", workflow)
        self.assertIn("skipped-no-previous", workflow)
        self.assertIn("Ancestry anchor", workflow)

    def test_normalizes_versions_and_rejects_upstream_downgrades(self) -> None:
        workflow = SYNC_WORKFLOW.read_text(encoding="utf-8")

        self.assertIn(
            "does not contain previously imported", workflow
        )
        self.assertIn(
            "normalize version before upstream rust-v${TARGET}", workflow
        )
        self.assertIn(
            "Merged branch does not contain upstream rust-v${TARGET}", workflow
        )
        self.assertIn(
            '--normalize-to "$previous_version"',
            workflow,
        )
        self.assertNotIn('--version "$previous_version"', workflow)


class UpstreamAncestryTest(unittest.TestCase):
    def git(self, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def write_commit(self, repo: Path, content: str, message: str) -> None:
        (repo / "upstream.txt").write_text(content, encoding="utf-8")
        self.git(repo, "add", "upstream.txt")
        self.git(repo, "commit", "-m", message)

    def test_anchor_then_merge_preserves_upstream_ancestry(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = Path(temp_dir)
            self.git(repo, "init", "-b", "upstream")
            self.git(repo, "config", "user.name", "Test User")
            self.git(repo, "config", "user.email", "test@example.com")

            self.write_commit(repo, "base", "base")
            base = self.git(repo, "rev-parse", "HEAD").stdout.strip()
            self.write_commit(repo, "v0.179.0", "upstream v0.179.0")
            previous = self.git(repo, "rev-parse", "HEAD").stdout.strip()
            self.git(repo, "tag", "rust-v0.179.0", previous)
            self.write_commit(repo, "v0.179.1", "upstream v0.179.1")
            target = self.git(repo, "rev-parse", "HEAD").stdout.strip()
            self.git(repo, "tag", "rust-v0.179.1", target)

            # Simulate a squash-imported fork commit whose tree matches the
            # imported release but does not contain that release's commit.
            self.git(repo, "switch", "-c", "main", base)
            self.write_commit(repo, "v0.179.0", "squash sync v0.179.0")
            not_ancestor = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "merge-base",
                    "--is-ancestor",
                    previous,
                    "HEAD",
                ],
                check=False,
            )
            self.assertNotEqual(not_ancestor.returncode, 0)

            self.git(repo, "switch", "-c", "sync")
            self.git(
                repo,
                "merge",
                "-s",
                "ours",
                "--allow-unrelated-histories",
                "--no-edit",
                "-m",
                "chore: anchor upstream rust-v0.179.0",
                previous,
            )
            self.git(repo, "merge", "--no-edit", "rust-v0.179.1")
            self.assertTrue(
                self.git(repo, "show", "-s", "--format=%s")
                .stdout.strip()
                .startswith("Merge tag 'rust-v0.179.1'")
            )

            # GitHub's merge-commit PR strategy keeps the branch's upstream
            # ancestry instead of flattening it into another squash commit.
            self.git(repo, "switch", "main")
            self.git(
                repo,
                "merge",
                "--no-ff",
                "--no-edit",
                "-m",
                "Merge sync PR",
                "sync",
            )

            for commit in (previous, target):
                self.git(repo, "merge-base", "--is-ancestor", commit, "HEAD")
            self.assertEqual(
                (repo / "upstream.txt").read_text(encoding="utf-8"), "v0.179.1"
            )

            workflow = SYNC_WORKFLOW.read_text(encoding="utf-8")
            self.assertIn('git merge -s ours --allow-unrelated-histories', workflow)
            self.assertIn("git merge-base --is-ancestor", workflow)
            self.assertIn("gh pr merge", workflow)
            self.assertIn("--merge", workflow)
            self.assertNotIn("--squash", workflow)
            self.assertIn("Could not fetch previously imported upstream tag", workflow)


class IndependentVersionMergeTest(unittest.TestCase):
    def git(self, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            text=True,
        )

    def run_sync(self, repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                "python3",
                str(repo / "scripts" / "sync_upstream_version.py"),
                *args,
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    def write_manifest_and_lock(
        self, repo: Path, version: str, lock_version: str, metadata: str = ""
    ) -> None:
        codex_rs = repo / "codex-rs"
        codex_rs.mkdir(exist_ok=True)
        (codex_rs / "Cargo.toml").write_text(
            "[workspace.package]\n"
            f'version = "{version}"\n'
            'edition = "2024"\n'
            'rust-version = "1.99"\n'
            f"{metadata}",
            encoding="utf-8",
        )
        (codex_rs / "Cargo.lock").write_text(
            "[[package]]\n"
            'name = "codex-cli"\n'
            f'version = "{lock_version}"\n\n'
            "[[package]]\n"
            'name = "external"\n'
            'version = "0.179.0"\n'
            'source = "registry+https://github.com/rust-lang/crates.io-index"\n',
            encoding="utf-8",
        )

    def test_patch_version_does_not_conflict_with_next_upstream_release(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            repo = Path(temp_dir)
            self.git(repo, "init", "-b", "upstream")
            self.git(repo, "config", "user.name", "Test User")
            self.git(repo, "config", "user.email", "test@example.com")

            self.write_manifest_and_lock(repo, "0.179.0", "0.0.0")
            self.git(repo, "add", "codex-rs")
            self.git(repo, "commit", "-m", "upstream v0.179.0")
            self.git(repo, "tag", "rust-v0.179.0")

            self.write_manifest_and_lock(repo, "0.180.0", "0.0.0")
            self.git(repo, "add", "codex-rs")
            self.git(repo, "commit", "-m", "upstream v0.180.0")
            self.git(repo, "tag", "rust-v0.180.0")
            target = self.git(repo, "rev-parse", "HEAD").stdout.strip()

            self.git(repo, "switch", "-c", "main", "rust-v0.179.0")
            (repo / "scripts").mkdir()
            (repo / "scripts" / "sync_upstream_version.py").write_text(
                SYNC_SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
            )
            metadata = (
                "\n[workspace.metadata.konex]\n"
                'synced_upstream_tag = "rust-v0.179.0"\n'
                'synced_upstream_commit = "1111111111111111111111111111111111111111"\n'
            )
            self.write_manifest_and_lock(repo, "0.179.1", "0.179.1", metadata)
            self.git(repo, "add", "codex-rs", "scripts")
            self.git(repo, "commit", "-m", "konex v0.179.1")

            self.run_sync(repo, "--normalize-to", "0.179.0")
            normalized_manifest = (repo / "codex-rs" / "Cargo.toml").read_text(
                encoding="utf-8"
            )
            self.assertIn('version = "0.179.0"', normalized_manifest)
            self.assertIn(
                'synced_upstream_tag = "rust-v0.179.0"', normalized_manifest
            )
            self.assertIn(
                'synced_upstream_commit = "1111111111111111111111111111111111111111"',
                normalized_manifest,
            )
            self.git(repo, "add", "codex-rs")
            self.git(
                repo,
                "commit",
                "-m",
                "chore: normalize version before upstream rust-v0.180.0",
            )
            self.git(repo, "merge", "--no-edit", "rust-v0.180.0")
            self.git(repo, "merge-base", "--is-ancestor", target, "HEAD")

            manifest = (repo / "codex-rs" / "Cargo.toml").read_text(encoding="utf-8")
            self.assertIn('version = "0.180.0"', manifest)
            lock = (repo / "codex-rs" / "Cargo.lock").read_text(encoding="utf-8")
            self.assertIn('name = "codex-cli"\nversion = "0.179.0"', lock)

            self.run_sync(
                repo,
                "--version",
                "0.180.0",
                "--upstream-tag",
                "rust-v0.180.0",
                "--upstream-commit",
                target,
            )
            self.run_sync(
                repo,
                "--version",
                "0.180.0",
                "--upstream-tag",
                "rust-v0.180.0",
                "--upstream-commit",
                target,
                "--check",
            )
            lock = (repo / "codex-rs" / "Cargo.lock").read_text(encoding="utf-8")
            self.assertIn('name = "codex-cli"\nversion = "0.180.0"', lock)
            self.assertIn('name = "external"\nversion = "0.179.0"', lock)


if __name__ == "__main__":
    unittest.main()
