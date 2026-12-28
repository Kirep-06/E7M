package exploration

import (
	"reflect"
	"slices"
	"time"
)

// Scoped to the current map node. An opening request is not a loot claim.
type supply struct {
	Resume  []box `json:",omitempty"`
	Opens   int
	RetryAt int64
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

func (s supply) canOpen(menu sample, now int64) bool {
	return !s.Taken && !s.leaving() && s.Layers == 0 && s.Opens < 3 &&
		(s.Opens == 0 || s.RetryAt > 0 && now >= s.RetryAt && similar(s.Menu, menu) && diff(s.Menu, menu) < 8)
}

func (s supply) selecting() bool { return s.Opens > 0 && !s.Taken && !s.leaving() }

// The two calls to _settle_reward_popups in EAB straddle an actual claim.
// Keep all prior identities even across that boundary. A reread of the
// selection, a JumpBack or a switch of popup kind never renews a budget.
func (s *supply) layer(kind string, card lootCard) bool {
	layers, last := s.Layers, s.Last
	if s.Taken && !s.Results {
		layers, last = 0, ""
	}
	if s.Opens == 0 || s.leaving() || layers >= 3 {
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
func (f *frame) resumePanel(leave, button box) []box {
	if leave == (box{}) || button == (box{}) || f.has("Modal") || f.has("LootChoice") ||
		f.has("LevelPopup") || f.has("RankResult") || f.has("EventLootClose") ||
		f.has("BuyTitle") || f.has("DiscardPrompt") || f.has("ExitText") ||
		f.has("AnyDetail") || f.has("EventCardLeft") || f.has("EventCardRight") ||
		f.has("RestStaticLeft") && f.has("RestStaticRoof") ||
		f.has("ShopFrame") && f.has("ShopDisplayBase") {
		return nil
	}
	top, bottom, ok := f.supplyRows()
	if !ok || button[0] < bottom[0] || button[1] < bottom[1] ||
		button[0]+button[2] > bottom[0]+bottom[2] || button[1]+button[3] > bottom[1]+bottom[3] {
		return nil
	}
	return []box{top, bottom, leave}
}

func (f *frame) resumeSupply() evidence {
	if !f.has("SupplyKind") {
		return evidence{}
	}
	// Probe on a disposable copy. Do not record an open or enable a warning.
	p := f.supplyMenu("SupplyLoot", &supply{})
	if p.Box != (box{}) {
		p.Choices = f.resumePanel(f.find("Leave"), p.Box)
		if len(p.Choices) == 3 && !f.invalid {
			p.Kind = "observe"
			return p
		}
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
	if s.leaving() || !f.active() || !f.has("SupplyKind") {
		return evidence{}
	}
	leave := f.find("Leave")
	if leave == (box{}) {
		return evidence{}
	}
	area := box{930, 380, 269, 63}
	l := f.light(area)
	if k == "SupplyLoot" && l > 51 && f.has("SupplyMenu") && !f.has("SupplyDone") {
		menu := f.sample(area)
		button := f.find("Supply")
		if button == (box{}) {
			return evidence{}
		}
		if len(s.Resume) > 0 && (!slices.Equal(s.Resume, f.resumePanel(leave, button)) || diff(s.Menu, menu) >= 8) {
			return evidence{}
		}
		if s.canOpen(menu, time.Now().UnixMilli()) {
			if s.Opens == 0 {
				s.Menu = menu
			}
			s.Opens++
			s.RetryAt = 0
			return evidence{Box: button, Picture: menu}
		}
	}
	if k == "LeaveSupply" && l < 45 {
		if done := f.all("SupplyDone"); len(done) == 1 {
			s.Check, s.Panel = done[0], f.sample(area)
			return evidence{Box: leave, Choices: done, Picture: s.Panel}
		}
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
