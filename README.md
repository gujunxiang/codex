<p align="center"><strong>Codex CLI</strong> is a coding agent from OpenAI that runs locally on your computer.
<p align="center">
  <img src="https://github.com/openai/codex/blob/main/.github/codex-cli-splash.png" alt="Codex CLI splash" width="80%" />
</p>
</br>
If you want Codex in your code editor (VS Code, Cursor, Windsurf), <a href="https://developers.openai.com/codex/ide">install in your IDE.</a>
</br>If you want the desktop app experience, run <code>konex app</code> or visit <a href="https://chatgpt.com/codex?app-landing-page=true">the Codex App page</a>.
</br>If you are looking for the <em>cloud-based agent</em> from OpenAI, <strong>Codex Web</strong>, go to <a href="https://chatgpt.com/codex">chatgpt.com/codex</a>.</p>

---

## Quickstart

### Installing and running Konex

Run the following on macOS arm64, Linux x86_64 (glibc 2.35+, such as Ubuntu
22.04+ or Debian 12+), or Linux arm64 (glibc 2.39+, such as Ubuntu 24.04+) to
install Konex:

```shell
curl -fsSL https://github.com/gujunxiang/codex/releases/latest/download/install.sh | sh
```

Run the following on Windows x64 to install Konex:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://github.com/gujunxiang/codex/releases/latest/download/install.ps1 | iex"
```

The installers resolve releases only from `gujunxiang/codex`, verify the
checksums and package layout, and update only Konex-managed installations.
Automatic updates follow the `latest` release and never downgrade. State uses
the first configured value of `KONEX_HOME`, `CODEX_HOME`, or `~/.codex`, so
existing configuration and authentication remain available. Managed packages
live under `<Konex home>/packages/konex/`; managed daemon state and control
sockets stay under `<Konex home>/konex/`, and legacy Codex package/state
directories are left untouched.

Existing installations under the legacy `packages/standalone` or
`packages/app-server-daemon` paths are not migrated or updated by this channel.
Rerun the Konex installer to create a managed installation, then run `konex`;
the old `codex` command and its files remain unchanged.

To install or roll back to an exact release, pass `--release X.Y.Z` to the Unix
installer or `-Release X.Y.Z` to the PowerShell installer.

Then run `konex` to get started. Konex does not use upstream npm/pnpm/bun,
Vite+ (`vp`), or Homebrew `codex` packages for self-updates.

<details>
<summary>You can also go to the <a href="https://github.com/gujunxiang/codex/releases/latest">latest Konex GitHub Release</a> and download an archive for your platform.</summary>

Each release publishes Konex package archives for:

- macOS
  - Apple Silicon/arm64: `konex-package-aarch64-apple-darwin.tar.gz`
- Linux
  - x86_64: `konex-package-x86_64-unknown-linux-gnu.tar.gz`
  - arm64: `konex-package-aarch64-unknown-linux-gnu.tar.gz`
- Windows
  - x86_64: `konex-package-x86_64-pc-windows-msvc.zip`

</details>

### Signing in with your ChatGPT plan

Run `konex` and select **Sign in with ChatGPT**. This lets Konex use your Codex entitlement as part of your Plus, Pro, Business, Edu, or Enterprise plan. [Learn more about what's included in your ChatGPT plan](https://help.openai.com/en/articles/11369540-codex-in-chatgpt).

You can also use Konex with an API key, but this requires [additional setup](https://developers.openai.com/codex/auth#sign-in-with-an-api-key).

## Docs

- [**Codex Documentation**](https://developers.openai.com/codex)
- [**Contributing**](./docs/contributing.md)
- [**Installing & building**](./docs/install.md)
- [**Open source fund**](./docs/open-source-fund.md)

This repository is licensed under the [Apache-2.0 License](LICENSE).
