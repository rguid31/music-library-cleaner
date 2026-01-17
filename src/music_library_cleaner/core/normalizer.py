"""
Text normalization and cleanup functionality for music metadata.

This module handles cleaning up and standardizing text in music metadata,
including watermark removal, feature text normalization, and title cleanup.
"""

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .metadata import Tags


def strip_watermarks(s: str) -> str:
    """Remove known watermarks from text."""
    if not s:
        return s
    s = re.sub(r"www\.audiocastle\.net", "", s, flags=re.IGNORECASE)
    return s.strip()


def normalize_feat_text(s: str) -> str:
    """Normalize featuring text to consistent format."""
    if not s:
        return s
    
    feat_re = re.compile(r"\b(feat\.?|featuring|ft\.?)\b", re.IGNORECASE)
    
    # Normalize any variant to "feat."
    s = feat_re.sub("feat.", s)

    # Fix double dots that might occur from ft. -> feat.
    s = re.sub(r"feat\.\.", "feat.", s, flags=re.IGNORECASE)

    # Normalize spacing around "feat."
    s = re.sub(r"\s*feat\.\s*", " feat. ", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def strip_title_junk(title: str) -> str:
    """Remove common junk tokens from titles like [Official Video], (HD), etc."""
    if not title:
        return title

    # Bracketed junk to remove from titles (case-insensitive)
    junk_tokens = [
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

    bracket_re = re.compile(r"(\[[^\]]*\]|\([^\)]*\))")

    def keep_or_drop(bracketed: str) -> str:
        inner = bracketed[1:-1].strip().lower()
        inner_norm = re.sub(r"[\s\-_:]+", " ", inner).strip()

        # Drop if it matches or contains common junk tokens
        for tok in junk_tokens:
            if inner_norm == tok or tok in inner_norm:
                return ""
        return bracketed

    # Remove junk brackets repeatedly, then clean up leftovers
    title2 = bracket_re.sub(lambda m: keep_or_drop(m.group(1)), title)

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
    """Sanitize text for use in filenames."""
    s = s.strip()

    # Preserve intent of common slash patterns like 20/20 -> 20-20
    s = s.replace("/", "-")

    # Remove other unsafe characters (but keep - . ( ) [ ] & ' , and spaces)
    safe_chars_re = re.compile(r"[^\w\s\-\.\(\)\[\]&',]+", re.UNICODE)
    s = safe_chars_re.sub("", s)

    # Collapse whitespace
    s = re.sub(r"\s+", " ", s)
    return s