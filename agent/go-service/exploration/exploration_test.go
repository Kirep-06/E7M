package exploration

import (
	"encoding/json"
	"errors"
	"image/png"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestSupplyMenuStability(t *testing.T) {
	before := evidence{Box: box{923, 388, 138, 49}, Picture: sample{30, 60, 90}}
	stable := before
	stable.Box[0] = 922
	animated := stable
	animated.Picture = sample{50, 80, 110}
	for _, step := range []string{"SupplyLoot", "LeaveSupply"} {
		next := journal{Route: "Supply", Supply: supply{Opened: true}}
		c := candidate{evidence: before}
		if !supplyMenuStep(step) || c.cancelOnTransition(step, stable, next, true, true) || c.Next == nil ||
			c.cancelOnTransition(step, stable, next, true, true) || c.Next == nil || c.Box != stable.Box {
			t.Fatal(step, "923 to stable 922 must use the last capture")
		}
		c = candidate{evidence: stable}
		if !c.cancelOnTransition(step, animated, next, true, true) || c.Next != nil {
			t.Fatal(step, "unsettled menu picture")
		}
		c = candidate{evidence: stable}
		if c.cancelOnTransition(step, stable, next, true, true) || c.Next == nil {
			t.Fatal(step, "stable observation")
		}
		for _, tc := range []struct {
			frame                       evidence
			valid, clear, cancel, ready bool
		}{
			{stable, true, true, false, true},
			{before, true, true, false, true},
			{evidence{Box: stable.Box, Choices: []box{before.Box}}, true, true, false, false},
			{animated, true, true, true, false},
			{stable, true, false, true, false},
			{stable, false, true, false, false},
			{evidence{}, true, true, true, false},
		} {
			final := c
			if final.cancelOnTransition(step, tc.frame, next, tc.valid, tc.clear) != tc.cancel ||
				(final.Next != nil) != tc.ready || tc.ready && (final.Box != tc.frame.Box || !final.Next.Supply.Opened) {
				t.Fatal(step, "incorrect final decision", tc)
			}
		}
	}
	c := candidate{evidence: before}
	stable.Box[0] = 920
	if supplyMenuStep("ConfirmSupply") || !c.cancelOnTransition("ConfirmSupply", stable, journal{}, true, true) || c.Next != nil {
		t.Fatal("unclaimed warning must not inherit the menu tier")
	}
}

func TestSupplyMenuAndClaim(t *testing.T) {
	s := supply{}
	if !s.canOpen() || s.selecting() {
		t.Fatal("unexpected initial state")
	}
	s.Opened = true
	if s.canOpen() || !s.selecting() {
		t.Fatal("opening reentered outside Repeat")
	}
	s.Taken = true
	if s.canOpen() || s.selecting() {
		t.Fatal("claim reopened")
	}
}

func TestSupplyPopupHistory(t *testing.T) {
	a := lootCard{Art: sample{5, 90, 20}, Name: sample{15, 40, 80}, Text: sample{20, 10, 70}}
	b := lootCard{Art: a.Name, Name: a.Art, Text: a.Text}
	var s supply
	if s.layer("CloseLoot", a) {
		t.Fatal("no opening request")
	}
	s.Opened = true
	if !s.layer("CloseLoot", a) || !s.layer("CloseRank", lootCard{}) || s.layer("CloseRank", lootCard{}) ||
		s.layer("CloseLoot", a) || !s.layer("CloseLoot", b) || s.layer("CloseLevel", lootCard{}) ||
		s.Layers != 3 || len(s.Cards) != 2 {
		t.Fatal("popup history or layer budget lost")
	}
	if s.canOpen() || !s.selecting() {
		t.Fatal("intermediate reward should only allow selection, not opening again")
	}
	s.Taken = true
	if s.layer("CloseLoot", a) || s.Results || s.Layers != 3 {
		t.Fatal("old card started a new group after a claim")
	}
	if !s.layer("CloseLevel", lootCard{}) || s.selecting() || s.Layers != 1 || !s.Results ||
		!s.layer("CloseRank", lootCard{}) || !s.layer("CloseLevel", lootCard{}) ||
		s.layer("CloseRank", lootCard{}) || s.layer("CloseLoot", b) {
		t.Fatal("post-claim layer count, history or selection")
	}
}

func TestSupplyLeaveEvidence(t *testing.T) {
	done := []box{{1180, 395, 40, 42}}
	text, yes, no := []box{{505, 285, 267, 62}}, []box{{724, 444, 50, 30}}, []box{{504, 444, 50, 30}}
	panel, dim := sample{20, 70, 40, 90}, sample{10, 35, 20, 45}
	var s supply
	if s.warning(done, text, yes, no, dim).Box != (box{}) {
		t.Fatal("a matching warning alone granted confirmation")
	}
	s.Check, s.Panel = done[0], panel
	base := s.warning(done, text, yes, no, dim)
	if base.Box != yes[0] || s.selecting() || s.canOpen() {
		t.Fatal("completed supply handoff")
	}
	for _, bad := range []evidence{
		s.warning(nil, text, yes, no, dim), s.warning([]box{{1178, 395, 40, 42}}, text, yes, no, dim),
		s.warning(done, nil, yes, no, dim), s.warning(done, text, yes, nil, dim), s.warning(done, text, nil, no, dim),
		s.warning(done, text, append(yes, no...), no, dim), s.warning(done, text, yes, no, sample{60, 15, 75, 0}),
	} {
		if bad.Box != (box{}) || base.same(bad) {
			t.Fatal("ambiguous warning accepted")
		}
	}
	for _, step := range []string{"LeaveSupply", "ConfirmSupply"} {
		ok := &maa.ActionDetail{Success: true}
		if !afterInput(step, false, ok, nil) || afterInput(step, false, ok, errors.New("unknown")) ||
			afterInput(step, false, nil, nil) || afterInput(step, false, &maa.ActionDetail{}, nil) {
			t.Fatal("bad supply action receipt", step)
		}
	}
}

func TestReadLootHandoff(t *testing.T) {
	s := journal{Route: "Event", Close: lootClose{Round: 2, Deadline: 30000, OnlyResult: true}}
	for _, k := range []string{"ReadEvent", "Fighting", "ObserveLoot", "PickLoot"} {
		if s.handoff(k) || !s.Close.OnlyResult || !s.Close.expired(30001) {
			t.Fatal("premature handoff", k)
		}
	}
	if !s.handoff("ReadLoot") || s.Close.OnlyResult || s.Close.expired(30001) || s.Route != "Event" {
		t.Fatal("old observation prevented a real selection")
	}
	s = journal{Route: "Supply", Supply: supply{Opened: true, Layers: 2}, Close: lootClose{Requested: true, Round: 1, Deadline: 30000}}
	if !s.handoff("ReadLoot") || s.Close.Requested || s.Supply.Layers != 2 || !s.Supply.selecting() {
		t.Fatal("supply history must survive a real selection")
	}
}

func TestStoryBattleResume(t *testing.T) {
	cold := journal{Story: true}
	cold.observeBattle(sample{20}, 100)
	if cold.Story || cold.Battle != 100 || cold.Progress != 100 || !cold.HasMotion || cold.canTryAuto(111) || !cold.canTryAuto(112) {
		t.Fatal("story entry must start monitoring from the first battle frame")
	}
	s := journal{Battle: 100, Progress: 105, Story: true, Motion: sample{0}, HasMotion: true, ProgressHits: 1, Auto: true}
	if s.battleExpired(200) || !s.battleExpired(1300) {
		t.Fatal("story may suspend idle detection but not the overall deadline")
	}
	s.observeBattle(sample{20}, 200)
	if s.Story || s.Battle != 100 || s.Progress != 200 || s.ProgressHits != 1 || !s.Auto || s.canTryAuto(212) || !s.battleExpired(290) {
		t.Fatal("story must preserve battle history and restart only the idle timer")
	}
	s.observeBattle(sample{20}, 210)
	if s.Progress != 200 || s.ProgressHits != 1 {
		t.Fatal("unchanged post-story frame counted as progress")
	}
}

func TestNextBattleAuto(t *testing.T) {
	s := journal{Battle: 100, Auto: true, ProgressHits: 2}
	s.endBattle()
	if s.canTryAuto(150) {
		t.Fatal("not in combat")
	}
	s.Story = true
	s.observeBattle(sample{20}, 200)
	if s.canTryAuto(211) || !s.canTryAuto(212) {
		t.Fatal("new battle must use its own idle window and toggle budget")
	}
}

func TestBattleDeadline(t *testing.T) {
	const start = 10000
	for _, tc := range []struct {
		elapsed, idle int64
		expired, auto bool
	}{
		{11, 11, false, false},
		{12, 12, false, true},
		{600, 4, false, false}, // D6 Elite still progressing at the former cutoff.
		{624, 12, false, true},
		{624, 90, true, false},
		{1199, 89, false, true},
		{1200, 0, true, false},
		{1200, 12, true, false},
	} {
		now := start + tc.elapsed
		s := journal{Battle: start, Progress: now - tc.idle}
		if s.battleExpired(now) != tc.expired || s.canTryAuto(now) != tc.auto {
			t.Fatalf("elapsed %d, idle %d", tc.elapsed, tc.idle)
		}
		s.Auto = true
		if s.canTryAuto(now) {
			t.Fatal("repeat auto attempt")
		}
	}
	var observed journal
	observed.Battle = 1
	observed.observeBattle(sample{0, 0}, 1)
	observed.observeBattle(sample{8, 8}, 2)
	if observed.Progress != 1 || !observed.canTryAuto(13) {
		t.Fatal("initial view and exact threshold must not count")
	}
	observed.observeBattle(sample{8, 9}, 14)
	if !observed.canTryAuto(26) {
		t.Fatal("one advance cannot verify auto")
	}
	observed.observeBattle(sample{0, 0}, 27)
	if observed.canTryAuto(39) || !observed.battleExpired(117) {
		t.Fatal("verified auto still needs a stall deadline")
	}
	var inactive journal
	if inactive.battleExpired(start) || inactive.canTryAuto(start) {
		t.Fatal("battle guard outside a battle")
	}
}

func TestSettlementOnce(t *testing.T) {
	var s journal
	for i, tc := range []struct {
		defeat       bool
		bosses, want int
	}{{true, 3, 0}, {false, 3, 1}, {false, 2, 1}, {false, 3, 2}} {
		s.Defeat = tc.defeat
		before := s.Clears
		if s.closeRound(-1) || s.closeRound(4) || s.credit() {
			t.Fatal("unknown result must leave the round open")
		}
		if !s.closeRound(tc.bosses) || s.closeRound(3) || s.Clears != before {
			t.Fatalf("round %d changed before returning", i)
		}
		if !s.credit() || s.credit() || s.Clears != tc.want {
			t.Fatalf("round %d credited %d, want %d", i, s.Clears, tc.want)
		}
	}
}

func TestRouteArea(t *testing.T) {
	left, right := box{0, 50, 23, 23}, box{1257, 575, 23, 23}
	if got := routeArea([]box{left, right}); got != (box{0, 60, 1280, 560}) {
		t.Fatal("map bounds", got)
	}
	// Both extremes of the accepted arrow offsets must fit, including the full icon.
	area := routeArea([]box{{764, 333, 23, 23}})
	if area[2] >= 1280 || area[3] >= 560 {
		t.Fatal("single arrow did not narrow search", area)
	}
	for _, x := range []int{775 - 21, 775 + 21} {
		for _, y := range []int{334, 377} {
			if !inside(area, x-45, y) || !inside(area, x+45, y+93) {
				t.Fatal("clipped reachable icon", x, y, area)
			}
		}
	}
}

func TestReachable(t *testing.T) {
	a, b := box{221, 288, 23, 23}, box{221, 180, 23, 23}
	rest := node{"Rest", box{194, 310, 80, 84}}
	event := node{"Event", box{194, 202, 77, 84}}
	top := node{"Rest", box{194, 202, 80, 84}}
	for _, tc := range []struct {
		name    string
		icons   []node
		blocked []box
		want    node
	}{
		{"priority", []node{event, rest}, nil, rest},
		{"upper", []node{rest, top}, nil, top},
		{"blocked", []node{rest, event}, []box{point(235, 350)}, event},
		{"unowned", []node{rest, event}, []box{point(530, 320)}, node{}},
		{"shared prohibition", []node{rest, event}, []box{point(235, 300)}, node{}},
		{"ambiguous", []node{rest, event, top}, nil, node{}},
		{"missing", []node{rest}, nil, node{}},
	} {
		got, ok := choose([]box{a, b}, tc.icons, tc.blocked)
		if got != tc.want || ok != (tc.want.kind != "") {
			t.Errorf("%s = %+v, %v", tc.name, got, ok)
		}
	}
}

func TestMapVerification(t *testing.T) {
	first := evidence{Kind: "Supply", Box: box{893, 149, 91, 89}}
	for _, step := range []string{"Map", "ResumeMap"} {
		for _, tc := range []struct {
			dx, dy int
			want   bool
		}{
			{0, 0, true}, {0, -1, true}, {10, 10, true}, {10, -10, true},
			{11, 0, false}, {0, 11, false}, {10, -11, false}, {11, 10, false},
		} {
			next := first
			next.Box[0] += tc.dx
			next.Box[1] += tc.dy
			if first.sameForStep(step, next) != tc.want || next.sameForStep(step, first) != tc.want {
				t.Errorf("%s offset ±(%d,%d), want %v", step, tc.dx, tc.dy, tc.want)
			}
		}
		for _, next := range []evidence{
			{}, {Kind: "Rest", Box: first.Box}, {Kind: "Supply", Box: box{893, 148, 80, 89}},
			{Kind: "Supply", Box: box{893, 148, 91, 100}}, {Kind: "Supply", Box: first.Box, Value: 1},
		} {
			if first.sameForStep(step, next) || next.sameForStep(step, first) {
				t.Errorf("%s accepted changed evidence %+v", step, next)
			}
		}
	}
	shifted := first
	shifted.Box[1]--
	for _, step := range []string{"EnterSupply", "Start", "Again", "Hire", "Buy", "Fill", "Consume", "ConfirmDeparture", "Score", ""} {
		if first.sameForStep(step, shifted) || first.sameForStep(step, first) {
			t.Errorf("%q accepted a map observation as a different action", step)
		}
	}
}

func TestMapTransition(t *testing.T) {
	first := evidence{Kind: "Event", Box: box{602, 201, 77, 84}}
	shifted := first
	shifted.Box[1]++
	next := journal{Route: "Event", Clears: 1}
	for _, tc := range []struct {
		name                      string
		fresh                     evidence
		valid, clear, miss, ready bool
	}{
		{"narration", evidence{}, true, true, true, false},
		{"network", first, true, false, true, false},
		{"error or stop", evidence{}, false, false, false, false},
		{"another route", evidence{Kind: "Event", Box: box{902, 201, 77, 84}}, true, true, true, false},
		{"stable", shifted, true, true, false, true},
	} {
		c := candidate{evidence: first}
		miss := c.cancelOnTransition("Map", tc.fresh, next, tc.valid, tc.clear)
		if miss != tc.miss || (c.Next != nil) != tc.ready || tc.ready && (c.Box != shifted.Box || c.Next.Clears != 1 || c.Next.Route != "Event") {
			t.Errorf("%s: miss=%v candidate=%+v", tc.name, miss, c)
		}
	}
}

func TestCandidateJournal(t *testing.T) {
	s := journal{Route: "Event", EventStart: 123, Steps: 7, Pending: true, Choice: point(25, 80)}
	original := s
	for _, step := range []string{"Map", "ResumeMap", "CloseLoot", "PickDeparture", "ChooseEvent", "Buy", "Consume"} {
		p := candidate{evidence: tap(point(640, 243))}
		if !p.cancelOnTransition(step, evidence{}, journal{Route: "Boss"}, true, true) || p.Next != nil || p.input(nil, nil, step, 1, false, nil) {
			t.Fatalf("%s: cancelled candidate authorized a write", step)
		}
	}
	a, b := point(200, 200), point(200, 300)
	first := evidence{Box: a, Choices: []box{a, b}, Refs: []box{point(215, 210), point(215, 310)}, Picture: sample{10, 11, 60, 61}}
	second := first
	second.Picture = sample{12, 13, 62, 63}
	p := candidate{evidence: first}
	if p.cancelOnTransition("PickDeparture", second, s, true, true) || p.Next == nil {
		t.Fatal("lost verified choice")
	}
	data, err := json.Marshal(p)
	var seen candidate
	if err != nil || json.Unmarshal(data, &seen) != nil || seen.Next == nil || !seen.selectChoice("PickDeparture", 1) ||
		seen.Box != b || seen.Next.Choice != b || !reflect.DeepEqual(seen.Next.Portrait, sample{62, 63}) ||
		!reflect.DeepEqual(s, original) || seen.Next.EventStart != s.EventStart || seen.Next.Steps != s.Steps || !seen.Next.Pending {
		t.Fatal("choice, fresh portrait or pending journal corrupted")
	}
	// The selected portrait is committed once. A retry begins with the
	// original pool's first box but must resolve to the already drawn one.
	seen.Next.Request = &request{Serial: 1, Step: "PickDeparture", Target: seen.evidence}
	for range 2 {
		retry := seen.Next.Request.retryTarget(second)
		if !seen.Next.accepts("PickDeparture", retry) || retry.Box != b || seen.Next.Choice != b ||
			!reflect.DeepEqual(seen.Next.Departure, append(original.Departure, b)) || !reflect.DeepEqual(seen.Next.Portrait, sample{62, 63}) {
			t.Fatal("departure changed target or advanced twice")
		}
	}
}

func TestCancelledFrame(t *testing.T) {
	for _, pair := range [][2]string{{"ResumeMap", "Start"}, {"CloseLoot", "Map"}, {"Map", "CloseLoot"}, {"ChooseEvent", "Narration"}} {
		first, tail := prefix+pair[0], prefix+pair[1]
		r := maa.NodeNextListDetail{ContextEventDetail: maa.ContextEventDetail{ContextID: 1}, TaskID: 7, Name: root,
			NodeID: 10, ListID: 3, Round: 1, List: []maa.NextItem{{Name: first}, {Name: tail}}}
		g := target{rounds: make(map[int64]round)}
		g.OnNodeNextList(nil, maa.EventStatusStarting, r)
		g.invalidate(r.TaskID, first)
		r.Reason = "no_candidate_selected"
		for _, change := range []func(*maa.NodeNextListDetail){
			func(d *maa.NodeNextListDetail) { d.TaskID++ },
			func(d *maa.NodeNextListDetail) { d.ParentTaskID = 1 },
			func(d *maa.NodeNextListDetail) { d.ContextID++ },
			func(d *maa.NodeNextListDetail) { d.NodeID++ },
			func(d *maa.NodeNextListDetail) { d.ListID++ },
			func(d *maa.NodeNextListDetail) { d.Round++ },
			func(d *maa.NodeNextListDetail) { d.Reason = "" },
		} {
			other := r
			change(&other)
			g.OnNodeNextList(nil, maa.EventStatusFailed, other)
			if !g.blocked(r.TaskID) || g.blocked(r.TaskID+1) {
				t.Fatalf("%s leaked to %s or another task", first, tail)
			}
		}
		g.OnNodeNextList(nil, maa.EventStatusFailed, r)
		if g.blocked(r.TaskID) {
			t.Fatalf("next frame blocked after %s", first)
		}
		r.ListID++
		r.Round++
		g.OnNodeNextList(nil, maa.EventStatusStarting, r)
		if g.blocked(r.TaskID) {
			t.Fatal("fresh round incorrectly suppressed")
		}
		g.OnNodeNextList(nil, maa.EventStatusSucceeded, r)
		g.invalidate(r.TaskID, first) // lost start
		g.OnNodeNextList(nil, maa.EventStatusStarting, r)
		g.OnNodeNextList(nil, maa.EventStatusFailed, r)
		if !g.blocked(r.TaskID) {
			t.Fatal("unmatched end unlocked missing round")
		}
		g.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: r.TaskID})
		if len(g.rounds) != 0 {
			t.Fatal("task retained after stop")
		}
	}
}

