package exploration

import (
	"encoding/json"
	"testing"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestRetryUsesOriginalRequest(t *testing.T) {
	target := evidence{Box: box{1021, 633, 135, 52}, Kind: "Ras", Role: 1, Choices: []box{{370, 80, 160, 260}}}
	r := request{Serial: 7, Step: "Hire", Before: journal{Party: [4]string{"Ras"}}, Target: target}
	s := journal{Request: &r, Hired: 1, Slot: 1}
	raw, err := json.Marshal(s)
	if err != nil || json.Unmarshal(raw, &s) != nil || s.Request.Before.Request != nil {
		t.Fatal("invalid journal snapshot")
	}
	fresh := target
	fresh.Box[0] += 2
	p := s.Request.retryTarget(fresh)
	if !s.accepts("Hire", p) || s.identity("Hire", fresh) != "7" || s.identity("OpenSlot", fresh) != "8" || s.Request.Before.Slot != 0 || s.Slot != 1 || s.Hired != 1 {
		t.Fatal("same request lost, or slot advanced twice")
	}
	for _, mutate := range []func(*candidate){
		func(p *candidate) { p.Kind = "Helga" }, func(p *candidate) { p.Role++ }, func(p *candidate) { p.Box[0]++ },
		func(p *candidate) { p.Choices = []box{{550, 80, 160, 260}} }, func(p *candidate) { p.InputIdentity = "8" }, func(p *candidate) { p.Retry = false },
	} {
		bad := p
		mutate(&bad)
		if s.accepts("Hire", bad) {
			t.Fatal("different hero, slot, selection or operation accepted")
		}
	}
}

func TestRetryUsesLatestButton(t *testing.T) {
	r := request{Serial: 1, Step: "FilterList", Target: evidence{Box: box{700, 24, 21, 18}, Kind: "Ras", Role: 1}}
	s := journal{Request: &r}
	fresh := r.Target
	fresh.Box = box{713, 18, 28, 21}
	p := r.retryTarget(fresh)
	if !s.accepts(r.Step, p) || p.Box != fresh.Box {
		t.Fatal("retry lost latest button")
	}
	for _, change := range []func(*candidate){
		func(p *candidate) { p.Kind = "Helga" }, func(p *candidate) { p.Role++ },
		func(p *candidate) { p.Box[0] = -1 }, func(p *candidate) { p.Box[1] = 710 },
		func(p *candidate) { p.Box[2] = 0 }, func(p *candidate) { p.InputIdentity = "2" },
	} {
		bad := p
		change(&bad)
		if s.accepts(r.Step, bad) {
			t.Fatal("different request, hero, slot or invalid box accepted")
		}
	}
}

func TestRetryPopupControls(t *testing.T) {
	old := evidence{Box: box{484, 436, 135, 42}, Refs: []box{{669, 436, 135, 42}}}
	fresh := evidence{Box: box{494, 436, 142, 42}, Refs: []box{{679, 436, 142, 42}}}
	if !old.sameForStep("CancelWarning", fresh) {
		t.Fatal("paired buttons moved together")
	}
	fresh.Refs[0] = box{}
	if old.sameForStep("CancelWarning", fresh) {
		t.Fatal("missing confirm button")
	}

	old = evidence{Box: box{1050, 140, 32, 32}, Kind: "CloseRank"}
	fresh = old
	fresh.Box[0] += 12
	if !old.sameForStep("SupplyPopup", fresh) {
		t.Fatal("rank close button moved")
	}
	level := evidence{Box: box{582, 624, 116, 28}, Kind: "CloseLevel", Refs: []box{{520, 600, 216, 70}, {590, 625, 20, 20}}}
	if old.sameForStep("SupplyPopup", level) || !level.sameForStep("SupplyPopup", level) {
		t.Fatal("wrong popup identity")
	}
	fresh = level
	fresh.Box[0]++
	if level.sameForStep("SupplyPopup", fresh) {
		t.Fatal("level tap point moved")
	}
}

func TestRetryLocksRandomChoiceAndPrice(t *testing.T) {
	pool := []box{{70, 520, 362, 131}, {450, 520, 362, 131}}
	e := evidence{Box: pool[1], Choices: pool, Refs: pool, Signature: "caption+price"}
	r := request{Serial: 2, Step: "ChooseEvent", EventPick: 2, Target: e}
	s := journal{Request: &r}
	frame := e
	frame.Box = pool[0]
	p := r.retryTarget(frame)
	if !s.accepts(r.Step, p) || p.Box != pool[1] || p.EventPick != 2 {
		t.Fatal("selected a different option")
	}
	frame.Signature = "caption+newPrice"
	if s.accepts(r.Step, r.retryTarget(frame)) {
		t.Fatal("changed caption or cost")
	}
	frame.Choices = pool[:1]
	if r.retryTarget(frame).Retry {
		t.Fatal("missing original choice")
	}
	offer := evidence{Box: box{786, 482, 73, 46}, Value: 50, Kind: "Investment"}
	r = request{Step: "Buy", Serial: 3, Target: offer}
	s = journal{Request: &r, Payment: true, Offer: 50, Price: 50, Route: "Shop"}
	if !s.accepts("Buy", r.retryTarget(offer)) {
		t.Fatal("original offer rejected")
	}
	offer.Value++
	if s.accepts("Buy", r.retryTarget(offer)) {
		t.Fatal("cost changed")
	}
	r.Step = "CancelPurchase"
	r.Target.Kind = "OtherItem"
	s.Cancel = true
	if s.accepts(r.Step, r.retryTarget(r.Target)) {
		t.Fatal("cancel after payment")
	}
	s.Payment = false
	if !s.accepts(r.Step, r.retryTarget(r.Target)) {
		t.Fatal("original cancellation lost")
	}
}

func TestRetryLootCardAndReadOnlyHandoff(t *testing.T) {
	hero := lootCard{Art: sample{5, 90, 20}, Name: sample{15, 40, 80}}
	item := lootCard{Art: sample{80, 20, 10}, Name: sample{80, 15, 40}, Text: sample{20, 10, 70}}
	for _, pair := range [][2]lootCard{{hero, item}, {item, hero}} {
		r := request{Serial: 4, Step: "CloseLoot", Target: evidence{Box: box{1050, 140, 32, 32}, Card: pair[0]}}
		s := journal{Request: &r, Close: lootClose{Card: pair[0], Requested: true, Delivered: true, Round: 1, Deadline: time.Now().Add(30 * time.Second).UnixMilli()}}
		if !s.accepts(r.Step, r.retryTarget(r.Target)) {
			t.Fatal("same card cannot retry")
		}
		other := r.Target
		other.Card = pair[1]
		if s.accepts(r.Step, r.retryTarget(other)) || s.identity(r.Step, other) != "4" {
			t.Fatal("new card before gap")
		}
		other.Kind = "nextCard"
		if s.identity(r.Step, other) != "5" {
			t.Fatal("new card did not get a separate identity")
		}
		g := target{rounds: map[int64]round{10: {parent: prefix + "CloseLoot", context: 3, listType: "on_error", items: []maa.NextItem{{Name: resumeLoot}, {Name: "FailedNode"}}}}}
		if !g.awaitingCard(10, s) || g.awaitingCard(11, s) {
			t.Fatal("unrelated recovery or original observation lost")
		}
		s.Close.OnlyResult = true
		if g.awaitingCard(10, s) || s.accepts(r.Step, r.retryTarget(r.Target)) {
			t.Fatal("result-only window reopened inputs")
		}
	}
}

func TestLootControlKeepsRequestStateSeparate(t *testing.T) {
	button := box{1050, 140, 32, 32}
	card := lootCard{Art: sample{5, 90, 20}, Name: sample{15, 40, 80}}
	f := frame{lootControl: &lootControl{button: button, card: card}}
	if p := f.lootPopup(lootClose{OnlyResult: true}); p.Box != (box{}) || p.Kind != "unready" {
		t.Fatal("result-only observation authorized a click")
	}
	if p := f.lootPopup(lootClose{}); p.Box != button || !p.Card.same(card) {
		t.Fatal("original request lost the current control")
	}
	f.invalid = true
	if p := f.lootPopup(lootClose{}); p.Box != (box{}) {
		t.Fatal("invalid frame reused the control")
	}
}

func TestRetryDoesNotCreditAgain(t *testing.T) {
	before := journal{Settled: true, Success: true}
	live := before
	if !live.credit() {
		t.Fatal("first credit")
	}
	r := request{Serial: 11, Step: "Again", Before: before, Target: tap(box{1018, 637, 138, 44})}
	live.Request = &r
	for range 2 {
		copy := r.Before
		if !copy.credit() || !live.accepts(r.Step, r.retryTarget(r.Target)) || live.Clears != 1 || live.Settled || r.Before.Clears != 0 {
			t.Fatal("retry changed business progress")
		}
	}
}

func TestSupplyAndMapRetryEvidence(t *testing.T) {
	menu := sample{20, 70, 35, 90}
	r := request{Serial: 1, Step: "SupplyLoot", Target: evidence{Box: box{1090, 450, 90, 50}, Picture: menu}}
	s := journal{Request: &r, Route: "Supply", Supply: supply{Opened: true, Menu: menu}}
	p := r.retryTarget(r.Target)
	if !s.accepts(r.Step, p) {
		t.Fatal("same menu rejected")
	}
	p.Picture = sample{20, 35, 90, 5}
	if s.accepts(r.Step, p) {
		t.Fatal("different menu accepted")
	}
	p.Picture = menu
	s.Supply.Layers++
	if s.accepts(r.Step, p) {
		t.Fatal("consumed layer ignored")
	}
	s.Supply.Layers = 0
	s.Supply.Taken = true
	if s.accepts(r.Step, p) {
		t.Fatal("claimed menu accepted")
	}
	s.Supply.Taken = false
	s.recordDelivery(r.Step, false)
	if s.accepts(r.Step, p) {
		t.Fatal("controller failure authorized another opening")
	}

	route := func(arrowY, shopY int, kind string) evidence {
		return routeEvidence(
			[]box{{928, arrowY, 23, 23}, {928, 234, 23, 23}},
			[]node{{kind, box{898, shopY, 89, 89}}, {"Elite", box{898, 257, 89, 89}}}, nil)
	}
	r = request{Serial: 2, Step: "Map", Target: route(124, 149, "Shop")}
	if s.identity("ResumeMap", route(130, 149, "Shop")) != "2" || !s.accepts("ResumeMap", r.retryTarget(route(130, 149, "Shop"))) || s.accepts("ResumeMap", r.retryTarget(route(130, 149, "Event"))) {
		t.Fatal("map reentry must retain the same request and target")
	}
	if !s.accepts("Map", r.retryTarget(route(130, 149, "Shop"))) {
		t.Fatal("floating arrow rejected a stable map")
	}
	if s.accepts("Map", r.retryTarget(route(130, 149, "Event"))) {
		t.Fatal("changed reachable branches accepted")
	}
	if s.accepts("Map", r.retryTarget(route(130, 160, "Shop"))) {
		t.Fatal("unselected icon outside map tolerance accepted")
	}
}

func TestPendingUnknownDoesNotAuthorizeInput(t *testing.T) {
	g := target{}
	check := func(hit *maa.CustomRecognitionResult, ok bool) {
		t.Helper()
		var detail struct {
			InputUnknown  bool
			InputIdentity string
			Retry         bool
		}
		if !ok || hit == nil || json.Unmarshal([]byte(hit.Detail), &detail) != nil || !detail.InputUnknown || detail.InputIdentity != "" || detail.Retry {
			t.Fatal("inconclusive observation reported as disappearance or eligible input")
		}
	}
	check(g.Run(nil, &maa.CustomRecognitionArg{CurrentTaskName: prefix + "Pending"}))
	for _, step := range []string{"Start", "Hire", "CloseFilter", "CloseLoot"} {
		s := journal{Request: &request{Step: step, Serial: 3}}
		check(g.pending(1, &frame{invalid: true}, settings{}, s))
		s.Request.OnlyResult = true
		if _, ok := g.pending(1, &frame{}, settings{}, s); ok {
			t.Fatal("result-only request must return to its original successors")
		}
	}
}
