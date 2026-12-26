package episode

import "testing"

func TestStageReport(t *testing.T) {
	var r stageReport
	if len(r.Finish("EpisodePreview", true)) != 1 {
		t.Fatal("preview without name")
	}
	r.title = cleanTitle(" 2. 1、 星 光 ")
	if r.title != "星光" || len(r.Finish("EpisodePreview", true)) != 2 {
		t.Fatal(r)
	}
	if r.commit("", 1) == nil || r.commit("", 1) != nil || r.commit("story", 1) == nil || r.commit("story", 1) != nil {
		t.Fatal("duplicate title or counter")
	}
	if len(r.Finish("EpisodeNoEnergy", true)) != 3 {
		t.Fatal("missing partial progress")
	}
	r.Action("__EpisodeDateSeek", false)
	if r.title != "" || r.completed != 1 {
		t.Fatal("stale stage or lost progress")
	}
	for _, n := range []string{"EpisodeTutorialStop", "EpisodeDefeatStop"} {
		if r.Action(n, true) == nil || r.Finish(n, true) != nil || r.Finish("FailedNode", false) != nil {
			t.Fatal(n)
		}
	}
}
