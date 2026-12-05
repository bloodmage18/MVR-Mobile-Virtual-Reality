"""Gallery (Home: Gallery planet): the laptop's picture and video folders, browsed from the headset.

Folders: data/gallery.json  {"folders": ["D:/Photos", "E:/Videos"]}  (git-ignored: your own paths);
without it, the Windows Pictures and Videos folders. The phone only ever sees names and paths *inside* these
folders (r = folder number, p = path inside it); anything outside is refused.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE.parent / "data" / "gallery.json"
THUMBS = HERE.parent / "data" / "cache" / "thumbs"
THUMB_PX = 384
IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
VIDEOS = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".ts", ".m2ts", ".mts", ".wmv", ".flv", ".mpg", ".mpeg",
          ".3gp", ".ogv", ".vob"}
PLAIN_IMAGES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}   # the phone shows these as they are
MAX_VIEW_PX = 4096                                          # bigger photos are scaled down for the phone
MAX_ITEMS = 5000
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# never shown when browsing the drives (Windows' own folders, program files, settings)
# never shown (Windows' own folders, program files); hidden folders ARE shown (faded on the phone)
SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "recovery", "perflogs",
             "system volume information", "msocache", "config.msi", "onedrivetemp", "$recycle.bin", "$windows.~ws",
             "$windows.~bt", "$sysreset", "documents and settings"}


def set_config(path: Path) -> None:
    """Switch to another profile's favourites (profiles.py)."""
    global CONFIG
    CONFIG = path


def favourites() -> list[Path]:
    """The gallery's main list: gallery.json "folders", else the Windows Pictures / Videos folders."""
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        if isinstance(cfg.get("folders"), list):
            return [Path(os.path.expandvars(os.path.expanduser(str(f)))) for f in cfg["folders"]]
    except (OSError, ValueError, AttributeError):
        pass
    home = Path.home()
    return [home / "Pictures", home / "Videos", home / "OneDrive" / "Pictures"]


def _places() -> list[Path]:
    """This PC: the usual folders, then every drive."""
    home = Path.home()
    out = [home / "Desktop", home / "Downloads", home / "Documents", home / "Pictures", home / "Videos",
           home / "OneDrive"]
    if os.name == "nt":
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        out += [Path(f"{chr(65 + i)}:/") for i in range(26) if mask >> i & 1]
    return out


def roots() -> list[tuple[str, Path, str]]:
    """[(name, folder, "fav" | "pc")] that exist. The phone refers to a folder by its number here."""
    out, seen = [], set()
    for group, folders in (("fav", favourites()), ("pc", _places())):
        for f in folders:
            try:
                f = f.resolve()
                if not f.is_dir():
                    continue
            except OSError:
                continue
            if (group, f) in seen:
                continue
            seen.add((group, f))
            out.append((f.name or str(f).rstrip("\\/"), f, group))
    return out


def _save_favourites(folders: list[Path]) -> None:
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
    except (OSError, ValueError):
        cfg = {}
    cfg["folders"] = [f.as_posix() for f in folders]
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def pin(r, p) -> str:
    """X on a folder: add it to the gallery's main list (or remove it when it is one of them)."""
    path = resolve(r, p)
    if path is None or not path.is_dir():
        return "not a folder"
    favs = [f.resolve() for f in favourites() if f.exists()]
    if path in favs:
        favs.remove(path)
        _save_favourites(favs)
        return "removed"
    favs.append(path)
    _save_favourites(favs)
    return "pinned"


def resolve(r, p) -> Path | None:
    """The file / folder for (folder number, path inside it); None if it is outside the gallery folders."""
    try:
        base = roots()[int(r)][1]
    except (ValueError, TypeError, IndexError):
        return None
    try:
        path = (base / str(p or "")).resolve()
    except OSError:
        return None
    if path != base and base not in path.parents:
        return None
    return path if path.exists() else None


def kind(path: Path) -> str | None:
    ext = path.suffix.lower()
    return "img" if ext in IMAGES else "vid" if ext in VIDEOS else None


