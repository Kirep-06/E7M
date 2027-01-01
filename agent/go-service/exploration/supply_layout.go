// Supply menu geometry and color rules adapted from pelierze/EAB 7d08d2e,
// src/chaos/noncombat.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import _ "embed"

// At each non-excluded perimeter pixel, store the active and inactive RGB
// triplets from NodeObserver.templates (supply_loot, supply_option_disabled).
// Both use the same exclusions in node_layout.json. No text is compared.
//
//go:embed supply_edges.rgb
var supplyEdges string

const (
	menuW      = 330
	menuH      = 94
	menuPad    = 16
	menuStride = menuW + 2*menuPad
	menuRows   = menuH + 2*menuPad
)

// The two 18px corners on each side are mirrored vertically. The bounds are
// the rasterized round ends of EAB's 1px outline, not a solid rectangle.
var menuOutline = func() [5][]int {
	var parts [5][]int
	left := [][2]int{{15, 17}, {12, 14}, {10, 11}, {8, 9}, {7, 7}, {6, 6}, {5, 5}, {4, 4}, {4, 4}, {3, 3}, {3, 3}, {3, 3}, {2, 2}, {2, 2}, {2, 2}, {2, 2}}
	right := [][2]int{{14, 17}, {11, 13}, {9, 10}, {8, 8}, {7, 7}, {6, 6}, {5, 5}, {5, 5}, {4, 4}, {4, 4}, {3, 3}, {3, 3}, {3, 3}, {2, 2}, {2, 2}, {2, 2}}
	for side, rows := range [][][2]int{left, right} {
		for row, ends := range rows {
			for x := ends[0]; x <= ends[1]; x++ {
				col := x
				if side == 1 {
					col = menuW - 1 - x
				}
				parts[side] = append(parts[side], (row+2)*menuStride+col)
				parts[side+2] = append(parts[side+2], (menuH-3-row)*menuStride+col)
			}
		}
	}
	for x := 18; x < menuW-18; x++ {
		parts[4] = append(parts[4], 2*menuStride+x, (menuH-3)*menuStride+x)
	}
	for y := 18; y < menuH-18; y++ {
		parts[4] = append(parts[4], y*menuStride+2)
		if y < 30 || y >= 66 { // ignore the sparkle
			parts[4] = append(parts[4], y*menuStride+menuW-3)
		}
	}
	return parts
}()

// Canny (3x3 Sobel, L1, 20/50) and 5x5 dilation on the padded row only.
// Keep the Go agent independent of a platform-specific OpenCV runtime.
func (f *frame) menuEdges(x0, y0 int) []bool {
	return f.cannyEdges(x0, y0, menuStride, menuRows, 20, 50, 2)
}

func (f *frame) cannyEdges(x0, y0, w, h, low, high, dilation int) []bool {
	gray := make([]int, w*h)
	for y := range h {
		for x := range w {
			r, g, b := f.rgb(x0+x, y0+y)
			gray[y*w+x] = (9798*r + 19235*g + 3735*b + 16384) >> 15
		}
	}
	mag, dir := make([]int, w*h), make([]int, w*h)
	for y := range h {
		up, down := max(0, y-1)*w, min(h-1, y+1)*w
		for x := range w {
			l, r := max(0, x-1), min(w-1, x+1)
			dx := gray[up+r] - gray[up+l] + 2*(gray[y*w+r]-gray[y*w+l]) + gray[down+r] - gray[down+l]
			dy := gray[down+l] - gray[up+l] + 2*(gray[down+x]-gray[up+x]) + gray[down+r] - gray[up+r]
			i := y*w + x
			mag[i] = abs(dx) + abs(dy)
			a, b := abs(dx)*13573, abs(dy)<<15
			switch {
			case b < a:
				dir[i] = 1
			case b > a+(abs(dx)<<16):
				dir[i] = w
			case dx*dy < 0:
				dir[i] = w - 1
			default:
				dir[i] = w + 1
			}
		}
	}
	var strong []int
	weak, near := make([]bool, w*h), make([]bool, w*h)
	for i, m := range mag {
		if m <= low {
			continue
		}
		d := dir[i]
		prev, next := 0, 0
		x, y := i%w, i/w
		if (d == 1 || y > 0) && (d == w || d == w-1 && x < w-1 || d != w-1 && x > 0) {
			prev = mag[i-d]
		}
		if (d == 1 || y < h-1) && (d == w || d == w-1 && x > 0 || d != w-1 && x < w-1) {
			next = mag[i+d]
		}
		if m <= prev || m < next || m == next && d != 1 && d != w {
			continue
		}
		if m > high {
			strong = append(strong, i)
		} else {
			weak[i] = true
		}
	}
	radius := max(1, dilation)
	for len(strong) > 0 {
		i := strong[len(strong)-1]
		strong = strong[:len(strong)-1]
		for y := max(0, i/w-radius); y <= min(h-1, i/w+radius); y++ {
			for x := max(0, i%w-radius); x <= min(w-1, i%w+radius); x++ {
				n := y*w + x
				if dilation > 0 || i == n {
					near[n] = true
				}
				if weak[n] && abs(i/w-y) <= 1 && abs(i%w-x) <= 1 {
					weak[n] = false
					strong = append(strong, n)
				}
			}
		}
	}
	return near
}

