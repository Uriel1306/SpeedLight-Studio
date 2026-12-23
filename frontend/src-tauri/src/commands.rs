//! Thin `#[tauri::command]` wrappers. No business logic: they validate shapes, talk to the sidecar and OS.

use std::path::PathBuf;
use std::sync::{Arc, Mutex};

use serde::Serialize;
use serde_json::{json, Value};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::proto::{self, valid_model_id, valid_provider};
use crate::secrets::{self, Provider};
use crate::sidecar::Sidecar;
use crate::watcher::Watcher;

/// The connected workspace root; `reveal` and the watcher refuse paths outside it.
#[derive(Default)]
pub struct Workspace(pub Mutex<Option<PathBuf>>);

/// Written by the engine (`workspace/root.py::MARKER`); a static test keeps the two in sync.
const WORKSPACE_MARKER: &str = ".podcaststudio-workspace.json";

type Res<T> = Result<T, String>;

fn within(root: &std::path::Path, path: &std::path::Path) -> bool {
    match (root.canonicalize(), path.canonicalize()) {
        (Ok(r), Ok(p)) => p.starts_with(r),
        _ => false,
    }
}

/// UI -> engine: one NDJSON command line. `init`, `set_api_keys` and `shutdown` are Rust-only and refused here.
#[tauri::command(async)]
pub fn engine_send(line: String, app: AppHandle, sidecar: State<'_, Arc<Sidecar>>) -> Res<()> {
    sidecar.send_from_ui(&line)?;
    sidecar.arm_cancel_watch(&app, &line);
    Ok(())
}

#[tauri::command(async)]
pub fn engine_restart(app: AppHandle, sidecar: State<'_, Arc<Sidecar>>) -> Res<()> {
    sidecar.start_or_report(&app)
}

/// Snapshot for a UI that attached after the engine started: `{running, ready, job_active, status}`.
#[tauri::command]
pub fn engine_status(sidecar: State<'_, Arc<Sidecar>>) -> Value {
    sidecar.snapshot()
}

// ---------------------------------------------------------------------------------------------- API keys
#[derive(Serialize)]
pub struct KeyStatus {
    gemini: bool,
    anthropic: bool,
    /// Masked metadata only (`id`, `tier`, `label`, `last4`): a raw key never leaves the keychain towards the UI.
    gemini_keys: Vec<secrets::GeminiKeyMeta>,
}

/// Store a key in the keychain and hand it to the running engine (memory only). The key is never returned to the UI.
#[tauri::command(async)]
pub fn set_api_key(provider: String, key: String, sidecar: State<'_, Arc<Sidecar>>) -> Res<()> {
    let p = Provider::parse(&provider)?;
    secrets::set(p, &key)?;
    push_keys(&sidecar)
}

#[tauri::command(async)]
pub fn delete_api_key(provider: String, sidecar: State<'_, Arc<Sidecar>>) -> Res<()> {
    let p = Provider::parse(&provider)?;
    secrets::delete(p)?;
    if p == Provider::Gemini {
        secrets::clear_gemini()?; // "delete the Gemini key" also clears the typed list
    }
    push_keys(&sidecar)
}

/// Save the whole Gemini key list. Merged by `id` in the shell: a row without `key` keeps its saved secret, rows left out are deleted,
/// a new row without a key is refused (Hebrew message). The merged list reaches the engine via `set_api_keys` (and the next `init`).
#[tauri::command(async)]
pub fn set_gemini_keys(entries: Vec<secrets::GeminiInput>, sidecar: State<'_, Arc<Sidecar>>) -> Res<()> {
    secrets::set_gemini_entries(&entries)?;
    push_keys(&sidecar)
}

#[tauri::command(async)]
pub fn api_key_status() -> Res<KeyStatus> {
    let list = secrets::gemini_status()?;
    Ok(KeyStatus {
        gemini: !list.is_empty(),
        anthropic: secrets::get(Provider::Anthropic)?.is_some(),
        gemini_keys: list,
    })
}

fn push_keys(sidecar: &Sidecar) -> Res<()> {
    if !sidecar.is_running() {
        return Ok(()); // the next `init` reads the keychain anyway
    }
    let keys = secrets::both_strict()?;
    let mut msg = json!({"v": proto::PROTOCOL, "type": "set_api_keys"});
    keys.apply(&mut msg);
    sidecar.send_value(&msg)
}