func TestMapReselection(t *testing.T) {
	// D5: two reachable supplies, only the upper icon moves by one pixel.
	first := evidence{Kind: "Supply", Box: box{893, 149, 91, 89}}
	upper := node{"Supply", box{893, 148, 91, 89}}
	lower := node{"Supply", box{893, 253, 91, 89}}
	a, b := box{928, 130, 23, 23}, box{928, 235, 23, 23}
	rest := node{"Rest", lower.bounds}
	for _, tc := range []struct {
		name    string
		arrows  []box
		icons   []node
		blocked []box
		want    node
	}{
		{"reordered", []box{b, a}, []node{lower, upper}, nil, upper},
		{"same winner", []box{a}, []node{upper}, nil, upper},
		{"changed row", []box{b}, []node{upper, lower}, nil, lower},
		{"blocked winner", []box{a, b}, []node{upper, lower}, []box{point(938, 192)}, lower},
		{"higher priority", []box{a, b}, []node{upper, rest}, nil, rest},
		{"ambiguous arrow", []box{a}, []node{upper, {"Battle", upper.bounds}}, nil, node{}},
		{"duplicate arrow", []box{a, a}, []node{upper}, nil, node{}},
		{"all blocked", []box{a}, []node{upper}, []box{point(938, 192)}, node{}},
	} {
		n, ok := choose(tc.arrows, tc.icons, tc.blocked)
		next := evidence{Kind: n.kind, Box: n.bounds}
		if n != tc.want || ok != (tc.want != node{}) || first.sameForStep("Map", next) != (tc.want == upper) {
			t.Errorf("%s selected %+v, ok=%v", tc.name, n, ok)
		}
	}
}

