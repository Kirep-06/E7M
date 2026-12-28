package equipmentenhance

import "slices"

// 背包详情已由 EquipmentGrid 与选中格核对。跨页再核图标及全部属性数值，
// 同图标不同词条的两件装备不能仅根据位置和图标认定是同件。
type itemIdentity struct {
	level  int
	icon   []int
	values []stat
}

// 沿用 EquipmentGrid 的 12×12 图标尺寸，按两页实测区域分别取块均值。
func (f frame) icon(x, y, size int) []int {
	const side = 12
	pixels := make([]int, 0, side*side)
	for i := range side {
		for j := range side {
			sum, count := 0, 0
			for row := y + i*size/side; row < y+(i+1)*size/side; row++ {
				for col := x + j*size/side; col < x+(j+1)*size/side; col++ {
					r, g, b, _ := f.img.At(col, row).RGBA()
					sum += int((r + 2*g + b) >> 10)
					count++
				}
			}
			pixels = append(pixels, sum/count)
		}
	}
	return pixels
}

func (f frame) bagIdentity() (itemIdentity, bool) {
	a, b := f.hit("__EquipBag85") != nil, f.hit("__EquipBag88") != nil
	if a == b {
		return itemIdentity{}, false
	}
	id := itemIdentity{level: 85, icon: f.icon(895, 187, 60)}
	if b {
		id.level = 88
	}
	// 详情数值区域与 EquipmentGrid::matches_values 同源。
	for i, y := range []int{341, 382, 404, 426, 448} {
		text := f.text(white, 1150, y-10, 71, 21, nil)
		if text == "" && i >= 3 {
			continue
		}
		v := valueStat("", text)
		if len(id.values) != i || v.Value <= 0 {
			return itemIdentity{}, false
		}
		id.values = append(id.values, v)
	}
	return id, true
}

func (id itemIdentity) matches(icon []int, level int, values []stat) bool {
	return id.level == level && len(id.values) >= 3 && similar(id.icon, icon, .86) &&
		slices.EqualFunc(id.values, values, func(a, b stat) bool {
			return a.Value == b.Value && a.Percent == b.Percent
		})
}
