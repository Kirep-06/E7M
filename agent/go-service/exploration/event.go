package exploration

import "slices"

func exclude(pool, blocked []box) []box {
	var out []box
	for _, b := range blocked {
		x, y := center(b)
		owners := 0
		for _, card := range pool {
			if inside(card, x, y) {
				owners++
			}
		}
		if owners != 1 {
			return nil
		}
	}
	for _, card := range pool {
		if !slices.ContainsFunc(blocked, func(b box) bool { x, y := center(b); return inside(card, x, y) }) {
			out = append(out, card)
		}
	}
	return out
}

func (f *frame) cards() []box {
	left, right := f.all("EventCardLeft"), f.all("EventCardRight")
	byX := func(a, b box) int { return a[0] - b[0] }
	slices.SortFunc(left, byX)
	slices.SortFunc(right, byX)
	if len(left) == 0 || len(right) == 0 || max(len(left), len(right)) > 3 {
		return nil
	}
	var pool []box
	if len(right) >= len(left) {
		for _, r := range right {
			pool = append(pool, box{r[0] - 332, r[1] + 4, 362, 131})
		}
	} else {
		for _, l := range left {
			pool = append(pool, box{l[0] + 5, l[1] - 96, 362, 131})
		}
	}
	for i, b := range pool {
		if i > 0 && (abs(b[0]-pool[i-1][0]-380) > 3 || abs(b[1]-pool[0][1]) > 3) {
			return nil
		}
	}
	for _, a := range left {
		if !slices.ContainsFunc(pool, func(b box) bool { return abs(a[0]+5-b[0]) <= 6 && abs(a[1]-96-b[1]) <= 3 }) {
			return nil
		}
	}
	for _, a := range right {
		if !slices.ContainsFunc(pool, func(b box) bool { return abs(a[0]-332-b[0]) <= 6 && abs(a[1]+4-b[1]) <= 3 }) {
			return nil
		}
	}
	return pool
}

// Use bright caption strokes, excluding animated art and the advance arrow.
func (f *frame) caption() sample {
	s := make(sample, 0, 800)
	for y := 451; y < 511; y += 3 {
		for x := 280; x < 1000; x += 18 {
			count := 0
			for dy := 0; dy < 3; dy++ {
				for dx := 0; dx < 18; dx++ {
					r, g, b := f.rgb(x+dx, y+dy)
					if b >= 150 && r >= 105 && g >= 100 {
						count++
					}
				}
			}
			s = append(s, byte(min(255, 10*count)))
		}
	}
	return s
}
func (f *frame) event(k string, s *journal) evidence {
	if s.Route != "Event" {
		return evidence{}
	}
	s.Steps++
	if k == "CancelWarning" || k == "ConfirmDeparture" {
		if !f.has("Confirm") || !f.has("Cancel") || f.has("DiscardPrompt") || f.has("ExitPrompt") || f.has("BuyTitle") {
			return evidence{}
		}
		if k == "CancelWarning" && s.LastChoice && len(s.Page) > 0 && s.Event.cancel(s.Choice) {
			return tap(f.find("Cancel"))
		}
		if k == "ConfirmDeparture" && len(s.Departure) > 0 && s.Departure[len(s.Departure)-1] == s.Choice &&
			f.has("DeparturePage") && !f.has("RankTitle") && f.gold(s.Choice) {
			portrait := f.sample(face(s.Choice))
			if similar(s.Portrait, portrait) {
				return evidence{Box: f.find("Confirm"), Choices: []box{s.Choice}, Picture: portrait}
			}
		}
		return evidence{}
	}
	if f.has("Modal") {
		return evidence{}
	}
	switch k {
	case "PickDeparture", "ExecuteDeparture":
		return f.departure(k, s)
	case "Fill", "Consume":
		return f.consume(k, s)
	case "ReadEvent", "ChooseEvent", "Narration":
		if !f.has("EventSide") || f.has("EventContinue") || f.has("Tray") || f.has("CloseCard") {
			break
		}
		cards := f.cards()
		page := f.caption()
		if !slices.ContainsFunc(page, func(v byte) bool { return v > 40 }) {
			break
		}
		// Let the typewriter animation settle before evaluating a choice.
		if k == "ReadEvent" {
			if diff(page, s.Caption) < 8 {
				break
			}
			s.Caption = page
			return mark()
		}
		if diff(page, s.Caption) >= 8 {
			break
		}
		if k == "Narration" {
			if len(cards) != 0 || f.has("EventCardLeft") || f.has("EventCardRight") || !s.LastChoice && diff(s.Page, page) < 8 {
				break
			}
			kind := "EventAdvance"
			ref := f.find(kind)
			if ref == (box{}) {
				kind = "EventArrow"
				ref = f.find(kind)
			}
			if ref == (box{}) && s.Battle == 0 {
				kind = "EventIntroPanel"
				ref = f.find(kind)
			}
			if ref == (box{}) {
				break
			}
			s.Page = page
			s.LastChoice = false
			s.Event = eventGroup{}
			s.endBattle()
			// The arrow is animated. Use the fixed caption inside the same panel.
			return evidence{Box: point(640, 490), Kind: kind, Refs: []box{ref}, Picture: page}
		}
		if len(cards) == 0 {
			break
		}
		samePage := s.LastChoice && !s.Continued && diff(page, s.Page) < 8
		pool := exclude(cards, f.forbidden(box{0, 490, 1280, 230}))
		pool = slices.DeleteFunc(pool, func(b box) bool { return !f.enabled(b) })
		if len(pool) == 0 || samePage && !s.Event.Cancelled {
			break
		}
		pool = s.Event.choices(f.eventSignature(), pool, samePage)
		if len(pool) == 0 {
			break
		}
		s.Page = page
		s.LastChoice = true
		s.endBattle()
		s.Continued = false
		s.Ranked = false
		s.Departure = nil
		s.Slots = nil
		s.Items = nil
		return evidence{Box: pool[0], Refs: cards, Choices: pool, Picture: page, Signature: s.Event.Signature}
	}
	return evidence{}
}

