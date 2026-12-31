package arena

import (
	"image"

	"e7m/agent/go-service/pkg/battleauto"
	"e7m/agent/go-service/pkg/recogtarget"

	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type autoSwitch struct{}

// 首击前复拍。若已切换为自动，丢弃这一轮手动候选，下一轮直接等待结算。
func (*autoSwitch) Run(ctx *maa.Context, a *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || a == nil {
		return nil, false
	}
	task := ctx.GetTasker()
	read := func(img image.Image) (bool, maa.Rect, bool) {
		if on, valid := battleauto.Check(ctx, img, "__ArenaField"); !valid || on {
			return false, maa.Rect{}, false
		}
		d, err := ctx.RunRecognition("__ArenaAutoOff", img)
		if err != nil || d == nil || !d.Hit {
			return false, maa.Rect{}, false
		}
		return true, d.Box, true
	}
	_, box, ok := recogtarget.VerifySeries(ctx, a, recogtarget.RiskNormal, read, func(x, y bool) bool { return x && y }, func() image.Image { return recogtarget.FreshImage(task) })
	if !ok {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: box}, true
}
