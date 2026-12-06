# HANDOFF.md

## State (2026-12-07)
- **M0-M5 backend done** (Critic-approved, then audited). Final counts: Python unit 309 + integration 49 passed; frontend tsc clean, 122 vitest, vite build OK; Rust static tests included in unit (IPC, E2E rough-cut, mocked-LLM auto+Shorts E2E with a Hebrew workspace, `E_LOCAL_ONLY`). `gen_schemas.py --check` clean (also writes `frontend/src/types/generated/errorCatalog.json`).
- M5 delivered: provider-neutral `LlmClient` (Gemini default, Anthropic), live `list_models`/`test_model`, sliding-window map-reduce (`intelligence/windows.py`, `auto_edit.py`), deterministic `guardrails.py` (sentence snapping, duration fitting on the cleaned duration, Sponsor Shield, count bounds, LLM removal cap 50 %), Shorts render, `Shorts_Rationale.md`, `Episode_Metrics.json`, cache cleanup, review overrides (drop-only) + pause-for-review flow, resumable SHA256 ASR model downloader.
- **M7 frontend done**: tsc clean, 118 vitest tests, `vite build` OK. `src/lib/tauriBridge.ts` is the single typed seam (dev bridge outside Tauri).
- **M6 Rust code-complete, NOT compiled** (no cargo here). Static guarantees are tested by `backend/tests/unit/test_rust_shell_static.py`. M8 packaging scripts written and unit-tested with a mocked PyInstaller.

## Manual verification items (not blocking autonomous work)
- SRT in VLC + Windows player: `backend/scripts/make_player_check.py`, `docs/PLAYER_CHECK.md`.
- Import `Edit_Timeline_Premiere.xml` into Premiere Pro; `.fcpxml` / `.otio` + `Markers_Resolve.edl` into DaVinci Resolve (cuts, handles, inserts, coloured markers). Screenshots to `docs/`.
- Real Episode 81 transcript golden (28 keeps, 2 inserts, 5 markers, 2 sponsor blocks, >= 95 % green/yellow).
- Real Gemini / Anthropic keys, token/cost measurement; Process Explorer check of Job Object; 30-min no-sleep check; clean Windows VM install.

