# PodcastStudio AI — Architecture Specification

**Status:** **Approved v1.0 for M1.** Written after Milestone 0 and reconciled with PRD v3 on 2026-12-06 (LLM provider abstraction, memory tiers, contract fixes; §11 lists every change). Tests at approval: 27 passing.

| Document | Role |
|---|---|
| [`PRD_v3.md`](PRD_v3.md) | **What** the product does. Product baseline. |
| **`ARCHITECTURE.md`** (this file) | **How** it is built. Authoritative for code structure, contracts and milestones. |
| [`M0_FINDINGS.md`](M0_FINDINGS.md) | Evidence: measurements and spike results that this file relies on. |
| [`ARCHITECTURE_BLUEPRINT.md`](ARCHITECTURE_BLUEPRINT.md) | Audit history and detailed rationale (v2.1–v2.3). Where it disagrees with this file, this file wins. |

---

## 1. Design rules

These rules are applied to every module. They are tie-breakers when a design question comes up.

1. **One engine process, one job at a time.** No job queue, no worker pool, no async framework. The engine uses one thread to read commands and one thread to run the job.
2. **Stages are plain functions.** Each has the form `run_<stage>(ctx) -> dict[str, Path]` and writes its artifacts to `.studio/`. A stage never calls another stage. The only orchestrator is `jobs.py`.
3. **Files are the database.** Project state is JSON on disk, written atomically. There is no SQLite, no ORM and no server.
4. **Each contract is defined once.** Pydantic models in `backend/podcast_engine/models/` are the source of truth. JSON Schemas and TypeScript types are generated from them. Nothing is hand-copied.
5. **The heavy work runs out of process.** ASR runs in a child process (`asr_worker.py`) that exits when it finishes, so its RAM goes back to the OS. The one exception is Tier 3 (§7.4): the worker may stay warm between back-to-back runs, and is always terminated before `export` and on `cancel`. ffmpeg is also a child process; smartcut runs in the engine process as a library (PyAV). The engine process itself stays small (< 300 MB) outside render.
6. **Rust is thin.** It handles OS integration only: windows, spawning and killing the sidecar, the keychain, sleep prevention and file watching. Rust holds no business logic and does not parse payloads beyond the message envelope.
7. **React only presents.** All state lives in the engine and on disk. The UI renders the latest events and the project scan, and sends commands. A UI reload loses nothing.
8. **No speculative abstraction.** There are no plugin registries and no DI containers. There are no base classes with a single subclass. The only exception is the ASR runner interface (`transcribe.py`), which exists because macOS/whisper.cpp is a committed v1.1 target. Even that is a single function signature, not a class hierarchy.
9. **Times are exact.** Timeline math uses integer frames on a verified CFR grid plus `fractions.Fraction`. Floats appear only in ASR word times, and are quantized once when they enter the timeline.
10. **Adapt to free RAM, never to a guess.** `core/hardware.py` computes a `MemoryTier` from `psutil` free RAM when a job starts (§7.4). It sets threads, ASR chunk length, PCM block size and render parallelism. An 8 GB laptop stays crash-safe; a 32 GB workstation runs at full speed. Tiers change throughput only, never results.
11. **One LLM interface, two providers.** `intelligence.py` talks to a small `LlmClient` (`generate(system, transcript, task, schema) -> BaseModel`) with two implementations, Gemini (default) and Anthropic. Nothing else in the engine knows which provider is active (§7.6).
12. **Fail loudly, resume cheaply.** Every error has a code and a Hebrew message. Every expensive stage has a cache key, so after a crash or a cancel the job resumes from the first stage that is not done.

---

## 2. Repository layout

```
SpeedLightStudio/
├── docs/                      PRD_v3.md · ARCHITECTURE.md · M0_FINDINGS.md · ARCHITECTURE_BLUEPRINT.md
├── training/                  sample media for spikes (git-ignored binaries)
├── backend/                   ── Python engine (sidecar). Owns ALL media, ASR, timeline, rendering, project state
│   ├── pyproject.toml · uv.lock
│   ├── podcast_engine/
│   │   ├── __main__.py        `python -m podcast_engine` → IPC mode;  `… run <project>` → CLI mode (same code path)
│   │   ├── ipc/
│   │   │   ├── channel.py     proto fd setup (dup stdout → private fd, redirect fd 1 → stderr), send(), read loop
│   │   │   └── handlers.py    one function per command type → calls workspace/* or jobs.start()
│   │   ├── core/
│   │   │   ├── timebase.py    Fraction fps, frame↔time↔sample, quantize()
│   │   │   ├── atomic.py      write_json_atomic(), read_json(), project lock file
│   │   │   ├── paths.py       app dirs, model dir, scratch dir, Hebrew path helpers (GetShortPathNameW fallback)
│   │   │   ├── procs.py       run(cmd) / spawn(cmd) with cancel + tree kill; ffmpeg/ffprobe wrappers
│   │   │   ├── hardware.py    profile(), select_compute_type(), MemoryTier + TierPlan, preflight(ram, disk)   [profile/compute type exist, M0]
│   │   │   └── errors.py      EngineError(code, he_message, retryable)
│   │   ├── models/            Pydantic v2 = single source of truth for every contract
│   │   │   ├── state.py       ProjectMeta (.studio/project.json), ProjectState (.studio/state.json), StageState, ProjectSummary
│   │   │   ├── media.py       MediaInfo, SourceTrack
│   │   │   ├── transcript.py  Word, Sentence, Transcript
│   │   │   ├── edit.py        ReportCommand, KeepInterval, Insert, Marker, Decisions, Review
│   │   │   ├── timeline.py    TimelineOffsetMap, Segment
│   │   │   ├── persona.py     Persona (editorial_persona.yaml)
│   │   │   ├── assets.py      AssetsMap (assets_map.yaml)
│   │   │   ├── llm.py         provider-neutral structured-output models (CleanupPlan, StructurePlan, …) + LlmSettings
│   │   │   └── ipc.py         Envelope + every command/event payload (discriminated union on `type`)
│   │   │                      (`allow_cloud` is stored only in ProjectMeta, `.studio/project.json`, §6.2a)
│   │   ├── workspace/
│   │   │   ├── root.py        workspace marker (ULID), connect, locate-after-drive-letter-change
│   │   │   └── projects.py    create/scaffold, scan (inventory + settle check + junk filter), adopt
│   │   ├── pipeline/
│   │   │   ├── jobs.py        the orchestrator: stage list, cache keys, resume, cancel, progress
│   │   │   ├── ingest.py      ffprobe, CFR check/conform, audio_48k.wav + audio_16k.wav, envelope, room tone
│   │   │   ├── transcribe.py  runner interface + chunk planning; spawns asr_worker; merges chunks
│   │   │   ├── asr_worker.py  child process: faster-whisper over 16 kHz chunks, one JSON per chunk, exits
│   │   │   ├── align.py       word-boundary refinement on the 10 ms energy envelope, sentence building
│   │   │   ├── cleanup.py     deterministic silences / fillers / retake candidates
│   │   │   ├── llm_client.py  LlmClient: GeminiClient (google-genai) · AnthropicClient (anthropic); retries, 429 backoff, caching
│   │   │   ├── intelligence.py LLM calls (A: cleanup, B: chapters + shorts), anchor resolution
│   │   │   ├── rough_cut/     lexer.py · hebrew_norm.py · snapper.py · executor.py      [exist, M0]
│   │   │   ├── guardrails.py  Sponsor Shield, shorts count/duration fitting
│   │   │   ├── optimizer.py   KeepIntervals → frame segments: pads, J-cuts, crossfades, patches
│   │   │   ├── offsets.py     TimelineOffsetMap build + source→master mapping
│   │   │   └── export/
│   │   │       ├── master_render.py   smartcut video + continuous 48 kHz PCM audio → mux
│   │   │       ├── shorts_render.py
│   │   │       ├── captions_writer.py Full_Podcast_Clean.srt · Short_NN.srt · Full_Podcast_Transcript.txt
│   │   │       ├── xmeml_writer.py    Edit_Timeline_Premiere.xml (FCP7)
│   │   │       ├── fcpxml_writer.py   Edit_Timeline.fcpxml
│   │   │       ├── otio_writer.py     Edit_Timeline.otio
│   │   │       ├── edl_markers.py     Markers_Resolve.edl
│   │   │       └── report_writer.py   timecodes_report.txt (EDL map + YouTube chapters)
│   │   └── vendor/            EMPTY. smartcut==1.7 is a pinned PyPI dependency; code is vendored here only if it ever needs patching (§8.3)
│   ├── tests/
│   │   ├── unit/              pure functions (norm, lexer, snapper, timebase, offsets, guardrails, writers)
│   │   ├── golden/            Episode 81 report + expected outputs; NLE XML goldens; SRT goldens
│   │   └── integration/       short real clips through the whole pipeline (marked slow)
│   ├── spikes/                M0 scripts and fixtures (kept as runnable evidence; not imported by the engine)
│   ├── profiles/              editorial_persona.example.yaml · assets_map.example.yaml · encoders.yaml
│   ├── schemas/               GENERATED JSON Schemas (committed; CI fails if stale)
│   └── scripts/               gen_schemas.py · fetch_ffmpeg.py · bundle_sidecar.py
└── frontend/                  ── Tauri v2 desktop app
    ├── package.json · tsconfig.json · vite.config.ts · tailwind.config.ts · index.html
    ├── src/                   React + TypeScript + Tailwind, Hebrew RTL (dir="rtl" on <html>)
    │   ├── main.tsx · App.tsx           screen switch (no router lib: 5 screens, one state var)
    │   ├── types/generated/             GENERATED from backend/schemas (never edited by hand)
    │   ├── engine.ts                    send(cmd) via invoke("engine_send"); onEvent() via listen("engine-event")
    │   ├── stores/                      zustand: workspace.ts · projects.ts · job.ts (event reducers only)
    │   ├── i18n/he.ts                   error/log code → Hebrew text
    │   ├── screens/                     Hub.tsx · Setup.tsx · Processing.tsx · Review.tsx · Settings.tsx
    │   └── components/
    │       ├── hub/                     WorkspaceBar.tsx · ProjectCard.tsx · ReadOnlyFileViewer.tsx
    │       ├── setup/ · processing/ · review/ · settings/
    │       └── common/                  Bidi.tsx (<bdi>), Badge.tsx, RangeSlider.tsx (RTL dual thumb)
    └── src-tauri/
        ├── Cargo.toml · tauri.conf.json · capabilities/default.json
        ├── binaries/                    bundled sidecar (PyInstaller onedir) + ffmpeg/ffprobe (externalBin)
        └── src/
            ├── main.rs                  builder, plugins (dialog, opener, fs read-only scope), command registration
            ├── sidecar.rs               spawn in Job Object (KILL_ON_JOB_CLOSE), NDJSON line relay, hello timeout,
            │                            heartbeat watchdog, restart; injects API key into `init`
            ├── secrets.rs               keyring crate: get/set/delete `gemini_api_key`, `anthropic_api_key` (two entries)
            ├── power.rs                 keepawake while a job runs
            ├── watcher.rs               notify-debouncer on <project>/input and /output → `scan_project`
            └── commands.rs              #[tauri::command] thin wrappers (engine_send, pick_folder, reveal, keys)
```

