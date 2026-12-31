package arena

import (
	"image"

	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type autoSwitch struct{}

// 用候选帧核对本场自动状态和手动按钮。补点由 Repeat 在发送前重新识别。
func (*autoSwitch) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil || a.Img == nil || a.Img.Bounds() != image.Rect(0, 0, 1280, 720) || !recogtarget.RoundAvailable(a.TaskID) {
		return nil, false
	}
	task := ctx.GetTasker()
	if task == nil || task.Stopping() {
		return nil, false
	}
	if on, valid := battleauto.Check(ctx, a.Img, "__ArenaField"); !valid || on {
		return nil, false
	}
	d, err := ctx.RunRecognition("__ArenaAutoOff", a.Img)
	if err != nil || d == nil || !d.Hit || task.Stopping() {
		return nil, false
	}
	x, y, w, h := d.Box[0], d.Box[1], d.Box[2], d.Box[3]
	if w <= 0 || h <= 0 || x < 0 || y < 0 || x > 1280-w || y > 720-h {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: d.Box}, true
}
