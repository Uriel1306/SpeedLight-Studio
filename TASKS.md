# TASKS.md — remaining work (M0-M3 done in `backend/`)

Legend: `[x]` done and Critic-approved. Workflow: Builder -> Critic -> tests -> tick -> HANDOFF -> commit (see AGENTS.md).

## M3 cleanup
- [ ] 1. Root-cause the flaky `test_kill_mid_asr_then_resume_reuses_finished_chunks` (tier/thread drift: 1 vs 4 threads gives 140 vs 158 words) — tier pinned with `PODCASTSTUDIO_FAKE_FREE_RAM_GB`, join-duplicate check restricted to chunk joins. Add the E2E Sponsor CLI test (decisions -> offset_map SPONSOR marker -> timecodes chapter). Full suite green.

## M4 — Triple NLE export (`backend/podcast_engine/export/`)
- [ ] 2. `nle_common.py`: shared model built from `offset_map.json` (clips on the integer grid, open handles, markers with category/colour/note, percent-encoded `file:///` URIs for Hebrew Windows paths).
- [ ] 3. `xmeml_writer.py` -> `Edit_Timeline_Premiere.xml` (FCP7 xmeml; V1/A1 tracks, handles, assets, `[CAM]/[SPONSOR]/[BEAT]/[NOTE]` markers incl. `בשני הפריימים`).
- [ ] 4. `fcpxml_writer.py` -> `Edit_Timeline.fcpxml` (exact `Fraction` durations/offsets, open handles, markers).
- [ ] 5. `otio_writer.py` -> `Edit_Timeline.otio` (source clips, conformed inserts, metadata, markers) and `edl_markers.py` -> `Markers_Resolve.edl` (Resolve coloured markers `|C:ResolveColor… |M:… |D:1`).
- [ ] 6. Wire into `pipeline/export.py` (outputs + cache VERSION), golden/structural tests (validity, frame-exactness vs offset map, Hebrew URI encoding, handles, marker colours, byte-stability).

## M5 — Intelligence layer
- [ ] 7. `llm_client.py`: `LlmClient` protocol, `GeminiClient` (default, free-tier ready) + `AnthropicClient` (optional), shared `generate()` contract, 429/5xx backoff with jitter, response cache, `allow_cloud:false` -> `E_LOCAL_ONLY`; keys from keychain interface only.
- [ ] 8. `editorial_persona.yaml` extended with structured `few_shot` examples; model ids written to the example persona; Pydantic model + schema regen.
- [ ] 9. `intelligence.py`: AI Auto-Edit (call A) producing keep-list `Decisions` through structured output, validated and snapped to transcript words; `mode: auto` wired in `decide`.
- [ ] 10. Shorts Hunter (call B) + deterministic `guardrails.py` (count/duration fitting, no mid-sentence cuts, Sponsor Shield) + chapters.
- [ ] 11. `shorts_render.py` (9:16 static crop, parallel workers by tier) + outputs.
- [ ] 12. E2E tests with recorded/mocked responses per provider (same golden), `E_LOCAL_ONLY` test, token/cost report script.

## M6 — Tauri v2 shell (`frontend/src-tauri/`)
- [ ] 13. Scaffold Tauri v2 + Rust workspace, `commands.rs`, IPC bridge to the NDJSON protocol.
- [ ] 14. `sidecar.rs`: spawn engine, Windows Job Object (kill-on-close), relay, hello timeout, heartbeat, restart/crash card.
- [ ] 15. `secrets.rs` (keyring: Gemini + Anthropic entries), `power.rs` (keep-awake), `watcher.rs` (file watcher).
- [ ] 16. Rust tests (`cargo test`, `clippy`), grep test that keys never reach logs/env/`.studio/`.

## M7 — React RTL UI (`frontend/`)
- [ ] 17. Vite + React + TypeScript + Tailwind scaffold, RTL Hebrew i18n, IPC client + typed schemas from `backend/schemas`.
- [ ] 18. Project Hub + `ReadOnlyFileViewer`.
- [ ] 19. Setup screen + Live Processing screen (progress, ETA, tier warnings, errors).
- [ ] 20. Editorial Review screen + 480p review player (alternatives, confidence colours, markers).
- [ ] 21. Settings / Persona / Assets editors (YAML validate/save through IPC).
- [ ] 22. Component + typecheck + build tests; test that every engine error code has Hebrew text.

## M8 — Packaging
- [ ] 23. `bundle_sidecar.py` (PyInstaller onedir), `fetch_ffmpeg.py` (LGPL FFmpeg kept separate), first-run model download (resumable, sha256).
- [ ] 24. Installer config, size check <= 450 MB, release checklist, clean-machine verification script, final full integration run.