**Implementation status after M0:** `core/hardware.py` and `pipeline/rough_cut/*` exist and are tested (27 tests, including 4 Episode 81 goldens: one on real ivrit ASR words). Everything else is created in the milestone that needs it. The tree above is not scaffolded up front with empty files.

**Mapping to PRD v3 names:** the PRD lists `rough_cut/parser.py · normalizer.py · viterbi.py`. The code uses `lexer.py` (parse + structure), `hebrew_norm.py` (normalization) and `snapper.py` (drift estimation + monotonic Viterbi). Same responsibilities, already tested; they are not renamed.

---

## 3. Responsibilities and boundaries

| Concern | Owner | Never in |
|---|---|---|
| Media probing, CFR check, audio extraction | `backend/pipeline/ingest.py` | Rust, React |
| ASR, alignment, cleanup, LLM calls | `backend/pipeline/*` | Rust, React |
| Rough-cut parsing → KeepIntervals | `backend/pipeline/rough_cut/*` | Rust, React |
| Timeline math (`TimelineOffsetMap`) | `backend/pipeline/offsets.py` + `core/timebase.py` | Rust, React (UI only displays times the engine computed) |
| Rendering and all exports | `backend/pipeline/export/*` | Rust, React |
| Project state (`.studio/*.json`) | `backend` (only writer) | Rust and React read nothing in `.studio/` directly. They ask `scan_project` / `list_projects` |
| Workspace marker, scaffolding, inventory | `backend/workspace/*` | Rust (Rust only remembers the last root path in app config) |
| Window lifecycle, sidecar spawn/kill, crash detection | `frontend/src-tauri/sidecar.rs` | Python |
| LLM API keys at rest (Gemini, Anthropic) | `frontend/src-tauri/secrets.rs` (OS keychain) | disk, env vars, logs, React state |
| Sleep prevention | `frontend/src-tauri/power.rs` | Python |
| File-system watching | `frontend/src-tauri/watcher.rs` (debounced → asks engine to rescan) | Python (no watcher thread in the engine) |
| Folder pickers, "open in Explorer", read-only file viewer bytes | Tauri plugins (dialog, opener, fs read-only scope on the workspace) | Python |
| Presentation, i18n, input validation UX | `frontend/src` | — (no business rules; e.g. the shorts range limits come from the generated schema) |

**Built-in read-only viewer (PRD Screen 1):**

| File type | How it is shown |
|---|---|
| `.txt` / `.srt` | Read through the Tauri fs plugin, limited to the workspace root, read-only. |
| `.docx` | The engine converts it (`preview_text{path}` → plain text, the same `load_report()` the parser uses). The UI shows exactly what the parser sees. |
| Audio/video | Plays through the asset protocol (`convertFileSrc`), scoped to the workspace. |

---

## 4. Runtime topology

```mermaid
flowchart RL
  subgraph UI["frontend/src (WebView2, RTL)"]
    Screens --> Stores
  end
  subgraph Shell["frontend/src-tauri (Rust)"]
    CMD[commands.rs] --> SC[sidecar.rs]
    WA[watcher.rs] --> SC
    SEC[secrets.rs] --> SC
    PW[power.rs]
  end
  subgraph Job["Windows Job Object: KILL_ON_JOB_CLOSE"]
    ENG["podcast_engine (python)\nmain thread: stdin reader\njob thread: jobs.run()"]
    ASR["asr_worker.py (child)\nfaster-whisper int8"]
    FF["ffmpeg / ffprobe (children)"]
    SM["smartcut (in-process lib, PyAV)"]
    ENG --> ASR
    ENG --> FF
    ENG --- SM
  end
  Stores -- "invoke(engine_send, cmd)" --> CMD
  SC -- "emit(engine-event, line)" --> Stores
  SC -- "stdin: NDJSON commands" --> ENG
  ENG -- "proto fd: NDJSON events (ensure_ascii)" --> SC
  ENG -- "stderr: human log" --> SC
  ENG -. "reads/writes" .-> FS[("Workspace Root\n<project>/input · output · .studio")]
```

- **Transport.** The engine dups the original stdout to a private fd for protocol messages, then points fd 1 at stderr. Anything a C++ library prints therefore cannot corrupt the protocol. Every line is `json.dumps(obj, ensure_ascii=True)` + `\n`. The sidecar runs with `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8`. (M0 F4: piped stdout on this machine defaults to cp1255.)
- **Rust relays lines verbatim** to the WebView as `engine-event` and reads only `type`, `job` and `code`. It needs them to toggle keepawake (`job_accepted` → on, `job_done`/`job_cancelled`/`error` → off), for the hello timeout and the heartbeat watchdog, and to detect crashes.
- **Concurrency inside the engine.** The main thread blocks on stdin lines and dispatches, and **never does slow work**. On `start_job` it checks only two things: no job is already running (else `E_BUSY`) and the project lock can be taken (else `E_PROJECT_LOCKED`). It then spawns the job worker thread and returns. Everything slow (`preflight`: the 5-second file-settle check, `head_tail_sha256` fingerprints, RAM and disk checks, model check) runs **inside the worker thread**, which ends it by emitting either `job_accepted` or `error`. `send()` holds a lock. Cancel sets a `threading.Event` and terminates the current child process. A `cancel`, `ping` or `scan_project` arriving during preflight is answered immediately. That is all the concurrency there is.

