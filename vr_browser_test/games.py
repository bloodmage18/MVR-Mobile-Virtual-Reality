"""Games planet (GM1): games the phone runs itself (Godot web exports and other WebGL pages).

The list: the school game build (phone_host/game_build, made by phone_host/build_game.bat) when it exists, plus
vr_browser_test/games.json (git-ignored, your own list):

    {"games": [{"name": "My game", "dir": "D:/Builds/my_game_web"},
               {"name": "Other", "dir": "D:/Builds/other", "cover": "D:/Art/other_cover.png"}]}

"dir" is a folder with an index.html (Godot: Project > Export > Web). The cover is "cover" if given, else
cover.png / cover.jpg / index.png (Godot's splash) / index.icon.png in that folder. Godot builds must be exported
WITHOUT threads (Export > Web > Thread Support off) so they run inside the VR page.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
CONFIG = HERE / "games.json"
HMD_WEB_JS = REPO / "phone_host" / "game_web" / "hmd_web.js"    # always the newest phone bridge script
BUILTIN = [{"name": "The School", "dir": str(REPO / "phone_host" / "game_build")}]
COVERS = ("cover.png", "cover.jpg", "cover.jpeg", "cover.webp", "index.png", "index.icon.png")


def _gid(name: str, d: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "game"
    return f"{slug}-{hashlib.sha1(d.lower().encode()).hexdigest()[:6]}"


def entries() -> list[dict]:
    lst = list(BUILTIN)
    try:
        d = json.loads(CONFIG.read_text(encoding="utf-8"))
        lst += [g for g in d.get("games") or [] if isinstance(g, dict) and g.get("dir")]
    except (OSError, ValueError):
        pass
    out, seen = [], set()
    for g in lst:
        folder = Path(str(g["dir"])).expanduser()
        if not (folder / "index.html").is_file():
            continue
        name = str(g.get("name") or folder.name)[:60]
        gid = _gid(name, str(folder))
        if gid in seen:
            continue
        seen.add(gid)
        out.append({"id": gid, "name": name, "kind": "phone", "dir": folder, "cover": g.get("cover")})
    return out


def get(gid: str) -> dict | None:
    return next((g for g in entries() if g["id"] == gid), None)


def listing() -> list[dict]:
    return [{"id": g["id"], "name": g["name"], "kind": g["kind"], "cover": cover(g) is not None} for g in entries()]


def cover(g: dict) -> Path | None:
    if g.get("cover") and Path(g["cover"]).is_file():
        return Path(g["cover"])
    return next((g["dir"] / c for c in COVERS if (g["dir"] / c).is_file()), None)


def file_of(g: dict, rel: str) -> Path | None:
    """A file of the game's folder (never outside it). hmd_web.js always comes from phone_host/game_web."""
    rel = (rel or "index.html").replace("\\", "/").lstrip("/") or "index.html"
    if rel == "hmd_web.js" and HMD_WEB_JS.is_file():
        return HMD_WEB_JS
    root = g["dir"].resolve()
    p = (root / rel).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        return None
    return p if p.is_file() else None