func TestChangedTargets(t *testing.T) {
	a := evidence{Kind: "Shop", Box: point(470, 300), Value: 110}
	for _, b := range []evidence{{Kind: "Shop", Box: point(470, 300), Value: 60}, {Kind: "Shop", Box: point(470, 312), Value: 110}, {Kind: "Event", Box: a.Box, Value: 110}, {Kind: "Shop", Box: a.Box, Value: 110, Choices: []box{a.Box}}, {}} {
		if a.same(b) {
			t.Fatalf("accepted changed target %+v", b)
		}
	}
	if !a.same(a) {
		t.Fatal("lost stable target")
	}
}

func TestFilledIconAlignment(t *testing.T) {
	// EAB event_loot_consume_leaf_selected_live and english_two_consume_slots_20261027.
	for _, tc := range []struct{ slot, want box }{
		{box{855, 516, 84, 84}, box{873, 536, 44, 44}},
		{box{805, 516, 84, 84}, box{823, 536, 44, 44}},
		{box{905, 516, 84, 84}, box{923, 536, 44, 44}},
	} {
		if got := filledIcon(tc.slot); got != tc.want {
			t.Errorf("slot %v: got %v, want %v", tc.slot, got, tc.want)
		}
	}
}

func TestInputFailureStopsDependentActions(t *testing.T) {
	ok := &maa.ActionDetail{Success: true}
	steps := []string{"ExecuteDeparture", "ScrollForward", "ScrollBack", "SkipTicket", "ContinueBattle", "SkipStory"}
	for _, step := range steps {
		if !afterInput(step, true, ok, nil) {
			t.Fatalf("%s: rejected successful input", step)
		}
	}
	for _, tc := range []struct {
		detail *maa.ActionDetail
		err    error
	}{
		{nil, nil}, {&maa.ActionDetail{}, nil}, {ok, errors.New("unconfirmed")},
	} {
		for _, step := range steps {
			if afterInput(step, true, tc.detail, tc.err) {
				t.Errorf("%s: continued after unconfirmed input", step)
			}
		}
		for _, step := range []string{"SkipTicket", "SkipStory"} {
			if afterInput(step, false, tc.detail, tc.err) || !afterInput(step, false, ok, nil) {
				t.Errorf("%s without a pending flag must require successful input", step)
			}
		}
		for _, step := range []string{"BeginBattle", "ContinueBattle"} {
			if !afterInput(step, false, tc.detail, tc.err) {
				t.Errorf("%s without a ticket must still wait for the original result", step)
			}
		}
	}
}

