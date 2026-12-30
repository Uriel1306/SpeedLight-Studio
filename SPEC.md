# SPEC: Multi-Cut Shorts & Episode Compression (PodcastStudio AI)

## Working Protocol
- **Inspect first (read-only):** Read the existing routing/model config, `backend/podcast_engine/pipeline/ingest.py`, `auto_edit.py`, `channel_style.py`, `models/ipc.py`, `more_shorts.py`, timeline exporters, and `Review` UI components before making edits so new fields and helpers reuse existing conventions cleanly.
- **No packaging or commits:** Do **not** run `bundle_sidecar.py`, `npm run tauri build`, or `git commit`/`push` until all verification passes.

## 1. Constraints & Non-Goals
- Local-first inside existing Tauri v2 + Python sidecar stack.
- **No** PyTorch, **no** ClipsAI, **no** Postiz, **no** Google Colab.
- Preserve existing behavior: `paid_economy` (paid `gemini-4-helium`) vs `quality` (paid `gemini-4-neon`) routing, `_llm_key_present` fix, `reset_ai_insights`, `mtime`/copy UI, `ActiveTaskPill`, `ConfirmDialog`, and `Sponsor Shield`.
- All new Hebrew UI copy must use logical RTL Tailwind classes (`ps-`/`pe-`, never `pl-`/`pr-`).

## 2. Routing Policy (SSOT)
- `paid_economy` (paid `gemini-4-helium` first): `Global Topic Map`, `Narrative Seam Check`, channel insights (`synthesize`), `rate_catalog`, `generate_ideas`.
- `quality` (paid `gemini-4-neon` first): `Episode Cutter` (macro/micro decisions), `Topic-to-Reel Assembler`, `auto_edit.py` edits, `more_shorts.py`.
- `economy` (free-first): `shorts_library.distill`.

## 3. Ingest: Visual & Audio Cues (`backend/podcast_engine/pipeline/ingest.py`)
- Non-fatal `FFmpeg`-only pass (no PyTorch):
  - Detect camera cuts via `scdet` on a downscaled proxy stream → write `scene_cuts.json` (`[{ts, score}]`).
  - For each segment between cuts, sample a `64x36` grayscale representative frame fingerprint and cluster via simple histogram/pixel distance into `angle_tags` (`cam_1` .. `cam_n` by screen time, or `single_cam` when 0–1 clusters / 0 cuts).
- Derive `audio_peaks.json` (loudness spikes, laughter peaks, long silences) from the existing energy envelope.
- On failure: log a warning, write empty/fallback cue files, and **never** crash ingest.

## 4. Backward-Compatible Data Schema (`models/ipc.py` & `decisions.json`)
- Extend short items with optional `segments: Optional[list[ShortSegment]]`:
  - `ShortSegment`: `{start: float, end: float, role: "hook"|"setup"|"escalation"|"punchline", angle_tag: str}`.
  - Keep `segments` in **playback order** (a `hook` may come from later in the topic block), validate each `end > start` and zero overlap across segments.
  - **Keep** top-level `start` and `end` (computed as `min(seg.start)` / `max(seg.end)`) so existing players, caches, `more_shorts.py`, and old projects stay compatible.
- Add `topic_map: list[TopicBlock]` to `decisions.json`:
  - `TopicBlock`: `{id: str, start: float, end: float, topic: str, value_score: float, is_sponsor: bool, cut_priority: int, dropped: bool, drop_reason: str}`.
- Regenerate schemas & TypeScript types (`gen_schemas.py` + `npm run gen:types`).

## 5. 3-Stage Decide Pipeline (`auto_edit.py` & `channel_style.py`)
Replace blind 18-minute sliding-window editing with:

1. **`Global Topic Map`** (`tier="paid_economy"` / paid `gemini-4-helium`):
   - Runs once on full `transcript.json` + silence cues from `audio_peaks.json`.
   - Outputs 8–18 natural topic blocks (5–15 min each).
   - **Context slice:** YouTube style guide only. The playbook is distilled from TikTok insights, so it never reaches a long-episode stage (section 10).

2. **`Episode Cutter`** (`tier="quality"` / paid `gemini-4-neon`):
   - Target range: the run's own (`Setup` -> `RunSettings.episode`, default `persona.Episode` = **55–70 min**, target 60 min). Skip compression if raw input is already at or under the maximum. `ai_decides` = no length target: only topics the model marks `drop` go, never a sponsor, and at least half of the episode stays.
   - **Macro step (deterministic Python + LLM priority):** LLM assigns `keep`/`drop` + `drop_reason` per block; Python sorts non-sponsor blocks by `cut_priority` and drops whole blocks until the total is at or under the maximum, then keeps going only while that brings it closer to the target and never under the minimum (never dropping `is_sponsor=True`).
   - **Invariant:** once the total is inside `[min, max]`, a topic the model marked `keep` is never dropped just to get closer to the target.
   - **Micro step:** if still above the maximum after macro cuts, run silence/filler/tangent trimming within kept blocks. If still above it (e.g., due to protected sponsor blocks), emit a clear warning flag for `Review` rather than forcibly truncating mid-sentence or dropping sponsors.
   - **Context slice:** `editorial_persona.yaml` (long-form rules) + YouTube style guide only (no TikTok guide).

