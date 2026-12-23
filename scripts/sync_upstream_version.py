#!/usr/bin/env python3
"""Align the workspace version and record the imported upstream Codex release.

Upstream keeps ``codex-rs/Cargo.toml`` at 0.0.0 on main and only carries a real
version on ``rust-vX.Y.Z`` release tags, so merging upstream never brings a
usable version into this fork. Run this after an upstream release to point the
workspace (and the workspace entries in Cargo.lock) at the release we ship.

Konex versions advance independently of upstream versions, so the last imported
upstream tag and commit are stored under ``[workspace.metadata.konex]``.

Usage::

    python3 scripts/sync_upstream_version.py              # catch up if upstream is newer
    python3 scripts/sync_upstream_version.py --version 0.175.0
    python3 scripts/sync_upstream_version.py --check      # non-zero if behind target
    python3 scripts/sync_upstream_version.py --print-latest
    python3 scripts/sync_upstream_version.py --next-version 0.179.0
    python3 scripts/sync_upstream_version.py --normalize-to 0.179.0  # workflow-only
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CARGO_TOML = REPO_ROOT / "codex-rs" / "Cargo.toml"
CARGO_LOCK = REPO_ROOT / "codex-rs" / "Cargo.lock"
UPSTREAM_TAGS = (
    "https://api.github.com/repos/openai/codex/git/matching-refs/tags/rust-v"
)
TAG_PREFIX = "rust-v"
STABLE_VERSION = re.compile(r"\d+\.\d+\.\d+")
UPSTREAM_TAG = re.compile(r"rust-v\d+\.\d+\.\d+")
UPSTREAM_COMMIT = re.compile(r"[0-9a-fA-F]{40}")
WORKSPACE_SECTION = re.compile(r"(?ms)^\[workspace\.package\]\n.*?(?=^\[|\Z)")
KONEX_METADATA_SECTION = re.compile(
    r"(?ms)^\[workspace\.metadata\.konex\]\n.*?(?=^\[|\Z)"
)
PACKAGE_BLOCK = re.compile(r"(?ms)^\[\[package\]\]\n.*?(?=^\[\[package\]\]\n|\Z)")


def fetch_json(url: str, headers: dict[str, str]) -> object:
    for attempt in range(1, 4):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except (urllib.error.URLError, http.client.HTTPException) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                raise
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def latest_release_version() -> str:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "version-sync",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    refs = fetch_json(UPSTREAM_TAGS, headers)
    if not isinstance(refs, list):
        raise SystemExit(f"Unexpected GitHub tag response for {UPSTREAM_TAGS}")

    versions: list[str] = []
    tag_prefix = f"refs/tags/{TAG_PREFIX}"
    for entry in refs:
        if not isinstance(entry, dict):
            continue
        ref = entry.get("ref", "")
        if not isinstance(ref, str) or not ref.startswith(tag_prefix):
            continue
        version = ref[len(tag_prefix) :]
        if STABLE_VERSION.fullmatch(version):
            versions.append(version)

    if not versions:
        raise SystemExit("No stable rust-v release found upstream")
    return max(versions, key=version_key)


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def bump_patch(version: str) -> str:
    if not STABLE_VERSION.fullmatch(version):
        raise ValueError(f"invalid stable version: {version}")
    major, minor, patch = version_key(version)
    return f"{major}.{minor}.{patch + 1}"


def next_workspace_version(current: str, upstream: str) -> str:
    """Return a Konex version that is strictly newer than ``current``."""

    if not STABLE_VERSION.fullmatch(upstream):
        raise ValueError(f"invalid stable upstream version: {upstream}")
    if version_key(upstream) > version_key(current):
        return upstream
    return bump_patch(current)


def resolve_sync_target(current: str, upstream: str) -> str:
    """Return the higher of the current Konex version and upstream version."""

    if not STABLE_VERSION.fullmatch(current):
        raise ValueError(f"invalid stable workspace version: {current}")
    if not STABLE_VERSION.fullmatch(upstream):
        raise ValueError(f"invalid stable upstream version: {upstream}")
    if version_key(upstream) > version_key(current):
        return upstream
    return current


def workspace_version(text: str) -> str:
    section = WORKSPACE_SECTION.search(text)
    if section is None:
        raise SystemExit(f"Missing [workspace.package] in {CARGO_TOML}")
    match = re.search(r'(?m)^version = "([^"]+)"$', section.group(0))
    if match is None:
        raise SystemExit(f"Missing version in [workspace.package] in {CARGO_TOML}")
    return match.group(1)


def set_workspace_version(text: str, version: str) -> str:
    section = WORKSPACE_SECTION.search(text)
    assert section is not None  # workspace_version() already validated this.
    updated = re.sub(
        r'(?m)^version = "[^"]+"$',
        f'version = "{version}"',
        section.group(0),
        count=1,
    )
    return text[: section.start()] + updated + text[section.end() :]


def upstream_sync_state(text: str) -> tuple[str | None, str | None]:
    section = KONEX_METADATA_SECTION.search(text)
    if section is None:
        return None, None
    block = section.group(0)
    tag_match = re.search(r'(?m)^synced_upstream_tag = "([^"]+)"\s*$', block)
    commit_match = re.search(
        r'(?m)^synced_upstream_commit = "([0-9a-fA-F]{40})"\s*$', block
    )
    tag = tag_match.group(1) if tag_match else None
    commit = commit_match.group(1).lower() if commit_match else None
    return tag, commit


def validate_upstream_sync_state(tag: str, commit: str) -> tuple[str, str]:
    if not UPSTREAM_TAG.fullmatch(tag):
        raise ValueError(f"invalid upstream tag: {tag}")
    if not UPSTREAM_COMMIT.fullmatch(commit):
        raise ValueError(f"invalid upstream commit: {commit}")
    return tag, commit.lower()


def set_upstream_sync_state(text: str, tag: str, commit: str) -> str:
    tag, commit = validate_upstream_sync_state(tag, commit)
    block = (
        "[workspace.metadata.konex]\n"
        f'synced_upstream_tag = "{tag}"\n'
        f'synced_upstream_commit = "{commit}"\n'
    )
    section = KONEX_METADATA_SECTION.search(text)
    if section is not None:
        separator = "\n" if section.end() < len(text) else ""
        return text[: section.start()] + block + separator + text[section.end() :]
    return text.rstrip() + "\n\n" + block


def set_lock_workspace_versions(text: str, version: str) -> tuple[str, int]:
    """Set workspace package versions in Cargo.lock; external crates keep their source."""

    changed = 0

    def bump(match: re.Match[str]) -> str:
        nonlocal changed
        block = match.group(0)
        if re.search(r"(?m)^source = ", block):
            return block
        updated = re.sub(
            r'(?m)^version = "[^"]+"$',
            f'version = "{version}"',
            block,
            count=1,
        )
        if updated != block:
            changed += 1
        return updated

    return PACKAGE_BLOCK.sub(bump, text), changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        help="target version (default: catch up to latest upstream without lowering)",
    )
    parser.add_argument(
        "--normalize-to",
        metavar="VERSION",
        help=(
            "internal workflow-only: normalize workspace and Cargo.lock "
            "versions without changing upstream metadata"
        ),
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when the workspace is behind target or metadata mismatches",
    )
    parser.add_argument(
        "--print-latest",
        action="store_true",
        help="print the latest stable upstream rust-v version and exit",
    )
    parser.add_argument(
        "--print-current",
        action="store_true",
        help="print the current workspace version and exit",
    )
    parser.add_argument(
        "--print-synced-upstream-tag",
        action="store_true",
        help="print the recorded upstream tag and exit",
    )
    parser.add_argument(
        "--print-synced-upstream-commit",
        action="store_true",
        help="print the recorded upstream commit and exit",
    )
    parser.add_argument(
        "--next-version",
        metavar="UPSTREAM_VERSION",
        help="print the next strictly newer Konex version for an upstream version",
    )
    parser.add_argument(
        "--upstream-tag",
        help="record the imported upstream rust-vX.Y.Z tag",
    )
    parser.add_argument(
        "--upstream-commit",
        help="record the imported upstream commit SHA",
    )
    args = parser.parse_args()

    if args.print_latest:
        print(latest_release_version())
        return 0

    toml_text = CARGO_TOML.read_text(encoding="utf-8")

    if args.print_current:
        print(workspace_version(toml_text))
        return 0

    if args.print_synced_upstream_tag:
        tag, _ = upstream_sync_state(toml_text)
        print(tag or "")
        return 0

    if args.print_synced_upstream_commit:
        _, commit = upstream_sync_state(toml_text)
        print(commit or "")
        return 0

    current = workspace_version(toml_text)

    if args.normalize_to is not None:
        conflicting = [
            flag
            for flag, enabled in (
                ("--version", args.version is not None),
                ("--check", args.check),
                ("--next-version", args.next_version is not None),
                ("--upstream-tag", args.upstream_tag is not None),
                ("--upstream-commit", args.upstream_commit is not None),
            )
            if enabled
        ]
        if conflicting:
            parser.error(
                "--normalize-to cannot be combined with " + ", ".join(conflicting)
            )
        target = args.normalize_to
        if not STABLE_VERSION.fullmatch(target):
            parser.error(f"invalid normalize version: {target}")

        new_toml = toml_text
        version_changed = current != target
        if version_changed:
            new_toml = set_workspace_version(new_toml, target)
        lock_text = CARGO_LOCK.read_text(encoding="utf-8")
        updated_lock, lock_changes = set_lock_workspace_versions(lock_text, target)
        lock_changed = updated_lock != lock_text

        if not version_changed and not lock_changed:
            print(f"Workspace version is already normalized to {target}")
            return 0

        if new_toml != toml_text:
            CARGO_TOML.write_text(new_toml, encoding="utf-8")
        if lock_changed:
            CARGO_LOCK.write_text(updated_lock, encoding="utf-8")
        if version_changed:
            print(
                f"Normalized workspace version {current} -> {target} "
                f"({lock_changes} Cargo.lock entries)"
            )
        else:
            print(f"Normalized {lock_changes} Cargo.lock entries to {target}")
        return 0

    if args.next_version:
        if not STABLE_VERSION.fullmatch(args.next_version):
            parser.error(f"invalid upstream version: {args.next_version}")
        print(next_workspace_version(current, args.next_version))
        return 0

    if bool(args.upstream_tag) != bool(args.upstream_commit):
        parser.error("--upstream-tag and --upstream-commit must be provided together")

    new_tag, new_commit = upstream_sync_state(toml_text)
    if args.upstream_tag and args.upstream_commit:
        try:
            new_tag, new_commit = validate_upstream_sync_state(
                args.upstream_tag, args.upstream_commit
            )
        except ValueError as error:
            parser.error(str(error))

    upstream_version = None
    if args.version:
        target = args.version
        if not STABLE_VERSION.fullmatch(target):
            parser.error(f"invalid version: {target}")
        if version_key(target) < version_key(current):
            parser.error(
                f"refusing to lower workspace version {current} to {target}"
            )
    else:
        upstream_version = latest_release_version()
        try:
            target = resolve_sync_target(current, upstream_version)
        except ValueError as error:
            parser.error(str(error))

    if args.check:
        errors = []
        if current != target:
            if args.version:
                errors.append(f"workspace version {current} is not {target}")
            else:
                errors.append(
                    f"workspace version {current} is behind upstream {upstream_version}"
                )
        lock_text = CARGO_LOCK.read_text(encoding="utf-8")
        _, lock_changes = set_lock_workspace_versions(lock_text, target)
        if lock_changes:
            errors.append(
                f"Cargo.lock has {lock_changes} workspace package version(s) "
                f"that are not {target}"
            )
        if args.upstream_tag and args.upstream_commit:
            synced_tag, synced_commit = upstream_sync_state(toml_text)
            if synced_tag != new_tag or synced_commit != new_commit:
                errors.append(
                    "recorded upstream sync "
                    f"{synced_tag or 'none'}@{synced_commit or 'none'} is not "
                    f"{new_tag}@{new_commit}"
                )
        if errors:
            for error in errors:
                print(error, file=sys.stderr)
            return 1
        version_message = (
            f"Workspace version is {target}"
            if args.version
            else f"Workspace version {current} satisfies upstream {upstream_version}"
        )
        print(
            version_message
            + (f" and upstream sync is {new_tag}@{new_commit}" if new_tag else "")
        )
        return 0

    new_toml = toml_text
    version_changed = current != target
    state_changed = (new_tag, new_commit) != upstream_sync_state(toml_text)
    lock_text = CARGO_LOCK.read_text(encoding="utf-8")
    updated_lock, lock_changes = set_lock_workspace_versions(lock_text, target)
    lock_changed = updated_lock != lock_text

    if version_changed:
        new_toml = set_workspace_version(new_toml, target)
    if state_changed and new_tag and new_commit:
        new_toml = set_upstream_sync_state(new_toml, new_tag, new_commit)

    if new_toml == toml_text and not lock_changed:
        if upstream_version:
            print(
                f"Workspace version {current} already satisfies upstream {upstream_version}"
            )
        else:
            print(f"Workspace version and upstream sync state already match ({target})")
        return 0

    if new_toml != toml_text:
        CARGO_TOML.write_text(new_toml, encoding="utf-8")
    if lock_changed:
        CARGO_LOCK.write_text(updated_lock, encoding="utf-8")

    if version_changed:
        print(
            f"Updated workspace version {current} -> {target} "
            f"({lock_changes} Cargo.lock entries)"
        )
    elif lock_changed:
        print(f"Updated {lock_changes} Cargo.lock entries to {target}")
    if state_changed and new_tag and new_commit:
        print(f"Recorded upstream sync {new_tag}@{new_commit}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
