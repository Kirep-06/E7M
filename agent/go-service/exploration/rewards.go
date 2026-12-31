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
	switch k {
	case "SupplyPopup":
		if s.Route != "Supply" || !s.Supply.Opened {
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
		if p.Box != (box{}) && s.Supply.layer(kind, lootCard{}) {
			p.Kind = kind
			return p
		}
	case "CloseLevel":
		if f.has("LevelPopup") {
			// The chevron bobs vertically. Tap the fixed close label above it.
			return evidence{Box: point(640, 639), Refs: []box{f.find("Level"), f.find("LevelClose")}}
		}
	case "CompletedRank":
		if s.Ranked && s.Battle > 0 && s.RankRole > 0 && s.RankRole <= len(roles) && !s.Continued && f.has("VictoryPage") && !f.has("LevelPopup") && f.has("BattleRankComplete"+roles[s.RankRole-1]) && f.light(box{490, 649, 55, 36}) >= 50 {
			s.Continued = true
			s.endBattle()
			return tap(f.find("Continue"))
		}
	case "CloseRank":
		if f.has("RankResult") && f.rankPair() {
			return tap(f.find("CloseCard"))
		}
	case "CloseLoot":
		p := f.lootPopup(s.Close)
		if s.Route == "Supply" && p.Box != (box{}) && (!s.Close.Requested || p.Kind == "nextCard") &&
			!s.Supply.layer(k, p.Card) {
			return evidence{Kind: "unready"}
		}
		return p
	case "RestRank", "LeaveRest":
		if s.Route != "Rest" || !f.active() || !f.has("Rest") {
			break
		}
		done := f.has("RestDone")
		l := f.light(box{925, 150, 260, 88})
		if k == "RestRank" && !done && l > 50 {
			return tap(f.find("Upgrade"))
		}
		if k == "LeaveRest" && done && l < 44 {
			return tap(f.find("Leave"))
		}
	case "SupplyLoot", "LeaveSupply":
		if s.Route == "Supply" {
			return f.supplyMenu(k, &s.Supply)
		}
	case "ReadRank":
		if f.has("RankTitle") && f.has("RankLabel") && f.has("EventHeroRankMark") {
			return mark()
		}
	case "PickRank", "Promote":
		if !f.has("RankTitle") || !f.has("RankLabel") || len(f.forbidden(box{330, 70, 330, 535})) != 0 {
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
		if s.Continued || !f.has("VictoryPage") || f.has("LevelPopup") || f.light(box{490, 649, 55, 36}) < 50 {
			break
		}
		loot, rank, hero := f.find("OpenLoot"), f.find("RankReward"), f.find("ExtraHero")
		buttons := f.all("RewardEdge")
		for _, button := range buttons {
			x, _ := center(button)
			matches := 0
			for _, action := range []box{loot, rank, hero} {
				if cx, _ := center(action); action != (box{}) && abs(cx-x) < 110 {
					matches++
				}
			}
			if matches > 1 {
				f.invalid = true
				return evidence{}
			}
			if matches == 0 {
				return evidence{}
			}
		}
		if loot != (box{}) {
			if k == "BattleLoot" && !s.Claimed {
				p := f.battleReward(loot, "BattleLootIcon", buttons)
				if p.Box != (box{}) {
					s.Claimed = true
				}
				return p
			}
			break
		}
		if rank != (box{}) {
			if k == "BattleRank" && !s.Ranked {
				p := f.battleReward(rank, "BattleRankIcon", buttons)
				if p.Box != (box{}) {
					s.Ranked = true
				}
				return p
			}
			break
		}
		if k == "ContinueBattle" && f.has("Claimed") {
			s.Pending = hero != (box{})
			s.Continued = true
			s.endBattle()
			p := tap(f.find("Continue"))
			if s.Pending {
				// An extra recruit changes the intent of Continue to a discard.
				p.Choices = []box{hero}
				p.Picture = f.sample(hero)
			}
			return p
		}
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
	ranks := []int{c.KnightRank, c.WarriorRank, c.SoulWeaverRank, c.ThiefRank}
	order := []int{0, 1, 2, 3}
	if slices.Max(ranks) > 0 {
		order = slices.DeleteFunc(order, func(i int) bool { return ranks[i] == 0 })
		sort.SliceStable(order, func(i, j int) bool { return ranks[order[i]] < ranks[order[j]] })
	}
	// A missed higher-priority class must not silently promote the next row.
	var classes [4][]box
	for i, role := range roles {
		classes[i] = f.all("Class" + role)
	}
	// A manually recruited mage can occupy a row outside the four target roles.
	mages := f.all("ClassMage")
	for _, mark := range f.all("EventHeroRankMark") {
		owners := 0
		for _, row := range mages {
			if abs(row[1]+37-mark[1]) <= 6 {
				owners++
			}
		}
		for _, list := range classes {
			for _, row := range list {
				if abs(row[1]+37-mark[1]) <= 6 {
					owners++
				}
			}
		}
		if owners != 1 {
			return evidence{}
		}
	}
	for _, i := range order {
		rows := classes[i]
		if len(rows) == 0 {
			continue
		}
		if len(rows) > 1 {
			pictures := f.all("Hero"+s.Party[i], box{350, 75, 305, 530})
			if len(pictures) != 1 {
				return evidence{}
			}
			rows = slices.DeleteFunc(rows, func(b box) bool { return abs(b[1]-pictures[0][1]) > 36 })
			if len(rows) != 1 {
				return evidence{}
			}
		}
		a := rows[0]
		rank := f.number("RankDigit", box{a[0] + 13, a[1] + 35, 17, 26})
		if rank < 1 || rank > 5 {
			return evidence{}
		}
		if rank == 5 {
			continue
		}
		b := box{350, a[1] - 10, 290, 80}
		picture := f.sample(face(b))
		if k == "PickRank" {
			s.Choice = b
			s.RankRole = i + 1
			s.Rank = rank
			s.Portrait = picture
			if f.gold(b) {
				return evidence{Box: b, Kind: "observe", Role: i + 1, Value: rank, Picture: picture}
			}
			return evidence{Box: b, Anchor: a, Role: i + 1, Value: rank, Picture: picture}
		}
		if s.Rank == rank && s.RankRole == i+1 && s.Choice == b && similar(picture, s.Portrait) && f.gold(b) && f.active() {
			return evidence{Box: f.find("RankButton"), Role: i + 1, Value: rank, Picture: picture}
		}
		break
	}
	return evidence{}
}