## Known tradeoffs
- ASR chunk cache keys do not include the thread count; a memory-tier change between a killed run and its resume mixes chunks decoded with different thread counts (tiny model: 140 vs 158 words for 1 vs 4 threads). Tests pin `PODCASTSTUDIO_FAKE_FREE_RAM_GB`.
- Resume now continues the join overlap of the kept prefix (`plan_chunks(prev_overlap=...)`), found by the Task 1 Critic; covered by `test_resumed_plan_equals_the_uninterrupted_plan_including_join_overlap`.
- NLE timelines all start at 00:00:00:00 (not Resolve's 01:00:00:00); import `Markers_Resolve.edl` on a timeline starting at 0.
- OTIO is hand-written JSON; `opentimelineio` is a dev dependency used only to validate it in tests.

## Final audit (Opus 5.5 red-team) — fixed with regression tests (`backend/tests/unit/test_audit_fixes.py` + others)
- `.gitignore` `lib/` hid `frontend/src/lib/tauriBridge.ts` (now tracked, test guards all of `frontend/src`).
- ffconcat lists escape apostrophes (צ'יפס); cross-volume cache redirect no longer crashes the export (`.partial` + rename).
- Cache cleanup keeps `audio_48k.wav` / `video_cfr.mp4` (the NLE timelines reference them); clean/start_job/preview are mutually exclusive.
- Provider chosen in Setup is always sent (`LlmRef.model` optional); auto mode without a key fails in preflight (`E_API_KEY_MISSING`) before ASR.
- `preview_text` limited to workspaces connected via `workspace_connect`; `select_inputs` refused while a job runs; atomic temp names include the thread id.
- Half-downloaded model dir (`.download_incomplete`) fails preflight; `start_job` refused during a model download; previews are latest-wins + cancellable (also on shutdown).
- IPC line read is size-capped before buffering; `from_stage`/`until_stage` are typed literals; engine data dir is `%LOCALAPPDATA%` (`app_local_data_dir`); release gate fails an "lgpl" label when PyAV GPL libs ship.

## Second pass (after the audit) — also fixed
- External recorder audio is now aligned to the camera by FFT cross-correlation (`pipeline/audio_sync.py`; `media_info.audio_sync_method/confidence`; `W_AUDIO_SYNC_LOW` when unreliable). Unit tests (±offsets, unrelated audio) + an ffmpeg integration test (1.5 s recorder lead).
- Persona `asr.hotwords` now reach faster-whisper (and the transcribe cache key). Watchdog is 30 s; cancel escalation (no `job_cancelled` within 5 s -> Job Object kill + `cancel_timeout` status). Cloud-sync folder warning (OneDrive/Dropbox/...) on the Hub.

## Known gaps NOT fixed (need a product decision or are larger features)
- NLE J-cut keeps the previous clip's audio on its own track through the lead frames (editor-friendly overlap; the master crossfades). Not a drift bug.
- Review is "pause + drop-only overrides"; no alternatives dropdown, +-1-word nudges or Short title edits (M7 exit criterion "change one alternative" is unmet).
- ASR beam is 5 (spec says 1: a speed/quality trade-off to decide with a real Hebrew sample), VAD off in chunks, no warm worker in Tier 3.
- LLM: no Gemini context caching, Anthropic cache 5 min, no `gemini_tier` setting (free-tier warning shows for every Gemini run). Shorts render sequentially with a fixed centre 9:16 crop. `encoders.yaml` / `models/llm.py` not split out. No code signing; LGPL-vs-GPL FFmpeg decision open.

## Documented deviations
- `list_models`/`test_model` without `project_dir` skip the `allow_cloud` check (they are explicit user actions in Settings); free-tier warning shows for any Gemini run; Shorts render sequentially; Anthropic prompt cache is 5 min; CLI `run --mode auto` passes no keys; `uv.lock` not regenerated after adding google-genai/anthropic.
- UI leftovers (minor, from Critic): confidence dots rely on colour+label only, Modal has no focus trap, a few dead helpers (`setupLoadedFor`, `isRetryable`, `native()`).

## Tomorrow: after installing Rust (MSVC) + PyInstaller
0. `git pull`-clean check: `git status` must be empty; `cargo` was never run on the Rust shell.
1. `cd frontend/src-tauri; cargo test; cargo clippy --all-targets -- -D warnings` (fix whatever the compiler finds; the code was only reviewed by reading).
2. `python backend/scripts/fetch_ffmpeg.py` then `python backend/scripts/bundle_sidecar.py` (<= 380 MB) then `cd frontend; npm run tauri build`.
3. `python backend/scripts/verify_release.py --smoke`.

## Added scope (5 KISS features, now in TASKS.md)
1 cache cleanup (`clean_project_cache` + storage breakdown; Hub footer), 2 `Shorts_Rationale.md` + 1-line card rationale, 3 'Quiet X-Ray' processing view, 4 `Episode_Metrics.json` + 4-number strip, 5 inherit last project settings + pre-flight readiness light.

## Added scope (2 architectural upgrades, now in TASKS.md 12e/12f/15a/21a)
- **UPGRADE-1 live model discovery + real model verification**: `list_models` / `test_model` IPC (backend M5, Rust M6, Settings+Setup UI M7). `test_model` goes through `LlmClient.generate()` with a tiny structured schema, so it proves key, quota, model access and JSON-schema support. Offline limitation: real provider `models.list()` shape can only be verified with a live key (manual checklist) - the filtering is unit-tested against mocked provider payloads.
- **UPGRADE-2 sliding-window map-reduce** replaces the single-shot full-transcript prompt: 18-min windows (persona `llm.window_minutes`), 9-min stride, deterministic center-weighted merge, one global synthesis call. Single window for episodes <= K minutes.
