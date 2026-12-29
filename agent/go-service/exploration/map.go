package exploration

import (
	"slices"
	"time"
)

// Each arrow must own exactly one reachable icon. An unresolved prohibition
// invalidates the whole choice, even when another candidate would win.
var priority = []string{"Rest", "Battle", "Elite", "Shop", "Supply", "Event", "Boss"}

type node struct {
	kind   string
	bounds box
}

// 只缩小路线图标的搜索范围，禁止标志仍覆盖全屏，归属不明时必须停下。
// 图标最大 91×94。按箭头的中心横距和顶边纵距保留完整模板及邻近重叠框。
func routeArea(arrows []box) box {
	left, top, right, bottom := 1280, 620, 0, 60
	for _, a := range arrows {
		x, _ := center(a)
		left, right = min(left, x-22-2*91), max(right, x+22+2*91)
		top, bottom = min(top, a[1]-94), max(bottom, a[1]+45+2*94)
	}
	left, right = max(0, left), min(1280, right)
	top, bottom = max(60, top), min(620, bottom)
	return box{left, top, right - left, bottom - top}
}

func choose(arrows []box, icons []node, blocked []box) (node, bool) {
	best, _, ok := routes(arrows, icons, blocked)
	return best, ok
}
func routes(arrows []box, icons []node, blocked []box) (node, []node, bool) {
	var reachable []node
	for _, a := range arrows {
		ax, _ := center(a)
		var matches []node
		for _, n := range icons {
			x, _ := center(n.bounds)
			dy := n.bounds[1] - a[1]
			if abs(x-ax) < 22 && dy > 0 && dy < 45 {
				matches = append(matches, n)
			}
		}
		if len(matches) != 1 || slices.Contains(reachable, matches[0]) {
			return node{}, nil, false
		}
		reachable = append(reachable, matches[0])
	}
	var omit []node
	for _, b := range blocked {
		x, y := center(b)
		owners := 0
		for _, n := range reachable {
			a := n.bounds
			if inside(box{a[0] - 25, a[1] - 25, a[2] + 50, a[3] + 50}, x, y) {
				owners++
				omit = append(omit, n)
			}
		}
		if owners != 1 {
			return node{}, nil, false
		}
	}
	var best node
	for _, n := range reachable {
		if slices.Contains(omit, n) {
			continue
		}
		rank, old := slices.Index(priority, n.kind), slices.Index(priority, best.kind)
		if old < 0 || rank < old || rank == old && (n.bounds[1] < best.bounds[1] || n.bounds[1] == best.bounds[1] && n.bounds[0] < best.bounds[0]) {
			best = n
		}
	}
	return best, reachable, best.kind != ""
}
func (f *frame) route(s *journal) evidence {
	if !f.has("MapFooter") || f.has("MapBlocked") || !f.has("InBusinessInputClear") {
		return evidence{}
	}
	// Dark, almost constant patches can produce high normalized correlation.
	arrows := slices.DeleteFunc(f.all("Arrow"), func(b box) bool { return f.light(b) < 70 })
	for _, a := range f.all("ArrowBoss") {
		if f.light(a) >= 70 && !slices.ContainsFunc(arrows, func(b box) bool { return abs(a[0]-b[0]) < 15 && abs(a[1]-b[1]) < 15 }) {
			arrows = append(arrows, a)
		}
	}
	if len(arrows) == 0 {
		return evidence{}
	}
	area := routeArea(arrows)
	var icons []node
	for _, k := range priority {
		for _, b := range f.all("Node"+k, area) {
			icons = append(icons, node{k, b})
		}
	}
	if _, ok := choose(arrows, icons, nil); !ok {
		return evidence{} // 缺失或冲突的图标不可能由禁止标志消解。
	}
	// Template scores can reorder identical arrows between captures. Bind
	// every reachable icon to its owner in spatial order, including bans.
	byPosition := func(a, b box) int {
		if a[0] != b[0] {
			return a[0] - b[0]
		}
		return a[1] - b[1]
	}
	slices.SortFunc(arrows, byPosition)
	blocked := f.forbidden()
	slices.SortFunc(blocked, byPosition)
	p := routeEvidence(arrows, icons, blocked)
	if p.Kind != "" {
		*s = journal{Clears: s.Clears, Party: s.Party, Route: p.Kind}
	}
	return p
}

func routeEvidence(arrows []box, icons []node, blocked []box) evidence {
	n, reachable, ok := routes(arrows, icons, blocked)
	if !ok {
		return evidence{}
	}
	p := evidence{Box: n.bounds, Kind: n.kind, Refs: []box{n.bounds}}
	// 每帧用箭头确认唯一可达图标。箭头本身会浮动，位置复核只跟踪图标和禁行标志。
	for _, icon := range reachable {
		p.Refs = append(p.Refs, icon.bounds)
		p.Signature += icon.kind + "/"
	}
	p.Refs = append(p.Refs, blocked...)
	return p
}
func (f *frame) detail(k string, s *journal) evidence {
	if k != "Enter"+s.Route || s.Route == "" || !f.active() || !f.has("MapFooter") || f.has("Modal") {
		return evidence{}
	}
	for _, route := range priority {
		key := route + "Detail"
		if route == "Battle" {
			key = "DetailBattle"
		}
		if f.has(key) != (route == s.Route) {
			return evidence{}
		}
	}
	if s.Route == "Event" {
		s.EventStart = time.Now().Unix()
	}
	return tap(f.find("Enter"))
}
