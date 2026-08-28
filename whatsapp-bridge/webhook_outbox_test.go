package main

import (
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

// setupOutboxStore builds a MessageStore backed by a temp SQLite DB and wires it
// as the package-level webhookStore for the flusher functions to use.
func setupOutboxStore(t *testing.T) *MessageStore {
	t.Helper()
	store, err := NewMessageStore(t.TempDir())
	if err != nil {
		t.Fatalf("NewMessageStore: %v", err)
	}
	t.Cleanup(func() {
		store.Close()
		webhookStore = nil
	})
	webhookStore = store
	return store
}

func countOutbox(t *testing.T, store *MessageStore) int {
	t.Helper()
	var n int
	if err := store.db.QueryRow(`SELECT COUNT(*) FROM webhook_outbox`).Scan(&n); err != nil {
		t.Fatalf("count outbox: %v", err)
	}
	return n
}

// TestWebhookSurvivesBackendDowntime is the core guarantee: an event enqueued
// while the backend is DOWN is persisted (not lost) and delivered once the
// backend comes back — the kill-restart property.
func TestWebhookSurvivesBackendDowntime(t *testing.T) {
	store := setupOutboxStore(t)

	// Phase 1 — backend DOWN: server returns 503.
	var up atomic.Bool
	var hits atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if !up.Load() {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	emitWebhook(srv.URL, "message.received", map[string]interface{}{"id": "msg-1"})
	if got := countOutbox(t, store); got != 1 {
		t.Fatalf("after enqueue, want 1 row, got %d", got)
	}

	// Flush while down — row must remain (attempts incremented), NOT dropped.
	flushDueWebhooks()
	if got := countOutbox(t, store); got != 1 {
		t.Fatalf("after failed flush, message must persist; want 1 row, got %d", got)
	}
	var attempts int
	var nextAt int64
	if err := store.db.QueryRow(`SELECT attempts, next_attempt_at FROM webhook_outbox WHERE id=1`).Scan(&attempts, &nextAt); err != nil {
		t.Fatalf("read attempts: %v", err)
	}
	if attempts != 1 {
		t.Fatalf("want attempts=1 after one failed flush, got %d", attempts)
	}
	if nextAt <= time.Now().Unix() {
		t.Fatalf("backoff not scheduled: next_attempt_at=%d is not in the future", nextAt)
	}

	// Phase 2 — backend UP: clear the backoff (as if it elapsed) and flush.
	up.Store(true)
	store.db.Exec(`UPDATE webhook_outbox SET next_attempt_at = 0`)
	flushDueWebhooks()
	if got := countOutbox(t, store); got != 0 {
		t.Fatalf("after backend recovery, row must be delivered+deleted; want 0 rows, got %d", got)
	}
	if hits.Load() < 2 {
		t.Fatalf("expected at least 2 delivery attempts (down + up), got %d", hits.Load())
	}
}

// TestWebhookHappyPathDeliversAndClears verifies a healthy backend drains the
// outbox to empty on the first flush.
func TestWebhookHappyPathDeliversAndClears(t *testing.T) {
	store := setupOutboxStore(t)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	for i := 0; i < 3; i++ {
		emitWebhook(srv.URL, "message.received", map[string]interface{}{"n": i})
	}
	if got := countOutbox(t, store); got != 3 {
		t.Fatalf("want 3 enqueued, got %d", got)
	}
	flushDueWebhooks()
	if got := countOutbox(t, store); got != 0 {
		t.Fatalf("healthy backend should clear outbox; want 0, got %d", got)
	}
}

// TestWebhookDropsAfterMaxAge verifies rows older than webhookMaxAge are dropped
// so a permanently-dead backend can't grow the outbox without bound.
func TestWebhookDropsAfterMaxAge(t *testing.T) {
	store := setupOutboxStore(t)
	// Insert a row created well beyond the max age, due now.
	stale := time.Now().Add(-webhookMaxAge - time.Hour).Unix()
	if _, err := store.db.Exec(
		`INSERT INTO webhook_outbox (event, url, payload, attempts, next_attempt_at, created_at)
		 VALUES ('message.received', 'http://127.0.0.1:0/never', '{}', 500, 0, ?)`, stale,
	); err != nil {
		t.Fatalf("insert stale: %v", err)
	}
	flushDueWebhooks()
	if got := countOutbox(t, store); got != 0 {
		t.Fatalf("stale row should be dropped; want 0, got %d", got)
	}
}
