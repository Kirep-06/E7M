package arena

import "testing"

func TestBattleReceipts(t *testing.T) {
	for _, start := range []string{"__ArenaNpcStart", "__ArenaPvpStart", "__ArenaBuyFriendship", "__ArenaBuySky"} {
		r := battleReport{task: "ArenaNpc"}
		r.Action(start, true)
		if r.wins+r.losses != 0 {
			t.Fatal("attempt counted", start)
		}
		r.Action("__ArenaQuickWon", true)
		r.Action("__ArenaWon", true)
		r.Action("__ArenaDateResume", true)
		r.Action("__ArenaPvpStart", true)
		r.Action("__ArenaChanged", true)
		r.Action("__ArenaLost", true)
		r.Action("__ArenaPvpStart", true)
		if r.Action("__ArenaEnableAuto", true) == nil || r.Action("__ArenaEnableAuto", true) != nil {
			t.Fatal("battle announcement")
		}
		r.Action("__ArenaLost", true)
		r.Action("__ArenaRecover", true)
		if r.wins != 1 || r.losses != 1 {
			t.Fatal(start, r)
		}
		if r.Finish("__ArenaWon", true) != nil || len(r.Finish("__ArenaFinish", true)) != 2 || len(r.Finish("__ArenaDateFinish", true)) != 2 {
			t.Fatal("exit")
		}
		r.Action("__ArenaBuySky", true)
		r.Action("__ArenaCancelFlags", true)
		if r.Action("__ArenaWon", true) != nil {
			t.Fatal("cancelled flag offer counted as a win")
		}
	}
}
