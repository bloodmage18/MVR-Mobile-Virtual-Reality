"""Profiles (roadmap step 2, round P1): who is in the headset.

Kept in data/profiles.json (git-ignored with the rest of data/):
  {"version": 1, "profiles": [{"id", "name", "color", "admin", "pin": {"salt", "hash"} | null, "pv",
                               "settings": {...}, "created"}]}
Each profile has its own folder data/profiles/<id>/ for its Continue Watching (watch.json) and Gallery
favourites (gallery.json). The first run makes one admin profile "Me" that takes over the lists that existed
before profiles (data/cache/watch.json, data/gallery.json).

P3: every profile has its own browser (Brave user-data folder data/profiles/<id>/browser, signed out at first):
the profile with "browser": "main" keeps the shared folder from before (data/browser_profile and its sign-ins).
"hidden_games": game ids that profile does not see (all games show by default).

The phone remembers the profile it uses with a token: HMAC(secret, id:pv). Changing the PIN bumps "pv", so
phones that remembered the old PIN must enter the new one. A PIN is 4 digits, stored as a salted PBKDF2 hash;
5 wrong tries lock that profile for 60 s.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import shutil
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FILE = DATA / "profiles.json"
DIR = DATA / "profiles"
SECRET_FILE = DATA / "profiles_secret.txt"
COLORS = ["#2f81f7", "#e2582a", "#21b36b", "#7b3fe4", "#e0a81c", "#d6336c", "#1c9fb3", "#8a93a6"]
SETTING_KEYS = ("vrb_volume", "vrb_subs", "vrb_theater", "vrb_home_theme", "vrb_span", "vrb_dist")
MAX_PROFILES = 12
PIN_TRIES, PIN_LOCK = 5, 60.0

_data: dict | None = None
_fails: dict[str, list] = {}            # id -> [count, locked_until]


def _secret() -> bytes:
    try:
        s = SECRET_FILE.read_text(encoding="utf-8").strip()
        if len(s) >= 32:
            return s.encode()
    except OSError:
        pass
    s = secrets.token_urlsafe(32)
    DATA.mkdir(parents=True, exist_ok=True)
    SECRET_FILE.write_text(s, encoding="utf-8")
    return s.encode()


def _load() -> dict:
    global _data
    if _data is None:
        try:
            d = json.loads(FILE.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("profiles"), list):
                raise ValueError
            d["profiles"] = [p for p in d["profiles"] if isinstance(p, dict) and p.get("id")]
        except (OSError, ValueError):
            d = {"version": 1, "profiles": []}
        _data = d
        if not d["profiles"]:
            _first_run()
    return _data


def _save() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_load(), indent=1), encoding="utf-8")
    tmp.replace(FILE)


def _first_run() -> None:
    """One admin profile that takes over the lists from before profiles existed."""
    p = _new("Me", COLORS[0], True)
    folder = dir_of(p["id"])
    for old, new in ((DATA / "cache" / "watch.json", folder / "watch.json"), (DATA / "gallery.json", folder / "gallery.json")):
        if old.exists() and not new.exists():
            shutil.copy2(old, new)
    _data["profiles"].append(p)
    _save()


def _new(name: str, color: str, admin: bool) -> dict:
    pid = "p" + secrets.token_hex(4)
    dir_of(pid).mkdir(parents=True, exist_ok=True)
    return {"id": pid, "name": name, "color": color, "admin": bool(admin), "pin": None, "pv": 1, "settings": {},
            "created": int(time.time())}


def dir_of(pid: str) -> Path:
    return DIR / re.sub(r"[^a-z0-9]", "", pid)[:20]


def get(pid) -> dict | None:
    return next((p for p in _load()["profiles"] if p["id"] == pid), None)


def first_admin() -> dict:
    ps = _load()["profiles"]
    return next((p for p in ps if p.get("admin")), ps[0])


def public(p: dict) -> dict:
    return {"id": p["id"], "name": p["name"], "color": p["color"], "admin": bool(p.get("admin")), "pin": bool(p.get("pin"))}


def listing() -> list[dict]:
    return [public(p) for p in _load()["profiles"]]


def token(p: dict) -> str:
    return hmac.new(_secret(), f"{p['id']}:{p.get('pv', 1)}".encode(), hashlib.sha256).hexdigest()[:32]


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 120_000).hex()


def valid_pin(pin) -> bool:
    return isinstance(pin, str) and re.fullmatch(r"\d{4}", pin) is not None


def ensure_main_owner() -> None:
    """P3: the browser folder from before P3 (its sign-ins) belongs to one profile: the first admin."""
    d = _load()
    if d["profiles"] and not any(q.get("browser") == "main" for q in d["profiles"]):
        first_admin()["browser"] = "main"
        _save()


def browser_dir(p: dict, main: Path) -> Path:
    """The Brave user-data folder of this profile (main = the shared one from before P3)."""
    ensure_main_owner()
    return main if p.get("browser") == "main" else dir_of(p["id"]) / "browser"


def hidden_games(pid) -> set:
    p = get(pid)
    return set(p.get("hidden_games") or []) if p else set()


def set_hidden_games(pid, ids) -> str:
    p = get(pid)
    if p is None:
        return "unknown profile"
    p["hidden_games"] = sorted({str(x)[:60] for x in (ids or []) if str(x).strip()})[:200]
    _save()
    return ""


def rename_game_ids(changes: dict) -> None:
    """A game's id changed (it was renamed): move it in every profile's hidden list."""
    if not changes:
        return
    for p in _load()["profiles"]:
        h = p.get("hidden_games") or []
        if any(x in changes for x in h):
            p["hidden_games"] = sorted({changes.get(x, x) for x in h})
    _save()


def use(pid, pin=None, tok=None) -> tuple[dict | None, str]:
    """(profile, "") when the phone may use it, else (None, why): "unknown" | "pin" | "locked"."""
    p = get(pid)
    if p is None:
        return None, "unknown"
    if isinstance(tok, str) and hmac.compare_digest(tok, token(p)):
        return p, ""
    if not p.get("pin"):
        return p, ""
    f = _fails.setdefault(p["id"], [0, 0.0, 0])   # [wrong tries, locked until, lock-outs so far]
    if time.monotonic() < f[1]:
        return None, "locked"
    if not valid_pin(pin):
        return None, "pin"
    if hmac.compare_digest(_hash_pin(pin, p["pin"]["salt"]), p["pin"]["hash"]):
        f[0] = f[2] = 0
        return p, ""
    f[0] += 1
    if f[0] >= PIN_TRIES:                             # each lock-out lasts twice as long as the last (up to a day)
        f[2] += 1
        f[0], f[1] = 0, time.monotonic() + min(PIN_LOCK * 2 ** (f[2] - 1), 86400.0)
        return None, "locked"
    return None, "pin"


def _clean_name(name) -> str:
    name = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()[:24]
    return name


def save_profile(fields: dict, pid=None) -> tuple[dict | None, str]:
    """Create (pid None) or edit a profile. fields: name, color, admin, pin ("1234" = set, "" = remove, absent =
    keep). Returns (profile, "") or (None, why)."""
    d = _load()
    name = _clean_name(fields.get("name"))
    if pid is None:
        if len(d["profiles"]) >= MAX_PROFILES:
            return None, f"at most {MAX_PROFILES} profiles"
        if not name:
            return None, "a name is needed"
        p = _new(name, COLORS[len(d["profiles"]) % len(COLORS)], False)
        d["profiles"].append(p)
    else:
        p = get(pid)
        if p is None:
            return None, "unknown profile"
    if pid is not None and "admin" in fields and not fields["admin"] and p.get("admin") \
            and sum(1 for q in d["profiles"] if q.get("admin")) <= 1:
        return None, "the last admin profile must stay admin"
    if "pin" in fields and fields["pin"] != "" and not valid_pin(fields["pin"]):
        if pid is None:
            d["profiles"].remove(p)
        return None, "a PIN is 4 digits"
    if name:
        p["name"] = name
    if fields.get("color") in COLORS:
        p["color"] = fields["color"]
    if "admin" in fields:
        p["admin"] = bool(fields["admin"])
    if "pin" in fields:
        pin = fields["pin"]
        if pin == "":
            if p.get("pin"):
                p["pin"] = None
                p["pv"] = p.get("pv", 1) + 1
        elif valid_pin(pin):
            salt = secrets.token_hex(16)
            p["pin"] = {"salt": salt, "hash": _hash_pin(pin, salt)}
            p["pv"] = p.get("pv", 1) + 1
        else:
            return None, "a PIN is 4 digits"
    _save()
    return p, ""


def delete(pid) -> str:
    """"" when deleted, else why not. Its folder (Continue Watching, favourites) goes too."""
    d = _load()
    p = get(pid)
    if p is None:
        return "unknown profile"
    if p.get("admin") and sum(1 for q in d["profiles"] if q.get("admin")) <= 1:
        return "the last admin profile can't be deleted"
    d["profiles"].remove(p)
    _save()
    shutil.rmtree(dir_of(p["id"]), ignore_errors=True)
    return ""


def save_settings(pid, settings) -> None:
    p = get(pid)
    if p is None or not isinstance(settings, dict):
        return
    clean = {k: str(v)[:400] for k, v in settings.items() if k in SETTING_KEYS and v is not None}
    if clean != p.get("settings") or not p.get("synced"):
        p["settings"] = clean
        p["synced"] = True              # from now on an empty dict means "defaults", not "never saved"
        _save()
