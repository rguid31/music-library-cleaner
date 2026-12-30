# Music Library Cleaner

A Python tool for organizing and cleaning music libraries with metadata normalization and optional YouTube enrichment.

## Recovering a missing rule from existing data

I reverse-engineered the naming conventions in my own collection to answer a migration question. When a tag is missing, what can the path tell us?

Take the fictional path `River Trio/Live/03-Delta.mp3`. The file suggests track 3, title “Delta,” album “Live” and artist “River Trio.” During the merge, an existing title such as “Delta (Live)” takes precedence. The path is a fallback. If the folder convention is wrong, review the proposed values before applying them.

| Check | Expected behavior |
| --- | --- |
| Title missing | Infer “Delta” from the filename. |
| Title already populated | Keep the stored title at the merge step. |
| Preview with `--verbose-report` | Review before and after fields and errors in the JSON report. The preview writes the report without copying MP3s. |

[Read the merge rules](src/music_library_cleaner/core/metadata.py#L147-L187) · [Inspect the copy and report logic](src/music_library_cleaner/cli.py#L98-L135) · [See my migration case study](https://ryanguidry.com/work/music-library-cleaner)

## Features

- **Clean Organization**: Copies MP3s from source to destination with clean folder structure
- **Metadata Normalization**: Fixes common metadata issues (watermarks, featuring text, junk titles)
- **YouTube Enrichment**: Optionally enriches metadata and artwork via YouTube search
- **Safe Operation**: Never modifies source files, only creates organized copies
- **Dry Run Mode**: Preview changes before applying them

## Installation

### From Source
```bash
git clone https://github.com/rguid31/music-library-cleaner.git
cd music-library-cleaner
pip install -e .
```

### Dependencies
- Python 3.8+
- yt-dlp (for YouTube enrichment)
- mutagen (for MP3 metadata)
- requests (for downloading artwork)

## Usage

### Basic Usage
```bash
# Dry run (preview only)
music-library-cleaner /path/to/source/music --dest /path/to/clean/library

# Actually process files
music-library-cleaner /path/to/source/music --dest /path/to/clean/library --apply
```

### With YouTube Enrichment
```bash
# Enrich metadata and artwork from YouTube
music-library-cleaner /path/to/source/music --dest /path/to/clean/library --apply --use-youtube
```

### Advanced Options
```bash
music-library-cleaner SOURCE --dest DEST [OPTIONS]

Options:
  --apply                 Actually write/copy files (default: dry-run)
  --use-youtube          Enrich metadata via YouTube search
  --tolerance SECONDS    Duration tolerance for YouTube matching (default: 6.0)
  --limit N              Process only N files (for testing)
  --report PATH          Write JSON report (default: /tmp/music_cleanup_youtube_report.json)
  --verbose-report       Include detailed per-file records in report
```

## How It Works

1. **Scans** your source music library for MP3 files
2. **Reads** existing ID3 metadata and infers missing info from folder/filename structure
3. **Normalizes** text (removes watermarks, standardizes "feat." text, cleans titles)
4. **Optionally enriches** with YouTube data (better titles, artwork, upload dates)
5. **Copies** files to destination with clean folder structure: `Artist/Album (Year)/## Title.mp3`

## Output Structure

```
Clean Library/
├── Artist Name/
│   ├── Album Name (2023)/
│   │   ├── 01 Song Title.mp3
│   │   ├── 02 Another Song.mp3
│   │   └── ...
│   └── Singles/
│       ├── 01 Single Track.mp3
│       └── ...
└── Another Artist/
    └── ...
```

## Examples

### Clean Apple Music Library
```bash
# Preview what would be cleaned
music-library-cleaner ~/Music/Music/Media.localized/Music --dest ~/CleanMusic

# Actually clean it with YouTube enrichment
music-library-cleaner ~/Music/Music/Media.localized/Music --dest ~/CleanMusic --apply --use-youtube
```

### Process Subset for Testing
```bash
# Process only 10 files to test
music-library-cleaner /path/to/music --dest /path/to/clean --limit 10 --verbose-report
```

## Safety Features

- **Never modifies source files** - only creates copies
- **Dry-run by default** - must use `--apply` to actually write files
- **Detailed reporting** - JSON report shows exactly what was processed
- **Error handling** - Continues processing even if individual files fail

## Development

### Setup
```bash
git clone https://github.com/rguid31/music-library-cleaner.git
cd music-library-cleaner
pip install -e ".[dev]"
```

### Run Tests
```bash
pytest
```

## License

MIT License - see LICENSE file for details.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if needed
5. Submit a pull request

## Troubleshooting

### Common Issues

**"yt-dlp not found"**: Install yt-dlp: `pip install yt-dlp`

**Permission errors**: Make sure you have write access to the destination directory

**No metadata found**: The tool will infer metadata from folder/filename structure

**YouTube enrichment slow**: Use `--limit` to process fewer files for testing

### Getting Help

- Check the JSON report for detailed processing information
- Use `--verbose-report` for per-file details
- Run with `--limit 1` to debug single file issues