// ---------------------------------------------------------------------------------------------- live models
/// Ask the engine for the live model list. `api_key` is only for a key typed in Settings and not saved yet.
/// Returns the request id; the answer arrives as an `engine-event` of type `models` (or `error`) with `re` = that id.
#[tauri::command(async)]
pub fn list_models(
    request_id: String,
    provider: String,
    force_refresh: bool,
    api_key: Option<String>,
    project_dir: Option<String>,
    sidecar: State<'_, Arc<Sidecar>>,
) -> Res<String> {
    if !valid_provider(&provider) || !valid_request_id(&request_id) {
        return Err("invalid_argument".into());
    }
    let mut cmd = json!({"v": proto::PROTOCOL, "type": "list_models", "id": request_id, "provider": provider, "force_refresh": force_refresh});
    attach(&mut cmd, api_key, project_dir);
    sidecar.send_value(&cmd)?;
    Ok(request_id)
}

/// Real structured-output smoke test of `model_id` through the engine's LlmClient. Answer: `model_test` event.
#[tauri::command(async)]
pub fn test_model(
    request_id: String,
    provider: String,
    model_id: String,
    api_key: Option<String>,
    project_dir: Option<String>,
    sidecar: State<'_, Arc<Sidecar>>,
) -> Res<String> {
    if !valid_provider(&provider) || !valid_model_id(&model_id) || !valid_request_id(&request_id) {
        return Err("invalid_argument".into());
    }
    let mut cmd = json!({"v": proto::PROTOCOL, "type": "test_model", "id": request_id, "provider": provider, "model_id": model_id});
    attach(&mut cmd, api_key, project_dir);
    sidecar.send_value(&cmd)?;
    Ok(request_id)
}

fn attach(cmd: &mut Value, api_key: Option<String>, project_dir: Option<String>) {
    if let Some(k) = api_key.map(|k| k.trim().to_owned()).filter(|k| !k.is_empty() && k.len() <= 512) {
        cmd["api_key"] = Value::String(k);
    }
    if let Some(p) = project_dir.filter(|p| !p.is_empty()) {
        cmd["project_dir"] = Value::String(p);
    }
}

fn valid_request_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
}

// ---------------------------------------------------------------------------------------------- OS integration
#[tauri::command]
pub async fn pick_folder(app: AppHandle) -> Res<Option<String>> {
    let picked = tauri::async_runtime::spawn_blocking(move || app.dialog().file().blocking_pick_folder())
        .await
        .map_err(|e| e.to_string())?;
    Ok(picked.and_then(|p| p.into_path().ok()).map(|p| p.to_string_lossy().into_owned()))
}

/// Local MP4 files for the Shorts library (the engine validates them again; this only returns the chosen paths).
#[tauri::command]
pub async fn pick_videos(app: AppHandle) -> Res<Option<Vec<String>>> {
    let picked = tauri::async_runtime::spawn_blocking(move || app.dialog().file().add_filter("MP4", &["mp4", "m4v", "mov"]).blocking_pick_files())
        .await
        .map_err(|e| e.to_string())?;
    Ok(picked.map(|v| v.into_iter().filter_map(|p| p.into_path().ok()).map(|p| p.to_string_lossy().into_owned()).collect()))
}

/// Remember the connected workspace and (re)start watching a project inside it.
#[tauri::command]
pub fn set_workspace(path: String, app: AppHandle, workspace: State<'_, Workspace>) -> Res<()> {
    let p = PathBuf::from(path);
    // Only a folder the engine already accepted as a workspace (it wrote/read the marker) may open the asset scope.
    if !p.is_dir() || !p.join(WORKSPACE_MARKER).is_file() {
        return Err("not_a_workspace".into());
    }
    // The review player may load media from the workspace and nowhere else (asset protocol scope is empty at start).
    let scope = app.asset_protocol_scope();
    scope.allow_directory(&p, true).map_err(|e| e.to_string())?;
    // Never serve the workspace identity file to the WebView. (`.studio/cache/preview` must stay playable, so the rest of
    // the tree is allowed; the scope only grows within a session and the marker check only proves the engine accepted it.)
    scope.forbid_file(p.join(WORKSPACE_MARKER)).map_err(|e| e.to_string())?;
    *workspace.0.lock().unwrap_or_else(|e| e.into_inner()) = Some(p);
    Ok(())
}

