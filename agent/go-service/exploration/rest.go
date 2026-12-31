// Rest controls adapted from pelierze/EAB 7d08d2e, src/chaos/{node_observer,
// noncombat,template_masks}.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import (
	_ "embed"
	"math"
)

// RGB in node_layout.json crop order, row-major, excluding the caption and
// sparkle masks: detail_rest, rest_option_disabled, rest_option_2/3/4,
// rest_option_4_active, action_frame, rest_static_left/roof, rest_done,
// recruit_skip_confirm_frame, recruit_skip_cancel_frame.
//
//go:embed rest_edges.rgb
var restPixels string

const rowBytes = 9792 * 3
const exitBytes = (300*64 - 264*52) * 3

type restReferences struct {
	rows                         [6]string
	exit, left, roof, done, pair string
	confirm, cancel              string
}

var restRefs = func() restReferences {
	var refs restReferences
	data := restPixels
	take := func(n int) string {
		part := data[:n]
		data = data[n:]
		return part
	}
	for i := range refs.rows {
		refs.rows[i] = take(rowBytes)
	}
	refs.exit = take(exitBytes)
	refs.left = take(90 * 65 * 3)
	refs.roof = take(80 * 50 * 3)
	refs.done = take(43 * 42 * 3)
	const dialogBytes = (198*60 - 168*40) * 3
	refs.confirm = take(dialogBytes)
	refs.cancel = take(dialogBytes)
	// Match the interleaved active/disabled format used by activeMenuRow.
	pair := make([]byte, 0, rowBytes*2)
	for i := 0; i < rowBytes; i += 3 {
		for _, r := range refs.rows[:2] {
			pair = append(pair, r[i:i+3]...)
		}
	}
	refs.pair = string(pair)
	return refs
}()

type restControls struct {
	valid, done    bool
	upgrade, leave box
}

// An intact dynamic layout owns the decision even when the first option is
// disabled. Only a missing scene can fall back to the fixed masked layout.
func (f *frame) restMenu(resume bool) restControls {
	if !f.has("RestStaticLeft") || !f.has("RestStaticRoof") ||
		!f.restColor(box{250, 235, 90, 65}, restRefs.left, .09) || !f.restColor(box{700, 230, 80, 50}, restRefs.roof, .09) {
		return restControls{}
	}
	leave := f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit)
	if leave == (box{}) {
		return restControls{}
	}
	// Cold classification checks the fixed scene first. A dynamic recovery
	// without entry history requires a unique room and no paired dialog.
	if resume {
		if _, ok := f.fixedRestRows(); ok {
			return restControls{valid: true, leave: leave}
		}
		if f.has("SupplyKind") || f.has("ShopFrame") && f.has("ShopDisplayBase") ||
			f.has("EventCardLeft") && f.has("EventCardRight") || f.restDialog() || f.invalid {
			return restControls{}
		}
	}
	menu := restControls{valid: true, leave: leave}
	row := f.restStack()
	if row != (box{}) {
		count := f.restChecks(row)
		if f.invalid || count > 1 {
			return restControls{}
		}
		menu.done = count == 1
		if !resume && !menu.done && f.activeMenuRow(row, restRefs.pair) {
			menu.upgrade = row
		}
		return menu
	}
	if resume {
		return restControls{}
	}
	active, ok := f.fixedRestRows()
	if !ok {
		return restControls{}
	}
	row = box{905, 148, menuW, menuH}
	count := f.restChecks(box{1140, 140, 110, 100})
	if f.invalid || count > 1 {
		return restControls{}
	}
	menu.done = count == 1
	if active && !menu.done {
		menu.upgrade = row
	}
	return menu
}

func (f *frame) fixedRestRows() (bool, bool) {
	row := box{905, 148, menuW, menuH}
	top := f.restRow(row[1])
	active := restScore(top, restRefs.rows[0], false, .055) >= .9
	if !active && restScore(top, restRefs.rows[1], false, .09) < .9 {
		return false, false
	}
	for i := 2; i <= 4; i++ {
		pixels := f.restRow(148 + 110*(i-1))
		if restScore(pixels, restRefs.rows[i], true, 0) < .9 && restScore(pixels, restRefs.rows[0], true, 0) < .9 &&
			(i != 4 || restScore(pixels, restRefs.rows[5], true, 0) < .9) {
			return false, false
		}
	}
	return active, true
}

func (f *frame) restDialog() bool {
	confirm := f.maskedButton(box{635, 415, 225, 90}, 198, 60, 15, 10, restRefs.confirm)
	if confirm == (box{}) {
		return false
	}
	cancel := f.maskedButton(box{420, 415, 225, 90}, 198, 60, 15, 10, restRefs.cancel)
	return cancel != (box{}) && abs(confirm[0]-cancel[0]-215) <= 4 && abs(confirm[1]-cancel[1]) <= 3
}

