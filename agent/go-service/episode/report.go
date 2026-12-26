package episode

import (
	"strings"

	"e7m/agent/go-service/taskersink/userlog"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type stageReport struct {
	title     string
	completed int
}

func (r *stageReport) commit(title string, completed int) userlog.Message {
	if completed > r.completed {
		r.completed = completed
		r.title = ""
		return userlog.Message{{Text: userlog.Text("pushed", completed), Style: "progress"}}
	}
	if title != "" && title != r.title {
		r.title = title
		return userlog.Message{{Text: userlog.Text("stage", title)}}
	}
	return nil
}

// Preview never runs EpisodeRemember. Use its existing And → EpisodeRowTitle
// result. Do not run OCR or capture another frame just for the report.
func observePreview(ctx *maa.Context, d maa.NodeActionDetail) {
	if d.Name != "EpisodePreview" || ctx == nil || d.RecognitionID == 0 {
		return
	}
	tasker := ctx.GetTasker()
	if tasker == nil {
		return
	}
	detail, err := tasker.GetRecognitionDetail(d.RecognitionID)
	if err != nil || detail == nil || !detail.Hit || len(detail.CombinedResult) != 2 {
		return
	}
	row := detail.CombinedResult[1]
	if row == nil || row.Name != "EpisodeRowTitle" || row.Results == nil || row.Results.Best == nil {
		return
	}
	o, ok := row.Results.Best.AsOCR()
	if !ok || o == nil {
		return
	}
	title := cleanTitle(o.Text)
	userlog.Update(ctx, d.TaskID, func(report userlog.Reporter) userlog.Message {
		if r, ok := report.(*stageReport); ok {
			r.title = title
		}
		return nil
	})
}

func cleanTitle(raw string) string {
	return strings.TrimLeft(strings.Join(strings.Fields(raw), ""), "0123456789.．、")
}

func (r *stageReport) Action(name string, starting bool) userlog.Message {
	if !starting {
		if name == "__EpisodeDateSeek" {
			r.title = ""
		}
		return nil
	}
	switch name {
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
	if r.title != "" {
		msg = append(msg, userlog.Line{Text: userlog.Text("stage", r.title)})
	}
	return msg
}
