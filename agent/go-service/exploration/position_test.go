package exploration

import (
	"strings"
	"testing"
)

func TestPositionRisk(t *testing.T) {
	seen := map[string]bool{}
	for _, row := range []struct {
		radius int
		steps  string
	}{
		{2, "Start Again ChooseTheme Hire Fallback CostReturn Join EnterBattle EnterElite EnterBoss EnterRest EnterSupply EnterEvent EnterShop BeginBattle SkipStory ConfirmStory RestRank Promote CompletedRank LeaveRest ConfirmSupply TakeLoot BattleLoot BattleRank ContinueBattle SkipTicket Discard EventRank AfterRank ChooseEvent Narration ExecuteDeparture ConfirmDeparture Consume Buy ClosePurchase ExitBought ExitShop ConfirmExit Defeat Score"},
		{3, "ContractCard OpenSlot SelectElement PickHero PickRank PickLoot PickDeparture Fill OpenOffer"},
		{5, "FilterList CloseFilter ScrollForward ScrollBack Auto CancelWarning CancelSupply SupplyLoot LeaveSupply SupplyPopup CloseRank CloseLevel CloseLoot CancelPurchase"},
		{10, "Map ResumeMap"},
	} {
		for _, step := range strings.Fields(row.steps) {
			if seen[step] || int(positionRisk(step)) != row.radius {
				t.Errorf("%s: duplicate or incorrect tier", step)
			}
			seen[step] = true
		}
	}
	if len(seen) != 67 || positionRisk("Unknown") != 0 || positionRisk("CheckBalance") != 0 {
		t.Fatal("unexpected input coverage")
	}
}

func TestFirstInputChecks(t *testing.T) {
	for _, tc := range []struct {
		checks int
		steps  string
	}{
		{0, "FilterList CloseFilter Auto CancelWarning CancelSupply SupplyPopup CloseRank CloseLevel"},
		{1, "SupplyLoot LeaveSupply CloseLoot CancelPurchase"},
		{1, "EventRank BattleRank"},
		{2, "ScrollForward ScrollBack Map ResumeMap OpenOffer Buy ClosePurchase PickHero CostReturn Hire"},
	} {
		for _, step := range strings.Fields(tc.steps) {
			if got := firstInputChecks(step); got != tc.checks {
				t.Errorf("%s: got %d checks after initial frame, want %d", step, got, tc.checks)
			}
		}
	}
}

func TestPositionSegment(t *testing.T) {
	for _, tc := range []struct {
		step, kind string
		limit      int
	}{
		{"Map", "Supply", 10}, {"ResumeMap", "Event", 10}, {"SupplyLoot", "", 5}, {"LeaveSupply", "", 5}, {"FilterList", "Coli", 5}, {"SelectElement", "Ice", 3}, {"PickHero", "Coli", 3}, {"Buy", "Investment", 2}, {"ContinueBattle", "", 2}, {"ConfirmSupply", "", 2},
	} {
		sampleAt := func(x, y int) evidence {
			return evidence{Box: box{500 + x, 400 + y, 40, 30}, Kind: tc.kind, Picture: sample{20, 60, 10}}
		}
		d := tc.limit
		for _, pos := range [][2]int{{d, d}, {-d, d}, {d, -d}, {-d, -d}, {d + 1, 0}, {0, -d - 1}} {
			initial := sampleAt(0, 0)
			latest := sampleAt(pos[0], pos[1])
			latest.Box[2] += d
			latest.Box[3] -= d
			c := candidate{evidence: initial}
			want := abs(pos[0]) <= d && abs(pos[1]) <= d
			miss := c.cancelOnTransition(tc.step, latest, journal{Steps: 2}, true, true)
			if miss == want || (c.Next != nil) != want || want && (c.Box != latest.Box || c.Next.Steps != 2) {
				t.Fatal(tc.step, pos, "boundary")
			}
		}
		for _, seq := range []struct {
			mid, end int
			ok       bool
		}{{d, d, true}, {0, d, true}, {d, -d, false}, {-d, d, false}, {d, 2 * d, false}, {1, 2, false}} {
			c := candidate{evidence: sampleAt(0, 0)}
			if c.cancelOnTransition(tc.step, sampleAt(seq.mid, 0), journal{Steps: 2}, true, true) || c.Next == nil {
				t.Fatal(tc.step, "first pair")
			}
			latest := sampleAt(seq.end, 0)
			miss := c.cancelOnTransition(tc.step, latest, journal{Steps: 3}, true, true)
			if miss == seq.ok || (c.Next != nil) != seq.ok || seq.ok && (c.Box != latest.Box || c.Next.Steps != 3) {
				t.Fatal(tc.step, seq, "rolling position or old frame")
			}
		}
	}
}

