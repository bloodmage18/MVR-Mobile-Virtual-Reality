"""Theater library (T2): what you watched and how far, for "Now showing" / continue watching.

Kept per profile in data/profiles/<id>/watch.json (set_file(); before profiles: data/cache/watch.json). Videos of Tor windows are never
recorded (the server does not call this for them). Each entry: key, title, kind ("gallery" = a file on the
laptop, "web" = a page in the browser), src (file path or page URL), pos and dur (seconds), at (last watched).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = HERE.parent / "data" / "cache" / "watch.json"
MAX_ENTRIES = 60
_cache: list[dict] | None = None
_saved_at = 0.0


def set_file(path: Path) -> None:
    """Switch to another profile's list (profiles.py)."""
    global FILE, _cache, _saved_at
    if path != FILE:
        if _cache is not None:
            _save(force=True)                               # the old profile's last positions first
        FILE, _cache, _saved_at = path, None, 0.0


def _load() -> list[dict]:
    global _cache
    if _cache is None:
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
            _cache = [e for e in d if isinstance(e, dict) and e.get("key")] if isinstance(d, list) else []
        except (OSError, ValueError):
            _cache = []
    return _cache


def _save(force: bool = False) -> None:
    global _saved_at
    now = time.monotonic()
    if not force and now - _saved_at < 5:                   # position updates: at most every 5 s on disk
        return
    _saved_at = now
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_load()[:MAX_ENTRIES], indent=1), encoding="utf-8")
        tmp.replace(FILE)
    except OSError:
        pass


def get(key: str) -> dict | None:
    return next((e for e in _load() if e["key"] == key), None)


def started(key: str, title: str, kind: str, src: str, start: float, dur) -> None:
    """A video began playing on the phone: it moves to the top of the list."""
    lst = _load()
    old = get(key)
    if old is not None:
        lst.remove(old)
    e = {"key": key, "title": str(title)[:200], "kind": kind, "src": src, "pos": float(start or 0),
         "dur": float(dur or (old or {}).get("dur") or 0), "at": time.time()}
    lst.insert(0, e)
    del lst[MAX_ENTRIES:]
    _save(force=True)


def position(key: str, pos, dur=None, force: bool = False) -> None:
    e = get(key)
    if e is None:
        return
    try:
        e["pos"] = max(0.0, float(pos))
        if dur and float(dur) > 0:
            e["dur"] = float(dur)
    except (TypeError, ValueError):
        return
    e["at"] = time.time()
    _save(force)


def forget(key: str) -> None:
    e = get(key)
    if e is not None:
        _load().remove(e)
        _save(force=True)


def end_margin(dur: float) -> float:
    """Within this many seconds of the end = watched (credits; short clips: a few seconds)."""
    return min(45.0, max(2.0, dur * 0.05))


def listing() -> list[dict]:
    """Newest first; "left" = seconds still to watch (None if unknown); "done" = watched to the end."""
    out = []
    for e in _load():
        dur, pos = e.get("dur") or 0, e.get("pos") or 0
        done = bool(dur) and pos > dur - end_margin(dur)
        out.append({"key": e["key"], "title": e["title"], "kind": e["kind"], "pos": round(pos, 1),
                    "dur": round(dur, 1), "at": e["at"], "done": done})
    return out
