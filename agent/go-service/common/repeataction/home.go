// Home detection adapted from Rea1-ms/AutoEpicSeven 37c6c4b tasks/base/ui.py
// and module/base/button.py (GPL-3.0, LICENSE.AutoEpicSeven).
package repeataction

import (
	_ "embed"
	"image"
	"math"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// Y channel of Default/Scene/HomeBackground-tavern.png [1252,212,10,9].
//
//go:embed home_star.y
var homeStar string

type sceneHome struct{}

func (*sceneHome) Run(_ *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil || arg.Img == nil || arg.Img.Bounds() != image.Rect(0, 0, 1280, 720) || !homeMenuVisible(arg.Img) {
		return nil, false
	}
	b, score := findHomeStar(arg.Img)
	if score <= 0.85 {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: b}, true
}

func homeMenuVisible(img image.Image) bool {
	// Compare sums, so the mean is never rounded before the inclusive test.
	const count = 5 * 12
	dr, dg, db := -67*count, -133*count, -232*count
	for y := 18; y < 30; y++ {
		for x := 1242; x < 1247; x++ {
			r, g, b, _ := img.At(x, y).RGBA()
			dr += int(r >> 8)
			dg += int(g >> 8)
			db += int(b >> 8)
		}
	}
	return max(0, dr, dg, db)-min(0, dr, dg, db) <= 30*count
}

// OpenCV RGB2YUV Y and TM_CCOEFF_NORMED on the 48x49 search window.
func findHomeStar(img image.Image) (maa.Rect, float64) {
	const w, h = 10, 9
	const n = w * h
	var pixels [49][48]int
	for y := range pixels {
		for x := range pixels[y] {
			r, g, b, _ := img.At(1232+x, 192+y).RGBA()
			pixels[y][x] = int(((r>>8)*4899 + (g>>8)*9617 + (b>>8)*1868 + 8192) >> 14)
		}
	}
	var sumT, sqT int
	for i := 0; i < n; i++ {
		v := int(homeStar[i])
		sumT += v
		sqT += v * v
	}
	var best float64
	var box maa.Rect
	for y := 0; y <= 49-h; y++ {
		for x := 0; x <= 48-w; x++ {
			var sum, sq, dot int
			for j := 0; j < h; j++ {
				for i := 0; i < w; i++ {
					v := pixels[y+j][x+i]
					sum += v
					sq += v * v
					dot += v * int(homeStar[j*w+i])
				}
			}
			if v := n*sq - sum*sum; v > 0 {
				score := float64(n*dot-sum*sumT) / math.Sqrt(float64(v)*float64(n*sqT-sumT*sumT))
				if score > best {
					best = score
					box = maa.Rect{1232 + x, 192 + y, w, h}
				}
			}
		}
	}
	return box, best
}