func TestLootCloseVerification(t *testing.T) {
	a, b := sample{5, 90, 20, 10}, sample{80, 15, 30, 70}
	item := lootCard{Art: a, Name: b, Text: a}
	hero := lootCard{Art: a, Name: b}
	x := box{596, 684, 20, 20}
	for _, tc := range []struct {
		name                      string
		first, fresh              lootCard
		valid, clear, miss, ready bool
	}{
		{"item", item, item, true, true, false, true},
		{"hero", hero, hero, true, true, false, true},
		{"changed type", hero, item, true, true, true, false},
		{"changed art", item, lootCard{Art: b, Name: b, Text: a}, true, true, true, false},
		{"changed title", item, lootCard{Art: a, Name: a, Text: a}, true, true, true, false},
		{"changed text", item, lootCard{Art: a, Name: b, Text: b}, true, true, true, false},
		{"bare icon", item, lootCard{}, true, true, true, false},
		{"occluded", item, item, true, false, true, false},
		{"error or stop", item, item, false, true, false, false},
	} {
		p := candidate{evidence: evidence{Box: x, Card: tc.first}}
		if p.cancelOnTransition("CloseLoot", p.evidence, journal{}, true, true) || p.Next == nil {
			t.Fatalf("%s: missing second stable observation", tc.name)
		}
		miss := p.cancelOnTransition("CloseLoot", evidence{Box: x, Card: tc.fresh}, journal{}, tc.valid, tc.clear)
		if miss != tc.miss || (p.Next != nil) != tc.ready {
			t.Errorf("%s: miss=%v ready=%v", tc.name, miss, p.Next != nil)
		}
	}
	var c lootClose
	if c.issue(lootCard{}, 1) || !c.issue(hero, 1) {
		t.Fatal("bare close or hero initial verification")
	}
	c.receipt(2, true)
	if c.issue(hero, 4000) || c.issue(item, 4000) || !c.Requested {
		t.Fatal("hero or changed card retried")
	}
}

