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

func choose(arrows []box, icons []node, blocked []box) (node, bool) {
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
			return node{}, false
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
			return node{}, false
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
	return best, best.kind != ""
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
	var icons []node
	for _, k := range priority {
		for _, b := range f.all("Node" + k) {
			icons = append(icons, node{k, b})
		}
	}
	n, ok := choose(arrows, icons, f.forbidden())
	if !ok {
		return evidence{}
	}
	*s = journal{Clears: s.Clears, Party: s.Party, Route: n.kind}
	return evidence{Box: n.bounds, Kind: n.kind}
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
