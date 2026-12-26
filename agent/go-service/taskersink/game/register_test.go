package game

import "testing"

func TestLaunch(t *testing.T) {
	for _, events := range [][]string{{}, {"OpenGame"}, {"SceneAnyEnterHome"}, {"SceneAnyEnterHome", "OpenGame"}, {"OpenGame", "SceneAnyEnterHome"}} {
		var r launch
		for _, e := range events {
			r.Child(e, true)
		}
		if r.Finish("CloseGame", true) != nil || (r.Finish("OpenGameToHome", true) != nil) != (len(events) == 2 && events[0] == "OpenGame") {
			t.Fatal(events)
		}
		r.Child("SceneAnyEnterHome", false)
		if r.Finish("OpenGameToHome", true) != nil {
			t.Fatal("failure counted")
		}
	}
	var c closeGame
	if c.Finish("CloseGame", true) == nil || c.Finish("CloseGame", false)[0].Style != "failure" {
		t.Fatal("missing close result")
	}
}
