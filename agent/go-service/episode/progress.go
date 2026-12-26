package episode

import (
	"encoding/json"
	"image"
	"strconv"
	"strings"

	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Task-local data, shared with settings. No frame or borrowed handle survives a callback.
type progress struct {
	Title, LastRow                                   string
	Slides, Direction, Unmoved, Reversals, Completed int
	Warned, AutoClicked                              bool
}

type tracker struct{}

var _ maa.CustomRecognitionRunner = &tracker{}

func text(ctx *maa.Context, img image.Image, node string) string {
	d, err := ctx.RunRecognition(node, img)
	if err != nil || d == nil || !d.Hit || d.Results == nil || d.Results.Best == nil {
		return ""
	}
	o, ok := d.Results.Best.AsOCR()
	if !ok {
		return ""
	}
	return strings.Join(strings.Fields(o.Text), "")
}

// The list prefixes the title with a number. Ignore the prefix entirely.
// Only the name is also visible on the preparation screen.
func rowName(ctx *maa.Context, img image.Image) string {
	title := text(ctx, img, "EpisodeRowTitle")
	return cleanTitle(title)
}

// Require a new capture with the same visible row before releasing the
// submitted stage. A transient map or a single OCR change is not progress.
func stableReturn(ctx *maa.Context, img image.Image, previous string, requireSame bool) bool {
	name := rowName(ctx, img)
	if name == "" || (requireSame && name != previous) {
		return false
	}
	check := "EpisodeProgressRow"
	if name == previous {
		check = "EpisodeChecked"
		first, err := ctx.RunRecognition(check, img)
		if err != nil || first == nil || !first.Hit {
			return false
		}
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return false
	}
	job, err := ctrl.PostScreencap()
	if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
		return false
	}
	next, err := ctrl.CacheImageInto(nil)
	if err != nil || next == nil {
		return false
	}
	d, err := ctx.RunRecognition(check, next)
	return err == nil && d != nil && d.Hit && rowName(ctx, next) == name && !task.Stopping()
}

func (s *progress) slide(name string, direction int) bool {
	if name == "" || s.Slides >= 25 {
		return false
	}
	if s.LastRow == name {
		if s.Direction != direction {
			return false
		}
		s.Unmoved++
	} else {
		s.Unmoved = 0
	}
	if s.Direction != 0 && s.Direction != direction {
		s.Reversals++
	}
	if s.Unmoved >= 2 || s.Reversals >= 2 {
		return false
	}
	s.Direction, s.LastRow = direction, name
	s.Slides++
	return true
}

func (s *progress) accept(ctx *maa.Context, a *maa.CustomRecognitionArg) bool {
	switch a.CustomRecognitionName {
	case "EpisodeSeekUp", "EpisodeSeekDown":
		direction := 1
		if a.CustomRecognitionName == "EpisodeSeekDown" {
			direction = -1
		}
		return s.slide(rowName(ctx, a.Img), direction)
	case "EpisodeRemember":
		name := rowName(ctx, a.Img)
		if name == "" || s.Title != "" {
			return false
		}
		*s = progress{Title: name, Completed: s.Completed}
		return true
	case "EpisodeProgress", "EpisodeCheckedProgress":
		if s.Title == "" || !stableReturn(ctx, a.Img, s.Title, a.CustomRecognitionName == "EpisodeCheckedProgress") {
			return false
		}
		*s = progress{Completed: s.Completed + 1}
		return true
	case "EpisodeEnough", "EpisodeShort":
		event := log.Debug().Int64("task_id", a.TaskID).Str("component", a.CustomRecognitionName)
		if s.Title == "" || text(ctx, a.Img, "EpisodeMission") != s.Title {
			event.Msg("关卡未确认，跳过体力判断")
			return false
		}
		cost, balance, ok := strings.Cut(text(ctx, a.Img, "EpisodeEnergy"), "/")
		required, e1 := strconv.Atoi(cost)
		left, e2 := strconv.Atoi(balance)
		if !ok || e1 != nil || e2 != nil || required <= 0 || left < 0 {
			event.Msg("体力读数无效")
			return false
		}
		event.Int("required", required).Int("remaining", left).Bool("enough", left >= required).Msg("推图体力判断")
		return (left >= required) == (a.CustomRecognitionName == "EpisodeEnough")
	case "EpisodeWarnOnce":
		if s.Warned {
			return false
		}
		s.Warned = true
		return true
	}
	return false
}

func (*tracker) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	data, err := ctx.GetNodeJSON("__EpisodeState")
	var n struct{ Attach progress }
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return nil, false
	}
	s := n.Attach
	if !s.accept(ctx, a) {
		return nil, false
	}
	if s != n.Attach {
		if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": s}}); err != nil {
			log.Error().Err(err).Msg("保存自动推图进度失败")
			return nil, false
		}
		if s.Title != n.Attach.Title || s.Completed != n.Attach.Completed {
			userlog.Update(ctx, a.TaskID, func(report userlog.Reporter) userlog.Message {
				if r, ok := report.(*stageReport); ok {
					return r.commit(s.Title, s.Completed)
				}
				return nil
			})
		}
		if s.Completed > n.Attach.Completed {
			log.Info().Int64("task_id", a.TaskID).Int("completed", s.Completed).Str("stage", n.Attach.Title).Msg("自动推图已推进")
		}
		if s.Warned && !n.Attach.Warned {
			log.Warn().Str("stage", s.Title).Msg("敌方战斗力较高，选择今日不再显示并继续战斗")
		}
	}
	return &maa.CustomRecognitionResult{Box: a.Roi}, true
}

// 日切发生在选关或备战期间，尚未开战。保留任务进度和本轮剩余滑动额度。
// 已开战和已点击剧情的路径不经过这里，必须使用原关名确认进度。
func (s progress) resetView() progress {
	return progress{Completed: s.Completed, Slides: s.Slides, Reversals: s.Reversals}
}

type resetView struct{}

var _ maa.CustomActionRunner = &resetView{}

func (*resetView) Run(ctx *maa.Context, _ *maa.CustomActionArg) bool {
	if ctx == nil {
		return false
	}
	data, err := ctx.GetNodeJSON("__EpisodeState")
	var n struct{ Attach progress }
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return false
	}
	if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach.resetView()}}); err != nil {
		log.Error().Err(err).Msg("日切后清除选关画面失败")
		return false
	}
	return true
}
