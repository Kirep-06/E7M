package repeataction

import (
	"image"
	"testing"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestNoticeRecheck(t *testing.T) {
	frame := &image.Gray{Rect: image.Rect(0, 0, 1280, 720)}
	fresh := &image.Gray{Rect: frame.Rect}
	first := &maa.CustomRecognitionResult{Box: maa.Rect{599, 508, 83, 26}, Detail: "催化剂"}
	moved := &maa.CustomRecognitionResult{Box: maa.Rect{604, 503, 88, 21}, Detail: first.Detail}
	for _, tc := range []struct {
		name             string
		initial, current *maa.CustomRecognitionResult
		next             image.Image
		stopAt           int
		want             *maa.CustomRecognitionResult
		reads, captures  int
	}{
		{"no notice", nil, moved, fresh, 0, nil, 1, 0},
		{"uncertain title", &maa.CustomRecognitionResult{Box: first.Box}, moved, fresh, 0, nil, 1, 0},
		{"fresh box", first, moved, fresh, 0, moved, 2, 1},
		{"outside normal limit", first, &maa.CustomRecognitionResult{Box: maa.Rect{599, 514, 83, 26}, Detail: first.Detail}, fresh, 0, nil, 2, 1},
		{"width outside normal limit", first, &maa.CustomRecognitionResult{Box: maa.Rect{599, 508, 77, 26}, Detail: first.Detail}, fresh, 0, nil, 2, 1},
		{"gone", first, nil, fresh, 0, nil, 2, 1},
		{"changed", first, &maa.CustomRecognitionResult{Box: first.Box, Detail: "其他"}, fresh, 0, nil, 2, 1},
		{"invalid box", first, &maa.CustomRecognitionResult{Box: maa.Rect{1279, 0, 2, 2}, Detail: first.Detail}, fresh, 0, nil, 2, 1},
		{"failed capture", first, moved, nil, 0, nil, 1, 1},
		{"size changed", first, moved, &image.Gray{Rect: image.Rect(0, 0, 720, 720)}, 0, nil, 1, 1},
		{"stop before capture", first, moved, fresh, 1, nil, 1, 0},
		{"stop after capture", first, moved, fresh, 2, nil, 1, 1},
		{"stop after recognition", first, moved, fresh, 3, nil, 2, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			reads, captures := 0, 0
			read := func(img image.Image) *maa.CustomRecognitionResult {
				reads++
				if img == frame {
					return tc.initial
				}
				if img != fresh {
					t.Fatal("unexpected image")
				}
				return tc.current
			}
			got, ok := checkNotice(frame, read, func() image.Image { captures++; return tc.next },
				func() bool { return tc.stopAt > 0 && reads+captures >= tc.stopAt })
			if got != tc.want || ok != (tc.want != nil) || reads != tc.reads || captures != tc.captures {
				t.Fatalf("got %v, hit=%v reads=%d captures=%d", got, ok, reads, captures)
			}
		})
	}
}
