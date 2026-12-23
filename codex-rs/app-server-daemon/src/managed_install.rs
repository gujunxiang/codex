//! Resolves Konex's isolated daemon package and compares installed executables.

use std::path::Path;
use std::path::PathBuf;
use std::process::Stdio;
use std::time::Duration;

use anyhow::Context;
use anyhow::Result;
use anyhow::anyhow;
use codex_install_context::KONEX_DAEMON_PACKAGE_DIR;
use codex_install_context::KONEX_STANDALONE_PACKAGE_DIR;
use codex_install_context::current_konex_update_target;
use codex_install_context::parse_konex_release_tag;
use serde::Deserialize;
use serde::Serialize;
use tokio::fs;
use tokio::process::Command;
use tokio::time::timeout;

pub(crate) fn package_root(codex_home: &Path) -> PathBuf {
    codex_home.join(KONEX_DAEMON_PACKAGE_DIR)
}

pub(crate) fn state_root_for_package_root(package_root: &Path) -> Option<&Path> {
    let state_root = package_root
        .ancestors()
        .find(|ancestor| ancestor.join(KONEX_DAEMON_PACKAGE_DIR) == package_root)?;
    Some(if state_root.as_os_str().is_empty() {
        Path::new(".")
    } else {
        state_root
    })
}

pub(crate) fn standalone_package_root(codex_home: &Path) -> PathBuf {
    codex_home.join(KONEX_STANDALONE_PACKAGE_DIR)
}

/// Resolve Konex's packaged entrypoint without requiring a valid install.
pub(crate) fn managed_codex_bin(codex_home: &Path) -> PathBuf {
    let root = package_root(codex_home);
    let current = root.join("current");
    let names = managed_codex_file_names();
    for name in names {
        let packaged = current.join("bin").join(name);
        if packaged.is_file() {
            return packaged;
        }
    }
    let default = default_managed_codex_file_name();
    let packaged = current.join("bin").join(default);
    packaged
}

/// Only latest-channel stable releases may run the public latest-version updater.
pub(crate) fn is_stable_standalone_release(codex_home: &Path, codex_bin: &Path) -> bool {
    let standalone = package_root(codex_home);
    let Ok(releases) = std::fs::canonicalize(standalone.join("releases")) else {
        return false;
    };
    let Ok(release) = std::fs::canonicalize(standalone.join("current")) else {
        return false;
    };
    if release.parent() != Some(releases.as_path()) {
        return false;
    }
    let Some(release_name) = release.file_name().and_then(|name| name.to_str()) else {
        return false;
    };
    let Some(target) = current_konex_update_target() else {
        return false;
    };
    let Some(version) = release_name.strip_suffix(&format!("-{target}")) else {
        return false;
    };
    parse_konex_release_tag(&format!("v{version}")).is_some()
        && std::fs::read_to_string(standalone.join("auto-update-version"))
            .is_ok_and(|selected| selected == release_name)
        && codex_bin.file_name().is_some_and(|name| {
            name.to_string_lossy()
                .eq_ignore_ascii_case(default_managed_codex_file_name())
        })
        && std::fs::canonicalize(codex_bin).is_ok_and(|bin| bin.starts_with(&release))
}

/// Older managed binaries can serve app-server requests without owning an updater.
pub(crate) async fn supports_daemon_update_loop(codex_bin: &Path) -> bool {
    supports_daemon_command(codex_bin, &["pid-update-loop", "--help"]).await
}

/// Probe an internal daemon command without running a long-lived process.
pub(crate) async fn supports_daemon_command(codex_bin: &Path, args: &[&str]) -> bool {
    let mut command = Command::new(codex_bin);
    #[cfg(windows)]
    command.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
    timeout(
        Duration::from_secs(5),
        command
            .args(["app-server", "daemon"])
            .args(args)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .kill_on_drop(true)
            .status(),
    )
    .await
    .is_ok_and(|result| result.is_ok_and(|status| status.success()))
}

pub(crate) async fn resolved_managed_codex_bin(codex_bin: &Path) -> Result<PathBuf> {
    fs::canonicalize(codex_bin).await.with_context(|| {
        format!(
            "failed to resolve managed Codex binary {}",
            codex_bin.display()
        )
    })
}

