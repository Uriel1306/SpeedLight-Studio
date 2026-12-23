//! PodcastStudio AI shell. Rust owns the OS integration only: window, sidecar lifetime, keychain, keep-awake, file watching.

mod commands;
mod power;
mod proto;
mod secrets;
mod sidecar;
mod watcher;

use std::sync::Arc;

use tauri::{Manager, WindowEvent};

use crate::sidecar::Sidecar;

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(Arc::new(Sidecar::new()))
        .manage(commands::Workspace::default())
        .manage(watcher::Watcher::default())
        .invoke_handler(tauri::generate_handler![
            commands::engine_send,
            commands::engine_restart,
            commands::engine_status,
            commands::set_api_key,
            commands::delete_api_key,
            commands::set_gemini_keys,
            commands::api_key_status,
            commands::list_models,
            commands::test_model,
            commands::pick_folder,
            commands::pick_videos,
            commands::set_workspace,
            commands::allow_shorts_library,
            commands::watch_project,
            commands::reveal,
            commands::open_folder,
        ])
        .setup(|app| {
            if let Ok(base) = app.path().app_local_data_dir() {
                let thumbs = base.join("profiles").join("channel_intelligence").join("thumbs");
                let _ = std::fs::create_dir_all(&thumbs);
                let _ = app.asset_protocol_scope().allow_directory(&thumbs, false);
            }
            let sidecar = app.state::<Arc<Sidecar>>().inner().clone();
            // A failure is published as `engine-status` (and kept for `engine_status`): the UI shows the crash card.
            let _ = sidecar.start_or_report(app.handle());
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { .. } = event {
                // Ask nicely, then kill; the Job Object guarantees no ffmpeg/ASR child survives either way.
                let sidecar = window.state::<Arc<Sidecar>>().inner().clone();
                window.state::<watcher::Watcher>().stop();
                sidecar.shutdown();
            }
        })
        .build(tauri::generate_context!())
        .expect("error while building PodcastStudio AI");

    app.run(|handle, event| {
        if let tauri::RunEvent::Exit = event {
            handle.state::<Arc<Sidecar>>().stop_now();
        }
    });
}
