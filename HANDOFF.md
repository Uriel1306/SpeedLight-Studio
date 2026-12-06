# HANDOFF.md

## State (2026-12-06)
- `backend/` M0-M3 built. Full suite: 186 passed + 1 flaky at last full run (187 tests). Fix for the flaky test applied (tier pinned; verified alone); full-suite confirmation pending.
- M3 delivered: report parser/matcher with `audio_patch`, asset conform cache (`export/assets_conform.py`), stream-copy join with frame-count check, room-tone fill, audio patches, VFR grid snap fix, PRD output names, EDL + YouTube chapters in `timecodes_report.txt`.
- Next: **Task 1** in `TASKS.md` (sponsor E2E test), then M4.

## Manual verification items (not blocking autonomous work)
- SRT in VLC + Windows player: `backend/scripts/make_player_check.py`, `docs/PLAYER_CHECK.md`.
- Import `Edit_Timeline_Premiere.xml` into Premiere Pro; `.fcpxml` / `.otio` + `Markers_Resolve.edl` into DaVinci Resolve (cuts, handles, inserts, coloured markers). Screenshots to `docs/`.
- Real Episode 81 transcript golden (28 keeps, 2 inserts, 5 markers, 2 sponsor blocks, >= 95 % green/yellow).
- Real Gemini / Anthropic keys, token/cost measurement; Process Explorer check of Job Object; 30-min no-sleep check; clean Windows VM install.