pub(crate) async fn managed_codex_version(codex_bin: &Path) -> Result<String> {
    let mut command = Command::new(codex_bin);
    #[cfg(windows)]
    command.creation_flags(windows_sys::Win32::System::Threading::CREATE_NO_WINDOW);
    let output = command
        .arg("--version")
        .kill_on_drop(true)
        .output()
        .await
        .with_context(|| {
            format!(
                "failed to invoke managed Codex binary {}",
                codex_bin.display()
            )
        })?;
    if !output.status.success() {
        return Err(anyhow!(
            "managed Codex binary {} exited with status {}",
            codex_bin.display(),
            output.status
        ));
    }

    let stdout = String::from_utf8(output.stdout).with_context(|| {
        format!(
            "managed Codex version was not utf-8: {}",
            codex_bin.display()
        )
    })?;
    parse_codex_version(&stdout)
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub(crate) struct ExecutableIdentity {
    pub(crate) digest: [u8; 32],
    // Distinguish release generations whose executable bytes are identical.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) path_digest: Option<[u8; 32]>,
}

impl ExecutableIdentity {
    pub(crate) fn same_contents(&self, other: &Self) -> bool {
        self.digest == other.digest
    }
}

pub(crate) async fn executable_identity(executable: &Path) -> Result<ExecutableIdentity> {
    let executable = executable.to_path_buf();
    // Debug executables can be hundreds of MB. Stream the digest off the async
    // runtime instead of allocating the whole file and blocking a runtime thread.
    tokio::task::spawn_blocking(move || {
        let executable = std::fs::canonicalize(&executable).unwrap_or(executable);
        let mut identity = std::fs::File::open(&executable)
            .and_then(executable_identity_from_file)
            .with_context(|| format!("failed to read executable {}", executable.display()))?;
        identity.path_digest = Some(path_digest(&executable));
        Ok(identity)
    })
    .await
    .context("executable identity task failed")?
}

#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
const PARALLEL_HASH_BUFFER_BYTES: usize = 8 * 1024 * 1024;

#[cfg(not(all(target_os = "macos", target_arch = "aarch64")))]
use self::executable_identity_from_reader as executable_identity_from_file;

#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
fn executable_identity_from_file(mut file: std::fs::File) -> std::io::Result<ExecutableIdentity> {
    let workers = std::thread::available_parallelism()
        .map_or(1, usize::from)
        .min(4);
    if workers == 1
        || !file.metadata().is_ok_and(|metadata| {
            metadata.is_file() && metadata.len() >= PARALLEL_HASH_BUFFER_BYTES as u64
        })
    {
        return executable_identity_from_reader(file);
    }
    // A small, temporary pool leaves CPU available for the rest of startup.
    let Ok(pool) = rayon_core::ThreadPoolBuilder::new()
        .num_threads(workers)
        .build()
    else {
        return executable_identity_from_reader(file);
    };
    pool.install(|| {
        let mut hasher = blake3::Hasher::new();
        let mut buffer = vec![0_u8; PARALLEL_HASH_BUFFER_BYTES];
        loop {
            match std::io::Read::read(&mut file, &mut buffer) {
                Ok(0) => break,
                Ok(size) => {
                    hasher.update_rayon(&buffer[..size]);
                }
                Err(err) if err.kind() == std::io::ErrorKind::Interrupted => continue,
                Err(err) => return Err(err),
            }
        }
        Ok(ExecutableIdentity {
            digest: *hasher.finalize().as_bytes(),
            path_digest: None,
        })
    })
}

pub(crate) fn executable_identity_from_reader(
    reader: impl std::io::Read,
) -> std::io::Result<ExecutableIdentity> {
    let mut hasher = blake3::Hasher::new();
    hasher.update_reader(reader)?;
    Ok(ExecutableIdentity {
        digest: *hasher.finalize().as_bytes(),
        path_digest: None,
    })
}

pub(crate) fn path_digest(path: &Path) -> [u8; 32] {
    let mut hasher = blake3::Hasher::new();
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        hasher.update(path.as_os_str().as_bytes());
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        for unit in path.as_os_str().encode_wide() {
            hasher.update(&unit.to_le_bytes());
        }
    }
    *hasher.finalize().as_bytes()
}

fn managed_codex_file_names() -> &'static [&'static str] {
    if cfg!(windows) {
        &["konex.exe"]
    } else {
        &["konex"]
    }
}

fn default_managed_codex_file_name() -> &'static str {
    if cfg!(windows) { "konex.exe" } else { "konex" }
}

fn parse_codex_version(output: &str) -> Result<String> {
    let version = output
        .split_whitespace()
        .nth(1)
        .filter(|version| !version.is_empty())
        .ok_or_else(|| anyhow!("managed Codex version output was malformed"))?;
    Ok(version.to_string())
}

#[cfg(test)]
#[path = "managed_install_tests.rs"]
mod tests;

#[cfg(test)]
#[path = "managed_install_path_tests.rs"]
mod path_tests;
