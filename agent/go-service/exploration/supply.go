package exploration

import (
	"reflect"
	"slices"
)

// Scoped to the current map node. An opening request is not a loot claim.
type supply struct {
	Resume  []box `json:",omitempty"`
	Opened  bool
	Menu    sample
	Taken   bool
	Results bool
	Layers  int
	Last    string
	Cards   []lootCard
	Check   box
	Panel   sample
}

func (s supply) leaving() bool { return s.Check != (box{}) }

func (s supply) canOpen() bool {
	return !s.Taken && !s.leaving() && s.Layers == 0 && !s.Opened
}

func (s supply) selecting() bool { return s.Opened && !s.Taken && !s.leaving() }

// The two calls to _settle_reward_popups in EAB straddle an actual claim.
// Keep all prior identities even across that boundary. A reread of the
// selection, a JumpBack or a switch of popup kind never renews a budget.
func (s *supply) layer(kind string, card lootCard) bool {
	layers, last := s.Layers, s.Last
	if s.Taken && !s.Results {
		layers, last = 0, ""
	}
	if !s.Opened || s.leaving() || layers >= 3 {
		return false
	}
	if kind == "CloseLoot" {
		if !card.same(card) || slices.ContainsFunc(s.Cards, func(old lootCard) bool { return !old.distinct(card) }) {
			return false
		}
		s.Cards = append(slices.Clone(s.Cards), card)
	} else if kind == last || kind != "CloseLevel" && kind != "CloseRank" {
		return false
	}
	s.Results = s.Taken
	s.Layers = layers + 1
	s.Last = kind
	return true
}

// A room reached without a map selection has no proof of its origin. Verify
// both menu rows and exclude competing scenes before handing off to SupplyLoot.
// Both chest templates can match the same chest. Neither proves claim status.
func (f *frame) resumePanel(m supplyControls) []box {
	if m.loot == (box{}) || f.has("Modal") || f.restDialog() || f.has("LootChoice") ||
		f.has("LevelPopup") || f.has("RankResult") || f.has("EventLootClose") ||
		f.has("BuyTitle") || f.has("DiscardPrompt") || f.has("ExitText") ||
		f.has("AnyDetail") || f.has("EventCardLeft") || f.has("EventCardRight") ||
		f.has("RestStaticLeft") && f.has("RestStaticRoof") ||
		f.has("ShopFrame") && f.has("ShopDisplayBase") {
		return nil
	}
	return []box{m.top, m.bottom, m.leave}
}

func (f *frame) resumeSupply() evidence {
	if !f.has("SupplyKind") {
		return evidence{}
	}
	m := f.supplyControls()
	if panel := f.resumePanel(m); len(panel) == 3 && !f.invalid {
		return evidence{Kind: "observe", Box: m.loot, Choices: panel, Picture: f.supplyIdentity(m)}
	}
	return evidence{Kind: "unready"}
}

// Resume is a read-only handoff. The first actual opening still needs its
// normal three independent samples and cannot inherit a claim or transaction.
func (s *journal) resumeSupply(p candidate) bool {
	if !reflect.DeepEqual(*s, journal{Party: s.Party}) || p.Kind != "observe" || p.Next != nil ||
		p.Box == (box{}) || len(p.Choices) != 3 || len(p.Picture) != 24*12 ||
		!supplyStack(p.Choices[0], p.Choices[1]) || p.Choices[2] == (box{}) {
		return false
	}
	s.Route = "Supply"
	s.Supply.Resume = p.Choices
	s.Supply.Menu = p.Picture
	return true
}

func (f *frame) supplyMenu(k string, s *supply) evidence {
	if s.leaving() {
		return evidence{}
	}
	m := f.supplyControls()
	if k == "SupplyLoot" && s.canOpen() && m.loot != (box{}) {
		menu := f.supplyIdentity(m)
		if len(s.Resume) > 0 && (!slices.Equal(s.Resume, f.resumePanel(m)) || diff(s.Menu, menu) >= 8) {
			return evidence{}
		}
		s.Menu, s.Opened = menu, true
		return evidence{Box: m.loot, Refs: []box{m.top, m.leave}, Picture: menu}
	}
	if k == "LeaveSupply" && m.check != (box{}) {
		s.Check, s.Panel = m.check, f.sample(box{930, 380, 269, 63})
		return evidence{Box: m.leave, Refs: []box{m.top, m.bottom}, Choices: []box{m.check}, Picture: s.Panel}
	}
	return evidence{}
}

// DiscardText contains BOTH sentences. The identical warning on a ticket
// does not establish which page initiated the request.
func (s supply) warning(done, text, confirm, cancel []box, panel sample) evidence {
	if !s.leaving() || len(done) != 1 || done[0] != s.Check || !similar(s.Panel, panel) ||
		len(text) != 1 || len(confirm) != 1 || len(cancel) != 1 {
		return evidence{}
	}
	return evidence{Box: confirm[0], Choices: []box{cancel[0], text[0], done[0]}, Picture: panel}
}

func (f *frame) supplyWarning(s *journal) evidence {
	if s.Route != "Supply" || !s.Supply.leaving() || s.Pending || !f.has("DiscardPrompt") ||
		!f.has("SupplyKind") || f.has("ExitText") || f.has("BuyTitle") || f.has("BuyBorder") ||
		f.has("BuyControl") || f.has("BuyCancel") || f.has("TicketButton") || f.has("VictoryPage") {
		return evidence{}
	}
	return s.Supply.warning(f.all("SupplyDone"), f.all("DiscardText"), f.all("Confirm"), f.all("Cancel"), f.sample(box{930, 380, 269, 63}))
}

func (s *journal) handoff(step string) bool {
	if step != "ReadLoot" {
		return false
	}
	// This non-JumpBack observation has now passed both reads. PickLoot
	// owns its own deadline, even after three cancelled first captures.
	s.Close = lootClose{}
	return true
}
