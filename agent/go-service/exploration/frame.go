package exploration

import (
	"image"
	"strconv"
	"strings"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type box = maa.Rect

const prefix = "__Explore"
const root = "DimensionalExplorationStart"

type frameContext interface {
	RunRecognition(string, image.Image, ...any) (*maa.RecognitionDetail, error)
	GetAnchor(string) (string, error)
	SetAnchor(string, string) error
	GetHitCount(string) (uint64, error)
	GetNode(string) (*maa.Node, error)
}

type frame struct {
	ctx                 frameContext
	visual              map[string]*maa.RecognitionDetail
	img                 image.Image
	invalid             bool
	clearChecked, clear bool
	reads               recognitionCounts
	lootControl         *lootControl
}

func (f *frame) read(key string, roi ...box) *maa.RecognitionDetail {
	if f.invalid {
		return nil
	}
	name := prefix + key
	if key == "InNetworkDiamond" || key == "InNetworkPrompt" {
		name = key
	}
	if len(roi) > 0 {
		return f.recognize(name, map[string]any{name: map[string]any{"roi": roi[0]}})
	}
	// 同一回调、同一张原图，只复用固定参数的纯视觉判据。复拍始终创建新 frame。
	switch key {
	case "Modal", "LootChoice", "EventLootClose", "RankResult", "Choose", "TeamEntry", "EventContinue":
		if d, ok := f.visual[key]; ok {
			return d
		}
		d := f.recognize(name)
		if !f.invalid {
			if f.visual == nil {
				f.visual = make(map[string]*maa.RecognitionDetail)
			}
			f.visual[key] = d
		}
		return d
	}
	return f.recognize(name)
}
func (f *frame) recognize(name string, overrides ...any) *maa.RecognitionDetail {
	return f.recognizeImage(name, f.img, overrides...)
}

func (f *frame) recognizeImage(name string, img image.Image, overrides ...any) *maa.RecognitionDetail {
	if f.invalid {
		return nil
	}
	f.reads.total++
	d, err := f.ctx.RunRecognition(name, img, overrides...)
	if err != nil || d == nil {
		f.invalid = true
		log.Error().Err(err).Str("node", name).Msg("次元探查识别失败")
		return nil
	}
	switch d.Algorithm {
	case "OCR":
		f.reads.ocr++
	case "TemplateMatch":
		f.reads.templates++
	}
	if !d.Hit {
		return nil
	}
	return d
}
func (f *frame) has(k string) bool {
	return f.read(k) != nil
}

func (f *frame) inputClear() bool {
	// 仅复用本次回调同一原图上无覆盖参数的净空结果。复拍创建独立 frame。
	if !f.clearChecked && !f.invalid {
		f.clear = f.recognize("InBusinessInputBlocked") == nil && !f.invalid
		f.clearChecked = !f.invalid
	}
	return !f.invalid && f.clear
}
func (f *frame) find(k string) box {
	return f.unique(f.read(k))
}

func (f *frame) unique(d *maa.RecognitionDetail) box {
	if d != nil {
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
	if len(roi) == 0 {
		return f.templateBoxes(f.read(k))
	}
	// Every template with a caller-specified ROI has a matching Patch node.
	d, offset := f.patchMatch(k, roi[0])
	hits := f.templateBoxes(d)
	for i := range hits {
		hits[i][0] += offset.X
		hits[i][1] += offset.Y
	}
	return hits
}

// Patch nodes use the same matching parameters on the entire lossless
// crop. Keep the original path if we cannot take that exact view.
func (f *frame) patchMatch(key string, area box) (*maa.RecognitionDetail, image.Point) {
	r := image.Rect(area[0], area[1], area[0]+area[2], area[1]+area[3])
	src, ok := f.img.(*image.RGBA)
	if !ok || area[2] <= 0 || area[3] <= 0 || !r.In(src.Bounds()) {
		return f.read(key, area), image.Point{}
	}
	return f.recognizeImage(prefix+"Patch"+key, src.SubImage(r)), r.Min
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
	return pixelRGB(f.img, x, y)
}

// Avoid boxing a color for every pixel. NRGBA still needs premultiplication.
func pixelRGB(img image.Image, x, y int) (int, int, int) {
	switch src := img.(type) {
	case *image.RGBA:
		c := src.RGBAAt(x, y)
		return int(c.R), int(c.G), int(c.B)
	case *image.NRGBA:
		r, g, b, _ := src.NRGBAAt(x, y).RGBA()
		return int(r >> 8), int(g >> 8), int(b >> 8)
	}
	r, g, b, _ := img.At(x, y).RGBA()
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
	return recogtarget.LumaGrid(f.img, b)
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
func similar(a, b sample) bool { return recogtarget.Similar(a, b) }
func (f *frame) forbidden(roi ...box) []box {
	// 三组模板共用范围和阈值，合并到一次识别，仍保留所有尺寸的匹配框。
	return f.all("Forbidden", roi...)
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
