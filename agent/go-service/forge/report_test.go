package forge

import "testing"

func TestForgeReport(t *testing.T) {
	var r timeReport
	if r.tick(1, 13, 1) == nil || r.tick(1, 13, 1+60000) != nil || r.tick(1, 13, 1+600000) == nil {
		t.Fatal("intervals")
	}
	r.Action("__ForgeDateChange", true)
	if r.started != 1 || r.tick(1, 13, 1+780000) != nil || r.Finish("__ForgeFinishSkills", true) != nil || len(r.Finish("__ForgeFinish", true)) != 2 {
		t.Fatal("date change or finish")
	}
	var unlimited timeReport
	if unlimited.tick(1, 0, 1) == nil || unlimited.tick(1, 0, 600000) != nil || unlimited.tick(1, 0, 600001) == nil {
		t.Fatal("unlimited")
	}
}
