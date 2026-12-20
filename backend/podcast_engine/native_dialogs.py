"""Real Windows Explorer pickers for the browser dev bridge (`dev-server`). Dev/preview only: the desktop app uses Tauri's own dialogs.

The dialog is shown on the machine that runs the dev-server (loopback only, so that is the user's own desktop). Nothing the
browser sends reaches a shell: titles and file filters are constants, and the chosen paths come back as plain strings.

  1. `tkinter.filedialog` with a hidden, topmost root window (always present in a normal Python for Windows);
  2. PowerShell `System.Windows.Forms` dialogs when tkinter is unavailable (embedded / minimal Python).

Returns `[]` / `None` when the user cancels. Raises `DialogUnavailable` when neither method can show a window (headless).
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading

FOLDER_TITLE = "בחירת תיקיית עבודה"
FILES_TITLE = "בחירת קובצי וידאו"
VIDEO_EXTS = (".mp4", ".m4v", ".mov")
MAX_FILES = 50
_lock = threading.Lock()                         # one dialog at a time: a second click gets "busy", not a second window


class DialogUnavailable(RuntimeError):
    """No way to show a native window here (no display, no tkinter, no PowerShell)."""


class DialogBusy(RuntimeError):
    """Another dialog is already open."""


def _clean(paths: list[str]) -> list[str]:
    """Absolute, existing, NUL/control-free paths only; never more than MAX_FILES."""
    out: list[str] = []
    for p in paths:
        if not isinstance(p, str) or not p or any(ord(ch) < 32 for ch in p):
            continue
        p = os.path.normpath(p)
        if os.path.isabs(p) and os.path.exists(p):
            out.append(p)
    return out[:MAX_FILES]


def _tk(kind: str) -> list[str]:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)        # the dialog opens above the browser window, not behind it
        root.update()
        if kind == "folder":
            p = filedialog.askdirectory(parent=root, title=FOLDER_TITLE, mustexist=True)
            return [p] if p else []
        sel = filedialog.askopenfilenames(parent=root, title=FILES_TITLE,
                                          filetypes=[("וידאו", " ".join(f"*{e}" for e in VIDEO_EXTS)), ("כל הקבצים", "*.*")])
        return list(sel or [])
    finally:
        root.destroy()


_PS_FOLDER = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$f=New-Object System.Windows.Forms.FolderBrowserDialog;$f.Description='%s';"
              "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;"
              "if($f.ShowDialog($o) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;Write-Output $f.SelectedPath}") % FOLDER_TITLE
_PS_FILES = ("Add-Type -AssemblyName System.Windows.Forms;"
             "$f=New-Object System.Windows.Forms.OpenFileDialog;$f.Title='%s';$f.Multiselect=$true;"
             "$f.Filter='Video|*.mp4;*.m4v;*.mov|All|*.*';"
             "$o=New-Object System.Windows.Forms.Form;$o.TopMost=$true;"
             "if($f.ShowDialog($o) -eq 'OK'){[Console]::OutputEncoding=[Text.Encoding]::UTF8;$f.FileNames|ForEach-Object{Write-Output $_}}") % FILES_TITLE


def _powershell(kind: str) -> list[str]:
    script = _PS_FOLDER if kind == "folder" else _PS_FILES
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", script],
                           capture_output=True, timeout=600, check=False, creationflags=flags)
    except (OSError, subprocess.SubprocessError) as e:
        raise DialogUnavailable(str(e)) from e
    if r.returncode != 0:
        raise DialogUnavailable("powershell dialog failed")
    return [ln.strip() for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]


def _show(kind: str) -> list[str]:
    if not _lock.acquire(blocking=False):
        raise DialogBusy()
    try:
        try:
            return _clean(_tk(kind))
        except Exception:                                   # noqa: BLE001 - ImportError, TclError (no display), anything tk-specific
            if sys.platform != "win32":
                raise DialogUnavailable("tkinter unavailable") from None
        return _clean(_powershell(kind))
    finally:
        _lock.release()


def pick_folder() -> str | None:
    got = _show("folder")
    return got[0] if got else None


def pick_files() -> list[str]:
    return _show("files")
