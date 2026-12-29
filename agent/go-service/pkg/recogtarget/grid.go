package recogtarget

import (
	"image"
	"math"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// LumaGrid 沿用次元的 24×12 亮度采样，不保存原图。
func LumaGrid(img image.Image, b maa.Rect) []byte {
	if img == nil || b[2] <= 0 || b[3] <= 0 || !image.Rect(b[0], b[1], b[0]+b[2], b[1]+b[3]).In(img.Bounds()) {
		return nil
	}
	s := make([]byte, 0, 288)
	for y := 0; y < 12; y++ {
		for x := 0; x < 24; x++ {
			r, g, v, _ := img.At(b[0]+(2*x+1)*b[2]/48, b[1]+(2*y+1)*b[3]/24).RGBA()
			s = append(s, byte((3*(r>>8)+6*(g>>8)+(v>>8))/10))
		}
	}
	return s
}

// Similar 以归一化相关性比较结构，排除整体明暗变化。
func Similar(a, b []byte) bool {
	if len(a) == 0 || len(a) != len(b) {
		return false
	}
	var sa, sb, x, y, xy float64
	for i, p := range a {
		u, v := float64(p), float64(b[i])
		sa += u
		sb += v
		x += u * u
		y += v * v
		xy += u * v
	}
	n := float64(len(a))
	return (xy - sa*sb/n) > .8*math.Sqrt((x-sa*sa/n)*(y-sb*sb/n))
}
