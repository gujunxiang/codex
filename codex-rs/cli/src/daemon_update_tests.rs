#![cfg(test)]

use super::*;
use codex_exec_server::CODEX_EXEC_SERVER_URL_ENV_VAR;
use codex_login::CODEX_ACCESS_TOKEN_ENV_VAR;
use codex_protocol::shell_environment::OPENAI_FEDERATION_RULE_ID_ENV_VAR;
use codex_tui::DaemonUpdateSource;
use predicates::str::contains;
use pretty_assertions::assert_eq;
use std::os::unix::fs::PermissionsExt;

#[tokio::test]
async fn package_update_runs_outside_the_project() -> anyhow::Result<()> {
    const CHILD: &str = "CODEX_TEST_PACKAGE_UPDATE_CHILD";
    if std::env::var_os(CHILD).is_some() {
        return update_cli_and_daemon(UpdateAction::StandaloneUnix, &CliConfigOverrides::default())
            .await;
    }

    let project = tempfile::tempdir()?;
    let bin = tempfile::tempdir()?;
    codex_utils_cargo_bin::write_executable(
        &bin.path().join("curl"),
        "#!/bin/sh\npwd -P > \"$0.cwd\"\necho :\n",
    )?;
    let path = format!("{}:/usr/bin:/bin", bin.path().display());
    let mut command = assert_cmd::Command::new(std::env::current_exe()?);
    command
        .args([
            "--exact",
            "daemon_update_tests::package_update_runs_outside_the_project",
        ])
        .current_dir(project.path())
        .env_clear()
        .env("CODEX_HOME", project.path().join("missing"))
        .env("TMPDIR", project.path())
        .env("PATH", path)
        .env(CHILD, "1")
        .arg("--nocapture");
    command.assert().success();
    command.env("CODEX_HOME", project.path()).assert().success();

    let cwd = std::fs::read_to_string(bin.path().join("curl.cwd"))?;
    assert!(!std::path::Path::new(cwd.trim_end()).starts_with(project.path().canonicalize()?));

    let root = project.path().join("packages/konex/app-server-daemon");
    let Some(target) = codex_install_context::current_konex_update_target() else {
        return Ok(());
    };
    let release = format!("1.0.0-{target}");
    let selected = root.join("releases").join(&release);
    std::fs::create_dir_all(selected.join("bin"))?;
    std::fs::write(selected.join("bin/konex"), "")?;
    std::os::unix::fs::symlink(selected, root.join("current"))?;
    command.assert().success().stderr(contains("pinned"));

    std::fs::write(root.join("auto-update-version"), &release)?;
    let state = project.path().join("konex/app-server-daemon");
    std::fs::create_dir_all(&state)?;
    let settings = state.join("settings.json");
    std::fs::write(&settings, r#"{"updater":{"autoUpdateEnabled":false}}"#)?;
    command
        .assert()
        .success()
        .stderr(contains("automatic updates are disabled"));

    // Excluded shells should skip even a broken daemon configuration.
    std::fs::write(&settings, "{invalid")?;
    for (key, value, reason) in [
        (
            CODEX_ACCESS_TOKEN_ENV_VAR,
            "test",
            "CODEX_ACCESS_TOKEN is set",
        ),
        (
            CODEX_EXEC_SERVER_URL_ENV_VAR,
            "none",
            "CODEX_EXEC_SERVER_URL is set",
        ),
        (
            OPENAI_FEDERATION_RULE_ID_ENV_VAR,
            "rule-test",
            "workload identity",
        ),
    ] {
        command
            .env(key, value)
            .assert()
            .success()
            .stdout(contains("Update ran successfully"))
            .stderr(contains(reason));
        command.env_remove(key);
    }

    // Fail configuration loading before any network request.
    std::fs::remove_file(settings)?;
    std::fs::write(project.path().join("config.toml"), "[invalid")?;
    command
        .assert()
        .failure()
        .stderr(contains("CLI update succeeded"))
        .stderr(contains("konex app-server daemon update"))
        .stderr(contains("/daemon"))
        .stderr(contains("konex app-server daemon start"));
    Ok(())
}

#[tokio::test]
async fn standalone_update_absolutizes_relative_homes_before_changing_cwd() -> anyhow::Result<()> {
    const CHILD: &str = "CODEX_TEST_ABSOLUTE_UPDATE_HOME_CHILD";
    const OUTPUT: &str = "CODEX_TEST_ABSOLUTE_UPDATE_HOME_OUTPUT";
    if std::env::var_os(CHILD).is_some() {
        return run_update_action(UpdateAction::StandaloneUnix, /*cli_executable*/ None);
    }

    let project = tempfile::tempdir()?;
    let bin = tempfile::tempdir()?;
    let output_path = bin.path().join("curl-output");
    std::fs::create_dir_all(project.path().join("home"))?;
    std::fs::create_dir_all(project.path().join("codex-home"))?;
    std::fs::create_dir_all(project.path().join("other-home"))?;
    codex_utils_cargo_bin::write_executable(
        &bin.path().join("curl"),
        r#"#!/bin/sh
{ pwd -P; printf '%s\n' "$KONEX_HOME" "$CODEX_HOME"; } > "$CODEX_TEST_ABSOLUTE_UPDATE_HOME_OUTPUT"
echo :
"#,
    )?;
    let path = format!("{}:/usr/bin:/bin", bin.path().display());
    let project_path = std::path::absolute(project.path())?;
    for (konex_home, codex_home, expected_home) in [
        (Some("home"), None, project_path.join("home")),
        (None, Some("codex-home"), project_path.join("codex-home")),
        (Some("home"), Some("other-home"), project_path.join("home")),
    ] {
        let mut command = assert_cmd::Command::new(std::env::current_exe()?);
        command
            .args([
                "--exact",
                "daemon_update_tests::standalone_update_absolutizes_relative_homes_before_changing_cwd",
                "--nocapture",
            ])
            .current_dir(project.path())
            .env_clear()
            .env("PATH", &path)
            .env("TMPDIR", project.path())
            .env(OUTPUT, &output_path)
            .env(CHILD, "1");
        if let Some(konex_home) = konex_home {
            command.env("KONEX_HOME", konex_home);
        }
        if let Some(codex_home) = codex_home {
            command.env("CODEX_HOME", codex_home);
        }
        command.assert().success();
        let output = std::fs::read_to_string(&output_path)?;
        let actual: Vec<_> = output.lines().collect();
        let expected_home = expected_home.to_string_lossy().into_owned();
        assert_eq!(
            actual,
            vec!["/", expected_home.as_str(), expected_home.as_str()]
        );
    }
    Ok(())
}

#[test]
fn daemon_handoff_uses_selected_executable_and_propagates_failure() -> anyhow::Result<()> {
    let dir = tempfile::tempdir()?;
    let executable = dir.path().join("launching CLI");
    let receipt = dir.path().join("launching CLI.args");
    codex_utils_cargo_bin::write_executable(
        &executable,
        "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$0.args\"\n",
    )?;
    std::fs::set_permissions(&executable, std::fs::Permissions::from_mode(/*mode*/ 0o700))?;
    for (source, expected) in [
        (
            DaemonUpdateSource::PublicStable,
            "app-server\ndaemon\nupdate\n",
        ),
        (
            DaemonUpdateSource::ThisCli,
            "app-server\ndaemon\nupdate\n--from-cli\n--yes\n",
        ),
    ] {
        run_update_action(UpdateAction::Daemon(source), Some(&executable))?;
        assert_eq!(std::fs::read_to_string(&receipt)?, expected);
    }
    codex_utils_cargo_bin::write_executable(&executable, "#!/bin/sh\nexit 7\n")?;
    let error = run_update_action(
        UpdateAction::Daemon(DaemonUpdateSource::ThisCli),
        Some(&executable),
    )
    .unwrap_err();
    assert!(error.to_string().contains("Daemon update failed"));
    Ok(())
}