func TestMapArrowAndIconMotion(t *testing.T) {
	frame := func(arrowY, iconY int) evidence {
		return routeEvidence([]box{{928, arrowY, 23, 23}}, []node{{"Event", box{899, iconY, 81, 83}}}, nil)
	}
	for _, step := range []string{"Map", "ResumeMap"} {
		first := frame(131, 149)
		c := candidate{first: &first, evidence: frame(127, 149)}
		if _, stable := c.compare(step, frame(123, 149)); !stable {
			t.Fatal(step, "floating arrow rejected a stationary icon")
		}
		c.evidence = frame(127, 145)
		if _, stable := c.compare(step, frame(123, 141)); stable {
			t.Fatal(step, "scrolling map allowed input")
		}
		if _, stable := c.compare(step, frame(90, 149)); stable {
			t.Fatal(step, "unpaired arrow allowed input")
		}
	}
}

func TestMapTargetReferences(t *testing.T) {
	route := func(delta int) evidence {
		icon := box{893, 149, 91 + delta, 89 - delta}
		return evidence{Kind: "Supply", Signature: "Supply/", Box: icon, Refs: []box{icon, icon}}
	}
	for _, step := range []string{"Map", "ResumeMap"} {
		first := route(0)
		for _, d := range []int{-11, -10, 1, 10, 11} {
			if first.sameForStep(step, route(d)) != (abs(d) <= 10) {
				t.Fatal(step, "map size boundary", d)
			}
		}
		c := candidate{first: &first, evidence: route(10)}
		if _, stable := c.compare(step, route(-1)); stable {
			t.Fatal(step, "rolling size range")
		}
		other := route(1)
		other.Signature = "Supply/Rest/"
		mismatch := route(1)
		mismatch.Refs[0] = first.Box
		if first.sameForStep(step, other) || first.sameForStep(step, mismatch) || mismatch.sameForStep(step, first) {
			t.Fatal(step, "changed route or mismatched selected icon")
		}
	}
}

func TestPositionIdentity(t *testing.T) {
	a := evidence{Box: box{350, 100, 290, 80}, Anchor: box{375, 110, 31, 30}, Role: 1, Value: 2, Picture: sample{15, 90, 35}}
	b := a
	b.Anchor[1] += 3
	b.Anchor[2] += 3
	b.Box[1] += 3
	if !a.sameForStep("PickRank", b) {
		t.Fatal("same row and class")
	}
	for _, change := range []func(*evidence){
		func(p *evidence) { p.Role++ },
		func(p *evidence) { p.Value++ },
		func(p *evidence) { p.Anchor[2]++ },
		func(p *evidence) { p.Anchor[0] += 4 },
		func(p *evidence) { p.Anchor = box{} },
		func(p *evidence) { p.Picture = sample{30, 70, 90} },
		func(p *evidence) { p.Box[3]++ },
	} {
		v := b
		change(&v)
		if a.sameForStep("PickRank", v) {
			t.Fatal("accepted changed role, rank, face or anchor", v)
		}
	}
	button := tap(box{578, 635, 125, 46})
	ticket := button
	ticket.Choices = []box{{860, 511, 90, 36}}
	if button.sameForStep("ContinueBattle", ticket) || ticket.sameForStep("ContinueBattle", button) {
		t.Fatal("continue intent changed")
	}
	if button.sameForStep("ClosePurchase", button) || button.sameForStep("Unknown", button) {
		t.Fatal("bare control")
	}
	fixed := button
	fixed.Box[0]++
	for _, step := range []string{"Consume", "CloseLevel", "Narration", "ExecuteDeparture", "PickLoot", "ScrollBack", "CloseFilter"} {
		if button.sameForStep(step, fixed) {
			t.Fatal("fixed point drift", step)
		}
	}
	changed := button
	changed.Kind = "observe"
	if changed.sameForStep("PickLoot", button) {
		t.Fatal("observation became input")
	}
	transition := candidate{evidence: button}
	if !transition.cancelOnTransition("PickLoot", changed, journal{}, true, true) || transition.Next != nil {
		t.Fatal("already selected card must be observed again without a tap")
	}
	c := candidate{evidence: evidence{Box: button.Box, Picture: sample{10}}}
	for i, v := range []byte{16, 22} {
		c.cancelOnTransition("SupplyLoot", evidence{Box: button.Box, Picture: sample{v}}, journal{}, true, true)
		if (c.Next != nil) != (i == 0) {
			t.Fatal("rolling picture difference")
		}
	}
}

