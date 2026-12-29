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
		{false, []string{"error"}, unknown},
		{false, []string{"nil"}, unknown},
		{false, []string{"partial"}, unknown},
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
		{"no frames", []observation{unknown}, false, false, 1, 6},
		{"last frame lost", []observation{unsatisfied, unknown}, false, false, 1, 6},
		{"only final poll lost", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unknown}, false, false, 1, 6},
		{"target reached immediately", []observation{satisfied}, false, true, 1, 1},
		{"only last poll valid", []observation{unknown, unknown, unknown, unknown, unknown, unsatisfied, unknown}, false, false, 1, 6},
		{"interrupted before last", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unknown, unsatisfied}, false, false, 1, 6},
		{"new window needs new evidence", []observation{unknown, unknown, unknown, unknown, unsatisfied, unsatisfied, unknown, unknown, unknown, unknown, unknown, unsatisfied}, false, false, 2, 12},
		{"last poll success", []observation{unknown, unknown, unknown, unknown, unknown, satisfied}, false, true, 1, 6},
		{"blocked at deadline then arrived", []observation{unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, interrupted, satisfied}, false, true, 1, 7},
		{"recheck full window after obstruction", []observation{unsatisfied, interrupted, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, unsatisfied, satisfied}, false, true, 2, 9},
		{"obstruction does not reset attempts", []observation{interrupted, unsatisfied}, false, false, 3, 19},
		{"recovery failed", []observation{unsatisfied, aborted}, false, false, 1, 2},
		{"normal exhaustion", []observation{unsatisfied}, false, false, 3, 18},
		{"recovers in window", []observation{unknown, satisfied}, false, true, 1, 2},
		{"failed action but target reached", []observation{satisfied}, true, true, 1, 1},
		{"failed action and no evidence", []observation{unknown}, true, false, 1, 6},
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
				got := repeat("test", defaultRepeatCount, defaultIntervalMs*time.Millisecond, 500*time.Millisecond, func() bool { return false }, act, observe)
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
				if repeat("test", 3, 3*time.Second, 500*time.Millisecond, stopping, act, observe) || attempts != tc.attempts || polls != tc.polls {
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
		if repeat("test", 3, 3*time.Second, 500*time.Millisecond, func() bool { return stopped }, act, observe) || !stopped || attempts != 1 {
			t.Fatalf("stopped=%v attempts=%d, expected cancellation even with a matching frame", stopped, attempts)
		}
	})
}

func TestFirstPollDelay(t *testing.T) {
	for name, ms := range map[string]int{"normal": 200, "selection": 200, "irreversible": 250, "map": 500} {
		risk := repeatRisk(name)
		if firstPollDelay(risk, true) != time.Duration(ms)*time.Millisecond || firstPollDelay(risk, false) != 500*time.Millisecond {
			t.Fatal(name)
		}
	}
}

func TestFastNavigationPollKeepsRetryDeadline(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		start := time.Now()
		var clicks, observations []time.Duration
		ok := repeat("navigation", 2, 3*time.Second, 200*time.Millisecond, func() bool { return false }, func() (*maa.ActionDetail, error) {
			clicks = append(clicks, time.Since(start))
			return &maa.ActionDetail{Success: true}, nil
		}, func() observation {
			observations = append(observations, time.Since(start))
			if len(clicks) == 2 {
				return satisfied
			}
			return unsatisfied
		})
		if !ok || len(clicks) != 2 || clicks[1] != 3*time.Second || len(observations) != 8 ||
			observations[0] != 200*time.Millisecond || observations[1] != 700*time.Millisecond ||
			observations[6] != 3*time.Second || observations[7] != 3500*time.Millisecond {
			t.Fatalf("clicks %v, observations %v", clicks, observations)
		}
	})
}

func TestBattleReadOnlyHandoff(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		deadline := time.Now().Add(30 * time.Second)
		for _, name := range []string{"__ExploreBeginBattle", "__ExploreAuto", "__ExploreSkipStory", "__ExploreConfirmStory"} {
			if exploreRemaining(name, deadline, 30000, false) != 90000 || exploreRemaining(name, deadline, 30000, true) != 0 {
				t.Fatal(name)
			}
		}
		time.Sleep(28*time.Second + 500*time.Millisecond)
		calls := 0
		state := observeWindow(deadline, 3*time.Second, 500*time.Millisecond, unknown, func() bool { return !time.Now().Before(deadline) }, func() observation {
			calls++
			if calls == 1 {
				return interrupted
			}
			time.Sleep(1500 * time.Millisecond)
			return unknown
		})
		if state != unknown || calls != 2 {
			t.Fatal("capture crossed input deadline", state, calls)
		}
		if exploreRemaining("__ExploreAuto", deadline, 30000, true) != 59000 || exploreRemaining("__ExploreCloseLoot", deadline, 30000, true) != 0 || exploreRemaining("__ExploreBuy", deadline, 30000, true) > 0 {
			t.Fatal("late transition")
		}
		time.Sleep(59 * time.Second)
		if exploreRemaining("__ExploreAuto", deadline, 30000, true) > 0 {
			t.Fatal("renewed battle deadline")
		}
	})
}
