package episode

import (
	"e7m/agent/go-service/taskersink/userlog"
	"github.com/rs/zerolog/log"
)

type stageReport struct {
	completed int
}

func (r *stageReport) commit(completed int) userlog.Message {
	if completed <= r.completed {
		return nil
	}
	r.completed = completed
	return r.Partial()
}

func (r *stageReport) Action(name string, starting bool) userlog.Message {
	if !starting {
		return nil
	}
	switch name {
	case "EpisodeAcceptWarning":
		log.Warn().Msg("敌方战斗力较高，选择今日不再显示并继续战斗")
	case "EpisodeTutorialStop":
		return userlog.Message{{Text: userlog.Text("tutorial"), Style: "warn"}}
	case "EpisodeDefeatStop":
		return userlog.Message{{Text: userlog.Text("loss"), Style: "loss"}}
	}
	return nil
}

func (r *stageReport) Partial() userlog.Message {
	return userlog.Message{{Text: userlog.Text("pushed", r.completed), Style: "progress"}}
}

func (r *stageReport) Finish(name string, success bool) userlog.Message {
	if !success {
		return nil
	}
	var msg userlog.Message
	switch name {
	case "EpisodePreview":
		msg = userlog.Message{{Text: userlog.Text("preview"), Bold: true}}
	case "EpisodeNoEnergy":
		msg = append(userlog.Message{{Text: userlog.Text("noEnergy"), Style: "warn", Bold: true}}, r.Partial()...)
	default:
		return nil
	}
	return msg
}