3. **`Topic-to-Reel Assembler`** (`tier="quality"` / paid `gemini-4-neon`):
   - Takes ONE full topic block (5–15 min) + `audio_peaks` in that block.
   - Outputs a multi-cut reel of **1–10 segments** (`Hook -> Setup -> Escalation -> Punchline`; one strong continuous story may be a single segment), as long as the run's Shorts range (default 30–95 sec). The punchline is always last and its end is never trimmed.
   - Unless `shorts.allow_from_dropped` is on, a dropped topic and words the episode removed never reach a Short.
   - **Context slice:** TikTok insights + `playbook` + top 2–3 `shorts_library` examples only (no long-form rules).

### Context Precedence
1. Deterministic Python rules (zero exceptions).
2. `editorial_persona.yaml`.
3. Platform guide for the specific stage (YouTube vs TikTok).
4. `playbook` (Shorts only).
5. `shorts_library` few-shot examples (2–3 max).

## 6. Seam & Visual Continuity Validator
- **Deterministic enforcement (zero exceptions in Python):**
  - Hard duration bounds: episode = the run's range (unless raw is shorter, protected sponsors prevent reaching the maximum, or `ai_decides`); short = the run's Shorts range (with sentence-completion margin).
  - Word-boundary-only cuts using `transcript.json` word timestamps + configurable `pad_ms`.
  - `Sponsor Shield`: `is_sponsor=True` blocks are never dropped.
  - Zero overlapping or duplicate segments inside a single reel.
  - Audio crossfade (`15–30ms`) between stitched cuts.
- **Visual continuity check (`FFmpeg` 2-frame snapshot + `scene_cuts.json`):**
  - Compare `64x36` frames at `t_out - 0.1s` and `t_in + 0.1s`.
  - `cross_angle` (`A -> B`) → clean.
  - `same_angle` (`A -> A`) or `single_cam` → snap within configurable `snap_window` (initial default `±1.5s`) to nearest `scene_cuts.json` entry; if none exists (or `scene_cuts.json` is empty), attach a `JUMP_CUT_CHECK` timeline marker.
- **`Narrative Seam Check`** (`tier="paid_economy"` / paid `gemini-4-helium`):
  - Short LLM pass over stitched reel/episode seams only to flag dangling pronouns or broken context.

## 7. Exporters, IPC & Review UI
- Timeline exporters (`.xml`, `.fcpxml`, `.edl`): emit multi-cut shorts as adjacent clips with handles and `JUMP_CUT_CHECK` markers.
- `Review` UI: render `topic_map` blocks highlighting dropped blocks + `drop_reason`, with a one-click restore/toggle button (reuse existing decision-update IPC or add `toggle_topic_block`).

## 8. Deferred / Live Calibration (Do NOT hardcode as magic numbers)
- `scdet` threshold, `pad_ms`, `snap_window` (initial default `±1.5s`), and `shorts_library` few-shot count (`2–3`).
- Phase 2 placeholders (contract only): RunPod Serverless `ivrit-ai` audio-only cloud transcription; lightweight ONNX/MediaPipe 9:16 dynamic face-framing.

## 9. Verification & Raw Evidence Required
Run and paste the raw output of:
1. `pytest` covering:
   - Synthetic 110-min episode compresses to `55–70 min` and never drops `is_sponsor=True`.
   - Multi-cut short outputs `segments[]` totaling the run's Shorts range (no overlaps, valid playback order) with backward-compatible top-level `start`/`end`.
   - Visual validator distinguishes `same_angle` vs `cross_angle`, handles `single_cam`/empty `scene_cuts.json` safely, snaps within `snap_window`, and emits `JUMP_CUT_CHECK` otherwise.
   - Routing confirms `Topic Map` + `Seam Check` use `paid_economy` (`helium`), and `Episode Cutter` + `Reel Assembler` use `quality` (`neon`).
2. `gen_schemas.py --check`
3. `npm run typecheck`
4. `npx vitest run` (confirming `rtlClasses.test.ts` passes).

## 10. System Rules, Structured Settings, Personal Data
Three kinds of input, never mixed. The app is local-first: nothing here leaves the machine except what a cloud AI call needs.

