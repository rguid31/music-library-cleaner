#!/usr/bin/env python3
"""
music_cleanup_youtube.py

Goal:
- Do NOT modify Apple's managed library in place.
- COPY MP3s into a clean library structure under a destination folder.
- Fix/normalize tags from existing ID3 + folder/filename inference.
- Optional: enrich metadata + embed artwork via YouTube search using yt-dlp.

How YouTube enrichment works:
- Builds a search query from (existing tags OR folder/filename)
- Runs: yt-dlp -J "ytsearch5:<query>"
- Chooses the best candidate by duration similarity (within tolerance)
- Pulls: title/uploader/upload_date/thumbnail/webpage_url
- Embeds thumbnail as cover art and stores URL in COMM.

Default: dry-run (no writes) unless --apply
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import requests
from mutagen.id3 import (
    ID3, ID3NoHeaderError,
    TPE1, TPE2, TALB, TIT2, TRCK, TPOS, TDRC, TCON,
    APIC, COMM
)
from mutagen.mp3 import MP3

def strip_watermarks(s: str) -> str:
    if not s:
        return s
    s = re.sub(r"www\.audiocastle\.net", "", s, flags=re.IGNORECASE)
    return s.strip()

AUDIO_EXTS = {".mp3"}

SAFE_CHARS_RE = re.compile(r"[^\w\s\-\.\(\)\[\]&',]+", re.UNICODE)
LEADING_TRACK_RE = re.compile(r"^\s*(\d{1,3})\s*[-._ ]\s*(.+?)\s*$")
FEAT_RE = re.compile(r"\b(feat\.?|featuring|ft\.?)\b", re.IGNORECASE)

# Bracketed junk to remove from titles (case-insensitive)
JUNK_TOKENS = [
    "official video",
    "official music video",
    "music video",
    "official audio",
    "audio",
    "lyrics",
    "lyric video",
    "hd",
    "4k",
    "visualizer",
    "video",
    "mv",
]

BRACKET_RE = re.compile(r"(\[[^\]]*\]|\([^\)]*\))")

def normalize_feat_text(s: str) -> str:
    if not s:
        return s
    # Normalize any variant to "feat."
    s = FEAT_RE.sub("feat.", s)

    # Normalize spacing around "feat."
    s = re.sub(r"\s*feat\.\s*", " feat. ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def strip_title_junk(title: str) -> str:
    if not title:
        return title

    def keep_or_drop(bracketed: str) -> str:
        inner = bracketed[1:-1].strip().lower()
        inner_norm = re.sub(r"[\s\-_:]+", " ", inner).strip()

        # Drop if it matches or contains common junk tokens
        for tok in JUNK_TOKENS:
            if inner_norm == tok or tok in inner_norm:
                return ""
        return bracketed

    # Remove junk brackets repeatedly, then clean up leftovers
    title2 = BRACKET_RE.sub(lambda m: keep_or_drop(m.group(1)), title)

    # Remove empty leftover brackets and normalize whitespace
    title2 = re.sub(r"\(\s*\)", "", title2)
    title2 = re.sub(r"\[\s*\]", "", title2)
    title2 = re.sub(r"\s+", " ", title2).strip()

    # Remove trailing separators left behind
    title2 = re.sub(r"[-–—]\s*$", "", title2).strip()
    return title2

def split_mashup_artist_into_title(t: "Tags") -> None:
    """
    If artist field looks like a mashup credit (e.g. 'Ed Sheeran vs. Disturbed (Mashup)'),
    set artist/album_artist to the first artist and push the mashup credit into title suffix.
    """
    if not t or not t.artist or not t.title:
        return

    a = t.artist.strip()

    # Only trigger when it really looks like a mashup credit
    looks_mashup = (
        re.search(r"\bmashup\b", a, re.IGNORECASE)
        or re.search(r"\bvs\.?\b", a, re.IGNORECASE)
    )
    if not looks_mashup:
        return

    # Remove "(Mashup)" from the artist string for the suffix
    mashup_credit = re.sub(r"\s*\(\s*mashup\s*\)\s*", "", a, flags=re.IGNORECASE).strip()

    # Pick a primary artist (before " vs " / " vs. ")
    primary = re.split(r"\s+\bvs\.?\b\s+", mashup_credit, maxsplit=1, flags=re.IGNORECASE)[0].strip()
    if not primary:
        return

    # Append suffix if not already present
    suffix = f" (Mashup: {mashup_credit})"
    if suffix.lower() not in t.title.lower():
        t.title = (t.title + suffix).strip()

    t.artist = primary
    t.album_artist = primary

def sanitize_filename(s: str) -> str:
    s = s.strip()

    # Preserve intent of common slash patterns like 20/20 -> 20-20
    s = s.replace("/", "-")

    # Remove other unsafe characters (but keep - . ( ) [ ] & ' , and spaces)
    s = SAFE_CHARS_RE.sub("", s)

    # Collapse whitespace
    s = re.sub(r"\s+", " ", s)
    return s

def best_text(x: Any) -> Optional[str]:
    if x is None:
        return None
    if isinstance(x, (list, tuple)):
        x = x[0] if x else None
    if x is None:
        return None
    s = str(x).strip()
    return s if s else None

def parse_slash_pair(value: str) -> Tuple[Optional[int], Optional[int]]:
    if not value:
        return (None, None)
    m = re.match(r"^\s*(\d+)\s*(?:/\s*(\d+)\s*)?$", str(value))
    if not m:
        return (None, None)
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else None
    return a, b

@dataclass
class Tags:
    artist: Optional[str] = None
    album_artist: Optional[str] = None
    album: Optional[str] = None
    title: Optional[str] = None
    track: Optional[int] = None
    track_total: Optional[int] = None
    disc: Optional[int] = None
    disc_total: Optional[int] = None
    year: Optional[int] = None
    genre: Optional[str] = None

def read_id3(path: Path) -> Tuple[ID3, Tags]:
    try:
        id3 = ID3(str(path))
    except ID3NoHeaderError:
        id3 = ID3()

    t = Tags(
        artist=best_text(id3.get("TPE1")),
        album_artist=best_text(id3.get("TPE2")),
        album=best_text(id3.get("TALB")),
        title=best_text(id3.get("TIT2")),
        genre=best_text(id3.get("TCON")),
    )
    tr = best_text(id3.get("TRCK"))
    ds = best_text(id3.get("TPOS"))
    t.track, t.track_total = parse_slash_pair(tr or "")
    t.disc, t.disc_total = parse_slash_pair(ds or "")

    yr = best_text(id3.get("TDRC")) or best_text(id3.get("TYER"))
    if yr:
        m = re.search(r"\b(\d{4})\b", yr)
        t.year = int(m.group(1)) if m else None

    return id3, t

def infer_from_path(path: Path) -> Tags:
    """
    Uses: .../<Artist>/<Album>/<file>.mp3
    """
    inferred = Tags()
    album_folder = path.parent.name.strip()
    artist_folder = path.parent.parent.name.strip() if path.parent.parent else None

    inferred.album = album_folder if album_folder else None
    inferred.artist = artist_folder if artist_folder else None
    inferred.album_artist = inferred.artist

    # Title/track from filename
    stem = path.stem.strip()
    m = LEADING_TRACK_RE.match(stem)
    if m:
        inferred.track = int(m.group(1))
        inferred.title = m.group(2).strip()
    else:
        inferred.title = stem

    return inferred

def merge_tags(existing: Tags, inferred: Tags) -> Tags:
    """
    Keep existing if present; fill blanks from inferred.
    Also normalize Unknown Album -> Singles.
    """
    out = Tags(**asdict(existing))

    for field in asdict(out).keys():
        ex = getattr(out, field)
        inf = getattr(inferred, field)
        if ex is None and inf is not None:
            setattr(out, field, inf)

    if out.album_artist is None and out.artist is not None:
        out.album_artist = out.artist

    if out.album and out.album.lower() in {"unknown album", "unknown"}:
        out.album = "Singles"

    return out

def write_id3(path: Path, t: Tags, youtube_url: Optional[str] = None, cover_bytes: Optional[bytes] = None, cover_mime: Optional[str] = None) -> None:
    try:
        id3 = ID3(str(path))
    except ID3NoHeaderError:
        id3 = ID3()

    # Clear only the fields we manage
    for k in ["TPE1", "TPE2", "TALB", "TIT2", "TRCK", "TPOS", "TDRC", "TYER", "TCON", "COMM"]:
        id3.delall(k)

    if t.artist: id3.add(TPE1(encoding=3, text=[t.artist]))
    if t.album_artist: id3.add(TPE2(encoding=3, text=[t.album_artist]))
    if t.album: id3.add(TALB(encoding=3, text=[t.album]))
    if t.title: id3.add(TIT2(encoding=3, text=[t.title]))

    if t.track:
        tr = f"{t.track}"
        if t.track_total:
            tr = f"{tr}/{t.track_total}"
        id3.add(TRCK(encoding=3, text=[tr]))

    if t.disc:
        ds = f"{t.disc}"
        if t.disc_total:
            ds = f"{ds}/{t.disc_total}"
        id3.add(TPOS(encoding=3, text=[ds]))

    if t.year:
        id3.add(TDRC(encoding=3, text=[str(t.year)]))

    if t.genre:
        id3.add(TCON(encoding=3, text=[t.genre]))

    if youtube_url:
        id3.add(COMM(encoding=3, lang="eng", desc="Source", text=[youtube_url]))

    if cover_bytes and cover_mime:
        id3.delall("APIC")
        id3.add(APIC(encoding=3, mime=cover_mime, type=3, desc="Cover", data=cover_bytes))

    id3.save(str(path))

def mp3_duration_seconds(path: Path) -> Optional[float]:
    try:
        audio = MP3(str(path))
        return float(audio.info.length)
    except Exception:
        return None

def run_yt_dlp_search(query: str) -> Optional[Dict[str, Any]]:
    """
    Returns yt-dlp JSON for ytsearch5:<query>
    """
    cmd = ["yt-dlp", "-J", f"ytsearch5:{query}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except Exception:
        return None

def choose_best_candidate(entries: List[Dict[str, Any]], target_dur: Optional[float], tolerance_sec: float) -> Optional[Dict[str, Any]]:
    """
    Pick best by duration match if we have duration; otherwise pick first.
    """
    if not entries:
        return None
    if target_dur is None:
        return entries[0]

    best = None
    best_diff = 1e9
    for e in entries:
        dur = e.get("duration")
        if dur is None:
            continue
        diff = abs(float(dur) - target_dur)
        if diff < best_diff:
            best = e
            best_diff = diff

    if best and best_diff <= tolerance_sec:
        return best

    # If nothing within tolerance, don’t trust it
    return None

def fetch_thumbnail_bytes(url: str, timeout: int = 20) -> Optional[Tuple[bytes, str]]:
    try:
        r = requests.get(url, timeout=timeout)
        if r.status_code != 200:
            return None
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not ctype.startswith("image/"):
            return None
        if ctype == "image/jpg":
            ctype = "image/jpeg"
        return r.content, ctype
    except Exception:
        return None

def build_query(tags: Tags, path: Path) -> str:
    """
    Build YouTube search query. Keep it simple to reduce weird matches.
    """
    # Prefer tags
    if tags.artist and tags.title:
        return f"{tags.artist} - {tags.title}"
    # Fall back to inferred
    inf = infer_from_path(path)
    if inf.artist and inf.title:
        return f"{inf.artist} - {inf.title}"
    return path.stem

def build_dest_path(dest_root: Path, t: Tags, ext: str) -> Path:
    artist = sanitize_filename(t.album_artist or t.artist or "Unknown Artist")
    album = sanitize_filename(t.album or "Unknown Album")
    year = f" ({t.year})" if t.year else ""
    folder = dest_root / artist / f"{album}{year}"

    tr = f"{t.track:02d}" if t.track else "00"
    title = sanitize_filename(t.title or "Unknown Title")
    return folder / f"{tr} {title}{ext}"

@dataclass
class Record:
    file: str
    before: Dict[str, Any]
    after: Dict[str, Any]
    actions: List[str]
    errors: List[str]
    youtube: Dict[str, Any]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src_root", help="Source root to scan (Apple Music managed folder is OK as source)")
    ap.add_argument("--dest", required=True, help="Destination root for CleanLibrary (copy-only)")
    ap.add_argument("--apply", action="store_true", help="Actually write/copy; default is dry-run")
    ap.add_argument("--use-youtube", action="store_true", help="Enrich tags/artwork via YouTube search (yt-dlp)")
    ap.add_argument("--tolerance", type=float, default=6.0, help="Duration tolerance in seconds for YouTube match")
    ap.add_argument("--report", default="/tmp/music_cleanup_youtube_report.json", help="Write report JSON here")
    ap.add_argument("--limit", type=int, default=0, help="Limit number of files processed (0 = no limit)")
    ap.add_argument("--verbose-report", action="store_true", help="Include per-file records in report JSON")
    args = ap.parse_args()

    src_root = Path(args.src_root).expanduser().resolve()
    dest_root = Path(args.dest).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    records: List[Record] = []
    scanned = 0
    processed = 0

    for p in src_root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in AUDIO_EXTS:
            continue

        scanned += 1
        if args.limit and processed >= args.limit:
            break

        rec = Record(file=str(p), before={}, after={}, actions=[], errors=[], youtube={})
        try:
            _, existing = read_id3(p)
            inferred = infer_from_path(p)
            base = merge_tags(existing, inferred)

            rec.before = asdict(existing)
            final = Tags(**asdict(base))

            # Apply cleanup/normalization
            final.artist = strip_watermarks(final.artist)
            final.album_artist = strip_watermarks(final.album_artist)
            final.album = strip_watermarks(final.album)
            final.title = strip_watermarks(final.title)

            yt_url = None
            cover_bytes = None
            cover_mime = None

            if args.use_youtube:
                dur = mp3_duration_seconds(p)
                q = build_query(final, p)
                rec.youtube["query"] = q
                data = run_yt_dlp_search(q)
                if data and isinstance(data.get("entries"), list):
                    cand = choose_best_candidate(data["entries"], dur, args.tolerance)
                    if cand:
                        rec.youtube["matched"] = {
                            "title": cand.get("title"),
                            "uploader": cand.get("uploader") or cand.get("channel"),
                            "duration": cand.get("duration"),
                            "webpage_url": cand.get("webpage_url"),
                        }
                        # Use YouTube title as title if ours is basically filename-ish
                        yt_title = cand.get("title")
                        if yt_title:
                            final.title = yt_title.strip()

                        # Year from upload_date YYYYMMDD
                        up = cand.get("upload_date")
                        if up and len(str(up)) >= 4:
                            final.year = int(str(up)[:4])

                        yt_url = cand.get("webpage_url")

                        thumb = cand.get("thumbnail")
                        if thumb:
                            fetched = fetch_thumbnail_bytes(thumb)
                            if fetched:
                                cover_bytes, cover_mime = fetched
                    else:
                        rec.actions.append("youtube:no_duration_match_within_tolerance")
                else:
                    rec.actions.append("youtube:no_results")

            # Normalize feat./ft. everywhere
            final.artist = normalize_feat_text(final.artist) if final.artist else final.artist
            final.album_artist = normalize_feat_text(final.album_artist) if final.album_artist else final.album_artist
            final.title = normalize_feat_text(final.title) if final.title else final.title

            # Strip (Official Video) / (Lyrics) / [HD] etc. from title
            final.title = strip_title_junk(final.title) if final.title else final.title

            # Move mashup credits out of artist field and into title suffix
            split_mashup_artist_into_title(final)


            # Build destination path and COPY (never move)
            dest_path = build_dest_path(dest_root, final, p.suffix.lower())
            rec.after = asdict(final)
            rec.actions.append(f"copy_to:{dest_path}")

            if args.apply:
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dest_path)  # copy bytes + timestamps
                # write tags/art to copied file
                write_id3(dest_path, final, youtube_url=yt_url, cover_bytes=cover_bytes, cover_mime=cover_mime)
                rec.actions.append("write_tags_to_copy")

            processed += 1

        except Exception as e:
            rec.errors.append(str(e))

        records.append(rec)

    report_path = Path(args.report).expanduser().resolve()
    report = {
        "src_root": str(src_root),
        "dest_root": str(dest_root),
        "apply": bool(args.apply),
        "use_youtube": bool(args.use_youtube),
        "scanned_files": scanned,
        "processed_files": processed,
    }
    if args.verbose_report:
        report["records"] = [asdict(r) for r in records]

    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"Scanned:    {scanned}")
    print(f"Processed:  {processed}")
    print(f"Report:     {report_path}")
    if not args.apply:
        print("Dry-run only. Re-run with --apply to write/copy.")

if __name__ == "__main__":
    main()
