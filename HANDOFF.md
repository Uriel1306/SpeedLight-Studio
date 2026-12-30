# HANDOFF.md

## State (2026-12-07)
- **M0-M5 backend done** (Critic-approved, then audited). Final counts: Python unit 347 + integration 50 passed (integration e2e envs now pin `PODCASTSTUDIO_FAKE_FREE_RAM_GB=16` + `NO_HOTWORDS`, so load can no longer change transcripts); frontend tsc clean, 161 vitest, vite build OK; Rust static tests included in unit (IPC, E2E rough-cut, mocked-LLM auto+Shorts E2E with a Hebrew workspace, `E_LOCAL_ONLY`). `gen_schemas.py --check` clean (also writes `frontend/src/types/generated/errorCatalog.json`).
- M5 delivered: provider-neutral `LlmClient` (Gemini default, Anthropic), live `list_models`/`test_model`, sliding-window map-reduce (`intelligence/windows.py`, `auto_edit.py`), deterministic `guardrails.py` (sentence snapping, duration fitting on the cleaned duration, Sponsor Shield, count bounds, LLM removal cap 50 %), Shorts render, `Shorts_Rationale.md`, `Episode_Metrics.json`, cache cleanup, review overrides (drop-only) + pause-for-review flow, resumable SHA256 ASR model downloader.
- **M7 frontend done**: tsc clean, 118 vitest tests, `vite build` OK. `src/lib/tauriBridge.ts` is the single typed seam (dev bridge outside Tauri).
- **M6 Rust code-complete, NOT compiled** (no cargo here). Static guarantees are tested by `backend/tests/unit/test_rust_shell_static.py`. M8 packaging scripts written and unit-tested with a mocked PyInstaller.

## Multi-Cut Shorts & Episode Compression (2026-12-28, not committed)
- Auto episodes over 18 min (`auto_edit.TOPIC_PIPELINE_MIN_SEC`) go through `intelligence/topic_pipeline.py`; whole topics are dropped only above the chosen maximum. Shorter clips and More Shorts keep the window pass.
- Stage `VERSION`s were not bumped on purpose: ingest would re-transcribe and decide would re-cut old projects. An old project gets the new flow by re-running the AI decisions; missing cue files are made then.
- Calibration: `persona.continuity` (`scdet_threshold` 10, `same_angle_threshold` 0.12, `snap_window_sec` 1.5), all tested on synthetic video only. Padding = `cleanup.pads`.
- `quality` means the second-lowest price tier, so it is neon only while hydrogen is not priced above helium.

