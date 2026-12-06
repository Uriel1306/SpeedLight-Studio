Software Product Requirements & Architecture Specification (PRD): PodcastStudio AI
Version: 3.0 (Verified Post-Audit Engineering Baseline)
Status: Milestone 0 complete (see M0_FINDINGS.md). Reconciled with docs/ARCHITECTURE.md v1.0 ("Approved v1.0 for M1"); where the two differ, ARCHITECTURE.md decides how it is built and this document decides what the product does.
1. Executive Summary, Vision & Locked Core Product Decisions
PodcastStudio AI is a standalone, local-first desktop application for Windows and macOS built on Tauri v2 + React (Hebrew RTL) + Python Sidecar. It runs completely offline on heavy raw media files without a browser, without uploading raw video to the cloud, and without requiring any developer tools or external runtimes on the user's machine. Designed for Hebrew video podcast creators and professional video editors, it transforms a ~2-hour raw podcast recording into a complete broadcast- and social-ready deliverables package within minutes:


* 1. Edited Master Episode (Full_Podcast_Clean.mp4): Cleaned of dead air, stumbles, and retakes—or cut precisely according to a content editor's rough-cut report—with automated injection of recurring intros and audio/video beats.
* 2. Synchronized Subtitles & Clean Transcript (Full_Podcast_Clean.srt & Full_Podcast_Transcript.txt): Re-mapped onto the final edited master timeline with Unicode RTL directional control markers (RLM), speaker-separated paragraphs, and isolated [HH:MM:SS] timestamps.
* 3. Open Non-Destructive NLE Interchange Bundle: Triple-format timeline export consisting of Edit_Timeline_Premiere.xml (FCP7 xmeml for Adobe Premiere Pro), Edit_Timeline.fcpxml (for DaVinci Resolve / Final Cut Pro), and Edit_Timeline.otio + Markers_Resolve.edl (preserving native colored markers and open source handles in DaVinci Resolve).
* 4. Viral Social Clips (Shorts/Short_NN.mp4 + .srt): High-engagement short clips constrained by user-configurable count bounds (min_count–max_count) and duration bounds (min_duration_sec–max_duration_sec).
* 5. Control & Chapters Report (timecodes_report.txt): Full Edit Decision List (EDL) mapping source-to-master timestamps alongside ready-to-paste YouTube Chapters.
Two Complementary Operating Modes
* AI Auto-Edit & Shorts Hunter: Automated removal of dead silences and retakes, chapter segmentation, and viral highlight discovery driven by a customizable creator profile (editorial_persona.yaml).
* Rough-Cut Report Executor: Automated translation of a content editor's rough-cut text/Word report (including phonetic quotes, intro/beat insertions, sponsor protections, and camera framing notes) into an assembled timeline in seconds.
Six Locked Architectural Decisions (Post-Audit)
* 1. v1 Shorts Format: Export in 16:9 in v1 (with speaker labels preserved in the timeline and optional static per-speaker 9:16 crop boxes configured in editorial_persona.yaml), enabling rapid framing adjustments inside the NLE without fragile active-speaker tracking overhead.
* 2. Multi-Track Ready Media Architecture: TimelineOffsetMap and ingest are modeled for multi-camera angles and separate external WAV audio recorders from day one, treating a single pre-switched video file as a 1-video + 1-audio degenerate case.
* 3. Canonical Rough-Cut Normalization: The rough-cut parser normalizes any report style (keep-lists, cut-lists, or mixed instructions) into a single canonical list of KeepIntervals before timeline assembly.
* 4. Platform Priority & Abstraction: Primary development and validation on Windows (including full resilience for Hebrew user profile paths), built over a clean runner abstraction allowing macOS (whisper.cpp with Metal) integration in v1.1.
* 5. FFmpeg Licensing Separation: Clean build-time separation between a GPL FFmpeg build (for internal/service usage) and an LGPL FFmpeg build (compiled without --enable-gpl, relying on hardware encoders such as NVENC / MediaFoundation / VideoToolbox) for closed commercial distribution.
* 6. Privacy & Local-Only / NDA Mode: All video/audio processing and speech-to-text transcription run 100% locally on disk at all times. Only compressed transcript text is sent to a cloud LLM, and only when the project allows it. The LLM provider is configurable: Google Gemini (default, `gemini-3.8-flash`, Google AI Studio Free tier ready) or Anthropic Claude (optional). Privacy note: on Google's Free tier Google may use prompts and responses to improve its products (per Google's terms), whereas paid Gemini and Anthropic API tiers do not train on them; the app warns when Gemini is used on the Free tier. A per-project `allow_cloud: false` toggle (stored in `.studio/project.json`) makes confidential/NDA episodes run strictly offline: no LLM call is ever made.
2. Verified Engineering Guardrails & Audit Findings
An adversarial engineering audit refuted several initial assumptions and established 7 mandatory guardrails ensuring stability on consumer laptops (8GB–16GB RAM):


