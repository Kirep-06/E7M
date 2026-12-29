package episode

import (
	"encoding/json"
	"image"
	"strconv"
	"strings"

	"e7m/agent/go-service/pkg/recogtarget"
	"e7m/agent/go-service/taskersink/userlog"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

// Task-local data, shared with settings. No frame or borrowed handle survives a callback.
type progress struct {
	Submission                                       submission
	Before                                           receipts
	Kind, LastRow                                    string
	Slides, Direction, Unmoved, Reversals, Completed int
	Skill                                            starterTurn
	Arrow                                            arrowMask
	AutoClicked                                      bool
}

type tracker struct{}

var _ maa.CustomRecognitionRunner = &tracker{}

func text(ctx *maa.Context, img image.Image, node string) string {
	d, err := ctx.RunRecognition(node, img)
	if err != nil || d == nil || !d.Hit || d.Results == nil || d.Results.Best == nil {
		return ""
	}
	o, ok := d.Results.Best.AsOCR()
	if !ok || o == nil {
		return ""
	}
	return strings.Join(strings.Fields(o.Text), "")
}

func (s *progress) slide(band string, direction int) bool {
	if band == "" || s.Slides >= 25 {
		return false
	}
	if s.LastRow == band {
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
	s.Direction, s.LastRow = direction, band
	s.Slides++
	return true
}

func (s *progress) accept(ctx *maa.Context, a *maa.CustomRecognitionArg) bool {
	switch a.CustomRecognitionName {
	case "EpisodeEnough", "EpisodeShort":
		event := log.Debug().Int64("task_id", a.TaskID).Str("component", a.CustomRecognitionName)
		if s.Kind != fightStage {
			event.Msg("未进入备战流程，跳过体力判断")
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
	}
	return false
}

func unchanged(ctx *maa.Context, node, before string) bool {
	after, err := ctx.GetNodeJSON(node)
	return err == nil && before == after
}

// The swipe follows the left rail between two stage icons. A check/lock
// establishes the row state but does not cover either end of this gesture.
func visibleStageRail(img image.Image) bool {
	if img == nil || img.Bounds() != image.Rect(0, 0, 1280, 720) {
		return false
	}
	// Compare equal patches on each ring with the adjacent dark interior,
	// then the connector with both sides. The chapter background can change.
	light := func(x, y int) uint64 {
		var sum uint64
		for j := y - 2; j <= y+2; j++ {
			for i := x - 1; i <= x+1; i++ {
				r, g, b, _ := img.At(i, j).RGBA()
				sum += uint64(r + g + b)
			}
		}
		return sum
	}
	return light(20, 232) > light(26, 232) && light(87, 232) > light(81, 232) &&
		light(27, 332) > light(33, 332) && light(80, 332) > light(74, 332) &&
		light(53, 282) > max(light(47, 282), light(60, 282))
}

func (s *progress) verifyRow(ctx *maa.Context, a *maa.CustomRecognitionArg) (maa.Rect, bool) {
	var direction int
	risk := recogtarget.RiskNormal
	switch a.CurrentTaskName {
	case "EpisodeUp":
		direction = 1
	case "EpisodeDown":
		direction = -1
	case "EpisodePrepare":
		risk = recogtarget.RiskSelection
	case "EpisodeReadStory":
		risk = recogtarget.RiskIrreversible
	default:
		return maa.Rect{}, false
	}
	if s.Kind != "" {
		return maa.Rect{}, false
	}
	// Take the baseline before the final capture so reading counts cannot
	// delay dispatch after verifying the button.
	var before receipts
	snapshot := direction == 0
	source := "__" + a.CurrentTaskName + "Source"
	read := func(img image.Image) (string, maa.Rect, bool) {
		d, err := ctx.RunRecognition(source, img)
		if err != nil || d == nil || !d.Hit || d.Name != source || (direction != 0 && !visibleStageRail(img)) {
			return "", maa.Rect{}, false
		}
		band := iconBand(img)
		if band == "" {
			return "", maa.Rect{}, false
		}
		if snapshot {
			snapshot = false
			var ok bool
			before, ok = readReceipts(ctx)
			if !ok {
				return "", maa.Rect{}, false
			}
		}
		return band, d.Box, true
	}
	last, box, ok := recogtarget.Verify(ctx, a, risk, read, func(x, y string) bool { return x == y })
	if !ok {
		return maa.Rect{}, false
	}
	if direction != 0 {
		return box, s.slide(last, direction)
	}
	*s = progress{Kind: a.CurrentTaskName, Before: before, Completed: s.Completed, Submission: s.Submission, LastRow: last}
	return box, true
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
	box := a.Roi
	switch a.CustomRecognitionName {
	case "EpisodeProgress":
		target, ok := s.stableReturn(ctx, a)
		if !ok {
			return nil, false
		}
		box = target
		s = progress{Completed: s.Completed + 1}
	case "EpisodeRemember", "EpisodeSeekUp", "EpisodeSeekDown":
		// Repeat observes the original row only. It must not reserve a stage or advance the swipe counter.
		if a.CurrentTaskName == "__EpisodeRetryPrepare" || a.CurrentTaskName == "__EpisodeRetryReadStory" {
			if a.CurrentTaskName != "__EpisodeRetry"+strings.TrimPrefix(s.Kind, "Episode") || s.LastRow == "" || iconBand(a.Img) != s.LastRow {
				return nil, false
			}
			source := "__" + s.Kind + "Source"
			d, err := ctx.RunRecognition(source, a.Img)
			if err != nil || d == nil || !d.Hit || d.Name != source {
				return nil, false
			}
			return &maa.CustomRecognitionResult{Box: d.Box}, true
		}
		task := ctx.GetTasker()
		if task == nil || task.Stopping() {
			return nil, false
		}
		target, ok := s.verifyRow(ctx, a)
		if !ok {
			return nil, false
		}
		box = target
	default:
		if !s.accept(ctx, a) {
			return nil, false
		}
	}
	if s != n.Attach {
		task := ctx.GetTasker()
		if task == nil || task.Stopping() || !unchanged(ctx, "__EpisodeState", data) {
			return nil, false
		}
		if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": s}}); err != nil {
			log.Error().Err(err).Msg("保存自动推图进度失败")
			return nil, false
		}
		if s.Completed > n.Attach.Completed {
			userlog.Update(ctx, a.TaskID, func(report userlog.Reporter) userlog.Message {
				if r, ok := report.(*stageReport); ok {
					return r.commit(s.Completed)
				}
				return nil
			})
			log.Info().Int64("task_id", a.TaskID).Int("completed", s.Completed).Msg("自动推图已推进")
		}
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}

// 日切不证明列表已经移动，原行的方向和未动次数仍用于限制下一滑。
func (s progress) resetView() progress {
	if s.Kind != "" {
		return s
	}
	s.AutoClicked = false
	s.Arrow = arrowMask{}
	return s
}

// Recovery changes the screen, not the completed count or the framework's
// per-button hit counts. Only a confirmed advance starts a new hit budget.
func (s progress) resumeSeek() progress {
	if s.Kind == "" {
		return s.resetView()
	}
	s.Kind, s.LastRow = "", ""
	s.Before = receipts{}
	s.Submission = submission{Resumed: true}
	return s.resetView()
}

type resetView struct{}

var _ maa.CustomActionRunner = &resetView{}

func (*resetView) Run(ctx *maa.Context, arg *maa.CustomActionArg) bool {
	if ctx == nil || arg == nil {
		return false
	}
	data, err := ctx.GetNodeJSON("__EpisodeState")
	var n struct{ Attach progress }
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return false
	}
	if arg.CurrentTaskName == "__EpisodeResetAfterRecovery" || arg.CurrentTaskName == "__EpisodeResumeSeek" {
		n.Attach = n.Attach.resumeSeek()
	} else {
		n.Attach = n.Attach.resetView()
	}
	if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach}}); err != nil {
		log.Error().Err(err).Msg("恢复后清除选关画面失败")
		return false
	}
	return true
}
