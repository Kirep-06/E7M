package equipmentenhance

import (
	"bytes"
	"encoding/json"
	"image"
	"image/color"
	"regexp"
	"strconv"
	"strings"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type reader struct{}

var _ maa.CustomRecognitionRunner = &reader{}

type frame struct {
	ctx *maa.Context
	img image.Image
}

func (f frame) hit(node string) *maa.RecognitionDetail {
	d, err := f.ctx.RunRecognition(node, f.img)
	if err != nil {
		log.Warn().Err(err).Str("node", node).Msg("装备识别调用失败")
		return nil
	}
	if d == nil || !d.Hit {
		return nil
	}
	return d
}

func custom(d *maa.RecognitionDetail) string {
	if d == nil || d.Results == nil || d.Results.Best == nil {
		return ""
	}
	c, ok := d.Results.Best.AsCustom()
	if !ok || c == nil {
		return ""
	}
	return c.Detail
}

func number(s string) int {
	n, err := strconv.Atoi(s)
	if err != nil || n < 0 || n > 999999999 || strconv.Itoa(n) != s {
		return -1
	}
	return n
}

// 同一行的橙色括号在属性名后表示跳数，在数值后表示增量。只把白字现值送给评分。
type ink int

const (
	white ink = iota
	orange
	badge
	lettering
)

func (kind ink) accepts(r, g, b int) bool {
	switch kind {
	case orange:
		return r > 140 && r > g+35 && g > b+20
	case badge:
		return b > 160 && g > 180 && r > 180
	case lettering:
		return max(r, g, b) > 95 && max(r, g, b) > min(r, g, b)+40
	default:
		return min(r, g, b) > 68 && max(r, g, b)-min(r, g, b) < 50
	}
}

type textMask struct {
	kind        ink
	roi, bounds image.Rectangle
	dst         *image.RGBA
}

func newMask(kind ink, roi image.Rectangle) textMask {
	return textMask{kind: kind, roi: roi, dst: image.NewRGBA(image.Rect(0, 0, roi.Dx()+8, roi.Dy()+8))}
}

// 文字右对齐且长度可变。按实际笔画缩窄单行框，避免图标与增量并入 OCR。
func (m *textMask) put(x, y int, v uint8) {
	m.dst.SetRGBA(x, y, color.RGBA{v, v, v, 255})
	m.bounds = m.bounds.Union(image.Rect(x, y, x+1, y+1))
}

// 仅名称区同时提取橙色跳数。数值区的橙色增量不参与评分。
func (f frame) scan(kind ink, roi image.Rectangle, roll *textMask) textMask {
	m := newMask(kind, roi)
	src, _ := f.img.(*image.RGBA)
	for j := roi.Min.Y; j < roi.Max.Y; j++ {
		for i := roi.Min.X; i < roi.Max.X; i++ {
			var pixel color.RGBA
			if src != nil {
				pixel = src.RGBAAt(i, j)
			} else {
				pixel = color.RGBAModel.Convert(f.img.At(i, j)).(color.RGBA)
			}
			r, g, b := int(pixel.R), int(pixel.G), int(pixel.B)
			px, py := i-roi.Min.X+4, j-roi.Min.Y+4
			v := uint8(min(255, 2*max(r, g, b)))
			if kind.accepts(r, g, b) {
				m.put(px, py, v)
			}
			if roll != nil && orange.accepts(r, g, b) {
				roll.put(px, py, v)
			}
		}
	}
	return m
}

// 每个字段独占一个位置。只保留 Go 创建的只读分色图，不持有原截图或框架句柄。
type textRead struct {
	mask  *textMask
	value string
}

func (old *textMask) matches(m textMask) bool {
	return old != nil && old.kind == m.kind && old.roi == m.roi &&
		old.bounds == m.bounds && bytes.Equal(old.dst.Pix, m.dst.Pix)
}

type panelCache struct {
	stage, quality, main, set textRead
	names                     [4]textRead
}

func (f frame) text(kind ink, x, y, w, h int, slot *textRead) string {
	return f.read(f.scan(kind, image.Rect(x, y, x+w, y+h), nil), slot)
}

func (f frame) read(m textMask, slot *textRead) string {
	if slot != nil {
		if slot.mask.matches(m) {
			return slot.value
		}
		*slot = textRead{}
	}
	if m.bounds.Dy() < 6 || m.bounds.Dx() < 3 {
		return ""
	}
	a := m.bounds.Inset(-3)
	rec := maa.RecOCR(maa.OCRParam{ROI: maa.NewTargetRect(maa.Rect{a.Min.X, a.Min.Y, a.Dx(), a.Dy()}), OnlyRec: true, Threshold: 0.7})
	d, err := f.ctx.RunRecognitionDirect(rec.Type, rec.Param, m.dst)
	if err != nil || d == nil || !d.Hit || d.Results == nil || d.Results.Best == nil {
		return "?"
	}
	o, ok := d.Results.Best.AsOCR()
	if !ok || o == nil {
		return "?"
	}
	value := normalizeText.Replace(o.Text)
	if slot != nil && value != "" && value != "?" {
		*slot = textRead{mask: &m, value: value}
	}
	return value
}

var normalizeText = strings.NewReplacer(" ", "", "％", "%", "（", "(", "）", ")", "＋", "+")
var qualityPart = regexp.MustCompile("^(传说|英雄|稀有)(武器|头盔|铠甲|项链|戒指|鞋子)$")
var inlineRoll = regexp.MustCompile(`^([^()]+)\(([1-5])\)$`)

func valueStat(label, value string) stat {
	return stat{Name: label, Value: number(strings.TrimSuffix(value, "%")), Percent: strings.HasSuffix(value, "%")}
}

func (f frame) stage(slot *textRead) int {
	label := f.text(badge, 96, 85, 40, 18, slot)
	if label == "" {
		return 0
	}
	return number(strings.TrimPrefix(label, "+"))
}

func (f frame) panel(stage int, cache *panelCache) equipment {
	if stage < 0 || stage > 15 {
		return equipment{}
	}
	e := equipment{Enhance: stage}
	q := f.text(lettering, 136, 104, 177, 27, &cache.quality)
	// 蓝字的“稀”在 134.8 秒误读为“梯”，只接受同帧品质模板的独立证据。
	if q == "梯有鞋子" && f.hit("__EquipRare") != nil {
		q = "稀有鞋子"
	}
	if parts := qualityPart.FindStringSubmatch(q); parts != nil {
		e.Quality, e.Part = parts[1], parts[2]
	} else {
		return equipment{}
	}
	a, b := f.hit("__EquipLv85") != nil, f.hit("__EquipLv88") != nil
	if a == b {
		return equipment{}
	}
	e.Level = 85
	if b {
		e.Level = 88
	}
	main := f.text(white, 65, 214, 136, 37, &cache.main)
	if main == "" || main == "?" {
		return equipment{}
	}
	e.Main = valueStat(main, f.text(white, 219, 214, 87, 37, nil))
	if !validMain(e.Part, e.Main) {
		return equipment{}
	}
	count, rolls := e.subLayout()
	for i := 0; i < 4; i++ {
		y := 275 + 25*i
		roi := image.Rect(38, y, 197, y+24)
		rollMask := newMask(orange, roi)
		name := f.read(f.scan(white, roi, &rollMask), &cache.names[i])
		if i < count && (name == "" || name == "?") || i >= count && name != "" {
			return equipment{}
		}
		value := f.text(white, 215, y, 148, 24, nil)
		if i >= count {
			if value != "" {
				return equipment{}
			}
			continue
		}
		s := valueStat(name, value)
		if s.Value <= 0 {
			return equipment{}
		}
		roll := f.read(rollMask, nil)
		if roll != "" {
			s.Rolls = number(strings.TrimSuffix(strings.TrimPrefix(roll, "("), ")"))
		} else if parts := inlineRoll.FindStringSubmatch(name); parts != nil {
			// 从背包重新进入时，历史跳数和属性名同为灰字，如「生命值(2)」。
			s.Name = parts[1]
			s.Rolls = number(parts[2])
		}
		rolls -= s.Rolls
		if !validSub(e.Main, e.Subs, s) || rolls < 0 {
			return equipment{}
		}
		e.Subs = append(e.Subs, s)
	}
	if rolls != 0 {
		return equipment{}
	}
	set := f.text(white, 74, 437, 238, 31, &cache.set)
	if before, _, ok := strings.Cut(set, "套装"); ok {
		e.Set = before + "套装"
	}
	log.Debug().Str("quality", q).Int("stage", stage).Str("set", set).Interface("read", e).Msg("equipment panel")
	return e
}

type cell struct {
	Box         maa.Rect
	Icon, Stats []int
}
type grid struct {
	Cells    []cell
	Selected int
	Matched  bool
}

func (f frame) grid() (grid, bool) {
	var g grid
	if err := json.Unmarshal([]byte(custom(f.hit("__EquipGrid"))), &g); err != nil || len(g.Cells) == 0 {
		return g, false
	}
	log.Debug().Int("selected", g.Selected).Bool("matched", g.Matched).Msg("equipment grid")
	return g, true
}

func (f frame) bagEntry() (maa.Rect, bool) {
	enter, ok := f.box("__EquipBagPage")
	if !ok || !f.unequipped() {
		return maa.Rect{}, false
	}
	return enter, true
}

// 经验条右侧显示增量。当前 +4 选 +6 显示 +2，实际强化结果仍另读。
func previewMatches(stage, target int, label string) bool {
	return stage >= 0 && stage < 15 && target == (stage/3+1)*3 &&
		label == "+"+strconv.Itoa(target-stage)
}

func (f frame) previewButton(stage, target int) (maa.Rect, bool) {
	if f.hit("__EquipEmpty") != nil || f.hit("__EquipMenu") != nil || f.hit("__EquipPage") == nil {
		return maa.Rect{}, false
	}
	submit, ok := f.box("__EquipSubmit")
	// 上级强化石图标延伸到 y=499，只看下方数量，判断自动登记是否填入材料。
	if !ok || number(f.text(white, 446, 501, 48, 21, nil)) <= 0 {
		return maa.Rect{}, false
	}
	if !previewMatches(stage, target, f.text(badge, 752, 391, 45, 27, nil)) {
		return maa.Rect{}, false
	}
	return submit, true
}

func (*reader) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil || a.Img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return nil, false
	}
	f := frame{ctx, a.Img}
	result := &maa.CustomRecognitionResult{Box: a.Roi}
	if a.CustomRecognitionName == "EquipmentBagReady" {
		if _, ok := f.bagEntry(); !ok {
			return nil, false
		}
		g, ok := f.grid()
		if !ok || !g.Matched || g.Selected < 0 || g.Selected >= len(g.Cells) {
			return nil, false
		}
		if _, ok := f.bagIdentity(); !ok {
			return nil, false
		}
		result.Box = g.Cells[g.Selected].Box
		return result, true
	}
	if a.CustomRecognitionName == "EquipmentPreview" {
		stage := f.stage(nil)
		box, ok := f.previewButton(stage, (stage/3+1)*3)
		result.Box = box
		return result, ok
	}
	if f.hit("__EquipPage") == nil {
		return nil, false
	}
	result.Detail = advise(f.panel(f.stage(nil), &panelCache{})).Kind
	return result, result.Detail != "unknown"
}
