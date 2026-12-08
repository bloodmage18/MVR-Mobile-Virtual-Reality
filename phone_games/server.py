"""Phone-hosted VR test: the laptop only SERVES the files, the phone renders the scene.

Run with the project venv:
    launchers\\phone_games_test.bat   (or: .venv\\Scripts\\python.exe phone_games\\server.py)

- https://<wifi-ip>:8443/   the WebGL scene (HTTPS: phone motion sensors need a secure context)
- http://<wifi-ip>:8080/    a tiny page that says "use https://...:8443" (for people who type http)
- wss://<wifi-ip>:8443/ws/status   phones report what they are doing; printed here every few seconds
- POST /api/status          same report, used when the phone's WebSocket fails (iOS + self-signed cert)

A self-signed certificate is made once in data/cert/ (common/certs.py) and remade if the Wi-Fi IP changes.
Options: --port 8443 --http-port 8080 --ip 192.168.x.y (override detection) --regen-cert
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, Response
from starlette.staticfiles import StaticFiles

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
GAME = HERE.parent / "data" / "game_build"    # the school game web build (launchers/build_game.bat)
import mimetypes
mimetypes.add_type("application/wasm", ".wasm")     # Windows' registry may not know .wasm
mimetypes.add_type("application/octet-stream", ".pck")
sys.path.insert(0, str(HERE.parent / "common"))
from certs import CERT_DIR, CERT_FILE, KEY_FILE, CA_FILE, ca_der, detect_ips, ensure_cert, make_icon  # noqa: E402


# ── Phone status tracking ────────────────────────────────────────────────────
class Phones:
    def __init__(self) -> None:
        self.state: dict[str, dict] = {}     # id -> {"ip", "last", "msg", "printed", "via"}

    @staticmethod
    def label(msg: dict) -> str:
        ua = msg.get("ua", "")
        if "iPhone" in ua: return "iPhone"
        if "iPad" in ua: return "iPad"
        if "Android" in ua:
            model = ua.split("Android", 1)[1].split(")")[0].split(";")
            return ("Android " + model[-1].strip()).strip() if len(model) > 1 else "Android"
        if "Windows" in ua: return "Windows"
        return msg.get("platform") or "device"

    def update(self, pid: str, ip: str, msg: dict, via: str) -> None:
        now = time.time()
        st = self.state.get(pid)
        if st is None:
            st = self.state[pid] = {"ip": ip, "printed": 0.0, "first": now}
            ts = time.strftime("%H:%M:%S")
            print(f"[{ts}] + phone CONNECTED  {ip}  {self.label(msg)}  via {via}")
            print(f"           UA: {msg.get('ua', '?')}")
        st.update(last=now, msg=msg, via=via, ip=ip)
        if now - st["printed"] >= 4.0 or msg.get("event"):
            st["printed"] = now
            self.print_line(pid)

    def print_line(self, pid: str) -> None:
        st = self.state[pid]
        m = st["msg"]
        ts = time.strftime("%H:%M:%S")
        sensors = m.get("sensors", "?")
        pad = m.get("gamepad") or "no"
        extra = f"  event={m['event']}" if m.get("event") else ""
        if isinstance(m.get("lens"), dict):
            extra += f"  lens: separation={m['lens'].get('offset')} fov={m['lens'].get('fov')}"
        print(f"[{ts}] {st['ip']:<15} {self.label(m):<18} sensors={sensors:<34} "
              f"fps={m.get('fps', '?'):>3}  {'STEREO' if m.get('stereo') else 'mono  '}  "
              f"pad={pad}  orient={m.get('orientation', '?')}  link={st['via']}{extra}")

    def reap(self, max_age: float = 10.0) -> None:
        """Phones that report by POST never 'disconnect'; drop them after a silence."""
        now = time.time()
        for pid in [p for p, st in self.state.items() if st.get("via") != "wss" and now - st["last"] > max_age]:
            self.gone(pid)

    def gone(self, pid: str) -> None:
        st = self.state.pop(pid, None)
        if st:
            print(f"[{time.strftime('%H:%M:%S')}] - phone disconnected  {st['ip']}  {self.label(st.get('msg', {}))}")


phones = Phones()

# ── Lens tuning from the laptop keyboard (wear the headset, press keys here) ──
LIVE_WS: set = set()
LENS_KEYS = {
    "]": {"doffset": 0.005}, "[": {"doffset": -0.005},   # eye separation: images closer / further apart
    "=": {"dfov": 2}, "+": {"dfov": 2}, "-": {"dfov": -2},  # field of view
    "0": {"reset": True},
}


async def broadcast(msg: dict) -> int:
    sent = 0
    for ws in list(LIVE_WS):
        try:
            await ws.send_text(json.dumps(msg))
            sent += 1
        except Exception:
            LIVE_WS.discard(ws)
    return sent


def key_thread(loop: asyncio.AbstractEventLoop) -> None:
    """Windows console keys -> lens commands to every connected phone."""
    try:
        import msvcrt
    except ImportError:
        return
    while True:
        ch = msvcrt.getwch()
        cmd = LENS_KEYS.get(ch)
        if not cmd:
            continue
        fut = asyncio.run_coroutine_threadsafe(broadcast({"lens": cmd}), loop)
        try:
            n = fut.result(timeout=2)
        except Exception:
            n = 0
        print(f"  lens {cmd} -> {n} phone(s)" + ("" if n else "  (none connected over wss)"))


# ── App ──────────────────────────────────────────────────────────────────────
def build_app(urls: list[str]) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Cache-Control"] = "no-store"
        if request.url.path in ("/", "/index.html"):
            ip = request.client.host if request.client else "?"
            print(f"[{time.strftime('%H:%M:%S')}] page loaded by {ip}  ({request.headers.get('user-agent', '')[:90]})")
        return resp

    icons = {s: make_icon(s) for s in (180, 192, 512)}

    @app.get("/icon-{size}.png")
    async def icon(size: int):
        if size not in icons:
            return Response(status_code=404)
        return Response(icons[size], media_type="image/png")

    @app.get("/manifest.webmanifest")
    async def manifest():
        return Response((WEB / "manifest.webmanifest").read_bytes(), media_type="application/manifest+json")

    @app.get("/ca.crt")
    async def ca_crt():
        return Response(ca_der(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="cross-reality-home-ca.crt"'})

    @app.get("/api/info")
    async def info():
        return {"urls": urls, "time": time.time()}

    @app.post("/api/status")
    async def status_post(request: Request):
        try:
            msg = await request.json()
        except Exception:
            return JSONResponse({"ok": False}, status_code=400)
        ip = request.client.host if request.client else "?"
        phones.update(str(msg.get("id", ip)), ip, msg, "https-post")
        return {"ok": True}

    @app.websocket("/ws/pad")
    async def ws_pad(ws: WebSocket):
        """Laptop controller -> phone game (see pad_relay.py)."""
        import pad_relay
        await ws.accept()
        ip = ws.client.host if ws.client else "?"
        print(f"[{time.strftime('%H:%M:%S')}] [pad] phone game {ip} listening for the laptop controller")
        seen, last_sent = -1, 0.0
        try:
            while True:
                ver, msg = pad_relay.relay.snapshot()
                now = time.time()
                if ver != seen or now - last_sent > 0.5:
                    await ws.send_text(msg)
                    seen, last_sent = ver, now
                await asyncio.sleep(1 / 120)
        except (WebSocketDisconnect, RuntimeError):
            pass
        except Exception as e:  # connection reset etc.
            print(f"[pad] {ip}: {e!r}")

    @app.websocket("/ws/status")
    async def ws_status(ws: WebSocket):
        await ws.accept()
        LIVE_WS.add(ws)
        ip = ws.client.host if ws.client else "?"
        pid = None
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    print(f"[{time.strftime('%H:%M:%S')}] {ip} sent non-JSON: {raw[:80]!r}")
                    continue
                pid = str(msg.get("id", ip))
                phones.update(pid, ip, msg, "wss")
                await ws.send_text(json.dumps({"ok": True, "t": time.time()}))
        except WebSocketDisconnect:
            pass
        finally:
            LIVE_WS.discard(ws)
            if pid:
                phones.gone(pid)

    # The school horror game as a web build (launchers/build_game.bat makes it): the phone runs it
    GAME.mkdir(exist_ok=True)
    app.mount("/game", StaticFiles(directory=GAME, html=True), name="game")
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


def build_http_app(https_port: int) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/ca.crt")   # over plain http so a phone can install it before trusting anything
    async def ca_crt():
        return Response(ca_der(), media_type="application/x-x509-ca-cert",
                        headers={"Content-Disposition": 'attachment; filename="cross-reality-home-ca.crt"'})

    @app.get("/{path:path}")
    async def hint(request: Request, path: str):
        host = (request.headers.get("host") or "localhost").split(":")[0]
        url = f"https://{host}:{https_port}/"
        print(f"[{time.strftime('%H:%M:%S')}] {request.client.host if request.client else '?'} used plain http -> told to open {url}")
        return HTMLResponse(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Use HTTPS</title>
<style>body{{background:#0b1020;color:#eee;font:22px system-ui,sans-serif;text-align:center;padding:40px 16px}}
a{{display:inline-block;margin-top:24px;padding:22px 30px;background:#2f81f7;color:#fff;border-radius:14px;
font-size:28px;text-decoration:none;word-break:break-all}} small{{display:block;margin-top:28px;color:#9aa}}</style></head>
<body><h1>Use HTTPS</h1><p>The motion sensors only work over a secure connection.<br>Open:</p>
<a href="{url}">{url}</a>
<small>Your phone will warn that the certificate is not trusted (it is self-signed on this laptop).<br>
iPhone: Show Details &rarr; visit this website. Android Chrome: Advanced &rarr; Proceed.</small></body></html>""")

    return app


