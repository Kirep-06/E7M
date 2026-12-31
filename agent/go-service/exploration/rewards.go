package exploration

import (
	"slices"
	"sort"
)

func (f *frame) reward(k string, c settings, s *journal) evidence {
	if k == "ConfirmSupply" {
		return f.supplyWarning(s)
	}
	if k == "Discard" {
		if s.Pending && f.has("DiscardPrompt") && !f.has("ExitPrompt") {
			s.Pending = false
			return tap(f.find("Confirm"))
		}
		return evidence{}
	}
	if k == "CancelSupply" {
		if s.Route == "Supply" && !s.Supply.leaving() && !s.Supply.Opened && f.has("DiscardPrompt") {
			return tap(f.find("Cancel"))
		}
		return evidence{}
	}
	if f.has("Modal") {
		return evidence{}
	}
	opened := s.Results.Opened
	if s.Route == "Supply" {
		opened = s.Supply.Opened
	}
	switch k {
	case "SupplyPopup":
		if !opened {
			break
		}
		level, rank := f.has("LevelPopup"), f.has("RankResult")
		if level == rank || f.has("Summary") {
			break
		}
		kind := "CloseRank"
		if level {
			kind = "CloseLevel"
		}
		p := f.reward(kind, c, s)
		if p.Box != (box{}) && s.rewardLayer(kind, p) {
			p.Kind = kind
			return p
		}
	case "CloseLevel":
		return f.levelControls()
	case "CompletedRank":
		if s.Ranked && s.Battle > 0 {
			for _, role := range roles {
				if len(f.rewardMatches("BattleRankComplete"+role, .1, box{})) == 1 {
					return f.battleAction(k, s)
				}
			}
		}
	case "CloseRank":
		if f.has("RankResult") && f.rankPair() {
			return tap(f.find("CloseCard"))
		}
	case "CloseLoot":
		p := f.lootPopup(s.Close)
		if (s.Route == "Supply" || opened) && p.Box != (box{}) && (!s.Close.Requested || p.Kind == "nextCard") &&
			!s.rewardLayer(k, p) {
			return evidence{Kind: "unready"}
		}
		return p
	case "RestRank", "LeaveRest":
		if s.Route != "Rest" {
			break
		}
		menu := f.restMenu(false)
		if k == "RestRank" {
			return tap(menu.upgrade)
		}
		if menu.done {
			return tap(menu.leave)
		}
	case "SupplyLoot", "LeaveSupply":
		if s.Route == "Supply" {
			return f.supplyMenu(k, &s.Supply)
		}
	case "ReadRank":
		if f.rankMenu() != (rankRows{}) {
			return mark()
		}
	case "PickRank", "Promote":
		if len(f.forbidden()) != 0 {
			break
		}
		return f.promotion(k, c, s)
	case "ReadLoot":
		if s.Route == "Supply" && !s.Supply.selecting() || s.Route != "Supply" && s.Close.Requested {
			break
		}
		if f.has("LootChoice") && len(f.all("LootReroll")) == 3 {
			return mark()
		}
	case "PickLoot", "TakeLoot":
		if s.Route == "Supply" && !s.Supply.selecting() || !f.has("LootChoice") {
			break
		}
		p := f.loot(k, s)
		if s.Route == "Supply" && k == "TakeLoot" && p.Box != (box{}) {
			s.Supply.Taken = true
		}
		return p
	case "EventRank":
		if s.Route != "Event" || s.Ranked {
			break
		}
		next := f.find("EventContinue")
		if next == (box{}) {
			break
		}
		rank := f.find("EventRankMark")
		if rank == (box{}) {
			break
		}
		p := f.rewardTarget(rank, f.find("RankCard"), f.all("RewardEdge", box{515, 443, 252, 81}), next, f.find("EventRankFrame"))
		if p.Box != (box{}) {
			s.Ranked = true
		}
		return p
	case "AfterRank":
		if s.Route == "Event" && s.Ranked {
			if next := f.read("EventContinue"); next != nil && f.has("RankCard") && !f.has("EventRankMark") {
				return tap(f.unique(next))
			}
		}
	case "SkipTicket":
		if s.Continued {
			break
		}
		next := f.read("EventContinue")
		if next == nil || !f.has("TicketIcon") {
			break
		}
		recruit := f.find("TicketButton")
		if recruit == (box{}) {
			break
		}
		s.Pending = true
		s.Continued = true
		return evidence{Box: f.unique(next), Choices: []box{recruit}, Picture: f.sample(box{585, 145, 115, 110})}
	case "BattleLoot", "BattleRank", "ContinueBattle":
		return f.battleAction(k, s)
	}
	return evidence{}
}
func (f *frame) loot(k string, s *journal) evidence {
	anchors := f.all("LootReroll")
	if len(anchors) != 3 {
		return evidence{}
	}
	slices.SortFunc(anchors, func(a, b box) int { return a[0] - b[0] })
	cards := []box{{195, 96, 250, 425}, {515, 96, 250, 425}, {835, 96, 250, 425}}
	for i, b := range anchors {
		x, _ := center(b)
		if !inside(box{cards[i][0], 521, 250, 60}, x, b[1]) {
			return evidence{}
		}
	}
	pool := exclude(cards, f.forbidden(box{135, 35, 1010, 545}))
	if len(pool) == 0 {
		return evidence{}
	}
	b := pool[0]
	// Selection changes the entire icon background to gold. The item name
	// remains in the same position on both versions of the card.
	pic := f.sample(box{b[0] + 33, 261, 184, 30})
	edges := f.all("LootSelectedEdge")
	if len(edges) > 1 {
		return evidence{}
	}
	// A different preselection can be replaced on entry, but a change
	// after the request must not be mistaken for an unresponsive tap.
	selected := 0
	if len(edges) == 1 {
		selected = 1 + slices.IndexFunc(cards, func(card box) bool { return abs(card[0]-edges[0][0]) < 22 })
		if selected == 0 {
			return evidence{}
		}
	}
	chosen := selected != 0 && cards[selected-1] == b
	if k == "PickLoot" {
		s.Choice = b
		s.Portrait = pic
		p := evidence{Box: b, Picture: pic, Refs: anchors, Choices: pool, Value: selected}
		if chosen {
			p.Kind = "observe"
		}
		return p
	}
	if b == s.Choice && similar(s.Portrait, pic) && chosen && f.light(box{490, 649, 55, 36}) >= 59 {
		// Both frames already have to correlate with the locked title.
		// Compare the card and the button, not the animated gold shimmer.
		return evidence{Box: f.find("LootChoice"), Choices: []box{b}}
	}
	return evidence{}
}
func (f *frame) rankPair() bool {
	arrows, marks := f.all("RankResultArrow"), f.all("RankResultMark")
	if len(arrows) != 1 || len(marks) != 2 {
		return false
	}
	slices.SortFunc(marks, func(a, b box) int { return a[0] - b[0] })
	l, r, a := marks[0], marks[1], arrows[0]
	_, ly := center(l)
	_, ry := center(r)
	_, ay := center(a)
	return l[0]+l[2] < a[0] && a[0]+a[2] < r[0] && abs(ly-ry) <= 4 && abs(ly-ay) <= 5
}

