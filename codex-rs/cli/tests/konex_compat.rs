use std::process::Command;

use anyhow::Result;
use tempfile::TempDir;

#[test]
fn codex_named_copy_reports_konex_identity() -> Result<()> {
    let konex = codex_utils_cargo_bin::cargo_bin("konex")?;
    let temp_dir = TempDir::new()?;
    let codex = temp_dir
        .path()
        .join(if cfg!(windows) { "codex.exe" } else { "codex" });
    std::fs::copy(&konex, &codex)?;

    let output = Command::new(&codex).arg("--version").output()?;
    assert!(output.status.success(), "codex --version failed");

    let stdout = String::from_utf8(output.stdout)?;
    assert!(
        stdout.starts_with("konex "),
        "codex entrypoint should report konex identity, got: {stdout}"
    );
    Ok(())
}
