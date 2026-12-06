#!/usr/bin/env python3
"""Align the workspace version with an upstream Codex release.

Upstream keeps ``codex-rs/Cargo.toml`` at 0.0.0 on main and only carries a real
version on ``rust-vX.Y.Z`` release tags, so merging upstream never brings a
usable version into this fork. Run this after an upstream release to point the
workspace (and the workspace entries in Cargo.lock) at the release we ship.

Usage::

    python3 scripts/sync_upstream_version.py              # latest stable rust-v*
    python3 scripts/sync_upstream_version.py --version 0.175.0
    python3 scripts/sync_upstream_version.py --check      # non-zero if behind
    python3 scripts/sync_upstream_version.py --print-latest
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
WORKSPACE_SECTION = re.compile(r"(?ms)^\[workspace\.package\]\n.*?(?=^\[|\Z)")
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


def bump_lock_entries(text: str, old: str, new: str) -> tuple[str, int]:
    """Bump workspace packages in Cargo.lock; external crates keep their source."""

    changed = 0

    def bump(match: re.Match[str]) -> str:
        nonlocal changed
        block = match.group(0)
        if re.search(r"(?m)^source = ", block):
            return block
        updated = re.sub(
            rf'(?m)^version = "{re.escape(old)}"$',
            f'version = "{new}"',
            block,
            count=1,
        )
        if updated != block:
            changed += 1
        return updated

    return PACKAGE_BLOCK.sub(bump, text), changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="target version (default: latest upstream)")
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when the workspace is not on the target version",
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
    args = parser.parse_args()

    if args.print_latest:
        print(latest_release_version())
        return 0

    if args.print_current:
        print(workspace_version(CARGO_TOML.read_text(encoding="utf-8")))
        return 0

    target = args.version or latest_release_version()
    if not STABLE_VERSION.fullmatch(target):
        parser.error(f"invalid version: {target}")

    toml_text = CARGO_TOML.read_text(encoding="utf-8")
    current = workspace_version(toml_text)

    if current == target:
        print(f"Workspace version already matches upstream ({target})")
        return 0

    if args.check:
        print(
            f"Workspace version {current} is not upstream {target}",
            file=sys.stderr,
        )
        return 1

    lock_text = CARGO_LOCK.read_text(encoding="utf-8")
    updated_lock, changed = bump_lock_entries(lock_text, current, target)

    CARGO_TOML.write_text(set_workspace_version(toml_text, target), encoding="utf-8")
    CARGO_LOCK.write_text(updated_lock, encoding="utf-8")
    print(
        f"Updated workspace version {current} -> {target} "
        f"({changed} Cargo.lock entries)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
