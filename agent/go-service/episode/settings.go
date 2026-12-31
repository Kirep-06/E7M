package episode

import (
	"encoding/json"
	"image"

	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
	"github.com/rs/zerolog/log"
)

type speedSwitch struct{}
type autoSwitch struct{}

var _ maa.CustomRecognitionRunner = &speedSwitch{}
var _ maa.CustomRecognitionRunner = &autoSwitch{}

// A confirmed double arrow disables this check in the current task context.
// Repeat checks the current speed independently of the parent dispatch marker.
func (*speedSwitch) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	var n struct{ Attach struct{ SpeedClicked bool } }
	data, err := ctx.GetNodeJSON("EpisodeSetSpeed")
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return nil, false
	}
	alreadyDouble := false
	read := func(img image.Image) (bool, maa.Rect, bool) {
		double, err := ctx.RunRecognition("EpisodeSpeedDouble", img)
		if err != nil || double == nil {
			return false, maa.Rect{}, false
		}
		if double.Hit {
			alreadyDouble = true
			return false, maa.Rect{}, false
		}
		if n.Attach.SpeedClicked && a.CurrentTaskName != "__EpisodeRetrySpeed" {
			return false, maa.Rect{}, false
		}
		d, err := ctx.RunRecognition("EpisodeSpeedSingle", img)
		if err != nil || d == nil || !d.Hit {
			return false, maa.Rect{}, false
		}
		return true, d.Box, true
	}
	if a.CurrentTaskName == "__EpisodeRetrySpeed" {
		_, box, ok := read(a.Img)
		if !ok || !n.Attach.SpeedClicked {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: box}, true
	}
	_, box, ok := read(a.Img)
	if alreadyDouble && !task.Stopping() && unchanged(ctx, "EpisodeSetSpeed", data) {
		if err := ctx.OverridePipeline(map[string]any{"EpisodeSetSpeed": map[string]any{"enabled": false}}); err != nil {
			log.Error().Err(err).Msg("停止复核战斗倍速失败")
		}
		return nil, false
	}
	if !ok || !unchanged(ctx, "EpisodeSetSpeed", data) || task.Stopping() {
		return nil, false
	}
	n.Attach.SpeedClicked = true
	if err := ctx.OverridePipeline(map[string]any{"EpisodeSetSpeed": map[string]any{"attach": n.Attach}}); err != nil {
		log.Error().Err(err).Msg("保存倍速点击状态失败")
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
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

// A mixed-colour pixel in the first sample can match both white and dark.
// Keep the original adjacent check as well as the first-to-last check.
func arrowSequence() func(image.Image, image.Image) bool {
	var previous image.Image
	return func(first, current image.Image) bool {
		ok := arrowsStill(first, current) && (previous == nil || arrowsStill(previous, current))
		previous = current
		return ok
	}
}

// The retry compares the same moving pixels to the original stationary arrow.
// Store only a monochrome mask in task-local state, never the borrowed image.
type arrowMask [42]uint64

func autoArrow(img image.Image) arrowMask {
	var rows arrowMask
	for y := 12; y < 54; y++ {
		for x := 1108; x < 1150; x++ {
			if image.Pt(x, y).In(image.Rect(1120, 23, 1137, 44)) {
				continue
			}
			r, g, b, _ := img.At(x, y).RGBA()
			if min(r, g, b) >= 221*257 {
				rows[y-12] |= 1 << uint(x-1108)
			}
		}
	}
	return rows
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
	if err != nil || json.Unmarshal([]byte(data), &n) != nil {
		return nil, false
	}
	if a.CurrentTaskName == "__EpisodeRetryAuto" || n.Attach.AutoClicked {
		on, valid := battleauto.Check(ctx, a.Img, "EpisodeCombatVisible")
		if !valid || on || a.CurrentTaskName != "__EpisodeRetryAuto" || !n.Attach.AutoClicked || n.Attach.Arrow == (arrowMask{}) {
			return nil, false
		}
		d, err := ctx.RunRecognition("EpisodeAutoIdle", a.Img)
		if err != nil || d == nil || !d.Hit || autoArrow(a.Img) != n.Attach.Arrow {
			return nil, false
		}
		return &maa.CustomRecognitionResult{Box: d.Box}, true
	}
	ctrl := task.GetController()
	if ctrl == nil {
		return nil, false
	}
	read := func(frame image.Image) (image.Image, maa.Rect, bool) {
		if on, valid := battleauto.Check(ctx, frame, "EpisodeCombatVisible"); !valid || on {
			return nil, maa.Rect{}, false
		}
		idle, err := ctx.RunRecognition("EpisodeAutoIdle", frame)
		if err != nil || idle == nil || !idle.Hit {
			return nil, maa.Rect{}, false
		}
		return frame, idle.Box, true
	}
	capture := func() image.Image {
		job, err := ctrl.PostScreencap()
		if err != nil || job == nil || !job.Wait().Success() || task.Stopping() {
			return nil
		}
		next, err := ctrl.CacheImageInto(nil)
		if err != nil {
			return nil
		}
		return next
	}
	last, box, ok := recogtarget.VerifySeries(ctx, a, recogtarget.RiskNormal, read, arrowSequence(), capture, capture)
	if !ok || !unchanged(ctx, "__EpisodeState", data) || task.Stopping() {
		return nil, false
	}
	n.Attach.AutoClicked = true
	n.Attach.Arrow = autoArrow(last)
	if err := ctx.OverridePipeline(map[string]any{"__EpisodeState": map[string]any{"attach": n.Attach}}); err != nil {
		log.Error().Err(err).Msg("保存自动战斗点击状态失败")
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}
