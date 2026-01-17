"""
Core metadata processing functionality for music library cleaner.

This module handles ID3 tag reading, writing, and manipulation operations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

from mutagen.id3 import (
    ID3, ID3NoHeaderError,
    TPE1, TPE2, TALB, TIT2, TRCK, TPOS, TDRC, TCON,
    APIC, COMM
)
from mutagen.mp3 import MP3


@dataclass
class Tags:
    """Structured representation of music metadata tags."""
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


def best_text(x: Any) -> Optional[str]:
    """Extract the best text representation from ID3 tag values."""
    if x is None:
        return None
    if isinstance(x, (list, tuple)):
        x = x[0] if x else None
    if x is None:
        return None
    s = str(x).strip()
    return s if s else None


def parse_slash_pair(value: str) -> Tuple[Optional[int], Optional[int]]:
    """Parse track/disc numbers in format 'N' or 'N/M'."""
    if not value:
        return (None, None)
    m = re.match(r"^\s*(\d+)\s*(?:/\s*(\d+)\s*)?$", str(value))
    if not m:
        return (None, None)
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else None
    return a, b


def read_id3(path: Path) -> Tuple[ID3, Tags]:
    """Read ID3 tags from an MP3 file and return both raw ID3 and structured Tags."""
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


def write_id3(path: Path, t: Tags, youtube_url: Optional[str] = None, 
              cover_bytes: Optional[bytes] = None, cover_mime: Optional[str] = None) -> None:
    """Write structured Tags to an MP3 file's ID3 metadata."""
    try:
        id3 = ID3(str(path))
    except ID3NoHeaderError:
        id3 = ID3()

    # Clear only the fields we manage
    for k in ["TPE1", "TPE2", "TALB", "TIT2", "TRCK", "TPOS", "TDRC", "TYER", "TCON", "COMM"]:
        id3.delall(k)

    if t.artist: 
        id3.add(TPE1(encoding=3, text=[t.artist]))
    if t.album_artist: 
        id3.add(TPE2(encoding=3, text=[t.album_artist]))
    if t.album: 
        id3.add(TALB(encoding=3, text=[t.album]))
    if t.title: 
        id3.add(TIT2(encoding=3, text=[t.title]))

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
    """Get the duration of an MP3 file in seconds."""
    try:
        audio = MP3(str(path))
        return float(audio.info.length)
    except Exception:
        return None


def infer_from_path(path: Path) -> Tags:
    """
    Infer metadata from file path structure.
    Expected format: .../<Artist>/<Album>/<file>.mp3
    """
    inferred = Tags()
    album_folder = path.parent.name.strip()
    artist_folder = path.parent.parent.name.strip() if path.parent.parent else None

    inferred.album = album_folder if album_folder else None
    inferred.artist = artist_folder if artist_folder else None
    inferred.album_artist = inferred.artist

    # Title/track from filename
    stem = path.stem.strip()
    leading_track_re = re.compile(r"^\s*(\d{1,3})\s*[-._ ]\s*(.+?)\s*$")
    m = leading_track_re.match(stem)
    if m:
        inferred.track = int(m.group(1))
        inferred.title = m.group(2).strip()
    else:
        inferred.title = stem

    return inferred


def merge_tags(existing: Tags, inferred: Tags) -> Tags:
    """
    Merge existing and inferred tags, preferring existing when present.
    Also normalizes "Unknown Album" to "Singles".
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