def print_banner(urls: list[str], http_port: int) -> None:
    line = "=" * 64
    print(line)
    print("  PHONE-HOSTED VR TEST   (the phone renders; this laptop only serves files)")
    print(line)
    if not urls:
        print("  !! No Wi-Fi IPv4 found. Is the laptop on Wi-Fi? Try --ip 192.168.x.y")
    for i, u in enumerate(urls):
        print(("  OPEN ON THE PHONE:  " if i == 0 else "  or:                ") + u)
    print()
    if urls:
        main = urls[0]
        box = "#" * (len(main) + 12)
        print("  " + box)
        print("  ##    " + main + "    ##")      # boxed so it is easy to spot across the room
        print("  " + box)
        print()
        try:
            import qrcode   # optional
            qr = qrcode.QRCode(border=1)
            qr.add_data(main)
            qr.make(fit=True)
            qr.print_ascii(invert=True)
        except ImportError:
            print("  (no 'qrcode' package, so no QR code: type the address above into the phone)")
        except Exception as e:
            print(f"  (QR code failed: {e})")
        host = main.split("//")[1].split(":")[0]
        print(f"  Typed http by mistake? http://{host}:{http_port}/ points to the right address.")
    print()
    print("  First visit: the phone warns the certificate is not trusted (self-signed).")
    print("    iPhone Safari : Show Details > visit this website > Visit Website")
    print("    Android Chrome: Advanced > Proceed to ... (unsafe)")
    print("  If the phone cannot load the page at all: check the phone is on the same Wi-Fi,")
    print("    then Windows Firewall; see phone_games/README.md (Firewall).")
    print(line)
    print("  Waiting for phones... (Ctrl+C to stop)")
    sys.stdout.flush()


