"""Child-process execution with cooperative cancellation and process-tree termination (ARCHITECTURE §5.4)."""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import psutil

from .errors import Cancelled, EngineError

_CREATIONFLAGS = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0


def kill_tree(proc: subprocess.Popen | int, grace: float = 0.5) -> None:
    pid = proc if isinstance(proc, int) else proc.pid
    try:
        root = psutil.Process(pid)
    except psutil.Error:
        return
    try:
        procs = [root, *root.children(recursive=True)]
    except psutil.Error:                                   # the root exited between Process() and children(): nothing left to kill
        return
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=grace)
    for p in alive:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=2)


class CancelToken:
    """Cancel = set the flag AND immediately kill every child process registered with the token."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._procs: list[subprocess.Popen] = []
        self._lock = threading.Lock()

    def is_set(self) -> bool:
        return self._event.is_set()

    def sleep(self, seconds: float) -> None:
        """Interruptible sleep: wakes immediately on cancel and raises `Cancelled`."""
        if self._event.wait(seconds):
            raise Cancelled(None)

    def check(self, stage: str | None = None) -> None:
        if self._event.is_set():
            raise Cancelled(stage)

    def register(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._procs.append(proc)
        if self._event.is_set():
            kill_tree(proc)

    def unregister(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if proc in self._procs:
                self._procs.remove(proc)

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            procs = list(self._procs)
        for p in procs:
            kill_tree(p)


@dataclass
class Result:
    returncode: int
    stdout: bytes
    stderr: bytes

    @property
    def text(self) -> str:
        return self.stdout.decode("utf-8", "replace")


def find_tool(name: str) -> str:
    env_dir = os.environ.get("PODCASTSTUDIO_FFMPEG_DIR")
    if env_dir:
        cand = Path(env_dir) / (name + (".exe" if sys.platform == "win32" else ""))
        if cand.exists():
            return str(cand)
    if getattr(sys, "frozen", False):                      # installed app: <resources>/binaries/{podcast_engine,ffmpeg}/
        exe_dir = Path(sys.executable).resolve().parent
        for d in (exe_dir.parent / "ffmpeg", exe_dir / "ffmpeg"):
            cand = d / (name + ".exe")
            if cand.is_file():
                return str(cand)
    found = shutil.which(name)
    if not found:
        raise EngineError("E_UNSUPPORTED_MEDIA", f"הכלי {name} לא נמצא", details={"tool": name})
    return found


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    if not getattr(sys, "frozen", False):
        pkg_root = str(Path(__file__).resolve().parents[2])
        cur = env.get("PYTHONPATH", "")
        parts = [p for p in cur.split(os.pathsep) if p] if cur else []
        if pkg_root not in parts:
            env["PYTHONPATH"] = os.pathsep.join([pkg_root, *parts])
    env.update(extra or {})
    return env


def spawn(cmd: Sequence[str | Path], *, cancel: CancelToken | None = None, cwd: str | Path | None = None,
          env: dict[str, str] | None = None, stdout=subprocess.PIPE, stderr=subprocess.PIPE) -> subprocess.Popen:
    proc = subprocess.Popen([str(c) for c in cmd], stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
                            cwd=cwd, env=child_env(env), creationflags=_CREATIONFLAGS)
    if cancel:
        cancel.register(proc)
    return proc


def _pump(stream, sink: list[bytes], on_line: Callable[[str], None] | None) -> None:
    for raw in iter(stream.readline, b""):
        sink.append(raw)
        if on_line:
            try:
                on_line(raw.decode("utf-8", "replace").rstrip("\r\n"))
            except Exception:  # noqa: BLE001 - a progress callback must never kill the pump
                pass


def run(cmd: Sequence[str | Path], *, cancel: CancelToken | None = None, timeout: float | None = None,
        on_stdout_line: Callable[[str], None] | None = None, on_stderr_line: Callable[[str], None] | None = None,
        cwd: str | Path | None = None, env: dict[str, str] | None = None, check: bool = True,
        stage: str | None = None) -> Result:
    """Run to completion. Cancelling the token kills the whole tree and raises `Cancelled`."""
    if cancel:
        cancel.check(stage)
    proc = spawn(cmd, cancel=cancel, cwd=cwd, env=env)
    out: list[bytes] = []
    err: list[bytes] = []
    threads = [threading.Thread(target=_pump, args=(proc.stdout, out, on_stdout_line), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, err, on_stderr_line), daemon=True)]
    for t in threads:
        t.start()
    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if cancel and cancel.is_set():
                kill_tree(proc)
                raise Cancelled(stage)
            if deadline and time.monotonic() > deadline:
                kill_tree(proc)
                raise EngineError("E_INTERNAL", f"פקודה חרגה מהזמן: {Path(str(cmd[0])).name}", details={"timeout": timeout})
            time.sleep(0.02)
    finally:
        for t in threads:
            t.join(timeout=2)
        if cancel:
            cancel.unregister(proc)
    res = Result(proc.returncode, b"".join(out), b"".join(err))
    if cancel and cancel.is_set():
        raise Cancelled(stage)
    if check and res.returncode != 0:
        raise EngineError("E_INTERNAL", details={"cmd": Path(str(cmd[0])).name, "returncode": res.returncode,
                                                  "stderr": res.stderr.decode("utf-8", "replace")[-800:]})
    return res


def ffprobe_json(path: str | Path, extra: Sequence[str] = ()) -> dict:
    try:
        if Path(path).is_file() and Path(path).stat().st_size == 0:
            raise EngineError("E_EMPTY_INPUT", details={"path": str(path)})
        res = run([find_tool("ffprobe"), "-v", "error", "-show_format", "-show_streams", "-of", "json", *extra, str(path)])
        return json.loads(res.text)
    except EngineError as e:
        if e.code in ("E_UNSUPPORTED_MEDIA", "E_EMPTY_INPUT", "E_CANCELLED"):
            raise
        raise EngineError("E_CORRUPT_MEDIA", details={"path": str(path), **e.details}) from e
    except ValueError as e:                                  # ffprobe printed something that is not JSON
        raise EngineError("E_CORRUPT_MEDIA", details={"path": str(path)}) from e


_ffmpeg_threads: int | None = None


def set_ffmpeg_threads(n: int | None) -> None:
    """Cap FFmpeg's own thread pools (set per job from the memory tier plan; None = FFmpeg's default)."""
    global _ffmpeg_threads
    _ffmpeg_threads = max(1, int(n)) if n else None


def ffmpeg_threads() -> int | None:
    return _ffmpeg_threads


_NO_SPACE = ("no space left", "disk full", "not enough space", "there is not enough space")


def _run_with_fallback(cmd: list, cancel, line, stage):
    """A failing hardware encode (10-bit source, driver glitch, no GPU after all) is retried once on the software encoder: exports never fail for that."""
    try:
        return run(cmd, cancel=cancel, on_stdout_line=line, stage=stage)
    except Cancelled:
        raise
    except EngineError as first:
        from . import encoders

        soft = encoders.downgrade_args(cmd)
        if soft is None:
            raise
        import sys as _sys

        print(f"[ffmpeg] WARN hardware encode failed ({first.code}); retrying this clip on {encoders.software_encoder()} CRF 18", file=_sys.stderr, flush=True)
        return run(soft, cancel=cancel, on_stdout_line=line, stage=stage)


def run_ffmpeg(args: Sequence[str | Path], *, duration_sec: float | None = None, cancel: CancelToken | None = None,
               on_progress: Callable[[float], None] | None = None, stage: str | None = None) -> Result:
    """ffmpeg with `-progress pipe:1`; `on_progress` receives 0..1 when `duration_sec` is known."""
    def line(s: str) -> None:
        if on_progress and duration_sec and s.startswith("out_time_us="):
            try:
                on_progress(min(1.0, max(0.0, int(s.split("=", 1)[1]) / 1e6 / duration_sec)))
            except ValueError:
                pass

    cap = ["-filter_threads", str(_ffmpeg_threads), "-filter_complex_threads", str(_ffmpeg_threads)] if _ffmpeg_threads else []
    cmd = [find_tool("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y", "-progress", "pipe:1", "-nostats", *cap, *args]
    try:
        return _run_with_fallback(cmd, cancel, line, stage)
    except EngineError as e:
        if e.code == "E_INTERNAL":
            if any(m in str(e.details.get("stderr", "")).lower() for m in _NO_SPACE):
                raise EngineError("E_DISK_SPACE", details=e.details) from e
            raise EngineError("E_RENDER_FAILED" if stage == "export" else "E_UNSUPPORTED_MEDIA", details=e.details) from e
        raise


def descendants(pid: int | None = None) -> list[psutil.Process]:
    return psutil.Process(pid or os.getpid()).children(recursive=True)


@functools.lru_cache(maxsize=1)
def vsync_flag() -> str:
    """`-fps_mode` exists from ffmpeg 5.1; older builds (the 5.0 essentials build) only know `-vsync`."""
    try:
        out = subprocess.run([find_tool("ffmpeg"), "-hide_banner", "-h", "full"], capture_output=True, timeout=30,
                             stdin=subprocess.DEVNULL, creationflags=_CREATIONFLAGS).stdout
        return "-fps_mode" if b"fps_mode" in out else "-vsync"
    except (OSError, subprocess.SubprocessError):
        return "-vsync"
