"""`python -m podcast_engine serve` (IPC sidecar) | `run <project_dir>` (headless CLI) | `dev-server --port 8765` (127.0.0.1-only HTTP bridge)."""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import uuid
from pathlib import Path


def serve(heartbeat_sec: float = 5.0) -> int:
    from .ipc.channel import Channel
    from .ipc.handlers import Engine

    ch = Channel.from_stdio()
    if os.environ.get("PODCASTSTUDIO_TEST_NOISE"):           # test hook: prove stray output cannot corrupt the stream
        print("stray print to stdout")
        os.write(1, b"raw fd1 noise\n")
        import ctypes
        ctypes.CDLL("msvcrt" if sys.platform == "win32" else None).puts(b"C-level noise")
    if os.environ.get("PODCASTSTUDIO_DEBUG_DUMP"):
        import faulthandler
        faulthandler.dump_traceback_later(float(os.environ["PODCASTSTUDIO_DEBUG_DUMP"]), file=sys.stderr)
    from .pipeline import jobs
    jobs.registry()        # import numpy/soundfile/stages HERE, on the main thread, before any job thread exists
    eng = Engine(ch.send)
    stop_hb = ch.start_heartbeat(heartbeat_sec)
    eng.hello()
    try:
        for cmd in ch.commands():
            eng.handle(cmd)
            if eng.shutting_down.is_set():
                break
    finally:
        eng.cancel_active()
        eng.join_job(5)
        stop_hb.set()
    return 0


def run(args: argparse.Namespace) -> int:
    from .core.procs import CancelToken
    from .models.state import RunSettings
    from .pipeline import jobs

    cancel = CancelToken()
    signal.signal(signal.SIGINT, lambda *_: cancel.cancel())
    settings = RunSettings()
    upd = {}
    if args.chunk_sec:
        upd["asr_chunk_sec"] = args.chunk_sec
    if args.settle_sec is not None:
        upd["preflight_settle_sec"] = args.settle_sec
    settings = settings.model_copy(update=upd)
    sys.stdout.reconfigure(encoding="utf-8")

    def emit(t: str, **kw) -> None:
        print(json.dumps({"type": t, **kw}, ensure_ascii=False, default=str), flush=True)

    pdir = Path(args.project_dir)
    if args.report:
        from .models.state import Selection
        from .workspace import projects

        rep = projects.rel_path(pdir, Path(args.report) if Path(args.report).is_absolute() else pdir / args.report)
        sel = projects.auto_select_inputs(pdir)
        if sel is not None:
            projects.select_inputs(pdir, Selection(video=sel.video, report=rep))
    until = None if args.until == "rough_cut" else args.until
    res = jobs.execute_job(pdir, job_id=uuid.uuid4().hex[:8], emit=emit, cancel=cancel, mode=args.mode,
                           settings=settings, until=until, force=args.force)
    return {"done": 0, "cancelled": 130, "failed": 1}[res]


def force_utf8_streams() -> None:
    """Windows pipes default to the ANSI code page (cp1255/cp1252): never let it turn Hebrew into mojibake / U+FFFD."""
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "asr-worker":          # frozen build: `python -m ...` does not exist, the exe re-enters here
        from .pipeline import asr_worker

        code = 1
        try:
            code = asr_worker.main(argv[1:]) or 0
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)        # same as `python -m ...asr_worker`: CTranslate2 can crash during interpreter teardown
    if argv and argv[0] == "yt-dlp":              # frozen & dev: runs bundled yt_dlp with Windows OS truststore TLS
        from .core import paths

        paths.inject_truststore()
        import yt_dlp

        code = 0
        try:
            yt_dlp.main(argv[1:])
        except SystemExit as e:
            if isinstance(e.code, str):
                print(e.code, file=sys.stderr)
                code = 1
            else:
                code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
        return code
    ap = argparse.ArgumentParser(prog="podcast_engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("serve")
    sp.add_argument("--heartbeat-sec", type=float, default=5.0)
    dp = sub.add_parser("dev-server", help="loopback-only HTTP bridge for `npm run dev` in a browser (127.0.0.1 only)")
    dp.add_argument("--port", type=int, default=8765)
    dp.add_argument("--workspace", default=None, help="connect this folder as the workspace at start (creates the marker)")
    rp = sub.add_parser("run")
    rp.add_argument("project_dir")
    rp.add_argument("--until", choices=["ingest", "transcribe", "decide", "review", "optimize", "export", "rough_cut"],
                    default=None, help="last stage to run; rough_cut = everything (ingest..export)")
    rp.add_argument("--mode", choices=["rough_cut", "auto"], default="rough_cut")
    rp.add_argument("--report", default=None, help="editing report (txt/docx), project-relative or absolute")
    rp.add_argument("--chunk-sec", type=float, default=None)
    rp.add_argument("--settle-sec", type=float, default=None)
    rp.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "dev-server":
        from . import devserver

        sys.stdout.reconfigure(encoding="utf-8")
        return devserver.main(a.port, a.workspace)
    return serve(a.heartbeat_sec) if a.cmd == "serve" else run(a)


if __name__ == "__main__":
    sys.exit(main())
