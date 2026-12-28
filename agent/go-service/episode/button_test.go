package episode

import (
	"image/png"
	"os"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestButtonTextOnOriginalFrames(t *testing.T) {
	for _, tc := range []struct {
		name      string
		roi, want maa.Rect
	}{
		{"Support", maa.Rect{1022, 638, 128, 44}, maa.Rect{1038, 651, 82, 20}},
		{"Loading", maa.Rect{1022, 638, 128, 44}, maa.Rect{}},
		{"PowerWarning", maa.Rect{771, 507, 165, 47}, maa.Rect{814, 523, 78, 18}},
		{"Team", maa.Rect{771, 507, 165, 47}, maa.Rect{}},
		{"Story", maa.Rect{1068, 646, 106, 32}, maa.Rect{1071, 651, 83, 20}},
		{"Fight", maa.Rect{1068, 646, 106, 32}, maa.Rect{1071, 651, 82, 20}},
		{"LongStageTitle", maa.Rect{1068, 646, 106, 32}, maa.Rect{1071, 651, 82, 20}},
		{"Skip", maa.Rect{1185, 24, 70, 26}, maa.Rect{1189, 29, 38, 17}},
		{"SkipHeld", maa.Rect{1185, 24, 70, 26}, maa.Rect{1189, 29, 38, 17}},
		{"Mvp", maa.Rect{1100, 640, 135, 42}, maa.Rect{1133, 649, 40, 20}},
		{"Join", maa.Rect{599, 499, 82, 32}, maa.Rect{628, 507, 24, 17}},
		{"skip_hint", maa.Rect{450, 620, 380, 70}, maa.Rect{545, 652, 190, 17}},
		{"resource_loading", maa.Rect{502, 331, 274, 53}, maa.Rect{517, 349, 247, 22}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f, err := os.Open("../../../tests/E7MTestset/ADB/Default/EpisodePush/" + tc.name + ".png")
			if err != nil {
				t.Fatal(err)
			}
			defer f.Close()
			img, err := png.Decode(f)
			if err != nil {
				t.Fatal(err)
			}
			got, ok := labelBounds(img, tc.roi)
			if got != tc.want || ok != (tc.want != maa.Rect{}) {
				t.Fatalf("got %v hit=%v, want %v", got, ok, tc.want)
			}
			if _, hit := labelBounds(img, maa.Rect{0, 0, 1280, 720}); hit {
				t.Fatal("accepted a full-screen fallback")
			}
			if ok {
				clipped := tc.roi
				clipped[2] = got[0] + got[2] - clipped[0]
				if _, hit := labelBounds(img, clipped); hit {
					t.Fatal("accepted ink touching the right edge")
				}
			}
		})
	}
}
