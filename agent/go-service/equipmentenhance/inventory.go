package equipmentenhance

import (
	"math"
	"slices"
)

// 卡片是 RecoGrid 在完整可见行生成的缩略图。132.5→163 秒连续三次
// 补位的图标、词条相关下限约为 .989、.973。只用于关联候选，不作唯一 ID。
func similar(a, b []int, minimum float64) bool {
	if len(a) == 0 || len(a) != len(b) {
		return false
	}
	var x, y, xx, yy, xy float64
	for i, v := range a {
		p, q := float64(v), float64(b[i])
		x += p
		y += q
		xx += p * p
		yy += q * q
		xy += p * q
	}
	n := float64(len(a))
	vx, vy := n*xx-x*x, n*yy-y*y
	return vx > 0 && vy > 0 && n*xy-x*y >= minimum*math.Sqrt(vx*vy)
}

func same(a, b cell) bool { return similar(a.Icon, b.Icon, .96) && similar(a.Stats, b.Stats, .96) }

// 只有在两张图上都能唯一定位才允许换件。
func locate(cells []cell, c cell) int {
	found := -1
	for i, other := range cells {
		if same(c, other) {
			if found >= 0 {
				return -1
			}
			found = i
		}
	}
	return found
}

func (s *batch) available(g grid, i int) bool {
	if i < 0 || i >= len(g.Cells) || locate(g.Cells, g.Cells[i]) != i {
		return false
	}
	for _, done := range s.Seen {
		if same(g.Cells[i], done) {
			return false
		}
	}
	return true
}

// 所有坐标来自返回后的新截图。原位时前进，筛选移出或出售时留在补入的格。
// 非局部变化只接受旧候选在新画面中的唯一重定位，绝不复用失效的下标。
func (s *batch) advance(g grid, sold bool) bool {
	old, i := s.View, s.Index
	if i < 0 || i >= len(old.Cells) {
		return false
	}
	target := old.Cells[i]
	// 比较前序和整段后继，包含跨行的最后一列到下一行第一列。
	shift := sold || s.Current.Enhance == 15
	if shift {
		shift = i+1 < len(old.Cells) && len(g.Cells) >= len(old.Cells)-1 &&
			slices.EqualFunc(old.Cells[:i], g.Cells[:i], same) &&
			slices.EqualFunc(old.Cells[i+1:], g.Cells[i:len(old.Cells)-1], same)
	}
	// 回到背包不代表成交。原件须消失且已有后继按原顺序补位。
	// 强化后词条可能改变，此时同图标仍在就无法排除原件。
	if sold && (!shift || slices.ContainsFunc(g.Cells, func(c cell) bool {
		return same(target, c) || s.Enhanced && similar(target.Icon, c.Icon, .96)
	})) {
		return false
	}
	stable := !sold && len(old.Cells) == len(g.Cells) &&
		slices.EqualFunc(old.Cells[:i], g.Cells[:i], same) &&
		slices.EqualFunc(old.Cells[i+1:], g.Cells[i+1:], same) &&
		(same(target, g.Cells[i]) || s.Enhanced && similar(target.Icon, g.Cells[i].Icon, .96))
	s.Seen = append(slices.Clone(s.Seen), target)
	if stable && s.Enhanced {
		s.Seen = append(s.Seen, g.Cells[i])
	}
	if sold {
		s.Sold++
	} else if s.Pending == "back" && s.Decision.Kind == "discard" {
		// 灰色出售按钮导致的保留，在确认回到背包后计入，不改变评分结论。
		s.Kept++
	}
	if s.Count >= s.Limit {
		s.Stop = "limit"
		return true
	}

	// 仅在验证前序和跨行后继后，吸收因补位而首次进入视口的末格。
	// 重排时保留原始候选顺序，每次都在新视口上重新定位，不能把原前缀或已强化件加入队列。
	if shift && len(g.Cells) == len(old.Cells) {
		tail := g.Cells[len(g.Cells)-1]
		if !slices.ContainsFunc(old.Cells, func(c cell) bool { return same(c, tail) }) && s.available(g, len(g.Cells)-1) {
			s.Queue = append(slices.Clone(s.Queue), tail)
		}
	}
	// 重排前两件相似，重排后只剩一件可见，仍无法判断是哪一件。
	if len(s.Queue) == 0 || locate(s.Queue, s.Queue[0]) != 0 {
		s.Stop = "lost"
		return true
	}
	next := locate(g.Cells, s.Queue[0])
	if !s.available(g, next) {
		s.Stop = "lost"
		return true
	}
	s.Queue = s.Queue[1:]
	s.View = g
	s.Index = next
	s.Current = equipment{}
	s.Decision = advice{}
	s.Enhanced = false
	return true
}