func TestLootCloseBudget(t *testing.T) {
	card := lootCard{Art: sample{5, 90, 20}, Name: sample{15, 40, 80}, Text: sample{20, 10, 70}}
	var s journal
	if !s.Close.issue(card, 100) || s.Close.issue(card, 4000) {
		t.Fatal("reissue outside Repeat")
	}
	s.Close.receipt(250, true)
	data, err := json.Marshal(s)
	var resumed journal
	if err != nil || json.Unmarshal(data, &resumed) != nil || !reflect.DeepEqual(s, resumed) {
		t.Fatal("lost close identity or deadline")
	}
	if resumed.Close.issue(card, 3250) || resumed.Close.expired(30249) || !resumed.Close.expired(30250) {
		t.Fatal("reentry added a tap or renewed deadline")
	}
}

func TestLootObservationRounds(t *testing.T) {
	card := lootCard{Art: sample{5, 90, 20}, Name: sample{15, 40, 80}, Text: sample{20, 10, 70}}
	c := lootClose{Card: card, Requested: true}
	c.receipt(100, true)
	for group := 0; group < 2; group++ {
		for round := 1; round <= 3; round++ {
			end := int64(100 + group*92000 + (round-1)*31000 + 30000)
			if c.Round != round || c.expired(end-1) || !c.expired(end) || c.advance(end-1, false) ||
				c.issue(card, end) || !c.Requested || c.OnlyResult != (group == 1) {
				t.Fatalf("group %d round %d: invalid boundary %+v", group, round, c)
			}
			data, err := json.Marshal(c)
			var restored lootClose
			if err != nil || json.Unmarshal(data, &restored) != nil || !reflect.DeepEqual(c, restored) {
				t.Fatal("network return changed the observation budget")
			}
			c = restored
			if c.advance(end+1000, false) != (round < 3) {
				t.Fatal("incorrect retry group length")
			}
		}
		if c.advance(c.Deadline, true) != (group == 0) || c.allows(card, c.Deadline-1) {
			t.Fatal("late receipt restarted the operation")
		}
	}
	if waitLoot(time.Second, func() bool { return true }) {
		t.Fatal("stop ignored between rounds")
	}
}

