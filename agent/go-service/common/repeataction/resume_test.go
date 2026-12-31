package repeataction

import (
	"image"
	"strings"
	"testing"
	"testing/synctest"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestRetryReentry(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := inputPolicy{After: []string{"Destination"}, Peer: "Shop"}
		r := &inputRecord{hits: map[string]uint64{"Home": 1}}
		label := func(name, branch string) retryIdentity {
			return retrySource(&maa.RecognitionDetail{Name: name, Algorithm: "And", Hit: true, CombinedResult: []*maa.RecognitionDetail{{Name: branch}}}, name, matchedText)
		}
		source := label("Home", "Envelope")
		if source.Exact == "" || !p.reserve(r, "Home", "", 3, true) {
			t.Fatal("first")
		}
		u := p.usage(r, "Home", 3, false)
		if !u.remaining(source, time.Second).IsZero() {
			t.Fatal("missing deadline")
		}
		deadline := time.Now().Add(time.Second)
		blockedUntil := time.Now().Add(20 * time.Second)
		u.Pending = &pendingRetry{Source: source, Until: deadline.UnixNano(), BlockedUntil: blockedUntil.UnixNano()}
		if !u.save(r) {
			t.Fatal("handoff")
		}
		r.hits["Home"]++
		r.hits["Shop"]++
		time.Sleep(300 * time.Millisecond)
		u = p.usage(r, "Home", 3, true)
		if u.Sent[""] != 1 || !u.remaining(source, time.Second).Equal(deadline) || u.Pending.BlockedUntil != blockedUntil.UnixNano() {
			t.Fatal("reentry restored initial budget")
		}
		if !u.remaining(label("Home", "Replacement"), time.Second).IsZero() || !u.remaining(source, 500*time.Millisecond).IsZero() {
			t.Fatal("wrong branch or invalid clock accepted")
		}
		peer := inputPolicy{After: p.After, Peer: "Home"}
		if !peer.usage(r, "Shop", 3, true).remaining(label("Shop", "Envelope"), time.Second).IsZero() {
			t.Fatal("peer borrowed prior intent")
		}
		time.Sleep(700 * time.Millisecond)
		if !u.remaining(source, time.Second).IsZero() {
			t.Fatal("expired window restarted")
		}
		r.hits["Destination"]++
		u = p.usage(r, "Home", 3, true)
		if u.Sent[""] != 0 || u.Pending != nil {
			t.Fatal("completed request inherited old window")
		}
	})
}

func TestShopDateReentryDeadline(t *testing.T) {
	for _, resume := range []string{"__SecretShopDateExitPurchase", "__SecretShopUnconfirmedDate", "__ScenePrivateDateToSecretShop"} {
		p := inputPolicy{After: []string{"Receipt"}, Resume: resume}
		ctx := &inputRecord{hits: map[string]uint64{"Open": 1}}
		u := p.usage(ctx, "Open", 3, true)
		u.Deadlines = map[string]int64{"row": 1, "other": 2}
		if !u.reserve(ctx, "row", 3) || !u.reserve(ctx, "row", 3) {
			t.Fatal("missing first two inputs")
		}
		source := retryIdentity{Exact: "target"}
		u.Pending = &pendingRetry{Identity: "row", Source: source, BlockedUntil: 1}
		ctx.hits[resume]++
		if !p.observeReentry(ctx, u, "row", source, time.Second) {
			t.Fatal("date recovery failed")
		}
		u = p.usage(ctx, "Open", 3, false)
		var expected int64
		if resume == "__ScenePrivateDateToSecretShop" {
			expected = 1
		}
		if u == nil || u.Deadlines["row"] != expected || u.Deadlines["other"] != 2 || u.Sent["row"] != 2 ||
			u.remaining(source, time.Second).IsZero() || u.Pending.BlockedUntil != expected {
			t.Fatal("wrong deadline or count on reentry")
		}
		u.Deadlines["row"] = 3
		u.Pending.BlockedUntil = 4
		if !p.observeReentry(ctx, u, "row", source, time.Second) || u.Deadlines["row"] != 3 || u.Pending.BlockedUntil != 4 ||
			!u.reserve(ctx, "row", 3) || u.reserve(ctx, "row", 3) {
			t.Fatal("ordinary retry reset deadline or input budget")
		}
	}
}

