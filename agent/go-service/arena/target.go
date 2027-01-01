package arena

import (
	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

// 列表稳定后按当前按钮和页签判断是否可直接挑战。
type stableNPCList struct{}

func (*stableNPCList) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || arg.Img == nil || !recogtarget.RoundAvailable(arg.TaskID) {
		return nil, false
	}
	const source = "__ArenaNpcListSource"
	node, err := ctx.GetNode(source)
	if err != nil || node == nil || node.PreWaitFreezes == nil {
		return nil, false
	}
	d, err := ctx.RunRecognition(source, arg.Img)
	if err != nil || d == nil || !d.Hit || d.Name != source {
		return nil, false
	}
	if !recogtarget.WaitListStable(ctx, arg, d.Box, node.PreWaitFreezes) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: d.Box}, true
}
