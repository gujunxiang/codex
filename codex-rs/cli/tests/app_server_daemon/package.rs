//! Real package installation and replacement through the daemon CLI.
//! Keep these I/O-heavy cases separate from ordinary lifecycle coverage.
#![cfg(unix)]

mod support;

use anyhow::Context;
use anyhow::Result;
use anyhow::ensure;
use pretty_assertions::assert_eq;
use serde_json::Value;
use std::path::PathBuf;
use support::TestDaemon;
use support::wait_for_exit;

fn packaged_daemon_launch(action: &str) -> Result<()> {
    let mut daemon = TestDaemon::new()?;
    let standalone = daemon.home.path().join("packages/konex/standalone");
    let package = standalone.join("releases/caller");
    let prepared = daemon
        .home
        .path()
        .join("packages/konex/app-server-daemon/current/bin/konex");
    for directory in ["bin", "codex-path", "codex-resources"] {
        std::fs::create_dir_all(package.join(directory))?;
    }
    // Reuse the prepared (and on Intel macOS, translated) executable. The installer
    // still makes an independent copy; only fixture setup shares this inode.
    std::fs::hard_link(&prepared, package.join("bin/konex"))?;
    daemon.codex = package.join("bin/konex");
    for helper in [
        "bin/konex-code-mode-host",
        "codex-path/rg",
        "codex-resources/bwrap",
    ] {
        codex_utils_cargo_bin::write_executable(&package.join(helper), "runtime fixture")?;
    }
    let target = format!(
        "{}-{}",
        std::env::consts::ARCH,
        if cfg!(target_os = "macos") {
            "apple-darwin"
        } else if cfg!(target_env = "gnu") {
            "unknown-linux-gnu"
        } else {
            "unknown-linux-musl"
        }
    );
    std::fs::write(
        package.join("codex-package.json"),
        serde_json::to_vec(&serde_json::json!({
            "version": env!("CARGO_PKG_VERSION"), "target": target, "entrypoint": "bin/konex"
        }))?,
    )?;
    std::os::unix::fs::symlink(PathBuf::from("releases/caller"), standalone.join("current"))?;
    let cli_selection = standalone.join("current").canonicalize()?;
    std::fs::remove_dir_all(daemon.home.path().join("packages/konex/app-server-daemon"))?;
    let state = daemon.home.path().join("konex/app-server-daemon");
    std::fs::remove_file(state.join("daemon.stderr.log"))?;
    if action == "start" {
        for log in ["daemon.stderr.log", "daemon-updater.stderr.log"] {
            std::fs::write(state.join(log), b"previous launch")?;
        }
    }
    std::fs::write(
        state.join("settings.json"),
        br#"{"shutdownGraceSeconds":0}"#,
    )?;
    let cli_before = daemon.codex.canonicalize()?;
    let result = daemon
        .command()
        .args(["app-server", "daemon", action])
        .output()
        .context("failed to launch packaged daemon fixture")?;
    ensure!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert!(String::from_utf8_lossy(&result.stderr).contains("Installing daemon from CLI version"),);
    let output: Value = serde_json::from_slice(&result.stdout)?;
    let dedicated = daemon
        .home
        .path()
        .canonicalize()?
        .join("packages/konex/app-server-daemon");
    let initial_root = &dedicated;
    let initial_pid_file = "daemon.pid";
    assert_eq!(
        output["managedCodexPath"],
        initial_root
            .canonicalize()?
            .join("current/bin/konex")
            .to_str()
            .context("managed path is not UTF-8")?
    );
    assert_eq!(daemon.codex.canonicalize()?, cli_before);
    assert_eq!(standalone.join("current").canonicalize()?, cli_selection);
    assert!(state.join(initial_pid_file).exists());
    assert!(!state.join("app-server-updater.pid").exists());
    if action == "start" {
        let initial_current = initial_root.join("current");
        let current = dedicated.join("current");
        let original = initial_current.canonicalize()?;
        let original_pid = daemon.pid(initial_pid_file)?;
        let settings_before = std::fs::read(state.join("settings.json"))?;
        let refused = daemon
            .command()
            .args(["app-server", "daemon", "update", "--from-cli"])
            .output()?;
        assert!(!refused.status.success());
        assert!(String::from_utf8_lossy(&refused.stderr).contains("rerun with --yes"));
        assert_eq!(daemon.pid(initial_pid_file)?, original_pid);
        assert_eq!(initial_current.canonicalize()?, original);

        std::fs::remove_file(package.join("bin/konex-code-mode-host"))?;
        let invalid = daemon
            .command()
            .args(["app-server", "daemon", "update", "--from-cli", "--yes"])
            .output()?;
        assert!(!invalid.status.success());
        assert_eq!(daemon.pid(initial_pid_file)?, original_pid);
        assert_eq!(initial_current.canonicalize()?, original);
        codex_utils_cargo_bin::write_executable(
            &package.join("bin/konex-code-mode-host"),
            "replacement helper",
        )?;
        let replaced = daemon
            .command()
            .args(["app-server", "daemon", "update", "--from-cli", "--yes"])
            .output()?;
        ensure!(
            replaced.status.success(),
            "{}",
            String::from_utf8_lossy(&replaced.stderr)
        );
        let output: Value = serde_json::from_slice(&replaced.stdout)?;
        assert_eq!(output["status"], "updated");
        assert_ne!(daemon.pid("daemon.pid")?, original_pid);
        wait_for_exit(original_pid)?;
        assert!(!state.join("app-server.pid").exists());
        assert!(!state.join("app-server-updater.pid").exists());
        assert_eq!(
            output["managedCodexPath"],
            current
                .join("bin/konex")
                .to_str()
                .context("managed path is not UTF-8")?
        );
        assert_ne!(current.canonicalize()?, original);
        assert!(!dedicated.join("auto-update-version").exists());
        assert_eq!(std::fs::read(state.join("settings.json"))?, settings_before);
        assert_eq!(
            std::fs::read(current.join("bin/konex-code-mode-host"))?,
            b"replacement helper"
        );
        assert_eq!(
            std::fs::read(original.join("bin/konex-code-mode-host"))?,
            b"runtime fixture"
        );
        assert_eq!(daemon.lifecycle("start")?["status"], "alreadyRunning");
        assert_eq!(daemon.lifecycle("stop")?["status"], "stopped");
        assert_eq!(standalone.join("current").canonicalize()?, cli_selection);
    }
    if action == "bootstrap" {
        assert_eq!(output["autoUpdateEnabled"], false);
    }
    Ok(())
}

