package recogtarget

import (
	"image"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestVerifySeries(t *testing.T) {
	type sample struct {
		who    string
		serial int
	}
	type frame struct {
		image.Rectangle
		who    string
		x      int
		hidden bool
	}
	start := &frame{image.Rect(0, 0, 1280, 720), "a", 10, false}
	fresh := func(x int, who string) *frame { return &frame{start.Rectangle, who, x, false} }
	for _, tc := range []struct {
		name   string
		frames []*frame
		stopAt int
		wantX  int
	}{
		{"no recapture", nil, 0, 0},
		{"missing capture", []*frame{nil}, 0, 0},
		{"wrong size", []*frame{{image.Rect(0, 0, 720, 1280), "a", 10, false}}, 0, 0},
		{"disabled", []*frame{{start.Rectangle, "a", 10, true}}, 0, 0},
		{"same box different object", []*frame{fresh(10, "b")}, 0, 0},
		{"changed then restored", []*frame{fresh(10, "b"), fresh(10, "a")}, 0, 0},
		{"stop after first", []*frame{fresh(12, "a")}, 1, 0},
		{"stop before commit", []*frame{fresh(12, "a")}, 2, 0},
		{"boundary latest", []*frame{fresh(12, "a")}, 0, 12},
		{"three valid", []*frame{fresh(12, "a"), fresh(11, "a")}, 0, 11},
		{"still moving", []*frame{fresh(11, "a"), fresh(12, "a")}, 0, 0},
		{"not pairwise", []*frame{fresh(8, "a"), fresh(11, "a")}, 0, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reads, captures := 0, 0
			read := func(img image.Image) (sample, maa.Rect, bool) {
				f := img.(*frame)
				reads++
				return sample{f.who, reads}, maa.Rect{f.x, 10, 12, 12}, !f.hidden
			}
			var next []func() image.Image
			for _, f := range tc.frames {
				next = append(next, func() image.Image {
					captures++
					if f == nil {
						return nil
					}
					return f
				})
			}
			got, box, ok := verifySeries(start, RiskIrreversible, read, func(a, b sample) bool { return a.who == b.who }, func() bool { return tc.stopAt > 0 && reads >= tc.stopAt }, next...)
			if tc.wantX == 0 {
				if ok || got != (sample{}) || box != (maa.Rect{}) || tc.stopAt == 1 && captures > 0 || tc.name == "changed then restored" && captures > 1 {
					t.Fatalf("leaked candidate: %+v %v %v %d", got, box, ok, captures)
				}
			} else if !ok || got.serial != len(next)+1 || box != (maa.Rect{tc.wantX, 10, 12, 12}) {
				t.Fatalf("wrong final sample: %+v %v", got, box)
			}
		})
	}
}
