import type { CleanCafe } from './types'

// Persistent cache for /api/clean_cafe responses, keyed by request URL (which
// includes the snapshot name). Entries never expire, because the data is rarely
// rebuilt: bump VERSION to make every client drop what it has stored.
const VERSION = 'v1'
const ROOT = 'wc_cafe_cache:'
const PREFIX = `${ROOT}${VERSION}:`
const INDEX_KEY = `${PREFIX}__index`

// localStorage holds about 5M characters per origin and one cafe can take 240K.
// Stay below that so favorites and settings can always be written.
const MAX_CHARS = 3_500_000

// [url, size], least recently used first
type Index = [string, number][]

const inFlight = new Map<string, Promise<CleanCafe>>()

function readIndex(): Index {
  try {
    const idx = JSON.parse(localStorage.getItem(INDEX_KEY) ?? '[]')
    return Array.isArray(idx) ? idx : []
  } catch { return [] }
}

// Remove entries left by older versions
try {
  for (const k of Object.keys(localStorage)) {
    if (k.startsWith(ROOT) && !k.startsWith(PREFIX)) localStorage.removeItem(k)
  }
} catch { /* storage unavailable */ }

export function getCachedCafe(url: string): CleanCafe | null {
  try {
    const raw = localStorage.getItem(PREFIX + url)
    if (!raw) return null
    const cafe = JSON.parse(raw) as CleanCafe
    try {
      const idx = readIndex().filter(([u]) => u !== url)
      idx.push([url, raw.length])
      localStorage.setItem(INDEX_KEY, JSON.stringify(idx))
    } catch { /* recency not recorded, the entry is still usable */ }
    return cafe
  } catch { return null }
}

function store(url: string, raw: string) {
  if (raw.length > MAX_CHARS) return
  try {
    const idx = readIndex().filter(([u]) => u !== url)
    let total = idx.reduce((sum, [, size]) => sum + size, raw.length)
    const evictOldest = () => {
      const [oldUrl, size] = idx.shift()!
      localStorage.removeItem(PREFIX + oldUrl)
      total -= size
    }
    while (idx.length && total > MAX_CHARS) evictOldest()
    for (;;) {
      try {
        // Index first: a failed write then leaves a harmless index entry
        // instead of data that would never be evicted.
        localStorage.setItem(INDEX_KEY, JSON.stringify([...idx, [url, raw.length]]))
        localStorage.setItem(PREFIX + url, raw)
        return
      } catch {
        // Quota is shared with the rest of the app
        if (!idx.length) return
        evictOldest()
      }
    }
  } catch { /* storage unavailable */ }
}

/** Cached cafe details. Concurrent calls for the same URL share one request. */
export function fetchCafe(url: string): Promise<CleanCafe> {
  const cached = getCachedCafe(url)
  if (cached) return Promise.resolve(cached)
  const pending = inFlight.get(url)
  if (pending) return pending
  const request = fetch(url)
    .then(async r => {
      if (!r.ok) throw new Error(String(r.status))
      const raw = await r.text()
      const cafe = JSON.parse(raw) as CleanCafe
      if (cafe?.id) store(url, raw)
      return cafe
    })
    .finally(() => inFlight.delete(url))
  inFlight.set(url, request)
  return request
}