def listing(r, p) -> dict:
    """{"title", "items": [{"n": name, "t": "root"|"dir"|"img"|"vid", "r", "p"}]}: folders first (by name),
    then pictures and videos (newest first)."""
    if r is None or str(r) in ("", "-1"):
        return {"title": "Gallery", "items": [{"n": name, "t": "root", "r": i, "p": "", "fav": True}
                                              for i, (name, _, g) in enumerate(roots()) if g == "fav"]
                + [{"n": "This PC", "t": "pc", "r": "pc", "p": ""}]}
    if str(r) == "pc":
        return {"title": "This PC", "items": [{"n": name, "t": "root", "r": i, "p": ""}
                                              for i, (name, _, g) in enumerate(roots()) if g == "pc"]}
    folder = resolve(r, p)
    if folder is None or not folder.is_dir():
        return {"title": "Gallery", "items": [], "error": "folder not found"}
    base = roots()[int(r)][1]
    dirs, files, hidden_dirs = [], [], set()
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.lower() in ("desktop.ini", "thumbs.db") or e.name.lower() in SKIP_DIRS:
                    continue
                try:
                    if e.is_dir():
                        attrs = getattr(e.stat(), "st_file_attributes", 0)
                        if attrs & 0x400 and attrs & 0x4:      # system junctions ("My Music" links in Documents)
                            continue
                        if attrs & 0x2 or e.name.startswith("."):
                            hidden_dirs.add(e.name)
                        dirs.append(e.name)
                    elif kind(Path(e.name)):
                        files.append((e.stat().st_mtime, e.name))
                except OSError:
                    continue
                if len(dirs) + len(files) >= MAX_ITEMS:
                    break
    except OSError:
        return {"title": folder.name, "items": [], "error": "cannot open the folder"}
    rel = folder.relative_to(base).as_posix()
    rel = "" if rel == "." else rel
    join = (lambda n: f"{rel}/{n}") if rel else (lambda n: n)
    items = [{"n": d, "t": "dir", "r": int(r), "p": join(d), **({"hid": True} if d in hidden_dirs else {})}
             for d in sorted(dirs, key=str.lower)]
    items += [{"n": n, "t": kind(Path(n)), "r": int(r), "p": join(n)} for _, n in sorted(files, reverse=True)]
    title = roots()[int(r)][0] + (" / " + rel if rel else "")
    return {"title": title, "items": items}


def _cache_name(path: Path, tag: str) -> Path:
    st = path.stat()
    h = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}|{tag}".encode()).hexdigest()[:24]
    return THUMBS / f"{h}.jpg"


def thumb(path: Path, ffmpeg: str | None) -> Path | None:
    """A small JPEG preview (cached): Pillow for pictures, one ffmpeg frame for videos."""
    try:
        out = _cache_name(path, f"t{THUMB_PX}")
    except OSError:
        return None
    if out.is_file():
        return out
    THUMBS.mkdir(parents=True, exist_ok=True)
    k = kind(path)
    try:
        if k == "img":
            from PIL import Image, ImageOps
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((THUMB_PX, THUMB_PX))
                im.convert("RGB").save(out, "JPEG", quality=80)
            return out
        if k == "vid" and ffmpeg:
            for at in ("3", "0"):                   # 3 s in (past a black start); very short clips: the first frame
                r = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", at, "-i", str(path),
                                    "-frames:v", "1", "-vf", f"scale={THUMB_PX}:-2", "-q:v", "4", str(out)],
                                   capture_output=True, timeout=30, creationflags=NO_WINDOW)
                if r.returncode == 0 and out.is_file() and out.stat().st_size:
                    return out
    except Exception:
        pass
    return None