func TestLootLateResult(t *testing.T) {
	for _, tc := range []struct {
		next         evidence
		clear, ready bool
	}{
		{evidence{Box: box{897, 100, 90, 86}, Kind: "Elite"}, true, true},
		{evidence{}, true, false},
		{evidence{Box: box{897, 100, 90, 86}, Kind: "Elite"}, false, false},
	} {
		p := candidate{evidence: evidence{Box: box{896, 99, 90, 86}, Kind: "Elite"}}
		s := journal{Route: "Elite"}
		if p.cancelOnTransition("Map", tc.next, s, true, tc.clear) == tc.ready || (p.Next != nil) != tc.ready {
			t.Fatal("stable, transient or covered result misclassified")
		}
	}
}

func TestLootFinalChanges(t *testing.T) {
	g := target{}
	g.changed(1, false, false, true)
	g.changed(1, false, false, true)
	for i := 1; i <= 3; i++ {
		g.changed(1, true, false, true)
		if g.changes(1).exhausted() != (i == 3) || g.changes(1).before != 2 {
			t.Fatal("mixed initial and supplemental cancellations")
		}
		g.changed(2, false, false, true)
	}
	if !g.changes(2).exhausted() {
		t.Fatal("three cancelled initial clicks allowed another")
	}
	var pre lootClose
	if !pre.advance(100, true) || pre.Requested || pre.advance(200, true) {
		t.Fatal("cancelled clicks consumed taps or renewed observation")
	}
	g.changed(3, true, true, false) // a complete B replaced A before the final capture
	g.changed(3, true, false, false)
	if !g.changes(3).different || g.changes(3).after != 0 {
		t.Fatal("A returned after B and incorrectly regained retry eligibility")
	}
	g.progress(1)
	g.OnTaskerTask(nil, maa.EventStatusCancelled, maa.TaskerTaskDetail{TaskID: 2})
	if g.changes(1) != (lootChanges{}) || g.changes(2) != (lootChanges{}) || !g.changes(3).different {
		t.Fatal("changes leaked across tasks or stages")
	}
}

