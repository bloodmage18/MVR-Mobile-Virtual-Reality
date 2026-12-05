"""Small always-on-top laptop window for typing into the VR browser.

Runs tkinter in its own thread; every tk call stays in that thread. Actions are handed to the
server's asyncio loop with run_coroutine_threadsafe.
"""
from __future__ import annotations

import asyncio
import threading
from typing import Awaitable, Callable


class Actions:
    """What the window can ask the server to do (all coroutines, run on the server loop)."""

    def __init__(self, type_text: Callable[[str], Awaitable], go: Callable[[str], Awaitable],
                 back: Callable[[], Awaitable], home: Callable[[], Awaitable],
                 play_vr: Callable[[], Awaitable], status: Callable[[], str],
                 new_window: Callable[[], Awaitable] | None = None, pair_bases: list[str] | None = None,
                 revoke: Callable[[str], Awaitable] | None = None) -> None:
        self.type_text, self.go, self.back, self.home, self.play_vr, self.status = \
            type_text, go, back, home, play_vr, status
        self.new_window = new_window
        self.pair_bases = pair_bases or []          # P2: https://<laptop-ip>:<port> (first = the QR code's)
        self.revoke = revoke


def start(loop: asyncio.AbstractEventLoop, actions: Actions) -> threading.Thread:
    t = threading.Thread(target=_run, args=(loop, actions), daemon=True, name="vrb-keyboard")
    t.start()
    return t


def _run(loop: asyncio.AbstractEventLoop, a: Actions) -> None:
    try:
        import tkinter as tk
    except Exception as e:
        print(f"[keyboard] no tkinter ({e}); typing window not shown")
        return
    try:
        root = tk.Tk()
    except Exception as e:
        print(f"[keyboard] could not open the typing window: {e}")
        return

    def fire(coro_fn, *args) -> None:
        try:
            asyncio.run_coroutine_threadsafe(coro_fn(*args), loop)
        except Exception as e:
            print(f"[keyboard] {e!r}")

    root.title("MVR")
    root.attributes("-topmost", True)
    root.configure(bg="#14161c")
    root.geometry("+40+40")
    root.resizable(True, False)
    fg, bg2 = "#e8e8f0", "#232733"
    font = ("Segoe UI", 12)

    def label(text, size=10, color="#9aa3b5"):
        return tk.Label(root, text=text, bg="#14161c", fg=color, font=("Segoe UI", size), anchor="w", justify="left")

    label("Type here, press Enter: the text goes into the field you clicked in VR").pack(fill="x", padx=10, pady=(10, 2))
    e_text = tk.Entry(root, font=font, bg=bg2, fg=fg, insertbackground=fg, width=46, relief="flat")
    e_text.pack(fill="x", padx=10, ipady=5)

    def send_text(_=None):
        s = e_text.get()
        if s:
            fire(a.type_text, s)
            e_text.delete(0, "end")
    e_text.bind("<Return>", send_text)

    label("Go to address / search (in the active window)").pack(fill="x", padx=10, pady=(10, 2))
    e_url = tk.Entry(root, font=font, bg=bg2, fg=fg, insertbackground=fg, width=46, relief="flat")
    e_url.pack(fill="x", padx=10, ipady=5)

    def go(_=None):
        s = e_url.get().strip()
        if s:
            fire(a.go, s)
            e_url.delete(0, "end")
    e_url.bind("<Return>", go)

    row = tk.Frame(root, bg="#14161c")
    row.pack(fill="x", padx=10, pady=10)
    buttons = [("Back", a.back), ("Home (YouTube)", a.home)]
    if a.new_window:
        buttons.append(("New window", a.new_window))
    buttons.append(("Play in VR", a.play_vr))
    for text, fn in buttons:
        tk.Button(row, text=text, command=lambda f=fn: fire(f), bg="#2f81f7" if text == "Play in VR" else bg2,
                  fg="#ffffff", activebackground="#3d8ef8", relief="flat", font=("Segoe UI", 11),
                  padx=10, pady=4).pack(side="left", padx=(0, 8))

    _pairing(tk, root, a, fire, bg2)

    status = label("", 9, "#7f8899")
    status.pack(fill="x", padx=10)
    label("Sign-in mode: stop this server, run launchers\\sign_in.bat, sign in in the\n"
          "Brave window that opens, close it, then start this server again.", 9, "#7f8899").pack(fill="x", padx=10, pady=(4, 10))

    def tick():
        try:
            status.configure(text=a.status()[:90])
        except Exception:
            pass
        root.after(1000, tick)
    tick()
    e_text.focus_set()
    try:
        root.mainloop()
    except Exception as e:
        print(f"[keyboard] window closed: {e!r}")


