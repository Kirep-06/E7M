package worldboss

import "e7m/agent/go-service/taskersink/userlog"

type report struct {
	stage     string
	confirmed int
}

// Action records the current root stage and verified attempt changes.
func (r *report) Action(name string, starting bool) userlog.Message {
	if !starting {
		switch name {
		case "WorldBossStart":
			r.stage = "Attempts"
		case "__WorldBossFirst", "__WorldBossLast":
			r.stage = "Receipt"
		}
		return nil
	}
	switch name {
	case "__WorldBossChooseTwo", "__WorldBossChooseOne":
		r.stage = "Support"
	case "__WorldBossFirstReceipt", "__WorldBossLastReceipt":
		// Only the root can verify the expected change in remaining attempts.
		r.confirmed++
		r.stage = "Attempts"
	case "__WorldBossExit":
		r.stage = "Return"
	default:
		r.Recovery(name)
	}
	return nil
}

// Recovery observes child action starts, including the shared round subtask.
func (r *report) Recovery(name string) {
	switch name {
	case "__WorldBossConfigure", "__WorldBossFilled":
		r.stage = "Formation"
	case "__WorldBossLaunch":
		r.stage = "Battle"
	case "__WorldBossOpen":
		r.stage = "Chests"
	case "__WorldBossLoot", "__WorldBossSettle":
		r.stage = "Settlement"
	case "__WorldBossInterrupted", "__ScenePrivateGuildBlocked":
		r.stage = "Popup"
	case "__WorldBossDate":
		r.stage = "Date"
	}
}

// Partial retains completed rounds even if the final navigation fails.
func (r *report) Partial() userlog.Message {
	return userlog.Message{{Text: userlog.Text("worldBossCount", r.confirmed)}}
}

// Finish reports only verified completion or an unhandled root failure.
func (r *report) Finish(name string, success bool) userlog.Message {
	if success && name != "__WorldBossDone" {
		return nil
	}
	msg := userlog.Message{userlog.Title("WorldBoss", "end", success)}
	if !success {
		msg = append(msg, userlog.Line{Text: userlog.Text("worldBossStopped", userlog.Text("worldBoss"+r.stage)), Style: "failure"})
	}
	return append(msg, r.Partial()...)
}