func (f *frame) departure(k string, s *journal) evidence {
	if !f.has("DeparturePage") || !f.has("MapFooter") || f.has("RankTitle") {
		return evidence{}
	}
	marks := f.all("EventHeroRankMark")
	var classes []box
	for _, role := range roles {
		classes = append(classes, f.all("Class"+role)...)
	}
	var pool []box
	markFor := make(map[box]box)
	for _, m := range marks {
		row := (m[1] - 120 + 15) / 105
		b := box{350, 85 + row*105, 290, 80}
		if row < 0 || row > 3 || abs(m[1]-b[1]-50) > 11 {
			return evidence{}
		}
		owners := 0
		for _, a := range classes {
			if abs(a[0]-m[0]) <= 20 && m[1]-a[1] >= 20 && m[1]-a[1] <= 65 {
				owners++
			}
		}
		if owners != 1 || markFor[b] != (box{}) {
			return evidence{}
		}
		markFor[b] = m
		pool = append(pool, b)
	}
	if len(pool) == 0 {
		return evidence{}
	}
	if len(s.Departure) > 0 {
		if !slices.Contains(pool, s.Choice) || !f.gold(s.Choice) || !similar(s.Portrait, f.sample(face(s.Choice))) {
			return evidence{}
		}
		if f.active() {
			if k == "ExecuteDeparture" {
				return evidence{Box: point(1085, 654), Refs: []box{f.find("DepartureAction")}, Choices: []box{s.Choice}, Picture: f.sample(face(s.Choice))}
			}
			return evidence{}
		}
		if f.light(box{945, 633, 68, 50}) < 35 {
			return evidence{}
		}
	}
	pool = slices.DeleteFunc(pool, func(a box) bool { return slices.Contains(s.Departure, a) })
	if k != "PickDeparture" || len(pool) == 0 {
		return evidence{}
	}
	var pictures sample
	var refs []box
	for _, b := range pool {
		pictures = append(pictures, f.sample(face(b))...)
		refs = append(refs, markFor[b])
	}
	return evidence{Box: pool[0], Refs: refs, Choices: pool, Picture: pictures}
}