#[test]
fn packaged_daemon_start_and_explicit_replacement() -> Result<()> {
    packaged_daemon_launch("start")
}

#[test]
fn packaged_daemon_restart_seeds_local_package() -> Result<()> {
    packaged_daemon_launch("restart")
}

#[test]
fn packaged_daemon_bootstrap_seeds_local_package() -> Result<()> {
    packaged_daemon_launch("bootstrap")
}

#[test]
fn legacy_daemon_package_is_not_adopted() -> Result<()> {
    let temp = tempfile::tempdir()?;
    let home = temp.path().join("home");
    let legacy_packages = [
        home.join("packages/standalone/current/bin/konex"),
        home.join("packages/app-server-daemon/current/bin/konex"),
    ];
    for binary in &legacy_packages {
        std::fs::create_dir_all(binary.parent().context("legacy bin parent")?)?;
        std::fs::write(binary, b"legacy")?;
    }
    let codex = codex_utils_cargo_bin::cargo_bin("konex")?;
    let output = std::process::Command::new(codex)
        .env("CODEX_HOME", &home)
        .args(["app-server", "daemon", "start"])
        .output()?;
    assert!(!output.status.success());
    assert!(
        String::from_utf8_lossy(&output.stderr).contains("this CLI has no complete Konex package")
    );
    assert!(
        !home
            .join("packages/konex/app-server-daemon/current")
            .exists()
    );
    for binary in legacy_packages {
        assert_eq!(std::fs::read(binary)?, b"legacy");
    }
    Ok(())
}
