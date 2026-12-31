package exploration

import "testing"

func TestEventWarningButtons(t *testing.T) {
	f := readTestFrame(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/EventWarningEN.png")
	cancel, confirm := box{434, 465, 198, 60}, box{649, 465, 198, 60}
	if f.maskedButton(cancel, 198, 60, 15, 10, restRefs.cancel) != cancel || f.maskedButton(confirm, 198, 60, 15, 10, restRefs.confirm) != confirm || f.eventWarningPanel(cancel) {
		t.Fatal("weak warning must be identifiable by its buttons alone")
	}
	for _, d := range []box{{-4, -3}, {4, 3}, {-5, 0}, {0, 4}} {
		shifted := confirm
		shifted[0] += d[0]
		shifted[1] += d[1]
		pair := pairEventButtons([]box{cancel}, []box{shifted})
		if (pair.cancel == cancel) != (abs(d[0]) <= 4 && abs(d[1]) <= 3) {
			t.Fatal(d, pair)
		}
	}
	for _, bad := range [][]box{nil, {cancel, cancel}} {
		if pairEventButtons(bad, []box{confirm}) != (eventButtons{}) || pairEventButtons([]box{cancel}, bad) != (eventButtons{}) {
			t.Fatal("ambiguous pair")
		}
	}
	pair := pairEventButtons([]box{cancel}, []box{confirm})
	choice := box{79, 556, 362, 131}
	s := journal{Choice: choice, LastChoice: true, Page: sample{1}, Departure: []box{choice}, Portrait: sample{2}}
	s.Event.choices("page", []box{choice}, false)
	if s.applyEventWarning("ConfirmDeparture", pair).Box != (box{}) || s.applyEventWarning("CancelWarning", pair).Box != (box{}) {
		t.Fatal("pair without verified action")
	}
	s.Event.WarningAfter = "ChooseEvent"
	if s.applyEventWarning("ConfirmDeparture", pair).Box != (box{}) || s.applyEventWarning("CancelWarning", pair).Box != cancel || !s.Event.Cancelled || len(s.Event.Remaining) != 0 {
		t.Fatal("unexpected choice warning decision")
	}
	s.Event.WarningAfter = "ExecuteDeparture"
	if s.applyEventWarning("CancelWarning", pair).Box != (box{}) || s.applyEventWarning("ConfirmDeparture", pair).Box != confirm || s.applyEventWarning("ConfirmDeparture", pair).Box != (box{}) {
		t.Fatal("confirmation requires the matching departure")
	}
}

// EAB test_chaos_recruit_skip_confirm also uses a ticket dialog as the
// positive full-width panel case. Recognition alone cannot authorize a tap.
func TestEventWarningPanel(t *testing.T) {
	f := readTestFrame(t, "../../../tests/E7MTestset/ADB/Default/DimensionalExploration/ThiefDiscard.png")
	cancel := f.maskedButton(box{420, 415, 225, 90}, 198, 60, 15, 10, restRefs.cancel)
	if cancel == (box{}) || !f.eventWarningPanel(cancel) {
		t.Fatal("missing panel", cancel)
	}
}