---

## 5. Lifecycles

### 5.1 Startup handshake

```mermaid
sequenceDiagram
  participant UI as React
  participant R as Rust
  participant E as Engine
  R->>R: create Job Object, spawn engine (cwd=app dir, env PYTHONUTF8=1)
  E->>E: truststore.inject_into_ssl(); dup proto fd; load app config
  E-->>R: hello {engine_version, protocol:1, pid}
  Note over R: no hello in 10 s → kill, show "המנוע לא עלה" + log path
  R->>E: init {gemini_api_key?, anthropic_api_key?, app_dirs, locale:"he"}   (keys read from keychain here, memory only)
  E-->>R: hardware {ram_total_gb, ram_free_gb, memory_tier, asr_device, compute_type, est_rtf, warnings[]}
  R-->>UI: engine-event(hello, hardware) → header badge
  UI->>R: engine_send(workspace_connect {path, expected_workspace_id})
  E-->>UI: workspace_info | error E_WORKSPACE_* (→ relocation banner → workspace_locate)
  UI->>R: engine_send(list_projects)   (root omitted → the connected workspace)
  E-->>UI: projects {items: ProjectSummary[]}
```

`hardware.compute_type` is chosen at runtime from `ctranslate2.get_supported_compute_types()`. On CPU that is `int8`, on CUDA `int8_float16`. If no preferred type is available the engine raises `E_ASR_INIT`. There is never a silent fallback.

### 5.2 Job execution (including the review pause)

```mermaid
sequenceDiagram
  participant UI
  participant R as Rust
  participant E as Engine (jobs.py)
  participant W as asr_worker
  UI->>E: start_job {project_dir, mode, settings, outputs}
  Note over E: main thread: busy? lock (.studio/.lock host+pid)? → spawn job thread, return at once
  E->>E: job thread: preflight (settle 5 s, head_tail_sha256, RAM → MemoryTier, disk, model)
  E-->>UI: job_accepted {job, stages, memory_tier} | error {code}
  R->>R: keepawake ON
  loop each stage
    E->>E: compute cache_key; equal to state.json → stage(skipped_cached)
    E-->>UI: stage(started) … progress (≤4 Hz) … artifact
    opt transcribe
      E->>W: spawn asr_worker --audio cache/audio_16k.wav --chunks plan.json --out .studio/asr/  (plan from the MemoryTier + envelope valleys, §7.2)
      W-->>E: stderr progress lines (chunk i/n); one atomic JSON per finished chunk
      W->>W: exit (all model RAM released)
    end
    E->>E: write stage result into state.json (atomic)
  end
  E-->>UI: awaiting_review {decisions summary}
  Note over E: job thread waits on review Event (no CPU). Cancel still works.
  UI->>E: submit_review {review}
  E->>E: optimize → export (per-item status)
  E-->>UI: job_done {outputs, duration_sec, llm_cost_usd}
  R->>R: keepawake OFF; watcher sees output/ changes → scan_project → card refresh
```

| Stage | Inputs | Artifacts (under `.studio/` unless noted) | Resume granularity |
|---|---|---|---|
| `ingest` | `input/` selection | `cache/media_info.json`, `cache/audio_48k.wav`, `cache/audio_16k.wav`, `cache/envelope_10ms.npy`, `roomtone.wav` | whole stage (minutes) |
| `transcribe` | `audio_16k.wav`, model rev, hotwords | `asr/chunk_NNN.json` → `transcript.json` | **per 10-min chunk** |
| `decide` | transcript, persona, mode, report | `decisions.json` (KeepIntervals, inserts, markers, shorts, chapters, sponsor blocks) | per LLM call (A, B) |
| `review` | decisions | `review.json` (user edits) | human |
| `optimize` | decisions + review + media info | `timeline.json`, `offset_map.json` | whole stage (seconds) |
| `export` | timeline, offset map, sources, assets | `output/*` | **per output item** |

`cache_key = sha256(stage_version, input artifact hashes, relevant settings)`. When the user changes the Shorts range, the keys for `decide` (call B only), `review`, `optimize` and the Shorts export items change. `decide` hashes the whole merged persona + run settings except the fields named in `decide.KEY_EXCLUDED_*`, so a new field invalidates by default. Transcription is untouched, which is what the PRD's "Resume / Re-run with new settings" means.

### 5.3 Crash and resume

```mermaid
sequenceDiagram
  participant R as Rust
  participant E as Engine
  participant UI
  E--xR: process exits ≠ 0  (or no heartbeat for 30 s → Rust kills the Job)
  R-->>UI: engine-event(engine_crashed {exit_code, log_path})
  UI->>UI: card shows "נכשל — המשך מהשלב האחרון"
  UI->>R: user clicks resume
  R->>E: respawn → hello → init
  UI->>E: start_job {project_dir, from_stage: null}  (null = first stage not done)
  E->>E: stale .lock with dead pid on this host → take over; status "running" from the dead run → "stale"
  E->>E: transcribe: chunks already on disk are skipped; export: items "done" are skipped
```

**Durability rules:**

- Every JSON write goes to a temp file, then `fsync`, then `os.replace` (`core/atomic.py`). Before each write, `state.json.bak` is kept.
- A corrupt `state.json` falls back to `.bak`. If both are corrupt the engine raises `E_STATE_CORRUPT`, but the artifacts are still there and the run can be rebuilt from them.
- Output files are written as `output/.<name>.partial` and renamed when complete. A half-written MP4 never appears under its final name.
- `E_STORAGE_UNAVAILABLE` (the drive was unplugged mid-run) is retryable. The job stops, and resume continues once the workspace is found again via its marker, even under a new drive letter.

### 5.4 Cancellation

```mermaid
sequenceDiagram
  participant UI
  participant R as Rust
  participant E as Engine
  UI->>R: engine_send(cancel {job})
  R->>E: cancel
  E->>E: cancel_event.set(); terminate current child (asr_worker/ffmpeg) via procs.kill_tree
  E->>E: discard *.partial of the running item; keep every finished chunk/stage/item
  E-->>UI: job_cancelled {job, stage}   (≤ 2 s)
  Note over R: no ack in 5 s → TerminateJobObject (kills engine + all children) → respawn engine
  R->>R: keepawake OFF
```

Long-running loops check `cancel_event` at least once per second: per chunk, per render segment, and between ffmpeg calls. smartcut runs in process, so its call is wrapped and checked per segment. If it does not return, the 5 s Rust escalation applies.

---

## 6. Data contracts

All of the models below live in `backend/podcast_engine/models/` with `model_config = ConfigDict(extra="forbid")`. Three rules apply to every one of them:

- **Times:** float seconds in `transcript.json`; integer frames everywhere from `optimize` on.
- **Paths:** stored relative to the project dir when they are inside it, absolute otherwise, always with forward slashes.
- **Versioning:** every file carries `schema_version`, and `models/` contains the migration functions.

### 6.1 Schema generation (single source of truth)

```
backend/podcast_engine/models/*.py
   │  uv run python scripts/gen_schemas.py        (model_json_schema(), one file per top-level model)
   ▼
backend/schemas/*.schema.json                     (committed)
   │  npm run gen:types  (json-schema-to-typescript)
   ▼
frontend/src/types/generated/*.ts                 (committed)
```

CI and the pre-commit check regenerate both and fail on any diff.

**Rust:** it reads only the envelope (`v`, `type`, `id`, `job`, `code`), so it uses a five-field `serde` struct and treats the rest as `serde_json::Value`. Generating full Rust types (`typify`) is deferred until Rust needs to read a payload field. That is a deliberate KISS deviation from "generate Rust types" and needs your approval (§10).

### 6.2 `.studio/state.json` — `ProjectState`

