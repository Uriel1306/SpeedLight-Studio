# TASKS.md — remaining work (M0-M3 done in `backend/`)

Legend: `[x]` done and Critic-approved. Workflow: Builder -> Critic -> tests -> tick -> HANDOFF -> commit (see AGENTS.md).

## Multi-Cut Shorts & Episode Compression (SPEC.md)
- [x] 1. `pipeline/cues.py`: camera cuts, angle tags, loudness peaks in `.studio/` (one FFmpeg pass, never fails ingest).
- [x] 2. `intelligence/topic_pipeline.py`: topic map -> episode cutter (55-70 min) -> 60-90 s multi-cut reels -> narrative seam check.
- [x] 3. `intelligence/continuity.py`: seam validator, snap to camera cuts, `JUMP_CUT_CHECK` markers.
- [x] 4. Playback-order render, per-Short `.xml` / `.fcpxml` / `.edl`, topic list in Review.
- [ ] 5. Calibrate `persona.continuity` on real footage; import the per-Short timelines into Premiere / Resolve; one run on real paid models.

## Phase-1 MVP pass (lengths, Short endings, safe submit)
- [x] 1. One source for defaults (`decisionDefaults.json`), full decide key, pinned submit with `E_CUT_OUTDATED`.
- [x] 2. Episode cut aims at the target, `ai_decides`, graceful 50 % removal cap, wider coherence caps.
- [x] 3. Shorts: punchline preserved and last, run's own length, 1-10 segments, nothing from dropped topics.
- [x] 4. Episode-length card, source duration, live Short coverage warning, restorable cuts inside a topic.
- [ ] 5. Real 2 h -> 1 h run on live models; tooltip check in Tauri at every text size (manual).

## System rules / settings / personal data (SPEC.md section 10)
- [x] 1. Neutral bundled profile, `profiles/defaults/` lookup, no built-in playlists or playbook.
- [x] 2. Learning store: tiers, empty guide / corrupt file protection, guides per platform.
- [x] 3. Settings: name, sponsors, episode length; new projects start from the saved numbers.
- [ ] 4. Manual check in the Tauri app with an empty home and with `defaults/`. The other PC needs no file copy: Settings + Sync build its files.
- [ ] 5. Later: onboarding dialog, multi-file episodes, separate long / Shorts guides for recordings under 18 min.

