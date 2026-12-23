#[cfg(any(not(debug_assertions), test))]
use codex_install_context::InstallContext;
#[cfg(any(not(debug_assertions), test))]
use codex_install_context::InstallMethod;
#[cfg(any(not(debug_assertions), test))]
use codex_install_context::StandalonePlatform;

const STANDALONE_UNIX_UPDATE_COMMAND: &str = concat!(
    r#"s=$(curl -fsSL https://github.com/gujunxiang/codex/releases/latest/download/install.sh) && "#,
    "KONEX_RELEASE=latest CODEX_RELEASE=latest ",
    "KONEX_NON_INTERACTIVE=1 CODEX_NON_INTERACTIVE=1 ",
    r#"KONEX_SELF_UPDATE=1 eval "$s""#,
);
const STANDALONE_WINDOWS_UPDATE_COMMAND: &str = concat!(
    "$env:KONEX_RELEASE='latest';$env:CODEX_RELEASE='latest';",
    "$env:KONEX_NON_INTERACTIVE='1';$env:CODEX_NON_INTERACTIVE='1';",
    "$env:KONEX_SELF_UPDATE='1';",
    "irm https://github.com/gujunxiang/codex/releases/latest/download/install.ps1 | iex",
);

/// Update action the CLI should perform after the TUI exits.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum UpdateAction {
    /// Replace the local daemon after restoring the terminal.
    Daemon(DaemonUpdateSource),
    /// Update via the standalone Unix installer.
    StandaloneUnix,
    /// Update via the standalone Windows installer.
    StandaloneWindows,
}

impl UpdateAction {
    #[cfg(any(not(debug_assertions), test))]
    pub(crate) fn from_install_context(context: &InstallContext) -> Option<Self> {
        if !context.supports_konex_self_update() {
            return None;
        }
        match &context.method {
            InstallMethod::Standalone { platform, .. } => Some(match platform {
                StandalonePlatform::Unix => UpdateAction::StandaloneUnix,
                StandalonePlatform::Windows => UpdateAction::StandaloneWindows,
            }),
            InstallMethod::Npm
            | InstallMethod::Bun
            | InstallMethod::VitePlus
            | InstallMethod::Pnpm
            | InstallMethod::Brew
            | InstallMethod::Other => None,
        }
    }

    /// Returns the list of command-line arguments for invoking the update.
    pub fn command_args(self) -> (&'static str, &'static [&'static str]) {
        match self {
            UpdateAction::Daemon(source) => ("konex", source.command_args()),
            UpdateAction::StandaloneUnix => ("sh", &["-c", STANDALONE_UNIX_UPDATE_COMMAND]),
            UpdateAction::StandaloneWindows => (
                "powershell",
                &[
                    "-ExecutionPolicy",
                    "Bypass",
                    "-c",
                    STANDALONE_WINDOWS_UPDATE_COMMAND,
                ],
            ),
        }
    }

    /// Returns string representation of the command-line arguments for invoking the update.
    pub fn command_str(self) -> String {
        let (command, args) = self.command_args();
        shlex::try_join(std::iter::once(command).chain(args.iter().copied()))
            .unwrap_or_else(|_| format!("{command} {}", args.join(" ")))
    }

    /// Returns a concise command users can run to repeat this update.
    pub fn display_command(self) -> String {
        match self {
            UpdateAction::StandaloneUnix | UpdateAction::StandaloneWindows => {
                "konex update".to_string()
            }
            UpdateAction::Daemon(_) => self.command_str(),
        }
    }
}

#[cfg(not(debug_assertions))]
pub fn get_update_action() -> Option<UpdateAction> {
    UpdateAction::from_install_context(InstallContext::current())
}

#[cfg(test)]
mod tests {
    use super::*;
    use codex_install_context::current_konex_update_target;
    use codex_utils_absolute_path::AbsolutePathBuf;
    use pretty_assertions::assert_eq;

