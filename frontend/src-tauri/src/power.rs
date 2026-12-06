//! Keep the PC awake while a job runs (display may sleep). The guard is released on job end, crash, restart and exit.

use std::sync::Mutex;

/// The OS power request is a plain kernel handle that is only created and dropped under the mutex below.
struct Guard(#[allow(dead_code)] keepawake::KeepAwake);
unsafe impl Send for Guard {}

#[derive(Default)]
pub struct Power {
    guard: Mutex<Option<Guard>>,
}

impl Power {
    pub fn set(&self, on: bool) {
        let mut g = self.guard.lock().unwrap_or_else(|e| e.into_inner());
        if on {
            if g.is_none() {
                *g = keepawake::Builder::default()
                    .display(false)
                    .idle(true)
                    .sleep(true)
                    .reason("PodcastStudio AI: עיבוד פרק בעיצומו")
                    .app_name("PodcastStudio AI")
                    .app_reverse_domain("ai.podcaststudio.app")
                    .create()
                    .ok()
                    .map(Guard);
            }
        } else {
            *g = None; // dropping the guard releases the OS request
        }
    }
}
