package exploration

import (
	"bytes"
	"image"
	"image/png"
	"slices"

	"e7m/agent/go-service/pkg/resource"
)

// EAB RecruitmentObserver.find orders copies of the requested hero by screen
// position. A higher template score must not switch the selected row.
func firstCopy(copies []box) box {
	var first box
	for _, b := range copies {
		if first == (box{}) || b[1] < first[1] || b[1] == first[1] && b[0] < first[0] {
			first = b
		}
	}
	return first
}

func (f *frame) selectedCopy(copies []box, b box) bool {
	return b != (box{}) && slices.Contains(copies, b) &&
		f.gold(box{b[0] + b[2] - 292, b[1] - 7, 300, 86})
}

// TemplateMatchResult does not identify the matched variant. Match each
// variant separately so that both checks refer to exactly the same image.
func (f *frame) recruitCopies(id string) ([]box, bool) {
	names := []string{"DimensionalExploration/Hero" + id + ".png"}
	if id == "ShadowRose" || id == "Destina" {
		names = append(names, "DimensionalExploration/Hero"+id+"0.png")
	}
	key := prefix + "Hero" + id
	var copies []box
	for _, name := range names {
		var hits []box
		if len(names) == 1 {
			hits = f.all("Hero" + id)
		} else {
			hits = f.templateBoxes(f.recognize(key, map[string]any{key: map[string]any{"template": []string{name}}}))
		}
		if f.invalid {
			return nil, false
		}
		if len(hits) == 0 {
			continue
		}
		raw, err := resource.ReadResource("resource/image/" + name)
		if err != nil {
			f.invalid = true
			return nil, false
		}
		ref, err := png.Decode(bytes.NewReader(raw))
		if err != nil {
			f.invalid = true
			return nil, false
		}
		for _, b := range hits {
			if f.portraitColor(b, ref) {
				copies = append(copies, b)
			} else if f.invalid {
				return nil, false
			}
		}
	}
	// A decoded, color-rejected match is absent for this observation only.
	return copies, true
}

// EAB observer.py:136–153 uses mean absolute channel error / 255 <= 0.09.
func (f *frame) portraitColor(b box, ref image.Image) bool {
	r := ref.Bounds()
	if r.Empty() || r.Dx() != b[2] || r.Dy() != b[3] ||
		!image.Rect(b[0], b[1], b[0]+b[2], b[1]+b[3]).In(f.img.Bounds()) {
		f.invalid = true
		return false
	}
	total := 0
	for y := 0; y < b[3]; y++ {
		for x := 0; x < b[2]; x++ {
			red, green, blue, _ := f.img.At(b[0]+x, b[1]+y).RGBA()
			rr, gg, bb, _ := ref.At(r.Min.X+x, r.Min.Y+y).RGBA()
			total += abs(int(red>>8)-int(rr>>8)) + abs(int(green>>8)-int(gg>>8)) + abs(int(blue>>8)-int(bb>>8))
		}
	}
	return 100*total <= 9*255*3*b[2]*b[3]
}
