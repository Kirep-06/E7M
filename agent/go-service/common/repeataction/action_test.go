package repeataction

import (
	"errors"
	"testing"
	"testing/synctest"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestCheckTargets(t *testing.T) {
	recognize := func(node string) (*maa.RecognitionDetail, error) {
		switch node {
		case "error":
			return nil, errors.New("recognition failed")
		case "partial":
			return &maa.RecognitionDetail{Hit: true}, errors.New("incomplete result")
		case "nil":
			return nil, nil
		}
		return &maa.RecognitionDetail{Hit: node == "hit"}, nil
	}
	for _, tc := range []struct {
		found bool
		nodes []string
		want  observation
	}{
		{false, []string{"miss"}, satisfied},
		{false, []string{"hit"}, unsatisfied},
		{false, []string{"error"}, satisfied},
		{false, []string{"nil"}, satisfied},
		{false, []string{"partial"}, satisfied},
		{true, []string{"partial", "miss"}, unknown},
		{true, []string{"miss", "hit"}, satisfied},
		{true, []string{"error", "hit"}, satisfied},
		{true, []string{"miss", "error"}, unknown},
		{true, []string{"nil", "miss"}, unknown},
		{true, []string{"miss", "miss"}, unsatisfied},
	} {
		if got := checkTargets(tc.nodes, tc.found, recognize); got != tc.want {
			t.Errorf("found=%v nodes=%v: got %d, want %d", tc.found, tc.nodes, got, tc.want)
		}
	}
}

func TestRepeatWindows(t *testing.T) {
	for _, tc := range []struct {
		name            string
		frames          []observation
		failedAction    bool
		want            bool
		attempts, polls int
	}{
		{"no frames", []observation{unknown}, false, false, 3, 18},
		{"last frame lost", []observation{unsatisfied, unknown}, false, false, 3, 18},
		{"only final poll lost", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unknown}, false, false, 3, 18},
		{"target reached immediately", []observation{satisfied}, false, true, 1, 1},
		{"only last poll valid", []observation{unknown, unknown, unknown, unknown, unknown, unsatisfied, unknown}, false, false, 3, 18},
		{"interrupted before last", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unknown, unsatisfied}, false, false, 3, 18},
		{"missing observations allow retry", []observation{unknown, unknown, unknown, unknown, unsatisfied, unsatisfied, unknown, unknown, unknown, unknown, unknown, unsatisfied}, false, false, 3, 18},
		{"last poll success", []observation{unknown, unknown, unknown, unknown, unknown, satisfied}, false, true, 1, 6},
		{"blocked at deadline then arrived", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, interrupted, satisfied}, false, true, 1, 7},
		{"obstruction does not extend window", []observation{unsatisfied, interrupted, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, satisfied}, false, true, 2, 9},
		{"obstruction does not reset attempts", []observation{interrupted, unsatisfied}, false, false, 3, 18},
		{"network retry waits a full interval", []observation{networkResumed, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, satisfied}, false, true, 1, 7},
		{"recovery failed", []observation{unsatisfied, aborted}, false, false, 1, 2},
		{"normal exhaustion", []observation{unsatisfied}, false, false, 3, 18},
		{"recovers in window", []observation{unknown, satisfied}, false, true, 1, 2},
		{"failed action but target reached", []observation{satisfied}, true, true, 1, 1},
		{"failed action and no evidence", []observation{unknown}, true, false, 3, 18},
	} {
		t.Run(tc.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				attempts, polls := 0, 0
				act := func() (*maa.ActionDetail, error) {
					attempts++
					return &maa.ActionDetail{Success: !tc.failedAction}, nil
				}
				observe := func() observation {
					polls++
					return tc.frames[min(polls, len(tc.frames))-1]
				}
				start := time.Now()
				got := repeat("test", false, defaultRepeatCount, defaultIntervalMs*time.Millisecond, func() bool { return false }, act, observe)
				if got != tc.want || attempts != tc.attempts || polls != tc.polls || time.Since(start) != time.Duration(tc.polls)*500*time.Millisecond {
					t.Fatalf("result=%v attempts=%d polls=%d elapsed=%s", got, attempts, polls, time.Since(start))
				}
			})
		})
	}
}

func TestRepeatStops(t *testing.T) {
	for _, tc := range []struct {
		name            string
		stopAt          time.Duration
		attempts, polls int
	}{
		{"before first input", 0, 0, 0},
		{"during first wait", 250 * time.Millisecond, 1, 0},
		{"before last poll", 3 * time.Second, 1, 5},
		{"during second wait", 3250 * time.Millisecond, 2, 6},
	} {
		t.Run(tc.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				start := time.Now()
				stopping := func() bool { return time.Since(start) >= tc.stopAt }
				attempts, polls := 0, 0
				act := func() (*maa.ActionDetail, error) {
					attempts++
					return &maa.ActionDetail{Success: true}, nil
				}
				observe := func() observation {
					polls++
					return unsatisfied
				}
				if repeat("test", false, 3, 3*time.Second, stopping, act, observe) || attempts != tc.attempts || polls != tc.polls {
					t.Fatalf("attempts=%d polls=%d, want %d and %d before cancellation", attempts, polls, tc.attempts, tc.polls)
				}
			})
		})
	}
}

func TestRepeatStopDuringRecognition(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		stopped := false
		attempts := 0
		act := func() (*maa.ActionDetail, error) {
			attempts++
			return &maa.ActionDetail{Success: true}, nil
		}
		observe := func() observation {
			stopped = true
			return satisfied
		}
		if repeat("test", false, 3, 3*time.Second, func() bool { return stopped }, act, observe) || !stopped || attempts != 1 {
			t.Fatalf("stopped=%v attempts=%d, expected cancellation even with a matching frame", stopped, attempts)
		}
	})
}

