package exploration

import (
	"testing"

	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

func TestMixedRounds(t *testing.T) {
	for i, pair := range [][3]string{
		{root, "ResumeMap", "OpenBattle"}, {prefix + "OpenPortal", "Start", "OpenStages"}, {prefix + "ResumeRun", "ResumeMap", "ResumeRun"}, {prefix + "ConfirmStage", "Start", "ConfirmStage"},
	} {
		parent, private, public := pair[0], prefix+pair[1], prefix+pair[2]
		id := int64(550 + i)
		g := target{rounds: make(map[int64]round)}
		d := maa.NodeNextListDetail{ContextEventDetail: maa.ContextEventDetail{ContextID: 1}, TaskID: id, Name: parent, NodeID: 10, ListID: 3, Round: 1, List: []maa.NextItem{{Name: private}, {Name: public}}}
		d.Reason = "no_candidate_selected"
		dispatch := func(status maa.EventStatus) {
			g.OnNodeNextList(nil, status, d)
			recogtarget.Rounds.OnNodeNextList(nil, status, d)
		}
		dispatch(maa.EventStatusStarting)
		if !g.available(id) {
			t.Fatal(parent, "initial round")
		}
		g.invalidate(id, private)
		if recogtarget.RoundAvailable(id) {
			t.Fatal(parent, "old public frame")
		}
		dispatch(maa.EventStatusFailed)
		d.Round++
		dispatch(maa.EventStatusStarting)
		recogtarget.InvalidateRound(id, 1, 10, 3, 1)
		if !g.available(id) {
			t.Fatal(parent, "late invalidation")
		}
		recogtarget.InvalidateRound(id, 1, 10, 3, 2)
		if g.available(id) {
			t.Fatal(parent, "old exploration frame")
		}
		dispatch(maa.EventStatusFailed)
		if !g.available(id) || recogtarget.RoundAvailable(id) {
			t.Fatal(parent, "standalone recognition")
		}
	}
}

func TestFrameClearScope(t *testing.T) {
	f := frame{clearChecked: true, clear: true}
	if !f.has("InBusinessInputClear") {
		t.Fatal("lost same-frame evidence")
	}
	f.invalid = true
	if f.has("InBusinessInputClear") {
		t.Fatal("invalid frame reused")
	}
	blocked := frame{clearChecked: true}
	if blocked.has("InBusinessInputClear") {
		t.Fatal("another frame inherited clearance")
	}
}
