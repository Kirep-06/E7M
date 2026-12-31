package exploration

import "testing"

func TestStoryButtonsByLayout(t *testing.T) {
	for _, tc := range []struct {
		dx        int
		cn, other bool
	}{
		{149, false, false}, {150, true, false}, {155, true, false}, {160, true, false}, {161, false, false},
		{174, false, false}, {175, false, true}, {210, false, true}, {211, false, false},
	} {
		for _, cn := range []bool{true, false} {
			c := settings{CNLayout: cn}
			for _, dy := range []int{-13, -12, 4, 12, 13} {
				want := ((cn && tc.cn) || (!cn && tc.other)) && abs(dy) <= 12
				if c.storyButtonsAligned(box{1236, 23, 20, 30}, box{1236 - tc.dx, 23 - dy, 38, 39}) != want {
					t.Errorf("CN=%v dx=%d dy=%d want %v", cn, tc.dx, dy, want)
				}
			}
		}
	}
}

func TestHomeButtonSamplingByLayout(t *testing.T) {
	for _, name := range []string{"Video73Start", "Video73Cleared", "Video73Contract", "Video73Knight"} {
		f := readTestFrame(t, "../../../tests/E7MTestset/ADB/CN/DimensionalExploration/"+name+".png")
		want := name == "Video73Start" || name == "Video73Cleared"
		if f.homeButtonActive(settings{CNLayout: true}) != want || f.homeButtonActive(settings{}) || f.active() {
			t.Errorf("%s: unexpected light levels for CN or shared sampling", name)
		}
	}
}
