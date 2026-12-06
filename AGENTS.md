# AGENTS.md — PodcastStudio AI

Local-first Hebrew video-podcast editor: Tauri v2 shell + React RTL UI + Python sidecar engine (`backend/`).
Authoritative specs: `docs/ARCHITECTURE.md` (Approved v1.0) and `docs/PRD_v3.md`. Progress: `TASKS.md`, `HANDOFF.md`.

## Architecture invariants (never break)
- **Exact timebase:** integer frames + `fractions.Fraction`; never floats on the timeline. `frame_to_sample` is computed from the absolute index (no accumulation). `offset_map.json` is the single source->master mapping; every export (master, SRT, TXT, xmeml, fcpxml, otio, EDL) derives from it.
- **IPC:** NDJSON on a private protocol fd (`proto_fd`); stdout/stderr never carry protocol messages.
- **Privacy:** `allow_cloud: false` -> `LlmClient` raises `E_LOCAL_ONLY` before any network call. API keys live only in the OS keychain, never in logs, env, `.studio/`, or git.
- **Hebrew Windows paths:** always `pathlib`, UTF-8, `GetShortPathNameW` for ffmpeg where needed; test with Hebrew directory names. File URIs are percent-encoded.
- **Zero PyTorch.** ASR = faster-whisper/CTranslate2 in a child process (`asr_worker`). smartcut is a pinned library dependency.
- Stages `ingest, transcribe, decide, review, optimize, export` with cache keys, resume, cancel, tier re-evaluation at stage boundaries only. Memory tiers: Low <2.5, Standard 2.5-10, High >=10 GB free; tests pin `PODCASTSTUDIO_FAKE_FREE_RAM_GB`.
- Source media is never modified. Outputs use the PRD names (`Full_Podcast_Clean.mp4/.srt`, `Full_Podcast_Transcript.txt`, `timecodes_report.txt`, `Edit_Timeline_Premiere.xml`, `Edit_Timeline.fcpxml`, `Edit_Timeline.otio`, `Markers_Resolve.edl`).

## Commands
Backend (from `backend/`, Python 3.12, venv `backend/.venv`):
```powershell
.venv\Scripts\python.exe -m pytest -q --basetemp=C:/tmp_pt          # full suite (~12 min; run in background)
.venv\Scripts\python.exe -m pytest tests\unit -q                    # fast unit tests
.venv\Scripts\python.exe scripts\gen_schemas.py                     # after any model change
.venv\Scripts\python.exe -m podcast_engine run <project_dir> --until rough_cut --report <report.txt>
```
Rust/Tauri (from `frontend/src-tauri/`, once created in M6): `cargo check`, `cargo test`, `cargo clippy -- -D warnings`.
React/TS (from `frontend/`, once created in M7): `npm ci`, `npm run typecheck`, `npm test`, `npm run build`.

## STRICT BUILDER-CRITIC WORKFLOW
1. **Builder** implements one task from `TASKS.md`, with tests.
2. After ANY task, spawn a separate `Critic` subagent with fresh context (give it the task, the spec sections, and the `git diff`). It must aggressively hunt for bugs, regressions, security flaws, edge cases, Windows/Hebrew path issues and missing spec requirements.
3. Any issue -> fix it and re-run the Critic until it approves with zero issues. **Never delete or weaken tests to force a pass.**
4. After approval: run the relevant + regression suites -> tick `[x]` in `TASKS.md` -> update `HANDOFF.md` -> one clean, focused `git commit`.

## Model routing
- Default (Builder and standard Critic): **Sonnet 5.5** (`claude-sonnet-5-5`).
- Escalate to **Opus 5.5** (`claude-opus-5-5`) only for high-risk architecture, concurrency/IPC/Rust-sidecar bugs, security-sensitive reviews, or when Sonnet fails to fix an issue on the first retry.
- **Haiku 5.5** (`claude-haiku-5-5`) for running test suites, lint/typecheck, schema checks, boilerplate, and `TASKS.md`/`HANDOFF.md` updates.

## Security and stop rules
- Never read, log or commit `.env`, API keys or secrets.
- Do not block on human-only checks (VLC/Windows player, importing XML into Premiere/Resolve, real paid API keys, raw 2 h Episode 81 footage): build automated tests/mocks and list the manual items in `HANDOFF.md`.
- Stop ONLY if stuck on the exact same error 3 times in a row, or on an unrecoverable environment blocker.
