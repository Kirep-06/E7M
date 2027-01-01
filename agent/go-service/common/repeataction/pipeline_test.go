package repeataction

import (
	"encoding/json"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
	"testing/synctest"
	"time"

	"e7m/agent/go-service/pkg/jsonclean"
)

// Exercise the shipped policies on reentry without business progress.
// Image recognition and the actual network prompt are covered by flow tests.
func TestPipelineRetryReentry(t *testing.T) {
	count := 0
	err := filepath.WalkDir("../../../../assets/resource/pipeline", func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if entry.IsDir() || filepath.Ext(path) != ".json" {
			return nil
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		var nodes map[string]struct {
			Action string          `json:"custom_action"`
			Param  json.RawMessage `json:"custom_action_param"`
		}
		if err := json.Unmarshal(jsonclean.Clean(data), &nodes); err != nil {
			t.Fatalf("%s: %v", path, err)
		}
		for name, node := range nodes {
			if node.Action != "RepeatUntilFoundAction" && node.Action != "RepeatUntilNotFoundAction" {
				continue
			}
			count++
			t.Run(name, func(t *testing.T) {
				var p repeatParams
				if err := json.Unmarshal(node.Param, &p); err != nil {
					t.Fatal(err)
				}
				synctest.Test(t, func(t *testing.T) { checkRetryReentry(t, name, p) })
			})
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if count == 0 {
		t.Fatal("no repeat policies found")
	}
}

func checkRetryReentry(t *testing.T, name string, p repeatParams) {
	limit := inputLimit(name)
	if p.RepeatCount > 0 {
		limit = p.RepeatCount
	}
	want := 3
	if name == loginSignIn || name == publicSignIn {
		want = 4
	}
	if name == "__ArenaRefresh" || name == "__ArenaRefreshFree" || name == "__ArenaRefreshGold" {
		want = 1
	}
	if name == "__ExploreCostReturn" {
		want = 6
	}
	if limit != want || p.After == nil || p.RetryNode == "" {
		t.Fatal("missing retry source, incorrect input limit or missing shared input policy")
	}
	window := time.Duration(p.IntervalMs) * time.Millisecond
	if window == 0 {
		window = defaultIntervalMs * time.Millisecond
	}
	identity := ""
	if p.Identity {
		identity = "same target"
	}
	source := retryIdentity{Exact: p.RetryNode}
	r := &inputRecord{hits: map[string]uint64{name: 1}}
	u := p.usage(r, name, limit, true)
	for sent := 1; sent < limit; sent++ {
		end := time.Now().Add(window)
		if u == nil || !u.reserve(r, identity, limit) || !u.rememberWindow(r, identity, source, end, time.Time{}, false) {
			t.Fatalf("input %d not recorded", sent)
		}
		time.Sleep(window / 2)
		r.hits[name]++
		u = p.usage(r, name, limit, true)
		if u == nil || !p.observeReentry(r, u, identity, source, window) || u.Sent[identity] != sent || !u.remaining(source, window).Equal(end) {
			t.Fatalf("lost count or changed deadline after input %d", sent)
		}
		time.Sleep(time.Until(end))
	}
	// The final input consumes the pending window and cannot open another.
	if !u.reserve(r, identity, limit) {
		t.Fatal("final input rejected")
	}
	r.hits[name]++
	u = p.usage(r, name, limit, true)
	if u == nil || u.Pending != nil || u.Sent[identity] != limit || u.reserve(r, identity, limit) {
		t.Fatal("exhausted request reopened on reentry")
	}
}
