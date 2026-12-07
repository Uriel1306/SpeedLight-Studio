# Release checklist (M8)

Automated (build machine):
1. `cd backend && uv run python scripts/gen_schemas.py --check` and the full `pytest` run are green.
2. `cd frontend && npm run build && npx tsc --noEmit && npx vitest run`.
3. `python scripts/fetch_ffmpeg.py --url <pinned zip> --sha256 <pinned> --variant lgpl` (default; own folder, licence texts, BUILD_INFO.json).
4. `python scripts/make_model_manifest.py <model dir> --name ... --revision ... --base-url ...` (once per model revision).
5. `python scripts/bundle_sidecar.py` (PyInstaller onedir, no models, no ffmpeg inside).
6. `cd frontend && npx tauri build` (NSIS, per-user, Hebrew + English).
7. `python scripts/verify_release.py --installer <setup.exe> --smoke` must print only `[PASS]` (installer <= 450 MB).

Human-only (clean Windows VM with a Hebrew user name):
- Install, first run: the model downloads (pause the network mid-download; it must resume), then Episode 81 end to end.
- LGPL FFmpeg is the locked decision (no `--enable-gpl`). It has no libx264: `core/encoders.py` falls back to libopenh264 / hardware / h264_mf (bitrate mode). Verify on the real LGPL build: encoder chosen, quality, frame counts of master + previews.
- No paid code signing for beta (`tauri.conf.json` must carry no signing config; a test enforces it). Windows SmartScreen: click "More info" then "Run anyway".
