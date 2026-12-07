# HANDOFF.md

## State (2026-12-07)
- **M0-M5 backend done** (Critic-approved, then audited). Final counts: Python unit 347 + integration 50 passed (integration e2e envs now pin `PODCASTSTUDIO_FAKE_FREE_RAM_GB=16` + `NO_HOTWORDS`, so load can no longer change transcripts); frontend tsc clean, 161 vitest, vite build OK; Rust static tests included in unit (IPC, E2E rough-cut, mocked-LLM auto+Shorts E2E with a Hebrew workspace, `E_LOCAL_ONLY`). `gen_schemas.py --check` clean (also writes `frontend/src/types/generated/errorCatalog.json`).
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

## 30-question self-audit (product / video / UI) — results
PASS = verified in code, FIXED = gap found and fixed with a regression test (`backend/tests/unit/test_audit2.py`, frontend tests), TOMORROW = needs Rust / a real LGPL build / a live key.

| Q | Result | Evidence / fix |
|---|---|---|
| 1 LGPL H.264 fallback | PASS (static) + TOMORROW | `ingest.py` conforms with `vsync cfr`, `yuv420p`, `+faststart`; `master_render` `-r`+`yuv420p`+final `+faststart`; test `test_every_h264_site_is_yuv420p...`. Real LGPL encoder output unverified |
| 2 Audio continuity | PASS | equal-power crossfade in `master_render.py`; `test_render.py::test_audio_has_exact_length_and_no_clicks_at_joins`; nudges go through the same offset map |
| 3 NLE after review edits | FIXED (test) | `test_a_review_nudge_flows_into_the_offset_map_and_every_nle_file_with_exact_frames` (was untested end to end) |
| 4 Hebrew SRT | PASS | `captions_writer.write_srt` BOM+RLM, used for full and every Short (`shorts_render.py:48`); persona may opt out |
| 5 Audio-sync failure | FIXED | `W_AUDIO_SYNC_LOW` showed only in Processing; now also a warning banner in Review (`review_data.warnings`) |
| 6 Prompt separation | PASS | engine prompts are constants + schema-enforced JSON + id validation; persona is appended data |
| 7 80 % overlap dedup | PASS | `windows.overlap/dedup`, `test_overlap_coefficient_dedup...` (containment + tie-break) |
| 8 Sponsor Shield | PASS | `guardrails.fit` checks the shield on the initial range and on every expansion; Shorts boundaries are not user-nudgeable |
| 9 Free-AI fallback | PASS | completed windows live in memory and in the per-model disk cache; fallback tested (`test_m10.py`) |
| 10 Rationale | PASS | `rationale.render` (why / trimmed / rejected), opens as `.md` in the viewer |
| 11 First launch | PASS | Hub welcome line + folder button + manual path field; Setup shows missing-key badge |
| 12 Hebrew / raw English | FIXED | review tags (`sponsor`, `both_frames`) and marker categories were raw English; now `TAG_HE`/`MARKER_HE` (+test) |
| 13 Review loop | FIXED | nudging the selected keep now re-renders the preview at the new boundary; durations/payload were already live |
| 14 Quiet X-Ray | PASS | tested (`Live Processing 'Quiet X-Ray'`, live-thought, auto model in drawer) |
| 15 Readiness + inherit | PASS | `readiness.ts`, `loadChoices` inheritance (tests in `setup.test.ts`/`screens.test.tsx`) |
| 16 Shortcut safety | PASS (+test) | player ignores keys from input/select/textarea/button; new test |
| 17 Range streaming | PASS | 1 MiB chunks, HEAD, 416 (`test_devserver.py`) |
| 18 `/media` traversal | PASS | `resolve(strict)` + connected-root + extension allow-list (tests) |
| 19 VTT overlay | FIXED | object URL was created in `useMemo` (dead under StrictMode); now created/revoked in one effect (+test) |
| 20 SSE recovery | FIXED | a full subscriber queue now ends that stream (EventSource reconnects) instead of silently dropping events (+test) |
| 21 Cache cleanup | PASS | `clean_cache` only `.studio/cache`; `cache_cleaned` updates the card |
| 22 Cancel / resume | PASS | Job Object + `procs.run` tree kill; `test_kill_mid_asr_then_resume...` |
| 23 Cloud sync / settle | PASS | `cloud_sync_provider` banner; 5 s settle in preflight/readiness |
| 24 Metrics accuracy | PASS | `metrics.py` reads `load_decisions` (with overrides) |
| 25 Empty inputs | PASS (+test) | zero Shorts requested -> no ask, no Shorts; empty plan -> `E_TIMELINE_EMPTY` |
| 26 `allow_cloud:false` | PASS | `client_for`, `generate`, list/test (UI passes `project_dir`) check it first; model download is the only explicit user-requested network action |
| 27 Key leak | FIXED | SDK errors could echo a key into stderr / `E_INTERNAL`; `Engine._scrub` (+test). Keys never in state/localStorage |
| 28 Hebrew paths | PASS | `paths.native_safe` for the C++ model loader; Hebrew workspace in e2e tests |
| 29 IPC parity | FIXED (test) | new test: every command the UI sends exists in the protocol with an `on_*` handler; Rust `list_models/test_model` payloads match the models; browser can no longer send `set_api_keys` |
| 30 Installer readiness | FIXED + TOMORROW | added WebView2 `embedBootstrapper` (no prerequisite) and asset: in CSP `connect-src` (SRT fetch); size/real build verified tomorrow |