func face(b box) box { return box{b[0] + 160, b[1] + 6, 120, 65} }
func (f *frame) promotion(k string, c settings, s *journal) evidence {
	rows := f.rankMenu()
	if rows == (rankRows{}) || f.invalid {
		return evidence{}
	}
	if k == "Promote" {
		// Selection changes the card art. Verify the locked class and its
		// gold edges, without reranking OCR results on the selected image.
		if s.RankRole < 1 || s.RankRole > len(rows) || s.Rank < 1 || s.Rank >= 5 {
			return evidence{}
		}
		icon := rows[s.RankRole-1]
		if icon == (box{}) {
			return evidence{}
		}
		row := (icon[1] - 75) / 105
		for j := range 4 {
			if f.rankSelected(j) != (j == row) {
				return evidence{}
			}
		}
		button := f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit)
		return evidence{Box: button, Refs: []box{button, icon}, Role: s.RankRole, Value: s.Rank, Picture: f.sample(face(box{350, icon[1] - 10, 290, 80}))}
	}
	ranks := []int{c.KnightRank, c.WarriorRank, c.SoulWeaverRank, c.ThiefRank}
	order := []int{0, 1, 2, 3}
	if slices.Max(ranks) > 0 {
		order = slices.DeleteFunc(order, func(i int) bool { return ranks[i] == 0 })
		sort.SliceStable(order, func(i, j int) bool { return ranks[order[i]] < ranks[order[j]] })
	}
	i, rank, name := rankChoice(order, func(i int) (int, box) {
		return readRank(rows[i], func() box { return f.rankName(s.Party[i], rows[i]) }, f.rankDigit)
	})
	if i < 0 || name == (box{}) || f.invalid {
		return evidence{}
	}
	icon := rows[i]
	p := evidence{Box: name, Anchor: name, Role: i + 1, Value: rank}
	if icon != (box{}) {
		p.Refs = []box{name, icon}
		if f.rankSelected((icon[1] - 75) / 105) {
			p.Kind = "observe"
		}
	}
	p.Picture = f.sample(face(box{350, name[1] - 10, 290, 80}))
	s.Choice, s.RankRole, s.Rank, s.Portrait = name, i+1, rank, p.Picture
	return p
}
