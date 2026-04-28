#!/usr/bin/env python3
"""Dayone-Backupasamd — backup DayOne journal entries as standalone Markdown files.

Reads directly from the local DayOne v2 app database and exports every entry
as a self-contained .md file, organized by year directory, with all photos
and videos copied alongside into a media/ subdirectory.

Output structure:
  output/
  ├── 2016/
  │   ├── 2016-04-16.md
  │   └── media/
  │       └── ab83f78e78f2ddd441bc987f8ab06a11.jpeg
  └── ...

Data source (~/Library/Group Containers/5U8NS4GX82.dayoneapp2/Data/Documents/):
  DayOne.sqlite  — entries, journals, tags, attachments
  DayOnePhotos/  — full-size photos + Thumbnails/ fallback
  DayOneVideos/  — video files

Zero external dependencies — uses only Python 3 stdlib.
"""

import argparse
import datetime
import os
import pathlib
import plistlib
import shutil
import sqlite3
import sys
import textwrap
from collections import defaultdict

# CoreData epoch offset: seconds from 2001-01-01 to 1970-01-01
APPLE_EPOCH_OFFSET = 978307200

DAYONE_GROUP = os.path.expanduser(
    "~/Library/Group Containers/5U8NS4GX82.dayoneapp2/Data/Documents"
)
DB_PATH = os.path.join(DAYONE_GROUP, "DayOne.sqlite")
PHOTOS_DIR = os.path.join(DAYONE_GROUP, "DayOnePhotos")
VIDEOS_DIR = os.path.join(DAYONE_GROUP, "DayOneVideos")
AUDIOS_DIR = os.path.join(DAYONE_GROUP, "DayOneAudios")
PDFS_DIR = os.path.join(DAYONE_GROUP, "DayOnePDFAttachments")


def find_dayone_db():
    """Locate the DayOne SQLite database. Returns path or None."""
    if os.path.exists(DB_PATH):
        return DB_PATH
    return None


def parse_tz_plist(blob):
    """Extract timezone name from NSKeyedArchiver plist blob."""
    if not blob:
        return None
    try:
        data = plistlib.loads(blob)
        objects = data.get("$objects", [])
        top = data.get("$top", {})
        root_uid = top.get("root")
        if isinstance(root_uid, plistlib.UID):
            idx = root_uid.data
            if idx < len(objects):
                entry = objects[idx]
                name_uid = entry.get("NS.name")
                if isinstance(name_uid, plistlib.UID) and name_uid.data < len(objects):
                    return objects[name_uid.data]
    except Exception:
        pass
    return None


def convert_date(raw):
    """Convert CoreData timestamp (seconds since 2001-01-01) to datetime."""
    if raw is None:
        return None
    try:
        ts = float(raw) + APPLE_EPOCH_OFFSET
        return datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
    except (TypeError, ValueError, OSError):
        return None


def parse_date_arg(s, to_eod=False):
    """Parse YYYY-MM-DD string. If to_eod, return end-of-day string."""
    try:
        dt = datetime.datetime.strptime(s, "%Y-%m-%d")
        if to_eod:
            dt = dt.replace(hour=23, minute=59, second=59)
        return dt.strftime("%Y-%m-%d")
    except ValueError:
        print(f"ERROR: Invalid date '{s}', expected YYYY-MM-DD", file=sys.stderr)
        sys.exit(1)


def build_frontmatter(entry):
    """Build YAML frontmatter string from entry dict."""
    lines = []
    if entry.get("date"):
        lines.append(f"date: {entry['date']}")
    if entry.get("journal"):
        lines.append(f"journal: {entry['journal']}")
    if entry.get("tz_name"):
        lines.append(f"timezone: {entry['tz_name']}")
    if entry.get("tags"):
        tags_str = "[" + ", ".join(entry["tags"]) + "]"
        lines.append(f"tags: {tags_str}")
    if entry.get("starred"):
        lines.append("starred: true")
    if entry.get("pinned"):
        lines.append("pinned: true")
    if entry.get("duration") and entry["duration"] > 0:
        lines.append(f"duration: {entry['duration']}")
    if entry.get("editing_time") and entry["editing_time"] > 0:
        lines.append(f"editing_time: {entry['editing_time']:.1f}")
    if entry.get("device"):
        lines.append(f"device: {entry['device']}")
    if entry.get("device_model"):
        lines.append(f"device_model: {entry['device_model']}")
    if entry.get("os_version"):
        lines.append(f"os_version: {entry['os_version']}")

    if not lines:
        return ""

    return "---\n" + "\n".join(lines) + "\n---\n"


