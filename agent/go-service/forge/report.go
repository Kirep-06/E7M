package forge

import (
	"time"

	"e7m/agent/go-service/taskersink/userlog"
)

type timeReport struct {
	entered   bool
	started   int64
	milestone userlog.Milestone
}

func (r *timeReport) tick(started int64, minutes int, now int64) userlog.Message {
	if started <= 0 {
		return nil
	}
	if r.started == 0 {
		r.started = started
		if minutes == 0 {
			return userlog.Message{{Text: userlog.Text("unlimited")}}
		}
		return userlog.Message{{Text: userlog.Text("minutes", minutes)}}
	}
	elapsed := uint64(max(now-r.started, 0) / 60000)
	if !r.milestone.Reached(elapsed, uint64(minutes)) {
		return nil
	}
	if minutes == 0 {
		return userlog.Message{{Text: userlog.Text("elapsed", elapsed), Style: "progress"}}
	}
	return userlog.Message{{Text: userlog.Text("timed", elapsed, minutes, elapsed*100/uint64(minutes)), Style: "progress"}}
}

func (r *timeReport) Action(name string, starting bool) userlog.Message {
	if !starting && name == "ArtenaForge" && !r.entered {
		r.entered = true
		return userlog.Message{{Text: userlog.Text("forge")}}
	}
	return nil
}

func (r *timeReport) Partial() userlog.Message {
	if r.started <= 0 {
		return nil
	}
	seconds := max(time.Now().UnixMilli()-r.started, 0) / 1000
	return userlog.Message{{Text: userlog.Text("duration", seconds/60, seconds%60)}}
}

func (r *timeReport) Finish(name string, success bool) userlog.Message {
	if name != "__ForgeFinish" || !success || r.started == 0 {
		return nil
	}
	return append(userlog.Message{userlog.Title("ArtenaForge", "done", true)}, r.Partial()...)
}
