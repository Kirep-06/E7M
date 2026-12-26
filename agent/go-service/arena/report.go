package arena

import (
	"e7m/agent/go-service/taskersink/userlog"
)

type battleReport struct {
	task                        string
	entered, pending, announced bool
	wins, losses                int
}

func (r *battleReport) score() string {
	return userlog.Text("score", r.wins+r.losses, r.wins, r.losses)
}

func (r *battleReport) Action(name string, starting bool) userlog.Message {
	if !starting {
		if !r.entered && name == r.task {
			r.entered = true
			return userlog.Message{{Text: userlog.Text("arena")}}
		}
		return nil
	}
	switch name {
	case "__ArenaQuickStart", "__ArenaNpcStart", "__ArenaPvpStart", "__ArenaBuyFriendship", "__ArenaBuySky":
		// A flag purchase can lead straight to battle or back to preparation.
		// Arm one receipt only. Neither the purchase nor a changed row scores.
		r.pending, r.announced = true, false
	case "__ArenaChanged", "__ArenaNpcList", "__ArenaPvpList", "__ArenaUnverifiedFlags", "__ArenaCancelFlags":
		r.pending, r.announced = false, false
	case "__ArenaEnableAuto":
		if r.pending && !r.announced {
			r.announced = true
			return userlog.Message{{Text: userlog.Text("battle", r.wins+r.losses+1)}}
		}
	case "__ArenaQuickWon", "__ArenaWon", "__ArenaLost":
		// Recognition has already confirmed the result before the dismissal click.
		if !r.pending {
			return nil
		}
		r.pending, r.announced = false, false
		key, style := "win", "gain"
		if name == "__ArenaLost" {
			r.losses++
			key, style = "loss", "loss"
		} else {
			r.wins++
			if name == "__ArenaQuickWon" {
				key = "quick"
			}
		}
		return userlog.Message{{Text: userlog.Text(key) + " · " + r.score(), Style: style}}
	case "__ArenaBlockedResult":
		return userlog.Message{{Text: userlog.Text("arenaBlocked"), Style: "failure"}}
	}
	return nil
}

func (r *battleReport) Partial() userlog.Message { return userlog.Message{{Text: r.score()}} }

func (r *battleReport) Finish(name string, success bool) userlog.Message {
	if name != "__ArenaFinish" && name != "__ArenaDateFinish" {
		return nil
	}
	return append(userlog.Message{userlog.Title(r.task, "end", success)}, r.Partial()...)
}