def build_filename(date_str, suffix=""):
    """Build markdown filename from date string and optional suffix."""
    base = date_str
    if suffix:
        base += f"-{suffix}"
    return f"{base}.md"


def sanitize_filename(name):
    """Ensure filename is safe for filesystem."""
    return name.replace("/", "-").replace(":", "-").replace(" ", "_")


def list_journals(db_path):
    """List available journals with entry counts."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT j.ZNAME, COUNT(e.Z_PK) as cnt
        FROM ZJOURNAL j
        LEFT JOIN ZENTRY e ON e.ZJOURNAL = j.Z_PK
        GROUP BY j.Z_PK
        ORDER BY cnt DESC
    """).fetchall()
    conn.close()
    return [(r["ZNAME"], r["cnt"]) for r in rows]


def get_entries(db_path, journal_name=None):
    """Query all entries with tags, optionally filtered by journal name.

    Returns list of dicts with keys:
      pk, uuid, text, date, tz_blob, tz_name, journal, starred, pinned,
      duration, editing_time, device, device_model, os_version, tags
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    query = """
        SELECT
            e.Z_PK as pk,
            e.ZUUID as uuid,
            e.ZMARKDOWNTEXT as text,
            e.ZCREATIONDATE as raw_date,
            e.ZTIMEZONE as tz_blob,
            e.ZSTARRED as starred,
            e.ZISPINNED as pinned,
            e.ZDURATION as duration,
            e.ZEDITINGTIME as editing_time,
            e.ZCREATIONDEVICE as device,
            e.ZCREATIONDEVICEMODEL as device_model,
            e.ZCREATIONOSVERSION as os_version,
            j.ZNAME as journal
        FROM ZENTRY e
        JOIN ZJOURNAL j ON e.ZJOURNAL = j.Z_PK
    """
    params = []
    if journal_name:
        query += " WHERE j.ZNAME = ?"
        params.append(journal_name)

    query += " ORDER BY e.ZCREATIONDATE"
    rows = conn.execute(query, params).fetchall()

    # Batch-fetch tags for all entries
    pk_tag_map = defaultdict(list)
    tag_rows = conn.execute("""
        SELECT jt.Z_8BOOKS2 as entry_pk, t.ZNAME as tag_name
        FROM Z_8TAGS jt
        JOIN ZTAG t ON jt.Z_65TAGS = t.Z_PK
        ORDER BY jt.Z_8BOOKS2
    """).fetchall()
    for tr in tag_rows:
        pk_tag_map[tr["entry_pk"]].append(tr["tag_name"])

    entries = []
    for row in rows:
        dt = convert_date(row["raw_date"])
        date_str = dt.strftime("%Y-%m-%d") if dt else None
        iso_str = dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None

        entries.append({
            "pk": row["pk"],
            "uuid": row["uuid"],
            "text": row["text"] or "",
            "raw_date": row["raw_date"],
            "date_short": date_str,
            "date_iso": iso_str,
            "year": dt.strftime("%Y") if dt else None,
            "tz_blob": row["tz_blob"],
            "tz_name": parse_tz_plist(row["tz_blob"]),
            "journal": row["journal"],
            "starred": bool(row["starred"]),
            "pinned": bool(row["pinned"]),
            "duration": row["duration"] or 0,
            "editing_time": row["editing_time"] or 0,
            "device": row["device"],
            "device_model": row["device_model"],
            "os_version": row["os_version"],
            "tags": pk_tag_map.get(row["pk"], []),
            "attachments": [],
        })

    conn.close()
    return entries


def get_attachments(db_path):
    """Get all attachments mapped by entry primary key.

    Returns dict[entry_pk] -> list of {md5, type, filename, order},
    deduplicated by (entry_pk, md5).
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT ZENTRY as entry_pk, ZMD5 as md5, ZTYPE as type,
               ZFILENAME as filename, ZORDERINENTRY as ord
        FROM ZATTACHMENT
        WHERE ZMD5 IS NOT NULL
        ORDER BY ZENTRY, ZORDERINENTRY
    """).fetchall()
    conn.close()

    result = defaultdict(list)
    seen = set()
    for row in rows:
        key = (row["entry_pk"], row["md5"])
        if key in seen:
            continue
        seen.add(key)
        result[row["entry_pk"]].append({
            "md5": row["md5"],
            "type": row["type"],
            "filename": row["filename"],
            "order": row["ord"] or 0,
        })
    return result


def get_thumbnail_map(db_path):
    """Build mapping from attachment MD5 → thumbnail MD5."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT a.ZMD5 as att_md5, t.ZMD5 as thumb_md5
        FROM ZPHOTOTHUMBNAIL t
        JOIN ZATTACHMENT a ON t.ZATTACHMENT = a.Z_PK
        WHERE t.ZMD5 IS NOT NULL AND a.ZMD5 IS NOT NULL
    """).fetchall()
    conn.close()
    result = {}
    for r in rows:
        if r["att_md5"] not in result:
            result[r["att_md5"]] = r["thumb_md5"]
    return result


THUMB_DIR = os.path.join(PHOTOS_DIR, "Thumbnails")


def find_media_file(md5, thumb_map=None):
    """Find a media file on disk by MD5 hash. Falls back to thumbnails.
    Returns (full_path, extension, is_thumb) or (None, None, False)."""
    search_dirs = [
        (PHOTOS_DIR, "jpeg"),
        (VIDEOS_DIR, "mp4"),
        (AUDIOS_DIR, "m4a"),
        (PDFS_DIR, "pdf"),
    ]
    for base_dir, _default_ext in search_dirs:
        if not os.path.isdir(base_dir):
            continue
        for fname in os.listdir(base_dir):
            if fname.startswith(md5 + "."):
                ext = os.path.splitext(fname)[1].lstrip(".")
                return (os.path.join(base_dir, fname), ext, False)

    # Fallback: look up thumbnail MD5
    if thumb_map and md5 in thumb_map:
        thumb_md5 = thumb_map[md5]
        if os.path.isdir(THUMB_DIR):
            for fname in os.listdir(THUMB_DIR):
                if fname.startswith(thumb_md5 + "."):
                    ext = os.path.splitext(fname)[1].lstrip(".")
                    return (os.path.join(THUMB_DIR, fname), ext, True)

    return (None, None, False)


def process_entries(entries, attachments_map, thumb_map, outdir, dry_run=False):
    """Process all entries: group by year, generate filenames, write markdown + copy media.

    Returns stats dict.
    """
    # Group by year
    by_year = defaultdict(list)
    for e in entries:
        year = e["year"] or "_no_date"
        by_year[year].append(e)

    # Assign filenames (handle same-day collisions)
    stats = {"files": 0, "media_copied": 0, "media_thumb": 0, "media_missing": 0, "years": 0}
    media_copied_set = set()  # (year, md5) already copied

    for year, year_entries in sorted(by_year.items()):
        year_dir = os.path.join(outdir, year)
        day_counter = defaultdict(int)
        stats["years"] += 1

        for e in year_entries:
            d = e["date_short"]
            if not d:
                d = "unknown"

            day_counter[d] += 1
            seq = day_counter[d]

            if seq == 1:
                filename = build_filename(d)
            else:
                filename = build_filename(d, str(seq))

            filepath = os.path.join(year_dir, filename)

            # Build frontmatter
            fm = build_frontmatter(e)

            # Build media links
            media_links = []
            for att in attachments_map.get(e["pk"], []):
                md5 = att["md5"]
                src_path, ext, is_thumb = find_media_file(md5, thumb_map)
                if src_path and ext:
                    if is_thumb:
                        dest_name = f"{md5}_thumb.{ext}"
                    else:
                        dest_name = f"{md5}.{ext}"
                    media_links.append(f"![](media/{dest_name})")

                    # Copy media file (once per year) into media/ subdirectory
                    copy_key = (year, md5)
                    if copy_key not in media_copied_set:
                        if not dry_run:
                            media_dir = os.path.join(year_dir, "media")
                            os.makedirs(media_dir, exist_ok=True)
                            dest_path = os.path.join(media_dir, dest_name)
                            shutil.copy2(src_path, dest_path)
                        media_copied_set.add(copy_key)
                        if is_thumb:
                            stats["media_thumb"] += 1
                        else:
                            stats["media_copied"] += 1
                else:
                    stats["media_missing"] += 1

            if dry_run:
                continue

            os.makedirs(year_dir, exist_ok=True)

            # Write markdown file
            with open(filepath, "w", encoding="utf-8") as f:
                if fm:
                    f.write(fm)
                    f.write("\n")
                if e["text"]:
                    f.write(e["text"])
                else:
                    f.write("*(no text)*")
                if media_links:
                    f.write("\n\n")
                    f.write("\n".join(media_links))
                f.write("\n")

            stats["files"] += 1

    return stats


def main():
    parser = argparse.ArgumentParser(
        description="Dayone-Backupasamd — backup DayOne journal entries as Markdown files by year."
    )
    parser.add_argument(
        "-j", "--journal",
        help="Extract only this journal (default: extract ALL journals)",
    )
    parser.add_argument(
        "-o", "--outdir",
        default="./dayone_output",
        help="Output root directory (default: ./dayone_output)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print plan without writing files",
    )
    parser.add_argument(
        "--list-journals",
        action="store_true",
        help="List available journal names and exit",
    )
    parser.add_argument(
        "--no-photos",
        action="store_true",
        help="Skip entries that have only photos (no text)",
    )
    parser.add_argument(
        "--from",
        dest="from_date",
        metavar="YYYY-MM-DD",
        help="Earliest date to include (inclusive)",
    )
    parser.add_argument(
        "--to",
        dest="to_date",
        metavar="YYYY-MM-DD",
        help="Latest date to include (inclusive)",
    )

    args = parser.parse_args()

    db_path = find_dayone_db()
    if not db_path:
        print("ERROR: DayOne database not found at:", DB_PATH, file=sys.stderr)
        print("Is DayOne installed? Expected path:", DB_PATH, file=sys.stderr)
        sys.exit(1)

    if args.list_journals:
        journals = list_journals(db_path)
        print(f"{'Journal':<40} {'Entries':>8}")
        print("-" * 50)
        for name, count in journals:
            print(f"{name:<40} {count:>8}")
        return

    print(f"Reading from: {db_path}")

    entries = get_entries(db_path, args.journal)
    print(f"Found {len(entries)} entries")

    # Filter by date range
    if args.from_date or args.to_date:
        from_dt = parse_date_arg(args.from_date) if args.from_date else None
        to_dt = parse_date_arg(args.to_date, to_eod=True) if args.to_date else None
        filtered = []
        for e in entries:
            d = e["date_short"]
            if not d:
                continue
            if from_dt and d < from_dt:
                continue
            if to_dt and d > to_dt:
                continue
            filtered.append(e)
        skipped = len(entries) - len(filtered)
        entries = filtered
        if skipped:
            print(f"Date filter: {len(entries)} entries remaining ({skipped} excluded)")

    attachments_map = get_attachments(db_path)
    thumb_map = get_thumbnail_map(db_path)

    # Merge attachments into entries
    for e in entries:
        e["attachments"] = attachments_map.get(e["pk"], [])

    # Filter photo-only entries if requested
    if args.no_photos:
        filtered = [e for e in entries if e["text"].strip()]
        skipped = len(entries) - len(filtered)
        entries = filtered
        if skipped:
            print(f"Skipped {skipped} photo-only entries (--no-photos)")

    if not entries:
        print("No entries to process.")
        return

    # Show preview
    years = sorted(set(e["year"] for e in entries if e["year"]))
    print(f"Years: {', '.join(years)}")
    total_media = sum(len(e["attachments"]) for e in entries)
    unique_media = len({a["md5"] for e in entries for a in e["attachments"]})
    print(f"Media attachments: {total_media} (unique: {unique_media})")

    if args.dry_run:
        print("\n[Dry run] Output plan:")
        by_year = defaultdict(list)
        for e in entries:
            by_year[e["year"] or "_no_date"].append(e)

        for year in sorted(by_year):
            year_entries = by_year[year]
            day_counts = defaultdict(int)
            for e in year_entries:
                day_counts[e["date_short"] or "unknown"] += 1
            media_count = sum(len(e["attachments"]) for e in year_entries)
            print(f"  {year}/ — {len(year_entries)} entries, ~{media_count} media files")
        print(f"\nOutput dir: {os.path.abspath(args.outdir)}")
        return

    print(f"\nWriting to: {os.path.abspath(args.outdir)}")
    stats = process_entries(entries, attachments_map, thumb_map, args.outdir)
    print(f"Done: {stats['files']} markdown files, {stats['media_copied']} media + {stats['media_thumb']} thumbs copied")
    if stats["media_missing"]:
        print(f"Warning: {stats['media_missing']} media files not found (no local file or thumbnail)")
    print(f"Output: {os.path.abspath(args.outdir)}")


if __name__ == "__main__":
    main()
