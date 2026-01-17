"""
Command-line interface for music library cleaner.
"""

import argparse
from dataclasses import asdict
from pathlib import Path

from .core.metadata import read_id3, infer_from_path, merge_tags, write_id3, mp3_duration_seconds, Tags
from .core.normalizer import strip_watermarks, normalize_feat_text, strip_title_junk, split_mashup_artist_into_title
from .core.file_ops import build_dest_path, scan_library, copy_with_metadata
from .enrichment.youtube import run_yt_dlp_search, choose_best_candidate, fetch_thumbnail_bytes, build_query
from .utils.reporting import ProcessingRecord, write_report


def main():
    """Main CLI entry point."""
    ap = argparse.ArgumentParser(description="Clean and organize music library")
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

    records = []
    scanned = 0
    processed = 0

    for p in scan_library(src_root):
        scanned += 1
        if args.limit and processed >= args.limit:
            break

        rec = ProcessingRecord(file=str(p), before={}, after={}, actions=[], errors=[], youtube={})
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
                copy_with_metadata(p, dest_path)
                # write tags/art to copied file
                write_id3(dest_path, final, youtube_url=yt_url, cover_bytes=cover_bytes, cover_mime=cover_mime)
                rec.actions.append("write_tags_to_copy")

            processed += 1

        except Exception as e:
            rec.errors.append(str(e))

        records.append(rec)

    # Write report
    report_path = Path(args.report).expanduser().resolve()
    write_report(report_path, src_root, dest_root, args.apply, args.use_youtube, 
                 scanned, processed, records, args.verbose_report)

    print(f"Scanned:    {scanned}")
    print(f"Processed:  {processed}")
    print(f"Report:     {report_path}")
    if not args.apply:
        print("Dry-run only. Re-run with --apply to write/copy.")


if __name__ == "__main__":
    main()