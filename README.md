# 🎙️ PodcastStudio AI

**Local-first desktop video podcast editor for Hebrew creators — turning a 2-hour raw recording into a broadcast-ready master, social Shorts, RTL captions, and non-destructive NLE timelines in minutes.**

---

## 🎯 Why this exists

Editing a 2-hour Hebrew video podcast manually is slow, repetitive, and fragile. Rough-cut reports from content editors arrive with clock drift, phonetic elongations (`״כעעןןןן״`), glued ASR words (`״ההסתדרותקליי״`), sponsor boundaries, and multi-camera framing notes — while raw camera files often ship in variable frame rates (VFR) on Windows machines with Hebrew user paths (`C:\Users\...`).

**PodcastStudio AI** solves this offline on your local machine without uploading heavy raw video to the cloud:
1. **Ingests & normalizes media** (CFR verification/conforming, 48kHz PCM audio extraction, 10ms energy envelope, and sampled Room Tone),
2. **Transcribes Hebrew locally** via `ivrit-ai` (`faster-whisper` in an isolated zero-PyTorch child process with chunk-level resume),
3. **Executes content editor rough-cut reports** (or runs **AI Auto-Edit & Shorts Hunter** using a Sliding-Window Map-Reduce LLM pipeline with deterministic `guardrails`),
4. **Renders a frame-exact master & 9:16 Shorts** (`smartcut` + continuous 48kHz PCM audio with equal-power crossfades and J-cuts),
5. **Exports synchronized Hebrew captions, metrics, rationales, and open timelines** for **Premiere Pro** and **DaVinci Resolve**.

---

## 🧭 How it works

| Step | Stage | Reads | Writes |
| :--- | :--- | :--- | :--- |
| **1. Ingest** | `ingest` | `input/Raw_Episode_Video.mp4` (+ optional `.wav`) | `.studio/cache/audio_48k.wav`, `audio_16k.wav`, `envelope_10ms.npy`, `roomtone.wav`, `video_cfr.mp4` (if VFR) |
| **2. Transcribe** | `transcribe` | `audio_16k.wav`, `envelope_10ms.npy` | `.studio/transcript.json` (chunk-cached & resumable) |
| **3. Decide** | `decide` | `transcript.json` + `Rough_Cut_Report` (or `editorial_persona.yaml` + LLM) | `.studio/decisions.json` (canonical `KeepIntervals`, Shorts, chapters, patches) |
| **4. Review** | `review` | `decisions.json`, `transcript.json` | `.studio/review.json` (auto-approved in CLI; human-in-the-loop in UI) |
| **5. Optimize** | `optimize` | `decisions.json`, `assets_map.yaml` | `.studio/offset_map.json` (exact `Fraction` / integer frame grid) |
| **6. Export** | `export` | `offset_map.json`, source & conformed assets | `output/Full_Podcast_Clean.mp4`, `.srt`, `.txt`, `timecodes_report.txt`, `Shorts/`, `Shorts_Rationale.md`, and 4 NLE timelines |

> **Note:** Every stage writes a deterministic `cache_key`. Re-running after tweaking a rough-cut report or Shorts settings skips `ingest` and `transcribe` in 0 seconds and completes in **1–4 minutes**.

---

## 👁️ Inside the engine (`backend/podcast_engine/`)

| Module | Responsibility |
| :--- | :--- |
| `core/timebase.py`, `core/offsets.py` | Exact `fractions.Fraction` math, integer frame-grid quantization, and sample mapping (`≤ 0.5` sample drift over 2+ hours). |
| `core/atomic.py`, `core/paths.py`, `core/procs.py` | Crash-safe atomic writes (`temp -> flush -> fsync -> os.replace` + `.bak`), stale-lock takeover, 8.3 short paths for Hebrew Windows profiles, 5s input settle checks, and child process-tree cancellation. |
| `core/hardware.py` | Dynamic 3-tier RAM adaptation (`Tier 1 < 2.5 GB`, `Tier 2 2.5–10 GB`, `Tier 3 >= 10 GB` free) re-evaluated at stage boundaries, plus preflight checks. |
| `ipc/channel.py`, `ipc/handlers.py` | Isolated NDJSON IPC over a duplicated private `proto_fd` (stdout redirected to stderr so native C++ logs never corrupt protocol frames), `ensure_ascii=True`, and heartbeat. |
| `pipeline/ingest.py` | Extracts 48kHz/16kHz PCM, computes the 10ms RMS envelope, samples Room Tone, and conforms VFR sources onto an NTSC/integer CFR grid (`video_cfr.mp4`) without touching originals. |
| `pipeline/transcribe.py`, `asr_worker.py` | Splits audio at the quietest 300ms energy valley within ±15s, feeds `numpy.float32` (never PyAV) to `faster-whisper` in a short-lived child process, and resumes finished chunks on interruption. |
| `pipeline/rough_cut/` | Lexes and normalizes Hebrew reports (`MM:SS` & `HH:MM:SS`, phonetic elongations, glued words, `בשני הפריימים` notes, `audio_patch` cough muting, sponsor blocks) with clock-drift compensation. |
| `intelligence/llm_client.py` | Multi-provider client (`google-genai` default + `anthropic` optional), live `list_models` discovery, real structured-output `test_model` smoke verification, 429/5xx backoff, and hard `E_LOCAL_ONLY` enforcement when `allow_cloud: false`. |
| `intelligence/auto_edit.py`, `guardrails.py` | Sliding-Window Map-Reduce ($K = 18\text{ min}$ window, $K/2 = 9\text{ min}$ stride) with center-weighted overlap reconciliation, IoU Short deduplication, deterministic count/duration bounds, Sponsor Shield, and `Shorts_Rationale.md`. |
| `export/master_render.py`, `assets_conform.py` | Cuts video in-process via `smartcut` (with automatic re-encode fallback), pre-conforms and RMS-matches external assets, renders continuous 48kHz PCM audio with 25ms equal-power crossfades, J-cuts, and Room Tone patches. |
| `export/xmeml_writer.py`, `fcpxml_writer.py`, `otio_writer.py`, `edl_markers.py`, `captions_writer.py` | Generates Premiere FCP7 XML, DaVinci Resolve FCPXML, OpenTimelineIO `.otio`, Resolve colored markers `.edl`, UTF-8 BOM + RLM `.srt`, and isolated-timestamp `.txt`. |

---

## 🎛️ Two operating modes

| Mode | When to use | Cloud / API required? |
| :--- | :--- | :--- |
| **Rough-Cut Report Executor** (`--mode rough_cut`) | You have a content editor's report (`.txt` / `.docx`) with keep/cut timestamps, quotes, intro/beat inserts, cough patches, and framing notes. | ❌ **No** — runs 100% offline. |
| **AI Auto-Edit & Shorts Hunter** (`--mode auto`) | You want automated silence/retake/tangent cleanup, YouTube chapters, and viral Shorts ranked against your `editorial_persona.yaml` (`few_shot` examples). | ✅ **Yes** (Gemini or Anthropic API key; blocked automatically if `allow_cloud: false`). |

---

## 🚀 Quick start

### Prerequisites
- **Python 3.11+** (with `FFmpeg` and `FFprobe` on `PATH`)
- **Node.js 20+** (for the React RTL desktop UI)
- **Rust + Microsoft C++ Build Tools** (for building the Tauri v2 Windows desktop shell)
- **Optional:** Google Gemini API key (free tier supported) or Anthropic API key for `AI Auto-Edit` & `Shorts Hunter`

### Install

```powershell
# 1. Backend Python environment
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Frontend UI dependencies
cd ..\frontend
npm install