"""Tiny NDJSON client for talking to a real `python -m podcast_engine serve` child over pipes."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]


class EngineProc:
    def __init__(self, env_extra: dict[str, str] | None = None, heartbeat: float = 5.0):
        env = {**os.environ, "PYTHONUTF8": "1", **(env_extra or {})}
        self.p = subprocess.Popen([sys.executable, "-m", "podcast_engine", "serve", "--heartbeat-sec", str(heartbeat)],
                                  cwd=BACKEND, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.raw: list[bytes] = []
        self.q: "queue.Queue[dict]" = queue.Queue()
        self.stderr = b""
        self._n = 0
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read_out(self):
        for line in iter(self.p.stdout.readline, b""):
            self.raw.append(line)
            self.q.put(json.loads(line))

    def _read_err(self):
        self.stderr = self.p.stderr.read()

    def send(self, type_: str, **kw) -> str:
        self._n += 1
        cid = f"c{self._n}"
        self.send_raw(json.dumps({"v": 1, "id": cid, "type": type_, **kw}, ensure_ascii=False).encode("utf-8") + b"\n")
        return cid

    def send_raw(self, data: bytes) -> None:
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def wait_for(self, pred, timeout: float = 30.0) -> dict:
        end = time.monotonic() + timeout
        seen = []
        while time.monotonic() < end:
            try:
                ev = self.q.get(timeout=0.1)
            except queue.Empty:
                continue
            seen.append(ev)
            if pred(ev):
                return ev
        raise TimeoutError(f"no matching event within {timeout}s; saw {[e['type'] for e in seen][-15:]}; errors={[{k: e.get(k) for k in ('code','details','stage')} for e in seen if e['type'] == 'error'][:3]}")

    def request(self, type_: str, timeout: float = 30.0, **kw) -> dict:
        cid = self.send(type_, **kw)
        return self.wait_for(lambda e: e.get("re") == cid, timeout)

    def close(self) -> int:
        try:
            if self.p.poll() is None:
                self.send("shutdown")
                self.p.stdin.close()
                self.p.wait(10)
        except Exception:  # noqa: BLE001
            self.p.kill()
        return self.p.returncode
