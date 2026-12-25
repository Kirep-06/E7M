package episode

import (
	"encoding/json"
	"image"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type speedSwitch struct{}
type autoSwitch struct{}

var _ maa.CustomRecognitionRunner = &speedSwitch{}
var _ maa.CustomRecognitionRunner = &autoSwitch{}

// A confirmed double arrow disables this check in the current task context.
// A single click is reserved before returning the match, including on a delayed transition.
func (*speedSwitch) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	double, err := ctx.RunRecognition("EpisodeSpeedDouble", a.Img)
	if err != nil || double == nil {
		return nil, false
	}
	if double.Hit {
		if err := ctx.OverridePipeline(map[string]any{"EpisodeSetSpeed": map[string]any{"enabled": false}}); err != nil {
			log.Error().Err(err).Msg("停止复核战斗倍速失败")
		}
		return nil, false
	}
	var n struct{ Attach struct{ SpeedClicked bool } }
	data, err := ctx.GetNodeJSON("EpisodeSetSpeed")
	if err != nil || json.Unmarshal([]byte(data), &n) != nil || n.Attach.SpeedClicked {
		return nil, false
	}
	single, err := ctx.RunRecognition("EpisodeSpeedSingle", a.Img)
	if err != nil || single == nil || !single.Hit || task.Stopping() {
		return nil, false
	}
	n.Attach.SpeedClicked = true
	if err := ctx.OverridePipeline(map[string]any{"EpisodeSetSpeed": map[string]any{"attach": n.Attach}}); err != nil {
		log.Error().Err(err).Msg("保存倍速点击状态失败")
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: single.Box}, true
}

// Compare the bright arrow silhouette, ignoring the fixed A in the middle.
// A changing silhouette can never confirm that auto is off.
func arrowsStill(a, b image.Image) bool {
	area := image.Rect(1108, 12, 1150, 54)
	if !area.In(a.Bounds()) || !area.In(b.Bounds()) {
		return false
	}
	center := image.Rect(1120, 23, 1137, 44)
	for y := area.Min.Y; y < area.Max.Y; y++ {
		for x := area.Min.X; x < area.Max.X; x++ {
			if image.Pt(x, y).In(center) {
				continue
			}
			r, g, bl, _ := a.At(x, y).RGBA()
			r2, g2, b2, _ := b.At(x, y).RGBA()
			const white = 221 * 257
			if (min(r, g, bl) >= white && max(r2, g2, b2) < white) || (min(r2, g2, b2) >= white && max(r, g, bl) < white) {
				return false
			}
		}
	}
	return true
}

// Require the lit, stationary arrow template in three independent captures.
// The center A also stays visible during rotation, so matching only it is unsafe.
func (*autoSwitch) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	var n struct{ Attach progress }
	data, err := ctx.GetNodeJSON("__EpisodeState")
	if err != nil || json.Unmarshal([]byte(data), &n) != nil || n.Attach.AutoClicked {
		return nil, false
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return nil, false
	}
	var frame image.Image = a.Img
	for sample := 0; ; sample++ {
		idle, err := ctx.RunRecognition("EpisodeAutoIdle", frame)
		if err != nil || idle == nil || !idle.Hit || task.Stopping() {
			return nil, false
		}
		if sample == 2 {
			n.Attach.AutoClicked = true
			if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach}}); err != nil {
				log.Error().Err(err).Msg("保存自动战斗点击状态失败")
				return nil, false
			}
			return &maa.CustomRecognitionResult{Box: idle.Box}, true
		}
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			return nil, false
		}
		next, err := ctrl.CacheImageInto(nil)
		if err != nil || next == nil || !arrowsStill(frame, next) {
			return nil, false
		}
		frame = next
	}
}
