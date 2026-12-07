# HANDOFF.md

## State (2026-12-07)
- **M0-M5 backend done** (Critic-approved, then audited). Final counts: Python unit 338 + integration 50 passed (one VFR e2e test failed once while unit suites ran concurrently — the known RAM-tier/thread drift — and passes alone; run the integration suite on an idle machine); frontend tsc clean, 159 vitest, vite build OK; Rust static tests included in unit (IPC, E2E rough-cut, mocked-LLM auto+Shorts E2E with a Hebrew workspace, `E_LOCAL_ONLY`). `gen_schemas.py --check` clean (also writes `frontend/src/types/generated/errorCatalog.json`).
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
- Explicitly DEFERRED by the product owner (do not build yet): pre-warmed ASR worker, parallel Shorts rendering, Gemini context caching.
- No `gemini_tier` setting (free-tier warning shows for every Gemini run). Shorts render sequentially with a fixed centre 9:16 crop. `encoders.yaml` / `models/llm.py` not split out. VAD off in chunks.
- Free-AI client never steps back to a better model after a transient 429 (one-way fallback per run). Dev-server SSE drops events for a stalled tab instead of closing it. The Hebrew UI audit test covers `.tsx` only.

## Documented deviations
- `list_models`/`test_model` without `project_dir` skip the `allow_cloud` check (they are explicit user actions in Settings); free-tier warning shows for any Gemini run; Shorts render sequentially; Anthropic prompt cache is 5 min; CLI `run --mode auto` passes no keys; `uv.lock` not regenerated after adding google-genai/anthropic.
- UI leftovers (minor, from Critic): confidence dots rely on colour+label only, Modal has no focus trap, a few dead helpers (`setupLoadedFor`, `isRetryable`, `native()`).

## Pre-Rust pass (this commit): Review editing, beam, LGPL, branding, dev bridge, player, live thoughts, Free AI, persona
- **Review**: +-1-word nudgers (start/end), alternatives dropdown, editable Short titles -> `submit_review` -> `review_overrides.json` v2 -> optimize/export/metrics. `asr.beam_size` (default 5) in persona -> `asr_worker --beam`, in the transcribe cache key.
- **LGPL FFmpeg locked**: `fetch_ffmpeg.py --variant lgpl` is the default; the LGPL build has no libx264, so `core/encoders.py` picks libx264 -> libopenh264 -> nvenc/qsv/amf -> h264_mf (bitrate mode). UNVERIFIED on a real LGPL build: check encoder choice, quality and frame counts. **No code signing** (`tauri.conf.json` has none, test-enforced). Beta users: Windows SmartScreen -> "More info" -> "Run anyway".
- **Branding**: "סטודיו במהירות האור", footer "© גוגיאל — כל הזכויות שמורות" (`i18n/he.ts`); `productName`/`identifier` stay ASCII on purpose. `hebrewUi.test.ts` fails on untranslated fixed UI strings.
- **Dev bridge**: `python -m podcast_engine dev-server --port 8765 [--workspace <dir>]` (127.0.0.1 only, Host/Origin guards, UI origins 5173/4173/1420 only, keys memory-only, `/media` with Range/206 inside the connected workspace). `npm run dev` auto-uses it (banner), else a mock.
- **Player** (Review + Hub outputs): click a Short/keep row to preview and play, auto-stop/loop, Hebrew WebVTT from `review_data.cues` or the `.srt`, speed, +-5 s, volume, Space/Arrows, cut markers.
- **`live_thought`** (transcribe + decide windows, throttled) shown as a grey pulsing line; **Free AI (auto)** toggle (`RunSettings.auto_free`: Flash/Flash-Lite only, fallback on 429/404/overload, 4.5 s pacing, active model in the X-Ray drawer); **>=80 % overlap dedup** of Short candidates; persona `editor_profile` + structured `few_shot` (+ `scripts/extract_shorts_examples.py`).

## Run the live localhost preview
```powershell
cd backend; .venv\Scripts\python -m podcast_engine dev-server --port 8765 --workspace C:\Podcasts
cd frontend; npm run dev        # open the printed http://localhost:5173 (banner confirms the bridge)
```
Hub: connect the workspace, open a project; add your Gemini key in Settings (kept in the dev-server's memory only).

## Tomorrow: after installing Rust (MSVC) + PyInstaller
0. `git status` must be empty; `cargo` was never run on the Rust shell.
1. `cd frontend/src-tauri; cargo test; cargo clippy --all-targets -- -D warnings` (fix whatever the compiler finds).
2. `python backend/scripts/fetch_ffmpeg.py --url <pinned LGPL zip> --sha256 <hash>`, `python backend/scripts/bundle_sidecar.py` (<= 380 MB), `cd frontend; npm run tauri build`.
3. `python backend/scripts/verify_release.py --smoke`.
4. Human checks: VLC SRT; Premiere/Resolve imports; real Episode 81 with a live Gemini key (incl. `models.list`, Free AI auto); Process Explorer Job Object; 30-min no-sleep; clean-VM install; LGPL encoder quality; the player on a real multi-GB file.

## Added scope (5 KISS features, now in TASKS.md)
1 cache cleanup (`clean_project_cache` + storage breakdown; Hub footer), 2 `Shorts_Rationale.md` + 1-line card rationale, 3 'Quiet X-Ray' processing view, 4 `Episode_Metrics.json` + 4-number strip, 5 inherit last project settings + pre-flight readiness light.

## Added scope (2 architectural upgrades, now in TASKS.md 12e/12f/15a/21a)
- **UPGRADE-1 live model discovery + real model verification**: `list_models` / `test_model` IPC (backend M5, Rust M6, Settings+Setup UI M7). `test_model` goes through `LlmClient.generate()` with a tiny structured schema, so it proves key, quota, model access and JSON-schema support. Offline limitation: real provider `models.list()` shape can only be verified with a live key (manual checklist) - the filtering is unit-tested against mocked provider payloads.
- **UPGRADE-2 sliding-window map-reduce** replaces the single-shot full-transcript prompt: 18-min windows (persona `llm.window_minutes`), 9-min stride, deterministic center-weighted merge, one global synthesis call. Single window for episodes <= K minutes.
