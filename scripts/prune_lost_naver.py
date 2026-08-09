#!/usr/bin/env python3
"""Prune image rows whose files were lost when data-2/ was deleted (2026-07-28).

The dirs data/seoul/naver/<id> were symlinks into data-2/seoul/naver/<id>; deleting
data-2 destroyed the files. This removes the now-unbacked images rows (and their
image_tags) so the DB stops advertising 404s. The cafe ids are kept in
data/seoul/lost_naver_ids_2026-07-28.txt for a later re-scrape.

Usage: prune_lost_naver.py <db> [--apply]     (default is dry-run)
"""
import sqlite3
import sys

IDS_FILE = "data/seoul/lost_naver_ids_2026-07-28.txt"


def main():
    db = sys.argv[1]
    apply = "--apply" in sys.argv
    lost = {l.strip() for l in open(IDS_FILE) if l.strip()}

    con = sqlite3.connect(db, timeout=60)
    con.execute("PRAGMA foreign_keys=OFF")

    victims = []
    for rowid, path in con.execute("SELECT id, local_path FROM images"):
        p = (path or "").split("/")
        if len(p) > 3 and p[2] == "naver" and p[3] in lost:
            victims.append(rowid)

    has_tags = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='image_tags'"
    ).fetchone()
    tag_count = 0
    if has_tags:
        con.execute("CREATE TEMP TABLE victim(id INTEGER PRIMARY KEY)")
        con.executemany("INSERT OR IGNORE INTO victim VALUES(?)", ((v,) for v in victims))
        tag_count, = con.execute(
            "SELECT COUNT(*) FROM image_tags WHERE image_id IN (SELECT id FROM victim)"
        ).fetchone()

    total, = con.execute("SELECT COUNT(*) FROM images").fetchone()
    print(f"{db}: {len(victims)} image rows to delete of {total} "
          f"({100 * len(victims) / total:.2f}%), {tag_count} image_tags rows")

    if not apply:
        print("  dry-run, nothing written")
        return

    if has_tags:
        con.execute("DELETE FROM image_tags WHERE image_id IN (SELECT id FROM victim)")
    con.executemany("DELETE FROM images WHERE id = ?", ((v,) for v in victims))
    con.commit()
    left, = con.execute("SELECT COUNT(*) FROM images").fetchone()
    print(f"  applied → images now {left}")
    con.close()


main()
