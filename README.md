# Dayone-Backupasamd

Backup DayOne journal entries as standalone Markdown files, organized by year,
with all photos and videos copied alongside. Reads directly from the local
DayOne v2 SQLite database — no export step needed.

## Features

- Reads DayOne v2 local SQLite database directly
- One .md file per entry, filename = date (sequence-numbered for same-day entries)
- Year directory structure
- YAML frontmatter with date, journal, tags, device info
- Full-size media copied to `media/` subdirectory per year, referenced by relative path
- Missing originals automatically fall back to DayOne thumbnail cache
- Filter by date range (`--from` / `--to`) or journal (`-j`)

## Usage

```bash
# List all journals
python3 dayone_backupasamd.py --list-journals

# Dry-run preview
python3 dayone_backupasamd.py --dry-run

# Export all journals
python3 dayone_backupasamd.py -o ~/Desktop/diary

# Date range filter
python3 dayone_backupasamd.py --from 2024-01-01 --to 2024-12-31

# Specific journal only
python3 dayone_backupasamd.py -j "Journal" -o ~/Desktop/diary
```

## Output Structure

```
dayone_output/
├── 2024/
│   ├── 2024-01-01.md
│   ├── 2024-01-01-2.md          ← second entry on same day
│   ├── 2024-01-02.md
│   └── media/
│       ├── abc123.jpeg
│       └── def456_thumb.jpeg     ← _thumb = thumbnail fallback
├── 2025/
│   └── ...
└── 2026/
    └── ...
```

## Dependencies

Zero external dependencies — Python 3.8+ stdlib only.

## Data Source

Reads from the local DayOne v2 app directory:
```
~/Library/Group Containers/5U8NS4GX82.dayoneapp2/Data/Documents/
```

- `DayOne.sqlite` — entries, journals, tags, attachments
- `DayOnePhotos/` — full-size photos + Thumbnails fallback
- `DayOneVideos/` — video files