// Relative to the inventory crop, the same icon is drawn two pixels
// left in a filled slot. Only adjust the sample, never the tap or slot box.
func filledIcon(slot box) box {
	return box{slot[0] + 18, slot[1] + 20, 44, 44}
}

// Match the existing filled tray and each newly selected icon before taking
// another item. A lost tap leaves fewer filled slots and cannot be resent.
func (f *frame) consume(k string, s *journal) evidence {
	if !f.has("Tray") || !f.has("TrayControls") {
		return evidence{}
	}
	var slots []box
	items := make(map[box]sample)
	for _, b := range f.all("EventLootConsumeSelectedSlot") {
		a := box{b[0] + 6, b[1] + 6, 84, 84}
		slots = append(slots, a)
		items[a] = f.sample(filledIcon(a))
	}
	for _, b := range f.all("EmptySlot") {
		x, y := center(b)
		slots = append(slots, box{x - 42, y - 42, 84, 84})
	}
	slices.SortFunc(slots, func(a, b box) int { return a[0] - b[0] })
	if len(slots) < 1 || len(slots) > 5 {
		return evidence{}
	}
	// Bind the contents to the sorted positions even on the first observation,
	// when the journal has no previous frame to compare against.
	contents := make([]sample, len(slots))
	var filled []sample
	for i, b := range slots {
		if pic, ok := items[b]; ok {
			contents[i] = pic
			filled = append(filled, pic)
		}
		if b[0] < 650 || b[0]+84 > 1140 || b[1] < 510 || b[1]+84 > 610 || abs(b[1]-slots[0][1]) > 4 || i > 0 && b[0]-slots[i-1][0] < 88 {
			return evidence{}
		}
	}
	if len(s.Slots) == 0 {
		s.Slots = slots
		s.Items = slices.Clone(filled)
	}
	if len(slots) != len(s.Slots) || len(s.Items) != len(filled) {
		return evidence{}
	}
	for i, b := range slots {
		if abs(b[0]-s.Slots[i][0]) > 4 || abs(b[1]-s.Slots[i][1]) > 4 {
			return evidence{}
		}
	}
	remaining := slices.Clone(filled)
	for _, pic := range s.Items {
		i := slices.IndexFunc(remaining, func(a sample) bool { return similar(a, pic) })
		if i < 0 {
			return evidence{}
		}
		remaining = slices.Delete(remaining, i, i+1)
	}
	if len(filled) == len(slots) {
		if k == "Consume" && f.light(box{490, 649, 55, 36}) > 48 {
			kind := "TrayActive"
			ref := f.find(kind)
			if ref == (box{}) {
				kind = "TrayButton"
				ref = f.find(kind)
			}
			return evidence{Box: point(640, 675), Kind: kind, Refs: []box{f.find("Tray"), ref}, Choices: slots, SlotItems: contents}
		}
		return evidence{}
	}
	if k != "Fill" {
		return evidence{}
	}
	blocked := f.forbidden()
	var targets []box
	anchors := make(map[box]box)
	for _, b := range f.all("InventoryEdge") {
		x, y := b[0]+42, b[1]+42
		a := box{x - 22, y - 22, 44, 44}
		if !slices.ContainsFunc(filled, func(pic sample) bool { return similar(pic, f.sample(a)) }) {
			targets = append(targets, a)
			anchors[a] = b
		}
	}
	if len(targets) < len(slots)-len(filled) {
		return evidence{}
	}
	banned := func(a box) bool {
		x, y := center(a)
		return slices.ContainsFunc(blocked, func(b box) bool { bx, by := center(b); return abs(x-bx) < 42 && abs(y-by) < 42 })
	}
	slices.SortFunc(targets, func(a, b box) int {
		if banned(a) != banned(b) {
			if banned(a) {
				return -1
			}
			return 1
		}
		if abs(a[1]-b[1]) < 20 {
			return a[0] - b[0]
		}
		return a[1] - b[1]
	})
	pic := f.sample(targets[0])
	s.Items = append(s.Items, pic)
	return evidence{Box: targets[0], Anchor: anchors[targets[0]], Choices: slots, SlotItems: contents, Picture: pic}
}