Engineering Principle
	Audit Finding / Refuted Assumption
	Verified Post-Audit Solution
	1. True Zero-PyTorch & RAM Isolation
	Both stable-ts and mlx-whisper pull in torch as a dependency, spiking RAM to ~3GB and inflating the bundle to 3.5GB.
	Drop both libraries. Run faster-whisper (with built-in onnxruntime Silero VAD) inside an isolated child process (asr_worker.py) that exits immediately upon completion to release all memory, streaming 10-minute audio chunks.
	2. Hebrew Windows Path Resilience
	Hebrew profile paths (C:\Users\עוזר) break C++ model loaders (CTranslate2) and FFmpeg; C++ stdout prints corrupt IPC JSON.
	Store models in an ASCII-safe root (%LOCALAPPDATA%\PodcastStudio\models with fallback to C:\ProgramData\PodcastStudio\models), isolate NDJSON IPC on a dedicated file descriptor (proto_fd) with ensure_ascii=True, and percent-encode file:/// URIs in XML.
	3. Frame-Grid Math & Zero A/V Drift
	Stream-copying audio at arbitrary video cuts causes cumulative sync drift over 120 minutes; VFR breaks frame accuracy.
	Perform all math in fractions.Fraction and integer frame indices on verified CFR; cut video with smartcut (fallback: full HW re-encode) and render audio once as a continuous 48kHz PCM track derived from absolute frame indices (≤ 0.5 sample drift).
	4. Distinct Audio Engineering
	Digital silence (0.000) sounds jarring; uncalibrated external assets cause volume jumps and codec mismatches.
	Apply a 25ms Equal-Power Crossfade + frame-defined J-Cut at every video cut; reserve sampled Room Tone for AUDIO_PATCH muting (coughs/mic bumps without cutting video) and asset gap-fill; pre-conform assets via Asset Conform Cache.
	5. Token Compression & Phonetic Alignment
	Per-word IDs ([W1]) double/triple token counts; rough-cut reports contain phonetic elongations and clock drift.
	Use sentence-level utterance IDs (`[U0001|A|00:12] text…`) with inline `[W#]` word IDs only for run-on sentences over 40 words, and fuzzy Hebrew quote snapping (rapidfuzz) so the LLM and the report parser never output times.
	6. Triple NLE Interchange
	Premiere Pro does not import .fcpxml; neither FCPXML nor FCP7 XML carries portable marker colors.
	Export three timelines: Edit_Timeline_Premiere.xml (FCP7 xmeml with [CAM]/[SPONSOR]/[NOTE] tags), Edit_Timeline.fcpxml (Resolve/FCP), and Edit_Timeline.otio + Markers_Resolve.edl (native colored markers in Resolve).
	7. Synchronized Master Captions & Transcript
	Hebrew punctuation flips in .srt players; bracketed timestamps mirror in plain-text transcripts.
	Derive Full_Podcast_Clean.srt and Full_Podcast_Transcript.txt from a single TimelineOffsetMap; wrap SRT lines in RLM (‏) with UTF-8 BOM, and isolate transcript timestamps with directional isolates (⁦[HH:MM:SS]⁩).
	Dynamic Memory Management (MemoryTier)
