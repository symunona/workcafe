#!/usr/bin/env python3
"""
test_image_download_failure.py
==============================
Regression test for the "retired with zero images" bug.

Both image scrapers used to advance their scrape state (kakao: next_page /
status='exhausted', naver: pages_fetched / stale_count / status='exhausted')
purely from what the *API* returned, ignoring whether a single byte of image
data actually made it to disk. A dead egress, a blocked image CDN or a missing
PySocks then made every download fail while the scraper walked the whole
backlog, retiring every cafe it touched forever with nothing stored.

The fix: process_one_page raises AllDownloadsFailed when it attempted at least
one download and none succeeded, so the caller leaves the scrape state alone
(and exits after MAX_DOWNLOAD_STRIKES such pages in a row).

Self-contained: no DB, no network, no browser, writes only into a temp dir.
Never touches data/seoul/scraped.db.

Run:
    cd scraper && PYTHONPATH=lib ../venv/bin/python3 tests/test_image_download_failure.py
"""

import asyncio
import os
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, '..', 'lib'))
sys.path.insert(0, os.path.join(_HERE, '..', 'images'))

import scraper_kakao_images_v3 as kakao          # noqa: E402
import scraper_naver_images_v1 as naver          # noqa: E402

FAILURES = []


def check(name, cond):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}")
    if not cond:
        FAILURES.append(name)


class FakeDB:
    """Minimal DBClient stand-in. Records writes so we can assert none happened."""

    def __init__(self):
        self.writes = []

    def fetchval(self, sql, params=()):
        return 0 if 'COUNT' in sql.upper() else None

    def fetchone(self, sql, params=()):
        return None

    def execute(self, sql, params=()):
        self.writes.append(sql.strip().split()[0].upper())


def fake_photos(n):
    return [{'url': f'https://example.invalid/{i}.jpg', 'photo_id': str(i),
             'type': 'PHOTO', 'registered_at': ''} for i in range(n)]


# ── kakao ────────────────────────────────────────────────────────────────────

def test_kakao(tmp):
    kakao.DATA_DIR = tmp
    kakao.DELAY_BETWEEN_IMGS = 0
    dbc = FakeDB()

    print("kakao: API returns 5 photos, every download fails")
    kakao.fetch_one_page = lambda *a, **k: (fake_photos(5), 5, {}, True)
    kakao.download_bytes = lambda *a, **k: None
    raised = False
    try:
        kakao.process_one_page(dbc, None, 'kakao_test', '123', {}, 1)
    except kakao.AllDownloadsFailed:
        raised = True
    check("raises AllDownloadsFailed", raised)
    check("no DB write (scrape state untouched)", dbc.writes == [])

    print("kakao: downloads succeed → normal return, no exception")
    kakao.download_bytes = lambda *a, **k: b'\xff\xd8\xff'
    kakao.save_image = lambda data, path: (path, {'width': 1, 'height': 1, 'file_size': 3})
    dbc2 = FakeDB()
    new_dl, has_next, total = kakao.process_one_page(dbc2, None, 'kakao_test', '123', {}, 1)
    check("returns 5 downloads", new_dl == 5)
    check("writes rows + metadata", 'INSERT' in dbc2.writes and 'UPDATE' in dbc2.writes)

    print("kakao: API returns 0 photos → no exception (empty page is not a failure)")
    kakao.fetch_one_page = lambda *a, **k: ([], 0, {}, False)
    ok = True
    try:
        kakao.process_one_page(FakeDB(), None, 'kakao_test', '123', {}, 1)
    except kakao.AllDownloadsFailed:
        ok = False
    check("no false positive on empty page", ok)


# ── naver ────────────────────────────────────────────────────────────────────

def test_naver(tmp):
    naver.DATA_DIR = tmp
    dbc = FakeDB()

    async def fake_fetch_fail(*a, **k):
        return ([{'originalUrl': f'https://example.invalid/{i}.jpg', 'logId': str(i)}
                 for i in range(4)], [{'id': 'biz'}], True)

    print("naver: GraphQL returns 4 photos, every download fails")
    naver.fetch_one_page = fake_fetch_fail
    naver.download_image = lambda *a, **k: None
    raised = False
    try:
        asyncio.run(naver.process_one_page(dbc, None, None, 'naver_test', '123', {},
                                           'restaurant', '[]', set()))
    except naver.AllDownloadsFailed:
        raised = True
    check("raises AllDownloadsFailed", raised)
    check("no DB write (scrape state untouched)", dbc.writes == [])

    print("naver: downloads succeed → normal return, no exception")
    naver.download_image = lambda *a, **k: b'\xff\xd8\xff'
    naver.save_image = lambda data, path: (path, {'width': 1, 'height': 1, 'file_size': 3})
    dbc2 = FakeDB()
    new_dl, _, _, _ = asyncio.run(
        naver.process_one_page(dbc2, None, None, 'naver_test', '123', {},
                               'restaurant', '[]', set()))
    check("returns 4 downloads", new_dl == 4)
    check("writes rows + metadata", 'INSERT' in dbc2.writes and 'UPDATE' in dbc2.writes)

    print("naver: GraphQL returns 0 photos → no exception")

    async def fake_fetch_empty(*a, **k):
        return ([], [], False)

    naver.fetch_one_page = fake_fetch_empty
    ok = True
    try:
        asyncio.run(naver.process_one_page(FakeDB(), None, None, 'naver_test', '123', {},
                                           'restaurant', '[]', set()))
    except naver.AllDownloadsFailed:
        ok = False
    check("no false positive on empty page", ok)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        test_kakao(tmp)
        test_naver(tmp)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILED: {FAILURES}")
        sys.exit(1)
    print("all checks passed")


if __name__ == '__main__':
    main()
