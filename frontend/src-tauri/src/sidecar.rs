//! The Python engine as a child process.
//!
//! * Spawned inside a Windows Job Object with KILL_ON_JOB_CLOSE: closing the window, crashing or being killed takes the
//!   engine and every child it started (ffmpeg, ASR worker) down with it.
//! * stdout = protocol (NDJSON, relayed verbatim as the `engine-event` event); stderr = human log -> `engine.log`.
//! * `hello` must arrive within 10 s; afterwards any 30 s of silence (the engine heartbeats every 5 s) means "hung".
//! * Keys are read from the keychain and sent in `init` over the stdin pipe only.

use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde_json::json;
use tauri::{AppHandle, Emitter, Manager};

use crate::power::Power;
use crate::proto::{self, Awake, JobTracker};
use crate::secrets;

const HELLO_TIMEOUT: Duration = Duration::from_secs(10);
const SILENCE_LIMIT: Duration = Duration::from_secs(30);
const CANCEL_GRACE: Duration = Duration::from_secs(5);
const LOG_CAP_BYTES: u64 = 5 * 1024 * 1024;

#[cfg(windows)]
mod win {
    use std::ffi::c_void;
    use std::io;
    use std::mem::size_of;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    use windows::core::PCWSTR;
    use windows::Win32::Foundation::{CloseHandle, HANDLE};
    use windows::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct JobObject(HANDLE);

    // A job handle is just a kernel object reference; it is used from whichever thread drops it.
    unsafe impl Send for JobObject {}
    unsafe impl Sync for JobObject {}

    fn io_err(e: windows::core::Error) -> io::Error {
        io::Error::other(e.to_string())
    }

    impl JobObject {
        pub fn kill_on_close() -> io::Result<Self> {
            unsafe {
                let handle = CreateJobObjectW(None, PCWSTR::null()).map_err(io_err)?;
                let mut info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                if let Err(e) = SetInformationJobObject(
                    handle,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const c_void,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                ) {
                    let _ = CloseHandle(handle);
                    return Err(io_err(e));
                }
                Ok(Self(handle))
            }
        }

        pub fn assign(&self, child: &Child) -> io::Result<()> {
            unsafe { AssignProcessToJobObject(self.0, HANDLE(child.as_raw_handle())).map_err(io_err) }
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            // Closing the last handle terminates every process still in the job.
            unsafe {
                let _ = CloseHandle(self.0);
            }
        }
    }
}

struct Running {
    child: Child,
    #[cfg(windows)]
    _job: win::JobObject,
}

pub struct Sidecar {
    inner: Mutex<Option<Running>>,
    /// Kept apart from `inner`: a write blocked on a full pipe must never stop `kill` from taking `inner`.
    stdin: Mutex<Option<ChildStdin>>,
    /// Serialises `start` so two restarts cannot interleave.
    start_lock: Mutex<()>,
    /// The last `engine-status` payload, so a UI that attached late (or reloaded) can read what it missed.
    status: Mutex<serde_json::Value>,
    /// A project that changed while a job ran: scanned once the job is over.
    pending_scan: Mutex<Option<String>>,
    generation: AtomicU64,
    last_seen_ms: AtomicU64,
    helloed: AtomicBool,
    tracker: Mutex<JobTracker>,
    pub power: Power,
    log_path: Mutex<PathBuf>,
    started: Instant,
}

fn lock<T>(m: &Mutex<T>) -> std::sync::MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

impl Sidecar {
    pub fn new() -> Self {
        Self {
            inner: Mutex::new(None),
            stdin: Mutex::new(None),
            start_lock: Mutex::new(()),
            status: Mutex::new(json!({"state": "idle"})),
            pending_scan: Mutex::new(None),
            generation: AtomicU64::new(0),
            last_seen_ms: AtomicU64::new(0),
            helloed: AtomicBool::new(false),
            tracker: Mutex::new(JobTracker::default()),
            power: Power::default(),
            log_path: Mutex::new(PathBuf::from("engine.log")),
            started: Instant::now(),
        }
    }