The engine reads free RAM (psutil) when a job starts and at each stage boundary, and picks a tier (details: ARCHITECTURE.md §7.4). Tiers change speed only, never results:
* Tier 1 — Low (free RAM < 2.5 GB): non-blocking W_LOW_RAM warning, ASR threads = max(1, cores − 2), 10-minute ASR chunks streamed from disk, sequential Shorts rendering, 10 s PCM blocks.
* Tier 2 — Standard (2.5 ≤ free RAM < 10 GB): threads = max(1, cores − 1), 10-minute chunks, sequential Shorts, 10 s PCM blocks.
* Tier 3 — High-throughput / 32 GB+ (free RAM ≥ 10 GB): all cores, 25-minute chunks held in memory, 60 s PCM blocks, optional warm ASR worker reuse across back-to-back runs (always terminated before export and on cancel), parallel Shorts rendering (2–3 workers).
* In every tier the ASR model runs in an isolated child process so its memory is returned to the OS before rendering.
3. Project Management & Folder Architecture (Workspace Root & Project Hub)
The application organizes work around a persistent user-selected Workspace Root directory on a local disk or external SSD, hardened against real-world filesystem edge cases:


* Smart Volume & Drive Relocation: Writes a unique ULID marker file (.podcaststudio-workspace.json) in the Workspace Root so the app automatically locates the folder even if Windows reassigns the drive letter (e.g., D: -> E:).
* Filesystem Protections: File-settle check on input/ (verifying file size and mtime remain unchanged for 5 seconds and no sharing lock exists so half-copied 40GB videos are never ingested prematurely), graceful recovery on mid-render drive disconnects (E_STORAGE_UNAVAILABLE), FAT32 >4GB file blocking, cloud-sync folder warnings (OneDrive/Dropbox), and automatic filtering of OS junk files (._*, Thumbs.db, .DS_Store).
Standardized Project Directory Layout (<Workspace_Root>/<Project_Name>/)
<Workspace_Root>/<Project_Name>/
├── input/
│   ├── Raw_Episode_Video.mp4
│   ├── External_Audio_Recorder.wav (optional)
│   ├── Rough_Cut_Report.docx (or .txt)
│   └── inserts/ (episode-specific inserts)
├── output/
│   ├── Full_Podcast_Clean.mp4
│   ├── Full_Podcast_Clean.srt
│   ├── Full_Podcast_Transcript.txt
│   ├── Edit_Timeline_Premiere.xml
│   ├── Edit_Timeline.fcpxml
│   ├── Edit_Timeline.otio
│   ├── Markers_Resolve.edl
│   ├── timecodes_report.txt
│   └── Shorts/
│       ├── Short_01.mp4
│       ├── Short_01.srt
│       ├── Short_02.mp4
│       └── Short_02.srt
└── .studio/ (system hidden)
    ├── project.json
    ├── state.json
    ├── transcript.json
    ├── decisions.json
    ├── review.json
    ├── offset_map.json
    ├── roomtone.wav
    ├── logs/ (rotated)
    └── cache/ (scratch space)
4. Software Architecture, Desktop UI & Built-in File Viewer (Tauri v2 + React RTL)
Layer A: Desktop Shell & Rust Backend (src-tauri/)
* Why Tauri v2 Desktop App? Provides a native standalone window and desktop icon, offline access to multi-gigabyte media files, a lightweight footprint (~300–450MB packaged vs. multi-gigabyte Electron/PyTorch bundles), direct filesystem access for Workspace scanning, and isolated background sidecar orchestration.
* Isolated Sidecar Lifecycle: Launches the PyInstaller onedir Python engine alongside LGPL FFmpeg inside a Windows Job Object (KILL_ON_JOB_CLOSE) (and Unix process groups on macOS), guaranteeing zero orphaned child processes upon cancellation or crash.
* Security & Power Management: Stores the Gemini and Anthropic API keys in the OS credential store (keyring crate) and passes them to Python strictly via the initial stdin init message (never via environment variables or logs); uses keepawake to prevent laptop sleep during processing; runs a debounced notify File Watcher on input/ and output/ to refresh the UI live.
Layer B: Five Application Screens in Full Hebrew RTL (React + TypeScript + Tailwind)
* Screen 1 — Project Hub & Built-In File Viewer (הפרויקטים שלי):
   * Top Workspace Bar: Displays the connected Workspace Root path (<bdi dir="ltr">), a "Switch Folder" button, automatic drive-relocation recovery banner if disconnected, a live Hardware & RAM badge, and Settings access.
   * Project Grid & Creation: Prominent "+ New Project" button (auto-scaffolding input/, output/, and .studio/) alongside live-updating project cards displaying detected input/ files (or live copy progress), current pipeline stage (New, Transcribing 45%, Awaiting Review, Completed, Failed — Resume), ready output/ deliverables, and a one-click "Open Folder" button (Explorer/Finder). Also detects plain folders with input/ that can be adopted into projects.
   * Built-In Read-Only File Viewer / Preview Drawer (מציג קבצים מובנה): Clicking any file inside a project's input/ or output/ list opens an integrated read-only viewer panel right inside the management screen—allowing the user to inspect raw rough-cut reports (.txt/.docx), read Full_Podcast_Transcript.txt, inspect Full_Podcast_Clean.srt and timecodes_report.txt, or play a quick preview of rendered audio/video deliverables directly in-app without needing external apps or in-app file editing in v1.
