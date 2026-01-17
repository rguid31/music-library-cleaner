"""
YouTube metadata enrichment functionality.
"""

import json
import subprocess
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import requests

from ..core.metadata import Tags, infer_from_path


def run_yt_dlp_search(query: str) -> Optional[Dict[str, Any]]:
    """Run yt-dlp search and return JSON results."""
    cmd = ["yt-dlp", "-J", f"ytsearch5:{query}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout)
    except Exception:
        return None


def choose_best_candidate(entries: List[Dict[str, Any]], target_dur: Optional[float], 
                         tolerance_sec: float) -> Optional[Dict[str, Any]]:
    """Choose the best YouTube candidate by duration matching."""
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

    # If nothing within tolerance, don't trust it
    return None


def fetch_thumbnail_bytes(url: str, timeout: int = 20) -> Optional[Tuple[bytes, str]]:
    """Fetch thumbnail image from URL."""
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
    """Build YouTube search query from tags or path."""
    # Prefer tags
    if tags.artist and tags.title:
        return f"{tags.artist} - {tags.title}"
    # Fall back to inferred
    inf = infer_from_path(path)
    if inf.artist and inf.title:
        return f"{inf.artist} - {inf.title}"
    return path.stem