    fn konex_managed_context(platform: StandalonePlatform) -> (tempfile::TempDir, InstallContext) {
        let home = tempfile::tempdir().expect("temporary Konex home");
        let release_dir = home
            .path()
            .join("packages/konex/standalone/releases/0.179.1-test");
        let bin_dir = release_dir.join("bin");
        let resources_dir = release_dir.join("codex-resources");
        let path_dir = release_dir.join("codex-path");
        std::fs::create_dir_all(&bin_dir).expect("bin directory");
        std::fs::create_dir_all(&resources_dir).expect("resources directory");
        std::fs::create_dir_all(&path_dir).expect("path directory");
        let entrypoint = if cfg!(windows) {
            "bin/konex.exe"
        } else {
            "bin/konex"
        };
        std::fs::write(release_dir.join(entrypoint), "").expect("Konex executable");
        std::fs::write(
            release_dir.join("codex-package.json"),
            serde_json::json!({
                "layoutVersion": 1,
                "version": env!("CARGO_PKG_VERSION"),
                "target": current_konex_update_target()
                    .unwrap_or(codex_install_context::KONEX_SUPPORTED_UPDATE_TARGETS[0]),
                "variant": "codex",
                "entrypoint": entrypoint,
            })
            .to_string(),
        )
        .expect("package metadata");
        let release_dir =
            AbsolutePathBuf::from_absolute_path(release_dir.canonicalize().unwrap()).unwrap();
        let bin_dir = AbsolutePathBuf::from_absolute_path(bin_dir.canonicalize().unwrap()).unwrap();
        let resources_dir =
            AbsolutePathBuf::from_absolute_path(resources_dir.canonicalize().unwrap()).unwrap();
        let path_dir =
            AbsolutePathBuf::from_absolute_path(path_dir.canonicalize().unwrap()).unwrap();
        (
            home,
            InstallContext {
                method: InstallMethod::Standalone {
                    platform,
                    release_dir: release_dir.clone(),
                    resources_dir: Some(resources_dir.clone()),
                },
                package_layout: Some(codex_install_context::CodexPackageLayout {
                    package_dir: release_dir,
                    bin_dir,
                    resources_dir: Some(resources_dir),
                    path_dir: Some(path_dir),
                }),
            },
        )
    }

    #[test]
    fn maps_install_context_to_update_action() {
        for method in [
            InstallMethod::Other,
            InstallMethod::Npm,
            InstallMethod::Bun,
            InstallMethod::Pnpm,
            InstallMethod::VitePlus,
            InstallMethod::Brew,
        ] {
            assert_eq!(
                UpdateAction::from_install_context(&InstallContext {
                    method,
                    package_layout: None,
                }),
                None
            );
        }

        let (_unix_home, unix_context) = konex_managed_context(StandalonePlatform::Unix);
        let expected_unix = current_konex_update_target().map(|_| UpdateAction::StandaloneUnix);
        assert_eq!(
            UpdateAction::from_install_context(&unix_context),
            expected_unix
        );
        let (_windows_home, windows_context) = konex_managed_context(StandalonePlatform::Windows);
        let expected_windows =
            current_konex_update_target().map(|_| UpdateAction::StandaloneWindows);
        assert_eq!(
            UpdateAction::from_install_context(&windows_context),
            expected_windows
        );
    }

    #[test]
    fn legacy_standalone_install_does_not_enable_konex_self_update() {
        let home = tempfile::tempdir().expect("temporary home");
        let release_dir = home
            .path()
            .join("packages/standalone/releases/0.179.1-test");
        std::fs::create_dir_all(release_dir.join("bin")).expect("bin");
        std::fs::write(release_dir.join("bin/konex"), "").expect("binary");
        std::fs::write(
            release_dir.join("codex-package.json"),
            serde_json::json!({
                "version": "0.179.1",
                "target": current_konex_update_target()
                    .unwrap_or(codex_install_context::KONEX_SUPPORTED_UPDATE_TARGETS[0]),
                "entrypoint": "bin/konex",
            })
            .to_string(),
        )
        .expect("metadata");
        let release_dir =
            AbsolutePathBuf::from_absolute_path(release_dir.canonicalize().unwrap()).unwrap();
        let bin_dir = release_dir.join("bin");
        let context = InstallContext {
            method: InstallMethod::Standalone {
                platform: StandalonePlatform::Unix,
                release_dir: release_dir.clone(),
                resources_dir: None,
            },
            package_layout: Some(codex_install_context::CodexPackageLayout {
                package_dir: release_dir,
                bin_dir,
                resources_dir: None,
                path_dir: None,
            }),
        };
        assert_eq!(UpdateAction::from_install_context(&context), None);
    }

