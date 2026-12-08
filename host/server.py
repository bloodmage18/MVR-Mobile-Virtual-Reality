"""VR browser test (laptop side): a hidden Brave (a real window parked off-screen; --headless for the old
headless mode), streamed to a phone in a cardboard headset. Brave's own "Private window with Tor" works too.

    start.bat                      (or: python host/server.py)
    launchers/sign_in.bat          (or: server.py --login) sign in once in a normal Brave window

The phone opens https://<laptop-ip>:8443/?k=<key> (web/index.html, a WebGL page) and gets one
WebSocket, wss://<ip>:8443/ws/vr?k=<key>. The full protocol is DESIGN_V2.md section G:

Server -> phone
    binary  one JPEG screencast frame of the ACTIVE window (1280x720)
    {"t":"info",...,"tab","focus"} {"t":"tabs","active","max","list"} {"t":"kbd","open",...}
    {"t":"pad","s":"pad,<bits>,lx,ly,rx,ry,lt,rt" | "pad,none"}       laptop Xbox controller
    {"t":"video","state":"resolving"|"progress"|"ready"|"screen"|"error"|"exit", ...}
    {"t":"toast","text"}
Phone -> server
    ptr / click / scroll / key / text / nav (back|forward|reload|home|url) / tab (new|new_tor|switch|close)
    vr (enter|exit) / hello / caps / proj / vfail
Media (all need ?k=<key>): /media/<mid>/{v|a|f} (Range), /media/<mid>/{v|a}/index, /media/<mid>/mesh,
/media/<mid>.mp4 (= f).

When a video starts playing in the page, the server pauses it, looks it up with yt-dlp (kept in
memory, prefetched when a YouTube page opens) and the phone STREAMS the video and audio tracks
through /media (MSE, or two elements). Nothing is downloaded, except as a last resort. If nothing
works it sends "screen" (the live page on the cinema screen, sound on the laptop).
"""
from __future__ import annotations

import argparse
import array
import asyncio
import collections
import contextlib
import getpass
import hmac
import importlib.util
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote_plus, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"                     # your local data (git-ignored): Brave profile, caches, certificate, lists
PHONE_GAMES = ROOT / "phone_games"
WEB = HERE / "web"
PROFILE = DATA / "browser_profile"       # the browser's own profile (your sign-ins); P3: the current person's
MAIN_PROFILE = PROFILE                   # P3: the shared one from before profiles (the first admin's)
CACHE = DATA / "cache"
BRAVE = Path("C:/Program Files/BraveSoftware/Brave-Browser/Application/brave.exe")
HOME_URL = "https://www.youtube.com"
W, H = 1280, 720
MAX_FPS = 30.0
PROXY_MAX_SKIP = 48 * 1024 * 1024        # proxy: most bytes we read and drop for a site that ignores Range
MAX_TABS = 6                             # browser windows (F1)
CHUNK = 2 * 1024 * 1024                  # /media upstream: closed chunks of 2 MiB ...
PARALLEL_CHUNKS = 3                      # ... 3 in parallel per phone request ...
UPSTREAM_PER_MID = 4                     # ... at most 4 upstream connections per playback
MAX_RANGE = 16 * 1024 * 1024             # longest answer to bytes=a-b
OPEN_RANGE = 8 * 1024 * 1024             # answer to an open-ended bytes=a-
HEAD_BYTES = 262144                      # first bytes kept per track (index + 360/3D header read)
MEDIA_TTL = 6 * 3600
MEDIA_MAX = 40
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HEADLESS = False                         # --headless: the old mode (no real window, no Tor windows)
WIN_W, WIN_H = 1400, 900                 # real (off-screen) Brave windows: the page area is bigger than W/zoom x H/zoom
FREEZE = True                            # --no-freeze: keep background windows running
FREEZE_AFTER = 15.0                      # seconds after leaving a window before it is frozen
PERF_LOG = DATA / "perf.log"             # phone performance samples (JSON lines), see "perf" messages
AUDIO_CS = HERE / "audio_capture.cs"     # Round B1: Brave's sound -> the phone (built with Windows' own csc.exe)
AUDIO_EXE = CACHE / "audio_capture.exe"
AUDIO_FLAG = CACHE / "laptop_muted.flag" # exists while audio_capture has the laptop speakers muted
LAPTOP_SOUND = False                     # --laptop-sound: no sound on the phone, the laptop plays it (old way)
TOR_WAIT = 12.0                          # seconds Brave may take to open a Tor window after Alt+Shift+N

sys.path.append(str(PHONE_GAMES))        # pad_relay
sys.path.append(str(ROOT / "common"))    # certs, encoders, qsv_capture (zero-copy desktop capture)

try:    # module level: FastAPI reads the (string) annotations of the routes from these globals
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
except ImportError:                      # --login works without the web packages
    FastAPI = None


def _load_certs():
    """common/certs.py: the certificate (data/cert/), the LAN address and the /ca.crt download."""
    import certs
    return certs


LOG_RING: "collections.deque[tuple[int, str]]" = collections.deque(maxlen=800)   # the desktop app's log view
_log_seq = 0


def log(msg: str) -> None:
    global _log_seq
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    _log_seq += 1
    LOG_RING.append((_log_seq, line))
    print(line, flush=True)


# ================================================================ access key / folders
def lock_dir(path: Path) -> None:
    """Only the current Windows user may open this folder (it holds login cookies). Folder-level
    (OI)(CI) grant with inheritance removed; files inside inherit it (no /T: that breaks files)."""
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        return
    try:
        r = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{getpass.getuser()}:(OI)(CI)F", "/Q"],
                           capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        if r.returncode != 0:
            print(f"  (could not restrict {path}: {r.stdout.strip() or r.stderr.strip()})")
    except Exception as e:
        print(f"  (could not restrict {path}: {e})")


def profile_users(path: "Path | None" = None) -> list[tuple[int, str]]:
    """Brave processes (main process only) that use OUR profile (or `path`): [(pid, 'server'|'window')]."""
    out = []
    try:
        import psutil
    except ImportError:
        return out
    prof = str(path or PROFILE).lower().replace("/", "\\")
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if "brave" not in (p.info["name"] or "").lower():    # not this server (its --profile) or tor.exe
                continue
            cmd = " ".join(p.info["cmdline"] or []).lower().replace("/", "\\")
            if prof in cmd and "--type=" not in cmd:
                # a server's Brave always has a DevTools port (headless or the hidden off-screen window)
                out.append((p.pid, "server" if "--remote-debugging-port" in cmd else "window"))
        except Exception:
            pass
    return out


def profile_in_use() -> str | None:
    users = profile_users()
    if any(kind == "window" for _, kind in users):
        return "the sign-in Brave window (login.bat) is still open - close it first"
    if users:
        return "another VR browser server is still running (close its window first)"
    lock = PROFILE / "lockfile"
    if lock.exists():
        try:
            lock.unlink()
        except PermissionError:
            return "a Brave window is using data/browser_profile - close it first"
        except OSError:
            pass
    return None


def port_free(port: int, host: str = "0.0.0.0") -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ================================================================ browser helpers (from legacy/home_space/service/browser.py)
def normalize_url(text: str, current: str = "") -> str:
    t = (text or "").strip()
    if not t or t == "home":
        return HOME_URL
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", t) and not re.match(r"^[\w.-]+:\d+", t):
        return t
    if " " not in t and ("." in t or t.startswith("localhost") or re.match(r"^[\w.-]+:\d+", t)):
        return ("http://" if t.startswith(("localhost", "127.")) else "https://") + t
    return search_url(t, current)


def search_url(words: str, current: str = "") -> str:
    host = (urlparse(current).hostname or "").lower()
    if host == "youtube.com" or host.endswith(".youtube.com"):
        return "https://www.youtube.com/results?search_query=" + quote_plus(words)
    return "https://duckduckgo.com/?q=" + quote_plus(words)


# key -> (code, windowsVirtualKeyCode, text)
_KEYS: dict[str, tuple[str, int, str]] = {
    "Enter": ("Enter", 13, "\r"), "Backspace": ("Backspace", 8, ""), "Tab": ("Tab", 9, ""),
    "Escape": ("Escape", 27, ""), "Delete": ("Delete", 46, ""),
    "ArrowUp": ("ArrowUp", 38, ""), "ArrowDown": ("ArrowDown", 40, ""),
    "ArrowLeft": ("ArrowLeft", 37, ""), "ArrowRight": ("ArrowRight", 39, ""),
    "Home": ("Home", 36, ""), "End": ("End", 35, ""), "PageUp": ("PageUp", 33, ""),
    "PageDown": ("PageDown", 34, ""), " ": ("Space", 32, " "), "Space": ("Space", 32, " "),
    "f": ("KeyF", 70, "f"), "k": ("KeyK", 75, "k"), "m": ("KeyM", 77, "m"),
}


def key_events(key: str) -> list[dict]:
    if key not in _KEYS:
        return []
    code, vk, text = _KEYS[key]
    if key == "Space":
        key = " "
    down = {"type": "keyDown" if text else "rawKeyDown", "key": key, "code": code,
            "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
    if text:
        down["text"] = down["unmodifiedText"] = text
    return [down, {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}]


def kill_with_us(proc: subprocess.Popen) -> None:
    """Windows job object: the browser dies with this server even if the server is force-killed.
    (Shared with the yt-dlp/ffmpeg subprocesses, see video_resolve.add_to_job.)"""
    try:
        from video_resolve import add_to_job
        add_to_job(proc.pid)
    except Exception as e:
        log(f"[browser] job object not set ({e!r}); the browser may outlive a killed server")


# ================================================================ the hidden Brave window (Windows only)
# Brave runs as a NORMAL window (Brave's own "Private window with Tor" does not exist headless), parked far
# left of every monitor. It keeps rendering there (needs --disable-backgrounding-occluded-windows and must
# never be minimized: a minimized window sends 0 screencast frames), and CDP input reaches it.
def park_x() -> int:
    """Left edge for parked windows: left of every monitor (the virtual screen can start at negative x)."""
    try:
        import ctypes
        return min(-4000, int(ctypes.windll.user32.GetSystemMetrics(76)) - 4000)     # SM_XVIRTUALSCREEN
    except Exception:
        return -4000


class _Win:
    """ctypes helpers for Brave's top-level windows (taskbar hiding, Alt+Shift+N)."""
    GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        self.u = ctypes.windll.user32
        self.k = ctypes.windll.kernel32
        self.u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        self.u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        self.u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self.u.GetForegroundWindow.restype = wintypes.HWND
        self.u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
        self.u.GetAncestor.restype = wintypes.HWND
        self.u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        self.guard_moves = 0                                            # windows the guard pushed off

        class KI(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class INPUT(ctypes.Structure):
            class _U(ctypes.Union):
                _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]
        self.KI, self.INPUT = KI, INPUT

    def windows(self, pid: int) -> list[int]:
        """Visible top-level browser windows of the Brave process `pid`."""
        ct, wt, u = self.ct, self.wt, self.u
        out: list[int] = []

        @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def cb(h, _):
            p = wt.DWORD()
            u.GetWindowThreadProcessId(h, ct.byref(p))
            if p.value == pid and u.IsWindowVisible(h) and not u.GetWindow(h, 4):      # GW_OWNER: no bubbles
                c = ct.create_unicode_buffer(64)
                u.GetClassNameW(h, c, 64)
                if c.value == "Chrome_WidgetWin_1" and u.GetWindowTextLengthW(h) > 0:
                    out.append(h)
            return True
        u.EnumWindows(cb, 0)
        return out

    def off_taskbar(self, pid: int) -> int:
        """WS_EX_TOOLWINDOW on every Brave window (no taskbar button, not in Alt+Tab). The taskbar only
        notices a style change when the window is hidden and shown again (without activating it)."""
        n = 0
        for h in self.windows(pid):
            ex = self.u.GetWindowLongPtrW(h, self.GWL_EXSTYLE)
            if ex & self.WS_EX_TOOLWINDOW and not ex & self.WS_EX_APPWINDOW:
                continue
            self.u.ShowWindow(h, 0)                                    # SW_HIDE
            self.u.SetWindowLongPtrW(h, self.GWL_EXSTYLE, (ex | self.WS_EX_TOOLWINDOW) & ~self.WS_EX_APPWINDOW)
            self.u.ShowWindow(h, 4)                                    # SW_SHOWNOACTIVATE (never minimized)
            n += 1
        return n

    def on_screen(self, h: int) -> bool:
        return bool(self.u.MonitorFromWindow(h, 0))                     # MONITOR_DEFAULTTONULL

    def push_off(self, h: int, x: int) -> None:
        """Move a window that came up on a monitor (a bubble such as "Translate this page?", clamped onto the
        screen by Brave) back off-screen, without activating it."""
        self.u.SetWindowPos(h, 0, x, 0, 0, 0, 0x0001 | 0x0004 | 0x0010)     # NOSIZE | NOZORDER | NOACTIVATE

    def sweep(self, pid: int, x: int) -> int:
        """Every visible top-level window of `pid` (owned bubbles too) that is on a monitor -> off-screen."""
        ct, wt, u = self.ct, self.wt, self.u
        found: list[int] = []

        @ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def cb(h, _):
            p = wt.DWORD()
            u.GetWindowThreadProcessId(h, ct.byref(p))
            if p.value == pid and u.IsWindowVisible(h) and self.on_screen(h):
                found.append(h)
            return True
        u.EnumWindows(cb, 0)
        for h in found:
            self.push_off(h, x)
        return len(found)

    def start_guard(self, pid: int) -> None:
        """A WinEvent hook (own thread + message loop): the moment a top-level window of `pid` is shown or
        moved onto a monitor, it goes back off-screen, so nothing of the hidden Brave flashes on the laptop
        screen (the 1 s watchdog sweep is only the safety net)."""
        import threading
        self.stop_guard()
        ready = threading.Event()

        def run():
            ct, wt, u = self.ct, self.wt, self.u
            proto = ct.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)

            def cb(_hook, _ev, h, obj, child, _t, _ms):
                try:
                    # OBJID_WINDOW + CHILDID_SELF of a top-level window (GA_ROOT: GA_PARENT is the desktop)
                    if h and obj == 0 and child == 0 and u.GetAncestor(h, 2) == h and u.IsWindowVisible(h) \
                            and self.on_screen(h):
                        self.push_off(h, park_x())
                        self.guard_moves += 1
                except Exception:
                    pass
            self._guard_cb = proto(cb)                                  # keep a reference
            u.SetWinEventHook.restype = wt.HANDLE
            hooks = [u.SetWinEventHook(a, b, 0, self._guard_cb, pid, 0, 0)   # WINEVENT_OUTOFCONTEXT
                     for a, b in ((0x8002, 0x8002), (0x800B, 0x800B))]       # OBJECT_SHOW, OBJECT_LOCATIONCHANGE
            self._guard_tid = self.k.GetCurrentThreadId()
            ready.set()
            msg = wt.MSG()
            while u.GetMessageW(ct.byref(msg), 0, 0, 0) > 0:
                u.TranslateMessage(ct.byref(msg))
                u.DispatchMessageW(ct.byref(msg))
            for hk in hooks:
                if hk:
                    u.UnhookWinEvent(hk)
        threading.Thread(target=run, daemon=True, name="vrb-window-guard").start()
        ready.wait(2)

    def stop_guard(self) -> None:
        tid = getattr(self, "_guard_tid", 0)
        if tid:
            self.u.PostThreadMessageW(tid, 0x0012, 0, 0)                # WM_QUIT
            self._guard_tid = 0

    def _keys(self, seq: list[tuple[int, bool]]) -> int:
        arr = (self.INPUT * len(seq))(*[self.INPUT(type=1, ki=self.KI(vk, 0, 2 if up else 0, 0, 0)) for vk, up in seq])
        return self.u.SendInput(len(seq), arr, self.ct.sizeof(self.INPUT))

    def foreground(self, h: int) -> bool:
        """Make h the foreground window. Windows refuses SetForegroundWindow to a background process;
        attaching to the current foreground thread's input queue is the accepted way around that."""
        u = self.u
        if not h:
            return False
        if u.GetForegroundWindow() == h:
            return True
        u.SetForegroundWindow(h)
        if u.GetForegroundWindow() == h:
            return True
        fg = u.GetForegroundWindow()
        fgt = u.GetWindowThreadProcessId(fg, None) if fg else 0
        me = self.k.GetCurrentThreadId()
        attached = bool(fgt and fgt != me and u.AttachThreadInput(me, fgt, True))
        try:
            u.BringWindowToTop(h)
            u.SetForegroundWindow(h)
        finally:
            if attached:
                u.AttachThreadInput(me, fgt, False)
        return u.GetForegroundWindow() == h

    def tor_hotkey(self, pid: int) -> str | None:
        """Alt+Shift+N (Brave: New private window with Tor) into one of our Brave windows. The keys go to
        whatever window has the focus, so they are only sent while a Brave window of `pid` is in front.
        Ctrl+L first: with the focus in the address bar the web page in that window never gets the keys (a
        page could otherwise swallow Alt+Shift+N, or act on it). A blank helper window made with
        Target.createTarget does not work: Brave ignores Alt+Shift+N there (tested). The caller gives the
        focus back (restore_focus) once the Tor window is there. Returns None or why it failed."""
        wins = self.windows(pid)
        if not wins:
            return "no Brave window found"
        for h in wins[:2]:
            if not self.foreground(h):
                continue
            time.sleep(0.15)                                       # let Brave process the activation
            if self.u.GetForegroundWindow() != h:
                continue
            self._keys([(0x11, False), (0x4C, False), (0x4C, True), (0x11, True)])        # Ctrl+L
            time.sleep(0.15)
            self._keys([(0x12, False), (0x10, False), (0x4E, False), (0x4E, True), (0x10, True), (0x12, True)])
            return None
        return "Windows did not let the server bring Brave to the front"

    def focus_guard(self, pid: int) -> bool:
        """Our Brave windows are invisible, so they must never keep the foreground (a page going full screen
        activates its window; keys typed next would vanish into it). Remembers the user's last foreground
        window and gives it back when one of ours has taken it. True if it did."""
        u = self.u
        fg = u.GetForegroundWindow()
        if not fg:
            return False
        p = self.wt.DWORD()
        u.GetWindowThreadProcessId(fg, self.ct.byref(p))
        if p.value != pid:
            self._user_fg = fg
            return False
        prev = getattr(self, "_user_fg", 0)
        if prev and u.IsWindow(prev) and u.IsWindowVisible(prev):
            return self.foreground(prev)
        return False

    def restore_focus(self, prev: int, pid: int) -> None:
        """Give the focus back to the user's window if one of our invisible Brave windows has it now."""
        u = self.u
        if not prev or not u.IsWindow(prev):
            return
        fg = u.GetForegroundWindow()
        p = self.wt.DWORD()
        if fg:
            u.GetWindowThreadProcessId(fg, self.ct.byref(p))
        if fg == prev or (fg and p.value != pid):
            return                                                 # the user is already somewhere else
        u.GetWindowThreadProcessId(prev, self.ct.byref(p))
        if p.value != pid:
            self.foreground(prev)


_win: _Win | None = None


def win() -> _Win | None:
    global _win
    if _win is None and sys.platform == "win32":
        with contextlib.suppress(Exception):
            _win = _Win()
    return _win


# Injected into every frame: report <video> 'play' events through the __vrbPlay binding and text-field
# focus through __vrbFocus (input type only: never field values or names).
HOOK_JS = r"""
(() => {
  if (window.__vrbHooked) return;
  try { Object.defineProperty(window, '__vrbHooked', {value: true}); } catch (_) { return; }
  // The CDP bindings are globals any page script (or ad iframe) could call with forged data. Keep private
  // copies and remove the globals (this script runs before the page's own scripts). The server does not trust
  // the 'user' flag either: it uses its own record of phone input.
  let playB = null, focusB = null;
  const grab = () => {
    const nat = (f) => typeof f === 'function' && /\[native code\]/.test(Function.prototype.toString.call(f));
    if (!playB && nat(window.__vrbPlay)) { playB = window.__vrbPlay; try { delete window.__vrbPlay; } catch (_) {} }
    if (!focusB && nat(window.__vrbFocus)) { focusB = window.__vrbFocus; try { delete window.__vrbFocus; } catch (_) {} }
  };
  grab();
  let lastUser = 0;
  const mark = () => { lastUser = Date.now(); };
  addEventListener('pointerdown', mark, true);
  addEventListener('keydown', mark, true);
  const main = () => {
    let best = null, score = -1;
    for (const v of document.querySelectorAll('video')) {
      const r = v.getBoundingClientRect();
      const s = r.width * r.height + (v.paused ? 0 : 1e7);
      if (s > score) { score = s; best = v; }
    }
    return best;
  };
  const info = (v, kind) => v ? JSON.stringify({
    kind, page: location.href, top: window === window.top,
    src: String(v.currentSrc || v.src || '').slice(0, 4000),
    dur: isFinite(v.duration) ? v.duration : -1, t: v.currentTime || 0,
    w: v.videoWidth || 0, h: v.videoHeight || 0, muted: !!(v.muted || v.volume === 0),
    user: Date.now() - lastUser < 3000,
    ad: !!document.querySelector('.ad-showing, .ad-interrupting'),
    title: String(document.title || '').slice(0, 300),
    area: Math.round(v.getBoundingClientRect().width * v.getBoundingClientRect().height)
  }) : null;
  try {
    Object.defineProperty(window, '__vrbMain', {value: main});
    Object.defineProperty(window, '__vrbInfo', {value: () => info(main(), 'query')});
  } catch (_) {}
  // B2: the site's own full-screen button (also from inside an embedded player: the top document then has the
  // <iframe> as its fullscreenElement). Reported from the top document only; the phone shows the big screen.
  document.addEventListener('fullscreenchange', () => {
    grab();
    try { if (playB) playB(JSON.stringify({kind: 'fs', on: !!document.fullscreenElement, top: window === window.top,
          title: String(document.title || '').slice(0, 300)})); } catch (_) {}
  }, true);
  addEventListener('play', e => {
    const v = (e.composedPath && e.composedPath()[0]) || e.target;
    if (!(v instanceof HTMLVideoElement)) return;
    grab();
    try { if (playB) playB(info(v, 'play')); } catch (_) {}
  }, true);
  const editable = (el) => !!el && (el.isContentEditable || el.tagName === 'TEXTAREA' ||
    (el.tagName === 'INPUT' && !/^(button|submit|reset|checkbox|radio|range|color|file|image|hidden)$/i.test(el.type || '')));
  const kind = (el) => el.isContentEditable ? 'contenteditable' : el.tagName === 'TEXTAREA' ? 'textarea'
                       : String(el.type || 'text').toLowerCase();
  addEventListener('focusin', (e) => {
    const el = (e.composedPath && e.composedPath()[0]) || e.target;
    if (!editable(el)) return;
    grab();
    try { focusB && focusB(JSON.stringify({kind: 'focus', input: kind(el),
          mode: String(el.inputMode || ''), enter: String(el.enterKeyHint || ''),
          user: Date.now() - lastUser < 2000})); } catch (_) {}
  }, true);
  addEventListener('focusout', (e) => {
    const el = (e.composedPath && e.composedPath()[0]) || e.target;
    if (!editable(el)) return;
    grab();
    try { focusB && focusB(JSON.stringify({kind: 'blur'})); } catch (_) {}
  }, true);
})();
"""
# Screen mode in a real window: Element.requestFullscreen would move the hidden window onto the laptop's
# monitor, so the video (or the iframe that holds it) is made to fill the page with CSS instead.
# `this` = the element; on=false undoes it for the whole document.
PSEUDO_FS_FN = r"""function (on) {
  let st = document.getElementById('vrb-pfs');
  if (!on) {
    for (const e of document.querySelectorAll('[data-vrb-pfs],[data-vrb-pfa],[data-vrb-pfv]')) {
      e.removeAttribute('data-vrb-pfs'); e.removeAttribute('data-vrb-pfa'); e.removeAttribute('data-vrb-pfv'); }
    if (st) st.remove();
    return true;
  }
  if (!st) {
    st = document.createElement('style'); st.id = 'vrb-pfs';
    st.textContent = '[data-vrb-pfs]{position:fixed!important;left:0!important;top:0!important;right:0!important;' +
      'bottom:0!important;width:100vw!important;height:100vh!important;max-width:none!important;' +
      'max-height:none!important;margin:0!important;border:0!important;z-index:2147483647!important;' +
      'background:#000!important;object-fit:contain!important;transform:none!important}' +
      '[data-vrb-pfa]{z-index:2147483647!important;transform:none!important;filter:none!important;' +
      'contain:none!important;will-change:auto!important}' +
      '[data-vrb-pfv]{width:100%!important;height:100%!important;max-width:none!important;' +
      'max-height:none!important;object-fit:contain!important}' +
      'html,body{overflow:hidden!important;scrollbar-width:none!important}' +
      'html::-webkit-scrollbar,body::-webkit-scrollbar{display:none!important}';
    (document.head || document.documentElement).appendChild(st);
  }
  // A <video>: fill the page with its player (the wrapper the same size as the video, which holds the site's
  // own controls: play / pause, seek, volume), the way the site's own full-screen button would.
  let el = this;
  if (this.tagName === 'VIDEO') {
    const rv = this.getBoundingClientRect();
    for (let e = this.parentElement; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
      const r = e.getBoundingClientRect();
      if (!rv.width || Math.abs(r.width - rv.width) > rv.width * 0.03 + 4 ||
          Math.abs(r.height - rv.height) > rv.height * 0.2 + 8) break;
      el = e;
    }
    for (let e = this; e && e !== el; e = e.parentElement) e.setAttribute('data-vrb-pfv', '');   // + wrappers between
  }
  el.setAttribute('data-vrb-pfs', '');
  for (let e = el.parentElement; e; e = e.parentElement) e.setAttribute('data-vrb-pfa', '');
  return true;
}"""
# B2: the Fullscreen API, emulated in the page (normal windows only; every frame). A site's full-screen button
# makes its player fill the page and the site sees a normal full screen (fullscreenElement, fullscreenchange,
# its own exit button and Esc work). Brave itself never goes full screen: a real one is often refused for the
# hidden window ("not granted"), flashes on the laptop's monitor and takes the keyboard focus.
# Not in Tor windows: replaced built-in functions would make this setup recognisable to sites there.
FS_EMU_JS = r"""
(() => {
  if (window.__vrbFsEmu) return;
  try { Object.defineProperty(window, '__vrbFsEmu', {value: true}); } catch (_) { return; }
  const PFS = """ + PSEUDO_FS_FN + r""";
  let cur = null;
  const fire = (el) => {                     // like the real one: at the element, bubbling up to the document
    for (const n of ['fullscreenchange', 'webkitfullscreenchange'])
      try { el.dispatchEvent(new Event(n, {bubbles: true, composed: true})); } catch (_) {}
  };
  function enter() {
    const el = this;
    if (!(el instanceof Element)) return Promise.reject(new TypeError('Not an element'));
    if (cur === el) return Promise.resolve();
    PFS.call(document.documentElement, false);
    cur = el;
    PFS.call(el, true);
    setTimeout(() => fire(el), 0);
    return Promise.resolve();
  }
  function exit() {
    if (!cur) return Promise.reject(new TypeError('Document not active'));
    const el = cur; cur = null;
    PFS.call(document.documentElement, false);
    setTimeout(() => fire(el.isConnected ? el : document), 0);
    return Promise.resolve();
  }
  const def = (o, n, v) => { try { Object.defineProperty(o, n, {value: v, configurable: true, writable: true}); } catch (_) {} };
  const get = (o, n, f) => { try { Object.defineProperty(o, n, {get: f, configurable: true}); } catch (_) {} };
  def(Element.prototype, 'requestFullscreen', enter);
  def(Element.prototype, 'webkitRequestFullscreen', function () { enter.call(this); });
  def(Element.prototype, 'webkitRequestFullScreen', function () { enter.call(this); });
  def(Document.prototype, 'exitFullscreen', exit);
  def(Document.prototype, 'webkitExitFullscreen', function () { exit().catch(() => {}); });
  def(Document.prototype, 'webkitCancelFullScreen', function () { exit().catch(() => {}); });
  const curEl = () => (cur && cur.isConnected ? cur : null);
  get(Document.prototype, 'fullscreenElement', curEl);
  get(Document.prototype, 'webkitFullscreenElement', curEl);
  get(Document.prototype, 'webkitCurrentFullScreenElement', curEl);
  get(Document.prototype, 'fullscreen', () => !!curEl());
  get(Document.prototype, 'webkitIsFullScreen', () => !!curEl());
  get(Document.prototype, 'fullscreenEnabled', () => true);
  get(Document.prototype, 'webkitFullscreenEnabled', () => true);
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && cur) exit().catch(() => {}); }, true);
})();
"""
# the main <video> of a document (same rule as HOOK_JS main(); self-contained, so it also works where no hook ran)
MAIN_VIDEO_JS = ("(() => { let best = null, score = -1; for (const v of document.querySelectorAll('video')) {"
                 " const r = v.getBoundingClientRect(); const s = r.width * r.height + (v.paused ? 0 : 1e7);"
                 " if (s > score) { score = s; best = v; } } return best; })()")