async def main_async(args) -> None:
    ips = [args.ip] if args.ip else detect_ips()
    ensure_cert(ips, force=args.regen_cert)
    urls = [f"https://{ip}:{args.port}/" for ip in ips]
    print_banner(urls, args.http_port)

    common = dict(host=args.bind, log_level="warning", access_log=False, ws="websockets")
    https = uvicorn.Server(uvicorn.Config(build_app(urls), port=args.port,
                                          ssl_certfile=str(CERT_FILE), ssl_keyfile=str(KEY_FILE), **common))
    http = uvicorn.Server(uvicorn.Config(build_http_app(args.port), port=args.http_port, **common))
    http.capture_signals = contextlib.nullcontext   # let the https server own Ctrl+C
    task_http = asyncio.create_task(http.serve())

    async def reaper():
        while True:
            await asyncio.sleep(3)
            phones.reap()
    task_reap = asyncio.create_task(reaper())
    import threading
    import pad_relay
    pad_relay.start()
    threading.Thread(target=key_thread, args=(asyncio.get_running_loop(),), daemon=True).start()
    print("  Lens tuning (headset on, keys in THIS window):  [ ]  eye separation   - =  field of view   0  reset")
    await https.serve()
    http.should_exit = True
    task_reap.cancel()
    await task_http


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--http-port", type=int, default=8080)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--ip", help="LAN IP to advertise (and put in the certificate) instead of auto-detect")
    ap.add_argument("--regen-cert", action="store_true", help="make a new certificate even if one exists")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        pass
    print("server stopped")


if __name__ == "__main__":
    main()
