"""Paired phones (roadmap step 2, round P2): every phone has its own key, and you can revoke one.

Kept in data/devices.json (git-ignored with the rest of data/):
  {"version": 1, "devices": [{"id", "name", "hash", "created", "seen", "ua", "legacy"?}]}
Only a SHA-256 hash of each key is stored. The phone carries its key in its address (/?k=...), as before.

Pairing: the laptop window shows a 6-digit code (and a QR code of https://<laptop>/pair?c=<code>), valid for
5 minutes and for one phone. Seeing the code means being at the laptop: that is the approval. The phone sends the
code and a name to /pair/claim and gets its own address back.

The shared key from before P2 (data/cert/vrb_token.txt) becomes the entry "Old shared key", which keeps working
until it is revoked.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FILE = DATA / "devices.json"
LEGACY_FILE = DATA / "cert" / "vrb_token.txt"
CODE_TTL = 300.0
CODE_TRIES = 8                          # wrong codes in a row before the current code is thrown away
MAX_DEVICES = 20

_lock = threading.RLock()               # the laptop window (tkinter thread) uses this module too
_data: dict | None = None
_by_hash: dict[str, dict] = {}
_dirty_at = 0.0
_code: dict | None = None               # {"code", "until", "tries"}


def _h(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def _load() -> dict:
    global _data
    if _data is None:
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("devices"), list):
                raise ValueError
        except (OSError, ValueError):
            d = {"version": 1, "devices": []}
            try:
                old = LEGACY_FILE.read_text(encoding="utf-8").strip()
            except OSError:
                old = ""
            if len(old) >= 16:              # phones from before pairing keep working until this is revoked
                d["devices"].append({"id": "legacy", "name": "Old shared key", "hash": _h(old), "created": int(time.time()),
                                     "seen": 0, "ua": "", "legacy": True})
        _data = d
        _index()
        _save()
    return _data


def _index() -> None:
    _by_hash.clear()
    for dev in _data["devices"]:
        if isinstance(dev, dict) and dev.get("hash"):
            _by_hash[dev["hash"]] = dev


def _save() -> None:
    global _dirty_at
    _dirty_at = 0.0
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_data, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def check(key) -> dict | None:
    """The paired phone this key belongs to, else None. Updates "last seen" (saved at most once a minute)."""
    global _dirty_at
    if not isinstance(key, str) or not (16 <= len(key) <= 100):
        return None
    with _lock:
        _load()
        dev = _by_hash.get(_h(key))
        if dev is not None:
            now = int(time.time())
            if now - dev.get("seen", 0) > 30:
                dev["seen"] = now
                if not _dirty_at:
                    _dirty_at = time.monotonic()
            if _dirty_at and time.monotonic() - _dirty_at > 60:
                _save()
        return dev


def legacy_key() -> str | None:
    """The old shared key while it is still allowed (for the start-up text), else None."""
    with _lock:
        if not any(d.get("legacy") for d in _load()["devices"]):
            return None
    try:
        return LEGACY_FILE.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


def new_code() -> dict:
    """A fresh pairing code (the old one stops working)."""
    global _code
    with _lock:
        _code = {"code": f"{secrets.randbelow(1_000_000):06d}", "until": time.monotonic() + CODE_TTL, "tries": 0}
        return dict(_code)


def current_code() -> dict | None:
    with _lock:
        if _code and time.monotonic() < _code["until"]:
            return dict(_code)
        return None


def _clean_name(name, ua: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()[:30]
    if name:
        return name
    return "iPhone" if "iPhone" in ua else "Android phone" if "Android" in ua else "Phone"


def claim(code, name, ua: str = "") -> tuple[str | None, str]:
    """(key, "") for a right code, else (None, why). The code works once."""
    global _code
    with _lock:
        d = _load()
        if not _code or time.monotonic() >= _code["until"]:
            return None, "No pairing code is active: press 'Pair a phone' on the laptop for a new one."
        code = re.sub(r"\D", "", str(code or ""))
        if not secrets.compare_digest(code, _code["code"]):
            _code["tries"] += 1
            if _code["tries"] >= CODE_TRIES:
                _code = None
                return None, "Too many wrong codes: make a new one on the laptop."
            return None, "Wrong code."
        if len([x for x in d["devices"] if not x.get("legacy")]) >= MAX_DEVICES:
            return None, f"At most {MAX_DEVICES} phones: revoke one on the laptop first."
        _code = None
        key = secrets.token_urlsafe(18)
        dev = {"id": "d" + secrets.token_hex(4), "name": _clean_name(name, ua), "hash": _h(key),
               "created": int(time.time()), "seen": int(time.time()), "ua": str(ua)[:160]}
        d["devices"].append(dev)
        _index()
        _save()
        return key, ""


def revoke(dev_id) -> dict | None:
    """Remove a phone; returns it (so the server can disconnect it), else None."""
    with _lock:
        d = _load()
        dev = next((x for x in d["devices"] if x.get("id") == dev_id), None)
        if dev is None:
            return None
        d["devices"].remove(dev)
        _index()
        _save()
        return dev


def rename(dev_id, name) -> str:
    """"" when renamed, else why not."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()[:30]
    if not name:
        return "a name is needed"
    with _lock:
        dev = next((x for x in _load()["devices"] if x.get("id") == dev_id), None)
        if dev is None:
            return "unknown phone"
        dev["name"] = name
        _save()
    return ""


def hash_of(key) -> str:
    return _h(key) if isinstance(key, str) else ""


def listing() -> list[dict]:
    with _lock:
        return [{"id": x["id"], "name": x["name"], "seen": x.get("seen", 0), "created": x.get("created", 0),
                 "legacy": bool(x.get("legacy"))} for x in _load()["devices"]]