    #[test]
    fn standalone_windows_update_command_reruns_latest_installer() {
        assert_eq!(
            UpdateAction::StandaloneWindows.command_args(),
            (
                "powershell",
                &[
                    "-ExecutionPolicy",
                    "Bypass",
                    "-c",
                    "$env:KONEX_RELEASE='latest';$env:CODEX_RELEASE='latest';$env:KONEX_NON_INTERACTIVE='1';$env:CODEX_NON_INTERACTIVE='1';$env:KONEX_SELF_UPDATE='1';irm https://github.com/gujunxiang/codex/releases/latest/download/install.ps1 | iex"
                ][..],
            )
        );
    }

    #[test]
    fn standalone_update_prompts_use_the_cli_update_command() {
        assert_eq!(
            UpdateAction::StandaloneUnix.display_command(),
            "konex update"
        );
        assert_eq!(
            UpdateAction::StandaloneWindows.display_command(),
            "konex update"
        );
        assert_eq!(
            UpdateAction::Daemon(DaemonUpdateSource::PublicStable).display_command(),
            "konex app-server daemon update"
        );
    }

    #[cfg(unix)]
    #[test]
    fn standalone_unix_update_forces_latest_and_noninteractive() {
        use std::os::unix::fs::PermissionsExt;

        let temp = tempfile::tempdir().expect("temporary directory");
        let curl = temp.path().join("curl");
        std::fs::write(
            &curl,
            r#"#!/bin/sh
cat <<'EOF'
set -eu
test "$KONEX_RELEASE" = latest
test "$CODEX_RELEASE" = latest
test "$KONEX_NON_INTERACTIVE" = 1
test "$CODEX_NON_INTERACTIVE" = 1
test "$KONEX_SELF_UPDATE" = 1
EOF
"#,
        )
        .expect("fake curl");
        std::fs::set_permissions(&curl, std::fs::Permissions::from_mode(0o755))
            .expect("executable fake curl");

        let (command, args) = UpdateAction::StandaloneUnix.command_args();
        let output = std::process::Command::new(command)
            .args(args)
            .env_clear()
            .env("HOME", temp.path())
            .env("PATH", format!("{}:/usr/bin:/bin", temp.path().display()))
            .env("KONEX_RELEASE", "0.170.0")
            .env("CODEX_RELEASE", "0.170.0")
            .env("KONEX_NON_INTERACTIVE", "0")
            .env("CODEX_NON_INTERACTIVE", "0")
            .output()
            .expect("run standalone Unix update command");

        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
    }

    #[cfg(unix)]
    #[test]
    fn standalone_unix_update_fails_when_installer_download_fails() {
        let (command, args) = UpdateAction::StandaloneUnix.command_args();
        let offline_command =
            args[1].replace("https://github.com/gujunxiang/codex", "file:///dev/null");
        assert_ne!(offline_command, args[1], "installer URL must be replaced");
        let output = std::process::Command::new(command)
            .args([args[0], &offline_command])
            .env_clear()
            .env("HOME", "/dev/null")
            .env("PATH", "/usr/bin:/bin")
            .output()
            .expect("run standalone Unix update command");

        assert!(!output.status.success(), "{output:?}");
    }
}

/// Package source explicitly selected by the user in the daemon menu.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DaemonUpdateSource {
    PublicStable,
    ThisCli,
}

impl DaemonUpdateSource {
    pub fn command_args(self) -> &'static [&'static str] {
        match self {
            Self::PublicStable => &["app-server", "daemon", "update"],
            Self::ThisCli => &["app-server", "daemon", "update", "--from-cli", "--yes"],
        }
    }
}