Also fixed: the load-flaky `test_vfr_goes_through_rough_cut_to_a_frame_exact_master` (pinned tier + no hotwords in the integration envs).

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

## Production polish / Pro-NLE UI / crash-hardening pass (M11)
**Visual:** palette retoned to a studio dark (`ink` 950/900/800/700 = `#0B0D10`/`#13161C`/`#1B1F27`/`#2A303A`, single blue accent; green/amber/red stay semantic). `font-variant-numeric: tabular-nums` is global (timecodes, durations, ETA, sizes, counters). Compact player with bordered panel and button styling, Review nudgers and the selected clip (`aria-current`, accent start-border) are highlighted, focus rings on every control incl. textarea/summary, subtle footer.
**RTL:** no `ml/mr/pl/pr/text-left/right/border-l/r` anywhere (guard: `src/i18n/rtlClasses.test.ts`); ETA / completed-in / durations / nudger deltas / scores are `<Bidi>`; the player progress bar is deliberately `dir="ltr"` (time runs left to right).
**Editor form:** Settings -> "התאמה אישית של העורכת" edits only audience, pacing, red_lines, shorts.hook_rules and `editor_profile.*` through `patch_persona` (`EDITABLE_PERSONA_FIELDS`; round-trip YAML keeps comments; validated; `E_INVALID_ARGUMENT` for anything else). The read-only "חוזה המנוע" box lists what the engine always enforces (grounding ids, JSON schema, Sponsor Shield, removal cap, local-only).
**Crash vectors fixed (8 GB / iGPU / bad files):** FFmpeg `-filter_threads`/encoder `-threads` capped by tier (LOW <=2, STANDARD <=4); encoder choice now *trial-encodes* each candidate, so `h264_nvenc/qsv/amf` that are compiled in but have no GPU are skipped (falls to `h264_mf`, else `E_ENCODER_MISSING`); `E_NO_AUDIO` (no audio stream), `E_EMPTY_INPUT` (0 bytes, in preflight and ffprobe), `E_CORRUPT_MEDIA` (ffprobe cannot parse), ffmpeg "no space left" -> `E_DISK_SPACE`; preflight already refuses on free disk before work; stalled SSE clients are removed from the hub immediately. Hebrew/special-character names: project dirs go through `sanitize_project_name` + `unique_dir`; media paths are passed as argv lists (tested with quotes, `&`, brackets).
**Already safe (verified, unchanged):** cancel kills the whole process tree (`kill_tree`, integration-tested), tracebacks go to stderr only, never to the UI.
**Not covered / manual:** real nvenc/qsv machines and a real 8 GB laptop are untested (logic is unit-tested with mocks); `cargo test` still pending.

