use std::ffi::OsStr;
use std::path::Path;
use std::path::PathBuf;
use std::sync::OnceLock;

use codex_utils_absolute_path::AbsolutePathBuf;
use semver::Version;
use serde::Deserialize;

const BIN_DIRNAME: &str = "bin";
// The fork ships helpers under `konex-*`; keep accepting `codex-*` so older
// packages and upstream layouts keep working.
const CODE_MODE_HOST_EXECUTABLE_NAMES: [&str; 2] = if cfg!(windows) {
    ["konex-code-mode-host.exe", "codex-code-mode-host.exe"]
} else {
    ["konex-code-mode-host", "codex-code-mode-host"]
};
const PACKAGE_METADATA_FILENAME: &str = "codex-package.json";
const PATH_DIRNAME: &str = "codex-path";
const RELEASES_DIRNAME: &str = "releases";
const RESOURCES_DIRNAME: &str = "codex-resources";
static INSTALL_CONTEXT: OnceLock<InstallContext> = OnceLock::new();

pub const KONEX_GITHUB_REPO: &str = "gujunxiang/codex";
pub const KONEX_REPOSITORY_URL: &str = "https://github.com/gujunxiang/codex";
pub const KONEX_LATEST_RELEASE_API_URL: &str =
    "https://api.github.com/repos/gujunxiang/codex/releases/latest";
pub const KONEX_LATEST_RELEASE_URL: &str = "https://github.com/gujunxiang/codex/releases/latest";
pub const KONEX_INSTALLER_URL_UNIX: &str =
    "https://github.com/gujunxiang/codex/releases/latest/download/install.sh";
pub const KONEX_INSTALLER_URL_WINDOWS: &str =
    "https://github.com/gujunxiang/codex/releases/latest/download/install.ps1";
pub const KONEX_STANDALONE_PACKAGE_DIR: &str = "packages/konex/standalone";
pub const KONEX_DAEMON_PACKAGE_DIR: &str = "packages/konex/app-server-daemon";
const KONEX_STATE_DIR_NAME: &str = "konex";
const KONEX_DAEMON_STATE_DIR_NAME: &str = "app-server-daemon";
const KONEX_APP_SERVER_CONTROL_DIR_NAME: &str = "app-server-control";
const KONEX_DAEMON_SETTINGS_FILE_NAME: &str = "settings.json";
const KONEX_VERSION_CACHE_FILE_NAME: &str = "version.json";
pub const KONEX_DAEMON_RECOVERY_FILE_NAME: &str = "loaded-threads.json";
pub const KONEX_SUPPORTED_UPDATE_TARGETS: [&str; 4] = [
    "aarch64-apple-darwin",
    "x86_64-pc-windows-msvc",
    "x86_64-unknown-linux-gnu",
    "aarch64-unknown-linux-gnu",
];

#[cfg(all(target_os = "macos", target_arch = "aarch64"))]
const KONEX_UPDATE_TARGET: Option<&str> = Some("aarch64-apple-darwin");
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
const KONEX_UPDATE_TARGET: Option<&str> = Some("x86_64-pc-windows-msvc");
#[cfg(all(target_os = "linux", target_arch = "x86_64", target_env = "gnu"))]
const KONEX_UPDATE_TARGET: Option<&str> = Some("x86_64-unknown-linux-gnu");
#[cfg(all(target_os = "linux", target_arch = "aarch64", target_env = "gnu"))]
const KONEX_UPDATE_TARGET: Option<&str> = Some("aarch64-unknown-linux-gnu");
#[cfg(not(any(
    all(target_os = "macos", target_arch = "aarch64"),
    all(target_os = "windows", target_arch = "x86_64"),
    all(target_os = "linux", target_arch = "x86_64", target_env = "gnu"),
    all(target_os = "linux", target_arch = "aarch64", target_env = "gnu"),
)))]
const KONEX_UPDATE_TARGET: Option<&str> = None;

pub const fn current_konex_update_target() -> Option<&'static str> {
    KONEX_UPDATE_TARGET
}

