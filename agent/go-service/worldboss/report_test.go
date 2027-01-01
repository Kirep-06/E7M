package worldboss

import "testing"

func TestAttemptsAfterNavigation(t *testing.T) {
	r := &report{stage: "Navigation"}
	r.Action("WorldBossStart", true)
	r.Action("WorldBossStart", false)
	if r.stage != "Navigation" {
		t.Fatal("wake completion is not arrival")
	}
	for _, before := range []string{"Navigation", "Date"} {
		if before == "Date" {
			r.Recovery("__WorldBossDate")
		}
		r.Action("WorldBoss", true)
		if r.stage != before {
			t.Fatalf("stage changed before arrival: %s", r.stage)
		}
		r.Action("WorldBoss", false)
		if r.stage != "Attempts" || r.confirmed != 0 {
			t.Fatalf("unexpected arrival: %+v", r)
		}
	}
}

func TestReceiptAndReturn(t *testing.T) {
	for _, tc := range []struct {
		name     string
		receipts []string
	}{
		{"empty", nil},
		{"one", []string{"__WorldBossLastReceipt"}},
		{"two", []string{"__WorldBossFirstReceipt", "__WorldBossLastReceipt"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := &report{}
			for i, name := range tc.receipts {
				r.Recovery("__WorldBossLaunch")
				r.Recovery("__WorldBossOpen")
				r.Recovery("__WorldBossSettle")
				if r.confirmed != i {
					t.Fatal("submission counted before receipt")
				}
				r.Action(name, true)
				r.Action(name, false)
				if msg := r.Finish(name, true); len(msg) != 0 {
					t.Fatal("early success")
				}
			}
			r.Action("__WorldBossExit", true)
			if r.confirmed != len(tc.receipts) || r.stage != "Return" {
				t.Fatalf("wrong exit: %+v", r)
			}
			if len(r.Finish("__WorldBossExit", false)) != 3 || len(r.Finish("__WorldBossDone", true)) != 2 {
				t.Fatal("missing terminal report")
			}
		})
	}
}

func TestInterruptedSecondRound(t *testing.T) {
	r := &report{}
	r.Action("__WorldBossFirstReceipt", true)
	r.Action("__WorldBossChooseOne", true)
	r.Recovery("__WorldBossOpen")
	if r.stage != "Chests" || r.confirmed != 1 || len(r.Finish("__WorldBossLast", false)) != 3 {
		t.Fatalf("lost first receipt or child stage: %+v", r)
	}
}