func TestResumeObservation(t *testing.T) {
	for _, tc := range []struct {
		name      string
		remaining time.Duration
		frames    []observation
		want      observation
		reads     int
	}{
		{"expired", 0, nil, unknown, 0},
		{"too little time", 400 * time.Millisecond, []observation{unsatisfied, unsatisfied}, unknown, 2},
		{"short window success", 400 * time.Millisecond, []observation{unsatisfied, satisfied}, satisfied, 2},
		{"already reached", time.Second, []observation{satisfied}, satisfied, 1},
		{"early stable then late success", 2 * time.Second, []observation{unsatisfied, unsatisfied, unsatisfied, satisfied}, satisfied, 4},
		{"terminal success", time.Second, []observation{unsatisfied, unsatisfied, satisfied}, satisfied, 3},
		{"lost at deadline", time.Second, []observation{unsatisfied, unsatisfied, unknown}, unknown, 3},
		{"late success", time.Second, []observation{unsatisfied, satisfied}, satisfied, 2},
		{"interrupted", time.Second, []observation{unsatisfied, unknown, unsatisfied}, unknown, 3},
		{"new evidence", time.Second, []observation{unknown, unsatisfied, unsatisfied}, unsatisfied, 3},
	} {
		t.Run(tc.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				reads, stable := 0, 0
				end := time.Now().Add(tc.remaining)
				got := resumeObservation(end, 3*time.Second, func() bool { return false }, func() observation {
					f := tc.frames[reads]
					reads++
					if f == unsatisfied {
						stable++
					} else {
						stable = 0
					}
					return f
				}, func() bool { return stable >= 2 })
				if got != tc.want || reads != tc.reads || time.Now().After(end) || (got == unsatisfied && time.Now().Before(end)) {
					t.Fatalf("result=%v reads=%d", got, reads)
				}
			})
		})
	}
}

func TestResumeLastFrame(t *testing.T) {
	for _, tc := range []struct {
		name          string
		movedX, lastX int
		stop          bool
		want          observation
	}{
		{"moved then stable", 304, 304, false, unsatisfied},
		{"over limit cannot seed next sample", 320, 320, false, unknown},
		{"moving on last frame", 320, 330, false, unknown},
		{"stopped on last frame", 320, 320, true, unknown},
		{"stopped inside limit", 304, 304, true, unknown},
	} {
		t.Run(tc.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				samples := retrySamples{risk: recogtarget.RiskNormal}
				stop := false
				next := 0
				end := time.Now().Add(1200 * time.Millisecond)
				got := resumeObservation(end, 3*time.Second, func() bool { return stop }, func() observation {
					x := []int{300, 300, tc.movedX, tc.lastX}[next]
					next++
					stop = tc.stop && next == 4
					samples.record(&retryFrame{
						started: time.Now(), bounds: image.Rect(0, 0, 1280, 720),
						detail: &maa.RecognitionDetail{Name: "Tap", Hit: true, ID: int64(next), Box: maa.Rect{x, 40, 50, 20}},
					})
					return unsatisfied
				}, func() bool { return samples.fresh(3 * time.Second) })
				if got != tc.want || !time.Now().Equal(end) || next != 4 ||
					(got == unsatisfied && (samples.last == nil || !samples.started.Equal(end) || samples.last.Box[0] != tc.lastX)) {
					t.Fatalf("result=%v last=%v remaining=%v", got, samples.last, time.Until(end))
				}
			})
		})
	}
}

func TestResumeAfterNetwork(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		start := time.Now()
		const outage = 24 * time.Second
		polls := 0
		got := resumeObservation(start.Add(200*time.Millisecond), 3*time.Second, func() bool { return false }, func() observation {
			polls++
			if polls == 1 {
				time.Sleep(outage)
				return interrupted
			}
			return unsatisfied
		}, func() bool { return polls >= 3 })
		if got != unsatisfied || polls != 7 || time.Since(start) != outage+3*time.Second {
			t.Fatalf("state=%v polls=%d elapsed=%s", got, polls, time.Since(start))
		}
	})
}

func TestNetworkInputDeadline(t *testing.T) {
	if _, ok := networkInput(time.Time{})["attach"]; ok {
		t.Fatal("ordinary network retry inherited a deadline")
	}
	end := time.Now().Add(90 * time.Second)
	attach, ok := networkInput(end)["attach"].(map[string]any)
	if !ok || attach[networkDeadlineKey] != end.UnixMilli() {
		t.Fatal("startup network retry lost the stage deadline")
	}
}

func TestResumeThirdAttempt(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := inputPolicy{After: []string{}}
		r := &inputRecord{hits: map[string]uint64{"Tap": 1}}
		if !p.reserve(r, "Tap", "", 3, true) || !p.reserve(r, "Tap", "", 3, false) {
			t.Fatal("first two inputs")
		}
		u := p.usage(r, "Tap", 3, false)
		button := retryIdentity{Exact: "button"}
		u.Pending = &pendingRetry{Source: button, Until: time.Now().Add(time.Second).UnixNano()}
		if !u.save(r) {
			t.Fatal("handoff")
		}
		r.hits["Tap"]++
		u = p.usage(r, "Tap", 3, true)
		end := u.remaining(button, 3*time.Second)
		stopping := func() bool { return false }
		observe := func() observation { return unsatisfied }
		if resumeObservation(end, 3*time.Second, stopping, observe, func() bool { return true }) != unsatisfied || !time.Now().Equal(end) {
			t.Fatal("missed terminal sample")
		}
		u = p.usage(r, "Tap", 3, false)
		if u.matchesWindow(retryIdentity{Exact: "other"}, end, end) || u.matchesWindow(button, end, end.Add(-time.Millisecond)) ||
			u.matchesWindow(button, end.Add(-time.Millisecond), end) || !u.matchesWindow(button, end, time.Now()) {
			t.Fatal("wrong source, deadline or stale frame")
		}
		sent := u.Sent[""]
		ok := repeat("test", false, 3-sent, 3*time.Second, stopping, func() (*maa.ActionDetail, error) {
			if !u.reserve(r, "", 3) {
				t.Fatal("unexpected fourth attempt or failed third")
			}
			return &maa.ActionDetail{Success: true}, nil
		}, observe)
		r.hits["Tap"]++
		u = p.usage(r, "Tap", 3, true)
		if ok || u.Sent[""] != 3 || u.Pending != nil || u.reserve(r, "", 3) {
			t.Fatal("exhaustion after reentry")
		}
	})
}

