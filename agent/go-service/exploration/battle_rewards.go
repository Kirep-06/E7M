// Adapted from pelierze/EAB 7d08d2e, src/chaos/node_observer.py and
// exploration.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import "image"

// Maa supplies candidate positions. EAB separately bounds channel error and,
// for caption-masked controls, the RMS error as well as shape correlation.
func (f *frame) rewardMatches(name string, limit float64, mask box, area ...box) []box {
	candidates := f.all(name, area...)
	if len(candidates) == 0 {
		return nil
	}
	ref := f.recruitTemplate("DimensionalExploration/" + name + ".png")
	if ref == nil {
		return nil
	}
	out := candidates[:0]
	for _, b := range candidates {
		if b[2] != ref.Bounds().Dx() || b[3] != ref.Bounds().Dy() {
			f.invalid = true
			return nil
		}
		var delta, squared, n int64
		for y := range b[3] {
			for x := range b[2] {
				if inside(mask, x, y) {
					continue
				}
				r, g, v := f.rgb(b[0]+x, b[1]+y)
				rr, gg, vv, _ := ref.At(x, y).RGBA()
				for _, d := range [...]int{r - int(rr>>8), g - int(gg>>8), v - int(vv>>8)} {
					delta += int64(abs(d))
					squared += int64(d * d)
					n++
				}
			}
		}
		if float64(delta) <= limit*float64(n*255) && (mask == (box{}) || squared*100 <= n*255*255) {
			out = append(out, b)
		}
	}
	return out
}

func (f *frame) ticketIcons(area box) []box {
	// Match each role independently, retaining only its best scale. Two roles
	// above threshold in one column make it ambiguous even if their boxes overlap.
	img := image.NewRGBA(image.Rect(0, 0, area[2], area[3]))
	for y := range area[3] {
		for x := range area[2] {
			r, g, b := f.rgb(area[0]+x, area[1]+y)
			v := byte((9798*r + 19235*g + 3735*b + 16384) >> 15)
			i := img.PixOffset(x, y)
			img.Pix[i], img.Pix[i+1], img.Pix[i+2], img.Pix[i+3] = v, v, v, 255
		}
	}
	region := frame{ctx: f.ctx, img: img}
	var icons []box
	for _, role := range []string{"Knight", "Warrior", "Thief", "SoulWeaver", "Ranger", "Mage", "All"} {
		d := region.read("BattleTicket" + role)
		if d == nil {
			continue
		}
		var icon box
		best := 0.0
		if d.Results == nil {
			f.invalid = true
			return nil
		}
		for _, r := range d.Results.Filtered {
			a, ok := r.AsTemplateMatch()
			if !ok {
				f.invalid = true
				return nil
			}
			if float64(a.Score) > best {
				best = float64(a.Score)
				icon = a.Box
			}
		}
		if best > 0 {
			icon[0] += area[0]
			icon[1] += area[1]
			icons = append(icons, icon)
		}
	}
	f.invalid = f.invalid || region.invalid
	f.reads.total += region.reads.total
	f.reads.templates += region.reads.templates
	return icons
}

type battleRewards struct{ loot, rank, ticket evidence }

func (c *battleRewards) pair(button, victory box, loot, rank, tickets []box) bool {
	if len(loot)+len(rank)+len(tickets) != 1 {
		return false
	}
	slot, icons := &c.loot, loot
	if len(rank) > 0 {
		slot, icons = &c.rank, rank
	} else if len(tickets) > 0 {
		slot, icons = &c.ticket, tickets
	}
	icon := icons[0]
	gap := button[1] - icon[1] - icon[3]
	if slot.Box != (box{}) || abs(2*(icon[0]-button[0])+icon[2]-button[2]) > 2*rewardColumnRadius || gap < 180 || gap > 280 {
		return false
	}
	for _, prev := range []evidence{c.loot, c.rank, c.ticket} {
		if prev.Box != (box{}) && prev.Refs[1] == icon {
			return false
		}
	}
	*slot = evidence{Box: button, Refs: []box{button, icon, victory}}
	return true
}

func (f *frame) battleControls() (battleRewards, bool) {
	var c battleRewards
	victory := f.rewardMatches("Victory", .055, box{})
	if len(victory) != 1 {
		return c, false
	}
	for _, b := range f.rewardMatches("BattlePill", .09, box{18, 8, 176, 38}) {
		x, _ := center(b)
		area := box{x - 55, 205, 110, 95}
		if !c.pair(b, victory[0], f.rewardMatches("BattleLootIcon", .09, box{}, area), f.rewardMatches("BattleRankIcon", .09, box{}, area), f.ticketIcons(area)) {
			return battleRewards{}, false
		}
	}
	return c, !f.invalid
}

func (f *frame) battleAction(k string, s *journal) evidence {
	if s.Continued || f.has("LevelPopup") {
		return evidence{}
	}
	c, ok := f.battleControls()
	if !ok {
		return evidence{}
	}
	if c.loot.Box != (box{}) {
		if k == "BattleLoot" && !s.Claimed {
			s.Claimed = true
			return c.loot
		}
		return evidence{}
	}
	if c.rank.Box != (box{}) {
		if k == "BattleRank" && !s.Ranked {
			s.Ranked = true
			return c.rank
		}
		return evidence{}
	}
	if k != "ContinueBattle" && k != "CompletedRank" {
		return evidence{}
	}
	frames := f.rewardMatches("BattleContinueFrame", .09, box{30, 8, 274, 52})
	if len(frames) != 1 || f.invalid {
		return evidence{}
	}
	p := tap(frames[0])
	s.Pending = c.ticket.Box != (box{})
	s.Continued = true
	s.endBattle()
	if s.Pending {
		p.Choices = []box{c.ticket.Box}
		p.Picture = f.sample(c.ticket.Box)
	}
	return p
}
