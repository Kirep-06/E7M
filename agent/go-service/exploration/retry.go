package exploration

import (
	"slices"
	"strconv"
	"strings"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

const journalKey = "__ExploreJournal"

// Keep just one request. Before never carries an older request. Re-evaluating
// it cannot commit the proposal a second time or re-draw a random choice.
type request struct {
	Serial     uint64
	Step       string
	Before     journal
	Target     evidence
	EventPick  int
	OnlyResult bool `json:",omitempty"`
}

func selectedStep(step string) (string, bool) {
	switch step {
	case "SelectedRank":
		return "PickRank", true
	case "SelectedLoot":
		return "PickLoot", true
	}
	return step, false
}

// A successor in the original graph starts a different operation. The few
// self-edges need positive evidence that the page or the object changed.
func (s journal) identity(step string, p evidence) string {
	r := s.Request
	if r == nil {
		return "1"
	}
	next := r.Step != step
	if mapStep(step) && mapStep(r.Step) {
		// 重登导航不代表完成选路。原地图同一目标仍属原请求。
		next = !r.Target.sameForStep(step, p)
	}
	if s.Route == "Shop" && s.Results.Groups > r.Before.Results.Groups && (step == "SupplyPopup" || step == "CloseLoot" || step == "ClosePurchase") {
		// A stable shelf acknowledged the previous group, even if a later
		// popup has the same appearance as the last one we closed.
		next = true
	}
	if !next {
		switch step {
		case "Fill":
			next = len(s.Items) > len(r.Before.Items) && !slices.EqualFunc(p.SlotItems, r.Target.SlotItems, slices.Equal[sample])
		case "PickDeparture":
			next = !slices.Contains(p.Choices, r.Target.Box)
		case "Narration", "ChooseEvent":
			next = diff(p.Picture, r.Target.Picture) >= 8
		case "SupplyPopup":
			next = p.Kind != r.Target.Kind
		case "CloseLoot":
			next = p.Kind == "nextCard" && s.Close.nextCard(p.Card)
		case "ScrollForward", "ScrollBack":
			next = true // Each verified search step advances the fixed 8+16 sequence.
		}
	}
	n := r.Serial
	if next {
		n++
	}
	return strconv.FormatUint(n, 10)
}

func mapStep(step string) bool { return step == "Map" || step == "ResumeMap" }

func (s journal) accepts(step string, p candidate) bool {
	r := s.Request
	if r == nil || r.OnlyResult || (r.Step != step && !(mapStep(step) && mapStep(r.Step))) || !p.Retry || p.InputIdentity != strconv.FormatUint(r.Serial, 10) || p.EventPick != r.EventPick || !r.Target.sameForStep(step, p.evidence) {
		return false
	}
	if step == "SupplyLoot" {
		return s.Route == "Supply" && s.Supply.selecting() && s.Supply.Layers == 0 && similar(s.Supply.Menu, p.Picture)
	}
	if step == "Buy" {
		return s.Payment && s.Route == "Shop" && s.Price > 0 && s.Offer >= s.Price && p.Kind == "Investment" && s.Price == p.Value
	}
	if step == "CancelPurchase" {
		return s.Cancel && !s.Payment
	}
	if step == "CloseLoot" {
		return s.Close.Requested && !s.Close.OnlyResult && !s.Close.expired(time.Now().UnixMilli()) && s.Close.Card.same(p.Card)
	}
	return true
}

// These four operations already required a successful controller response
// before a further input. An uncertain return keeps the receipt path live.
func (s *journal) recordDelivery(step string, delivered bool) {
	switch step {
	case "Buy", "CancelPurchase", "SupplyLoot", "CloseLoot":
		s.Request.OnlyResult = !delivered
	}
}

func (r request) retryTarget(fresh evidence) candidate {
	p := candidate{evidence: fresh, Retry: true, InputIdentity: strconv.FormatUint(r.Serial, 10), EventPick: r.EventPick}
	if r.Step == "ChooseEvent" || r.Step == "PickDeparture" {
		i := slices.Index(fresh.Choices, r.Target.Box)
		if i < 0 || r.Step == "ChooseEvent" && i+1 != r.EventPick {
			return candidate{}
		}
		p.Box = fresh.Choices[i]
	}
	return p
}

// A miss tells Repeat to leave the old operation. Keep an inconclusive
// frame distinct from both a miss and an actionable candidate.
func unknownInput() (*maa.CustomRecognitionResult, bool) {
	return &maa.CustomRecognitionResult{Box: point(640, 360), Detail: `{"InputUnknown":true}`}, true
}

// Probe only legal successors, on a disposable journal per candidate. Never
// run their full recognizers: those may draw choices, wait or take captures.
func (f *frame) successor(cfg settings, s journal) bool {
	n, err := f.ctx.GetNode(prefix + s.Request.Step)
	if err != nil || n == nil {
		return false
	}
	for _, item := range n.Next {
		k, business := strings.CutPrefix(item.Name, prefix)
		if !business || k == "Date" || k == "DateRelogin" || k == "ObserveLoot" {
			continue
		}
		next := s
		p := f.evaluate(k, cfg, &next)
		if f.invalid {
			return false
		}
		if p.Box != (box{}) && (k != s.Request.Step || s.identity(k, p) != strconv.FormatUint(s.Request.Serial, 10)) {
			return true
		}
	}
	return false
}

// Only probe the title when the original operation and its successors all
// missed. A hit returns control to the parent list, which verifies a fresh frame.
func (f *frame) pendingMiss() (*maa.CustomRecognitionResult, bool) {
	if !f.invalid && f.recognize("EnterGame") != nil {
		return nil, false
	}
	return unknownInput()
}

// Called only by Repeat on its own fresh frame. No captures, waits, writes
// to the live journal or additional search attempts belong here.
func (t *target) pending(task int64, f *frame, cfg settings, s journal) (*maa.CustomRecognitionResult, bool) {
	r := s.Request
	if r == nil || f.invalid {
		return unknownInput()
	}
	if r.OnlyResult {
		return nil, false
	}
	if !f.inputClear() {
		// The original list owns login, date and known popup handling.
		if f.invalid || f.recognize("InLogin") == nil && f.recognize("InDateChange") == nil && f.recognize("InCommonPopup") == nil {
			return unknownInput()
		}
		return nil, false
	}
	step := r.Step
	switch step {
	case "Buy":
		if !cfg.Shop || f.successor(cfg, s) {
			return nil, false
		}
	case "PickHero":
		if f.selectedCopy([]box{s.Choice}, s.Choice) != (box{}) {
			return nil, false
		}
	case "PickDeparture":
		if f.gold(s.Choice) {
			return nil, false
		}
	case "Map", "ResumeMap":
		if f.has("AnyDetail") {
			return nil, false
		}
	case "CloseLoot":
		changes := t.changes(task)
		if changes.gone || changes.different || changes.exhausted() {
			return nil, false
		}
		// During the gap the HUD and close icon remain visible. Preserve
		// the existing handoff to the next card, without claiming it.
		observed := f.lootPopup(s.Close)
		if observed.Kind == "cardGap" || observed.Kind == "nextCard" || observed.Kind == "otherCard" {
			if !f.invalid {
				t.observeCard(task, observed)
			}
			return nil, false
		}
		if !s.Close.Card.same(observed.Card) {
			if !f.invalid && f.successor(cfg, s) {
				return nil, false
			}
			return f.pendingMiss()
		}
	}
	before := r.Before
	fresh := f.evaluate(step, cfg, &before)
	if f.invalid {
		return unknownInput()
	}
	p := r.retryTarget(fresh)
	if s.accepts(step, p) {
		return p.result()
	}
	if fresh.Box != (box{}) && !r.Target.sameObject(step, p.evidence) {
		// Selected state, changed identity or changed intent ends the old input.
		return nil, false
	}
	if f.successor(cfg, s) {
		return nil, false
	}
	return f.pendingMiss()
}
