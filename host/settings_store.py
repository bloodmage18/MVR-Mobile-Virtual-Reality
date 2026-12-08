"""MVR settings changed in the desktop app (data/settings.json, git-ignored with the rest of data/).

Start-up options on the command line still win (e.g. --laptop-sound, --zoom). Keys and defaults are in DEFAULTS;
anything else in the file is ignored.
"""
from __future__ import annotations

import json
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "data" / "settings.json"
DEFAULTS = {
    "home_url": "https://www.youtube.com",   # the browser's home page (Home button, new windows)
    "zoom": 1.25,                             # page zoom in the headset browser (bigger text, fewer columns)
    "laptop_sound": False,                    # True: browser sound stays on the laptop (applies at the next start)
    "brave_path": "",                         # "" = find Brave automatically; else this brave.exe (next start)
    "open_app": True,                         # open the desktop app when MVR starts
    "tray": True,                             # tray icon (reopen the app, pair a phone, stop MVR)
}


def load() -> dict:
    out = dict(DEFAULTS)
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            for k, v in d.items():
                if k in DEFAULTS and type(v) is type(DEFAULTS[k]) or (k == "zoom" and isinstance(v, (int, float))):
                    out[k] = v
    except (OSError, ValueError):
        pass
    out["zoom"] = max(0.5, min(3.0, float(out["zoom"])))
    return out


def save(changes: dict) -> dict:
    cur = load()
    for k, v in changes.items():
        if k not in DEFAULTS:
            continue
        if k == "zoom":
            try:
                v = max(0.5, min(3.0, float(v)))
            except (TypeError, ValueError):
                continue
        elif isinstance(DEFAULTS[k], bool):
            v = bool(v)
        elif isinstance(DEFAULTS[k], str):
            v = str(v).strip()[:500]
            if not v and k != "brave_path":             # an empty brave_path means: find it automatically
                continue
        cur[k] = v
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(cur, indent=1), encoding="utf-8")
    return cur