| Bucket | Home |
|---|---|
| 1. System rules (universal, Hebrew) | code + the neutral `backend/profiles/*.example.yaml`. They never name a show, host, sponsor or channel |
| 2. Structured settings (lengths, counts, toggles) | defaults only in `models/persona.py`; saved values in `<app home>/profiles/editorial_persona.yaml` |
| 3. Personal data (name, prompt, sponsors, hotwords, playlists, ratings, learned guides, example Shorts) | `<app home>/profiles/` only |

- **Lookup order** (`workspace/profiles.locate`): explicit path -> project `.studio/` -> saved profile -> `profiles/defaults/` -> neutral example. The `persona` event says which in `source`: `saved` / `local_default` / `neutral`.
- **`profiles/defaults/`** is this machine's own starting profile (`editorial_persona.yaml`, `assets_map.yaml`, `sources.json`). It is placed by hand and never written by the app.
- **`profile_id`:** `paths.profile_dir("default")` is today's folder; a later id gets `profiles/by_id/<id>/`. There is no profile switcher.
- **Nothing entered:** neutral prompt, no hotwords or sponsors, no playlists, no guides and no channel block in any prompt. A read never writes.
- **Settings and the first-run pop-up use the same inputs and commands:** `patch_persona`, `save_playlist_sources`, `sync_playlists` (and in Settings also `save_catalog_rating` and the Shorts library import).
- **First-run pop-up:** opens by itself only on `source == "neutral"` and only until it was finished or closed. It asks only for what is missing; every step can be skipped.
  - **Missing items (one answer, `getOnboardingGaps`):** AI key, show name, playlists, and the editor prompt (optional). The pop-up asks for all of them; the top-bar warning lists only the required ones.
  - **The "already asked" flag is a UI preference:** it stays in the browser storage and never reaches the engine, the profile or the decide key. Skipping never outdates a cut; really changing the name, sponsors or prompt still does.
  - **Playlist sync:** the pop-up waits with live progress and can be left running in the background. In Settings it always runs in the background. A failed playlist is reported and the user can continue.
- **New projects** take the Shorts and episode numbers from the saved profile; the AI provider / model and "Shorts on" stay last-used. Existing projects keep their own numbers.
- **Tiers** (`channel.tier_of`): effective rating (editor before AI) 4-5 = `top`, 3 = `mid`, 1-2 = `avoid`, none = unrated. Derived, never stored.
- **Guides per platform:** YouTube guide -> topic map + episode cutter. TikTok insights + playbook -> reels. **Deferred:** a recording under 18 minutes is cut in one pass that also picks its Shorts, so there the TikTok insights and the playbook are still visible to the episode cut.
- **Failures:** a playlist or video that fails is skipped and reported. An empty guide answer never replaces a guide. An unreadable catalog or playlist list is an error and is never overwritten by a sync.

## 11. Subtitles in the Playlist Sync
Three separate entities, all under `<app home>/profiles/channel_intelligence/`:

| Entity | Home |
|---|---|
| Source | `sources.json`: up to 12 playlists (YouTube, TikTok) and 50 single public videos (YouTube, TikTok, Instagram). A YouTube link with `list=` is a playlist |
| ItemMeta | `<platform>_catalog.json`. TikTok rows keep only a 400-character excerpt of the text, which covers what the prompts read |
| Transcript | `transcripts/<platform>/<id>.<target_lang>.json` + `transcripts/index.json` (flags only, rebuilt from the files) |

- **Record:** `lang`, `source_kind` (`manual` / `auto` / `embedded` / `fallback`), `style_only`, `status` (`ok` / `missing` / `lang_mismatch` / `error`), `reason_code`, `text`, `checked_at`. Only `manual` is not `style_only`. Timings are never stored and no editing or export code reads these files.
- **Language:** `sync_prefs.json` (`he` default, `en`). It never enters the persona, `decide_key` or `cut_stamp`. The subtitle window always gets the current language.
- **Sources of text:** YouTube = uploaded, else automatic subtitles in the video's own language (machine translations do not count). TikTok = platform captions, else the existing local Whisper (Hebrew only); the Hebrew text is kept up to date for the prompts whatever language is chosen. Instagram = none. No other transcription is added.
- **AI:** the new subtitles are stored and shown only. Prompts are unchanged, and Instagram rows are never rated by the AI or used in prompts.
- **Pool:** workers only fetch; the sync thread alone writes, in playlist order. Every child process belongs to the sync's cancel token. All numbers live in `transcripts.SubtitlePolicy`.
- **Cache:** `ok` is never fetched again, `missing` / `lang_mismatch` after 7 days, `error` on the next sync (a removed or private video after 7 days). Rate limits and network failures give a video no strike; after 3 in a row the platform waits for the next sync. Blocked subtitles never hold back metadata.
- **Warnings:** `item_issues[]` (`video_id`, `title`, `platform`, `reason_code`, `user_message`) in the yellow box. Temporary site or network failures are not blamed on the video. A red banner means a whole playlist could not be read.
