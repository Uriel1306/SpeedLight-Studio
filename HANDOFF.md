# HANDOFF.md

## State (2026-12-06)
- `backend/` M0-M3 built. Full suite: 186 passed + 1 flaky at last full run (187 tests). Fix for the flaky test applied (tier pinned; verified alone); full-suite confirmation pending.
- M3 delivered: report parser/matcher with `audio_patch`, asset conform cache (`export/assets_conform.py`), stream-copy join with frame-count check, room-tone fill, audio patches, VFR grid snap fix, PRD output names, EDL + YouTube chapters in `timecodes_report.txt`.
- Task 1 and M4 (Tasks 1-6) done and Critic-approved. Clean full suite: 204 passed. Two tests (`test_cancel_during_asr...`, `test_rough_cut_end_to_end`) failed once in a full run that overlapped other CPU work and passed alone and in the next clean full run: treat as load-sensitive; re-run before suspecting code.
- Next: **M5** (Task 7+).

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

## Where the autonomous run stopped (usage limit)
- Committed: Task 1 + M4 (commit `1024490`). Clean full suite before that commit: 204 passed; unit suite after the last small fixes: 160 passed.
- Uncommitted M5 groundwork in `backend/podcast_engine/intelligence/`: `guardrails.py` (+ `tests/unit/test_guardrails.py`, 4 passing), `llm_client.py` and `auto_edit.py` (written, importable, NOT yet tested or Critic-reviewed). New catalog codes `E_INVALID_ARGUMENT`, `W_SHORTS_UNDER_MIN`, `W_LLM_UNKNOWN_ID`, `W_AUTO_LOCAL_ONLY` are in `core/errors.py`.
- Next for M5: structured `few_shot` model in `models/persona.py` (+ example persona, schema regen); `JobContext.keys` / `llm_factory` in `pipeline/jobs.py`; `mode: auto` in `decide.run_decide` (local-only path uses deterministic cleanup); per-short render + `Shorts/Short_NN.mp4/.srt` in export; LlmClient tests with a fake provider (retry/backoff, `E_LOCAL_ONLY` with sockets blocked); E2E with mocked LLM; then Critic.
- Environment blockers: the Rust toolchain (`cargo`) is NOT installed (M6 needs a one-time rustup + MSVC build tools install, which needs your approval); Node 24 is available (M7); PyInstaller is not installed in the backend venv (M8).
