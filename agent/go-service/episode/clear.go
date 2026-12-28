package episode

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type clearArea struct{}

// The three mission marks identify the result, not the fixed dismissal
// point. Measure the five bright letter bounds in Victory.png separately.
// The original target must remain inside the middle letter on both frames.
func clearBounds(img image.Image) (maa.Rect, bool) {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return maa.Rect{}, false
	}
	var word image.Rectangle
	for i, start := range [...]int{510, 565, 620, 675, 730} {
		var glyph image.Rectangle
		for y := 426; y < 467; y++ {
			for x := start; x < start+50; x++ {
				r, g, b, _ := img.At(x, y).RGBA()
				if min(r, g, b) >= 221*257 {
					glyph = glyph.Union(image.Rect(x, y, x+1, y+1))
				}
			}
		}
		if glyph.Dy() < 21 || glyph.Min.X == start || glyph.Max.X == start+50 ||
			glyph.Min.Y == 426 || glyph.Max.Y == 467 || (i == 2 && !image.Pt(640, 446).In(glyph)) {
			return maa.Rect{}, false
		}
		word = word.Union(glyph)
	}
	return maa.Rect{word.Min.X, word.Min.Y, word.Dx(), word.Dy()}, true
}

func (*clearArea) Run(_ *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	box, ok := clearBounds(arg.Img)
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}