* Screen 2 — Project Setup & Mode Launcher (הגדרת פרויקט):
   * Auto-populated from input/ (with audio track selector if multi-track).
   * Mode switcher between AI Auto-Edit (persona selector, dual-thumb RTL range sliders for Shorts count min–max including 0 to skip, and Shorts duration min–max seconds, output checkboxes) and Rough-Cut Executor (auto-loaded report preview or paste box, plus green/red availability indicators for assets_map.yaml assets like intro and beats).
   * Smart "Resume / Re-run with New Settings" action when transcript.json already exists, skipping transcription.
* Screen 3 — Live Processing (עיבוד חי):
   * Step-by-step progress tracker (Ingest -> Transcribe -> Decide -> Review -> Optimize -> Export), realistic calibrated ETA, live RSS memory gauge, Hebrew status log, laptop lid-open reminder, and safe Cancel button preserving checkpoints.
* Screen 4 — Editorial Review (סקירה ואישור — Human-in-the-Loop):
   * Auto Mode: Short cards showing virality score, duration badge (green if in range; amber with "Trimmed"/"Extended" badge if adjusted to sentence boundaries), editable title, -1 word / +1 word boundary nudgers, and a lightweight 480p local preview player.
   * Rough-Cut Mode: Complete cut table displaying report line, matched transcript quote, color-coded lock confidence (🟢 green, 🟡 yellow, 🔴 red), clock drift Δt, plain-Hebrew action label ("יישאר" / "יימחק"), and an alternatives dropdown for ambiguous or retake matches.
* Screen 5 — Settings & Template Editors (הגדרות):
   * Form + comment-preserving YAML editor (ruamel.yaml) for editorial_persona.yaml, asset mapping table with path validation for assets_map.yaml, OS Keychain API key manager (Gemini / Anthropic, provider selector, Free-tier data-use warning), and first-run model download manager with SHA256 verification.
Layer C: Monorepo Structure & Isolated NDJSON IPC
Repository File Hierarchy
PodcastStudioAI/
├── docs/                    PRD_v3.md · ARCHITECTURE.md (authoritative for structure) · M0_FINDINGS.md
├── backend/                 Python engine (sidecar). Owns ALL media probing, ASR, rough-cut parsing, timeline math, rendering, project state
│   ├── pyproject.toml · uv.lock
│   ├── podcast_engine/
│   │   ├── ipc/ (channel, handlers)
│   │   ├── core/ (timebase, atomic, paths, procs, hardware incl. MemoryTier, errors)
│   │   ├── models/ (Pydantic: state incl. ProjectMeta, media, transcript, edit, timeline, persona, assets, llm, ipc)
│   │   ├── workspace/ (root, projects: scan, settle check, inventory)
│   │   ├── pipeline/
│   │   │   ├── jobs.py · ingest.py · transcribe.py · asr_worker.py · align.py · cleanup.py
│   │   │   ├── llm_client.py (GeminiClient default · AnthropicClient) · intelligence.py
│   │   │   ├── rough_cut/ (lexer.py · hebrew_norm.py · snapper.py · executor.py)
│   │   │   ├── guardrails.py · optimizer.py · offsets.py
│   │   │   └── export/ (master_render, shorts_render, captions_writer, xmeml_writer, fcpxml_writer, otio_writer, edl_markers, report_writer)
│   │   └── vendor/ (empty: smartcut==1.7 is a pinned PyPI dependency)
│   ├── tests/ (unit, golden, integration) · spikes/
│   ├── profiles/ (editorial_persona.example.yaml, assets_map.example.yaml, encoders.yaml)
│   ├── schemas/ (generated JSON Schemas)
│   └── scripts/ (gen_schemas.py, fetch_ffmpeg.py, bundle_sidecar.py)
└── frontend/                Tauri v2 desktop app
    ├── package.json · tsconfig.json · vite.config.ts
    ├── src/ (React + TypeScript + Tailwind, Hebrew RTL: screens/, components/hub|setup|processing|review|settings, stores/, types/generated/)
    └── src-tauri/src/ (main.rs, sidecar.rs, secrets.rs, power.rs, watcher.rs, commands.rs)