/// The global Shorts library (`<app data>/profiles/shorts_library`) may be played by the WebView; nothing else outside the workspace.
#[tauri::command]
pub fn allow_shorts_library(path: String, app: AppHandle) -> Res<()> {
    let base = app.path().app_local_data_dir().map_err(|e| e.to_string())?;
    let want = base.join("profiles").join("shorts_library");
    let given = PathBuf::from(path);
    match (want.canonicalize(), given.canonicalize()) {
        (Ok(w), Ok(g)) if w == g => {}
        _ => return Err("not_the_library".into()),
    }
    app.asset_protocol_scope().allow_directory(&given, true).map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command(async)]
pub fn watch_project(
    project_dir: Option<String>,
    sidecar: State<'_, Arc<Sidecar>>,
    watcher: State<'_, Watcher>,
    workspace: State<'_, Workspace>,
) -> Res<()> {
    let Some(dir) = project_dir else {
        watcher.stop();
        return Ok(());
    };
    let dir = PathBuf::from(dir);
    let root = workspace.0.lock().unwrap_or_else(|e| e.into_inner()).clone().ok_or("no_workspace")?;
    if !within(&root, &dir) {
        return Err("outside_workspace".into());
    }
    watcher.watch(Arc::clone(&sidecar), dir)
}

/// Show a file/folder of the workspace in Explorer.
#[tauri::command]
pub fn reveal(path: String, workspace: State<'_, Workspace>) -> Res<()> {
    let root = workspace.0.lock().unwrap_or_else(|e| e.into_inner()).clone().ok_or("no_workspace")?;
    let p = PathBuf::from(path);
    if !within(&root, &p) {
        return Err("outside_workspace".into());
    }
    reveal_in_explorer(&p)
}

/// Open a folder of the workspace in Explorer (the export folder). A file path opens its parent folder.
#[tauri::command]
pub fn open_folder(path: String, workspace: State<'_, Workspace>) -> Res<()> {
    let root = workspace.0.lock().unwrap_or_else(|e| e.into_inner()).clone().ok_or("no_workspace")?;
    let mut p = PathBuf::from(path);
    if !within(&root, &p) {
        return Err("outside_workspace".into());
    }
    if p.is_file() {
        p.pop();
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        std::process::Command::new("explorer.exe")
            .raw_arg(format!("\"{}\"", p.to_string_lossy().replace('/', "\\")))
            .creation_flags(0x0800_0000)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    {
        let _ = p;
        Err("unsupported_platform".into())
    }
}

/// `explorer.exe /select,<path>`: one argument, no shell, no quoting games (Hebrew paths stay intact).
fn reveal_in_explorer(p: &std::path::Path) -> Res<()> {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let arg = format!("/select,\"{}\"", p.to_string_lossy().replace('/', "\\"));
        std::process::Command::new("explorer.exe")
            .raw_arg(arg)
            .creation_flags(0x0800_0000)
            .spawn()
            .map(|_| ())
            .map_err(|e| e.to_string())
    }
    #[cfg(not(windows))]
    {
        let _ = p;
        Err("unsupported_platform".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_ids() {
        assert!(valid_request_id("ui-12.a_b"));
        assert!(!valid_request_id(""));
        assert!(!valid_request_id("a b"));
        assert!(!valid_request_id(&"a".repeat(65)));
    }

    #[test]
    fn attach_adds_only_clean_optional_fields() {
        let mut c = json!({"type": "list_models"});
        attach(&mut c, Some("  ".into()), Some("".into()));
        assert!(c.get("api_key").is_none() && c.get("project_dir").is_none());
        attach(&mut c, Some(" key ".into()), Some("C:/ws/פרק".into()));
        assert_eq!(c["api_key"], "key");
        assert_eq!(c["project_dir"], "C:/ws/פרק");
        let mut d = json!({});
        attach(&mut d, Some("k".repeat(513)), None);
        assert!(d.get("api_key").is_none());
    }

    #[test]
    fn within_requires_a_real_prefix_after_canonicalisation() {
        let base = std::env::temp_dir().join("podcaststudio_within_test");
        let inside = base.join("a").join("b");
        let outside = std::env::temp_dir().join("podcaststudio_within_other");
        std::fs::create_dir_all(&inside).unwrap();
        std::fs::create_dir_all(&outside).unwrap();
        assert!(within(&base, &inside));
        assert!(!within(&base, &outside));
        assert!(!within(&base, &base.join("a").join("..").join("..").join("podcaststudio_within_other")));
        assert!(!within(&base, &base.join("missing")));
        let _ = std::fs::remove_dir_all(&base);
        let _ = std::fs::remove_dir_all(&outside);
    }
}