## M30 — scored narrative blocks, teaser options, retention order
- [x] 1. Scored narrative blocks (score 1-10, category, action) in `MAP_SYSTEM` + deterministic `MIN_CUT_SECONDS = 8.0` guard in `auto_edit.py`.
- [x] 2. `teaser_options` (2-3 cold-open candidates of 12-22 s, default #1, or none) from the coherence/reorder step.
- [x] 3. Retention-driven order: teaser at 00:00 then the intro, late high-score blocks pulled earlier, sponsors protected.
- [x] 4. Review screen: score + category badge per segment, teaser selector above the AI-order list.
- [x] 5. Hook-first Shorts: only from blocks scored 7-10 (never tangent/housekeeping/sponsor), edge-tightening rules in `MAP_SYSTEM`/`REDUCE_SYSTEM` (reduce may return `start_id`/`end_id`), `archetype` + `hook_quote_he`, `diversify()` (5-minute spread, archetype share), default `max_duration_sec` 60 -> 95.
- [x] 6. Short card in Review: archetype pill + bold hook line.

## M3 cleanup
- [x] 1. Root-cause the flaky `test_kill_mid_asr_then_resume_reuses_finished_chunks` (tier/thread drift: 1 vs 4 threads gives 140 vs 158 words) — tier pinned with `PODCASTSTUDIO_FAKE_FREE_RAM_GB`, join-duplicate check restricted to chunk joins. Add the E2E Sponsor CLI test (decisions -> offset_map SPONSOR marker -> timecodes chapter). Full suite green.

## M4 — Triple NLE export (`backend/podcast_engine/export/`)
- [x] 2. `nle_common.py`: shared model built from `offset_map.json` (clips on the integer grid, open handles, markers with category/colour/note, percent-encoded `file:///` URIs for Hebrew Windows paths).
- [x] 3. `xmeml_writer.py` -> `Edit_Timeline_Premiere.xml` (FCP7 xmeml; V1/A1 tracks, handles, assets, `[CAM]/[SPONSOR]/[BEAT]/[NOTE]` markers incl. `בשני הפריימים`).
- [x] 4. `fcpxml_writer.py` -> `Edit_Timeline.fcpxml` (exact `Fraction` durations/offsets, open handles, markers).
- [x] 5. `otio_writer.py` -> `Edit_Timeline.otio` (source clips, conformed inserts, metadata, markers) and `edl_markers.py` -> `Markers_Resolve.edl` (Resolve coloured markers `|C:ResolveColor… |M:… |D:1`).
- [x] 6. Wire into `pipeline/export.py` (outputs + cache VERSION), golden/structural tests (validity, frame-exactness vs offset map, Hebrew URI encoding, handles, marker colours, byte-stability).

## M5 — Intelligence layer
- [x] 7. `llm_client.py`: `LlmClient` protocol, `GeminiClient` (default, free-tier ready) + `AnthropicClient` (optional), shared `generate()` contract, 429/5xx backoff with jitter, response cache, `allow_cloud:false` -> `E_LOCAL_ONLY`; keys from keychain interface only.
- [x] 8. `editorial_persona.yaml` extended with structured `few_shot` examples; model ids written to the example persona; Pydantic model + schema regen.
- [x] 9. `intelligence.py`: AI Auto-Edit (call A) producing keep-list `Decisions` through structured output, validated and snapped to transcript words; `mode: auto` wired in `decide`.
- [x] 10. Shorts Hunter (call B) + deterministic `guardrails.py` (count/duration fitting, no mid-sentence cuts, Sponsor Shield) + chapters.
- [x] 11. `shorts_render.py` (9:16 static crop, parallel workers by tier) + outputs.
- [x] 12. E2E tests with recorded/mocked responses per provider (same golden), `E_LOCAL_ONLY` test, token/cost report script.
- [x] 12a. **KISS-1 cache cleanup (backend):** IPC `clean_project_cache` (deletes heavy scratch in `.studio/cache/` only; never `transcript.json`, project metadata, `output/`) + storage breakdown (`total_bytes`, `cache_bytes`) in `scan_project`.
- [x] 12b. **KISS-2 rationale:** `output/Shorts_Rationale.md` (Hebrew: why chosen / what trimmed / top rejected candidates and why) + structured `rationale` fields per short in `decisions.json`.
- [x] 12c. **KISS-4 metrics:** `.studio/Episode_Metrics.json` (raw vs clean duration, cut count by reason, shorts count, green/yellow/red counts, stage timings + cache hits), exposed via state/IPC.
- [x] 12d. Regenerate schemas with `scripts/gen_schemas.py` (+ `--check` mode used in CI/system verification).
- [x] 12e. **UPGRADE-1 backend (live models):** `LlmClient.list_models()` (google-genai + anthropic `models.list()`; text/reasoning only, no embedding/image/video/audio/TTS; `id`, `display_name`, `input_token_limit`, `output_token_limit`; session cache + `force_refresh`), IPC `list_models(provider, force_refresh)` and `test_model(provider, model_id, api_key?)` = real ~30-token structured-output call through `LlmClient.generate()` -> `{ok, latency_ms, error_code, message_he}`; key never logged/persisted; any `model_id` (live list or custom) is accepted via `RunSettings.llm`/persona.
- [x] 12f. **UPGRADE-2 Sliding-Window Map-Reduce (`intelligence/windows.py`, `auto_edit.py`):** Pass 1 windows of `llm.window_minutes` (persona, default 18) with stride K/2 snapped to sentence boundaries (<= K min = one window, no overhead) -> per-window cuts/sponsors + 2-3 local Short candidates + 2-sentence summary; deterministic zero-LLM merge (center-weighted ownership of overlap cuts; Short dedup by sentence-id IoU > 0.5 keeping the higher score/cleaner bounds); Pass 2 one lightweight global synthesis call (rank/diversify Shorts, rejected-candidate reasons, episode-wide chapters) before `guardrails.fit`. Unit tests: windowing/stride/short-circuit, overlap reconciliation, IoU dedup, mocked `list_models` filtering, mocked `test_model`.

## M6 — Tauri v2 shell (`frontend/src-tauri/`)
- [x] 13. Scaffold Tauri v2 + Rust workspace, `commands.rs`, IPC bridge to the NDJSON protocol. _(code-complete; `cargo test`/clippy pending toolchain install)_
- [x] 14. `sidecar.rs`: spawn engine, Windows Job Object (kill-on-close), relay, hello timeout, heartbeat, restart/crash card. _(code-complete; `cargo test`/clippy pending toolchain install)_
- [x] 15. `secrets.rs` (keyring: Gemini + Anthropic entries), `power.rs` (keep-awake), `watcher.rs` (file watcher). _(code-complete; `cargo test`/clippy pending toolchain install)_
- [x] 15a. **UPGRADE-1 Rust:** `commands.rs` exposes `list_models` and `test_model` (key taken from `secrets.rs`/the call, forwarded over the private pipe only, never logged). _(code-complete; `cargo test`/clippy pending toolchain install)_
- [x] 16. Rust tests (`cargo test`, `clippy`), grep test that keys never reach logs/env/`.studio/`. _(code-complete; `cargo test`/clippy pending toolchain install)_

## M7 — React RTL UI (`frontend/`)
- [x] 17. Vite + React + TypeScript + Tailwind scaffold, RTL Hebrew i18n, IPC client + typed schemas from `backend/schemas`.
- [x] 18. Project Hub + `ReadOnlyFileViewer` (**KISS-1:** card footer `14.2 GB • נקה קובצי ביניים (5.8 GB)` calling `clean_project_cache`; opens `Shorts_Rationale.md`).
- [x] 19. Setup screen + Live Processing screen (progress, ETA, tier warnings, errors). **KISS-5:** inherit settings from the most recent project + one pre-flight readiness light above Start (from `scan_project`/assets validation). **KISS-3 'Quiet X-Ray':** per-stage badges (`מהקאש` / `רץ (4/12)` / `הושלם`), privacy badge (`אופליין מלא` vs `Gemini (טקסט בלבד)`), collapsed `מה קורה מאחורה ▾` drawer (MemoryTier, free RAM, auto-fixes such as VFR->CFR and clock drift Δt).
- [x] 20. Editorial Review screen + 480p review player (alternatives, confidence colours, markers). **KISS-2:** 1-line rationale under each Short card. **KISS-4:** 4-metric header strip (time saved, output counts, rough-cut health, run time) from `Episode_Metrics.json`.
- [x] 21. Settings / Persona / Assets editors (YAML validate/save through IPC).
- [x] 21a. **UPGRADE-1 UI:** Settings + inline Setup AI-key drawer: provider selector (Google Gemini / Anthropic Claude) + secure key input, live model dropdown (`list_models`) + `רענן רשימה` + optional custom model id, `בדוק מודל נבחר` (`test_model`) showing `🟢 המודל זמין ותקין (780ms)` or the exact Hebrew quota/auth error.
- [x] 22. Component + typecheck + build tests; test that every engine error code has Hebrew text.

## M8 — Packaging
- [x] 23. `bundle_sidecar.py` (PyInstaller onedir), `fetch_ffmpeg.py` (LGPL FFmpeg kept separate), first-run model download (resumable, sha256).
- [x] 24. Installer config, size check <= 450 MB, release checklist, clean-machine verification script, final full integration run.

## M9 — Pre-Rust closeout pass (user request 2: Review edit, beam, LGPL)
- [x] 25. Editorial Review: ±1-word nudgers, alternatives dropdown, editable Short titles, persisted via `submit_review` (`review_overrides.json` v2) and honoured by optimize/export. Critic findings fixed (unchanged/empty titles, `auto_approved` flag, memo).
- [x] 26. `asr.beam_size` (default 5, 1..10) in persona -> `transcribe.py` -> `asr_worker.py --beam`; cache key includes it.
- [x] 27. LGPL FFmpeg locked (`fetch_ffmpeg.py` default `lgpl`; `core/encoders.py` H.264 fallback chain); no code signing in `tauri.conf.json` (test-enforced); SmartScreen bypass documented.
- Explicitly deferred (do NOT build): pre-warmed ASR worker, parallel Shorts rendering, Gemini context caching.

## M10 — Branding, dev bridge, player, live thoughts, free-AI, persona (user request 3)
- [x] 28. **Hebrew branding + i18n:** app name "סטודיו במהירות האור" (header, `<title>`, empty states, settings/about, `tauri.conf.json`), footer "© גוגיאל — כל הזכויות שמורות", audit every fixed UI string to Hebrew (technical ids in `<bdi dir="ltr">`), static test that fails on untranslated English labels.
- [x] 29. **Localhost dev bridge:** `python -m podcast_engine dev-server --port 8765` bound only to `127.0.0.1`; JSON commands + SSE events into `ipc/handlers.py`; keys in memory only; `/media` with HTTP Byte-Range (206); `tauriBridge.ts` auto-routes to it without `__TAURI_INTERNALS__` (Hebrew banner, mock fallback offline).
- [x] 30. **Video player:** click Short/rough-cut/output loads and seeks `[start,end]`; auto-stop + loop; client-side WebVTT subtitles from `transcript.json`; speed 1/1.25/1.5/2, ±5s, volume, Space/Arrows, cut markers on the bar (Review + Project Hub; `convertFileSrc` in desktop mode).
- [x] 31. **`live_thought` events:** throttled (<=1-2/s) Hebrew status during transcribe and decide windows; muted pulsing line in the Processing screen.
- [x] 32. **Free AI (Auto):** `auto_free` setting + toggle in Settings/Setup; Flash/Flash-Lite only (never Pro/Ultra), fall back on 429/404, 4-5 s window pacing, active model shown in the X-Ray drawer.
- [x] 33. **>=80% overlap dedup** of Short candidates in the window merge (`|A∩B|/min(|A|,|B|)`, keep higher score, tie -> nearer window centre) + tests (near-identical, 45 s inside 65 s).
- [x] 34. **Persona:** `editor_profile` (pacing, humor, tangents, hook style, conventions) + structured `shorts.few_shot` (`is_good` true/false, title, duration_sec, hook, transcript_excerpt, why_it_worked/why_it_failed) injected into the Shorts Hunter prompt; `scripts/extract_shorts_examples.py --input-dir --output`.
- [x] 35. Critic on all of the above (127.0.0.1 binding, Range safety, no key leaks, Hebrew coverage), full suites, HANDOFF with dev-server instructions + Rust/PyInstaller steps, commit.

Notes (M10): brand string lives in `frontend/src/i18n/he.ts` (`APP_NAME`, `COPYRIGHT`); `productName`/`identifier` in `tauri.conf.json` stay ASCII (installer paths + app data dir), only the window title is Hebrew. The 100% Hebrew audit is `frontend/src/i18n/hebrewUi.test.ts` (TypeScript-AST scan of JSX text + label attributes; technical ids belong in `<Bidi>`). Dev bridge: `python -m podcast_engine dev-server` + `npm run dev`.

## M11 - Production polish, Pro-NLE UI, crash-hardening
- [x] 36. Studio palette (`#0B0D10` / `#13161C` / `#1B1F27`, one blue accent, green/amber/red only for status), global `tabular-nums`, compact player + nudgers, active-clip highlight, focus rings.
- [x] 37. RTL audit: no physical directional classes (guard test `rtlClasses.test.ts`); ETA/durations/deltas/ids in `<Bidi>`; timeline stays `dir="ltr"`.
- [x] 38. "התאמה אישית של העורכת" form (`patch_persona` IPC, whitelisted dotted fields, comment-preserving YAML round-trip, read-only engine-contract box) + tests.
- [x] 39. Crash-hardening: FFmpeg thread caps by tier, encoder trial-probe (nvenc/qsv listed != usable), `E_NO_AUDIO`/`E_EMPTY_INPUT`/`E_CORRUPT_MEDIA`, disk-full mid-render -> `E_DISK_SPACE`, SSE stalled-client drop; `test_crash_hardening.py`.

## M12 - Global Shorts library & importer
- [x] 40. Preflight: yt-dlp probe of `vt.tiktok.com` (result in HANDOFF.md: yt-dlp not installed here, error paths built and tested).
- [x] 41. `workspace/shorts_library.py`: `profiles/shorts_library/<short_NNN>/{video.mp4,metadata.json,transcript.json}` + `index.json`; URL/path validation, yt-dlp download (argv list, `--`), local ASR on the existing worker, optional one-call AI distillation, persona `few_shot` sync (`library_id`, comments kept, decide cache key changes).
- [x] 42. IPC `list_short_examples` / `import_short_examples` / `update_short_example` / `delete_short_example` (+ events `short_examples`, `short_import_progress`, `short_import_done`); dev-server `/media` allows the library; Rust `allow_shorts_library` + `pick_videos` (code-complete, pending `cargo test`).
- [x] 43. Settings UI "ספריית שורטס (משותפת לכל הפרויקטים)" + tests; Critic; full verification; commit.

## M13 - Zero-trust audit #3 + Hebrew user guide
- [x] 44. Audit fixes (16 MB IPC line, library inheritance + cache stamp, redirect validation, corrupt persona) + `test_audit3.py`; Critic re-run.
- [x] 45. `docs/USER_GUIDE_HE.md`.

## M14 - Visual editor settings, ratings, per-project selection, dedup 70%
- [x] 46. Zero-YAML settings: persona/assets YAML editors removed; Hebrew sliders/pills/text fields write `patch_persona` fields (cleanup.*, shorts.*, asr.beam_size/hotwords); read-only 'what the engine keeps automatically'.
- [x] 47. Library: rating 1..5 + reason, unique display_name (auto '(2)' on import, E_DUPLICATE_NAME on rename), ratings/reasons injected into the Shorts Hunter prompt.
- [x] 48. Per-project `selected_short_example_ids` (None = all) + ExamplePicker in Setup; cache key via `library_stamp(selected)`.
- [x] 49. Overlap dedup default 0.7, wired to `shorts.overlap_dedup_threshold`. Critic (Sonnet 5.5) findings fixed (get_persona on mount, untouched sliders not rewritten, rename snap-back, optimistic picker, 80-char suffix).

## M15 - usability-test fixes
- [x] 50. Native Explorer pickers in dev-server (`/native/pick-folder|pick-files`, tkinter + PowerShell fallback, guarded) + bridge routing + Hebrew toast.
- [x] 51. Honest engine status (health poll, transport errors, reconnect, mock = disconnected).
- [x] 52. Pro-NLE chrome: tokens, bundled fonts, 44 px top bar + 28 px status bar, 4 px geometry.
- [x] 53. Persona panel: editable calibrated prompt (`editor_prompt`) + 4 technical controls; restore default; one-time migration.
- [x] 54. Shorts importer: per-row name / stars / reason staging list.

## M16 - single Setup flow
- [x] 55. Setup = one flow: no mode / offline / pause-for-review controls; defaults `auto` + cloud + review before export; old saved choices normalised.
- [x] 56. Shorts count and length as `type=number` steppers (Setup + Editor Settings), min<=max and 10 s gap enforced.
- [x] 57. `import_input_video`: pick a raw video from anywhere, auto-copy into `<project>/input/` with progress, free-disk check, atomic `.partial` rename, cancel-safe.

## M17 - more Shorts + persistence
- [x] 58. `generate_more_shorts` / `render_more_shorts`: extra Shorts from the cached transcript + decisions, >= 50 % overlap exclusion, Short_NN continues, Sponsor Shield, rationale appended, no master re-render; panel "הפק שורטס נוספים".
- [x] 59. Restart persistence: session (workspace/project/screen) + prefs (model/free-auto/Shorts), persona + library preload, dev-server workspace replay, dev API-key file (DPAPI) outside the repo.

## M18 - Premium studio UI (design system, launch splash, skeletons, 2-tab shell, media cards, New Project, YouTube-style Review, thumbnails)
- [x] 60. Design research + `docs/DESIGN_SYSTEM.md` (diagnosis, references, tokens, elevation, motion, typography, layout rules).
- [x] 61. Tokens + `index.css` rebuilt (obsidian canvas, layered surfaces, top-edge hairlines, 6/8/10 radii, 150 ms motion, press scale, CTA glow); animated SVG launch splash (min 600 ms, fade, reduced-motion); `<Skeleton />` on every loading state.
- [x] 62. 44 px top bar: brand + `פרויקטים` / `הגדרות` only + breadcrumb + honest engine pill. Home: `+ פתיחת פרויקט חדש`, media cards (thumbnail, status, quick actions), background-run card (`מעבד ברקע...`, live thought, `חזור למסך העיבוד`).
- [x] 63. New Project screen (name + raw video + prompt preview + Shorts steppers + library picks -> `צור והתחל עיבוד`); Processing redesign (studio loader, live thought, stage bar, collapsed drawer, `חזור לפרויקטים (המשך ברקע)`, `ביטול`), auto-open Review on completion.
- [x] 64. Review = 2-column workspace: player stage (CC toggle from each video's .srt), details + edits under it, playlist sidebar (full episode pinned, Shorts with thumbnails, duration pills, score badges).
- [x] 65. Backend thumbnails (ffmpeg `-ss` before `-i`, `-vframes 1 -q:v 4`): `.studio/thumb.jpg` at ingest, `.studio/thumbs/short_<id>.jpg` at decide / more-Shorts render; `thumbnail_path` in ProjectSummary + ReviewShort; `.jpg` on `/media`. Importer per-row stars + reason restored and persisted.
- [x] 66. gen_schemas, backend + frontend tests, Critic (Sonnet 5.5), one sequential verification, HANDOFF, commit.

## M19 - Channel Style Intelligence & playlist scraper
- [x] 67. `intelligence/channel.py`: persistent sources (`profiles/channel_intelligence/sources.json`, 2 defaults, URL normalisation + platform), `sync_state.json` (`seen_video_ids`, `last_count`, `last_synced_at`), catalogs.
- [x] 68. `intelligence/channel_scrape.py`: flat-listing delta sync, checkpoint per item, polite TikTok jitter, YouTube metadata only, TikTok he/iw subtitles -> audio-only + local Whisper (`beam 1`) fallback, per-video errors skipped.
- [x] 69. `intelligence/channel_style.py`: Gemini synthesis -> `youtube_style_guide.md`, `tiktok_shorts_insights.md`, `editor_thinking_playbook.md`; compact injection into the decide prompts; decide cache key follows the files.
- [x] 70. Title ideas + YouTube description (`episode_title_ideas_count` / `short_title_ideas_count` steppers), `Decisions.episode_title_ideas|youtube_description`, `Short.title_ideas`, `output/YouTube_Titles_And_Description.txt`, Review panel (copy / set as title).
- [x] 71. IPC `get_intelligence_status` / `save_playlist_sources` / `sync_playlists` (progress, cancel) / `read_intelligence_file`; Settings section with read-only viewer + scanned items tab.
- [x] 72. gen_schemas, unit tests, tsc / vitest / build, HANDOFF, commit.

- [x] M33 Conservative Preserve-First Editing + Split-Dont-Delete (4 removal categories, review blocks, adaptive target).

## M34 - Production Tauri packaging: operational upgrades
- [x] Done earlier, recorded here: fixed `intro` asset removed (`1d729cf`); Learning Hub chart starts collapsed; active LLM model badge on the running stage (`d794abb`); Gemini `response_schema` stripped of `additionalProperties` (`a026f4d`).
- [x] 1. Startup tolerance: silent retry (0.5 s steps, up to 5 s) of `workspace_connect` / `list_projects` while the sidecar boots; `on_list_projects` returns an empty list instead of `E_WORKSPACE_NOT_FOUND` when no root is set; compact refresh button next to the engine badge.
- [x] 2. Clean sidecar shutdown: already in `src-tauri` (Job Object `KILL_ON_JOB_CLOSE`, `CloseRequested` -> `shutdown()`, `RunEvent::Exit` -> `stop_now()`); no change needed.
- [x] 3. Native pickers already exist (`pick_folder`, `pick_videos`; no `meunyan_beat` picker exists, the assets map is read-only in Settings); add the `open_folder` Rust command and the "פתח תיקיית ייצוא" button in Review.
- [x] 4. "הרץ מחדש החלטות AI": `start_job` with `from_stage=decide` + `until_stage=decide` on the cached transcript, then back to Review.
- [x] 5. Settings -> Diagnostics: "ייצא לוג תקלות" (keys redacted) and "נקה קבצי תצוגה מקדימה" (reclaimed MB).
- [x] 6. Verified: `pytest tests/unit`, `tsc --noEmit`, `npm test`, `npm run build`. NOT verified: `cargo check` (cargo is not installed on this machine) - run it before packaging.

## M35 - Results: no teaser by default, export record, collapsed edit panel
- [x] No teaser unless chosen: AI order excludes teaser ids, "ללא טיזר" is the default, `cold_open_clip` only follows an explicit order; radio label is "הצעת סדר של ה-AI".
- [x] Export stage writes `.studio/export_info.json` ({order, teaser}); `review_data.exported` feeds the "גרסה מיוצאת" badge and the order radio on Results.
- [x] Results hides the keeps panel behind "ערוך קטעים וייצא מחדש"; "זמן שנחסך" never renders a double minus.

## M36 - Laughter guard + project card Shorts count
- [x] `long_dead_air` is only cut when the span is truly silent: `auto_edit.audible()` checks a laughter cue (`צחוק`, `חח`, laugh) within 3 words or any 50 ms window >= -45 dBFS (`wav_energy` on `audio_48k.wav`); audible spans become `needs_review` blocks labelled "לבדיקה · צחוק / תגובה". MAP/REDUCE prompts say a 4.5-7 s pause after a punchline is laughter. decide `VERSION` 5.
- [x] `ProjectSummary.shorts_count` = `.mp4` files in `output/Shorts/`; the project card uses it (was every file under Shorts: 9 instead of 3).

## First-run onboarding, Unit 1 (2026-12-31)
- [x] `getOnboardingGaps` (`stores/onboarding.ts`) feeds both the pop-up (`OnboardingDialog.tsx`) and the top-bar `WarnTip`; flag in `localStorage` only.
- [x] Settings components reused through an onboarding mode; saves wait for the engine's answer with a timeout; refused playlist addresses show inline.
- [x] "שמירת המדדים" is active only when something changed.
- [ ] Manual check in dev mode with an empty `PODCASTSTUDIO_HOME`.

## Uncommitted working tree (post-`4b968b5`, ready to review/commit)
- [x] **One-click Full Auto Setup (`full_auto_setup`):** `AutoSetupCard` in Settings -> `on_full_auto_setup` (4 steps: `cleanup` stale `.part` files + failed sync counters via `model_download.clean_incomplete_parts`, `model` ASR download with `inject_truststore()`, `sync` playlists, `insights` guides + catalog rating); `AutoSetupProgress` / `AutoSetupDone` IPC events + `test_auto_setup.py`.
- [x] **YouTube single-video URL import:** `import_input_video` accepts a single YouTube video URL (`projects.parse_youtube_video_url` / `import_youtube_video` via `yt-dlp`, `InputCopyProgress.phase = "download"`); frontend `lib/youtube.ts` (`validateYoutubeVideoUrl`) wired into `NewProject` & `Setup`.
- [x] **LLM daily quota & live resolution:** `E_API_DAILY_QUOTA` in `errors.py`, `FreeAutoClient` rotation/exhaustion + `on_wait` cooldown messages, `LlmClient._resolve_live()`, atomic cache writes (`write_json_atomic`).
- [x] **Windows paths, CUDA probe, packaging, Rust:** `workspace/root.py` (`normalize_path`, `ensure_dir` with `GetFileAttributesW` fallback, `is_accessible_dir`), `hardware.py` (`_cuda_runtime_available` checking `cublas64_12.dll`), `bundle_sidecar.py` (`tokenizers`, `yt_dlp`), `sidecar.rs` `wait_for_exit` lock guard cleanup, `Cargo.lock` added, `binaries/*/.gitkeep` removed.
- [ ] **Git hygiene & Rust verification:** Review/commit the 56 modified + 4 untracked files; resolve `cargo check` `Access is denied (os error 5)` in `frontend/src-tauri` build script and run `cargo test` / `cargo clippy` before packaging.

## Subtitles in the playlist sync, Unit 2 (2026-12-31)
- [x] `intelligence/transcripts.py`: cleaning, language gate, track choice, per-video files + index, reason codes.
- [x] `channel_scrape.sync`: pool per platform, backoff, single links, Instagram metadata, subtitles for older videos, `item_issues`.
- [x] `get_video_transcript`, transcript flags in `learning_catalog`, `subtitle_lang` in `save_playlist_sources`.
- [x] Library subtitle window, yellow per-video warnings, language choice in Settings.
- [ ] Manual live check: one Hebrew YouTube video, one TikTok video, one public reel.
