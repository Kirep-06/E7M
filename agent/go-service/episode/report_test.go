package episode

import "testing"

func TestStageReport(t *testing.T) {
	var r stageReport
	if len(r.Finish("EpisodePreview", true)) != 1 {
		t.Fatal("preview without name")
	}
	if r.commit(1) == nil || r.commit(1) != nil || r.commit(0) != nil {
		t.Fatal("duplicate progress")
	}
	for _, node := range []string{"__EpisodeDateSeek", "__EpisodeResumeSeek"} {
		r.Action(node, false)
		if r.completed != 1 || len(r.Finish("EpisodeNoEnergy", true)) != 2 || len(r.Finish("EpisodePreview", true)) != 1 {
			t.Fatal("unexpected stage text or lost progress")
		}
	}
	for _, n := range []string{"EpisodeTutorialStop", "EpisodeDefeatStop"} {
		if r.Action(n, true) == nil || r.Finish(n, true) != nil || r.Finish("FailedNode", false) != nil {
			t.Fatal(n)
		}
	}
}
