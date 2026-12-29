#!/usr/bin/env python3
"""Verify packed shards against the index, and the index against the source tree.

Two independent checks, because they catch different failures:
  1. content  -- every indexed blob preads back at its offset and matches the
                 sha256 recorded at pack time (catches USB corruption on the
                 copy back to the HDD, and any offset drift)
  2. coverage -- every regular file in the source tree has an index row
                 (catches files silently skipped during packing)

Run it once on the SSD staging copy and again after moving shards to the HDD.
Nothing is deleted by this script; it only reports.

Usage: verify_shards.py <provider> <src_root> <shard_dir> <blobs_db>
"""
import hashlib
import os
import sqlite3
import sys
import time

CHUNK = 1 << 20


def log(msg):
    print(f"[{time.strftime('%F %T')}] {msg}", flush=True)


def verify_content(db, shard_dir, provider):
    rows = db.execute(
        "SELECT shard, offset, size, sha256, path FROM blobs "
        "WHERE path LIKE ?||'/%' ORDER BY shard, offset", (provider,)).fetchall()
    log(f"content: {len(rows)} blobs to check")

    bad, checked, cur_name, fh = [], 0, None, None
    t0 = time.time()
    for shard, offset, size, want, path_ in rows:
        if shard != cur_name:
            if fh:
                fh.close()
            fh = open(os.path.join(shard_dir, shard), "rb")
            cur_name = shard
        fh.seek(offset)
        h = hashlib.sha256()
        left = size
        while left:
            buf = fh.read(min(CHUNK, left))
            if not buf:
                break
            h.update(buf)
            left -= len(buf)
        if left or h.hexdigest() != want:
            bad.append(path_)
        checked += 1
        if checked % 20000 == 0:
            log(f"  {checked}/{len(rows)} ({checked / max(time.time() - t0, 1):.0f}/s), "
                f"{len(bad)} bad")
    if fh:
        fh.close()
    log(f"content: {checked} checked, {len(bad)} MISMATCHED "
        f"({time.time() - t0:.0f}s)")
    return bad


def verify_coverage(db, src_root, provider):
    indexed = {r[0] for r in db.execute(
        "SELECT path FROM blobs WHERE path LIKE ?||'/%'", (provider,))}
    prov_dir = os.path.join(src_root, provider)
    missing, total = [], 0
    for dirpath, _d, filenames in os.walk(prov_dir):
        for fn in filenames:
            ap = os.path.join(dirpath, fn)
            if not os.path.isfile(ap):
                continue
            total += 1
            arc = f"{provider}/{os.path.relpath(ap, prov_dir)}"
            if arc not in indexed:
                missing.append(arc)
    log(f"coverage: {total} source files, {len(indexed)} indexed, "
        f"{len(missing)} MISSING")
    return missing


def main():
    provider, src_root, shard_dir, db_path = sys.argv[1:5]
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)

    bad = verify_content(db, shard_dir, provider)
    missing = verify_coverage(db, src_root, provider)

    for label, items in (("MISMATCH", bad), ("MISSING", missing)):
        for p in items[:10]:
            log(f"  {label}: {p}")
        if len(items) > 10:
            log(f"  ... and {len(items) - 10} more {label}")

    ok = not bad and not missing
    log("VERDICT: PASS — safe to proceed" if ok else "VERDICT: FAIL — do not delete anything")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
