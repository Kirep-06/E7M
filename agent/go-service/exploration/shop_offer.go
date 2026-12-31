// Adapted from pelierze/EAB 7d08d2e, src/chaos/node_observer.py and
// exploration.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import (
	"image"
	"math/bits"
	"strconv"
	"strings"
)

// EAB 7d08d2e node_observer.py shop_number. Only one complete number is valid.
func shopAmount(text string, confidence float64) int {
	digits := strings.ReplaceAll(strings.TrimSpace(text), ",", "")
	if confidence < .9 || len(digits) == 0 || len(digits) > 5 {
		return -1
	}
	for _, d := range digits {
		if d < '0' || d > '9' {
			return -1
		}
	}
	n, _ := strconv.Atoi(digits)
	return n
}

// cv2.resize(fx=3, fy=3) samples at (destination-1)/3 with clamped edges.
// Only enlarge the digit patch. The recognition override covers its full extent.
func (f *frame) shopDigits(b box) *image.RGBA {
	out := image.NewRGBA(image.Rect(0, 0, 3*b[2], 3*b[3]))
	for y := range out.Rect.Dy() {
		sy := max(0, y-1)
		y0, y1 := b[1]+sy/3, b[1]+min(sy/3+1, b[3]-1)
		for x := range out.Rect.Dx() {
			sx := max(0, x-1)
			x0, x1 := b[0]+sx/3, b[0]+min(sx/3+1, b[2]-1)
			dx, dy := sx%3, sy%3
			blend := func(a, b, c, d int) byte { return byte(((a*(3-dx)+b*dx)*(3-dy) + (c*(3-dx)+d*dx)*dy + 4) / 9) }
			ar, ag, ab := f.rgb(x0, y0)
			br, bg, bb := f.rgb(x1, y0)
			cr, cg, cb := f.rgb(x0, y1)
			dr, dg, db := f.rgb(x1, y1)
			i := out.PixOffset(x, y)
			out.Pix[i], out.Pix[i+1], out.Pix[i+2], out.Pix[i+3] = blend(ar, br, cr, dr), blend(ag, bg, cg, dg), blend(ab, bb, cb, db), 255
		}
	}
	return out
}

func (f *frame) shopNumber(key string, area box) int {
	if f.invalid {
		return -1
	}
	patch := frame{ctx: f.ctx, img: f.shopDigits(area)}
	d := patch.read(key, box{0, 0, 3 * area[2], 3 * area[3]})
	f.invalid = patch.invalid
	f.reads.total += patch.reads.total
	f.reads.ocr += patch.reads.ocr
	if d == nil || d.Results == nil || len(d.Results.Filtered) != 1 {
		return -1
	}
	a, ok := d.Results.Filtered[0].AsOCR()
	if !ok {
		return -1
	}
	return shopAmount(a.Text, float64(a.Score))
}

// Keep only bright neutral currency strokes. A receipt is a stable change in
// this mask, independent of digit recognition or the exact balance delta.
func (f *frame) currencyMask() []byte {
	mask := make([]byte, 56*32/8)
	count := 0
	for i := 0; i < 56*32; i++ {
		r, g, b := f.rgb(922+i%56, 18+i/56)
		v := max(r, g, b)
		if v >= 175 && (v-min(r, g, b))*255 < 80*v {
			mask[i/8] |= 1 << (i % 8)
			count++
		}
	}
	if count < 15 || count > 56*32/2 {
		return nil
	}
	return mask
}

func currencyMatch(a, b []byte, changed bool) bool {
	if len(a) != 56*32/8 || len(b) != len(a) {
		return false
	}
	union, delta := 0, 0
	for i, x := range a {
		union += bits.OnesCount8(x | b[i])
		delta += bits.OnesCount8(x ^ b[i])
	}
	if changed {
		return delta*10 >= max(120, union)
	}
	return delta*100 <= max(300, 3*union)
}

func (f *frame) insufficientNotice() bool {
	return len(f.rewardMatches("ShopInsufficient", .12, box{})) > 0
}

func (f *frame) shopLeave() box {
	if !f.active() || !f.has("ShopFrame") || !f.has("ShopDisplayBase") || f.has("Modal") || f.has("EventLootClose") || f.has("RankResult") || f.has("LevelPopup") {
		return box{}
	}
	if leave := f.find("Leave"); leave != (box{}) {
		return leave
	}
	return f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit)
}

// The art dims on sold or unaffordable cards. Title crops are relative to
// the same origin on each language version of the 164 x 240 tile.
func locateInvestment(match func(string, float64) box) box {
	for _, m := range []struct {
		key    string
		dx, dy int
		limit  float64
	}{{"ShopCard", 0, 0, .08}, {"ShopCardKR", 0, 0, .08}, {"ShopName", 32, 9, .1}, {"ShopNameKR", 30, 14, .1}} {
		if b := match(m.key, m.limit); b != (box{}) {
			return box{b[0] - m.dx, b[1] - m.dy, 164, 240}
		}
	}
	return box{}
}

func (f *frame) blockedInvestment(card, price box) bool {
	if len(f.rewardMatches("ShopSold", .1, box{}, card)) > 0 || len(f.rewardMatches("ShopSoldKR", .1, box{}, card)) > 0 || f.redPrice(price) {
		return true
	}
	for _, b := range f.forbidden() {
		x, y := center(b)
		if inside(card, x, y) {
			return true
		}
	}
	return false
}

func (f *frame) investment(k string, s *journal, leave box) evidence {
	skip := func() evidence {
		if k == "ExitShop" {
			return tap(leave)
		}
		return evidence{}
	}
	card := locateInvestment(func(key string, limit float64) box {
		matches := f.rewardMatches(key, limit, box{})
		if len(matches) == 1 {
			return matches[0]
		}
		if len(matches) > 1 {
			f.invalid = true
		}
		return box{}
	})
	if card == (box{}) {
		return skip()
	}
	x, y := card[0], card[1]
	price := box{x + 71, y + 193, 45, 29}
	if f.blockedInvestment(card, price) {
		return skip()
	}
	cost, balance := f.shopNumber("OfferCost", price), f.shopNumber("Balance", box{922, 18, 56, 32})
	if cost < 0 || balance < 0 {
		return evidence{}
	}
	if cost == 0 || cost > balance {
		return skip()
	}
	if k != "OpenOffer" {
		return evidence{}
	}
	s.Currency = f.currencyMask()
	if s.Currency == nil {
		return evidence{}
	}
	s.Cancel, s.Price, s.Offer = false, cost, balance
	return evidence{Box: box{x + 6, y + 185, 150, 45}, Anchor: card, Kind: "Investment", Role: cost, Value: balance}
}
