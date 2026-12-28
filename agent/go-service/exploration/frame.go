package exploration

import (
	"image"
	"math"
	"strconv"
	"strings"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type box = maa.Rect

const prefix = "__Explore"
const root = "DimensionalExplorationStart"

type frame struct {
	ctx     *maa.Context
	img     image.Image
	invalid bool
}

func (f *frame) read(key string, roi ...box) *maa.RecognitionDetail {
	if f.invalid {
		return nil
	}
	name := prefix + key
	if key == "InBusinessInputClear" || key == "InNetworkDiamond" || key == "InNetworkPrompt" {
		name = key
	}
	var overrides []any
	if len(roi) > 0 {
		overrides = append(overrides, map[string]any{name: map[string]any{"roi": roi[0]}})
	}
	return f.recognize(name, overrides...)
}
func (f *frame) recognize(name string, overrides ...any) *maa.RecognitionDetail {
	if f.invalid {
		return nil
	}
	d, err := f.ctx.RunRecognition(name, f.img, overrides...)
	if err != nil || d == nil {
		f.invalid = true
		log.Error().Err(err).Str("node", name).Msg("次元探查识别失败")
		return nil
	}
	if !d.Hit {
		return nil
	}
	return d
}
func (f *frame) has(k string) bool { return f.read(k) != nil }
func (f *frame) find(k string) box {
	if d := f.read(k); d != nil {
		// A best match among multiple controls cannot establish which one
		// to click. Do not treat ambiguity as an absent reward either.
		if d.Results == nil || len(d.Results.Filtered) != 1 {
			f.invalid = true
			return box{}
		}
		return d.Box
	}
	return box{}
}
func (f *frame) all(k string, roi ...box) []box {
	return f.templateBoxes(f.read(k, roi...))
}
func (f *frame) templateBoxes(d *maa.RecognitionDetail) []box {
	if d == nil {
		return nil
	}
	if d.Results == nil {
		f.invalid = true
		return nil
	}
	var out []box
	for _, res := range d.Results.Filtered {
		a, ok := res.AsTemplateMatch()
		if !ok {
			f.invalid = true
			return nil
		}
		out = append(out, a.Box)
	}
	return out
}
func (f *frame) number(k string, roi ...box) int {
	d := f.read(k, roi...)
	if d == nil || d.Results == nil || len(d.Results.Filtered) != 1 {
		return -1
	}
	a, ok := d.Results.Filtered[0].AsOCR()
	if !ok || a.Score < .95 {
		return -1
	}
	n, err := strconv.Atoi(strings.TrimSpace(a.Text))
	if err != nil || n < 0 {
		return -1
	}
	return n
}
func center(b box) (int, int)     { return b[0] + b[2]/2, b[1] + b[3]/2 }
func point(x, y int) box          { return box{x - 2, y - 2, 4, 4} }
func inside(b box, x, y int) bool { return x >= b[0] && x < b[0]+b[2] && y >= b[1] && y < b[1]+b[3] }
func abs(i int) int {
	if i < 0 {
		return -i
	}
	return i
}
func (f *frame) rgb(x, y int) (int, int, int) {
	r, g, b, _ := f.img.At(x, y).RGBA()
	return int(r >> 8), int(g >> 8), int(b >> 8)
}
func (f *frame) light(b box) int {
	total, count := 0, 0
	for y := b[1]; y < b[1]+b[3]; y += 3 {
		for x := b[0]; x < b[0]+b[2]; x += 3 {
			r, g, v := f.rgb(x, y)
			total += r + g + v
			count += 3
		}
	}
	return total / max(1, count)
}

// 活动主按钮左侧紫色边框。灰态及模态遮罩下同样的字形不能授权提交。
func (f *frame) active() bool { return f.light(box{945, 633, 68, 50}) >= 54 }

// sample keeps a small luminance grid for comparing portraits, captions and inventory.
// It is scoped to one task. No screenshot, controller or context is retained.
type sample []byte

func (f *frame) sample(b box) sample {
	var s sample
	for y := 0; y < 12; y++ {
		for x := 0; x < 24; x++ {
			r, g, v := f.rgb(b[0]+(2*x+1)*b[2]/48, b[1]+(2*y+1)*b[3]/24)
			s = append(s, byte((r*3+g*6+v)/10))
		}
	}
	return s
}
func diff(a, b sample) int {
	if len(a) == 0 || len(a) != len(b) {
		return 255
	}
	sum := 0
	for i, v := range a {
		sum += abs(int(v) - int(b[i]))
	}
	return sum / len(a)
}
func similar(a, b sample) bool {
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
func (f *frame) forbidden(roi ...box) []box {
	var out []box
	for _, k := range []string{"Forbidden0", "Forbidden1", "Forbidden2"} {
		out = append(out, f.all(k, roi...)...)
	}
	return out
}
func (f *frame) enabled(b box) bool {
	bright := 0
	for y := b[1] + 22; y < b[1]+b[3]-12; y++ {
		for x := b[0] + 15; x < b[0]+b[2]-15; x++ {
			r, g, v := f.rgb(x, y)
			if (r*3+g*6+v)/10 >= 170 {
				bright++
			}
		}
	}
	return bright*100 >= (b[2]-30)*(b[3]-34)
}