* Isolated NDJSON IPC: The Python sidecar isolates protocol messages on a dedicated duplicated file descriptor (proto_fd) while redirecting native C++ standard output to stderr. All payload frames are encoded strictly using ensure_ascii=True JSON lines to prevent UTF-8 console corruption under Hebrew Windows system locales.
5. Phased Implementation Roadmap & Realistic Benchmarks (Milestones M0–M8)
Realistic Resource & Performance Targets
* Packaged Size: ~300–450MB installer (onedir Python + LGPL FFmpeg), plus a one-time ~0.8–1.6GB local transcription model download on first run (resumable, SHA256-verified).
* Processing Speed (120-Minute Episode): One-time transcription is a target of ~10–25 minutes on a standard laptop CPU (~2–4 minutes with an NVIDIA GPU). NOT yet confirmed: M0 measured 1.1–1.7× real time on a 6-core i5 laptop at ~0 GB free RAM, so the app calibrates a real-time factor on the first chunk and shows that ETA, never a fixed number. Once transcribed, generating new Shorts, tweaking cuts, or executing a rough-cut report completes in 1–4 minutes.
* Memory Adaptation: three RAM tiers (Low < 2.5 GB, Standard < 10 GB, High ≥ 10 GB free) tune ASR threads, chunk length (10 / 25 min), PCM block size (10 / 60 s) and Shorts parallelism; an 8 GB laptop stays crash-safe, a 32 GB workstation runs at full speed.
9-Milestone Solo Roadmap (~10–12 Weeks Total; Usable End-to-End Rough-Cut CLI by Week 5)
* Milestone 0 — Risk Spikes & Calibration (Episode 81, 3–4 days): Benchmark ivrit-ai/whisper-large-v3-turbo-ct2 (int8) speed/RAM on target Windows laptop; verify full pipeline execution from a Hebrew user path (C:\Users\עוזר); validate smartcut stability on real camera footage; verify opening xmeml, fcpxml, and otio in Premiere Pro and DaVinci Resolve; measure token compression with count_tokens.
* Milestone 1 — Engine Core & Workspace Management (Week 1): Build core/* (timebase, atomic, paths, procs), workspace/* (Workspace Root, input/ settle check, output/ inventory), ingest.py, and chunk-resumable asr_worker.py.
* Milestone 2 — Acoustic Optimization & Master Render (Week 1.5): Word-boundary alignment, deterministic silence/filler cleanup, Equal-Power Crossfades & J-Cuts, Room Tone sampling, TimelineOffsetMap, and master rendering alongside Full_Podcast_Clean.srt and Full_Podcast_Transcript.txt.
* Milestone 3 — Rough-Cut Report Executor (Week 1.5 — Milestone: Usable CLI): Flexible report parser (KeepIntervals), global Drift Estimation + monotonic Viterbi alignment with symmetric Hebrew normalization, Asset Conform Cache, and timecodes_report.txt.
* Milestone 4 — Triple NLE Export & Golden Tests (Week 1): Implement xmeml_writer.py (Premiere), fcpxml_writer.py, otio_writer.py, and edl_markers.py (Resolve colored markers) with automated golden tests.
* Milestone 5 — Intelligence Layer, Persona & Bounded Shorts (Week 1): Integrate the LLM provider abstraction (Gemini default with context caching, Anthropic optional with 1h prompt caching), Sponsor Shield, and deterministic Shorts count/duration guardrails.
* Milestone 6 — Tauri v2 Desktop Shell (Week 1): Build Rust sidecar lifecycle with Windows Job Objects, OS Keychain secrets, keepawake, and live notify File Watcher.
* Milestone 7 — React RTL UI & Built-In File Viewer (Week 2): Implement all 5 screens (including the Project Hub read-only file viewer), local 480p review player, and acceptance testing with the content editor.
* Milestone 8 — Packaging, Signing & Release (Week 1): Bundle PyInstaller onedir + LGPL FFmpeg, code-sign (Authenticode / Apple Notarization), and verify clean-machine installation.
Architectural Component Selection Rationale
Layer / Task
	Selected Library / Tool
	Engineering Rationale
	Acoustic Speech Detection (VAD)
	faster-whisper (built-in onnxruntime Silero VAD)
	True Zero-PyTorch; ~50MB RAM footprint.
	Hebrew ASR & Word Timing
	faster-whisper (runtime int8 CPU / int8_float16 CUDA) + ivrit-ai/whisper-large-v3-turbo-ct2 + optimizer.py refinement
	Fast laptop execution with state-of-the-art Hebrew accuracy and hotwords injection without pulling torch.
	Speaker & Waveform Analysis
	numpy.memmap (16-bit 48kHz PCM) + Stereo RMS
	~0 RSS overhead for 2h audio; instant left/right channel speaker attribution and 10ms energy envelope.
	Phonetic Rough-Cut Alignment
	rapidfuzz + symmetric Hebrew normalization + Viterbi
	Matches elongated/phonetic Hebrew quotes ("כעעןןןן", "סוסוסוסופר פארם", glued words) under clock drift.
	Intelligence & Persona Layer
	LlmClient: google-genai (Gemini, default) or anthropic SDK + Pydantic v2 + context / 1h prompt caching + editorial_persona.yaml
	Sentence-ID compressed transcript (`[U0001|A|00:12] text…`) + Pydantic structured outputs (Gemini `response_schema` / Anthropic `messages.parse`) + fuzzy quote snapping to word timings
	Frame-Accurate Video Cutting
	smartcut==1.7 as a pinned PyPI dependency (nothing vendored unless it ever needs patching; fallback: full HW FFmpeg re-encode)
	Re-encodes only cut-boundary GOPs while preserving A/V sync via continuous 48kHz PCM audio render.
	Non-Destructive NLE Export
	Custom xmeml + FCPXML writers + opentimelineio + Resolve EDL
	Full compatibility across Premiere Pro and DaVinci Resolve with open handles and colored markers.
	Desktop Shell & Packaging
	Tauri v2 (Rust + keyring + keepawake) + React RTL + uv + PyInstaller onedir
	Lightweight standalone desktop app (~300–450MB) with OS-level process-tree cleanup and zero external user setup.
	Appendix A — Real-World Golden Test Fixture: "למי אכפת" Episode 81 Rough-Cut Report
The following verbatim content editor report for Episode 81 ("למי אכפת פרק 81") serves as the primary M0/M3 golden test fixture and parser benchmark. It illustrates all real-world edge cases that rough_cut/* must handle deterministically:


* Dual Timestamp Formats: MM:SS (08:35) transitioning into HH:MM:SS (01:10:14).
* Fixed Asset Insertions: פתיח (intro after 09:30) and לצאת לביט מעוניין 01:44:00 עד 01:44:24 (scheduled beat insert).
* Phonetic Elongations & Laughter Tags: ״כעעןןןן״+צחוק עינת, ״סוסוסוסופר פארם״, ״וואאו מה ריח טוב?״, ״פתחי את זה מהר חחחח״.
* Glued Words / ASR Split Mismatches: ״ההסתדרותקליי״, ״ליטל בנות ישראלקליי״, ״תודה להסתדרותקלה״.
* Sponsor Segments (Sponsor Shield): Super-Pharm (032:40–33:25) and Histadrut / Beyachad (01:20:46–01:27:07).
* Director / Framing Notes (Timeline Markers): עינת בשני הפריימים סומכת עלייך and אלי בשני הפריימים סומכת עלייך.
Verbatim Fixture Text (דוח עריכה מהראף — למי אכפת פרק 81)
למי אכפת פרק 81
עריכה מהראף


להיכנס 08:35 ״יש לי את הכוס הכחולה״
לצאת 09:30 אחרי ״על זה״
פתיח
להיכנס 09:31 ״בדיוק על הגישה״
לצאת 26:27 אחרי ״ביס גם בבקשה״
להיכנס 27:20 ״אז הייתי בגאורגיה״
לצאת 28:22 אחרי ״עשיתי שם ציפורניים״
להיכנס 28:31 ״עשיתי פדיקור״
לצאת 29:31 אחרי ״אפשר לשאול אותך שאלה? כן״
להיכנס 29:44 ״אם אני עכשיו מצטרפת לכת של יזדן״
לצאת 30:18 אחרי ״את מבינה מה אני אומרת?״
להיכנס 30:33 ״זה יותר העניין שאת… עומדת במשימה״
לצאת 30:58 אחרי ״ליטל בנות ישראלקליי״
להיכנס 32:40 ״הפרק שלנו היום הוא בחסות סוסוסוסופר פארם״
לצאת 33:25 אחרי ״פתחי את זה מהר חחחח״
להיכנס 37:45 עינת פותחת את המתנה ״מה הביאו של ג׳ימי?״
לצאת 37:55 אחרי ״באתי ממש לקפוץ מהכסא״
להיכנס 38:00 ״וואאו מה ריח טוב?״
לצאת 39:00 אחרי ״תודה לג׳ימי צ׳ו״
להיכנס 53:04 ״אז אני אתמול מתקשרת״
לצאת 01:10:14 אחרי ״את קולטת?״
להיכנס 01:11:25 ״אני לא מצליחה להבין את זה״
לצאת 01:11:29 אחרי ״ולקחת את כל הנשים משם״
להיכנס 01:12:18 ״וואו איזה כבד את רוצה לצאת לחסות?״
לצאת 01:12:23 אחרי ״כעעןןןן״+צחוק עינת
להיכנס 01:20:46 ״אז יש לנו חסות חדשה״
לצאת 01:21:06 אחרי ״ההסתדרותקליי״
להיכנס 01:21:48 ״ביחד לאלא אני רוצה״
לצאת 01:21:54 אחרי ״מועדון ההטבות של ההסתדרות״
להיכנס 01:22:45 ״אחותי מה זה ביחד״
לצאת 01:22:56 אחרי ״מה זה הביחד הזה?״
להיכנס 01:23:02 ״אחותי זה מועדון״
לצאת 01:23:04 אחרי ״שיש בו מלא הטבות״
להיכנס 01:23:08 ״מסעדה חופשה״
לצאת 01:23:11 אחרי ״כל מה שיש״
להיכנס 01:23:48 ״אבל את מדברת מאוד כללי״
לצאת 01:23:52 אחרי ״מה אני יכולה לעשות עם זה״
להיכנס 01:24:04 ״נגיד פמינה״
לצאת 01:24:12 אחרי ״ברור כי את דאבל די״
עינת בשני הפריימים סומכת עלייך
להיכנס 01:26:35 ״קיצר אחותי״
לצאת 01:26:49 אחרי ״מה זה הדבר הזה?״
אלי בשני הפריימים סומכת עלייך
להיכנס 01:27:05 ״אז תודה להסתדרות״
לצאת 01:27:07 אחרי ״תודה להסתדרותקלה״
עינת בשני הפריימים סומכת עלייך
להיכנס 01:29:00 ״בגאורגיה הרי היה לי דרמה״
לצאת 01:33:49 אחרי ״מלמדים כריזמה?״
להיכנס 01:35:23 ״יש לי משהו להגיד על זה״
לצאת 01:39:40 אחרי ״ברור״
להיכנס 01:40:20 ״אני ראיתי סטורי של מישהי״
לצאת 01:40:24 אחרי ״היא כתבה כזה״
עינת בשני הפריימים סומכת עלייך
להיכנס 01:41:43 ״היא כתבה״
לצאת 01:43:47 אחרי ״שכל אחד ילך בדרך שטוב לו״
להיכנס 01:43:58 ״רוצה לשחק מעוניין״
לצאת לביט מעוניין 01:44:00 עד 01:44:24
להיכנס 01:46:38 ״קודם כל״
לצאת 01:47:07 אחרי ״אנחנו באות לנרמל את זה״
עינת בשני הפריימים סומכת עלייך
להיכנס 01:48:40 ״היי אלי ועינת״
לצאת 01:54:03 אחרי ״בשורות טובות״
