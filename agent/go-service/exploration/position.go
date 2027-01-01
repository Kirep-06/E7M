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
	case "Start", "Again", "ChooseTheme", "Hire", "Fallback", "CostReturn", "Join",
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
	if p.Anchor != (box{}) {
		return []box{p.Anchor}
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
	case "Hire", "Fallback", "CostReturn":
		// A missing hero fallback has no portrait. Never mix it with a disabled hire.
		if len(a.Choices) != len(b.Choices) || len(a.Choices) > 1 {
			return false
		}
		a.Choices = b.Choices
	case "Map", "ResumeMap":
		if a.Signature != b.Signature {
			return false
		}
		// 选中图标同时是第一项参照，原框与路线上的其他参照一起按地图档复核。
		if len(a.Refs) > 0 {
			if a.Box != a.Refs[0] || b.Box != b.Refs[0] {
				return false
			}
			a.Box = b.Box
		}
	case "EventRank", "BattleRank":
		if !a.sameRankCard(step, b) {
			return false
		}
		// 原始文字框仍在 Refs[0]，尺寸变化不等同于换卡。
		a.Box = b.Box
	case "CloseLoot", "ClosePurchase":
		if !a.Card.same(b.Card) {
			return false
		}
	case "PickDeparture":
		return len(a.Refs) > 0 && len(a.Refs) == len(a.Choices) && a.same(b)
	case "ChooseEvent":
		return a.Signature != "" && a.Signature == b.Signature && len(a.Refs) > 0 && slices.Equal(a.Refs, b.Refs) && a.same(b)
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
		if a.Anchor == (box{}) || b.Anchor == (box{}) {
			return false
		}
	}
	// 直接识别的目标框由 position 统一核对四维极差。另有锚点时保留业务区域尺寸检查。
	if len(a.Refs) == 0 && a.Anchor == (box{}) && b.Anchor == (box{}) {
		a.Box = b.Box
	} else {
		a.Box[0], a.Box[1] = b.Box[0], b.Box[1]
	}
	return a.same(b)
}

// Keep the first observation until the final capture. Neither a sliding
// two-frame window nor a chain of pairwise image differences is sufficient.
func (c candidate) compare(step string, fresh evidence) (same, stable bool) {
	r, _ := c.position(step, fresh)
	return r.Reason != "identity" && r.Reason != "invalid_box", r.Reason == ""
}

func (c candidate) position(step string, fresh evidence) (recogtarget.Position, int) {
	if !c.sameObject(step, fresh) || c.first != nil && !c.first.sameObject(step, fresh) {
		return recogtarget.Position{Reason: "identity"}, 0
	}
	// The selected portrait and the actual button have separate drift limits.
	if (step == "Hire" || step == "Fallback" || step == "CostReturn") && len(fresh.Choices) == 1 {
		portraits := []box{c.Choices[0], fresh.Choices[0]}
		if c.first != nil {
			portraits = []box{c.first.Choices[0], c.Choices[0], fresh.Choices[0]}
		}
		if r := recogtarget.CheckPosition(recogtarget.RiskSelection, portraits...); r.Reason != "" {
			return r, 0
		}
	}
	a, b := c.targetBoxes(), fresh.targetBoxes()
	risk := positionRisk(step)
	var start []box
	if c.first != nil {
		start = c.first.targetBoxes()
	}
	var result recogtarget.Position
	for i := range a {
		if start == nil {
			result = recogtarget.CheckPosition(risk, a[i], b[i])
		} else {
			result = recogtarget.CheckPosition(risk, start[i], a[i], b[i])
		}
		if result.Reason != "" {
			return result, i
		}
	}
	return result, len(a) - 1
}
