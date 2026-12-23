"""`python -m podcast_engine dev-server --port 8765`: the browser stand-in for the Tauri shell (dev / preview only).

Strictly loopback: the bind address is a constant (`127.0.0.1`), there is no option to change it. It exposes the same
command/event stream the Rust relay gives the desktop app:

  GET  /health            {"ok": true}
  GET  /events            Server-Sent Events: one engine event (JSON) per `data:` line, `hello` first
  POST /send              one JSON command (the NDJSON line the UI would send), `run_pipeline` is accepted as `start_job`
  POST /invoke            {"cmd","args"}: the native commands (API keys are kept in this process and, for restarts, sealed in the user's app-data config (DPAPI on Windows), never in the repo or in logs)
  POST /native/pick-folder  opens the real Windows folder dialog on this machine -> {"ok": true, "path": str | null}
  POST /native/pick-files   opens the real Windows file dialog (videos)            -> {"ok": true, "paths": [str]}
  GET|HEAD /media?path=   a local media file with HTTP Range (206) support; only files under a CONNECTED workspace

Guards: Host header must be loopback, Origin (when present) must be a loopback page, request bodies are capped,
media is limited to an extension allow-list inside a connected workspace root, and nothing is logged.
"""
from __future__ import annotations

import json
import mimetypes
import queue
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pydantic import ValidationError

from . import native_dialogs
from .core import dev_secrets
from .core.errors import EngineError
from .core.log import log, register_secret
from .intelligence.budget import normalize_key_cap
from .ipc.handlers import Engine
from .models import ipc as m

BIND_HOST = "127.0.0.1"                       # never 0.0.0.0, never configurable
MAX_BODY = 2 * 1024 * 1024
CHUNK = 1024 * 1024
RANGE_CAP = 2 * 1024 * 1024          # one 206 never carries more than 2 MB: a seek is answered at once, the player asks for the next slice
MEDIA_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska",
               ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".aac": "audio/aac", ".srt": "text/plain; charset=utf-8",
               ".vtt": "text/vtt; charset=utf-8",
               ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".png": "image/png"}
UI_PORTS = (5173, 4173, 1420)                 # vite dev / preview / tauri dev: the only pages that may talk to this server
ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost):(\d{1,5})$")
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
ALIASES = {"run_pipeline": "start_job"}


def parse_range(header: str | None, size: int) -> tuple[int, int] | None | str:
    """-> (first, last) inclusive | None (no/ignored Range: serve 200) | "bad" (416)."""
    if not header:
        return None
    mt = RANGE_RE.match(header.strip())
    if not header.strip().lower().startswith("bytes="):
        return None                                      # unknown range unit: ignored (RFC 9110)
    if not mt:
        return None if "," in header else "bad"          # multi-range is allowed to be ignored; garbage is not
    a, b = mt.groups()
    if a == "" and b == "":
        return "bad"
    if a == "":                                          # suffix: the last n bytes
        n = int(b)
        if n == 0:
            return "bad"
        return (max(0, size - n), size - 1) if size else "bad"
    first = int(a)
    last = min(int(b), size - 1) if b else size - 1
    if first >= size or last < first:
        return "bad"
    return (first, last)


def media_path(raw: str, roots: list[Path]) -> Path | None:
    """The real file behind `raw`, only when it is an allowed media type under a connected workspace root
    or inside the global Shorts library / cached channel thumbnails (resolved first, so `..` and links cannot climb out)."""
    from .intelligence import channel
    from .workspace import shorts_library

    roots = [*roots, shorts_library.lib_dir(), channel.thumbs_dir()]
    try:
        p = Path(raw).resolve(strict=True)
    except (OSError, ValueError, RuntimeError):
        return None
    if p.suffix.lower() not in MEDIA_TYPES or not p.is_file():
        return None
    for r in roots:
        try:
            p.relative_to(r.resolve())
            return p
        except (ValueError, OSError):
            continue
    return None


class Hub:
    """Fan-out of engine events to every connected SSE client."""

    def __init__(self) -> None:
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()
        self.hello: dict | None = None
        self.workspace: dict | None = None             # replayed too: a refreshed browser tab learns the workspace the server already has

    def send(self, ev: dict) -> None:
        if ev.get("type") == "hello":
            self.hello = ev
        elif ev.get("type") == "workspace_info":
            self.workspace = ev
        with self.lock:
            for q in list(self.subs):
                try:
                    q.put_nowait(ev)
                except queue.Full:
                    q.dead = True                        # a stalled tab never blocks the engine; its stream ends so EventSource reconnects with a fresh hello
                    self.subs.remove(q)                  # and it is dropped now: no leak, no further work per event

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=5000)
        with self.lock:
            self.subs.append(q)
        if self.hello:
            q.put_nowait(self.hello)
        if self.workspace:
            q.put_nowait(self.workspace)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)


