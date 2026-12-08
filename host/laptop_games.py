"""Games planet GM2: games that run on the laptop, streamed to the phone like the Desktop planet.

A games.json entry with "exe" is a laptop game:
    {"name": "Hollow Knight", "exe": "D:/Games/Hollow Knight/hollow_knight.exe",
     "args": [], "cwd": null, "window": "Hollow Knight"}
"window" (optional) is a regular expression for the game's window title, for games whose window belongs to
another process than the one started (launchers). The game window is captured on its own (Windows Graphics
Capture by window handle), so it must be windowed or borderless full screen, not exclusive full screen.
The controller plugged into the laptop drives the game directly. Only processes started here are ever closed.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import re
import subprocess
import time
from pathlib import Path

try:
    import psutil
except ImportError:                       # the .venv has it; without it only the started process itself is matched
    psutil = None

user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindow.argtypes = [wt.HWND, ctypes.c_uint]
user32.GetWindow.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.IsIconic.argtypes = [wt.HWND]
GW_OWNER, SW_RESTORE = 4, 9

running: dict[str, subprocess.Popen] = {}      # game id -> the process started for it


def _title(h) -> str:
    n = user32.GetWindowTextLengthW(h)
    b = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, b, n + 1)
    return b.value


def _pid_of(h) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value


def _windows() -> list[tuple[int, int, str, int]]:
    """Visible top-level windows: (hwnd, pid, title, area)."""
    out = []

    def cb(h, _):
        if user32.IsWindowVisible(h) and not user32.GetWindow(h, GW_OWNER):
            r = wt.RECT()
            user32.GetWindowRect(h, ctypes.byref(r))
            area = max(0, r.right - r.left) * max(0, r.bottom - r.top)
            if area >= 200 * 150:
                out.append((int(h), _pid_of(h), _title(h), area))
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def _family(pid: int) -> set[int]:
    pids = {pid}
    if psutil:
        try:
            pids |= {c.pid for c in psutil.Process(pid).children(recursive=True)}
        except psutil.Error:
            pass
    return pids


def alive(gid: str) -> bool:
    p = running.get(gid)
    if p is None:
        return False
    if p.poll() is None:
        return True
    if psutil:                                  # a launcher that started the real game and quit
        try:
            return any(c.is_running() for c in psutil.Process(p.pid).children(recursive=True))
        except psutil.Error:
            return False
    return False


def start(g: dict) -> subprocess.Popen:
    if alive(g["id"]):
        return running[g["id"]]
    exe = Path(g["exe"])
    cwd = g.get("cwd") or str(exe.parent)
    p = subprocess.Popen([str(exe), *[str(a) for a in g.get("args") or []]], cwd=cwd,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    running[g["id"]] = p
    return p


def find_window(g: dict, timeout: float = 45.0) -> int | None:
    """The game's main window: the biggest visible window of its process (or its children), or the first whose
    title matches "window". Waits for it to appear."""
    try:
        pat = re.compile(g["window"], re.I) if g.get("window") else None
    except re.error:                                   # not a pattern (e.g. "C++ Game"): match the plain text
        pat = re.compile(re.escape(g["window"]), re.I)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        p = running.get(g["id"])
        fam = _family(p.pid) if p else set()
        wins = [w for w in _windows() if (pat.search(w[2]) if pat else w[1] in fam)]
        if wins:
            return _settled(max(wins, key=lambda w: w[3])[0])
        if p is not None and not alive(g["id"]) and not pat:
            return None
        time.sleep(0.5)
    return None


def _size(hwnd) -> tuple[int, int]:
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def _settled(hwnd: int, still: float = 1.0, longest: float = 6.0) -> int:
    """Wait until the window has kept its size for `still` seconds (at most `longest`): the capture keeps the
    size it starts with, so a game that resizes right after it opens showed up cropped or with a black strip."""
    end = time.monotonic() + longest
    last, since = _size(hwnd), time.monotonic()
    while time.monotonic() < end and user32.IsWindow(hwnd):
        time.sleep(0.2)
        now = _size(hwnd)
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= still:
            break
    return hwnd


def window_ok(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def focus(hwnd: int) -> None:
    """Bring the game to the front so it takes its input (Windows lets a background process do that right
    after a key press: a harmless Shift tap first. Not Alt: it put the game window into menu mode, where it
    stopped drawing and the stream froze on its first frame, 2026-11-22)."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.keybd_event(0x10, 0, 0, 0)
    user32.keybd_event(0x10, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)


def close(gid: str) -> bool:
    """Close a game started here (its window first, then the process tree)."""
    p = running.pop(gid, None)
    if p is None:
        return False
    if p.poll() is not None:                          # it already quit: its PID may belong to another program now
        return True
    procs = []
    if psutil:
        try:
            root = psutil.Process(p.pid)
            procs = [root, *root.children(recursive=True)]
        except psutil.Error:
            procs = []
    for h, pid, _, _ in _windows():
        if pid in {x.pid for x in procs} | {p.pid}:
            user32.PostMessageW(h, 0x0010, 0, 0)          # WM_CLOSE
    time.sleep(1.5)
    for x in procs or []:
        try:
            if x.is_running():
                x.kill()
        except Exception:
            pass
    if p.poll() is None:
        p.kill()
    return True
