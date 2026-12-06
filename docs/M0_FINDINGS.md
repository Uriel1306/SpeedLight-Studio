# Milestone 0 — Risk-spike findings (Windows, this laptop)

**Date:** 2026-12-06. **Post-M0 reconciliation:** §7 lists what ARCHITECTURE.md v1.0 changed because of these findings (memory tiers, LLM providers, beat handling).

**Machine:** Intel i5-8400 (6C/6T, AVX2), 7.8 GB RAM, no CUDA GPU, Windows 10 Pro 19045, ANSI code page 1255, user profile `C:\Users\עוזר`.

- **Memory:** 0.0–0.6 GB RAM was free during every test (Chrome, WizTree and the Claude app open).
- **Disk:** C: had 2–13 GB free during the session; G: is FAT32.

| Spike | Result |
|---|---|
| (a) Hebrew user paths | ✅ **GO** |
| (b) ivrit turbo CT2 | accuracy ✅ · compute-type selection ✅ · speed ❌ **not yet a fair measurement** (memory-starved, see §2) |
| (c) Rough-cut parser on the **real Episode 81 report** | ✅ **GO**. Parser rewritten for the editor's real format. Real-ASR anchors are correct. |
| (d) smartcut frame accuracy | ✅ **GO** on the sample (an easy source: Baseline H.264, no B-frames, 1 s GOP). Camera-original footage is still pending. |
| (e) NLE import in Premiere/Resolve, `count_tokens` | ⏳ not started. Moved into M4 and M5 exit criteria. |

**Code layout.** Code moved from `engine/` to **`backend/`**:

- **Carry-forward code:** `backend/podcast_engine/core/hardware.py` and `backend/podcast_engine/pipeline/rough_cut/{hebrew_norm,lexer,snapper,executor}.py`.
- **Spike harnesses:** `backend/spikes/`.
- **Tests:** `backend/tests/{unit,golden}`, **27 passing**. These are the 23 earlier tests plus 4 Episode 81 goldens; the brief said 21 earlier tests, but the true count was 23.

**Sample media.** `training/WhatsApp Video 2026-12-06 at 17.51.51.mp4` turned out to be an **excerpt of Episode 81 itself**. Its first words are the report's first in-quote, ״יש לי את הכוס הכחולה״ (report 08:35). The clip appears to be the **edited/published** cut, because the show intro is already inside it at 0:56–1:09. It was recompressed by WhatsApp to 624×352.

---

## 1. Hebrew user-path handling (M0-a) — ✅ GO

`spikes/path_probe.py` runs each operation against a Hebrew path (inside a venv that itself lives under `C:\Users\עוזר\Documents\שב יא\…`) and an ASCII path (`C:\ProgramData\PodcastStudioDev\…`).