def view_image(path: Path) -> Path | None:
    """The picture to show on the big screen: the file itself, or (huge, or a type the phone can't show)
    a JPEG at most MAX_VIEW_PX on its long side (cached)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            w, h = im.size
        if path.suffix.lower() in PLAIN_IMAGES and max(w, h) <= MAX_VIEW_PX:
            return path
        out = _cache_name(path, f"v{MAX_VIEW_PX}")
        if out.is_file():
            return out
        THUMBS.mkdir(parents=True, exist_ok=True)
        from PIL import ImageOps
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((MAX_VIEW_PX, MAX_VIEW_PX))
            im.convert("RGB").save(out, "JPEG", quality=88)
        return out
    except Exception:
        return path if path.suffix.lower() in PLAIN_IMAGES else None


def video_size(path: Path, ffprobe: str | None) -> tuple[int, int]:
    if not ffprobe:
        return 0, 0
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                            "-of", "json", str(path)], capture_output=True, text=True, timeout=20,
                           creationflags=NO_WINDOW)
        s = (json.loads(r.stdout).get("streams") or [{}])[0]
        return int(s.get("width") or 0), int(s.get("height") or 0)
    except Exception:
        return 0, 0


def probe(path: Path, ffprobe: str | None) -> dict:
    """What is inside a video file: {"v": codec, "pix", "profile", "level", "w", "h", "a": codec or None, "dur"}."""
    out = {"v": None, "pix": "", "profile": "", "level": 0, "w": 0, "h": 0, "a": None, "dur": 0.0}
    if not ffprobe:
        return out
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                            "stream=index,codec_type,codec_name,pix_fmt,profile,level,width,height,disposition:"
                            "stream_tags=language,title:format=duration", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        d = json.loads(r.stdout or "{}")
    except Exception:
        return out
    vids = [s for s in d.get("streams") or [] if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")]
    auds = [s for s in d.get("streams") or [] if s.get("codec_type") == "audio"]
    if vids:
        v = vids[0]
        out.update(v=v.get("codec_name"), pix=v.get("pix_fmt") or "", profile=v.get("profile") or "",
                   level=int(v.get("level") or 0), w=int(v.get("width") or 0), h=int(v.get("height") or 0))
    if auds:
        a = next((s for s in auds if (s.get("disposition") or {}).get("default")), auds[0])
        out["a"] = a.get("codec_name")
        out["a_index"] = a.get("index")
    out["subs"] = [{"index": s.get("index"), "codec": s.get("codec_name"), "lang": (s.get("tags") or {}).get("language", ""),
                    "title": (s.get("tags") or {}).get("title", ""),
                    "default": bool((s.get("disposition") or {}).get("default")),
                    "forced": bool((s.get("disposition") or {}).get("forced"))}
                   for s in d.get("streams") or [] if s.get("codec_type") == "subtitle"]
    try:
        out["dur"] = float((d.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        pass
    return out


def plan(path: Path, info: dict) -> str:
    """How the phone gets this file: "direct" (it plays the file as it is), "copy" (H.264 picture repacked as MP4,
    sound to AAC: light) or "convert" (the picture is converted to H.264 by the laptop's GPU)."""
    ext = path.suffix.lower()
    v, a, pix = info.get("v"), info.get("a"), info.get("pix") or ""
    eight_bit = pix in ("yuv420p", "yuvj420p", "")
    if ext in (".mp4", ".m4v", ".mov") and v == "h264" and eight_bit and a in (None, "aac", "mp3"):
        return "direct"
    if ext == ".webm" and v in ("vp8", "vp9", "av1") and a in (None, "opus", "vorbis"):
        return "direct"
    if v == "h264" and eight_bit:
        return "copy"
    return "convert"


def avc_codec(info: dict) -> str:
    """The avc1.PPCCLL string of an H.264 stream (for the phone's MediaSource)."""
    prof = {"baseline": 0x42, "constrained baseline": 0x42, "main": 0x4D, "high": 0x64}.get(
        str(info.get("profile") or "").lower(), 0x64)
    lvl = int(info.get("level") or 40) or 40
    return f"avc1.{prof:02X}00{min(lvl, 0x33):02X}"


def tx_command(ffmpeg: str, path: Path, how: str, start: float, info: dict, encoder: str = "qsv") -> list[str]:
    """Fragmented MP4 from `start` on (timestamps kept, so the phone puts it at the right place in the timeline)."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]
    if start > 0.5:
        cmd += ["-ss", f"{start:.3f}"]
    if how != "copy" and encoder == "qsv_hw":
        # decode on the Intel GPU too: ~6x less CPU than CPU decode + scale (2026-11-21, 1080p HEVC)
        cmd += ["-hwaccel", "qsv", "-hwaccel_output_format", "qsv"]
    # Pace it: 20 s of video at once, then 2x playback speed. Unpaced, ffmpeg runs flat out whenever the phone
    # keeps reading (seen 2026-11-22: ~15% of the laptop for 10 min on a 480p "copy" file); paced it can't.
    cmd += ["-readrate", "2", "-readrate_initial_burst", "20"]
    cmd += ["-copyts", "-i", str(path), "-map", "0:v:0"]
    if info.get("a"):
        cmd += ["-map", f"0:{info['a_index']}" if info.get("a_index") is not None else "0:a:0"]
    if how == "copy":
        cmd += ["-c:v", "copy"]
    elif encoder == "qsv_hw":
        cmd += ["-vf", r"vpp_qsv=w=min(1920\,iw):format=nv12", "-c:v", "h264_qsv", "-preset", "veryfast",
                "-profile:v", "high", "-level", "41", "-b:v", "8M", "-maxrate", "10M", "-g", "48", "-bf", "0"]
    elif encoder == "qsv":
        cmd += ["-vf", "scale='min(1920,iw)':-2,format=nv12", "-c:v", "h264_qsv", "-preset", "veryfast",
                "-profile:v", "high", "-level", "41", "-b:v", "8M", "-maxrate", "10M", "-g", "48", "-bf", "0"]
    elif encoder in ("nvenc", "amf"):                    # other GPUs (encoders.py); CPU decode + scale
        # (no Media Foundation here: its H.264 comes out unreadable in fragmented MP4)
        import sys
        sys.path.append(str(Path(__file__).resolve().parent.parent / "common"))   # (server.py adds it too)
        import encoders
        cmd += ["-vf", "scale='min(1920,iw)':-2,format=nv12",
                *encoders.args(encoder, 48, "8M", profile="high", latency=False)]
    else:
        cmd += ["-vf", "scale='min(1920,iw)':-2,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                "-profile:v", "high", "-level", "41", "-crf", "21", "-g", "48", "-bf", "0"]
    if info.get("a"):
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    return cmd + ["-sn", "-dn", "-avoid_negative_ts", "disabled", "-f", "mp4",
                  # frag_discont: the fragments keep the file's real times (else the muxer restarts them at 0)
                  "-movflags", "frag_keyframe+empty_moov+default_base_moof+frag_discont", "-frag_duration", "2000000",
                  "pipe:1"]