```jsonc
{
  "schema_version": 1,
  "engine_version": "0.1.0",
  "project_id": "01JF…",                        // ULID; must equal project.json.project_id (checked on load)
  "mode": "auto" | "rough_cut",
  "workspace": { "workspace_id": "01JE…", "scratch_dir": null },   // scratch_dir set when cache is redirected off a full volume
  "inputs": {                                    // what the user selected in Setup (auto-filled from input/)
    "video": [{ "path": "input/Raw_Episode_Video.mp4", "fingerprint": { "size": 0, "mtime_ns": 0, "head_tail_sha256": "…" } }],
    "audio": [{ "path": "input/External_Audio_Recorder.wav", "fingerprint": {…}, "role": "main" }],  // [] = use the video's audio
    "audio_stream": 1,
    "report": { "path": "input/Rough_Cut_Report.docx", "sha256": "…" } | null
  },
  "settings": {                                  // effective settings snapshot for this run
    "persona_path": "profiles/editorial_persona.yaml", "persona_sha256": "…",   // absolute, or relative to the app profiles dir
    "assets_map_path": "profiles/assets_map.yaml", "assets_map_sha256": "…",
    "shorts": { "min_count": 3, "max_count": 8, "min_duration_sec": 30, "max_duration_sec": 95 },
    "episode": { "mode": "range", "min_min": 55, "max_min": 70 },
    "outputs": ["master", "srt_full", "transcript_txt", "xmeml", "fcpxml", "otio", "edl_markers", "report", "shorts"],
    "allow_cloud": true,                         // SNAPSHOT of project.json.allow_cloud at job start (never the source of truth)
    "llm": { "provider": "gemini", "model": "gemini-3.8-flash" }
  },
  "hardware": { "asr_device": "cpu", "compute_type": "int8", "memory_tier": "standard", "cpu_threads": 5, "asr_chunk_min": 10, "measured_rtf": null },
  "stages": {
    "ingest":     { "status": "done", "cache_key": "…", "started_at": "…", "finished_at": "…", "warnings": [] },
    "transcribe": { "status": "running", "cache_key": "…", "progress": { "done": 7, "total": 12 } },
    "decide":     { "status": "pending" },
    "review":     { "status": "pending" },
    "optimize":   { "status": "pending" },
    "export":     { "status": "pending", "items": { "master": "pending", "Short_01": "pending" } }
  },
  "last_error": { "code": "E_DISK_SPACE", "stage": "ingest", "at": "…", "details": {} } | null
}
```

- **Stage status values:** `pending | running | done | failed | stale | approved` (`approved` applies to `review` only).
- **What the UI badges are derived from:** `ProjectSummary` is computed by `scan_project` from this file plus the folder listings.

### 6.2a `.studio/project.json` — `ProjectMeta`

Immutable identity plus the one persistent per-project privacy flag. Defined in `backend/podcast_engine/models/state.py`, written once at `create_project`, edited only through `update_project_meta`.

```jsonc
{ "schema_version": 1,
  "project_id": "01JF…",                 // ULID
  "display_name": "למי אכפת 81",
  "created_at": "2026-12-06T18:02:11Z",
  "workspace_id": "01JE…",               // the workspace marker this project was created under
  "allow_cloud": true }                  // false = Local-Only / NDA: no LLM call is ever made for this project
```

