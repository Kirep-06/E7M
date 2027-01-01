package exploration

import (
	"slices"
	"testing"
)

func TestBattleRewardPairing(t *testing.T) {
	victory := box{510, 22, 290, 66}
	pill := box{535, 506, 212, 55}
	second := box{801, 506, 212, 55}
	icon := box{600, 215, 80, 80}
	other := box{866, 215, 80, 80}
	for _, tc := range []struct {
		name                string
		loot, rank, tickets []box
		ok                  bool
	}{
		{"unknown", nil, nil, nil, false},
		{"ambiguous class", nil, nil, []box{icon, icon}, false},
		{"conflicting rewards", []box{icon}, []box{icon}, nil, false},
		{"adjacent", nil, []box{other}, nil, false},
		{"inclusive lower gap and horizontal limit", nil, []box{{625, 246, 80, 80}}, nil, true},
		{"half pixel beyond limit", nil, []box{{625, 246, 81, 80}}, nil, false},
		{"too close", nil, []box{{600, 247, 80, 80}}, nil, false},
		{"inclusive upper gap", nil, []box{{600, 146, 80, 80}}, nil, true},
		{"too far", nil, []box{{600, 145, 80, 80}}, nil, false},
	} {
		var c battleRewards
		if c.pair(pill, victory, tc.loot, tc.rank, tc.tickets) != tc.ok {
			t.Errorf("%s: %+v", tc.name, c)
		}
	}
	var c battleRewards
	if !c.pair(pill, victory, nil, []box{icon}, nil) || c.rank.Box != pill || !c.rank.sameRankCard("BattleRank", c.rank) {
		t.Fatal("rank card did not retain its masked pill and visual identity")
	}
	if c.pair(second, victory, nil, []box{other}, nil) || c.pair(pill, victory, []box{icon}, nil, nil) {
		t.Fatal("duplicate type or reused icon accepted")
	}
	if !c.pair(second, victory, nil, nil, []box{other}) || c.ticket.Box != second {
		t.Fatal("independent ticket rejected")
	}
}

func TestRankTextAndRelocation(t *testing.T) {
	for _, tc := range []struct {
		text  string
		score float64
		want  int
	}{
		{" MAX ", .1, 5}, {"ma", .2, 5}, {"MX", .3, 5}, {"최대", .1, 5}, {"s", .65, 5}, {"S", .64, 0}, {"Lv 3", .65, 3}, {"1", .649, 0}, {"4S", .8, 4}, {"6", 1, 0},
	} {
		if got := rankText(tc.text, tc.score); got != tc.want {
			t.Errorf("%q got %d want %d", tc.text, got, tc.want)
		}
	}
	icon, name := box{357, 98, 26, 26}, box{397, 100, 140, 27}
	want := []box{{370, 133, 17, 26}, {356, 133, 36, 26}, {381, 135, 17, 26}, {367, 135, 36, 26}}
	for stop := range want {
		var seen []box
		rank, b := readRank(icon, func() box { return name }, func(area box) int {
			seen = append(seen, area)
			if area == want[stop] {
				return 3
			}
			return 0
		})
		if !slices.Equal(seen, want[:stop+1]) || rank != 3 || b != name {
			t.Errorf("read %v rank=%d bounds=%v", seen, rank, b)
		}
	}
	rank, _ := readRank(icon, func() box { t.Fatal("MAX should not need relocation"); return box{} }, func(area box) int {
		if area == want[1] {
			return rankText("MAX", .4)
		}
		return 0
	})
	if rank != 5 {
		t.Fatal("wide MAX unreadable")
	}
}

func TestRankChoiceRequiresReadableSuccessor(t *testing.T) {
	for _, tc := range []struct {
		ranks []int
		want  int
	}{{[]int{0, 5, 4}, 2}, {[]int{0, 0, 5}, -1}, {[]int{5, 1, 2}, 1}, {[]int{2, 1, 3}, 0}, {[]int{5, 5, 5}, -1}} {
		i, _, _ := rankChoice([]int{0, 1, 2}, func(i int) (int, box) { return tc.ranks[i], box{397, 98 + i*105, 140, 27} })
		if i != tc.want {
			t.Errorf("%v selected %d", tc.ranks, i)
		}
	}
}

func TestRankMenuSelectedRow(t *testing.T) {
	const dir = "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/"
	for _, tc := range []struct {
		file     string
		selected int
	}{{"RankList.png", -1}, {"RankHelga.png", 3}} {
		f := readTestFrame(t, dir+tc.file)
		for row := range 4 {
			if f.rankSelected(row) != (row == tc.selected) {
				t.Errorf("%s row %d selection mismatch", tc.file, row)
			}
		}
		if tc.selected >= 0 && f.maskedButton(box{930, 620, 320, 80}, 300, 64, 18, 6, restRefs.exit) != (box{938, 628, 300, 64}) {
			t.Errorf("%s promotion control missing", tc.file)
		}
	}
}

func TestBattleRewardUnconfirmedDiscard(t *testing.T) {
	for _, step := range []string{"ContinueBattle", "CompletedRank"} {
		if afterInput(step, true, nil, nil) || !afterInput(step, false, nil, nil) {
			t.Errorf("%s must not confirm a ticket discard on an uncertain input", step)
		}
	}
}