VRB_WORLD = "vrb"                    # isolated JS world of the hooks in Tor windows
PAUSE_JS = "document.querySelectorAll('video').forEach(v => { try { v.pause(); } catch (_) {} }); true"


# ================================================================ CDP connection
class CDP:
    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.ws = None
        self.reader: asyncio.Task | None = None
        self.next_id = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.handlers: dict[str, object] = {}            # sessionId -> fn(sid, method, params)
        self.on_browser_event = None                     # fn(method, params)

    @property
    def alive(self) -> bool:
        return (self.proc is not None and self.proc.poll() is None and self.ws is not None
                and self.reader is not None and not self.reader.done())

    async def start(self, zoom: float = 1.0) -> None:
        from websockets.asyncio.client import connect
        if not BRAVE.is_file():
            raise RuntimeError(f"Brave not found at {BRAVE}")
        port = free_port()
        port_file = PROFILE / "DevToolsActivePort"
        port_file.unlink(missing_ok=True)
        common = [f"--remote-debugging-port={port}", f"--user-data-dir={PROFILE}",
                  f"--force-device-scale-factor={zoom:g}", "--no-first-run", "--no-default-browser-check", "--disable-default-apps",
                  "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
                  "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
                  "--hide-crash-restore-bubble"]
        startup = None
        if HEADLESS:
            args = [str(BRAVE), "--headless=new", f"--window-size={W},{H}", *common, "about:blank"]
        else:
            # a real window, created off-screen from the start (no flash), never activated, never minimized
            # --disable-backgrounding-occluded-windows keeps it rendering off-screen (no --disable-features
            # needed: keep Brave's own feature set, its Tor window depends on it).
            args = [str(BRAVE), f"--window-position={park_x()},0", f"--window-size={WIN_W},{WIN_H}",
                    *common, "about:blank"]
            if sys.platform == "win32":
                startup = subprocess.STARTUPINFO()
                startup.dwFlags |= 1                            # STARTF_USESHOWWINDOW
                startup.wShowWindow = 4                         # SW_SHOWNOACTIVATE: do not take the focus
        if not HEADLESS:
            # A Tor client that was killed (Brave force-closed) leaves its control port + auth cookie files.
            # Brave then reads the OLD cookie for the NEW Tor ("tor: control authentication failed" in Brave's
            # log) and the Tor window stays "Disconnected" for good. Brave is not running here: remove them.
            for f in ("controlport", "control_auth_cookie", "tor.pid"):
                with contextlib.suppress(OSError):
                    (PROFILE / "tor" / "watch" / f).unlink()
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW, startupinfo=startup)
        kill_with_us(self.proc)
        if not HEADLESS and win() is not None:
            win().start_guard(self.proc.pid)
        log(f"[browser] started {'headless Brave' if HEADLESS else 'Brave (hidden off-screen window)'} "
            f"pid {self.proc.pid} (DevTools on 127.0.0.1:{port})")
        deadline = time.monotonic() + 25
        url = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"Brave exited with code {self.proc.returncode} (profile in use?)")
            url = await asyncio.to_thread(_devtools_url, port)     # Brave writes no DevToolsActivePort
            if url:
                break
            await asyncio.sleep(0.2)
        if not url:
            raise RuntimeError("Brave did not open its DevTools port")
        self.ws = await connect(url, max_size=None, ping_interval=None, open_timeout=10)
        self.reader = asyncio.create_task(self._read())

    async def call(self, method: str, params: dict | None = None, session: str | None = None,
                   timeout: float = 30):
        if self.ws is None:
            raise RuntimeError("browser not running")
        self.next_id += 1
        mid = self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        msg = {"id": mid, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        try:
            await self.ws.send(json.dumps(msg))
            return await asyncio.wait_for(fut, timeout)
        finally:
            self.pending.pop(mid, None)

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self.pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(str(msg["error"].get("message"))))
                        else:
                            fut.set_result(msg.get("result", {}))
                    continue
                method, params = msg.get("method", ""), msg.get("params", {})
                sid = msg.get("sessionId")
                try:
                    if sid:
                        h = self.handlers.get(sid)
                        if h:
                            h(sid, method, params)
                    elif self.on_browser_event:
                        self.on_browser_event(method, params)
                except Exception as e:
                    log(f"[browser] event {method} handler error: {e!r}")
        except Exception as e:
            log(f"[browser] CDP connection closed: {e!r}")
        finally:
            for f in self.pending.values():
                if not f.done():
                    f.set_exception(RuntimeError("CDP connection lost"))
            self.pending.clear()

    async def stop(self) -> None:
        if win() is not None:
            win().stop_guard()
        if self.ws is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.call("Browser.close"), 3)
            with contextlib.suppress(Exception):
                await self.ws.close()
        if self.reader:
            self.reader.cancel()
        self.ws = self.reader = None
        self.handlers.clear()
        if self.proc is not None:
            proc, self.proc = self.proc, None
            await asyncio.to_thread(self._reap, proc)

    @staticmethod
    def _reap(proc: subprocess.Popen) -> None:
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            pass
        if proc.poll() is None:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)


# ================================================================ phone connections
MEDIA_KEY = ""                                    # P2: the server's internal key, put in links it sends (see Client.text)


class Client:
    def __init__(self, ws) -> None:
        self.ws = ws
        self.key = ws.query_params.get("k") or ""       # P2: this phone's own key (devices.py)
        self.device = "?"
        self.lock = asyncio.Lock()
        self.frame: bytes | None = None
        self.ev = asyncio.Event()
        self.alive = True
        self.ip = ws.client.host if ws.client else "?"
        self.frames = 0
        self.caps: dict | None = None             # G2 "caps" (sanitized)
        self.profile_id: str | None = None        # the profile THIS phone unlocked (PIN or token)
        self.caps_t = 0.0
        self.perf_logged = 0.0                    # Round A: last console [perf] line

    async def text(self, obj: dict) -> None:
        if not self.alive:
            return
        try:
            s = json.dumps(obj)
            if MEDIA_KEY and self.key and MEDIA_KEY in s:   # media / subtitle links: this phone's own key
                s = s.replace(MEDIA_KEY, self.key)
            async with self.lock:
                await asyncio.wait_for(self.ws.send_text(s), 10)
        except Exception:
            self.alive = False
            self.ev.set()

    def push_frame(self, data: bytes) -> None:
        self.frame = data                     # newest wins: a slow phone never builds a backlog
        self.ev.set()

    async def frame_loop(self) -> None:
        while self.alive:
            await self.ev.wait()
            self.ev.clear()
            data, self.frame = self.frame, None
            if data is None or not self.alive or self.profile_id is None:   # no profile chosen yet: Home only
                continue
            try:
                async with self.lock:
                    await asyncio.wait_for(self.ws.send_bytes(data), 10)
                self.frames += 1
            except Exception:
                self.alive = False

    async def pad_loop(self) -> None:
        import pad_relay
        seen, last = -1, 0.0
        while self.alive:
            ver, msg = pad_relay.relay.snapshot()
            now = time.monotonic()
            if ver != seen or now - last >= 0.5:
                await self.text({"t": "pad", "s": msg})
                seen, last = ver, now
            await asyncio.sleep(1 / 60)


# ================================================================ windows (tabs), DESIGN_V2 F
class Tab:
    def __init__(self, tid: str, target: str) -> None:
        self.id = tid                    # "1", "2", ... never reused in one server run
        self.target = target             # CDP targetId
        self.session = ""                # flat sessionId
        self.url = ""
        self.title = ""
        self.loading = False
        self.can_back = False
        self.focus: dict | None = None   # {"input","enter"} while a text field has focus
        self.focus_seq = 0
        self.kbd_click = -1.0            # last_click value that the last kbd open was sent for
        self.children: dict[str, str] = {}   # iframe sessionId -> url
        self.closing = False             # we asked Brave to close it
        self.ctx = ""                    # CDP browserContextId
        self.tor = False                 # Brave's "Private window with Tor" (its own browser context)
        self.tor_state = ""              # tor: "connecting" until a page loaded through Tor, then "ready"
        self.frozen = False              # Page.setWebLifecycleState frozen while in the background
        self.fit_w = 0                   # page wider than the page area: its CSS width (zoomed out to fit), else 0
        self.freeze_task: asyncio.Task | None = None


FOCUS_INPUTS = ("text", "search", "email", "url", "password", "tel", "number", "textarea", "contenteditable")
FOCUS_ENTER = ("search", "go", "send", "next", "done", "enter")
YT_COOKIE_URLS = ["https://www.youtube.com/", "https://m.youtube.com/", "https://music.youtube.com/"]
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _is_watch_url(url: str) -> bool:
    """A YouTube /watch, /shorts/<id> or youtu.be/<id> page (prefetch trigger, A4)."""
    from video_resolve import youtube_id
    if not youtube_id(url):
        return False
    u = urlparse(url)
    host = (u.hostname or "").lower()
    return host.endswith("youtu.be") or u.path == "/watch" or u.path.startswith("/shorts/")


# ================================================================ the browser + VR state
_beat = [0.0]


def _stack_sampler(main_id: int) -> None:
    """VRB_LAGTRACE=1: print where the event loop thread is while it is blocked (diagnostic)."""
    import traceback
    seen: dict[str, int] = {}
    while True:
        time.sleep(0.2)
        if _beat[0] and time.monotonic() - _beat[0] > 0.4:
            f = sys._current_frames().get(main_id)
            if f is not None:
                st = "".join(traceback.format_stack(f)[-6:])
                seen[st] = seen.get(st, 0) + 1
                if seen[st] in (1, 5, 20):
                    print(f"[lagtrace x{seen[st]}]\n{st}", flush=True)


async def _loop_lag_monitor() -> None:
    """Diagnostic: log when the event loop was blocked (everything, including yt-dlp pipes, stalls then)."""
    if os.environ.get("VRB_LAGTRACE"):
        import threading
        threading.Thread(target=_stack_sampler, args=(threading.get_ident(),), daemon=True).start()
    while True:
        _beat[0] = time.monotonic()
        t0 = time.monotonic()
        await asyncio.sleep(0.25)
        lag = time.monotonic() - t0 - 0.25
        if lag > 1.0:
            log(f"[loop] event loop was blocked for {lag:.1f}s")


def build_audio_helper() -> Path | None:
    """Compile audio_capture.cs with the C# compiler that ships with Windows (.NET Framework 4)."""
    try:
        if AUDIO_EXE.is_file() and AUDIO_EXE.stat().st_mtime >= AUDIO_CS.stat().st_mtime:
            return AUDIO_EXE
        if sys.getwindowsversion().build < 19041:
            log("[sound] Windows 10 2004 or newer is needed for the phone sound; it stays on the laptop")
            return None
        csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
        if not csc.is_file():
            log(f"[sound] C# compiler not found ({csc}); the sound stays on the laptop")
            return None
        CACHE.mkdir(exist_ok=True)
        r = subprocess.run([str(csc), "/nologo", "/optimize", f"/out:{AUDIO_EXE}", str(AUDIO_CS)],
                           capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
        if r.returncode != 0 or not AUDIO_EXE.is_file():
            log(f"[sound] could not build audio_capture.exe: {(r.stdout + r.stderr).strip()[:300]}")
            return None
        log("[sound] built cache/audio_capture.exe")
        return AUDIO_EXE
    except Exception as e:
        log(f"[sound] audio helper unavailable: {e!r}")
        return None


def repair_laptop_mute() -> None:
    """A crash while the phone had the sound left the laptop speakers muted: unmute them."""
    if not AUDIO_FLAG.exists():
        return
    exe = build_audio_helper()
    if exe:
        r = subprocess.run([str(exe), "--unmute"], capture_output=True, timeout=20, creationflags=NO_WINDOW)
        if r.returncode == 0:
            log("[sound] the laptop speakers were left muted by an earlier run: unmuted")
    AUDIO_FLAG.unlink(missing_ok=True)


# ================================================================ B3: the laptop's desktop (Home: Desktop planet)
DESK_FPS = 30
DESK_BITRATE = "8M"


class Desktop:
    """The laptop's real mouse and keyboard, driven from the phone while the desktop is on the big screen.
    Positions come as 0..1 of the primary monitor (the one that is captured)."""

    def __init__(self) -> None:
        import ctypes
        import ctypes.wintypes as wt
        self.ct, self.u = ctypes, ctypes.windll.user32

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                        ("dwExtraInfo", ctypes.c_size_t)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                        ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

        class INPUT(ctypes.Structure):
            _fields_ = [("type", wt.DWORD), ("u", _U)]
        self.KEYBDINPUT, self.MOUSEINPUT, self.INPUT = KEYBDINPUT, MOUSEINPUT, INPUT

    def _send(self, *inputs) -> None:
        arr = (self.INPUT * len(inputs))(*inputs)
        self.u.SendInput(len(inputs), arr, self.ct.sizeof(self.INPUT))

    def _mouse(self, flags: int, data: int = 0):
        i = self.INPUT(type=0)
        i.u.mi = self.MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
        return i

    def _key(self, vk: int, scan: int, flags: int):
        i = self.INPUT(type=1)
        i.u.ki = self.KEYBDINPUT(vk, scan, flags, 0, 0)
        return i

    def move(self, x: float, y: float) -> None:
        w, h = self.u.GetSystemMetrics(0), self.u.GetSystemMetrics(1)
        self.u.SetCursorPos(int(min(max(x, 0.0), 1.0) * (w - 1)), int(min(max(y, 0.0), 1.0) * (h - 1)))

    def click(self, x: float, y: float, right: bool = False) -> None:
        self.move(x, y)
        self._send(self._mouse(0x0008 if right else 0x0002), self._mouse(0x0010 if right else 0x0004))

    def wheel(self, x: float, y: float, dy: float) -> None:
        self.move(x, y)
        self._send(self._mouse(0x0800, int(-dy / 100 * 120)))      # page-style dy (px) -> wheel notches

    _EXT = {33, 34, 35, 36, 37, 38, 39, 40, 45, 46}                # PgUp..arrows, Ins, Del: extended keys

    def key(self, name: str) -> None:
        k = _KEYS.get(name)
        if not k:
            return
        vk = k[1]
        ext = 1 if vk in self._EXT else 0
        self._send(self._key(vk, 0, ext), self._key(vk, 0, ext | 2))

    def text(self, s: str) -> None:
        ev = []
        for ch in s:
            if ch in "\r\n":
                self.key("Enter")
                continue
            b = ch.encode("utf-16-le")
            for unit in (int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)):
                ev += [self._key(0, unit, 0x0004), self._key(0, unit, 0x0004 | 0x0002)]   # KEYEVENTF_UNICODE
        if ev:
            self._send(*ev)


def desktop_ffmpeg_cmd(ffmpeg: str, encoder: str, source: str | None = None, fps: int = 0) -> list[str]:
    """Windows Graphics Capture of the primary monitor (with the mouse pointer) -> H.264 in FLV on stdout.
    (Not Desktop Duplication: that fails with "Selected output not supported" when ffmpeg runs on the
    NVIDIA GPU of this hybrid laptop while the screen is on the Intel one.)
    qsv_zc = the capture stays on the Intel GPU into Quick Sync (~90% less ffmpeg CPU, 2026-11-21);
    other names (encoders.py) = the frames go through the CPU to that encoder (qsv, nvenc, amf, mf, x264).
    ws_desktop tries desk_encoder_chain() in order and moves on when one gives no frames."""
    fps = fps or DESK_FPS
    base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay"]
    src = source or f"gfxcapture=monitor_idx=0:capture_cursor=1:max_framerate={DESK_FPS}"   # GM2: a game window
    tail = ["-an", "-f", "flv", "-flvflags", "no_duration_filesize", "-flush_packets", "1", "pipe:1"]
    if encoder == "qsv_zc":
        import qsv_capture
        zc = qsv_capture.zero_copy_input(ffmpeg, src, max_width=1920)
        if not zc:
            return []
        return base + zc + ["-c:v", "h264_qsv", "-preset", "veryfast", "-profile:v", "main", "-bf", "0",
                            "-g", str(fps), "-async_depth", "1", "-b:v", DESK_BITRATE, "-maxrate", DESK_BITRATE,
                            *qsv_capture.RANGE_FIX] + tail
    import encoders
    cmd = base + ["-f", "lavfi", "-i", src]
    # any other encoders.py name (qsv, nvenc, amf, mf, x264): the frames go through the CPU to the encoder
    cmd += ["-vf", f"hwdownload,format=bgra,scale='min(1920,iw)':-2,format={encoders.pix_fmt(encoder)}",
            *encoders.args(encoder, fps, DESK_BITRATE)]
    return cmd + tail


SCREEN_FPS = 60           # S1: screen mode as H.264 (Brave's window), instead of the 30 fps JPEG screencast


