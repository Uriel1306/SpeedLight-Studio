"""NDJSON transport (ARCHITECTURE §6.6).

The protocol stream is a PRIVATE duplicate of the original stdout; fd 1 is then re-pointed at stderr so that any
stray `print`, C-library or child-process write can never corrupt a protocol line. Lines are `ensure_ascii`
(so the Rust side and any pipe encoding are safe) and capped at 16 MB.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from datetime import datetime, timezone
from typing import BinaryIO, Callable

import psutil
from pydantic import ValidationError

from ..models.ipc import COMMAND_ADAPTER, EVENT_ADAPTER, MAX_LINE_BYTES, PROTOCOL


def now_ts() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _safe_reason(e: Exception) -> str:
    """Why a line was rejected WITHOUT echoing any of its values (a mistyped field could hold an API key)."""
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['type']}" for x in e.errors(include_input=False, include_url=False))[:200]
    return type(e).__name__


class Channel:
    def __init__(self, reader: BinaryIO, writer: BinaryIO):
        self._reader, self._writer = reader, writer
        self._lock = threading.Lock()
        self._closed = False

    # ---- construction
    @classmethod
    def from_stdio(cls) -> "Channel":
        os.environ.setdefault("PYTHONUTF8", "1")
        sys.stdout.flush()
        proto_fd = os.dup(1)
        os.dup2(2, 1)                                  # fd 1 → stderr from now on
        writer = os.fdopen(proto_fd, "wb", buffering=0)
        sys.stdout = sys.stderr                        # Python-level prints too
        return cls(sys.stdin.buffer, writer)

    # ---- sending
    def send(self, event: dict) -> None:
        """Validate against the Event schema and write one line. Never raises into the caller's thread."""
        try:
            msg = {"v": PROTOCOL, "ts": now_ts(), **{k: v for k, v in event.items() if v is not None or k in ("eta_sec",)}}
            msg = EVENT_ADAPTER.validate_python(msg).model_dump(mode="json")
        except ValidationError as e:
            traceback.print_exc(file=sys.stderr)
            reason = _safe_reason(e)
            msg = {"v": PROTOCOL, "ts": now_ts(), "type": "error", "code": "E_INTERNAL", "retryable": False,
                   "he_message": "שגיאה פנימית", "details": {"invalid_event": str(event.get("type")), "n": e.error_count()},
                   "technical_detail": f"E_INTERNAL: invalid_event={event.get('type')} ({reason})",
                   "re": event.get("re"), "job": event.get("job")}
        self._write(msg)

    def _write(self, msg: dict) -> None:
        data = json.dumps(msg, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        if len(data) + 1 > MAX_LINE_BYTES:
            data = json.dumps({"v": PROTOCOL, "ts": now_ts(), "type": "error", "code": "E_PROTOCOL", "retryable": False,
                               "he_message": "הודעה גדולה מדי", "details": {"type": msg.get("type"), "bytes": len(data)},
                               "technical_detail": f"E_PROTOCOL: type={msg.get('type')} bytes={len(data)}",
                               "re": msg.get("re"), "job": msg.get("job")},
                              ensure_ascii=True, separators=(",", ":")).encode("ascii")
        with self._lock:
            if self._closed:
                return
            try:
                self._writer.write(data + b"\n")
                self._writer.flush()
            except (BrokenPipeError, OSError, ValueError):
                self._closed = True                    # parent went away; the read loop will end too

    def error(self, code: str, he_message: str, re: str | None = None, **details) -> None:
        self.send({"type": "error", "code": code, "he_message": he_message, "re": re, "details": details})

    # ---- receiving
    def _read_line(self) -> bytes:
        """One line, never buffering more than the cap: an oversized line is drained and reported as too long."""
        nl = bytes([10])
        raw = self._reader.readline(MAX_LINE_BYTES + 1)
        if len(raw) > MAX_LINE_BYTES and not raw.endswith(nl):
            while True:
                rest = self._reader.readline(1 << 16)
                if not rest or rest.endswith(nl):
                    break
            return b"x" * (MAX_LINE_BYTES + 1)                   # trips the existing 'line too long' protocol error
        return raw

    def commands(self, on_invalid: Callable[[str, str | None], None] | None = None):
        """Yield validated command models until EOF. Invalid lines produce an E_PROTOCOL error, never an exit."""
        for raw in iter(lambda: self._read_line(), b""):
            raw = raw.strip()
            if not raw:
                continue
            msg_id = None
            try:
                if len(raw) > MAX_LINE_BYTES:
                    raise ValueError("line too long")
                obj = json.loads(raw.decode("utf-8"))
                msg_id = obj.get("id") if isinstance(obj, dict) else None
                yield COMMAND_ADAPTER.validate_python(obj)
            except (ValueError, ValidationError, UnicodeDecodeError) as e:
                reason = _safe_reason(e)
                self.send({"type": "error", "code": "E_PROTOCOL", "he_message": "הודעה לא תקינה בין הממשק למנוע",
                           "re": msg_id, "details": {"reason": reason}, "technical_detail": f"E_PROTOCOL: {reason}"})

    # ---- heartbeat
    def start_heartbeat(self, interval: float = 5.0) -> threading.Event:
        stop = threading.Event()

        def beat() -> None:
            from .. import hardware

            hardware.warm()                                      # the one-time GPU / encoder probe, in the background
            proc = psutil.Process()
            encoder: str | None = None
            probed = False
            while not stop.wait(interval):
                if not probed:                                   # one cheap `ffmpeg -encoders` listing, never repeated, never fatal
                    probed = True
                    try:
                        from ..core import encoders

                        encoder = encoders.pick(verify=False)
                    except Exception:  # noqa: BLE001
                        encoder = None
                self.send({"type": "heartbeat", "rss_mb": round(proc.memory_info().rss / 2**20, 1),
                           "ram_free_gb": round(psutil.virtual_memory().available / 2**30, 2), "cpu_threads": psutil.cpu_count(logical=True),
                           "encoder": (hardware.cached().video_encoder if hardware.cached() else encoder),
                           "gpu": hardware.cached().model_dump() if hardware.cached() else None})

        threading.Thread(target=beat, name="heartbeat", daemon=True).start()
        return stop