func TestMaaEndPollKeepsRetryDeadline(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		start := time.Now()
		var clicks, observations []time.Duration
		ok := repeat("navigation", false, 2, 3*time.Second, func() bool { return false }, func() (*maa.ActionDetail, error) {
			clicks = append(clicks, time.Since(start))
			return &maa.ActionDetail{Success: true}, nil
		}, func() observation {
			observations = append(observations, time.Since(start))
			if len(clicks) == 2 {
				return satisfied
			}
			return unsatisfied
		})
		if !ok || len(clicks) != 2 || clicks[1] != 3*time.Second || len(observations) != 7 ||
			observations[0] != 500*time.Millisecond || observations[1] != time.Second ||
			observations[5] != 3*time.Second || observations[6] != 3500*time.Millisecond {
			t.Fatalf("clicks %v, observations %v", clicks, observations)
		}
	})
}

func TestShopFirstObservation(t *testing.T) {
	for _, name := range []string{"__SecretShopOpenRefresh", "__SecretShopBookBuy", "__SecretShopMedalBuy", "__SecretShopPointsBuy"} {
		synctest.Test(t, func(t *testing.T) {
			start := time.Now()
			var clicks, polls []time.Duration
			ok := repeatAfter(firstObservation(name, true), "shop", false, 3, 3*time.Second, func() bool { return false }, func() (*maa.ActionDetail, error) { clicks = append(clicks, time.Since(start)); return nil, nil }, func() observation {
				polls = append(polls, time.Since(start))
				if len(clicks) == 2 {
					return satisfied
				}
				return unsatisfied
			})
			if !ok || len(clicks) != 2 || clicks[1] != 3*time.Second || polls[0] != 250*time.Millisecond || polls[1] != 750*time.Millisecond || polls[len(polls)-1] != 3250*time.Millisecond {
				t.Fatalf("%s clicks %v polls %v", name, clicks, polls)
			}
		})
	}
	if firstObservation("__SecretShopBookPay", false) != 500*time.Millisecond || firstObservation("__SecretShopOpenRefresh", false) != 500*time.Millisecond || firstObservation("__ArenaNpcPick", true) != 500*time.Millisecond {
		t.Fatal("unexpected cadence change")
	}
}

func TestShopObserved(t *testing.T) {
	net := &maa.RecognitionDetail{Name: networkVisible}
	target := &maa.RecognitionDetail{Name: "dialog", Box: maa.Rect{1, 2, 3, 4}}
	d := &maa.RecognitionDetail{Algorithm: "Or", Hit: true, Box: target.Box, CombinedResult: []*maa.RecognitionDetail{net, target}}
	if !shopObserved(d, true, "dialog") || shopObserved(d, true, "other") || shopObserved(d, false, "dialog") {
		t.Fatal("wrong open result")
	}
	net.Box = target.Box
	if shopObserved(d, true, "dialog") {
		t.Fatal("network ignored")
	}
	net.Box = maa.Rect{}
	d.Hit = false
	target.Box = maa.Rect{}
	if shopObserved(d, false, "dialog") {
		t.Fatal("incomplete miss")
	}
	black := &maa.RecognitionDetail{Name: blackScreen}
	d.CombinedResult = []*maa.RecognitionDetail{net, black, target}
	if !shopObserved(d, false, "dialog") {
		t.Fatal("complete miss not accepted")
	}
	black.Box = maa.Rect{1, 2, 3, 4}
	if shopObserved(d, false, "dialog") || shopObservation("__ArenaNpcPick", true, []string{"dialog"}) != nil {
		t.Fatal("black or unrelated task")
	}
}

func TestShopLateDialogAcrossDeadline(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		const name = "__SecretShopOpenRefresh"
		start := time.Now()
		clicks, frames := 0, 0
		ok := repeatAfter(firstObservation(name, true), "shop", shopObservation(name, true, []string{"__SecretShopRefreshQuestion"}) != nil, 3, 3*time.Second, func() bool { return false }, func() (*maa.ActionDetail, error) { clicks++; return nil, nil }, func() observation {
			frames++
			if time.Since(start) >= 2700*time.Millisecond {
				return satisfied
			}
			if frames == 5 {
				time.Sleep(400 * time.Millisecond)
			} else {
				time.Sleep(100 * time.Millisecond)
			}
			return unsatisfied
		})
		if !ok || clicks != 1 || frames != 6 {
			t.Fatalf("result=%v clicks=%d frames=%d", ok, clicks, frames)
		}
	})
}

func TestShopOpenPending(t *testing.T) {
	nodes := []string{"dialog", "InLogin"}
	items := []*maa.RecognitionDetail{{Name: networkVisible}, {Name: nodes[0]}, {Name: nodes[1]}, {Name: blackScreen}}
	d := &maa.RecognitionDetail{Algorithm: "Or", CombinedResult: items}
	if !shopOpenPending(d, nodes) {
		t.Fatal("complete miss must not repeat the same frame")
	}
	if shopOpenPending(nil, nodes) || shopOpenPending(d, []string{"InLogin", "dialog"}) {
		t.Fatal("missing or reordered evidence")
	}
	for i, item := range items {
		items[i] = nil
		if shopOpenPending(d, nodes) {
			t.Fatal("missing result", i)
		}
		items[i] = item
		item.Box = maa.Rect{1, 2, 3, 4}
		if shopOpenPending(d, nodes) {
			t.Fatal("nonempty box", i)
		}
		item.Box = maa.Rect{}
	}
	d.Hit = true
	if shopOpenPending(d, nodes) {
		t.Fatal("unexpected hit")
	}
	d.Hit = false
	d.CombinedResult = items[:3]
	if shopOpenPending(d, nodes) {
		t.Fatal("black screen not evaluated")
	}
}
