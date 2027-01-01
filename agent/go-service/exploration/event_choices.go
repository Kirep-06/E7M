package exploration

import (
	"crypto/sha256"
	"encoding/hex"
	"slices"

	"e7m/agent/go-service/pkg/recogtarget"
)

// EAB 7d08d2e, exploration.py:_event_signature. Compare the caption AND
// option text, including costs below the option titles. The 0/1 mask uses
// OpenCV's 8-bit HSV saturation rounding and area resampling.
func (f *frame) eventSignature() string {
	const width, height, cols, rows = 1130, 233, 282, 58
	var mask [rows * cols]byte
	for row := range rows {
		top, bottom := row*height, (row+1)*height
		for col := range cols {
			left, right := col*width, (col+1)*width
			// Work in scaled integer coordinates so partially covered
			// edge pixels contribute only their area inside this cell.
			area := 0
			for y := top / rows; y*rows < bottom; y++ {
				dy := min(bottom, (y+1)*rows) - max(top, y*rows)
				for x := left / cols; x*cols < right; x++ {
					r, g, b := f.rgb(75+x, 455+y)
					v := max(r, g, b)
					if v <= 170 {
						continue
					}
					scale := ((255 << 12) + v/2) / v
					if ((v-min(r, g, b))*scale+2048)>>12 < 110 {
						area += dy * (min(right, (x+1)*cols) - max(left, x*cols))
					}
				}
			}
			if 2*area > width*height {
				mask[row*cols+col] = 1
			}
		}
	}
	digest := sha256.Sum256(mask[:])
	return hex.EncodeToString(digest[:])
}

// Keep the original eligible positions. A cancelled warning can remove an
// option, but returning from it cannot add a new one or move the anchors.
type eventGroup struct {
	WarningAfter string `json:",omitempty"`
	Signature    string
	Remaining    []box
	Cancelled    bool
}

func (g eventGroup) index(b box) int {
	found := -1
	for i, original := range g.Remaining {
		if recogtarget.WithinDrift(positionRisk("ChooseEvent"), original, b) {
			if found >= 0 {
				return -1
			}
			found = i
		}
	}
	return found
}

// A draw lives only inside one recognition. The second sample determines the
// index but leaves the evidence intact for the independent final comparison.
type eventDraw int

func (d *eventDraw) check(p *candidate, draw func(int) int) bool {
	if p.Next == nil || p.first == nil || len(p.Choices) == 0 || p.EventPick != 0 ||
		p.Signature == "" || p.Signature != p.Next.Event.Signature {
		return false
	}
	if *d == 0 {
		*d = eventDraw(draw(len(p.Choices)) + 1)
		return *d > 0 && int(*d) <= len(p.Choices)
	}
	if !p.selectChoice("ChooseEvent", int(*d)-1) {
		return false
	}
	p.EventPick = int(*d)
	return true
}

func (p candidate) eventReady(now int64) bool {
	s := p.Next
	return s != nil && s.Route == "Event" && s.LastChoice && !s.Event.Cancelled &&
		s.Event.Signature != "" && s.Event.index(p.Box) >= 0 && p.EventPick > 0 &&
		p.EventPick <= len(p.Choices) && p.Choices[p.EventPick-1] == p.Box &&
		p.Box == s.Choice && slices.Contains(p.Refs, p.Box) &&
		(s.EventStart == 0 || now-s.EventStart < 1200 && s.Steps <= 100)
}

func (g *eventGroup) cancel(b box) bool {
	i := g.index(b)
	if g.Signature == "" || g.Cancelled || i < 0 {
		return false
	}
	// Recognition works on a shallow journal copy. Leave the live slice intact.
	g.Remaining = slices.Delete(slices.Clone(g.Remaining), i, i+1)
	g.Cancelled = true
	return true
}

func (g *eventGroup) choices(signature string, pool []box, samePage bool) []box {
	if signature == "" || len(pool) == 0 {
		return nil
	}
	if g.Cancelled {
		if !samePage || g.Signature != signature {
			return nil
		}
		var available []box
		for _, b := range pool {
			if g.index(b) >= 0 {
				available = append(available, b)
			}
		}
		if len(available) == 0 {
			return nil
		}
		g.Cancelled = false
		return available
	}
	// Still awaiting the outcome of the previous choice.
	if samePage {
		return nil
	}
	*g = eventGroup{Signature: signature, Remaining: slices.Clone(pool)}
	return pool
}
