use pretty_assertions::assert_eq;

#[test]
fn resolves_only_the_konex_entrypoint_in_its_namespace() {
    let home = tempfile::TempDir::new().expect("home");
    let current = home.path().join("packages/konex/app-server-daemon/current");
    let bin = current.join("bin");
    std::fs::create_dir_all(&bin).expect("bin directory");
    let konex_name = if cfg!(windows) { "konex.exe" } else { "konex" };
    let codex_name = if cfg!(windows) { "codex.exe" } else { "codex" };

    std::fs::write(bin.join(codex_name), b"upstream").expect("upstream executable");
    assert_eq!(super::managed_codex_bin(home.path()), bin.join(konex_name));

    std::fs::write(bin.join(konex_name), b"konex").expect("Konex executable");
    assert_eq!(super::managed_codex_bin(home.path()), bin.join(konex_name));

    let legacy = home
        .path()
        .join("packages/app-server-daemon/current/bin")
        .join(konex_name);
    std::fs::create_dir_all(legacy.parent().expect("legacy bin")).expect("legacy bin directory");
    std::fs::write(&legacy, b"legacy").expect("legacy executable");
    assert_eq!(super::managed_codex_bin(home.path()), bin.join(konex_name));
}

#[test]
fn package_root_ignores_upstream_and_legacy_paths() {
    let home = tempfile::TempDir::new().expect("home");
    let expected = home.path().join("packages/konex/app-server-daemon");
    assert_eq!(super::package_root(home.path()), expected);

    for legacy in [
        "packages/standalone/current",
        "packages/app-server-daemon/current",
        "packages/konex/standalone/current",
    ] {
        std::fs::create_dir_all(home.path().join(legacy)).expect("legacy directory");
    }
    let state = home.path().join("app-server-daemon");
    std::fs::create_dir_all(&state).expect("state directory");
    for file in ["app-server.pid", "app-server-updater.pid", "daemon.pid"] {
        std::fs::write(state.join(file), b"").expect("state marker");
    }
    assert_eq!(super::package_root(home.path()), expected);
}

#[test]
fn state_root_is_stripped_from_the_nested_daemon_package_path() {
    let home = std::path::Path::new("/tmp/konex-home");
    let package_root = super::package_root(home);
    assert_eq!(
        super::state_root_for_package_root(&package_root),
        Some(home)
    );
    assert_eq!(
        super::state_root_for_package_root(&home.join("packages/app-server-daemon")),
        None
    );
    assert_eq!(
        super::state_root_for_package_root(&home.join("packages/konex/standalone")),
        None
    );
}

#[cfg(unix)]
#[test]
fn updater_only_runs_for_stable_installer_owned_releases() {
    let Some(target) = codex_install_context::current_konex_update_target() else {
        return;
    };
    let foreign_target = if target == "aarch64-apple-darwin" {
        "x86_64-unknown-linux-gnu"
    } else {
        "aarch64-apple-darwin"
    };
    let home = tempfile::TempDir::new().expect("home");
    let standalone = home.path().join("packages/konex/app-server-daemon");
    let current = standalone.join("current");
    let release = standalone.join(format!("releases/0.150.0-{target}"));
    let managed = release.join("bin/konex");
    std::fs::create_dir_all(managed.parent().expect("bin parent")).expect("release");
    std::fs::write(&managed, b"stable").expect("managed bin");
    std::os::unix::fs::symlink(&release, &current).expect("current release");
    assert!(!super::is_stable_standalone_release(home.path(), &managed));

    let marker = standalone.join("auto-update-version");
    let release_name = release.file_name().expect("release name");
    std::fs::write(&marker, release_name.as_encoded_bytes()).expect("latest selection");
    assert!(super::is_stable_standalone_release(home.path(), &managed));

    std::fs::write(&marker, format!("0.149.0-{target}")).expect("stale selection");
    assert!(!super::is_stable_standalone_release(home.path(), &managed));
    std::fs::remove_file(&marker).expect("pinned selection");
    assert!(!super::is_stable_standalone_release(home.path(), &managed));

    for (release_name, binary_name, expected) in [
        (format!("0.151.0-alpha.1-{target}"), "konex", false),
        (format!("0.151.0-{foreign_target}"), "konex", false),
        (format!("18446744073709551616.0.0-{target}"), "konex", false),
        (format!("0.152.0-{target}"), "konex", true),
        (format!("0.152.0-{target}"), "codex", false),
    ] {
        let release = standalone.join("releases").join(&release_name);
        let managed = release.join("bin").join(binary_name);
        std::fs::create_dir_all(managed.parent().expect("bin parent")).expect("release");
        std::fs::write(&managed, b"candidate").expect("managed bin");
        std::fs::remove_file(&current).expect("remove current");
        std::os::unix::fs::symlink(&release, &current).expect("current candidate");
        std::fs::write(&marker, release_name.as_bytes()).expect("latest candidate");
        assert_eq!(
            super::is_stable_standalone_release(home.path(), &managed),
            expected,
            "{release_name} / {binary_name}"
        );
    }
}

#[cfg(unix)]
#[tokio::test]
async fn older_managed_binary_does_not_claim_updater_support() {
    let temp = tempfile::TempDir::new().expect("home");
    let binary = temp.path().join("konex");
    codex_utils_cargo_bin::write_executable(&binary, "#!/bin/sh\nexit 2\n").expect("older binary");
    assert!(!super::supports_daemon_update_loop(&binary).await);
    codex_utils_cargo_bin::write_executable(&binary, "#!/bin/sh\nexit 0\n").expect("newer binary");
    assert!(super::supports_daemon_update_loop(&binary).await);
}
