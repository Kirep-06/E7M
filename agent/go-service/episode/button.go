package episode

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// buttonText only measures the label within the preceding, already matched
// control. Neither an only_rec ROI nor a template filling its search area
// provides an observable position. Never search beyond that control.
type buttonText struct{}

func labelBounds(img image.Image, roi maa.Rect) (maa.Rect, bool) {
	x, y, w, h := roi[0], roi[1], roi[2], roi[3]
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) ||
		w <= 0 || h <= 0 || x < 0 || y < 0 || w > 1280-x || h > 720-y {
		return maa.Rect{}, false
	}
	area := image.Rect(x, y, x+w, y+h)
	if area == img.Bounds() {
		// An unresolved control must never fall back to scanning the screen.
		return maa.Rect{}, false
	}
	// skip_hint.png has a bright animated separator above blue lettering.
	// The download message and the other controls have light lettering.
	hint := roi == (maa.Rect{450, 620, 380, 70})
	if hint {
		area.Min.Y += 25
	}
	var ink image.Rectangle
	for py := area.Min.Y; py < area.Max.Y; py++ {
		for px := area.Min.X; px < area.Max.X; px++ {
			r, g, b, _ := img.At(px, py).RGBA()
			marked := min(r, g, b) > 175*257
			if hint {
				marked = b > 175*257 && g > 100*257 && r < 100*257
			}
			if marked {
				ink = ink.Union(image.Rect(px, py, px+1, py+1))
			}
		}
	}
	if ink.Empty() || ink.Dx() <= ink.Dy() || !ink.In(area.Inset(1)) || !image.Pt(x+w/2, y+h/2).In(ink) {
		return maa.Rect{}, false
	}
	return maa.Rect{ink.Min.X, ink.Min.Y, ink.Dx(), ink.Dy()}, true
}

func (*buttonText) Run(_ *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil {
		return nil, false
	}
	box, ok := labelBounds(arg.Img, arg.Roi)
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}
