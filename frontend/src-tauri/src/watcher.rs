//! Watches `<project>/input` and `<project>/output` and asks the engine to re-scan the project when files change
//! (the engine answers with a `project_scan` event that the UI already handles). While a job runs the scan is deferred
//! (its own writes would trigger a storm) and sent once the job ends.

use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use notify_debouncer_full::notify::{RecommendedWatcher, RecursiveMode};
use notify_debouncer_full::{new_debouncer, DebounceEventResult, Debouncer, FileIdMap};
use serde_json::json;

use crate::sidecar::Sidecar;

type Deb = Debouncer<RecommendedWatcher, FileIdMap>;

#[derive(Default)]
pub struct Watcher {
    active: Mutex<Option<Deb>>,
}

/// Files the engine writes atomically leave `.partial`/`.tmp` siblings; those are noise.
pub fn is_relevant(path: &Path) -> bool {
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
    !(name.starts_with('.') || name.ends_with(".partial") || name.ends_with(".tmp") || name.ends_with(".bak"))
}

impl Watcher {
    /// Replace the watched project (dropping the previous debouncer stops its threads).
    pub fn watch(&self, sidecar: Arc<Sidecar>, project_dir: PathBuf) -> Result<(), String> {
        let project = project_dir.to_string_lossy().into_owned();
        let mut debouncer = new_debouncer(Duration::from_millis(1000), None, move |res: DebounceEventResult| {
            let Ok(events) = res else { return };
            let relevant = events.iter().any(|e| e.event.paths.iter().any(|p| is_relevant(p)));
            if !relevant {
                return;
            }
            if sidecar.job_active() {
                sidecar.defer_scan(project.clone()); // the job's own writes are noise, but a real change must not be lost
            } else {
                let _ = sidecar.send_value(&json!({"v": 1, "type": "scan_project", "id": "watch", "project_dir": project}));
            }
        })
        .map_err(|e| format!("watch_failed: {e}"))?;
        for (sub, mode) in [("input", RecursiveMode::NonRecursive), ("output", RecursiveMode::Recursive)] {
            let p = project_dir.join(sub);
            if p.is_dir() {
                debouncer.watch(&p, mode).map_err(|e| format!("watch_failed: {e}"))?;
            }
        }
        *self.active.lock().unwrap_or_else(|e| e.into_inner()) = Some(debouncer);
        Ok(())
    }

    pub fn stop(&self) {
        *self.active.lock().unwrap_or_else(|e| e.into_inner()) = None;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn partial_and_hidden_files_are_ignored() {
        assert!(is_relevant(Path::new("C:/ws/פרק/output/Full_Podcast_Clean.mp4")));
        assert!(is_relevant(Path::new("C:/ws/פרק/input/דוח.docx")));
        assert!(!is_relevant(Path::new("output/Full_Podcast_Clean.mp4.partial")));
        assert!(!is_relevant(Path::new("output/.hidden")));
        assert!(!is_relevant(Path::new("output/x.tmp")));
    }
}
