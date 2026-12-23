# Konex Owns Its Self-Update Channel

Konex binaries already ship with the `konex` name, but their update checks,
installer bootstrap, and doctor commands still trusted OpenAI Codex releases
and package managers. Konex self-update therefore uses
`https://github.com/gujunxiang/codex` as its only **Update Source**, consumes
immutable **Konex Releases** with stable `vX.Y.Z` tags, and replaces only a
**Konex-Managed Installation** on the four targets published by the packaging
workflow.

Updates imported from **Upstream Codex** are **upstream syncs**, not
self-updates, and their progress is tracked independently of the Konex version.
Automatic and default `latest` updates never downgrade. Exact installs and
rollbacks use the installer's explicit `--release X.Y.Z` mode. The daemon/TUI
**Install latest public stable** action is an explicit channel restore and can
select `latest` even when a newer local or pinned build is currently selected.
Package-manager, bare-binary, and legacy installation strategies report that
Konex self-update is unavailable; Homebrew and desktop-app channels are not
consulted, and no upstream OpenAI Codex upgrade command is invoked.
