package repeataction

import (
	"errors"
	"image"
	"testing"
	"testing/synctest"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestRetryObservationCrossesDeadline(t *testing.T) {
	for _, tc := range []struct {
		name string
		last observation
		want bool
	}{
		{"result arrived", satisfied, true},
		{"last frame lost", unknown, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			synctest.Test(t, func(t *testing.T) {
				clicks, frames := 0, 0
				act := func() (*maa.ActionDetail, error) {
					clicks++
					return &maa.ActionDetail{Success: true}, nil
				}
				observe := func() observation {
					frames++
					if frames == 1 {
						time.Sleep(3500 * time.Millisecond)
						return unsatisfied
					}
					return tc.last
				}
				start := time.Now()
				got := repeat("test", false, 3, 3*time.Second, func() bool { return false }, act, observe)
				wantClicks, wantFrames, wantTime := 3, 13, 10*time.Second
				if tc.want {
					wantClicks, wantFrames, wantTime = 2, 2, 4500*time.Millisecond
				}
				if got != tc.want || clicks != wantClicks || frames != wantFrames || time.Since(start) != wantTime {
					t.Fatalf("result=%v clicks=%d frames=%d elapsed=%s", got, clicks, frames, time.Since(start))
				}
			})
		})
	}
}

func TestRetryActionPolicy(t *testing.T) {
	for _, tc := range []struct {
		action, source string
		count, want    int
	}{
		{"Click", "", 3, 1},
		{"Click", "Ready", 0, 3},
		{"Click", "Ready", 1, 1},
		{"Click", "Ready", 2, 2},
		{"Click", "Ready", 20, 3},
		{"Custom", "Ready", 3, 3},
		{"Swipe", "Ready", 3, 3},
	} {
		action, custom := tc.action, ""
		if action == "Custom" {
			action, custom = "", "ExploreVerify"
		}
		if node, ok := buildActionNode(action, custom, nil); !ok || node["type"] != tc.action {
			t.Fatal(tc.action)
		}
		if got := attemptLimit(tc.source, tc.count); got != tc.want {
			t.Errorf("%+v got %d", tc, got)
		}
	}
}

func TestRetrySelfTarget(t *testing.T) {
	for _, tc := range []struct {
		target maa.Target
		offset maa.Rect
		want   bool
	}{
		{maa.Target{}, maa.Rect{}, true},
		{maa.NewTargetBool(true), maa.Rect{}, true},
		{maa.NewTargetString("Other"), maa.Rect{}, false},
		{maa.NewTargetRect(maa.Rect{10, 20, 30, 40}), maa.Rect{}, false},
		{maa.NewTargetBool(true), maa.Rect{-1, 0, 0, 0}, false},
	} {
		node := &maa.Node{Action: &maa.Action{Param: &maa.CustomActionParam{Target: tc.target, TargetOffset: tc.offset}}}
		if selfTarget(node) != tc.want {
			t.Errorf("target=%v offset=%v", tc.target, tc.offset)
		}
	}
}

func TestRetrySourceBox(t *testing.T) {
	old := maa.Rect{377, 346, 47, 22}
	moved := maa.Rect{346, 343, 53, 27}
	panel := maa.Rect{10, 10, 600, 300}
	arg := &maa.CustomActionArg{
		CurrentTaskName: "Button", Box: old,
		RecognitionDetail: &maa.RecognitionDetail{Name: "Button", Hit: true, Box: old},
	}
	for _, tc := range []struct {
		name, source, wait string
		found              bool
	}{
		{"destination absent", "Button", "Destination", true},
		{"same button remains", "Button", "Button", false},
		{"panel is not the button", "ReadOnlyButton", "Panel", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reads := 0
			frame := retryFrame{bounds: image.Rect(0, 0, 1280, 720), source: tc.source}
			frame.recognize = func(name string) (*maa.RecognitionDetail, error) {
				if name == tc.source {
					reads++
					return &maa.RecognitionDetail{Name: name, Hit: true, Box: moved}, nil
				}
				if name != tc.wait {
					t.Fatalf("unexpected recognition %q", name)
				}
				return &maa.RecognitionDetail{Name: name, Hit: !tc.found, Box: panel}, nil
			}
			if checkTargets([]string{tc.wait}, tc.found, frame.lookup) != unsatisfied {
				t.Fatal("unexpected result")
			}
			if got, ok := frame.target(arg); !ok || got != moved || reads != 1 {
				t.Fatalf("got %v ok=%v reads=%d", got, ok, reads)
			}
		})
	}
}