`allow_cloud` lives **only** here (the persona's `llm` block has no such key). `state.json.settings.allow_cloud` is a per-run snapshot for the audit trail. The check `if not meta.allow_cloud: raise E_LOCAL_ONLY` is inside `LlmClient` itself, so no code path can skip it.

### 6.3 `.studio/transcript.json`

```jsonc
{ "schema_version": 1, "language": "he",
  "model": "ivrit-ai/whisper-large-v3-turbo-ct2@72ad623a", "compute_type": "int8",
  "words":     [ { "id": 1, "text": "שלום", "start": 12.48, "end": 12.91, "prob": 0.93, "speaker": "A" } ],
  "sentences": [ { "id": "U0001", "speaker": "A", "w0": 1, "w1": 14, "start": 12.48, "end": 17.02, "text": "…" } ] }
```

Sentence IDs (`U0001`) are what the LLM sees and references: `[U0001|A|00:12] text…`. A run-on sentence longer than 40 words also carries inline `[W#]` IDs. This is M0-validated: sentence-level IDs plus fuzzy quote snapping. The same snapper serves the rough-cut executor and Claude's anchors.

### 6.4 Edit decisions — `KeepInterval` is the canonical form

Every mode produces the same thing:

- **AI Auto-Edit:** deterministic cleanup plus LLM deletes, subtracted from the whole episode.
- **Rough cut:** keep-list, cut-list or the paired enter/exit format.

```jsonc
// .studio/decisions.json
{ "schema_version": 1, "mode": "rough_cut",
  "keeps": [ { "id": "K01", "w_start": 1740, "w_end": 3011, "confidence": "green",
               "provenance": [{ "source": "report", "lines": [8, 9] }], "tags": [] } ],
  "inserts":  [ { "asset": "intro", "mode": "insert_external", "after_keep": "K01", "slot_report": null, "line": 7 },
                { "asset": "meunyan_beat", "mode": "insert_external", "after_keep": "K26",
                  "slot_report": ["6240/1", "6264/1"], "line": 61 } ],   // exact Fraction seconds as "num/den" strings, never floats
  "markers":  [ { "category": "CAM", "at_word": 15210, "note": "עינת בשני הפריימים סומכת עלייך", "line": 44 } ],  // CAM | NOTE | SPONSOR | BEAT
  "sponsor_blocks": [ { "w_start": 11002, "w_end": 11240, "lines": [18, 19] } ],
  "audio_patches": [],                       // AUDIO_PATCH: mute+room tone inside a keep (cough), no video cut
  "chapters": [ { "at_word": 1740, "title_he": "…" } ],
  "shorts":   [ { "id": "Short_01", "w_start": 2210, "w_end": 2390, "virality": 82, "title_he": "…", "fit": "in_range" } ],
  "snaps":    [ { "anchor": "L8.keep.in", "quote": "…", "word": 1740, "score": 96, "margin": 31, "dt": 4.1, "confidence": "green", "alternatives": [] } ],
  "drift":    { "drift_sec": 4.08, "samples": 44 } }
```

**Units.** Report times (`slot_report`, `t_in`, `t_out`) are exact `Fraction` seconds serialized as `"num/den"` strings. `optimize` converts them to integer master frames once, using the CFR rate from `media_info.json`. Transcript word times stay float (analysis only). No float ever reaches the timeline.

`review.json` stores only the user's overrides: chosen alternative per snap, ±1-word nudges, a short accepted or rejected, title edits. `optimize` applies them on top of `decisions.json`. Decisions are never rewritten by the UI.

### 6.5 `.studio/offset_map.json` — `TimelineOffsetMap`

This is the single mapping from source to master. The SRT, the transcript TXT, every NLE timeline, the timecodes report and the Shorts are all derived from it. It is multi-track-ready: v1 has one video plus one audio source.

`markers[]` of the offset map is `{category, master_frame, note}` with category `CAM | NOTE | SPONSOR | BEAT` (from the report) plus `SPONSOR_END` (derived by `optimize`: the first frame after a Sponsor Shield block, a "המשך" chapter). `audio_patches[]` = `{master_in, frames}`; `roomtone_path` is the tile used for patches and for assets without sound. The NLE writers (`nle_common.py`) map categories to a tag and a Resolve colour: CAM Blue, NOTE Yellow, SPONSOR Red, SPONSOR_END Pink, BEAT Green.

```jsonc
{ "schema_version": 1,
  "fps": { "num": 50, "den": 1 },             // master rate = the verified CFR rate of the primary video
  "sample_rate": 48000,
  "sources": [
    { "id": "V1", "kind": "video", "path": "input/Raw_Episode_Video.mp4", "stream": 0 },
    { "id": "A1", "kind": "audio", "path": "input/Raw_Episode_Video.mp4", "stream": 1,
      "offset_samples": 0, "sync": { "method": "embedded", "confidence": 1.0 } }  // external recorder: method "xcorr"
  ],
  "segments": [                                // ordered; half-open frame ranges; master_in is the running sum
    { "kind": "source", "keep": "K01", "video": "V1", "audio": "A1", "src_in": 25775, "src_out": 28500, "master_in": 0,
      "audio_lead_frames": 0, "crossfade_ms": 25 },
    { "kind": "asset",  "asset": "intro", "frames": 375, "master_in": 2725 },
    { "kind": "source", "keep": "K02", "video": "V1", "audio": "A1", "src_in": 28550, "src_out": 79350, "master_in": 3100,
      "audio_lead_frames": 2, "crossfade_ms": 25 }   // J-cut: audio starts 2 frames before the picture cut
  ],
  "master_frames": 312000 }
```

The core API (`offsets.py`) is pure functions, all property-tested:

- `src_frame_to_master(map, source_id, f) -> int | None` returns `None` when the frame was cut.
- `src_time_to_master(map, source_id, t: Fraction) -> Fraction | None` quantizes to the frame grid first.
- `master_frame_to_sample(f) = f * 48000 * den // num`. This is exact for integer rates; for 29.97 the sample offset is `round(k*48000*den/num)` from absolute indices, never accumulated, so drift stays ≤ 0.5 samples.

Monotonicity, total length, and that no word maps inside a cut are invariants enforced in tests.

### 6.6 NDJSON IPC (protocol v1)

Every message is one line with the envelope `{"v":1, "type":"…", "id":"<uuid>", "job":"<id>|null", "ts":"<iso>", …payload}`. Lines are ASCII-only (`ensure_ascii`), at most 16 MB each (a 2-hour review_data is 2-4 MB).

| Rust/UI → Engine | Payload | Reply |
|---|---|---|
| `init` | `gemini_api_key?`, `anthropic_api_key?`, `app_dirs`, `locale` | `hardware` |
| `set_api_keys` | `gemini_api_key?`, `anthropic_api_key?` (Settings saved a key; Rust has already stored it in the keychain) | `ack` |
| `workspace_connect` | `path`, `expected_workspace_id?` | `workspace_info` \| `error` |
| `workspace_locate` | `workspace_id` | `workspace_found{path}` \| `workspace_not_found` |
| `list_projects` | `root?: str \| None = None` (default: the connected workspace root) | `projects{items}` |
| `create_project` | `root?` (default as above), `display_name` | `project_created` |
| `update_project_meta` | `project_dir`, `display_name?`, `allow_cloud?` (the NDA toggle) | `project_meta{meta}` |
| `scan_project` | `project_dir` | `project_scan{inputs, outputs, summary}`, then `source_durations{project_dir, inputs}` when a video is measured for the first time |
| `select_inputs` | `project_dir`, `video[]`, `audio[]?`, `audio_stream?`, `report?` | persists `.studio/selection.json` → `inputs_selected{inputs}` |
| `preview_text` | `path` | `text{content}` (.docx → text, for the viewer) |
| `get_persona` | `scope: "app" \| project_dir` | `persona{yaml_text, parsed}` (text kept byte-exact for comment-preserving edits) |
| `validate_persona` | `yaml_text` | `persona_validation{ok, errors[{path, code, he_message}]}` (every Pydantic and cross-field rule) |
| `save_persona` | `scope`, `yaml_text` | `persona_saved{sha256}` \| `error E_PERSONA_INVALID{errors}`. Always re-validates; never writes an invalid file. |
| `get_assets_map` | `scope` | `assets_map{yaml_text, parsed, availability{key: bool}}` (green/red per asset file) |
| `save_assets_map` | `scope`, `yaml_text` | `assets_map_saved{sha256}` \| `error E_ASSETS_INVALID{errors}` |
| `start_job` | `project_dir`, `mode`, `inputs`, `settings`, `from_stage?` | `job_accepted` \| `error` |
| `submit_review` | `job`, `review` | (job continues) |
| `cancel` | `job` | `job_cancelled` |
| `preview_request` | `project_dir`, `src_in`, `src_out` | `preview_ready{path}` (480p) |
| `ping` / `shutdown` | — | `pong` / exit 0 |

| Engine → Rust/UI | Payload |
|---|---|
| `hello` | `engine_version`, `protocol`, `pid` |
| `hardware` | `ram_total_gb`, `ram_free_gb`, `memory_tier`, `cpu`, `gpu?`, `asr_device`, `compute_type`, `est_rtf`, `warnings[]` |
| `job_accepted` | `stages[]`, `memory_tier` (sent only after preflight passed) |
| `stage` | `stage`, `status` (`started`, `done`, `skipped_cached`, `failed`) |
| `progress` | `stage`, `percent`, `eta_sec?`, `rss_mb`, `detail_code?` |
| `log` / `warning` | `code`, `args`, `severity` (UI translates `code` with `i18n/he.ts`) |
| `awaiting_review` | `decisions_path`, `summary` |
| `artifact` | `kind`, `path` |
| `job_done` | `outputs[]`, `duration_sec`, `llm_cost_usd?` |
| `job_cancelled` | `stage` |
| `error` | `code`, `stage?`, `retryable`, `he_message`, `details` |
| `heartbeat` | `rss_mb` every 5 s (30 s of silence → Rust treats the engine as hung) |

Error codes are as in the blueprint §3.2.5, plus `E_PERSONA_INVALID`, `E_ASSETS_INVALID`, `E_CHUNK_PLAN`, and the warnings `W_LOW_RAM`, `W_CACHE_REDIRECTED`, `W_CHUNK_NO_SILENCE`, `W_LLM_FREE_TIER` (§7.2, §7.4, §7.6). The `E_API_*` codes are provider-neutral: `details.provider` says which provider failed.

**Cross-field validation lives in Python only** and is exposed to the UI through `validate_persona`; the UI never re-implements it. The rules are `min_count ≤ max_count`, `max_duration_sec − min_duration_sec ≥ 10`, `5 ≤ min_duration_sec`, `max_duration_sec ≤ 180`, and `pads.after_ms ≥ jcut_frames/fps*1000 + crossfade_ms/2`. The generated TypeScript types carry field shapes only.

### 6.7 `editorial_persona.yaml` (Pydantic `Persona`)

Blueprint §3.2.2 is kept, with these locked changes:

```yaml
schema_version: 1
show: { name: "למי אכפת", language: he,
        hosts: [ { id: A, name: "עינת", channel: left }, { id: B, name: "אלי", channel: right } ] }
asr: { hotwords: ["עינת", "סופר-פארם", "ההסתדרות", "מעוניין"] }
subtitles: { max_chars_per_line: 42, max_lines: 2, max_cps: 17, rtl_mode: rlm, bom: true }
cleanup: { max_silence_ms: 700, target_pause_ms: 250, crossfade_ms: 25, jcut_frames: 2,
           pads: { before_ms: 150, after_ms: 200 }, filler_words: ["אממ", "אהה"] }
shorts:
  min_count: 3        # 0 = skip Shorts
  max_count: 8
  min_duration_sec: 30
  max_duration_sec: 95
  aspect: "16:9"      # v1 renders 16:9 only
  crop_9x16:          # OPTIONAL static per-speaker crop boxes (normalized 0–1), written into the per-short NLE files
    A: { x: 0.05, y: 0.0, w: 0.316, h: 1.0 }
    B: { x: 0.63, y: 0.0, w: 0.316, h: 1.0 }
sponsors:             # Sponsor Shield; terms are matched with hebrew_norm.collapse on both sides
  - { name: "סופר-פארם", terms: ["סופר פארם"] }
  - { name: "ההסתדרות", terms: ["הסתדרות", "ביחד"] }
sponsor_block_gap_sec: 300   # sponsor-tagged keeps closer than this merge into one protected block (M0)
llm:                  # no allow_cloud here: that is per project, in project.json (§6.2a)
  provider: gemini    # gemini (default) | anthropic
  gemini:    { model: "gemini-3.8-flash", thinking: low }    # any id from models.list; resolved at M5
  anthropic: { model: "claude-sonnet-5-5", effort: medium }  # any valid Anthropic id, e.g. claude-sonnet-4-6
```

Cross-field validation:

- `min_count ≤ max_count`.
- `5 ≤ min_duration_sec`, `max_duration_sec ≤ 180`, and `max − min ≥ 10`.
- `pads.after_ms ≥ jcut_frames/fps*1000 + crossfade_ms/2`.

The project's `allow_cloud: false` (NDA toggle, `project.json`) blocks every LLM call regardless of the persona: `LlmClient` raises `E_LOCAL_ONLY` before any network I/O. Model ids are plain strings in config, so a retired id is a one-line YAML edit, not a release. (`claude-sonnet-5-5` is a valid current Anthropic id and stays the default for that provider.)

### 6.8 `assets_map.yaml` (Pydantic `AssetsMap`)

```yaml
schema_version: 1
root: "./assets"                    # relative to this file; every asset must resolve inside it
assets:
  intro:        { file: "intro.mp4",        aliases: ["פתיח", "הפתיח"],        kind: intro, gain_db: 0 }
  meunyan_beat: { file: "meunyan_beat.mp4", aliases: ["ביט מעוניין"],          kind: beat,  gain_db: -2 }
```

Each asset has a `mode` (default `insert_external`) that decides what a report line like `לצאת לביט מעוניין 01:44:00 עד 01:44:24` means:

| `mode` | Meaning | Result in `decisions.json` / timeline |
|---|---|---|
| `insert_external` | The beat is an external video. The source range is replaced. | The keep ends at 01:44:00; the asset is inserted after it; source 01:44:00–01:44:24 is dropped. |
| `source_segment` | The 24 s is footage from the episode itself. | The keep is **extended through 01:44:24** (snapped like any other out-point); no asset is inserted; a `BEAT` marker (label from the asset alias) is placed at 01:44:00. |

```yaml
  meunyan_beat: { file: "meunyan_beat.mp4", aliases: ["ביט מעוניין"], kind: beat, gain_db: -2, mode: insert_external }
```

The lexer already extracts the `asset_slot` range; the executor reads `mode` from `assets_map.yaml` (M3). The Settings screen shows the mode per asset, and the Review table shows which interpretation was applied.

Project-specific inserts in `input/inserts/` override assets with the same key. Before render, every asset is conformed once into `.studio/cache/conform/` (same fps, resolution, 48 kHz audio, loudness-matched). The cache key is the asset's sha256 plus the target format.

---

## 7. Cross-cutting decisions

### 7.1 Hebrew paths and encoding (M0-verified)

All 16 probes pass from `C:\Users\עוזר\…`: soundfile, ffmpeg/ffprobe, the concat demuxer, PyAV, Silero VAD and CTranslate2 load+transcribe. Therefore:

- **Models** live in `%LOCALAPPDATA%\PodcastStudio\models\` even though that path contains Hebrew. M0 shows CT2 loads from it. If a load ever fails with a path error, `paths.safe_path()` retries via `GetShortPathNameW`, and then via `C:\ProgramData\PodcastStudio\models`. That is a defensive fallback, not the default. *This differs from PRD v3 §2 #2, which assumed Hebrew paths break CT2; M0 refuted that.*
- **ffmpeg concat lists** are written as UTF-8 with `-safe 0`.
- **File URIs in XML** are percent-encoded (`file:///C:/Users/%D7%A2…`).
- **`truststore.inject_into_ssl()`** runs at engine start (M0 F2: the network intercepts TLS). It covers the model download and LLM calls.

### 7.2 ASR

- **Stack:** faster-whisper with `ivrit-ai/whisper-large-v3-turbo-ct2` pinned to revision `72ad623a`. VAD inside each chunk uses the built-in Silero model on onnxruntime. Beam size 1, `condition_on_previous_text=False`, hotwords from the persona.
- **Input** is a numpy `float32` array. Ingest writes `cache/audio_16k.wav`; `asr_worker.py` reads each chunk from it with `soundfile.read(start=…, frames=…)` (streamed, never the whole file) and passes the array to `WhisperModel.transcribe`. faster-whisper's own PyAV file decoder is never called. This is required: smartcut pins `av==16.0.1`, and faster-whisper 1.2.1's file decoder breaks on PyAV ≥ 15 (M0 F6).
- **CI smoke test** (`tests/unit/test_asr_numpy_smoke.py`, an M1 exit criterion): assert `av.__version__ == "16.0.1"`, monkeypatch `av.open` and `faster_whisper.audio.decode_audio` to raise, then run `transcribe` on a 1 s `float32` array with the tiny model. The test fails if a dependency bump ever brings the file decoder back.
- **Chunk planning (`transcribe.py`).** The chunk length comes from the `MemoryTier` (10 or 25 minutes, §7.4). Each nominal boundary `k × chunk_len` is moved to the **quietest 300 ms valley of `cache/envelope_10ms.npy` within ±15 s**: a 30-sample moving average of the 10 ms RMS envelope, with the boundary at the valley's center. This reuses the envelope ingest already computed, so there is no second VAD pass. If the best valley is louder than −45 dBFS, the planner keeps it anyway, adds a 1.5 s overlap on that boundary, de-duplicates words by time at merge, and emits `W_CHUNK_NO_SILENCE`. The plan is written to `.studio/asr/plan.json`, and a changed plan changes the `transcribe` cache key.
- **Per-chunk persistence.** Each chunk is written atomically as `asr/chunk_NNN.json` the moment it finishes, so a crash costs at most one chunk.
- **Warm worker (Tier 3 only).** After `transcribe` finishes, the worker may stay alive and idle so the next job on the same machine skips the model load (22–53 s measured at M0). It is terminated (a) before the `export` stage starts, (b) on `cancel`, (c) when free RAM drops below 10 GB at any stage boundary, (d) after 10 idle minutes, (e) on app exit. The engine never holds the model while rendering.
- **Calibration:** `measured_rtf` is stored after the first chunk, and the ETA comes from it. The UI never shows the PRD's fixed numbers.

### 7.3 Video cutting and audio

- **Video:** smartcut (pinned PyPI dependency) re-encodes only the GOPs around a cut and stream-copies the rest. M0 verified it frame-exact (7,801/7,801 frames, 96 % packets stream-copied) at non-keyframe cuts from a Hebrew path. The engine calls its **library API with exact `Fraction` times**, not the CLI: the CLI has a last-frame off-by-one (M0 C1). Camera-original footage (High/HEVC, B-frames) is still to verify in M2. Fallback is a full re-encode with the hardware encoder, then libx264, which emits a `E_SMARTCUT_FALLBACK` warning.
- **Audio:** never stream-copied. It is rendered once as continuous 48 kHz PCM from absolute sample indices, with a 25 ms equal-power crossfade at every cut and J-cuts given in frames. Room tone is used only for `AUDIO_PATCH` and asset gap-fill. The audio is muxed with the video at the end.

### 7.4 Preflight and memory tiers

Preflight runs in the **job worker thread** (§4), after the main thread has accepted `start_job`. It ends with `job_accepted` or `error`.

**Memory tiers.** `core/hardware.py` reads `psutil.virtual_memory().available` once per job, and again at each stage boundary, because the user may have closed or opened apps in the meantime. It returns a `MemoryTier` and a frozen `TierPlan`:

| | **Tier 1 · Low** | **Tier 2 · Standard** | **Tier 3 · High-throughput** |
|---|---|---|---|
| Free RAM (`ram_free_gb`) | `< 2.5` | `2.5 ≤ x < 10.0` | `≥ 10.0` |
| Warning | `W_LOW_RAM` (non-blocking, Hebrew hint to close browsers) | none | none |
| ASR `cpu_threads` | `max(1, physical_cores − 2)` | `max(1, physical_cores − 1)` | `physical_cores` |
| ASR chunk length | 10 min, streamed with `soundfile.read` | 10 min, streamed | **25 min**, read into memory (≈ 96 MB float32) |
| PCM render block | 10 s | 10 s | 60 s |
| Shorts rendering | sequential | sequential | **parallel, 2–3 workers (M5)** |
| `asr_worker` | exits after the job | exits after the job | may stay warm (§7.2) |
| ETA | calibrated RTF × 2 pessimism | calibrated RTF | calibrated RTF |

Rules:

- The tier is decided **only at stage boundaries**, never mid-chunk, and the chosen plan is stored in `state.json.hardware`, so a resumed job knows what its chunks were planned with. If the tier changes on resume, chunks already on disk are kept and the remaining chunks use the new plan.
- A tier changes only throughput and memory, never output. Golden tests run each tier on the same input and compare results byte for byte (render blocks in M2, parallel Shorts in M5).
- `asr_worker.py` is **always** a separate process, in every tier. That is what returns the model's ~1.2–1.5 GB to the OS before `export`.
- Tier thresholds and thread rules are constants in one place (`hardware.TIERS`), covered by unit tests with a fake `ram_free_gb`.
- M0 measured the i5-8400 (6 cores) at ~0.0–0.6 GB free: Tier 1, so 4 threads. The M0 benchmarks used 5–6 threads, which is part of why the fair re-run (M0 §6) is still needed.

**Other preflight checks:**

| Check | Rule | Result |
|---|---|---|
| Disk (project volume) | need ≈ 1.2 × source size (master) + 1.0 GB per hour of audio caches + 0.5 GB | If short, put `.studio/cache` on another fixed volume with room (`W_CACHE_REDIRECTED`). If none has room, `E_DISK_SPACE` with the exact GB needed. |
| Filesystem | FAT32 and a source > 4 GB | `E_FS_UNSUPPORTED` |
| Inputs settled | size and mtime stable for 5 s and openable without a sharing violation | otherwise `E_INPUT_NOT_SETTLED` (the UI shows copy progress) |
| Fingerprint | `head_tail_sha256` (16 MB head + 16 MB tail) matches `state.json`; otherwise the transcript and everything after it go stale | `E_SOURCE_CHANGED` unless the user asked for a re-run |
| Model | files present, sha256 ok | `E_MODEL_MISSING`, which opens the download manager |
| Cloud | the mode needs an LLM and `allow_cloud=false` | `E_LOCAL_ONLY` before any work |
| LLM key | the mode needs an LLM and the chosen provider has no key | `E_API_KEY_MISSING{provider}` |

### 7.5 FFmpeg and codec licensing (decision #5, with an M0 correction)

- **Internal build:** the GPL gyan.dev ffmpeg plus the PyPI PyAV wheel. That is fine for internal use.
- **Commercial LGPL build:** needs three things, not one:
  1. ffmpeg built without `--enable-gpl`;
  2. **a custom PyAV build**, because the PyAV 16 Windows wheel bundles `libx264` and `libx265` (GPL), as M0 found;
  3. smartcut configured to re-encode boundary GOPs with `h264_nvenc` / `h264_mf` / `libopenh264`, which are all present in the wheel.

  This is tracked as an M8 item. It does not block v1 as an internal tool.
- **Encoder flags** live in config (`backend/profiles/encoders.yaml`), not in code.

### 7.6 Privacy and LLM providers

- **Local only:** all media, audio and ASR stay on the machine, always.
- **Sent to an LLM:** only the compressed sentence transcript, the persona and the task text, and only when the project's `allow_cloud` is true.
- **Providers (`llm.provider`):**

| | **`gemini` (default)** | **`anthropic` (optional)** |
|---|---|---|
| SDK | `google-genai` | `anthropic` |
| Model | `gemini-3.8-flash` (a config string; it appeared in Google's models listing on 2026-12-06 and is re-checked with `models.list` in M5) | `claude-sonnet-5-5` by default (a valid current id; `claude-sonnet-4-6` also works) |
| Structured output | `response_mime_type="application/json"` + `response_schema=<Pydantic model>`; the reply is re-validated with `model_validate_json`. Fields without defaults are required. | `messages.parse(output_format=<Pydantic model>)` |
| Caching | context caching of the transcript + persona prefix, so Shorts re-runs are cheap | 1 h ephemeral prompt caching |
| Cost | Free tier via a Google AI Studio key ($0, 1M-token context); paid tier optional | Paid only |
| Data use | **Free tier: Google may use prompts and responses to improve its products** (per Google's terms at the time of writing; re-read before release). Paid tier: not used for training. | Not used for training on the API (per Anthropic's terms) |

- **The Free-tier warning.** An app setting `gemini_tier: free | paid` (the user states it; the API does not report it) controls a visible warning, `W_LLM_FREE_TIER`, in Setup and Settings whenever `provider=gemini` and `gemini_tier=free`: "בגרסה החינמית של Gemini גוגל עשויה להשתמש בתוכן לשיפור המוצרים שלה". It is a warning, not a block. It is not shown for `anthropic` or for `allow_cloud=false`.
- **NDA / Local-Only.** `allow_cloud: false` in `.studio/project.json` is the only switch (§6.2a). It makes every LLM path raise `E_LOCAL_ONLY` before any socket is opened. AI Auto-Edit then runs on deterministic cleanup only (silences and fillers, no Shorts selection). Rough-Cut mode runs fully, because the rule-based structurer needs no LLM. Test: the M5 socket-blocking test, for both providers.
- **Rate limits.** The Free tier's request and token quotas were not confirmed (the live limits page was not retrieved). `LlmClient` therefore retries HTTP 429 with exponential backoff and surfaces `E_API_RATE_LIMIT` (retryable). The sentence-ID transcript of a 2 h episode (~30–60k tokens, to be measured in M5) fits both providers' context windows.
- **Secrets.** Both keys live in the OS keychain (two `keyring` entries). Rust reads them and passes `{gemini_api_key?, anthropic_api_key?}` only inside the `init` message, and in `set_api_keys` after a change in Settings. They are never on disk, in env vars, in logs, in `.studio/llm/` debug dumps or in `state.json`.
- **Logs:** `.studio/llm/` keeps request/response JSON for debugging (never keys).

---

## 8. Dependencies (pinned)

### 8.1 Backend (`backend/pyproject.toml`, Python 3.12, uv)

| Package | Pin | Why |
|---|---|---|
| faster-whisper | `>=1.2,<1.3` | ASR; used with numpy input only |
| ctranslate2 | `>=4.5` | `get_supported_compute_types` |
| smartcut | `==1.7` | GOP-boundary cutting; it pins **`av==16.0.1`** |
| numpy, soundfile | latest | memmap PCM, chunk reads |
| rapidfuzz | `>=3` | quote snapping |
| pydantic | `>=2` | contracts and schema generation |
| **ruamel.yaml** (replaces pyyaml) | `ruamel.yaml>=0.18` | comment-preserving persona editor (PRD Screen 5). Approved; pyyaml is removed in M1. |
| python-docx, charset-normalizer | latest | report loading |
| psutil | latest | `ram_free_gb` → `MemoryTier`, RSS, preflight |
| truststore | latest | TLS interception |
| google-genai | latest | M5: default LLM provider (Gemini) |
| anthropic | latest | M5: optional LLM provider |
| opentimelineio | latest | M4 only |
| dev: pytest, hypothesis | | |

### 8.2 Frontend

- **App:** Tauri v2 with `@tauri-apps/api`, `plugin-dialog`, `plugin-opener` and `plugin-fs` (read scope = workspace).
- **UI stack:** React 19, TypeScript, Vite, Tailwind, zustand, json-schema-to-typescript (dev).
- **Rust crates:** `tauri`, `keyring`, `keepawake`, `notify-debouncer-full`, `windows` (Job Objects), `serde_json`.

### 8.3 Why smartcut is a pinned dependency, not vendored

KISS: `smartcut==1.7` is a pinned PyPI dependency (MIT, works as is, M0), and `backend/podcast_engine/vendor/` stays **empty**. It moves to `vendor/smartcut/` only if it needs patching, for example to choose the boundary encoder for the LGPL build.

---

## 9. Implementation plan (M1–M8)

There is one engine code path from M1 on, with two entry points: the CLI (`python -m podcast_engine run <project_dir> --mode rough_cut`) and IPC. Every backend milestone is usable and testable from the CLI before any UI exists.

| # | Milestone | Scope | Exit criteria |
|---|---|---|---|
| **M1** | Engine core, workspace, ingest, ASR (1.5 wk) | `core/*` (timebase, atomic, paths, procs, errors, **hardware: `MemoryTier` + `TierPlan` + preflight**), `models/` (state incl. `ProjectMeta`, media, transcript, ipc, persona, assets) + `gen_schemas.py`, `ipc/channel.py` + `handlers.py` (hello/init/ping/list/create/scan/select_inputs/update_project_meta/persona and assets get/validate/save), `workspace/*`, `jobs.py` (non-blocking `start_job`, preflight in the worker thread, stage runner, cache keys, cancel, resume), `ingest.py`, `transcribe.py` (envelope-valley chunk planner) + `asr_worker.py` (chunked, resumable) | ① CLI transcribes the training clip from a Hebrew path into `transcript.json`. ② Killing the process mid-ASR and re-running resumes at the next chunk (test). ③ Cancel acks in ≤ 2 s and leaves no child process (test). ④ `hello` → `init` → `list_projects` works over a pipe with Hebrew project names (test with a C++ lib printing to stdout). ⑤ Schemas are generated and the CI diff check passes. ⑥ `MemoryTier` unit tests with fake `ram_free_gb` (2.4 / 2.5 / 9.9 / 10.0) give the threads, chunk and block values of §7.4; `W_LOW_RAM` only in Tier 1; `E_DISK_SPACE` correct. ⑦ numpy smoke test (§7.2) green under `av==16.0.1`. ⑧ `start_job` on a 40 GB file returns to the dispatcher in < 50 ms, and a concurrent `ping` is answered during preflight (test). ⑨ Chunk planner on the training clip: every boundary sits in a ≤ −45 dBFS valley or raises `W_CHUNK_NO_SILENCE` (unit). |
| **M2** | Timeline, audio, master render, captions (1.5 wk) | `align.py`, `cleanup.py` (silences/fillers), `optimizer.py` (pads, J-cuts, crossfades, patches), `offsets.py`, `export/master_render.py`, `captions_writer.py`, room tone | ① `offsets.py` property tests: monotonic, length-exact, words never inside cuts. ② Audio/video drift ≤ 1 sample at the end of a 2 h synthetic timeline (test). ③ Master of the training clip with 10 non-keyframe cuts is frame-exact (the barcode method from M0) and has no clicks: peak of the difference signal at the joins < −40 dBFS. ④ SRT shows Hebrew punctuation correctly in VLC and the Windows player (manual checklist). TXT timestamps don't mirror (`⁦[HH:MM:SS]⁩`). |
| **M3** | Rough-cut executor, usable CLI (1.5 wk) | Persona/assets models, assets conform cache, **asset `mode` (`insert_external` / `source_segment` + `BEAT` marker)**, inserts in the timeline, Sponsor Shield blocks, `report_writer.py` (timecodes report), alternatives in `decisions.json` | ① **The Episode 81 golden passes on the real Episode 81 transcript**: 28 keeps, 2 inserts, 5 markers, 2 sponsor blocks, ≥ 95 % anchors green or yellow, **0 wrong-but-green** (judged by the editor). ② `run <ep81> --mode rough_cut` produces master, SRT, TXT and timecodes report end to end. ③ Report → assembled timeline in < 60 s once transcribed. |
| **M4** | Triple NLE export (1 wk) | `xmeml_writer.py`, `fcpxml_writer.py`, `otio_writer.py`, `edl_markers.py` | ① Golden XML tests are byte-stable. ② **Manual:** the Episode 81 timeline opens in Premiere Pro (xmeml) and DaVinci Resolve (fcpxml/otio + EDL markers) with correct cuts, handles, inserts and colored markers. Screenshots go in `docs/`. |
| **M5** | Intelligence: Auto-Edit + Shorts (1 wk) | `llm_client.py` (**`GeminiClient` default, `AnthropicClient` optional**, same `generate()` contract, 429 backoff, caching), `intelligence.py` (calls A/B with structured outputs), `guardrails.py` (shorts count/duration fitting), `shorts_render.py` (parallel workers in Tier 3), chapters, `E_LOCAL_ONLY` | ① Model ids resolved with `models.list` / the SDK and written to the example persona; a recorded response per provider passes the same golden. ② The token count of the Episode 81 sentence transcript is measured with each provider, and the cost per episode is reported (Gemini free tier: $0). ③ Shorts respect min/max count and duration on 3 episodes (unit + golden with a recorded LLM response). ④ No short overlaps a sponsor block. ⑤ `allow_cloud=false` makes no network call (socket-blocking test, both providers). ⑥ Parallel Shorts output is byte-identical to sequential. ⑦ `W_LLM_FREE_TIER` shows only for gemini + free. |
| **M6** | Tauri shell (1 wk) | `sidecar.rs` (Job Object, relay, hello timeout, heartbeat, restart), `secrets.rs` (two keychain entries: Gemini, Anthropic), `power.rs`, `watcher.rs`, `commands.rs`; dev-mode sidecar = `uv run python -m podcast_engine` | ① Closing the window kills the engine and all children (verified with Process Explorer). ② Killing the engine shows the crash card, and resume works. ③ Both API keys survive a restart and never appear in logs, env or `.studio/` (grep test). ④ The PC does not sleep during a 30-minute job. |
| **M7** | React RTL UI and file viewer (2 wk) | The 5 screens per PRD §4 Layer B, `ReadOnlyFileViewer`, 480p review player, i18n | ① The full Episode 81 flow runs through the UI only: create project → drop files → rough-cut → review (change one alternative) → export. ② Acceptance session with the content editor, with feedback logged. ③ Every engine error code has Hebrew text (test). |
| **M8** | Packaging and release (1 wk) | `bundle_sidecar.py` (PyInstaller onedir), `fetch_ffmpeg.py`, installer, code signing, first-run model download (resumable, sha256) | ① Clean Windows VM with a Hebrew user name: install, download the model, run Episode 81 end to end. ② Installer ≤ 450 MB. ③ LGPL variant decision made (custom PyAV build or stay internal). |

Total: **10.5 weeks.** The CLI is usable end to end for rough cuts at the end of M3, around week 4.5.

**Not in v1 (YAGNI list):**

- 9:16 auto-framing (static crops only);
- macOS runner (v1.1, behind the `transcribe.py` signature);
- multi-camera switching UI (the data model already supports multiple sources);
- in-app editing of files;
- cloud ASR (remote transcription); cloud LLM is v1, cloud ASR is not;
- auto-update.

---

## 10. Decisions (locked for M1)

All approved on 2026-12-06.

| # | Decision | Detail |
|---|---|---|
| 1 | **Rust types** | Rust parses only the five-field envelope (`v`, `type`, `id`, `job`, `code`) with a `serde` struct and treats the rest as `serde_json::Value`. Only TypeScript types are generated from the JSON Schemas. |
| 2 | **YAML** | `ruamel.yaml` replaces `pyyaml` (comment-preserving persona editor). |
| 3 | **Models directory** | `%LOCALAPPDATA%\PodcastStudio\models` by default; `C:\ProgramData\PodcastStudio\models` only as a fallback after a load failure (§7.1). |
| 4 | **Director notes** | `עינת/אלי בשני הפריימים סומכת עלייך` lines attach to the **start of the following keep** as `CAM` markers. |
| 5 | **Scheduled beat segments** | `assets_map.yaml` `mode: insert_external \| source_segment` (§6.8). Default `insert_external`; Episode 81's `meunyan_beat` stays `insert_external` until the editor says otherwise, and switching needs no code change. |
| 6 | **Sponsor blocks** | Inferred from persona sponsor terms found in kept quotes; sponsor-tagged keeps ≤ 300 s apart merge into one protected block. On Episode 81 this gives exactly 32:40–33:25 and 01:20:46–01:27:07. |
| 7 | **LLM** | Provider abstraction, Gemini default (§7.6). Model ids are config strings. |
| 8 | **Memory** | `MemoryTier` from free RAM (§7.4). |

**Still open (not blocking M1):**

1. The 2-hour raw Episode 81 recording: M3's exit criterion and the camera-original smartcut check (M0 C2). The `training/` clip is a 9-minute excerpt of the *published* Episode 81 (intro already inside).
2. A fair ASR speed run with ≥ 2.5 GB free RAM (M0 §6). The first honest RTF will come from a Tier 2 or Tier 3 run.
3. The editor's confirmation of the beat mode for Episode 81 (decision 5).

---

## 11. Reconciliation log (v1.0)

| Area | Change |
|---|---|
| LLM | `claude-sonnet-5-5` is a valid current Anthropic id; the real problem was hard-wiring one vendor. Replaced by `llm.provider` plus per-provider model strings, Gemini default. `gemini-3.8-flash` appeared in Google's models listing; `gemini-4-hydrogen` could not be verified and is not used. |
| Privacy | Free-tier data-use warning; `allow_cloud` moved to `project.json` as the single source; `E_LOCAL_ONLY` enforced inside `LlmClient`. |
| Memory | `MemoryTier` (3 tiers), warm worker rules, re-evaluation at stage boundaries. |
| IPC | `list_projects.root` optional; `select_inputs` restored; persona and assets get/validate/save; `update_project_meta`; `set_api_keys`; `init` carries two keys; `start_job` is non-blocking. |
| Contracts | `ProjectMeta`; `persona_path` / `assets_map_path` in `ProjectState`; `slot_report` as exact `"num/den"` strings; chunk snapping on the 10 ms envelope; numpy smoke test. |
| Consistency | smartcut runs in process and ffmpeg is the child process; `vendor/` is empty; Rust reads only the envelope; PRD paths and truncated strings fixed in `PRD_v3.md`. |