def page_area(hwnd: int) -> tuple[dict, int, int] | None:
    """S1: where the web page sits inside a Brave window, in real pixels: (crop for gfxcapture, width, height).
    The page is Chrome's largest visible Chrome_RenderWidgetHostHWND child. Measured per-monitor DPI-aware
    (at 125% scaling the unaware numbers are 80% of the real ones and the crop misses the info bar).
    Found 2026-12-05: page.innerHeight/outerHeight are unreliable for the off-screen window."""
    import ctypes
    from ctypes import wintypes as wt
    u = ctypes.windll.user32
    with contextlib.suppress(Exception):
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))     # this thread only (a worker thread)
    if not u.IsWindow(hwnd):
        return None
    kids: list[tuple[int, int, int, int]] = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(h, _):
        b = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(h, b, 64)
        if b.value == "Chrome_RenderWidgetHostHWND" and u.IsWindowVisible(h):
            r = wt.RECT()
            u.GetWindowRect(h, ctypes.byref(r))
            kids.append((r.left, r.top, r.right, r.bottom))
        return True
    u.EnumChildWindows(hwnd, cb, 0)
    if not kids:
        return None
    k = max(kids, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    pt = wt.POINT(0, 0)
    u.ClientToScreen(hwnd, ctypes.byref(pt))
    cr = wt.RECT()
    u.GetClientRect(hwnd, ctypes.byref(cr))
    crop = {"left": k[0] - pt.x, "top": k[1] - pt.y, "right": pt.x + cr.right - k[2], "bottom": pt.y + cr.bottom - k[3]}
    crop = {a: max(0, v) for a, v in crop.items()}
    w, h = cr.right - crop["left"] - crop["right"], cr.bottom - crop["top"] - crop["bottom"]
    return (crop, w, h) if w > 64 and h > 64 else None


def _brave_window_moved(pid: int, min_top: int) -> int | None:
    """S1 helper: the Brave window whose top edge is at least min_top real pixels (the one just nudged;
    the parked ones sit at the top edge)."""
    import ctypes
    from ctypes import wintypes as wt
    w = win()
    if w is None:
        return None
    u = ctypes.windll.user32
    with contextlib.suppress(Exception):
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    for h in w.windows(pid):
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        if r.top >= min_top:
            return h
    return None


def desk_encoder_chain(ffmpeg: str) -> list[str]:
    """Desktop/Games encoders to try, best first: Quick Sync zero-copy, then every working encoder
    (encoders.py: Quick Sync, NVENC, AMF, Media Foundation, x264)."""
    import encoders
    found = encoders.available(ffmpeg)
    return (["qsv_zc"] if "qsv" in found else []) + found


def flv_h264_reader(proc: subprocess.Popen, emit) -> None:
    """Thread: FLV tags from ffmpeg -> emit(kind, payload): 0 = avcC config, 1 = keyframe, 2 = delta,
    None = end. (Same framing as streaming/hmd_bridge.py.)"""
    out = proc.stdout

    def rd(n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            c = out.read(n - len(buf))
            if not c:
                raise EOFError
            buf += c
        return bytes(buf)
    try:
        head = rd(9)
        if head[:3] != b"FLV":
            raise EOFError
        rd(max(int.from_bytes(head[5:9], "big") - 9, 0) + 4)
        while True:
            tag = rd(11)
            size = int.from_bytes(tag[1:4], "big")
            body = rd(size)
            rd(4)
            if tag[0] & 0x1F != 9 or size < 5 or body[0] & 0x0F != 7:
                continue
            if body[1] == 0:
                emit(0, body[5:])
            elif body[1] == 1 and len(body) > 5:
                emit(1 if body[0] >> 4 == 1 else 2, body[5:])
    except (EOFError, ValueError, OSError):
        pass
    finally:
        emit(None, b"")


class AudioPipe:
    """Round B1: Brave's sound (only Brave's process tree, Windows process loopback) -> every /ws/audio phone.
    Runs while at least one phone listens; the laptop speakers are muted meanwhile (restored when it stops,
    also when this server dies: the helper sees its stdin close)."""
    CHUNK = 48000 * 4 // 50                            # 20 ms of 48 kHz stereo 16-bit

    def __init__(self, vb: "VRBrowser") -> None:
        self.vb = vb
        self.listeners: set[asyncio.Queue] = set()
        self.proc: subprocess.Popen | None = None
        self.pid = 0
        self.exe: Path | None = None
        self.tried = False
        self.loop: asyncio.AbstractEventLoop | None = None

    def add(self, q: asyncio.Queue) -> None:
        self.listeners.add(q)
        self.ensure()

    def remove(self, q: asyncio.Queue) -> None:
        self.listeners.discard(q)
        if not self.listeners:
            self.stop()

    def _brave_pid(self) -> int:
        p = self.vb.cdp.proc
        return p.pid if p is not None and p.poll() is None else 0

    def ensure(self) -> None:
        """Start (or restart after a Brave restart) the capture while phones listen."""
        if LAPTOP_SOUND or not self.listeners:
            return
        desk = self.vb.mode == "desktop"                # the desktop: every laptop sound, not only Brave's
        pid = -1 if desk else self._brave_pid()
        if self.proc is not None and self.proc.poll() is None and pid == self.pid:
            return
        if getattr(self, "switching", False):
            return
        if self.proc is not None and self.proc.poll() is None and pid:
            # switching Brave <-> desktop sound: the old helper must restore the speakers BEFORE the new one
            # checks and mutes them (otherwise the new one sees "already muted" and the laptop plays along)
            import threading
            old, self.proc, self.pid, self.switching = self.proc, None, 0, True
            loop = asyncio.get_running_loop()

            def wait_then() -> None:
                with contextlib.suppress(Exception):
                    old.stdin.close()
                try:
                    old.wait(3)
                except Exception:
                    old.kill()
                    repair_laptop_mute()
                self.switching = False
                with contextlib.suppress(RuntimeError):
                    loop.call_soon_threadsafe(self.ensure)
            threading.Thread(target=wait_then, daemon=True).start()
            return
        self.stop()
        if not pid:
            return
        if not self.tried:
            self.tried = True
            self.exe = build_audio_helper()
        if not self.exe:
            return
        import threading
        self.loop = asyncio.get_running_loop()
        try:
            proc = subprocess.Popen([str(self.exe), "0" if desk else str(pid), "--mute", str(AUDIO_FLAG),
                                     *(["--all"] if desk else [])], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        except OSError as e:
            log(f"[sound] could not start the capture: {e!r}")
            self.exe = None
            return
        self.proc, self.pid = proc, pid
        threading.Thread(target=self._read, args=(proc,), daemon=True, name="vrb-audio").start()
        threading.Thread(target=self._errors, args=(proc,), daemon=True, name="vrb-audio-err").start()

    def _read(self, proc: subprocess.Popen) -> None:
        f, loop = proc.stdout, self.loop
        while True:
            b = f.read(self.CHUNK)
            if not b:
                break
            a = array.array("h", b[: len(b) // 2 * 2])
            if not a or (max(a) <= 2 and min(a) >= -2):  # silence (Windows adds +-1 dither): send nothing
                continue
            with contextlib.suppress(RuntimeError):    # loop closed at shutdown
                loop.call_soon_threadsafe(self._fan, b)

    @staticmethod
    def _errors(proc: subprocess.Popen) -> None:
        for line in proc.stderr:
            t = line.decode("utf-8", "replace").strip()
            if t:
                log(f"[sound] {t.replace('audio_capture: ', '')}"[:200])

    def _fan(self, b: bytes) -> None:
        for q in list(self.listeners):
            if q.full():                               # a slow phone: drop its oldest chunk, not everyone's
                with contextlib.suppress(asyncio.QueueEmpty):
                    q.get_nowait()
            q.put_nowait(b)

    def stop(self) -> None:
        p, self.proc, self.pid = self.proc, None, 0
        if p is None or p.poll() is not None:
            return

        def close() -> None:                           # stdin EOF = the helper unmutes the speakers and exits
            with contextlib.suppress(Exception):
                p.stdin.close()
            try:
                p.wait(3)
            except Exception:
                p.kill()
                repair_laptop_mute()
        import threading
        threading.Thread(target=close, daemon=True).start()


class VRBrowser:
    def __init__(self, token: str, zoom: float) -> None:
        from video_resolve import Resolver
        self.token = token
        self.zoom = zoom
        self.cdp = CDP()
        self.audio = AudioPipe(self)
        self._cpu_procs: dict[int, object] = {}       # psutil.Process cache for the Brave CPU figure
        self._cpu_all: dict[int, object] = {}         # same, for every process (perf.log srv_cpu / ff_cpu / top)
        self.resolver = Resolver()
        self.clients: set[Client] = set()
        self.media: dict[str, dict] = {}               # mid -> {"v","a"} | {"f"} (+ "_t", "_mesh", ...)
        self.tabs: dict[str, Tab] = {}                 # insertion order = strip order
        self.active = ""
        self.sess_tab: dict[str, Tab] = {}             # page AND iframe sessions -> their tab
        self.frame_tab: dict[str, Tab] = {}            # iframe targetId -> its tab (popup openers)
        self.next_tab = 1
        self._none = Tab("", "")                       # stands in while no tab exists
        self.sent_info: dict | None = None
        self.sent_tabs: dict | None = None
        self.casting = False
        self.slot: dict | None = None
        self.pump: asyncio.Task | None = None
        self.last_frame_t = 0.0
        self.last_jpeg: bytes | None = None
        self.ua = ""
        self.mode = "browse"                          # browse | resolving | vr | screen
        self.video_msg: dict | None = None            # last "ready"/"screen" message (for reconnects)
        self.video_session = ""
        self.fs_screen = False                        # screen mode because the site went full screen (B2)
        self.hist_src: tuple[str, str] | None = None  # T2: what the next "ready" video is (gallery file)
        self.hist_key: str | None = None              # T2: the library entry of the video playing now
        self.subs_next: list[dict] | None = None      # T3: subtitle tracks of the next "ready" video
        self.phone_ui = "browser"                     # what the phone shows: browser / home / theater / gallery
        self.profile_id = None                        # P1: the profile the phone chose (profiles.py)
        self.fresh_start = False                      # P3: the next start opens the home page (another person)
        self.hold_browser = 0                         # P3: >0 = Brave is stopped on purpose (switch / sign-in)
        self.switch_lock = asyncio.Lock()
        self.signing = None                           # P3: profile id whose sign-in window is open on the laptop
        self._set_profile_files(None)
        self.desk_game: dict | None = None            # GM2: the laptop game streamed instead of the whole desktop
        self.scr_hwnd: dict[str, int] = {}            # S1: Brave window per target (screen mode as H.264)
        self.scr_last = 0.0                           # S1: when the last H.264 screen frame went out
        self.desk: "Desktop | None" = None             # B3: the laptop's mouse / keyboard while on the desktop
        self.fs_ignore_off = 0.0                      # Tor: our own exitFullscreen (real -> page-filling) until then
        self.resolve_task: asyncio.Task | None = None
        self.resolve_key = ""                         # which video the running resolve is for
        self.resolve_top = ""                         # top page URL when it started
        self.resolve_title = ""
        self.suppress_until = 0.0
        self.last_click = 0.0                         # last phone click / key / text (monotonic)
        self.click_url = ""                           # the page that click was on
        self.adopted: set[str] = set()                # popup targets already handled
        self.issued_vids: set[str] = set()            # "vid" keys sent in "ready" (G2 proj check)
        self.cur_play: dict | None = None             # what the current "ready" was built from (vfail rung)
        self.lock = asyncio.Lock()
        self.main_ctx = ""                            # browserContextId of the normal (signed-in) profile
        self.tor_wanted = 0                           # Tor windows asked for (Alt+Shift+N sent) and not arrived yet
        self.tor_wanted_until = 0.0
        self.tor_arrived: asyncio.Event = asyncio.Event()
        self.tor_busy = False

    # ---------------------------------------------------------------- active-tab shortcuts (v1 names)
    @property
    def tab(self) -> Tab:
        return self.tabs.get(self.active) or self._none

    @property
    def target(self) -> str:
        return self.tab.target

    @property
    def session(self) -> str:
        return self.tab.session

    @property
    def children(self) -> dict[str, str]:
        return self.tab.children

    @property
    def url(self) -> str:
        return self.tab.url

    @url.setter
    def url(self, v: str) -> None:
        self.tab.url = v

    @property
    def title(self) -> str:
        return self.tab.title

    @title.setter
    def title(self, v: str) -> None:
        self.tab.title = v

    @property
    def loading(self) -> bool:
        return self.tab.loading

    @property
    def can_back(self) -> bool:
        return self.tab.can_back

    # ---------------------------------------------------------------- browser life
    async def start(self) -> None:
        if not getattr(self, "_lag_task", None):
            self._lag_task = asyncio.create_task(_loop_lag_monitor())
        async with self.lock:
            await self._start()

    async def _start(self) -> None:
        # never reopen a Tor window's page: the restarted window is the normal profile (real IP, cookies)
        last = self.url if self.url.startswith("http") and not self.tab.tor else ""
        if self.fresh_start:                         # P3: another person's browser: start at the home page
            last, self.fresh_start = "", False
        await self.cdp.stop()
        self.tabs.clear()
        self.sess_tab.clear()
        self.frame_tab.clear()
        self.active = ""
        self.casting = False
        self.sent_tabs = None
        self.tor_wanted = 0
        # the new Brave's default browser context has a new id: until it is known, no target may be taken
        # for a Tor window (a stale id made every normal window look like a stray private one -> closed)
        self.main_ctx = ""
        self.cdp.on_browser_event = self._browser_event
        await self.cdp.start(max(0.5, min(3.0, self.zoom)))   # screencast frames are then 1280x720 real pixels
        await self.cdp.call("Target.setDiscoverTargets", {"discover": True})
        ver = await self.cdp.call("Browser.getVersion")
        self.ua = str(ver.get("userAgent", "")).replace("HeadlessChrome", "Chrome")
        tab = await self._open_tab("about:blank", activate=False)
        self.main_ctx = tab.ctx
        # the first about:blank page Brave opens by itself is not needed
        with contextlib.suppress(Exception):
            for t in (await self.cdp.call("Target.getTargets"))["targetInfos"]:
                if t.get("type") == "page" and t["targetId"] != tab.target:
                    self.adopted.add(t["targetId"])
                    await self.cdp.call("Target.closeTarget", {"targetId": t["targetId"]})
        await self._activate(tab)
        self.go(last or HOME_URL)

    async def _open_tab(self, url: str, target_id: str | None = None, activate: bool = True,
                        tor: bool = False) -> Tab:
        """F2: a new window (target_id None) or an adopted popup / Tor window target, with the v1 per-page setup."""
        created = target_id is None
        if created:
            params = {"url": "about:blank", "newWindow": True, "width": W, "height": H}
            if not HEADLESS:
                params.update(left=park_x(), top=0, width=WIN_W, height=WIN_H)
            r = await self.cdp.call("Target.createTarget", params)
            target_id = r["targetId"]
        self.adopted.add(target_id)
        tab = Tab(str(self.next_tab), target_id)
        self.next_tab += 1
        tab.url = url or "about:blank"
        tab.tor = tor
        tab.tor_state = "connecting" if tor else ""
        self.tabs[tab.id] = tab
        if not HEADLESS:
            await self._park(target_id)
        try:
            r = await self.cdp.call("Target.attachToTarget", {"targetId": target_id, "flatten": True})
            s = tab.session = r["sessionId"]
            self.sess_tab[s] = tab
            self.cdp.handlers[s] = self._event
            await self.cdp.call("Page.enable", session=s)
            # No Network.enable: nothing here uses Network events, and getCookies / setUserAgentOverride work
            # without it (tested 2026-11-21). It made Brave send ~60 events/s per page to Python and buffer
            # response bodies (likely part of Brave's 1 -> 2.4 GB growth). See docs/PERF_REVIEW.md.
            if HEADLESS:        # a real window already sends Brave's own user agent (and client hints)
                await self.cdp.call("Network.setUserAgentOverride", {"userAgent": self.ua}, session=s)
            await self.cdp.call("Emulation.setFocusEmulationEnabled", {"enabled": True}, session=s)
            await self._metrics(s)
            await self._hook(s, tor)
            await self.cdp.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True,
                                                         "flatten": True}, session=s)
        except Exception:
            self.tabs.pop(tab.id, None)
            if tab.session:
                self.sess_tab.pop(tab.session, None)
                self.cdp.handlers.pop(tab.session, None)
            with contextlib.suppress(Exception):
                await self.cdp.call("Target.closeTarget", {"targetId": target_id})
            raise
        if created and url and url != "about:blank":          # an adopted popup navigates by itself
            r = await self._safe("Page.navigate", {"url": url}, session=tab.session)
            if r and r.get("errorText"):
                log(f"[browser] navigate {self._lurl(tab, url)}: {r['errorText']}")
        with contextlib.suppress(Exception):
            info = (await self.cdp.call("Target.getTargetInfo", {"targetId": target_id}, timeout=5))["targetInfo"]
            tab.url = info.get("url") or tab.url
            tab.title = info.get("title") or ""
            tab.ctx = info.get("browserContextId") or ""
        if activate:
            await self._activate(tab)
        self._send_tabs()
        log(f"[tabs] {'Tor window' if tor else 'window'} {tab.id} opened ({len(self.tabs)} open)")
        return tab

    def _lurl(self, tab: "Tab | None", url: str, n: int = 100) -> str:
        """A URL for the log: never one of a Tor window (privacy rule: Tor browsing is not written anywhere)."""
        if tab is not None and tab.tor:
            return "<Tor window>"
        return str(url)[:n]

    def _css_size(self, tab: "Tab | None") -> tuple[float, float]:
        """The page area in CSS pixels: W/zoom x H/zoom, or wider when the page needs it (fit_w)."""
        z = max(0.5, min(3.0, self.zoom))
        cw = tab.fit_w if tab is not None and tab.fit_w else W / z
        return cw, cw * H / W

    async def _metrics(self, s: str) -> None:
        """The page area the phone sees: W x H screencast pixels (W/zoom x H/zoom CSS pixels, or a page that is
        wider than that, zoomed out to fit its width)."""
        cw, ch = self._css_size(self.sess_tab.get(s))
        await self.cdp.call("Emulation.setDeviceMetricsOverride", {
            "width": round(cw), "height": round(ch), "deviceScaleFactor": W / round(cw), "mobile": False}, session=s)

    async def _fit_width(self, tab: "Tab") -> None:
        """A page laid out wider than the page area (Bilibili needs ~1100 CSS px, the area is 1024): the right
        part was cut off behind a sideways scrollbar. Zoom out just enough to fit (at most 1.6x wider)."""
        await asyncio.sleep(1.0)
        if tab.tor or tab.fit_w or not tab.session or self.mode == "screen" or tab.id not in self.tabs:
            return
        r = await self._safe("Runtime.evaluate", {"expression": "Math.max(document.documentElement.scrollWidth,"
                             " document.body ? document.body.scrollWidth : 0)", "returnByValue": True},
                             session=tab.session, timeout=3)
        try:
            sw = int(((r or {}).get("result") or {}).get("value") or 0)
        except (TypeError, ValueError):
            return
        base = round(W / max(0.5, min(3.0, self.zoom)))
        if sw > base * 1.02:
            tab.fit_w = min(sw + 16, round(base * 1.6))        # + the vertical scrollbar's width
            with contextlib.suppress(Exception):
                await self._metrics(tab.session)
            log(f"[web] page {sw} px wide (area {base}): zoomed out to fit")

    async def _safe_metrics(self, s: str) -> None:
        with contextlib.suppress(Exception):
            await self._metrics(s)

    async def _refit(self, tab: "Tab") -> None:
        """After a real full screen (Tor windows): the window back in its parked place and size, and the page
        area re-set (a full screen leaves the picture bigger than the page: the page in one corner)."""
        for delay in (0.5, 1.0):
            await asyncio.sleep(delay)
            if tab.id not in self.tabs or not tab.session:
                return
            await self._park(tab.target, sweep=False)
            with contextlib.suppress(Exception):
                await self._metrics(tab.session)

    async def _park(self, target_id: str, sweep: bool = True) -> None:
        """Keep the real Brave window of a target off-screen (never minimized: that stops the screencast)."""
        try:
            w = await self.cdp.call("Browser.getWindowForTarget", {"targetId": target_id}, timeout=5)
            b = w.get("bounds") or {}
            state = b.get("windowState", "normal")
            if state == "fullscreen":
                # a page's own fullscreen (YouTube's f key, a double-click on a player): Brave put the window
                # on a monitor and the window guard pushed it straight back. Ending it here would also end the
                # page's fullscreen; leaving it lets Brave restore the parked bounds when the page exits it.
                pass
            else:
                if state != "normal":
                    await self.cdp.call("Browser.setWindowBounds", {"windowId": w["windowId"],
                                                                    "bounds": {"windowState": "normal"}}, timeout=5)
                x = park_x()          # every time: a monitor attached on the left moves the virtual screen
                if (b.get("left"), b.get("top"), b.get("width"), b.get("height")) != (x, 0, WIN_W, WIN_H):
                    await self.cdp.call("Browser.setWindowBounds", {"windowId": w["windowId"], "bounds": {
                        "left": x, "top": 0, "width": WIN_W, "height": WIN_H}}, timeout=5)
        except Exception:
            pass                       # the target is already gone, or not a window of its own
        if sweep:
            asyncio.create_task(self._off_taskbar())

    async def _off_taskbar(self) -> None:
        w = win()
        if HEADLESS or w is None or self.cdp.proc is None:
            return
        with contextlib.suppress(Exception):
            await asyncio.to_thread(w.off_taskbar, self.cdp.proc.pid)
            n = await asyncio.to_thread(w.sweep, self.cdp.proc.pid, park_x())
            if n:
                log(f"[browser] moved {n} Brave window(s) that had come onto the screen back off-screen")

    async def new_tor_tab(self) -> Tab | None:
        """{"t":"tab","action":"new_tor"}: Brave's own "New private window with Tor" (Alt+Shift+N; CDP cannot
        create targets in that browser context). The window shows up as a new page target in its own browser
        context (_browser_event adopts it). Counts towards MAX_TABS."""
        if HEADLESS:
            await self.toast("Tor windows need the normal mode (the server was started with --headless)")
            return None
        w = win()
        if w is None or self.cdp.proc is None:
            await self.toast("Tor windows only work on Windows")
            return None
        if len(self.tabs) + self.tor_wanted >= MAX_TABS:
            await self.toast(f"Up to {MAX_TABS} windows: close one first")
            return None
        n0 = len([t for t in self.tabs.values() if t.tor])
        pid = self.cdp.proc.pid
        prev = w.u.GetForegroundWindow()          # the user's window: it gets the focus back afterwards
        self.tor_wanted += 1
        try:
            for attempt in range(2):
                self.tor_wanted_until = time.monotonic() + TOR_WAIT + 2
                self.tor_arrived.clear()
                err = await asyncio.to_thread(w.tor_hotkey, pid)
                if err:
                    log(f"[tabs] Tor window: {err}")
                else:
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(self.tor_arrived.wait(), TOR_WAIT)
                tors = [t for t in self.tabs.values() if t.tor]
                if len(tors) > n0:
                    return tors[-1]
                log(f"[tabs] no Tor window after Alt+Shift+N (attempt {attempt + 1})")
            self.tor_wanted = max(0, self.tor_wanted - 1)
            await self.toast("Brave did not open a Tor window (is Tor disabled in Brave's settings?)")
            return None
        finally:
            # Brave activates the new Tor window some time after the keys: only then give the focus back
            await asyncio.sleep(0.3)
            with contextlib.suppress(Exception):
                await asyncio.to_thread(w.restore_focus, prev, pid)

    async def _new_tor_task(self) -> None:
        self.tor_busy = True
        try:
            await self.new_tor_tab()
        except Exception as e:
            log(f"[tabs] Tor window failed: {e!r}")
        finally:
            self.tor_busy = False

    async def _adopt_tor(self, tid: str, url: str) -> None:
        try:
            tab = await self._open_tab(url or "about:blank", target_id=tid, tor=True)
        except Exception as e:
            log(f"[tabs] could not adopt the Tor window: {e!r}")
            return
        finally:
            self.tor_arrived.set()
        if any(t.tor and t.tor_state == "ready" for t in self.tabs.values()):
            tab.tor_state = "ready"                    # Tor is already up (one Tor process for all Tor windows)
            self._send_tabs()
            await self.toast("Tor window opened")
            return
        await self.toast("Tor window: connecting to Tor (can take 10-30 s the first time)")
        asyncio.create_task(self._tor_watch(tab))

    async def _tor_watch(self, tab: Tab) -> None:
        """'connecting' until Brave's Tor start page says "Tor connected successfully" or any http(s) page
        loaded in the window (_tor_ready from frameStoppedLoading). Brave starts Tor when the window opens;
        nothing is requested or navigated here."""
        js = ("(() => { const f = (n) => { let t = ''; for (const e of n.querySelectorAll('*')) if (e.shadowRoot) "
              "t += ' ' + f(e.shadowRoot); return ((n.body || n).innerText || '') + t; }; return f(document); })()")
        end = time.monotonic() + 600
        while tab.id in self.tabs and tab.tor_state == "connecting" and time.monotonic() < end:
            if tab.session and not tab.url.startswith("http"):
                r = await self._safe("Runtime.evaluate", {"expression": js, "returnByValue": True},
                                     session=tab.session, timeout=5)
                text = str(((r or {}).get("result") or {}).get("value") or "")
                if re.search(r"tor connected|(?<!dis)connected to tor", text, re.I):      # Brave's Tor start page
                    self._tor_ready(tab)
                    break
            await asyncio.sleep(1.5)

    def _tor_ready(self, tab: Tab) -> None:
        if tab.tor and tab.tor_state != "ready":
            tab.tor_state = "ready"
            log(f"[tabs] Tor window {tab.id}: connected")
            self._send_tabs()
            if tab.id == self.active:
                asyncio.create_task(self.toast("Connected to Tor"))

    async def new_tab(self) -> Tab | None:
        """{"t":"tab","action":"new"} / typing window: a new about:blank window, activated."""
        if len(self.tabs) >= MAX_TABS:
            await self.toast(f"Up to {MAX_TABS} windows: close one first")
            return None
        return await self._open_tab("about:blank")

    async def _activate(self, tab: Tab) -> None:
        """F4: make tab the one the phone sees and controls."""
        if tab.id not in self.tabs:
            return
        await self._thaw(tab)
        if self.mode in ("vr", "screen"):
            await self.leave_video(None)
        elif self.mode == "resolving":
            self._cancel_resolve("switched to another window")
        old = self.tabs.get(self.active)
        was_casting = self.casting
        self.active = tab.id
        self.casting = False
        self.slot = None
        self.last_jpeg = None
        self.sent_info = None
        self._info()                                   # the strip and address bar update at once
        self._send_tabs()
        asyncio.create_task(self.broadcast({"t": "kbd", "open": False}))
        if old is not None and old is not tab:
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=old.session,
                                           timeout=5))     # no hidden sound from the window we left
            if was_casting:
                asyncio.create_task(self._safe("Page.stopScreencast", session=old.session))
            if FREEZE:
                self._schedule_freeze(old)
        if HEADLESS:   # a real window would try to come to the front (focus steal / flashing); CDP input needs no focus
            with contextlib.suppress(Exception):
                await self.cdp.call("Target.activateTarget", {"targetId": tab.target}, timeout=5)
            await self._safe("Page.bringToFront", session=tab.session, timeout=5)
        await self.update_cast()
        await self._history(tab)

    async def _thaw(self, tab: Tab) -> None:
        """Wake a background window up again (before it is shown or used)."""
        if tab.freeze_task:
            tab.freeze_task.cancel()
            tab.freeze_task = None
        if tab.frozen:
            tab.frozen = False
            if not tab.session:                    # _safe would fall back to the ACTIVE window's session
                return
            await self._safe("Page.setWebLifecycleState", {"state": "active"}, session=tab.session, timeout=5)

    def _schedule_freeze(self, tab: Tab) -> None:
        """Round A: a window left in the background stops running its scripts/animations after FREEZE_AFTER s
        (its videos were already paused), so 6 open windows cost about as much as 1."""
        if tab.freeze_task:
            tab.freeze_task.cancel()

        async def later() -> None:
            await asyncio.sleep(FREEZE_AFTER)
            tab.freeze_task = None
            if (tab.id == self.active or tab.closing or self.tabs.get(tab.id) is not tab or tab.frozen
                    or not tab.session):
                return
            if tab.tor and tab.tor_state != "ready":   # Brave's Tor start page must keep running while it connects
                return
            r = await self._safe("Page.setWebLifecycleState", {"state": "frozen"}, session=tab.session, timeout=5)
            if r is not None:
                tab.frozen = True
                log(f"[tabs] window {tab.id} paused in the background")
        tab.freeze_task = asyncio.create_task(later())

    def _perf(self, client: Client, m: dict) -> None:
        """Round A: a phone performance sample every 5 s -> perf.log (JSON lines) + a console line every minute."""
        rec: dict = {"ts": time.strftime("%H:%M:%S"), "ip": client.ip}
        for k, v in m.items():
            if k == "t" or not isinstance(k, str) or len(k) > 12 or len(rec) > 40:
                continue
            if isinstance(v, bool) or v is None:
                rec[k] = v
            elif isinstance(v, (int, float)) and v == v and abs(v) < 1e9:
                rec[k] = round(float(v), 2)
            elif isinstance(v, str):
                rec[k] = _CTRL.sub("", v[:40])
        try:
            import psutil
            rec["lap_cpu"] = psutil.cpu_percent(None)
            if self.cdp.proc is not None:
                bp = psutil.Process(self.cdp.proc.pid)
                tree = [bp, *bp.children(recursive=True)]
                rec["brave_mb"] = round(sum(c.memory_info().rss for c in tree) / 2**20)
                cpu, seen = 0.0, {}
                for c in tree:                         # cpu_percent needs the same Process object each time
                    pc = self._cpu_procs.get(c.pid) or c
                    seen[c.pid] = pc
                    with contextlib.suppress(Exception):
                        cpu += pc.cpu_percent(None)
                self._cpu_procs = seen
                rec["brave_cpu"] = round(cpu / (psutil.cpu_count() or 1), 1)   # % of the whole laptop
        except Exception:
            pass
        with contextlib.suppress(Exception):
            self._perf_others(rec)
        rec["wins"] = len(self.tabs)
        rec["frozen"] = sum(1 for t in self.tabs.values() if t.frozen)
        client.last_perf = rec                         # the desktop app's dashboard
        with contextlib.suppress(Exception):
            with PERF_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        now = time.monotonic()
        if now - client.perf_logged >= 60:
            client.perf_logged = now
            g = rec.get
            log(f"[perf] {client.ip} {g('fps')} fps (of {g('hz')}) scale {g('scale')} js {g('js')} ms "
                f"long {g('long')} page {g('page')}/s dec {g('dec')} ms vdrop {g('vdrop')} heap {g('heap')} MB "
                f"bat {g('bat')} sound {g('aud')} KB/s | laptop cpu {g('lap_cpu')}% brave {g('brave_cpu')}% "
                f"{g('brave_mb')} MB server {g('srv_cpu')}% ffmpeg {g('ff_cpu')}% other programs {g('other')}%")

    def _perf_others(self, rec: dict) -> None:
        """Where the rest of the laptop CPU goes (Brave alone didn't explain 63-80% laptop CPU in the A08 logs).
        srv_cpu = this server; ff_cpu = its ffmpeg children (desktop capture, transcodes, thumbnails);
        kids = all its helper processes by name (ffmpeg, yt-dlp's python, node, audio_capture);
        other = laptop CPU not explained by Brave, this server or its helpers (other programs).
        All in % of the whole laptop. Only our own process tree is sampled: psutil needs ~7 ms per
        process on Windows, so scanning all ~380 processes would take 2.5 s (measured 2026-11-21)."""
        import psutil
        n = psutil.cpu_count() or 1
        me = self._cpu_all.get(os.getpid()) or psutil.Process()
        new: dict[int, object] = {me.pid: me}
        groups: dict[str, float] = {}
        srv = me.cpu_percent(None)
        for c in me.children(recursive=True):
            if c.pid in self._cpu_procs:              # Brave: counted separately
                continue
            pc = self._cpu_all.get(c.pid) or c       # cpu_percent needs the same Process object each time
            new[c.pid] = pc
            with contextlib.suppress(psutil.Error):
                name = pc.name().lower().removesuffix(".exe")
                groups[name] = groups.get(name, 0.0) + pc.cpu_percent(None)
        self._cpu_all = new
        rec["srv_cpu"] = round(srv / n, 1)
        rec["ff_cpu"] = round(groups.get("ffmpeg", 0.0) / n, 1)
        rec["kids"] = ",".join(f"{k[:14]}:{v / n:.0f}" for k, v in sorted(groups.items(), key=lambda kv: -kv[1])[:4])
        if isinstance(rec.get("lap_cpu"), (int, float)):
            rec["other"] = round(max(0.0, rec["lap_cpu"] - rec.get("brave_cpu", 0) - (srv + sum(groups.values())) / n), 1)

    async def switch_tab(self, tid: str) -> None:
        tab = self.tabs.get(tid)
        if tab is not None and tid != self.active:
            await self._activate(tab)
            log(f"[tabs] switched to window {tid}")

    async def close_tab(self, tid: str | None) -> None:
        tab = self.tabs.get(tid or self.active)
        if tab is None:
            return
        if self.mode != "browse" and self._owns_video(tab):
            await self.leave_video(None)
        tab.closing = True
        with contextlib.suppress(Exception):
            await self.cdp.call("Target.closeTarget", {"targetId": tab.target}, timeout=5)
        await self._remove_tab(tab)

    def _owns_video(self, tab: Tab) -> bool:
        return bool(self.video_session) and (self.video_session == tab.session or self.video_session in tab.children)

    async def _remove_tab(self, tab: Tab) -> None:
        if self.tabs.get(tab.id) is not tab:
            return
        order = list(self.tabs)
        i = order.index(tab.id)
        was_active = tab.id == self.active
        del self.tabs[tab.id]
        for s in [tab.session, *tab.children]:
            self.sess_tab.pop(s, None)
            self.cdp.handlers.pop(s, None)
        for k in [k for k, t in self.frame_tab.items() if t is tab]:
            self.frame_tab.pop(k, None)
        if self.mode != "browse" and self._owns_video(tab):
            await self.leave_video(None)
        log(f"[tabs] window {tab.id} closed ({len(self.tabs)} left)")
        if not self.tabs:
            self.active = ""
            self.casting = False
            await self._open_tab(HOME_URL)
        elif was_active:
            self.active = ""
            self.casting = False                       # its screencast went with it
            nxt = order[i + 1] if i + 1 < len(order) else order[i - 1]
            await self._activate(self.tabs[nxt])
        self._send_tabs()

    async def _hook(self, s: str, tor: bool = False) -> None:
        """HOOK_JS + bindings in every document of a session. In a Tor window they live in an isolated world
        (VRB_WORLD): same DOM and events, but the page cannot see any __vrb* name (a marker no other Tor user
        has would let sites recognise this user across Tor circuits)."""
        await self.cdp.call("Runtime.enable", session=s)         # bindings survive navigations only with this
        world = {"worldName": VRB_WORLD} if tor else {}
        src = HOOK_JS if tor else FS_EMU_JS + HOOK_JS           # B2: emulated full screen (normal windows)
        for name in ("__vrbPlay", "__vrbFocus"):
            await self.cdp.call("Runtime.addBinding", {"name": name, **(
                {"executionContextName": VRB_WORLD} if tor else {})}, session=s)
        try:
            await self.cdp.call("Page.addScriptToEvaluateOnNewDocument",
                                {"source": src, "runImmediately": True, **world}, session=s)
        except Exception:
            await self.cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": src, **world}, session=s)
        with contextlib.suppress(Exception):
            await self._eval(s, src, tor=tor)

    async def _eval(self, s: str, expr: str, tor: bool | None = None, **kw) -> dict | None:
        """Runtime.evaluate (returnByValue) in a session's page; for a Tor window in its isolated VRB_WORLD
        (where HOOK_JS lives there), so nothing of ours is visible to the page's own scripts."""
        if tor is None:
            tab = self.sess_tab.get(s)
            tor = tab is not None and tab.tor
        params = {"expression": expr, "returnByValue": True, **kw}
        if tor:
            ctx = await self._world(s)
            if not ctx:
                return None
            params["contextId"] = ctx
        return await self._safe("Runtime.evaluate", params, session=s, timeout=5)

    async def _world(self, s: str) -> int:
        """executionContextId of VRB_WORLD in the session's main frame (Brave reuses the world by name)."""
        ft = await self._safe("Page.getFrameTree", session=s, timeout=5)
        fid = (((ft or {}).get("frameTree") or {}).get("frame") or {}).get("id")
        if not fid:
            return 0
        r = await self._safe("Page.createIsolatedWorld", {"frameId": fid, "worldName": VRB_WORLD}, session=s,
                             timeout=5)
        return int((r or {}).get("executionContextId") or 0)

    async def watchdog(self) -> None:
        """Restart Brave if it crashes; poll titles/URLs of every window (scripts change them without an event)."""
        while True:
            await asyncio.sleep(1.0)
            if self.hold_browser:                    # P3: switching person / a sign-in window is open
                continue
            if not self.cdp.alive:
                log("[browser] Brave is not running any more; restarting it (windows are reopened as one)")
                try:
                    await self.start()
                except Exception as e:
                    log(f"[browser] restart failed: {e!r}")
                    await asyncio.sleep(5)
                continue
            with contextlib.suppress(Exception):
                infos = (await self.cdp.call("Target.getTargets", timeout=5))["targetInfos"]
                by_target = {t.target: t for t in self.tabs.values()}
                for ti in infos:
                    t = by_target.get(ti.get("targetId"))
                    if t is not None:
                        t.url, t.title = ti.get("url", t.url), ti.get("title", t.title)
                self._info()
                self._send_tabs()
                if not HEADLESS:
                    # keep every window parked (a page can resize/move its window) and off the taskbar
                    for ti in infos:
                        if ti.get("type") == "page":
                            await self._park(ti["targetId"], sweep=False)
                    await self._off_taskbar()
                    w = win()
                    if w is not None and not self.tor_busy and self.cdp.proc is not None:
                        if await asyncio.to_thread(w.focus_guard, self.cdp.proc.pid):
                            log("[browser] the hidden Brave had taken the keyboard focus: given back")

    async def shutdown(self) -> None:
        if self.resolve_task:
            self.resolve_task.cancel()
        await self.cdp.stop()

    # ---------------------------------------------------------------- CDP events
    def _browser_event(self, method: str, p: dict) -> None:
        if method in ("Target.targetCreated", "Target.targetInfoChanged"):
            info = p.get("targetInfo", {})
            tid = info.get("targetId", "")
            if info.get("type") != "page" or tid in self.adopted:
                return
            if method == "Target.targetCreated" and not HEADLESS:
                asyncio.create_task(self._park(tid))      # every new Brave window goes off-screen at once
            opener = next((t for t in self.tabs.values() if t.target == info.get("openerId")), None)                 or self.frame_tab.get(info.get("openerId", ""))
            if opener is not None and opener.id not in self.tabs:
                opener = None
            ctx = info.get("browserContextId") or ""
            if opener is None and method == "Target.targetCreated" and self.main_ctx and ctx \
                    and ctx != self.main_ctx:
                # a window in another browser context that nobody opened from a page: the Tor window we asked for
                self.adopted.add(tid)
                if self.tor_wanted > 0 and time.monotonic() < self.tor_wanted_until:
                    self.tor_wanted -= 1
                    asyncio.create_task(self._adopt_tor(tid, str(info.get("url") or "")))
                else:                                     # a second one from a retried Alt+Shift+N
                    log("[tabs] closed an extra private window nobody asked for")
                    asyncio.create_task(self._safe("Target.closeTarget", {"targetId": tid}))
                return
            if opener is None:
                return
            self.adopted.add(tid)
            asyncio.create_task(self._popup(tid, str(info.get("url") or ""), opener))
        elif method == "Target.targetDestroyed":
            tab = next((t for t in self.tabs.values() if t.target == p.get("targetId")), None)
            if tab is not None:
                if not tab.closing:
                    log(f"[tabs] window {tab.id} closed by the page")
                asyncio.create_task(self._remove_tab(tab))
        elif method == "Target.detachedFromTarget":
            tab = self.sess_tab.get(p.get("sessionId", ""))
            if tab is not None and tab.session == p.get("sessionId"):
                asyncio.create_task(self._remove_tab(tab))

    async def _popup(self, tid: str, url: str, opener: Tab) -> None:
        """F3: target=_blank / window.open. Clicked -> a new window; unrequested -> closed; at the cap ->
        loaded in the opener (v1)."""
        if time.monotonic() - self.last_click > 2:
            with contextlib.suppress(Exception):
                await self.cdp.call("Target.closeTarget", {"targetId": tid})
            log(f"[tabs] closed a popup nobody asked for ({self._lurl(opener, url, 80) or 'about:blank'})")
            return
        if len(self.tabs) < MAX_TABS:
            try:
                await self._open_tab(url or "about:blank", target_id=tid, tor=opener.tor)
            except Exception as e:
                log(f"[tabs] could not adopt the popup: {e!r}")
                return
            await self.toast("Opened in a new window (LT/RT to switch)")
            return
        # window limit: load it in the opener (wait a little for a popup that is still about:blank)
        for _ in range(25):
            if url and url != "about:blank":
                break
            await asyncio.sleep(0.2)
            with contextlib.suppress(Exception):
                url = (await self.cdp.call("Target.getTargetInfo", {"targetId": tid}, timeout=5))["targetInfo"].get("url", "")
        with contextlib.suppress(Exception):
            await self.cdp.call("Target.closeTarget", {"targetId": tid})
        if url and url != "about:blank" and opener.id in self.tabs:
            await self._safe("Page.navigate", {"url": url}, session=opener.session)
            await self.toast(f"Window limit ({MAX_TABS}) reached: opened here")

    def _event(self, sid: str, method: str, p: dict) -> None:
        if method == "Runtime.bindingCalled":
            if p.get("name") == "__vrbPlay":
                self._on_play(sid, p.get("payload", ""))
            elif p.get("name") == "__vrbFocus":
                self._on_focus(sid, p.get("payload", ""))
            return
        if method == "Target.attachedToTarget":
            asyncio.create_task(self._child(sid, p))
            return
        if method == "Target.detachedFromTarget":
            child = p.get("sessionId", "")
            t = self.sess_tab.pop(child, None)
            if t is not None:
                t.children.pop(child, None)
            self.cdp.handlers.pop(child, None)
            return
        tab = self.sess_tab.get(sid)
        if tab is None or sid != tab.session:
            if method == "Page.screencastFrame":
                asyncio.create_task(self._ack({**p, "_sid": sid}))
            return
        active = tab.id == self.active
        if method == "Page.screencastFrame":
            if active:
                self._on_frame({**p, "_sid": sid})
            else:
                asyncio.create_task(self._ack({**p, "_sid": sid}))
        elif method == "Page.frameNavigated":
            fr = p.get("frame", {})
            if not fr.get("parentId"):
                tab.url = fr.get("url", tab.url)
                if tab.fit_w:                          # a new page: the normal page area first, measured after load
                    tab.fit_w = 0
                    asyncio.create_task(self._safe_metrics(tab.session))
                if self.fs_screen and self.mode == "screen" and self._owns_video(tab):   # a new page ends full screen
                    asyncio.create_task(self._on_fullscreen(tab, False, ""))
                if tab.focus is not None:              # the focused field went with the old document
                    tab.focus = None
                    tab.focus_seq += 1
                    if active:
                        asyncio.create_task(self.broadcast({"t": "kbd", "open": False}))
                self._page_moved(tab)
        elif method == "Page.navigatedWithinDocument":
            if p.get("frameId") == tab.target:
                tab.url = p.get("url", tab.url)
                self._page_moved(tab)
        elif method == "Page.frameStartedLoading" and p.get("frameId") == tab.target:
            tab.loading = True
            if active:
                self._info()
            self._send_tabs()
        elif method == "Page.frameStoppedLoading" and p.get("frameId") == tab.target:
            tab.loading = False
            if not tab.tor:
                asyncio.create_task(self._fit_width(tab))
            if tab.tor and tab.tor_state == "connecting" and tab.url.startswith(("http://", "https://")):
                self._tor_ready(tab)                   # a page loaded through Tor (errors are chrome-error://)
            if active:
                self._info()
                if self.want_cast and not self.casting:
                    asyncio.create_task(self.set_cast(True))
            self._send_tabs()
        elif method == "Page.javascriptDialogOpening":
            asyncio.create_task(self._safe("Page.handleJavaScriptDialog", {"accept": True}, session=sid))

    def _page_moved(self, tab: Tab) -> None:
        if tab.id == self.active:
            self._info()
            asyncio.create_task(self._history(tab))
            self._maybe_cancel_resolve()
        self._send_tabs()
        # never for a Tor window: yt-dlp runs on the laptop's own connection (would leak the real IP)
        if not tab.tor and _is_watch_url(tab.url) and self.resolver.want_prefetch(tab.url):
            s = tab.session
            asyncio.create_task(self.resolver.prefetch(tab.url, lambda: self._cookies(YT_COOKIE_URLS, s)))

    def _maybe_cancel_resolve(self) -> None:
        """The page moved on (YouTube SPA click, link, history) while a video was being fetched for
        the old one: drop it instead of jumping into VR with a video the user left."""
        if self.mode != "resolving":
            return
        from video_resolve import youtube_id
        old_vid, new_vid = youtube_id(self.resolve_top), youtube_id(self.url)
        if old_vid or new_vid:
            moved = old_vid != new_vid
        else:
            moved = self.url.split("#")[0] != self.resolve_top.split("#")[0]
        if moved:
            self._cancel_resolve(f"page changed to {self._lurl(self.tab, self.url, 80)}")

    def _cancel_resolve(self, why: str) -> None:
        log(f"[video] {why} while getting a video ready: cancelled")
        # synchronously, so a play event for the NEW video right after this starts a fresh resolve
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()
        self.mode = "browse"
        self.video_msg = None
        asyncio.create_task(self.broadcast({"t": "video", "state": "exit"}))
        asyncio.create_task(self.update_cast())

    async def _child(self, parent: str, p: dict) -> None:
        """Out-of-process iframes (embedded players) get the same play and focus hooks."""
        child = p.get("sessionId", "")
        info = p.get("targetInfo", {})
        tab = self.sess_tab.get(parent)
        self.cdp.handlers[child] = self._event
        try:
            if info.get("type") == "iframe" and tab is not None:
                tab.children[child] = info.get("url", "")
                self.sess_tab[child] = tab
                if info.get("targetId"):
                    self.frame_tab[info["targetId"]] = tab
                await self._hook(child, tab.tor)
                await self.cdp.call("Target.setAutoAttach", {"autoAttach": True, "waitForDebuggerOnStart": True,
                                                             "flatten": True}, session=child)
        except Exception:
            pass
        finally:
            if p.get("waitingForDebugger"):
                with contextlib.suppress(Exception):
                    await self.cdp.call("Runtime.runIfWaitingForDebugger", session=child)
            if info.get("type") != "iframe" or tab is None:
                with contextlib.suppress(Exception):
                    await self.cdp.call("Target.detachFromTarget", {"sessionId": child})
                self.cdp.handlers.pop(child, None)

    async def _history(self, tab: Tab | None = None) -> None:
        tab = tab or self.tab
        try:      # fails quietly while a navigation swaps the renderer process
            h = await self.cdp.call("Page.getNavigationHistory", session=tab.session, timeout=5)
        except Exception:
            return
        if h:
            tab.can_back = h.get("currentIndex", 0) > 0
            if tab.id == self.active:
                self._info()

    async def _safe(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30):
        try:
            return await self.cdp.call(method, params, session or self.session, timeout=timeout)
        except Exception as e:
            log(f"[browser] {method} failed: {e!r}"[:200])
            return None

    # ---------------------------------------------------------------- focus -> virtual keyboard (D6)
    def _on_focus(self, sid: str, payload: str) -> None:
        if not isinstance(payload, str) or len(payload) > 2000:
            return
        try:
            d = json.loads(payload)
        except ValueError:
            return
        tab = self.sess_tab.get(sid)
        if not isinstance(d, dict) or tab is None:
            return
        active = tab.id == self.active
        if d.get("kind") == "focus":
            inp = str(d.get("input") or "text").lower()
            enter = str(d.get("enter") or "").lower()
            tab.focus = {"input": inp if inp in FOCUS_INPUTS else "text", "enter": enter if enter in FOCUS_ENTER else ""}
            tab.focus_seq += 1
            if active:
                self._info()
                # only right after real phone input (the page's own 'user' flag is not trusted), and one open
                # per phone click/key (a page cannot keep re-opening the keyboard)
                if time.monotonic() - self.last_click < 2.0 and tab.kbd_click != self.last_click:
                    tab.kbd_click = self.last_click
                    asyncio.create_task(self.broadcast({"t": "kbd", "open": True, "mode": "field", **tab.focus}))
        elif d.get("kind") == "blur":
            asyncio.create_task(self._blur_later(tab, tab.focus_seq))

    async def _blur_later(self, tab: Tab, seq: int) -> None:
        await asyncio.sleep(0.15)
        if tab.focus_seq != seq or tab.focus is None:
            return                                     # a new field got focus meanwhile
        tab.focus = None
        if tab.id == self.active and tab.id in self.tabs:
            self._info()
            await asyncio.sleep(0)                     # info (focus null) goes out first
            await self.broadcast({"t": "kbd", "open": False})

    # ---------------------------------------------------------------- info / broadcast
    def _info(self) -> None:
        t = self.tab
        msg = {"t": "info", "url": t.url, "title": t.title or t.url, "w": W, "h": H,
               "loading": t.loading, "canBack": t.can_back, "tab": self.active, "focus": t.focus}
        if msg != self.sent_info:
            self.sent_info = msg
            asyncio.create_task(self.broadcast(msg))

    def _tabs_msg(self) -> dict:
        return {"t": "tabs", "active": self.active, "max": MAX_TABS,
                "list": [{"id": t.id, "title": ("New window" if t.url in ("", "about:blank") else t.title or t.url)[:200],
                          "url": t.url[:2000], "loading": t.loading, "tor": t.tor,
                          **({"torState": t.tor_state} if t.tor else {})} for t in self.tabs.values() if t.session]}

    def _send_tabs(self) -> None:
        msg = self._tabs_msg()
        if msg != self.sent_tabs:
            self.sent_tabs = msg
            asyncio.create_task(self.broadcast(msg))

    async def revoke_device(self, dev_id: str) -> bool:
        """P2: forget a paired phone and close its connection (its links stop working too). False: not paired."""
        import devices
        dev = devices.revoke(dev_id)
        if dev is None:
            return False
        log(f"[pair] revoked {dev['name']!r}")
        for c in list(self.clients):
            if devices.hash_of(c.key) == dev.get("hash"):
                c.alive = False
                with contextlib.suppress(Exception):
                    await c.ws.close(code=1008)

    async def broadcast(self, msg: dict) -> None:
        for c in list(self.clients):
            await c.text(msg)

    async def toast(self, text: str) -> None:
        log(f"[toast] {text}")
        await self.broadcast({"t": "toast", "text": text})

    # ---------------------------------------------------------------- screencast (active window only)
    @property
    def want_cast(self) -> bool:
        # Not while the phone shows Home / Theater menu / Gallery: the panel isn't being watched then
        # (the page is paused too), and the phone keeps showing the last frame.
        if self.mode == "screen" and time.monotonic() - self.scr_last < 2:
            return False                              # S1: the H.264 window stream shows the page instead
        return (bool(self.clients) and self.mode not in ("vr", "desktop") and bool(self.session)
                and self.phone_ui == "browser")

    async def set_cast(self, on: bool) -> None:
        if on and not self.casting:
            self.casting = True
            try:
                await self.cdp.call("Page.startScreencast", {"format": "jpeg", "quality": 80, "maxWidth": W,
                                                             "maxHeight": H, "everyNthFrame": 1}, self.session)
            except Exception as e:
                self.casting = False                    # mid-navigation: retried when loading stops
                log(f"[browser] screencast deferred: {e}")
        elif not on and self.casting:
            self.casting = False
            await self._safe("Page.stopScreencast")

    async def update_cast(self) -> None:
        await self.set_cast(self.want_cast)

    def _on_frame(self, params: dict) -> None:
        old, self.slot = self.slot, params
        if old is not None:
            asyncio.create_task(self._ack(old))
        if self.pump is None or self.pump.done():
            self.pump = asyncio.create_task(self._pump())

    async def _ack(self, params: dict) -> None:
        with contextlib.suppress(Exception):
            await self.cdp.call("Page.screencastFrameAck", {"sessionId": params["sessionId"]},
                                params.get("_sid") or self.session)

    async def _pump(self) -> None:
        import base64
        while self.slot is not None:
            wait = 1.0 / MAX_FPS - (time.monotonic() - self.last_frame_t)
            if wait > 0:
                await asyncio.sleep(wait)
            params, self.slot = self.slot, None
            if params is None:
                break
            self.last_frame_t = time.monotonic()
            if self.casting and params.get("_sid") == self.session:
                data = base64.b64decode(params["data"])
                self.last_jpeg = data
                for c in list(self.clients):
                    c.push_frame(data)
            await self._ack(params)

    # ---------------------------------------------------------------- input
    def _xy(self, m: dict) -> tuple[float, float]:
        cw, ch = self._css_size(self.tab)
        try:
            x = min(1.0, max(0.0, float(m.get("x", 0.5))))
            y = min(1.0, max(0.0, float(m.get("y", 0.5))))
        except (TypeError, ValueError):
            x = y = 0.5
        return x * cw, y * ch

    def go(self, text: str) -> None:
        url = normalize_url(text, self.url)
        asyncio.create_task(self._navigate(url, self.session))

    async def _navigate(self, url: str, session: str | None = None) -> None:
        if self.mode != "browse":
            await self.leave_video(None)
        r = await self._safe("Page.navigate", {"url": url}, session=session)
        if r and r.get("errorText"):
            log(f"[browser] navigate {self._lurl(self.sess_tab.get(session or self.session), url)}: {r['errorText']}")

    async def nav(self, to: str) -> None:
        if to in ("back", "forward", "reload") and self.mode != "browse":
            await self.leave_video(None)              # also cancels a running resolve
        if to in ("back", "forward"):
            h = await self._safe("Page.getNavigationHistory")
            if h:
                i = h["currentIndex"] + (-1 if to == "back" else 1)
                if 0 <= i < len(h["entries"]):
                    await self._safe("Page.navigateToHistoryEntry", {"entryId": h["entries"][i]["id"]})
        elif to == "reload":
            await self._safe("Page.reload")
        elif to == "home":
            self.go(HOME_URL)

    async def type_text(self, text: str, enter: bool = True) -> None:
        await self._safe("Input.insertText", {"text": text})
        if enter:
            for e in key_events("Enter"):
                await self._safe("Input.dispatchKeyEvent", e)

    def caps(self) -> dict:
        """Caps of the phone that most recently sent them and is still connected (A5 default otherwise)."""
        from video_resolve import DEFAULT_CAPS
        best = max((c for c in self.clients if c.caps and c.alive), key=lambda c: c.caps_t, default=None)
        return best.caps if best else DEFAULT_CAPS

    def _desk_input(self, t: str, m: dict) -> None:
        def f(k: str) -> float:
            try:
                return min(1.0, max(0.0, float(m.get(k))))
            except (TypeError, ValueError):
                return 0.5
        d = self.desk or Desktop()
        self.desk = d
        if t == "ptr":
            d.move(f("x"), f("y"))
        elif t == "click":
            d.click(f("x"), f("y"), right=m.get("button") == "right")
        elif t == "scroll":
            try:
                d.wheel(f("x"), f("y"), max(-3000.0, min(3000.0, float(m.get("dy", 0)))))
            except (TypeError, ValueError):
                pass
        elif t == "key" and isinstance(m.get("key"), str):
            d.key(m["key"])
        elif t == "text" and isinstance(m.get("s"), str):
            d.text(_CTRL.sub("", m["s"][:2000]))

    def _set_profile_files(self, p: "dict | None") -> None:
        """Continue Watching and Gallery favourites of this profile (before the phone chooses: the first admin's)."""
        import gallery
        import profiles
        import theater_lib
        folder = profiles.dir_of((p or profiles.first_admin())["id"])
        theater_lib.set_file(folder / "watch.json")
        gallery.set_config(folder / "gallery.json")

    async def switch_browser(self, pid: str) -> None:
        """P3: restart Brave with this person's own user-data folder (their sign-ins and nothing of the last person)."""
        global PROFILE
        import profiles
        async with self.switch_lock:
            p = profiles.get(pid)
            if p is None:
                return
            d = profiles.browser_dir(p, MAIN_PROFILE)
            if d == PROFILE and self.cdp.alive:
                return
            self.hold_browser += 1
            try:
                async with self.lock:
                    await self.cdp.stop()
                PROFILE = d
                lock_dir(d)
                warned = False
                while any(kind == "window" for _, kind in profile_users(d)):
                    if not warned:
                        warned = True
                        await self.toast(f"{p['name']}'s browser is open on the laptop (signing in): close it there")
                    await asyncio.sleep(1)
                log(f"[browser] {p['name']!r}: own browser ({'shared' if d == MAIN_PROFILE else d.name + ' of ' + d.parent.name})")
                self.fresh_start = True
                await self.start()
            except Exception as e:
                log(f"[browser] switching to {p['name']!r} failed: {e!r}")
            finally:
                self.hold_browser -= 1

    async def sign_in(self, pid: str) -> str:
        """P3: a normal (visible) Brave window on the laptop with this person's browser, to sign in to sites.
        While it is open, a headset on that person's browser waits; it comes back when the window closes."""
        global PROFILE
        import profiles
        p = profiles.get(pid)
        if p is None:
            return "unknown profile"
        if self.signing:
            return "a sign-in window is already open on the laptop"
        if not BRAVE.is_file():
            return "Brave not found"
        d = profiles.browser_dir(p, MAIN_PROFILE)
        self.signing = pid
        self.hold_browser += 1
        try:
            if d == PROFILE:
                await self.toast("Signing in on the laptop: the browser is back when that window closes")
                async with self.lock:
                    await self.cdp.stop()
            lock_dir(d)
            log(f"[browser] sign-in window for {p['name']!r}")
            proc = subprocess.Popen([str(BRAVE), f"--user-data-dir={d}", "--no-first-run", "--window-position=80,60",
                                     "--window-size=1280,860", "--no-default-browser-check", HOME_URL])
            await asyncio.to_thread(proc.wait)
            while profile_users(d):                   # Brave can hand over to a child and exit early
                await asyncio.sleep(1)
            log(f"[browser] sign-in window for {p['name']!r} closed")
        finally:
            self.signing = None
            self.hold_browser -= 1
            if not self.hold_browser and not self.cdp.alive:
                with contextlib.suppress(Exception):
                    await self.start()
        return ""

    async def _profile_msg(self, client: Client, m: dict) -> None:
        """P1 profiles: list / use (PIN or remembered token) / settings / create / edit / delete (admin only)."""
        import profiles
        act = m.get("action")

        async def send_list():
            await client.text({"t": "profiles", "list": profiles.listing(), "current": self.profile_id,
                               "colors": profiles.COLORS})

        if act == "list":
            await send_list()
        elif act == "use":
            p, why = profiles.use(m.get("id"), m.get("pin"), m.get("tok"))
            if p is None:
                await client.text({"t": "profile", "action": "use", "ok": False, "why": why, "id": m.get("id")})
                return
            if p["id"] != self.profile_id:
                log(f"[profile] {client.ip} is now {p['name']!r}")
            self.profile_id = p["id"]
            client.profile_id = p["id"]
            if self.last_jpeg:                          # its first picture (none was sent before a profile)
                client.push_frame(self.last_jpeg)
            self._set_profile_files(p)
            asyncio.create_task(self.switch_browser(p["id"]))    # P3: this person's own browser
            await client.text({"t": "profile", "action": "use", "ok": True, "profile": profiles.public(p),
                               "tok": profiles.token(p), "settings": p.get("settings") or {},
                               "fresh": not p.get("synced")})
        elif act == "settings":
            if self.profile_id and client.profile_id == self.profile_id:
                profiles.save_settings(self.profile_id, m.get("settings"))
        elif act in ("create", "edit", "delete"):
            cur = profiles.get(client.profile_id) if client.profile_id == self.profile_id else None
            pid = m.get("id")
            p, why = None, ""
            if not cur or not cur.get("admin"):
                why = "only an admin profile can do that"
            elif act == "delete":
                why = ("switch to another profile first" if pid == self.profile_id
                       else "its sign-in window is open on the laptop" if pid == self.signing else profiles.delete(pid))
            else:
                fields = m.get("fields") if isinstance(m.get("fields"), dict) else {}
                p, why = profiles.save_profile(fields, None if act == "create" else pid)
            reply = {"t": "profile", "action": act, "ok": not why, "why": why, "id": p["id"] if p else pid}
            if p is not None and p["id"] == self.profile_id:
                reply.update(profile=profiles.public(p), tok=profiles.token(p))   # a new PIN = a new token
            if not why:
                log(f"[profile] {act} {(p or {}).get('name', pid)!r}")
            await client.text(reply)
            await send_list()

    async def handle(self, client: Client, m: dict) -> None:
        t = m.get("t")
        if t == "profile":
            await self._profile_msg(client, m)
            return
        if client.profile_id is None and t in ("ptr", "click", "scroll", "key", "text", "nav", "tab", "vr", "pagevid",
                                               "vpos", "theater", "gallery", "games", "desktop"):
            return                                      # choose who's watching first (Home and profiles only)
        if t == "desktop":
            if m.get("action") == "start" and not HEADLESS:
                await self.enter_desktop()
            return
        if t == "ui":                                   # the phone is in Home / Theater / Gallery (or back in the browser)
            where = str(m.get("where") or "browser")[:20]
            if where != self.phone_ui:
                self.phone_ui = where
                if where != "browser" and self.mode == "browse" and self.session:
                    # the page must not play on by itself (YouTube autoplay) while the phone is elsewhere
                    await self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=self.session, timeout=5)
                await self.update_cast()                # screencast only while the browser is on show
            return
        if t == "vpos":                                 # T2: where the phone is in the video (every 10 s)
            with contextlib.suppress(TypeError, ValueError):
                self.vpos = {"time": float(m.get("time")), "dur": float(m.get("dur") or 0) or None,
                             "paused": bool(m.get("paused")), "at": time.monotonic()}
            if self.hist_key and self.mode == "vr":
                import theater_lib
                theater_lib.position(self.hist_key, m.get("time"), m.get("dur"))
            return
        if t == "theater":
            if m.get("action") == "play":
                await self.theater_play(m.get("key"))
            elif m.get("action") == "forget":
                import theater_lib
                theater_lib.forget(str(m.get("key") or ""))
                await client.text({"t": "theater", "changed": True})
            return
        if t == "pagevid":                              # the phone's player bar on a site's full screen
            if self.mode == "screen":
                act = m.get("action")
                if act == "toggle":
                    js = "v.paused ? v.play() : v.pause();"
                elif act == "seek":
                    try:
                        to = max(0.0, float(m.get("to")))
                    except (TypeError, ValueError):
                        return
                    js = f"v.currentTime = {to:.2f};"
                else:
                    return
                sid = self.video_session or self.session
                await self._eval(sid, f"(() => {{ const v = {MAIN_VIDEO_JS}; if (!v) return false; try {{ {js} }} catch (_) {{}}"
                                      f" return true; }})()", userGesture=True, awaitPromise=False)
                await self._pagevid_send()
            return
        if t == "games":                                # GM2: laptop games (start / close)
            if m.get("action") == "play":
                await self.game_play(str(m.get("id") or ""))
            elif m.get("action") == "close":
                import laptop_games
                if await asyncio.to_thread(laptop_games.close, str(m.get("id") or "")):
                    await self.toast("Game closed")
                await client.text({"t": "games", "changed": True})
            return
        if t == "gallery":
            if m.get("action") == "play":
                await self.gallery_play(m.get("r"), m.get("p"))
            elif m.get("action") == "pin":              # X on a folder: (un)pin it in the gallery's main list
                import gallery
                res = await asyncio.to_thread(gallery.pin, m.get("r"), m.get("p"))
                txt = {"pinned": "Pinned to the gallery's main list", "removed": "Removed from the main list"}.get(res, res)
                await client.text({"t": "toast", "text": txt})
                await client.text({"t": "gallery", "pinned": res})
            elif m.get("action") == "recast":           # the phone showed a gallery picture: fresh browser frame
                if self.last_jpeg:
                    client.push_frame(self.last_jpeg)
            return
        if self.mode == "desktop" and t in ("ptr", "click", "scroll", "key", "text"):
            if self.desk_game is None:
                with contextlib.suppress(Exception):
                    self._desk_input(t, m)
            return
        if self.mode == "screen" and t in ("ptr", "scroll"):
            return
        if t == "ptr":
            x, y = self._xy(m)
            await self._safe("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        elif t == "click":
            x, y = self._xy(m)
            btn = "right" if m.get("button") == "right" else "left"
            self.last_click = time.monotonic()
            self.click_url = self.url
            if self.tab is not None and self.tab.tor and not HEADLESS:
                # B2: Brave refuses a Tor window's full screen ("not granted") unless that window is its active
                # one; a site's full-screen button (a real full screen there: no emulation in Tor windows) then works
                await self._safe("Page.bringToFront", session=self.tab.session, timeout=5)
            await self._safe("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            for typ in ("mousePressed", "mouseReleased"):
                await self._safe("Input.dispatchMouseEvent", {"type": typ, "x": x, "y": y, "button": btn,
                                                              "buttons": 1 if typ == "mousePressed" else 0,
                                                              "clickCount": 1})
        elif t == "scroll":
            x, y = self._xy(m)
            try:
                dy = max(-3000.0, min(3000.0, float(m.get("dy", 0))))
            except (TypeError, ValueError):
                return
            await self._safe("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y,
                                                          "deltaX": 0, "deltaY": dy})
        elif t == "key":
            key = m.get("key")
            if isinstance(key, str) and len(key) <= 20:
                self.last_click = time.monotonic()
                self.click_url = self.url
                for e in key_events(key):
                    await self._safe("Input.dispatchKeyEvent", e)
        elif t == "text":
            s = m.get("s")
            if isinstance(s, str):
                s = _CTRL.sub("", s[:2000])
                if s:
                    self.last_click = time.monotonic()
                    self.click_url = self.url
                    await self._safe("Input.insertText", {"text": s})
        elif t == "nav":
            to = m.get("to")
            if to == "url":
                u = m.get("url")
                if isinstance(u, str) and u.strip() and len(u) <= 4000:
                    self.go(u)
            elif to in ("back", "forward", "reload", "home"):
                asyncio.create_task(self.nav(to))
        elif t == "tab":                               # F5: inline, so a following nav goes to the new tab
            act, tid = m.get("action"), m.get("id")
            tid = tid if isinstance(tid, str) and len(tid) <= 10 else None
            if act == "new":
                await self.new_tab()
            elif act == "new_tor":                      # not inline: Brave can take seconds (input stays live)
                if self.tor_busy:
                    await self.toast("Already opening a Tor window...")
                else:
                    asyncio.create_task(self._new_tor_task())
            elif act == "switch" and tid:
                await self.switch_tab(tid)
            elif act == "close":
                await self.close_tab(tid)
        elif t == "vr":
            if m.get("action") == "enter":
                await self.manual_trigger()
            elif m.get("action") == "exit":
                await self.leave_video(m.get("time"), origin=client)
        elif t == "hello":
            def num(k, nd=0):
                try:
                    return round(float(m.get(k)), nd) if nd else int(float(m.get(k)))
                except (TypeError, ValueError):
                    return "?"
            eye = m.get("eye") if isinstance(m.get("eye"), list) and len(m.get("eye")) == 2 else ["?", "?"]
            with contextlib.suppress(Exception):
                eye = [int(float(eye[0])), int(float(eye[1]))]
            log(f"[phone] {client.ip} canvas {num('w')}x{num('h')} dpr {num('dpr', 2)} eye {eye[0]}x{eye[1]} "
                f"fov {num('fov', 1)} ppd {num('ppd', 1)}{' stereo' if m.get('stereo') else ''}")
        elif t == "caps":
            from video_resolve import sanitize_caps
            caps = sanitize_caps(m)
            if caps:
                client.caps, client.caps_t = caps, time.monotonic()
                log(f"[phone] {client.ip} caps mse={caps['mse']} mtex={caps['mtex']} "
                    + " ".join(f"{k}:{v.get('mse') or v.get('file')}" for k, v in caps["v"].items())
                    + f" aac={caps['a']['aac']} opus={caps['a']['opus']}")
        elif t == "perf":
            self._perf(client, m)
        elif t == "proj":
            await self._on_proj(m)
        elif t == "vfail":
            await self._on_vfail(m)

    async def _on_proj(self, m: dict) -> None:
        from video_resolve import PROJECTIONS, STEREO_OF, write_meta
        vid, proj, src = m.get("vid"), m.get("projection"), m.get("source")
        if not isinstance(vid, str) or vid not in self.issued_vids or proj not in PROJECTIONS \
                or src not in ("user", "image"):
            return
        scores = m.get("scores") if isinstance(m.get("scores"), dict) else None
        if scores is not None:
            scores = {str(k)[:20]: v for k, v in list(scores.items())[:20]
                      if isinstance(v, (int, float)) and not isinstance(v, bool)}
        if src == "user":
            await asyncio.to_thread(write_meta, vid, user_projection=proj, projection=proj,
                                    projection_source="user", stereo=STEREO_OF.get(proj))
        else:
            from video_resolve import read_meta
            saved = await asyncio.to_thread(read_meta, vid) or {}
            if saved.get("v") == 2 and saved.get("user_projection"):
                await asyncio.to_thread(write_meta, vid, image_scores=scores)     # the user's choice stays
            else:
                await asyncio.to_thread(write_meta, vid, projection=proj, projection_source="image",
                                        stereo=STEREO_OF.get(proj), image_scores=scores)
        if self.video_msg and self.video_msg.get("vid") == vid:
            self.video_msg.update(projection=proj, projection_source=src, image_test=False)
            if proj in STEREO_OF:
                self.video_msg["stereo"] = STEREO_OF[proj]
        log(f"[video] projection of {vid} set to {proj} ({src}{' ' + json.dumps(scores) if scores else ''})")

    async def _on_vfail(self, m: dict) -> None:
        mode = m.get("mode") if m.get("mode") in ("mse", "split") else "?"
        reason = str(m.get("reason") or "")[:200]
        log(f"[video] phone playback problem ({mode}): {reason}")
        cp = self.cur_play
        if self.mode != "vr" or not cp:
            return
        lag = reason.startswith("lag")
        if mode == "mse" and not lag:                  # the phone switched itself to two elements
            cp["mode"] = "split"
            if self.video_msg:
                self.video_msg["mode"] = "split"
            return
        if lag:
            from video_resolve import pick_streams
            pick = pick_streams(cp["info"], self.caps(), cp["kind"], below=cp["h"])
            if not pick:
                log("[video] no lower quality to fall back to; keep playing")
                return
            try:
                start = float(m.get("time"))
            except (TypeError, ValueError):
                start = cp["start"]
            log(f"[video] the phone cannot keep up ({mode}): switching to {pick['v'].get('height')}p")
            await self._ready_streams(cp["info"], pick, cp["page"], cp["title"], max(0.0, start), force_mode=mode)

    # ---------------------------------------------------------------- video: detection
    def _on_play(self, sid: str, payload: str) -> None:
        if len(payload) > 20000:
            return
        try:
            d = json.loads(payload)
        except ValueError:
            return
        if not isinstance(d, dict):
            return
        tab = self.sess_tab.get(sid)
        if d.get("kind") == "fs":
            # top document: its own full screen (Tor: also the real one of an embedded player, whose <iframe> is
            # then the top document's fullscreenElement). An embedded player's emulated one (normal windows)
            # comes from its frame: its <iframe> is made to fill the page too.
            top = d.get("top") is not False
            if tab is not None and tab.id == self.active and (top or not tab.tor):
                asyncio.create_task(self._on_fullscreen(tab, bool(d.get("on")), str(d.get("title") or ""),
                                                        sid, top))
            return
        lpage = self._lurl(tab, str(d.get("page", "")), 100)        # what the log may show of the page
        if tab is not None and tab.id != self.active:
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=sid, timeout=5))
            log(f"[video] play ignored (background window {tab.id}), paused it")
            return
        now = time.monotonic()
        # phone input only (the page's flag is not trusted), and on this page: a video that starts by itself on
        # the page a click opened is autoplay, not "you pressed play"
        user = now - self.last_click < 3.0 and self.url.split("#")[0] == self.click_url.split("#")[0]
        d["user"] = user
        page = str(d.get("page", ""))
        from video_resolve import is_youtube, youtube_id
        why = None
        if self.mode == "resolving" and user and _video_key(d) != self.resolve_key:
            log(f"[video] another video was started while getting one ready: switching to {lpage[:80]}")
            d["session"] = sid
            self.start_resolve(d)
            return
        if self.mode in ("resolving", "vr"):
            # the page (e.g. YouTube autoplay) started it again: keep it quiet while the phone plays
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=sid, timeout=5))
            why = f"mode {self.mode}, paused it again"
        elif self.mode != "browse":
            why = f"mode {self.mode}"
        elif self.phone_ui != "browser" and not user:
            # the phone is in Home / Theater / Gallery: a page playing by itself must not take over its screen
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=sid, timeout=5))
            why = f"the phone is in {self.phone_ui}, paused it"
        elif now < self.suppress_until and not (user and now - self.last_click < 2.0):
            # the page resumed by itself after B: keep it paused (no surprise laptop sound)
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=sid, timeout=5))
            why = "just left VR, paused it"
        elif d.get("muted") and not user:
            why = "muted autoplay"
        elif not user:
            # autoplay: the video waits for you (press play on the page, or X = Play in VR)
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=sid, timeout=5))
            why = "autoplay, paused it (press play to watch)"
        elif is_youtube(page) or is_youtube(self.url):
            if not (youtube_id(page) or youtube_id(self.url)):
                why = "YouTube preview (no video page)"
        else:
            dur = float(d.get("dur") or -1)
            if 0 < dur <= 30 and not user:
                why = "short clip (ad/preview)"
            elif int(d.get("area") or 0) < 200 * 120 and not user:
                why = "tiny video"
        if why:
            log(f"[video] play ignored ({why}): {lpage[:80]}")
            return
        d["session"] = sid
        log(f"[video] play detected: {lpage} ({'user' if user else 'auto'}, t={float(d.get('t') or 0):.1f}s)")
        self.start_resolve(d)

    async def manual_trigger(self) -> None:
        """X button / 'Play in VR': whatever video this page has (or just the page URL)."""
        found = None
        for sid in [self.session, *self.children]:
            r = await self._eval(sid, "window.__vrbInfo ? __vrbInfo() : null")
            val = ((r or {}).get("result") or {}).get("value")
            if val:
                with contextlib.suppress(ValueError):
                    d = json.loads(val)
                    if found is None or int(d.get("area") or 0) > int(found.get("area") or 0):
                        d["session"] = sid
                        found = d
        if found is None:
            if not self.url.startswith("http"):          # new window (about:blank), data: page ...
                await self.toast("No video on this page")
                return
            found = {"page": self.url, "top": True, "src": "", "t": 0, "session": self.session, "title": self.title}
        if self.mode == "resolving" and self.resolve_task and not self.resolve_task.done() \
                and _video_key(found) == self.resolve_key:
            await self.toast("Still getting this video ready...")
            return
        log(f"[video] manual VR request on {self._lurl(self.sess_tab.get(found.get('session', '')) or self.tab, found.get('page', ''))}")
        self.start_resolve(found)

    def start_resolve(self, d: dict) -> None:
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()
        self.mode = "resolving"
        self.video_msg = None                         # a reconnecting phone must not get the old video
        self.resolve_key = _video_key(d)
        self.resolve_top = self.url
        self.video_session = d.get("session") or self.session
        self.resolve_task = asyncio.create_task(self._resolve(d))

    # ---------------------------------------------------------------- video: resolution (A3)
    async def _cookies(self, urls: list[str], session: str | None = None) -> list[dict]:
        s = session or self.session
        tab = self.sess_tab.get(s)
        if tab is None or tab.tor:          # never export cookies of a Tor window's browser context
            return []
        r = await self._safe("Network.getCookies", {"urls": [u for u in urls if u.startswith("http")]}, session=s)
        return list((r or {}).get("cookies") or [])

    async def _resolve(self, d: dict) -> None:
        from video_resolve import ResolveError, cached_flat_file, is_youtube, youtube_id, youtube_start, \
            youtube_watch_url
        page = str(d.get("page") or self.url)
        title = str(d.get("title") or self.title or "video")
        title = re.sub(r"^\(\d+\)\s*", "", title)          # YouTube's "(3) " notification counter
        title = re.sub(r"\s*-\s*YouTube$", "", title)
        start = float(d.get("t") or 0)
        vt = self.sess_tab.get(self.video_session) or self.tab
        if vt.tor:
            # Tor window: no yt-dlp, no direct fetch, no /media proxy (all of them use the laptop's own
            # connection and would show the real IP). The browser plays it on the cinema screen instead.
            await self._screen(title, tor=True)
            return
        if d.get("ad") or (start < 1.0 and youtube_start(page)):
            start = youtube_start(page) or 0.0          # YouTube seeks to &t= only after 'play' fires
        t_play = time.monotonic()
        try:
            # pause the page video without waiting for it (a busy page can take seconds to answer)
            asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, session=self.video_session,
                                           timeout=5))
            if self.video_session != self.session:
                asyncio.create_task(self._safe("Runtime.evaluate", {"expression": PAUSE_JS}, timeout=5))
            self.resolve_title = title
            await self.broadcast({"t": "video", "state": "resolving", "title": title})
            last = [0.0, -1.0]

            async def progress(pct: float | None, text: str) -> None:
                now = time.monotonic()
                if pct is None:
                    await self.broadcast({"t": "video", "state": "progress", "text": text})
                elif int(pct) != int(last[1]) or now - last[0] > 0.7:
                    last[0], last[1] = now, pct
                    await self.broadcast({"t": "video", "state": "progress", "pct": round(pct, 1), "text": text})

            src = str(d.get("src") or "")
            # 1. not YouTube and the page plays a plain video file: that file IS the video
            if src.startswith(("http://", "https://")) and not is_youtube(page) and not is_youtube(self.url):
                if await self._direct(src, page, title, d, start, need_video_type=True):
                    return
            # 2. an old downloaded flat mp4: instant
            vid = youtube_id(page) or youtube_id(self.url)
            if vid:
                hit = await asyncio.to_thread(cached_flat_file, f"youtube_{vid}")
                if hit:
                    await self._ready_cached(hit, f"youtube_{vid}", title, start)
                    return
            # 3. yt-dlp lookup (the iframe's page for embedded players, then the top page)
            cands = []
            for u in (page, self.url):
                u = youtube_watch_url(u) or u
                if u.startswith("http") and u not in cands:
                    cands.append(u)
            for u in cands:
                yt = is_youtube(u)
                same = _same_site((urlparse(src).hostname or "").lower(), (urlparse(u).hostname or "").lower())
                cookie_urls = YT_COOKIE_URLS if yt else ([u, src] if same else [u])
                cached = self.resolver.cached_info(u) is not None
                if not cached:
                    await progress(None, "Looking up the video...")
                try:
                    t0 = time.monotonic()
                    # a cached lookup needs no cookies (a CDP call can take seconds while the page is busy)
                    info = await self.resolver.lookup(u, [] if cached else await self._cookies(cookie_urls))
                except ResolveError as e:
                    log(f"[video] yt-dlp: no ({e})")
                    continue
                except Exception as e:               # not CancelledError (BaseException): that must propagate
                    log(f"[video] yt-dlp failed: {e!r}")
                    continue
                log(f"[video] lookup {'(cached) ' if cached else ''}{time.monotonic() - t0:.1f}s: "
                    f"{str(info.get('title'))[:60]}")
                try:
                    if await self._from_info(info, u, yt, title, start, progress, cookie_urls):
                        log(f"[video] ready {time.monotonic() - t_play:.1f}s after the play event")
                        return
                except ResolveError as e:
                    log(f"[video] {e}")
            # 4. the page video's own file
            if src.startswith(("http://", "https://")):
                if await self._direct(src, page, title, d, start):
                    return
            # 5. nothing the phone can play: show the live page on the cinema screen
            await self._screen(title)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"[video] resolve failed: {e!r}")
            self.mode = "browse"
            await self.broadcast({"t": "video", "state": "error", "text": f"Could not play this video ({e})"[:200]})
            await self.update_cast()

    async def _from_info(self, info: dict, page: str, yt: bool, title: str, start: float, progress,
                         cookie_urls: list[str]) -> bool:
        """A3.3: separate streams -> progressive -> last-resort download."""
        from video_resolve import content_kind, pick_progressive, pick_streams
        title = str(info.get("title") or title)
        kind = content_kind(info)
        caps = self.caps()
        pick = pick_streams(info, caps, kind)
        if pick:
            await self._ready_streams(info, pick, page, title, start)
            return True
        prog = pick_progressive(info, caps, kind)
        if prog:
            headers = dict(prog.get("http_headers") or {})
            if not yt:
                ck = await self._cookies([prog["url"]])
                if ck:
                    headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)
            ent = {"kind": "proxy", "url": prog["url"], "headers": headers}
            await self._ready_file(ent, info, prog, page, title, start, "progressive")
            return True
        log("[video] no format the phone can stream: last resort, downloading it")
        r = await self.resolver.download(info, await self._cookies(cookie_urls), progress)
        await self._ready_file({"kind": "file", "path": r["path"]}, info,
                               {"format_id": r.get("fid"), "width": r["w"], "height": r["h"], "ext": "mp4",
                                "vcodec": "avc1"}, page, title, start, "downloaded")
        return True

    # ---------------------------------------------------------------- media table
    def _add_media(self, m: dict) -> str:
        now = time.time()
        for k in [k for k, v in self.media.items() if now - v.get("_t", now) > MEDIA_TTL]:
            self.media.pop(k, None)
        while len(self.media) >= MEDIA_MAX:
            self.media.pop(min(self.media, key=lambda k: self.media[k].get("_t", 0)))
        mid = secrets.token_hex(8)
        m["_t"] = now
        m["_sem"] = asyncio.Semaphore(UPSTREAM_PER_MID)
        m["_mid"] = mid
        self.media[mid] = m
        return mid

    def _yt_entry(self, f: dict, page: str, info: dict) -> dict:
        from video_resolve import mime_of, url_expire
        return {"kind": "yt", "url": f["url"], "headers": dict(f.get("http_headers") or {}),
                "fid": str(f.get("format_id")), "vid_key": page, "mime": mime_of(f),
                # yt-dlp's filesize is exact for YouTube; other extractors can be wrong: learn it from upstream
                "size": (int(f.get("filesize") or 0) or None)
                        if str(info.get("extractor_key") or "").lower().startswith("youtube") else None,
                "expire": url_expire(f["url"]),
                "index": None, "chunked": True}

    async def fetch(self, m: dict, ent: dict, a: int, b: int) -> bytes:
        """One closed upstream range of a media entry (refreshes an expired googlevideo URL)."""
        if ent.get("dead"):
            raise OSError("the video address can no longer be refreshed")
        async with m["_sem"]:
            if ent["kind"] == "yt" and time.time() > ent["expire"] - 120:
                await self._refresh(m)
            for attempt in (0, 1):
                used = ent["url"]
                try:
                    data, total = await asyncio.to_thread(_fetch_range, used, ent.get("headers") or {}, a, b)
                    break
                except urllib.error.HTTPError as e:
                    if ent["kind"] == "yt" and e.code in (403, 410) and attempt == 0:
                        if ent["url"] == used:            # nobody refreshed it meanwhile
                            log(f"[media] upstream {e.code}: refreshing the video address")
                            await self._refresh(m, force=True)
                        continue
                    raise
            if total and total != ent.get("size"):
                if ent.get("size"):
                    log(f"[media] {ent.get('fid')}: size {ent['size']} -> {total} (upstream)")
                ent["size"] = total                       # upstream is authoritative
            return data

    async def _refresh(self, m: dict, force: bool = False) -> None:
        """A8: new googlevideo URLs for every track of this mid (one refresh at a time per mid)."""
        task = m.get("_refresh")
        if task is None or task.done():
            if any(e.get("dead") for e in self._tracks(m)):
                raise OSError("the video address can no longer be refreshed")
            if time.monotonic() - m.get("_refresh_failed", -1e9) < 60:
                raise OSError("refresh failed less than a minute ago")
            if not force and all(e["kind"] != "yt" or time.time() < e["expire"] - 120 for e in self._tracks(m)):
                return
            task = m["_refresh"] = asyncio.create_task(self._do_refresh(m))
        await asyncio.shield(task)

    async def _do_refresh(self, m: dict) -> None:
        from video_resolve import url_expire
        ents = [e for e in self._tracks(m) if e["kind"] == "yt"]
        if not ents:
            return
        page = ents[0]["vid_key"]
        try:
            info = await self.resolver.lookup(page, await self._cookies(YT_COOKIE_URLS), force=True)
        except Exception as e:
            m["_refresh_failed"] = time.monotonic()
            log(f"[media] refresh failed: {e}")
            raise
        fmts = {str(f.get("format_id")): f for f in info.get("formats") or []}
        missing = [e["fid"] for e in ents if not (fmts.get(e["fid"]) or {}).get("url")]
        if missing:
            # the format set changed (other client, DRC variants...): the byte offsets of our index belong to
            # the old file, so do not swap in another format. Fail fast from now on (502, no more yt-dlp runs).
            for e in ents:
                e["dead"] = True
            log(f"[media] refresh: format(s) {', '.join(missing)} no longer offered; this stream has ended")
            raise OSError("format no longer offered")
        for e in ents:
            f = fmts[e["fid"]]
            e["url"], e["headers"], e["expire"] = f["url"], dict(f.get("http_headers") or {}), url_expire(f["url"])
        log(f"[media] refreshed the video address ({len(ents)} track(s))")

    @staticmethod
    def _tracks(m: dict) -> list[dict]:
        return [m[k] for k in ("v", "a", "f") if k in m]

    async def index_of(self, m: dict, ent: dict) -> dict | None:
        """G3 index (computed once per entry; False = none)."""
        import media_probe
        if ent.get("index") is None:
            lock = ent.setdefault("_ilock", asyncio.Lock())
            async with lock:
                if ent.get("index") is None:
                    try:
                        head = await self._head(m, ent, 65536)
                        ent["index"] = await media_probe.build_index(
                            lambda a, b: self._ranged(m, ent, a, b), ent.get("size"), ent["mime"], head=head)
                        ent["index"]["size"] = ent.get("size")
                    except Exception as e:
                        log(f"[media] no segment index for {ent.get('fid')}: {e!r}"[:200])
                        ent["index"] = False
        return ent["index"] or None

    async def _head(self, m: dict, ent: dict, n: int) -> bytes:
        """First n bytes (kept, so the index and the header read share one fetch)."""
        async with ent.setdefault("_hlock", asyncio.Lock()):
            h = ent.get("_head") or b""
            if len(h) < n:
                want = max(n, HEAD_BYTES)
                if ent.get("size"):
                    want = min(want, ent["size"])
                h = ent["_head"] = await self.fetch(m, ent, 0, want - 1)
        return h[:n]

    async def _ranged(self, m: dict, ent: dict, a: int, b: int) -> bytes:
        h = ent.get("_head") or b""
        if b < len(h):
            return h[a:b + 1]
        if ent.get("size"):
            b = min(b, ent["size"] - 1)
        out = []
        for s in range(a, b + 1, CHUNK):
            out.append(self.fetch(m, ent, s, min(b, s + CHUNK - 1)))
        return b"".join(await asyncio.gather(*out))

    async def _header_read(self, m: dict | None, ent: dict | None, url_fmt: dict | None) -> tuple[dict | None, bool]:
        """C2 step 1: (parse_projection result, read ok). Uses the entry if it is mp4, else url_fmt."""
        import media_probe
        try:
            if ent is not None and m is not None:
                head = await self._head(m, ent, 262144)
                return await media_probe.read_projection(lambda a, b: self._ranged(m, ent, a, b), head=head), True
            if url_fmt is not None:
                hdrs = dict(url_fmt.get("http_headers") or {})

                async def fetch(a, b):
                    return (await asyncio.to_thread(_fetch_range, url_fmt["url"], hdrs, a, b))[0]
                return await media_probe.read_projection(fetch), True
        except Exception as e:
            log(f"[video] header read failed: {e!r}"[:200])
        return None, False

    # ---------------------------------------------------------------- video: "ready" (G1)
    async def _ready_streams(self, info: dict, pick: dict, page: str, title: str, start: float,
                             force_mode: str | None = None) -> None:
        from video_resolve import (describe_format, detect_projection, header_format, info_key, read_meta,
                                   write_meta)
        import media_probe
        caps = self.caps()
        mode = force_mode or ("mse" if caps.get("mse") != "none" else "split")
        v, a = pick["v"], pick["a"]
        m = {"v": self._yt_entry(v, page, info), "a": self._yt_entry(a, page, info)}
        mid = self._add_media(m)
        key = info_key(info)
        hf = header_format(info, v)
        same = hf is v
        t0 = time.monotonic()
        jobs = [self._header_read(m if same else None, m["v"] if same else None, None if same else hf)]
        if mode == "mse":
            jobs += [self.index_of(m, m["v"]), self.index_of(m, m["a"])]
        res = await asyncio.gather(*jobs, return_exceptions=True)
        container, header_ok = res[0] if not isinstance(res[0], BaseException) else (None, False)
        if mode == "mse" and (isinstance(res[1], BaseException) or not res[1]
                              or isinstance(res[2], BaseException) or not res[2]):
            log("[video] no segment index: the phone plays it with two elements (split)")
            mode = "split"
        mesh_label = None
        if container and container.get("mesh_raw"):
            try:
                mesh = await asyncio.to_thread(media_probe.decode_mesh, container["mesh_raw"])
                mesh_label = mesh.pop("label")
                mesh.pop("yaw_span", None)
                m["_mesh"] = {"label": mesh_label, **mesh}
            except Exception as e:
                log(f"[video] mesh decode failed: {e!r}")
                container = {**container, "proj": None}
        w, h = int(v.get("width") or 0), int(v.get("height") or 0)
        saved = await asyncio.to_thread(read_meta, key)
        det = detect_projection(info, hf or v, container, header_ok, saved, w, h, mesh_label)
        if not m.get("_mesh"):
            det["mesh"] = False
        await asyncio.to_thread(write_meta, key, title=title, w=w, h=h, projection=det["projection"],
                                stereo=det["stereo"], projection_source=det["projection_source"], mesh=det["mesh"])
        log(f"[video] probe {time.monotonic() - t0:.2f}s: projection {det['projection']} ({det['projection_source']})")
        k = f"?k={self.token}"
        idx = mode == "mse"
        fam = pick.get("family", "")
        vdesc = {"src": f"/media/{mid}/v{k}", "index": f"/media/{mid}/v/index{k}" if idx else None,
                 "mime": m["v"]["mime"], "codec": {"vp9mp4": "vp9"}.get(fam, fam) or "unknown",
                 "w": w, "h": h, "fps": round(float(v.get("fps") or 30)), "itag": str(v.get("format_id"))}
        adesc = {"src": f"/media/{mid}/a{k}", "index": f"/media/{mid}/a/index{k}" if idx else None,
                 "mime": m["a"]["mime"], "codec": "opus" if "opus" in str(a.get("acodec")) else "aac"}
        dur = float(info.get("duration") or 0) or ((m["v"].get("index") or {}).get("dur") if idx else None)
        fmt = f"{describe_format(v)} + {describe_format(a)} ({mode})"
        self.cur_play = {"info": info, "kind": pick["kind"], "page": page, "title": title, "start": start,
                         "h": min(w, h) if w and h else h, "mode": mode}
        self.subs_next = self._web_subs(info)
        await self._send_ready(mid, mode, key, title, start, dur, vdesc, adesc, det, fmt)

    async def _ready_file(self, ent: dict, info: dict | None, f: dict | None, page: str, title: str, start: float,
                          how: str, vid_key: str | None = "auto") -> None:
        """Mode "file": one file with picture and sound (progressive, downloaded, cached or the page's own)."""
        from video_resolve import codec_family, detect_projection, info_key, local_moov, read_meta, write_meta
        import media_probe
        f = f or {}
        m = {"f": ent}
        mid = self._add_media(m)
        container, header_ok = None, False
        if ent["kind"] == "file":
            moov = await asyncio.to_thread(local_moov, ent["path"])
            if moov:
                with contextlib.suppress(Exception):
                    container, header_ok = media_probe.parse_projection(moov), True
        elif "mp4" in str(f.get("ext") or ent.get("ctype") or "mp4"):
            try:
                container, header_ok = await asyncio.wait_for(self._header_read(m, ent, None), 6)
            except asyncio.TimeoutError:
                pass
        mesh_label = None
        if container and container.get("mesh_raw"):
            with contextlib.suppress(Exception):
                mesh = await asyncio.to_thread(media_probe.decode_mesh, container["mesh_raw"])
                mesh_label = mesh.pop("label")
                mesh.pop("yaw_span", None)
                m["_mesh"] = {"label": mesh_label, **mesh}
        w, h = int(f.get("width") or 0), int(f.get("height") or 0)
        key = (info_key(info) if info else None) if vid_key == "auto" else vid_key
        saved = await asyncio.to_thread(read_meta, key) if key else None
        det = detect_projection(info or {"title": title}, f, container, header_ok, saved, w, h, mesh_label)
        if not m.get("_mesh"):
            det["mesh"] = False
        if key:
            await asyncio.to_thread(write_meta, key, title=title, w=w, h=h, projection=det["projection"],
                                    stereo=det["stereo"], projection_source=det["projection_source"], mesh=det["mesh"])
        k = f"?k={self.token}"
        fam = codec_family(f) if f.get("vcodec") else None
        vdesc = {"src": f"/media/{mid}/f{k}", "index": None,
                 "mime": ent.get("ctype") or "video/mp4", "codec": {"vp9mp4": "vp9"}.get(fam or "", fam or "unknown"),
                 "w": w, "h": h, "fps": round(float(f.get("fps") or 30)), "itag": str(f["format_id"]) if f.get("format_id") else None}
        dur = float((info or {}).get("duration") or 0) or None
        self.cur_play = None
        self.subs_next = self._web_subs(info) if info else None
        await self._send_ready(mid, "file", key, title, start, dur, vdesc, None, det,
                               f"{f.get('format_id') or '-'} {w}x{h} ({how}, file)")

    async def _ready_cached(self, hit: dict, key: str, title: str, start: float) -> None:
        meta = hit.get("meta") or {}
        src = meta.get("projection_source")
        src = src if src in ("user", "image", "container", "note", "title", "guess") else "guess"
        m = {"f": {"kind": "file", "path": hit["path"]}}
        mid = self._add_media(m)
        w, h = int(hit.get("w") or 0), int(hit.get("h") or 0)
        det = {"projection": "flat", "stereo": "mono", "projection_source": src, "mesh": False, "mesh_label": None}
        vdesc = {"src": f"/media/{mid}/f?k={self.token}", "index": None, "mime": "video/mp4", "codec": "avc1",
                 "w": w, "h": h, "fps": 30, "itag": None}
        self.cur_play = None
        await self._send_ready(mid, "file", key, str(hit.get("title") or title), start, None, vdesc, None, det,
                               f"{w}x{h} (cached file)")

    def _web_subs(self, info: dict) -> list[dict]:
        """T3: subtitles of a web video (YouTube's own + automatic captions). Never for Tor windows."""
        import subtitles
        tab = self.sess_tab.get(self.video_session) or self.tab
        if tab is not None and tab.tor:
            return []
        with contextlib.suppress(Exception):
            return subtitles.for_youtube(info)
        return []

    def _hist_started(self, key: str | None, title: str, start: float, dur) -> None:
        """T2: the theater library remembers this video (a gallery file or the browser page; never Tor)."""
        import hashlib
        import theater_lib
        src, self.hist_src = self.hist_src, None
        self.hist_key = None
        if src is None:
            tab = self.sess_tab.get(self.video_session) or self.tab
            page = self.resolve_top or self.url
            if tab is None or tab.tor or not page.startswith("http"):
                return
            src = ("web", page)
        k = key or (src[0] + "_" + hashlib.sha1(src[1].encode()).hexdigest()[:16])
        with contextlib.suppress(Exception):
            theater_lib.started(k, title, src[0], src[1], start, dur)
            self.hist_key = k

    async def theater_play(self, key) -> None:
        """T2: Now showing -> resume a video where it was left."""
        import theater_lib
        e = theater_lib.get(str(key or ""))
        if e is None:
            await self.toast("That video is no longer in the list")
            return
        pos = float(e.get("pos") or 0)
        if e.get("dur") and pos > float(e["dur"]) - theater_lib.end_margin(float(e["dur"])):
            pos = 0.0                                        # watched to the end: from the start
        if e["kind"] == "gallery":
            path = Path(e["src"])
            if not path.is_file():
                await self.toast("That file is gone from the laptop")
                return
            await self.gallery_play_path(path, pos)
            return
        if self.tab is None or self.tab.tor:
            await self.toast("Switch to a normal window first (not a Tor window)")
            return
        if self.mode != "browse":
            await self.leave_video(None)
        url, before = e["src"], self.url
        if before.split("#")[0] != url.split("#")[0]:
            await self._navigate(url, self.session)
            for _ in range(40):                              # the page moved before the lookup starts (otherwise
                if self.url != before:                       # the move would cancel the lookup)
                    break
                await asyncio.sleep(0.2)
            await asyncio.sleep(0.8)
        log(f"[theater] resume {e['title'][:60]} at {pos:.0f}s")
        self.start_resolve({"page": url, "top": True, "src": "", "t": pos, "session": self.session,
                            "title": e["title"], "user": True})

    async def _send_ready(self, mid: str, mode: str, key: str | None, title: str, start: float, dur,
                          vdesc: dict, adesc: dict | None, det: dict, fmt: str) -> None:
        if key:
            self.issued_vids.add(key)
        import subtitles
        tracks, self.subs_next = self.subs_next or [], None
        if mid in self.media:
            self.media[mid]["subs"] = tracks
        msg = {"t": "video", "state": "ready", "mode": mode, "vid": key, "title": title,
               "start": round(max(0.0, start), 2), "duration": round(dur, 3) if dur else None,
               "src": vdesc["src"], "v": vdesc, "a": adesc, "w": vdesc["w"], "h": vdesc["h"],
               "projection": det["projection"], "stereo": det["stereo"],
               "projection_source": det["projection_source"],
               "mesh": f"/media/{mid}/mesh?k={self.token}" if det.get("mesh") else None,
               "mesh_label": det.get("mesh_label") if det.get("mesh") else None,
               "image_test": det["projection_source"] in ("title", "guess"), "format": fmt,
               "subs": subtitles.public(tracks), "subs_url": f"/subs/{mid}?k={self.token}" if tracks else None}
        if tracks:
            log(f"[video] subtitles: {', '.join(t['label'] for t in tracks)}"[:200])
        self.mode = "vr"
        self.video_msg = msg
        self._hist_started(key, title, start, dur)
        await self.broadcast(msg)
        await self.update_cast()                            # page picture not needed while the phone plays
        log(f"[video] READY ({mode}): {title[:60]} | {fmt} | {det['projection']} ({det['projection_source']}) "
            f"start={start:.1f}s")

    async def _direct(self, src: str, page: str, title: str, d: dict, start: float,
                      need_video_type: bool = False) -> bool:
        """Serve the page video's own http(s) file through /media (browser cookies, UA and Referer)."""
        src_host, page_host = (urlparse(src).hostname or "").lower(), (urlparse(page).hostname or "").lower()
        top_host = (urlparse(self.url).hostname or "").lower()
        if not await self._src_on_page(d.get("session") or self.session, src):
            log("[video] direct file refused: no <video> on the page plays that address")
            return False
        if src_host not in (page_host, top_host) and await asyncio.to_thread(_private_host, src_host):
            log("[video] direct file refused: a private/local address that is not the page's own host")
            return False
        headers = {"User-Agent": self.ua, "Referer": page}
        # the browser's cookies only for the page's own site (no cross-site cookie-bearing GETs from the laptop)
        if _same_site(src_host, top_host) or _same_site(src_host, page_host):
            ck = await self._cookies([src])
            if ck:
                headers["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in ck)
        ok, ctype = await asyncio.to_thread(_probe_url, src, headers)
        lc = ctype.lower()
        if ok and any(bad in lc for bad in ("mpegurl", "dash+xml", "text/", "html", "json", "xml")):
            log(f"[video] page video is not a file ({ctype})")
            return False                     # HLS/DASH playlist or a web page: the phone cannot play it as a file
        if ok and need_video_type and not lc.startswith("video/"):
            return False                     # unknown type: let yt-dlp have a go first
        if not ok:
            log("[video] direct file not reachable")
            return False
        w, h = int(d.get("w") or 0), int(d.get("h") or 0)
        log(f"[video] direct file ({ctype}, {w}x{h})")
        ent = {"kind": "proxy", "url": src, "headers": headers, "ctype": ctype.split(";")[0].strip() or "video/mp4"}
        await self._ready_file(ent, None, {"width": w, "height": h, "ext": "mp4" if "mp4" in lc else lc},
                               page, title, start, "page file", vid_key=None)
        return True

    async def _src_on_page(self, sid: str, src: str) -> bool:
        """Is `src` really the address of a <video> in that frame (not just something a page reported)?"""
        expr = ("(() => { const s = %s; for (const v of document.getElementsByTagName('video'))"
                " if (String(v.currentSrc || v.src || '') === s) return true; return false; })()" % json.dumps(src))
        r = await self._safe("Runtime.evaluate", {"expression": expr, "returnByValue": True}, session=sid, timeout=5)
        return ((r or {}).get("result") or {}).get("value") is True

    async def _pagevid_send(self) -> None:
        """Where the page's video is (time, length, paused), for the phone's player bar in screen mode."""
        sid = self.video_session or self.session
        r = await self._safe("Runtime.evaluate", {"expression": f"(() => {{ const v = {MAIN_VIDEO_JS}; return v ?"
                             " [v.currentTime, isFinite(v.duration) ? v.duration : 0, v.paused] : null; })()",
                             "returnByValue": True}, session=sid, timeout=3)
        val = ((r or {}).get("result") or {}).get("value")
        if isinstance(val, list) and len(val) == 3:
            await self.broadcast({"t": "pagevid", "time": round(float(val[0] or 0), 2), "dur": round(float(val[1] or 0), 1),
                                  "paused": bool(val[2])})

    async def _pagevid_loop(self) -> None:
        while self.mode == "screen":
            with contextlib.suppress(Exception):
                await self._pagevid_send()
            await asyncio.sleep(1.0)
        self.pagevid_task = None

    def _pagevid_start(self) -> None:
        if not getattr(self, "pagevid_task", None):
            self.pagevid_task = asyncio.create_task(self._pagevid_loop())

    async def _screen(self, title: str, tor: bool = False) -> None:
        self.mode = "screen"
        self.fs_screen = False
        msg = {"t": "video", "state": "screen", "title": title}
        self.video_msg = msg
        self.suppress_until = time.monotonic() + 3
        self._pagevid_start()
        await self.broadcast(msg)
        await self.update_cast()
        if HEADLESS:
            fs = " try { if (!document.fullscreenElement && v.requestFullscreen) v.requestFullscreen(); } catch (_) {}"
        else:      # requestFullscreen would put the hidden window on the laptop's monitor
            fs = f" ({PSEUDO_FS_FN}).call(v, true);"
        js = (f"(() => {{ const v = {MAIN_VIDEO_JS}; if (!v) return false;"
              f" try {{ v.play(); }} catch (_) {{}} {fs} return true; }})()")
        sid = self.video_session or self.session
        await self._eval(sid, js, userGesture=True, awaitPromise=False)
        if not HEADLESS:
            await self._pseudo_fs_owner(sid, True)
        if tor:
            await self.toast("Tor window: the video plays in the browser on the big screen (streaming it to the "
                             "phone would bypass Tor)" + (" - the sound plays on the laptop" if LAPTOP_SOUND else ""))
            log("[video] SCREEN mode (Tor window, no lookup)")
        else:
            await self.toast("Showing the browser picture on the big screen"
                             + (" - the sound plays on the laptop" if LAPTOP_SOUND else ""))
            log(f"[video] SCREEN mode: {title[:60]}")

    async def _on_fullscreen(self, tab: Tab, on: bool, title: str, sid: str = "", top: bool = True) -> None:
        """B2: the site's own full-screen button (or F key, double-click, an embedded player's button). Brave
        really goes full screen (its window is kept off the monitor by the window guard) and the page then
        fills the browser picture: the phone shows that picture on the big screen. The site's own exit
        button (or Esc) brings the phone back to the browser; B on the phone ends the site's full screen."""
        if on and tab.tor and not HEADLESS:
            # Tor window (no emulation there): Brave went really full screen. That gives the hidden window the
            # monitor's size (the picture only fills part of the big screen) and flashes on the laptop: make
            # the same element fill the page instead, then end the real full screen.
            self.fs_ignore_off = time.monotonic() + 3
            await self._eval(tab.session, f"(() => {{ const el = document.fullscreenElement; if (!el) return false;"
                             f" const f = {PSEUDO_FS_FN}; f.call(document.documentElement, false); f.call(el, true);"
                             f" document.exitFullscreen().catch(() => {{}}); return true; }})()")
            asyncio.create_task(self._refit(tab))
        if on:
            if self.mode != "browse":                  # VR (page paused) / resolving / already on the big screen
                return
            self.mode = "screen"
            self.fs_screen = True
            self.video_session = sid or tab.session
            if not top and not HEADLESS:
                await self._pseudo_fs_owner(self.video_session, True)   # the <iframe> fills the page
                title = tab.title
            title = re.sub(r"\s*-\s*YouTube$", "", re.sub(r"^\(\d+\)\s*", "", title)) or "Full screen"
            msg = {"t": "video", "state": "screen", "title": title}
            self.video_msg = msg
            await self.broadcast(msg)
            await self.update_cast()
            self._pagevid_start()
            log(f"[video] the page went full screen: big screen ({self._lurl(tab, tab.url, 80)})")
        elif self.mode == "screen" and self.fs_screen and self._owns_video(tab)                 and (not sid or sid == self.video_session) and time.monotonic() > self.fs_ignore_off:
            if not top and not HEADLESS:
                await self._pseudo_fs_owner(self.video_session, False)
            self.fs_screen = False
            self.mode = "browse"
            self.video_msg = None
            await self.broadcast({"t": "video", "state": "exit"})
            await self.update_cast()
            log("[video] the page left full screen: back to the browser")

    async def _pseudo_fs_owner(self, sid: str, on: bool) -> None:
        """Screen mode for a video in an iframe (an embedded player, its own session): the <iframe> element in
        the window's top page fills the page too (one level of nesting; best effort)."""
        tab = self.sess_tab.get(sid)
        if tab is None or sid == tab.session or not tab.session:
            return
        if not on:
            await self._eval(tab.session, f"({PSEUDO_FS_FN}).call(document.documentElement, false)")
            return
        with contextlib.suppress(Exception):
            ft = await self.cdp.call("Page.getFrameTree", session=sid, timeout=5)
            fid = ft["frameTree"]["frame"]["id"]
            own = await self.cdp.call("DOM.getFrameOwner", {"frameId": fid}, session=tab.session, timeout=5)
            rp: dict = {"backendNodeId": own["backendNodeId"]}
            if tab.tor:
                rp["executionContextId"] = await self._world(tab.session)
            obj = (await self.cdp.call("DOM.resolveNode", rp, session=tab.session, timeout=5))["object"]
            await self.cdp.call("Runtime.callFunctionOn", {"objectId": obj["objectId"], "functionDeclaration":
                                PSEUDO_FS_FN, "arguments": [{"value": True}]}, session=tab.session, timeout=5)

    async def gallery_play(self, r, p) -> None:
        """Gallery: a video file from the laptop's folders -> the phone's own player (seekable; 360 / 3D from
        the file name, the phone's picture test, or the user's Y choice, remembered per file)."""
        import hashlib
        import gallery
        from video_resolve import PROJECTIONS, STEREO_OF, find_ffmpeg, find_ffprobe, guess_projection, read_meta
        path = gallery.resolve(r, p)
        if path is None or not path.is_file() or gallery.kind(path) != "vid":
            await self.toast("That video is not in the gallery folders")
            return
        await self.gallery_play_path(path, 0.0)

    async def gallery_play_path(self, path: Path, start: float) -> None:
        import hashlib
        import gallery
        from video_resolve import PROJECTIONS, STEREO_OF, find_ffmpeg, find_ffprobe, guess_projection, read_meta
        if self.mode != "browse":
            await self.leave_video(None)
        w, h = await asyncio.to_thread(gallery.video_size, path, find_ffprobe(find_ffmpeg()))
        key = "gallery_" + hashlib.sha1(str(path).lower().encode()).hexdigest()[:16]
        meta = await asyncio.to_thread(read_meta, key) or {}
        proj, src = meta.get("user_projection") or meta.get("projection"), meta.get("projection_source")
        if proj not in PROJECTIONS:
            proj, src = guess_projection({"title": path.stem}, w, h)
        if src not in ("user", "image", "container", "note", "title", "guess"):
            src = "guess"
        det = {"projection": proj, "stereo": STEREO_OF.get(proj, "mono"), "projection_source": src,
               "mesh": False, "mesh_label": None}
        info = await asyncio.to_thread(gallery.probe, path, find_ffprobe(find_ffmpeg()))
        how = gallery.plan(path, info)
        self.cur_play = None
        self.hist_src = ("gallery", str(path))
        import subtitles
        with contextlib.suppress(Exception):
            self.subs_next = subtitles.for_file(path, info)
        if how == "direct":
            mid = self._add_media({"f": {"kind": "file", "path": str(path)}})
            vdesc = {"src": f"/media/{mid}/f?k={self.token}", "index": None, "mime": "video/mp4", "codec": "avc1",
                     "w": w, "h": h, "fps": 30, "itag": None}
            await self._send_ready(mid, "file", key, path.stem, max(0.0, start), info.get("dur") or None, vdesc, None,
                                   det, f"{w}x{h} (gallery)")
            return
        # MKV / WEBRip / HEVC / AC3 ...: the laptop streams it as fragmented MP4 (H.264 + AAC) from any point
        mid = self._add_media({"tx": {"path": str(path), "how": how, "info": info, "enc": "qsv_hw"}})
        codec = gallery.avc_codec(info) if how == "copy" else "avc1.640029"
        mime = f'video/mp4; codecs="{codec}' + (', mp4a.40.2"' if info.get("a") else '"')
        if how == "convert":
            w, h = min(w, 1920), round(h * min(1.0, 1920 / w)) if w else h
        vdesc = {"src": f"/tx/{mid}?k={self.token}", "index": None, "mime": mime, "codec": codec,
                 "w": w, "h": h, "fps": 30, "itag": None}
        log(f"[video] {path.suffix} {info.get('v')}/{info.get('a')} {info.get('pix')}: "
            f"{'repacked as MP4' if how == 'copy' else 'converted to H.264 (laptop GPU)'} while it streams")
        await self._send_ready(mid, "tx", key, path.stem, max(0.0, start), info.get("dur") or None, vdesc, None,
                               det, f"{w}x{h} ({'repacked' if how == 'copy' else 'converted'})")

    def screen_tab(self) -> Tab | None:
        """S1: the tab whose page is on the big screen (the video's tab, else the active one)."""
        if self.video_session and self.video_session in self.sess_tab:
            return self.sess_tab[self.video_session]
        return self.tabs.get(self.active)

    async def screen_window(self, tab: Tab) -> int | None:
        """S1: the real Brave window of a tab. Every window is parked at the same off-screen spot, so nudge
        this one down for a moment, see which window moved, and park it again (the page notices nothing)."""
        w = win()
        if HEADLESS or w is None or self.cdp.proc is None:
            return None
        h = self.scr_hwnd.get(tab.target)
        if h and await asyncio.to_thread(page_area, h):
            return h
        try:
            r = await self.cdp.call("Browser.getWindowForTarget", {"targetId": tab.target}, timeout=5)
            b = r.get("bounds") or {}
            if b.get("windowState", "normal") != "normal":
                return None                           # real full screen (Tor): leave it to the JPEG screencast
            await self.cdp.call("Browser.setWindowBounds", {"windowId": r["windowId"], "bounds": {"top": 300}}, timeout=5)
            for _ in range(10):
                await asyncio.sleep(0.05)
                h = await asyncio.to_thread(_brave_window_moved, self.cdp.proc.pid, 150)
                if h:
                    break
        except Exception:
            h = None
        finally:
            await self._park(tab.target, sweep=False)
        if h:
            self.scr_hwnd[tab.target] = h
        return h

    def desk_source(self) -> str | None:
        """GM2: the capture source while a laptop game is on the big screen (only its window)."""
        g = self.desk_game
        return f"gfxcapture=hwnd={g['hwnd']}:capture_cursor=0:max_framerate={DESK_FPS}" if g else None

    async def game_play(self, gid: str) -> None:
        """GM2: start a laptop game (or go back to it) and stream its window like the Desktop planet."""
        import games
        import laptop_games
        import profiles
        g = await asyncio.to_thread(games.get, gid)
        if g is None or g["kind"] != "laptop" or gid in profiles.hidden_games(self.profile_id):
            await self.toast("That game is not in the list")
            return
        was_running = laptop_games.alive(gid)
        await self.toast(f"{g['name']}: {'back to it' if was_running else 'starting on the laptop'}…")
        try:
            await asyncio.to_thread(laptop_games.start, g)
        except OSError as e:
            await self.toast(f"Could not start {g['name']}: {e}"[:160])
            return
        hwnd = await asyncio.to_thread(laptop_games.find_window, g, 5 if was_running else 45)
        if not hwnd:
            await self.toast(f"{g['name']}: no game window found (windowed or borderless only)")
            await self.broadcast({"t": "games", "changed": True})
            return
        if self.mode != "browse":
            await self.leave_video(None)
        await asyncio.to_thread(laptop_games.focus, hwnd)
        self.desk_game = {"id": gid, "name": g["name"], "hwnd": hwnd}
        self.mode = "desktop"
        self.video_msg = {"t": "video", "state": "screen", "title": g["name"], "desktop": True, "game": True}
        await self.broadcast(self.video_msg)
        await self.update_cast()
        self.audio.ensure()
        log(f"[games] {g['name']} on the big screen (window {hwnd:#x}; the laptop's controller plays it)")
        asyncio.create_task(self._game_watch(hwnd))

    async def _game_watch(self, hwnd: int) -> None:
        import laptop_games
        while self.mode == "desktop" and self.desk_game and self.desk_game["hwnd"] == hwnd:
            await asyncio.sleep(2)
            if not laptop_games.window_ok(hwnd) and self.desk_game and self.desk_game["hwnd"] == hwnd:
                await self.toast(f"{self.desk_game['name']} closed")
                await self.leave_video(None)
                return

    async def enter_desktop(self) -> None:
        """B3: Home -> Desktop planet: the laptop's screen on the big screen (Brave's picture stops meanwhile)."""
        if self.mode == "desktop":
            await self.broadcast(self.video_msg or {})
            return
        if self.mode != "browse":
            await self.leave_video(None)
        self.desk_game = None
        self.mode = "desktop"
        self.video_msg = {"t": "video", "state": "screen", "title": "Desktop", "desktop": True}
        await self.broadcast(self.video_msg)
        await self.update_cast()
        self.audio.ensure()
        log("[desktop] the laptop's screen is on the big screen (the controller drives its mouse)")

    async def leave_video(self, at, origin: "Client | None" = None) -> None:
        if self.mode == "desktop":
            if self.desk_game:
                log(f"[games] {self.desk_game['name']} off the big screen (it keeps running on the laptop)")
            self.desk_game = None
            self.mode = "browse"
            self.video_msg = None
            for c in list(self.clients):
                if c is not origin:
                    await c.text({"t": "video", "state": "exit"})
            await self.update_cast()
            self.audio.ensure()
            log("[desktop] back to the browser")
            return
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()
        was = self.mode
        self.mode = "browse"
        self.fs_screen = False
        self.video_msg = None
        self.cur_play = None
        self.suppress_until = time.monotonic() + 2.5
        js = (f"(() => {{ try {{ if (document.fullscreenElement) document.exitFullscreen(); }} catch (_) {{}}"
              f" ({PSEUDO_FS_FN}).call(document.documentElement, false); const v = {MAIN_VIDEO_JS}; if (!v) return false;")
        try:
            t = float(at) if at is not None else None
        except (TypeError, ValueError):
            t = None
        if self.hist_key and t is not None and t >= 0:
            import theater_lib
            theater_lib.position(self.hist_key, t, force=True)
        self.hist_key = None
        if t is not None and t >= 0:
            js += f" try {{ v.currentTime = {t:.3f}; }} catch (_) {{}}"
        js += " try { v.pause(); } catch (_) {} return true; })()"
        if was != "browse":
            sid = self.video_session or self.session
            await self._eval(sid, js, userGesture=True)
            if not HEADLESS and was == "screen":
                await self._pseudo_fs_owner(sid, False)
            log(f"[video] back to the browser (from {was}{'' if t is None else f', at {t:.1f}s'})")
            # every phone (except the one whose B started this) must leave VR too
            for c in list(self.clients):
                if c is not origin or (was == "vr" and t is None):
                    await c.text({"t": "video", "state": "exit"})
        await self.update_cast()
        if self.last_jpeg:
            for c in list(self.clients):
                c.push_frame(self.last_jpeg)

    # ---------------------------------------------------------------- phone connect
    async def add_client(self, c: Client) -> None:
        self.clients.add(c)
        self.sent_info = None
        self._info()
        await c.text(self._tabs_msg())
        if self.video_msg:
            await c.text(self.video_msg)
        elif self.mode == "resolving":                 # so its progress bar (and B = cancel) work
            await c.text({"t": "video", "state": "resolving", "title": self.resolve_title or "video"})
        if self.last_jpeg and self.mode != "vr":
            c.push_frame(self.last_jpeg)
        await self.update_cast()

    async def remove_client(self, c: Client) -> None:
        c.alive = False
        c.ev.set()
        self.clients.discard(c)
        await self.update_cast()

    def status_line(self) -> str:
        ids = list(self.tabs)
        win = f"window {ids.index(self.active) + 1}/{len(ids)}" if self.active in ids else "no window"
        return f"{len(self.clients)} phone(s) | {win} | {self.mode} | "                + ("Tor window" if self.tab.tor else (self.title or self.url))


def _video_key(d: dict) -> str:
    """Identity of a played video: the YouTube id, else page URL (no #fragment) + the file URL."""
    from video_resolve import youtube_id
    page = str(d.get("page") or "")
    vid = youtube_id(page)
    if vid:
        return "yt:" + vid
    return page.split("#")[0] + "|" + str(d.get("src") or "")[:300]


def _devtools_url(port: int) -> str | None:
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
            return json.loads(r.read()).get("webSocketDebuggerUrl")
    except Exception:
        return None


def _private_host(host: str) -> bool:
    """Loopback / LAN / link-local / reserved address (or a name that resolves to one)."""
    import ipaddress
    host = (host or "").strip("[]").lower()
    if not host or host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return True
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(ai[4][0].split("%")[0]) for ai in socket.getaddrinfo(host, None)]
        except OSError:
            return False                               # cannot resolve: the fetch fails anyway
    return any(a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_unspecified
               or a.is_multicast for a in addrs)