func TestRetryRejectsUncertainSource(t *testing.T) {
	box := maa.Rect{10, 20, 30, 40}
	detail := func(branch string, b maa.Rect) *maa.RecognitionDetail {
		return &maa.RecognitionDetail{
			Name: "Button", Hit: true, Box: b, Algorithm: "And",
			CombinedResult: []*maa.RecognitionDetail{{Name: branch}},
		}
	}
	arg := &maa.CustomActionArg{CurrentTaskName: "Button", Box: box, RecognitionDetail: detail("Offer", box)}
	for _, tc := range []struct {
		name string
		d    *maa.RecognitionDetail
		err  error
	}{
		{"missing", nil, nil},
		{"recognition error", detail("Offer", box), errors.New("failed")},
		{"blocked or no longer actionable", &maa.RecognitionDetail{Name: "Button", Box: box}, nil},
		{"changed branch at same position", detail("Other", box), nil},
		{"wrong source", &maa.RecognitionDetail{Name: "Panel", Hit: true, Box: box}, nil},
		{"empty", detail("Offer", maa.Rect{}), nil},
		{"negative", detail("Offer", maa.Rect{-1, 0, 10, 10}), nil},
		{"outside", detail("Offer", maa.Rect{1279, 719, 2, 1}), nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			frame := retryFrame{bounds: image.Rect(0, 0, 1280, 720), source: "Button"}
			frame.recognize = func(string) (*maa.RecognitionDetail, error) { return tc.d, tc.err }
			if b, ok := frame.target(arg); ok || b != (maa.Rect{}) {
				t.Fatalf("unexpected fallback to %v", b)
			}
		})
	}
}

func TestRetryStablePair(t *testing.T) {
	s := retrySamples{risk: recogtarget.RiskNormal}
	observe := func(id int64, x int, name string, want bool) {
		t.Helper()
		d := &maa.RecognitionDetail{ID: id, Name: "Source", Hit: true, Algorithm: "And", Box: maa.Rect{x, 40, 48, 22}, CombinedResult: []*maa.RecognitionDetail{{Name: name}}}
		f := retryFrame{detail: d, bounds: image.Rect(0, 0, 1280, 720), started: time.Now()}
		s.record(&f)
		if s.fresh(time.Second) != want || (want && (s.last == nil || s.last.Box[0] != x)) {
			t.Fatalf("id=%d x=%d name=%s stable=%v", id, x, name, s.stable)
		}
	}
	observe(1, 300, "First", false)
	observe(1, 300, "First", false)
	observe(2, 310, "First", false)
	observe(3, 310, "First", true)
	observe(4, 310, "Second", false)
	observe(5, 310, "Second", false)
	observe(6, 310, "Second", true)
	s.started = time.Now().Add(-time.Second)
	if s.fresh(time.Second) {
		t.Fatal("stale target accepted")
	}
	s.reset()
	observe(7, 310, "Second", false)
	s.bounds = image.Rect(0, 0, 720, 720)
	observe(8, 310, "Second", false)
}

func TestRetryMatchedAlternative(t *testing.T) {
	missing := &maa.RecognitionDetail{Algorithm: "OCR"}
	if sameBranch(missing, missing) {
		t.Fatal("missing OCR treated as same identity")
	}
	choice := func(name string) *maa.RecognitionDetail {
		return &maa.RecognitionDetail{Algorithm: "Or", CombinedResult: []*maa.RecognitionDetail{missing, {Name: name, Algorithm: "TemplateMatch"}}}
	}
	if !sameBranch(choice("Offer"), choice("Offer")) || sameBranch(choice("Offer"), choice("Replacement")) {
		t.Fatal("expected the actual matched alternative")
	}
}

func TestRepeatRisk(t *testing.T) {
	for name, want := range map[string]recogtarget.Risk{"normal": 5, "selection": 3, "irreversible": 2, "": 0, "map": 10, "unknown": 0} {
		if got := repeatRisk(name); got != want {
			t.Errorf("%q risk %d want %d", name, got, want)
		}
	}
}

func TestRetryDrift(t *testing.T) {
	for _, tc := range []struct {
		name string
		risk string
		xs   []int
		want bool
	}{
		{"no declaration", "", []int{0, 0}, false},
		{"normal", "normal", []int{0, 5}, true},
		{"selection", "selection", []int{0, -3}, true},
		{"selection limit", "selection", []int{0, -4}, false},
		{"irreversible", "irreversible", []int{0, 2}, true},
		{"irreversible limit", "irreversible", []int{0, 3}, false},
		{"opposite extremes", "irreversible", []int{0, 2, -1}, false},
		{"moving even within limit", "normal", []int{0, 1, 2}, false},
		{"over limit not a new origin", "normal", []int{0, 6, 6}, false},
		{"independent stable segment", "normal", []int{0, 6, 8, 8}, true},
		{"movement before terminal frame", "normal", []int{0, 1, 2, 3, 4}, false},
		{"halted after movement", "normal", []int{0, 1, 2, 3, 4, 4}, true},
		{"settled after drift", "normal", []int{0, 6, 7, 8, 7}, true},
		{"return after movement", "normal", []int{0, 1, 2, 3, 4, 5}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := retrySamples{risk: repeatRisk(tc.risk)}
			for i, x := range tc.xs {
				d := &maa.RecognitionDetail{Name: "Tap", ID: int64(i + 1), Hit: true, Box: maa.Rect{300 + x, 120, 80, 26}}
				s.record(&retryFrame{detail: d, bounds: image.Rect(0, 0, 1280, 720), started: time.Now()})
			}
			if s.fresh(time.Second) != tc.want || (tc.want && s.last.Box[0] != 300+tc.xs[len(tc.xs)-1]) {
				t.Fatalf("unexpected retry evidence %v", s.boxes)
			}
		})
	}
}