## Global Shorts library (M12)
**Downloadability probe (2026-12-07, this machine):** `yt-dlp` is NOT installed (no `yt_dlp` module in the backend venv, none on PATH), so `https://vt.tiktok.com/ZSsTXmYpe/` could not be probed; whether TikTok short-links resolve or bot-block from a headless client is therefore **unverified**. Everything else is built: `E_YTDLP_MISSING` (install hint + "upload an MP4 instead"), `E_DOWNLOAD_BLOCKED` (403/429/captcha/extractor failures), and the local-MP4 path. To enable URLs: `pip install yt-dlp` into the engine environment (or put `yt-dlp.exe` next to the engine / on PATH; a frozen build cannot use `python -m yt_dlp`, so ship the exe), then run `yt-dlp --dump-json --no-download https://vt.tiktok.com/ZSsTXmYpe/` once to see if TikTok blocks this network.
**Storage:** `<app data>/profiles/shorts_library/<short_NNN>/` (`video.mp4` kept forever, `metadata.json`, `transcript.json`) + `index.json`. Every add/update/delete re-syncs the `few_shot` entries that carry `library_id` in `profiles/editorial_persona.yaml` (hand-written entries and comments untouched; newest 12 good + 6 bad; decide's cache key hashes that file, so all projects re-decide). Persona copy is created from the bundled example if none exists yet.
**AI insights:** optional, one structured call per Short, only when the toggle is on AND a key is configured (otherwise a low-severity `W_AI_SKIPPED_*` warning; the Short is still saved). The transcript of a public Short is what is sent, never episode audio/NDA material; the per-project `allow_cloud` flag does not apply to this app-level library.
**Security:** sources are validated before anything starts (http/https only, no credentials, no localhost/private IPs, no control chars, <=2048 chars; local files must be .mp4/.m4v/.mov); yt-dlp runs as an argv list with `--no-config --no-playlist --max-filesize` and the URL after `--`; ids are `short_NNN` only; `/media` and the Tauri asset scope (`allow_shorts_library`, canonicalised to `<app data>/profiles/shorts_library`) cover only that folder. Critic fixes applied: alternative IP spellings, trailing-dot hosts, DNS names resolving to non-global addresses (`assert_public_host`), UNC paths, local size cap, cancel keeps/syncs saved items, `E_BUSY` for a job during an import, stale `.import-*` sweep, dev-bridge no-ops. Known limits: HTTP redirects to private hosts are not re-checked (yt-dlp follows them); a project that has its own `.studio/editorial_persona.yaml` (or an explicit persona path) does NOT inherit the library entries - only the app-level persona is synced.
**Not covered / manual:** real yt-dlp download, real ASR on a library clip, and the Rust commands (`cargo test`) are unverified here.

## Zero-trust audit #3 (M13) - findings fixed
1. **Review screen dead for long episodes:** `review_data` of a 2 h episode (Hebrew cues as ascii escapes) is 2-4 MB but the IPC line cap was 1 MB, so the engine replaced it with `E_PROTOCOL`. Cap is now 16 MB in Python and Rust (docs updated); regression test builds a >1 MB line.
2. **Library not inherited by projects with their own persona file:** `profiles.load_persona` now merges the live global library into `few_shot` for ANY persona file (hand-written entries kept, library copies never duplicated, files never rewritten); `library_stamp()` is part of decide's cache key in auto mode.
3. **Cache precision (verified + tested):** taste fields / library / `auto_free` re-run `decide` only; `asr.beam_size` and hotwords re-run `transcribe`; nothing else touches `transcribe`.
4. **Redirects:** short links are followed by the engine hop by hop (scheme, numeric hosts, non-public addresses validated, cancel-aware, max 5) before yt-dlp sees the final URL. Residual: DNS rebinding between our check and yt-dlp's own resolution/redirects.
5. **Corrupt/incomplete persona:** always `E_PERSONA_INVALID` (Hebrew); a library sync on a corrupt app persona returns False instead of raising after the Short was saved; sync is serialised with the library lock.
6. **Frozen build:** `yt-dlp.exe` is searched next to the engine / `PODCASTSTUDIO_YTDLP` / PATH.
**Verified safe, no change:** 0 Shorts (rationale says "none selected", stale files removed), all Shorts dropped (render skipped), all keeps dropped (`E_TIMELINE_EMPTY`), two dev-server tabs (SSE fan-out, second job -> `E_BUSY`, stale review overrides ignored via decide key), mid-render close (outputs written via temp + replace, process tree killed), 2 h 4K audio path (envelope 2.9 MB, ASR 10-min chunks, block-wise PCM; no whole-file arrays).
**Still manual / unmeasured:** a real 2 h 4K VFR conform on an 8 GB CPU-only laptop (time, not memory: software H.264 at 4K is slow), real yt-dlp, `cargo test`.
User guide: `docs/USER_GUIDE_HE.md`.

## Run the live localhost preview
```powershell
cd backend; .venv\Scripts\python -m podcast_engine dev-server --port 8765 --workspace C:\Podcasts
cd frontend; npm run dev        # open http://localhost:1420 (Vite's fixed port; the banner confirms the bridge)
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

## M14 refinements - notes
- Settings has NO raw YAML anywhere. The persona file is still `profiles/editorial_persona.yaml`, written only through whitelisted `patch_persona` fields. The assets-map YAML editor was removed too: assets are now edited by file only; Settings shows read-only availability.
- Sliders map to engine values: tightness t -> `cleanup.max_silence_ms = 1000-6t`, `target_pause_ms = 400-2.5t`; tangent slider -> `editor_profile.tangent_strictness` (+`remove_tangents` when strict). They are only written when the editor moves that slider.
- Dedup threshold default is 0.7 (`windows.dedup`, `Shorts.overlap_dedup_threshold`). The request said `intelligence.py`; the code lives in `intelligence/auto_edit.py` and `intelligence/windows.py`.
- Library items have `rating` (1..5, default 5) and `reason`; names are unique (case/space-insensitive). Ratings >=4 are shown as good, <=2 as bad, 3 is ignored by the prompt.
- Per-project selection: `None` = every library item. Once a subset is stored, items imported later are NOT auto-included (the picker says so).

## M15 - usability-test fixes (pickers, honest status, workstation UI, prompt editor, importer rows)
- **Native pickers in the browser dev bridge:** `POST /native/pick-folder` and `/native/pick-files` on the loopback dev-server (`native_dialogs.py`): `tkinter.filedialog` with a hidden topmost root, PowerShell `FolderBrowserDialog`/`OpenFileDialog` fallback on Windows, `409` when a dialog is already open, `501` when headless. Same Host/Origin guards as every route, POST + JSON only, no request data reaches a shell (titles/filters are constants), results are only absolute existing control-char-free paths (max 50). `invoke pick_folder|pick_videos` routes to the same dialogs. The UI always keeps a typed/pasted path as the fallback; a dialog that cannot open shows a Hebrew toast. **The dev-server must be restarted to get the new routes.**
- **Honest engine pill:** green `🟢 מנוע מחובר` (+ `שרת מקומי` / `דסקטופ`) only while a live check says so: `GET /health` (browser) or the sidecar status (Tauri) on mount and every 5 s, SSE error and any `TransportError` (a call that never reached the server) flip the pill red at once but never fail a running job; only 3 consecutive failed health checks do (the stream must also be open for green). An engine-side error reply never flips it. The browser mock is always red. `התחבר מחדש` re-probes the dev server (browser) or restarts the sidecar (Tauri). The old `המנוע פעיל` text is gone.
- **Workstation UI:** palette `#0A0C0F` frame / `#111419` panels / `#171B22` interactive / `#1F252F` hover / `#262A33` hairlines (`ink-950..700`), all radii 4 px, no shadows, Heebo + JetBrains Mono bundled with `@fontsource` (no CDN, offline, covered by the CSP `default-src 'self'`). 44 px top bar (brand, tabs, workspace > project > screen breadcrumb, engine pill) and 28 px status bar (workspace path, AI mode, copyright).
- **Persona panel = one prompt + four controls:** `Persona.editor_prompt` (free text, <= 12000 chars, stored as a YAML literal block) holds the calibrated "למי אכפת" prompt (shipped in `profiles/editorial_persona.example.yaml`, which is also the default). When set it replaces the legacy taste fields in `persona_block` (hand-written `red_lines`/`hook_rules` and few-shot still apply); empty = old behaviour. `patch_persona {"editor_prompt": null}` restores the shipped prompt. A read never writes: an existing persona without the key keeps the legacy behaviour (its own audience / editor_profile still drive the prompt) and the panel says no prompt is saved yet, until the editor saves one or presses restore-default (the UI cannot save an empty prompt). The Python engine contract (`[Uxxxx]`, JSON schema, Sponsor Shield, caps) is unchanged and not editable. Removed from the UI: tightness / tangent / humor / pacing sliders, conventions, audience, red lines (their persona fields still load and validate).
- **Importer = staged rows:** each pasted line or picked file is its own row with its own unique name, 1-5 stars and explanation; one import sends them all (`items[]` payload unchanged). Client-side duplicate-name check mirrors the engine's rule; the engine still auto-suffixes / rejects.
- **Known / manual:** the local `backend/.venv` is Python 3.14 while `pyproject.toml` requires 3.12, and a failed `uv` sync removed the dev group (opentimelineio has no cp314 wheel; its tests skip). Recreate the venv on 3.12 (`uv venv --python 3.12` + `uv pip install -r requirements-dev.txt`) before the PyInstaller build. The real Windows dialogs were not clicked through by an automated test (mocked); try both buttons once by hand after restarting `dev-server`.