def _site(host: str) -> str:
    """Rough registrable domain ("www.example.co.uk" -> "example.co.uk"); IP addresses stay as they are."""
    host = (host or "").strip("[]").lower().rstrip(".")
    if re.fullmatch(r"[\d.]+|[0-9a-f:]+", host):
        return host
    p = host.split(".")
    if len(p) >= 3 and len(p[-1]) == 2 and p[-2] in ("co", "com", "net", "org", "gov", "ac", "edu", "ne", "or"):
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def _same_site(a: str, b: str) -> bool:
    return bool(a) and bool(b) and _site(a) == _site(b)


class _SameHostCookies(urllib.request.HTTPRedirectHandler):
    """urllib copies every request header to a redirect target, on ANY host. The Cookie header we
    add holds the browser's (signed-in) cookies for the original host only: drop it, and any
    Authorization, as soon as a redirect leaves that host (e.g. site -> CDN, or an open redirect)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            old, nu = urlparse(req.full_url), urlparse(new.full_url)
            if ((nu.hostname or "").lower() != (old.hostname or "").lower() and _private_host(nu.hostname or "")
                    and not _private_host(old.hostname or "")):
                raise urllib.error.HTTPError(newurl, 403, "redirect to a private address refused", headers, fp)
            downgrade = old.scheme == "https" and nu.scheme != "https"
            if (nu.hostname or "").lower() != (old.hostname or "").lower() or downgrade:
                for h in ("Cookie", "Authorization"):
                    new.headers.pop(h, None)
                    new.unredirected_hdrs.pop(h, None)
        return new


_HTTP = urllib.request.build_opener(_SameHostCookies)


def _probe_url(url: str, headers: dict) -> tuple[bool, str]:
    """Does the page video's URL answer us (bytes 0-0)?"""
    req = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-0"})
    try:
        with _HTTP.open(req, timeout=15) as r:
            ctype = r.headers.get("Content-Type", "")
            return r.status in (200, 206), ctype
    except Exception:
        return False, ""


