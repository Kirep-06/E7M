package exploration

import "testing"

func TestEventRankCardIdentity(t *testing.T) {
	icon, edge, next := box{610, 160, 70, 76}, box{534, 454, 21, 49}, box{584, 630, 111, 39}
	f := frame{}
	first := f.rewardTarget(box{595, 459, 90, 31}, icon, []box{edge}, next, box{514, 114, 252, 426})
	fresh := f.rewardTarget(box{596, 464, 89, 28}, icon, []box{edge}, next, box{514, 114, 252, 426})
	if f.invalid || !first.sameRankCard("EventRank", fresh) || first.sameRankCard("BattleRank", fresh) {
		t.Fatal("changed OCR bounds on the event card must retain only the event identity")
	}
	if first.sameForStep("EventRank", fresh) {
		t.Fatal("identity must not authorize changed dimensions or excessive drift")
	}
	if p := f.rewardTarget(first.Box, icon, []box{edge}, box{610, 630, 111, 39}, box{514, 114, 252, 426}); !f.invalid || p.Box != (box{}) {
		t.Fatal("unrelated Continue accepted")
	}
}

func TestBattleRewardColumn(t *testing.T) {
	label, icon, edge := box{595, 514, 90, 28}, box{600, 215, 80, 80}, box{534, 505, 21, 49}
	other := box{800, 505, 21, 49}
	f := frame{}
	first := f.rewardTarget(label, icon, []box{other, edge}, box{}, box{})
	if f.invalid || !first.sameRankCard("BattleRank", first) || first.Refs[2] != edge {
		t.Fatal("expected the active edge in the rank column")
	}
	adjacent := f.rewardTarget(box{861, 514, 90, 28}, box{866, 215, 80, 80}, []box{other}, box{}, box{})
	if adjacent.Box == (box{}) || first.sameRankCard("BattleRank", adjacent) {
		t.Fatal("a different column must not inherit the previous identity")
	}
	loot := f.rewardTarget(box{581, 511, 116, 35}, box{603, 220, 73, 60}, []box{edge, other}, box{}, box{})
	if f.invalid || len(loot.Refs) != 3 || loot.Refs[2] != edge {
		t.Fatal("BattleLootPending must retain the loot target ahead of the extra recruit")
	}
	for _, tc := range []struct {
		name     string
		icon     box
		edges    []box
		conflict bool
	}{
		{"missing icon", box{}, []box{edge}, false},
		{"inactive", icon, []box{other}, false},
		{"duplicate", icon, []box{edge, edge}, true},
		{"wrong column", box{866, 215, 80, 80}, []box{edge}, true},
		{"wrong row", box{600, 300, 80, 80}, []box{edge}, true},
	} {
		f := frame{}
		p := f.rewardTarget(label, tc.icon, tc.edges, box{}, box{})
		if p.Box != (box{}) || f.invalid != tc.conflict {
			t.Errorf("%s: target=%v invalid=%v", tc.name, p.Box, f.invalid)
		}
	}
}

func TestRankFrameAndDeadline(t *testing.T) {
	for _, card := range []box{{}, {514, 114, 252, 380}, {530, 114, 252, 426}, {514, 170, 252, 370}} {
		f := frame{}
		p := f.rewardTarget(box{595, 459, 90, 31}, box{610, 160, 70, 76}, []box{{534, 454, 21, 49}}, box{584, 630, 111, 39}, card)
		if p.Box != (box{}) {
			t.Fatal("accepted missing or unrelated frame", card)
		}
	}
	s := journal{EventStart: 20, Steps: 99}
	if s.eventExpired(1219) || !s.eventExpired(1220) {
		t.Fatal("event time boundary")
	}
	s.Steps++
	if !s.eventExpired(21) {
		t.Fatal("step limit")
	}
}
