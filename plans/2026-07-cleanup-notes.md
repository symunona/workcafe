# Disk cleanup 2026-07-27 — what was deleted and what was worth keeping from it

Freed ~131 GB. This file preserves the only non-obvious content from the docs that
were deleted with it (`PIPELINE_STATUS.md`, `image-merge-report.md`, `report-assets/`,
`telemetry.log`).

## Deleted

| Path | Size | Why |
|------|------|-----|
| `scraper/data/seoul` | 77 G | Stale image tree from the v0.5.1 dir split; last write 2026-04-30. Live tree is `<root>/data/seoul` (`scraper/lib/utils.py` `DATA_DIR`). |
| `data-2/seoul` | 43 G | Pre-v0.6.0 tree, incl. `cafedata.db` (renamed to `scraped.db` in v0.6.0). |
| `data/seoul/history/` | 8.8 G | 16 clean/tag snapshot DBs, 2026-04-23 → 2026-05-12, all older than the surviving backups. |
| `tmp/data_seoul_20260422_084917_backup` | 957 M | April snapshot, superseded. |
| `data/seoul/backups/pre-busan-2026-06-22/clean.db` | 3.4 G | Superseded by the newer `swapfix-20260626-103621/clean.db`. |
| `yolov8x-oiv7.pt` | 132 M | YOLO tagger removed at tag `seoul-baseline`; zero references left in the tree. |

Sampling before deletion: of 2000 random `clean.db` image rows, 33 (1.65 %) had no file
on the live disk, and only 9 of those were recoverable from the two stale trees.
Decision was to drop rather than rescue — the dataset is large enough.

Side effect fixed first: `scraper/lib/disk_check.py` computed `DATA_DIR` as
`scraper/data/seoul` (one `..` short), i.e. the *stale* tree. Deleting it would have made
`shutil.disk_usage` raise `FileNotFoundError` inside every image scraper's per-download
disk guard. Path corrected to the project-root `data/seoul`, scrapers restarted via
`just scraper-start` before the delete.

## Kept from `PIPELINE_STATUS.md` (2026-05-01, image tagging)

- **Known false positives in the ~286 k v3 tag rows**: `"latte"` matched via `"platter"`
  (~40 k bogus latte rows), `"cat"` via `"catch"` (~22 k bogus cat rows). `TAG_FILTER` in
  `scripts/tag_images_ram.py` was fixed (`platter`/`catch`/`scatter` → `None`, and
  `"building exterior"` ordered before `"exterior"`), so *new* rows are correct. The old
  rows were never cleaned — still in the DB.
- **No sentinel for zero-match images**: images that produce no tags are re-processed on
  every tagger restart (~49 k junk images × ~0.5 s GPU ≈ 7 h wasted per restart). Fix if
  restarts get frequent: write a `no_cafe_content` sentinel tag.
- **Junk-image deletion candidate query** (never executed):
  `images WHERE id NOT IN (SELECT DISTINCT image_id FROM image_tags WHERE tag != 'no_cafe_content')`.

## Kept from `image-merge-report.md` (2026-05-21, Starbucks 건대후문점 deep-dive)

Verdicts, which still frame the data-quality picture:

- **Kakao image data is fine.** Mixed CDNs (kakaocdn / daumcdn / pstatic) are not a bug —
  Kakao's photos API returns blogger-attached images hosted on Naver's `pstatic.net`.
- **Merging is fine.** Only genuinely-identical shops were merged; a bakery 40 m away was
  correctly left unmerged. No evidence of cross-cafe merge errors.
- **Google image data was bad**: ~35 % wrong-brand storefronts, ~25 % reviewer avatars —
  because `scraper_google_images_v1.py` swept the whole place-page DOM and only filtered
  the literal string `Avatar`, so the "People also search for" carousel thumbnails were
  harvested as if they belonged to the navigated place.

Status of the four follow-ups the report proposed:

1. carousel thumbnails harvested — **fixed**; the extractor now keeps only aria-labelled
   place photos and drops `/a/`,`/a-/` avatars and `role=link` carousel tiles.
2. reviewer avatars saved as place images — **fixed** with the same change.
3. kakao re-scrape duplicating `(cafe_id, local_path)` rows — **fixed** in `c021f34`
   (idempotent image rows/tags + repair of the 2026-04 duplicate damage).
4. **backfill still open**: google images scraped *before* the extractor fix were never
   re-scraped, so cafes with many google images may still carry wrong-brand photos.

## Collateral damage: 3,248 naver cafes lost their images — re-scrape pending

`data/seoul/naver/<id>` held **3,248 symlinks into `data-2/seoul/naver/<id>`** (created by the
now-deleted `scripts/data_2_merge_files.py`). Deleting `data-2` destroyed those files; ext4,
no snapshots, so they are unrecoverable.

Why the pre-delete checks missed it: `find -type f` does not traverse symlinks, so the
symlinked dirs never appeared in the file counts or `du` totals — while the DB-row existence
test `[ -f data/seoul/$rel ]` *does* follow symlinks, so the same files read as present.

Pruned 2026-07-28 (backup first: `data/seoul/backups/prune-symlinks-2026-07-28/`):

| Object | Removed |
|--------|---------|
| `clean.db` images | 421,952 rows (9.64 %) |
| `clean.db` image_tags | 1,033,985 rows |
| `scraped.db` images | 421,789 rows |
| dangling symlinks | 3,248 |

**Open work — re-scrape.** The affected cafe ids are in
`data/seoul/lost_naver_ids_2026-07-28.txt` (3,248 ids). With the image rows gone the naver
image scraper re-queues them, so `just service naver-images start` (or a targeted run over
that id list) refills them. Prune script kept at `scripts/prune_lost_naver.py`.

## Not deleted, on purpose

- `SEOUL-BASELINE-STATUS.md` — documents the `seoul-baseline` tag, the recovery point for
  the deleted `scraper/archive/` scrapers and `scripts/tag_images_yolo.py`.
- `data/seoul/backups/` — `swapfix-20260626-103621/clean.db` (newest clean.db) plus
  `pre-busan-2026-06-22/{scraped.db,englishify.db}` (only backup copies that exist).
