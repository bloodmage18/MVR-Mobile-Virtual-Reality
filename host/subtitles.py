"""Subtitles (T3): find them for a video and turn them into one simple cue list for the phone.

Sources:
  - files next to a gallery video: Movie.srt, Movie.en.srt, Movie.English.forced.vtt, Movie.ass ...
  - text tracks inside the file (MKV / MP4: SubRip, ASS/SSA, WebVTT, mov_text). Picture subtitles (PGS, VobSub)
    cannot be shown as text and are left out.
  - YouTube: the video's own subtitles, and the automatic captions in the video's language (+ English).

The phone gets [[start, end, "text"], ...] (seconds; lines joined with "\n"), loaded once per track. Results of
the slow kinds (inside the file, YouTube) are kept in cache/subs (git-ignored with the rest of cache/).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / "data" / "cache" / "subs"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SIDE_EXTS = (".srt", ".vtt", ".ass", ".ssa")
TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")
MAX_TRACKS = 16
LANGS = {"en": "English", "eng": "English", "fr": "French", "fre": "French", "fra": "French", "es": "Spanish",
         "spa": "Spanish", "de": "German", "ger": "German", "deu": "German", "it": "Italian", "ita": "Italian",
         "pt": "Portuguese", "por": "Portuguese", "ja": "Japanese", "jpn": "Japanese", "ko": "Korean",
         "kor": "Korean", "zh": "Chinese", "chi": "Chinese", "zho": "Chinese", "ru": "Russian", "rus": "Russian",
         "ar": "Arabic", "ara": "Arabic", "hi": "Hindi", "hin": "Hindi", "nl": "Dutch", "dut": "Dutch",
         "pl": "Polish", "pol": "Polish", "tr": "Turkish", "tur": "Turkish", "sv": "Swedish", "swe": "Swedish",
         "id": "Indonesian", "ind": "Indonesian", "vi": "Vietnamese", "vie": "Vietnamese", "th": "Thai",
         "tha": "Thai", "ak": "Akan", "aka": "Akan", "tw": "Twi", "twi": "Twi"}


def lang_name(code: str | None) -> str:
    c = (code or "").lower()
    return LANGS.get(c) or LANGS.get(c.split("-")[0]) or (code or "")


# ── finding tracks ───────────────────────────────────────────────────────────
def for_file(path: Path, info: dict) -> list[dict]:
    """Tracks for a gallery video: files next to it first, then the ones inside it."""
    out: list[dict] = []
    stem = path.stem.lower()
    try:
        side = sorted(p for p in path.parent.iterdir()
                      if p.is_file() and p.suffix.lower() in SIDE_EXTS and p.stem.lower().startswith(stem))
    except OSError:
        side = []
    for p in side:
        rest = p.stem[len(path.stem):].strip(" ._-")             # "en", "English.forced", "" ...
        parts = [x for x in re.split(r"[ ._-]+", rest) if x]
        forced = any(x.lower() in ("forced", "foreign") for x in parts)
        sdh = any(x.lower() in ("sdh", "cc", "hi") for x in parts)
        words = [x for x in parts if x.lower() not in ("forced", "foreign", "sdh", "cc", "hi")]
        names = {v.lower(): k for k, v in LANGS.items() if len(k) == 2}      # "French" -> "fr"
        lang = next((x for x in words if x.lower() in LANGS), "") or \
            next((names[x.lower()] for x in words if x.lower() in names), "")
        label = lang_name(lang) if lang else (" ".join(words) or "Subtitles")
        label += " (forced)" if forced else ""
        label += " (SDH)" if sdh else ""
        out.append({"kind": "side", "path": str(p), "label": label, "lang": lang.lower()[:3], "forced": forced})
    for s in info.get("subs") or []:
        if s.get("codec") not in TEXT_CODECS:
            continue
        label = s.get("title") or lang_name(s.get("lang")) or f"Track {len(out) + 1}"
        if s.get("lang") and s.get("title") and lang_name(s["lang"]).lower() not in label.lower():
            label = f"{lang_name(s['lang'])}: {label}"
        out.append({"kind": "inside", "path": str(path), "index": s["index"], "label": label,
                    "lang": (s.get("lang") or "").lower()[:3], "forced": bool(s.get("forced")),
                    "default": bool(s.get("default"))})
    return out[:MAX_TRACKS]


def for_youtube(info: dict) -> list[dict]:
    """The video's own subtitles (all languages), then the automatic captions in its language (and English)."""
    out: list[dict] = []

    def best(fmts: list[dict]) -> dict | None:
        by = {str(f.get("ext")): f for f in fmts or [] if f.get("url")}
        return by.get("json3") or by.get("vtt") or by.get("srv1")

    for lang, fmts in (info.get("subtitles") or {}).items():
        if lang == "live_chat":
            continue
        f = best(fmts)
        if f:
            out.append({"kind": "url", "url": f["url"], "ext": f["ext"], "label": (fmts[0].get("name") or lang_name(lang) or lang),
                        "lang": lang.lower(), "auto": False})
    auto = info.get("automatic_captions") or {}
    main = str(info.get("language") or "").lower()
    picks = [k for k in auto if k.endswith("-orig")] or [k for k in auto if main and k.lower() == main]
    if "en" in auto and "en" not in picks and not any(t["lang"].startswith("en") for t in out):
        picks.append("en")
    for lang in picks[:2]:
        f = best(auto[lang])
        if f:
            base = lang.replace("-orig", "")
            out.append({"kind": "url", "url": f["url"], "ext": f["ext"], "label": f"{lang_name(base) or base} (auto)",
                        "lang": base.lower(), "auto": True})
    return out[:MAX_TRACKS]