func TestSuccessiveCards(t *testing.T) {
	a, b, c, d := sample{90, 5, 5, 5}, sample{5, 90, 5, 5}, sample{5, 5, 90, 5}, sample{5, 5, 5, 90}
	hero := lootCard{Art: a, Name: b}
	book := lootCard{Art: b, Name: c, Text: d}
	key := lootCard{Art: c, Name: d, Text: a}
	var s lootClose
	if !s.issue(hero, 0) || s.beginCard(book, 1, true) {
		t.Fatal("new card without delivery")
	}
	s.receipt(1, true)
	if s.beginCard(book, 2, false) || s.beginCard(lootCard{}, 2, true) || !s.beginCard(book, 2, true) {
		t.Fatal("hero to item requires a gap and full identity")
	}
	s.receipt(3, true)
	if s.beginCard(hero, 4, true) || s.beginCard(lootCard{Art: b, Name: d, Text: c}, 4, true) || s.beginCard(lootCard{Art: d, Name: c, Text: b}, 4, true) {
		t.Fatal("an earlier identity or dynamic text reset the budget")
	}
	if s.issue(book, 3003) || !s.Card.same(book) || !s.Requested {
		t.Fatal("second card incorrectly reopened")
	}
	s.receipt(3004, true)
	raw, err := json.Marshal(s)
	var restored lootClose
	if err != nil || json.Unmarshal(raw, &restored) != nil || !restored.beginCard(key, 3005, true) || !restored.Requested || len(restored.Previous) != 2 {
		t.Fatal("third card after reentry")
	}
	restored.receipt(3006, true)
	if restored.beginCard(lootCard{Art: d, Name: a, Text: b}, 3007, true) {
		t.Fatal("fourth card allowed")
	}
	if !s.beginCard(lootCard{Art: a, Name: d}, 3007, true) {
		t.Fatal("independent hero denied")
	}
	g := target{}
	next := evidence{Kind: "nextCard", Card: book}
	if g.observeCard(7, next) || !g.changes(7).different {
		t.Fatal("different card without a gap")
	}
	g.observeCard(8, evidence{Kind: "cardGap"})
	if !g.observeCard(8, next) || g.observeCard(8, evidence{Kind: "nextCard", Card: key}) || g.observeCard(8, next) {
		t.Fatal("ambiguous card sequence")
	}
}