def _ago(t: int) -> str:
    import time
    if not t:
        return "not yet"
    d = int(time.time()) - int(t)
    return "now" if d < 90 else f"{d // 60} min ago" if d < 3600 else f"{d // 3600} h ago" if d < 86400 else f"{d // 86400} days ago"


def _pairing(tk, root, a: Actions, fire, bg2) -> None:
    """P2: 'Pair a phone' (QR code + 6-digit code, 5 minutes) and the paired phones with a Revoke button each."""
    import base64
    import io
    import time

    import devices
    if not a.pair_bases:
        return
    tk.Frame(root, bg="#2b3040", height=1).pack(fill="x", padx=10, pady=(6, 6))
    top = tk.Frame(root, bg="#14161c")
    top.pack(fill="x", padx=10)
    tk.Label(top, text="Phones", bg="#14161c", fg="#e8e8f0", font=("Segoe UI", 12, "bold")).pack(side="left")
    box = tk.Frame(root, bg="#14161c")                  # the pairing panel (hidden until the button is pressed)
    qr_lbl = tk.Label(box, bg="#14161c")
    qr_lbl.pack(side="left", padx=(0, 10))
    info = tk.Label(box, bg="#14161c", fg="#e8e8f0", font=("Segoe UI", 11), justify="left", anchor="w")
    info.pack(side="left", fill="x", expand=True)
    state = {"code": None, "img": None, "open": False}

    def show_code(c: dict) -> None:
        state["code"] = c
        url = f"{a.pair_bases[0]}/pair?c={c['code']}"
        try:
            import segno
            buf = io.BytesIO()
            segno.make(url, error="m").save(buf, kind="png", scale=5, border=2)
            state["img"] = tk.PhotoImage(data=base64.b64encode(buf.getvalue()))
            qr_lbl.configure(image=state["img"], text="")
        except Exception as e:                          # no segno: the code and the address still work
            qr_lbl.configure(text=f"(no QR code: {e.__class__.__name__})", fg="#9aa3b5")

    def pair() -> None:
        show_code(devices.new_code())
        if not state["open"]:
            box.pack(fill="x", padx=10, pady=(6, 0), after=top)
            state["open"] = True

    tk.Button(top, text="Pair a phone", command=pair, bg="#2f81f7", fg="#ffffff", activebackground="#3d8ef8",
              relief="flat", font=("Segoe UI", 10), padx=10, pady=2).pack(side="right")
    rows = tk.Frame(root, bg="#14161c")
    rows.pack(fill="x", padx=10, pady=(6, 4))
    shown = {"key": None}

    def refresh() -> None:
        try:
            if state["open"]:
                c = devices.current_code()
                if c and state["code"] and c["code"] == state["code"]["code"]:
                    left = int(c["until"] - time.monotonic())
                    info.configure(text=f"1. Scan the QR code with the phone camera\n   or open  {a.pair_bases[0]}/pair\n"
                                        f"2. Code:  {c['code'][:3]} {c['code'][3:]}\n\n"
                                        f"{left // 60}:{left % 60:02d} left (one phone per code)")
                else:
                    info.configure(text="This code was used or has run out.\nPress 'Pair a phone' for a new one.")
                    qr_lbl.configure(image="")
                    state["img"] = None
            lst = devices.listing()
            key = repr([(d["id"], d["name"], _ago(d["seen"])) for d in lst])
            if key != shown["key"]:
                shown["key"] = key
                for w in rows.winfo_children():
                    w.destroy()
                if not lst:
                    tk.Label(rows, text="No paired phones yet.", bg="#14161c", fg="#9aa3b5",
                             font=("Segoe UI", 10)).pack(anchor="w")
                for d in lst:
                    r = tk.Frame(rows, bg="#14161c")
                    r.pack(fill="x", pady=1)
                    tk.Label(r, text=d["name"], bg="#14161c", fg="#ffd27a" if d["legacy"] else "#e8e8f0",
                             font=("Segoe UI", 10), width=22, anchor="w").pack(side="left")
                    tk.Label(r, text="phones from before pairing" if d["legacy"] else _ago(d["seen"]),
                             bg="#14161c", fg="#7f8899", font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x", expand=True)
                    if a.revoke:
                        tk.Button(r, text="Revoke", command=lambda i=d["id"]: fire(a.revoke, i), bg=bg2, fg="#ff8a80",
                                  relief="flat", font=("Segoe UI", 9), padx=8).pack(side="right")
        except Exception as e:
            print(f"[keyboard] phones: {e!r}")
        root.after(1000, refresh)
    refresh()