    fn now_ms(&self) -> u64 {
        self.started.elapsed().as_millis() as u64
    }

    pub fn job_active(&self) -> bool {
        lock(&self.tracker).is_active()
    }

    pub fn is_running(&self) -> bool {
        lock(&self.inner).is_some()
    }

    // ------------------------------------------------------------------ spawn / stop
    /// Where the engine lives: dev override, the bundled onedir, or the repository's backend with its venv.
    fn command(app: &AppHandle) -> Result<(PathBuf, Vec<String>, PathBuf), String> {
        if cfg!(debug_assertions) {
            if let Ok(exe) = std::env::var("PODCASTSTUDIO_ENGINE_EXE") {
                let exe = PathBuf::from(exe);
                let cwd = exe.parent().map(PathBuf::from).unwrap_or_default();
                return Ok((exe, vec!["serve".into()], cwd));
            }
        }
        if let Ok(res) = app.path().resource_dir() {
            let exe = res.join("binaries").join("podcast_engine").join("podcast_engine.exe");
            if exe.is_file() {
                let cwd = exe.parent().map(PathBuf::from).unwrap_or_default();
                return Ok((exe, vec!["serve".into()], cwd));
            }
        }
        if !cfg!(debug_assertions) {
            return Err("engine_missing".into()); // a release build runs only the bundled engine, never PATH/env lookups
        }
        let backend = std::env::var("PODCASTSTUDIO_BACKEND")
            .map(PathBuf::from)
            .unwrap_or_else(|_| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("backend"));
        let venv_python = backend.join(".venv").join("Scripts").join("python.exe");
        let python = if venv_python.is_file() { venv_python } else { PathBuf::from("python") };
        Ok((python, vec!["-m".into(), "podcast_engine".into(), "serve".into()], backend))
    }

    /// Start (or restart) the engine. Every failure is also published as an `engine-status` so the UI never shows a blank window.
    pub fn start_or_report(self: &Arc<Self>, app: &AppHandle) -> Result<(), String> {
        let r = self.start(app);
        if let Err(why) = &r {
            self.publish(app, json!({"state": "spawn_failed", "reason": why, "log_path": lock(&self.log_path).to_string_lossy()}));
        }
        r
    }

    fn publish(&self, app: &AppHandle, status: serde_json::Value) {
        *lock(&self.status) = status.clone();
        let _ = app.emit("engine-status", status);
    }

    /// What the UI missed while it was loading: the last status, whether `hello` arrived, whether a job is running.
    pub fn snapshot(&self) -> serde_json::Value {
        json!({
            "running": self.is_running(),
            "ready": self.helloed.load(Ordering::SeqCst),
            "job_active": self.job_active(),
            "status": lock(&self.status).clone(),
        })
    }

    pub fn start(self: &Arc<Self>, app: &AppHandle) -> Result<(), String> {
        let _serial = lock(&self.start_lock);
        self.stop_now();
        let (exe, args, cwd) = Self::command(app)?;
        let log_dir = app.path().app_log_dir().unwrap_or_else(|_| std::env::temp_dir());
        let _ = std::fs::create_dir_all(&log_dir);
        *lock(&self.log_path) = log_dir.join("engine.log");

        let mut cmd = Command::new(&exe);
        cmd.args(&args)
            .current_dir(&cwd)
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        }
        let mut child = cmd.spawn().map_err(|e| format!("spawn_failed: {e}"))?;
        // From here on any failure must not leave a running orphan behind.
        let fail = |child: &mut Child, why: String| -> String {
            let _ = child.kill();
            let _ = child.wait();
            why
        };
        #[cfg(windows)]
        let job = match win::JobObject::kill_on_close() {
            Ok(j) => j,
            Err(e) => return Err(fail(&mut child, format!("job_object: {e}"))),
        };
        #[cfg(windows)]
        {
            if let Err(e) = job.assign(&child) {
                return Err(fail(&mut child, format!("job_assign: {e}")));
            }
        }
        let (Some(stdin), Some(stdout), Some(stderr)) = (child.stdin.take(), child.stdout.take(), child.stderr.take()) else {
            return Err(fail(&mut child, "no_pipes".into()));
        };
        let gen = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        self.helloed.store(false, Ordering::SeqCst);
        self.last_seen_ms.store(self.now_ms(), Ordering::SeqCst);
        *lock(&self.stdin) = Some(stdin);
        *lock(&self.inner) = Some(Running {
            child,
            #[cfg(windows)]
            _job: job,
        });