pub fn konex_state_dir(codex_home: &Path) -> PathBuf {
    codex_home.join(KONEX_STATE_DIR_NAME)
}

pub fn konex_daemon_state_dir(codex_home: &Path) -> PathBuf {
    konex_state_dir(codex_home).join(KONEX_DAEMON_STATE_DIR_NAME)
}

pub fn konex_daemon_settings_path(codex_home: &Path) -> PathBuf {
    konex_daemon_state_dir(codex_home).join(KONEX_DAEMON_SETTINGS_FILE_NAME)
}

pub fn konex_app_server_control_dir(codex_home: &Path) -> PathBuf {
    konex_state_dir(codex_home).join(KONEX_APP_SERVER_CONTROL_DIR_NAME)
}

pub fn konex_version_cache_path(codex_home: &Path) -> PathBuf {
    konex_state_dir(codex_home).join(KONEX_VERSION_CACHE_FILE_NAME)
}

pub fn konex_daemon_settings_path_from_control_socket(socket_path: &Path) -> Option<PathBuf> {
    let control_dir = socket_path.parent()?;
    let state_dir = control_dir.parent()?;
    if control_dir.file_name()?.to_str() != Some(KONEX_APP_SERVER_CONTROL_DIR_NAME)
        || state_dir.file_name()?.to_str() != Some(KONEX_STATE_DIR_NAME)
    {
        return None;
    }
    Some(
        state_dir
            .join(KONEX_DAEMON_STATE_DIR_NAME)
            .join(KONEX_DAEMON_SETTINGS_FILE_NAME),
    )
}

