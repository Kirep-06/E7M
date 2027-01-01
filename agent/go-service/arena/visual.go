// Adapted from Kangkangnice/epic7-automation@59b4f0c35e58b1d09492da4a22d38f1fe5bceeba
// games/epic7/arena.py, hero_match.py and core/supervisor.py (MIT).
package arena

import (
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type tabCheck bool

func (player tabCheck) Run(_ *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if a == nil || a.Img == nil || a.Img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil, false
	}
	p, n := highlighted(a.Img, 79), highlighted(a.Img, 179)
	if !exclusiveTab(bool(player), p, n) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: a.Roi}, true
}

// 1080p 的 115 行采样带换算为 77 行。每条扫描线最多计一次。
func highlighted(img image.Image, top int) int {
	count := 0
	for y := top; y < top+77; y++ {
		for x := 1001; x < 1010; x++ {
			r, g, b, _ := img.At(x, y).RGBA()
			if b>>8 >= 130 && int(b>>8)-int(r>>8) >= 65 && int(g>>8)-int(r>>8) >= 22 {
				count++
				break
			}
		}
	}
	return count
}

func exclusiveTab(player bool, p, n int) bool {
	if !player {
		p, n = n, p
	}
	return p >= 60 && n < 8
}

// 只保存上游 meaningful_change 实际比较的头像内区，不做英雄身份识别。
const portraitBytes = 66 * 46 * 3

func portraits(img image.Image) []byte {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil
	}
	pixels := make([]byte, 0, 12*portraitBytes)
	for _, cy := range []int{225, 354, 482} {
		for _, cx := range []int{611, 697, 779, 861} {
			for y := cy - 25; y < cy+21; y++ {
				for x := cx - 33; x < cx+33; x++ {
					r, g, b, _ := img.At(x, y).RGBA()
					pixels = append(pixels, byte(r>>8), byte(g>>8), byte(b>>8))
				}
			}
		}
	}
	return pixels
}

func changedPortraits(before, after []byte) bool {
	if len(before) != 12*portraitBytes || len(after) != len(before) {
		return false
	}
	rows := 0
	for row := range 3 {
		changed := 0
		for col := range 4 {
			start := (4*row + col) * portraitBytes
			delta := 0
			for i := start; i < start+portraitBytes; i++ {
				d := int(before[i]) - int(after[i])
				delta += max(d, -d)
			}
			if delta >= 2*portraitBytes {
				changed++
			}
		}
		if changed >= 2 {
			rows++
		}
	}
	return rows >= 2
}
