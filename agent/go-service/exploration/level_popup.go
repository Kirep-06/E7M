// EAB 7d08d2e node_observer.py levelup_controls, template_masks.py.
package exploration

import _ "embed"

// RGB, in the original scale order. Each panel omits the transparent centre
// of level_frame after resizing. Its same-scale close arrow follows it.
//
//go:embed level_edges.rgb
var levelPixels string

type levelReference struct {
	frame, exclude box
	key            string
	pixels, arrow  string
}

var levelRefs = func() []levelReference {
	data := levelPixels
	makeRef := func(frame, exclude box, key string, arrowSize int) levelReference {
		n := (frame[2]*frame[3] - exclude[2]*exclude[3]) * 3
		end := n + arrowSize*3
		ref := levelReference{frame, exclude, key, data[:n], data[n:end]}
		data = data[end:]
		return ref
	}
	return []levelReference{
		makeRef(box{382, 168, 518, 263}, box{140, 45, 240, 140}, "LevelClose", 28*23),
		makeRef(box{395, 174, 492, 250}, box{133, 43, 228, 132}, "LevelClose95", 27*22),
		makeRef(box{369, 161, 544, 276}, box{148, 48, 250, 146}, "LevelClose105", 29*24),
		makeRef(box{408, 181, 466, 237}, box{126, 41, 216, 125}, "LevelClose90", 25*21),
		makeRef(box{356, 155, 570, 289}, box{155, 50, 262, 153}, "LevelClose110", 31*25),
	}
}()

func (f *frame) levelRing(ref levelReference) bool {
	pixels := make([]byte, 0, len(ref.pixels))
	for y := range ref.frame[3] {
		for x := range ref.frame[2] {
			if inside(ref.exclude, x, y) {
				continue
			}
			r, g, b := f.rgb(ref.frame[0]+x, ref.frame[1]+y)
			pixels = append(pixels, byte(r), byte(g), byte(b))
		}
	}
	return restScore(pixels, ref.pixels, false, .09) >= .9
}

func (f *frame) levelControls() evidence {
	for _, ref := range levelRefs {
		var arrow box
		count := 0
		for _, a := range f.all(ref.key) {
			if f.restColor(a, ref.arrow, .1) {
				arrow = a
				count++
			}
		}
		if count == 1 && f.levelRing(ref) {
			return evidence{Box: box{582, 624, 116, 28}, Refs: []box{ref.frame, arrow}}
		}
	}
	return evidence{}
}