func TestFixedInputLandmarks(t *testing.T) {
	for _, tc := range []struct {
		step     string
		n, limit int
	}{
		{"PickLoot", 3, 3}, {"CloseFilter", 2, 5}, {"ScrollBack", 1, 5}, {"ScrollForward", 1, 5},
		{"CloseLevel", 2, 5}, {"Narration", 1, 2}, {"ExecuteDeparture", 1, 2}, {"Consume", 2, 2},
	} {
		a := tap(point(640, 360))
		if a.sameForStep(tc.step, a) {
			t.Fatal(tc.step, "constant without landmarks")
		}
		for i := 0; i < tc.n; i++ {
			a.Refs = append(a.Refs, box{300 + 320*i, 530, 40, 30})
		}
		for i := range a.Refs {
			b := a
			b.Refs = append([]box(nil), a.Refs...)
			b.Refs[i][0] += tc.limit
			c := candidate{evidence: a}
			if c.cancelOnTransition(tc.step, b, journal{}, true, true) || c.Next == nil || c.Box != a.Box {
				t.Fatal(tc.step, i, "safe target must remain fixed")
			}
			b.Refs[i][0]++
			if a.sameForStep(tc.step, b) {
				t.Fatal(tc.step, i, "out of range reference")
			}
			b.Refs[i] = box{}
			if a.sameForStep(tc.step, b) {
				t.Fatal(tc.step, i, "lost reference")
			}
		}
	}
}

func TestRankReobserve(t *testing.T) {
	for _, step := range []string{"EventRank", "BattleRank"} {
		sample := func(dx, dy, dw, dh int) evidence {
			f := frame{}
			if step == "EventRank" {
				return f.rewardTarget(box{595 + dx, 459 + dy, 90 + dw, 31 + dh}, box{610, 160, 70, 76}, []box{{534, 454, 21, 49}}, box{584, 630, 111, 39}, box{514, 114, 252, 426})
			}
			return f.rewardTarget(box{595 + dx, 514 + dy, 90 + dw, 31 + dh}, box{600, 215, 80, 80}, []box{{534, 505, 21, 49}}, box{}, box{})
		}
		a := sample(0, 0, 0, 0)
		next := journal{Ranked: true, Steps: 7, EventStart: 55}
		for _, b := range []evidence{sample(1, 5, -1, -3), sample(0, 0, -3, 0), sample(0, 0, 0, 3), sample(0, 5, 0, 0), sample(-3, 0, 0, 0)} {
			c := candidate{evidence: a, Next: &journal{Ranked: true}}
			if b.Box == (box{}) || !c.cancelOnTransition(step, b, next, true, true) || c.Next != nil {
				t.Fatal(step, b, "stale authorization")
			}
			fresh := candidate{evidence: b}
			end := b
			end.Box[0] += 2
			end.Refs = append([]box(nil), b.Refs...)
			end.Refs[0] = end.Box
			if fresh.cancelOnTransition(step, end, next, true, true) || fresh.Next == nil || !fresh.Next.Ranked || fresh.Next.Steps != 7 || fresh.Next.EventStart != 55 || fresh.Box != end.Box {
				t.Fatal(step, "new segment")
			}
		}
		other := sample(0, 0, 0, 0)
		other.Refs[1][0] += 266
		for _, tc := range []struct {
			b                       evidence
			valid, clear, reobserve bool
		}{{other, true, true, false}, {a, false, true, false}, {a, true, false, true}, {evidence{}, true, true, true}} {
			c := candidate{evidence: a, Next: &next}
			if c.cancelOnTransition(step, tc.b, next, tc.valid, tc.clear) != tc.reobserve || c.Next != nil {
				t.Fatal(step, "conflict, invalid or obstruction")
			}
		}
	}
}
