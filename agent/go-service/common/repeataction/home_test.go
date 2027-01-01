package repeataction

import (
	"image/png"
	"os"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestHomeSignals(t *testing.T) {
	for _, tc := range []struct {
		path       string
		menu, star bool
	}{
		{"Default/Scene/HomeBackground-tavern", true, true},
		{"CN/Scene/Mail95Home", true, true},
		{"Default/Scene/ReturnTitle", false, true},
		{"CN/DimensionalExploration/Video99ReturnA", true, false},
		{"CN/Scene/Home12", false, false},
	} {
		t.Run(tc.path, func(t *testing.T) {
			f, err := os.Open("../../../../tests/E7MTestset/ADB/" + tc.path + ".png")
			if err != nil {
				t.Fatal(err)
			}
			defer f.Close()
			img, err := png.Decode(f)
			if err != nil {
				t.Fatal(err)
			}
			box, score := findHomeStar(img)
			menu := homeMenuVisible(img)
			result, hit := (&sceneHome{}).Run(nil, &maa.CustomRecognitionArg{Img: img})
			if menu != tc.menu || (score > 0.85) != tc.star || hit != (tc.menu && tc.star) {
				t.Fatalf("menu=%v score=%f hit=%v", menu, score, hit)
			}
			if hit && (box != (maa.Rect{1252, 212, 10, 9}) || result.Box != box) {
				t.Fatalf("unexpected star at %v, returned %v", box, result.Box)
			}
			if tc.path == "Default/Scene/HomeBackground-tavern" && score != 1 {
				t.Errorf("star differs from source, score=%f", score)
			}
		})
	}
}