def _fetch_range(url: str, headers: dict, a: int, b: int) -> tuple[bytes, int | None]:
    """One closed upstream range bytes=a-b -> (data, total size from Content-Range | None).
    HTTPError propagates (403/410 = expired googlevideo URL)."""
    req = urllib.request.Request(url, headers={**headers, "Range": f"bytes={a}-{b}"})
    with _HTTP.open(req, timeout=20) as r:
        total = None
        m = re.search(r"/(\d+)\s*$", r.headers.get("Content-Range", "") or "")
        if m:
            total = int(m.group(1))
        if r.status == 200:                            # Range ignored: only usable from byte 0
            if a != 0:
                raise OSError("upstream ignores Range")
            total = int(r.headers.get("Content-Length") or 0) or None
            return r.read(b + 1), total
        data = r.read()
    return data, total


# ================================================================ web app
def _cleanup_response_class():
    from starlette.responses import StreamingResponse

    class _CleanupStreamingResponse(StreamingResponse):
        """StreamingResponse that always runs `on_end` (also when the client left before the body started)."""

        def __init__(self, content, on_end, **kw) -> None:
            super().__init__(content, **kw)
            self._on_end = on_end

        async def __call__(self, scope, receive, send) -> None:
            try:
                await super().__call__(scope, receive, send)
            finally:
                self._on_end()
                with contextlib.suppress(Exception):
                    await self.body_iterator.aclose()
    return _CleanupStreamingResponse