class NativeError(ValueError):
    """A native command the UI may retry after fixing the input: carries a Hebrew message (never a key) the 400 body returns."""


def merge_gemini_entries(existing: list[dict[str, str]], entries: list[object]) -> list[dict[str, str]]:
    """`set_gemini_keys {entries}` -> the full list to store. An entry for a known `id` whose `key` is missing/None/blank KEEPS the stored
    secret; a NEW `id` needs a key; ids absent from `entries` are dropped. Order and tier/label come from `entries`."""
    have = {e["id"]: e for e in existing}
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in entries:
        if not isinstance(raw, dict):
            raise NativeError("רשימת המפתחות אינה תקינה")
        eid, tier, label, key = raw.get("id"), raw.get("tier"), raw.get("label") or "", raw.get("key")
        if not isinstance(eid, str) or not eid.strip() or len(eid) > 64 or eid in seen:
            raise NativeError("מזהה שורה לא תקין או כפול ברשימת המפתחות")
        if tier not in ("free", "paid") or not isinstance(label, str) or len(label) > 200:
            raise NativeError("סוג המפתח או התווית אינם תקינים")
        key = key.strip() if isinstance(key, str) else ""
        if not key:
            if eid not in have:
                raise NativeError("מפתח Gemini ריק: מלאו את המפתח או הסירו את השורה")
            key = have[eid]["key"]                               # unchanged saved row: the UI never holds the raw key
        elif len(key) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in key):
            raise NativeError("מפתח ה-API אינו תקין")
        try:
            cap = normalize_key_cap(tier, raw.get("cap_ils"))        # free -> 0.0; paid: None (global fallback) or a finite number >= 0
        except EngineError as e:
            raise NativeError(e.he_message) from None
        seen.add(eid)
        out.append({"id": eid, "key": key, "tier": tier, "label": label.strip(), "cap_ils": cap})
    return out