func (f *frame) menuBounds(y int) box {
	const x = 905
	near := f.menuEdges(x-menuPad, y-menuPad)
	best, distance := 0, 2*menuPad+1
	var bounds box
	for dy := -menuPad; dy <= menuPad; dy++ {
	search:
		for dx := -menuPad; dx <= menuPad; dx++ {
			dist := abs(dx) + abs(dy)
			if dist > distance {
				continue
			}
			base := (dy+menuPad)*menuStride + dx + menuPad
			score := 0
			for part, positions := range menuOutline {
				hits := 0
				for _, offset := range positions {
					if near[base+offset] {
						hits++
					}
				}
				if part < 4 && 5*hits < 4*len(positions) {
					continue search
				}
				score += hits
			}
			if score*100 >= 93*756 && (dist < distance || score > best) {
				best, distance = score, dist
				bounds = box{x + dx, y + dy, menuW, menuH}
			}
		}
	}
	return bounds
}

// Compare both references at the SAME displacement, choosing the minimum
// active error. An equally plausible disabled row never permits a claim.
func (f *frame) activeMenuRow(row box, edges string) bool {
	const scale = 9792 * 3 * 255
	if len(edges) != 9792*6 {
		return false
	}
	best, other := scale+1, 0
	for dy := -2; dy <= 2; dy++ {
		for dx := -2; dx <= 2; dx++ {
			active, disabled, i := 0, 0, 0
			for y := range menuH {
				for x := range menuW {
					if x >= 18 && x < 312 && y >= 14 && y < 84 || x >= 310 && y >= 30 && y < 66 {
						continue
					}
					r, g, b := f.rgb(row[0]+dx+x, row[1]+dy+y)
					for j, v := range [3]int{r, g, b} {
						active += abs(v - int(edges[i+j]))
						disabled += abs(v - int(edges[i+j+3]))
					}
					i += 6
				}
			}
			if active < best {
				best, other = active, disabled
			}
		}
	}
	return best*100 <= 8*scale && (other-best)*125 >= scale
}

func supplyStack(a, b box) bool {
	return a[2] == menuW && a[3] == menuH && b[2] == menuW && b[3] == menuH &&
		abs(a[0]-905) <= menuPad && abs(a[1]-258) <= menuPad && abs(b[0]-905) <= menuPad && abs(b[1]-368) <= menuPad &&
		abs(b[0]-a[0]) <= 4 && abs(b[1]-a[1]-110) <= 4
}

func (f *frame) supplyRows() (box, box, bool) {
	a := f.menuBounds(258)
	if a == (box{}) {
		return box{}, box{}, false
	}
	b := f.menuBounds(368)
	return a, b, supplyStack(a, b) && f.activeMenuRow(b, supplyEdges)
}