def build_app(vb: VRBrowser, ph) -> "FastAPI":
    _CleanupStreamingResponse = _cleanup_response_class()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    key_b = vb.token.encode()

    def key_ok(k: str | None) -> bool:
        if not k:
            return False
        if hmac.compare_digest(k.encode("utf-8", "replace"), key_b):
            return True
        import devices
        return devices.check(k) is not None

    nostore = {"Cache-Control": "no-store"}

    @app.get("/")
    async def index(request: Request):
        if not key_ok(request.query_params.get("k")):
            ip = request.client.host if request.client else "?"
            log(f"[web] {ip} opened the page without the access key -> 403")
            return HTMLResponse("<h1>403</h1><p>Open the full address printed in the laptop window (it ends in ?k=...).</p>",
                                status_code=403, headers=nostore)
        page = WEB / "index.html"
        if not page.is_file():
            return HTMLResponse("<h1>web/index.html is missing</h1>", status_code=500, headers=nostore)
        ip = request.client.host if request.client else "?"
        log(f"[web] page loaded by {ip} ({request.headers.get('user-agent', '')[:80]})")
        return Response(page.read_bytes(), media_type="text/html; charset=utf-8", headers=nostore)

    pair_tries: dict[str, list] = {}               # ip -> [count, window start]

    @app.get("/pair")
    async def pair_page():
        return HTMLResponse(PAIR_HTML, headers=nostore)

    @app.post("/pair/claim")
    async def pair_claim(request: Request):
        import devices
        origin, host = request.headers.get("origin"), request.headers.get("host", "")
        if origin and origin != f"https://{host}":
            return JSONResponse({"ok": False, "why": "wrong origin"}, status_code=403)
        ip = request.client.host if request.client else "?"
        t = pair_tries.setdefault(ip, [0, time.monotonic()])
        if time.monotonic() - t[1] > 300:
            t[0], t[1] = 0, time.monotonic()
        t[0] += 1
        if t[0] > 12:
            return JSONResponse({"ok": False, "why": "Too many tries: wait 5 minutes."}, status_code=429)
        try:
            body = await request.json()
        except Exception:
            body = {}
        key, why = devices.claim(body.get("code"), body.get("name"), request.headers.get("user-agent", ""))
        if not key:
            return JSONResponse({"ok": False, "why": why})
        dev = devices.check(key)
        log(f"[pair] new phone {dev['name'] if dev else '?'!r} from {ip}")
        return JSONResponse({"ok": True, "url": f"/?k={key}", "name": dev["name"] if dev else ""})

    @app.get("/ca.crt")
    async def ca_crt():
        return Response(ph.ca_der(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="cross-reality-home-ca.crt"'})

    def get_media(mid: str, request: Request):
        if not key_ok(request.query_params.get("k")):
            return None, Response(status_code=403)
        m = vb.media.get(mid)
        if not m:
            return None, Response(status_code=404)
        return m, None

    @app.get("/media/{mid}.mp4")
    async def media_v1(mid: str, request: Request):
        m, err = get_media(mid, request)
        if err:
            return err
        return await serve_track(m, "f", request)

    @app.get("/media/{mid}/{track}")
    async def media_track(mid: str, track: str, request: Request):
        m, err = get_media(mid, request)
        if err:
            return err
        if track == "mesh":
            if not m.get("_mesh"):
                return Response(status_code=404)
            return JSONResponse(m["_mesh"], headers=nostore)
        return await serve_track(m, track, request)

    @app.get("/media/{mid}/{track}/index")
    async def media_index(mid: str, track: str, request: Request):
        m, err = get_media(mid, request)
        if err:
            return err
        ent = m.get(track) if track in ("v", "a", "f") else None
        if not ent or ent.get("kind") != "yt":
            return Response(status_code=404)
        idx = await vb.index_of(m, ent)
        if not idx:
            return Response(status_code=404, headers=nostore)
        return JSONResponse(idx, headers=nostore)

    async def serve_track(m: dict, track: str, request: Request):
        ent = m.get(track) if track in ("v", "a", "f") else None
        if not ent:
            return Response(status_code=404)
        rng = request.headers.get("range")
        if ent["kind"] == "file":
            return file_response(Path(ent["path"]), rng)
        if ent["kind"] == "yt":
            return await yt_response(m, ent, rng)
        return await proxy_response(ent, rng)

    async def yt_response(m: dict, ent: dict, rng: str | None):
        """A8: closed 2 MiB upstream chunks, 3 in parallel, honest Content-Range, refresh on expiry."""
        try:
            if not ent.get("size"):
                await vb.fetch(m, ent, 0, 0)                  # learns the size from Content-Range
        except Exception as e:
            log(f"[media] upstream failed: {e!r}"[:200])
            return Response(status_code=502)
        size = int(ent.get("size") or 0)
        if size <= 0:
            return Response(status_code=502)
        hdr = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
        status = 200
        if rng:
            mm = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", rng)
            if not mm or (not mm.group(1) and not mm.group(2)):
                return Response(status_code=416, headers={**hdr, "Content-Range": f"bytes */{size}"})
            if mm.group(1):
                a = int(mm.group(1))
                if mm.group(2):
                    b = min(int(mm.group(2)), size - 1, a + MAX_RANGE - 1)
                else:
                    b = min(size - 1, a + OPEN_RANGE - 1)
            else:
                a, b = max(0, size - int(mm.group(2))), size - 1
                b = min(b, a + MAX_RANGE - 1)
            if a >= size or a > b:
                return Response(status_code=416, headers={**hdr, "Content-Range": f"bytes */{size}"})
            status = 206
            hdr["Content-Range"] = f"bytes {a}-{b}/{size}"
        else:
            a, b = 0, size - 1
        hdr["Content-Length"] = str(b - a + 1)
        spans = [(s, min(b, s + CHUNK - 1)) for s in range(a, b + 1, CHUNK)]
        pending: collections.deque = collections.deque()
        nxt = 0

        def fill() -> None:
            nonlocal nxt
            while len(pending) < PARALLEL_CHUNKS and nxt < len(spans):
                pending.append(asyncio.create_task(vb.fetch(m, ent, *spans[nxt])))
                nxt += 1

        def cancel_pending() -> None:
            for t in pending:
                t.cancel()
            pending.clear()

        fill()
        try:
            first = await pending[0]                      # an error now is still a clean 502
        except BaseException as e:                        # also CancelledError (the phone gave up)
            cancel_pending()
            if not isinstance(e, Exception):
                raise
            log(f"[media] upstream failed: {e!r}"[:200])
            return Response(status_code=502)

        async def body():
            try:
                pending.popleft()
                yield first
                while pending or nxt < len(spans):
                    fill()
                    data = await pending.popleft()
                    yield data
                    fill()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log(f"[media] stream stopped: {e!r}"[:200])
            finally:
                cancel_pending()

        ctype = ent["mime"].split(";")[0].strip()
        # if the phone aborts before the body starts (MSE seeks abort their fetch), Starlette never runs the
        # generator, so its finally does not run either: cancel the prefetched chunks when the response ends
        return _CleanupStreamingResponse(body(), cancel_pending, status_code=status, media_type=ctype, headers=hdr)


    @app.websocket("/ws/vr")
    async def ws_vr(ws: WebSocket):
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        if not key_ok(ws.query_params.get("k")) or (origin and origin != f"https://{host}"):
            log(f"[ws] refused {ws.client.host if ws.client else '?'} (key or origin)")
            await ws.close(code=1008)
            return
        await ws.accept()
        c = Client(ws)
        import devices
        dev = devices.check(c.key)
        c.device = dev["name"] if dev else "?"
        log(f"[ws] phone connected {c.ip} ({c.device})")
        tasks = [asyncio.create_task(c.frame_loop()), asyncio.create_task(c.pad_loop())]
        await vb.add_client(c)
        try:
            while c.alive:
                raw = await ws.receive_text()
                if len(raw) > 10000:
                    continue
                try:
                    m = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(m, dict):
                    try:
                        await vb.handle(c, m)
                    except (WebSocketDisconnect, RuntimeError):
                        raise
                    except Exception as e:                 # log it, keep the phone connected
                        log(f"[ws] {c.ip}: {m.get('t')!r} failed: {e!r}")
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception as e:
            log(f"[ws] {c.ip}: {e!r}")
        finally:
            await vb.remove_client(c)
            for t in tasks:
                t.cancel()
            log(f"[ws] phone disconnected {c.ip} ({c.frames} frames sent)")

    gallery_sem = asyncio.Semaphore(3)                    # thumbnails made at once (Pillow / ffmpeg)

    @app.get("/gallery/list")
    async def gallery_list(request: Request):
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import gallery
        q = request.query_params
        return JSONResponse(await asyncio.to_thread(gallery.listing, q.get("r"), q.get("p")), headers=nostore)

    @app.get("/gallery/thumb")
    async def gallery_thumb(request: Request):
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import gallery
        from video_resolve import find_ffmpeg
        path = gallery.resolve(request.query_params.get("r"), request.query_params.get("p"))
        if path is None or not path.is_file():
            return Response(status_code=404)
        async with gallery_sem:
            out = await asyncio.to_thread(gallery.thumb, path, find_ffmpeg())
        if out is None:
            return Response(status_code=404)
        return Response(out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/games/list")
    async def games_list(request: Request):
        """GM1: the Games planet's list (phone-run games: Godot web exports ...)."""
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import games
        import laptop_games
        import profiles
        live = {gid for gid in list(laptop_games.running) if laptop_games.alive(gid)}
        hidden = profiles.hidden_games(vb.profile_id)                 # P3: games hidden for this person
        items = [g for g in await asyncio.to_thread(games.listing, live) if g["id"] not in hidden]
        return JSONResponse({"items": items}, headers=nostore)

    @app.get("/games/cover/{gid}")
    async def games_cover(gid: str, request: Request):
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import games
        g = await asyncio.to_thread(games.get, gid)
        c = games.cover(g) if g else None
        if c is None:
            return Response(status_code=404)
        import mimetypes
        return Response(c.read_bytes(), media_type=mimetypes.guess_type(c.name)[0] or "image/png",
                        headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/play/{gid}/{rel:path}")
    async def games_file(gid: str, rel: str):
        """A game's own files (the page, .js, .wasm, .pck ...). No key: the game's loader asks for its files by
        plain relative addresses; these are only the game builds listed in games.json (and the school game)."""
        import games
        from fastapi.responses import FileResponse
        g = await asyncio.to_thread(games.get, gid)
        f = games.file_of(g, rel) if g else None
        if f is None:
            return Response(status_code=404)
        ext = f.suffix.lower()
        ctype = {".wasm": "application/wasm", ".pck": "application/octet-stream", ".js": "text/javascript",
                 ".html": "text/html; charset=utf-8", ".json": "application/json"}.get(ext)
        return FileResponse(f, media_type=ctype, headers={"Cache-Control": "no-cache"})

    @app.websocket("/ws/pad")
    async def ws_pad(ws: WebSocket):
        """GM1: the laptop's controller -> a game running on the phone (window.hmdPadStr, see pad_relay.py)."""
        import pad_relay
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        if not key_ok(ws.query_params.get("k")) or (origin and origin != f"https://{host}"):
            await ws.close(code=1008)
            return
        await ws.accept()
        seen, last = -1, 0.0
        try:
            while True:
                ver, msg = pad_relay.relay.snapshot()
                now = time.monotonic()
                if ver != seen or now - last > 0.5:
                    await ws.send_text(msg)
                    seen, last = ver, now
                await asyncio.sleep(1 / 120)
        except Exception:
            pass

    @app.get("/theater/list")
    async def theater_list(request: Request):
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import theater_lib
        return JSONResponse({"items": theater_lib.listing()}, headers=nostore)

    @app.get("/theater/thumb")
    async def theater_thumb(request: Request):
        """A gallery file: its preview; YouTube: the video's thumbnail (fetched once, kept in cache/thumbs)."""
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import gallery
        import theater_lib
        from video_resolve import find_ffmpeg, youtube_id
        e = theater_lib.get(request.query_params.get("key") or "")
        if e is None:
            return Response(status_code=404)
        out = None
        if e["kind"] == "gallery" and Path(e["src"]).is_file():
            async with gallery_sem:
                out = await asyncio.to_thread(gallery.thumb, Path(e["src"]), find_ffmpeg())
        elif e["kind"] == "web" and youtube_id(e["src"]):
            vid = youtube_id(e["src"])
            out = gallery.THUMBS / f"yt_{vid}.jpg"
            if not out.is_file():
                def fetch() -> bool:
                    try:
                        with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", timeout=10) as r:
                            data = r.read(2_000_000)
                        gallery.THUMBS.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(data)
                        return True
                    except (OSError, ValueError):
                        return False
                if not await asyncio.to_thread(fetch):
                    out = None
        if out is None or not out.is_file():
            return Response(status_code=404)
        return Response(out.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/gallery/img")
    async def gallery_img(request: Request):
        if not key_ok(request.query_params.get("k")):
            return Response(status_code=403)
        import gallery
        path = gallery.resolve(request.query_params.get("r"), request.query_params.get("p"))
        if path is None or not path.is_file() or gallery.kind(path) != "img":
            return Response(status_code=404)
        out = await asyncio.to_thread(gallery.view_image, path)
        if out is None:
            return Response(status_code=415)
        mime = {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(out.suffix.lower(), "image/jpeg")
        return Response(await asyncio.to_thread(out.read_bytes), media_type=mime, headers=nostore)

    @app.get("/subs/{mid}")
    async def media_subs(mid: str, request: Request):
        """T3: one subtitle track of the video playing now, as [[start, end, text], ...]."""
        m, err = get_media(mid, request)
        if err:
            return err
        import subtitles
        from video_resolve import find_ffmpeg
        try:
            tr = (m.get("subs") or [])[int(request.query_params.get("i") or 0)]
        except (ValueError, IndexError):
            return Response(status_code=404)
        try:
            async with gallery_sem:
                cues = await asyncio.to_thread(subtitles.load, tr, find_ffmpeg())
        except Exception as e:
            log(f"[video] subtitles '{tr['label']}' could not be read: {e}"[:200])
            return JSONResponse({"error": str(e)[:160]}, status_code=502, headers=nostore)
        log(f"[video] subtitles '{tr['label']}': {len(cues)} lines")
        return JSONResponse({"cues": cues}, headers=nostore)

    @app.get("/tx/{mid}")
    async def media_tx(mid: str, request: Request):
        """A gallery video the phone can't play as it is: fragmented MP4 from ?t= seconds on, made while it streams
        (ffmpeg stops when the phone stops reading)."""
        m, err = get_media(mid, request)
        if err:
            return err
        ent = m.get("tx")
        if not ent:
            return Response(status_code=404)
        import gallery
        from video_resolve import find_ffmpeg
        try:
            t = max(0.0, float(request.query_params.get("t") or 0))
        except ValueError:
            t = 0.0
        ff = find_ffmpeg()
        if not ff:
            return Response(status_code=500)
        proc, first = None, b""
        m["tx_n"] = m.get("tx_n", 0) + 1                # restarts show up here (a jump, a stall or a loop)
        log(f"[video] converting from {t:.1f} s ({ent['how']}, {ent['enc']}), request {m['tx_n']} for this video")
        # qsv_hw (GPU decode + encode) -> qsv -> other hardware encoders -> x264 (all CPU); a failed step is remembered
        import encoders
        # (not Media Foundation: its packets come out unreadable in fragmented MP4, tested 2026-12-05)
        chain = ((["qsv_hw"] if "qsv" in await asyncio.to_thread(encoders.available, ff) else [])
                 + [e for e in encoders.available(ff) if e != "mf"])
        nxt = {chain[k]: chain[k + 1] for k in range(len(chain) - 1)}
        if ent["enc"] not in chain and chain:
            ent["enc"] = chain[0]                         # e.g. no Quick Sync on this machine
        for _ in range(3):
            proc = subprocess.Popen(gallery.tx_command(ff, Path(ent["path"]), ent["how"], t, ent["info"], ent["enc"]),
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                    creationflags=NO_WINDOW)
            first = await asyncio.to_thread(proc.stdout.read, 65536)
            if first or ent["how"] == "copy" or ent["enc"] not in nxt:
                break
            with contextlib.suppress(Exception):
                proc.kill()
            log(f"[video] converting with {ent['enc']} did not start: trying {nxt[ent['enc']]}")
            ent["enc"] = nxt[ent["enc"]]
        if not first:
            with contextlib.suppress(Exception):
                proc.kill()
            return Response(status_code=500)

        async def chunks():
            try:
                yield first
                while True:
                    b = await asyncio.to_thread(proc.stdout.read, 256 * 1024)
                    if not b:
                        break
                    yield b
            finally:
                with contextlib.suppress(Exception):
                    proc.kill()

        def stop() -> None:
            with contextlib.suppress(Exception):
                proc.kill()
        return _CleanupStreamingResponse(chunks(), stop, media_type="video/mp4", headers=nostore)

    @app.websocket("/ws/desktop")
    async def ws_desktop(ws: WebSocket):
        """B3: the laptop's screen as H.264 (1 byte kind + payload: 0 avcC, 1 key, 2 delta) while on the desktop."""
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        if not key_ok(ws.query_params.get("k")) or (origin and origin != f"https://{host}"):
            log(f"[ws] refused desktop {ws.client.host if ws.client else '?'} (key or origin)")
            await ws.close(code=1008)
            return
        await ws.accept()
        from video_resolve import find_ffmpeg
        ff = find_ffmpeg()
        if not ff or vb.mode != "desktop":
            await ws.close()
            return
        import threading
        loop = asyncio.get_running_loop()
        recv = asyncio.create_task(ws.receive_text())   # ends when the phone closes the socket
        proc = None
        try:
            for enc in await asyncio.to_thread(desk_encoder_chain, ff):
                cmd = await asyncio.to_thread(desktop_ffmpeg_cmd, ff, enc, vb.desk_source())   # qsv_zc probes the GPU once
                if not cmd:
                    continue
                q: asyncio.Queue = asyncio.Queue(maxsize=6)
                st = {"need_key": False, "got": False}

                def deliver(kind, payload, q=q, st=st):
                    if kind is None:
                        while q.full():
                            q.get_nowait()
                        q.put_nowait(None)
                        return
                    if kind == 2 and st["need_key"]:
                        return
                    if q.full():
                        if kind == 2:                     # the phone is behind: skip to the next keyframe
                            st["need_key"] = True
                            return
                        while not q.empty():
                            q.get_nowait()
                    if kind == 1:
                        st["need_key"] = False
                    q.put_nowait(bytes([kind]) + payload)

                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, bufsize=0, creationflags=NO_WINDOW)
                threading.Thread(target=flv_h264_reader, daemon=True,
                                 args=(proc, lambda k, p: loop.call_soon_threadsafe(deliver, k, p))).start()
                log(f"[desktop] streaming the screen ({enc}, {DESK_FPS} fps)")
                while vb.mode == "desktop":
                    get = asyncio.create_task(q.get())
                    done, _ = await asyncio.wait({get, recv}, timeout=2, return_when=asyncio.FIRST_COMPLETED)
                    if recv in done:
                        get.cancel()
                        return
                    if get not in done:
                        get.cancel()
                        continue
                    msg = get.result()
                    if msg is None:
                        break
                    st["got"] = True
                    await asyncio.wait_for(ws.send_bytes(msg), 5)
                with contextlib.suppress(Exception):
                    proc.kill()
                if vb.mode != "desktop" or st["got"]:
                    return
                log(f"[desktop] the {enc} encoder did not start; trying the next one")
        except Exception:
            pass
        finally:
            recv.cancel()
            if proc is not None:
                with contextlib.suppress(Exception):
                    proc.kill()
            with contextlib.suppress(Exception):
                await ws.close()

    @app.websocket("/ws/screen")
    async def ws_screen(ws: WebSocket):
        """S1: screen mode as H.264 (same framing as /ws/desktop). Brave's window of the tab on the big screen,
        cropped to the page, captured on the GPU, 60 fps. The JPEG screencast pauses while frames flow and
        resumes when this stops. The phone falls back to the JPEG picture on {"error"} or when this closes."""
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        if not key_ok(ws.query_params.get("k")) or (origin and origin != f"https://{host}"):
            log(f"[ws] refused screen {ws.client.host if ws.client else '?'} (key or origin)")
            await ws.close(code=1008)
            return
        await ws.accept()
        from video_resolve import find_ffmpeg
        ff = find_ffmpeg()
        import threading
        loop = asyncio.get_running_loop()
        recv = asyncio.create_task(ws.receive_text())   # ends when the phone closes the socket
        proc = None
        bad: set[str] = set()

        async def refuse(why: str) -> None:
            log(f"[screen] H.264 picture not available ({why}): the phone keeps the JPEG picture")
            with contextlib.suppress(Exception):
                await ws.send_text(json.dumps({"error": why}))

        try:
            while vb.mode == "screen" and not recv.done():
                tab = vb.screen_tab()
                hwnd = await vb.screen_window(tab) if (tab and ff) else None
                area = await asyncio.to_thread(page_area, hwnd) if hwnd else None
                if not area:
                    await refuse("no Brave window to capture")
                    return
                crop, pw, ph = area
                src = (f"gfxcapture=hwnd={hwnd}:capture_cursor=0:max_framerate={SCREEN_FPS}"
                       + "".join(f":crop_{a}={v}" for a, v in crop.items()))
                chain = [e for e in await asyncio.to_thread(desk_encoder_chain, ff) if e not in bad]
                if not chain:
                    await refuse("no working encoder")
                    return
                restart = False
                for enc in chain:
                    cmd = await asyncio.to_thread(desktop_ffmpeg_cmd, ff, enc, src, SCREEN_FPS)
                    if not cmd:
                        bad.add(enc)
                        continue
                    q: asyncio.Queue = asyncio.Queue(maxsize=6)
                    st = {"need_key": False, "key": False}

                    def deliver(kind, payload, q=q, st=st):
                        if kind is None:
                            while q.full():
                                q.get_nowait()
                            q.put_nowait(None)
                            return
                        if kind == 2 and st["need_key"]:
                            return
                        if q.full():
                            if kind == 2:                 # the phone is behind: skip to the next keyframe
                                st["need_key"] = True
                                return
                            while not q.empty():
                                q.get_nowait()
                        if kind == 1:
                            st["need_key"] = False
                        q.put_nowait(bytes([kind]) + payload)

                    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, bufsize=0, creationflags=NO_WINDOW)
                    threading.Thread(target=flv_h264_reader, daemon=True,
                                     args=(proc, lambda k, p: loop.call_soon_threadsafe(deliver, k, p))).start()
                    log(f"[screen] streaming window {pw}x{ph} of '{(tab.title or tab.url)[:50]}' as H.264 ({enc}, {SCREEN_FPS} fps)")
                    check_at = time.monotonic() + 2
                    while vb.mode == "screen":
                        get = asyncio.create_task(q.get())
                        done, _ = await asyncio.wait({get, recv}, timeout=1, return_when=asyncio.FIRST_COMPLETED)
                        if recv in done:
                            get.cancel()
                            return
                        if get in done:
                            msg = get.result()
                            if msg is None:
                                break
                            if msg[0] == 1 and not st["key"]:
                                st["key"] = True
                                vb.scr_last = time.monotonic()
                                await vb.update_cast()    # the H.264 picture is up: pause the JPEG screencast
                            if st["key"]:
                                vb.scr_last = time.monotonic()
                                if vb.casting:            # restarted while the page was still (no window frames)
                                    await vb.update_cast()
                            await asyncio.wait_for(ws.send_bytes(msg), 5)
                        else:
                            get.cancel()
                        if time.monotonic() >= check_at:  # another tab, or the page area moved (an info bar)
                            check_at = time.monotonic() + 2
                            if vb.screen_tab() is not tab or await asyncio.to_thread(page_area, hwnd) != area:
                                restart = True
                                break
                    with contextlib.suppress(Exception):
                        proc.kill()
                    if restart or vb.mode != "screen":
                        break
                    if not st["key"]:
                        bad.add(enc)
                        log(f"[screen] the {enc} encoder gave no picture; trying the next one")
                        continue
                    break                                 # ffmpeg ended by itself (the window closed): look again
                if not restart and vb.mode == "screen" and not chain:
                    break
        except Exception:
            pass
        finally:
            recv.cancel()
            if proc is not None:
                with contextlib.suppress(Exception):
                    proc.kill()
            vb.scr_last = 0.0
            with contextlib.suppress(Exception):
                await vb.update_cast()                    # the JPEG screencast takes over again
            with contextlib.suppress(Exception):
                await ws.close()

    @app.websocket("/ws/audio")
    async def ws_audio(ws: WebSocket):
        """Round B1: Brave's sound as raw PCM chunks (48 kHz stereo s16le, 20 ms each; silence is not sent)."""
        origin = ws.headers.get("origin")
        host = ws.headers.get("host", "")
        if not key_ok(ws.query_params.get("k")) or (origin and origin != f"https://{host}"):
            log(f"[ws] refused sound {ws.client.host if ws.client else '?'} (key or origin)")
            await ws.close(code=1008)
            return
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue(maxsize=25)      # 0.5 s; a stalled phone loses old sound, not new
        vb.audio.add(q)
        recv = asyncio.create_task(ws.receive_text())    # ends when the phone closes the socket
        try:
            while True:
                get = asyncio.create_task(q.get())
                done, _ = await asyncio.wait({get, recv}, timeout=3, return_when=asyncio.FIRST_COMPLETED)
                if recv in done:
                    get.cancel()
                    break
                if get not in done:                      # quiet: check the capture still follows Brave
                    get.cancel()
                    vb.audio.ensure()
                    continue
                await asyncio.wait_for(ws.send_bytes(get.result()), 5)
        except Exception:
            pass
        finally:
            recv.cancel()
            vb.audio.remove(q)

    def parse_range(rng: str | None, size: int) -> tuple[int, int] | None:
        m = re.fullmatch(r"\s*bytes=(\d*)-(\d*)\s*", rng or "")
        if not m or (not m.group(1) and not m.group(2)):
            return None
        if m.group(1):
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else size - 1
        else:
            a, b = max(0, size - int(m.group(2))), size - 1
        return a, min(b, size - 1)

    def file_response(path: Path, rng: str | None):
        try:
            size = path.stat().st_size
        except OSError:
            return Response(status_code=404)
        hdr = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
        r = parse_range(rng, size) if rng else None
        if rng and (r is None or r[0] >= size or r[0] > r[1]):
            return Response(status_code=416, headers={**hdr, "Content-Range": f"bytes */{size}"})
        a, b = r if r else (0, size - 1)

        async def chunks():
            # async (not a sync generator in Starlette's thread pool): when the phone aborts the request the
            # generator is closed at once, so the file is not left open (Windows could not delete/rename it)
            f = await asyncio.to_thread(open, path, "rb")
            try:
                f.seek(a)
                left = b - a + 1
                while left > 0:
                    data = await asyncio.to_thread(f.read, min(512 * 1024, left))
                    if not data:
                        break
                    left -= len(data)
                    yield data
            finally:
                f.close()

        hdr["Content-Length"] = str(b - a + 1)
        if r:
            hdr["Content-Range"] = f"bytes {a}-{b}/{size}"
        return _CleanupStreamingResponse(chunks(), lambda: None, status_code=206 if r else 200, media_type="video/mp4",
                                         headers=hdr)

    async def proxy_response(ent: dict, rng: str | None):
        headers = dict(ent.get("headers") or {})
        if rng:
            headers["Range"] = rng
        req = urllib.request.Request(ent["url"], headers=headers)
        try:
            up = await asyncio.to_thread(_HTTP.open, req, timeout=20)
        except urllib.error.HTTPError as e:
            return Response(status_code=e.code if e.code in (403, 404, 416) else 502)
        except Exception as e:
            log(f"[media] proxy failed: {e!r}")
            return Response(status_code=502)
        hdr = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
        for k in ("Content-Length", "Content-Range"):
            if up.headers.get(k):
                hdr[k] = up.headers[k]
        ctype = up.headers.get("Content-Type", "")
        ctype = ctype if ctype.startswith("video/") else "video/mp4"
        status, skip, limit = up.status, 0, None
        size = int(up.headers.get("Content-Length") or 0) if up.status == 200 else 0
        if rng and up.status == 200 and size:
            # the site ignored Range (sent the whole file): cut the asked-for part out ourselves,
            # because iOS Safari only plays video that answers Range with 206
            r = parse_range(rng, size)
            if r is None or r[0] >= size or r[0] > r[1]:
                up.close()
                return Response(status_code=416, headers={**hdr, "Content-Range": f"bytes */{size}"})
            if r[0] > PROXY_MAX_SKIP:
                # skipping means downloading (and throwing away) everything before the offset: far into a
                # big file the phone would time out first. Fail fast instead (the phone goes back to the browser)
                up.close()
                log(f"[media] the site ignores Range; not skipping {r[0] // 1_000_000} MB to reach the asked-for part")
                return Response(status_code=502)
            skip, limit = r[0], r[1] - r[0] + 1
            status = 206
            hdr["Content-Range"] = f"bytes {r[0]}-{r[1]}/{size}"
            hdr["Content-Length"] = str(limit)

        def chunks():
            try:
                left_skip, left = skip, limit
                while left_skip > 0:
                    data = up.read(min(256 * 1024, left_skip))
                    if not data:
                        return
                    left_skip -= len(data)
                while left is None or left > 0:
                    data = up.read(256 * 1024 if left is None else min(256 * 1024, left))
                    if not data:
                        break
                    if left is not None:
                        left -= len(data)
                    yield data
            finally:
                up.close()

        return StreamingResponse(chunks(), status_code=status, media_type=ctype, headers=hdr)

    return app


# ================================================================ sign-in mode
def login_mode() -> int:
    why = profile_in_use()
    if why:
        print(f"  !! Cannot open the sign-in window: {why}.")
        return 1
    if not BRAVE.is_file():
        print(f"  !! Brave not found at {BRAVE}")
        return 1
    lock_dir(PROFILE)
    print("=" * 64)
    print("  SIGN-IN MODE")
    print("  A normal Brave window opens with the VR browser's own profile.")
    print("  Sign in to YouTube (and any other site you want), then CLOSE that window.")
    print("  The VR browser keeps you signed in after that.")
    print("=" * 64, flush=True)
    # explicit position: the server parks this profile's windows off-screen and Brave remembers that place
    p = subprocess.Popen([str(BRAVE), f"--user-data-dir={PROFILE}", "--no-first-run", "--window-position=80,60",
                          "--window-size=1280,860", "--no-default-browser-check", HOME_URL])
    p.wait()
    # Brave can hand over to a child and exit early; wait until nothing uses the profile any more
    while profile_users():
        time.sleep(1)
    print("  Sign-in window closed. Now start start.bat.")
    return 0


# ================================================================ main
PAIR_HTML = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Pair this phone</title>
<style>body{margin:0;background:#0b0e16;color:#e6ecf5;font:17px system-ui,sans-serif;padding:24px;max-width:520px}
h1{font-size:26px}input,button{font:inherit;width:100%;box-sizing:border-box;margin:6px 0 14px;padding:14px;border-radius:12px;
border:1px solid #2b3b5c;background:#121826;color:#fff}#code{font-size:30px;letter-spacing:8px;text-align:center}
button{background:#2f81f7;border:0;font-weight:700}#msg{color:#ffb4a8;min-height:24px}.dim{color:#8a96ad;font-size:15px}</style>
</head><body><h1>Pair this phone with MVR</h1>
<p class="dim">The 6-digit code is shown on the laptop ("Pair a phone" in its small window, or the start-up text).</p>
<label>Code<input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" placeholder="000000"></label>
<label>Name for this phone<input id="name" maxlength="30"></label>
<button id="go">Pair</button><div id="msg"></div>
<p class="dim">After pairing this page opens your own MVR address. Save that one (bookmark, or Add to Home Screen
again): it is this phone's key. Don't share it.</p>
<script>
const q = new URLSearchParams(location.search), $ = (i) => document.getElementById(i);
if (q.get("c")) $("code").value = q.get("c");
const ua = navigator.userAgent;
$("name").value = /iPhone/.test(ua) ? "iPhone" : /Android/.test(ua) ? ((ua.match(/Android[^;]*;\s*([^;)]+)/) || [])[1] || "Android phone").replace(/Build.*/, "").trim() : "Phone";
$("go").onclick = async () => {
  $("msg").textContent = "Pairing…";
  try {
    const r = await fetch("/pair/claim", {method: "POST", headers: {"Content-Type": "application/json"},
                          body: JSON.stringify({code: $("code").value, name: $("name").value})});
    const j = await r.json();
    if (j.ok) { $("msg").textContent = "Paired as " + j.name; location.replace(j.url); }
    else $("msg").textContent = j.why || "Not paired";
  } catch (e) { $("msg").textContent = "Could not reach the laptop"; }
};
</script></body></html>"""


def print_banner(urls: list[str], bases: list[str] | None = None, code: str = "") -> None:
    line = "=" * 70
    print(line)
    print("  VR BROWSER TEST   (hidden Brave -> phone headset)" if not HEADLESS else
          "  VR BROWSER TEST   (headless Brave -> phone headset)")
    print(line)
    if not bases:
        print("  !! No Wi-Fi IPv4 found. Is the laptop on Wi-Fi? Try --ip 192.168.x.y")
    if bases and code:
        print(f"  PAIR A PHONE:  open {bases[0]}/pair  and enter the code  {code[:3]} {code[3:]}")
        print("                 (valid 5 minutes; 'Pair a phone' in the laptop window shows a QR code and new codes)")
    for i, u in enumerate(urls):
        print(("  OLD SHARED ADDRESS (works until you revoke 'Old shared key'):\n  " if i == 0 else "  or:  ") + u)
    if urls:
        try:
            import qrcode
            qr = qrcode.QRCode(border=1)
            qr.add_data(urls[0])
            qr.make(fit=True)
            qr.print_ascii(invert=True)
        except ImportError:
            pass
        except Exception:
            pass
    print()
    print("  The address contains the access key: do not share it.")
    print("  Not signed in to YouTube? Close this window and run launchers\\sign_in.bat once.")
    print(line, flush=True)


async def main_async(args) -> int:
    import uvicorn
    loop = asyncio.get_running_loop()

    def quiet_resets(lp, ctx) -> None:
        # Windows: the phone's <video> drops Range connections all the time (seeking, buffering);
        # asyncio's proactor then prints a harmless ConnectionResetError traceback. Hide just that.
        if isinstance(ctx.get("exception"), (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)):
            return
        lp.default_exception_handler(ctx)

    loop.set_exception_handler(quiet_resets)
    ph = _load_certs()
    if not port_free(args.port):
        print(f"  !! Port {args.port} is already in use. Is launchers\\phone_games_test.bat (or another copy of this")
        print("     server) still running? Close it and start again.")
        return 1
    why = profile_in_use()
    if why:
        print(f"  !! Cannot start the browser: {why}.")
        return 1
    ips = [args.ip] if args.ip else ph.detect_ips()
    ph.ensure_cert(ips)
    global MEDIA_KEY
    import devices
    token = MEDIA_KEY = secrets.token_urlsafe(18)  # P2: internal, per run (phones get links with their own key)
    legacy = devices.legacy_key()
    lock_dir(PROFILE)
    lock_dir(CACHE)
    import profiles
    profiles.ensure_main_owner()          # P3: the shared browser belongs to the first admin
    # left-over cookie / info files from a crash
    for f in list(CACHE.glob("cookies_*.txt")) + list(CACHE.glob("info_*.json")):   # (info_*: last-resort download)
        f.unlink(missing_ok=True)

    repair_laptop_mute()
    vb = VRBrowser(token, args.zoom)
    log(f"[video] {vb.resolver.describe()}")

    def _probe_encoders() -> None:          # ~2-3 s once, in the background: Desktop/Games/conversions use it
        import encoders
        from video_resolve import find_ffmpeg
        ff = find_ffmpeg()
        if ff:
            vb.encoders_desc = encoders.describe(encoders.available(ff))
            log(f"[video] H.264 encoders on this machine: {vb.encoders_desc}")
    import threading
    threading.Thread(target=_probe_encoders, daemon=True).start()
    if not LAPTOP_SOUND:
        log("[sound] browser sound plays on the phone (laptop speakers muted while a phone listens; "
            "--laptop-sound keeps it on the laptop)")
    await vb.start()
    import pad_relay
    pad_relay.start()
    urls = [f"https://{ip}:{args.port}/?k={legacy}" for ip in ips] if legacy else []
    bases = [f"https://{ip}:{args.port}" for ip in ips]
    print_banner(urls, bases, devices.new_code()["code"])
    import admin
    server_ref: dict = {}

    def stop_all() -> None:
        for sv in server_ref.values():
            sv.should_exit = True
    actx = admin.Ctx(vb, sys.modules[__name__], bases, args.port, args.admin_port, stop_all)
    admin_server = None
    if port_free(args.admin_port, "127.0.0.1"):
        admin_server = uvicorn.Server(uvicorn.Config(admin.build(actx), host="127.0.0.1", port=args.admin_port,
                                                     log_level="warning", access_log=False, ws="websockets"))
        server_ref["admin"] = admin_server
        asyncio.create_task(admin_server._serve())      # _serve: the main server owns Ctrl+C
        threading.Thread(target=lambda: actx.ytdlp.update(version=admin.ytdlp_version()), daemon=True).start()
        print(f"  DESKTOP APP:   {actx.url}   (this laptop only)")
        if args.app:
            asyncio.get_running_loop().call_later(1.5, admin.open_app, actx)
        if args.tray:
            admin.start_tray(actx, asyncio.get_running_loop())
    else:
        log(f"[app] port {args.admin_port} is busy: no desktop app (--admin-port to use another)")
    if args.tk_window and not args.no_keyboard:
        import typing_window
        loop = asyncio.get_running_loop()

        async def back():
            await vb.nav("back")

        async def home():
            vb.go(HOME_URL)

        async def go(text: str):
            vb.go(text)

        async def new_window():
            await vb.new_tab()

        typing_window.start(loop, typing_window.Actions(
            type_text=vb.type_text, go=go, back=back, home=home, play_vr=vb.manual_trigger,
            status=vb.status_line, new_window=new_window, pair_bases=bases, revoke=vb.revoke_device))
    server = uvicorn.Server(uvicorn.Config(build_app(vb, ph), host=args.bind, port=args.port, log_level="warning",
                                           access_log=False, ws="websockets",
                                           ssl_certfile=str(ph.CERT_FILE), ssl_keyfile=str(ph.KEY_FILE)))
    server_ref["main"] = server
    wd = asyncio.create_task(vb.watchdog())
    try:
        await server.serve()
    finally:
        wd.cancel()
        # Ctrl+C: uvicorn re-raises SIGINT after serve() returns and asyncio.run then cancels this task,
        # so the first await below would raise CancelledError before Brave could save its cookies.
        # Withdraw that cancel for the shutdown (asyncio.run still ends with KeyboardInterrupt).
        me = asyncio.current_task()
        while me is not None and me.cancelling():
            me.uncancel()
        try:
            vb.audio.stop()
            await asyncio.wait_for(vb.shutdown(), 20)
        except BaseException as e:            # noqa: BLE001 - last resort: the job object kills Brave
            log(f"[browser] clean shutdown failed: {e!r}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--ip", help="LAN IP to advertise instead of auto-detect")
    ap.add_argument("--zoom", type=float, default=None, help="page zoom (bigger text, fewer columns; default: settings)")
    ap.add_argument("--login", action="store_true", help="open a normal Brave window to sign in once")
    ap.add_argument("--no-keyboard", action="store_true", help="(old) do not open the small Tk window")
    ap.add_argument("--tk-window", action="store_true", help="also open the old small Tk window")
    ap.add_argument("--no-app", action="store_true", help="do not open the desktop app window / tray icon")
    ap.add_argument("--admin-port", type=int, default=8460, help="the desktop app's local port (127.0.0.1 only)")
    ap.add_argument("--headless", action="store_true",
                    help="old mode: headless Brave instead of the hidden off-screen window (no Tor windows)")
    ap.add_argument("--laptop-sound", action="store_true",
                    help="browser sound plays on the laptop (not streamed to the phone; speakers not muted)")
    ap.add_argument("--no-freeze", action="store_true", help="keep background windows running (no pausing)")
    ap.add_argument("--profile", help="Brave profile folder (default data/browser_profile; for tests)")
    args = ap.parse_args()
    global HEADLESS, PROFILE, MAIN_PROFILE, FREEZE, LAPTOP_SOUND, HOME_URL, BRAVE
    sys.path.insert(0, str(HERE))
    import settings_store
    st = settings_store.load()
    HOME_URL = st["home_url"]
    if st["brave_path"] and Path(st["brave_path"]).is_file():
        BRAVE = Path(st["brave_path"])
    if args.zoom is None:
        args.zoom = st["zoom"]
    args.app = st["open_app"] and not args.no_app
    args.tray = st["tray"] and not args.no_app
    HEADLESS = bool(args.headless)
    LAPTOP_SOUND = bool(args.laptop_sound) or st["laptop_sound"]
    FREEZE = not args.no_freeze
    if args.profile:
        PROFILE = Path(args.profile).resolve()
    MAIN_PROFILE = PROFILE
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(line_buffering=True, errors="replace")
    sys.path.insert(0, str(HERE))
    if args.login:
        sys.exit(login_mode())
    try:
        code = asyncio.run(main_async(args))
    except KeyboardInterrupt:
        code = 0
    print("server stopped")
    sys.exit(code)


if __name__ == "__main__":
    main()
