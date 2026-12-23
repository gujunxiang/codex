use super::*;
use crate::legacy_core::config::ConfigBuilder;
use codex_install_context::konex_version_cache_path;
use pretty_assertions::assert_eq;
use tempfile::tempdir;

#[tokio::test]
async fn dismiss_version_creates_cache_file_when_missing() {
    let codex_home = tempdir().expect("temp codex home");
    let config = ConfigBuilder::default()
        .codex_home(codex_home.path().to_path_buf())
        .build()
        .await
        .expect("load config");
    let version_file = version_filepath(&config);
    assert_eq!(version_file, codex_home.path().join("konex/version.json"));

    dismiss_version(&config, "999.0.0")
        .await
        .expect("dismiss version");

    let info = read_version_info(&version_file).expect("read version info");
    assert_eq!(info.last_checked_at, DateTime::<Utc>::UNIX_EPOCH);
    assert_eq!(
        (
            info.latest_version.as_str(),
            info.dismissed_version.as_deref(),
            info.release_source.as_deref(),
        ),
        ("999.0.0", Some("999.0.0"), Some(KONEX_GITHUB_REPO))
    );
}

#[tokio::test]
async fn dismiss_version_leaves_legacy_cache_untouched() {
    let codex_home = tempdir().expect("temp codex home");
    let config = ConfigBuilder::default()
        .codex_home(codex_home.path().to_path_buf())
        .build()
        .await
        .expect("load config");
    let legacy_version_file = codex_home.path().join("version.json");
    let legacy_contents = serde_json::json!({
        "latest_version": "8.8.8",
        "last_checked_at": "2025-01-01T00:00:00Z",
        "release_source": "openai/codex",
    })
    .to_string();
    std::fs::write(&legacy_version_file, &legacy_contents).expect("legacy cache");

    dismiss_version(&config, "999.0.0")
        .await
        .expect("dismiss version");

    assert_eq!(
        std::fs::read_to_string(&legacy_version_file).expect("read legacy cache"),
        legacy_contents
    );
    assert_eq!(
        read_version_info(&version_filepath(&config))
            .expect("read Konex cache")
            .latest_version,
        "999.0.0"
    );
}

#[test]
fn version_cache_path_is_separate_from_legacy_location() {
    let codex_home = tempdir().expect("temp codex home");
    assert_eq!(
        konex_version_cache_path(codex_home.path()),
        codex_home.path().join("konex/version.json")
    );
}
