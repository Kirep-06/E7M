// Rank menu recognition adapted from pelierze/EAB 7d08d2e,
// src/chaos/{node_observer,exploration}.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import (
	"image"
	"strings"
)

type rankRows [4]box

func (f *frame) rankMenu() rankRows {
	var rows rankRows
	if len(f.rewardMatches("MapFooter", .055, box{})) == 0 || len(f.rewardMatches("RankPanel", .09, box{12, 12, 298, 516})) != 1 {
		return rows
	}
	// Departed heroes leave empty rows. Each occupied row has one best class
	// and a class occurring twice makes the entire mapping ambiguous.
	var scores [4]float64
	var icons [4]box
	var owners [4]int
	for i, role := range roles {
		d := f.read("Class"+role, box{350, 75, 60, 395})
		if d == nil {
			continue
		}
		if d.Results == nil {
			f.invalid = true
			return rankRows{}
		}
		for _, match := range d.Results.Filtered {
			a, ok := match.AsTemplateMatch()
			if !ok {
				f.invalid = true
				return rankRows{}
			}
			row := (a.Box[1] - 75) / 105
			if row >= 0 && row < 4 && a.Box[1]+a.Box[3] <= 75+105*row+80 && float64(a.Score) > scores[row] {
				scores[row] = float64(a.Score)
				icons[row] = a.Box
				owners[row] = i
			}
		}
	}
	for row, b := range icons {
		if b == (box{}) {
			continue
		}
		i := owners[row]
		if rows[i] != (box{}) {
			return rankRows{}
		}
		rows[i] = b
	}
	return rows
}

func rankText(text string, score float64) int {
	upper := strings.ToUpper(text)
	for _, token := range []string{"MA", "MX", "최대"} {
		if strings.Contains(upper, token) {
			return 5
		}
	}
	if score >= .65 {
		for _, r := range text {
			if r >= '1' && r <= '5' {
				return int(r - '0')
			}
			if r == 's' || r == 'S' {
				return 5
			}
		}
	}
	return 0
}

// OpenCV INTER_LINEAR at 4x samples the source at (p+.5)/4-.5, clamping
// the neighbours at the crop boundary instead of mixing in the next glyph.
func (f *frame) rankDigit(b box) int {
	img := image.NewRGBA(image.Rect(0, 0, 4*b[2], 4*b[3]))
	for y := range img.Bounds().Dy() {
		sy := max(0, 2*y-3)
		y0, y1, fy := sy/8, min(sy/8+1, b[3]-1), sy%8
		for x := range img.Bounds().Dx() {
			sx := max(0, 2*x-3)
			x0, x1, fx := sx/8, min(sx/8+1, b[2]-1), sx%8
			blend := func(p, q, r, s int) byte { return byte((((8-fx)*p+fx*q)*(8-fy) + ((8-fx)*r+fx*s)*fy + 32) / 64) }
			r0, g0, b0 := f.rgb(b[0]+x0, b[1]+y0)
			r1, g1, b1 := f.rgb(b[0]+x1, b[1]+y0)
			r2, g2, b2 := f.rgb(b[0]+x0, b[1]+y1)
			r3, g3, b3 := f.rgb(b[0]+x1, b[1]+y1)
			i := img.PixOffset(x, y)
			img.Pix[i], img.Pix[i+1], img.Pix[i+2], img.Pix[i+3] = blend(r0, r1, r2, r3), blend(g0, g1, g2, g3), blend(b0, b1, b2, b3), 255
		}
	}
	crop := frame{ctx: f.ctx, img: img}
	d := crop.read("RankDigit", box{0, 0, img.Bounds().Dx(), img.Bounds().Dy()})
	f.invalid = f.invalid || crop.invalid
	f.reads.total += crop.reads.total
	f.reads.ocr += crop.reads.ocr
	if d == nil || d.Results == nil || len(d.Results.Filtered) != 1 {
		return 0
	}
	result, ok := d.Results.Filtered[0].AsOCR()
	if !ok {
		return 0
	}
	return rankText(result.Text, float64(result.Score))
}

func (f *frame) rankName(hero string, icon box) box {
	switch hero {
	case "ShadowRose", "Wukong", "Destina", "Lisette", "SaviorAdin", "Jenua", "RhiannaLuciella":
		if names := f.rewardMatches("RankName"+hero, .15, box{}); len(names) == 1 {
			return names[0]
		}
	}
	if icon == (box{}) {
		return box{}
	}
	return box{397, icon[1], 140, 27}
}

func readRank(icon box, locate func() box, read func(box) int) (int, box) {
	rank := 0
	if icon != (box{}) {
		rank = read(box{icon[0] + 13, icon[1] + 35, 17, 26})
		if rank == 0 {
			rank = read(box{icon[0] - 1, icon[1] + 35, 36, 26})
		}
	}
	if rank == 5 {
		return 5, box{}
	}
	name := locate()
	if name != (box{}) && rank == 0 {
		rank = read(box{name[0] - 16, name[1] + 35, 17, 26})
		if rank == 0 {
			rank = read(box{name[0] - 30, name[1] + 35, 36, 26})
		}
	}
	return rank, name
}

// An unreadable target is bypassed only if a later target is demonstrably
// below MAX. An empty or wholly unreadable list never supplies a click.
func rankChoice(order []int, lookup func(int) (int, box)) (int, int, box) {
	for _, i := range order {
		rank, name := lookup(i)
		if rank >= 1 && rank < 5 {
			return i, rank, name
		}
	}
	return -1, 0, box{}
}

func (f *frame) rankSelected(row int) bool {
	y := 80 + 105*row
	for i, b := range []box{{365, y - 2, 265, 14}, {365, y + 78, 265, 16}, {337, y + 15, 22, 60}} {
		width, height := b[2], b[3]
		if i == 2 {
			width, height = height, width
		}
		hits := 0
		for u := range width {
			for v := range height {
				dx, dy := u, v
				if i == 2 {
					dx, dy = v, u
				}
				r, g, blue := f.rgb(b[0]+dx, b[1]+dy)
				// HSV hue 10..40, saturation >=25 and value >=150.
				value := max(r, g)
				diff := value - blue
				if value >= 150 && 510*diff >= 49*value && 60*(g-blue) >= 19*diff && 60*(r-blue) > 39*diff {
					hits++
					break
				}
			}
		}
		if 4*hits < 3*width {
			return false
		}
	}
	return true
}