func (f *frame) restChecks(area box) int {
	count := 0
	for _, b := range f.all("RestDone", area) {
		if f.restColor(b, restRefs.done, .12) {
			count++
		}
	}
	return count
}

func (f *frame) restColor(b box, ref string, limit float64) bool {
	if b[2]*b[3]*3 != len(ref) {
		return false
	}
	total, i := 0, 0
	for y := range b[3] {
		for x := range b[2] {
			r, g, v := f.rgb(b[0]+x, b[1]+y)
			total += abs(r-int(ref[i])) + abs(g-int(ref[i+1])) + abs(v-int(ref[i+2]))
			i += 3
		}
	}
	return float64(total) <= limit*float64(len(ref)*255)
}

func (f *frame) restStack() box {
	first := f.menuBounds(148)
	if first == (box{}) {
		return box{}
	}
	lo, hi, prev := first[0], first[0], first[1]
	for _, y := range []int{258, 368, 478} {
		b := f.menuBounds(y)
		lo = min(lo, b[0])
		hi = max(hi, b[0])
		if b == (box{}) || hi-lo > 4 || abs(b[1]-prev-110) > 4 {
			return box{}
		}
		prev = b[1]
	}
	return first
}

func (f *frame) restRow(y0 int) []byte {
	pixels := make([]byte, 0, rowBytes)
	for y := range menuH {
		for x := range menuW {
			if x >= 18 && x < 312 && y >= 14 && y < 84 || x >= 310 && y >= 30 && y < 66 {
				continue
			}
			r, g, b := f.rgb(905+x, y0+y)
			pixels = append(pixels, byte(r), byte(g), byte(b))
		}
	}
	return pixels
}

// For both the exit and dialog ROIs all placements overlap within EAB's
// half-template suppression radius. Check color error on the best score only.
func (f *frame) maskedButton(area box, w, h, padX, padY int, ref string) box {
	stride := area[2] * 3
	rgb := make([]byte, area[3]*stride)
	for y := range area[3] {
		for x := range area[2] {
			r, g, b := f.rgb(area[0]+x, area[1]+y)
			i := y*stride + x*3
			rgb[i], rgb[i+1], rgb[i+2] = byte(r), byte(g), byte(b)
		}
	}
	pixels := make([]byte, 0, len(ref))
	best := 0.0
	var found box
	for dy := 0; dy <= area[3]-h; dy++ {
		for dx := 0; dx <= area[2]-w; dx++ {
			pixels = pixels[:0]
			for y := range h {
				start := (dy+y)*stride + dx*3
				line := rgb[start : start+w*3]
				if y >= padY && y < h-padY {
					pixels = append(pixels, line[:3*padX]...)
					pixels = append(pixels, line[3*(w-padX):]...)
				} else {
					pixels = append(pixels, line...)
				}
			}
			if score := restScore(pixels, ref, false, 1); score >= .9 && score > best {
				best = score
				found = box{}
				if restScore(pixels, ref, false, .055) >= .9 {
					found = box{area[0] + dx, area[1] + dy, w, h}
				}
			}
		}
	}
	return found
}

// Masked, channel-centered normalized correlation. Only rows 2–4 use
// grayscale shape alone. The other controls also require both color bounds.
func restScore(pixels []byte, ref string, gray bool, limit float64) float64 {
	if len(pixels) != len(ref) || len(ref) == 0 {
		return 0
	}
	var a, b [3]int64
	var aa, bb, ab, delta int64
	luma := func(r, g, b byte) int64 { return (9798*int64(r) + 19235*int64(g) + 3735*int64(b) + 16384) >> 15 }
	for i := 0; i < len(ref); i += 3 {
		if gray {
			x, y := luma(pixels[i], pixels[i+1], pixels[i+2]), luma(ref[i], ref[i+1], ref[i+2])
			a[0] += x
			b[0] += y
			aa += x * x
			bb += y * y
			ab += x * y
			continue
		}
		for c := range 3 {
			x, y := int64(pixels[i+c]), int64(ref[i+c])
			a[c] += x
			b[c] += y
			aa += x * x
			bb += y * y
			ab += x * y
			delta += int64(abs(int(x - y)))
		}
	}
	color := 1.0
	if !gray {
		if float64(delta) > limit*float64(len(ref)*255) {
			return 0
		}
		color -= math.Sqrt(float64(aa+bb-2*ab)/float64(len(ref))) / 255
	}
	n := int64(len(ref) / 3)
	aa *= n
	bb *= n
	ab *= n
	for c := range 3 {
		aa -= a[c] * a[c]
		bb -= b[c] * b[c]
		ab -= a[c] * b[c]
	}
	if aa <= 0 || bb <= 0 {
		return 0
	}
	return min(color, float64(ab)/math.Sqrt(float64(aa)*float64(bb)))
}
