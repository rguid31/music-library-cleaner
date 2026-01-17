"""
File operations and path handling for music library cleaner.
"""

import shutil
from pathlib import Path
from typing import Iterator

from .normalizer import sanitize_filename
from .metadata import Tags


AUDIO_EXTS = {".mp3"}


def build_dest_path(dest_root: Path, t: Tags, ext: str) -> Path:
    """Build destination path for a music file based on its metadata."""
    artist = sanitize_filename(t.album_artist or t.artist or "Unknown Artist")
    album = sanitize_filename(t.album or "Unknown Album")
    year = f" ({t.year})" if t.year else ""
    folder = dest_root / artist / f"{album}{year}"

    tr = f"{t.track:02d}" if t.track else "00"
    title = sanitize_filename(t.title or "Unknown Title")
    return folder / f"{tr} {title}{ext}"


def scan_library(src_root: Path) -> Iterator[Path]:
    """Scan a music library directory for audio files."""
    for p in src_root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in AUDIO_EXTS:
            continue
        yield p


def copy_with_metadata(src: Path, dest: Path) -> None:
    """Copy a file preserving timestamps and metadata."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)