        let (hello_tx, hello_rx) = mpsc::channel::<()>();
        self.publish(app, json!({"state": "starting", "generation": gen}));
        let threads = [
            self.spawn_stdout_reader(app.clone(), stdout, gen, hello_tx),
            self.spawn_stderr_logger(stderr),
            self.spawn_watchdog(app.clone(), gen, hello_rx),
        ];
        if threads.iter().any(Result::is_err) {
            self.stop_now(); // an engine nobody reads or watches must not keep running
            return Err("thread_spawn_failed".into());
        }
        Ok(())
    }

    /// Kill the engine and everything it started (the Job Object does the tree). No event is emitted.
    pub fn stop_now(&self) {
        self.generation.fetch_add(1, Ordering::SeqCst); // stale reader/watchdog threads see a new generation and go quiet
        // Kill FIRST: a writer blocked on a full pipe holds `stdin`; the kill closes the pipe and frees it.
        if let Some(mut r) = lock(&self.inner).take() {
            let _ = r.child.kill();
            let _ = r.child.wait();
        }
        lock(&self.stdin).take();
        lock(&self.pending_scan).take();
        self.helloed.store(false, Ordering::SeqCst);
        self.settle_job_state();
    }

    /// Polite shutdown (window close): ask the engine, give it 3 s, then kill.
    pub fn shutdown(&self) {
        // The engine is about to exit on purpose: its EOF must not be published as a crash.
        self.generation.fetch_add(1, Ordering::SeqCst);
        let _ = self.write_raw(&format!(r#"{{"v":{},"type":"shutdown"}}"#, proto::PROTOCOL));
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            let exited = match lock(&self.inner).as_mut() {
                Some(r) => matches!(r.child.try_wait(), Ok(Some(_))),
                None => true,
            };
            if exited || Instant::now() >= deadline {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        self.stop_now();
    }

    fn settle_job_state(&self) {
        lock(&self.tracker).reset();
        self.power.set(false);
    }

    // ------------------------------------------------------------------ writing
    fn write_raw(&self, line: &str) -> Result<(), String> {
        let mut g = lock(&self.stdin);
        let w = g.as_mut().ok_or("engine_not_running")?;
        let mut buf = Vec::with_capacity(line.len() + 1);
        buf.extend_from_slice(line.as_bytes());
        buf.push(b'\n');
        w.write_all(&buf).and_then(|()| w.flush()).map_err(|_| "engine_pipe_closed".to_string())
    }

    /// A line from the UI: validated, never inspected beyond the envelope, never logged.
    pub fn send_from_ui(&self, line: &str) -> Result<(), String> {
        proto::validate_outgoing(line)?;
        self.write_raw(line.trim_end_matches(['\r', '\n']))
    }

    /// ARCHITECTURE cancel escalation: a `cancel` the engine does not honour within 5 s means the job thread is wedged
    /// (e.g. a hung ffmpeg or provider call). Kill the whole tree and tell the UI; it offers "restart and continue".
    pub fn arm_cancel_watch(self: &Arc<Self>, app: &AppHandle, line: &str) {
        if proto::parse_envelope(line).map(|e| e.kind) != Some("cancel".to_string()) || !self.job_active() {
            return;
        }
        let me = Arc::clone(self);
        let app = app.clone();
        let gen = self.generation.load(Ordering::SeqCst);
        let _ = std::thread::Builder::new().name("engine-cancel-watch".into()).spawn(move || {
            std::thread::sleep(CANCEL_GRACE);
            if me.generation.load(Ordering::SeqCst) == gen && me.job_active() {
                me.kill_and_report(&app, gen, "cancel_timeout");
            }
        });
    }

    /// A command Rust itself builds (init, set_api_keys, scan_project, list_models ...).
    pub fn send_value(&self, v: &serde_json::Value) -> Result<(), String> {
        self.write_raw(&v.to_string())
    }

    /// The watcher saw a change while a job ran: remember it, scan once the job is over.
    pub fn defer_scan(&self, project: String) {
        *lock(&self.pending_scan) = Some(project);
        if !self.job_active() {
            self.flush_pending_scan(); // the job ended between the caller's check and now
        }
    }

    fn flush_pending_scan(&self) {
        if let Some(project) = lock(&self.pending_scan).take() {
            let _ = self.send_value(&json!({"v": proto::PROTOCOL, "type": "scan_project", "id": "watch", "project_dir": project}));
        }
    }

    // ------------------------------------------------------------------ threads
    fn spawn_stdout_reader(self: &Arc<Self>, app: AppHandle, stdout: std::process::ChildStdout, gen: u64, hello_tx: mpsc::Sender<()>) -> std::io::Result<()> {
        let me = Arc::clone(self);
        std::thread::Builder::new()
            .name("engine-stdout".into())
            .spawn(move || {
                let mut reader = BufReader::new(stdout);
                let mut buf = Vec::new();
                loop {
                    buf.clear();
                    match reader.read_until(b'\n', &mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(_) => {}
                    }
                    if me.generation.load(Ordering::SeqCst) != gen {
                        return; // superseded by a restart
                    }
                    me.last_seen_ms.store(me.now_ms(), Ordering::SeqCst);
                    let line = String::from_utf8_lossy(&buf).trim_end().to_owned();
                    if line.is_empty() {
                        continue;
                    }
                    if let Some(env) = proto::parse_envelope(&line) {
                        if env.kind == "hello" {
                            me.send_init(&app);
                            me.helloed.store(true, Ordering::SeqCst); // "ready" only once `init` is in the pipe
                            let _ = hello_tx.send(());
                        }
                        let action = lock(&me.tracker).on_event(&env);
                        match action {
                            Awake::On => me.power.set(true),
                            Awake::Off => {
                                me.power.set(false);
                                me.flush_pending_scan();
                            }
                            Awake::Keep => {}
                        }
                    }
                    let _ = app.emit("engine-event", line);
                }
                // stdout closed: the engine is gone. Only report it if nobody asked for that.
                if me.generation.load(Ordering::SeqCst) == gen {
                    let code = me.reap_exit_code(gen);
                    me.report_down(&app, gen, "crashed", code);
                }
            })
            .map(|_| ())
    }

    /// Wait briefly for the exited engine so the crash card can show its exit code.
    fn reap_exit_code(&self, gen: u64) -> Option<i32> {
        for _ in 0..20 {
            if self.generation.load(Ordering::SeqCst) != gen {
                return None; // a restart replaced this engine: `inner` is not ours any more
            }
            match lock(&self.inner).as_mut() {
                Some(r) => {
                    if let Ok(Some(status)) = r.child.try_wait() {
                        return status.code();
                    }
                }
                None => return None,
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        None
    }

    fn spawn_stderr_logger(self: &Arc<Self>, stderr: std::process::ChildStderr) -> std::io::Result<()> {
        let path = lock(&self.log_path).clone();
        std::thread::Builder::new()
            .name("engine-stderr".into())
            .spawn(move || {
                let mut file = open_log(&path);
                let mut reader = BufReader::new(stderr);
                let mut buf = Vec::new();
                loop {
                    buf.clear();
                    match reader.read_until(b'\n', &mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(_) => {}
                    }
                    if let Some(f) = file.as_mut() {
                        // Defence in depth: the engine never prints keys, but a stray traceback must not persist one either.
                        let _ = f.write_all(&proto::redact_secrets(&buf));
                        if f.metadata().map(|m| m.len() > LOG_CAP_BYTES).unwrap_or(false) {
                            file = open_log_truncated(&path);
                        }
                    }
                }
            })
            .map(|_| ())
    }

    fn spawn_watchdog(self: &Arc<Self>, app: AppHandle, gen: u64, hello_rx: mpsc::Receiver<()>) -> std::io::Result<()> {
        let me = Arc::clone(self);
        std::thread::Builder::new()
            .name("engine-watchdog".into())
            .spawn(move || {
                match hello_rx.recv_timeout(HELLO_TIMEOUT) {
                    Ok(()) => {}
                    // The reader ended (and reports the crash itself) before any hello.
                    Err(mpsc::RecvTimeoutError::Disconnected) => return,
                    Err(mpsc::RecvTimeoutError::Timeout) => {
                        if !me.helloed.load(Ordering::SeqCst) {
                            me.kill_and_report(&app, gen, "hello_timeout");
                        }
                        return;
                    }
                }
                let mut last_tick = Instant::now();
                loop {
                    std::thread::sleep(Duration::from_secs(2));
                    if me.generation.load(Ordering::SeqCst) != gen {
                        return;
                    }
                    // After system sleep the clock jumps: the engine had no chance to heartbeat, so give it a fresh window.
                    if last_tick.elapsed() > Duration::from_secs(10) {
                        me.last_seen_ms.store(me.now_ms(), Ordering::SeqCst);
                    }
                    last_tick = Instant::now();
                    let silent_for = me.now_ms().saturating_sub(me.last_seen_ms.load(Ordering::SeqCst));
                    if silent_for > SILENCE_LIMIT.as_millis() as u64 {
                        me.kill_and_report(&app, gen, "unresponsive");
                        return;
                    }
                }
            })
            .map(|_| ())
    }

    /// Claim the generation (so only one of reader/watchdog reports), kill the tree, publish the reason.
    fn kill_and_report(&self, app: &AppHandle, gen: u64, reason: &str) {
        let _serial = lock(&self.start_lock); // a concurrent `start` must not have its new engine torn down by a stale thread
        if self.generation.compare_exchange(gen, gen + 1, Ordering::SeqCst, Ordering::SeqCst).is_err() {
            return;
        }
        if let Some(mut r) = lock(&self.inner).take() {
            let _ = r.child.kill();
            let _ = r.child.wait();
        }
        lock(&self.stdin).take();
        self.finish_down(app, reason, None);
    }

    fn report_down(&self, app: &AppHandle, gen: u64, reason: &str, exit_code: Option<i32>) {
        let _serial = lock(&self.start_lock);
        if self.generation.compare_exchange(gen, gen + 1, Ordering::SeqCst, Ordering::SeqCst).is_err() {
            return;
        }
        if let Some(mut r) = lock(&self.inner).take() {
            let _ = r.child.kill(); // already gone in the normal case; guarantees no survivor otherwise
            let _ = r.child.wait();
        }
        lock(&self.stdin).take();
        self.finish_down(app, reason, exit_code);
    }

    fn finish_down(&self, app: &AppHandle, reason: &str, exit_code: Option<i32>) {
        self.helloed.store(false, Ordering::SeqCst);
        self.settle_job_state();
        self.publish(
            app,
            json!({"state": reason, "exit_code": exit_code, "log_path": lock(&self.log_path).to_string_lossy()}),
        );
    }

    /// `init` carries the keys from the keychain; it is written straight to the pipe and dropped.
    fn send_init(&self, app: &AppHandle) {
        let (gemini, anthropic) = secrets::both();
        let root = app.path().app_local_data_dir().ok().map(|p| p.to_string_lossy().into_owned());
        let logs = lock(&self.log_path).parent().map(|p| p.to_string_lossy().into_owned());
        let init = json!({
            "v": proto::PROTOCOL, "type": "init", "id": "init",
            "gemini_api_key": gemini, "anthropic_api_key": anthropic,
            "app_dirs": {"root": root, "logs": logs}, "locale": "he",
        });
        let _ = self.send_value(&init);
    }
}

fn open_log(path: &Path) -> Option<File> {
    OpenOptions::new().create(true).append(true).open(path).ok()
}

fn open_log_truncated(path: &Path) -> Option<File> {
    OpenOptions::new().create(true).write(true).truncate(true).open(path).ok()
}