// v4.1.0 不公开 OCR 结果构造器。这里提供已选中的唯一读数，空值表示不可用。
func reading(text string, x int, alternative bool) retryIdentity {
	child := &maa.RecognitionDetail{Name: "Ready", Algorithm: "OCR"}
	branch := &maa.RecognitionDetail{Name: "Choice", Algorithm: "Or", CombinedResult: []*maa.RecognitionDetail{child}}
	if alternative {
		branch.CombinedResult = []*maa.RecognitionDetail{{Name: "Other", Algorithm: "OCR"}, child}
	}
	root := &maa.RecognitionDetail{Name: "Care", Algorithm: "And", Hit: true, Box: maa.Rect{x, 20, 80, 30}, CombinedResult: []*maa.RecognitionDetail{branch}}
	return retrySource(root, "Care", func(d *maa.RecognitionDetail) string {
		if d != child {
			return ""
		}
		return text
	})
}

func TestRetryReading(t *testing.T) {
	original := reading("照料(1/3)", 10, false)
	moved := reading("照料(1/3)", 20, false)
	formatted := reading("照料（1 / 3）", 10, false)
	other := reading("照料(2/3)", 10, true)
	missing := reading("", 10, false)
	if original.Exact == "" || original != moved || original == formatted || other.Exact == "" || missing.Exact != "" {
		t.Fatal("movement, format or missing read")
	}
	changed := reading("照料(2/3)", 10, false)
	if !original.changed(changed) || !changed.changed(original) || original.changed(other) || original.changed(formatted) ||
		original.changed(missing) || missing.changed(changed) {
		t.Fatal("not a comparable reading")
	}
	invalid := &maa.RecognitionDetail{Algorithm: "OCR", Results: &maa.RecognitionResults{Best: &maa.RecognitionResult{}, Filtered: []*maa.RecognitionResult{{}, {}}}}
	if matchedText(invalid) != "" {
		t.Fatal("ambiguous OCR")
	}
}

func TestChangedReadingAcrossReentry(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		p := inputPolicy{After: []string{}}
		r := &inputRecord{hits: map[string]uint64{"Care": 1}}
		if !p.reserve(r, "Care", "", 3, true) {
			t.Fatal("first")
		}
		original := reading("照料(1/3)", 10, false)
		deadline := time.Now().Add(3 * time.Second)
		u := p.usage(r, "Care", 3, false)
		u.Pending = &pendingRetry{Source: original, Until: deadline.UnixNano()}
		if !u.save(r) || strings.Contains(r.raw, "1/3") {
			t.Fatal("anchor")
		}
		r.hits["Care"]++
		u = p.usage(r, "Care", 3, true)
		if end, changed := u.resume(reading("", 10, false), 3*time.Second); !end.IsZero() || changed {
			t.Fatal("unknown was progress")
		}
		if end, changed := u.resume(reading("照料(1/3)", 20, false), 3*time.Second); end != deadline || changed {
			t.Fatal("movement changed intent")
		}
		end, changed := u.resume(reading("照料(2/3)", 10, false), 3*time.Second)
		if !changed || !end.Equal(deadline) || !u.closeWindow(r) {
			t.Fatal("changed count")
		}
		r.hits["Care"]++
		u = p.usage(r, "Care", 3, true)
		if end, _ := u.resume(original, 3*time.Second); !end.IsZero() || u.Sent[""] != 1 || u.Pending != nil {
			t.Fatal("1→2→1 revived a pending retry")
		}
	})
}

func TestRetryReadingReverts(t *testing.T) {
	original := reading("照料(1/3)", 10, false)
	for _, tc := range []struct {
		name   string
		middle retryIdentity
		allow  bool
	}{
		{"1→2→1→1", reading("照料(2/3)", 10, false), false},
		{"unknown then stable", reading("", 10, false), true},
		{"other alternative", reading("照料(2/3)", 10, true), true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			samples := retrySamples{risk: recogtarget.RiskNormal}
			samples.reject(original, tc.middle)
			samples.reset()
			for id := int64(2); id <= 3; id++ {
				samples.record(&retryFrame{started: time.Now(), bounds: image.Rect(0, 0, 1280, 720),
					detail: &maa.RecognitionDetail{ID: id, Name: "Care", Box: maa.Rect{20, 20, 80, 30}, Hit: true}})
			}
			if samples.fresh(3*time.Second) != tc.allow {
				t.Fatal("incorrect retry permission after two stable frames")
			}
		})
	}
}
