// Textless warning controls adapted from pelierze/EAB 7d08d2e,
// src/chaos/{node_observer,exploration}.py (GPL-3.0, see NOTICE and LICENSE.EAB).
package exploration

import "slices"

type eventButtons struct{ cancel, confirm box }

func pairEventButtons(cancel, confirm []box) eventButtons {
	if len(cancel) != 1 || len(confirm) != 1 || abs(confirm[0][0]-cancel[0][0]-215) > 4 || abs(confirm[0][1]-cancel[0][1]) > 3 {
		return eventButtons{}
	}
	return eventButtons{cancel[0], confirm[0]}
}

// TemplateMatch locates candidates over the variable-height warning region.
// Apply the same color and masked correlation constraints as the fixed dialog.
func (f *frame) eventFrames(name, ref string, roi ...box) []box {
	return slices.DeleteFunc(f.all(name, roi...), func(b box) bool {
		return f.maskedButton(b, 198, 60, 15, 10, ref) != b
	})
}

func (f *frame) eventDialogVisible() bool {
	return len(f.eventFrames("EventConfirmFrame", restRefs.confirm)) > 0 || len(f.eventFrames("EventCancelFrame", restRefs.cancel)) > 0
}

func (f *frame) eventWarningPanel(cancel box) bool {
	edges := f.cannyEdges(0, 100, 1280, 550, 10, 30, 0)
	top, bottom := 0, 0
	for y := 100; y < 650; y++ {
		count := 0
		for _, edge := range edges[(y-100)*1280+30 : (y-100)*1280+1250] {
			if edge {
				count++
			}
		}
		if count*5 < 1220*4 {
			continue
		}
		if y <= cancel[1]-80 {
			top = y
		}
		gap := y - cancel[1] - cancel[3]
		if gap >= 5 && gap <= 65 {
			bottom = y
			break
		}
	}
	return top > 0 && bottom-top >= 220 && bottom-top <= 500
}

func (f *frame) eventWarning(k string, s *journal) evidence {
	if s.Event.WarningAfter == "" {
		return evidence{}
	}
	buttons := pairEventButtons(f.eventFrames("EventCancelFrame", restRefs.cancel), f.eventFrames("EventConfirmFrame", restRefs.confirm))
	if k == "CancelWarning" && s.Event.WarningAfter == "Consume" && (buttons.cancel == (box{}) || !f.eventWarningPanel(buttons.cancel)) {
		buttons = pairEventButtons(f.eventFrames("EventCancelFrame", restRefs.cancel, box{420, 415, 225, 90}), f.eventFrames("EventConfirmFrame", restRefs.confirm, box{635, 415, 225, 90}))
	}
	return s.applyEventWarning(k, buttons)
}

func (s *journal) applyEventWarning(k string, b eventButtons) evidence {
	if b.cancel == (box{}) || b.confirm == (box{}) {
		return evidence{}
	}
	switch k {
	case "CancelWarning":
		if (s.Event.WarningAfter == "ChooseEvent" || s.Event.WarningAfter == "Consume") && s.LastChoice && len(s.Page) > 0 && s.Event.cancel(s.Choice) {
			s.Event.WarningAfter = ""
			return evidence{Box: b.cancel, Refs: []box{b.confirm}}
		}
	case "ConfirmDeparture":
		// Only an executed hero action authorizes confirmation. The dialog
		// can obscure the portrait and gold border verified before execution.
		if s.Event.WarningAfter == "ExecuteDeparture" && len(s.Departure) > 0 && s.Departure[len(s.Departure)-1] == s.Choice && len(s.Portrait) > 0 {
			s.Event.WarningAfter = ""
			return evidence{Box: b.confirm, Refs: []box{b.cancel}, Choices: []box{s.Choice}, Picture: s.Portrait}
		}
	}
	return evidence{}
}
