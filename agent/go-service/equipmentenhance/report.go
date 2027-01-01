package equipmentenhance

import "e7m/agent/go-service/taskersink/userlog"

type report struct {
	batch
	version int
}

func (*report) Action(string, bool) userlog.Message { return nil }

func (r *report) Partial() userlog.Message {
	return userlog.Message{{Text: userlog.Text("equipmentTotals", r.Count, r.Kept, r.Reforge, r.Upgrades, r.Sold)}}
}

func (r *report) Finish(name string, ok bool) userlog.Message {
	if ok && name != "__EquipmentDone" {
		return nil
	}
	lines := r.Partial()
	reason := "failed"
	if ok && r.Stop != "" {
		reason = r.Stop
	}
	lines = append(lines, userlog.Line{Text: userlog.Text("equipment." + reason), Bold: true})
	if a := r.Decision; a.Kind != "" {
		line := userlog.Text("equipmentCurrent", r.Current.Enhance, a.Score)
		if r.Current.Level == 85 {
			line = userlog.Text("equipmentScore", r.Current.Enhance, a.Score, a.Reforged)
		}
		lines = append(lines, userlog.Line{Text: line})
	}
	return lines
}