## Phase-1 pass: lengths, endings, safe submit (2026-12-30, not committed)
- **Defaults** live only in `models/persona.py`. `gen_schemas.py` also writes `frontend/src/types/generated/decisionDefaults.json`; the UI has no numbers of its own. `RunSettings.shorts/episode` fields: `None` = the persona's value. `cleanup.remove_tangents` is now on by default.
- **Decide key**: everything in `effective()` + `RunSettings` except `decide.KEY_EXCLUDED_*`, plus `channel_style.cut_stamp(long)` (all guides the cut's prompts read; view counts excluded on purpose). decide `VERSION` 6: every older reviewed cut shows the "outdated" dialog once.
- **Submit is pinned**: a run from `review` or later keeps the cut's own mode/settings and stops with `E_CUT_OUTDATED` when its inputs changed. `StartJob.accept_outdated_cut` exports it anyway (never on a changed video or an unfinished decide). A cleaned cache only re-extracts audio when the source key is unchanged. `submit_review` marks a finished export `stale` when the edits differ, so a refused run never leaves them looking exported.
- **Episode**: `macro_drop` aims at the target (inside `[min, max]` a topic marked `keep` is never dropped just for that; above the maximum it still can be), `free_drop` serves `ai_decides`, `uses_topic_pipeline` = over 18 min or above the chosen maximum. The removal cap accepts what fits in 50 % instead of discarding everything.
- **Shorts**: length = the run's range, 1-10 segments, start trimmed before the ending, punchline last, nothing from dropped topics / removed words. More Shorts (`more_shorts.hunt`) does NOT filter dropped topics yet (Phase 2).
- **Coherence**: up to 200 joins / 300 blocks / 30 restores, thinned evenly above that.
- **UI**: `EpisodeLength.tsx` (Setup + New Project), `InputFileInfo.duration_sec` (own `source_durations` event, probed off the dispatcher thread; it carries only lengths, so it cannot undo newer project state), live `shortCoverage` badge with `WarnTip.tsx`, restorable cuts inside a kept topic in `TopicMap.tsx`.
- **Full pytest run (2026-12-30):** 944 passed, 1 skipped, 5 failed. The same 5 fail on `HEAD` `02448a6`: `test_m3_e2e` VFR (expected file list lacks `Edit_Sheet_HE.txt`), two in `test_m5_e2e` (mock lacks `BoundaryPlan` / `IdeasOut`, then outdated asserts), `test_missing_model_is_a_clean_error` (transcribes anyway), `test_h264_encoder_selection...` (its file passes alone, fails after the integration tests; probably the leftover ffmpeg thread cap).
- **Not proven by tests:** Hebrew editorial quality, a real 2 h -> 1 h run on live models, the tooltip's place in Tauri at each text size.

## System rules / settings / personal data (2026-12-30, not committed)
- Schema, lookup order and skip behaviour: `SPEC.md` section 10. The show's old values live only in local data (`profiles/defaults/`), the git-ignored `local_profile/` hand-over package and `backend/tests/fixtures/show_*.yaml`.
- **Another PC:** no manual file copy. After the update it starts neutral (unless it already has a saved profile); the user fills in Settings (name, sponsors, prompt, playlists) and runs Sync, which builds the catalogs and guides.
- No stage `VERSION` was bumped; old cue files with `A` / `B` / `Wide` stay valid (tags are only compared with each other).
- Changing the show name or the sponsors marks reviewed cuts outdated (they are part of the decide key).
- Topic map now reads the YouTube guide and reels also read the playbook; the guides themselves are in `cut_stamp` as before, so this did not outdate existing cuts.
- Git history still holds the show's names and playlists.
- **Test run (2026-12-30):** unit + golden 926 passed, 1 skipped; frontend 408 passed; integration 47 passed, 4 failed (the known VFR, two `test_m5_e2e` and missing-model tests). Critic approved in round 2.
- Tests: never call `monkeypatch.undo()` in a test; it also removes the isolated `PODCASTSTUDIO_HOME`, and the test then writes to the real app data.

## First-run onboarding, Unit 1 (2026-12-31)
- Frontend only. Behaviour: `SPEC.md` section 10.
- The first saved field turns `source` into `saved`, so the pop-up fixes its steps when it opens (`onboardingSteps`). If the app is closed after such a save, the pop-up does not return; the top-bar warning lists the rest.
- `request()` in `stores/app.ts` also settles on a command's own answer event. `intelligence.save` / `actions.saveProfile` return null or the Hebrew reason and never reject.
- `Modal`'s `onClose` must be a stable function, otherwise typing inside it loses focus.
- The pop-up takes Gemini keys only. An Anthropic key is added in Settings (`set_api_key`) and also counts as "has a key".
- Not checked by a person yet: the look in Tauri, a real first sync.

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

## M16 - one streamlined Setup flow (AI auto-edit + Shorts), numeric steppers, in-app video picker with auto-copy
- **Single flow:** the Setup screen ("הגדרת פרק") no longer has the mode radios (Rough-Cut / AI), the "אופליין מלא" switch or the "עצירה לבדיקה אנושית" toggle. Every project runs `mode = "auto"` (the real backend value for AI auto-edit; the brief wrote `auto_edit`), `allow_cloud = true`, and `start_job` always sends `until_stage: "decide"` so the human Review precedes the export. `loadChoices` normalises old saved/inherited choices (`rough_cut`, offline, no-pause) to this. An older project whose `project.json` has `allow_cloud: false` is NEVER switched silently (Critic finding): Setup shows a banner with one explicit button ("אישור שליחת טקסט ל-AI") that sends `update_project_meta allow_cloud:true`; until then readiness says offline. The backend `rough_cut` mode, its report executor and its tests are untouched; it is simply not reachable from the UI. `setPrivacy` was removed from the store.
- **Numeric steppers:** `NumberRange`/`NumberBox` (`components/common/ui.tsx`, replaces `RangeSlider`) are `<input type="number" dir="ltr" class="tabular-nums">` pairs (min/max) used for "כמות שורטס לפרק" (1-20) and "אורך שורט" (15-180 s, step 5, gap >= 10 s) in Setup AND Editor Settings. A valid number commits at once, an out-of-range draft is kept while typing and reset on blur, a min above the max (or a length gap < 10 s) is refused. aria-labels are unchanged (`... : מינימום/מקסימום`). The dedup-threshold slider stays a slider (not requested).
- **Pick a raw video from anywhere:** Setup has "בחירת קובץ וידאו מהמחשב" (native Explorer via `pick_videos` -> `/native/pick-files`, first file) and a pasted-path field. New IPC command `import_input_video {project_dir, source}` -> thread `input-copy` (shares the `_import` busy slot, so it excludes start_job / clean-cache / Shorts import and is stopped by `cancel`), events `input_copy_progress {name, copied_bytes, total_bytes}` (<= 5/s) and `input_copied {path, already_inside, summary}`; the UI then sends `select_inputs` with that video. `projects.import_input_video`: source must be an absolute existing file with a video extension; a file already under `<project>/input/` is not copied; refuses `E_EMPTY_INPUT` (0 bytes) and `E_DISK_SPACE` when free space < size + 256 MB (checked before writing; a mid-copy ENOSPC maps to the same code); copies in 8 MB chunks to `.studio/cache/<name>.partial`, keeps the source mtime, then `os.replace` into `input/` with a `name (2).ext` suffix instead of overwriting; cancel / failure always deletes the partial. The original file is never modified. `Start` stays disabled while a copy runs. Typed/pasted paths work in the browser dev bridge; **drag-and-drop of a file from Explorer is not implemented** (the browser does not expose its path; Tauri drop is a follow-up).
- Schemas regenerated (`gen_schemas.py`, `npm run gen:types`); tests: `backend/tests/unit/test_m16.py`, Setup/store/editor cases in `screens.test.tsx` and `misc.test.ts`.
- Critic (Sonnet 5.5) findings fixed: no silent privacy flip; cache-clean refused while a copy runs; the `_import` slot is never nulled (cancel/shutdown race); unreadable source -> `E_SOURCE_NOT_FOUND`; same file (size+mtime) re-picked is reused, not copied again; leading `._`/`~` stripped from copied names; invalid steppers get `aria-invalid`. Not done (noted): a legacy `rough_cut` project that is reopened for review is run as `auto`; `inputCopy` is global rather than per project; typed UNC paths are validated on the dispatcher thread.

## M17 - more Shorts for a finished episode + persistence across restarts
- **`generate_more_shorts {project_dir, count?, min_sec?, max_sec?, guidance?, selected_short_example_ids?, render=false}`** and **`render_more_shorts {project_dir, ids?}`** (`pipeline/more_shorts.py`, handlers `on_generate_more_shorts` / `on_render_more_shorts`). Both run in the single job slot (E_BUSY against jobs / clean-cache / imports, `cancel` stops them, project lock held) and emit only `more_shorts_progress` + `more_shorts_ready {shorts, rendered, summary}` (no `job_done`, so the UI never jumps to Processing). They reuse `transcript.json` + `decisions.json`; ingest, transcribe, optimize and the master render are never run. Requires an auto-mode project whose export is done (`E_NOT_READY_FOR_MORE_SHORTS`) and `allow_cloud` (`E_LOCAL_ONLY`).
  - Hunt: the normal map-reduce Shorts Hunter over the cached transcript (`auto_edit.map_reduce(..., extra_ask=...)`), told which time ranges already exist and the editor's guidance; candidates with >= 50 % word overlap with an existing Short are dropped before AND after sentence fitting; the ORIGINAL run's Sponsor Shield blocks are applied again; at most `count` kept (best score first, then chronological). New entries are appended to `decisions.json` as `Short_NN` continuing from the highest number found in decisions or in `output/Shorts/`, flagged `added`, and kept in `.studio/more_shorts_pending.json` (NOT in decisions.json, so a normal export / Review never sees or renders them; Critic finding). A second hunt replaces an unrendered batch (never stacks).
  - Render: `render_more_shorts` renders only the chosen pending ones through the existing `render_shorts` into `output/Shorts/` (the master and the older Shorts are untouched), they are merged into `decisions.json` only now, un-picked ones are discarded, `Shorts_Rationale.md` gets a "סבב שורטס נוספים" section appended, `Episode_Metrics.json` shorts_count is updated. `render=true` on the first command does both at once.
  - **Deviation:** the "open in Review" step is a small approval list inside the new panel (tick which to render) instead of the full Review screen, because approving in Review re-runs optimize + export and would re-render the whole master. A later full Review re-export still renders every Short in `decisions.json` (including these) consistently.
  - `dev-server` and `commands.rs` need no per-command code: the browser bridge relays any validated command through `/send` and Tauri's `engine_send` forwards the NDJSON line (the Rust relay only inspects `cancel`).
  - UI: "הפק שורטס נוספים" on a project card that has a master output (and in Review for a finished project) opens `MoreShortsPanel` (count, length steppers pre-filled from the project's choices, optional guidance, library `ExamplePicker`, "render directly" tick, `התחל הפקת שורטס נוספים`).
- **Persistence.** Frontend `localStorage`: `ps.session` (workspace, project, screen: Hub / Setup / Review / Settings; written by `nav.open/go` and `workspace_info`) and `ps.prefs` (provider, model, free-auto, Shorts counts/lengths, Shorts on; written on every choice change, with or without a project; used for any project with no saved/inherited choices). On `hello` the app preloads `get_persona` + `list_short_examples`, reconnects the saved workspace after 400 ms only if the engine did not announce one, and reopens the saved project when the project list arrives. The dev-server `Hub` now replays the last `workspace_info` to a new/refreshed tab. Persona (`editorial_persona.yaml`) and `profiles/shorts_library/` already live in app-data and are read by the engine on every start; the preload just fills the UI at once.
- **API keys.** Desktop: unchanged and already correct: keys are in the OS credential manager (Rust `secrets`), pushed to the sidecar on `init`, and `api_key_status` is read on `hello`. Dev server: `core/dev_secrets.py` stores them in `%LOCALAPPDATA%/PodcastStudio/config/dev_secrets.json` (outside the repo, `dev_secrets.json` also in `.gitignore`), DPAPI-sealed on Windows (other OS: base64 + 0600 only, no real encryption); loaded at `App()` start, written on `set_api_key`/`delete_api_key`; a damaged or foreign file means "no keys". `allow_cloud: false` still stops every call with `E_LOCAL_ONLY` in the LLM client regardless of stored keys (tested).
- Tests: `backend/tests/unit/test_more_shorts.py`, `test_dev_secrets.py`; `screens.test.tsx` (More Shorts + restart persistence), `misc.test.ts`.
- Critic (Sonnet 5.5) findings fixed: pending batch moved out of decisions.json; lock released if the worker thread cannot start; library selection written only after the job slot + lock are taken; no plaintext fallback when DPAPI fails; `more_shorts_*` events ignored unless they answer the open panel's request, and closing a running panel cancels it; the restore reopens the project only from the saved workspace's project list. Known/accepted: a later full decide re-run (persona / model / Shorts settings changed) rebuilds decisions.json and replaces the extra Shorts (the panel says so); the overlap rule measures the candidate's coverage only.

## M18 - premium studio UI (design system, splash, skeletons, 2-tab shell, media cards, New Project, YouTube-style Review, thumbnails)
- Spec: `docs/DESIGN_SYSTEM.md` (diagnosis, references, tokens, elevation, motion). Tokens in `tailwind.config.ts`, base in `index.css`; glow only on the screen's primary CTA / active playback.
- New UI primitives: `Skeleton` / `Loading` (ui.tsx), `Splash` (min 600 ms, fade, 6 s cap, waits for engine + project list), `Thumb` (shimmer -> still, dark placeholder for old projects), `StudioSpinner`.
- Shell: top bar = brand + `פרויקטים` / `הגדרות` + breadcrumb + engine pill. Screen `new` (`NewProject.tsx`) runs the launch chain in `stores/app.ts` (`launchProject`: create -> copy -> select_inputs -> start; each step matched by `re`; a failed copy retries into the same project). Processing has "continue in background"; Home cards show the running job; `job_done` while watching opens Review.
- Review = player stage + playlist (full episode pinned, Shorts with stills/duration/score); CC reads each file's `.srt`; unrendered Shorts preview from the source.
- Backend: `export/thumbs.py` (ffmpeg `-ss` before `-i`, `-vframes 1 -q:v 4`): `.studio/thumb.jpg` at ingest, `.studio/thumbs/short_NN.jpg` at decide / more-Shorts; `thumbnail_path` in `ProjectSummary` + `ReviewShort`; `.jpg` on dev `/media`. Best effort, never fails a stage.
- Importer: per-row stars + reason were already restored (M15); M18 adds a test proving they persist to metadata.json and the persona and stay editable.
- Tests: `backend/tests/unit/test_m18.py`, `frontend/src/screens/m18.test.tsx`; older top-bar / Review tests updated to the new UI.
- Manual: restart `npm run dev` after pulling (Tailwind config changed); Tauri asset scope already covers the workspace (stills live inside it); visual pass in the desktop app pending.

## M18.1 - error visibility, Gemini audit, live telemetry drawer
- Backend `core/log.py`: timestamped stderr logs (`[llm]`, `[job]`, ...) with tracebacks; every key is scrubbed (`register_secret` + regexes). Error payloads carry `error_code`, `message_he` (names the stage), `technical_detail` (scrubbed raw exception / HTTP status).
- `LlmClient._retry` no longer maps everything to "no network"/"refusal": 401/403 -> AUTH, 404 -> MODEL_UNAVAILABLE, 400/422 -> new `E_API_BAD_REQUEST`, other -> new `E_API_UNEXPECTED`; only real network exceptions -> NETWORK. `E_API_REFUSAL` only from `prompt_feedback.block_reason` / finish_reason SAFETY (details carry reason + ratings).
- Gemini: bare model id, JSON mime + schema, `BLOCK_NONE` on 4 categories, one retry with the schema in the prompt if the API rejects it.
- UI: `ErrorBanner` (top of Processing, Shorts-library importer; copy + retry + collapsible technical log), model pill on Processing (live on auto-fallback), `Telemetry` drawer (pipeline counters, system resources, last-5 event feed); heartbeat now carries free RAM / CPU threads / encoder.
- Not emitted by the engine, so not shown (nothing fabricated): utterance ranges, audio duration, decide window/candidate/sponsor counts, LUFS, output file list. Home cards / Review still show the short code text rather than ErrorBanner.
- Manual: restart `npm run dev` and the dev-server; desktop visual pass pending.

## M18.2 - submit-review fix, rolling captions, faster local media, NLE timeline
- `on_submit_review` imported `Transcript` locally (NameError on "אשר וייצא סופית"); test `test_submit_review_reads_the_real_transcript_json`.
- Captions: `captions_writer.build_cues` now cuts rolling cues (<= 36 chars or 2.2 s, 1-2 balanced lines, word boundaries); `video::cue` in `index.css` = compact dark pill at the bottom. Existing exports keep their old long cues until re-exported.
- Streaming: dev-server was already `ThreadingHTTPServer` + HTTP/1.1 keep-alive, `+faststart` already on preview/master/Shorts muxes, preview clips cached by key; added: each `206` carries at most 2 MB (`RANGE_CAP`, 1 MB write chunks) so a seek answers at once.
- Review: `components/review/NleTimeline.tsx` above the keep list (wheel zoom at cursor, +/-/fit, drag pan, ruler click seeks, keeps / auto-cuts hatched / sponsors / Shorts lanes, live playhead from `VideoPlayer.onClock`, selected-block bar with the `השאר בפרק` / `חתוך מהפרק` switch + preview). The keep list below stays in sync (`data-keep`, scroll into view). Auto-cut gaps are not toggleable (the engine has no keep data for them); the playhead shows only for source previews, not the rendered master.

## M18.3 - rough-cut edit sheet, light/dark theme, text size
- `export/edit_sheet.py` (deterministic, no LLM): `Edit_Sheet_HE.txt` in `output/` on every export (kind `edit_sheet`): title, `עריכה מהראף`, per kept segment `להיכנס MM:SS ״first 4 words״` / `לצאת MM:SS אחרי ״last 4 words״` in SOURCE time (`HH:MM:SS` from 1 h), `חסות` line above sponsor-tagged keeps, `סגיר 💌`. `review_data.edit_sheet` carries the same text (dropped keeps excluded) -> Review card `EditSheet` with copy (`הועתק ✓`) + preview. No cold-open marker: the engine has no such tag.
- Theme: Tailwind `ink` / `slate` / `brand` colours are CSS variables; `data-theme="light"` in `index.css` swaps them (+ a few overrides for white-alpha borders and yellow/red text). Store `stores/appearance.ts` (localStorage `ps.appearance`), toggle in the top bar, "מראה ונגישות" card in Settings (theme + text size רגיל / גדול / גדול מאוד).
- Text size uses `html { zoom: var(--ts) }` (1 / 1.15 / 1.3) because the layout is px-based; fine in WebView2/Chromium. `:focus-visible` outlines and `prefers-reduced-motion` already existed (M18).
- Manual: visual pass of the light theme on every screen is pending (some hard-coded hex tints may need touching up).

## M19 - Channel Style Intelligence (playlists -> guides -> decide prompt, title ideas, YouTube description)
- Data: `<app>/profiles/channel_intelligence/` = `sources.json` (no built-in playlists since SPEC section 10; URLs normalised, platform detected), `sync_state.json` (`seen_video_ids`, `failed`, `last_count`, `last_synced_at` per playlist), `youtube_catalog.json`, `tiktok_catalog.json`, and the guides `youtube_style_guide.md`, `tiktok_shorts_insights.md`, `editor_thinking_playbook.md` (no built-in text since SPEC section 10; written only by AI synthesis).
- `intelligence/channel.py` (sources/state/catalogs/viewer), `channel_scrape.py` (flat listing -> delta -> only new ids, checkpoint per item, 1-2 s TikTok jitter, YouTube `--skip-download` metadata only, TikTok he/iw subtitles -> audio-only + local Whisper `beam 1`, temp audio deleted, per-video failures skipped, 3 strikes), `channel_style.py` (Gemini synthesis, `channel_context()` ~3 KB block appended by `auto_edit.persona_block`, title/description pass, `Edit`-style txt render). Decide cache key includes `channel_style.stamp()`.
- Titles: `Shorts.episode_title_ideas_count` (5) / `short_title_ideas_count` (2) in persona + `ShortsRange` overrides (None = persona) + steppers in Setup, New Project, Editor form. `run_auto` runs one extra call (skipped with `W_IDEAS_SKIPPED` on failure / local-only) -> `Decisions.episode_title_ideas|youtube_description`, `shorts[i].title_ideas`; export writes `output/YouTube_Titles_And_Description.txt`; Review shows clickable ideas (episode: copy, Short: sets the title) + `העתק תקציר`.
- IPC (generic `on_<type>` dispatch, so dev-server `/send` and Tauri `engine_send` needed no change): `get_intelligence_status`, `save_playlist_sources`, `sync_playlists {insights_only}` (shares the import slot: cancel + E_BUSY with jobs), `read_intelligence_file`; events `intelligence_status|progress|done|file`. Settings section "למידת סגנון מהפלייליסטים" with read-only tabs (3 guides + scanned items).
- Not verified live: real yt-dlp against TikTok playlist URLs (yt-dlp support for `/playlist/` pages may need a newer build; failure shows the stderr tail) and a real Gemini synthesis. "More Shorts" does not generate title ideas yet.

## M19.1 - GPU capability probe, quality-first encoding, top-bar GPU pill
- `podcast_engine/hardware.py` (`HardwareProfile`, `build_profile`, `probe`/`cached`/`warm`): GPU via `nvidia-smi` then PowerShell `Get-CimInstance Win32_VideoController` (virtual / basic adapters filtered, the 32-bit `AdapterRAM` cap is never printed as VRAM; Intel = "shared with system memory"). Every candidate (`h264_nvenc` -> `h264_qsv` -> `h264_amf` -> software) must pass a 1-frame null encode; `h264_qsv -look_ahead 1` is kept only if its own probe passes. `asr_device = cuda` only for NVIDIA + a CTranslate2 CUDA device. Runs once in a background thread (engine heartbeat / dev-server start); the profile rides the heartbeat (`gpu`) and `/health` (`hardware`).
- `core/encoders.py`: `quality_args` presets (nvenc vbr cq19 p5, qsv gq19 medium, amf cqp 19 quality, software CRF 18 medium, all `-profile:v high -pix_fmt yuv420p`), `h264_args("master")` now uses the verified profile (so the final master / Shorts and the ingest conform use the GPU when it works; previews keep the small-bitrate path), `lanczos_scale` (even dims, used by the 480p preview). `procs.run_ffmpeg` retries a failing hardware encode once on the software encoder (stderr warning), a failing software encode is a real error.
- Deliberate deviations: `-movflags +faststart` stays on the final mux / previews only (it is an mp4-muxer option and would break the mpegts / concat intermediates); audio stays AAC 256k (>= the requested 192k); there is no 9:16 render yet, so `lanczos_scale(1080, 1920)` is ready but unused beyond the preview. Master libx264 moved from CRF 14 veryfast to CRF 18 medium (slower on CPU-only machines); two tests updated for that.
- UI: `GpuPill` next to the engine pill (`⚡ GPU פעיל` only when a GPU encoder really works, else `CPU בלבד`), hover / focus card with GPU, memory, video encoder, ASR engine and a one-line note.
- Not verified on real hardware here (mocked probes only).

## M19.2 - UI fixes: GPU pill race, edit-sheet card button, ready intelligence tabs
- GPU pill: `stores/app.ts#pollGpu` (started once from `restoreSession`, http / tauri bridges only) asks the dev server's `/health` (`Bridge.hardware`) every 1.5 s, max 15 s, until `hardware` is set; `gpuPending` shows a muted `בודק GPU...` pill meanwhile. The heartbeat `gpu` still fills it in Tauri (no `/health` there) and clears the pending state.
- Project cards: the raw `דוח זמנים` button is replaced by `דוח עריכה (להיכנס/לצאת)` (disabled with a hint until the project has `Edit_Sheet_HE.txt`); it opens the existing read-only viewer, which now shows a `העתק לוואטסאפ / דוקס` button for that file.
- Settings -> playlists: the first tab (`מדריך סגנון יוטיוב`) auto-opens as soon as any guide or scraped item exists; tabs with ready content get a green dot.
- Backend untouched (no pytest run needed); frontend: tsc, 261 tests, build green.

## M20 — backend log fixes
- `llm_client`: `GeminiClient._list_raw` holds its fresh `genai.Client` for the whole `models.list()` pager (a temporary was GC-closed → "client has been closed"). `LlmClient.fallback_models`: after 2 attempts of 503/504 the model switches (logged `switching to fallback model`) through `FLASH_FALLBACKS`; wired in `_intel_client` for the channel-style synthesis.
- `channel_scrape`: TikTok `/playlist/<name>-<mix_id>` is listed via the web `mix/item_list` JSON (HTML regex fallback, graceful `E_DOWNLOAD_BLOCKED`); `_youtube_item` uses `player_client=android,web` and falls back to the public watch page (`ytInitialPlayerResponse.videoDetails`). `sync(fetch=...)` is injectable; tests disable the network.

## M21 — ₪ spending cap + intelligence folder
- `intelligence/budget.py`: ledger `<app>/profiles/budget_ledger.json` (cap_ils, spent_ils, usd_to_ils 3.7, last 500 calls), `MODEL_PRICING_USD_PER_1M` (+ family/conservative fallback). `GeminiClient._call` runs `budget.check()` before the request (`E_BUDGET_CAP_REACHED`, no socket) and `budget.record()` from `usage_metadata` after it. Gemini only.
- IPC: `get_budget` / `set_budget{cap_ils,usd_to_ils,reset}` -> `budget_status`; `open_intelligence_folder` (sidecar `os.startfile`); `intelligence_status.dir`. Sync/save/synthesize call `ch.ci_dir()` first (mkdir). A cap hit during synthesis shows as `warnings: ["E_BUDGET_CAP_REACHED"]` -> red banner in the intelligence section.
- UI: `BudgetCard` in Settings; "פתח תיקיית תובנות" button; top-bar `BudgetPill` (only with a cap; amber >=80 %, red at cap). `budget.set_listener` makes the engine push `budget_status` after every accounted call (live).

## M22 — rich catalog, AI auto-rating, מאגר למידה
- Catalog items (`youtube_catalog.json` / `tiktok_catalog.json`) now carry `platform, thumbnail_url, upload_date, view/like/comment/share_count, engagement_rate (likes/views), top_comments[<=12], meta_v`. yt-dlp is asked for comments (`--write-comments`, top-sorted); missing counters/comments -> None/[] and never fail a video. `channel_scrape.backfill_metadata` upgrades older items once (runs after `sync` in `sync_playlists`; 2 tries per item).
- Rating fields: `ai_rating/ai_explanation/ai_rated_at` (AI) and `editor_rating/editor_note` (human) live in the same catalog item; `channel.append_catalog` preserves them on re-scrape, `channel.effective_rating` = editor ?? AI. `channel_style.rate_catalog` rates unrated videos in batches of 12 (relative to the per-platform median, `catalog_all()` adds `rel_views`/`rel_engagement`), saves after each batch, stops on `E_BUDGET_CAP_REACHED`; it only writes `ai_*`.
- `channel_style.contrastive_pack()` (<=5 winners 4-5 star + <=3 underperformers 1-2 star, editor-rated first, catalog + Shorts library) is appended inside `channel_context()` -> stage-decide prompt; `stamp()` includes the catalogs so the decide cache refreshes.
- IPC: `get_learning_catalog`, `rate_catalog_videos`, `save_catalog_rating` -> `learning_catalog` event. UI: third nav item "מאגר למידה" (`screens/LearningHub.tsx`); Shorts importer has the single-add form (stars default 5, reason, "הוסף לספרייה"); the picker button is now "בחר קובץ MP4" (one file fills the form, several stage rows).

## M23 — complete metadata, duration, forced refresh, reliable guides
- Why `tiktok_shorts_insights.md` was missing: `synthesize` ran the YouTube guide first and a failure there (503) aborted the whole function before the TikTok step. Now every guide is its own step (failures collected, the first is raised at the end, budget/auth errors still stop at once); the TikTok rows include metrics and fall back to the description when the transcript is empty.
- `META_VERSION = 2`: adds `duration_sec`, default YouTube thumbnail (`i.ytimg.com/vi/<id>/hqdefault.jpg`), watch-page fallback parses likes/comments/upload date/length, TikTok stats/date/duration/cover come from the `mix/item_list` JSON (`tiktok_item_meta`, carried as `entry["meta"]`, fills what yt-dlp lacks). Older items are completed automatically after each sync.
- `sync_playlists{force_refresh_metadata:true}` -> `backfill_metadata(force=True)`: all items re-fetched (TikTok: one playlist listing, no per-video calls); only EMPTY TikTok transcripts are filled; transcripts, `editor_*`, `ai_*` are never touched. Buttons "רענן מדדים לכל הסרטונים" in Settings and מאגר למידה; duration badge (MM:SS / HH:MM:SS) on the thumbnail.

## M24 — fully dynamic models + prices
- No static model list or price table. `budget.refresh_live_pricing(force)` scrapes `ai.google.dev/gemini-api/docs/pricing` (redirects to aistudio.google.com; Markdoc-in-HTML, one `## <model>` section per model, `parse_pricing`) into `profiles/pricing_cache.json` (24 h TTL, atomic; never raises, offline keeps the cache). Triggered from `list_models` (after the list is emitted; `force_refresh` = the "רענן מודלים ומחירים" button). `get_model_pricing`: exact -> longest family prefix -> `$1.50 / $7.50` fallback. `get_all_model_rates` feeds both `llm_client.enrich` and the UI. Tests never hit the network (conftest autouse patches `_fetch_pricing_page`; use `seed_pricing` in tests).
- `llm_client`: `ModelInfo` carries `generation` (regex on the id), `free_tier` (cache, else name hint pro/ultra/carbon/argon/neon = paid), USD/ILS per 1M. `list_models` returns newest generation first, plain before `-lite`. `free_tier_order` / `fallback_chain` are built from that live list. `_retry` skips to the next live model at once on 403/404/429 `limit: 0`, and after 2 attempts on 503/504; `FreeAutoClient` also skips on 403. Gen >= 4 models get `ThinkingConfig(thinking_level="low")` on every structured call. `rate_catalog` batch = 6.
- UI (Settings model picker): generation badge, free/paid pill, ₪ and $ per 1M for the selected model, options show `דור X · חינמי/בתשלום`; refresh button is "רענן מודלים ומחירים".

## M25 — ₪0 default cap, budget card #2, live active model
- `budget.cap_ils` defaults to `0` (free-tier models only): `check(model)` allows `has_free_tier` models and refuses paid/unknown ones with `E_BUDGET_CAP_REACHED`; `record()` charges ₪0 for free-tier models. `None` = unlimited (API only).
- `budget.active_model()` is set by every Gemini call; `budget_status` and the footer (`AI חינמי אוטומטי · <model>`) show it. The rating progress line includes it.
- Unset model = `llm_client.resolve_model` -> `list_models()[0]` (used for the Settings-less intelligence / Shorts-library paths when the persona has no model). The Settings picker already selects `list[0]` when nothing is chosen.
- Settings: the budget card sits directly under the AI section.

## M26 — reset AI ratings, stall watchdog, timeline context, chart
- `reset_ai_ratings{include_editor_overrides}` (IPC + `channel.reset_ai_ratings`): drops `ai_rating/ai_explanation/ai_rated_at` (editor fields only on request); rewriting the catalogs also moves the decide-cache stamp. מאגר למידה header: "אפס דירוגי AI" (inline confirm), "פתח תיקיית מאגר", "הצג/הסתר גרף".
- Hung jobs: `LlmClient._watchdog` hard-limits one provider call to `HARD_CALL_SEC` (150 s, reported as 504 -> normal retry/fallback); `Engine._watch` releases the `_import` job slot and emits `E_JOB_STALLED` when a background intelligence job shows no `intelligence_progress` for `stall_sec` (600 s).
- `rate_catalog` context per video: 3 previous + 2 next uploads of the same platform (median views/engagement), TikTok companions published -3..+7 days around a YouTube episode (`השפעת טיקטוק`), matching `פרק X` note, and a note that `top_comments` is a sample of up to 12.
- `_retry`: daily/long-delay 429 (`PerDay`, `limit: 0`, retryDelay > 30 s) switches to the next live model at once. `resolve_model` picks the newest free-tier live model.
- Chart (`components/learning/PerformanceChart.tsx`): x = upload date, y = views or likes, follows the platform filter.

## M27 — title ideas: retry, skip reason, regenerate
- Cause of the missing titles: `FreeAutoClient` keeps the models it skipped for the whole job. A per-minute 429 during the cut dropped those models for good, so the one extra ideas call had nothing left and was skipped silently (`W_IDEAS_SKIPPED`).
- `pipeline/titles.py`: `generate_with_retry` waits `RETRY_AFTER_SEC` (65 s) on a rate limit and retries once on a fresh client. `regenerate` rebuilds the ideas for a finished auto cut, rewrites `decisions.json` and `output/YouTube_Titles_And_Description.txt`, and clears the idea warnings.
- New warning `W_IDEAS_QUOTA` (daily quota) next to `W_IDEAS_SKIPPED` (other failures). Both show on the Review screen. The `generate_titles` command (`titles_ready` event) runs in the job slot; Review shows "צור כותרות" when a finished cut has no ideas.

## M28 — age-normalised ratings, split cache, coherence pass, block order, Review editing
- Ratings: `views_per_day = views / max(age_days, 7)` drives `rel_views`, neighbour context and the fixed 1-5 rubric; videos under 7 days are `is_new` and skipped by `unrated()`. Decide cache keys on `channel_style.cut_stamp()` (since the Phase-1 pass: every guide the cut's prompts read); `ideas_stamp()` marks stale ideas (`ideas_stale`, banner + `generate_titles`, no re-cut).
- Prompts: `<priority_rule>` (editor prompt + red lines beat channel context); `contrastive_pack(transcript)` ranks by keyword overlap; `generate_ideas` uses `chapter_digest` + `top_titles` (5 YouTube / 3 TikTok).
- `auto_edit.coherence_pass` (one call after reduce, 2 sentences either side): restores cuts that break flow (`W_BOUNDARY_SKIPPED` on failure) and proposes `reordered_blocks`/`suggested_order`; export order = `Decisions.ordered_block_ids` from review `order_ids` (chronological default; offset map, captions, video runs and `check_invariants(ordered=True)` handle it).
- Review: `gaps` (removed stretches, `restore_gaps`), Short `short_edges` (-1/+1 s trims from `start_opts`/`end_opts`), order toggle + arrows, fixed caption overlay; Settings clamps min<=max (`NumberRange clamp`). Shorts now also get a `.ass` (1080x1920, WrapStyle 2, MarginV 260, 56 pt, 2 short lines) via `captions_writer.write_ass`; no `.ass` writer existed before.
- Checks: pytest tests/unit 521 pass, vitest 281 pass, tsc + build clean, `gen_schemas.py --check` clean. `.ass` is written next to each Short but not yet burned in by ffmpeg.

## M30 — scored blocks, teasers, hook-first Shorts
- `MAP_SYSTEM` returns scored narrative blocks (`Decisions.blocks`); 8-10 stay whole, `remove_block` (1-4) cuts the block; `enforce_min_cut` (`MIN_CUT_SECONDS` 8 s, dead air > 4 s exempt) puts back shorter removals.
- `coherence_pass` also returns `teaser_options` (T1..T3, 10-25 s, sentence-snapped, inside one strong kept block). `ordered_block_ids` may start with a teaser id: `build_offset_map` plays a COPY first (intro after it); `src_frame_to_master` prefers the real place; `cold_open_clip` follows the active teaser.
- Shorts: candidates only from blocks 7-10, `ShortOut.archetype/hook_quote_he`, `PoolPick.start_id/end_id`, `diversify`; default max length 95 s. Review shows score badges, the teaser radio group, the archetype pill and the hook line.
- Captions of the teaser copy are not generated (word lookup maps to the real place).

## M33 — Conservative Preserve-First Editing
- Only 4 auto-remove reasons (`dry_small_talk` >=8 s whole blocks, `long_dead_air` >4.5 s, `major_stutter_retake` >=2.5 s, `sponsor_mistake`); any other tag is rejected in Python (`W_LLM_UNKNOWN_ID`). Legacy names are aliased.
- Split-Dont-Delete: pauses of 2.0-4.5 s and `borderline_small_talk` become their own kept block (`Keep.needs_review`, `review_label`); Review shows an amber badge. Removed gaps carry their reason (`Decisions.removed_spans`).
- Prompts: keep everything by default; full episodes (>=60 min) aim for 50-70 min, clips <30 min are never force-trimmed. decide `VERSION` 4.

## Cleanup — fixed intro asset removed
- `intro` is no longer a fixed asset: removed from `assets_map.example.yaml`, the `defaults.insert_intro_at_start` setting, and the `intro` asset kind. The cold-open-then-intro special case in `build_offset_map` is gone; `meunyan_beat`, AI teaser options and `ColdOpen.mp4` are unchanged.
- Learning Hub chart starts collapsed.

## M34 - packaging upgrades
- Tauri shell lives in `frontend/src-tauri/` (not the repo root). Shutdown is already handled there: Job Object with `KILL_ON_JOB_CLOSE`, `CloseRequested` -> `Sidecar::shutdown`, `RunEvent::Exit` -> `stop_now`.
- Native dialogs: `pick_folder` / `pick_videos` (Rust commands, dev bridge returns null). There is no `meunyan_beat` file picker: the assets map is only displayed in Settings.
- `cargo` is NOT installed on this dev machine, so Rust changes are unverified here: run `cargo check` in `frontend/src-tauri` before packaging.
- Recent small changes: fixed intro asset removed, active model badge (`Progress.model`, `LlmClient.on_switch`), Gemini schema stripping (`strip_additional_properties`).
- Status of the 5 items is tracked in TASKS.md (M34).
- New IPC: `export_diagnostics` (-> `diagnostics_exported`, last 512 KB of `engine.log` scrubbed of key shapes, saved to `<workspace>/_diagnostics/`; the log folder arrives in `init.app_dirs.logs`) and `clean_preview_cache` (-> `preview_cache_cleaned`, one project or all connected workspaces).
- `list_projects` before any workspace returns an empty list; `connect` / boot `list_projects` retry for 5 s; top-bar 🔄 = `actions.refresh()`.
- Review: "הרץ מחדש החלטות AI" = `actions.rerunDecide()` (`start_job` from_stage=decide, until_stage=decide); it replaces unsaved review edits. "פתח תיקיית ייצוא" calls the new Rust `open_folder` command (workspace-only).
- Rust changes (`open_folder`, `logs` in init) were written without `cargo check` (cargo missing here): verify before building the installer.

## M35 - Results screen defaults
- `ColdOpen.mp4` and the master teaser now exist only when the editor picked a teaser (`ordered_block_ids[0]` is a teaser id). Old projects without `export_info.json` show no exported badge until re-exported.
- Tests that edit keeps on a finished export must open the panel first (the m18/screens `emit` helpers do it on `review_data`).

## M36 notes
- The audio probe reads 16-bit PCM WAV only; an unreadable file disables the energy check (transcript cues still apply). Re-run decide to apply the guard to old projects (cache version bumped).

## Current Repo State (2026-12-11, HEAD `4b968b5` + uncommitted working tree)
- **Git state:** Branch `main` (42 commits ahead of `origin/main`). Working tree has **56 modified files and 4 untracked files** (`backend/tests/unit/test_auto_setup.py`, `frontend/src-tauri/Cargo.lock`, `frontend/src/components/settings/AutoSetupCard.tsx`, `frontend/src/lib/youtube.ts`); `frontend/src-tauri/binaries/ffmpeg/.gitkeep` and `frontend/src-tauri/binaries/podcast_engine/.gitkeep` are deleted.
- **Uncommitted changes since `4b968b5`:**
  - **Full Auto Setup (`full_auto_setup`):** `Settings` -> `AutoSetupCard` runs 4-step pipeline (`cleanup` stale `.part` files & failed sync counters -> `model` ASR download -> `sync` playlists -> `insights` guides & catalog rating) via `on_full_auto_setup` (`AutoSetupProgress`, `AutoSetupDone`, `model_download.clean_incomplete_parts`, `test_auto_setup.py`).
  - **YouTube URL input import:** `import_input_video` accepts single YouTube video URLs (`projects.parse_youtube_video_url`, `import_youtube_video`, `InputCopyProgress.phase="download"`, `frontend/src/lib/youtube.ts`, `NewProject.tsx`, `Setup.tsx`).
  - **LLM quota & live resolution:** `E_API_DAILY_QUOTA` added to `errors.py`, `FreeAutoClient` rotates/raises on daily quota exhaustion, `on_wait` cooldown updates, `LlmClient._resolve_live()`, atomic cache writes.
  - **Windows paths, CUDA, packaging, Tauri:** `workspace/root.py` (`normalize_path`, `ensure_dir` `GetFileAttributesW` fallback, `is_accessible_dir`), `hardware.py` (`_cuda_runtime_available` checking `cublas64_12.dll`), `bundle_sidecar.py` (`tokenizers`, `yt_dlp`), `sidecar.rs` `wait_for_exit` lock guard cleanup, regenerated `backend/schemas/` + `frontend/src/types/generated/`.
- **Verification run (2026-12-11):**
  - `backend/.venv/Scripts/python.exe -m pytest tests/unit -q`: **569 passed, 1 skipped** (193.90 s). Integration suite (`pytest -q`) not re-run in this check.
  - `backend/.venv/Scripts/python.exe scripts/gen_schemas.py --check`: **clean** (`schemas up to date`).
  - `frontend`: `npm.cmd run typecheck` (`tsc --noEmit`) **0**, `npm.cmd test` (**13 files, 307 tests passed**), `npm.cmd run build` **0** (4.42 s). Note: use `npm.cmd` in PowerShell because `npm.ps1` is blocked by execution policy.
  - `frontend/src-tauri`: `cargo.exe` is installed (`C:\Users\עוזר\.cargo\bin\cargo.exe`), but `cargo check` failed on `podcaststudio` build script with `Access is denied. (os error 5)` (`cargo test` / `cargo clippy` not run).
- **Next for fresh session:** Inspect/commit (or split-commit) the uncommitted working tree changes, investigate the `podcaststudio` build-script `Access is denied (os error 5)` under `frontend/src-tauri`, and run `cargo test` / `cargo clippy` before packaging.

## Subtitles in the playlist sync, Unit 2 (2026-12-31, not committed)
- Behaviour and contracts: `SPEC.md` section 11.
- The first sync after the update also collects subtitles for every YouTube video already saved. Older TikTok text is adopted from the catalog as `fallback`, with no network call.
- `--ignore-no-formats-error` is needed: without it yt-dlp returned nothing for a probed video ("No video formats found") and only the watch page was used.
- TikTok caption codes look like `heb-IL`; the old `--sub-langs he,iw` could not match them.
- yt-dlp does not say whether a TikTok caption was machine-translated, so those are only labelled `embedded`.
- `SubtitlePolicy` numbers are starting values, not calibrated on real playlists.
- Known gap: with no Whisper model installed, TikTok videos collected in English get their Hebrew captions only once the model is installed (trying without it would ask TikTok again on every sync).