# ── loading a track -> cues ─────────────────────────────────────────────────
TAG = re.compile(r"<[^>]{1,80}>|\{\\[^}]*\}")
TIME = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")


def _secs(m: re.Match) -> float:
    h, mi, s, frac = m.group(1), m.group(2), m.group(3), m.group(4)
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(frac.ljust(3, "0")[:3]) / 1000


def _clean(text: str) -> str:
    t = TAG.sub("", text.replace("\\N", "\n").replace("\\n", "\n").replace("&nbsp;", " "))
    t = t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")
    lines = [ln.strip() for ln in t.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def parse_srt_vtt(text: str) -> list[list]:
    """SubRip and WebVTT: blocks with a "start --> end" line, then the text."""
    cues = []
    for block in re.split(r"\r?\n\s*\r?\n", text.replace("﻿", "")):
        lines = block.strip().splitlines()
        for i, ln in enumerate(lines):
            if "-->" in ln:
                a, b = ln.split("-->", 1)
                ma, mb = TIME.search(a), TIME.search(b)
                if ma and mb:
                    body = _clean("\n".join(lines[i + 1:]))
                    if body:
                        cues.append([round(_secs(ma), 3), round(_secs(mb), 3), body])
                break
    return cues


def parse_json3(data: dict) -> list[list]:
    """YouTube's json3: events with tStartMs / dDurationMs and text pieces (automatic captions arrive word by
    word; pieces of one event are joined)."""
    cues = []
    for ev in data.get("events") or []:
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        body = _clean("".join(s.get("utf8", "") for s in segs))
        if not body:
            continue
        s = ev["tStartMs"] / 1000
        cues.append([round(s, 3), round(s + (ev.get("dDurationMs") or 2000) / 1000, 3), body])
    # automatic captions: each line stays until the next one starts (no two rolling lines on top of each other)
    for i in range(len(cues) - 1):
        if cues[i][1] > cues[i + 1][0] and cues[i + 1][0] > cues[i][0]:
            cues[i][1] = cues[i + 1][0]
    return cues


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp1252", "replace")


def _cache_file(track: dict) -> Path:
    if track["kind"] == "url":
        ident = re.sub(r"[&?](expire|signature|sig|sparams|ei|key)=[^&]*", "", track["url"])
    else:
        p = Path(track["path"])
        try:
            st = p.stat()
            ident = f"{p}|{st.st_size}|{int(st.st_mtime)}|{track.get('index')}"
        except OSError:
            ident = f"{p}|{track.get('index')}"
    return CACHE / (hashlib.sha1(ident.encode("utf-8", "replace")).hexdigest()[:20] + ".json")


def load(track: dict, ffmpeg: str | None) -> list[list]:
    """-> cues, sorted by start. Raises ValueError when the track cannot be read."""
    cf = _cache_file(track)
    if track["kind"] != "side":
        try:
            return json.loads(cf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if track["kind"] == "side" and Path(track["path"]).suffix.lower() in (".srt", ".vtt"):
        raw = Path(track["path"]).read_bytes()[:20_000_000]
        cues = parse_srt_vtt(_decode(raw))
    elif track["kind"] == "url":
        req = urllib.request.Request(track["url"], headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read(20_000_000)
        cues = parse_json3(json.loads(raw)) if track["ext"] == "json3" else parse_srt_vtt(_decode(raw))
    else:                                                   # .ass / .ssa next to it, or a track inside the file
        if not ffmpeg:
            raise ValueError("ffmpeg is needed for this subtitle")
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", track["path"]]
        if track["kind"] == "inside":
            cmd += ["-map", f"0:{int(track['index'])}"]
        r = subprocess.run(cmd + ["-vn", "-an", "-c:s", "srt", "-f", "srt", "pipe:1"], capture_output=True,
                           timeout=180, creationflags=NO_WINDOW)
        cues = parse_srt_vtt(_decode(r.stdout))
        if not cues and r.returncode != 0:
            raise ValueError((r.stderr.decode("utf-8", "replace").strip().splitlines() or ["ffmpeg failed"])[-1][:160])
    cues.sort(key=lambda c: c[0])
    if track["kind"] != "side" and cues:
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            cf.write_text(json.dumps(cues, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return cues


def public(tracks: list[dict]) -> list[dict]:
    """What the phone sees of the tracks (no paths or addresses)."""
    return [{"label": t["label"], "lang": t.get("lang", ""), "auto": bool(t.get("auto")),
             "forced": bool(t.get("forced")), "default": bool(t.get("default"))} for t in tracks]