func TestFixedPointLandmarks(t *testing.T) {
	s := retrySamples{risk: recogtarget.RiskNormal}
	record := func(id int64, x int) bool {
		return s.record(&retryFrame{started: time.Now(), bounds: image.Rect(0, 0, 1280, 720), detail: &maa.RecognitionDetail{ID: id, Hit: true, Name: "CloseFilter", Box: maa.Rect{960, 590, 1, 1}}, refs: []maa.Rect{{20, 20, 10, 10}, {x, 20, 10, 10}}})
	}
	if !record(1, 95) || record(2, 105) || !record(3, 105) || s.fresh(time.Second) {
		t.Fatal("fixed point hid a moving landmark")
	}
	if !record(4, 105) || !s.fresh(time.Second) {
		t.Fatal("settled landmark did not recover")
	}
}

func TestFreshObservationAfterNetworkWindow(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		clicks, frames := 0, 0
		ok := repeat("test", true, 3, 3*time.Second, func() bool { return false }, func() (*maa.ActionDetail, error) {
			clicks++
			return &maa.ActionDetail{Success: true}, nil
		}, func() observation {
			frames++
			switch frames {
			case 1:
				return networkResumed
			case 2:
				time.Sleep(3 * time.Second)
				return unsatisfied
			default:
				return satisfied
			}
		})
		if !ok || clicks != 1 || frames != 3 {
			t.Fatalf("result=%v clicks=%d frames=%d", ok, clicks, frames)
		}
	})
}

func TestOrdinaryRetryUsesCurrentFrame(t *testing.T) {
	s := retrySamples{risk: recogtarget.RiskNormal}
	for i, x := range []int{300, 340, 350} {
		d := &maa.RecognitionDetail{ID: int64(i + 1), Name: "Button", Hit: true, Box: maa.Rect{x, 40, 48, 22}}
		frame := retryFrame{detail: d, bounds: image.Rect(0, 0, 1280, 720), started: time.Now()}
		if !s.accept(&frame) || !s.fresh(time.Second) || len(s.boxes) != 0 {
			t.Fatalf("ordinary retry needs only the current hit at %d", x)
		}
	}
	if s.accept(&retryFrame{}) || s.fresh(time.Second) {
		t.Fatal("missing frame reused an earlier hit")
	}
}

func TestNavigationReusesOnlyCompleteChecks(t *testing.T) {
	for _, tc := range []struct {
		popup   string
		targets []string
		want    string
	}{
		{"InCommonPopup", []string{"InLogin", "InBusinessDateOrTitle"}, "InSceneOverlay"},
		{"InForgeCommonPopup", []string{"InBusinessDateOrTitle", "InLogin"}, "InSceneOverlay"},
		{"InCommonPopup", []string{"InLogin"}, "InBusinessInputClear"},
		{"", []string{"InLogin", "InBusinessDateOrTitle"}, "InBusinessInputClear"},
	} {
		for _, clear := range []bool{true, false} {
			got := inputClear(tc.popup, tc.targets, func(node string) (*maa.RecognitionDetail, error) {
				if node != tc.want {
					t.Fatalf("got %s, want %s", node, tc.want)
				}
				return &maa.RecognitionDetail{Hit: clear == (node == "InBusinessInputClear")}, nil
			})
			if got != clear {
				t.Fatal("wrong overlay decision")
			}
		}
	}
}

func TestShopSelectedBranch(t *testing.T) {
	const name = "__ShopEnergyToExchange"
	box := maa.Rect{60, 530, 112, 48}
	selected := &maa.RecognitionDetail{Name: name + "Selected", Box: box}
	source := &maa.RecognitionDetail{Name: name + "Source", Algorithm: "Or", CombinedResult: []*maa.RecognitionDetail{selected}}
	d := &maa.RecognitionDetail{Name: name, Hit: true, Box: box, CombinedResult: []*maa.RecognitionDetail{source}}
	fallback := func(string) (*maa.RecognitionDetail, error) { t.Fatal("repeated selected template"); return nil, nil }
	if on, valid := selectedTab(d, fallback); !valid || !on {
		t.Fatal("selected tab should stop")
	}
	selected.Box = maa.Rect{}
	source.CombinedResult = append(source.CombinedResult, &maa.RecognitionDetail{Box: box})
	if on, valid := selectedTab(d, fallback); !valid || on {
		t.Fatal("missed first branch cannot select tab")
	}
	d.CombinedResult = nil
	if _, valid := selectedTab(d, func(string) (*maa.RecognitionDetail, error) { return nil, errors.New("unavailable") }); valid {
		t.Fatal("missing branch and failed recognition")
	}
}
