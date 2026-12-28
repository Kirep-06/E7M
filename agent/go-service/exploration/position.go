package exploration

import (
	"slices"

	"e7m/agent/go-service/pkg/recogtarget"
)

// Classify the effect of the operation, including actions which use a fixed
// point. A risk tier by itself never makes such a point a detected control.
func positionRisk(step string) recogtarget.Risk {
	switch step {
	case "Map", "ResumeMap":
		return recogtarget.RiskMap
	case "FilterList", "CloseFilter", "ScrollForward", "ScrollBack", "Auto", "CancelWarning",
		"CancelSupply", "SupplyLoot", "LeaveSupply", "SupplyPopup", "CloseRank", "CloseLevel",
		"CloseLoot", "CancelPurchase":
		return recogtarget.RiskNormal
	case "ContractCard", "OpenSlot", "SelectElement", "PickHero", "PickRank", "PickLoot",
		"PickDeparture", "Fill", "OpenOffer":
		return recogtarget.RiskSelection
	case "Start", "Again", "ChooseTheme", "Hire", "Fallback", "Join",
		"EnterBattle", "EnterElite", "EnterBoss", "EnterRest", "EnterSupply", "EnterEvent",
		"EnterShop", "BeginBattle", "SkipStory", "ConfirmStory", "RestRank", "Promote",
		"CompletedRank", "LeaveRest", "ConfirmSupply", "TakeLoot", "BattleLoot", "BattleRank",
		"ContinueBattle", "SkipTicket", "Discard", "EventRank", "AfterRank", "ChooseEvent",
		"Narration", "ExecuteDeparture", "ConfirmDeparture", "Consume", "Buy", "ClosePurchase",
		"ExitBought", "ExitShop", "ConfirmExit", "Defeat", "Score":
		return recogtarget.RiskIrreversible
	default:
		return 0
	}
}

func (p evidence) targetBoxes() []box {
	if len(p.Refs) > 0 {
		return p.Refs
	}
	if p.anchor != (box{}) {
		return []box{p.anchor}
	}
	return []box{p.Box}
}

// Only the detected control may move. The identity, ordered alternatives,
// locked positions and samples belong to the individual business operation.
func (a evidence) sameObject(step string, b evidence) bool {
	if a.Kind == "observe" || b.Kind == "observe" || a.Box == (box{}) || b.Box == (box{}) || len(a.Refs) != len(b.Refs) ||
		(step == "Map" || step == "ResumeMap") != slices.Contains(priority, a.Kind) {
		return false
	}
	switch step {
	case "CloseLoot", "ClosePurchase":
		if !a.Card.same(b.Card) {
			return false
		}
	case "PickDeparture":
		return len(a.Refs) > 0 && len(a.Refs) == len(a.Choices) && a.same(b)
	case "ChooseEvent":
		return a.signature != "" && a.signature == b.signature && len(a.Refs) > 0 && slices.Equal(a.Refs, b.Refs) && a.same(b)
	case "CloseFilter", "CloseLevel", "Consume":
		return len(a.Refs) == 2 && a.same(b)
	case "PickLoot":
		return len(a.Refs) == 3 && a.same(b)
	case "ScrollForward", "ScrollBack", "Narration", "ExecuteDeparture":
		return len(a.Refs) == 1 && a.same(b)
	case "SupplyPopup":
		if a.Kind == "CloseLevel" {
			return len(a.Refs) == 2 && a.same(b)
		}
	case "OpenOffer", "Fill", "PickRank":
		if a.anchor == (box{}) || b.anchor == (box{}) {
			return false
		}
	}
	a.Box[0], a.Box[1] = b.Box[0], b.Box[1]
	return a.same(b)
}

// Keep the first observation until the final capture. Neither a sliding
// two-frame window nor a chain of pairwise image differences is sufficient.
func (c candidate) compare(step string, fresh evidence) (same, stable bool) {
	if !c.sameObject(step, fresh) || c.first != nil && !c.first.sameObject(step, fresh) {
		return false, false
	}
	a, b := c.targetBoxes(), fresh.targetBoxes()
	risk := positionRisk(step)
	var start []box
	if c.first != nil {
		start = c.first.targetBoxes()
	}
	for i := range a {
		if start == nil {
			if !recogtarget.WithinDrift(risk, a[i], b[i]) {
				return true, false
			}
			continue
		}
		if !recogtarget.WithinDrift(risk, start[i], a[i], b[i]) {
			return true, false
		}
		// Continuing motion in the same direction is not a settled observation.
		for axis := 0; axis < 2; axis++ {
			if (a[i][axis]-start[i][axis])*(b[i][axis]-a[i][axis]) > 0 {
				return true, false
			}
		}
	}
	return true, true
}