class App:
    def __init__(self, port: int) -> None:
        self.port = port
        self.hub = Hub()
        self.engine = Engine(self.hub.send)
        saved = dev_secrets.load()                                                  # remembered across dev-server restarts (DPAPI-sealed on Windows, outside the repo)
        self.engine.keys.update({k: v for k, v in saved.items() if isinstance(v, str)})
        if saved.get("gemini_keys"):
            self.engine._set_gemini_entries(saved["gemini_keys"])
        self._register_keys()
        self.dispatch = threading.Lock()
        self.engine.hello()

    def _register_keys(self) -> None:
        """Every loaded/saved secret (typed Gemini rows, legacy slots, Anthropic) is scrubbed from logs."""
        for k in (*(e["key"] for e in self.engine.gemini_entries), *self.engine.keys.values()):
            if isinstance(k, str) and k:
                register_secret(k)

    def _key_field(self, args: dict) -> dict:
        k = self._typed_key(args)
        return {"api_key": k} if k else {}

    @staticmethod
    def _typed_key(args: dict) -> str | None:
        """An optional key typed in Settings (`apiKey` / `api_key`), forwarded for one call only and never stored (matches Rust `attach`)."""
        raw = args.get("apiKey", args.get("api_key"))
        k = raw.strip() if isinstance(raw, str) else ""
        if not k or len(k) > 512:
            return None
        register_secret(k)
        return k

    def _persist_keys(self) -> None:
        self._register_keys()
        try:
            dev_secrets.save({**self.engine.keys, "gemini_keys": self.engine.gemini_entries})
        except OSError:                                    # an unwritable config folder: the key still works for this session
            pass

    # ---- the native commands the UI invokes
    def invoke(self, cmd: str, args: dict) -> object:
        if cmd == "set_api_key":
            prov = args.get("provider")
            if prov in ("gemini", "anthropic") and isinstance(args.get("key"), str) and args["key"]:
                self.engine.keys[prov] = args["key"]
                register_secret(args["key"])
                self._persist_keys()
            return None
        if cmd == "set_gemini_keys":
            from .intelligence.llm_client import invalidate_model_cache

            entries = args.get("entries")
            if not isinstance(entries, list):
                raise NativeError("רשימת המפתחות אינה תקינה")
            before = {e["key"] for e in self.engine.active_gemini_keys()}
            merged = merge_gemini_entries(self.engine.active_gemini_keys(), entries)    # raises before anything changes
            if merged:
                self.engine._set_gemini_entries(merged)
            else:                                                                        # every Gemini row removed (Anthropic only)
                self.engine.gemini_entries = []
                self.engine.keys.update(gemini=None, gemini_free=None, gemini_paid=None)
            for e in merged:
                register_secret(e["key"])
            for gone in before - {e["key"] for e in merged}:
                invalidate_model_cache("gemini", key=gone)                               # only the removed key's cached model list
            self._persist_keys()
            return None
        if cmd == "delete_api_key":
            prov = args.get("provider")
            if prov == "gemini":                                                         # also clears the typed list (Rust `clear_gemini`)
                from .intelligence.llm_client import invalidate_model_cache

                gone = {e["key"] for e in self.engine.active_gemini_keys()}
                self.engine.gemini_entries = []
                self.engine.keys.update(gemini=None, gemini_free=None, gemini_paid=None)
                for k in gone:
                    invalidate_model_cache("gemini", key=k)
                self._persist_keys()
            elif prov == "anthropic":
                self.engine.keys["anthropic"] = None
                self._persist_keys()
            return None
        if cmd == "api_key_status":
            gem = self.engine.gemini_key_status()
            return {"gemini": bool(gem or any(self.engine.keys.get(k) for k in ("gemini", "gemini_free", "gemini_paid"))),
                    "anthropic": bool(self.engine.keys.get("anthropic")), "gemini_keys": gem}
        if cmd == "list_models":
            self.command({"type": "list_models", "id": args.get("requestId"), "provider": args.get("provider"),
                          "force_refresh": bool(args.get("forceRefresh")), "project_dir": args.get("projectDir"),
                          **self._key_field(args)})
            return None
        if cmd == "test_model":
            self.command({"type": "test_model", "id": args.get("requestId"), "provider": args.get("provider"),
                          "model_id": args.get("modelId"), "project_dir": args.get("projectDir"),
                          **self._key_field(args)})
            return None
        if cmd == "pick_folder":
            return native_dialogs.pick_folder()
        if cmd == "pick_videos":
            return native_dialogs.pick_files() or None
        if cmd in ("engine_status", "allow_shorts_library"):
            return None
        if cmd in ("engine_restart", "set_workspace", "watch_project", "reveal", "engine_send"):
            return None
        raise ValueError("unknown command")

    def command(self, obj: dict) -> None:
        obj = {**obj, "type": ALIASES.get(obj.get("type"), obj.get("type"))}
        cmd = m.COMMAND_ADAPTER.validate_python(obj)
        if cmd.type in ("init", "shutdown", "set_api_keys"):   # the Rust-only commands (proto.rs RUST_ONLY): the browser may not issue them
            return
        with self.dispatch:
            self.engine.handle(cmd)


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "PodcastStudioDev"

        def log_message(self, *a) -> None:                  # nothing is logged: URLs can carry paths, bodies can carry keys
            return

        # ---- guards
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{app.port}", f"localhost:{app.port}")

        def _origin(self) -> str | None:
            o = self.headers.get("Origin")
            mt = ORIGIN_RE.match(o) if o else None
            return o if mt and int(mt.group(2)) in (*UI_PORTS, app.port) else None

        def _guard(self) -> bool:
            o = self.headers.get("Origin")
            if not self._host_ok() or (o and not self._origin()):
                self._json(403, {"error": "forbidden"})
                return False
            return True

        def _cors(self) -> None:
            o = self._origin()
            if o:
                self.send_header("Access-Control-Allow-Origin", o)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, HEAD, OPTIONS")

        def _json(self, code: int, obj: object) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _body(self) -> dict | None:
            self.connection.settimeout(30)                   # a client that stalls mid-body must not hold a thread forever
            self.close_connection = True                     # error replies below leave the body unread: never reuse the socket
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                self._json(415, {"error": "json only"})
                return None
            try:
                n = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                self._json(413, {"error": "too large"})
                return None
            try:
                obj = json.loads(self.rfile.read(n).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._json(400, {"error": "bad json"})
                return None
            if not isinstance(obj, dict):
                self._json(400, {"error": "bad json"})
                return None
            self.close_connection = False
            return obj

        # ---- routes
        def do_OPTIONS(self) -> None:
            if not self._guard():
                return
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self) -> None:
            if not self._guard():
                return
            path = urlparse(self.path).path
            body = self._body()
            if body is None:
                return
            try:
                if path == "/send":
                    app.command(body)
                    self._json(200, {"ok": True})
                elif path in ("/native/pick-folder", "/native/pick-files"):
                    # a native window can only be opened by a request that passed the Host/Origin guards above (loopback pages only)
                    if path.endswith("folder"):
                        self._json(200, {"ok": True, "path": native_dialogs.pick_folder()})
                    else:
                        self._json(200, {"ok": True, "paths": native_dialogs.pick_files()})
                elif path == "/invoke":
                    args = body.get("args")
                    self._json(200, {"ok": True, "result": app.invoke(str(body.get("cmd")), args if isinstance(args, dict) else {})})
                else:
                    self._json(404, {"error": "not found"})
            except native_dialogs.DialogBusy:
                log("native", "picker refused: another dialog is open", level="WARN", path=self.path)
                self._json(409, {"error": "dialog_busy"})
            except native_dialogs.DialogUnavailable as e:
                log("native", "picker unavailable", level="ERROR", exc=e, path=self.path)
                self._json(501, {"error": "dialog_unavailable"})
            except NativeError as e:
                self._json(400, {"error": "invalid command", "message": str(e)})
            except (ValidationError, ValueError) as e:
                log("http", "invalid command", level="WARN", exc=e, path=self.path)
                self._json(400, {"error": "invalid command"})
            except Exception as e:                            # noqa: BLE001 - the browser gets no internals or values; the terminal gets everything (scrubbed)
                log("http", "request crashed", level="ERROR", exc=e, path=self.path)
                self._json(500, {"error": "internal"})

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            if not self._guard():
                return
            u = urlparse(self.path)
            if u.path == "/health":
                from . import hardware

                prof = hardware.cached()
                self._json(200, {"ok": True, "hardware": prof.model_dump() if prof else None})
            elif u.path == "/events":
                if self.command == "HEAD":
                    self._json(405, {"error": "GET only"})
                else:
                    self._events()
            elif u.path == "/media":
                self._media(parse_qs(u.query).get("path", [""])[0])
            else:
                self._json(404, {"error": "not found"})

        def _events(self) -> None:
            q = app.hub.subscribe()
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                while True:
                    try:
                        if getattr(q, "dead", False) and q.empty():
                            break
                        ev = q.get(timeout=15)
                        chunk = f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                    except queue.Empty:
                        if getattr(q, "dead", False):
                            break
                        chunk = ": keep-alive\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionError, OSError):
                pass
            finally:
                app.hub.unsubscribe(q)

        def _media(self, raw: str) -> None:
            p = media_path(raw, app.engine.connected)
            if p is None:
                self._json(404, {"error": "not found"})
                return
            size = p.stat().st_size
            rng = parse_range(self.headers.get("Range"), size)
            if rng == "bad":
                self.send_response(416)
                self._cors()
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            first, last = rng if isinstance(rng, tuple) else (0, size - 1)
            if isinstance(rng, tuple):
                last = min(last, first + RANGE_CAP - 1)
            length = last - first + 1 if size else 0
            self.send_response(206 if isinstance(rng, tuple) else 200)
            self._cors()
            self.send_header("Content-Type", MEDIA_TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            if isinstance(rng, tuple):
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.end_headers()
            if self.command == "HEAD" or not length:
                return
            try:
                with p.open("rb") as f:
                    f.seek(first)
                    left = length
                    while left > 0:
                        buf = f.read(min(CHUNK, left))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        left -= len(buf)
            except (BrokenPipeError, ConnectionError, OSError):
                self.close_connection = True                  # the player seeked away: normal

    return H


def make_server(port: int) -> tuple[ThreadingHTTPServer, App]:
    app = App(port)
    srv = ThreadingHTTPServer((BIND_HOST, port), make_handler(app))
    from . import hardware

    hardware.warm()                                           # GPU / encoder probe in the background, /health reads the cache
    srv.daemon_threads = True
    app.port = srv.server_address[1]                          # port 0 = pick a free one (tests)
    return srv, app


def main(port: int = 8765, workspace: str | None = None) -> int:
    srv, app = make_server(port)
    if workspace:
        app.command({"type": "workspace_connect", "id": "dev-ws", "path": workspace, "create_marker": True})
    print(f"סטודיו במהירות האור — שרת פיתוח מקומי על http://{BIND_HOST}:{app.port} (לא נגיש מהרשת). Ctrl+C לעצירה.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.engine.cancel_active()
        srv.server_close()
    return 0
