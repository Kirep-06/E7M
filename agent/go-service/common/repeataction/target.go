package repeataction

import (
	"encoding/json"
	"image"
	"time"

	"e7m/agent/go-service/pkg/recogtarget"
	maa "github.com/MaaXYZ/maa-framework-go/v4"
)

type verifyRound struct{}

func (*verifyRound) Run(_ *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if arg == nil || !recogtarget.RoundAvailable(arg.TaskID) {
		return nil, false
	}
	return &maa.CustomRecognitionResult{Box: arg.Roi}, true
}

type verifyTarget struct{}

func (*verifyTarget) Run(ctx *maa.Context, arg *maa.CustomRecognitionArg) (*maa.CustomRecognitionResult, bool) {
	if ctx == nil || arg == nil || !recogtarget.RoundAvailable(arg.TaskID) {
		return nil, false
	}
	b, err := recogtarget.Resolve(ctx, arg.CurrentTaskName)
	risk := repeatRisk(b.PositionRisk)
	if err != nil || risk == 0 {
		return nil, false
	}
	source, err := ctx.GetNode(b.Source)
	if err != nil || source == nil || source.Recognition == nil {
		return nil, false
	}
	if p, ok := source.Recognition.Param.(*maa.CustomRecognitionParam); ok && (p.CustomRecognition == "VerifyTarget" || p.CustomRecognition == "VerifyRound") {
		return nil, false
	}
	var firstBox maa.Rect
	var layer string
	var observed bool
	var body pageBody
	read := func(img image.Image) (*maa.RecognitionDetail, maa.Rect, bool) {
		d, err := ctx.RunRecognition(b.Source, img)
		if err != nil || d == nil || !d.Hit || d.Name != b.Source || d.ID <= 0 {
			return nil, maa.Rect{}, false
		}
		selected, err := recogtarget.SelectDetail(ctx, b.Source, d)
		if err != nil || selected == nil || selected.Box != d.Box {
			return nil, maa.Rect{}, false
		}
		peer, err := signInPeer(ctx, arg.CurrentTaskName)
		if err != nil {
			return nil, maa.Rect{}, false
		}
		if peer != "" {
			next := sampleBody(img)
			if !next.stable(next) || body != nil && !body.stable(next) {
				return nil, maa.Rect{}, false
			}
			body = next
		}
		if arg.CurrentTaskName == anyExit {
			// 页标仅辅助确认换层，缺失时仍按本轮有效箭头处理。
			page, err := ctx.RunRecognition("__ScenePrivateExitPage", img)
			current := ""
			if err == nil && page != nil && page.Hit && len(page.CombinedResult) > 0 {
				if last := page.CombinedResult[len(page.CombinedResult)-1]; last != nil && last.Box == page.Box {
					current = last.Name
				}
			}
			if observed && layer != current {
				if layer != "" && current != "" {
					return nil, maa.Rect{}, false
				}
				current = ""
			}
			next := sampleBody(img)
			if observed && !body.stable(next) {
				// 主体缺少稳定证据时，不据此打开新额度。
				if body.changed(next) {
					return nil, maa.Rect{}, false
				}
				next = nil
			}
			body = next
			layer, observed = current, true
		}
		firstBox = d.Box
		return d, d.Box, true
	}
	// 复用原节点的冻结参数。先废弃外层旧图，再等稳、临发复拍；动作节点不再重复等待。
	fresh := func() image.Image {
		task := ctx.GetTasker()
		if task == nil || task.Stopping() {
			return nil
		}
		// 补丁原有的 200ms 前置等待由这里承接，不能在最终复拍后再等一次。
		if arg.CurrentTaskName == "OpenGamePatchDownload" {
			if source.PreDelay == nil || *source.PreDelay != 200 {
				return nil
			}
			deadline := time.Now().Add(time.Duration(*source.PreDelay) * time.Millisecond)
			for remaining := time.Until(deadline); remaining > 0; remaining = time.Until(deadline) {
				time.Sleep(min(remaining, 50*time.Millisecond))
				if task.Stopping() {
					return nil
				}
			}
		}
		if p := source.PreWaitFreezes; p != nil && p.Time > 0 {
			if !recogtarget.WaitStable(ctx, arg.Img, firstBox, p) || task.Stopping() {
				return nil
			}
		}
		return recogtarget.FreshImage(task)
	}
	d, _, ok := recogtarget.VerifySeries(ctx, arg, risk, read, func(a, b *maa.RecognitionDetail) bool {
		return a.ID != b.ID && sameBranch(a, b)
	}, fresh)
	if !ok {
		return nil, false
	}
	result, ok := recogtarget.Wrap(arg, d)
	if !ok || (arg.CurrentTaskName != anyExit && body == nil) {
		return result, ok
	}
	var fields map[string]json.RawMessage
	if json.Unmarshal([]byte(result.Detail), &fields) != nil {
		return nil, false
	}
	fields["Layer"], _ = json.Marshal(layer)
	fields["Body"], _ = json.Marshal(body)
	raw, err := json.Marshal(fields)
	if err != nil {
		return nil, false
	}
	result.Detail = string(raw)
	return result, true
}
