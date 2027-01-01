package recogtarget

import (
	"math"
	"slices"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestWithinDrift(t *testing.T) {
	at := func(x, y int) maa.Rect { return maa.Rect{100 + x, 100 + y, 138, 49} }
	for _, tc := range []struct {
		risk  Risk
		limit int
	}{{RiskMap, 10}, {RiskNormal, 5}, {RiskSelection, 3}, {RiskIrreversible, 2}} {
		n := tc.limit
		boxes := []maa.Rect{at(0, 0), at(n, -n), at(1, -1)}
		before := slices.Clone(boxes)
		if !WithinDrift(tc.risk, boxes...) || !slices.Equal(before, boxes) {
			t.Fatalf("risk %d: inclusive boundary rejected or original boxes changed", tc.risk)
		}
		for _, bad := range [][]maa.Rect{
			{at(0, 0), at(-n-1, 0)}, {at(0, 0), at(0, n+1)},
			{at(0, 0), at(n, 0), at(n+1, 0)},
			{at(0, 0), at(0, -n), at(0, 1), at(0, 0)},
			{at(0, 0), at(1, 1), at(-n, -n)},
		} {
			if WithinDrift(tc.risk, bad...) {
				t.Fatalf("risk %d accepted drift %v", tc.risk, bad)
			}
		}
	}
}

func TestWithinDriftRejectsInvalid(t *testing.T) {
	b := maa.Rect{0, 0, 1280, 720}
	if !WithinDrift(RiskNormal, b, b) || WithinDrift(RiskNormal) || WithinDrift(RiskNormal, b) {
		t.Fatal("invalid observation count or screen boundary")
	}
	for _, risk := range []Risk{0, 1, 4, 6, 11, -1} {
		if WithinDrift(risk, b, b) {
			t.Fatalf("unknown risk %d", risk)
		}
	}
	for _, bad := range []maa.Rect{
		{-1, 0, 1280, 720}, {0, -1, 1280, 720}, {1, 0, 1280, 720}, {0, 1, 1280, 720},
		{0, 0, 0, 720}, {0, 0, 1280, -1}, {0, 0, 1281, 720}, {0, 0, 1280, 721},
		{math.MaxInt, 0, 1280, 720}, {0, 0, math.MaxInt, 720},
	} {
		if WithinDrift(RiskMap, bad, bad) {
			t.Fatalf("invalid frame %v", bad)
		}
	}
}

func TestSizeDrift(t *testing.T) {
	base := maa.Rect{218, 642, 97, 32}
	for _, risk := range []Risk{RiskMap, RiskNormal, RiskSelection, RiskIrreversible} {
		n := int(risk)
		edge := maa.Rect{218 + n, 642 - n, 97 + n, 32 - n}
		if got := CheckPosition(risk, base, edge, base); got.Reason != "" {
			t.Errorf("risk %d rejected inclusive boundary: %+v", risk, got)
		}
		for _, axis := range []int{2, 3} {
			larger, smaller := base, base
			larger[axis] += n
			smaller[axis]--
			if got := CheckPosition(risk, base, larger, smaller, base); got.Reason != "size_changed" {
				t.Errorf("risk %d axis %d missed full range: %+v", risk, axis, got)
			}
		}
	}
}

func TestPositionReasons(t *testing.T) {
	a := maa.Rect{595, 459, 90, 31}
	for _, tc := range []struct {
		reason string
		dx, dy int
		frames []maa.Rect
	}{
		{"size_changed", 1, 5, []maa.Rect{a, {596, 464, 89, 28}}},
		{"drift", 4, 2, []maa.Rect{a, {597, 461, 90, 31}, {593, 459, 90, 31}}},
		{"moving", 2, 0, []maa.Rect{a, {596, 459, 90, 31}, {597, 459, 90, 31}, a}},
		{"invalid_box", 0, 0, []maa.Rect{a, {1191, 459, 90, 31}}},
		{"", 2, 2, []maa.Rect{a, {597, 457, 90, 31}}},
	} {
		got := CheckPosition(RiskIrreversible, tc.frames...)
		if got.Reason != tc.reason || got.DX != tc.dx || got.DY != tc.dy {
			t.Errorf("%v: %+v", tc.frames, got)
		}
	}
}
