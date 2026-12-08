"""MVR desktop app, laptop side: a second web server on 127.0.0.1 only (never on Wi-Fi or a VPN).

The app (admin/index.html) is opened in its own Microsoft Edge app window. Every request needs the per-run
secret in the address (?t=) or the X-MVR-Admin header, and the Host header must be this laptop (no DNS rebinding).

    /api/state  /api/ws        live status (phones, what plays, laptop load, windows, pairing code) + log lines
    /api/remote                drive the headset browser (type, go, back, windows, play in VR, stop ...)
    /api/phones ...            pair (QR), rename, revoke
    /api/profiles ...          add / edit / delete, PIN, reset settings
    /api/library ...           Gallery folders and Continue Watching per profile, games list
    /api/settings, /api/ytdlp  settings (data/settings.json), yt-dlp update
    /api/pick                  a Windows file / folder picker on the laptop
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

try:    # module level: FastAPI reads the (string) annotations of the routes from these globals
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import HTMLResponse, JSONResponse, Response
except ImportError:
    FastAPI = None

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
APP_DIR = HERE / "admin"
EDGE = [Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
        Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe")]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STARTED = time.time()


class Ctx:
    """What the app needs from the running server (set by server.py)."""

    def __init__(self, vb, srv, bases: list[str], port: int, admin_port: int, stop) -> None:
        self.vb, self.srv, self.bases, self.port, self.admin_port, self.stop = vb, srv, bases, port, admin_port, stop
        self.token = secrets.token_urlsafe(18)
        self.ytdlp = {"version": None, "busy": False, "last": ""}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.admin_port}/?t={self.token}"


# ---------------------------------------------------------------- helpers
def _profile_folder(pid: str) -> Path:
    import profiles
    return profiles.dir_of(pid)


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(p)


def _pick(kind: str, start: str = "") -> str:
    """A Windows picker on the laptop (runs in a worker thread with its own hidden Tk root)."""
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "folder":
            return filedialog.askdirectory(parent=root, title="Choose a folder", initialdir=start or None) or ""
        if kind == "exe":
            return filedialog.askopenfilename(parent=root, title="Choose the game's program",
                                              filetypes=[("Programs", "*.exe"), ("All files", "*.*")]) or ""
        if kind == "image":
            return filedialog.askopenfilename(parent=root, title="Choose a cover picture",
                                              filetypes=[("Pictures", "*.jpg *.jpeg *.png *.webp"), ("All files", "*.*")]) or ""
        if kind == "webgame":
            return filedialog.askdirectory(parent=root, title="Choose the web game's folder (with index.html)") or ""
        return ""
    finally:
        root.destroy()


def ytdlp_version() -> str | None:
    from video_resolve import find_ytdlp_python
    py = find_ytdlp_python()
    if not py:
        return None
    try:
        r = subprocess.run([py, "-m", "yt_dlp", "--version"], capture_output=True, text=True, timeout=30,
                           creationflags=NO_WINDOW)
        return r.stdout.strip() or None
    except Exception:
        return None


def open_app(ctx: Ctx) -> None:
    """The app in its own Edge window (app mode: no address bar), else the default browser."""
    exe = next((e for e in EDGE if e.is_file()), None)
    if exe:
        prof = DATA / "app_window"
        prof.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([str(exe), f"--app={ctx.url}", f"--user-data-dir={prof}", "--window-size=1320,860",
                          "--no-first-run", "--no-default-browser-check", "--disable-features=Translate"],
                         creationflags=NO_WINDOW)
    else:
        import webbrowser
        webbrowser.open(ctx.url)


def start_tray(ctx: Ctx, loop: asyncio.AbstractEventLoop) -> None:
    """Tray icon: Open MVR, Pair a phone, Stop MVR (pystray in its own thread; optional)."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except ImportError:
        print("[app] no tray icon (pip install pystray pillow)")
        return
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 14, 60, 50), radius=14, fill=(47, 129, 247, 255))
    d.ellipse((14, 24, 28, 38), fill=(11, 14, 22, 255))
    d.ellipse((36, 24, 50, 38), fill=(11, 14, 22, 255))

    def do_open(_icon=None, _item=None):
        open_app(ctx)

    def do_pair(_icon=None, _item=None):
        import devices
        devices.new_code()
        open_app_at(ctx, "phones")

    def do_stop(icon, _item=None):
        icon.stop()
        loop.call_soon_threadsafe(ctx.stop)

    icon = pystray.Icon("MVR", img, "MVR", menu=pystray.Menu(
        pystray.MenuItem("Open MVR", do_open, default=True),
        pystray.MenuItem("Pair a phone", do_pair),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Stop MVR", do_stop)))
    ctx.tray = icon
    threading.Thread(target=icon.run, daemon=True, name="mvr-tray").start()


def open_app_at(ctx: Ctx, page: str) -> None:
    url = ctx.url + "#" + page
    exe = next((e for e in EDGE if e.is_file()), None)
    if exe:
        subprocess.Popen([str(exe), f"--app={url}", f"--user-data-dir={DATA / 'app_window'}", "--window-size=1320,860",
                          "--no-first-run", "--no-default-browser-check"], creationflags=NO_WINDOW)
    else:
        import webbrowser
        webbrowser.open(url)


# ---------------------------------------------------------------- state
def state(ctx: Ctx) -> dict:
    import devices
    import profiles
    vb = ctx.vb
    phones = []
    for c in list(vb.clients):
        p = getattr(c, "last_perf", None) or {}
        phones.append({"ip": c.ip, "device": getattr(c, "device", "?"), "fps": p.get("fps"), "hz": p.get("hz"),
                       "bat": p.get("bat"), "scale": p.get("scale"), "heap": p.get("heap")})
    tabs = [{"id": t.id, "title": t.title or t.url or "New window", "url": t.url, "tor": t.tor, "loading": t.loading,
             "active": t.id == vb.active} for t in vb.tabs.values()]
    tab = vb.tabs.get(vb.active)
    video = None
    vm = vb.video_msg or {}
    if vb.mode != "browse":
        vp = getattr(vb, "vpos", None) or {}
        pos = vp.get("time")
        if pos is not None and vp.get("at") and not vp.get("paused"):
            pos = pos + (time.monotonic() - vp["at"])
        video = {"mode": vb.mode, "title": vm.get("title") or (tab.title if tab else ""), "pos": pos, "dur": vp.get("dur"),
                 "desktop": bool(vm.get("desktop")), "game": bool(vm.get("game"))}
    perf = next((getattr(c, "last_perf", None) for c in vb.clients if getattr(c, "last_perf", None)), None) or {}
    lap = {"cpu": perf.get("lap_cpu"), "brave_cpu": perf.get("brave_cpu"), "brave_mb": perf.get("brave_mb"),
           "server": perf.get("srv_cpu"), "ffmpeg": perf.get("ff_cpu"), "other": perf.get("other")}
    if lap["cpu"] is None:
        with contextlib.suppress(Exception):
            import psutil
            lap["cpu"] = psutil.cpu_percent(None)
    cur = profiles.get(vb.profile_id) if vb.profile_id else None
    code = devices.current_code()
    return {
        "server": {"uptime": int(time.time() - STARTED), "addresses": ctx.bases, "port": ctx.port,
                   "encoders": getattr(vb, "encoders_desc", ""), "ytdlp": ctx.ytdlp},
        "phones": phones, "mode": vb.mode, "ui": vb.phone_ui,
        "tab": {"title": tab.title, "url": tab.url, "tor": tab.tor} if tab else None, "tabs": tabs, "video": video,
        "laptop": lap, "profile": profiles.public(cur) if cur else None, "signing": vb.signing,
        "code": {"code": code["code"], "left": int(code["until"] - time.monotonic())} if code else None,
    }


# ---------------------------------------------------------------- the app
def build(ctx: Ctx):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    vb, srv = ctx.vb, ctx.srv
    hosts = {f"127.0.0.1:{ctx.admin_port}", f"localhost:{ctx.admin_port}"}

    def ok(request) -> bool:
        if request.headers.get("host", "") not in hosts:
            return False
        t = request.headers.get("x-mvr-admin") or request.query_params.get("t") or ""
        return secrets.compare_digest(t, ctx.token)

    def deny():
        return JSONResponse({"error": "not allowed"}, status_code=403)

    async def body(request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    nostore = {"Cache-Control": "no-store"}

    @app.get("/")
    async def index(request: Request):
        if not ok(request):
            return HTMLResponse("<h3>MVR: open the app from the tray icon or start.bat</h3>", status_code=403)
        return HTMLResponse((APP_DIR / "index.html").read_text(encoding="utf-8"), headers=nostore)

    @app.get("/api/state")
    async def api_state(request: Request):
        return JSONResponse(state(ctx), headers=nostore) if ok(request) else deny()

    shot = {"at": 0.0, "data": None}

    @app.get("/api/preview.jpg")
    async def preview(request: Request):
        if not ok(request):
            return deny()
        data = vb.last_jpeg if vb.clients and vb.mode == "browse" else None
        if not data and vb.session and vb.mode == "browse":
            now = time.monotonic()
            if now - shot["at"] > 1.0 or not shot["data"]:
                shot["at"] = now
                r = await vb._safe("Page.captureScreenshot", {"format": "jpeg", "quality": 60}, timeout=5)
                if r and r.get("data"):
                    import base64
                    shot["data"] = base64.b64decode(r["data"])
            data = shot["data"]
        if not data:
            return Response(status_code=204)
        return Response(data, media_type="image/jpeg", headers=nostore)

    @app.get("/api/logs")
    async def logs(request: Request):
        if not ok(request):
            return deny()
        return JSONResponse({"lines": [l for _, l in list(srv.LOG_RING)]}, headers=nostore)

    @app.websocket("/api/ws")
    async def ws(w: WebSocket):
        if w.headers.get("host", "") not in hosts or not secrets.compare_digest(w.query_params.get("t") or "", ctx.token):
            await w.close(code=1008)
            return
        await w.accept()
        seq = srv.LOG_RING[-1][0] if srv.LOG_RING else 0
        try:
            while True:
                lines = [l for s, l in list(srv.LOG_RING) if s > seq]
                if srv.LOG_RING:
                    seq = srv.LOG_RING[-1][0]
                await w.send_text(json.dumps({"state": state(ctx), "log": lines}))
                await asyncio.sleep(1.0)
        except (WebSocketDisconnect, RuntimeError, Exception):
            pass

    # ---------------------------------------------------------------- remote
    @app.post("/api/remote")
    async def remote(request: Request):
        if not ok(request):
            return deny()
        d = await body(request)
        a = d.get("action")
        try:
            if a == "type":
                text = srv._CTRL.sub("", str(d.get("text") or ""))[:2000]
                if text:
                    await vb.type_text(text, enter=bool(d.get("enter", True)))
            elif a == "go":
                if str(d.get("url") or "").strip():
                    vb.go(str(d["url"]).strip()[:4000])
            elif a in ("back", "forward", "reload", "home"):
                await vb.nav(a)
            elif a == "key":
                k = str(d.get("key") or "")
                if k in ("Enter", "Escape", "Tab", "Backspace", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
                         "PageUp", "PageDown", "Space", "f", "k", "m"):
                    vb.key(k)
            elif a == "new_window":
                await vb.new_tab()
            elif a == "new_tor":
                await vb.new_tor_tab()
            elif a == "switch":
                await vb.switch_tab(str(d.get("id") or ""))
            elif a == "close":
                await vb.close_tab(str(d.get("id") or "") or None)
            elif a == "play_vr":
                await vb.manual_trigger()
            elif a == "stop_video":
                await vb.leave_video(None)
            elif a == "theater_play":
                await vb.theater_play(str(d.get("key") or ""))
            elif a == "game_play":
                await vb.game_play(str(d.get("id") or ""))
            elif a == "game_close":
                import laptop_games
                await asyncio.to_thread(laptop_games.close, str(d.get("id") or ""))
            elif a in ("headset_home", "headset_recenter"):
                await vb.broadcast({"t": "remote", "action": a.removeprefix("headset_")})
            else:
                return JSONResponse({"ok": False, "why": "unknown action"})
        except Exception as e:
            return JSONResponse({"ok": False, "why": repr(e)[:200]})
        return JSONResponse({"ok": True})

    # ---------------------------------------------------------------- phones
    @app.get("/api/phones")
    async def phones(request: Request):
        if not ok(request):
            return deny()
        import devices
        online = {devices.hash_of(getattr(c, "key", "")) for c in vb.clients}
        lst = devices.listing()
        with devices._lock:
            hashes = {x["id"]: x["hash"] for x in devices._load()["devices"]}
        for d in lst:
            d["online"] = hashes.get(d["id"]) in online
        return JSONResponse({"phones": lst}, headers=nostore)

    @app.post("/api/phones/pair")
    async def pair(request: Request):
        if not ok(request):
            return deny()
        import devices
        c = devices.new_code()
        url = f"{ctx.bases[0]}/pair?c={c['code']}" if ctx.bases else ""
        svg = ""
        with contextlib.suppress(Exception):
            import io

            import segno
            buf = io.BytesIO()
            segno.make(url, error="m").save(buf, kind="svg", scale=1, border=2, dark="#0b0e16", light="#ffffff",
                                            xmldecl=False, omitsize=True)     # viewBox only: scales to its box
            svg = buf.getvalue().decode("utf-8")
        return JSONResponse({"code": c["code"], "left": int(c["until"] - time.monotonic()), "url": url,
                             "base": ctx.bases[0] if ctx.bases else "", "qr": svg})

    @app.post("/api/phones/{dev_id}/rename")
    async def rename(dev_id: str, request: Request):
        if not ok(request):
            return deny()
        import devices
        why = devices.rename(dev_id, (await body(request)).get("name"))
        return JSONResponse({"ok": not why, "why": why})

    @app.delete("/api/phones/{dev_id}")
    async def revoke(dev_id: str, request: Request):
        if not ok(request):
            return deny()
        done = await vb.revoke_device(dev_id)
        return JSONResponse({"ok": done, "why": "" if done else "that phone is not paired"})

    # ---------------------------------------------------------------- profiles
    @app.get("/api/profiles")
    async def profs(request: Request):
        if not ok(request):
            return deny()
        import profiles
        out = []
        for p in profiles._load()["profiles"]:
            q = profiles.public(p)
            q["settings"] = p.get("settings") or {}
            folder = profiles.dir_of(p["id"])
            q["watch"] = len(_read_json(folder / "watch.json", []) or [])
            q["favs"] = len((_read_json(folder / "gallery.json", {}) or {}).get("folders") or [])
            q["created"] = p.get("created")
            q["browser"] = "shared" if p.get("browser") == "main" else "own"
            q["hidden_games"] = p.get("hidden_games") or []
            out.append(q)
        return JSONResponse({"profiles": out, "current": vb.profile_id, "colors": profiles.COLORS}, headers=nostore)

    @app.post("/api/profiles")
    async def prof_create(request: Request):
        if not ok(request):
            return deny()
        import profiles
        p, why = profiles.save_profile(await body(request))
        return JSONResponse({"ok": not why, "why": why, "id": p["id"] if p else None})

    @app.put("/api/profiles/{pid}")
    async def prof_edit(pid: str, request: Request):
        if not ok(request):
            return deny()
        import profiles
        p, why = profiles.save_profile(await body(request), pid)
        return JSONResponse({"ok": not why, "why": why})

    @app.post("/api/profiles/{pid}/reset")
    async def prof_reset(pid: str, request: Request):
        if not ok(request):
            return deny()
        import profiles
        p = profiles.get(pid)
        if p is None:
            return JSONResponse({"ok": False, "why": "unknown profile"})
        p["settings"], p["synced"] = {}, True
        profiles._save()
        return JSONResponse({"ok": True})

    @app.post("/api/profiles/{pid}/signin")
    async def prof_signin(pid: str, request: Request):
        """P3: open this person's browser in a normal window on the laptop to sign in to sites."""
        if not ok(request):
            return deny()
        import profiles
        if profiles.get(pid) is None:
            return JSONResponse({"ok": False, "why": "unknown profile"})
        if vb.signing:
            return JSONResponse({"ok": False, "why": "a sign-in window is already open on the laptop"})
        asyncio.create_task(vb.sign_in(pid))
        return JSONResponse({"ok": True})

    @app.put("/api/profiles/{pid}/games")
    async def prof_games(pid: str, request: Request):
        """P3: the games this person does not see."""
        if not ok(request):
            return deny()
        import profiles
        why = profiles.set_hidden_games(pid, (await body(request)).get("hidden"))
        if not why and pid == vb.profile_id:
            await vb.broadcast({"t": "games", "changed": True})
        return JSONResponse({"ok": not why, "why": why})

    @app.delete("/api/profiles/{pid}")
    async def prof_delete(pid: str, request: Request):
        if not ok(request):
            return deny()
        import profiles
        why = ("it is in use on the headset now: switch profile there first" if pid == vb.profile_id
               else "its sign-in window is open on the laptop" if pid == vb.signing else profiles.delete(pid))
        return JSONResponse({"ok": not why, "why": why})

    # ---------------------------------------------------------------- library
    @app.get("/api/library/folders")
    async def folders(request: Request):
        if not ok(request):
            return deny()
        pid = request.query_params.get("profile") or ""
        cfg = _read_json(_profile_folder(pid) / "gallery.json", {}) or {}
        lst = cfg.get("folders")
        out = [{"path": f, "ok": Path(f).is_dir()} for f in lst] if isinstance(lst, list) else []
        return JSONResponse({"folders": out, "defaults": not isinstance(lst, list)}, headers=nostore)

    @app.put("/api/library/folders")
    async def folders_set(request: Request):
        if not ok(request):
            return deny()
        d = await body(request)
        pid = str(d.get("profile") or "")
        import profiles
        if profiles.get(pid) is None:
            return JSONResponse({"ok": False, "why": "unknown profile"})
        lst = [Path(str(f)).as_posix() for f in (d.get("folders") or []) if str(f).strip()][:50]
        p = _profile_folder(pid) / "gallery.json"
        cfg = _read_json(p, {}) or {}
        cfg["folders"] = lst
        _write_json(p, cfg)
        return JSONResponse({"ok": True})

    @app.get("/api/library/watch")
    async def watch(request: Request):
        if not ok(request):
            return deny()
        pid = request.query_params.get("profile") or ""
        import theater_lib
        if theater_lib.FILE == _profile_folder(pid) / "watch.json":       # the list the server has open
            items = theater_lib._load()
        else:
            items = _read_json(_profile_folder(pid) / "watch.json", []) or []
        return JSONResponse({"items": [{"key": e.get("key"), "title": e.get("title"), "kind": e.get("kind"),
                                        "pos": e.get("pos"), "dur": e.get("dur"), "at": e.get("at")} for e in items]},
                            headers=nostore)

    @app.delete("/api/library/watch")
    async def watch_del(request: Request):
        if not ok(request):
            return deny()
        pid, key = request.query_params.get("profile") or "", request.query_params.get("key") or ""
        import theater_lib
        if theater_lib.FILE == _profile_folder(pid) / "watch.json":
            theater_lib.forget(key)
        else:
            p = _profile_folder(pid) / "watch.json"
            items = [e for e in (_read_json(p, []) or []) if e.get("key") != key]
            _write_json(p, items)
        return JSONResponse({"ok": True})

    @app.get("/api/library/games")
    async def games_get(request: Request):
        if not ok(request):
            return deny()
        import games
        cfg = _read_json(games.CONFIG, {}) or {}
        import laptop_games
        lst = [g for g in (cfg.get("games") or []) if isinstance(g, dict)]
        live = {gid for gid in list(laptop_games.running) if laptop_games.alive(gid)}
        ids = {}
        for e in games.entries():
            ids[str(e.get("exe") or e["dir"]).lower()] = e["id"]
        for g in lst:
            target = g.get("exe") or g.get("dir") or ""
            g["ok"] = Path(str(target)).is_file() if g.get("exe") else (Path(str(target)) / "index.html").is_file()
            key = str(Path(str(target)).expanduser()).lower() if target else ""
            g["id"] = ids.get(key)
            g["running"] = g["id"] in live
        builtin = []
        for b in games.BUILTIN:
            if b.get("exe"):                                   # a built-in laptop game (Sky Race's exe)
                builtin.append({"name": b["name"], "exe": b["exe"], "ok": Path(b["exe"]).is_file(), "builtin": True,
                                "id": ids.get(str(Path(b["exe"])).lower()), "running": ids.get(str(Path(b["exe"])).lower()) in live})
            else:
                builtin.append({"name": b["name"], "dir": b["dir"], "ok": (Path(b["dir"]) / "index.html").is_file(),
                                "builtin": True, "id": ids.get(str(Path(b["dir"])).lower())})
        return JSONResponse({"games": lst, "builtin": builtin}, headers=nostore)

    @app.put("/api/library/games")
    async def games_set(request: Request):
        if not ok(request):
            return deny()
        import games
        out = []
        for g in ((await body(request)).get("games") or [])[:60]:
            if not isinstance(g, dict):
                continue
            e = {"name": str(g.get("name") or "").strip()[:60]}
            if g.get("exe"):
                e["exe"] = str(g["exe"])[:500]
                if g.get("window"):
                    e["window"] = str(g["window"])[:120]
                if g.get("args"):
                    e["args"] = [str(x)[:200] for x in (g["args"] if isinstance(g["args"], list) else str(g["args"]).split())][:20]
            elif g.get("dir"):
                e["dir"] = str(g["dir"])[:500]
            else:
                continue
            if g.get("cover"):
                e["cover"] = str(g["cover"])[:500]
            if g.get("exe") and g.get("cwd"):
                e["cwd"] = str(g["cwd"])[:500]
            if not e["name"]:
                e["name"] = Path(e.get("exe") or e.get("dir")).stem
            out.append(e)
        before = {str(g.get("exe") or g["dir"]).lower(): g["id"] for g in games.entries()}
        cfg = _read_json(games.CONFIG, {}) or {}
        keep = {str(g.get("exe") or g.get("dir") or "").lower(): g for g in cfg.get("games") or [] if isinstance(g, dict)}
        for e in out:                                   # fields this app doesn't edit (e.g. cwd) stay as they were
            old = keep.get(str(e.get("exe") or e.get("dir")).lower()) or {}
            for k, v in old.items():
                if k not in ("name", "exe", "dir", "window", "args", "cover"):
                    e.setdefault(k, v)
        cfg["games"] = out
        _write_json(games.CONFIG, cfg)
        import profiles                                 # a renamed game keeps its hidden-for settings
        after = {str(g.get("exe") or g["dir"]).lower(): g["id"] for g in games.entries()}
        profiles.rename_game_ids({before[k]: after[k] for k in before if k in after and before[k] != after[k]})
        await vb.broadcast({"t": "games", "changed": True})
        return JSONResponse({"ok": True})

    img_sem = asyncio.Semaphore(2)

    def _img(path: Path | None, cache: str = "private, max-age=3600"):
        if path is None or not path.is_file():
            return Response(status_code=404)
        import mimetypes
        return Response(path.read_bytes(), media_type=mimetypes.guess_type(path.name)[0] or "image/jpeg",
                        headers={"Cache-Control": cache})

    @app.get("/api/library/thumb")
    async def watch_thumb(request: Request):
        """A Continue Watching item's picture: a laptop file's preview or the YouTube thumbnail (cached)."""
        if not ok(request):
            return deny()
        import gallery
        from video_resolve import find_ffmpeg, youtube_id
        pid, key = request.query_params.get("profile") or "", request.query_params.get("key") or ""
        items = _read_json(_profile_folder(pid) / "watch.json", []) or []
        import theater_lib
        if theater_lib.FILE == _profile_folder(pid) / "watch.json":
            items = theater_lib._load()
        e = next((x for x in items if x.get("key") == key), None)
        if e is None:
            return Response(status_code=404)
        out = None
        if e.get("kind") == "gallery" and Path(str(e.get("src") or "")).is_file():
            async with img_sem:
                out = await asyncio.to_thread(gallery.thumb, Path(e["src"]), find_ffmpeg())
        elif e.get("kind") == "web" and youtube_id(str(e.get("src") or "")):
            vid = youtube_id(e["src"])
            out = gallery.THUMBS / f"yt_{vid}.jpg"
            if not out.is_file():
                def fetch() -> bool:
                    import urllib.request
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
        return _img(out, "private, max-age=86400")

    @app.get("/api/library/cover")
    async def game_cover(request: Request):
        if not ok(request):
            return deny()
        import games
        g = await asyncio.to_thread(games.get, request.query_params.get("id") or "")
        return _img(games.cover(g) if g else None)

    @app.get("/api/library/peek")
    async def folder_peek(request: Request):
        """The i-th picture / video of a Gallery folder, as a small preview (for the folder tiles)."""
        if not ok(request):
            return deny()
        import gallery
        from video_resolve import find_ffmpeg
        folder = Path(request.query_params.get("path") or "")
        try:
            i = max(0, min(8, int(request.query_params.get("i") or 0)))
        except ValueError:
            i = 0

        def find() -> tuple[Path | None, int]:
            if not folder.is_dir():
                return None, 0
            files = []
            with contextlib.suppress(OSError):
                for f in sorted(folder.iterdir(), key=lambda x: x.name.lower()):
                    if f.is_file() and gallery.kind(f):
                        files.append(f)
                        if len(files) > 400:
                            break
            return (files[i] if i < len(files) else None), len(files)

        f, n = await asyncio.to_thread(find)
        if request.query_params.get("count"):
            return JSONResponse({"count": n}, headers=nostore)
        if f is None:
            return Response(status_code=404)
        async with img_sem:
            out = await asyncio.to_thread(gallery.thumb, f, find_ffmpeg())
        return _img(out, "private, max-age=86400")

    @app.post("/api/pick")
    async def pick(request: Request):
        if not ok(request):
            return deny()
        d = await body(request)
        kind = str(d.get("kind") or "folder")
        path = await asyncio.to_thread(_pick, kind, str(d.get("start") or ""))
        return JSONResponse({"path": path})

    # ---------------------------------------------------------------- settings
    @app.get("/api/settings")
    async def settings_get(request: Request):
        if not ok(request):
            return deny()
        import settings_store
        return JSONResponse({"settings": settings_store.load(), "defaults": settings_store.DEFAULTS}, headers=nostore)

    @app.put("/api/settings")
    async def settings_put(request: Request):
        if not ok(request):
            return deny()
        import settings_store
        new = settings_store.save(await body(request))
        srv.HOME_URL = new["home_url"]                     # live
        if abs(vb.zoom - new["zoom"]) > 1e-6:              # live: every window gets the new page area
            vb.zoom = new["zoom"]
            for t in list(vb.tabs.values()):
                if t.session:
                    with contextlib.suppress(Exception):
                        await vb._metrics(t.session)
        return JSONResponse({"ok": True, "settings": new})

    @app.post("/api/ytdlp/update")
    async def ytdlp_update(request: Request):
        if not ok(request):
            return deny()
        if ctx.ytdlp["busy"]:
            return JSONResponse({"ok": False, "why": "already updating"})
        from video_resolve import find_ytdlp_python
        py = find_ytdlp_python() or sys.executable
        ctx.ytdlp["busy"] = True

        def run():
            try:
                srv.log(f"[app] updating yt-dlp ({py})")
                r = subprocess.run([py, "-m", "pip", "install", "-U", "yt-dlp[default]"], capture_output=True, text=True,
                                   timeout=600, creationflags=NO_WINDOW)
                last = (r.stdout.strip().splitlines() or [""])[-1] if r.returncode == 0 else (r.stderr.strip().splitlines() or ["failed"])[-1]
                ctx.ytdlp["last"] = last[:200]
                ctx.ytdlp["version"] = ytdlp_version()
                srv.log(f"[app] yt-dlp: {last[:160]} (now {ctx.ytdlp['version']})")
            except Exception as e:
                ctx.ytdlp["last"] = repr(e)[:200]
            finally:
                ctx.ytdlp["busy"] = False

        threading.Thread(target=run, daemon=True).start()
        return JSONResponse({"ok": True})

    @app.post("/api/stop")
    async def stop(request: Request):
        if not ok(request):
            return deny()
        asyncio.get_running_loop().call_later(0.5, ctx.stop)
        return JSONResponse({"ok": True})

    return app
