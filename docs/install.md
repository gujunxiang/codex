## Installing & building

### System requirements

| Requirement                 | Details                                                                                                                                           |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Operating systems           | macOS 12+ (arm64); Linux x86_64 with glibc 2.35+ (Ubuntu 22.04+/Debian 12+); Linux arm64 with glibc 2.39+ (Ubuntu 24.04+); or Windows 11 (x86_64) |
| Git (optional, recommended) | 2.23+ for built-in PR helpers                                                                                                                     |
| RAM                         | 4-GB minimum (8-GB recommended)                                                                                                                   |

### Install and update Konex

Konex is distributed from
[`gujunxiang/codex` releases](https://github.com/gujunxiang/codex/releases).
Install or update a Konex-managed installation on macOS or Linux with:

```bash
curl -fsSL https://github.com/gujunxiang/codex/releases/latest/download/install.sh | sh
```

On Windows x64:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://github.com/gujunxiang/codex/releases/latest/download/install.ps1 | iex"
```

The installers support `aarch64-apple-darwin`,
`aarch64-unknown-linux-gnu`, `x86_64-unknown-linux-gnu`, and
`x86_64-pc-windows-msvc`. They verify release metadata, checksums, package
layout, and the installed binary version. Default and automatic `latest`
updates never downgrade; exact installs and rollbacks use `--release X.Y.Z` on
Unix or `-Release X.Y.Z` on Windows. The daemon/TUI **Install latest public
stable** action explicitly restores the `latest` channel and may replace a
newer local or pinned build with the current latest release.

Konex reads its state root from `KONEX_HOME`, then `CODEX_HOME`, and defaults
to `~/.codex`. The installed command is `konex`. npm, pnpm, bun, Homebrew, bare
binaries, Vite+ (`vp`), and desktop-app update channels are not Konex
self-update channels. Managed packages are isolated under
`<Konex home>/packages/konex/`, so installing or updating Konex does not replace
an upstream Codex package. Managed daemon state and control sockets are isolated
under `<Konex home>/konex/`, so a running legacy Codex daemon is not reused or
modified.

Legacy installations under `<Konex home>/packages/standalone` or
`<Konex home>/packages/app-server-daemon` are neither read nor modified. Rerun
the Konex installer to create a managed installation, then run `konex`; the old
`codex` command remains in place.

To roll back the Unix CLI to an exact release, run:

```bash
curl -fsSL https://github.com/gujunxiang/codex/releases/latest/download/install.sh |
  sh -s -- --release 0.179.0
```

On Windows, download the latest release's `install.ps1` and run
`powershell -ExecutionPolicy Bypass -File .\install.ps1 -Release 0.179.0`.
Explicit release installs are verified but clear the automatic-update marker
until the next `latest` install.

### Build from source

```bash
# Clone the repository and navigate to the root of the Cargo workspace.
git clone https://github.com/gujunxiang/codex.git
cd codex/codex-rs

# Install the Rust toolchain, if necessary.
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
source "$HOME/.cargo/env"
rustup component add rustfmt
rustup component add clippy
# Install helper tools used by the workspace justfile:
cargo install --locked just
# DotSlash fetches pinned development tools such as buildifier on first use.
cargo install --locked dotslash
# Install nextest for the `just test` helper.
cargo install --locked cargo-nextest

# Build Konex.
cargo build

# Launch the TUI with a sample prompt.
cargo run --bin konex -- "explain this codebase to me"

# After making changes, use the root justfile helpers (they default to codex-rs):
just fmt
just fix -p <crate-you-touched>

# Run the relevant tests (project-specific is fastest), for example:
just test -p codex-tui
# `just test` runs the test suite via nextest:
just test
# Avoid `--all-features` for routine local runs because it increases build
# time and `target/` disk usage by compiling additional feature combinations.
```

## Tracing / verbose logging

Konex is written in Rust, so it honors the `RUST_LOG` environment variable to configure its logging behavior.

By default, each TUI launch writes its own plaintext diagnostics under `$CODEX_HOME/log/tui/`. Each run keeps its two most recent files, up to 1 MiB each. At startup the TUI removes runs that have been inactive for 72 hours. These files exclude embedded app-server events and spans and use a fixed filter, so `RUST_LOG=off` does not disable them.

Setting `log_dir` moves these files to `<log_dir>/tui/` and enables an additional `codex-tui.log` that honors `RUST_LOG`.

```bash
konex -c log_dir=./.codex-log
tail -F ./.codex-log/codex-tui.log
```

The non-interactive mode (`konex exec`) defaults to `RUST_LOG=error`, but messages are printed inline, so there is no need to monitor a separate file.

See the Rust documentation on [`RUST_LOG`](https://docs.rs/env_logger/latest/env_logger/#enabling-logging) for more information on the configuration options.
