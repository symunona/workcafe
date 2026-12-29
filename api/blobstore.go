package main

import (
	"database/sql"
	"io"
	"log"
	"net/http"
	"os"
	"path"
	"strings"
	"sync"
	"time"
)

// blobStore serves images out of uncompressed tar shards using an offset index,
// falling back to the raw filesystem tree for anything not (yet) packed.
//
// A tar member is just bytes at a known offset, so a hit costs one index lookup
// plus one pread -- no directory traversal, no per-image inode. The fallback is
// what makes the cutover safe: emptying the index reverts serving to files with
// no redeploy, and images added since the last pack keep working meanwhile.
type blobStore struct {
	lookup   *sql.Stmt
	shardDir string
	fallback http.Handler

	mu     sync.RWMutex
	shards map[string]*os.File // lazily opened, kept open (~180 fds at full scale)
}

// newBlobStore returns nil if no index is present, which is not an error: the
// caller then serves purely from the filesystem, exactly as before.
func newBlobStore(indexPath, shardDir string, fallback http.Handler) *blobStore {
	if _, err := os.Stat(indexPath); err != nil {
		log.Printf("blobstore: no index at %s, serving images from files only", indexPath)
		return nil
	}
	db, err := sql.Open("sqlite3", "file:"+indexPath+"?mode=ro&_busy_timeout=5000")
	if err != nil {
		log.Printf("blobstore: cannot open %s (%v), serving images from files only", indexPath, err)
		return nil
	}
	stmt, err := db.Prepare("SELECT shard, offset, size FROM blobs WHERE path = ?")
	if err != nil {
		log.Printf("blobstore: cannot prepare lookup (%v), serving images from files only", err)
		db.Close()
		return nil
	}
	var n int
	db.QueryRow("SELECT count(*) FROM blobs").Scan(&n)
	log.Printf("blobstore: %d blobs indexed, shards in %s", n, shardDir)
	return &blobStore{
		lookup:   stmt,
		shardDir: shardDir,
		fallback: fallback,
		shards:   map[string]*os.File{},
	}
}

func (b *blobStore) shard(name string) (*os.File, error) {
	b.mu.RLock()
	f, ok := b.shards[name]
	b.mu.RUnlock()
	if ok {
		return f, nil
	}
	b.mu.Lock()
	defer b.mu.Unlock()
	if f, ok := b.shards[name]; ok { // lost the race, fine
		return f, nil
	}
	f, err := os.Open(path.Join(b.shardDir, name))
	if err != nil {
		return nil, err
	}
	b.shards[name] = f
	return f, nil
}

func (b *blobStore) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	// StripPrefix has already removed "/images/"; FileServer tolerates either
	// form, so normalise only for the index lookup, whose keys are relative.
	key := strings.TrimPrefix(path.Clean("/"+r.URL.Path), "/")

	var shardName string
	var offset, size int64
	err := b.lookup.QueryRow(key).Scan(&shardName, &offset, &size)
	if err != nil {
		b.fallback.ServeHTTP(w, r) // not packed (or lookup failed) -> raw file
		return
	}
	f, err := b.shard(shardName)
	if err != nil {
		log.Printf("blobstore: shard %s unreadable (%v), falling back", shardName, err)
		b.fallback.ServeHTTP(w, r)
		return
	}
	// ServeContent gives us Content-Type from the extension, Range support and
	// conditional requests; the SectionReader confines it to this member.
	http.ServeContent(w, r, path.Base(key), time.Time{},
		io.NewSectionReader(f, offset, size))
}
