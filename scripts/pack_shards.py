#!/usr/bin/env python3
"""Pack a provider's image tree into uncompressed tar shards + an offset index.

Layout is preserved exactly: arcnames are the on-disk relative paths
(<provider>/<place_id>/images/img_N.jpg), which are also what local_path in
clean.db points at, so serving can look up by the same key it already uses.

Grouping is by provider then place directory, in on-disk order. A place
directory is never split across shards -- provider and place_id are immutable,
so this layout survives a re-merge (belongs_to_cafe_id is not).

Shards are uncompressed on purpose: JPEGs do not compress, and `tar -r` only
appends to uncompressed archives.

Usage: pack_shards.py <provider> <src_root> <out_dir> <blobs_db> [target_bytes]
"""
import hashlib
import io
import os
import sqlite3
import sys
import tarfile
import time

RETRIES = 5


def log(msg):
    print(f"[{time.strftime('%F %T')}] {msg}", flush=True)


def read_retry(path):
    """The Elements drive drops off the USB bus under load; don't die on it."""
    last = None
    for attempt in range(RETRIES):
        try:
            with open(path, "rb") as fh:
                return fh.read()
        except OSError as e:
            last = e
            log(f"  read failed ({e}) on {path}, retry {attempt + 1}/{RETRIES}")
            time.sleep(5 * (attempt + 1))
    raise last


def init_db(db_path):
    db = sqlite3.connect(db_path)
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS blobs (
            path   TEXT PRIMARY KEY,   -- <provider>/<place>/images/img_N.jpg
            shard  TEXT NOT NULL,
            offset INTEGER NOT NULL,   -- byte offset of the data in the shard
            size   INTEGER NOT NULL,
            sha256 TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_blobs_shard ON blobs(shard);
        CREATE TABLE IF NOT EXISTS shards (
            shard    TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            bytes    INTEGER NOT NULL,
            files    INTEGER NOT NULL,
            built_at TEXT NOT NULL
        );
    """)
    return db


def place_files(prov_dir, provider, place):
    """Every regular file under one place dir, as (abs_path, arcname)."""
    out = []
    root = os.path.join(prov_dir, place)
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in sorted(filenames):
            ap = os.path.join(dirpath, fn)
            if not os.path.isfile(ap):
                continue
            rel = os.path.relpath(ap, prov_dir)
            out.append((ap, f"{provider}/{rel}"))
    return sorted(out, key=lambda t: t[1])


def index_shard(db, shard_path, shard_name, sha_by_arc):
    """Derive offsets from the finished tar itself -- never from write-time
    bookkeeping, so the index cannot drift from the bytes on disk."""
    rows = []
    total = 0
    with tarfile.open(shard_path, "r:") as tf:
        for m in tf:
            if not m.isfile():
                continue
            rows.append((m.name, shard_name, m.offset_data, m.size,
                         sha_by_arc[m.name]))
            total += m.size
    db.executemany("INSERT OR REPLACE INTO blobs VALUES (?,?,?,?,?)", rows)
    db.commit()
    return len(rows), total


def main():
    provider, src_root, out_dir, db_path = sys.argv[1:5]
    target = int(sys.argv[5]) if len(sys.argv) > 5 else 1_500_000_000

    prov_dir = os.path.join(src_root, provider)
    os.makedirs(out_dir, exist_ok=True)
    db = init_db(db_path)

    done = {r[0] for r in db.execute(
        "SELECT shard FROM shards WHERE provider=?", (provider,))}
    # Resume and append are the same operation, tracked per file: anything
    # already indexed is skipped, whatever else is found goes into new shards.
    # Sealed shards are never reopened -- `tar -r` on a live-served file on a
    # drive that drops off the USB bus is not worth the space it would save.
    # Locality decays as appends accumulate; a compaction pass is the fix.
    packed = {r[0] for r in db.execute(
        "SELECT path FROM blobs WHERE path LIKE ?||'/%'", (provider,))}
    if packed:
        log(f"{len(done)} shard(s), {len(packed)} file(s) already indexed — "
            f"packing only what is new")

    places = sorted(os.listdir(prov_dir))
    log(f"{provider}: {len(places)} place dirs under {prov_dir}")

    shard_no = len(done)
    tar = None
    shard_name = shard_path = None
    sha_by_arc = {}
    n_files = n_places = 0
    t0 = time.time()

    def close_shard():
        nonlocal tar, n_files
        if tar is None:
            return
        tar.close()
        files, size = index_shard(db, shard_path, shard_name, sha_by_arc)
        db.execute("INSERT OR REPLACE INTO shards VALUES (?,?,?,?,datetime('now'))",
                   (shard_name, provider, os.path.getsize(shard_path), files))
        db.commit()
        log(f"  sealed {shard_name}: {files} files, "
            f"{os.path.getsize(shard_path) / 1e9:.2f} GB")
        tar = None
        sha_by_arc.clear()

    for place in places:
        todo = [(a, n) for a, n in place_files(prov_dir, provider, place)
                if n not in packed]
        if not todo:
            continue

        if tar is None:
            shard_name = f"{provider}-{shard_no:06d}.tar"
            shard_path = os.path.join(out_dir, shard_name)
            tar = tarfile.open(shard_path, "w:", format=tarfile.GNU_FORMAT)
            shard_no += 1

        for abs_path, arcname in todo:
            data = read_retry(abs_path)
            ti = tarfile.TarInfo(arcname)
            ti.size = len(data)
            ti.mtime = int(os.path.getmtime(abs_path))
            ti.mode = 0o644
            tar.addfile(ti, io.BytesIO(data))
            sha_by_arc[arcname] = hashlib.sha256(data).hexdigest()
            n_files += 1

        n_places += 1
        if tar.fileobj.tell() >= target:
            close_shard()

        if n_places % 500 == 0:
            rate = n_files / max(time.time() - t0, 1)
            log(f"  {n_places}/{len(places)} places, {n_files} files, "
                f"{rate:.0f} files/s")

    close_shard()
    log(f"done: {n_files} files from {n_places} places in "
        f"{shard_no} shards, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
