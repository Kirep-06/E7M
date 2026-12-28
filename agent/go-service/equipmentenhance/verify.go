package equipmentenhance

import (
	"image"
	"slices"
	"strings"

	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func inputRisk(name string) recogtarget.Risk {
	switch name {
	case "EquipmentSubmit", "EquipmentSale", "EquipmentConfirm":
		return recogtarget.RiskIrreversible
	case "EquipmentSelect", "EquipmentStartItem", "EquipmentTier":
		return recogtarget.RiskSelection
	case "EquipmentAuto", "EquipmentBack", "EquipmentClosePowderRefund":
		return recogtarget.RiskNormal
	default:
		return 0
	}
}

// EquipmentGrid 的行来自当前帧，列是布局估计。用原格左沿与图标之间的
// 暗带实测横坐标，避开上下选中光效。搜索范围取图标左边距，点击容差仍由 Verify 核对。
func (f frame) selectionBox(cell maa.Rect) (maa.Rect, bool) {
	const margin = 8
	const rows = 80 - 23
	var no maa.Rect
	x, y := cell[0], cell[1]
	if cell[2] != 165 || cell[3] != 111 ||
		!image.Rect(x-margin, y, x+cell[2]+margin, y+cell[3]).In(f.img.Bounds()) {
		return no, false
	}
	// GrayBag 第三格 x=486，在 x+3、x+8 有两道亮边，x+5..7 是暗带。
	// 亮暗差及暗带上限沿用 EquipmentGrid 的 25 和 28。
	var sums [2*margin + 6]int
	for i := range sums {
		for j := 0; j < rows; j++ {
			r, g, b, _ := f.img.At(x-margin+3+i, y+23+j).RGBA()
			sums[i] += int((r + 2*g + b) >> 10)
		}
	}
	var box maa.Rect
	for i := 0; i <= 2*margin; i++ {
		dark := max(sums[i+2], sums[i+3], sums[i+4])
		if dark > 28*rows || min(sums[i], sums[i+5])-dark < 25*rows {
			continue
		}
		if box != no {
			return no, false
		}
		box = maa.Rect{x - margin + i + 27, y + 24, 42, 42}
	}
	return box, box != no
}

// 两拍各自在原批次的副本上试算，不把首拍的 Pending、队列或缓存交给末拍。
type candidate struct {
	state  batch
	header []int
	values []textMask
}

// 返粉遮罩从 y=119 起覆盖物品，保留其上方可见图标和品质部位。
// 只保留像素亮度，沿用背包同件相关性判据以适应遮罩变暗。
func (f frame) header() []int {
	pixels := make([]int, 0, (313-40-40)*(119-85))
	for y := 85; y < 119; y++ {
		for x := 40; x < 313; x++ {
			// 返粉时角标已更新。普通面板另按实际等级核实。
			if x >= 96 && x < 136 {
				continue
			}
			r, g, b, _ := f.img.At(x, y).RGBA()
			pixels = append(pixels, int((r+2*g+b)>>10))
		}
	}
	return pixels
}

// 与最近一次评分的可见文字逐字段比对。预览增量不属于当前属性。
func (f frame) panelFields() []textMask {
	return []textMask{
		f.scan(badge, image.Rect(96, 85, 136, 103), nil),
		f.scan(lettering, image.Rect(136, 104, 313, 131), nil),
		f.scan(white, image.Rect(65, 214, 306, 251), nil),
		f.scan(white, image.Rect(38, 275, 363, 374), nil),
		f.scan(orange, image.Rect(38, 275, 197, 374), nil),
		f.scan(white, image.Rect(74, 437, 312, 468), nil),
	}
}

func (s batch) panelMatches(f frame) bool {
	if a, b := f.hit("__EquipLv85") != nil, f.hit("__EquipLv88") != nil; a == b || a != (s.Current.Level == 85) {
		return false
	}
	if slices.EqualFunc(s.fields, f.panelFields(), func(x, y textMask) bool { return x.matches(y) }) {
		return true
	}
	// 文字重新渲染时按原有读数核实，不跨件继承上次结果。
	stage := f.stage(&s.cache.stage)
	if stage != s.Current.Enhance {
		return false
	}
	e := f.panel(stage, &s.cache)
	return e.Level == s.Current.Level && e.Quality == s.Current.Quality && e.Part == s.Current.Part &&
		e.Set == s.Current.Set && e.Main == s.Current.Main && slices.Equal(e.Subs, s.Current.Subs)
}

func (s batch) candidate(f frame, name string) (candidate, maa.Rect, bool) {
	c := candidate{state: s}
	box, ok := c.state.match(f, name)
	if !ok {
		return candidate{}, maa.Rect{}, false
	}
	switch name {
	case "EquipmentStartItem", "EquipmentSelect":
		if name == "EquipmentSelect" {
			// 选择的点击框来自本拍，不用上次返回时的格子作位置依据。
			cells := c.state.View.Cells
			if locate(cells, cells[s.Index]) != s.Index {
				return candidate{}, maa.Rect{}, false
			}
		}
		return c, box, true
	}
	c.header = f.header()
	if !similar(s.header, c.header, .96) {
		return candidate{}, maa.Rect{}, false
	}
	if name == "EquipmentClosePowderRefund" {
		return c, box, true
	}
	if name == "EquipmentConfirm" {
		// 141.75 秒单件出售。数量及收益须在两拍一致。
		line := f.text(white, 505, 247, 270, 37, nil)
		if strings.TrimRight(line, "?？") != "确定要出售选中的1件道具" {
			return candidate{}, maa.Rect{}, false
		}
		c.values = []textMask{f.scan(white, image.Rect(535, 387, 745, 423), nil)}
	} else {
		if !s.panelMatches(f) {
			return candidate{}, maa.Rect{}, false
		}
		if name == "EquipmentSubmit" {
			c.values = f.materialFields()
		}
	}
	return c, box, true
}

func (f frame) materialFields() []textMask {
	return []textMask{
		f.scan(lettering, image.Rect(436, 433, 794, 499), nil),
		f.scan(white, image.Rect(436, 499, 805, 523), nil),
		f.scan(white, image.Rect(597, 642, 709, 676), nil),
	}
}

func sameCandidate(a, b candidate) bool {
	if a.state.Pending != b.state.Pending || a.state.Target != b.state.Target || a.state.Index != b.state.Index {
		return false
	}
	switch a.state.Pending {
	case "enter":
		id := b.state.entry
		if !a.state.entry.matches(id.icon, id.level, id.values) {
			return false
		}
		fallthrough
	case "select":
		x, y := a.state.View, b.state.View
		return x.Selected == y.Selected && x.Matched == y.Matched && slices.EqualFunc(x.Cells, y.Cells, same)
	}
	return similar(a.header, b.header, .96) && slices.EqualFunc(a.values, b.values, func(x, y textMask) bool {
		return !x.bounds.Empty() && x.matches(y)
	})
}