| Probe | Hebrew path | ASCII path |
|---|---|---|
| soundfile: info, seek + 500 ms windowed read, write | ✅ | ✅ |
| ffprobe CLI (argument list, no shell) | ✅ | ✅ |
| ffmpeg transcode (Hebrew input + output names) | ✅ | ✅ |
| ffmpeg concat demuxer with a UTF-8 list file holding Hebrew paths | ✅ | ✅ |
| PyAV decode | ✅ | ✅ |
| onnxruntime Silero VAD (model file inside the Hebrew-path venv) | ✅ | ✅ |
| **CTranslate2 model load from a Hebrew directory** + transcription | ✅ | ✅ |
| ivrit model loaded from the default HF cache `C:\Users\עוזר\.cache\huggingface` | ✅ | — |
| `GetShortPathNameW` | ✅ returns an ASCII 8.3 path (8.3 names enabled on C:) | ✅ |
| smartcut cut + barcode readback in `…\spikes\out\בדיקת חיתוך\` (new) | ✅ | — |
| ASR on the sample video opened from `…\שב יא\…\training\` via ffmpeg (new) | ✅ | — |

**Conclusion.** No native loader needs the short-path or ASCII fallback on this machine. That is why ARCHITECTURE §7.1 keeps models in `%LOCALAPPDATA%` and uses the ASCII directory as a fallback only. This contradicts PRD v3 §2 #2.

| # | Finding | Severity | Resolution |
|---|---|---|---|
| F1 | `uv python install` fails under `C:\Users\עוזר\AppData\Roaming\uv\python` | dev tooling | `UV_PYTHON_INSTALL_DIR=C:/ProgramData/PodcastStudioDev/python`. End users never run uv. |
| F2 | The network intercepts TLS (`invalid peer certificate: UnknownIssuer`) | **product** | `UV_SYSTEM_CERTS=1` for dev. **The engine calls `truststore.inject_into_ssl()` at startup.** truststore is now a dependency. |
| F3 | faster-whisper 1.2.1's file decoder calls `av.open(..., metadata_errors=…)`, which PyAV ≥ 15 removed → `TypeError` | **product** | Superseded by F6: faster-whisper never decodes files. It gets a numpy array decoded by ffmpeg. |
| F4 | Python's piped stdout is **cp1255** here | **product** | Private protocol fd + `ensure_ascii=True` + `PYTHONUTF8=1` (ARCHITECTURE §4). |
| F5 | No torch anywhere. The venv is 314 MB with smartcut and PyAV 16. | ✅ | Zero-PyTorch holds. |
| **F6** | **Dependency conflict:** smartcut (every version) pins `av==15.0` or `av==16.0.1` exactly. faster-whisper's decoder needs PyAV < 15 (F3). | **product** | ffmpeg decodes to 16 kHz float32 → `model.transcribe(numpy_array)`. Verified on the real clip (§2). Now pinned: `smartcut==1.7` → `av==16.0.1`, `faster-whisper>=1.2,<1.3`. |
| **F7** | **Licensing:** the PyAV 16 Windows wheel bundles `libx264` and `libx265` (GPL), alongside `libopenh264`, `h264_nvenc` and `h264_mf` | **product (commercial build only)** | The internal tool is fine. An LGPL distribution also needs a custom PyAV build and a non-GPL boundary encoder for smartcut (ARCHITECTURE §7.5, M8). |

## 2. ivrit-ai turbo CT2 — compute type and speed (M0-b)

**Compute type: ✅ GO.**

- `get_supported_compute_types("cpu")` = `float32, int16, int8, int8_float32`. There is no `int8_float16`, so `select_compute_type("cpu")` picks **`int8`** explicitly.
- Model: `ivrit-ai/whisper-large-v3-turbo-ct2` @ `72ad623a`, 1.54 GB.

**Benchmarks (beam 1, VAD on, `condition_on_previous_text=False`):**

| Audio | Length | Load | ASR time | **RTF** | Peak RSS | Min free RAM | Page faults | Quality |
|---|---|---|---|---|---|---|---|---|
| Synthetic TTS, hotwords | 2:05 | 22.1 s | 135.8 s | **1.09** | 1.15 GB | 0.00 GB | 16 M | CER 3.6 %, onset error median 133 ms |
| Synthetic TTS ×5, hotwords | 10:14 | 23.8 s | 699.2 s | **1.14** | 1.42 GB | 0.01 GB | 74 M | CER 3.9 %, onset error p90 313 ms |
| **Real Episode 81 excerpt** (WhatsApp AAC 44.1 kHz stereo → ffmpeg → 16 kHz numpy), no hotwords | 8:53 | 52.8 s | 902.5 s | **1.69** | 1.16 GB | **0.01 GB** | **91 M** | 1,244 words, mean word prob 0.94 (no ground truth, so no CER) |

**Reading the numbers:**

- **Accuracy and timing are usable on real Episode 81 speech.**
  - The first three report anchors land on the right words (§3).
  - Word times put "על זה" at 55.5 s and the intro immediately after, consistent with the report's 09:30 exit.
  - Conversational Hebrew, overlapping speech and slang transcribe readably.
  - Two errors are visible: the opening song lyric is partly mis-heard, and the show credit line has wrong names. Persona hotwords (host names, sponsor brands) are the fix; they were not passed in this run.
- **Speed: still not a fair measurement, and it got worse.** RTF 1.69 at 0.01 GB free RAM and 91 M page faults means the machine was swapping the 1.5 GB model for the entire run.
  - As measured, a 2 h episode would take **~3.4 h**, against the PRD's **10–25 min**.
  - The PRD target cannot be confirmed or refuted until a run has ≥ 2.5 GB free RAM.
  - What it does show is that the preflight `W_LOW_RAM` warning and chunked resume (ARCHITECTURE §7.2, §7.4) are essential on 8 GB laptops, not nice-to-haves.
- **RAM budget:** peak engine RSS is 1.16–1.42 GB during ASR, which fits the design of an ASR child process that exits when done.

**The fair re-run still needs you** (command in §6). If RTF is still > 0.4 with free RAM, the options in order are:

1. overnight or background transcription with chunked resume (already designed);
2. a smaller ivrit model, measured for CER;
3. opt-in remote GPU transcription (a product decision, because it conflicts with local-only).

## 3. Rough-cut parser on the real Episode 81 report (M0-c) — ✅ GO after a rewrite

The PRD's Appendix A report, verbatim, is stored as the golden fixture `backend/tests/golden/fixtures/ep81_report.txt`.

### 3.1 What the first dry-run found

The lexer had been written from the PRD's earlier one-line examples. **The real report uses a different format:** paired lines, `להיכנס 08:35 ״Q״` (enter) followed by `לצאת 09:30 אחרי ״Q״` (exit). Run as-is it would have produced 56 unpaired half-commands.

| # | Real-report pattern | Problem | Fix (in `lexer.py` / `executor.py`) |
|---|---|---|---|
| R1 | `להיכנס … ״Q״` / `לצאת … אחרי ״Q״` on consecutive lines | no pairing | Stateful pairing → **one keep per pair**. An unpaired enter or exit is kept and tagged `unpaired` (shown in Review). |
| R2 | `להיכנס 01:12:18 ״וואו איזה כבד את רוצה לצאת לחסות?״` | keywords were matched inside quotes, so "לצאת" and "חסות" in the quote would make an exit plus a sponsor | **Keywords are matched outside quotes only** (golden-tested). |
| R3 | `״זה יותר העניין שאת… עומדת במשימה״` | the ellipsis elides the middle | in-anchor = text before `…`, out-anchor = text after it |
| R4 | Bare lines `פתיח` and `עינת בשני הפריימים סומכת עלייך` (no time, no quote) | became `at_start` insert / plain note | Position `between`: the insert goes **after the previous keep**, the marker goes at the **start of the next keep** (CAM). |
| R5 | `לצאת לביט מעוניין 01:44:00 עד 01:44:24` | exit plus asset plus range on one line | The keep is closed at 01:44:00 **by time only** (snapped after drift → yellow). The beat insert follows, with `slot=(6240, 6264)`. |
| R6 | Sponsor blocks are never declared, only implied by quotes (״בחסות סוסוסוסופר פארם״, ״אז יש לנו חסות חדשה״ … ״תודה להסתדרות״) | no sponsor detection in keep-lists | Persona sponsor terms (matched with `collapse` on both sides) tag keeps. Tagged keeps ≤ 300 s apart in the source merge into one protected block. |
| R7 | `״כעעןןןן״+צחוק עינת` | laughter after the exit quote | `laughter` tag on the keep. The optimizer must extend the out-point through the laughter (M2/M3: energy envelope). |

### 3.2 Result (`spikes/dry_run_ep81.py`, golden `tests/golden/test_ep81_report.py`)

| | Parsed | Expected from the report |
|---|---|---|
| Keep pairs | **28** (0 unpaired) | 28 enter/exit pairs |
| Asset inserts | **2**: intro after keep 1 (09:30), meunyan_beat after 01:44:00 with slot 01:44:00–01:44:24 | פתיח, ביט מעוניין |
| Director markers | **5** CAM, each at the next keep's start | 5 "בשני הפריימים" lines |
| Sponsor blocks | **32:40–33:25** and **01:20:46–01:27:07** | exactly the PRD's two sponsor segments |
| Timestamp formats | MM:SS → HH:MM:SS switch at `01:10:14` handled; all 28 keeps time-ordered | — |
| Header lines | 2 notes ("למי אכפת פרק 81", "עריכה מהראף") | — |

**Execution against a mock transcript.** No 2-hour Episode 81 transcript exists yet, so the mock is built from the report's own quotes, written in spoken form, placed with +4.3 s clock drift and two false-start retakes:

- drift estimated at +4.08 s from 44 samples;
- 55 anchors: 49 🟢 / 6 🟡 / 0 🔴;
- worst boundary error 0.48 s;
- all 28 KeepIntervals, both inserts and all 5 markers resolved.

The six yellows are the right calls:

- the low-information quotes "על זה" and "כעעןןןן";
- the retake ambiguities;
- the time-only beat exit.

**Real ASR check.** The ivrit words from the Episode 81 excerpt were placed at report 08:34 (golden `test_ep81_real_asr_excerpt`):

| Anchor | Editor's quote | Lands on (clip time) | Confidence |
|---|---|---|---|
| L5 in | ״יש לי את הכוס הכחולה״ | "יש" 0.0 s | 🟢 (score 100, margin 47) |
| L5 out | אחרי ״על זה״ | "זה." 55.5 s, the second "על זה", right before the intro | 🟡 (two "על זה" 1 s apart, margin 0, so the human confirms) |
| L8 in | ״בדיוק על הגישה״ | "על" 69.7 s ("למי אכפת? **על הגישה** המסריחה") | 🟡 after fix S5 (was 🔴, score 68) |

| # | Finding | Fix |
|---|---|---|
| S1–S4 | (synthetic run, earlier) order-insensitive scoring, digits vs. number words, ASR word splits, duplicate order notes | fixed with regression tests (unchanged) |
| **S5** | Real speech: the editor wrote "**בדיוק** על הגישה" but ASR has only "על הגישה" (word not heard, or never said). The anchor was in the right place but red. | For quotes of ≥ 3 words, also score the quote **minus its first or last word**, with a −14 penalty. A perfect partial match gives 86, which is yellow and never green. Synthetic regression unchanged: 13/13 correct, 0 wrong-but-green. |

**Still not proven:** ~150 anchors over the full 2-hour raw recording. This needs the raw Episode 81 file. The excerpt is the published cut, which already contains the edits.

## 4. Real media: probe and smartcut (M0-d)

**ffprobe of the sample:**

| | |
|---|---|
| Container | MP4 (`mp42`), 8:53 |
| Video | H.264 **Baseline**, 624×352, yuv420p, bt709, **50/1 fps** |
| Frame timing | **verified CFR**: 26,650 frames, every pts delta = 12 ticks @ 1/600 s |
| GOP | keyframe every 50 frames (1 s), 533 keyframes, no B-frames |
| Audio | AAC-LC 44.1 kHz stereo, 63 kb/s |

**Two ingest consequences:**

- the audio is **44.1 kHz**, so ingest must resample to 48 kHz for render and 16 kHz for ASR;
- the episode rate is **50 fps**, so the timebase must not assume 25/29.97.

**smartcut frame-accuracy check (`spikes/smartcut_verify.py`).** The method is exact; nothing is judged by eye:

1. Every source frame is stamped with its own frame number as a 16-bit barcode, with the same GOP structure as the source.
2. The stamped file is cut with `smartcut --frames`.
3. The barcode of every output frame is read back.

The barcode stamping and readback were self-verified on all 26,650 frames before the cut.

| Ranges kept (half-open frames) | Boundary type |
|---|---|
| 1237–3011 | mid-GOP in and out |
| 6000–9876 | exactly on a keyframe → mid-GOP |
| 15001–15499 | 1 frame after a keyframe → 1 frame before a keyframe |
| 20049–20051 | 2-frame segment straddling a keyframe |
| 24999–end | 1 frame before a keyframe → end |

| Result | |
|---|---|
| Frames | **7,801 / 7,801, frame-exact, 0 mismatches** |
| Packets stream-copied (bit-identical) | 7,497 (96 %); 304 re-encoded around the 9 cut points |
| Cut time | **2.8 s** for 2:36 of output (stamping took 159 s; that is test overhead only) |
| A/V duration | video 156.020 s, AAC audio 156.008 s (12 ms, one AAC frame). Irrelevant by design: audio is rendered separately as PCM. |
| Output path | Hebrew directory ✅ |

| # | Finding | Resolution |
|---|---|---|
| C1 | smartcut 1.7 CLI bug: an explicit last-frame index overflows (`IndexError`), because it adds 1 to inclusive end frames | Use `-1` for the last frame. The engine calls the library API with exact `Fraction` times, not the CLI. |
| C2 | The sample is the easiest case: Baseline, no B-frames, 1 s GOP, low resolution | **Still to verify:** camera-original 1080p/4K H.264 High or HEVC with B-frames and long GOPs. Add it as an M2 exit item when the raw Episode 81 file is available. |

## 5. Decisions to carry into M1

1. **ASR input is numpy from ffmpeg** (F6). Pins: `smartcut==1.7` (→ `av==16.0.1`), `faster-whisper>=1.2,<1.3`, and a CI smoke test that imports and transcribes a 1 s array.
2. **`truststore.inject_into_ssl()`** at engine startup (F2).
3. **NDJSON** on a private fd with `ensure_ascii` and `PYTHONUTF8=1` (F4).
4. **8 GB laptops** are routinely at ~0 GB free RAM. This is now formalized as **Tier 1** of the `MemoryTier` scheme (ARCHITECTURE §7.4): preflight warns (`W_LOW_RAM` + "close browsers" hint), ASR runs in a child process, and transcription resumes per 10-min chunk. Machines with ≥ 10 GB free get 25-min chunks, all cores and a warm worker.
5. **Disk:** C: and G: are both nearly full, and G: is FAT32 (no files > 4 GB). Episode 81's Workspace Root needs a volume with ≥ 2× the source size free.
6. **Rough-cut format:** the paired enter/exit format is the primary one, because it is the real editor's style. Keyword matching outside quotes is a hard rule.
7. **Ingest:** resample any source rate (44.1 kHz seen); the timebase supports 50 fps.

## 6. Still open in M0 (needs you)

1. **The raw Episode 81 recording**, a 2-hour camera/recorder original, on a volume with space. It is needed for:
   - the full-length snapping check (~55 real anchors against a real 2-hour transcript, judged by the editor);
   - smartcut on camera-original codecs (C2);
   - the M3 golden.
2. **A fair speed run** with ≥ 2.5 GB free RAM. Close Chrome, WizTree and other heavy apps, then:

```powershell
cd "C:\Users\עוזר\Documents\שב יא\fun\SpeedLightStudio\backend"; .venv\Scripts\python.exe spikes\bench_asr.py --audio "..\training\WhatsApp Video 2026-12-06 at 17.51.51.mp4" --beam 1 --threads 6 --hotwords "עינת, אלי, למי אכפת, סופר-פארם, ההסתדרות, מעוניין" --out spikes\out\bench_training_clean.json
```

3. **Report interpretation (resolved in ARCHITECTURE §10):** director notes attach to the start of the **next** keep as `CAM` markers (R4); the beat line (R5) is configurable per asset with `mode: insert_external | source_segment`, default `insert_external`. The editor still needs to confirm which one Episode 81 means.

## 7. Reconciliation (post-M0)

| M0 finding | Resulting change in ARCHITECTURE.md v1.0 |
|---|---|
| RTF 1.1–1.7 at ~0 GB free RAM; engine RSS 1.2–1.4 GB | `MemoryTier` (Low / Standard / High): threads, chunk length, PCM block size, Shorts parallelism, warm worker. The ASR worker stays a separate process in every tier. |
| F6 (smartcut pins av 16, faster-whisper decoder needs < 15) | numpy-input rule plus a CI smoke test (M1 exit criterion). |
| R5 beat line is ambiguous | `assets_map.yaml` `mode: insert_external \| source_segment`; `BEAT` marker for the second; `slot_report` stored as exact `"num/den"` seconds. |
| R4 director notes | Attach to the start of the following keep as `CAM` markers (locked). |
| Real chunk boundaries must not split words | Boundaries snap to the quietest 300 ms valley (±15 s) of the 10 ms envelope that ingest already computes; no second VAD pass. |
| smartcut runs in process, not as a child process | Design rule 5 and the topology diagram now say so. |
| LLM | Not a spike result: a product decision. Gemini default (Free tier ready), Anthropic optional, per-project `allow_cloud` in `project.json`. |