pub fn parse_konex_release_tag(tag: &str) -> Option<&str> {
    let version = tag.strip_prefix('v')?;
    let mut parts = version.split('.');
    for _ in 0..3 {
        let part = parts.next()?;
        if part.is_empty()
            || !part.bytes().all(|byte| byte.is_ascii_digit())
            || (part.len() > 1 && part.starts_with('0'))
        {
            return None;
        }
        part.parse::<u64>().ok()?;
    }
    parts.next().is_none().then_some(version)
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum StandalonePlatform {
    Unix,
    Windows,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct CodexPackageLayout {
    /// The package root that contains the metadata file and layout directories.
    pub package_dir: AbsolutePathBuf,
    /// Directory containing the Codex entrypoint executable.
    pub bin_dir: AbsolutePathBuf,
    /// Directory containing managed helper binaries and data files, when present.
    pub resources_dir: Option<AbsolutePathBuf>,
    /// Folder that should be prepended to the PATH, when present.
    pub path_dir: Option<AbsolutePathBuf>,
}

/// Version metadata recorded in a bundled Codex runtime package.
#[derive(Clone, Debug, Deserialize, Eq, PartialEq)]
pub struct CodexPackageManifest {
    pub version: Version,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct InstallContext {
    pub method: InstallMethod,
    pub package_layout: Option<CodexPackageLayout>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub enum InstallMethod {
    Standalone {
        /// The Konex-managed release directory. Konex installs use paths such
        /// as
        /// `~/.codex/packages/konex/standalone/releases/0.179.1-x86_64-unknown-linux-gnu`.
        /// Package-layout installs use the package root that contains `bin/`,
        /// `codex-resources/`, and `codex-path/`.
        release_dir: AbsolutePathBuf,
        /// The bundled resource directory for managed dependencies.
        resources_dir: Option<AbsolutePathBuf>,
        /// The platform of the standalone release, either `Unix` or `Windows`.
        platform: StandalonePlatform,
    },
    /// A Codex binary launched through the npm-managed `codex.js` shim.
    Npm,
    /// A Codex binary launched through the bun-managed `codex.js` shim.
    Bun,
    /// A Codex binary launched through the pnpm-managed `codex.js` shim.
    Pnpm,
    /// A Codex binary launched through the Vite+-managed `codex.js` shim.
    VitePlus,
    /// A Codex binary that appears to come from a Homebrew install prefix.
    Brew,
    /// Any other execution environment.
    ///
    /// This commonly covers `cargo run`, app-bundled Codex binaries, custom
    /// internal launchers, and tests that execute Codex from an arbitrary path.
    Other,
}

impl InstallContext {
    pub fn from_exe(
        is_macos: bool,
        current_exe: Option<&Path>,
        method_override: Option<InstallMethod>,
    ) -> Self {
        let codex_home = codex_utils_home_dir::find_codex_home().ok();
        Self::from_exe_with_codex_home(
            is_macos,
            current_exe,
            method_override,
            codex_home.as_deref(),
        )
    }

    fn from_exe_with_codex_home(
        is_macos: bool,
        current_exe: Option<&Path>,
        method_override: Option<InstallMethod>,
        codex_home: Option<&Path>,
    ) -> Self {
        let package_layout = current_exe.and_then(CodexPackageLayout::from_exe);
        let method = if let Some(method) = method_override {
            method
        } else if let Some(exe_path) = current_exe {
            install_method_from_exe(exe_path, codex_home, package_layout.as_ref(), is_macos)
        } else {
            InstallMethod::Other
        };

        Self {
            method,
            package_layout,
        }
    }

    pub fn current() -> &'static Self {
        INSTALL_CONTEXT.get_or_init(|| {
            let current_exe = std::env::current_exe().ok();
            let method_override = if std::env::var_os("CODEX_MANAGED_BY_VITE_PLUS").is_some() {
                Some(InstallMethod::VitePlus)
            } else if std::env::var_os("CODEX_MANAGED_BY_PNPM").is_some() {
                Some(InstallMethod::Pnpm)
            } else if std::env::var_os("CODEX_MANAGED_BY_NPM").is_some() {
                Some(InstallMethod::Npm)
            } else if std::env::var_os("CODEX_MANAGED_BY_BUN").is_some() {
                Some(InstallMethod::Bun)
            } else {
                None
            };
            Self::from_exe(
                cfg!(target_os = "macos"),
                current_exe.as_deref(),
                method_override,
            )
        })
    }

    /// Read the manifest for the package that contains the current executable.
    pub fn package_manifest(&self) -> Option<CodexPackageManifest> {
        let package_layout = self.package_layout.as_ref()?;
        let manifest =
            std::fs::read_to_string(package_layout.package_dir.join(PACKAGE_METADATA_FILENAME))
                .ok()?;
        serde_json::from_str(&manifest).ok()
    }

    /// Whether this process is running from a Konex-managed package that is
    /// eligible for updates from the Konex release channel.
    pub fn supports_konex_self_update(&self) -> bool {
        #[derive(Deserialize)]
        #[serde(rename_all = "camelCase")]
        struct KonexUpdateManifest {
            layout_version: u32,
            version: Version,
            target: String,
            variant: String,
            entrypoint: String,
        }

        let Ok(current_version) = Version::parse(env!("CARGO_PKG_VERSION")) else {
            return false;
        };
        let InstallMethod::Standalone { release_dir, .. } = &self.method else {
            return false;
        };
        if !is_konex_release_path(release_dir.as_path()) {
            return false;
        }
        let Some(package_layout) = &self.package_layout else {
            return false;
        };
        let Ok(contents) =
            std::fs::read_to_string(package_layout.package_dir.join(PACKAGE_METADATA_FILENAME))
        else {
            return false;
        };
        let Ok(manifest) = serde_json::from_str::<KonexUpdateManifest>(&contents) else {
            return false;
        };
        let expected_entrypoint = if cfg!(windows) {
            "bin/konex.exe"
        } else {
            "bin/konex"
        };
        manifest.layout_version == 1
            && manifest.version == current_version
            && manifest.variant == "codex"
            && current_konex_update_target() == Some(manifest.target.as_str())
            && manifest.entrypoint == expected_entrypoint
            && package_layout
                .package_dir
                .join(&manifest.entrypoint)
                .is_file()
    }

    pub fn rg_command(&self) -> PathBuf {
        if let Some(package_layout) = &self.package_layout
            && let Some(path_dir) = &package_layout.path_dir
        {
            let bundled_rg = path_dir.join(default_rg_command());
            if bundled_rg.is_file() {
                return bundled_rg.into_path_buf();
            }
        }

        if let InstallMethod::Standalone {
            resources_dir: Some(resources_dir),
            ..
        } = &self.method
        {
            let bundled_rg = resources_dir.join(default_rg_command());
            if bundled_rg.is_file() {
                return bundled_rg.into_path_buf();
            }
        }

        default_rg_command()
    }

    pub fn code_mode_host_program(&self) -> PathBuf {
        // prefer the one packed under codex-resources
        self.code_mode_host_resource().map_or_else(
            || self.code_mode_host_program_from_exe(std::env::current_exe().ok().as_deref()),
            AbsolutePathBuf::into_path_buf,
        )
    }

    fn code_mode_host_resource(&self) -> Option<AbsolutePathBuf> {
        CODE_MODE_HOST_EXECUTABLE_NAMES
            .iter()
            .find_map(|name| self.bundled_resource(name))
    }

    fn code_mode_host_program_from_exe(&self, current_exe: Option<&Path>) -> PathBuf {
        let executable_dir = if let Some(package_layout) = &self.package_layout {
            Some(package_layout.bin_dir.clone())
        } else if let InstallMethod::Standalone { release_dir, .. } = &self.method {
            Some(release_dir.clone())
        } else {
            current_exe
                .and_then(Path::parent)
                .and_then(canonical_absolute_path)
        };
        if let Some(executable_dir) = executable_dir {
            let executable = code_mode_host_path(executable_dir.as_path());
            if executable.is_file() {
                return executable;
            }
        }

        current_exe
            .and_then(Path::parent)
            .map(code_mode_host_path)
            .unwrap_or_else(|| PathBuf::from(CODE_MODE_HOST_EXECUTABLE_NAMES[0]))
    }

    pub fn bundled_resource(&self, file_name: impl AsRef<Path>) -> Option<AbsolutePathBuf> {
        if let Some(package_layout) = &self.package_layout
            && let Some(resources_dir) = &package_layout.resources_dir
        {
            let resource = resources_dir.join(file_name.as_ref());
            if resource.is_file() {
                return Some(resource);
            }
        }

        if let InstallMethod::Standalone {
            resources_dir: Some(resources_dir),
            ..
        } = &self.method
        {
            let resource = resources_dir.join(file_name);
            if resource.is_file() {
                return Some(resource);
            }
        }

        None
    }
}

impl CodexPackageLayout {
    fn from_exe(exe_path: &Path) -> Option<Self> {
        let canonical_exe = canonical_absolute_path(exe_path)?;
        let exe_dir = canonical_exe.parent()?;
        // WinGet preserves a target-qualified executable at the package root.
        // Only recognize that layout when metadata names this exact executable.
        #[cfg(windows)]
        if let Ok(contents) = std::fs::read(exe_dir.join(PACKAGE_METADATA_FILENAME))
            && let Ok(metadata) = serde_json::from_slice::<serde_json::Value>(&contents)
            && metadata["layoutVersion"] == 1
            && metadata["entrypoint"].as_str().map(OsStr::new) == canonical_exe.file_name()
        {
            return Some(Self {
                resources_dir: existing_dir(exe_dir.join(RESOURCES_DIRNAME)),
                path_dir: existing_dir(exe_dir.join(PATH_DIRNAME)),
                package_dir: exe_dir.clone(),
                bin_dir: exe_dir,
            });
        }
        match exe_dir.file_name() {
            Some(name) if name == OsStr::new(BIN_DIRNAME) => Self::from_package_bin_dir(exe_dir),
            Some(name) if name == OsStr::new(RESOURCES_DIRNAME) => {
                let package_dir = exe_dir.parent()?;
                Self::from_package_bin_dir(package_dir.join(BIN_DIRNAME))
            }
            Some(name) if name == OsStr::new("MacOS") => {
                // A provisioned CLI keeps helpers and metadata in the outer
                // package. current_exe points inside the bundle, not at bin/codex.
                let contents = exe_dir.parent()?;
                let bundle = contents.parent()?;
                if contents.file_name()? != OsStr::new("Contents")
                    || bundle.file_name()? != OsStr::new("CodexCLI.app")
                {
                    return None;
                }
                Self::from_package_bin_dir(bundle.parent()?.join(BIN_DIRNAME))
            }
            Some(_) | None => None,
        }
    }

    fn from_package_bin_dir(bin_dir: AbsolutePathBuf) -> Option<Self> {
        if !bin_dir.is_dir() {
            return None;
        }
        let package_dir = bin_dir.parent()?;
        if !package_dir.join(PACKAGE_METADATA_FILENAME).is_file() {
            return None;
        }

        Some(Self {
            resources_dir: existing_dir(package_dir.join(RESOURCES_DIRNAME)),
            path_dir: existing_dir(package_dir.join(PATH_DIRNAME)),
            package_dir,
            bin_dir,
        })
    }
}

fn install_method_from_exe(
    exe_path: &Path,
    codex_home: Option<&Path>,
    package_layout: Option<&CodexPackageLayout>,
    is_macos: bool,
) -> InstallMethod {
    if let Some(standalone_method) = standalone_install_method(exe_path, codex_home, package_layout)
    {
        return standalone_method;
    }

    if is_macos && (exe_path.starts_with("/opt/homebrew") || exe_path.starts_with("/usr/local")) {
        InstallMethod::Brew
    } else {
        InstallMethod::Other
    }
}

fn standalone_install_method(
    exe_path: &Path,
    codex_home: Option<&Path>,
    package_layout: Option<&CodexPackageLayout>,
) -> Option<InstallMethod> {
    let canonical_codex_home = canonical_absolute_path(codex_home?)?;
    let release_dir = if let Some(package_layout) = package_layout {
        package_layout.package_dir.clone()
    } else {
        canonical_absolute_path(exe_path)?.parent()?
    };
    let releases_root = canonical_codex_home
        .join(KONEX_STANDALONE_PACKAGE_DIR)
        .join(RELEASES_DIRNAME);
    if !release_dir.starts_with(releases_root.as_path()) {
        return None;
    }

    let resources_dir = release_dir.join(RESOURCES_DIRNAME);
    Some(InstallMethod::Standalone {
        release_dir,
        resources_dir: resources_dir.is_dir().then_some(resources_dir),
        platform: standalone_platform(),
    })
}

fn is_konex_release_path(path: &Path) -> bool {
    let components: Vec<_> = path
        .components()
        .map(|component| component.as_os_str())
        .collect();
    components.windows(4).any(|window| {
        window[0] == OsStr::new("packages")
            && window[1] == OsStr::new("konex")
            && window[2] == OsStr::new("standalone")
            && window[3] == OsStr::new(RELEASES_DIRNAME)
    })
}

fn canonical_absolute_path(path: &Path) -> Option<AbsolutePathBuf> {
    let canonical_path = std::fs::canonicalize(path).ok()?;
    AbsolutePathBuf::from_absolute_path(canonical_path).ok()
}

fn standalone_platform() -> StandalonePlatform {
    if cfg!(windows) {
        StandalonePlatform::Windows
    } else {
        StandalonePlatform::Unix
    }
}

fn existing_dir(path: AbsolutePathBuf) -> Option<AbsolutePathBuf> {
    path.is_dir().then_some(path)
}

fn code_mode_host_path(dir: &Path) -> PathBuf {
    CODE_MODE_HOST_EXECUTABLE_NAMES
        .iter()
        .map(|name| dir.join(name))
        .find(|path| path.is_file())
        .unwrap_or_else(|| dir.join(CODE_MODE_HOST_EXECUTABLE_NAMES[0]))
}

fn default_rg_command() -> PathBuf {
    if cfg!(windows) {
        PathBuf::from("rg.exe")
    } else {
        PathBuf::from("rg")
    }
}

#[cfg(test)]
#[path = "lib_tests.rs"]
mod tests;
