package forge

import (
	"image"
	"image/color"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func pixel(img image.Image, x, y int) color.RGBA {
	if a, ok := img.(*image.RGBA); ok {
		return a.RGBAAt(x, y)
	}
	r, g, b, _ := img.At(x, y).RGBA()
	return color.RGBA{uint8(r >> 8), uint8(g >> 8), uint8(b >> 8), 255}
}

// 只比较文字明暗轮廓，避开卡片角标、技能动画和价格旁的浮动箭头。
func ink(img image.Image, x, y, w, h int, cut uint8) uint64 {
	var value uint64 = 1
	for j := y; j < y+h; j++ {
		for i := x; i < x+w; i++ {
			if pixel(img, i, j).G < cut {
				value = value*16777619 + uint64((j-y)*w+i-x+1)
			}
		}
	}
	return value
}

const pitch = 225

type page struct {
	First, Count, Target  int
	PriceTop, PriceHeight int
	Titles                [5]uint64
	Price                 uint64
}

// 相邻技能间距 225，按纵向空白分隔带定位完整卡片。每次补位后重新定位。
func firstCard(img image.Image) int {
	run := 0
	for x := 40; x < 500; x++ {
		total := 0
		for y := 412; y < 650; y += 4 {
			c := pixel(img, x, y)
			total += int(c.R) + int(c.G) + int(c.B)
		}
		if total <= 238*180 {
			run = 0
			continue
		}
		run++
		if run == 28 {
			center := x - 27 - 97
			for center < 83 {
				center += pitch
			}
			return center
		}
	}
	return 0
}

// 只采价签文字上下的底板。按金币充足的使用前提，价格文字颜色不参与选卡。
const (
	plateTop    = 614
	plateBottom = 640
	stripHeight = 3
	stripHits   = 120 // 每条 50×3，至少 80% 同色。
)

func brownPlate(r, g, b int) bool {
	return r >= 60 && r <= 125 && r-g >= 8 && r-g <= 35 && g-b >= 8 && g-b <= 35
}

func plateStrip(img image.Image, x, top int) (brown, grey int) {
	for y := top; y < top+stripHeight; y++ {
		for i := x - 25; i < x+25; i++ {
			c := pixel(img, i, y)
			r, g, b := int(c.R), int(c.G), int(c.B)
			if brownPlate(r, g, b) {
				brown++
			} else if r >= 145 && r <= 201 && max(r, g, b)-min(r, g, b) <= 15 {
				grey++
			}
		}
	}
	return brown, grey
}

func button(img image.Image, x int) (enabled, known bool) {
	upper, upperGrey := plateStrip(img, x, plateTop)
	lower, lowerGrey := plateStrip(img, x, plateBottom)
	enabled = upper >= stripHits && lower >= stripHits
	return enabled, enabled || (upperGrey >= stripHits && lowerGrey >= stripHits)
}

// 从已确认的两条底色带向外量边，避开中间的文字，保留原来的完整边界检查。
func priceBand(img image.Image, x int) (int, int) {
	inside := func(y int) bool {
		n := 0
		for i := x - 25; i < x+25; i++ {
			c := pixel(img, i, y)
			r, g, b := int(c.R), int(c.G), int(c.B)
			if brownPlate(r, g, b) {
				n++
			}
		}
		return n >= 48
	}
	top, end := plateTop, plateBottom+stripHeight
	for top > 604 && inside(top-1) {
		top--
	}
	for end < 653 && inside(end) {
		end++
	}
	if top == 604 || end == 653 {
		return 0, 0
	}
	return top, end - top
}

func (p page) priceBox() maa.Rect {
	return maa.Rect{p.Target - 25, p.PriceTop, 50, p.PriceHeight}
}

func inspect(img image.Image) page {
	p := page{First: firstCard(img)}
	if p.First == 0 {
		return page{}
	}
	for x := p.First; x <= 1195; x += pitch {
		enabled, known := button(img, x)
		if !known || p.Count >= len(p.Titles) {
			return page{}
		}
		title := ink(img, x-78, 373, 156, 24, 140)
		if title == 1 {
			return page{}
		}
		p.Titles[p.Count] = title
		p.Count++
		if enabled && p.Target == 0 {
			p.Target = x
			p.PriceTop, p.PriceHeight = priceBand(img, x)
			p.Price = ink(img, x-43, 617, 86, 23, 145)
		}
	}
	if p.Count < 4 {
		return page{}
	}
	return p
}

func (s *memory) cardCheck(name string, img image.Image, b maa.Rect) (maa.Rect, bool) {
	p := inspect(img)
	if name == "ForgeAdvanced" && p != s.Changed {
		// 价格闪动一帧不足以证明已升级。保留点击前的卡片，直到同一变化在下一帧仍然存在。
		s.Changed = p
		return b, false
	}
	if p.Count == 0 {
		return b, false
	}
	switch name {
	case "ForgeUpgradeTarget":
		return p.priceBox(), p.Target > 0 && p.PriceHeight > 0
	case "ForgeStableCards":
		same := p == s.Stable
		s.Stable = p
		return b, same
	case "ForgeAdvanced":
		old := s.Stable
		if old.Target == 0 || p.First != old.First || p == old {
			return b, false
		}
		col := (old.Target - old.First) / pitch
		if col < 0 || col >= p.Count {
			return b, false
		}
		if p.Titles[col] == old.Titles[col] && p.Target == old.Target && p.Price == old.Price {
			return b, false
		}
		s.Lost = false
		s.Stable, s.Changed = p, page{}
		return b, true
	}
	if s.Stable != p {
		// 面板在检查和点击之间自动补位，须在下一帧重新核实。
		if name == "ForgeChecked" {
			s.Stable = p
		}
		return b, false
	}

	if p.Target != 0 || name != "ForgeChecked" {
		return b, false
	}
	s.Verified = s.Gate && !s.Lost
	return b, true
}