func TestPrefilledSlotEvidence(t *testing.T) {
	a, b := sample{5, 90, 20, 10}, sample{80, 15, 30, 70}
	left, right := box{805, 516, 84, 84}, box{905, 516, 84, 84}
	original := evidence{Box: point(640, 675), Choices: []box{left, right}, SlotItems: []sample{a, b}}
	for _, changed := range [][]sample{{b, b}, {b, a}, {nil, b}, {a}} {
		next := original
		next.SlotItems = changed
		if original.same(next) {
			t.Errorf("accepted changed contents %v", changed)
		}
	}
	short := original
	short.Choices = []box{left}
	if original.same(short) || !original.same(original) {
		t.Fatal("incorrect slot count check")
	}
	partial := evidence{Box: point(704, 192), Choices: original.Choices, Picture: b, SlotItems: []sample{a, nil}}
	changed := partial
	changed.SlotItems = []sample{b, nil}
	if !partial.same(partial) || partial.same(changed) {
		t.Fatal("fill did not preserve the existing item")
	}
}

func TestInvestmentConfirmation(t *testing.T) {
	for _, c := range []struct {
		item      bool
		forbidden []box
		red       bool
		cost      int
		want      string
	}{
		{true, nil, false, 50, ""}, {false, nil, false, 50, "OtherItem"},
		{true, []box{point(480, 300)}, false, 50, "Forbidden"},
		{true, []box{point(800, 415)}, false, 50, "Forbidden"},
		{true, []box{point(801, 415)}, false, 50, ""},
		{true, nil, false, -1, ""}, {true, nil, true, 50, "Unaffordable"}, {true, nil, false, 95, "PriceChanged"},
	} {
		if got := purchaseMismatch(c.item, c.forbidden, c.red, c.cost, 50); got != c.want {
			t.Errorf("%+v: %s", c, got)
		}
	}
}

// EAB 7d08d2e raw shop frames. Only the price color is shared across locales.
func TestInvestmentPriceColor(t *testing.T) {
	root := os.Getenv("E7M_EAB_SHOP_RAW")
	if root == "" {
		t.Skip("local EAB shop frames unavailable")
	}
	for name, red := range map[string]bool{"shop_not_enough": true, "shop_not_enough_message": true, "future_investment_available": false} {
		f := readTestFrame(t, filepath.Join(root, name+".png"))
		if f.redPrice(box{470, 286, 38, 34}) != red {
			t.Errorf("%s: want red=%v", name, red)
		}
	}
}

func readTestFrame(t *testing.T, path string) *frame {
	t.Helper()
	file, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	img, err := png.Decode(file)
	if err != nil {
		t.Fatal(path, err)
	}
	return &frame{img: img}
}

// These EAB item cards come from separate scenes. Neither proves a card gap.
func TestEABLootCardIdentity(t *testing.T) {
	root := os.Getenv("E7M_EAB_RAW")
	if root == "" {
		t.Skip("local EAB loot frames unavailable")
	}
	first := readTestFrame(t, filepath.Join(root, "event_loot_popup_live.png")).visibleCard()
	other := readTestFrame(t, filepath.Join(root, "event_loot_popup_local_live.png")).visibleCard()
	if len(first.Text) == 0 || len(other.Text) == 0 || first.same(other) || !first.distinct(other) {
		t.Fatal("expected two distinct item cards")
	}
	var close lootClose
	if !close.issue(first, 0) {
		t.Fatal("original item card not recognized")
	}
	close.receipt(0, true)
	if close.nextCard(first) || !close.nextCard(other) || close.beginCard(other, 1, false) || !close.Card.same(first) {
		t.Fatal("only a different card after a gap can replace the original")
	}
}
